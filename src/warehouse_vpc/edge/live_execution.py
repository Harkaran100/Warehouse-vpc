"""One bounded, MPS-only Phase 2 live-shadow execution adapter.

The adapter deliberately owns orchestration only: P2-028's protected source
connector supplies admitted frames, and P2-012 owns event/evidence finalization.
This boundary never accepts a URI, credentials, or a browser/cloud command.
"""

from __future__ import annotations

import math
import threading
import time
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Protocol

from warehouse_vpc.common.types import Frame, TrackedDetection
from warehouse_vpc.contracts.identity import IdentityKind, new_identity
from warehouse_vpc.contracts.live import (
    ClockSafetyCondition,
    CoverageGapReason,
    DesiredLiveState,
    FrameSpace,
)
from warehouse_vpc.contracts.scope import CameraScope
from warehouse_vpc.edge.live_overlay import LiveOverlay
from warehouse_vpc.edge.live_state import LiveBlockCode, LiveEdgeState, LiveEdgeStateError
from warehouse_vpc.edge.supervisor import (
    AdapterResult,
    AdapterStatus,
    ShutdownRequest,
    SupervisorControl,
)
from warehouse_vpc.evidence.ring_buffer import FrameRingBuffer
from warehouse_vpc.vpd.model import CandidateEvent

DEFAULT_SOURCE_OPEN_TIMEOUT_SECONDS = 5.0
DEFAULT_FRAME_READ_TIMEOUT_SECONDS = 2.0
DEFAULT_STALE_FRAME_AGE_SECONDS = 5.0
DEFAULT_RECONNECT_LIMIT = 3
DEFAULT_FRAME_QUEUE_CAPACITY = 4
DEFAULT_EVIDENCE_RING_CAPACITY = 180
DEFAULT_MAX_CLOCK_OFFSET = timedelta(seconds=5)
DEFAULT_WALL_CLOCK_JUMP = timedelta(seconds=2)


class LiveExecutionError(RuntimeError):
    """A bounded execution failure that never carries source material."""


class LiveSourceUnavailable(LiveExecutionError):
    """An injected source could not provide the next live frame."""


class LiveSourceStale(LiveSourceUnavailable):
    """An injected source supplied a frame outside the staleness budget."""


class LiveSourceAuthenticationFailed(LiveExecutionError):
    """An injected source rejected the currently admitted credential."""


class LiveInferenceUnavailable(LiveExecutionError):
    """A tracker, model, or evaluator cannot safely continue inference."""


class LiveEvidenceUnavailable(LiveExecutionError):
    """A candidate evidence buffer or durable observer cannot safely continue."""


@dataclass(frozen=True, slots=True)
class LiveSourceFrame:
    """One decoded frame and its process-monotonic arrival coordinate.

    The source adapter must use the same monotonic clock as the execution
    adapter. It is deliberately not a camera wall timestamp.
    """

    frame: Frame
    received_at_monotonic: float

    def __post_init__(self) -> None:
        if not math.isfinite(self.received_at_monotonic) or self.received_at_monotonic < 0:
            raise ValueError("live frame arrival coordinate must be finite and non-negative")


@dataclass(frozen=True, slots=True)
class ClockObservation:
    """Measured local wall/monotonic coordinates and a bounded offset estimate."""

    observed_at: datetime
    monotonic_seconds: float
    offset_milliseconds: int | None

    def __post_init__(self) -> None:
        if self.observed_at.tzinfo is None or self.observed_at.utcoffset() is None:
            raise ValueError("clock observation must use an aware wall time")
        if not math.isfinite(self.monotonic_seconds) or self.monotonic_seconds < 0:
            raise ValueError("clock observation monotonic coordinate is invalid")


@dataclass(frozen=True, slots=True)
class ClockTrustPolicy:
    """Conservative admission limits for assigning an occurrence wall instant."""

    maximum_offset: timedelta = DEFAULT_MAX_CLOCK_OFFSET
    maximum_wall_jump: timedelta = DEFAULT_WALL_CLOCK_JUMP

    def __post_init__(self) -> None:
        if self.maximum_offset < timedelta(0) or self.maximum_wall_jump < timedelta(0):
            raise ValueError("clock trust limits must not be negative")


