"""Authenticated, idempotent delivery of bounded Phase 1 evidence objects."""

from __future__ import annotations

import base64
from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import RowMapping

from warehouse_vpc.cloud.agent_auth import AgentRequestAuthenticator
from warehouse_vpc.cloud.evidence import (
    EvidenceVerificationError,
    EvidenceVerificationFailure,
)
from warehouse_vpc.cloud.object_store import (
    ObjectStorageNotFoundError,
    ObjectStorageUnavailable,
    PresignedObjectGrant,
    S3EvidenceObjectStore,
    StoredObjectMetadata,
    StoredObjectSpec,
)
from warehouse_vpc.cloud.repositories import (
    CloudRepositoryStore,
    CloudRepositoryTransaction,
    RepositoryConflictError,
)
from warehouse_vpc.cloud.schema import (
    event_lifecycle_events,
    evidence_delivery_receipts,
    evidence_manifests,
    idempotency_receipts,
    live_event_evidence_provenance,
    retention_policies,
)
from warehouse_vpc.contracts.catalogue import ContractDirection
from warehouse_vpc.contracts.envelope import ContractEnvelope, OperationReference
from warehouse_vpc.contracts.errors import ErrorCode
from warehouse_vpc.contracts.identity import IdentityKind, new_identity, require_identity
from warehouse_vpc.contracts.scope import AgentInstallationScope, FacilityScope
from warehouse_vpc.contracts.synchronization import (
    EvidenceManifest,
    EvidenceManifestAcknowledgement,
    EvidenceObjectKind,
    EvidenceUploadCompletion,
    EvidenceUploadCompletionAcknowledgement,
)
from warehouse_vpc.contracts.timestamps import require_utc_datetime
from warehouse_vpc.contracts.trust import TRUST_CONTRACT_CATALOGUE, validate_envelope_policy


class EvidenceDeliveryError(RuntimeError):
    """A safe evidence delivery failure, classified for the later edge dispatcher."""

    def __init__(
        self,
        message: str,
        *,
        retryable: bool = False,
        failure_code: str | None = None,
        safe_code: ErrorCode | None = None,
    ) -> None:
        super().__init__(message)
        self.retryable = retryable
        self.failure_code = failure_code
        self.safe_code = safe_code


type ReceiptRow = RowMapping | Mapping[str, Any]


@dataclass(frozen=True, slots=True)
class EvidenceManifestAuthorization:
    """The durable manifest acknowledgement plus a newly minted short-lived PUT grant."""

    acknowledgement: ContractEnvelope[EvidenceManifestAcknowledgement]
    upload_grant: PresignedObjectGrant


@dataclass(frozen=True, slots=True)
class _Manifest:
    evidence_id: str
    event_id: str
    camera_id: str
    agent_installation_id: str
    object_key: str
    media_type: str
    expected_byte_size: int
    expected_sha256: str
    verification_state: str
    object_version_id: str | None
    verification_failure_code: str | None

    def object_spec(self) -> StoredObjectSpec:
        return StoredObjectSpec(
            evidence_id=self.evidence_id,
            object_key=self.object_key,
            media_type=self.media_type,
            expected_byte_size=self.expected_byte_size,
            expected_sha256_base64=base64.b64encode(
                bytes.fromhex(self.expected_sha256)
            ).decode("ascii"),
        )


