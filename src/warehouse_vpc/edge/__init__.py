"""Phase 1 site-agent boundaries.

The existing ``warehouse_vpc.agent`` package remains the Phase 0 recorded-video
implementation. The edge operational store is separate from the Phase 0 review
database; the supervisor invokes that implementation through an adapter.
"""

from importlib import import_module
from typing import TYPE_CHECKING

from warehouse_vpc.edge.store import (
    CURRENT_SCHEMA_VERSION,
    DEFAULT_BUSY_TIMEOUT_MS,
    EdgeMigrationError,
    EdgeOperationalStore,
    EdgeQueryResult,
    EdgeTransaction,
    InvalidEdgeSchemaError,
    NewerEdgeSchemaError,
    Phase0ImportRequiredError,
    Phase0ReviewSnapshot,
    Phase0ReviewStoreSource,
)

if TYPE_CHECKING:
    from warehouse_vpc.edge.recorded_adapter import (
        RecordedExecutionSummary,
        RecordedJobOutcome,
        RecordedJobStatus,
        RecordedVideoExecutionAdapter,
    )

_RECORDED_ADAPTER_EXPORTS = frozenset(
    {
        "RecordedExecutionSummary",
        "RecordedJobOutcome",
        "RecordedJobStatus",
        "RecordedVideoExecutionAdapter",
    }
)


