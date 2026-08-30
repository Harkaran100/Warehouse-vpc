"""P2-011 continuous live-shadow adapter tests with synthetic source seams."""

from __future__ import annotations

import json
import threading
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import numpy as np
import pytest

from tests.phase2.edge.test_live_state import _paired_store
from tests.phase2.shared.fakes import fixed_clock
from warehouse_vpc.common.types import Frame, TrackedDetection
from warehouse_vpc.contracts.canonical import canonical_sha256
from warehouse_vpc.contracts.live import (
    CoverageGapReason,
    FrameSpace,
    LiveShadowCompatibility,
    LiveShadowConfigurationBundle,
    LiveShadowSemanticConfiguration,
    ProcedureConfirmationReference,
)
from warehouse_vpc.edge.live_evidence import LiveEvidenceFinalizer, LiveEvidenceObserver
from warehouse_vpc.edge.live_execution import (
    BoundedLatestFrameQueue,
    ClockObservation,
    ContinuousLiveShadowAdapter,
    LiveExecutionError,
    LiveExecutionPolicy,
    LiveSafeState,
    LiveSourceFrame,
    LiveSourceUnavailable,
    RuntimeMpsAdmission,
)
from warehouse_vpc.edge.live_overlay import LiveOverlayHandoffResult
from warehouse_vpc.edge.live_state import LiveBlockCode, LiveEdgeState
from warehouse_vpc.edge.supervisor import (
    AdapterStatus,
    EdgeSupervisor,
    ShutdownCause,
    ShutdownRequest,
    SupervisorControl,
)
from warehouse_vpc.vpd.model import CandidateEvent, EventOutcome, ProcedureMode

_FIXTURE_PATH = Path(__file__).parents[1] / "contracts" / "fixtures" / "live_contract_core.json"
_FRAME_SPACE = FrameSpace(width=1920, height=1080)


def _bundle(
    *,
    configuration_bundle_id: str | None = None,
    configuration_version: int | None = None,
) -> LiveShadowConfigurationBundle:
    fixture = cast(dict[str, Any], json.loads(_FIXTURE_PATH.read_text(encoding="utf-8")))["happy"]
    semantic = LiveShadowSemanticConfiguration.model_validate(fixture["semantic_configuration"])
    confirmation = deepcopy(fixture["confirmation"])
    confirmation["semantic_digest"] = semantic.semantic_digest
    raw = deepcopy(fixture["bundle"])
    raw["semantic_configuration"] = semantic.model_dump(mode="json")
    raw["semantic_digest"] = semantic.semantic_digest
    raw["confirmation"] = ProcedureConfirmationReference.model_validate(confirmation).model_dump(
        mode="json"
    )
    raw["compatibility"] = LiveShadowCompatibility.model_validate(raw["compatibility"]).model_dump(
        mode="json"
    )
    if configuration_bundle_id is not None:
        raw["configuration_bundle_id"] = configuration_bundle_id
    if configuration_version is not None:
        raw["configuration_version"] = configuration_version
    raw["content_digest"] = canonical_sha256(
        {
            "semantic_configuration": raw["semantic_configuration"],
            "semantic_digest": raw["semantic_digest"],
            "confirmation": raw["confirmation"],
            "desired_state": raw["desired_state"],
            "location_profile_content": raw["location_profile_content"],
            "threshold_policy_content": raw["threshold_policy_content"],
            "compatibility": raw["compatibility"],
        }
    )
    return LiveShadowConfigurationBundle.model_validate(raw)


def _acknowledged_state(tmp_path: Path) -> tuple[LiveEdgeState, Any]:
    clock = fixed_clock()
    store = _paired_store(tmp_path / "edge.db")
    state = LiveEdgeState(store, now=clock.now)
    bundle = _bundle()
    state.stage_configuration(bundle)
    state.acknowledge_configuration(bundle.semantic_configuration.scope, bundle.configuration_bundle_id)
    return state, bundle.semantic_configuration.scope


def _frame(index: int, *, width: int = 1920, height: int = 1080) -> LiveSourceFrame:
    image = np.zeros((height, width, 3), dtype=np.uint8)
    return LiveSourceFrame(Frame(index=index, timestamp_s=float(index), image=image), 10.0)


def _candidate() -> CandidateEvent:
    return CandidateEvent(
        procedure_id="proc-live",
        procedure_version=1,
        procedure_hash="a" * 64,
        location_profile_id="profile-live",
        location_profile_version=1,
        location_profile_hash="b" * 64,
        template_id="W-SAF-004",
        mode=ProcedureMode.SHADOW,
        outcome=EventOutcome.VIOLATED,
        track_id=1,
        zone_id="zone-a",
        entity_category="person",
        entry_timestamp_s=0.0,
        violation_timestamp_s=1.0,
        rule_text="Synthetic test rule",
        severity="safety",
    )


class _ScriptedStream:
    def __init__(
        self,
        reads: Sequence[Sequence[LiveSourceFrame] | Exception],
        *,
        on_return: Callable[[], None] | None = None,
    ) -> None:
        self._reads = list(reads)
        self._on_return = on_return
        self.close_count = 0

    def read_frames(self, *, timeout_seconds: float) -> Sequence[LiveSourceFrame]:
        del timeout_seconds
        if not self._reads:
            raise LiveSourceUnavailable("synthetic source exhausted")
        value = self._reads.pop(0)
        if isinstance(value, Exception):
            raise value
        if self._on_return is not None:
            self._on_return()
        return value

    def close(self) -> None:
        self.close_count += 1