@dataclass(frozen=True, slots=True)
class LiveExecutionPolicy:
    """Bounded source/reconnect/queue policy for one supervisor invocation."""

    source_open_timeout_seconds: float = DEFAULT_SOURCE_OPEN_TIMEOUT_SECONDS
    frame_read_timeout_seconds: float = DEFAULT_FRAME_READ_TIMEOUT_SECONDS
    stale_frame_age_seconds: float = DEFAULT_STALE_FRAME_AGE_SECONDS
    reconnect_limit: int = DEFAULT_RECONNECT_LIMIT
    reconnect_reset_after_frames: int = 30
    frame_queue_capacity: int = DEFAULT_FRAME_QUEUE_CAPACITY
    evidence_ring_capacity: int = DEFAULT_EVIDENCE_RING_CAPACITY
    clock_trust: ClockTrustPolicy = ClockTrustPolicy()

    def __post_init__(self) -> None:
        durations = (
            self.source_open_timeout_seconds,
            self.frame_read_timeout_seconds,
            self.stale_frame_age_seconds,
        )
        if any(
            isinstance(value, bool) or not math.isfinite(value) or value <= 0 for value in durations
        ):
            raise ValueError("live execution timeouts must be finite and positive")
        if not 0 <= self.reconnect_limit <= 12:
            raise ValueError("live reconnect limit must be from 0 to 12")
        if not 1 <= self.reconnect_reset_after_frames <= 7_200:
            raise ValueError("live reconnect reset frames must be from 1 to 7200")
        if not 1 <= self.frame_queue_capacity <= 120:
            raise ValueError("live frame queue capacity must be from 1 to 120")
        if not 1 <= self.evidence_ring_capacity <= 7_200:
            raise ValueError("live evidence ring capacity must be from 1 to 7200")


class MpsAdmission(Protocol):
    """Narrow host gate; implementations must reject rather than use CPU."""

    def require_mps(self) -> None: ...


class LiveTracker(Protocol):
    """Existing tracker shape with the required session reset boundary."""

    def load(self) -> None: ...

    def reset(self) -> None: ...

    def detect(self, frame: Frame) -> list[TrackedDetection]: ...


class LiveEvaluator(Protocol):
    """Stateful VPD evaluator scoped to one continuous stream session."""

    def evaluate(
        self,
        detections: list[TrackedDetection],
        frame_timestamp_s: float,
        wall_time: datetime,
    ) -> list[CandidateEvent]: ...


class EvidenceRing(Protocol):
    """Existing local evidence-ring seam; P2-012 owns finalization/output."""

    def push(self, frame: Frame, detections: list[TrackedDetection]) -> None: ...

    def frames_since(self, timestamp_s: float) -> list[tuple[Frame, list[TrackedDetection]]]: ...


class LiveFrameStream(Protocol):
    """Opened pre-admitted stream with no URI/credential surface.

    A read may return a small decoded batch. The adapter owns the bounded
    latest-frame queue, so an overfull batch cannot make inference lag without
    bound. P2-028 adapts its admitted connector to this narrow seam.
    """

    def read_frames(self, *, timeout_seconds: float) -> Sequence[LiveSourceFrame]: ...

    def close(self) -> None: ...


class ContinuousLiveSource(Protocol):
    """Source factory used by tests now and a P2-028 connector later."""

    def open(self, *, timeout_seconds: float) -> LiveFrameStream: ...


class ReconnectBackoff(Protocol):
    """Injectable bounded wait so source failure cannot become a busy spin."""

    def wait(self, attempt: int) -> None: ...


class LiveExecutionObserver(Protocol):
    """Safe callbacks reserved for later evidence/status/control bridges."""

    def on_candidate(self, observation: LiveCandidateObservation) -> None: ...

    def on_safe_state(self, state: LiveSafeState) -> None: ...


class LiveSafeState(StrEnum):
    """Bounded local safe-state callbacks, without source or host details."""

    CLOCK_UNTRUSTED = "CLOCK_UNTRUSTED"
    RECONNECT_EXHAUSTED = "RECONNECT_EXHAUSTED"
    RESOLUTION_BLOCKED = "RESOLUTION_BLOCKED"
    HOST_ADMISSION_FAILED = "HOST_ADMISSION_FAILED"
    CONFIGURATION_CHANGED = "CONFIGURATION_CHANGED"
    INFERENCE_UNAVAILABLE = "INFERENCE_UNAVAILABLE"
    EVIDENCE_UNAVAILABLE = "EVIDENCE_UNAVAILABLE"
    RUNTIME_UNAVAILABLE = "RUNTIME_UNAVAILABLE"


