"""Adapter from the Phase 1 supervisor to the Phase 0 recorded pipeline."""

from __future__ import annotations

import signal
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from warehouse_vpc.agent import AgentFatalError, ClipResult, RecordedUploadJob
from warehouse_vpc.edge.supervisor import (
    AdapterResult,
    AdapterStatus,
    ShutdownRequest,
    SupervisorControl,
)


class RecordedSiteAgent(Protocol):
    """The unchanged Layer 9 surface consumed by this adapter."""

    @property
    def shutdown_signal(self) -> int | None: ...

    def request_shutdown(self, signum: int) -> None: ...

    def run_upload(self, job: RecordedUploadJob) -> ClipResult: ...

    def close(self) -> None: ...


class RecordedJobStatus(StrEnum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    REJECTED = "rejected"
    INTERRUPTED = "interrupted"
    FATAL = "fatal"


@dataclass(frozen=True)
class RecordedJobOutcome:
    index: int
    total: int
    job: RecordedUploadJob
    status: RecordedJobStatus
    clip_result: ClipResult | None = None
    error: str | None = None


@dataclass(frozen=True)
class RecordedExecutionSummary:
    total_jobs: int
    outcomes: tuple[RecordedJobOutcome, ...]
    shutdown_signal: int | None = None

    @property
    def attempted(self) -> int:
        return len(self.outcomes)

    @property
    def succeeded(self) -> int:
        return sum(item.status is RecordedJobStatus.SUCCEEDED for item in self.outcomes)

    @property
    def failed(self) -> int:
        return sum(
            item.status in {RecordedJobStatus.FAILED, RecordedJobStatus.REJECTED}
            for item in self.outcomes
        )

    @property
    def interrupted(self) -> bool:
        return any(item.status is RecordedJobStatus.INTERRUPTED for item in self.outcomes)

    @property
    def total_frames(self) -> int:
        return sum(
            item.clip_result.frames_processed
            for item in self.outcomes
            if item.clip_result is not None
        )

    @property
    def total_events(self) -> int:
        return sum(
            item.clip_result.events_captured
            for item in self.outcomes
            if item.clip_result is not None
        )


class RecordedVideoExecutionAdapter:
    """Own one Layer 9 agent and process a finite upload batch.

    A recorded batch completing at EOF is merely this adapter's successful
    terminal result. The supervisor contract does not treat EOF as a universal
    service boundary, so a future continuous RTSP adapter can remain active
    until its stream-session or supervisor shutdown boundary.
    """

    def __init__(
        self,
        agent_factory: Callable[[], RecordedSiteAgent],
        jobs: Sequence[RecordedUploadJob],
    ) -> None:
        if not jobs:
            raise ValueError("recorded execution requires at least one upload job")
        if any(not isinstance(job, RecordedUploadJob) for job in jobs):
            raise TypeError("recorded execution jobs must be RecordedUploadJob values")
        self._agent_factory = agent_factory
        self._jobs = tuple(jobs)
        self._lock = threading.Lock()
        self._agent: RecordedSiteAgent | None = None
        self._shutdown_request: ShutdownRequest | None = None
        self._executed = False

    def request_shutdown(self, request: ShutdownRequest) -> None:
        """Forward the first request to Layer 9, including its original signal."""
        with self._lock:
            if self._shutdown_request is not None:
                return
            self._shutdown_request = request
            agent = self._agent
        if agent is not None:
            agent.request_shutdown(request.signal_number or signal.SIGTERM)

    def execute(
        self,
        control: SupervisorControl,
    ) -> AdapterResult[RecordedExecutionSummary]:
        with self._lock:
            if self._executed:
                raise RuntimeError("recorded execution adapter can only be executed once")
            self._executed = True

        outcomes: list[RecordedJobOutcome] = []
        try:
            agent = self._agent_factory()
        except Exception as exc:  # noqa: BLE001 -- Layer 9 startup boundary
            summary = RecordedExecutionSummary(len(self._jobs), ())
            return AdapterResult(
                status=AdapterStatus.FAILED,
                payload=summary,
                failure_code="recorded_agent_startup_failed",
                failure_message=str(exc),
            )

        with self._lock:
            self._agent = agent
            pending_request = self._shutdown_request
        failure_code: str | None = None
        failure_message: str | None = None
        try:
            if pending_request is not None:
                try:
                    agent.request_shutdown(pending_request.signal_number or signal.SIGTERM)
                except Exception as exc:  # noqa: BLE001 -- Layer 9 shutdown boundary
                    failure_code = "recorded_agent_shutdown_failed"
                    failure_message = str(exc)

            if failure_code is None:
                for index, job in enumerate(self._jobs, 1):
                    try:
                        result = agent.run_upload(job)
                    except AgentFatalError as exc:
                        failure_code = "recorded_agent_fatal"
                        failure_message = str(exc)
                        outcomes.append(
                            RecordedJobOutcome(
                                index,
                                len(self._jobs),
                                job,
                                RecordedJobStatus.FATAL,
                                error=str(exc),
                            )
                        )
                        break
                    except (TypeError, ValueError) as exc:
                        outcomes.append(
                            RecordedJobOutcome(
                                index,
                                len(self._jobs),
                                job,
                                RecordedJobStatus.REJECTED,
                                error=str(exc),
                            )
                        )
                        continue

                    if result.interrupted:
                        outcomes.append(
                            RecordedJobOutcome(
                                index,
                                len(self._jobs),
                                job,
                                RecordedJobStatus.INTERRUPTED,
                                clip_result=result,
                            )
                        )
                        break
                    status = (
                        RecordedJobStatus.SUCCEEDED
                        if result.succeeded
                        else RecordedJobStatus.FAILED
                    )
                    outcomes.append(
                        RecordedJobOutcome(
                            index,
                            len(self._jobs),
                            job,
                            status,
                            clip_result=result,
                            error=result.error,
                        )
                    )
        finally:
            try:
                agent.close()
            except Exception as exc:  # noqa: BLE001 -- Layer 9 resource boundary
                close_message = f"failed to close recorded agent: {exc}"
                if failure_message is None:
                    failure_code = "recorded_agent_close_failed"
                    failure_message = close_message
                else:
                    failure_message = f"{failure_message}; additionally {close_message}"
            finally:
                with self._lock:
                    self._agent = None

        summary = RecordedExecutionSummary(
            total_jobs=len(self._jobs),
            outcomes=tuple(outcomes),
            shutdown_signal=agent.shutdown_signal,
        )
        if failure_code is not None:
            return AdapterResult(
                status=AdapterStatus.FAILED,
                payload=summary,
                failure_code=failure_code,
                failure_message=failure_message or "recorded execution failed",
            )
        if summary.interrupted or control.shutdown_requested:
            return AdapterResult(AdapterStatus.INTERRUPTED, summary)
        return AdapterResult(AdapterStatus.COMPLETED, summary)
