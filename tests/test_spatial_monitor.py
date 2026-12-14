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
