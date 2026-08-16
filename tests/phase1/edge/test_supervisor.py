from __future__ import annotations

import datetime
import signal
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from warehouse_vpc.agent import AgentFatalError, ClipResult, RecordedUploadJob
from warehouse_vpc.edge import (
    AdapterResult,
    AdapterStatus,
    EdgeSupervisor,
    RecordedExecutionSummary,
    RecordedJobStatus,
    RecordedVideoExecutionAdapter,
    ServiceState,
    ShutdownCause,
    ShutdownRequest,
    SupervisorControl,
    SupervisorResult,
)


@dataclass(frozen=True)
class _FakePayload:
    value: str


class _FakeAdapter:
    def __init__(self, result: AdapterResult[_FakePayload]) -> None:
        self.result = result
        self.execute_calls = 0
        self.requests: list[ShutdownRequest] = []

    def execute(self, _control: SupervisorControl) -> AdapterResult[_FakePayload]:
        self.execute_calls += 1
        return self.result

    def request_shutdown(self, request: ShutdownRequest) -> None:
        self.requests.append(request)


class _CooperativeAdapter:
    def __init__(self) -> None:
        self.started = threading.Event()
        self.stop = threading.Event()
        self.requests: list[ShutdownRequest] = []

    def execute(self, control: SupervisorControl) -> AdapterResult[_FakePayload]:
        self.started.set()
        assert self.stop.wait(1)
        assert control.shutdown_requested
        return AdapterResult(AdapterStatus.INTERRUPTED, _FakePayload("stopped"))

    def request_shutdown(self, request: ShutdownRequest) -> None:
        self.requests.append(request)
        self.stop.set()


class _HangingAdapter:
    def __init__(self) -> None:
        self.started = threading.Event()
        self.release = threading.Event()

    def execute(self, _control: SupervisorControl) -> AdapterResult[_FakePayload]:
        self.started.set()
        self.release.wait(2)
        return AdapterResult(AdapterStatus.INTERRUPTED, _FakePayload("late"))

    def request_shutdown(self, _request: ShutdownRequest) -> None:
        return


class _RejectingShutdownAdapter(_HangingAdapter):
    def request_shutdown(self, _request: ShutdownRequest) -> None:
        raise RuntimeError("rtsp://admin:secret@example.invalid")


class _ExplodingAdapter:
    def execute(self, _control: SupervisorControl) -> AdapterResult[_FakePayload]:
        raise RuntimeError("rtsp://admin:secret@example.invalid")

    def request_shutdown(self, _request: ShutdownRequest) -> None:
        return


class _FakeLease:
    def __init__(
        self,
        *,
        failure: Exception | None = None,
        release_failure: Exception | None = None,
    ) -> None:
        self.failure = failure
        self.release_failure = release_failure
        self.acquire_calls = 0
        self.release_calls = 0

    def acquire(self) -> None:
        self.acquire_calls += 1
        if self.failure is not None:
            raise self.failure

    def release(self) -> None:
        self.release_calls += 1
        if self.release_failure is not None:
            raise self.release_failure


def _job(name: str = "sample.mp4") -> RecordedUploadJob:
    return RecordedUploadJob(
        source_path=Path(name),
        camera_id="sample",
        wall_start=datetime.datetime(2026, 8, 15, tzinfo=datetime.UTC),
    )


def test_supervisor_runs_fake_adapter_through_explicit_lifecycle() -> None:
    adapter = _FakeAdapter(AdapterResult(AdapterStatus.COMPLETED, _FakePayload("done")))
    supervisor = EdgeSupervisor(adapter)

    result = supervisor.run()

    assert result.succeeded
    assert result.adapter_result == adapter.result
    assert result.shutdown_request is None
    assert supervisor.state_history == (
        ServiceState.NEW,
        ServiceState.STARTING,
        ServiceState.RUNNING,
        ServiceState.STOPPED,
    )
    assert adapter.execute_calls == 1


