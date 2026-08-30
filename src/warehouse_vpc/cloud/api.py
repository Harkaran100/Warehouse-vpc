"""Versioned cloud HTTP boundaries for human sessions and edge enrollment."""

from collections.abc import Awaitable, Callable
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Annotated, Any, Protocol

from fastapi import Depends, FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from mangum import Mangum
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from starlette.responses import Response

from warehouse_vpc.cloud.administration import (
    AdministrationInputError,
    AdministrationOrganizationContext,
    AdministrationService,
)
from warehouse_vpc.cloud.audit import AuditCursor, AuditRecord
from warehouse_vpc.cloud.auth import (
    AuthenticatedHumanSession,
    AuthenticationServiceUnavailable,
    HumanSessionAuthenticator,
    SessionAuthenticationError,
)
from warehouse_vpc.cloud.authorization import AuthorizationDeniedError
from warehouse_vpc.cloud.camera_operations import (
    CameraOperationError,
    CameraOperationProjection,
    CameraOperationProjectionService,
    CoverageGapRecord,
)
from warehouse_vpc.cloud.configuration import (
    ConfigurationAcknowledgementError,
    ConfigurationPublicationError,
)
from warehouse_vpc.cloud.credential_delivery import (
    CredentialDeliveryAuthenticationError,
    CredentialDeliveryError,
    CredentialDeliveryService,
)
from warehouse_vpc.cloud.credentials import (
    CameraCredentialService,
    CredentialError,
    CredentialSecretStoreError,
    RtspCredentialSubmission,
)
from warehouse_vpc.cloud.evidence import EvidencePlaybackService
from warehouse_vpc.cloud.health_diagnostics import PlatformHealthDiagnostics, PlatformHealthService
from warehouse_vpc.cloud.live_configurations import (
    ConfirmedLiveShadowConfiguration,
    LiveShadowConfigurationError,
    LiveShadowConfigurationService,
    LiveShadowPreview,
    PublishedLiveShadowConfiguration,
)
from warehouse_vpc.cloud.live_review import (
    LiveEventReview,
    LiveReviewCandidate,
    LiveReviewError,
    LiveReviewReport,
    LiveReviewService,
    LiveReviewSubmission,
)
from warehouse_vpc.cloud.location_profiles import (
    CameraLocationProfileService,
    LocationProfileError,
    LocationProfileRecord,
)
from warehouse_vpc.cloud.object_store import PresignedObjectGrant
from warehouse_vpc.cloud.operations import (
    ConfigurationBundleOperationsView,
    ConfigurationOperationsView,
    OperationsAdministrationService,
    OperationsInputError,
)
from warehouse_vpc.cloud.pairing import (
    ConfirmedPairing,
    CreatedPairingChallenge,
    PairingError,
    PendingPairing,
)
from warehouse_vpc.cloud.repositories import (
    AgentInstallationRecord,
    CameraRecord,
    FacilityRecord,
    RepositoryNotFoundError,
    RepositoryPersistenceError,
    SiteAgentRecord,
)
from warehouse_vpc.cloud.setup import (
    FacilitySetup,
    FacilitySetupService,
    PairingChallengeStatus,
    SetupInputError,
)
from warehouse_vpc.cloud.setup_operations import (
    CameraSetupOperation,
    CameraSetupOperationError,
    CameraSetupOperationService,
)
from warehouse_vpc.cloud.trust_lifecycle import TrustLifecycleError
from warehouse_vpc.contracts.catalogue import ContractDirection
from warehouse_vpc.contracts.credentials import (
    CameraCredentialMetadata,
    CredentialDeliveryRequest,
    CredentialLifecycleRequest,
)
from warehouse_vpc.contracts.envelope import ContractEnvelope, OperationReference
from warehouse_vpc.contracts.errors import ErrorCode, SafeContractError
from warehouse_vpc.contracts.identity import (
    AgentInstallationId,
    CameraId,
    ConfigurationBundleId,
    CredentialId,
    EventId,
    EvidenceId,
    FacilityId,
    IdentityKind,
    OperationId,
    OrganizationId,
    SiteAgentId,
    UserId,
    new_identity,
)
from warehouse_vpc.contracts.live import (
    CameraOperationalObservation,
    ClockSafetyCondition,
    CoverageGap,
    DesiredLiveState,
    LiveShadowConfigurationBundle,
    LiveShadowSemanticConfiguration,
    LocationProfileContent,
    LocationProfileReference,
    SetupSnapshotRequest,
    SetupSnapshotResult,
    SourceTestRequest,
    SourceTestResult,
)
from warehouse_vpc.contracts.model import ContractModel
from warehouse_vpc.contracts.scope import EnrollmentScope, FacilityScope
from warehouse_vpc.contracts.synchronization import LiveEvidenceFailureCode
from warehouse_vpc.contracts.timestamps import UtcDateTime
from warehouse_vpc.contracts.trust import (
    TRUST_CONTRACT_CATALOGUE,
    EnrollmentClaim,
    EnrollmentConfirmed,
    EnrollmentPending,
    EnrollmentRejected,
    EnrollmentResponse,
    validate_enrollment_result_envelope,
    validate_envelope_policy,
)
from warehouse_vpc.observability import Correlation, bind_correlation, safe_error
from warehouse_vpc.review.model import IncorrectCause, PrimaryLabel

API_TITLE = "Warehouse VPC Human API"
API_VERSION = "1.0.0"
CORRELATION_HEADER = "X-Correlation-ID"


class HumanSessionResponse(ContractModel):
    """Authenticated identity metadata; never authority or bearer-token material."""

    user_id: UserId
    issued_at: UtcDateTime
    expires_at: UtcDateTime
    authenticated_at: UtcDateTime


class FacilityResponse(ContractModel):
    """One server-authorized facility projection for the administration UI."""

    organization_id: OrganizationId
    facility_id: FacilityId
    display_name: str
    time_zone: str


class FacilityCreateRequest(BaseModel):
    """Strict human facility creation input; authority is never client supplied."""

    model_config = ConfigDict(extra="forbid")

    display_name: str = Field(min_length=1, max_length=200)
    time_zone: str = Field(min_length=1, max_length=255)


class AdministrationOrganizationResponse(ContractModel):
    organization_id: OrganizationId
    display_name: str
    is_organization_administrator: bool
    assigned_facility_ids: tuple[FacilityId, ...]

    @classmethod
    def from_context(
        cls,
        context: AdministrationOrganizationContext,
    ) -> "AdministrationOrganizationResponse":
        return cls(
            organization_id=context.organization_id,
            display_name=context.display_name,
            is_organization_administrator=context.is_organization_administrator,
            assigned_facility_ids=context.assigned_facility_ids,
        )


class AdministrationContextResponse(ContractModel):
    organizations: tuple[AdministrationOrganizationResponse, ...]


class EnrollmentPairingService(Protocol):
    """Narrow cloud service dependency exposed by the enrollment HTTP adapter."""

    def consume(
        self,
        *,
        challenge: str,
        agent_installation_id: str,
        certificate_signing_request: str,
    ) -> PendingPairing | ConfirmedPairing: ...


class CredentialWriteRequest(BaseModel):
    """Write-only request; `SecretStr` prevents accidental model representation."""

    model_config = ConfigDict(extra="forbid")

    organization_id: OrganizationId
    username_hint: str
    rtsp_uri: SecretStr


class CameraCreateRequest(BaseModel):
    """Safe camera registration metadata; schedules remain configuration-owned."""

    model_config = ConfigDict(extra="forbid")

    display_name: str = Field(min_length=1, max_length=200)
    time_zone: str = Field(min_length=1, max_length=255)
    frame_width: int | None = Field(default=None, ge=1, le=16_384)
    frame_height: int | None = Field(default=None, ge=1, le=16_384)


class SiteAgentCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: str = Field(min_length=1, max_length=200)


class CameraSetupResponse(ContractModel):
    camera_id: CameraId
    display_name: str
    time_zone: str
    frame_width: int | None
    frame_height: int | None
    status: str
    credential: CameraCredentialMetadata | None

    @classmethod
    def from_record(
        cls,
        record: CameraRecord,
        credential: CameraCredentialMetadata | None,
    ) -> "CameraSetupResponse":
        return cls(
            camera_id=record.camera_id,
            display_name=record.display_name,
            time_zone=record.time_zone,
            frame_width=record.frame_width,
            frame_height=record.frame_height,
            status=record.status.value,
            credential=credential,
        )


class SiteAgentSetupResponse(ContractModel):
    site_agent_id: SiteAgentId
    display_name: str

    @classmethod
    def from_record(cls, record: SiteAgentRecord) -> "SiteAgentSetupResponse":
        return cls(site_agent_id=record.site_agent_id, display_name=record.display_name)


class AgentInstallationSetupResponse(ContractModel):
    agent_installation_id: AgentInstallationId
    site_agent_id: SiteAgentId
    pairing_state: str

    @classmethod
    def from_record(cls, record: AgentInstallationRecord) -> "AgentInstallationSetupResponse":
        return cls(
            agent_installation_id=record.agent_installation_id,
            site_agent_id=record.site_agent_id,
            pairing_state=record.pairing_state.value,
        )


class PairingChallengeStatusResponse(ContractModel):
    site_agent_id: SiteAgentId
    status: str
    expires_at: UtcDateTime
    confirmation_expires_at: UtcDateTime | None
    agent_installation_id: AgentInstallationId | None

    @classmethod
    def from_status(cls, status: PairingChallengeStatus) -> "PairingChallengeStatusResponse":
        return cls(
            site_agent_id=status.site_agent_id,
            status=status.status,
            expires_at=status.expires_at,
            confirmation_expires_at=status.confirmation_expires_at,
            agent_installation_id=status.agent_installation_id,
        )


class FacilitySetupResponse(ContractModel):
    cameras: tuple[CameraSetupResponse, ...]
    site_agents: tuple[SiteAgentSetupResponse, ...]
    installations: tuple[AgentInstallationSetupResponse, ...]
    pairing_challenges: tuple[PairingChallengeStatusResponse, ...]


class CreatedPairingChallengeResponse(ContractModel):
    """One-time enrollment challenge. Never cache, log, or re-render after this response."""

    challenge: str = Field(repr=False, min_length=1, max_length=128)
    expires_at: UtcDateTime

    @classmethod
    def from_created(
        cls, created: CreatedPairingChallenge
    ) -> "CreatedPairingChallengeResponse":
        return cls(challenge=created.challenge, expires_at=created.expires_at)


class ConfigurationDiagnosticsResponse(ContractModel):
    selected_bundle_id: str | None
    selected_version: int | None
    selected_content_digest: str | None
    selected_at: UtcDateTime | None
    selection_reason: str | None
    acknowledged_bundle_id: str | None
    acknowledged_content_digest: str | None
    acknowledgement_result: str | None
    acknowledgement_error_code: str | None
    acknowledged_at: UtcDateTime | None
    reported_bundle_id: str | None
    reported_content_digest: str | None
    reported_status: str | None


class OutboxDiagnosticsResponse(ContractModel):
    pending_count: int | None
    oldest_age_seconds: int | None
    quarantine_count: int | None
    last_successful_sync_at: UtcDateTime | None
    last_successful_control_contact_at: UtcDateTime | None