@dataclass(frozen=True, slots=True)
class LiveCandidateObservation:
    """One in-process candidate that is still bound to an active live session.

    The observation never leaves the edge process. P2-012 uses the ring only to
    create a triggered artifact; later bridges receive its durable result, not
    raw frames or this process-local object.
    """

    candidate: CandidateEvent
    scope: CameraScope
    processing_run_id: str
    stream_session_id: str
    occurrence_at: datetime
    monotonic_at: float
    evidence_ring: EvidenceRing


@dataclass(frozen=True, slots=True)
class LiveExecutionSummary:
    """Secret/media-free terminal aggregate for the supervisor boundary."""

    processing_runs_started: int
    stream_sessions_started: int
    frames_received: int
    frames_inferred: int
    candidates_emitted: int
    clock_untrusted_frames: int
    queue_frames_dropped: int
    reconnect_attempts: int
    terminal_safe_state: LiveSafeState | None = None


@dataclass(slots=True)
class BoundedLatestFrameQueue:
    """Drop oldest pending frames rather than block source/decode indefinitely."""

    capacity: int
    _items: deque[LiveSourceFrame] = field(init=False, repr=False)
    dropped: int = field(init=False, default=0)

    def __post_init__(self) -> None:
        if not 1 <= self.capacity <= 120:
            raise ValueError("live frame queue capacity must be from 1 to 120")
        self._items = deque()

    def offer(self, item: LiveSourceFrame) -> None:
        if len(self._items) == self.capacity:
            self._items.popleft()
            self.dropped += 1
        self._items.append(item)

    def take(self) -> LiveSourceFrame | None:
        return self._items.popleft() if self._items else None


class _NoopObserver:
    def on_candidate(self, observation: LiveCandidateObservation) -> None:
        del observation

    def on_safe_state(self, state: LiveSafeState) -> None:
        del state


class _DefaultBackoff:
    def wait(self, attempt: int) -> None:
        time.sleep(min(0.25 * max(1, attempt), 1.0))


class RuntimeMpsAdmission:
    """Latch one successful active MPS admission for the runner lifetime.

    Capability is actively exercised before the runner starts. Later control
    and execution checks share this object and therefore remain passive while
    live inference owns the accelerator.
    """

    def __init__(self, detector_config: str) -> None:
        self._detector_config = detector_config
        self._lock = threading.Lock()
        self._admitted = False

    def require_mps(self) -> None:
        with self._lock:
            if self._admitted:
                return
            from warehouse_vpc.edge.runtime import require_supported_host

            require_supported_host(self._detector_config)
            self._admitted = True


