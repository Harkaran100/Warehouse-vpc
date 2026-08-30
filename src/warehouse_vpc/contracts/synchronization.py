"""Versioned immutable event and evidence synchronization contracts."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import Field, model_validator

from warehouse_vpc.contracts.envelope import Sha256Digest
from warehouse_vpc.contracts.identity import (
    CameraId,
    ConfigurationBundleId,
    EventId,
    EvidenceId,
    MessageId,
    OccurrenceId,
    OperationId,
    OutboxItemId,
    ProcessingRunId,
    SourceAssetId,
    StreamSessionId,
)
from warehouse_vpc.contracts.model import ContractModel
from warehouse_vpc.contracts.timestamps import UtcDateTime
from warehouse_vpc.contracts.trust import AuthenticatedAgentRequest


class EvidenceObjectKind(StrEnum):
    """The only byte-bearing evidence kinds allowed in Phase 1."""

    EVENT_CLIP = "EVENT_CLIP"
    SETUP_SNAPSHOT = "SETUP_SNAPSHOT"


class EvidenceCaptureStatus(StrEnum):
    """Final capture outcomes eligible for immutable evidence delivery."""

    COMPLETE = "COMPLETE"
    TRUNCATED = "TRUNCATED"


class LiveEvidenceFailureCode(StrEnum):
    """Bounded, non-sensitive reasons a live candidate has no evidence object."""

    GAP_BOUNDARY = "GAP_BOUNDARY"
    DISK_RESERVE_LOW = "DISK_RESERVE_LOW"
    INSUFFICIENT_FRAMES = "INSUFFICIENT_FRAMES"
    ENCODER_FAILED = "ENCODER_FAILED"
    ARTIFACT_INVALID = "ARTIFACT_INVALID"
    RECOVERY_FAILED = "RECOVERY_FAILED"


class LiveEventProvenance(ContractModel):
    """Immutable Phase 2 facts attached to one stream-derived event.

    This deliberately carries identities and bounded semantic labels only.  It
    is shared by the existing event and evidence contracts rather than adding a
    second live upload protocol.
    """

    occurrence_id: OccurrenceId
    evidence_id: EvidenceId
    stream_session_id: StreamSessionId
    configuration_bundle_id: ConfigurationBundleId
    configuration_content_digest: Sha256Digest
    semantic_digest: Sha256Digest
    confirmation_operation_id: OperationId
    procedure_id: str = Field(min_length=1, max_length=128)
    procedure_version: int = Field(ge=1)
    procedure_hash: Sha256Digest
    location_profile_id: str = Field(min_length=1, max_length=128)
    location_profile_version: int = Field(ge=1)
    location_profile_hash: Sha256Digest
    model_id: str = Field(min_length=1, max_length=128)
    model_version: str = Field(min_length=1, max_length=128)
    pipeline_id: str = Field(min_length=1, max_length=128)
    pipeline_version: str = Field(min_length=1, max_length=128)
    template_id: str = Field(min_length=1, max_length=128)
    zone_id: str = Field(min_length=1, max_length=128)
    entity_category: str = Field(min_length=1, max_length=128)
    rule_text: str = Field(min_length=1, max_length=2000)
    severity: str = Field(min_length=1, max_length=64)


class EventLifecycle(AuthenticatedAgentRequest):
    """One immutable snapshot of an event's monotonically advancing lifecycle."""

    request_kind: Literal["event_lifecycle"] = "event_lifecycle"
    outbox_item_id: OutboxItemId
    event_id: EventId
    camera_id: CameraId
    processing_run_id: ProcessingRunId
    configuration_bundle_id: ConfigurationBundleId | None = None
    configuration_content_digest: Sha256Digest | None = None
    source_asset_id: SourceAssetId | None = None
    stream_session_id: StreamSessionId | None = None
    lifecycle_status: Literal["OPEN", "RESOLVED", "OBSERVATION_LOST"]
    transition_version: int = Field(ge=1)
    status_at: UtcDateTime
    occurred_at: UtcDateTime
    live_provenance: LiveEventProvenance | None = None
    evidence_status: Literal["AWAITING_EVIDENCE", "FAILED"] = "AWAITING_EVIDENCE"
    evidence_failure_code: LiveEvidenceFailureCode | None = None

    @model_validator(mode="after")
    def _validate_source_identity(self) -> EventLifecycle:
        if (self.source_asset_id is None) == (self.stream_session_id is None):
            raise ValueError("event lifecycle requires exactly one source or stream identity")
        if (self.configuration_bundle_id is None) != (self.configuration_content_digest is None):
            raise ValueError("configuration identity must contain both ID and digest or neither")
        if self.live_provenance is not None and self.stream_session_id is None:
            raise ValueError("live provenance requires a stream session")
        if self.evidence_status == "FAILED":
            if self.live_provenance is None or self.evidence_failure_code is None:
                raise ValueError("failed live evidence requires provenance and a bounded reason")
        elif self.evidence_failure_code is not None:
            raise ValueError("an awaiting event cannot carry an evidence failure reason")
        return self