class PlatformHealthResponse(ContractModel):
    """Current agent/platform health only; this is not camera-stream health."""

    organization_id: OrganizationId
    facility_id: FacilityId
    agent_installation_id: str
    site_agent_id: str
    pairing_state: str
    health_state: str
    last_observation_id: str | None
    last_observation_sequence: int | None
    last_observed_at: UtcDateTime | None
    last_received_at: UtcDateTime | None
    configuration: ConfigurationDiagnosticsResponse
    outbox: OutboxDiagnosticsResponse
    disk_free_bytes: int | None
    disk_total_bytes: int | None
    process_state: str | None
    accelerator: dict[str, object] | None
    clock_offset_milliseconds: int | None
    issue_codes: tuple[str, ...]

    @classmethod
    def from_diagnostics(cls, diagnostics: PlatformHealthDiagnostics) -> "PlatformHealthResponse":
        health = diagnostics.health
        configuration = diagnostics.configuration
        outbox = diagnostics.outbox
        return cls(
            organization_id=diagnostics.scope.organization_id,
            facility_id=diagnostics.scope.facility_id,
            agent_installation_id=diagnostics.agent_installation_id,
            site_agent_id=diagnostics.site_agent_id,
            pairing_state=diagnostics.pairing_state,
            health_state=health.state,
            last_observation_id=health.last_observation_id,
            last_observation_sequence=health.last_observation_sequence,
            last_observed_at=health.last_observed_at,
            last_received_at=health.last_received_at,
            configuration=ConfigurationDiagnosticsResponse(
                selected_bundle_id=configuration.selected_bundle_id,
                selected_version=configuration.selected_version,
                selected_content_digest=configuration.selected_content_digest,
                selected_at=configuration.selected_at,
                selection_reason=configuration.selection_reason,
                acknowledged_bundle_id=configuration.acknowledged_bundle_id,
                acknowledged_content_digest=configuration.acknowledged_content_digest,
                acknowledgement_result=configuration.acknowledgement_result,
                acknowledgement_error_code=configuration.acknowledgement_error_code,
                acknowledged_at=configuration.acknowledged_at,
                reported_bundle_id=configuration.reported_bundle_id,
                reported_content_digest=configuration.reported_content_digest,
                reported_status=configuration.reported_status,
            ),
            outbox=OutboxDiagnosticsResponse(
                pending_count=outbox.pending_count,
                oldest_age_seconds=outbox.oldest_age_seconds,
                quarantine_count=outbox.quarantine_count,
                last_successful_sync_at=outbox.last_successful_sync_at,
                last_successful_control_contact_at=outbox.last_successful_control_contact_at,
            ),
            disk_free_bytes=diagnostics.disk_free_bytes,
            disk_total_bytes=diagnostics.disk_total_bytes,
            process_state=diagnostics.process_state,
            accelerator=(
                None if diagnostics.accelerator is None else diagnostics.accelerator.model_dump(mode="json")
            ),
            clock_offset_milliseconds=diagnostics.clock_offset_milliseconds,
            issue_codes=diagnostics.issue_codes,
        )


class ConfigurationPublishRequest(BaseModel):
    """Browser input for the fixed Phase 1 non-live configuration shape."""

    model_config = ConfigDict(extra="forbid")

    camera_ids: tuple[CameraId, ...] = Field(default=(), max_length=128)
    credential_ids: tuple[CredentialId, ...] = Field(default=(), max_length=128)


class SourceTestOperationRequest(BaseModel):
    """Explicit client-owned opaque ID for a bounded source test."""

    model_config = ConfigDict(extra="forbid")

    operation_id: OperationId


class SetupSnapshotOperationRequest(BaseModel):
    """One snapshot only after the named source-test receipt succeeded."""

    model_config = ConfigDict(extra="forbid")

    operation_id: OperationId
    successful_source_test_operation_id: OperationId


class CameraSetupOperationResponse(ContractModel):
    """Secret- and media-free setup operation projection for a Site Administrator."""

    request: SourceTestRequest | SetupSnapshotRequest
    status: str
    completed_at: UtcDateTime | None
    result: SourceTestResult | SetupSnapshotResult | None

    @classmethod
    def from_operation(cls, operation: CameraSetupOperation) -> "CameraSetupOperationResponse":
        return cls(
            request=operation.request,
            status=operation.status.value,
            completed_at=operation.completed_at,
            result=operation.result,
        )


class LocationProfileCreateRequest(BaseModel):
    """Create one immutable camera location-profile revision."""

    model_config = ConfigDict(extra="forbid")

    source_test_operation_id: OperationId
    setup_snapshot_operation_id: OperationId
    content: LocationProfileContent


class LocationProfileResponse(ContractModel):
    """Historical, media-free projection of one immutable profile revision."""

    location_profile_id: str
    version: int
    camera_id: CameraId
    source_test_operation_id: OperationId
    setup_snapshot_operation_id: OperationId
    setup_snapshot_evidence_id: EvidenceId
    frame_width: int
    frame_height: int
    content_digest: str
    content: LocationProfileContent
    created_at: UtcDateTime

    @classmethod
    def from_record(cls, record: LocationProfileRecord) -> "LocationProfileResponse":
        return cls(
            location_profile_id=record.location_profile_id,
            version=record.version,
            camera_id=record.camera_id,
            source_test_operation_id=record.source_test_operation_id,
            setup_snapshot_operation_id=record.setup_snapshot_operation_id,
            setup_snapshot_evidence_id=record.setup_snapshot_evidence_id,
            frame_width=record.frame_space.width,
            frame_height=record.frame_space.height,
            content_digest=record.content_digest,
            content=record.content,
            created_at=record.created_at,
        )


class LiveShadowPreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    semantic_configuration: LiveShadowSemanticConfiguration


class LiveShadowPreviewResponse(ContractModel):
    semantic_digest: str
    text: str

    @classmethod
    def from_preview(cls, preview: LiveShadowPreview) -> "LiveShadowPreviewResponse":
        return cls(semantic_digest=preview.semantic_digest, text=preview.text)


class LiveShadowConfirmationResponse(ContractModel):
    confirmation_operation_id: OperationId
    semantic_digest: str
    confirmed_at: UtcDateTime
    preview_text: str
    duplicate: bool

    @classmethod
    def from_confirmation(
        cls, confirmation: ConfirmedLiveShadowConfiguration
    ) -> "LiveShadowConfirmationResponse":
        return cls(
            confirmation_operation_id=confirmation.confirmation.confirmation_operation_id,
            semantic_digest=confirmation.confirmation.semantic_digest,
            confirmed_at=confirmation.confirmation.confirmed_at,
            preview_text=confirmation.preview_text,
            duplicate=confirmation.duplicate,
        )


class LiveShadowPublishRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    operation_id: OperationId
    confirmation_operation_id: OperationId


class LiveShadowControlRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    operation_id: OperationId
    desired_state: DesiredLiveState


class LiveShadowConfigurationResponse(ContractModel):
    bundle: LiveShadowConfigurationBundle
    published_at: UtcDateTime
    duplicate: bool

    @classmethod
    def from_published(
        cls, published: PublishedLiveShadowConfiguration
    ) -> "LiveShadowConfigurationResponse":
        return cls(
            bundle=published.bundle,
            published_at=published.published_at,
            duplicate=published.duplicate,
        )


class CameraCoverageGapResponse(ContractModel):
    """A scoped, secret-free coverage-gap projection."""

    gap_operation_id: OperationId
    gap: CoverageGap
    duplicate: bool

    @classmethod
    def from_record(cls, record: CoverageGapRecord) -> "CameraCoverageGapResponse":
        return cls(
            gap_operation_id=record.gap_operation_id,
            gap=record.gap,
            duplicate=record.duplicate,
        )


class CameraOperationResponse(ContractModel):
    """Current camera operation state derived by the server from bounded reports."""

    observation: CameraOperationalObservation
    location_profile: LocationProfileReference
    received_at: UtcDateTime
    freshness: str
    error_code: str | None
    clock_safety: ClockSafetyCondition
    open_gap: CameraCoverageGapResponse | None

    @classmethod
    def from_projection(cls, projection: CameraOperationProjection) -> "CameraOperationResponse":
        return cls(
            observation=projection.observation,
            location_profile=projection.location_profile,
            received_at=projection.received_at,
            freshness=projection.freshness,
            error_code=projection.error_code,
            clock_safety=projection.clock_safety,
            open_gap=(
                None
                if projection.open_gap is None
                else CameraCoverageGapResponse.from_record(projection.open_gap)
            ),
        )


class LiveReviewSubmitRequest(BaseModel):
    """Bounded two-step review input; reviewer and scope are server-derived."""

    model_config = ConfigDict(extra="forbid")

    review_operation_id: OperationId
    primary_label: PrimaryLabel
    incorrect_cause: IncorrectCause | None = None
    note: str | None = Field(default=None, max_length=2000)


class LiveReviewCandidateResponse(ContractModel):
    event_id: EventId
    evidence_id: EvidenceId
    camera_id: CameraId
    agent_installation_id: AgentInstallationId
    stream_session_id: str
    configuration_bundle_id: ConfigurationBundleId
    configuration_content_digest: str
    confirmation_operation_id: OperationId
    procedure_id: str
    procedure_version: int
    location_profile_id: str
    location_profile_version: int
    template_id: str
    zone_id: str
    entity_category: str
    rule_text: str
    severity: str
    occurred_at: UtcDateTime
    evidence_state: str
    reviewed: bool

    @classmethod
    def from_candidate(cls, candidate: LiveReviewCandidate) -> "LiveReviewCandidateResponse":
        return cls(**asdict(candidate))


class LiveEventReviewResponse(ContractModel):
    review_operation_id: OperationId
    event_id: EventId
    evidence_id: EvidenceId
    reviewer_user_id: UserId
    primary_label: PrimaryLabel
    incorrect_cause: IncorrectCause | None
    note: str | None
    reviewed_at: UtcDateTime
    duplicate: bool

    @classmethod
    def from_review(cls, review: LiveEventReview) -> "LiveEventReviewResponse":
        return cls(**asdict(review))


class EvidencePlaybackGrantResponse(ContractModel):
    """One short-lived exact-version GET grant; no storage key is exposed."""

    evidence_id: EvidenceId
    operation: str
    expires_at: UtcDateTime
    required_headers: dict[str, str]
    url: str

    @classmethod
    def from_grant(cls, grant: PresignedObjectGrant) -> "EvidencePlaybackGrantResponse":
        return cls(
            evidence_id=grant.evidence_id, operation=grant.operation, expires_at=grant.expires_at,
            required_headers=dict(grant.required_headers), url=grant.url,
        )


class LiveReviewCoverageGapResponse(ContractModel):
    gap_operation_id: OperationId
    started_at: UtcDateTime
    ended_at: UtcDateTime | None
    reason: str


class LiveReviewEvidenceFailureResponse(ContractModel):
    failure_code: LiveEvidenceFailureCode | None
    count: int


