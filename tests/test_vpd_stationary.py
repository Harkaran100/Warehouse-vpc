"""Synthetic development tests for calibrated stationary-duration estimates."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from warehouse_vpc.common.types import BoundingBox
from warehouse_vpc.spatial import GroundPlaneCalibration
from warehouse_vpc.vpd.stationary import StationaryConfig, StationaryEvaluator


def evaluator(**overrides: float) -> StationaryEvaluator:
    settings = {"max_displacement_m": 0.3, "minimum_duration_s": 2, "max_gap_s": 1}
    settings.update(overrides)
    return StationaryEvaluator(StationaryConfig(**settings))


def test_calibrated_positions_fire_once_and_track_independently() -> None:
    calibration = GroundPlaneCalibration(
        image_points=((0, 0), (100, 0), (100, 100), (0, 100)),
        world_points_m=((0, 0), (10, 0), (10, 10), (0, 10)),
    )
    box = BoundingBox(15, 10, 25, 30)
    position = calibration.project_box(box)
    assert position == pytest.approx((2, 3))
    rule = evaluator()
    assert rule.evaluate({1: position, 2: (4, 3)}, 0) == []
    assert rule.evaluate({1: position, 2: (5, 3)}, 1) == []
    event = rule.evaluate({1: position, 2: (6, 3)}, 2)[0]
    assert event.track_id == 1
    assert event.anchor_m == pytest.approx((2, 3))
    assert (event.started_at_s, event.triggered_at_s) == (0, 2)
    assert rule.evaluate({1: position, 2: (7, 3)}, 3) == []


def test_displacement_exceeding_anchor_resets_even_with_slow_drift() -> None:
    rule = evaluator(max_displacement_m=1, minimum_duration_s=2)
    assert rule.evaluate({1: (0, 0)}, 0) == []
    assert rule.evaluate({1: (0.6, 0)}, 1) == []
    assert rule.evaluate({1: (1.2, 0)}, 2) == []
    assert rule.evaluate({1: (1.3, 0)}, 3) == []
    event = rule.evaluate({1: (1.4, 0)}, 4)[0]
    assert event.started_at_s == 2
    assert event.anchor_m == (1.2, 0)


def test_brief_gap_bridges_but_long_gap_and_unobservable_projection_reset() -> None:
    rule = evaluator(minimum_duration_s=1.5, max_gap_s=1)
    rule.evaluate({1: (0, 0)}, 0)
    rule.evaluate({}, 0.5)
    rule.evaluate({1: (0, 0)}, 1)
    assert rule.evaluate({1: (0, 0)}, 1.5)[0].started_at_s == 0
    assert rule.evaluate({1: None}, 2) == []
    assert rule.evaluate({1: (0, 0)}, 2.5) == []
    assert rule.evaluate({1: (0, 0)}, 4) == []
    assert rule.evaluate({1: (0, 0)}, 5) == []
    assert rule.evaluate({1: (0, 0)}, 5.5)[0].started_at_s == 4


def test_explicit_reset_discards_history_and_allows_new_timeline() -> None:
    rule = evaluator(minimum_duration_s=0)
    assert len(rule.evaluate({3: (0, 0)}, 10)) == 1
    rule.reset()
    assert len(rule.evaluate({3: (0, 0)}, 0)) == 1


def test_invalid_frame_does_not_change_other_tracks() -> None:
    rule = evaluator(minimum_duration_s=1)
    rule.evaluate({1: (0, 0)}, 0)
    with pytest.raises(ValueError, match="finite"):
        rule.evaluate({1: (0, 0), 2: (float("nan"), 0)}, 0.5)
    with pytest.raises(ValueError, match="IDs"):
        rule.evaluate({-1: (0, 0)}, 0.5)
    with pytest.raises(ValueError, match="increase"):
        rule.evaluate({1: (0, 0)}, 0)
    assert rule.evaluate({1: (0, 0)}, 1)[0].started_at_s == 0


@pytest.mark.parametrize("overrides", [
    {"max_displacement_m": -1}, {"minimum_duration_s": -1},
    {"max_gap_s": 0}, {"max_gap_s": float("inf")},
])
def test_config_rejects_invalid_thresholds(overrides: dict[str, float]) -> None:
    with pytest.raises(ValidationError):
        evaluator(**overrides)
