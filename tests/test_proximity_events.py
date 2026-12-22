import json
from dataclasses import replace

import numpy as np
import pytest

from scripts.spatial_video import run_frames
from tests.test_spatial_video import FakeTracker, monitor
from warehouse_vpc.common.types import Frame
from warehouse_vpc.proximity_events import ProximityEventEvaluator
from warehouse_vpc.spatial_monitor import ProximityObservation


def observation(t: float, distance: float, worker: int = 2, vehicle: int = 1) -> ProximityObservation:
    return ProximityObservation(worker, vehicle, t, distance, 1.0, (1.0, 0.0), True)


def test_duration_missing_gap_and_emit_only_once() -> None:
    evaluator = ProximityEventEvaluator(threshold_m=2, min_duration_s=0.3, max_gap_s=0.25)
    assert evaluator.evaluate([observation(0, 2)], 0) == []
    assert evaluator.evaluate([], 0.1) == []
    assert evaluator.evaluate([observation(0.2, 1.5)], 0.2) == []
    event = evaluator.evaluate([observation(0.4, 1)], 0.4)[0]
    assert event.elapsed_s == pytest.approx(0.4)
    assert event.minimum_distance_m == 1
    assert evaluator.evaluate([observation(0.5, 1)], 0.5) == []


def test_far_observation_or_large_gap_starts_new_occurrence() -> None:
    evaluator = ProximityEventEvaluator(threshold_m=2, min_duration_s=0.2, max_gap_s=0.25)
    evaluator.evaluate([observation(0, 1)], 0)
    evaluator.evaluate([observation(0.1, 3)], 0.1)
    assert evaluator.evaluate([observation(0.2, 1)], 0.2) == []
    assert evaluator.evaluate([observation(0.5, 1)], 0.5) == []
    assert len(evaluator.evaluate([observation(0.75, 1)], 0.75)) == 1
    evaluator.reset()
    assert evaluator.evaluate([observation(0, 1)], 0) == []


def test_pair_isolation_and_invalid_frame_does_not_change_state() -> None:
    evaluator = ProximityEventEvaluator(threshold_m=2, min_duration_s=0.1, max_gap_s=1)
    evaluator.evaluate([observation(0, 1), observation(0, 1, worker=3)], 0)
    first = observation(0.2, 1)
    with pytest.raises(ValueError, match="duplicate"):
        evaluator.evaluate([first, first], 0.2)
    with pytest.raises(ValueError, match="invalid"):
        evaluator.evaluate([replace(first, distance_m=float("nan"))], 0.2)
    result = evaluator.evaluate([first, observation(0.2, 3, worker=3)], 0.2)
    assert [event.worker_track_id for event in result] == [2]
    with pytest.raises(ValueError, match="strictly increasing"):
        evaluator.evaluate([], 0.2)


def test_optional_video_events_and_reset(tmp_path) -> None:
    image = np.zeros((100, 100, 3), dtype=np.uint8)
    frames = [Frame(0, 0, image), Frame(1, 0.1, image), Frame(2, 0.2, image)]
    evaluator = ProximityEventEvaluator(threshold_m=2, min_duration_s=0.1, max_gap_s=0.2)
    output = tmp_path / "events.jsonl"
    run_frames(frames, FakeTracker(), monitor(), output, width=100, height=100,
               metadata={}, event_evaluator=evaluator)
    records = [json.loads(line) for line in output.read_text().splitlines()]
    assert len(records[2]["development_proximity_events"]) == 1
    assert records[3]["development_proximity_events"] == []
    # The session reset permits time to start over for an independent recording.
    assert evaluator.evaluate([observation(0, 1)], 0) == []


def test_dynamic_zone_trigger_uses_membership_and_ends_on_exit() -> None:
    evaluator = ProximityEventEvaluator(trigger="dynamic_zone", min_duration_s=0.2, max_gap_s=0.3)
    assert evaluator.evaluate([observation(0, 99)], 0) == []
    event = evaluator.evaluate([observation(0.2, 98)], 0.2)[0]
    assert event.trigger == "dynamic_zone"
    assert event.threshold_m is None
    assert event.minimum_distance_m == 98
    assert evaluator.evaluate([replace(observation(0.3, 0.1), inside_dynamic_zone=False)], 0.3) == []
    assert evaluator.evaluate([observation(0.4, 2)], 0.4) == []
    assert len(evaluator.evaluate([observation(0.6, 2)], 0.6)) == 1


def test_unknown_motion_allows_distance_but_not_dynamic_zone_candidate() -> None:
    unknown = replace(observation(0, 1), vehicle_speed_m_s=None,
                      vehicle_direction=None, inside_dynamic_zone=None)
    distance = ProximityEventEvaluator(threshold_m=2, min_duration_s=0, max_gap_s=1)
    dynamic = ProximityEventEvaluator(trigger="dynamic_zone", min_duration_s=0, max_gap_s=1)
    assert len(distance.evaluate([unknown], 0)) == 1
    assert dynamic.evaluate([unknown], 0) == []


def test_unknown_zone_does_not_count_as_exit_or_extend_last_seen() -> None:
    evaluator = ProximityEventEvaluator(trigger="dynamic_zone", min_duration_s=0.2, max_gap_s=0.15)
    assert evaluator.evaluate([observation(0, 1)], 0) == []
    unknown = replace(observation(0.1, 1), vehicle_speed_m_s=None,
                      vehicle_direction=None, inside_dynamic_zone=None)
    assert evaluator.evaluate([unknown], 0.1) == []
    # The unknown frame does not refresh last_seen, so the prior occurrence expires.
    assert evaluator.evaluate([observation(0.2, 1)], 0.2) == []


def test_optional_video_dynamic_zone_events(tmp_path) -> None:
    image = np.zeros((100, 100, 3), dtype=np.uint8)
    frames = [Frame(0, 0, image), Frame(1, 0.1, image), Frame(2, 0.2, image)]
    evaluator = ProximityEventEvaluator(trigger="dynamic_zone", min_duration_s=0.1, max_gap_s=0.2)
    output = tmp_path / "dynamic-events.jsonl"
    run_frames(frames, FakeTracker(), monitor(), output, width=100, height=100,
               metadata={}, event_evaluator=evaluator)
    records = [json.loads(line) for line in output.read_text().splitlines()]
    assert records[3]["development_proximity_events"][0]["trigger"] == "dynamic_zone"


def test_invalid_trigger_configuration() -> None:
    with pytest.raises(ValueError, match="requires a threshold"):
        ProximityEventEvaluator(min_duration_s=0, max_gap_s=1)
    with pytest.raises(ValueError, match="must not specify"):
        ProximityEventEvaluator(trigger="dynamic_zone", threshold_m=1, min_duration_s=0, max_gap_s=1)


@pytest.mark.parametrize("threshold,duration,gap", [(0, 0, 1), (1, -1, 1), (1, 0, 0)])
def test_invalid_parameters(threshold: float, duration: float, gap: float) -> None:
    with pytest.raises(ValueError):
        ProximityEventEvaluator(threshold_m=threshold, min_duration_s=duration, max_gap_s=gap)
