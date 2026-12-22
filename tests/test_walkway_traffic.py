"""Bounded walkway candidates use recent vehicle motion estimates."""

from __future__ import annotations

import datetime

import pytest

from warehouse_vpc.common.types import BoundingBox, TrackedDetection
from warehouse_vpc.spatial import GroundPlaneCalibration
from warehouse_vpc.vpd.walkway_traffic import WalkwayTrafficConfig, WalkwayTrafficEvaluator
from warehouse_vpc.zones.model import LocationProfile, Schedule, ScheduleDay, TimeWindow, Zone

ACTIVE = datetime.datetime(2026, 8, 3, 10, tzinfo=datetime.UTC)
INACTIVE = datetime.datetime(2026, 8, 2, 10, tzinfo=datetime.UTC)


def _zone(zone_id: str, right: int) -> Zone:
    return Zone(zone_id=zone_id, name=zone_id, purpose="aisle",
                polygon=((0, 0), (right, 0), (right, 100), (0, 100)))


def _profile() -> LocationProfile:
    return LocationProfile(
        location_profile_id="profile", camera_id="cam", frame_width=100, frame_height=100,
        zones=(_zone("observed", 100), _zone("walkway", 50), _zone("traffic", 100)),
        schedules=(Schedule(schedule_id="hours", timezone="UTC", days=(ScheduleDay(
            weekdays=(0,), windows=(TimeWindow(start=datetime.time(6), end=datetime.time(22)),),
        ),)),),
    )


def _config(**overrides: object) -> WalkwayTrafficConfig:
    data = {
        "rule_id": "walkway", "person_label": "person", "vehicle_label": "forklift",
        "observation_zone_id": "observed", "walkway_zone_id": "walkway",
        "traffic_zone_id": "traffic", "schedule_id": "hours",
        "minimum_vehicle_speed_m_s": 0.5, "minimum_duration_s": 0.5, "max_gap_s": 1,
    }
    return WalkwayTrafficConfig.model_validate({**data, **overrides})


def _evaluator(config: WalkwayTrafficConfig | None = None) -> WalkwayTrafficEvaluator:
    calibration = GroundPlaneCalibration(
        image_points=((0, 0), (100, 0), (100, 100), (0, 100)),
        world_points_m=((0, 0), (10, 0), (10, 10), (0, 10)),
    )
    return WalkwayTrafficEvaluator(config or _config(), _profile(), calibration)


def _det(track_id: int, label: str, x: float, timestamp: float) -> TrackedDetection:
    return TrackedDetection(label=label, confidence=0.9, box=BoundingBox(x - 2, 10, x + 2, 20),
                            frame_index=int(timestamp * 2), timestamp_s=timestamp, track_id=track_id)


def test_recent_motion_estimate_and_outside_person_trigger() -> None:
    rule = _evaluator()
    assert rule.evaluate([_det(1, "person", 70, 0), _det(2, "forklift", 20, 0)], 0, ACTIVE) == []
    assert rule.evaluate([_det(1, "person", 70, 0.5), _det(2, "forklift", 30, 0.5)], 0.5, ACTIVE) == []
    events = rule.evaluate([_det(1, "person", 70, 1), _det(2, "forklift", 40, 1)], 1, ACTIVE)
    assert len(events) == 1
    assert (events[0].person_track_id, events[0].qualifying_vehicle_track_ids) == (1, (2,))
    assert events[0].motion_estimation_window_s == 2
    assert events[0].started_at_s == 0.5
    assert rule.evaluate([_det(1, "person", 70, 1.5), _det(2, "forklift", 50, 1.5)], 1.5, ACTIVE) == []


def test_recent_speed_can_remain_positive_after_vehicle_stops() -> None:
    rule = _evaluator(_config(minimum_duration_s=0))
    assert rule.evaluate([_det(2, "forklift", 20, 0)], 0, ACTIVE) == []
    assert rule.evaluate([_det(2, "forklift", 30, 0.5)], 0.5, ACTIVE) == []
    # The current and previous vehicle positions are identical, but the
    # regression window still includes earlier movement.
    event = rule.evaluate([_det(1, "person", 70, 1), _det(2, "forklift", 30, 1)], 1, ACTIVE)[0]
    assert event.qualifying_vehicle_track_ids == (2,)
    assert event.vehicle_speed_estimates_m_s[0][1] >= 0.5
    assert event.motion_estimation_window_s == 2


def test_static_vehicle_or_inactive_schedule_never_imply_active_traffic() -> None:
    rule = _evaluator()
    for timestamp in (0.0, 0.5, 1.0, 1.5):
        assert rule.evaluate([_det(1, "person", 70, timestamp),
                              _det(2, "forklift", 20, timestamp)], timestamp, ACTIVE) == []
    rule.reset()
    for timestamp, x in ((0.0, 20), (0.5, 30), (1.0, 40)):
        assert rule.evaluate([_det(1, "person", 70, timestamp),
                              _det(2, "forklift", x, timestamp)], timestamp, INACTIVE) == []


def test_walking_inside_or_missing_traffic_clears_occurrence() -> None:
    rule = _evaluator()
    for timestamp, vehicle_x, person_x in ((0, 20, 70), (0.5, 30, 70), (1, 40, 30)):
        assert rule.evaluate([_det(1, "person", person_x, timestamp),
                              _det(2, "forklift", vehicle_x, timestamp)], timestamp, ACTIVE) == []
    assert rule.evaluate([_det(1, "person", 70, 1.5)], 1.5, ACTIVE) == []
    assert rule.evaluate([_det(1, "person", 70, 2), _det(2, "forklift", 50, 2)], 2, ACTIVE) == []


def test_profile_topology_and_track_identity_are_validated() -> None:
    with pytest.raises(ValueError, match="smaller"):
        _evaluator(_config(walkway_zone_id="observed"))
    with pytest.raises(ValueError, match="distinct"):
        _evaluator(_config(vehicle_label="person"))
    with pytest.raises(ValueError, match="unique"):
        _evaluator().evaluate([_det(1, "person", 70, 0), _det(1, "forklift", 20, 0)], 0, ACTIVE)