def test_supervisor_cooperatively_stops_continuous_style_adapter() -> None:
    adapter = _CooperativeAdapter()
    supervisor = EdgeSupervisor(adapter, shutdown_timeout_s=0.5, poll_interval_s=0.005)
    results: list[SupervisorResult[_FakePayload]] = []
    runner = threading.Thread(target=lambda: results.append(supervisor.run()))
    runner.start()
    assert adapter.started.wait(1)
    state_deadline = time.monotonic() + 1
    while supervisor.state is ServiceState.STARTING and time.monotonic() < state_deadline:
        time.sleep(0.001)
    assert supervisor.state is ServiceState.RUNNING

    assert supervisor.request_shutdown(ShutdownCause.SIGTERM, signal_number=signal.SIGTERM)
    assert not supervisor.request_shutdown(ShutdownCause.OPERATOR)
    runner.join(timeout=1)

    assert not runner.is_alive()
    result = results[0]
    assert result.succeeded
    assert result.adapter_result is not None
    assert result.adapter_result.status is AdapterStatus.INTERRUPTED
    assert result.shutdown_request is not None
    assert result.shutdown_request.cause is ShutdownCause.SIGTERM
    assert len(adapter.requests) == 1
    assert supervisor.state_history == (
        ServiceState.NEW,
        ServiceState.STARTING,
        ServiceState.RUNNING,
        ServiceState.STOPPING,
        ServiceState.STOPPED,
    )


def test_shutdown_requested_before_run_does_not_start_adapter() -> None:
    adapter = _FakeAdapter(AdapterResult(AdapterStatus.COMPLETED, _FakePayload("unused")))
    supervisor = EdgeSupervisor(adapter)

    assert supervisor.request_shutdown()
    result = supervisor.run()

    assert result.succeeded
    assert result.adapter_result is None
    assert adapter.execute_calls == 0
    assert supervisor.state_history == (
        ServiceState.NEW,
        ServiceState.STOPPING,
        ServiceState.STOPPED,
    )


def test_non_cooperative_adapter_hits_bounded_shutdown_deadline() -> None:
    adapter = _HangingAdapter()
    supervisor = EdgeSupervisor(adapter, shutdown_timeout_s=0.1, poll_interval_s=0.005)
    results: list[SupervisorResult[_FakePayload]] = []
    runner = threading.Thread(target=lambda: results.append(supervisor.run()))
    runner.start()
    assert adapter.started.wait(1)

    started = time.monotonic()
    assert supervisor.request_shutdown()
    runner.join(timeout=0.5)
    elapsed = time.monotonic() - started
    adapter.release.set()

    assert not runner.is_alive()
    assert elapsed < 0.4
    result = results[0]
    assert result.state is ServiceState.FAILED
    assert result.failure_code == "shutdown_timeout"


def test_shutdown_delivery_failure_is_bounded_and_does_not_reflect_exception() -> None:
    adapter = _RejectingShutdownAdapter()
    supervisor = EdgeSupervisor(adapter, shutdown_timeout_s=0.1, poll_interval_s=0.005)
    results: list[SupervisorResult[_FakePayload]] = []
    runner = threading.Thread(target=lambda: results.append(supervisor.run()))
    runner.start()
    assert adapter.started.wait(1)

    assert supervisor.request_shutdown()
    runner.join(timeout=0.5)
    adapter.release.set()

    assert not runner.is_alive()
    assert results[0].failure_code == "shutdown_timeout"
    assert results[0].failure_message is not None
    assert "shutdown request delivery failed" in results[0].failure_message
    assert "secret" not in results[0].failure_message


def test_adapter_exception_becomes_failed_service_state() -> None:
    supervisor = EdgeSupervisor(_ExplodingAdapter())

    result = supervisor.run()

    assert result.state is ServiceState.FAILED
    assert result.failure_code == "adapter_exception"
    assert result.failure_message == "execution adapter raised RuntimeError"
    assert "secret" not in result.failure_message