class _ScriptedSource:
    def __init__(self, streams: Sequence[_ScriptedStream | Exception]) -> None:
        self._streams = list(streams)
        self.open_count = 0

    def open(self, *, timeout_seconds: float) -> _ScriptedStream:
        del timeout_seconds
        self.open_count += 1
        if not self._streams:
            raise LiveSourceUnavailable("synthetic source exhausted")
        value = self._streams.pop(0)
        if isinstance(value, Exception):
            raise value
        return value


class _Tracker:
    def __init__(self, *, on_detect: Callable[[Frame], None] | None = None) -> None:
        self.on_detect = on_detect
        self.load_count = 0
        self.reset_count = 0
        self.detected_indices: list[int] = []

    def load(self) -> None:
        self.load_count += 1

    def reset(self) -> None:
        self.reset_count += 1

    def detect(self, frame: Frame) -> list[TrackedDetection]:
        self.detected_indices.append(frame.index)
        if self.on_detect is not None:
            self.on_detect(frame)
        return []


class _Evaluator:
    def __init__(
        self,
        candidates: Sequence[CandidateEvent] = (),
        *,
        on_evaluate: Callable[[], None] | None = None,
    ) -> None:
        self._candidates = list(candidates)
        self._on_evaluate = on_evaluate
        self.calls: list[tuple[float, datetime]] = []

    def evaluate(
        self,
        detections: list[TrackedDetection],
        frame_timestamp_s: float,
        wall_time: datetime,
    ) -> list[CandidateEvent]:
        del detections
        self.calls.append((frame_timestamp_s, wall_time))
        if self._on_evaluate is not None:
            self._on_evaluate()
        return list(self._candidates)


class _Ring:
    def __init__(self) -> None:
        self.indices: list[int] = []

    def push(self, frame: Frame, detections: list[TrackedDetection]) -> None:
        del detections
        self.indices.append(frame.index)

    def frames_since(self, timestamp_s: float) -> list[tuple[Frame, list[TrackedDetection]]]:
        del timestamp_s
        return []


class _MpsAdmission:
    def __init__(self, *, fails: bool = False) -> None:
        self.fails = fails
        self.calls = 0

    def require_mps(self) -> None:
        self.calls += 1
        if self.fails:
            raise RuntimeError("synthetic MPS absence")


def test_runtime_mps_admission_latches_one_success_across_threads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    probe_started = threading.Event()
    release_probe = threading.Event()
    calls: list[str] = []

    def probe(detector_config: str) -> None:
        calls.append(detector_config)
        probe_started.set()
        assert release_probe.wait(timeout=1)

    monkeypatch.setattr("warehouse_vpc.edge.runtime.require_supported_host", probe)
    admission = RuntimeMpsAdmission("config/detector.json")
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(admission.require_mps) for _ in range(8)]
        assert probe_started.wait(timeout=1)
        release_probe.set()
        for future in futures:
            future.result(timeout=1)

    admission.require_mps()

    assert calls == ["config/detector.json"]