class LiveReviewReportResponse(ContractModel):
    camera_id: CameraId
    procedure_id: str
    candidate_count: int
    reviewed_count: int
    unreviewed_count: int
    verified_evidence_count: int
    awaiting_evidence_count: int
    failed_evidence_count: int
    failed_evidence_reasons: tuple[LiveReviewEvidenceFailureResponse, ...]
    coverage_gaps: tuple[LiveReviewCoverageGapResponse, ...]
    interpretation: str

    @classmethod
    def from_report(cls, report: LiveReviewReport) -> "LiveReviewReportResponse":
        return cls(
            camera_id=report.camera_id, procedure_id=report.procedure_id,
            candidate_count=report.candidate_count, reviewed_count=report.reviewed_count,
            unreviewed_count=report.unreviewed_count,
            verified_evidence_count=report.verified_evidence_count,
            awaiting_evidence_count=report.awaiting_evidence_count,
            failed_evidence_count=report.failed_evidence_count,
            failed_evidence_reasons=tuple(
                LiveReviewEvidenceFailureResponse(
                    failure_code=reason.failure_code,
                    count=reason.count,
                )
                for reason in report.failed_evidence_reasons
            ),
            coverage_gaps=tuple(
                LiveReviewCoverageGapResponse(
                    gap_operation_id=gap.gap_operation_id, started_at=gap.started_at,
                    ended_at=gap.ended_at, reason=gap.reason,
                )
                for gap in report.coverage_gaps
            ),
            interpretation=report.interpretation,
        )


class ConfigurationBundleOperationsResponse(ContractModel):
    configuration_bundle_id: str
    configuration_version: int
    content_digest: str
    camera_ids: tuple[CameraId, ...]
    credential_ids: tuple[CredentialId, ...]
    published_at: UtcDateTime
    is_selected: bool
    is_rollback_eligible: bool

    @classmethod
    def from_view(cls, view: ConfigurationBundleOperationsView) -> "ConfigurationBundleOperationsResponse":
        return cls(
            configuration_bundle_id=view.configuration_bundle_id,
            configuration_version=view.configuration_version,
            content_digest=view.content_digest,
            camera_ids=view.camera_ids,
            credential_ids=view.credential_ids,
            published_at=view.published_at,
            is_selected=view.is_selected,
            is_rollback_eligible=view.is_rollback_eligible,
        )


class ConfigurationOperationsResponse(ContractModel):
    agent_installation_id: str
    site_agent_id: str
    selected_bundle_id: str | None
    delivery_status: str | None
    application_status: str | None
    acknowledgement_received_at: UtcDateTime | None
    stale_acknowledgement_count: int
    latest_stale_acknowledgement_received_at: UtcDateTime | None
    bundles: tuple[ConfigurationBundleOperationsResponse, ...]

    @classmethod
    def from_view(cls, view: ConfigurationOperationsView) -> "ConfigurationOperationsResponse":
        return cls(
            agent_installation_id=view.agent_installation_id,
            site_agent_id=view.site_agent_id,
            selected_bundle_id=view.selected_bundle_id,
            delivery_status=view.delivery_status,
            application_status=view.application_status,
            acknowledgement_received_at=view.acknowledgement_received_at,
            stale_acknowledgement_count=view.stale_acknowledgement_count,
            latest_stale_acknowledgement_received_at=view.latest_stale_acknowledgement_received_at,
            bundles=tuple(ConfigurationBundleOperationsResponse.from_view(item) for item in view.bundles),
        )


class AuditRecordResponse(ContractModel):
    operation_id: str
    actor_user_id: str
    action: str
    resource_type: str
    resource_id: str
    result: str
    payload: dict[str, object]
    occurred_at: UtcDateTime

    @classmethod
    def from_record(cls, record: AuditRecord) -> "AuditRecordResponse":
        return cls(
            operation_id=record.operation_id,
            actor_user_id=record.actor_user_id,
            action=record.action.value,
            resource_type=record.target.resource_type,
            resource_id=record.target.resource_id,
            result=record.result.value,
            payload=record.payload.as_json(),
            occurred_at=record.occurred_at,
        )


class AgentRevocationResponse(ContractModel):
    operation_id: str
    complete: bool


_bearer = HTTPBearer(
    auto_error=False,
    bearerFormat="Cognito access token",
    description="Amazon Cognito access token. Tenant scope is resolved server-side.",
)


def _request_correlation(request: Request) -> Correlation:
    correlation = getattr(request.state, "correlation", None)
    if isinstance(correlation, Correlation):
        return correlation
    return Correlation.start()


def _safe_response(
    request: Request,
    code: ErrorCode,
    status_code: int,
    *,
    authenticate: bool = False,
) -> JSONResponse:
    error = safe_error(code, _request_correlation(request))
    headers = {"WWW-Authenticate": "Bearer"} if authenticate else None
    return JSONResponse(
        status_code=status_code,
        content=error.model_dump(mode="json"),
        headers=headers,
    )


