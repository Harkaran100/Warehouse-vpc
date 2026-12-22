"""Development primitives for ground-plane distance and motion-aware zones.

Coordinates are metres on a calibrated, flat ground plane. These estimates
depend on accurate calibration and visible ground contact; they are not a
substitute for certified safety equipment.
"""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field

import cv2
import numpy as np
from shapely.geometry import Point, Polygon

from warehouse_vpc.common.types import BoundingBox

Point2D = tuple[float, float]


def _finite_point(point: Point2D) -> bool:
    return len(point) == 2 and all(math.isfinite(value) for value in point)


@dataclass(frozen=True)
class GroundPlaneCalibration:
    """Map image pixels to metres within a measured quadrilateral.

    Corresponding corners must describe the same four ground points, in
    perimeter order. Calibration is valid only for the camera pose and image
    dimensions for which those points were measured.
    """

    image_points: tuple[Point2D, Point2D, Point2D, Point2D]
    world_points_m: tuple[Point2D, Point2D, Point2D, Point2D]
    _matrix: np.ndarray = field(init=False, repr=False, compare=False)
    _region: Polygon = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        for points in (self.image_points, self.world_points_m):
            if len(points) != 4 or not all(_finite_point(point) for point in points):
                raise ValueError("calibration requires four finite points per plane")
            polygon = Polygon(points)
            if not polygon.is_valid or polygon.area <= 1e-9:
                raise ValueError("calibration points must form a valid quadrilateral")
            # Concavity can make the projective mapping fold inside the region.
            if not polygon.equals(polygon.convex_hull):
                raise ValueError("calibration quadrilaterals must be convex")
        matrix = cv2.getPerspectiveTransform(
            np.asarray(self.image_points, dtype=np.float32),
            np.asarray(self.world_points_m, dtype=np.float32),
        ).astype(float)
        if not np.isfinite(matrix).all() or abs(float(np.linalg.det(matrix))) < 1e-12:
            raise ValueError("calibration homography is singular")
        object.__setattr__(self, "_matrix", matrix)
        object.__setattr__(self, "_region", Polygon(self.image_points))

    def project(self, image_point: Point2D) -> Point2D | None:
        """Return world coordinates, or None outside the calibrated region."""
        if not _finite_point(image_point):
            raise ValueError("image point must be finite")
        if not self._region.covers(Point(image_point)):
            return None
        projected = self._matrix @ np.array((*image_point, 1.0))
        if abs(float(projected[2])) < 1e-12:
            return None
        point = (float(projected[0] / projected[2]), float(projected[1] / projected[2]))
        return point if _finite_point(point) else None

    def project_box(self, box: BoundingBox) -> Point2D | None:
        """Project the box's bottom centre, an approximate ground contact."""
        if not all(math.isfinite(v) for v in (box.x1, box.y1, box.x2, box.y2)):
            raise ValueError("box coordinates must be finite")
        if box.x2 < box.x1 or box.y2 < box.y1:
            raise ValueError("box coordinates are inverted")
        return self.project(((box.x1 + box.x2) / 2, box.y2))


def ground_distance_m(first: Point2D, second: Point2D) -> float:
    """Euclidean ground-plane distance between two projected points."""
    if not _finite_point(first) or not _finite_point(second):
        raise ValueError("ground points must be finite")
    return math.dist(first, second)


@dataclass(frozen=True)
class MotionEstimate:
    position_m: Point2D
    velocity_m_s: Point2D

    @property
    def speed_m_s(self) -> float:
        return math.hypot(*self.velocity_m_s)

    @property
    def direction(self) -> Point2D | None:
        speed = self.speed_m_s
        if speed < 1e-9:
            return None
        return (self.velocity_m_s[0] / speed, self.velocity_m_s[1] / speed)