def test_supervisor_and_adapter_result_validate_invalid_inputs() -> None:
    adapter = _FakeAdapter(AdapterResult(AdapterStatus.COMPLETED, _FakePayload("done")))
    with pytest.raises(ValueError, match="shutdown_timeout_s"):
        EdgeSupervisor(adapter, shutdown_timeout_s=0)
    with pytest.raises(ValueError, match="failure_code"):
        AdapterResult(AdapterStatus.FAILED, _FakePayload("bad"))
    with pytest.raises(ValueError, match="cannot include failure"):
        AdapterResult(
            AdapterStatus.COMPLETED,
            _FakePayload("bad"),
            failure_code="bad",
            failure_message="bad",
        )
    with pytest.raises(ValueError, match="bounded lowercase token"):
        AdapterResult(
            AdapterStatus.FAILED,
            _FakePayload("bad"),
            failure_code="Not Stable",
            failure_message="bad",
        )


def test_supervisor_is_one_use_and_terminal_shutdown_is_ignored() -> None:
    adapter = _FakeAdapter(AdapterResult(AdapterStatus.COMPLETED, _FakePayload("done")))
    supervisor = EdgeSupervisor(adapter)
    supervisor.run()

    assert not supervisor.request_shutdown()
    with pytest.raises(RuntimeError, match="only be run once"):
        supervisor.run()


def test_supervisor_holds_runtime_lease_only_while_normal_execution_is_active() -> None:
    lease = _FakeLease()
    supervisor = EdgeSupervisor(
        _FakeAdapter(AdapterResult(AdapterStatus.COMPLETED, _FakePayload("done"))),
        runtime_lease=lease,
    )

    result = supervisor.run()

    assert result.succeeded
    assert lease.acquire_calls == 1
    assert lease.release_calls == 1


def test_supervisor_refuses_to_run_when_installation_lease_is_unavailable() -> None:
    lease = _FakeLease(failure=RuntimeError("held elsewhere"))
    adapter = _FakeAdapter(AdapterResult(AdapterStatus.COMPLETED, _FakePayload("unused")))

    result = EdgeSupervisor(adapter, runtime_lease=lease).run()

    assert result.state is ServiceState.FAILED
    assert result.failure_code == "installation_lease_unavailable"
    assert adapter.execute_calls == 0
    assert lease.release_calls == 0


def test_supervisor_reports_a_safe_failure_when_runtime_lease_release_fails() -> None:
    lease = _FakeLease(release_failure=OSError("no details exposed"))

    result = EdgeSupervisor(
        _FakeAdapter(AdapterResult(AdapterStatus.COMPLETED, _FakePayload("done"))),
        runtime_lease=lease,
    ).run()

    assert result.state is ServiceState.FAILED
    assert result.failure_code == "installation_lease_release_failed"
    assert result.failure_message == "edge installation lease could not be released safely"
    assert "details" not in result.failure_message
    assert lease.acquire_calls == 1
    assert lease.release_calls == 1


def test_shutdown_timeout_keeps_runtime_lease_until_host_termination() -> None:
    adapter = _HangingAdapter()
    lease = _FakeLease()
    supervisor = EdgeSupervisor(
        adapter,
        shutdown_timeout_s=0.1,
        poll_interval_s=0.005,
        runtime_lease=lease,
    )
    results: list[SupervisorResult[_FakePayload]] = []
    runner = threading.Thread(target=lambda: results.append(supervisor.run()))
    runner.start()
    assert adapter.started.wait(1)

    assert supervisor.request_shutdown()
    runner.join(timeout=0.5)
    adapter.release.set()

    assert not runner.is_alive()
    assert results[0].failure_code == "shutdown_timeout"
    assert lease.acquire_calls == 1
    assert lease.release_calls == 0


