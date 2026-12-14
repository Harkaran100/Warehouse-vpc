"""Synthetic coverage for the standalone tracked zone-count evaluator."""

from __future__ import annotations

import datetime

import pytest
from pydantic import ValidationError

from warehouse_vpc.common.types import BoundingBox, TrackedDetection
from warehouse_vpc.vpd.count import ZoneCountConfig, ZoneCountEvaluator
from warehouse_vpc.zones import load_location_profile

ACTIVE = datetime.datetime(2026, 8, 3, 13, tzinfo=datetime.UTC)
INACTIVE = datetime.datetime(2026, 8, 2, 13, tzinfo=datetime.UTC)
PROFILE = load_location_profile("config/cameras/sample_profile.json")


def config(**updates: object) -> ZoneCountConfig:
    return ZoneCountConfig.model_validate({
        "rule_id": "occupancy", "category": "person", "zone_id": "aisle_1",
        "schedule_id": "forklift_hours", "minimum_count": 2,
        "minimum_duration_s": 2.0, "max_observation_gap_s": 1.0,
        **updates,
    })


def detection(track_id: int, *, label: str = "person", inside: bool = True) -> TrackedDetection:
    box = BoundingBox(300, 150, 350, 250) if inside else BoundingBox(10, 10, 20, 20)
    return TrackedDetection(
        label=label, confidence=0.9, box=box,
        frame_index=0, timestamp_s=0.0, track_id=track_id,
    )


def test_unique_tracks_must_meet_threshold_for_duration_and_fire_once() -> None:
    evaluator = ZoneCountEvaluator(config(), PROFILE, enabled_labels=["person"])
    frame = [detection(1), detection(1), detection(2), detection(-1),
             detection(3, label="forklift"), detection(4, inside=False)]
    assert evaluator.evaluate(frame, 0.0, ACTIVE) == []
    assert evaluator.evaluate(frame, 1.0, ACTIVE) == []
    events = evaluator.evaluate(frame, 2.0, ACTIVE)
    assert len(events) == 1
    event = events[0]
    assert event.track_ids == (1, 2)
    assert event.observed_count == event.minimum_count == 2
    assert (event.started_at_s, event.triggered_at_s) == (0.0, 2.0)
    assert event.rule_hash == config().content_hash
    assert event.location_profile_hash == PROFILE.content_hash
    assert evaluator.evaluate(frame, 3.0, ACTIVE) == []


def test_below_threshold_ends_occurrence_and_allows_a_new_event() -> None:
    evaluator = ZoneCountEvaluator(config(minimum_duration_s=1.0), PROFILE)
    two = [detection(1), detection(2)]
    assert evaluator.evaluate(two, 0.0, ACTIVE) == []
    assert len(evaluator.evaluate(two, 1.0, ACTIVE)) == 1
    assert evaluator.evaluate([detection(1)], 2.0, ACTIVE) == []
    assert evaluator.evaluate(two, 3.0, ACTIVE) == []
    assert evaluator.evaluate(two, 4.0, ACTIVE)[0].started_at_s == 3.0


def test_count_hysteresis_only_holds_after_firing_and_rearms_on_release() -> None:
    evaluator = ZoneCountEvaluator(config(release_count=1, minimum_duration_s=1), PROFILE)
    two = [detection(1), detection(2)]
    one = [detection(1)]
    assert evaluator.evaluate(two, 0, ACTIVE) == []
    assert evaluator.evaluate(one, 1, ACTIVE) == []  # Pending timer is reset.
    assert evaluator.evaluate(two, 2, ACTIVE) == []
    assert evaluator.evaluate(two, 3, ACTIVE)[0].started_at_s == 2
    assert evaluator.evaluate(one, 4, ACTIVE) == []
    assert evaluator.evaluate(two, 5, ACTIVE) == []  # Still the same occurrence.
    assert evaluator.evaluate([], 6, ACTIVE) == []
    assert evaluator.evaluate(two, 7, ACTIVE) == []
    assert evaluator.evaluate(two, 8, ACTIVE)[0].started_at_s == 7


