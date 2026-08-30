"""Canonical, safe, configuration-only contracts for the Phase 2 live slice.

These models deliberately describe *what may be configured or observed*, not a
camera connection, command channel, storage implementation, or browser API.
In particular, there is no source address, credential material, media byte
payload, filename, or provider-specific field anywhere in this module.
"""

from __future__ import annotations

import math
from enum import StrEnum
from typing import Annotated, Literal, cast

from pydantic import Field, StringConstraints, field_validator, model_validator

from warehouse_vpc.contracts.canonical import JsonValue, canonical_sha256
from warehouse_vpc.contracts.catalogue import (
    AgentCapabilityAdvertisement,
    CapabilityName,
    ContractCatalogue,
    ContractDefinition,
    ContractDirection,
    ContractRepresentation,
)
from warehouse_vpc.contracts.envelope import Sha256Digest
from warehouse_vpc.contracts.errors import SafeContractError
from warehouse_vpc.contracts.identity import (
    CameraId,
    ConfigurationBundleId,
    CredentialId,
    EventId,
    EvidenceId,
    MessageId,
    OperationId,
    OutboxItemId,
    ProcessingRunId,
    StreamSessionId,
)
from warehouse_vpc.contracts.model import ContractModel
from warehouse_vpc.contracts.scope import CameraScope, ScopeKind
from warehouse_vpc.contracts.synchronization import EvidenceObjectKind
from warehouse_vpc.contracts.timestamps import UtcDateTime
from warehouse_vpc.contracts.trust import AuthenticatedAgentRequest
from warehouse_vpc.contracts.versions import SchemaVersion

LIVE_SHADOW_SCHEMA_VERSION = 1

type BoundedIdentifier = Annotated[
    str,
    StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=128),
]
type BoundedVersion = Annotated[int, Field(ge=1, le=(2**31) - 1)]
type PositiveMilliseconds = Annotated[int, Field(ge=1, le=120_000)]


class DesiredLiveState(StrEnum):
    """The only administrator-requested Phase 2 live states."""

    SHADOW = "SHADOW"
    PAUSED = "PAUSED"


class CameraObservedState(StrEnum):
    """A bounded current observation, never a customer-facing health guess."""

    READY = "READY"
    TESTING = "TESTING"
    SETUP_READY = "SETUP_READY"
    SHADOW_STARTING = "SHADOW_STARTING"
    MONITORING = "MONITORING"
    PAUSED = "PAUSED"
    BLOCKED_CONFIGURATION = "BLOCKED_CONFIGURATION"
    AGENT_OFFLINE = "AGENT_OFFLINE"
    SOURCE_AUTHENTICATION_FAILED = "SOURCE_AUTHENTICATION_FAILED"
    SOURCE_DECODE_FAILED = "SOURCE_DECODE_FAILED"
    SOURCE_UNAVAILABLE = "SOURCE_UNAVAILABLE"
    INFERENCE_UNAVAILABLE = "INFERENCE_UNAVAILABLE"
    EVIDENCE_UNAVAILABLE = "EVIDENCE_UNAVAILABLE"
    RUNTIME_UNAVAILABLE = "RUNTIME_UNAVAILABLE"


class CoverageGapReason(StrEnum):
    """Reasons observation is explicitly absent rather than inferred."""

    AGENT_OFFLINE = "AGENT_OFFLINE"
    PAUSED = "PAUSED"
    BLOCKED_CONFIGURATION = "BLOCKED_CONFIGURATION"
    SOURCE_AUTHENTICATION_FAILED = "SOURCE_AUTHENTICATION_FAILED"
    SOURCE_DECODE_FAILED = "SOURCE_DECODE_FAILED"
    SOURCE_UNAVAILABLE = "SOURCE_UNAVAILABLE"
    INFERENCE_UNAVAILABLE = "INFERENCE_UNAVAILABLE"
    EVIDENCE_UNAVAILABLE = "EVIDENCE_UNAVAILABLE"
    RUNTIME_UNAVAILABLE = "RUNTIME_UNAVAILABLE"
    RESOLUTION_CHANGED = "RESOLUTION_CHANGED"
    RECOVERY_RESTART = "RECOVERY_RESTART"