def __getattr__(name: str) -> object:
    """Load the Phase 0 recorded adapter only for callers that need it."""
    if name in _RECORDED_ADAPTER_EXPORTS:
        recorded_adapter = import_module("warehouse_vpc.edge.recorded_adapter")
        return getattr(recorded_adapter, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


from warehouse_vpc.edge.configuration import (
    ConfigurationApplicationResult,
    ConfigurationPollingUnavailable,
    ConfigurationPollTransport,
    EdgeConfigurationError,
    EdgeConfigurationService,
)
from warehouse_vpc.edge.configuration_acknowledgement import (
    ConfigurationAcknowledgementOutboxItem,
    ConfigurationAcknowledgementTransport,
    EdgeConfigurationAcknowledgementError,
    EdgeConfigurationAcknowledgementService,
)
from warehouse_vpc.edge.credential_delivery import (
    CredentialDeliveryTransport,
    EdgeCredentialDeliveryError,
    EdgeCredentialDeliveryService,
    ReceivedCredential,
)
from warehouse_vpc.edge.credential_lifecycle import (
    CredentialLifecycleResult,
    CredentialLifecycleTransport,
    EdgeCredentialLifecycleError,
    EdgeCredentialLifecycleService,
)
from warehouse_vpc.edge.heartbeat import (
    DEFAULT_HEARTBEAT_CADENCE,
    EdgeHeartbeatError,
    EdgeHeartbeatService,
    HeartbeatPolicy,
    HeartbeatPublishResult,
    collect_local_heartbeat_facts,
)
from warehouse_vpc.edge.heartbeat_delivery import (
    EdgeHeartbeatDeliveryError,
    EdgeHeartbeatDeliveryService,
    HeartbeatDeliveryResult,
    HeartbeatDeliveryTransport,
)
from warehouse_vpc.edge.live_evidence import (
    AnnotatedMp4ClipEncoder,
    LiveEvidenceBlockCode,
    LiveEvidenceFinalizationError,
    LiveEvidenceFinalizationResult,
    LiveEvidenceFinalizationState,
    LiveEvidenceFinalizer,
    LiveEvidenceObserver,
    LiveEvidencePolicy,
    TriggeredClipEncoder,
    TriggeredClipRequest,
)
from warehouse_vpc.edge.live_execution import (
    BoundedLatestFrameQueue,
    ClockObservation,
    ClockTrustPolicy,
    ContinuousLiveShadowAdapter,
    EvidenceRing,
    LiveCandidateObservation,
    LiveExecutionPolicy,
    LiveExecutionSummary,
    LiveSafeState,
    LiveSourceAuthenticationFailed,
    LiveSourceFrame,
    LiveSourceStale,
    LiveSourceUnavailable,
    RuntimeMpsAdmission,
)
from warehouse_vpc.edge.live_overlay import (
    DEFAULT_LOCAL_DEVELOPMENT_OVERLAY_SETTINGS,
    LiveOverlay,
    LiveOverlayHandoffResult,
    LocalDevelopmentOverlay,
    LocalDevelopmentOverlaySettings,
    LocalOverlayWindow,
    OpenCvLocalOverlayWindow,
)
from warehouse_vpc.edge.live_source import (
    AddressResolver,
    DecodedSourceFrame,
    LiveSourceConnector,
    LiveSourceError,
    OpenedLiveSource,
    PinnedRtspTarget,
    PrivateNetworkPolicy,
    ProtectedLiveSource,
    RtspTransport,
    SourceAuthenticationError,
    SourceDecoderError,
    SourceMediaDescription,
    SourceRedirectError,
    SourceUnavailableError,
    SourceVideoCodec,
    SystemAddressResolver,
)
from warehouse_vpc.edge.live_state import (
    LiveBlockCode,
    LiveConfigurationApplicationState,
    LiveEdgeState,
    LiveEdgeStateError,
    LiveRecoveryResult,
    LiveRuntimeSnapshot,
    LiveSetupOperationState,
    LiveStateConflictError,
)
from warehouse_vpc.edge.outbox_sync import (
    EdgeOutboxDispatcher,
    EdgeOutboxSyncError,
    EdgeOutboxTransport,
    EvidenceManifestAuthorization,
    EvidenceUploadGrant,
    OutboxBackoffPolicy,
    OutboxDispatchResult,
)
from warehouse_vpc.edge.recovery import (
    BufferedHealthObservation,
    EdgeRecoveryCode,
    EdgeRecoveryError,
    EdgeRecoveryReport,
    EdgeRecoveryState,
    EdgeStoragePolicy,
    HealthBufferCapacityError,
    assess_edge_startup,
    enqueue_health_observation,
)
from warehouse_vpc.edge.supervisor import (
    AdapterResult,
    AdapterStatus,
    EdgeSupervisor,
    ExecutionAdapter,
    ServiceState,
    ShutdownCause,
    ShutdownRequest,
    SupervisorControl,
    SupervisorResult,
)

__all__ = [
    "CURRENT_SCHEMA_VERSION",
    "DEFAULT_BUSY_TIMEOUT_MS",
    "DEFAULT_HEARTBEAT_CADENCE",
    "DEFAULT_LOCAL_DEVELOPMENT_OVERLAY_SETTINGS",
    "AdapterResult",
    "AdapterStatus",
    "AddressResolver",
    "AnnotatedMp4ClipEncoder",
    "BoundedLatestFrameQueue",
    "BufferedHealthObservation",
    "ClockObservation",
    "ClockTrustPolicy",
    "ConfigurationAcknowledgementOutboxItem",
    "ConfigurationAcknowledgementTransport",
    "ConfigurationApplicationResult",
    "ConfigurationPollTransport",
    "ConfigurationPollingUnavailable",
    "ContinuousLiveShadowAdapter",
    "CredentialDeliveryTransport",
    "CredentialLifecycleResult",
    "CredentialLifecycleTransport",
    "DecodedSourceFrame",
    "EdgeConfigurationAcknowledgementError",
    "EdgeConfigurationAcknowledgementService",
    "EdgeConfigurationError",
    "EdgeConfigurationService",
    "EdgeCredentialDeliveryError",
    "EdgeCredentialDeliveryService",
    "EdgeCredentialLifecycleError",
    "EdgeCredentialLifecycleService",
    "EdgeHeartbeatDeliveryError",
    "EdgeHeartbeatDeliveryService",
    "EdgeHeartbeatError",
    "EdgeHeartbeatService",
    "EdgeMigrationError",
    "EdgeOperationalStore",
    "EdgeOutboxDispatcher",
    "EdgeOutboxSyncError",
    "EdgeOutboxTransport",
    "EdgeQueryResult",
    "EdgeRecoveryCode",
    "EdgeRecoveryError",
    "EdgeRecoveryReport",
    "EdgeRecoveryState",
    "EdgeStoragePolicy",
    "EdgeSupervisor",
    "EdgeTransaction",
    "EvidenceManifestAuthorization",
    "EvidenceRing",
    "EvidenceUploadGrant",
    "ExecutionAdapter",
    "HealthBufferCapacityError",
    "HeartbeatDeliveryResult",
    "HeartbeatDeliveryTransport",
    "HeartbeatPolicy",
    "HeartbeatPublishResult",
    "InvalidEdgeSchemaError",
    "LiveBlockCode",
    "LiveCandidateObservation",
    "LiveConfigurationApplicationState",
    "LiveEdgeState",
    "LiveEdgeStateError",
    "LiveEvidenceBlockCode",
    "LiveEvidenceFinalizationError",
    "LiveEvidenceFinalizationResult",
    "LiveEvidenceFinalizationState",
    "LiveEvidenceFinalizer",
    "LiveEvidenceObserver",
    "LiveEvidencePolicy",
    "LiveExecutionPolicy",
    "LiveExecutionSummary",
    "LiveOverlay",
    "LiveOverlayHandoffResult",
    "LiveRecoveryResult",
    "LiveRuntimeSnapshot",
    "LiveSafeState",
    "LiveSetupOperationState",
    "LiveSourceAuthenticationFailed",
    "LiveSourceConnector",
    "LiveSourceError",
    "LiveSourceFrame",
    "LiveSourceStale",
    "LiveSourceUnavailable",
    "LiveStateConflictError",
    "LocalDevelopmentOverlay",
    "LocalDevelopmentOverlaySettings",
    "LocalOverlayWindow",
    "NewerEdgeSchemaError",
    "OpenCvLocalOverlayWindow",
    "OpenedLiveSource",
    "OutboxBackoffPolicy",
    "OutboxDispatchResult",
    "Phase0ImportRequiredError",
    "Phase0ReviewSnapshot",
    "Phase0ReviewStoreSource",
    "PinnedRtspTarget",
    "PrivateNetworkPolicy",
    "ProtectedLiveSource",
    "ReceivedCredential",
    "RecordedExecutionSummary",
    "RecordedJobOutcome",
    "RecordedJobStatus",
    "RecordedVideoExecutionAdapter",
    "RtspTransport",
    "RuntimeMpsAdmission",
    "ServiceState",
    "ShutdownCause",
    "ShutdownRequest",
    "SourceAuthenticationError",
    "SourceDecoderError",
    "SourceMediaDescription",
    "SourceRedirectError",
    "SourceUnavailableError",
    "SourceVideoCodec",
    "SupervisorControl",
    "SupervisorResult",
    "SystemAddressResolver",
    "TriggeredClipEncoder",
    "TriggeredClipRequest",
    "assess_edge_startup",
    "collect_local_heartbeat_facts",
    "enqueue_health_observation",
]