class EvidenceObjectDeliveryService:
    """Authorize immutable manifests and verify exact uploaded S3 object versions."""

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
        self._now = now or (lambda: datetime.now(UTC))

    def authorize_manifest(
        self,
        *,
        certificate_principal: str,
        request: ContractEnvelope[EvidenceManifest],
        mqtt_topic: str | None = None,
    ) -> EvidenceManifestAuthorization:
        """Commit one manifest effect, then issue a fresh bounded upload grant."""

        self._validate_request(request, EvidenceManifest, "evidence.manifest")
        decision = self._authenticator.authenticate(
            certificate_principal=certificate_principal,
            envelope=request,
            mqtt_topic=mqtt_topic,
        )
        try:
            manifest, receipt = self._persist_manifest(decision.scope, request)
        except RepositoryConflictError as exc:
            raise EvidenceDeliveryError(
                "evidence manifest conflicts", safe_code=ErrorCode.CONFLICT
            ) from exc
        response = self._manifest_response(decision.scope, request, receipt)
        # A signed URL is intentionally not persisted in the receipt.  An exact
        # manifest retry obtains a fresh grant for the same immutable object.
        return EvidenceManifestAuthorization(
            acknowledgement=response,
            upload_grant=self._objects.presign_upload(manifest.object_spec()),
        )

    def complete_upload(
        self,
        *,
        certificate_principal: str,
        request: ContractEnvelope[EvidenceUploadCompletion],
        mqtt_topic: str | None = None,
    ) -> ContractEnvelope[EvidenceUploadCompletionAcknowledgement]:
        """Verify one declared version and atomically commit its result."""

        self._validate_request(request, EvidenceUploadCompletion, "evidence.upload_completion")
        decision = self._authenticator.authenticate(
            certificate_principal=certificate_principal,
            envelope=request,
            mqtt_topic=mqtt_topic,
        )
        manifest = self._find_manifest(decision.scope, request.payload.evidence_id)
        existing = self._find_receipt(decision.scope, request, request.payload.evidence_id)
        if existing is not None:
            return self._completion_response_or_raise(decision.scope, request, existing)
        if manifest.verification_state == "FAILED":
            raise EvidenceDeliveryError(
                "evidence verification failed",
                failure_code=manifest.verification_failure_code,
                safe_code=ErrorCode.INTEGRITY_CONFLICT,
            )
        if manifest.verification_state == "VERIFIED":
            raise EvidenceDeliveryError(
                "evidence upload conflicts", safe_code=ErrorCode.CONFLICT
            )
        version_id = self._validate_version_id(request.payload.object_version_id)
        try:
            metadata = self._objects.inspect_version(manifest.object_spec(), version_id)
            self._validate_uploaded_object(manifest, metadata, expected_version=version_id)
        except ObjectStorageNotFoundError as exc:
            # A partial or not-yet-visible upload remains pending and retryable.
            raise EvidenceDeliveryError(
                "evidence object is not available",
                retryable=True,
                safe_code=ErrorCode.SERVICE_UNAVAILABLE,
            ) from exc
        except ObjectStorageUnavailable as exc:
            raise EvidenceDeliveryError(
                "evidence object storage is unavailable",
                retryable=True,
                safe_code=ErrorCode.SERVICE_UNAVAILABLE,
            ) from exc
        except EvidenceVerificationError as exc:
            try:
                receipt = self._commit_completion_failure(
                    decision.scope,
                    request,
                    camera_id=manifest.camera_id,
                    failure_code=exc.failure.value,
                )
            except RepositoryConflictError as conflict:
                raise EvidenceDeliveryError(
                    "evidence upload conflicts", safe_code=ErrorCode.CONFLICT
                ) from conflict
            return self._completion_response_or_raise(decision.scope, request, receipt)
        try:
            receipt = self._commit_completion_success(
                decision.scope, request, camera_id=manifest.camera_id, version_id=version_id
            )
        except RepositoryConflictError as exc:
            raise EvidenceDeliveryError(
                "evidence upload conflicts", safe_code=ErrorCode.CONFLICT
            ) from exc
        return self._completion_response_or_raise(decision.scope, request, receipt)

    def reconcile_upload(
        self,
        *,
        certificate_principal: str,
        request: ContractEnvelope[EvidenceManifest],
        mqtt_topic: str | None = None,
    ) -> str | None:
        """Resolve an ambiguous PUT without issuing another upload or receipt."""

        self._validate_request(request, EvidenceManifest, "evidence.manifest")
        decision = self._authenticator.authenticate(
            certificate_principal=certificate_principal,
            envelope=request,
            mqtt_topic=mqtt_topic,
        )
        outbox_item_id = require_identity(
            request.operation.identity, IdentityKind.OUTBOX_ITEM
        )
        with self._transaction(decision.scope) as transaction:
            receipt = self._locked_receipt(transaction, outbox_item_id)
            if receipt is None:
                raise EvidenceDeliveryError(
                    "evidence manifest is unavailable", safe_code=ErrorCode.CONFLICT
                )
            self._require_matching_receipt(
                decision.scope,
                request,
                request.payload,
                receipt,
                "EVIDENCE_MANIFEST",
            )
            manifest = self._manifest_by_id(transaction, request.payload.evidence_id)
            if manifest is None or not self._matches_manifest_scope(decision.scope, manifest):
                raise EvidenceDeliveryError(
                    "evidence manifest is unavailable", safe_code=ErrorCode.CONFLICT
                )
        if manifest.verification_state == "VERIFIED":
            if manifest.object_version_id is None:
                raise EvidenceDeliveryError("evidence verification is unavailable")
            return manifest.object_version_id
        if manifest.verification_state == "FAILED":
            raise EvidenceDeliveryError(
                "evidence verification failed",
                failure_code=manifest.verification_failure_code,
                safe_code=ErrorCode.INTEGRITY_CONFLICT,
            )
        try:
            return self._objects.find_matching_version(manifest.object_spec())
        except ObjectStorageUnavailable as exc:
            raise EvidenceDeliveryError(
                "evidence object storage is unavailable",
                retryable=True,
                safe_code=ErrorCode.SERVICE_UNAVAILABLE,
            ) from exc

    def _validate_request[PayloadT: EvidenceManifest | EvidenceUploadCompletion](
        self,
        request: ContractEnvelope[PayloadT],
        payload_type: type[PayloadT],
        contract_name: str,
    ) -> None:
        if not isinstance(request.payload, payload_type):
            raise TypeError("evidence delivery requires its typed request")
        definition = TRUST_CONTRACT_CATALOGUE.definition(contract_name)
        if definition is None:
            raise EvidenceDeliveryError("evidence delivery contract is not registered")
        try:
            validate_envelope_policy(
                request,
                definition,
                expected_direction=ContractDirection.EDGE_TO_CLOUD,
                expected_payload_type=payload_type,
            )
            if (
                require_identity(request.operation.identity, IdentityKind.OUTBOX_ITEM)
                != request.payload.outbox_item_id
            ):
                raise ValueError("evidence operation identity does not match its outbox item")
        except (TypeError, ValueError) as exc:
            raise EvidenceDeliveryError("evidence delivery request is invalid") from exc

    def _persist_manifest(
        self,
        scope: AgentInstallationScope,
        request: ContractEnvelope[EvidenceManifest],
    ) -> tuple[_Manifest, ReceiptRow]:
        payload = request.payload
        outbox_item_id = require_identity(request.operation.identity, IdentityKind.OUTBOX_ITEM)
        received_at = require_utc_datetime(self._now())
        with self._transaction(scope) as transaction:
            inserted = self._register_idempotency(transaction, scope, request, payload.camera_id)
            if not inserted:
                receipt = self._locked_receipt(transaction, outbox_item_id)
                if receipt is None:
                    # P1-021 may have committed its generic receipt immediately
                    # before a process interruption.  The feature transaction is
                    # still allowed to perform its idempotent effect.
                    manifest = self._manifest_by_id(transaction, payload.evidence_id)
                    if manifest is not None:
                        raise RepositoryConflictError("evidence manifest conflicts")
                else:
                    self._require_matching_receipt(scope, request, payload, receipt, "EVIDENCE_MANIFEST")
                    manifest = self._manifest_by_id(transaction, payload.evidence_id)
                    if manifest is None:
                        raise RepositoryConflictError("evidence manifest receipt is unavailable")
                    self._require_authorizable_event(
                        transaction,
                        scope,
                        payload,
                    )
                    return manifest, receipt

            event = self._require_authorizable_event(transaction, scope, payload)
            if self._manifest_by_id(transaction, payload.evidence_id) is not None:
                raise RepositoryConflictError("evidence identity conflicts")
            transaction._execute(
                pg_insert(retention_policies)
                .values(organization_id=scope.organization_id)
                .on_conflict_do_nothing(index_elements=[retention_policies.c.organization_id])
            )
            object_key = (
                f"evidence/v1/{scope.organization_id}/{scope.facility_id}/"
                f"{payload.camera_id}/{payload.evidence_id}"
            )
            row = transaction._execute(
                sa.insert(evidence_manifests)
                .values(
                    evidence_id=payload.evidence_id,
                    organization_id=scope.organization_id,
                    facility_id=scope.facility_id,
                    camera_id=payload.camera_id,
                    event_id=payload.event_id,
                    agent_installation_id=scope.agent_installation_id,
                    processing_run_id=payload.processing_run_id,
                    configuration_bundle_id=payload.configuration_bundle_id,
                    configuration_content_digest=payload.configuration_content_digest,
                    source_asset_id=payload.source_asset_id,
                    stream_session_id=payload.stream_session_id,
                    artifact_version=payload.artifact_version,
                    capture_status=payload.capture_status.value,
                    capture_end_reason=payload.capture_end_reason,
                    media_started_at=payload.media_started_at,
                    media_ended_at=payload.media_ended_at,
                    object_kind=payload.object_kind.value,
                    object_key=object_key,
                    media_type=payload.media_type,
                    expected_byte_size=payload.byte_size,
                    expected_sha256=payload.sha256,
                    object_retain_until=received_at + timedelta(days=30),
                    metadata_retain_until=self._add_twelve_months(received_at),
                    created_at=received_at,
                    updated_at=received_at,
                )
                .returning(evidence_manifests)
            ).mappings().one()
            self._persist_live_provenance(transaction, scope, payload, event, received_at)
            transaction._execute(
                sa.insert(evidence_delivery_receipts).values(
                    outbox_item_id=outbox_item_id,
                    organization_id=scope.organization_id,
                    facility_id=scope.facility_id,
                    site_agent_id=scope.site_agent_id,
                    agent_installation_id=scope.agent_installation_id,
                    camera_id=payload.camera_id,
                    event_id=payload.event_id,
                    evidence_id=payload.evidence_id,
                    operation_kind="EVIDENCE_MANIFEST",
                    payload_digest=request.payload_digest,
                    verification_state="PENDING",
                    acknowledged_at=received_at,
                )
            )
            receipt = self._locked_receipt(transaction, outbox_item_id)
            if receipt is None:
                raise RepositoryConflictError("evidence manifest receipt is unavailable")
            return self._manifest(row), receipt

    def _require_authorizable_event(
        self,
        transaction: CloudRepositoryTransaction,
        scope: AgentInstallationScope,
        payload: EvidenceManifest,
    ) -> ReceiptRow:
        event = self._locked_event(transaction, payload.event_id)
        if event is None or not self._matches_event(scope, payload, event):
            raise RepositoryConflictError("evidence event scope conflicts")
        evidence_status = str(event["evidence_status"])
        if evidence_status not in {"AWAITING_EVIDENCE", "FAILED"}:
            raise RepositoryConflictError("evidence event is already verified")
        if evidence_status == "FAILED" and event["evidence_failure_code"] is not None:
            # An edge-declared failure with a bounded reason is terminal:
            # issuing a later upload grant would contradict that durable
            # outcome.  FAILED rows without a reason predate P2-028 and
            # retain their existing verification-retry compatibility.
            raise RepositoryConflictError("evidence event has a terminal failure")
        return event

    @staticmethod
    def _persist_live_provenance(
        transaction: CloudRepositoryTransaction,
        scope: AgentInstallationScope,
        payload: EvidenceManifest,
        event: ReceiptRow,
        received_at: datetime,
    ) -> None:
        provenance = payload.live_provenance
        existing = transaction._execute(
            sa.select(live_event_evidence_provenance)
            .where(live_event_evidence_provenance.c.event_id == payload.event_id)
            .with_for_update()
        ).mappings().one_or_none()
        if provenance is None:
            if existing is not None:
                raise RepositoryConflictError("live evidence provenance conflicts")
            return
        if existing is None:
            raise RepositoryConflictError("live evidence provenance conflicts")
        if (
            provenance.evidence_id != payload.evidence_id
            or payload.object_kind is not EvidenceObjectKind.EVENT_CLIP
            or payload.configuration_bundle_id is not None
            or payload.configuration_content_digest is not None
            or payload.source_asset_id is not None
            or payload.stream_session_id != provenance.stream_session_id
            or str(event["stream_session_id"]) != provenance.stream_session_id
            or event["configuration_bundle_id"] is not None
            or event["configuration_content_digest"] is not None
        ):
            raise RepositoryConflictError("live evidence provenance conflicts")
        values: dict[str, object] = {
            "event_id": payload.event_id,
            "evidence_id": payload.evidence_id,
            "organization_id": scope.organization_id,
            "facility_id": scope.facility_id,
            "site_agent_id": scope.site_agent_id,
            "agent_installation_id": scope.agent_installation_id,
            "camera_id": payload.camera_id,
            "processing_run_id": payload.processing_run_id,
            "stream_session_id": provenance.stream_session_id,
            "configuration_bundle_id": provenance.configuration_bundle_id,
            "configuration_content_digest": provenance.configuration_content_digest,
            "semantic_digest": provenance.semantic_digest,
            "confirmation_operation_id": provenance.confirmation_operation_id,
            "occurrence_id": provenance.occurrence_id,
            "procedure_id": provenance.procedure_id,
            "procedure_version": provenance.procedure_version,
            "procedure_hash": provenance.procedure_hash,
            "location_profile_id": provenance.location_profile_id,
            "location_profile_version": provenance.location_profile_version,
            "location_profile_hash": provenance.location_profile_hash,
            "model_id": provenance.model_id,
            "model_version": provenance.model_version,
            "pipeline_id": provenance.pipeline_id,
            "pipeline_version": provenance.pipeline_version,
            "template_id": provenance.template_id,
            "zone_id": provenance.zone_id,
            "entity_category": provenance.entity_category,
            "rule_text": provenance.rule_text,
            "severity": provenance.severity,
            "created_at": received_at,
            "schema_version": 1,
        }
        if any(existing[key] != value for key, value in values.items() if key != "created_at"):
            raise RepositoryConflictError("live evidence provenance conflicts")

    def _commit_completion_success(
        self,
        scope: AgentInstallationScope,
        request: ContractEnvelope[EvidenceUploadCompletion],
        *,
        camera_id: str,
        version_id: str,
    ) -> ReceiptRow:
        return self._commit_completion(
            scope, request, camera_id=camera_id, version_id=version_id, failure_code=None
        )

    def _commit_completion_failure(
        self,
        scope: AgentInstallationScope,
        request: ContractEnvelope[EvidenceUploadCompletion],
        *,
        camera_id: str,
        failure_code: str,
    ) -> ReceiptRow:
        return self._commit_completion(
            scope, request, camera_id=camera_id, version_id=None, failure_code=failure_code
        )

    def _commit_completion(
        self,
        scope: AgentInstallationScope,
        request: ContractEnvelope[EvidenceUploadCompletion],
        *,
        camera_id: str,
        version_id: str | None,
        failure_code: str | None,
    ) -> ReceiptRow:
        payload = request.payload
        outbox_item_id = require_identity(request.operation.identity, IdentityKind.OUTBOX_ITEM)
        received_at = require_utc_datetime(self._now())
        with self._transaction(scope) as transaction:
            inserted = self._register_idempotency(transaction, scope, request, camera_id)
            if not inserted:
                receipt = self._locked_receipt(transaction, outbox_item_id)
                if receipt is not None:
                    self._require_matching_receipt(
                        scope, request, payload, receipt, "EVIDENCE_UPLOAD_COMPLETION"
                    )
                    return receipt
            manifest = self._manifest_by_id(transaction, payload.evidence_id, lock=True)
            if manifest is None or not self._matches_manifest_scope(scope, manifest):
                raise RepositoryConflictError("evidence upload conflicts")
            if manifest.verification_state != "PENDING":
                raise RepositoryConflictError("evidence upload conflicts")
            state = "VERIFIED" if version_id is not None else "FAILED"
            updated = transaction._execute(
                sa.update(evidence_manifests)
                .where(
                    evidence_manifests.c.evidence_id == payload.evidence_id,
                    evidence_manifests.c.verification_state == "PENDING",
                )
                .values(
                    verification_state=state,
                    object_version_id=version_id,
                    verified_at=received_at if version_id is not None else None,
                    verification_failed_at=received_at if failure_code is not None else None,
                    verification_failure_code=failure_code,
                    updated_at=received_at,
                )
                .returning(evidence_manifests.c.event_id)
            ).scalar_one_or_none()
            if updated is None:
                raise RepositoryConflictError("evidence upload conflicts")
            event_updated = transaction._execute(
                sa.update(event_lifecycle_events)
                .where(
                    event_lifecycle_events.c.event_id == str(updated),
                    event_lifecycle_events.c.evidence_failure_code.is_(None),
                )
                .values(evidence_status=state, updated_at=sa.func.clock_timestamp())
                .returning(event_lifecycle_events.c.event_id)
            ).scalar_one_or_none()
            if event_updated is None:
                # This also protects completion of a manifest created before
                # the terminal-failure authorization guard was deployed.  The
                # surrounding transaction rolls back the manifest transition.
                raise RepositoryConflictError("evidence event has a terminal failure")
            transaction._execute(
                sa.insert(evidence_delivery_receipts).values(
                    outbox_item_id=outbox_item_id,
                    organization_id=scope.organization_id,
                    facility_id=scope.facility_id,
                    site_agent_id=scope.site_agent_id,
                    agent_installation_id=scope.agent_installation_id,
                    camera_id=manifest.camera_id,
                    event_id=manifest.event_id,
                    evidence_id=manifest.evidence_id,
                    operation_kind="EVIDENCE_UPLOAD_COMPLETION",
                    payload_digest=request.payload_digest,
                    verification_state=state,
                    object_version_id=version_id,
                    failure_code=failure_code,
                    acknowledged_at=received_at,
                )
            )
            receipt = self._locked_receipt(transaction, outbox_item_id)
            if receipt is None:
                raise RepositoryConflictError("evidence upload receipt is unavailable")
            return receipt

    def _find_manifest(self, scope: AgentInstallationScope, evidence_id: str) -> _Manifest:
        with self._transaction(scope) as transaction:
            manifest = self._manifest_by_id(transaction, evidence_id)
            if manifest is None or not self._matches_manifest_scope(scope, manifest):
                raise EvidenceDeliveryError(
                    "evidence upload conflicts", safe_code=ErrorCode.CONFLICT
                )
            return manifest

    def _find_receipt(
        self,
        scope: AgentInstallationScope,
        request: ContractEnvelope[EvidenceUploadCompletion],
        evidence_id: str,
    ) -> ReceiptRow | None:
        outbox_item_id = require_identity(request.operation.identity, IdentityKind.OUTBOX_ITEM)
        with self._transaction(scope) as transaction:
            receipt = self._locked_receipt(transaction, outbox_item_id)
            if receipt is not None:
                self._require_matching_receipt(
                    scope, request, request.payload, receipt, "EVIDENCE_UPLOAD_COMPLETION"
                )
                if str(receipt["evidence_id"]) != evidence_id:
                    raise EvidenceDeliveryError(
                        "evidence upload conflicts", safe_code=ErrorCode.CONFLICT
                    )
            return receipt

    def _transaction(self, scope: AgentInstallationScope) -> AbstractContextManager[CloudRepositoryTransaction]:
        return self._store.transaction(
            FacilityScope(organization_id=scope.organization_id, facility_id=scope.facility_id)
        )

    @staticmethod
    def _manifest(row: ReceiptRow) -> _Manifest:
        return _Manifest(
            evidence_id=str(row["evidence_id"]),
            event_id=str(row["event_id"]),
            camera_id=str(row["camera_id"]),
            agent_installation_id=str(row["agent_installation_id"]),
            object_key=str(row["object_key"]),
            media_type=str(row["media_type"]),
            expected_byte_size=int(row["expected_byte_size"]),
            expected_sha256=str(row["expected_sha256"]),
            verification_state=str(row["verification_state"]),
            object_version_id=(
                str(row["object_version_id"]) if row["object_version_id"] is not None else None
            ),
            verification_failure_code=(
                str(row["verification_failure_code"])
                if row["verification_failure_code"] is not None
                else None
            ),
        )

    def _manifest_by_id(
        self,
        transaction: CloudRepositoryTransaction,
        evidence_id: str,
        *,
        lock: bool = False,
    ) -> _Manifest | None:
        statement = sa.select(evidence_manifests).where(evidence_manifests.c.evidence_id == evidence_id)
        if lock:
            statement = statement.with_for_update()
        row = transaction._execute(statement).mappings().one_or_none()
        return None if row is None else self._manifest(row)

    @staticmethod
    def _locked_event(
        transaction: CloudRepositoryTransaction, event_id: str
    ) -> ReceiptRow | None:
        return (
            transaction._execute(
                sa.select(event_lifecycle_events)
                .where(event_lifecycle_events.c.event_id == event_id)
                .with_for_update()
            )
            .mappings()
            .one_or_none()
        )

    @staticmethod
    def _locked_receipt(
        transaction: CloudRepositoryTransaction, outbox_item_id: str
    ) -> ReceiptRow | None:
        return (
            transaction._execute(
                sa.select(evidence_delivery_receipts)
                .where(evidence_delivery_receipts.c.outbox_item_id == outbox_item_id)
                .with_for_update()
            )
            .mappings()
            .one_or_none()
        )

    def _register_idempotency[PayloadT: EvidenceManifest | EvidenceUploadCompletion](
        self,
        transaction: CloudRepositoryTransaction,
        scope: AgentInstallationScope,
        request: ContractEnvelope[PayloadT],
        camera_id: str | None,
    ) -> bool:
        outbox_item_id = require_identity(request.operation.identity, IdentityKind.OUTBOX_ITEM)
        inserted = transaction._execute(
            pg_insert(idempotency_receipts)
            .values(
                outbox_item_id=outbox_item_id,
                scope_kind="camera" if camera_id is not None else "agent_installation",
                organization_id=scope.organization_id,
                facility_id=scope.facility_id,
                site_agent_id=scope.site_agent_id,
                agent_installation_id=scope.agent_installation_id,
                camera_id=camera_id,
                operation_kind=request.operation.kind,
                operation_schema_version=request.schema_version,
                payload_digest=request.payload_digest,
            )
            .on_conflict_do_nothing(index_elements=[idempotency_receipts.c.outbox_item_id])
            .returning(idempotency_receipts.c.outbox_item_id)
        ).scalar_one_or_none()
        if inserted is not None:
            return True
        existing = transaction._execute(
            sa.select(idempotency_receipts)
            .where(idempotency_receipts.c.outbox_item_id == outbox_item_id)
            .with_for_update()
        ).mappings().one_or_none()
        if existing is None or not self._matches_idempotency(scope, request, existing, camera_id):
            raise RepositoryConflictError("evidence idempotency conflicts")
        return False

    @staticmethod
    def _matches_idempotency[PayloadT: EvidenceManifest | EvidenceUploadCompletion](
        scope: AgentInstallationScope,
        request: ContractEnvelope[PayloadT],
        existing: ReceiptRow,
        camera_id: str | None,
    ) -> bool:
        return (
            str(existing["scope_kind"]) == ("camera" if camera_id is not None else "agent_installation")
            and str(existing["organization_id"]) == scope.organization_id
            and str(existing["facility_id"]) == scope.facility_id
            and str(existing["site_agent_id"]) == scope.site_agent_id
            and str(existing["agent_installation_id"]) == scope.agent_installation_id
            and existing["camera_id"] == camera_id
            and str(existing["operation_kind"]) == request.operation.kind
            and int(existing["operation_schema_version"]) == request.schema_version
            and str(existing["payload_digest"]) == request.payload_digest
        )

    @staticmethod
    def _require_matching_receipt[PayloadT: EvidenceManifest | EvidenceUploadCompletion](
        scope: AgentInstallationScope,
        request: ContractEnvelope[PayloadT],
        payload: PayloadT,
        receipt: ReceiptRow,
        operation_kind: str,
    ) -> None:
        camera_id = payload.camera_id if isinstance(payload, EvidenceManifest) else str(receipt["camera_id"])
        if (
            str(receipt["organization_id"]) != scope.organization_id
            or str(receipt["facility_id"]) != scope.facility_id
            or str(receipt["site_agent_id"]) != scope.site_agent_id
            or str(receipt["agent_installation_id"]) != scope.agent_installation_id
            or str(receipt["camera_id"]) != camera_id
            or str(receipt["evidence_id"]) != payload.evidence_id
            or str(receipt["operation_kind"]) != operation_kind
            or str(receipt["payload_digest"]) != request.payload_digest
        ):
            raise RepositoryConflictError("evidence receipt conflicts")

    @staticmethod
    def _matches_event(
        scope: AgentInstallationScope, payload: EvidenceManifest, event: ReceiptRow
    ) -> bool:
        return (
            str(event["organization_id"]) == scope.organization_id
            and str(event["facility_id"]) == scope.facility_id
            and str(event["site_agent_id"]) == scope.site_agent_id
            and str(event["agent_installation_id"]) == scope.agent_installation_id
            and str(event["camera_id"]) == payload.camera_id
            and str(event["processing_run_id"]) == payload.processing_run_id
            and event["configuration_bundle_id"] == payload.configuration_bundle_id
            and event["configuration_content_digest"] == payload.configuration_content_digest
            and event["source_asset_id"] == payload.source_asset_id
            and event["stream_session_id"] == payload.stream_session_id
        )

    @staticmethod
    def _matches_manifest_scope(scope: AgentInstallationScope, manifest: _Manifest) -> bool:
        # The query is performed inside the caller's authoritative facility
        # transaction; installation ownership remains explicitly checked by the
        # receipt/manifest write paths and database foreign keys.
        return manifest.agent_installation_id == scope.agent_installation_id

    @staticmethod
    def _validate_version_id(value: str) -> str:
        if (
            type(value) is not str
            or not 1 <= len(value) <= 1024
            or any(ord(character) < 32 or ord(character) == 127 for character in value)
        ):
            raise EvidenceDeliveryError("evidence object version is invalid")
        return value

    def _validate_uploaded_object(
        self, manifest: _Manifest, metadata: StoredObjectMetadata, *, expected_version: str
    ) -> None:
        expected_checksum = manifest.object_spec().expected_sha256_base64
        if metadata.version_id != expected_version:
            raise EvidenceVerificationError(EvidenceVerificationFailure.VERSION_MISMATCH)
        if metadata.content_length != manifest.expected_byte_size:
            raise EvidenceVerificationError(EvidenceVerificationFailure.BYTE_SIZE_MISMATCH)
        if metadata.content_type != manifest.media_type:
            raise EvidenceVerificationError(EvidenceVerificationFailure.MEDIA_TYPE_MISMATCH)
        if metadata.checksum_sha256_base64 != expected_checksum:
            raise EvidenceVerificationError(EvidenceVerificationFailure.CHECKSUM_MISMATCH)
        if dict(metadata.metadata) != {
            "evidence-id": manifest.evidence_id,
            "expected-byte-size": str(manifest.expected_byte_size),
            "sha256": expected_checksum,
        }:
            raise EvidenceVerificationError(EvidenceVerificationFailure.METADATA_MISMATCH)
        if (
            metadata.server_side_encryption != "aws:kms"
            or metadata.kms_key_id != self._objects.kms_key_arn
        ):
            raise EvidenceVerificationError(EvidenceVerificationFailure.ENCRYPTION_MISMATCH)

    def _manifest_response(
        self,
        scope: AgentInstallationScope,
        request: ContractEnvelope[EvidenceManifest],
        receipt: ReceiptRow,
    ) -> ContractEnvelope[EvidenceManifestAcknowledgement]:
        definition = TRUST_CONTRACT_CATALOGUE.definition("evidence.manifest_result")
        if definition is None:
            raise EvidenceDeliveryError("evidence manifest result contract is not registered")
        return ContractEnvelope[EvidenceManifestAcknowledgement].create(
            contract_name=definition.contract_name,
            schema_version=definition.current_version,
            operation=OperationReference(
                kind=definition.operation_kind, identity=new_identity(IdentityKind.OPERATION)
            ),
            scope=scope,
            payload=EvidenceManifestAcknowledgement(
                request_message_id=request.message_id,
                outbox_item_id=str(receipt["outbox_item_id"]),
                evidence_id=str(receipt["evidence_id"]),
                event_id=str(receipt["event_id"]),
            ),
            produced_at=require_utc_datetime(self._now()),
        )

    def _completion_response_or_raise(
        self,
        scope: AgentInstallationScope,
        request: ContractEnvelope[EvidenceUploadCompletion],
        receipt: ReceiptRow,
    ) -> ContractEnvelope[EvidenceUploadCompletionAcknowledgement]:
        if str(receipt["verification_state"]) == "FAILED":
            raise EvidenceDeliveryError(
                "evidence verification failed",
                failure_code=str(receipt["failure_code"]),
                safe_code=ErrorCode.INTEGRITY_CONFLICT,
            )
        definition = TRUST_CONTRACT_CATALOGUE.definition("evidence.upload_completion_result")
        if definition is None:
            raise EvidenceDeliveryError("evidence completion result contract is not registered")
        return ContractEnvelope[EvidenceUploadCompletionAcknowledgement].create(
            contract_name=definition.contract_name,
            schema_version=definition.current_version,
            operation=OperationReference(
                kind=definition.operation_kind, identity=new_identity(IdentityKind.OPERATION)
            ),
            scope=scope,
            payload=EvidenceUploadCompletionAcknowledgement(
                request_message_id=request.message_id,
                outbox_item_id=str(receipt["outbox_item_id"]),
                evidence_id=str(receipt["evidence_id"]),
                event_id=str(receipt["event_id"]),
                object_version_id=str(receipt["object_version_id"]),
            ),
            produced_at=require_utc_datetime(self._now()),
        )

    def _aware_now(self) -> datetime:
        return require_utc_datetime(self._now()).astimezone(UTC)

    @staticmethod
    def _add_twelve_months(value: datetime) -> datetime:
        try:
            return value.replace(year=value.year + 1)
        except ValueError:
            return value.replace(year=value.year + 1, day=28)


__all__ = [
    "EvidenceDeliveryError",
    "EvidenceManifestAuthorization",
    "EvidenceObjectDeliveryService",
]