class ClockSafetyCondition(StrEnum):
    """Whether event-time handling is currently safe to treat as trusted."""

    TRUSTED = "TRUSTED"
    UNTRUSTED = "UNTRUSTED"


class SetupOperationTerminalState(StrEnum):
    """Terminal outcomes for one idempotent, serialized setup operation."""

    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    CAMERA_BUSY = "CAMERA_BUSY"
    EXPIRED = "EXPIRED"


class SourceCodec(StrEnum):
    """The single approved first-slice video codec fact."""

    H264 = "H264"


class FrameSpace(ContractModel):
    """Exact decoded pixel coordinates; resolution changes are never scaled."""

    width: int = Field(ge=1, le=8192)
    height: int = Field(ge=1, le=8192)


class CredentialReference(ContractModel):
    """A secret-free reference to the exact credential revision an edge resolves."""

    credential_id: CredentialId
    credential_version: BoundedVersion


class LocationProfileReference(ContractModel):
    """The immutable profile revision and canonical content selected for a camera."""

    location_profile_id: BoundedIdentifier
    camera_id: CameraId
    version: BoundedVersion
    content_hash: Sha256Digest
    frame_space: FrameSpace


class PixelPoint(ContractModel):
    """One finite pixel coordinate in an exact, never-rescaled frame space."""

    x: float
    y: float

    @field_validator("x", "y")
    @classmethod
    def _validate_finite_coordinate(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("polygon coordinates must be finite")
        if value == 0 and math.copysign(1.0, value) < 0:
            raise ValueError("polygon coordinates must not use negative zero")
        return value


class LocationProfileZone(ContractModel):
    """A named bounded polygon; server-side storage validates its topology."""

    zone_id: BoundedIdentifier
    name: Annotated[
        str,
        StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=128),
    ]
    purpose: Literal["arrival", "dock", "staging", "restricted", "aisle", "exit", "other"]
    polygon: tuple[PixelPoint, ...] = Field(min_length=3, max_length=64)

    @model_validator(mode="after")
    def _validate_normalized_name(self) -> LocationProfileZone:
        if " ".join(self.name.split()) != self.name:
            raise ValueError("zone name must use normalized whitespace")
        return self


class LocationProfileContent(ContractModel):
    """Stable, W-SAF-004-compatible semantic content selected for one camera."""

    location_profile_id: BoundedIdentifier
    procedure_template_id: Literal["W-SAF-004"] = "W-SAF-004"
    zones: tuple[LocationProfileZone, ...] = Field(min_length=1, max_length=32)

    @model_validator(mode="after")
    def _validate_unique_zone_names_and_ids(self) -> LocationProfileContent:
        zone_ids = tuple(zone.zone_id for zone in self.zones)
        normalized_names = tuple(zone.name.casefold() for zone in self.zones)
        if len(set(zone_ids)) != len(zone_ids):
            raise ValueError("location profile zone IDs must be unique")
        if len(set(normalized_names)) != len(normalized_names):
            raise ValueError("location profile zone names must be unique when normalized")
        return self


class ExecutableLocationProfileContent(ContractModel):
    """Exact immutable profile document whose digest was confirmed by the user."""

    content: LocationProfileContent
    frame_space: FrameSpace
    source_test_operation_id: OperationId
    setup_snapshot_operation_id: OperationId
    setup_snapshot_evidence_id: EvidenceId

    @property
    def content_hash(self) -> str:
        return canonical_sha256(cast(JsonValue, self.model_dump(mode="json")))


class ProcedureReference(ContractModel):
    """The exact Phase 2 W-SAF-004 procedure revision."""

    procedure_id: BoundedIdentifier
    version: BoundedVersion
    content_hash: Sha256Digest
    template_id: Literal["W-SAF-004"] = "W-SAF-004"
    mode: Literal["SHADOW"] = "SHADOW"


