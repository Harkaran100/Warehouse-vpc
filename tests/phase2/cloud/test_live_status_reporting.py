"""P2-016 authenticated live camera-status bridge tests."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from types import SimpleNamespace

from tests.phase2.cloud.test_camera_operations import (
    GAP_OPERATION,
    REPORT_FAILURE,
    REPORT_INITIAL,
    STREAM_SESSION,
    _agent_scope,
    _observation,
    _started_bundle,
)
from tests.phase2.cloud.test_location_profiles import NOW, _scope, _session
from warehouse_vpc.cloud.camera_operations import CameraOperationProjectionService
from warehouse_vpc.cloud.live_status_reporting import LiveStatusReportingService
from warehouse_vpc.cloud.repositories import CloudRepositoryStore
from warehouse_vpc.contracts.catalogue import (
    AdvertisedContractSupport,
    AgentCapabilityAdvertisement,
)
from warehouse_vpc.contracts.envelope import ContractEnvelope, OperationReference
from warehouse_vpc.contracts.identity import IdentityKind, new_identity
from warehouse_vpc.contracts.live import (
    LIVE_SHADOW_SCHEMA_VERSION,
    CameraObservedState,
    CameraOperationalObservation,
    ClockSafetyCondition,
    CoverageGap,
    CoverageGapReason,
    LiveCameraStatusDelivery,
)

pytest_plugins = ("tests.phase2.cloud.test_location_profiles",)


@dataclass
class _Authenticator:
    calls: list[bool]

    def authenticate(self, **kwargs: object) -> SimpleNamespace:
        self.calls.append(bool(kwargs.get("record_replay_receipt")))
        return SimpleNamespace(scope=_agent_scope())


def _advertisement() -> AgentCapabilityAdvertisement:
    return AgentCapabilityAdvertisement(
        agent_software_version="0.2.0",
        supported_contracts=(
            AdvertisedContractSupport(contract_name="live-shadow.status", schema_versions=(1,)),
        ),
    )


def _delivery(
    *,
    operation_id: str,
    observation: CameraOperationalObservation,
    gap: CoverageGap | None = None,
    gap_operation_id: str | None = None,
    clock_safety: ClockSafetyCondition = ClockSafetyCondition.TRUSTED,
) -> ContractEnvelope[LiveCameraStatusDelivery]:
    return ContractEnvelope[LiveCameraStatusDelivery].create(
        contract_name="live-shadow.status",
        schema_version=LIVE_SHADOW_SCHEMA_VERSION,
        operation=OperationReference(kind="live_shadow_status", identity=operation_id),
        scope=observation.scope,
        payload=LiveCameraStatusDelivery(
            correlation_id=new_identity(IdentityKind.CORRELATION),
            advertisement=_advertisement(),
            observation=observation,
            clock_safety=clock_safety,
            coverage_gap=gap,
            coverage_gap_operation_id=gap_operation_id,
        ),
        produced_at=NOW,
    )


def test_authenticated_status_reports_converge_out_of_order_without_generic_history(
    store: CloudRepositoryStore,
) -> None:
    clock = [NOW]
    bundle = _started_bundle(store, clock)
    operations = CameraOperationProjectionService(store, now=lambda: clock[0])
    authenticator = _Authenticator([])
    service = LiveStatusReportingService(operations, authenticator)  # type: ignore[arg-type]
    open_gap = CoverageGap(
        scope=bundle.semantic_configuration.scope,
        prior_stream_session_id=STREAM_SESSION,
        started_at=NOW + timedelta(seconds=30),
        reason=CoverageGapReason.SOURCE_UNAVAILABLE,
    )
    failed = _observation(
        bundle,
        observed_at=NOW + timedelta(seconds=30),
        state=CameraObservedState.SOURCE_UNAVAILABLE,
    )
    clock[0] = NOW + timedelta(seconds=30)
    service.report(
        certificate_principal="a" * 64,
        request=_delivery(
            operation_id=REPORT_FAILURE,
            observation=failed,
            gap=open_gap,
            gap_operation_id=GAP_OPERATION,
            clock_safety=ClockSafetyCondition.UNTRUSTED,
        ),
    )
    recovered = _observation(bundle, observed_at=NOW + timedelta(minutes=1))
    closed_gap = open_gap.model_copy(update={"ended_at": NOW + timedelta(minutes=1)})
    clock[0] = NOW + timedelta(minutes=1)
    service.report(
        certificate_principal="a" * 64,
        request=_delivery(
            operation_id=REPORT_INITIAL,
            observation=recovered,
            gap=closed_gap,
            gap_operation_id=GAP_OPERATION,
        ),
    )
    # A delayed original open message is stale for current state and a
    # duplicate for the already-closed gap; it cannot reopen coverage.
    clock[0] = NOW + timedelta(minutes=2)
    service.report(
        certificate_principal="a" * 64,
        request=_delivery(
            operation_id=new_identity(IdentityKind.OPERATION),
            observation=failed,
            gap=open_gap,
            gap_operation_id=GAP_OPERATION,
        ),
    )

    projection = operations.get(
        session=_session(),
        scope=_scope(),
        agent_installation_id=_agent_scope().agent_installation_id,
        camera_id=bundle.semantic_configuration.scope.camera_id,
    )
    assert projection.observation.observed_state is CameraObservedState.MONITORING
    assert projection.clock_safety is ClockSafetyCondition.TRUSTED
    assert projection.open_gap is None
    assert (
        len(
            operations.list_gaps(
                session=_session(),
                scope=_scope(),
                agent_installation_id=_agent_scope().agent_installation_id,
                camera_id=bundle.semantic_configuration.scope.camera_id,
            )
        )
        == 1
    )
    assert authenticator.calls == [False, False, False]
