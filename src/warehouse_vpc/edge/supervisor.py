"""Lifecycle boundary for the persistent edge supervisor process."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from enum import StrEnum
from re import fullmatch
from typing import Protocol


class ServiceState(StrEnum):
    """Externally reportable supervisor lifecycle state."""

    NEW = "new"
    STARTING = "starting"
    RUNNING = "running"
    STOPPING = "stopping"
    STOPPED = "stopped"
    FAILED = "failed"


class ShutdownCause(StrEnum):
    """Bounded, non-secret reasons why the process was asked to stop."""

    OPERATOR = "operator"
    SIGINT = "sigint"
    SIGTERM = "sigterm"
    HOST = "host"


@dataclass(frozen=True)
class ShutdownRequest:
    cause: ShutdownCause
    signal_number: int | None
    requested_at_monotonic: float
    deadline_monotonic: float


class AdapterStatus(StrEnum):
    COMPLETED = "completed"
    INTERRUPTED = "interrupted"
    FAILED = "failed"


@dataclass(frozen=True)
class AdapterResult[PayloadT]:
    """Typed terminal result returned by an execution adapter."""

    status: AdapterStatus
    payload: PayloadT
    failure_code: str | None = None
    failure_message: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.status, AdapterStatus):
            raise TypeError("adapter status must be an AdapterStatus")
        has_failure = self.failure_code is not None or self.failure_message is not None
        if self.status is AdapterStatus.FAILED:
            if not self.failure_code or not self.failure_message:
                raise ValueError("failed adapter results require failure_code and failure_message")
            if fullmatch(r"[a-z][a-z0-9_]{0,63}", self.failure_code) is None:
                raise ValueError("adapter failure_code must be a bounded lowercase token")
            if not self.failure_message.strip() or len(self.failure_message) > 4096:
                raise ValueError("adapter failure_message must be non-blank and at most 4096 chars")
        elif has_failure:
            raise ValueError("non-failed adapter results cannot include failure details")


class SupervisorControl:
    """Read-only cooperative shutdown view supplied to an adapter."""

    def __init__(self) -> None:
        # Python signal handlers run on the main thread between bytecodes. A
        # re-entrant lock avoids self-deadlock if a handler requests shutdown
        # while that same thread is reading the control state.
        self._lock = threading.RLock()
        self._request: ShutdownRequest | None = None

    @property
    def shutdown_requested(self) -> bool:
        with self._lock:
            return self._request is not None

    @property
    def shutdown_request(self) -> ShutdownRequest | None:
        with self._lock:
            return self._request

    def remaining_shutdown_s(self) -> float | None:
        request = self.shutdown_request
        if request is None:
            return None
        return max(0.0, request.deadline_monotonic - time.monotonic())

    def _request_shutdown(self, request: ShutdownRequest) -> bool:
        with self._lock:
            if self._request is not None:
                return False
            self._request = request
            return True


class ExecutionAdapter[PayloadT](Protocol):
    """Narrow execution boundary shared by finite and continuous workloads.

    ``execute`` owns and closes its execution resources before returning.
    ``request_shutdown`` must be thread-safe and cooperative. The supervisor
    stops waiting after its configured deadline; it never force-closes an
    adapter from a competing thread.
    """

    def execute(self, control: SupervisorControl) -> AdapterResult[PayloadT]: ...

    def request_shutdown(self, request: ShutdownRequest) -> None: ...


class SupervisorLease(Protocol):
    """Exclusive runtime ownership held while an execution adapter is active."""

    def acquire(self) -> None: ...

    def release(self) -> None: ...


@dataclass(frozen=True)
class SupervisorResult[PayloadT]:
    state: ServiceState
    adapter_result: AdapterResult[PayloadT] | None
    shutdown_request: ShutdownRequest | None
    failure_code: str | None = None
    failure_message: str | None = None

    @property
    def succeeded(self) -> bool:
        return self.state is ServiceState.STOPPED and self.failure_code is None


class EdgeSupervisor[PayloadT]:
    """Run one execution adapter with explicit state and bounded shutdown.

    The supervisor is deliberately one-use. A service manager may create a new
    supervisor after this instance reaches ``STOPPED`` or ``FAILED``; silently
    restarting an adapter in-process would blur stream-session and recovery
    boundaries.
    """

    def __init__(
        self,
        adapter: ExecutionAdapter[PayloadT],
        *,
        shutdown_timeout_s: float = 30.0,
        poll_interval_s: float = 0.05,
        runtime_lease: SupervisorLease | None = None,
    ) -> None:
        if isinstance(shutdown_timeout_s, bool) or not 0.1 <= shutdown_timeout_s <= 300.0:
            raise ValueError("shutdown_timeout_s must be from 0.1 to 300 seconds")
        if isinstance(poll_interval_s, bool) or not 0.001 <= poll_interval_s <= 1.0:
            raise ValueError("poll_interval_s must be from 0.001 to 1 second")
        self._adapter = adapter
        self._shutdown_timeout_s = float(shutdown_timeout_s)
        self._poll_interval_s = min(float(poll_interval_s), self._shutdown_timeout_s)
        self._runtime_lease = runtime_lease
        self._lease_acquired = False
        self._control = SupervisorControl()
        self._lock = threading.RLock()
        self._state = ServiceState.NEW
        self._state_history = [ServiceState.NEW]
        self._run_started = False
        self._shutdown_delivery_failed = False

    @property
    def state(self) -> ServiceState:
        with self._lock:
            return self._state

    @property
    def state_history(self) -> tuple[ServiceState, ...]:
        with self._lock:
            return tuple(self._state_history)

    def request_shutdown(
        self,
        cause: ShutdownCause = ShutdownCause.OPERATOR,
        *,
        signal_number: int | None = None,
    ) -> bool:
        """Record and deliver the first shutdown request; repeats are no-ops."""
        if not isinstance(cause, ShutdownCause):
            raise TypeError("cause must be a ShutdownCause")
        if signal_number is not None and (isinstance(signal_number, bool) or signal_number < 1):
            raise ValueError("signal_number must be a positive integer when provided")

        now = time.monotonic()
        request = ShutdownRequest(
            cause=cause,
            signal_number=signal_number,
            requested_at_monotonic=now,
            deadline_monotonic=now + self._shutdown_timeout_s,
        )
        with self._lock:
            if self._state in {ServiceState.STOPPED, ServiceState.FAILED}:
                return False
            if not self._control._request_shutdown(request):
                return False
            self._transition(ServiceState.STOPPING)

        try:
            self._adapter.request_shutdown(request)
        except Exception:  # noqa: BLE001 -- adapter boundary
            with self._lock:
                # Adapter exceptions are not trusted telemetry; do not reflect
                # a potentially secret-bearing message across this boundary.
                self._shutdown_delivery_failed = True
        return True

    def run(self) -> SupervisorResult[PayloadT]:
        """Run the adapter once and return no later than the shutdown deadline."""
        with self._lock:
            if self._run_started:
                raise RuntimeError("an EdgeSupervisor instance can only be run once")
            self._run_started = True
            existing_request = self._control.shutdown_request
            if existing_request is not None:
                self._transition(ServiceState.STOPPED)
                return SupervisorResult(
                    state=self._state,
                    adapter_result=None,
                    shutdown_request=existing_request,
                )
        if self._runtime_lease is not None:
            try:
                self._runtime_lease.acquire()
                self._lease_acquired = True
            except Exception:  # noqa: BLE001 -- protected runtime boundary
                return self._fail(
                    "installation_lease_unavailable",
                    "edge installation is already active or its lease is unsafe",
                )
        with self._lock:
            request_after_lease = self._control.shutdown_request
            if request_after_lease is None:
                self._transition(ServiceState.STARTING)
        if request_after_lease is not None:
            if not self._release_lease():
                return self._fail(
                    "installation_lease_release_failed",
                    "edge installation lease could not be released safely",
                    release_lease=False,
                )
            with self._lock:
                self._transition(ServiceState.STOPPED)
                return SupervisorResult(
                    state=self._state,
                    adapter_result=None,
                    shutdown_request=request_after_lease,
                )

        finished = threading.Event()
        result_holder: list[AdapterResult[PayloadT]] = []
        error_holder: list[Exception] = []

        def execute_adapter() -> None:
            try:
                result_holder.append(self._adapter.execute(self._control))
            except Exception as exc:  # noqa: BLE001 -- execution boundary
                error_holder.append(exc)
            finally:
                finished.set()

        worker = threading.Thread(
            target=execute_adapter,
            name="warehouse-vpc-execution-adapter",
            daemon=True,
        )
        try:
            worker.start()
        except RuntimeError as exc:  # pragma: no cover - platform failure seam
            return self._fail("adapter_thread_start_failed", str(exc))

        with self._lock:
            if self._state is ServiceState.STARTING:
                self._transition(ServiceState.RUNNING)

        while not finished.wait(self._poll_interval_s):
            request = self._control.shutdown_request
            if request is not None and time.monotonic() >= request.deadline_monotonic:
                message = "execution adapter did not stop before the shutdown deadline"
                if self._shutdown_delivery_failed:
                    message = f"{message}; shutdown request delivery failed"
                return self._fail("shutdown_timeout", message, release_lease=False)

        worker.join(timeout=0)
        if error_holder:
            exception_type = type(error_holder[0]).__name__
            return self._fail(
                "adapter_exception",
                f"execution adapter raised {exception_type}",
            )
        if not result_holder:  # defensive: worker always records one terminal path
            return self._fail("adapter_missing_result", "execution adapter returned no result")

        adapter_result = result_holder[0]
        request = self._control.shutdown_request
        if adapter_result.status is AdapterStatus.FAILED:
            return self._fail(
                adapter_result.failure_code or "adapter_failed",
                adapter_result.failure_message or "execution adapter failed",
                adapter_result=adapter_result,
            )
        if not self._release_lease():
            return self._fail(
                "installation_lease_release_failed",
                "edge installation lease could not be released safely",
                release_lease=False,
            )
        with self._lock:
            self._transition(ServiceState.STOPPED)
            return SupervisorResult(
                state=self._state,
                adapter_result=adapter_result,
                shutdown_request=request,
            )

    def _fail(
        self,
        code: str,
        message: str,
        *,
        adapter_result: AdapterResult[PayloadT] | None = None,
        release_lease: bool = True,
    ) -> SupervisorResult[PayloadT]:
        with self._lock:
            self._transition(ServiceState.FAILED)
            result = SupervisorResult(
                state=self._state,
                adapter_result=adapter_result,
                shutdown_request=self._control.shutdown_request,
                failure_code=code,
                failure_message=message,
            )
        if release_lease:
            self._release_lease()
        return result

    def _release_lease(self) -> bool:
        if not self._lease_acquired or self._runtime_lease is None:
            return True
        self._lease_acquired = False
        try:
            self._runtime_lease.release()
        except Exception:  # noqa: BLE001 -- protected runtime boundary
            return False
        return True

    def _transition(self, state: ServiceState) -> None:
        if self._state is state:
            return
        self._state = state
        self._state_history.append(state)