class EvidencePolicyReference(ContractModel):
    """The founder-approved narrow evidence policy, identified not reproduced."""

    policy_id: BoundedIdentifier
    version: BoundedVersion
    content_hash: Sha256Digest
    allowed_object_kinds: tuple[EvidenceObjectKind, ...] = (
        EvidenceObjectKind.EVENT_CLIP,
        EvidenceObjectKind.SETUP_SNAPSHOT,
    )
    media_retention_days: Literal[30] = 30
    metadata_retention_months: Literal[12] = 12

    @model_validator(mode="after")
    def _validate_allowed_evidence(self) -> EvidencePolicyReference:
        expected = (EvidenceObjectKind.EVENT_CLIP, EvidenceObjectKind.SETUP_SNAPSHOT)
        if self.allowed_object_kinds != expected:
            raise ValueError("evidence policy permits exactly event clips and setup snapshots")
        return self


class ModelPipelineReference(ContractModel):
    """An opaque, versioned inference/pipeline identity without accuracy claims."""

    model_id: BoundedIdentifier
    model_version: BoundedIdentifier
    pipeline_id: BoundedIdentifier
    pipeline_version: BoundedIdentifier


class ThresholdPolicyReference(ContractModel):
    """The immutable detection/event threshold policy requiring reconfirmation."""

    policy_id: BoundedIdentifier
    version: BoundedVersion
    content_hash: Sha256Digest


class LiveThresholdPolicyContent(ContractModel):
    """Executable content for the one approved Phase 2 shadow threshold."""

    entity_category: Literal["person"] = "person"
    minimum_duration_milliseconds: Literal[3000] = 3000
    gap_tolerance_milliseconds: Literal[1000] = 1000
    cooldown_milliseconds: Literal[30000] = 30000
    rule_text: Literal[
        "Person remained in a configured zone for at least 3 seconds."
    ] = "Person remained in a configured zone for at least 3 seconds."
    severity: Literal["safety-observable"] = "safety-observable"

    @property
    def content_hash(self) -> str:
        return canonical_sha256(cast(JsonValue, self.model_dump(mode="json")))


APPROVED_LIVE_THRESHOLD_POLICY = LiveThresholdPolicyContent()


class LiveShadowSemanticConfiguration(ContractModel):
    """Every fact whose change invalidates an existing procedure confirmation."""

    scope: CameraScope
    credential: CredentialReference
    frame_space: FrameSpace
    location_profile: LocationProfileReference
    procedure: ProcedureReference
    evidence_policy: EvidencePolicyReference
    model_pipeline: ModelPipelineReference
    threshold_policy: ThresholdPolicyReference

    @model_validator(mode="after")
    def _validate_profile_frame_space(self) -> LiveShadowSemanticConfiguration:
        if self.location_profile.frame_space != self.frame_space:
            raise ValueError("location profile frame space must equal live frame space")
        if self.location_profile.camera_id != self.scope.camera_id:
            raise ValueError("location profile camera must equal the live camera scope")
        return self

    @property
    def semantic_digest(self) -> str:
        """Canonical identity used to invalidate a stale confirmation."""

        return canonical_sha256(cast(JsonValue, self.model_dump(mode="json")))


class ProcedureConfirmationReference(ContractModel):
    """An audited confirmation reference bound to one exact semantic identity."""

    confirmation_operation_id: OperationId
    semantic_digest: Sha256Digest
    confirmed_at: UtcDateTime


class LiveShadowCompatibility(ContractModel):
    """Capability requirements for the new representation, not NON_LIVE v1."""

    minimum_schema_version: SchemaVersion = LIVE_SHADOW_SCHEMA_VERSION
    maximum_schema_version: SchemaVersion = LIVE_SHADOW_SCHEMA_VERSION
    required_capabilities: tuple[CapabilityName, ...] = (
        "live-shadow.h264-no-audio",
        "live-shadow.mps",
        "live-shadow.rtsp-tcp",
    )

    @model_validator(mode="after")
    def _validate_compatibility(self) -> LiveShadowCompatibility:
        if self.minimum_schema_version > self.maximum_schema_version:
            raise ValueError("minimum_schema_version must not exceed maximum_schema_version")
        if tuple(sorted(set(self.required_capabilities))) != self.required_capabilities:
            raise ValueError("required_capabilities must be sorted and contain no duplicates")
        return self