class TrackMotionEstimator:
    """Estimate velocity from recent world positions belonging to one tracker.

    Create a separate estimator per camera/tracker session; call reset on a
    tracker restart. Large gaps discard history to avoid joining trajectories.
    """

    def __init__(self, *, window_s: float = 1.0, max_gap_s: float = 0.5) -> None:
        if not all(math.isfinite(x) and x > 0 for x in (window_s, max_gap_s)):
            raise ValueError("window and maximum gap must be positive finite values")
        self.window_s = window_s
        self.max_gap_s = max_gap_s
        self._tracks: dict[int, deque[tuple[float, Point2D]]] = {}

    def reset(self) -> None:
        self._tracks.clear()

    def forget(self, track_id: int) -> None:
        """Discard one track when its identity or position is unreliable."""
        self._tracks.pop(track_id, None)

    def forget_stale(self, timestamp_s: float) -> None:
        if not math.isfinite(timestamp_s):
            raise ValueError("timestamp must be finite")
        for track_id in list(self._tracks):
            gap = timestamp_s - self._tracks[track_id][-1][0]
            if gap > self.max_gap_s and not math.isclose(
                gap, self.max_gap_s, rel_tol=0, abs_tol=1e-9
            ):
                del self._tracks[track_id]

    def update(self, track_id: int, timestamp_s: float, position_m: Point2D) -> MotionEstimate | None:
        if track_id < 0:
            raise ValueError("track ID must be non-negative")
        if not math.isfinite(timestamp_s) or not _finite_point(position_m):
            raise ValueError("timestamp and position must be finite")
        history = self._tracks.setdefault(track_id, deque())
        if history:
            gap = timestamp_s - history[-1][0]
            if gap <= 0:
                raise ValueError("timestamps must increase for each track")
            if gap > self.max_gap_s and not math.isclose(
                gap, self.max_gap_s, rel_tol=0, abs_tol=1e-9
            ):
                history.clear()
        history.append((timestamp_s, position_m))
        while len(history) > 1 and timestamp_s - history[0][0] > self.window_s:
            history.popleft()
        if len(history) < 2:
            return None
        # Least-squares slope smooths noisy per-frame position measurements.
        times = np.asarray([sample[0] - timestamp_s for sample in history])
        positions = np.asarray([sample[1] for sample in history])
        centered = times - times.mean()
        denominator = float(centered @ centered)
        velocity = centered @ (positions - positions.mean(axis=0)) / denominator
        return MotionEstimate(position_m, (float(velocity[0]), float(velocity[1])))


@dataclass(frozen=True)
class DynamicSafetyZone:
    """An ellipse extended forward by speed times a configurable horizon."""

    center_m: Point2D
    forward: Point2D
    forward_radius_m: float
    lateral_radius_m: float

    def contains(self, point_m: Point2D) -> bool:
        if not _finite_point(point_m):
            raise ValueError("point must be finite")
        dx, dy = point_m[0] - self.center_m[0], point_m[1] - self.center_m[1]
        along = dx * self.forward[0] + dy * self.forward[1]
        across = -dx * self.forward[1] + dy * self.forward[0]
        return (along / self.forward_radius_m) ** 2 + (across / self.lateral_radius_m) ** 2 <= 1


def dynamic_safety_zone(
    motion: MotionEstimate, *, base_radius_m: float, lookahead_s: float,
    max_extension_m: float, min_speed_m_s: float = 0.05,
) -> DynamicSafetyZone:
    """Create a speed-aware ellipse, anchored at the same rear boundary.

    This heuristic is configurable and does not claim to model braking or
    guarantee safe separation. A stationary object receives a circular zone.
    """
    values = (base_radius_m, lookahead_s, max_extension_m, min_speed_m_s)
    if not all(math.isfinite(value) for value in values):
        raise ValueError("zone parameters must be finite")
    if base_radius_m <= 0 or min(lookahead_s, max_extension_m, min_speed_m_s) < 0:
        raise ValueError("base radius must be positive; other parameters must be non-negative")
    if not _finite_point(motion.position_m) or not _finite_point(motion.velocity_m_s):
        raise ValueError("motion values must be finite")
    direction = motion.direction if motion.speed_m_s >= min_speed_m_s else None
    forward = direction or (1.0, 0.0)
    extension = min(motion.speed_m_s * lookahead_s, max_extension_m) if direction else 0.0
    half_extension = extension / 2
    center = (motion.position_m[0] + forward[0] * half_extension,
              motion.position_m[1] + forward[1] * half_extension)
    return DynamicSafetyZone(center, forward, base_radius_m + half_extension, base_radius_m)