def test_hysteresis_resets_when_schedule_inactive_or_observation_gap_exceeded() -> None:
    evaluator = ZoneCountEvaluator(config(release_count=1, minimum_duration_s=0), PROFILE)
    two, one = [detection(1), detection(2)], [detection(1)]
    assert len(evaluator.evaluate(two, 0, ACTIVE)) == 1
    assert evaluator.evaluate(one, 1, INACTIVE) == []
    assert len(evaluator.evaluate(two, 2, ACTIVE)) == 1
    assert evaluator.evaluate(one, 4, ACTIVE) == []
    assert len(evaluator.evaluate(two, 5, ACTIVE)) == 1


def test_legacy_count_configuration_retains_original_content_hash() -> None:
    old_snapshot = {
        "rule_id": "occupancy", "version": 1, "category": "person", "zone_id": "aisle_1",
        "schedule_id": "forklift_hours", "minimum_count": 2,
        "minimum_duration_s": 2.0, "max_observation_gap_s": 1.0,
    }
    restored = ZoneCountConfig.model_validate(old_snapshot)
    assert restored.model_dump(mode="json") == old_snapshot
    assert ZoneCountConfig.model_validate_json(restored.model_dump_json()).content_hash == restored.content_hash
    assert config().content_hash == "647f2fed3c78a7b9415a0eb15c8f95d914596c8c3d28b97b15f9868ddadd030f"
    assert config(release_count=1).content_hash != config().content_hash
    assert config(release_count=1).model_dump(mode="json")["release_count"] == 1


def test_count_tracks_occupancy_not_same_individuals() -> None:
    evaluator = ZoneCountEvaluator(config(minimum_duration_s=1.0), PROFILE)
    evaluator.evaluate([detection(1), detection(2)], 0.0, ACTIVE)
    event = evaluator.evaluate([detection(3), detection(4)], 1.0, ACTIVE)[0]
    assert event.track_ids == (3, 4)
    assert event.started_at_s == 0.0


def test_observation_gap_or_inactive_schedule_resets_occurrence() -> None:
    evaluator = ZoneCountEvaluator(config(minimum_duration_s=1.0), PROFILE)
    two = [detection(1), detection(2)]
    evaluator.evaluate(two, 0.0, ACTIVE)
    assert evaluator.evaluate(two, 2.0, ACTIVE) == []
    assert evaluator.evaluate(two, 3.0, INACTIVE) == []
    assert evaluator.evaluate(two, 4.0, ACTIVE) == []
    assert evaluator.evaluate(two, 5.0, ACTIVE)[0].started_at_s == 4.0


def test_zero_duration_and_reset_for_new_stream() -> None:
    evaluator = ZoneCountEvaluator(config(minimum_duration_s=0), PROFILE)
    two = [detection(1), detection(2)]
    assert len(evaluator.evaluate(two, 10.0, ACTIVE)) == 1
    evaluator.reset()
    assert len(evaluator.evaluate(two, 0.0, ACTIVE)) == 1


@pytest.mark.parametrize("timestamp", [-1.0, float("nan"), float("inf")])
def test_rejects_invalid_timestamps(timestamp: float) -> None:
    with pytest.raises(ValueError, match="timestamp"):
        ZoneCountEvaluator(config(), PROFILE).evaluate([], timestamp, ACTIVE)


def test_rejects_backwards_timestamp_without_advancing_state() -> None:
    evaluator = ZoneCountEvaluator(config(minimum_duration_s=1.0), PROFILE)
    two = [detection(1), detection(2)]
    evaluator.evaluate(two, 1.0, ACTIVE)
    with pytest.raises(ValueError, match="backwards"):
        evaluator.evaluate(two, 0.0, ACTIVE)
    assert evaluator.evaluate(two, 2.0, ACTIVE)[0].started_at_s == 1.0


@pytest.mark.parametrize("updates", [
    {"minimum_count": 0}, {"minimum_count": True},
    {"minimum_duration_s": -1}, {"max_observation_gap_s": 0},
    {"minimum_duration_s": float("inf")}, {"rule_id": " "},
    {"release_count": 0}, {"release_count": True}, {"release_count": 2},
])
def test_config_rejects_invalid_values(updates: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        config(**updates)


def test_rejects_unknown_profile_references_and_unavailable_label() -> None:
    with pytest.raises(ValueError, match="zone"):
        ZoneCountEvaluator(config(zone_id="missing"), PROFILE)
    with pytest.raises(ValueError, match="schedule"):
        ZoneCountEvaluator(config(schedule_id="missing"), PROFILE)
    with pytest.raises(ValueError, match="enabled label"):
        ZoneCountEvaluator(config(), PROFILE, enabled_labels=["forklift"])