class EventLifecycleAcknowledgement(ContractModel):
    """Cloud's durable receipt for one accepted event lifecycle outbox effect."""

    request_message_id: MessageId
    outbox_item_id: OutboxItemId
    event_id: EventId
    transition_version: int = Field(ge=1)
    lifecycle_status: Literal["OPEN", "RESOLVED", "OBSERVATION_LOST"]
    evidence_status: Literal["AWAITING_EVIDENCE", "VERIFIED", "FAILED"] = "AWAITING_EVIDENCE"
    evidence_failure_code: LiveEvidenceFailureCode | None = None
    status: Literal["ACCEPTED"] = "ACCEPTED"

    @model_validator(mode="after")
    def _validate_evidence_outcome(self) -> EventLifecycleAcknowledgement:
        if self.evidence_failure_code is not None and self.evidence_status != "FAILED":
            raise ValueError("an evidence failure reason requires failed evidence")
        return self


class EvidenceManifest(AuthenticatedAgentRequest):
    """Traceable immutable metadata for one evidence object version."""

    request_kind: Literal["evidence_manifest"] = "evidence_manifest"
    outbox_item_id: OutboxItemId
    evidence_id: EvidenceId
    event_id: EventId
    camera_id: CameraId
    processing_run_id: ProcessingRunId
    configuration_bundle_id: ConfigurationBundleId | None = None
    configuration_content_digest: Sha256Digest | None = None
    source_asset_id: SourceAssetId | None = None
    stream_session_id: StreamSessionId | None = None
    artifact_version: int = Field(ge=1)
    object_kind: EvidenceObjectKind
    media_type: str = Field(min_length=1, max_length=64)
    byte_size: int = Field(ge=1)
    sha256: Sha256Digest
    capture_status: EvidenceCaptureStatus
    capture_end_reason: str | None = Field(default=None, min_length=1, max_length=64)
    media_started_at: UtcDateTime | None = None
    media_ended_at: UtcDateTime | None = None
    live_provenance: LiveEventProvenance | None = None

    @model_validator(mode="after")
    def _validate_immutable_artifact(self) -> EvidenceManifest:
        if (self.source_asset_id is None) == (self.stream_session_id is None):
            raise ValueError("evidence manifest requires exactly one source or stream identity")
        if (self.configuration_bundle_id is None) != (self.configuration_content_digest is None):
            raise ValueError("configuration identity must contain both ID and digest or neither")
        if self.live_provenance is not None and self.stream_session_id is None:
            raise ValueError("live provenance requires a stream session")
        if self.object_kind is EvidenceObjectKind.EVENT_CLIP:
            if self.media_type != "video/mp4" or self.byte_size > 262_144_000:
                raise ValueError("event clips must be bounded video/mp4 evidence")
        elif self.media_type not in {"image/jpeg", "image/png"} or self.byte_size > 20_971_520:
            raise ValueError("setup snapshots must be bounded JPEG or PNG evidence")
        if (self.media_started_at is None) != (self.media_ended_at is None):
            raise ValueError("evidence media timing must be complete or absent")
        if (
            self.media_started_at is not None
            and self.media_ended_at is not None
            and self.media_ended_at < self.media_started_at
        ):
            raise ValueError("evidence media end must not precede its start")
        return self


class EvidenceManifestAcknowledgement(ContractModel):
    """Durable metadata acceptance for one authorized evidence upload."""

    request_message_id: MessageId
    outbox_item_id: OutboxItemId
    evidence_id: EvidenceId
    event_id: EventId
    verification_state: Literal["PENDING"] = "PENDING"
    status: Literal["ACCEPTED"] = "ACCEPTED"


class EvidenceUploadCompletion(AuthenticatedAgentRequest):
    """A no-byte declaration that one exact immutable object upload completed."""

    request_kind: Literal["evidence_upload_completion"] = "evidence_upload_completion"
    outbox_item_id: OutboxItemId
    evidence_id: EvidenceId
    object_version_id: str = Field(min_length=1, max_length=1024)


class EvidenceUploadCompletionAcknowledgement(ContractModel):
    """Durable confirmation emitted only after exact-object verification."""

    request_message_id: MessageId
    outbox_item_id: OutboxItemId
    evidence_id: EvidenceId
    event_id: EventId
    object_version_id: str = Field(min_length=1, max_length=1024)
    verification_state: Literal["VERIFIED"] = "VERIFIED"
    status: Literal["VERIFIED"] = "VERIFIED"


__all__ = [
    "EventLifecycle",
    "EventLifecycleAcknowledgement",
    "EvidenceCaptureStatus",
    "EvidenceManifest",
    "EvidenceManifestAcknowledgement",
    "EvidenceObjectKind",
    "EvidenceUploadCompletion",
    "EvidenceUploadCompletionAcknowledgement",
    "LiveEventProvenance",
    "LiveEvidenceFailureCode",
]