class LiveShadowConfigurationBundle(ContractModel):
    """Immutable desired state whose confirmation cannot outlive semantic changes."""

    configuration_bundle_id: ConfigurationBundleId
    configuration_version: BoundedVersion
    content_digest: Sha256Digest
    semantic_configuration: LiveShadowSemanticConfiguration
    semantic_digest: Sha256Digest
    confirmation: ProcedureConfirmationReference
    desired_state: DesiredLiveState
    location_profile_content: ExecutableLocationProfileContent
    threshold_policy_content: LiveThresholdPolicyContent = (
        APPROVED_LIVE_THRESHOLD_POLICY
    )
    compatibility: LiveShadowCompatibility = LiveShadowCompatibility()

    @model_validator(mode="after")
    def _validate_integrity_and_confirmation(self) -> LiveShadowConfigurationBundle:
        if self.semantic_digest != self.semantic_configuration.semantic_digest:
            raise ValueError("semantic_digest does not match the semantic configuration")
        if self.confirmation.semantic_digest != self.semantic_digest:
            raise ValueError("procedure confirmation does not match the semantic configuration")
        profile = self.semantic_configuration.location_profile
        executable_profile = self.location_profile_content
        if (
            executable_profile.content.location_profile_id
            != profile.location_profile_id
            or executable_profile.content.procedure_template_id
            != self.semantic_configuration.procedure.template_id
            or executable_profile.frame_space != profile.frame_space
            or executable_profile.frame_space != self.semantic_configuration.frame_space
            or executable_profile.content_hash != profile.content_hash
            or self.threshold_policy_content.content_hash
            != self.semantic_configuration.threshold_policy.content_hash
        ):
            raise ValueError(
                "executable live content does not match its confirmed references"
            )
        if self.content_digest != canonical_sha256(self.content_for_digest()):
            raise ValueError("content_digest does not match the canonical live configuration")
        return self

    def content_for_digest(self) -> JsonValue:
        """The immutable configuration content excluding its assigned bundle/version IDs."""

        return cast(
            JsonValue,
            {
                "semantic_configuration": self.semantic_configuration.model_dump(mode="json"),
                "semantic_digest": self.semantic_digest,
                "confirmation": self.confirmation.model_dump(mode="json"),
                "desired_state": self.desired_state.value,
                "location_profile_content": self.location_profile_content.model_dump(
                    mode="json"
                ),
                "threshold_policy_content": self.threshold_policy_content.model_dump(
                    mode="json"
                ),
                "compatibility": self.compatibility.model_dump(mode="json"),
            },
        )


class LiveShadowConfigurationPollRequest(AuthenticatedAgentRequest):
    """One outbound request for the paired installation's selected live bundle."""

    request_kind: Literal["live_shadow_configuration_poll"] = "live_shadow_configuration_poll"
    correlation_id: BoundedIdentifier
    advertisement: AgentCapabilityAdvertisement
    active_configuration_bundle_id: ConfigurationBundleId | None = None
    active_configuration_content_digest: Sha256Digest | None = None

    @model_validator(mode="after")
    def _validate_active_identity(self) -> LiveShadowConfigurationPollRequest:
        if (self.active_configuration_bundle_id is None) != (
            self.active_configuration_content_digest is None
        ):
            raise ValueError(
                "active live configuration identity must contain both ID and digest or neither"
            )
        return self


class LiveShadowConfigurationPollResponse(ContractModel):
    """A selected immutable live bundle, or an exact no-change response."""

    request_message_id: MessageId
    bundle: LiveShadowConfigurationBundle | None = None


class SourceTestRequest(ContractModel):
    """One idempotent edge-polled setup test; it cannot carry source material."""

    request_kind: Literal["source_test"] = "source_test"
    operation_id: OperationId
    scope: CameraScope
    credential: CredentialReference
    requested_at: UtcDateTime
    expires_at: UtcDateTime

    @model_validator(mode="after")
    def _validate_expiry(self) -> SourceTestRequest:
        if self.expires_at <= self.requested_at:
            raise ValueError("operation expiry must follow request time")
        return self


