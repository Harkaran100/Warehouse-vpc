"""Authenticated, one-shot setup snapshot authorization and verification."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

import sqlalchemy as sa

from warehouse_vpc.cloud.agent_auth import AgentRequestAuthenticator
from warehouse_vpc.cloud.evidence import (
    EvidenceManifestRecord,
    EvidenceObjectKind,
    EvidenceObjectService,
    EvidenceVerificationState,
)
from warehouse_vpc.cloud.object_store import PresignedObjectGrant, S3EvidenceObjectStore
from warehouse_vpc.cloud.repositories import (
    CloudRepositoryStore,
    CloudRepositoryTransaction,
    RepositoryConflictError,
    RepositoryNotFoundError,
)
from warehouse_vpc.cloud.schema import camera_setup_operations, evidence_manifests
from warehouse_vpc.contracts.catalogue import ContractDefinition, ContractDirection
from warehouse_vpc.contracts.envelope import ContractEnvelope, OperationReference
from warehouse_vpc.contracts.identity import IdentityKind, new_identity, require_identity
from warehouse_vpc.contracts.live import (
    LIVE_SHADOW_SCHEMA_VERSION,
    SetupSnapshotManifest,
    SetupSnapshotManifestAcknowledgement,
    SetupSnapshotRequest,
    SetupSnapshotUploadAcknowledgement,
    SetupSnapshotUploadCompletion,
)
from warehouse_vpc.contracts.scope import AgentInstallationScope, FacilityScope
from warehouse_vpc.contracts.timestamps import require_utc_datetime
from warehouse_vpc.contracts.trust import TRUST_CONTRACT_CATALOGUE, validate_envelope_policy


class SetupSnapshotDeliveryError(RuntimeError):
    """A non-disclosing setup snapshot delivery failure."""


@dataclass(frozen=True, slots=True)
class SetupSnapshotAuthorization:
    acknowledgement: ContractEnvelope[SetupSnapshotManifestAcknowledgement]
    upload_grant: PresignedObjectGrant


class SetupSnapshotDeliveryService:
    """Bind one explicit setup operation to one verified encrypted JPEG."""

    def __init__(
        self,
        store: CloudRepositoryStore,
        authenticator: AgentRequestAuthenticator,
        objects: S3EvidenceObjectStore,
        *,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._store = store
        self._authenticator = authenticator
        self._objects = objects
        self._evidence = EvidenceObjectService(store, objects, now=now)
        self._now = now or (lambda: datetime.now(UTC))

    def authorize(
        self,
        *,
        certificate_principal: str,
        request: ContractEnvelope[SetupSnapshotManifest],
        mqtt_topic: str | None = None,
    ) -> SetupSnapshotAuthorization:
        self._validate(
            request,
            SetupSnapshotManifest,
            "live-shadow.setup-snapshot-manifest",
        )
        decision = self._authenticator.authenticate(
            certificate_principal=certificate_principal,
            envelope=request,
            mqtt_topic=mqtt_topic,
        )
        self._require_camera_scope(decision.scope, request.payload.camera_id)
        manifest = self._register_or_reuse(decision.scope, request.payload)
        try:
            grant = self._objects.presign_upload(manifest.object_spec())
        except RuntimeError as exc:
            raise SetupSnapshotDeliveryError(
                "setup snapshot object authorization is unavailable"
            ) from exc
        definition = self._definition("live-shadow.setup-snapshot-manifest-result")
        acknowledgement = ContractEnvelope[SetupSnapshotManifestAcknowledgement].create(
            contract_name=definition.contract_name,
            schema_version=LIVE_SHADOW_SCHEMA_VERSION,
            operation=OperationReference(
                kind=definition.operation_kind,
                identity=new_identity(IdentityKind.OPERATION),
            ),
            scope=decision.scope,
            payload=SetupSnapshotManifestAcknowledgement(
                request_message_id=request.message_id,
                setup_operation_id=request.payload.setup_operation_id,
                evidence_id=manifest.evidence_id,
            ),
            produced_at=require_utc_datetime(self._now()),
        )
        return SetupSnapshotAuthorization(acknowledgement, grant)

    def complete(
        self,
        *,
        certificate_principal: str,
        request: ContractEnvelope[SetupSnapshotUploadCompletion],
        mqtt_topic: str | None = None,
    ) -> ContractEnvelope[SetupSnapshotUploadAcknowledgement]:
        self._validate(
            request,
            SetupSnapshotUploadCompletion,
            "live-shadow.setup-snapshot-upload-completion",
        )
        decision = self._authenticator.authenticate(
            certificate_principal=certificate_principal,
            envelope=request,
            mqtt_topic=mqtt_topic,
        )
        self._require_camera_scope(decision.scope, request.payload.camera_id)
        facility_scope = FacilityScope(
            organization_id=decision.scope.organization_id,
            facility_id=decision.scope.facility_id,
        )
        with self._store.transaction(facility_scope) as transaction:
            self._require_owned_snapshot_operation(
                transaction,
                decision.scope,
                operation_id=request.payload.setup_operation_id,
                camera_id=request.payload.camera_id,
            )
            try:
                manifest = transaction.evidence.get(request.payload.evidence_id)
            except RepositoryNotFoundError as exc:
                raise SetupSnapshotDeliveryError(
                    "setup snapshot evidence is unavailable"
                ) from exc
            if (
                manifest.camera_id != request.payload.camera_id
                or manifest.setup_operation_id != request.payload.setup_operation_id
                or manifest.object_kind is not EvidenceObjectKind.SETUP_SNAPSHOT
            ):
                raise SetupSnapshotDeliveryError("setup snapshot evidence conflicts")
        try:
            verified = self._evidence.verify_upload(
                scope=facility_scope,
                evidence_id=request.payload.evidence_id,
                version_id=request.payload.object_version_id,
            )
        except (RuntimeError, ValueError) as exc:
            raise SetupSnapshotDeliveryError(
                "setup snapshot verification is unavailable"
            ) from exc
        if verified.verification_state is not EvidenceVerificationState.VERIFIED:
            raise SetupSnapshotDeliveryError("setup snapshot verification is unavailable")
        definition = self._definition("live-shadow.setup-snapshot-upload-result")
        return ContractEnvelope[SetupSnapshotUploadAcknowledgement].create(
            contract_name=definition.contract_name,
            schema_version=LIVE_SHADOW_SCHEMA_VERSION,
            operation=OperationReference(
                kind=definition.operation_kind,
                identity=new_identity(IdentityKind.OPERATION),
            ),
            scope=decision.scope,
            payload=SetupSnapshotUploadAcknowledgement(
                request_message_id=request.message_id,
                setup_operation_id=request.payload.setup_operation_id,
                evidence_id=request.payload.evidence_id,
                object_version_id=request.payload.object_version_id,
            ),
            produced_at=require_utc_datetime(self._now()),
        )

    def reconcile(
        self,
        *,
        certificate_principal: str,
        request: ContractEnvelope[SetupSnapshotManifest],
        mqtt_topic: str | None = None,
    ) -> str | None:
        """Resolve one ambiguous setup-snapshot PUT without issuing a new grant."""

        self._validate(
            request,
            SetupSnapshotManifest,
            "live-shadow.setup-snapshot-manifest",
        )
        decision = self._authenticator.authenticate(
            certificate_principal=certificate_principal,
            envelope=request,
            mqtt_topic=mqtt_topic,
        )
        self._require_camera_scope(decision.scope, request.payload.camera_id)
        facility_scope = FacilityScope(
            organization_id=decision.scope.organization_id,
            facility_id=decision.scope.facility_id,
        )
        with self._store.transaction(facility_scope) as transaction:
            operation = (
                transaction._execute(
                    sa.select(camera_setup_operations).where(
                        camera_setup_operations.c.operation_id
                        == request.payload.setup_operation_id,
                        camera_setup_operations.c.organization_id
                        == decision.scope.organization_id,
                        camera_setup_operations.c.facility_id
                        == decision.scope.facility_id,
                        camera_setup_operations.c.site_agent_id
                        == decision.scope.site_agent_id,
                        camera_setup_operations.c.agent_installation_id
                        == decision.scope.agent_installation_id,
                        camera_setup_operations.c.camera_id
                        == request.payload.camera_id,
                        camera_setup_operations.c.request_kind == "setup_snapshot",
                        camera_setup_operations.c.status == "PENDING",
                    )
                    .with_for_update()
                )
                .mappings()
                .one_or_none()
            )
            if operation is None:
                raise SetupSnapshotDeliveryError(
                    "setup snapshot operation is unavailable"
                )
            try:
                operation_request = SetupSnapshotRequest.model_validate(
                    operation["request_document"]
                )
            except (TypeError, ValueError) as exc:
                raise SetupSnapshotDeliveryError(
                    "setup snapshot operation is unavailable"
                ) from exc
            if operation_request.expected_frame_space != request.payload.frame_space:
                raise SetupSnapshotDeliveryError(
                    "setup snapshot frame space conflicts"
                )
            manifest_row = (
                transaction._execute(
                    sa.select(evidence_manifests).where(
                        evidence_manifests.c.organization_id
                        == decision.scope.organization_id,
                        evidence_manifests.c.facility_id
                        == decision.scope.facility_id,
                        evidence_manifests.c.camera_id == request.payload.camera_id,
                        evidence_manifests.c.setup_operation_id
                        == request.payload.setup_operation_id,
                    )
                    .with_for_update()
                )
                .mappings()
                .one_or_none()
            )
            if manifest_row is None:
                raise SetupSnapshotDeliveryError(
                    "setup snapshot evidence is unavailable"
                )
            manifest = transaction.evidence.get(str(manifest_row["evidence_id"]))
            if (
                manifest.object_kind is not EvidenceObjectKind.SETUP_SNAPSHOT
                or manifest.media_type != request.payload.media_type
                or manifest.expected_byte_size != request.payload.byte_size
                or manifest.expected_sha256 != request.payload.sha256
                or manifest.verification_state is EvidenceVerificationState.FAILED
            ):
                raise SetupSnapshotDeliveryError("setup snapshot evidence conflicts")
        if manifest.verification_state is EvidenceVerificationState.VERIFIED:
            if manifest.object_version_id is None:
                raise SetupSnapshotDeliveryError(
                    "setup snapshot verification is unavailable"
                )
            return manifest.object_version_id
        try:
            return self._objects.find_matching_version(manifest.object_spec())
        except RuntimeError as exc:
            raise SetupSnapshotDeliveryError(
                "setup snapshot reconciliation is unavailable"
            ) from exc

    def _register_or_reuse(
        self,
        scope: AgentInstallationScope,
        payload: SetupSnapshotManifest,
    ) -> EvidenceManifestRecord:
        facility_scope = FacilityScope(
            organization_id=scope.organization_id,
            facility_id=scope.facility_id,
        )
        now = require_utc_datetime(self._now())
        with self._store.transaction(facility_scope) as transaction:
            operation = (
                transaction._execute(
                    sa.select(camera_setup_operations).where(
                        camera_setup_operations.c.operation_id
                        == payload.setup_operation_id,
                        camera_setup_operations.c.organization_id
                        == scope.organization_id,
                        camera_setup_operations.c.facility_id == scope.facility_id,
                        camera_setup_operations.c.site_agent_id == scope.site_agent_id,
                        camera_setup_operations.c.agent_installation_id
                        == scope.agent_installation_id,
                        camera_setup_operations.c.camera_id == payload.camera_id,
                        camera_setup_operations.c.request_kind == "setup_snapshot",
                        camera_setup_operations.c.status == "PENDING",
                        camera_setup_operations.c.expires_at > now,
                    )
                    .with_for_update()
                )
                .mappings()
                .one_or_none()
            )
            if operation is None:
                raise SetupSnapshotDeliveryError(
                    "setup snapshot operation is unavailable"
                )
            try:
                operation_request = SetupSnapshotRequest.model_validate(
                    operation["request_document"]
                )
            except (TypeError, ValueError) as exc:
                raise SetupSnapshotDeliveryError(
                    "setup snapshot operation is unavailable"
                ) from exc
            if operation_request.expected_frame_space != payload.frame_space:
                raise SetupSnapshotDeliveryError(
                    "setup snapshot frame space conflicts"
                )
            existing_row = (
                transaction._execute(
                    sa.select(evidence_manifests).where(
                        evidence_manifests.c.organization_id == scope.organization_id,
                        evidence_manifests.c.facility_id == scope.facility_id,
                        evidence_manifests.c.camera_id == payload.camera_id,
                        evidence_manifests.c.setup_operation_id
                        == payload.setup_operation_id,
                    )
                    .with_for_update()
                )
                .mappings()
                .one_or_none()
            )
            if existing_row is None:
                return transaction.evidence.create(
                    camera_id=payload.camera_id,
                    setup_operation_id=payload.setup_operation_id,
                    object_kind=EvidenceObjectKind.SETUP_SNAPSHOT,
                    media_type=payload.media_type,
                    expected_byte_size=payload.byte_size,
                    expected_sha256=payload.sha256,
                    created_at=now,
                )
            existing = transaction.evidence.get(str(existing_row["evidence_id"]))
            if (
                existing.object_kind is not EvidenceObjectKind.SETUP_SNAPSHOT
                or existing.media_type != payload.media_type
                or existing.expected_byte_size != payload.byte_size
                or existing.expected_sha256 != payload.sha256
                or existing.verification_state is EvidenceVerificationState.FAILED
            ):
                raise RepositoryConflictError(
                    "setup snapshot manifest conflicts with its operation"
                )
            return existing

    @staticmethod
    def _require_owned_snapshot_operation(
        transaction: CloudRepositoryTransaction,
        scope: AgentInstallationScope,
        *,
        operation_id: str,
        camera_id: str,
    ) -> None:
        operation = transaction._execute(
            sa.select(camera_setup_operations.c.operation_id)
            .where(
                camera_setup_operations.c.operation_id == operation_id,
                camera_setup_operations.c.organization_id == scope.organization_id,
                camera_setup_operations.c.facility_id == scope.facility_id,
                camera_setup_operations.c.site_agent_id == scope.site_agent_id,
                camera_setup_operations.c.agent_installation_id
                == scope.agent_installation_id,
                camera_setup_operations.c.camera_id == camera_id,
                camera_setup_operations.c.request_kind == "setup_snapshot",
            )
            .with_for_update()
        ).scalar_one_or_none()
        if operation is None:
            raise SetupSnapshotDeliveryError(
                "setup snapshot operation is unavailable"
            )

    @staticmethod
    def _require_camera_scope(scope: AgentInstallationScope, camera_id: str) -> None:
        require_identity(camera_id, IdentityKind.CAMERA)
        if not scope.agent_installation_id:
            raise SetupSnapshotDeliveryError("setup snapshot scope is invalid")

    @staticmethod
    def _validate[PayloadT: SetupSnapshotManifest | SetupSnapshotUploadCompletion](
        request: ContractEnvelope[PayloadT],
        payload_type: type[PayloadT],
        contract_name: str,
    ) -> None:
        if not isinstance(request.payload, payload_type):
            raise TypeError("setup snapshot delivery requires its typed request")
        definition = SetupSnapshotDeliveryService._definition(contract_name)
        try:
            validate_envelope_policy(
                request,
                definition,
                expected_direction=ContractDirection.EDGE_TO_CLOUD,
                expected_payload_type=payload_type,
            )
        except (TypeError, ValueError) as exc:
            raise SetupSnapshotDeliveryError("setup snapshot request is invalid") from exc

    @staticmethod
    def _definition(contract_name: str) -> ContractDefinition:
        definition = TRUST_CONTRACT_CATALOGUE.definition(contract_name)
        if definition is None:
            raise SetupSnapshotDeliveryError("setup snapshot contract is unavailable")
        return definition


__all__ = [
    "SetupSnapshotAuthorization",
    "SetupSnapshotDeliveryError",
    "SetupSnapshotDeliveryService",
]