def test_recorded_adapter_preserves_layer_nine_batch_semantics() -> None:
    first = _job("first.mp4")
    second = _job("second.mp4")
    third = _job("third.mp4")
    agent = MagicMock()
    agent.shutdown_signal = None
    agent.run_upload.side_effect = [
        ClipResult(str(first.source_path), "sample", 10, 2),
        ValueError("wrong camera"),
        ClipResult(str(third.source_path), "sample", 4, 0, error="truncated"),
    ]
    adapter = RecordedVideoExecutionAdapter(lambda: agent, [first, second, third])

    result = EdgeSupervisor(adapter).run()

    assert result.succeeded
    assert result.adapter_result is not None
    summary = result.adapter_result.payload
    assert [item.status for item in summary.outcomes] == [
        RecordedJobStatus.SUCCEEDED,
        RecordedJobStatus.REJECTED,
        RecordedJobStatus.FAILED,
    ]
    assert summary.attempted == 3
    assert summary.succeeded == 1
    assert summary.failed == 2
    assert summary.total_frames == 14
    assert summary.total_events == 2
    agent.close.assert_called_once_with()


def test_recorded_adapter_stops_batch_after_fatal_layer_nine_error() -> None:
    jobs = [_job("first.mp4"), _job("second.mp4")]
    agent = MagicMock()
    agent.shutdown_signal = None
    agent.run_upload.side_effect = AgentFatalError("database unavailable")

    result = EdgeSupervisor(RecordedVideoExecutionAdapter(lambda: agent, jobs)).run()

    assert result.state is ServiceState.FAILED
    assert result.failure_code == "recorded_agent_fatal"
    assert result.adapter_result is not None
    assert result.adapter_result.payload.attempted == 1
    assert result.adapter_result.payload.outcomes[0].status is RecordedJobStatus.FATAL
    agent.close.assert_called_once_with()


def test_recorded_adapter_forwards_shutdown_during_agent_startup() -> None:
    factory_entered = threading.Event()
    release_factory = threading.Event()
    agent = MagicMock()
    agent.shutdown_signal = signal.SIGINT
    agent.run_upload.return_value = ClipResult(
        "sample.mp4",
        "sample",
        0,
        0,
        interrupted=True,
    )

    def factory() -> MagicMock:
        factory_entered.set()
        assert release_factory.wait(1)
        return agent

    supervisor = EdgeSupervisor(
        RecordedVideoExecutionAdapter(factory, [_job()]),
        shutdown_timeout_s=0.5,
    )
    results: list[SupervisorResult[RecordedExecutionSummary]] = []
    runner = threading.Thread(target=lambda: results.append(supervisor.run()))
    runner.start()
    assert factory_entered.wait(1)
    supervisor.request_shutdown(ShutdownCause.SIGINT, signal_number=signal.SIGINT)
    release_factory.set()
    runner.join(timeout=1)

    assert not runner.is_alive()
    agent.request_shutdown.assert_called_once_with(signal.SIGINT)
    assert results[0].succeeded


def test_recorded_adapter_reports_startup_and_close_failures() -> None:
    def startup_failure() -> MagicMock:
        raise RuntimeError("MPS unavailable")

    startup = EdgeSupervisor(
        RecordedVideoExecutionAdapter(
            startup_failure,
            [_job()],
        )
    ).run()
    assert startup.failure_code == "recorded_agent_startup_failed"

    agent = MagicMock()
    agent.shutdown_signal = None
    agent.run_upload.return_value = ClipResult("sample.mp4", "sample", 1, 0)
    agent.close.side_effect = OSError("disk error")
    close = EdgeSupervisor(RecordedVideoExecutionAdapter(lambda: agent, [_job()])).run()
    assert close.failure_code == "recorded_agent_close_failed"


def test_recorded_adapter_rejects_empty_or_untyped_job_batches() -> None:
    with pytest.raises(ValueError, match="at least one"):
        RecordedVideoExecutionAdapter(MagicMock(), [])
    with pytest.raises(TypeError, match="RecordedUploadJob"):
        RecordedVideoExecutionAdapter(MagicMock(), [object()])