def create_cloud_api(
    authenticator: HumanSessionAuthenticator,
    *,
    pairing_service: EnrollmentPairingService | None = None,
    credential_service: CameraCredentialService | None = None,
    credential_delivery_service: CredentialDeliveryService | None = None,
    health_service: PlatformHealthService | None = None,
    administration_service: AdministrationService | None = None,
    setup_service: FacilitySetupService | None = None,
    operations_service: OperationsAdministrationService | None = None,
    setup_operations_service: CameraSetupOperationService | None = None,
    evidence_playback_service: EvidencePlaybackService | None = None,
    location_profile_service: CameraLocationProfileService | None = None,
    live_shadow_configuration_service: LiveShadowConfigurationService | None = None,
    camera_operation_service: CameraOperationProjectionService | None = None,
    live_review_service: LiveReviewService | None = None,
) -> FastAPI:
    """Create one modular cloud API, optionally including unauthenticated enrollment.

    Enrollment deliberately has no bearer dependency: before the challenge is
    consumed the installation has no tenant authority. The challenge itself is
    the one short-lived authority, and the pairing service derives scope from
    its digest-only cloud record.
    """

    app = FastAPI(
        title=API_TITLE,
        version=API_VERSION,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )

    @app.middleware("http")
    async def correlation_middleware(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        supplied = request.headers.get(CORRELATION_HEADER)
        try:
            correlation = (
                Correlation.resume(supplied) if supplied is not None else Correlation.start()
            )
        except (TypeError, ValueError):
            correlation = Correlation.start()
        request.state.correlation = correlation
        with bind_correlation(correlation):
            response = await call_next(request)
        response.headers[CORRELATION_HEADER] = correlation.correlation_id
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(SessionAuthenticationError)
    async def invalid_session_handler(
        request: Request, error: SessionAuthenticationError
    ) -> JSONResponse:
        del error
        return _safe_response(request, ErrorCode.UNAUTHORIZED, 401, authenticate=True)

    @app.exception_handler(AuthenticationServiceUnavailable)
    async def authentication_unavailable_handler(
        request: Request, error: AuthenticationServiceUnavailable
    ) -> JSONResponse:
        del error
        return _safe_response(request, ErrorCode.SERVICE_UNAVAILABLE, 503)

    @app.exception_handler(AuthorizationDeniedError)
    async def authorization_denied_handler(
        request: Request, error: AuthorizationDeniedError
    ) -> JSONResponse:
        del error
        return _safe_response(request, ErrorCode.FORBIDDEN, 403)

    @app.exception_handler(RepositoryNotFoundError)
    async def repository_not_found_handler(
        request: Request, error: RepositoryNotFoundError
    ) -> JSONResponse:
        del error
        return _safe_response(request, ErrorCode.NOT_FOUND, 404)

    @app.exception_handler(RepositoryPersistenceError)
    async def repository_unavailable_handler(
        request: Request, error: RepositoryPersistenceError
    ) -> JSONResponse:
        del error
        return _safe_response(request, ErrorCode.SERVICE_UNAVAILABLE, 503)

    @app.exception_handler(CredentialSecretStoreError)
    async def credential_store_error_handler(
        request: Request, error: CredentialSecretStoreError
    ) -> JSONResponse:
        del error
        return _safe_response(request, ErrorCode.SERVICE_UNAVAILABLE, 503)

    @app.exception_handler(CredentialError)
    async def credential_error_handler(request: Request, error: CredentialError) -> JSONResponse:
        del error
        return _safe_response(request, ErrorCode.INVALID_REQUEST, 422)

    @app.exception_handler(PairingError)
    async def pairing_error_handler(request: Request, error: PairingError) -> JSONResponse:
        del error
        return _safe_response(request, ErrorCode.INVALID_REQUEST, 422)

    @app.exception_handler(AdministrationInputError)
    async def administration_input_error_handler(
        request: Request, error: AdministrationInputError
    ) -> JSONResponse:
        del error
        return _safe_response(request, ErrorCode.INVALID_REQUEST, 422)

    @app.exception_handler(SetupInputError)
    async def setup_input_error_handler(request: Request, error: SetupInputError) -> JSONResponse:
        del error
        return _safe_response(request, ErrorCode.INVALID_REQUEST, 422)

    @app.exception_handler(OperationsInputError)
    async def operations_input_error_handler(
        request: Request, error: OperationsInputError
    ) -> JSONResponse:
        del error
        return _safe_response(request, ErrorCode.INVALID_REQUEST, 422)

    @app.exception_handler(CameraSetupOperationError)
    async def setup_operation_error_handler(
        request: Request, error: CameraSetupOperationError
    ) -> JSONResponse:
        del error
        return _safe_response(request, ErrorCode.INVALID_REQUEST, 422)

    @app.exception_handler(LocationProfileError)
    async def location_profile_error_handler(
        request: Request, error: LocationProfileError
    ) -> JSONResponse:
        del error
        return _safe_response(request, ErrorCode.INVALID_REQUEST, 422)

    @app.exception_handler(LiveShadowConfigurationError)
    async def live_shadow_configuration_error_handler(
        request: Request, error: LiveShadowConfigurationError
    ) -> JSONResponse:
        del error
        return _safe_response(request, ErrorCode.INVALID_REQUEST, 422)

    @app.exception_handler(CameraOperationError)
    async def camera_operation_error_handler(
        request: Request, error: CameraOperationError
    ) -> JSONResponse:
        del error
        return _safe_response(request, ErrorCode.INVALID_REQUEST, 422)

    @app.exception_handler(LiveReviewError)
    async def live_review_error_handler(request: Request, error: LiveReviewError) -> JSONResponse:
        del error
        return _safe_response(request, ErrorCode.INVALID_REQUEST, 422)

    @app.exception_handler(ConfigurationPublicationError)
    @app.exception_handler(ConfigurationAcknowledgementError)
    @app.exception_handler(TrustLifecycleError)
    async def operations_domain_error_handler(request: Request, error: Exception) -> JSONResponse:
        del error
        return _safe_response(request, ErrorCode.INVALID_REQUEST, 422)

    @app.exception_handler(RequestValidationError)
    async def invalid_request_handler(
        request: Request, error: RequestValidationError
    ) -> JSONResponse:
        del error
        return _safe_response(request, ErrorCode.INVALID_REQUEST, 422)

    @app.exception_handler(Exception)
    async def internal_error_handler(request: Request, error: Exception) -> JSONResponse:
        del error
        return _safe_response(request, ErrorCode.INTERNAL_ERROR, 500)

    def authenticated_session(
        credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    ) -> AuthenticatedHumanSession:
        if credentials is None or credentials.scheme.lower() != "bearer":
            raise SessionAuthenticationError("The authenticated session is invalid.")
        return authenticator.authenticate(credentials.credentials)

    @app.get(
        "/api/v1/session",
        operation_id="getAuthenticatedSession",
        response_model=HumanSessionResponse,
        responses={
            401: {"model": SafeContractError, "description": "Invalid or absent session"},
            503: {"model": SafeContractError, "description": "Authentication unavailable"},
            500: {"model": SafeContractError, "description": "Internal service failure"},
        },
        summary="Return the authenticated internal user session",
    )
    def get_authenticated_session(
        session: Annotated[AuthenticatedHumanSession, Depends(authenticated_session)],
    ) -> HumanSessionResponse:
        return HumanSessionResponse(
            user_id=session.user_id,
            issued_at=session.issued_at,
            expires_at=session.expires_at,
            authenticated_at=session.authenticated_at,
        )

    if administration_service is not None:

        def facility_response(record: FacilityRecord) -> FacilityResponse:
            return FacilityResponse(
                organization_id=record.organization_id,
                facility_id=record.facility_id,
                display_name=record.display_name,
                time_zone=record.time_zone,
            )

        @app.get(
            "/api/v1/administration/context",
            operation_id="getAdministrationContext",
            response_model=AdministrationContextResponse,
            responses={
                401: {"model": SafeContractError},
                503: {"model": SafeContractError},
            },
            summary="Return only the signed-in human's current permitted administration scope",
        )
        def get_administration_context(
            session: Annotated[AuthenticatedHumanSession, Depends(authenticated_session)],
        ) -> AdministrationContextResponse:
            return AdministrationContextResponse(
                organizations=tuple(
                    AdministrationOrganizationResponse.from_context(context)
                    for context in administration_service.context(session=session)
                )
            )

        @app.get(
            "/api/v1/organizations/{organization_id}/facilities",
            operation_id="listAuthorizedFacilities",
            response_model=list[FacilityResponse],
            responses={
                401: {"model": SafeContractError},
                403: {"model": SafeContractError},
                422: {"model": SafeContractError},
                503: {"model": SafeContractError},
            },
            summary="List facilities currently authorized for one selected organization",
        )
        def list_authorized_facilities(
            organization_id: OrganizationId,
            session: Annotated[AuthenticatedHumanSession, Depends(authenticated_session)],
            limit: Annotated[int, Query(ge=1, le=200)] = 100,
        ) -> list[FacilityResponse]:
            return [
                facility_response(record)
                for record in administration_service.list_facilities(
                    session=session,
                    organization_id=organization_id,
                    limit=limit,
                )
            ]

        @app.post(
            "/api/v1/organizations/{organization_id}/facilities",
            operation_id="createFacility",
            response_model=FacilityResponse,
            responses={
                401: {"model": SafeContractError},
                403: {"model": SafeContractError},
                422: {"model": SafeContractError},
                503: {"model": SafeContractError},
            },
            summary="Create one facility under current organization-administrator authority",
        )
        def create_facility(
            organization_id: OrganizationId,
            request: FacilityCreateRequest,
            session: Annotated[AuthenticatedHumanSession, Depends(authenticated_session)],
        ) -> FacilityResponse:
            return facility_response(
                administration_service.create_facility(
                    session=session,
                    organization_id=organization_id,
                    display_name=request.display_name,
                    time_zone=request.time_zone,
                )
            )

        @app.get(
            "/api/v1/organizations/{organization_id}/facilities/{facility_id}",
            operation_id="getAuthorizedFacility",
            response_model=FacilityResponse,
            responses={
                401: {"model": SafeContractError},
                403: {"model": SafeContractError},
                404: {"model": SafeContractError},
                503: {"model": SafeContractError},
            },
            summary="Read one facility only after fresh current-state authorization",
        )
        def get_authorized_facility(
            organization_id: OrganizationId,
            facility_id: FacilityId,
            session: Annotated[AuthenticatedHumanSession, Depends(authenticated_session)],
        ) -> FacilityResponse:
            return facility_response(
                administration_service.get_facility(
                    session=session,
                    organization_id=organization_id,
                    facility_id=facility_id,
                )
            )

    if setup_service is not None:

        def setup_response(
            setup: FacilitySetup,
            *,
            session: AuthenticatedHumanSession,
            scope: FacilityScope,
        ) -> FacilitySetupResponse:
            credentials = (
                ()
                if credential_service is None
                else credential_service.list_metadata(
                    session=session,
                    scope=scope,
                    camera_ids=tuple(camera.camera_id for camera in setup.cameras),
                )
            )
            credential_by_camera = {credential.camera_id: credential for credential in credentials}
            return FacilitySetupResponse(
                cameras=tuple(
                    CameraSetupResponse.from_record(
                        camera, credential_by_camera.get(camera.camera_id)
                    )
                    for camera in setup.cameras
                ),
                site_agents=tuple(
                    SiteAgentSetupResponse.from_record(agent) for agent in setup.site_agents
                ),
                installations=tuple(
                    AgentInstallationSetupResponse.from_record(installation)
                    for installation in setup.installations
                ),
                pairing_challenges=tuple(
                    PairingChallengeStatusResponse.from_status(challenge)
                    for challenge in setup.pairing_challenges
                ),
            )

        @app.get(
            "/api/v1/organizations/{organization_id}/facilities/{facility_id}/setup",
            operation_id="getFacilitySetup",
            response_model=FacilitySetupResponse,
            responses={401: {"model": SafeContractError}, 403: {"model": SafeContractError}},
            summary="Read current authorized agent, pairing, camera, and safe credential setup",
        )
        def get_facility_setup(
            organization_id: OrganizationId,
            facility_id: FacilityId,
            session: Annotated[AuthenticatedHumanSession, Depends(authenticated_session)],
            limit: Annotated[int, Query(ge=1, le=200)] = 100,
        ) -> FacilitySetupResponse:
            scope = FacilityScope(organization_id=organization_id, facility_id=facility_id)
            return setup_response(
                setup_service.overview(session=session, scope=scope, limit=limit),
                session=session,
                scope=scope,
            )

        @app.post(
            "/api/v1/organizations/{organization_id}/facilities/{facility_id}/site-agents",
            operation_id="createSiteAgent",
            response_model=SiteAgentSetupResponse,
            responses={401: {"model": SafeContractError}, 403: {"model": SafeContractError}, 422: {"model": SafeContractError}},
            summary="Create one logical site agent within the authorized facility",
        )
        def create_site_agent(
            organization_id: OrganizationId,
            facility_id: FacilityId,
            request: SiteAgentCreateRequest,
            session: Annotated[AuthenticatedHumanSession, Depends(authenticated_session)],
        ) -> SiteAgentSetupResponse:
            record = setup_service.create_site_agent(
                session=session,
                scope=FacilityScope(organization_id=organization_id, facility_id=facility_id),
                display_name=request.display_name,
            )
            return SiteAgentSetupResponse.from_record(record)

        @app.post(
            "/api/v1/organizations/{organization_id}/facilities/{facility_id}/site-agents/{site_agent_id}/pairing-challenges",
            operation_id="createPairingChallenge",
            response_model=CreatedPairingChallengeResponse,
            responses={401: {"model": SafeContractError}, 403: {"model": SafeContractError}, 422: {"model": SafeContractError}},
            summary="Create one short-lived, single-use enrollment challenge",
        )
        def create_pairing_challenge(
            organization_id: OrganizationId,
            facility_id: FacilityId,
            site_agent_id: SiteAgentId,
            session: Annotated[AuthenticatedHumanSession, Depends(authenticated_session)],
        ) -> CreatedPairingChallengeResponse:
            return CreatedPairingChallengeResponse.from_created(
                setup_service.create_pairing_challenge(
                    session=session,
                    scope=FacilityScope(organization_id=organization_id, facility_id=facility_id),
                    site_agent_id=site_agent_id,
                )
            )

        @app.post(
            "/api/v1/organizations/{organization_id}/facilities/{facility_id}/agent-installations/{agent_installation_id}/confirm",
            operation_id="confirmAgentPairing",
            response_model=AgentInstallationSetupResponse,
            responses={401: {"model": SafeContractError}, 403: {"model": SafeContractError}, 422: {"model": SafeContractError}},
            summary="Explicitly confirm one pending installation pairing",
        )
        def confirm_agent_pairing(
            organization_id: OrganizationId,
            facility_id: FacilityId,
            agent_installation_id: AgentInstallationId,
            session: Annotated[AuthenticatedHumanSession, Depends(authenticated_session)],
        ) -> AgentInstallationSetupResponse:
            confirmed = setup_service.confirm_pairing(
                session=session,
                scope=FacilityScope(organization_id=organization_id, facility_id=facility_id),
                agent_installation_id=agent_installation_id,
            )
            return AgentInstallationSetupResponse(
                agent_installation_id=confirmed.assigned_scope.agent_installation_id,
                site_agent_id=confirmed.assigned_scope.site_agent_id,
                pairing_state="PAIRED",
            )

        @app.post(
            "/api/v1/organizations/{organization_id}/facilities/{facility_id}/cameras",
            operation_id="createCamera",
            response_model=CameraSetupResponse,
            responses={401: {"model": SafeContractError}, 403: {"model": SafeContractError}, 422: {"model": SafeContractError}},
            summary="Register one camera's non-secret facility metadata",
        )
        def create_camera(
            organization_id: OrganizationId,
            facility_id: FacilityId,
            request: CameraCreateRequest,
            session: Annotated[AuthenticatedHumanSession, Depends(authenticated_session)],
        ) -> CameraSetupResponse:
            record = setup_service.create_camera(
                session=session,
                scope=FacilityScope(organization_id=organization_id, facility_id=facility_id),
                display_name=request.display_name,
                time_zone=request.time_zone,
                frame_width=request.frame_width,
                frame_height=request.frame_height,
            )
            return CameraSetupResponse.from_record(record, None)

    if pairing_service is not None:

        @app.post(
            "/api/v1/agent/enrollment",
            operation_id="submitAgentEnrollment",
            response_model=None,
            responses={
                422: {"model": SafeContractError, "description": "Invalid enrollment envelope"},
                500: {"model": SafeContractError, "description": "Internal service failure"},
            },
            summary="Submit or recover one unpaired edge installation enrollment",
        )
        async def submit_agent_enrollment(request: Request) -> Response:
            """Adapt the typed enrollment contract to the P1-019 service."""

            try:
                envelope = ContractEnvelope[EnrollmentClaim].from_json(await request.body())
                definition = TRUST_CONTRACT_CATALOGUE.definition("trust.enrollment_claim")
                if definition is None:
                    raise ValueError("enrollment contract is not registered")
                validate_envelope_policy(
                    envelope,
                    definition,
                    expected_direction=ContractDirection.EDGE_TO_CLOUD,
                    expected_payload_type=EnrollmentClaim,
                )
                if not isinstance(envelope.scope, EnrollmentScope):
                    raise TypeError("enrollment requires enrollment scope")
            except Exception:  # noqa: BLE001 - parser details can contain secret challenge material
                return _safe_response(request, ErrorCode.INVALID_REQUEST, 422)

            try:
                pairing = pairing_service.consume(
                    challenge=envelope.payload.enrollment_challenge,
                    agent_installation_id=envelope.scope.agent_installation_id,
                    certificate_signing_request=envelope.payload.certificate_signing_request,
                )
                result: EnrollmentPending | EnrollmentConfirmed | EnrollmentRejected = (
                    _enrollment_result(pairing)
                )
            except PairingError:
                result = EnrollmentRejected(
                    error=safe_error(ErrorCode.FORBIDDEN, _request_correlation(request))
                )
            except Exception:  # noqa: BLE001 - provider/storage detail is never an enrollment response
                return _safe_response(request, ErrorCode.INTERNAL_ERROR, 500)

            response_envelope = ContractEnvelope[EnrollmentResponse].create(
                contract_name="trust.enrollment_result",
                schema_version=1,
                operation=OperationReference(
                    kind="enrollment_result",
                    identity=new_identity(IdentityKind.OPERATION),
                ),
                scope=envelope.scope,
                payload=EnrollmentResponse(result=result),
                produced_at=datetime.now(UTC),
            )
            validate_enrollment_result_envelope(response_envelope)
            return Response(
                content=response_envelope.canonical_bytes(),
                media_type="application/json",
            )

    if credential_delivery_service is not None:

        @app.post(
            "/api/v1/agent/certificates/{certificate_principal}/credential-lifecycle",
            operation_id="reconcilePairedAgentCredential",
            response_model=None,
            responses={
                403: {"model": SafeContractError, "description": "Untrusted agent request"},
                422: {"model": SafeContractError, "description": "Invalid credential request"},
                503: {"model": SafeContractError, "description": "Credential lifecycle unavailable"},
            },
            summary="Return a paired agent's no-secret credential lifecycle state",
        )
        async def reconcile_paired_agent_credential(
            certificate_principal: str, request: Request
        ) -> Response:
            try:
                envelope = ContractEnvelope[CredentialLifecycleRequest].from_json(await request.body())
                definition = TRUST_CONTRACT_CATALOGUE.definition("credential.lifecycle")
                if definition is None:
                    raise ValueError("credential lifecycle contract is not registered")
                validate_envelope_policy(
                    envelope,
                    definition,
                    expected_direction=ContractDirection.EDGE_TO_CLOUD,
                    expected_payload_type=CredentialLifecycleRequest,
                )
            except Exception:  # noqa: BLE001 - raw request can never be reflected
                return _safe_response(request, ErrorCode.INVALID_REQUEST, 422)
            event = request.scope.get("aws.event")
            if not isinstance(event, dict):
                return _safe_response(request, ErrorCode.FORBIDDEN, 403)
            try:
                response = credential_delivery_service.lifecycle_from_api_gateway_iam(
                    api_gateway_event=event,
                    certificate_principal=certificate_principal,
                    request=envelope,
                )
            except CredentialDeliveryAuthenticationError:
                return _safe_response(request, ErrorCode.FORBIDDEN, 403)
            except CredentialDeliveryError:
                return _safe_response(request, ErrorCode.SERVICE_UNAVAILABLE, 503)
            except Exception:  # noqa: BLE001 - authentication/provider detail is never exposed
                return _safe_response(request, ErrorCode.FORBIDDEN, 403)
            return Response(content=response.model_dump_json().encode("utf-8"), media_type="application/json")

        @app.post(
            "/api/v1/agent/certificates/{certificate_principal}/credential-delivery",
            operation_id="deliverPairedAgentCredential",
            response_model=None,
            responses={
                403: {"model": SafeContractError, "description": "Untrusted agent request"},
                422: {"model": SafeContractError, "description": "Invalid credential request"},
                503: {"model": SafeContractError, "description": "Credential delivery unavailable"},
            },
            summary="Deliver one credential through the AWS IoT-authenticated HTTPS channel",
        )
        async def deliver_paired_agent_credential(
            certificate_principal: str, request: Request
        ) -> Response:
            """HTTPS-only RTSP delivery through the SigV4-bound certificate path."""

            try:
                envelope = ContractEnvelope[CredentialDeliveryRequest].from_json(await request.body())
                definition = TRUST_CONTRACT_CATALOGUE.definition("credential.delivery")
                if definition is None:
                    raise ValueError("credential delivery contract is not registered")
                validate_envelope_policy(
                    envelope,
                    definition,
                    expected_direction=ContractDirection.EDGE_TO_CLOUD,
                    expected_payload_type=CredentialDeliveryRequest,
                )
            except Exception:  # noqa: BLE001 - raw request can never be reflected
                return _safe_response(request, ErrorCode.INVALID_REQUEST, 422)
            event = request.scope.get("aws.event")
            if not isinstance(event, dict):
                return _safe_response(request, ErrorCode.FORBIDDEN, 403)
            try:
                response = credential_delivery_service.deliver_from_api_gateway_iam(
                    api_gateway_event=event,
                    certificate_principal=certificate_principal,
                    request=envelope,
                )
            except CredentialDeliveryAuthenticationError:
                return _safe_response(request, ErrorCode.FORBIDDEN, 403)
            except CredentialDeliveryError:
                return _safe_response(request, ErrorCode.SERVICE_UNAVAILABLE, 503)
            except Exception:  # noqa: BLE001 - authentication/provider detail is never exposed
                return _safe_response(request, ErrorCode.FORBIDDEN, 403)
            return Response(
                content=response.model_dump_json().encode("utf-8"),
                media_type="application/json",
            )

    if credential_service is not None:

        def write_credential(
            *,
            session: AuthenticatedHumanSession,
            facility_id: FacilityId,
            camera_id: CameraId,
            request: CredentialWriteRequest,
            replace: bool,
        ) -> CameraCredentialMetadata:
            scope = FacilityScope(
                organization_id=request.organization_id,
                facility_id=facility_id,
            )
            submission = RtspCredentialSubmission(
                rtsp_uri=request.rtsp_uri.get_secret_value(),
                username_hint=request.username_hint,
            )
            if replace:
                return credential_service.replace(
                    session=session, scope=scope, camera_id=camera_id, submission=submission
                )
            return credential_service.create(
                session=session, scope=scope, camera_id=camera_id, submission=submission
            )

        @app.post(
            "/api/v1/facilities/{facility_id}/cameras/{camera_id}/credential",
            operation_id="createCameraCredential",
            response_model=CameraCredentialMetadata,
            responses={422: {"model": SafeContractError}},
            summary="Create a write-only masked RTSP credential",
        )
        def create_camera_credential(
            facility_id: FacilityId,
            camera_id: CameraId,
            request: CredentialWriteRequest,
            session: Annotated[AuthenticatedHumanSession, Depends(authenticated_session)],
        ) -> CameraCredentialMetadata:
            return write_credential(
                session=session, facility_id=facility_id, camera_id=camera_id, request=request, replace=False
            )

        @app.put(
            "/api/v1/facilities/{facility_id}/cameras/{camera_id}/credential",
            operation_id="replaceCameraCredential",
            response_model=CameraCredentialMetadata,
            responses={422: {"model": SafeContractError}},
            summary="Replace a write-only masked RTSP credential",
        )
        def replace_camera_credential(
            facility_id: FacilityId,
            camera_id: CameraId,
            request: CredentialWriteRequest,
            session: Annotated[AuthenticatedHumanSession, Depends(authenticated_session)],
        ) -> CameraCredentialMetadata:
            return write_credential(
                session=session, facility_id=facility_id, camera_id=camera_id, request=request, replace=True
            )

        @app.delete(
            "/api/v1/facilities/{facility_id}/cameras/{camera_id}/credential",
            operation_id="revokeCameraCredential",
            status_code=204,
            response_class=Response,
            responses={422: {"model": SafeContractError}},
            summary="Revoke a credential and remove its paired-agent authority",
        )
        def revoke_camera_credential(
            facility_id: FacilityId,
            camera_id: CameraId,
            organization_id: OrganizationId,
            session: Annotated[AuthenticatedHumanSession, Depends(authenticated_session)],
        ) -> Response:
            credential_service.revoke(
                session=session,
                scope=FacilityScope(organization_id=organization_id, facility_id=facility_id),
                camera_id=camera_id,
            )
            return Response(status_code=204)

    if health_service is not None:

        @app.get(
            "/api/v1/organizations/{organization_id}/facilities/{facility_id}/agents/health",
            operation_id="listFacilityPlatformHealth",
            response_model=list[PlatformHealthResponse],
            responses={
                401: {"model": SafeContractError},
                403: {"model": SafeContractError},
            },
            summary="List current authorized agent/platform health for one facility",
        )
        def list_facility_platform_health(
            organization_id: OrganizationId,
            facility_id: FacilityId,
            session: Annotated[AuthenticatedHumanSession, Depends(authenticated_session)],
            limit: Annotated[int, Query(ge=1, le=200)] = 100,
        ) -> list[PlatformHealthResponse]:
            scope = FacilityScope(organization_id=organization_id, facility_id=facility_id)
            return [
                PlatformHealthResponse.from_diagnostics(item)
                for item in health_service.list_for_facility(session=session, scope=scope, limit=limit)
            ]

        @app.get(
            "/api/v1/organizations/{organization_id}/facilities/{facility_id}/agents/{agent_installation_id}/health",
            operation_id="getAgentPlatformHealth",
            response_model=PlatformHealthResponse,
            responses={
                401: {"model": SafeContractError},
                403: {"model": SafeContractError},
                404: {"model": SafeContractError},
            },
            summary="Get current authorized platform health for one agent",
        )
        def get_agent_platform_health(
            organization_id: OrganizationId,
            facility_id: FacilityId,
            agent_installation_id: str,
            session: Annotated[AuthenticatedHumanSession, Depends(authenticated_session)],
        ) -> PlatformHealthResponse:
            diagnostics = health_service.get(
                session=session,
                scope=FacilityScope(organization_id=organization_id, facility_id=facility_id),
                agent_installation_id=agent_installation_id,
            )
            return PlatformHealthResponse.from_diagnostics(diagnostics)

    if operations_service is not None:

        def operations_scope(organization_id: OrganizationId, facility_id: FacilityId) -> FacilityScope:
            return FacilityScope(organization_id=organization_id, facility_id=facility_id)

        @app.get(
            "/api/v1/organizations/{organization_id}/facilities/{facility_id}/agent-installations/{agent_installation_id}/configuration",
            operation_id="getAgentConfigurationOperations",
            response_model=ConfigurationOperationsResponse,
            responses={401: {"model": SafeContractError}, 403: {"model": SafeContractError}, 404: {"model": SafeContractError}},
            summary="Read truthful selected, applied, rejected, and stale non-live configuration state",
        )
        def get_agent_configuration_operations(
            organization_id: OrganizationId,
            facility_id: FacilityId,
            agent_installation_id: AgentInstallationId,
            session: Annotated[AuthenticatedHumanSession, Depends(authenticated_session)],
        ) -> ConfigurationOperationsResponse:
            return ConfigurationOperationsResponse.from_view(
                operations_service.configuration_view(
                    session=session,
                    scope=operations_scope(organization_id, facility_id),
                    agent_installation_id=agent_installation_id,
                )
            )

        @app.post(
            "/api/v1/organizations/{organization_id}/facilities/{facility_id}/agent-installations/{agent_installation_id}/configuration",
            operation_id="publishAgentConfiguration",
            response_model=ConfigurationBundleOperationsResponse,
            responses={401: {"model": SafeContractError}, 403: {"model": SafeContractError}, 422: {"model": SafeContractError}},
            summary="Publish one immutable Phase 1 non-live configuration bundle",
        )
        def publish_agent_configuration(
            organization_id: OrganizationId,
            facility_id: FacilityId,
            agent_installation_id: AgentInstallationId,
            request: ConfigurationPublishRequest,
            session: Annotated[AuthenticatedHumanSession, Depends(authenticated_session)],
        ) -> ConfigurationBundleOperationsResponse:
            published = operations_service.publish_configuration(
                session=session,
                scope=operations_scope(organization_id, facility_id),
                agent_installation_id=agent_installation_id,
                camera_ids=request.camera_ids,
                credential_ids=request.credential_ids,
            )
            bundle = published.bundle
            return ConfigurationBundleOperationsResponse(
                configuration_bundle_id=bundle.configuration_bundle_id,
                configuration_version=bundle.configuration_version,
                content_digest=bundle.content_digest,
                camera_ids=bundle.draft.camera_ids,
                credential_ids=bundle.draft.credential_ids,
                published_at=published.published_at,
                is_selected=True,
                is_rollback_eligible=False,
            )

        @app.post(
            "/api/v1/organizations/{organization_id}/facilities/{facility_id}/agent-installations/{agent_installation_id}/configuration/{configuration_bundle_id}/rollback",
            operation_id="rollbackAgentConfiguration",
            response_model=ConfigurationBundleOperationsResponse,
            responses={401: {"model": SafeContractError}, 403: {"model": SafeContractError}, 422: {"model": SafeContractError}},
            summary="Select one older previously applied immutable configuration bundle",
        )
        def rollback_agent_configuration(
            organization_id: OrganizationId,
            facility_id: FacilityId,
            agent_installation_id: AgentInstallationId,
            configuration_bundle_id: ConfigurationBundleId,
            session: Annotated[AuthenticatedHumanSession, Depends(authenticated_session)],
        ) -> ConfigurationBundleOperationsResponse:
            bundle = operations_service.rollback_configuration(
                session=session,
                scope=operations_scope(organization_id, facility_id),
                agent_installation_id=agent_installation_id,
                target_configuration_bundle_id=configuration_bundle_id,
            )
            view = operations_service.configuration_view(
                session=session,
                scope=operations_scope(organization_id, facility_id),
                agent_installation_id=agent_installation_id,
            )
            selected = next(
                item for item in view.bundles if item.configuration_bundle_id == bundle.configuration_bundle_id
            )
            return ConfigurationBundleOperationsResponse.from_view(selected)

        @app.get(
            "/api/v1/organizations/{organization_id}/facilities/{facility_id}/audit",
            operation_id="listFacilityAudit",
            response_model=list[AuditRecordResponse],
            responses={401: {"model": SafeContractError}, 403: {"model": SafeContractError}, 422: {"model": SafeContractError}},
            summary="List bounded, facility-scoped, secret-safe audit history",
        )
        def list_facility_audit(
            organization_id: OrganizationId,
            facility_id: FacilityId,
            session: Annotated[AuthenticatedHumanSession, Depends(authenticated_session)],
            limit: Annotated[int, Query(ge=1, le=200)] = 100,
            before_occurred_at: UtcDateTime | None = None,
            before_operation_id: str | None = None,
        ) -> list[AuditRecordResponse]:
            if (before_occurred_at is None) != (before_operation_id is None):
                raise OperationsInputError("The audit cursor is invalid.")
            before = (
                None
                if before_occurred_at is None or before_operation_id is None
                else AuditCursor(occurred_at=before_occurred_at, operation_id=before_operation_id)
            )
            return [
                AuditRecordResponse.from_record(record)
                for record in operations_service.list_audit(
                    session=session,
                    scope=operations_scope(organization_id, facility_id),
                    limit=limit,
                    before=before,
                )
            ]

        @app.delete(
            "/api/v1/organizations/{organization_id}/facilities/{facility_id}/agent-installations/{agent_installation_id}",
            operation_id="revokeAgentInstallation",
            response_model=AgentRevocationResponse,
            responses={401: {"model": SafeContractError}, 403: {"model": SafeContractError}, 422: {"model": SafeContractError}},
            summary="Revoke one agent installation and immediately remove cloud authority",
        )
        def revoke_agent_installation(
            organization_id: OrganizationId,
            facility_id: FacilityId,
            agent_installation_id: AgentInstallationId,
            session: Annotated[AuthenticatedHumanSession, Depends(authenticated_session)],
        ) -> AgentRevocationResponse:
            result = operations_service.revoke_agent(
                session=session,
                scope=operations_scope(organization_id, facility_id),
                agent_installation_id=agent_installation_id,
            )
            return AgentRevocationResponse(operation_id=result.operation_id, complete=result.complete)

    if setup_operations_service is not None:

        @app.post(
            "/api/v1/organizations/{organization_id}/facilities/{facility_id}/agent-installations/{agent_installation_id}/cameras/{camera_id}/setup/source-test",
            operation_id="requestCameraSourceTest",
            response_model=CameraSetupOperationResponse,
            responses={401: {"model": SafeContractError}, 403: {"model": SafeContractError}, 422: {"model": SafeContractError}},
            summary="Request one bounded edge-polled camera source test",
        )
        def request_camera_source_test(
            organization_id: OrganizationId,
            facility_id: FacilityId,
            agent_installation_id: AgentInstallationId,
            camera_id: CameraId,
            request: SourceTestOperationRequest,
            session: Annotated[AuthenticatedHumanSession, Depends(authenticated_session)],
        ) -> CameraSetupOperationResponse:
            return CameraSetupOperationResponse.from_operation(
                setup_operations_service.request_source_test(
                    session=session,
                    scope=FacilityScope(organization_id=organization_id, facility_id=facility_id),
                    agent_installation_id=agent_installation_id,
                    camera_id=camera_id,
                    operation_id=request.operation_id,
                )
            )

        @app.post(
            "/api/v1/organizations/{organization_id}/facilities/{facility_id}/agent-installations/{agent_installation_id}/cameras/{camera_id}/setup/snapshot",
            operation_id="requestCameraSetupSnapshot",
            response_model=CameraSetupOperationResponse,
            responses={401: {"model": SafeContractError}, 403: {"model": SafeContractError}, 422: {"model": SafeContractError}},
            summary="Request exactly one snapshot after a fresh successful source test",
        )
        def request_camera_setup_snapshot(
            organization_id: OrganizationId,
            facility_id: FacilityId,
            agent_installation_id: AgentInstallationId,
            camera_id: CameraId,
            request: SetupSnapshotOperationRequest,
            session: Annotated[AuthenticatedHumanSession, Depends(authenticated_session)],
        ) -> CameraSetupOperationResponse:
            return CameraSetupOperationResponse.from_operation(
                setup_operations_service.request_setup_snapshot(
                    session=session,
                    scope=FacilityScope(organization_id=organization_id, facility_id=facility_id),
                    agent_installation_id=agent_installation_id,
                    camera_id=camera_id,
                    operation_id=request.operation_id,
                    successful_source_test_operation_id=request.successful_source_test_operation_id,
                )
            )

        @app.get(
            "/api/v1/organizations/{organization_id}/facilities/{facility_id}/agent-installations/{agent_installation_id}/cameras/{camera_id}/setup-operations",
            operation_id="listCameraSetupOperations",
            response_model=list[CameraSetupOperationResponse],
            responses={401: {"model": SafeContractError}, 403: {"model": SafeContractError}},
            summary="List recent scoped bounded setup-operation receipts",
        )
        def list_camera_setup_operations(
            organization_id: OrganizationId,
            facility_id: FacilityId,
            agent_installation_id: AgentInstallationId,
            camera_id: CameraId,
            session: Annotated[AuthenticatedHumanSession, Depends(authenticated_session)],
            limit: int = 100,
        ) -> list[CameraSetupOperationResponse]:
            return [
                CameraSetupOperationResponse.from_operation(operation)
                for operation in setup_operations_service.list_for_camera(
                    session=session,
                    scope=FacilityScope(
                        organization_id=organization_id, facility_id=facility_id
                    ),
                    agent_installation_id=agent_installation_id,
                    camera_id=camera_id,
                    limit=limit,
                )
            ]

        @app.get(
            "/api/v1/organizations/{organization_id}/facilities/{facility_id}/agent-installations/{agent_installation_id}/cameras/{camera_id}/setup-operations/{operation_id}",
            operation_id="getCameraSetupOperation",
            response_model=CameraSetupOperationResponse,
            responses={401: {"model": SafeContractError}, 403: {"model": SafeContractError}, 404: {"model": SafeContractError}},
            summary="Read one scoped bounded setup-operation receipt",
        )
        def get_camera_setup_operation(
            organization_id: OrganizationId,
            facility_id: FacilityId,
            agent_installation_id: AgentInstallationId,
            camera_id: CameraId,
            operation_id: OperationId,
            session: Annotated[AuthenticatedHumanSession, Depends(authenticated_session)],
        ) -> CameraSetupOperationResponse:
            return CameraSetupOperationResponse.from_operation(
                setup_operations_service.get(
                    session=session,
                    scope=FacilityScope(organization_id=organization_id, facility_id=facility_id),
                    agent_installation_id=agent_installation_id,
                    camera_id=camera_id,
                    operation_id=operation_id,
                )
            )

        @app.post(
            "/api/v1/organizations/{organization_id}/facilities/{facility_id}/agent-installations/{agent_installation_id}/cameras/{camera_id}/setup-operations/{operation_id}/cancel",
            operation_id="cancelCameraSetupOperation",
            response_model=CameraSetupOperationResponse,
            responses={401: {"model": SafeContractError}, 403: {"model": SafeContractError}, 404: {"model": SafeContractError}},
            summary="Cancel one unexecuted bounded setup operation",
        )
        def cancel_camera_setup_operation(
            organization_id: OrganizationId,
            facility_id: FacilityId,
            agent_installation_id: AgentInstallationId,
            camera_id: CameraId,
            operation_id: OperationId,
            session: Annotated[AuthenticatedHumanSession, Depends(authenticated_session)],
        ) -> CameraSetupOperationResponse:
            return CameraSetupOperationResponse.from_operation(
                setup_operations_service.cancel(
                    session=session,
                    scope=FacilityScope(organization_id=organization_id, facility_id=facility_id),
                    agent_installation_id=agent_installation_id,
                    camera_id=camera_id,
                    operation_id=operation_id,
                )
            )

        if evidence_playback_service is not None:

            @app.post(
                "/api/v1/organizations/{organization_id}/facilities/{facility_id}/agent-installations/{agent_installation_id}/cameras/{camera_id}/setup-operations/{operation_id}/snapshot-playback-grant",
                operation_id="createCameraSetupSnapshotPlaybackGrant",
                response_model=EvidencePlaybackGrantResponse,
                responses={
                    401: {"model": SafeContractError},
                    403: {"model": SafeContractError},
                    404: {"model": SafeContractError},
                    422: {"model": SafeContractError},
                },
                summary="Create an audited exact-version grant for one verified setup snapshot",
            )
            def create_camera_setup_snapshot_playback_grant(
                organization_id: OrganizationId,
                facility_id: FacilityId,
                agent_installation_id: AgentInstallationId,
                camera_id: CameraId,
                operation_id: OperationId,
                session: Annotated[AuthenticatedHumanSession, Depends(authenticated_session)],
            ) -> EvidencePlaybackGrantResponse:
                scope = FacilityScope(organization_id=organization_id, facility_id=facility_id)
                evidence_id = setup_operations_service.resolve_verified_setup_snapshot_evidence(
                    session=session,
                    scope=scope,
                    agent_installation_id=agent_installation_id,
                    camera_id=camera_id,
                    operation_id=operation_id,
                )
                return EvidencePlaybackGrantResponse.from_grant(
                    evidence_playback_service.create_grant(
                        session=session,
                        scope=scope,
                        evidence_id=evidence_id,
                    )
                )

    if location_profile_service is not None:

        @app.post(
            "/api/v1/organizations/{organization_id}/facilities/{facility_id}/cameras/{camera_id}/location-profiles",
            operation_id="createCameraLocationProfile",
            response_model=LocationProfileResponse,
            responses={
                401: {"model": SafeContractError},
                403: {"model": SafeContractError},
                422: {"model": SafeContractError},
            },
            summary="Create one immutable profile revision from verified setup provenance",
        )
        def create_camera_location_profile(
            organization_id: OrganizationId,
            facility_id: FacilityId,
            camera_id: CameraId,
            request: LocationProfileCreateRequest,
            session: Annotated[AuthenticatedHumanSession, Depends(authenticated_session)],
        ) -> LocationProfileResponse:
            return LocationProfileResponse.from_record(
                location_profile_service.create(
                    session=session,
                    scope=FacilityScope(
                        organization_id=organization_id,
                        facility_id=facility_id,
                    ),
                    camera_id=camera_id,
                    source_test_operation_id=request.source_test_operation_id,
                    setup_snapshot_operation_id=request.setup_snapshot_operation_id,
                    content=request.content,
                )
            )

        @app.get(
            "/api/v1/organizations/{organization_id}/facilities/{facility_id}/cameras/{camera_id}/location-profiles",
            operation_id="listCameraLocationProfiles",
            response_model=tuple[LocationProfileResponse, ...],
            responses={401: {"model": SafeContractError}, 403: {"model": SafeContractError}},
            summary="List immutable camera location-profile revisions newest first",
        )
        def list_camera_location_profiles(
            organization_id: OrganizationId,
            facility_id: FacilityId,
            camera_id: CameraId,
            session: Annotated[AuthenticatedHumanSession, Depends(authenticated_session)],
            limit: Annotated[int, Query(ge=1, le=200)] = 100,
        ) -> tuple[LocationProfileResponse, ...]:
            return tuple(
                LocationProfileResponse.from_record(record)
                for record in location_profile_service.list_for_camera(
                    session=session,
                    scope=FacilityScope(
                        organization_id=organization_id,
                        facility_id=facility_id,
                    ),
                    camera_id=camera_id,
                    limit=limit,
                )
            )

        @app.get(
            "/api/v1/organizations/{organization_id}/facilities/{facility_id}/cameras/{camera_id}/location-profiles/{location_profile_id}/versions/{version}",
            operation_id="getCameraLocationProfileVersion",
            response_model=LocationProfileResponse,
            responses={
                401: {"model": SafeContractError},
                403: {"model": SafeContractError},
                404: {"model": SafeContractError},
            },
            summary="Read one scoped immutable camera location-profile revision",
        )
        def get_camera_location_profile_version(
            organization_id: OrganizationId,
            facility_id: FacilityId,
            camera_id: CameraId,
            location_profile_id: str,
            version: int,
            session: Annotated[AuthenticatedHumanSession, Depends(authenticated_session)],
        ) -> LocationProfileResponse:
            return LocationProfileResponse.from_record(
                location_profile_service.get(
                    session=session,
                    scope=FacilityScope(
                        organization_id=organization_id,
                        facility_id=facility_id,
                    ),
                    camera_id=camera_id,
                    location_profile_id=location_profile_id,
                    version=version,
                )
            )

    if live_shadow_configuration_service is not None:

        @app.post(
            "/api/v1/organizations/{organization_id}/facilities/{facility_id}/live-shadow/preview",
            operation_id="previewLiveShadowConfiguration",
            response_model=LiveShadowPreviewResponse,
            responses={401: {"model": SafeContractError}, 403: {"model": SafeContractError}, 422: {"model": SafeContractError}},
            summary="Render the exact W-SAF-004 shadow preview before confirmation",
        )
        def preview_live_shadow_configuration(
            organization_id: OrganizationId,
            facility_id: FacilityId,
            request: LiveShadowPreviewRequest,
            session: Annotated[AuthenticatedHumanSession, Depends(authenticated_session)],
        ) -> LiveShadowPreviewResponse:
            return LiveShadowPreviewResponse.from_preview(
                live_shadow_configuration_service.preview(
                    session=session,
                    scope=FacilityScope(organization_id=organization_id, facility_id=facility_id),
                    semantic_configuration=request.semantic_configuration,
                )
            )

        @app.post(
            "/api/v1/organizations/{organization_id}/facilities/{facility_id}/live-shadow/confirmations",
            operation_id="confirmLiveShadowConfiguration",
            response_model=LiveShadowConfirmationResponse,
            responses={401: {"model": SafeContractError}, 403: {"model": SafeContractError}, 422: {"model": SafeContractError}},
            summary="Explicitly confirm one exact W-SAF-004 semantic configuration",
        )
        def confirm_live_shadow_configuration(
            organization_id: OrganizationId,
            facility_id: FacilityId,
            request: LiveShadowPreviewRequest,
            session: Annotated[AuthenticatedHumanSession, Depends(authenticated_session)],
        ) -> LiveShadowConfirmationResponse:
            return LiveShadowConfirmationResponse.from_confirmation(
                live_shadow_configuration_service.confirm(
                    session=session,
                    scope=FacilityScope(organization_id=organization_id, facility_id=facility_id),
                    semantic_configuration=request.semantic_configuration,
                )
            )

        @app.post(
            "/api/v1/organizations/{organization_id}/facilities/{facility_id}/agent-installations/{agent_installation_id}/live-shadow/configurations",
            operation_id="publishLiveShadowConfiguration",
            response_model=LiveShadowConfigurationResponse,
            responses={401: {"model": SafeContractError}, 403: {"model": SafeContractError}, 422: {"model": SafeContractError}},
            summary="Publish one confirmed immutable live configuration in PAUSED state",
        )
        def publish_live_shadow_configuration(
            organization_id: OrganizationId,
            facility_id: FacilityId,
            agent_installation_id: AgentInstallationId,
            request: LiveShadowPublishRequest,
            session: Annotated[AuthenticatedHumanSession, Depends(authenticated_session)],
        ) -> LiveShadowConfigurationResponse:
            return LiveShadowConfigurationResponse.from_published(
                live_shadow_configuration_service.publish(
                    session=session,
                    scope=FacilityScope(organization_id=organization_id, facility_id=facility_id),
                    agent_installation_id=agent_installation_id,
                    request_operation_id=request.operation_id,
                    confirmation_operation_id=request.confirmation_operation_id,
                )
            )

        @app.post(
            "/api/v1/organizations/{organization_id}/facilities/{facility_id}/agent-installations/{agent_installation_id}/live-shadow/control",
            operation_id="requestLiveShadowControl",
            response_model=LiveShadowConfigurationResponse,
            responses={401: {"model": SafeContractError}, 403: {"model": SafeContractError}, 404: {"model": SafeContractError}, 422: {"model": SafeContractError}},
            summary="Request one audited SHADOW start or PAUSED transition for the selected live configuration",
        )
        def request_live_shadow_control(
            organization_id: OrganizationId,
            facility_id: FacilityId,
            agent_installation_id: AgentInstallationId,
            request: LiveShadowControlRequest,
            session: Annotated[AuthenticatedHumanSession, Depends(authenticated_session)],
        ) -> LiveShadowConfigurationResponse:
            published = (
                live_shadow_configuration_service.request_start(
                    session=session,
                    scope=FacilityScope(organization_id=organization_id, facility_id=facility_id),
                    agent_installation_id=agent_installation_id,
                    request_operation_id=request.operation_id,
                )
                if request.desired_state is DesiredLiveState.SHADOW
                else live_shadow_configuration_service.request_pause(
                    session=session,
                    scope=FacilityScope(organization_id=organization_id, facility_id=facility_id),
                    agent_installation_id=agent_installation_id,
                    request_operation_id=request.operation_id,
                )
            )
            return LiveShadowConfigurationResponse.from_published(published)

        @app.get(
            "/api/v1/organizations/{organization_id}/facilities/{facility_id}/agent-installations/{agent_installation_id}/live-shadow/configurations",
            operation_id="listLiveShadowConfigurations",
            response_model=tuple[LiveShadowConfigurationResponse, ...],
            responses={401: {"model": SafeContractError}, 403: {"model": SafeContractError}},
            summary="List immutable live-shadow configuration history newest first",
        )
        def list_live_shadow_configurations(
            organization_id: OrganizationId,
            facility_id: FacilityId,
            agent_installation_id: AgentInstallationId,
            session: Annotated[AuthenticatedHumanSession, Depends(authenticated_session)],
            limit: Annotated[int, Query(ge=1, le=200)] = 100,
        ) -> tuple[LiveShadowConfigurationResponse, ...]:
            return tuple(
                LiveShadowConfigurationResponse.from_published(item)
                for item in live_shadow_configuration_service.list_for_installation(
                    session=session,
                    scope=FacilityScope(organization_id=organization_id, facility_id=facility_id),
                    agent_installation_id=agent_installation_id,
                    limit=limit,
                )
            )

    if camera_operation_service is not None:

        @app.get(
            "/api/v1/organizations/{organization_id}/facilities/{facility_id}/agent-installations/{agent_installation_id}/cameras/{camera_id}/operation",
            operation_id="getCameraOperation",
            response_model=CameraOperationResponse,
            responses={
                401: {"model": SafeContractError},
                403: {"model": SafeContractError},
                404: {"model": SafeContractError},
            },
            summary="Read scoped current camera operation state derived server-side",
        )
        def get_camera_operation(
            organization_id: OrganizationId,
            facility_id: FacilityId,
            agent_installation_id: AgentInstallationId,
            camera_id: CameraId,
            session: Annotated[AuthenticatedHumanSession, Depends(authenticated_session)],
        ) -> CameraOperationResponse:
            return CameraOperationResponse.from_projection(
                camera_operation_service.get(
                    session=session,
                    scope=FacilityScope(organization_id=organization_id, facility_id=facility_id),
                    agent_installation_id=agent_installation_id,
                    camera_id=camera_id,
                )
            )

        @app.get(
            "/api/v1/organizations/{organization_id}/facilities/{facility_id}/agent-installations/{agent_installation_id}/cameras/{camera_id}/coverage-gaps",
            operation_id="listCameraCoverageGaps",
            response_model=tuple[CameraCoverageGapResponse, ...],
            responses={401: {"model": SafeContractError}, 403: {"model": SafeContractError}},
            summary="List scoped explicit camera coverage gaps newest first",
        )
        def list_camera_coverage_gaps(
            organization_id: OrganizationId,
            facility_id: FacilityId,
            agent_installation_id: AgentInstallationId,
            camera_id: CameraId,
            session: Annotated[AuthenticatedHumanSession, Depends(authenticated_session)],
            limit: Annotated[int, Query(ge=1, le=200)] = 100,
        ) -> tuple[CameraCoverageGapResponse, ...]:
            return tuple(
                CameraCoverageGapResponse.from_record(record)
                for record in camera_operation_service.list_gaps(
                    session=session,
                    scope=FacilityScope(organization_id=organization_id, facility_id=facility_id),
                    agent_installation_id=agent_installation_id,
                    camera_id=camera_id,
                    limit=limit,
                )
            )

    if live_review_service is not None:

        @app.get(
            "/api/v1/organizations/{organization_id}/facilities/{facility_id}/cameras/{camera_id}/live-review-candidates",
            operation_id="listLiveReviewCandidates",
            response_model=tuple[LiveReviewCandidateResponse, ...],
            responses={401: {"model": SafeContractError}, 403: {"model": SafeContractError}},
            summary="List only verified scoped live candidates eligible for human review",
        )
        def list_live_review_candidates(
            organization_id: OrganizationId,
            facility_id: FacilityId,
            camera_id: CameraId,
            procedure_id: Annotated[str, Query(min_length=1, max_length=128)],
            session: Annotated[AuthenticatedHumanSession, Depends(authenticated_session)],
            limit: Annotated[int, Query(ge=1, le=200)] = 100,
        ) -> tuple[LiveReviewCandidateResponse, ...]:
            return tuple(
                LiveReviewCandidateResponse.from_candidate(candidate)
                for candidate in live_review_service.list_candidates(
                    session=session,
                    scope=FacilityScope(organization_id=organization_id, facility_id=facility_id),
                    camera_id=camera_id,
                    procedure_id=procedure_id,
                    limit=limit,
                )
            )

        @app.get(
            "/api/v1/organizations/{organization_id}/facilities/{facility_id}/cameras/{camera_id}/live-reviews",
            operation_id="listLiveEventReviews",
            response_model=tuple[LiveEventReviewResponse, ...],
            responses={401: {"model": SafeContractError}, 403: {"model": SafeContractError}},
            summary="List immutable scoped live-event review results newest first",
        )
        def list_live_event_reviews(
            organization_id: OrganizationId,
            facility_id: FacilityId,
            camera_id: CameraId,
            procedure_id: Annotated[str, Query(min_length=1, max_length=128)],
            session: Annotated[AuthenticatedHumanSession, Depends(authenticated_session)],
            limit: Annotated[int, Query(ge=1, le=200)] = 100,
        ) -> tuple[LiveEventReviewResponse, ...]:
            return tuple(
                LiveEventReviewResponse.from_review(review)
                for review in live_review_service.list_reviews(
                    session=session,
                    scope=FacilityScope(organization_id=organization_id, facility_id=facility_id),
                    camera_id=camera_id,
                    procedure_id=procedure_id,
                    limit=limit,
                )
            )

        @app.post(
            "/api/v1/organizations/{organization_id}/facilities/{facility_id}/cameras/{camera_id}/live-review-candidates/{event_id}/reviews",
            operation_id="submitLiveEventReview",
            response_model=LiveEventReviewResponse,
            responses={401: {"model": SafeContractError}, 403: {"model": SafeContractError}, 404: {"model": SafeContractError}, 422: {"model": SafeContractError}},
            summary="Append one idempotent two-step judgement to a verified scoped live candidate",
        )
        def submit_live_event_review(
            organization_id: OrganizationId,
            facility_id: FacilityId,
            camera_id: CameraId,
            event_id: EventId,
            request: LiveReviewSubmitRequest,
            session: Annotated[AuthenticatedHumanSession, Depends(authenticated_session)],
        ) -> LiveEventReviewResponse:
            try:
                submission = LiveReviewSubmission(
                    review_operation_id=request.review_operation_id,
                    primary_label=request.primary_label,
                    incorrect_cause=request.incorrect_cause,
                    note=request.note,
                )
            except (TypeError, ValueError) as error:
                raise LiveReviewError("review submission is invalid") from error
            return LiveEventReviewResponse.from_review(
                live_review_service.submit(
                    session=session,
                    scope=FacilityScope(organization_id=organization_id, facility_id=facility_id),
                    camera_id=camera_id,
                    event_id=event_id,
                    submission=submission,
                )
            )

        @app.post(
            "/api/v1/organizations/{organization_id}/facilities/{facility_id}/cameras/{camera_id}/live-review-candidates/{event_id}/playback-grant",
            operation_id="createLiveReviewPlaybackGrant",
            response_model=EvidencePlaybackGrantResponse,
            responses={401: {"model": SafeContractError}, 403: {"model": SafeContractError}, 404: {"model": SafeContractError}, 422: {"model": SafeContractError}},
            summary="Create an audited exact-version playback grant for one eligible live candidate",
        )
        def create_live_review_playback_grant(
            organization_id: OrganizationId,
            facility_id: FacilityId,
            camera_id: CameraId,
            event_id: EventId,
            session: Annotated[AuthenticatedHumanSession, Depends(authenticated_session)],
        ) -> EvidencePlaybackGrantResponse:
            return EvidencePlaybackGrantResponse.from_grant(
                live_review_service.create_playback_grant(
                    session=session,
                    scope=FacilityScope(organization_id=organization_id, facility_id=facility_id),
                    camera_id=camera_id,
                    event_id=event_id,
                )
            )

        @app.get(
            "/api/v1/organizations/{organization_id}/facilities/{facility_id}/cameras/{camera_id}/live-review-report",
            operation_id="getLiveReviewReport",
            response_model=LiveReviewReportResponse,
            responses={401: {"model": SafeContractError}, 403: {"model": SafeContractError}},
            summary="Read a bounded one-camera shadow review report without performance claims",
        )
        def get_live_review_report(
            organization_id: OrganizationId,
            facility_id: FacilityId,
            camera_id: CameraId,
            procedure_id: Annotated[str, Query(min_length=1, max_length=128)],
            session: Annotated[AuthenticatedHumanSession, Depends(authenticated_session)],
            gap_limit: Annotated[int, Query(ge=1, le=200)] = 100,
        ) -> LiveReviewReportResponse:
            return LiveReviewReportResponse.from_report(
                live_review_service.report(
                    session=session,
                    scope=FacilityScope(organization_id=organization_id, facility_id=facility_id),
                    camera_id=camera_id,
                    procedure_id=procedure_id,
                    gap_limit=gap_limit,
                )
            )

    return app


def _enrollment_result(
    pairing: PendingPairing | ConfirmedPairing,
) -> EnrollmentPending | EnrollmentConfirmed:
    if isinstance(pairing, PendingPairing):
        return EnrollmentPending(confirmation_expires_at=pairing.confirmation_expires_at)
    return EnrollmentConfirmed(
        assigned_scope=pairing.assigned_scope,
        device_certificate=pairing.device_certificate,
        control_endpoint=pairing.control_endpoint,
    )


def create_human_api(
    authenticator: HumanSessionAuthenticator,
    *,
    administration_service: AdministrationService | None = None,
    credential_service: CameraCredentialService | None = None,
    health_service: PlatformHealthService | None = None,
    setup_service: FacilitySetupService | None = None,
    operations_service: OperationsAdministrationService | None = None,
    setup_operations_service: CameraSetupOperationService | None = None,
    evidence_playback_service: EvidencePlaybackService | None = None,
    location_profile_service: CameraLocationProfileService | None = None,
    live_shadow_configuration_service: LiveShadowConfigurationService | None = None,
    camera_operation_service: CameraOperationProjectionService | None = None,
    live_review_service: LiveReviewService | None = None,
) -> FastAPI:
    """Create the current human-only API surface with an injected authenticator."""

    return create_cloud_api(
        authenticator,
        administration_service=administration_service,
        credential_service=credential_service,
        health_service=health_service,
        setup_service=setup_service,
        operations_service=operations_service,
        setup_operations_service=setup_operations_service,
        evidence_playback_service=evidence_playback_service,
        location_profile_service=location_profile_service,
        live_shadow_configuration_service=live_shadow_configuration_service,
        camera_operation_service=camera_operation_service,
        live_review_service=live_review_service,
    )


def create_lambda_handler(
    authenticator: HumanSessionAuthenticator,
    *,
    pairing_service: EnrollmentPairingService | None = None,
    credential_service: CameraCredentialService | None = None,
    credential_delivery_service: CredentialDeliveryService | None = None,
    health_service: PlatformHealthService | None = None,
    administration_service: AdministrationService | None = None,
    setup_service: FacilitySetupService | None = None,
    operations_service: OperationsAdministrationService | None = None,
    setup_operations_service: CameraSetupOperationService | None = None,
    evidence_playback_service: EvidencePlaybackService | None = None,
    location_profile_service: CameraLocationProfileService | None = None,
    live_shadow_configuration_service: LiveShadowConfigurationService | None = None,
    camera_operation_service: CameraOperationProjectionService | None = None,
    live_review_service: LiveReviewService | None = None,
) -> Any:
    """Create the thin API Gateway/Lambda adapter around the modular cloud app."""

    return Mangum(
        create_cloud_api(
            authenticator,
            pairing_service=pairing_service,
            credential_service=credential_service,
            credential_delivery_service=credential_delivery_service,
            health_service=health_service,
            administration_service=administration_service,
            setup_service=setup_service,
            operations_service=operations_service,
            setup_operations_service=setup_operations_service,
            evidence_playback_service=evidence_playback_service,
            location_profile_service=location_profile_service,
            live_shadow_configuration_service=live_shadow_configuration_service,
            camera_operation_service=camera_operation_service,
            live_review_service=live_review_service,
        ),
        lifespan="off",
    )


__all__ = [
    "API_TITLE",
    "API_VERSION",
    "CORRELATION_HEADER",
    "AdministrationContextResponse",
    "AdministrationOrganizationResponse",
    "AgentInstallationSetupResponse",
    "CameraCoverageGapResponse",
    "CameraCreateRequest",
    "CameraOperationResponse",
    "CameraSetupOperationResponse",
    "CameraSetupResponse",
    "ConfigurationDiagnosticsResponse",
    "CreatedPairingChallengeResponse",
    "CredentialWriteRequest",
    "EnrollmentPairingService",
    "EvidencePlaybackGrantResponse",
    "FacilityCreateRequest",
    "FacilityResponse",
    "FacilitySetupResponse",
    "HumanSessionResponse",
    "LiveEventReviewResponse",
    "LiveReviewCandidateResponse",
    "LiveReviewCoverageGapResponse",
    "LiveReviewReportResponse",
    "LiveReviewSubmitRequest",
    "LiveShadowConfigurationResponse",
    "LiveShadowConfirmationResponse",
    "LiveShadowControlRequest",
    "LiveShadowPreviewRequest",
    "LiveShadowPreviewResponse",
    "LiveShadowPublishRequest",
    "LocationProfileCreateRequest",
    "LocationProfileResponse",
    "OutboxDiagnosticsResponse",
    "PairingChallengeStatusResponse",
    "PlatformHealthResponse",
    "SetupSnapshotOperationRequest",
    "SiteAgentCreateRequest",
    "SiteAgentSetupResponse",
    "SourceTestOperationRequest",
    "create_cloud_api",
    "create_human_api",
    "create_lambda_handler",
]
