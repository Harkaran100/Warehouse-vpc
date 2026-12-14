from dataclasses import replace

import pytest

from warehouse_vpc.common.types import BoundingBox, TrackedDetection
from warehouse_vpc.spatial import GroundPlaneCalibration
from warehouse_vpc.spatial_monitor import SpatialMonitor


def detection(label: str, track_id: int, x: float, timestamp: float) -> TrackedDetection:
    return TrackedDetection(label, 0.9, BoundingBox(x - 1, 0, x + 1, 50), 0, timestamp, track_id)


def test_tracked_vehicle_produces_proximity_and_dynamic_zone() -> None:
    calibration = GroundPlaneCalibration(
        ((0, 0), (100, 0), (100, 100), (0, 100)),
        ((0, 0), (10, 0), (10, 10), (0, 10)),
    )
    monitor = SpatialMonitor(calibration, base_radius_m=1, lookahead_s=1, max_gap_s=1)
    assert monitor.observe([detection("forklift", 1, 20, 0)], 0) == []
    observations = monitor.observe(
        [detection("forklift", 1, 30, 0.5), detection("person", 2, 55, 0.5)], 0.5
    )
    assert len(observations) == 1
    assert observations[0].distance_m == pytest.approx(2.5)
    assert observations[0].vehicle_speed_m_s == pytest.approx(2)
    assert observations[0].inside_dynamic_zone
    monitor.reset()
    assert monitor.observe([detection("forklift", 1, 30, 0)], 0) == []


@pytest.fixture
def monitor() -> SpatialMonitor:
    return SpatialMonitor(GroundPlaneCalibration(
        ((0, 0), (100, 0), (100, 100), (0, 100)),
        ((0, 0), (10, 0), (10, 10), (0, 10)),
    ), max_gap_s=0.5)


def test_rejected_frame_preserves_state_for_retry(monitor: SpatialMonitor) -> None:
    assert monitor.observe([detection("forklift", 1, 20, 0)], 0) == []
    vehicle = detection("forklift", 1, 25, 0.1)
    invalid = replace(detection("person", 2, 40, 0.1), box=BoundingBox(9, 0, 1, 50))
    with pytest.raises(ValueError, match="inverted"):
        monitor.observe([vehicle, invalid], 0.1)
    observations = monitor.observe([vehicle, detection("person", 2, 40, 0.1)], 0.1)
    assert observations[0].vehicle_speed_m_s == pytest.approx(5)


def test_reject_mismatched_timestamps_duplicate_ids_and_mixed_frames(monitor: SpatialMonitor) -> None:
    vehicle = detection("forklift", 1, 20, 0)
    worker = detection("person", 2, 40, 0)
    with pytest.raises(ValueError, match="timestamps must match"):
        monitor.observe([vehicle, replace(worker, timestamp_s=0.1)], 0)
    with pytest.raises(ValueError, match="duplicate"):
        monitor.observe([vehicle, replace(worker, track_id=1)], 0)
    with pytest.raises(ValueError, match="same frame"):
        monitor.observe([vehicle, replace(worker, frame_index=1)], 0)
    assert monitor.observe([vehicle], 0) == []
    with pytest.raises(ValueError, match="strictly increasing"):
        monitor.observe([], 0)
    with pytest.raises(ValueError, match="strictly increasing"):
        monitor.observe([], float("nan"))


def test_gap_and_out_of_region_break_velocity_history(monitor: SpatialMonitor) -> None:
    worker = lambda t: detection("person", 2, 40, t)
    monitor.observe([detection("forklift", 1, 20, 0)], 0)
    assert monitor.observe([detection("forklift", 1, 21, 0.1), worker(0.1)], 0.1)
    # Outside the measured region means the next valid sample starts a new track history.
    assert monitor.observe([detection("forklift", 1, 110, 0.2), worker(0.2)], 0.2) == []
    resumed = monitor.observe([detection("forklift", 1, 80, 0.3), worker(0.3)], 0.3)
    assert resumed[0].distance_m == pytest.approx(4)
    assert resumed[0].vehicle_speed_m_s is None and resumed[0].inside_dynamic_zone is None
    assert monitor.observe([detection("forklift", 1, 81, 0.4), worker(0.4)], 0.4)
    assert monitor.observe([detection("forklift", 1, 30, 1), worker(1)], 1)[0].vehicle_speed_m_s is None


def test_reclassified_track_id_does_not_inherit_vehicle_history(monitor: SpatialMonitor) -> None:
    monitor.observe([detection("forklift", 1, 20, 0)], 0)
    monitor.observe([detection("person", 1, 21, 0.1)], 0.1)
    assert monitor.observe([
        detection("forklift", 1, 80, 0.2), detection("person", 2, 40, 0.2)
    ], 0.2)[0].vehicle_speed_m_s is None


def test_distance_is_available_before_motion(monitor: SpatialMonitor) -> None:
    result = monitor.observe([detection("forklift", 1, 20, 0), detection("person", 2, 40, 0)], 0)
    assert result[0].distance_m == pytest.approx(2)
    assert result[0].vehicle_speed_m_s is None
    assert result[0].vehicle_direction is None
    assert result[0].inside_dynamic_zone is None


def test_zone_follows_vehicle_heading_for_approaching_and_departing() -> None:
    calibration = GroundPlaneCalibration(
        ((0, 0), (100, 0), (100, 100), (0, 100)),
        ((0, 0), (10, 0), (10, 10), (0, 10)),
    )
    for start_x, end_x, expected_direction, expected_inside in [
        (20, 30, (1, 0), True),   # worker is ahead, 2 m away
        (40, 30, (-1, 0), False),  # same positions, worker is behind
    ]:
        monitor = SpatialMonitor(calibration, base_radius_m=1, lookahead_s=1, max_gap_s=1)
        monitor.observe([detection("forklift", 1, start_x, 0)], 0)
        observation = monitor.observe([
            detection("forklift", 1, end_x, 0.5), detection("person", 2, 50, 0.5)
        ], 0.5)[0]
        assert observation.distance_m == pytest.approx(2)
        assert observation.vehicle_speed_m_s == pytest.approx(2)
        assert observation.vehicle_direction == pytest.approx(expected_direction)
        assert observation.inside_dynamic_zone is expected_inside