class SetupSnapshotRequest(ContractModel):
    """One idempotent explicit snapshot request, serialized against monitoring."""

    request_kind: Literal["setup_snapshot"] = "setup_snapshot"
    operation_id: OperationId
    scope: CameraScope
    credential: CredentialReference
    successful_source_test_operation_id: OperationId
    expected_frame_space: FrameSpace
    requested_at: UtcDateTime
    expires_at: UtcDateTime

    @model_validator(mode="after")
    def _validate_expiry(self) -> SetupSnapshotRequest:
        if self.expires_at <= self.requested_at:
            raise ValueError("operation expiry must follow request time")
        return self


class SafeDiagnostic(ContractModel):
    """A bounded allowlisted diagnostic fact; it never includes exception text."""

    code: Literal[
        "SOURCE_AUTHENTICATION_FAILED",
        "SOURCE_DECODE_FAILED",
        "SOURCE_UNAVAILABLE",
        "CAMERA_BUSY",
        "OPERATION_EXPIRED",
    ]


class SourceTestFacts(ContractModel):
    """Safe sampled source facts, deliberately excluding samples and frame bytes."""

    frame_space: FrameSpace
    codec: SourceCodec
    sampled_frame_count: int = Field(ge=1, le=120)
    sampled_cadence_milliseconds: PositiveMilliseconds


class SourceTestResult(ContractModel):
    """A terminal source-test receipt with bounded freshness and diagnostics."""

    request_kind: Literal["source_test"] = "source_test"
    operation_id: OperationId
    scope: CameraScope
    terminal_state: SetupOperationTerminalState
    observed_at: UtcDateTime
    fresh_until: UtcDateTime
    facts: SourceTestFacts | None = None
    diagnostics: tuple[SafeDiagnostic, ...] = Field(default=(), max_length=8)
    error: SafeContractError | None = None

    @model_validator(mode="after")
    def _validate_terminal_result(self) -> SourceTestResult:
        if self.fresh_until < self.observed_at:
            raise ValueError("result freshness must not precede observation")
        if self.terminal_state is SetupOperationTerminalState.SUCCEEDED:
            if self.facts is None or self.error is not None or self.diagnostics:
                raise ValueError(
                    "a successful source test requires facts and no error or diagnostics"
                )
        elif self.facts is not None:
            raise ValueError("a non-successful source test cannot carry source facts")
        elif self.error is None and not self.diagnostics:
            raise ValueError("a non-successful source test requires safe diagnostics or an error")
        return self


class SetupSnapshotResult(ContractModel):
    """A terminal snapshot receipt referring only to verified evidence identity."""

    request_kind: Literal["setup_snapshot"] = "setup_snapshot"
    operation_id: OperationId
    scope: CameraScope
    terminal_state: SetupOperationTerminalState
    observed_at: UtcDateTime
    fresh_until: UtcDateTime
    evidence_id: EvidenceId | None = None
    diagnostics: tuple[SafeDiagnostic, ...] = Field(default=(), max_length=8)
    error: SafeContractError | None = None

    @model_validator(mode="after")
    def _validate_terminal_result(self) -> SetupSnapshotResult:
        if self.fresh_until < self.observed_at:
            raise ValueError("result freshness must not precede observation")
        if self.terminal_state is SetupOperationTerminalState.SUCCEEDED:
            if self.evidence_id is None or self.error is not None or self.diagnostics:
                raise ValueError("a successful snapshot requires only an evidence identity")
        elif self.evidence_id is not None:
            raise ValueError("a non-successful snapshot cannot carry an evidence identity")
        elif self.error is None and not self.diagnostics:
            raise ValueError("a non-successful snapshot requires safe diagnostics or an error")
        return self


class SetupSnapshotManifest(AuthenticatedAgentRequest):
    """Bounded metadata for the one explicitly requested setup snapshot."""

    request_kind: Literal["setup_snapshot_manifest"] = "setup_snapshot_manifest"
    setup_operation_id: OperationId
    camera_id: CameraId
    frame_space: FrameSpace
    media_type: Literal["image/jpeg"] = "image/jpeg"
    byte_size: int = Field(ge=1, le=20_971_520)
    sha256: Sha256Digest


