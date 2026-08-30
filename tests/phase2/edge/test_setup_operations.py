"""P2-014 outbound setup-operation bridge tests with synthetic source seams."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from warehouse_vpc.contracts.envelope import ContractEnvelope, OperationReference
from warehouse_vpc.contracts.identity import IdentityKind, new_identity
from warehouse_vpc.contracts.live import (
    LIVE_SHADOW_SCHEMA_VERSION,
    CameraObservedState,
    CredentialReference,
    DesiredLiveState,
    FrameSpace,
    SafeDiagnostic,
    SetupOperationPollRequest,
    SetupOperationPollResponse,
    SetupOperationResultDelivery,
    SetupOperationTerminalState,
    SetupSnapshotRequest,
    SetupSnapshotResult,
    SourceCodec,
    SourceTestFacts,
    SourceTestRequest,
    SourceTestResult,
)
from warehouse_vpc.contracts.scope import AgentInstallationScope, CameraScope
from warehouse_vpc.edge.installation import (
    EdgeInstallation,
    EdgeStatePaths,
    InstallationPairingState,
    InstallationRecord,
)
from warehouse_vpc.edge.live_state import LiveEdgeState, LiveRuntimeSnapshot
from warehouse_vpc.edge.setup_operations import LiveSetupOperationExecutor
from warehouse_vpc.edge.store import EdgeOperationalStore

_NOW = datetime(2026, 8, 24, tzinfo=UTC)
_ORG = "org_" + "a" * 32
_FACILITY = "fac_" + "b" * 32
_AGENT = "agent_" + "c" * 32
_INSTALLATION = "inst_" + "d" * 32
_CAMERA = "cam_" + "e" * 32
_CREDENTIAL = "cred_" + "f" * 32


def _scope() -> CameraScope:
    return CameraScope(
        organization_id=_ORG,
        facility_id=_FACILITY,
        site_agent_id=_AGENT,
        agent_installation_id=_INSTALLATION,
        camera_id=_CAMERA,
    )


def _installation_scope() -> AgentInstallationScope:
    return AgentInstallationScope(
        organization_id=_ORG,
        facility_id=_FACILITY,
        site_agent_id=_AGENT,
        agent_installation_id=_INSTALLATION,
    )


def _source_request(operation_id: str | None = None) -> SourceTestRequest:
    return SourceTestRequest(
        operation_id=operation_id or new_identity(IdentityKind.OPERATION),
        scope=_scope(),
        credential=CredentialReference(credential_id=_CREDENTIAL, credential_version=1),
        requested_at=_NOW,
        expires_at=_NOW + timedelta(minutes=10),
    )


def _snapshot_request(operation_id: str | None = None) -> SetupSnapshotRequest:
    return SetupSnapshotRequest(
        operation_id=operation_id or new_identity(IdentityKind.OPERATION),
        scope=_scope(),
        credential=CredentialReference(credential_id=_CREDENTIAL, credential_version=1),
        successful_source_test_operation_id=new_identity(IdentityKind.OPERATION),
        expected_frame_space=FrameSpace(width=1280, height=720),
        requested_at=_NOW,
        expires_at=_NOW + timedelta(minutes=10),
    )


def _paired_installation(tmp_path: Path) -> tuple[EdgeInstallation, LiveEdgeState]:
    paths = EdgeStatePaths.prepare(tmp_path / "edge-state")
    with EdgeOperationalStore(paths.database_path) as store, store.transaction() as tx:
        tx.execute(
            """INSERT INTO agent_installations(
                   agent_installation_id, organization_id, facility_id, site_agent_id,
                   pairing_state, schema_version, created_at, updated_at
               ) VALUES (?, ?, ?, ?, 'PAIRED', 1, ?, ?)""",
            (_INSTALLATION, _ORG, _FACILITY, _AGENT, "2026-08-24T00:00:00Z", "2026-08-24T00:00:00Z"),
        )
        tx.execute(
            """INSERT INTO cameras(
                   camera_id, agent_installation_id, organization_id, facility_id, schema_version, created_at
               ) VALUES (?, ?, ?, ?, 1, ?)""",
            (_CAMERA, _INSTALLATION, _ORG, _FACILITY, "2026-08-24T00:00:00Z"),
        )
    installation = EdgeInstallation(
        paths,
        InstallationRecord(
            installation_id=_INSTALLATION,
            pairing_state=InstallationPairingState.PAIRED,
            organization_id=_ORG,
            facility_id=_FACILITY,
            site_agent_id=_AGENT,
            created_at="2026-08-24T00:00:00Z",
            updated_at="2026-08-24T00:00:00Z",
        ),
    )
    return installation, LiveEdgeState(EdgeOperationalStore(paths.database_path), now=lambda: _NOW)


@dataclass
class _Source:
    calls: int = 0
    current: bool = True

    def test(self, request: SourceTestRequest) -> SourceTestResult:
        self.calls += 1
        return SourceTestResult(
            operation_id=request.operation_id,
            scope=request.scope,
            terminal_state=SetupOperationTerminalState.SUCCEEDED,
            observed_at=_NOW,
            fresh_until=_NOW + timedelta(minutes=5),
            facts=SourceTestFacts(
                frame_space=FrameSpace(width=1280, height=720),
                codec=SourceCodec.H264,
                sampled_frame_count=12,
                sampled_cadence_milliseconds=33,
            ),
        )

    def credential_is_current(self, _request: SetupSnapshotRequest) -> bool:
        return self.current


@dataclass
class _Snapshot:
    calls: int = 0
    fail: bool = False
    credential_to_rotate: _Source | None = None

    def capture(
        self,
        request: SetupSnapshotRequest,
        _state: LiveEdgeState,
    ) -> SetupSnapshotResult:
        self.calls += 1
        if self.fail:
            raise RuntimeError("synthetic encoder or object failure")
        if self.credential_to_rotate is not None:
            self.credential_to_rotate.current = False
        return SetupSnapshotResult(
            operation_id=request.operation_id,
            scope=request.scope,
            terminal_state=SetupOperationTerminalState.SUCCEEDED,
            observed_at=_NOW,
            fresh_until=_NOW,
            evidence_id="evd_" + "1" * 32,
        )


class _Transport:
    def __init__(self, operation: SourceTestRequest | SetupSnapshotRequest | None) -> None:
        self.operation = operation
        self.polls: list[ContractEnvelope[SetupOperationPollRequest]] = []
        self.reports: list[ContractEnvelope[SetupOperationResultDelivery]] = []
        self.fail_report = False
        self.substitute_scope = False

    def poll(
        self, request: ContractEnvelope[SetupOperationPollRequest]
    ) -> ContractEnvelope[SetupOperationPollResponse]:
        self.polls.append(request)
        scope = _installation_scope()
        if self.substitute_scope:
            scope = scope.model_copy(update={"facility_id": "fac_" + "9" * 32})
        return ContractEnvelope[SetupOperationPollResponse].create(
            contract_name="live-shadow.setup-operation",
            schema_version=LIVE_SHADOW_SCHEMA_VERSION,
            operation=OperationReference(
                kind="live_shadow_setup_operation", identity=new_identity(IdentityKind.OPERATION)
            ),
            scope=scope,
            payload=SetupOperationPollResponse(
                request_message_id=request.message_id, operation=self.operation
            ),
            produced_at=_NOW,
        )

    def report_result(self, request: ContractEnvelope[SetupOperationResultDelivery]) -> None:
        self.reports.append(request)
        if self.fail_report:
            raise RuntimeError("synthetic response loss")


def _executor(
    installation: EdgeInstallation,
    state: LiveEdgeState,
    source: _Source,
    snapshot: _Snapshot,
    transport: _Transport,
) -> LiveSetupOperationExecutor:
    return LiveSetupOperationExecutor(
        installation,
        state,
        source,
        snapshot,
        transport,
        now=lambda: _NOW,
    )


def test_lost_result_response_retries_durable_receipt_without_reopening_source(tmp_path: Path) -> None:
    installation, state = _paired_installation(tmp_path)
    source = _Source()
    snapshot = _Snapshot()
    transport = _Transport(_source_request())
    executor = _executor(installation, state, source, snapshot, transport)

    transport.fail_report = True
    first = executor.poll_once()
    transport.fail_report = False
    second = executor.poll_once()

    assert first.disposition == "DELIVERY_DEFERRED"
    assert second.disposition == "DELIVERED"
    assert source.calls == 1
    assert len(transport.reports) == 2
    assert transport.reports[0].payload.result == transport.reports[1].payload.result


def test_monitoring_camera_returns_busy_without_opening_source_or_snapshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    installation, state = _paired_installation(tmp_path)
    source = _Source()
    snapshot = _Snapshot()
    transport = _Transport(_source_request())
    monkeypatch.setattr(
        state,
        "snapshot",
        lambda scope: LiveRuntimeSnapshot(
            scope=scope,
            configuration_bundle_id="cfg_" + "0" * 32,
            requested_state=DesiredLiveState.SHADOW,
            acknowledged_state=DesiredLiveState.SHADOW,
            observed_state=CameraObservedState.MONITORING.value,
            processing_run_id="run_" + "0" * 32,
            stream_session_id="stream_" + "0" * 32,
            last_observed_at=None,
            last_transition_reason=None,
        ),
    )

    result = _executor(installation, state, source, snapshot, transport).poll_once()

    assert result.terminal_state is SetupOperationTerminalState.CAMERA_BUSY
    assert source.calls == 0
    assert snapshot.calls == 0
    assert transport.reports[0].payload.result.diagnostics == (SafeDiagnostic(code="CAMERA_BUSY"),)


def test_snapshot_rechecks_current_credential_and_never_calls_capture_when_rotated(tmp_path: Path) -> None:
    installation, state = _paired_installation(tmp_path)
    source = _Source(current=False)
    snapshot = _Snapshot()
    transport = _Transport(_snapshot_request())

    result = _executor(installation, state, source, snapshot, transport).poll_once()

    assert result.terminal_state is SetupOperationTerminalState.FAILED
    assert snapshot.calls == 0
    receipt = transport.reports[0].payload.result
    assert isinstance(receipt, SetupSnapshotResult)
    assert receipt.diagnostics == (SafeDiagnostic(code="SOURCE_UNAVAILABLE"),)


def test_snapshot_rechecks_credential_after_capture_before_reporting_success(
    tmp_path: Path,
) -> None:
    installation, state = _paired_installation(tmp_path)
    source = _Source()
    snapshot = _Snapshot(credential_to_rotate=source)
    transport = _Transport(_snapshot_request())

    result = _executor(installation, state, source, snapshot, transport).poll_once()

    assert snapshot.calls == 1
    assert result.terminal_state is SetupOperationTerminalState.FAILED
    assert isinstance(transport.reports[0].payload.result, SetupSnapshotResult)
    assert transport.reports[0].payload.result.evidence_id is None


def test_snapshot_capture_failure_records_only_a_safe_terminal_receipt(tmp_path: Path) -> None:
    installation, state = _paired_installation(tmp_path)
    source = _Source()
    snapshot = _Snapshot(fail=True)
    transport = _Transport(_snapshot_request())

    result = _executor(installation, state, source, snapshot, transport).poll_once()

    assert result.disposition == "DELIVERED"
    assert result.terminal_state is SetupOperationTerminalState.FAILED
    assert snapshot.calls == 1
    receipt = transport.reports[0].payload.result
    assert isinstance(receipt, SetupSnapshotResult)
    assert receipt.evidence_id is None
    assert receipt.diagnostics == (SafeDiagnostic(code="SOURCE_UNAVAILABLE"),)
    with EdgeOperationalStore(installation.paths.database_path) as store:
        stored = store.fetch_one("SELECT canonical_result FROM live_setup_operation_receipts")
        assert stored is not None
        assert b"encoder" not in bytes(stored[0])
        assert b"object" not in bytes(stored[0])


def test_substituted_cloud_scope_is_rejected_before_any_source_work(tmp_path: Path) -> None:
    installation, state = _paired_installation(tmp_path)
    source = _Source()
    snapshot = _Snapshot()
    transport = _Transport(_source_request())
    transport.substitute_scope = True

    with pytest.raises(Exception, match="setup operation response is invalid"):
        _executor(installation, state, source, snapshot, transport).poll_once()

    assert source.calls == 0
    assert snapshot.calls == 0
    assert transport.reports == []


def test_empty_poll_neither_opens_source_nor_creates_receipt(tmp_path: Path) -> None:
    installation, state = _paired_installation(tmp_path)
    source = _Source()
    snapshot = _Snapshot()
    transport = _Transport(None)

    result = _executor(installation, state, source, snapshot, transport).poll_once()

    assert result.disposition == "NO_OPERATION"
    assert source.calls == 0
    assert snapshot.calls == 0
    assert transport.reports == []
    with EdgeOperationalStore(installation.paths.database_path) as store:
        assert store.fetch_one("SELECT COUNT(*) FROM live_setup_operation_receipts") == (0,)
