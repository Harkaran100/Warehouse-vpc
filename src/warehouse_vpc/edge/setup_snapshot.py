"""One-shot protected setup snapshot capture and verified delivery."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol

from warehouse_vpc.contracts.catalogue import (
    AdvertisedContractSupport,
    AgentCapabilityAdvertisement,
    ContractDirection,
)
from warehouse_vpc.contracts.envelope import ContractEnvelope, OperationReference
from warehouse_vpc.contracts.identity import IdentityKind, new_identity
from warehouse_vpc.contracts.live import (
    LIVE_SHADOW_SCHEMA_VERSION,
    FrameSpace,
    SetupOperationTerminalState,
    SetupSnapshotManifest,
    SetupSnapshotManifestAcknowledgement,
    SetupSnapshotRequest,
    SetupSnapshotResult,
    SetupSnapshotUploadAcknowledgement,
    SetupSnapshotUploadCompletion,
)
from warehouse_vpc.contracts.scope import AgentInstallationScope
from warehouse_vpc.contracts.timestamps import require_utc_datetime
from warehouse_vpc.contracts.trust import TRUST_CONTRACT_CATALOGUE, validate_envelope_policy
from warehouse_vpc.edge.live_source import ProtectedLiveSource
from warehouse_vpc.edge.live_state import LiveEdgeState, LiveSetupSnapshotProgress
from warehouse_vpc.edge.outbox_sync import EvidenceUploadGrant


class SetupSnapshotCaptureError(RuntimeError):
    """The explicit snapshot could not be verified without exposing media detail."""


class SetupSnapshotDeliveryUnavailable(SetupSnapshotCaptureError):
    """Exact durable snapshot delivery is unresolved and must be retried."""


@dataclass(frozen=True, slots=True)
class SetupSnapshotAuthorization:
    acknowledgement: ContractEnvelope[SetupSnapshotManifestAcknowledgement]
    upload_grant: EvidenceUploadGrant


class SetupSnapshotDeliveryTransport(Protocol):
    def authorize(
        self, request: ContractEnvelope[SetupSnapshotManifest]
    ) -> SetupSnapshotAuthorization: ...

    def upload(self, grant: EvidenceUploadGrant, content: bytes) -> str: ...

    def reconcile(self, request: ContractEnvelope[SetupSnapshotManifest]) -> str | None: ...

    def complete(
        self, request: ContractEnvelope[SetupSnapshotUploadCompletion]
    ) -> ContractEnvelope[SetupSnapshotUploadAcknowledgement]: ...


class ProtectedSetupSnapshotCapture:
    """Retain one bounded JPEG durably only until exact verification completes."""

    def __init__(
        self,
        source: ProtectedLiveSource,
        transport: SetupSnapshotDeliveryTransport,
        *,
        now: Callable[[], datetime] | None = None,
        freshness: timedelta = timedelta(minutes=5),
    ) -> None:
        if freshness < timedelta(0) or freshness > timedelta(minutes=10):
            raise ValueError("setup snapshot freshness is invalid")
        self._source = source
        self._transport = transport
        self._now = now or (lambda: datetime.now(UTC))
        self._freshness = freshness

    def capture(
        self,
        request: SetupSnapshotRequest,
        state: LiveEdgeState,
    ) -> SetupSnapshotResult:
        """Capture once, then reconcile and verify the same durable JPEG."""

        progress = state.setup_snapshot_progress(request.operation_id)
        if progress is None:
            snapshot = self._source.capture_setup_snapshot(request)
            content = snapshot.content
            if (
                snapshot.frame_space != request.expected_frame_space
                or not 1 <= len(content) <= 20_971_520
            ):
                raise SetupSnapshotCaptureError("setup snapshot is invalid")
            progress = state.begin_setup_snapshot_progress(
                request.operation_id,
                frame_width=snapshot.frame_space.width,
                frame_height=snapshot.frame_space.height,
                jpeg_content=content,
                manifest_operation_id=new_identity(IdentityKind.OPERATION),
                manifest_correlation_id=new_identity(IdentityKind.CORRELATION),
                completion_operation_id=new_identity(IdentityKind.OPERATION),
                completion_correlation_id=new_identity(IdentityKind.CORRELATION),
            )
        if progress is None:  # Defensive narrowing for alternate state implementations.
            raise SetupSnapshotCaptureError("setup snapshot progress is unavailable")
        if (
            progress.frame_width != request.expected_frame_space.width
            or progress.frame_height != request.expected_frame_space.height
            or progress.byte_size != len(progress.jpeg_content)
            or progress.sha256_digest
            != hashlib.sha256(progress.jpeg_content).hexdigest()
        ):
            raise SetupSnapshotCaptureError("setup snapshot progress is invalid")
        scope = AgentInstallationScope(
            organization_id=request.scope.organization_id,
            facility_id=request.scope.facility_id,
            site_agent_id=request.scope.site_agent_id,
            agent_installation_id=request.scope.agent_installation_id,
        )
        manifest_request = ContractEnvelope[SetupSnapshotManifest].create(
            contract_name="live-shadow.setup-snapshot-manifest",
            schema_version=LIVE_SHADOW_SCHEMA_VERSION,
            operation=OperationReference(
                kind="live_shadow_setup_snapshot_manifest",
                identity=progress.manifest_operation_id,
            ),
            scope=scope,
            payload=SetupSnapshotManifest(
                setup_operation_id=request.operation_id,
                camera_id=request.scope.camera_id,
                frame_space=FrameSpace(
                    width=progress.frame_width,
                    height=progress.frame_height,
                ),
                byte_size=progress.byte_size,
                sha256=progress.sha256_digest,
                correlation_id=progress.manifest_correlation_id,
                advertisement=_advertisement(),
            ),
            produced_at=require_utc_datetime(self._now()),
        )
        authorization: SetupSnapshotAuthorization | None = None
        if progress.evidence_id is None:
            authorization = self._authorize(manifest_request)
            state.record_setup_snapshot_evidence(
                request.operation_id,
                authorization.acknowledgement.payload.evidence_id,
            )
            progress = self._require_progress(state, request.operation_id)

        version_id = progress.object_version_id
        if version_id is None:
            reconciled = self._transport_call(
                lambda: self._transport.reconcile(manifest_request)
            )
            if reconciled is not None:
                state.record_setup_snapshot_version(request.operation_id, reconciled)
            else:
                if authorization is None:
                    authorization = self._authorize(manifest_request)
                if (
                    progress.evidence_id
                    != authorization.acknowledgement.payload.evidence_id
                ):
                    raise SetupSnapshotCaptureError(
                        "setup snapshot authorization is invalid"
                    )
                upload_content = progress.jpeg_content
                uploaded = self._transport_call(
                    lambda: self._transport.upload(
                        authorization.upload_grant,
                        upload_content,
                    )
                )
                if not isinstance(uploaded, str):
                    raise SetupSnapshotCaptureError(
                        "setup snapshot upload is invalid"
                    )
                state.record_setup_snapshot_version(request.operation_id, uploaded)
            progress = self._require_progress(state, request.operation_id)
            version_id = progress.object_version_id
        if progress.evidence_id is None or version_id is None:
            raise SetupSnapshotCaptureError("setup snapshot progress is invalid")
        completion_request = ContractEnvelope[SetupSnapshotUploadCompletion].create(
            contract_name="live-shadow.setup-snapshot-upload-completion",
            schema_version=LIVE_SHADOW_SCHEMA_VERSION,
            operation=OperationReference(
                kind="live_shadow_setup_snapshot_upload_completion",
                identity=progress.completion_operation_id,
            ),
            scope=scope,
            payload=SetupSnapshotUploadCompletion(
                setup_operation_id=request.operation_id,
                evidence_id=progress.evidence_id,
                camera_id=request.scope.camera_id,
                object_version_id=version_id,
                correlation_id=progress.completion_correlation_id,
                advertisement=_advertisement(),
            ),
            produced_at=require_utc_datetime(self._now()),
        )
        completed = self._transport_call(
            lambda: self._transport.complete(completion_request)
        )
        if not isinstance(completed, ContractEnvelope):
            raise SetupSnapshotCaptureError("setup snapshot completion is invalid")
        _validate_completion_acknowledgement(completed, request=completion_request)
        observed_at = require_utc_datetime(self._now())
        if observed_at > request.expires_at:
            raise SetupSnapshotCaptureError("setup snapshot operation expired")
        return SetupSnapshotResult(
            operation_id=request.operation_id,
            scope=request.scope,
            terminal_state=SetupOperationTerminalState.SUCCEEDED,
            observed_at=observed_at,
            fresh_until=min(observed_at + self._freshness, request.expires_at),
            evidence_id=progress.evidence_id,
        )

    def _authorize(
        self,
        request: ContractEnvelope[SetupSnapshotManifest],
    ) -> SetupSnapshotAuthorization:
        authorization = self._transport_call(lambda: self._transport.authorize(request))
        if not isinstance(authorization, SetupSnapshotAuthorization):
            raise SetupSnapshotCaptureError("setup snapshot authorization is invalid")
        acknowledgement = authorization.acknowledgement
        _validate_manifest_acknowledgement(
            acknowledgement,
            request=request,
            setup_operation_id=request.payload.setup_operation_id,
        )
        if (
            authorization.upload_grant.evidence_id
            != acknowledgement.payload.evidence_id
            or authorization.upload_grant.operation != "PUT"
        ):
            raise SetupSnapshotCaptureError("setup snapshot authorization is invalid")
        return authorization

    @staticmethod
    def _require_progress(
        state: LiveEdgeState,
        operation_id: str,
    ) -> LiveSetupSnapshotProgress:
        progress = state.setup_snapshot_progress(operation_id)
        if progress is None:
            raise SetupSnapshotCaptureError("setup snapshot progress is unavailable")
        return progress

    @staticmethod
    def _transport_call[ResultT](operation: Callable[[], ResultT]) -> ResultT:
        try:
            return operation()
        except SetupSnapshotCaptureError:
            raise
        except Exception as exc:  # noqa: BLE001 - transport providers define their own errors.
            if getattr(exc, "retryable", True) is False:
                raise SetupSnapshotCaptureError(
                    "setup snapshot delivery was rejected"
                ) from None
            raise SetupSnapshotDeliveryUnavailable(
                "setup snapshot delivery is unavailable"
            ) from None


def _validate_manifest_acknowledgement(
    acknowledgement: ContractEnvelope[SetupSnapshotManifestAcknowledgement],
    *,
    request: ContractEnvelope[SetupSnapshotManifest],
    setup_operation_id: str,
) -> None:
    definition = TRUST_CONTRACT_CATALOGUE.definition(
        "live-shadow.setup-snapshot-manifest-result"
    )
    if definition is None:
        raise SetupSnapshotCaptureError("setup snapshot contract is unavailable")
    try:
        validate_envelope_policy(
            acknowledgement,
            definition,
            expected_direction=ContractDirection.CLOUD_TO_EDGE,
            expected_payload_type=SetupSnapshotManifestAcknowledgement,
        )
    except (TypeError, ValueError) as exc:
        raise SetupSnapshotCaptureError("setup snapshot authorization is invalid") from exc
    if (
        acknowledgement.scope != request.scope
        or acknowledgement.payload.request_message_id != request.message_id
        or acknowledgement.payload.setup_operation_id != setup_operation_id
    ):
        raise SetupSnapshotCaptureError("setup snapshot authorization is invalid")


def _validate_completion_acknowledgement(
    acknowledgement: ContractEnvelope[SetupSnapshotUploadAcknowledgement],
    *,
    request: ContractEnvelope[SetupSnapshotUploadCompletion],
) -> None:
    definition = TRUST_CONTRACT_CATALOGUE.definition(
        "live-shadow.setup-snapshot-upload-result"
    )
    if definition is None:
        raise SetupSnapshotCaptureError("setup snapshot contract is unavailable")
    try:
        validate_envelope_policy(
            acknowledgement,
            definition,
            expected_direction=ContractDirection.CLOUD_TO_EDGE,
            expected_payload_type=SetupSnapshotUploadAcknowledgement,
        )
    except (TypeError, ValueError) as exc:
        raise SetupSnapshotCaptureError("setup snapshot completion is invalid") from exc
    if (
        acknowledgement.scope != request.scope
        or acknowledgement.payload.request_message_id != request.message_id
        or acknowledgement.payload.setup_operation_id
        != request.payload.setup_operation_id
        or acknowledgement.payload.evidence_id != request.payload.evidence_id
        or acknowledgement.payload.object_version_id
        != request.payload.object_version_id
    ):
        raise SetupSnapshotCaptureError("setup snapshot completion is invalid")


def _advertisement() -> AgentCapabilityAdvertisement:
    return AgentCapabilityAdvertisement(
        agent_software_version="0.2.0",
        supported_contracts=(
            AdvertisedContractSupport(
                contract_name="live-shadow.setup-snapshot-manifest",
                schema_versions=(LIVE_SHADOW_SCHEMA_VERSION,),
            ),
            AdvertisedContractSupport(
                contract_name="live-shadow.setup-snapshot-upload-completion",
                schema_versions=(LIVE_SHADOW_SCHEMA_VERSION,),
            ),
        ),
    )


__all__ = [
    "ProtectedSetupSnapshotCapture",
    "SetupSnapshotAuthorization",
    "SetupSnapshotCaptureError",
    "SetupSnapshotDeliveryTransport",
    "SetupSnapshotDeliveryUnavailable",
]