class SetupSnapshotManifestAcknowledgement(ContractModel):
    """Cloud receipt and correlation for one pending setup-snapshot upload."""

    request_message_id: MessageId
    setup_operation_id: OperationId
    evidence_id: EvidenceId
    verification_state: Literal["PENDING"] = "PENDING"


class SetupSnapshotUploadCompletion(AuthenticatedAgentRequest):
    """Declare one exact immutable setup-snapshot object version."""

    request_kind: Literal["setup_snapshot_upload_completion"] = (
        "setup_snapshot_upload_completion"
    )
    setup_operation_id: OperationId
    evidence_id: EvidenceId
    camera_id: CameraId
    object_version_id: str = Field(min_length=1, max_length=1024)


class SetupSnapshotUploadAcknowledgement(ContractModel):
    """Returned only after the declared setup snapshot verifies in storage."""

    request_message_id: MessageId
    setup_operation_id: OperationId
    evidence_id: EvidenceId
    object_version_id: str = Field(min_length=1, max_length=1024)
    verification_state: Literal["VERIFIED"] = "VERIFIED"


type SetupOperationRequest = SourceTestRequest | SetupSnapshotRequest
type SetupOperationResult = SourceTestResult | SetupSnapshotResult


class SetupOperationPollRequest(AuthenticatedAgentRequest):
    """One outbound request for the caller's next setup operation.

    The payload deliberately contains no camera selector. The paired agent's
    authenticated installation scope is the sole authority for selection.
    """

    request_kind: Literal["live_setup_operation_poll"] = "live_setup_operation_poll"


class SetupOperationPollResponse(ContractModel):
    """The cloud's one scoped operation, or an explicit empty poll result."""

    request_message_id: MessageId
    operation: SetupOperationRequest | None = None


class SetupOperationResultDelivery(AuthenticatedAgentRequest):
    """One durable edge receipt for a previously polled setup operation."""

    request_kind: Literal["live_setup_operation_result"] = "live_setup_operation_result"
    result: SetupOperationResult


def validate_setup_result_for_request(
    request: SetupOperationRequest,
    result: SetupOperationResult,
) -> None:
    """Reject an operation receipt substituted across kind, ID, or camera scope."""

    if request.request_kind != result.request_kind:
        raise ValueError("setup result kind does not match its request")
    if request.operation_id != result.operation_id:
        raise ValueError("setup result operation ID does not match its request")
    if request.scope != result.scope:
        raise ValueError("setup result camera scope does not match its request")


class CameraOperationalObservation(ContractModel):
    """Requested and acknowledged state plus one bounded current observation."""

    scope: CameraScope
    configuration_bundle_id: ConfigurationBundleId | None = None
    configuration_content_digest: Sha256Digest | None = None
    requested_state: DesiredLiveState
    acknowledged_state: DesiredLiveState | None = None
    observed_state: CameraObservedState
    observed_at: UtcDateTime
    stream_session_id: StreamSessionId | None = None
    error: SafeContractError | None = None

    @model_validator(mode="after")
    def _validate_observation(self) -> CameraOperationalObservation:
        if (self.configuration_bundle_id is None) != (self.configuration_content_digest is None):
            raise ValueError("configuration identity must contain both ID and digest or neither")
        if self.observed_state is CameraObservedState.MONITORING:
            if (
                self.requested_state is not DesiredLiveState.SHADOW
                or self.acknowledged_state is not DesiredLiveState.SHADOW
            ):
                raise ValueError("monitoring requires an acknowledged SHADOW request")
            if self.stream_session_id is None:
                raise ValueError("monitoring requires an active stream session")
        elif self.stream_session_id is not None:
            raise ValueError("only monitoring may report an active stream session")
        return self


class CoverageGap(ContractModel):
    """A finite or open interval which is explicitly not observable coverage."""

    scope: CameraScope
    prior_stream_session_id: StreamSessionId | None = None
    started_at: UtcDateTime
    ended_at: UtcDateTime | None = None
    reason: CoverageGapReason

    @model_validator(mode="after")
    def _validate_interval(self) -> CoverageGap:
        if self.ended_at is not None and self.ended_at < self.started_at:
            raise ValueError("coverage gap end must not precede its start")
        return self


