"""P2-016 durable, bounded camera-status delivery tests."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from tests.phase2.edge.test_live_control import _bundle
from tests.phase2.edge.test_setup_operations import _NOW, _paired_installation, _scope
from warehouse_vpc.contracts.envelope import ContractEnvelope
from warehouse_vpc.contracts.identity import IdentityKind, new_identity
from warehouse_vpc.contracts.live import (
    ClockSafetyCondition,
    CoverageGapReason,
    LiveCameraStatusDelivery,
    LiveShadowConfigurationBundle,
)
from warehouse_vpc.edge.installation import EdgeInstallation
from warehouse_vpc.edge.live_state import LiveBlockCode, LiveEdgeState
from warehouse_vpc.edge.live_status import LiveCameraStatusReporter, LiveStatusPolicy


@dataclass
class _Transport:
    unavailable: bool = False
    reports: list[ContractEnvelope[LiveCameraStatusDelivery]] = field(default_factory=list)

    def report(self, request: ContractEnvelope[LiveCameraStatusDelivery]) -> None:
        self.reports.append(request)
        if self.unavailable:
            raise RuntimeError("synthetic cloud outage")


def _acknowledged_state(
    tmp_path: Path, clock: list[datetime]
) -> tuple[EdgeInstallation, LiveEdgeState, LiveShadowConfigurationBundle]:
    installation, original_state = _paired_installation(tmp_path)
    state = LiveEdgeState(original_state._store, now=lambda: clock[0])
    bundle = _bundle()
    state.stage_configuration(bundle)
    state.acknowledge_configuration(_scope(), bundle.configuration_bundle_id)
    return installation, state, bundle


def test_status_delivery_uses_cadence_and_material_state_without_frame_telemetry(
    tmp_path: Path,
) -> None:
    clock = [_NOW]
    installation, state, bundle = _acknowledged_state(tmp_path, clock)
    transport = _Transport()
    reporter = LiveCameraStatusReporter(
        installation,
        state,
        transport,
        now=lambda: clock[0],
        policy=LiveStatusPolicy(timedelta(minutes=1)),
    )

    first = reporter.publish(_scope())
    assert first.disposition == "DELIVERED"
    assert transport.reports[-1].payload.observation.observed_state.value == "SHADOW_STARTING"
    assert reporter.publish(_scope()).disposition == "NOT_DUE"

    state.record_clock_safety(_scope(), ClockSafetyCondition.UNTRUSTED)
    clock[0] += timedelta(seconds=1)
    assert reporter.publish(_scope()).disposition == "DELIVERED"
    assert transport.reports[-1].payload.clock_safety is ClockSafetyCondition.UNTRUSTED
    state.record_clock_safety(_scope(), ClockSafetyCondition.TRUSTED)

    state.start_processing_run(_scope(), new_identity(IdentityKind.PROCESSING_RUN))
    state.open_stream_session(_scope(), new_identity(IdentityKind.STREAM_SESSION))
    state.record_observed_frame(_scope())
    clock[0] += timedelta(seconds=1)
    assert reporter.publish(_scope()).disposition == "DELIVERED"
    monitoring = transport.reports[-1].payload
    assert monitoring.observation.observed_state.value == "MONITORING"
    assert monitoring.observation.stream_session_id is not None
    assert monitoring.coverage_gap is None
    encoded = transport.reports[-1].canonical_bytes().lower()
    assert b"rtsp" not in encoded
    assert b"credential" not in encoded
    assert b"frame" not in encoded
    assert bundle.semantic_configuration.credential.credential_id.encode() not in encoded


def test_gap_open_close_and_cloud_retry_preserve_exact_operation_id(tmp_path: Path) -> None:
    clock = [_NOW]
    installation, state, _ = _acknowledged_state(tmp_path, clock)
    transport = _Transport()
    reporter = LiveCameraStatusReporter(installation, state, transport, now=lambda: clock[0])
    state.start_processing_run(_scope(), new_identity(IdentityKind.PROCESSING_RUN))
    state.open_stream_session(_scope(), new_identity(IdentityKind.STREAM_SESSION))
    state.record_observed_frame(_scope())
    assert reporter.publish(_scope()).disposition == "DELIVERED"

    clock[0] += timedelta(seconds=1)
    state.end_stream_session(_scope(), CoverageGapReason.SOURCE_UNAVAILABLE)
    transport.unavailable = True
    deferred = reporter.publish(_scope())
    assert deferred.disposition == "DELIVERY_DEFERRED"
    pending = transport.reports[-1]
    assert pending.payload.observation.observed_state.value == "SOURCE_UNAVAILABLE"
    assert pending.payload.coverage_gap is not None
    assert pending.payload.coverage_gap.ended_at is None

    state.start_processing_run(_scope(), new_identity(IdentityKind.PROCESSING_RUN))
    state.open_stream_session(_scope(), new_identity(IdentityKind.STREAM_SESSION))
    state.record_observed_frame(_scope())
    transport.unavailable = False
    retried = reporter.publish(_scope())
    assert retried.disposition == "DELIVERED"
    assert transport.reports[-1].operation.identity == pending.operation.identity
    assert transport.reports[-1].payload == pending.payload

    closed = reporter.publish(_scope())
    assert closed.disposition == "DELIVERED"
    closing = transport.reports[-1].payload
    assert closing.coverage_gap is not None and closing.coverage_gap.ended_at is not None
    assert closing.coverage_gap_operation_id == pending.payload.coverage_gap_operation_id


def test_processing_failure_status_preserves_exact_bounded_reason(tmp_path: Path) -> None:
    clock = [_NOW]
    installation, state, bundle = _acknowledged_state(tmp_path, clock)
    transport = _Transport()
    reporter = LiveCameraStatusReporter(installation, state, transport, now=lambda: clock[0])
    state.start_processing_run(_scope(), new_identity(IdentityKind.PROCESSING_RUN))
    state.open_stream_session(_scope(), new_identity(IdentityKind.STREAM_SESSION))

    state.acknowledge_configuration(
        _scope(),
        bundle.configuration_bundle_id,
        blocked=True,
        safe_block_code=LiveBlockCode.EVIDENCE_UNAVAILABLE,
    )

    assert reporter.publish(_scope()).disposition == "DELIVERED"
    report = transport.reports[-1].payload
    assert report.observation.observed_state.value == "EVIDENCE_UNAVAILABLE"
    assert report.observation.acknowledged_state is None
    assert report.coverage_gap is not None
    assert report.coverage_gap.reason is CoverageGapReason.EVIDENCE_UNAVAILABLE
    assert reporter.publish(_scope()).disposition == "NOT_DUE"