def test_runtime_mps_admission_never_latches_a_failed_probe(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    attempts = 0

    def probe(_detector_config: str) -> None:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise RuntimeError("synthetic MPS absence")

    monkeypatch.setattr("warehouse_vpc.edge.runtime.require_supported_host", probe)
    admission = RuntimeMpsAdmission("config/detector.json")

    with pytest.raises(RuntimeError, match="synthetic MPS absence"):
        admission.require_mps()
    admission.require_mps()
    admission.require_mps()

    assert attempts == 2


class _Observer:
    def __init__(self) -> None:
        self.candidates: list[tuple[CandidateEvent, datetime, float]] = []
        self.safe_states: list[LiveSafeState] = []

    def on_candidate(self, observation: Any) -> None:
        self.candidates.append(
            (observation.candidate, observation.occurrence_at, observation.monotonic_at)
        )

    def on_safe_state(self, state: LiveSafeState) -> None:
        self.safe_states.append(state)


class _Backoff:
    def __init__(self, *, on_wait: Callable[[], None] | None = None) -> None:
        self.attempts: list[int] = []
        self._on_wait = on_wait

    def wait(self, attempt: int) -> None:
        self.attempts.append(attempt)
        if self._on_wait is not None:
            self._on_wait()


class _DeveloperOverlay:
    def __init__(self) -> None:
        self.frames: list[int] = []
        self.detection_counts: list[int] = []
        self.close_count = 0

    def offer(self, frame: Frame, detections: Sequence[TrackedDetection]) -> LiveOverlayHandoffResult:
        self.frames.append(frame.index)
        self.detection_counts.append(len(detections))
        return LiveOverlayHandoffResult.ACCEPTED

    def close(self) -> None:
        self.close_count += 1


class _FailingDeveloperOverlay(_DeveloperOverlay):
    def offer(self, frame: Frame, detections: Sequence[TrackedDetection]) -> LiveOverlayHandoffResult:
        super().offer(frame, detections)
        raise RuntimeError("synthetic local overlay failure")


class _FailingRing(_Ring):
    def push(self, frame: Frame, detections: list[TrackedDetection]) -> None:
        del frame, detections
        raise OSError("synthetic evidence ring failure")


class _FailingObserver(_Observer):
    def on_candidate(self, observation: Any) -> None:
        del observation
        raise OSError("synthetic evidence observer failure")


def _clock_sequence(*observations: ClockObservation) -> Callable[[], ClockObservation]:
    queued = list(observations)

    def clock() -> ClockObservation:
        if not queued:
            raise AssertionError("clock called more often than expected")
        return queued.pop(0)

    return clock


def _clock_sequence_then_shutdown(
    adapter_holder: list[ContinuousLiveShadowAdapter],
    *observations: ClockObservation,
) -> Callable[[], ClockObservation]:
    queued = list(observations)

    def clock() -> ClockObservation:
        if not queued:
            raise AssertionError("clock called more often than expected")
        observation = queued.pop(0)
        if not queued:
            adapter_holder[0].request_shutdown(_shutdown_request())
        return observation

    return clock


def _shutdown_request() -> ShutdownRequest:
    return ShutdownRequest(ShutdownCause.OPERATOR, None, 0.0, 1.0)


def _adapter(
    state: LiveEdgeState,
    scope: Any,
    source: _ScriptedSource,
    tracker: _Tracker,
    evaluator_factory: Callable[[], _Evaluator],
    *,
    observer: _Observer | None = None,
    developer_overlay: _DeveloperOverlay | None = None,
    backoff: _Backoff | None = None,
    policy: LiveExecutionPolicy | None = None,
    clock: Callable[[], ClockObservation] | None = None,
    evidence_ring_factory: Callable[[int], Any] | None = None,
) -> ContinuousLiveShadowAdapter:
    return ContinuousLiveShadowAdapter(
        state=state,
        scope=scope,
        expected_frame_space=_FRAME_SPACE,
        source=source,
        tracker=tracker,
        evaluator_factory=evaluator_factory,
        mps_admission=_MpsAdmission(),
        evidence_ring_factory=evidence_ring_factory or (lambda _capacity: _Ring()),
        observer=observer,
        developer_overlay=developer_overlay,
        backoff=backoff,
        policy=policy,
        monotonic=lambda: 10.0,
        clock=clock,
    )


def test_supervisor_hosts_one_uninterrupted_session_and_closes_it_on_shutdown(tmp_path: Path) -> None:
    state, scope = _acknowledged_state(tmp_path)
    holder: list[ContinuousLiveShadowAdapter] = []
    stream = _ScriptedStream([[_frame(1), _frame(2)]])
    tracker = _Tracker(on_detect=lambda _frame: holder[0].request_shutdown(_shutdown_request()))
    evaluator = _Evaluator()
    adapter = _adapter(state, scope, _ScriptedSource([stream]), tracker, lambda: evaluator)
    holder.append(adapter)

    result = EdgeSupervisor(adapter).run()

    assert result.succeeded
    assert result.adapter_result is not None
    assert result.adapter_result.status is AdapterStatus.INTERRUPTED
    assert result.adapter_result.payload.processing_runs_started == 1
    assert result.adapter_result.payload.stream_sessions_started == 1
    assert result.adapter_result.payload.frames_inferred == 1
    assert tracker.load_count == 1
    assert tracker.reset_count == 1
    assert stream.close_count == 1
    assert state._store.fetch_one("SELECT COUNT(*) FROM live_stream_sessions") == (1,)
    assert state._store.fetch_one("SELECT reason FROM live_coverage_gaps") == ("AGENT_OFFLINE",)


def test_post_inference_local_overlay_is_non_authoritative_and_closes_with_adapter(tmp_path: Path) -> None:
    state, scope = _acknowledged_state(tmp_path)
    holder: list[ContinuousLiveShadowAdapter] = []
    overlay = _DeveloperOverlay()
    tracker = _Tracker(on_detect=lambda _frame: holder[0].request_shutdown(_shutdown_request()))
    adapter = _adapter(
        state,
        scope,
        _ScriptedSource([_ScriptedStream([[_frame(1)]])]),
        tracker,
        _Evaluator,
        developer_overlay=overlay,
    )
    holder.append(adapter)

    result = adapter.execute(SupervisorControl())

    assert result.status is AdapterStatus.INTERRUPTED
    assert result.payload.frames_inferred == 1
    assert overlay.frames == [1]
    assert overlay.detection_counts == [0]
    assert overlay.close_count == 1
    assert state._store.fetch_one("SELECT COUNT(*) FROM outbox_operations") == (0,)
    assert state._store.fetch_one("SELECT COUNT(*) FROM live_event_evidence_finalizations") == (0,)


def test_failed_developer_overlay_cannot_change_live_execution_result(tmp_path: Path) -> None:
    state, scope = _acknowledged_state(tmp_path)
    holder: list[ContinuousLiveShadowAdapter] = []
    overlay = _FailingDeveloperOverlay()
    tracker = _Tracker(on_detect=lambda _frame: holder[0].request_shutdown(_shutdown_request()))
    adapter = _adapter(
        state,
        scope,
        _ScriptedSource([_ScriptedStream([[_frame(1)]])]),
        tracker,
        _Evaluator,
        developer_overlay=overlay,
    )
    holder.append(adapter)

    result = adapter.execute(SupervisorControl())

    assert result.status is AdapterStatus.INTERRUPTED
    assert result.payload.frames_inferred == 1
    assert overlay.frames == [1]
    assert overlay.close_count == 1


def test_reconnect_ends_old_session_opens_gap_and_resets_pipeline(tmp_path: Path) -> None:
    state, scope = _acknowledged_state(tmp_path)
    holder: list[ContinuousLiveShadowAdapter] = []
    first = _ScriptedStream([[_frame(1)], LiveSourceUnavailable("synthetic disconnect")])
    second = _ScriptedStream([[_frame(2)]])
    tracker = _Tracker(
        on_detect=lambda frame: holder[0].request_shutdown(_shutdown_request())
        if frame.index == 2
        else None
    )
    evaluators: list[_Evaluator] = []
    backoff = _Backoff()

    def make_evaluator() -> _Evaluator:
        evaluator = _Evaluator()
        evaluators.append(evaluator)
        return evaluator

    adapter = _adapter(
        state,
        scope,
        _ScriptedSource([first, second]),
        tracker,
        make_evaluator,
        backoff=backoff,
    )
    holder.append(adapter)

    result = adapter.execute(SupervisorControl())

    assert result.status is AdapterStatus.INTERRUPTED
    assert result.payload.processing_runs_started == 2
    assert result.payload.stream_sessions_started == 2
    assert tracker.reset_count == 2
    assert len(evaluators) == 2
    assert backoff.attempts == [1]
    assert state._store.fetch_one("SELECT COUNT(*) FROM live_coverage_gaps") == (2,)
    assert state._store.fetch_one(
        "SELECT reason FROM live_coverage_gaps ORDER BY coverage_gap_id LIMIT 1"
    ) == ("SOURCE_UNAVAILABLE",)


def test_configuration_replacement_during_reconnect_cannot_open_the_old_source_again(
    tmp_path: Path,
) -> None:
    state, scope = _acknowledged_state(tmp_path)
    replacement = _bundle(
        configuration_bundle_id="cfg_" + "f" * 32,
        configuration_version=2,
    )

    def replace_configuration() -> None:
        state.stage_configuration(replacement)
        state.acknowledge_configuration(scope, replacement.configuration_bundle_id)

    source = _ScriptedSource(
        [_ScriptedStream([LiveSourceUnavailable("synthetic disconnect")])]
    )
    observer = _Observer()
    adapter = _adapter(
        state,
        scope,
        source,
        _Tracker(),
        _Evaluator,
        observer=observer,
        backoff=_Backoff(on_wait=replace_configuration),
    )

    result = adapter.execute(SupervisorControl())

    assert result.status is AdapterStatus.COMPLETED
    assert result.payload.terminal_safe_state is LiveSafeState.CONFIGURATION_CHANGED
    assert result.payload.processing_runs_started == 1
    assert source.open_count == 1
    assert observer.safe_states == [LiveSafeState.CONFIGURATION_CHANGED]


def test_stale_source_reconnect_exhaustion_is_bounded_and_visible(tmp_path: Path) -> None:
    state, scope = _acknowledged_state(tmp_path)
    stale = LiveSourceFrame(_frame(1).frame, received_at_monotonic=0.0)
    source = _ScriptedSource([_ScriptedStream([[stale]]) for _ in range(3)])
    tracker = _Tracker()
    observer = _Observer()
    backoff = _Backoff()
    adapter = _adapter(
        state,
        scope,
        source,
        tracker,
        _Evaluator,
        observer=observer,
        backoff=backoff,
        policy=LiveExecutionPolicy(reconnect_limit=2),
    )

    result = adapter.execute(SupervisorControl())

    assert result.status is AdapterStatus.COMPLETED
    assert result.payload.frames_inferred == 0
    assert result.payload.reconnect_attempts == 3
    assert result.payload.terminal_safe_state is LiveSafeState.RECONNECT_EXHAUSTED
    assert backoff.attempts == [1, 2]
    assert observer.safe_states == [LiveSafeState.RECONNECT_EXHAUSTED]
    assert tracker.detected_indices == []


def test_one_frame_flapping_cannot_reset_the_reconnect_budget(tmp_path: Path) -> None:
    state, scope = _acknowledged_state(tmp_path)
    streams = [
        _ScriptedStream(
            [[_frame(index)], LiveSourceUnavailable("synthetic one-frame disconnect")]
        )
        for index in range(1, 4)
    ]
    backoff = _Backoff()
    adapter = _adapter(
        state,
        scope,
        _ScriptedSource(streams),
        _Tracker(),
        _Evaluator,
        backoff=backoff,
        policy=LiveExecutionPolicy(
            reconnect_limit=2,
            reconnect_reset_after_frames=2,
        ),
    )

    result = adapter.execute(SupervisorControl())

    assert result.status is AdapterStatus.COMPLETED
    assert result.payload.frames_inferred == 3
    assert result.payload.reconnect_attempts == 3
    assert result.payload.terminal_safe_state is LiveSafeState.RECONNECT_EXHAUSTED
    assert backoff.attempts == [1, 2]


def test_no_frame_startup_failure_opens_a_durable_coverage_gap(tmp_path: Path) -> None:
    state, scope = _acknowledged_state(tmp_path)
    adapter = _adapter(
        state,
        scope,
        _ScriptedSource([_ScriptedStream([[]])]),
        _Tracker(),
        _Evaluator,
        policy=LiveExecutionPolicy(reconnect_limit=0),
    )

    result = adapter.execute(SupervisorControl())

    assert result.payload.terminal_safe_state is LiveSafeState.RECONNECT_EXHAUSTED
    assert state._store.fetch_one(
        "SELECT prior_stream_session_id, reason FROM live_coverage_gaps"
    ) == (None, "SOURCE_UNAVAILABLE")
    assert state._store.fetch_one(
        "SELECT status FROM live_processing_runs"
    ) == ("INTERRUPTED",)


def test_resolution_change_blocks_without_scaling_or_inferring_wrong_frame(tmp_path: Path) -> None:
    state, scope = _acknowledged_state(tmp_path)
    stream = _ScriptedStream([[_frame(1), _frame(2, width=1280, height=720)]])
    tracker = _Tracker()
    observer = _Observer()
    adapter = _adapter(state, scope, _ScriptedSource([stream]), tracker, _Evaluator, observer=observer)

    result = adapter.execute(SupervisorControl())

    snapshot = state.snapshot(scope)
    assert result.status is AdapterStatus.COMPLETED
    assert result.payload.terminal_safe_state is LiveSafeState.RESOLUTION_BLOCKED
    assert tracker.detected_indices == [1]
    assert stream.close_count == 1
    assert snapshot is not None
    assert snapshot.observed_state == "BLOCKED_CONFIGURATION"
    assert state._store.fetch_one("SELECT reason FROM live_coverage_gaps") == ("RESOLUTION_CHANGED",)
    assert observer.safe_states == [LiveSafeState.RESOLUTION_BLOCKED]


def test_configuration_change_during_detection_cannot_emit_a_gap_spanning_candidate(tmp_path: Path) -> None:
    state, scope = _acknowledged_state(tmp_path)
    holder: list[ContinuousLiveShadowAdapter] = []
    replacement = _bundle(
        configuration_bundle_id="cfg_" + "f" * 32,
        configuration_version=2,
    )

    def replace_configuration() -> None:
        state.stage_configuration(replacement)
        state.acknowledge_configuration(scope, replacement.configuration_bundle_id)

    stream = _ScriptedStream([[_frame(1), _frame(2)]])
    observer = _Observer()
    adapter = _adapter(
        state,
        scope,
        _ScriptedSource([stream]),
        _Tracker(on_detect=lambda _frame: replace_configuration()),
        lambda: _Evaluator([_candidate()]),
        observer=observer,
    )
    holder.append(adapter)

    result = adapter.execute(SupervisorControl())

    assert result.status is AdapterStatus.COMPLETED
    assert result.payload.candidates_emitted == 0
    assert result.payload.terminal_safe_state is LiveSafeState.CONFIGURATION_CHANGED
    assert observer.candidates == []
    assert observer.safe_states == [LiveSafeState.CONFIGURATION_CHANGED]
    assert state._store.fetch_one("SELECT reason FROM live_coverage_gaps") == ("BLOCKED_CONFIGURATION",)


def test_same_configuration_block_stops_an_already_open_stream(tmp_path: Path) -> None:
    state, scope = _acknowledged_state(tmp_path)
    bundle = state.configuration_bundle(scope)
    assert bundle is not None

    def block_configuration() -> None:
        state.acknowledge_configuration(
            scope,
            bundle.configuration_bundle_id,
            blocked=True,
            safe_block_code=LiveBlockCode.CREDENTIAL_UNAVAILABLE,
        )

    observer = _Observer()
    adapter = _adapter(
        state,
        scope,
        _ScriptedSource([_ScriptedStream([[_frame(1)]])]),
        _Tracker(on_detect=lambda _frame: block_configuration()),
        lambda: _Evaluator([_candidate()]),
        observer=observer,
    )

    result = adapter.execute(SupervisorControl())

    assert result.status is AdapterStatus.COMPLETED
    assert result.payload.candidates_emitted == 0
    assert result.payload.terminal_safe_state is LiveSafeState.CONFIGURATION_CHANGED
    assert observer.safe_states == [LiveSafeState.CONFIGURATION_CHANGED]


def test_configuration_change_during_evaluation_cannot_emit_a_gap_spanning_candidate(tmp_path: Path) -> None:
    state, scope = _acknowledged_state(tmp_path)
    replacement = _bundle(
        configuration_bundle_id="cfg_" + "e" * 32,
        configuration_version=2,
    )

    def replace_configuration() -> None:
        state.stage_configuration(replacement)
        state.acknowledge_configuration(scope, replacement.configuration_bundle_id)

    evaluator = _Evaluator([_candidate()], on_evaluate=replace_configuration)
    adapter = _adapter(
        state,
        scope,
        _ScriptedSource([_ScriptedStream([[_frame(1)]])]),
        _Tracker(),
        lambda: evaluator,
    )

    result = adapter.execute(SupervisorControl())

    assert result.status is AdapterStatus.COMPLETED
    assert result.payload.candidates_emitted == 0
    assert result.payload.terminal_safe_state is LiveSafeState.CONFIGURATION_CHANGED


def test_clock_offset_and_jump_suspend_candidate_emission_until_trust_returns(tmp_path: Path) -> None:
    state, scope = _acknowledged_state(tmp_path)
    holder: list[ContinuousLiveShadowAdapter] = []
    stream = _ScriptedStream([[_frame(1), _frame(2), _frame(3)]])
    tracker = _Tracker(
        on_detect=lambda frame: holder[0].request_shutdown(_shutdown_request())
        if frame.index == 3
        else None
    )
    observer = _Observer()
    evaluator_factory = lambda: _Evaluator([_candidate()])
    start = datetime(2026, 8, 24, tzinfo=UTC)
    adapter = _adapter(
        state,
        scope,
        _ScriptedSource([stream]),
        tracker,
        evaluator_factory,
        observer=observer,
        clock=_clock_sequence(
            ClockObservation(start, 1.0, 0),
            ClockObservation(start + timedelta(seconds=1), 2.0, 9_999),
            ClockObservation(start + timedelta(seconds=2), 3.0, 0),
        ),
    )
    holder.append(adapter)

    result = adapter.execute(SupervisorControl())

    assert result.status is AdapterStatus.INTERRUPTED
    assert result.payload.frames_inferred == 2
    assert result.payload.clock_untrusted_frames == 1
    assert result.payload.candidates_emitted == 2
    assert [item[2] for item in observer.candidates] == [1.0, 3.0]
    assert observer.safe_states == [LiveSafeState.CLOCK_UNTRUSTED]
    assert tracker.reset_count == 3


@pytest.mark.parametrize("wall_delta", (timedelta(seconds=-2), timedelta(seconds=6)))
def test_wall_clock_jump_cannot_emit_candidate_for_jump_frame(tmp_path: Path, wall_delta: timedelta) -> None:
    state, scope = _acknowledged_state(tmp_path)
    holder: list[ContinuousLiveShadowAdapter] = []
    stream = _ScriptedStream([[_frame(1), _frame(2)]])
    observer = _Observer()
    start = datetime(2026, 8, 24, tzinfo=UTC)
    adapter = _adapter(
        state,
        scope,
        _ScriptedSource([stream]),
        _Tracker(),
        lambda: _Evaluator([_candidate()]),
        observer=observer,
        clock=_clock_sequence_then_shutdown(
            holder,
            ClockObservation(start, 1.0, 0),
            ClockObservation(start + wall_delta, 2.0, 0),
        ),
    )
    holder.append(adapter)

    result = adapter.execute(SupervisorControl())

    assert result.payload.candidates_emitted == 1
    assert result.payload.clock_untrusted_frames == 1
    assert observer.safe_states == [LiveSafeState.CLOCK_UNTRUSTED]


def test_mps_failure_blocks_configuration_without_cpu_or_source_open(tmp_path: Path) -> None:
    state, scope = _acknowledged_state(tmp_path)
    source = _ScriptedSource([])
    tracker = _Tracker()
    observer = _Observer()
    adapter = ContinuousLiveShadowAdapter(
        state=state,
        scope=scope,
        expected_frame_space=_FRAME_SPACE,
        source=source,
        tracker=tracker,
        evaluator_factory=_Evaluator,
        mps_admission=_MpsAdmission(fails=True),
        observer=observer,
    )

    result = adapter.execute(SupervisorControl())

    snapshot = state.snapshot(scope)
    assert result.status is AdapterStatus.FAILED
    assert result.failure_code == "host_admission_failed"
    assert source.open_count == 0
    assert tracker.load_count == 0
    assert snapshot is not None
    assert snapshot.observed_state == "BLOCKED_CONFIGURATION"
    assert observer.safe_states == [LiveSafeState.HOST_ADMISSION_FAILED]


def test_tracker_detection_failure_is_not_reported_as_source_decode(tmp_path: Path) -> None:
    state, scope = _acknowledged_state(tmp_path)
    observer = _Observer()

    def fail_detection(_frame: Frame) -> None:
        raise RuntimeError("synthetic model failure")

    result = _adapter(
        state,
        scope,
        _ScriptedSource([_ScriptedStream([[_frame(1)]])]),
        _Tracker(on_detect=fail_detection),
        _Evaluator,
        observer=observer,
    ).execute(SupervisorControl())

    assert result.status is AdapterStatus.FAILED
    assert result.failure_code == "inference_unavailable"
    assert result.payload.terminal_safe_state is LiveSafeState.INFERENCE_UNAVAILABLE
    assert observer.safe_states == [LiveSafeState.INFERENCE_UNAVAILABLE]
    snapshot = state.snapshot(scope)
    assert snapshot is not None
    assert snapshot.observed_state == "INFERENCE_UNAVAILABLE"
    assert snapshot.acknowledged_state is None
    assert state.coverage_gaps(scope)[-1].reason is CoverageGapReason.INFERENCE_UNAVAILABLE
    assert state._store.fetch_one("SELECT reason FROM live_coverage_gaps") == (
        "BLOCKED_CONFIGURATION",
    )


def test_inference_failure_from_old_run_cannot_block_replacement(tmp_path: Path) -> None:
    state, scope = _acknowledged_state(tmp_path)
    replacement = _bundle(
        configuration_bundle_id="cfg_" + "f" * 32,
        configuration_version=2,
    )

    def replace_then_fail(_frame: Frame) -> None:
        state.stage_configuration(replacement)
        state.acknowledge_configuration(scope, replacement.configuration_bundle_id)
        raise RuntimeError("synthetic old-run inference failure")

    result = _adapter(
        state,
        scope,
        _ScriptedSource([_ScriptedStream([[_frame(1)]])]),
        _Tracker(on_detect=replace_then_fail),
        _Evaluator,
    ).execute(SupervisorControl())

    snapshot = state.snapshot(scope)
    assert result.status is AdapterStatus.COMPLETED
    assert result.payload.terminal_safe_state is LiveSafeState.CONFIGURATION_CHANGED
    assert snapshot is not None
    assert snapshot.configuration_bundle_id == replacement.configuration_bundle_id
    assert snapshot.acknowledged_state is not None
    assert snapshot.observed_state == "SHADOW_STARTING"
    assert state._store.fetch_one(
        "SELECT application_state, processing_failure_code "
        "FROM live_configuration_applications WHERE configuration_bundle_id = ?",
        (replacement.configuration_bundle_id,),
    ) == ("ACKNOWLEDGED", None)


def test_tracker_load_failure_blocks_before_source_open(tmp_path: Path) -> None:
    state, scope = _acknowledged_state(tmp_path)
    source = _ScriptedSource([])

    class FailingLoadTracker(_Tracker):
        def load(self) -> None:
            super().load()
            raise RuntimeError("synthetic model load failure")

    result = _adapter(
        state,
        scope,
        source,
        FailingLoadTracker(),
        _Evaluator,
    ).execute(SupervisorControl())

    snapshot = state.snapshot(scope)
    assert result.failure_code == "inference_unavailable"
    assert source.open_count == 0
    assert snapshot is not None
    assert snapshot.observed_state == "INFERENCE_UNAVAILABLE"
    assert snapshot.acknowledged_state is None
    assert state.coverage_gaps(scope)[-1].reason is CoverageGapReason.INFERENCE_UNAVAILABLE


def test_evaluator_failure_is_not_reported_as_source_decode(tmp_path: Path) -> None:
    state, scope = _acknowledged_state(tmp_path)
    observer = _Observer()

    def fail_evaluation() -> None:
        raise RuntimeError("synthetic evaluator failure")

    result = _adapter(
        state,
        scope,
        _ScriptedSource([_ScriptedStream([[_frame(1)]])]),
        _Tracker(),
        lambda: _Evaluator(on_evaluate=fail_evaluation),
        observer=observer,
    ).execute(SupervisorControl())

    assert result.status is AdapterStatus.FAILED
    assert result.failure_code == "inference_unavailable"
    assert observer.safe_states == [LiveSafeState.INFERENCE_UNAVAILABLE]


def test_ring_and_observer_failures_are_bounded_evidence_failures(tmp_path: Path) -> None:
    state, scope = _acknowledged_state(tmp_path / "ring")
    ring_observer = _Observer()
    ring_result = _adapter(
        state,
        scope,
        _ScriptedSource([_ScriptedStream([[_frame(1)]])]),
        _Tracker(),
        _Evaluator,
        observer=ring_observer,
        evidence_ring_factory=lambda _capacity: _FailingRing(),
    ).execute(SupervisorControl())

    observer_state, observer_scope = _acknowledged_state(tmp_path / "observer")
    observer_result = _adapter(
        observer_state,
        observer_scope,
        _ScriptedSource([_ScriptedStream([[_frame(1)]])]),
        _Tracker(),
        lambda: _Evaluator([_candidate()]),
        observer=_FailingObserver(),
    ).execute(SupervisorControl())

    assert ring_result.failure_code == "evidence_unavailable"
    assert ring_result.payload.terminal_safe_state is LiveSafeState.EVIDENCE_UNAVAILABLE
    assert ring_observer.safe_states == [LiveSafeState.EVIDENCE_UNAVAILABLE]
    ring_snapshot = state.snapshot(scope)
    assert ring_snapshot is not None
    assert ring_snapshot.observed_state == "EVIDENCE_UNAVAILABLE"
    assert observer_result.failure_code == "evidence_unavailable"
    assert observer_result.payload.candidates_emitted == 1
    observer_snapshot = observer_state.snapshot(observer_scope)
    assert observer_snapshot is not None
    assert observer_snapshot.observed_state == "EVIDENCE_UNAVAILABLE"


def test_all_same_frame_candidates_are_durably_failed_before_evidence_block(
    tmp_path: Path,
) -> None:
    state, scope = _acknowledged_state(tmp_path)
    bundle = _bundle()

    class NeverEncoder:
        def encode(self, request: object, output_path: Path) -> None:
            del request, output_path
            raise AssertionError("disk reserve must be checked before encoding")

    finalizer = LiveEvidenceFinalizer(
        store=state._store,
        state=state,
        configuration=bundle,
        evidence_root=tmp_path / "evidence",
        encoder=NeverEncoder(),
        disk_usage=lambda _path: SimpleNamespace(free=0),
    )
    semantic = bundle.semantic_configuration
    candidate = replace(
        _candidate(),
        procedure_id=semantic.procedure.procedure_id,
        procedure_version=semantic.procedure.version,
        procedure_hash=semantic.procedure.content_hash,
        location_profile_id=semantic.location_profile.location_profile_id,
        location_profile_version=semantic.location_profile.version,
        location_profile_hash=semantic.location_profile.content_hash,
        template_id=semantic.procedure.template_id,
    )
    second_candidate = replace(candidate, track_id=2)
    stream = _ScriptedStream(
        [
            [_frame(1)],
            AssertionError("no subsequent frame may run after evidence failure"),
        ]
    )

    result = _adapter(
        state,
        scope,
        _ScriptedSource([stream]),
        _Tracker(),
        lambda: _Evaluator([candidate, second_candidate]),
        observer=cast(Any, LiveEvidenceObserver(finalizer)),
    ).execute(SupervisorControl())

    assert result.status is AdapterStatus.FAILED
    assert result.failure_code == "evidence_unavailable"
    assert result.payload.candidates_emitted == 2
    assert state._store.fetch_all(
        """SELECT state, block_code FROM live_event_evidence_finalizations
           ORDER BY candidate_digest"""
    ) == (
        ("BLOCKED", "DISK_RESERVE_LOW"),
        ("BLOCKED", "DISK_RESERVE_LOW"),
    )
    assert state._store.fetch_one(
        "SELECT COUNT(*) FROM outbox_operations WHERE state = 'PENDING'"
    ) == (2,)
    snapshot = state.snapshot(scope)
    assert snapshot is not None
    assert snapshot.observed_state == "EVIDENCE_UNAVAILABLE"


def test_evidence_failure_from_old_run_cannot_block_replacement(tmp_path: Path) -> None:
    state, scope = _acknowledged_state(tmp_path)
    replacement = _bundle(
        configuration_bundle_id="cfg_" + "f" * 32,
        configuration_version=2,
    )

    class ReplacingFailingRing(_Ring):
        def push(self, frame: Frame, detections: list[TrackedDetection]) -> None:
            del frame, detections
            state.stage_configuration(replacement)
            state.acknowledge_configuration(scope, replacement.configuration_bundle_id)
            raise OSError("synthetic old-run evidence failure")

    result = _adapter(
        state,
        scope,
        _ScriptedSource([_ScriptedStream([[_frame(1)]])]),
        _Tracker(),
        _Evaluator,
        evidence_ring_factory=lambda _capacity: ReplacingFailingRing(),
    ).execute(SupervisorControl())

    snapshot = state.snapshot(scope)
    assert result.status is AdapterStatus.COMPLETED
    assert result.payload.terminal_safe_state is LiveSafeState.CONFIGURATION_CHANGED
    assert snapshot is not None
    assert snapshot.configuration_bundle_id == replacement.configuration_bundle_id
    assert snapshot.acknowledged_state is not None
    assert snapshot.observed_state == "SHADOW_STARTING"


def test_source_decoder_failure_keeps_its_source_specific_gap(tmp_path: Path) -> None:
    state, scope = _acknowledged_state(tmp_path)
    result = _adapter(
        state,
        scope,
        _ScriptedSource([
            _ScriptedStream([[_frame(1)], LiveExecutionError("synthetic decode failure")])
        ]),
        _Tracker(),
        _Evaluator,
    ).execute(SupervisorControl())

    assert result.failure_code == "source_decode_failed"
    assert state._store.fetch_one("SELECT reason FROM live_coverage_gaps") == (
        "SOURCE_DECODE_FAILED",
    )


def test_unexpected_runtime_failure_blocks_without_automatic_readmission(tmp_path: Path) -> None:
    state, scope = _acknowledged_state(tmp_path)
    result = _adapter(
        state,
        scope,
        _ScriptedSource([_ScriptedStream([RuntimeError("synthetic runtime failure")])]),
        _Tracker(),
        _Evaluator,
    ).execute(SupervisorControl())

    snapshot = state.snapshot(scope)
    assert result.failure_code == "runtime_unavailable"
    assert snapshot is not None
    assert snapshot.observed_state == "RUNTIME_UNAVAILABLE"
    assert snapshot.acknowledged_state is None
    assert state.coverage_gaps(scope)[-1].reason is CoverageGapReason.RUNTIME_UNAVAILABLE


def test_runtime_failure_from_old_run_cannot_block_replacement(tmp_path: Path) -> None:
    state, scope = _acknowledged_state(tmp_path)
    replacement = _bundle(
        configuration_bundle_id="cfg_" + "f" * 32,
        configuration_version=2,
    )

    class ReplacingRuntimeFailureStream(_ScriptedStream):
        def read_frames(self, *, timeout_seconds: float) -> Sequence[LiveSourceFrame]:
            del timeout_seconds
            state.stage_configuration(replacement)
            state.acknowledge_configuration(scope, replacement.configuration_bundle_id)
            raise RuntimeError("synthetic old-run runtime failure")

    result = _adapter(
        state,
        scope,
        _ScriptedSource([ReplacingRuntimeFailureStream([])]),
        _Tracker(),
        _Evaluator,
    ).execute(SupervisorControl())

    snapshot = state.snapshot(scope)
    assert result.status is AdapterStatus.COMPLETED
    assert result.payload.terminal_safe_state is LiveSafeState.CONFIGURATION_CHANGED
    assert snapshot is not None
    assert snapshot.configuration_bundle_id == replacement.configuration_bundle_id
    assert snapshot.acknowledged_state is not None
    assert snapshot.observed_state == "SHADOW_STARTING"


def test_bounded_latest_queue_discards_oldest_frame_and_keeps_pipeline_live() -> None:
    queue = BoundedLatestFrameQueue(capacity=2)

    queue.offer(_frame(1))
    queue.offer(_frame(2))
    queue.offer(_frame(3))

    assert queue.dropped == 1
    assert [queue.take().frame.index, queue.take().frame.index] == [2, 3]  # type: ignore[union-attr]
    assert queue.take() is None