class LiveCameraStatusDelivery(AuthenticatedAgentRequest):
    """One bounded current camera fact and, optionally, one gap transition.

    A status delivery deliberately contains no source material, media, raw
    frame facts, or free-form diagnostic detail.  The separate stable gap
    operation identity lets an open gap be reported and later closed without
    creating a second coverage interval in the cloud projection.
    """

    request_kind: Literal["live_shadow_status"] = "live_shadow_status"
    observation: CameraOperationalObservation
    clock_safety: ClockSafetyCondition = ClockSafetyCondition.TRUSTED
    coverage_gap_operation_id: OperationId | None = None
    coverage_gap: CoverageGap | None = None

    @model_validator(mode="after")
    def _validate_gap_binding(self) -> LiveCameraStatusDelivery:
        if (self.coverage_gap_operation_id is None) != (self.coverage_gap is None):
            raise ValueError("coverage gap identity and fact must be supplied together")
        if self.coverage_gap is not None and self.coverage_gap.scope != self.observation.scope:
            raise ValueError("coverage gap scope must match the current observation")
        return self


class LiveEventEvidenceProvenance(ContractModel):
    """The exact live identities later event/evidence delivery must preserve."""

    scope: CameraScope
    processing_run_id: ProcessingRunId
    stream_session_id: StreamSessionId
    configuration_bundle_id: ConfigurationBundleId
    configuration_content_digest: Sha256Digest
    semantic_digest: Sha256Digest
    confirmation_operation_id: OperationId
    location_profile: LocationProfileReference
    procedure: ProcedureReference
    model_pipeline: ModelPipelineReference
    event_id: EventId
    evidence_id: EvidenceId
    outbox_item_id: OutboxItemId

    @model_validator(mode="after")
    def _validate_camera_binding(self) -> LiveEventEvidenceProvenance:
        if self.location_profile.frame_space.width < 1:
            raise ValueError("location profile frame space is required")
        return self


