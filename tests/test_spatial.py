"""Tests of metric projection and development motion-zone primitives."""
import math

import pytest

from warehouse_vpc.common.types import BoundingBox
from warehouse_vpc.spatial import (
    GroundPlaneCalibration,
    MotionEstimate,
    TrackMotionEstimator,
    dynamic_safety_zone,
    ground_distance_m,
)


@pytest.fixture
def calibration() -> GroundPlaneCalibration:
    return GroundPlaneCalibration(
        image_points=((0, 0), (100, 0), (100, 100), (0, 100)),
        world_points_m=((0, 0), (10, 0), (10, 10), (0, 10)),
    )


def test_ground_projection_contact_point_distance_and_region(calibration: GroundPlaneCalibration) -> None:
    worker = calibration.project_box(BoundingBox(15, 10, 25, 30))
    vehicle = calibration.project_box(BoundingBox(40, 20, 60, 70))
    assert worker == pytest.approx((2, 3))
    assert vehicle == pytest.approx((5, 7))
    assert worker is not None and vehicle is not None
    assert ground_distance_m(worker, vehicle) == pytest.approx(5)
    assert calibration.project((101, 50)) is None
    assert calibration.project((100, 50)) == pytest.approx((10, 5))


def test_reject_invalid_calibration_and_box(calibration: GroundPlaneCalibration) -> None:
    with pytest.raises(ValueError):
        GroundPlaneCalibration(
            image_points=((0, 0), (1, 1), (2, 2), (3, 3)),
            world_points_m=((0, 0), (1, 0), (1, 1), (0, 1)),
        )
    with pytest.raises(ValueError):
        calibration.project_box(BoundingBox(5, 0, 1, 2))


def test_motion_estimation_and_gap_reset() -> None:
    tracker = TrackMotionEstimator(window_s=2, max_gap_s=1)
    assert tracker.update(3, 0, (0, 0)) is None
    assert tracker.update(4, 0, (20, 20)) is None
    estimate = tracker.update(3, 0.5, (1, 0))
    assert estimate is not None
    assert estimate.velocity_m_s == pytest.approx((2, 0))
    assert estimate.speed_m_s == pytest.approx(2)
    assert estimate.direction == pytest.approx((1, 0))
    assert tracker.update(3, 2, (100, 0)) is None
    with pytest.raises(ValueError):
        tracker.update(3, 2, (100, 0))
    tracker.forget_stale(4)
    assert tracker.update(3, 4, (101, 0)) is None
    tracker.reset()
    assert tracker.update(3, 0, (0, 0)) is None


def test_gap_at_float_boundary_preserves_motion_history() -> None:
    tracker = TrackMotionEstimator(max_gap_s=0.5)
    tracker.update(1, 0.6, (0, 0))
    # Binary floating point makes 1.1 - 0.6 slightly greater than 0.5.
    tracker.forget_stale(1.1)
    estimate = tracker.update(1, 1.1, (1, 0))
    assert estimate is not None
    assert estimate.velocity_m_s == pytest.approx((2, 0))
    assert tracker.update(1, 1.60001, (2, 0)) is None


def test_dynamic_zone_expands_forward_and_rotates() -> None:
    zone = dynamic_safety_zone(
        MotionEstimate((0, 0), (0, 2)), base_radius_m=1,
        lookahead_s=2, max_extension_m=3,
    )
    assert zone.contains((0, 4))
    assert not zone.contains((0, 4.01))
    assert zone.contains((0, -1))
    assert not zone.contains((0, -1.01))
    assert not zone.contains((1.01, 1.5))
    stationary = dynamic_safety_zone(
        MotionEstimate((0, 0), (0, 0)), base_radius_m=1,
        lookahead_s=2, max_extension_m=3,
    )
    assert stationary.contains((0, 1))
    assert not stationary.contains((0, 1.01))


def test_reject_non_finite_values() -> None:
    tracker = TrackMotionEstimator()
    with pytest.raises(ValueError):
        tracker.update(1, 0, (math.nan, 0))
    with pytest.raises(ValueError):
        dynamic_safety_zone(
            MotionEstimate((0, 0), (1, 0)), base_radius_m=0,
            lookahead_s=1, max_extension_m=1,
        )