class ContinuousLiveShadowAdapter:
    """Execute one SHADOW request with explicit session and gap boundaries."""

    def __init__(
        self,
        *,
        state: LiveEdgeState,
        scope: CameraScope,
        configuration_bundle_id: str | None = None,
        expected_frame_space: FrameSpace,
        source: ContinuousLiveSource,
        tracker: LiveTracker,
        evaluator_factory: Callable[[], LiveEvaluator],
        mps_admission: MpsAdmission,
        policy: LiveExecutionPolicy | None = None,
        evidence_ring_factory: Callable[[int], EvidenceRing] | None = None,
        observer: LiveExecutionObserver | None = None,
        developer_overlay: LiveOverlay | None = None,
        backoff: ReconnectBackoff | None = None,
        new_identity: Callable[[IdentityKind], str] = new_identity,
        monotonic: Callable[[], float] = time.monotonic,
        clock: Callable[[], ClockObservation] | None = None,
    ) -> None:
        self._state = state
        self._scope = scope
        snapshot = state.snapshot(scope)
        self._configuration_bundle_id = (
            configuration_bundle_id
            if configuration_bundle_id is not None
            else snapshot.configuration_bundle_id
            if snapshot is not None
            else None
        )
        self._expected_frame_space = expected_frame_space
        self._source = source
        self._tracker = tracker
        self._evaluator_factory = evaluator_factory
        self._mps_admission = mps_admission
        self._policy = policy or LiveExecutionPolicy()
        self._evidence_ring_factory = evidence_ring_factory or (
            lambda capacity: FrameRingBuffer(max_frames=capacity)
        )
        self._observer = observer or _NoopObserver()
        self._developer_overlay = developer_overlay
        self._backoff = backoff or _DefaultBackoff()
        self._new_identity = new_identity
        self._monotonic = monotonic
        self._clock = clock or _system_clock
        self._shutdown_requested = threading.Event()

    def request_shutdown(self, request: ShutdownRequest) -> None:
        del request
        self._shutdown_requested.set()

    def execute(self, control: SupervisorControl) -> AdapterResult[LiveExecutionSummary]:
        try:
            return self._execute_live_shadow(control)
        finally:
            self._close_developer_overlay()

    def _execute_live_shadow(
        self, control: SupervisorControl
    ) -> AdapterResult[LiveExecutionSummary]:
        summary = _MutableSummary()
        try:
            self._mps_admission.require_mps()
        except Exception:  # noqa: BLE001 - host details must not cross this boundary.
            if not self._block_expected_configuration(LiveBlockCode.HOST_ADMISSION_FAILED):
                return self._configuration_changed(summary)
            self._safe_state(LiveSafeState.HOST_ADMISSION_FAILED)
            return _failed(summary, "host_admission_failed", "MPS host admission is unavailable")

        try:
            self._tracker.load()
        except Exception:  # noqa: BLE001 - model details must not cross this boundary.
            if not self._block_expected_configuration(LiveBlockCode.INFERENCE_UNAVAILABLE):
                return self._configuration_changed(summary)
            self._safe_state(LiveSafeState.INFERENCE_UNAVAILABLE)
            summary.terminal_safe_state = LiveSafeState.INFERENCE_UNAVAILABLE
            return _failed(summary, "inference_unavailable", "live inference is unavailable")

        try:
            self._begin_run(summary)
        except LiveEdgeStateError:
            return _failed(summary, "shadow_not_acknowledged", "live SHADOW is not acknowledged")

        evaluator: LiveEvaluator | None = None
        ring: EvidenceRing | None = None
        active_configuration_id = self._configuration_bundle_id
        last_clock: ClockObservation | None = None
        clock_was_safe = True
        reconnects = 0
        fresh_frames_since_reconnect = 0

        while not self._should_stop(control):
            stream: LiveFrameStream | None = None
            try:
                if not self._configuration_remains_active(active_configuration_id):
                    return self._configuration_changed(summary)
                stream = self._source.open(timeout_seconds=self._policy.source_open_timeout_seconds)
                queue = BoundedLatestFrameQueue(self._policy.frame_queue_capacity)
                while not self._should_stop(control):
                    packets = stream.read_frames(
                        timeout_seconds=self._policy.frame_read_timeout_seconds
                    )
                    if not packets:
                        raise LiveSourceUnavailable("source supplied no frames")
                    for packet in packets:
                        if (
                            self._monotonic() - packet.received_at_monotonic
                            > self._policy.stale_frame_age_seconds
                        ):
                            raise LiveSourceStale("source frame is stale")
                        summary.frames_received += 1
                        before_drop = queue.dropped
                        queue.offer(packet)
                        summary.queue_frames_dropped += queue.dropped - before_drop

                    while not self._should_stop(control) and (current := queue.take()) is not None:
                        if not self._configuration_remains_active(
                            active_configuration_id
                        ):
                            return self._configuration_changed(summary)

                        actual_frame_space = FrameSpace(
                            width=current.frame.width,
                            height=current.frame.height,
                        )
                        if actual_frame_space != self._expected_frame_space:
                            if not self._block_expected_configuration(
                                LiveBlockCode.PROFILE_FRAME_MISMATCH
                            ):
                                return self._configuration_changed(summary)
                            self._safe_state(LiveSafeState.RESOLUTION_BLOCKED)
                            summary.terminal_safe_state = LiveSafeState.RESOLUTION_BLOCKED
                            return _completed(summary, interrupted=False)
                        if evaluator is None or ring is None:
                            evaluator, ring = self._open_session(summary)

                        clock_observation = self._clock()
                        trusted = _clock_is_trusted(
                            clock_observation, last_clock, self._policy.clock_trust
                        )
                        last_clock = clock_observation
                        if not trusted:
                            summary.clock_untrusted_frames += 1
                            if clock_was_safe:
                                evaluator, ring = self._reset_pipeline()
                                clock_was_safe = False
                                self._state.record_clock_safety(
                                    self._scope, ClockSafetyCondition.UNTRUSTED
                                )
                                self._safe_state(LiveSafeState.CLOCK_UNTRUSTED)
                            continue
                        if not clock_was_safe:
                            evaluator, ring = self._reset_pipeline()
                            clock_was_safe = True
                            self._state.record_clock_safety(
                                self._scope, ClockSafetyCondition.TRUSTED
                            )
                        assert evaluator is not None and ring is not None
                        try:
                            detections = self._tracker.detect(current.frame)
                        except Exception as exc:
                            raise LiveInferenceUnavailable from exc
                        # Control delivery can replace configuration while a
                        # detector call is in flight. Recheck before either
                        # evidence admission or candidate emission so an event
                        # cannot straddle that unobserved configuration edge.
                        if not self._configuration_remains_active(
                            active_configuration_id
                        ):
                            return self._configuration_changed(summary)
                        try:
                            ring.push(current.frame, detections)
                        except Exception as exc:
                            raise LiveEvidenceUnavailable from exc
                        try:
                            candidates = evaluator.evaluate(
                                detections,
                                current.frame.timestamp_s,
                                clock_observation.observed_at,
                            )
                        except Exception as exc:
                            raise LiveInferenceUnavailable from exc
                        if not self._configuration_remains_active(
                            active_configuration_id
                        ):
                            return self._configuration_changed(summary)
                        snapshot = self._state.snapshot(self._scope)
                        if (
                            snapshot is None
                            or snapshot.processing_run_id is None
                            or snapshot.stream_session_id is None
                        ):
                            return self._configuration_changed(summary)
                        self._offer_developer_overlay(current.frame, detections)
                        evidence_failure: LiveEvidenceUnavailable | None = None
                        for candidate in candidates:
                            summary.candidates_emitted += 1
                            try:
                                self._observer.on_candidate(
                                    LiveCandidateObservation(
                                        candidate=candidate,
                                        scope=self._scope,
                                        processing_run_id=snapshot.processing_run_id,
                                        stream_session_id=snapshot.stream_session_id,
                                        occurrence_at=clock_observation.observed_at,
                                        monotonic_at=clock_observation.monotonic_seconds,
                                        evidence_ring=ring,
                                    )
                                )
                            except LiveEvidenceUnavailable:
                                if evidence_failure is None:
                                    evidence_failure = LiveEvidenceUnavailable(
                                        "live evidence is unavailable"
                                    )
                            except Exception:  # noqa: BLE001 - observer implementations define failures.
                                if evidence_failure is None:
                                    evidence_failure = LiveEvidenceUnavailable(
                                        "live evidence is unavailable"
                                    )
                        if evidence_failure is not None:
                            raise evidence_failure
                        summary.frames_inferred += 1
                        fresh_frames_since_reconnect += 1
                        if (
                            fresh_frames_since_reconnect
                            >= self._policy.reconnect_reset_after_frames
                        ):
                            reconnects = 0
                        self._state.record_observed_frame(self._scope)
            except LiveSourceAuthenticationFailed:
                self._end_boundary(CoverageGapReason.SOURCE_AUTHENTICATION_FAILED)
                return _failed(
                    summary, "source_authentication_failed", "live source authentication failed"
                )
            except LiveSourceUnavailable:
                self._end_boundary(CoverageGapReason.SOURCE_UNAVAILABLE)
                evaluator = None
                ring = None
                last_clock = None
                clock_was_safe = True
                fresh_frames_since_reconnect = 0
                reconnects += 1
                summary.reconnect_attempts += 1
                if reconnects > self._policy.reconnect_limit:
                    self._safe_state(LiveSafeState.RECONNECT_EXHAUSTED)
                    summary.terminal_safe_state = LiveSafeState.RECONNECT_EXHAUSTED
                    return _completed(summary, interrupted=False)
                self._backoff.wait(reconnects)
                if not self._should_stop(control):
                    if not self._configuration_remains_active(
                        active_configuration_id
                    ):
                        self._safe_state(LiveSafeState.CONFIGURATION_CHANGED)
                        summary.terminal_safe_state = LiveSafeState.CONFIGURATION_CHANGED
                        return _completed(summary, interrupted=False)
                    self._begin_run(summary)
            except LiveEvidenceUnavailable:
                if not self._block_expected_configuration(LiveBlockCode.EVIDENCE_UNAVAILABLE):
                    return self._configuration_changed(summary)
                self._safe_state(LiveSafeState.EVIDENCE_UNAVAILABLE)
                summary.terminal_safe_state = LiveSafeState.EVIDENCE_UNAVAILABLE
                return _failed(
                    summary, "evidence_unavailable", "live evidence is unavailable"
                )
            except LiveInferenceUnavailable:
                if not self._block_expected_configuration(LiveBlockCode.INFERENCE_UNAVAILABLE):
                    return self._configuration_changed(summary)
                self._safe_state(LiveSafeState.INFERENCE_UNAVAILABLE)
                summary.terminal_safe_state = LiveSafeState.INFERENCE_UNAVAILABLE
                return _failed(
                    summary, "inference_unavailable", "live inference is unavailable"
                )
            except LiveExecutionError:
                self._end_boundary(CoverageGapReason.SOURCE_DECODE_FAILED)
                return _failed(
                    summary, "source_decode_failed", "live source decode is unavailable"
                )
            except Exception:  # noqa: BLE001 - host/runtime details must not cross this boundary.
                if not self._block_expected_configuration(LiveBlockCode.RUNTIME_UNAVAILABLE):
                    return self._configuration_changed(summary)
                self._safe_state(LiveSafeState.RUNTIME_UNAVAILABLE)
                summary.terminal_safe_state = LiveSafeState.RUNTIME_UNAVAILABLE
                return _failed(
                    summary, "runtime_unavailable", "live runtime is unavailable"
                )
            finally:
                self._close_stream(stream)

        self._end_boundary(CoverageGapReason.AGENT_OFFLINE)
        return _completed(summary, interrupted=True)

    def _begin_run(self, summary: _MutableSummary) -> None:
        self._state.start_processing_run(
            self._scope,
            self._new_identity(IdentityKind.PROCESSING_RUN),
            expected_configuration_bundle_id=self._configuration_bundle_id,
        )
        summary.processing_runs_started += 1

    def _open_session(self, summary: _MutableSummary) -> tuple[LiveEvaluator, EvidenceRing]:
        evaluator, ring = self._reset_pipeline()
        self._state.open_stream_session(
            self._scope,
            self._new_identity(IdentityKind.STREAM_SESSION),
        )
        summary.stream_sessions_started += 1
        return evaluator, ring

    def _reset_pipeline(self) -> tuple[LiveEvaluator, EvidenceRing]:
        try:
            self._tracker.reset()
            evaluator = self._evaluator_factory()
        except Exception as exc:
            raise LiveInferenceUnavailable from exc
        try:
            ring = self._evidence_ring_factory(self._policy.evidence_ring_capacity)
        except Exception as exc:
            raise LiveEvidenceUnavailable from exc
        return evaluator, ring

    def _end_boundary(self, reason: CoverageGapReason) -> None:
        try:
            self._state.end_stream_session(self._scope, reason)
        except Exception:  # noqa: BLE001 - recovery owns an unavailable state journal.
            # A no-frame source failure can have no open session. The state
            # remains SHADOW_STARTING and the bounded retry loop owns recovery.
            return

    def _configuration_remains_active(self, configuration_id: str | None) -> bool:
        snapshot = self._state.snapshot(self._scope)
        return bool(
            snapshot is not None
            and snapshot.configuration_bundle_id == configuration_id
            and snapshot.requested_state is DesiredLiveState.SHADOW
            and snapshot.acknowledged_state is DesiredLiveState.SHADOW
        )

    def _block_expected_configuration(self, code: LiveBlockCode) -> bool:
        if self._configuration_bundle_id is None:
            return False
        return self._state.block_configuration_if_current(
            self._scope,
            self._configuration_bundle_id,
            safe_block_code=code,
        )

    def _configuration_changed(
        self, summary: _MutableSummary
    ) -> AdapterResult[LiveExecutionSummary]:
        self._safe_state(LiveSafeState.CONFIGURATION_CHANGED)
        summary.terminal_safe_state = LiveSafeState.CONFIGURATION_CHANGED
        return _completed(summary, interrupted=False)

    def _safe_state(self, state: LiveSafeState) -> None:
        try:
            self._observer.on_safe_state(state)
        except Exception:  # noqa: BLE001 - callbacks are optional integration seams.
            # Status callbacks are later integration work; they cannot make a
            # local safety boundary less safe or surface arbitrary text.
            return

    def _offer_developer_overlay(
        self,
        frame: Frame,
        detections: list[TrackedDetection],
    ) -> None:
        if self._developer_overlay is None:
            return
        try:
            self._developer_overlay.offer(frame, detections)
        except Exception:  # noqa: BLE001 - preview failures cannot affect live execution.
            return

    def _close_developer_overlay(self) -> None:
        if self._developer_overlay is None:
            return
        try:
            self._developer_overlay.close()
        except Exception:  # noqa: BLE001 - preview cleanup cannot fail the supervisor.
            return

    def _should_stop(self, control: SupervisorControl) -> bool:
        return self._shutdown_requested.is_set() or control.shutdown_requested

    @staticmethod
    def _close_stream(stream: LiveFrameStream | None) -> None:
        if stream is None:
            return
        try:
            stream.close()
        except Exception:  # noqa: BLE001 - close is best effort after a safe boundary.
            return