LIVE_CONTRACT_CATALOGUE = ContractCatalogue(
    definitions=(
        ContractDefinition(
            contract_name="live-shadow.configuration",
            direction=ContractDirection.CLOUD_TO_EDGE,
            operation_kind="live_shadow_configuration_delivery",
            allowed_scope_kinds=(ScopeKind.AGENT_INSTALLATION, ScopeKind.CAMERA),
            representations=(
                ContractRepresentation(
                    schema_version=LIVE_SHADOW_SCHEMA_VERSION,
                    required_capabilities=(
                        "live-shadow.h264-no-audio",
                        "live-shadow.mps",
                        "live-shadow.rtsp-tcp",
                    ),
                ),
            ),
        ),
        ContractDefinition(
            contract_name="live-shadow.configuration-poll",
            direction=ContractDirection.EDGE_TO_CLOUD,
            operation_kind="live_shadow_configuration_poll",
            allowed_scope_kinds=(ScopeKind.AGENT_INSTALLATION,),
            representations=(ContractRepresentation(schema_version=LIVE_SHADOW_SCHEMA_VERSION),),
        ),
        ContractDefinition(
            contract_name="live-shadow.setup-operation",
            direction=ContractDirection.CLOUD_TO_EDGE,
            operation_kind="live_shadow_setup_operation",
            allowed_scope_kinds=(ScopeKind.AGENT_INSTALLATION, ScopeKind.CAMERA),
            representations=(ContractRepresentation(schema_version=LIVE_SHADOW_SCHEMA_VERSION),),
        ),
        ContractDefinition(
            contract_name="live-shadow.setup-poll",
            direction=ContractDirection.EDGE_TO_CLOUD,
            operation_kind="live_shadow_setup_poll",
            allowed_scope_kinds=(ScopeKind.AGENT_INSTALLATION,),
            representations=(ContractRepresentation(schema_version=LIVE_SHADOW_SCHEMA_VERSION),),
        ),
        ContractDefinition(
            contract_name="live-shadow.setup-result",
            direction=ContractDirection.EDGE_TO_CLOUD,
            operation_kind="live_shadow_setup_result",
            allowed_scope_kinds=(ScopeKind.AGENT_INSTALLATION,),
            representations=(ContractRepresentation(schema_version=LIVE_SHADOW_SCHEMA_VERSION),),
        ),
        ContractDefinition(
            contract_name="live-shadow.setup-snapshot-manifest",
            direction=ContractDirection.EDGE_TO_CLOUD,
            operation_kind="live_shadow_setup_snapshot_manifest",
            allowed_scope_kinds=(ScopeKind.AGENT_INSTALLATION,),
            representations=(ContractRepresentation(schema_version=LIVE_SHADOW_SCHEMA_VERSION),),
        ),
        ContractDefinition(
            contract_name="live-shadow.setup-snapshot-manifest-result",
            direction=ContractDirection.CLOUD_TO_EDGE,
            operation_kind="live_shadow_setup_snapshot_manifest_result",
            allowed_scope_kinds=(ScopeKind.AGENT_INSTALLATION,),
            representations=(ContractRepresentation(schema_version=LIVE_SHADOW_SCHEMA_VERSION),),
        ),
        ContractDefinition(
            contract_name="live-shadow.setup-snapshot-upload-completion",
            direction=ContractDirection.EDGE_TO_CLOUD,
            operation_kind="live_shadow_setup_snapshot_upload_completion",
            allowed_scope_kinds=(ScopeKind.AGENT_INSTALLATION,),
            representations=(ContractRepresentation(schema_version=LIVE_SHADOW_SCHEMA_VERSION),),
        ),
        ContractDefinition(
            contract_name="live-shadow.setup-snapshot-upload-result",
            direction=ContractDirection.CLOUD_TO_EDGE,
            operation_kind="live_shadow_setup_snapshot_upload_result",
            allowed_scope_kinds=(ScopeKind.AGENT_INSTALLATION,),
            representations=(ContractRepresentation(schema_version=LIVE_SHADOW_SCHEMA_VERSION),),
        ),
        ContractDefinition(
            contract_name="live-shadow.status",
            direction=ContractDirection.EDGE_TO_CLOUD,
            operation_kind="live_shadow_status",
            allowed_scope_kinds=(ScopeKind.CAMERA,),
            representations=(ContractRepresentation(schema_version=LIVE_SHADOW_SCHEMA_VERSION),),
        ),
    )
)


__all__ = [
    "APPROVED_LIVE_THRESHOLD_POLICY",
    "LIVE_CONTRACT_CATALOGUE",
    "LIVE_SHADOW_SCHEMA_VERSION",
    "CameraObservedState",
    "CameraOperationalObservation",
    "ClockSafetyCondition",
    "CoverageGap",
    "CoverageGapReason",
    "CredentialReference",
    "DesiredLiveState",
    "EvidencePolicyReference",
    "ExecutableLocationProfileContent",
    "FrameSpace",
    "LiveCameraStatusDelivery",
    "LiveEventEvidenceProvenance",
    "LiveShadowCompatibility",
    "LiveShadowConfigurationBundle",
    "LiveShadowConfigurationPollRequest",
    "LiveShadowConfigurationPollResponse",
    "LiveShadowSemanticConfiguration",
    "LiveThresholdPolicyContent",
    "LocationProfileContent",
    "LocationProfileReference",
    "LocationProfileZone",
    "ModelPipelineReference",
    "PixelPoint",
    "ProcedureConfirmationReference",
    "ProcedureReference",
    "SafeDiagnostic",
    "SetupOperationPollRequest",
    "SetupOperationPollResponse",
    "SetupOperationRequest",
    "SetupOperationResult",
    "SetupOperationResultDelivery",
    "SetupOperationTerminalState",
    "SetupSnapshotManifest",
    "SetupSnapshotManifestAcknowledgement",
    "SetupSnapshotRequest",
    "SetupSnapshotResult",
    "SetupSnapshotUploadAcknowledgement",
    "SetupSnapshotUploadCompletion",
    "SourceCodec",
    "SourceTestFacts",
    "SourceTestRequest",
    "SourceTestResult",
    "ThresholdPolicyReference",
    "validate_setup_result_for_request",
]