@dataclass(slots=True)
class _MutableSummary:
    processing_runs_started: int = 0
    stream_sessions_started: int = 0
    frames_received: int = 0
    frames_inferred: int = 0
    candidates_emitted: int = 0
    clock_untrusted_frames: int = 0
    queue_frames_dropped: int = 0
    reconnect_attempts: int = 0
    terminal_safe_state: LiveSafeState | None = None

    def freeze(self) -> LiveExecutionSummary:
        return LiveExecutionSummary(
            processing_runs_started=self.processing_runs_started,
            stream_sessions_started=self.stream_sessions_started,
            frames_received=self.frames_received,
            frames_inferred=self.frames_inferred,
            candidates_emitted=self.candidates_emitted,
            clock_untrusted_frames=self.clock_untrusted_frames,
            queue_frames_dropped=self.queue_frames_dropped,
            reconnect_attempts=self.reconnect_attempts,
            terminal_safe_state=self.terminal_safe_state,
        )


def _clock_is_trusted(
    current: ClockObservation,
    previous: ClockObservation | None,
    policy: ClockTrustPolicy,
) -> bool:
    if current.offset_milliseconds is None:
        return False
    if abs(current.offset_milliseconds) > int(policy.maximum_offset.total_seconds() * 1_000):
        return False
    if previous is None:
        return True
    if current.monotonic_seconds <= previous.monotonic_seconds:
        return False
    expected_wall_advance = current.monotonic_seconds - previous.monotonic_seconds
    actual_wall_advance = (current.observed_at - previous.observed_at).total_seconds()
    return (
        abs(actual_wall_advance - expected_wall_advance) <= policy.maximum_wall_jump.total_seconds()
    )


def _system_clock() -> ClockObservation:
    return ClockObservation(
        observed_at=datetime.now(UTC),
        monotonic_seconds=time.monotonic(),
        offset_milliseconds=0,
    )


def _completed(
    summary: _MutableSummary, *, interrupted: bool
) -> AdapterResult[LiveExecutionSummary]:
    return AdapterResult(
        AdapterStatus.INTERRUPTED if interrupted else AdapterStatus.COMPLETED,
        summary.freeze(),
    )


def _failed(
    summary: _MutableSummary,
    code: str,
    message: str,
) -> AdapterResult[LiveExecutionSummary]:
    return AdapterResult(AdapterStatus.FAILED, summary.freeze(), code, message)


__all__ = [
    "BoundedLatestFrameQueue",
    "ClockObservation",
    "ClockTrustPolicy",
    "ContinuousLiveShadowAdapter",
    "ContinuousLiveSource",
    "EvidenceRing",
    "LiveCandidateObservation",
    "LiveEvaluator",
    "LiveEvidenceUnavailable",
    "LiveExecutionError",
    "LiveExecutionObserver",
    "LiveExecutionPolicy",
    "LiveExecutionSummary",
    "LiveFrameStream",
    "LiveInferenceUnavailable",
    "LiveSafeState",
    "LiveSourceAuthenticationFailed",
    "LiveSourceFrame",
    "LiveSourceStale",
    "LiveSourceUnavailable",
    "LiveTracker",
    "MpsAdmission",
    "ReconnectBackoff",
    "RuntimeMpsAdmission",
]
