"""Development-only worker/vehicle proximity from tracked, calibrated frames.

Results are observations for offline inspection, not operational alerts.
Create one monitor per continuous camera session and reset it after a gap.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from warehouse_vpc.common.types import TrackedDetection
from warehouse_vpc.spatial import (
    GroundPlaneCalibration,
    MotionEstimate,
    TrackMotionEstimator,
    dynamic_safety_zone,
    ground_distance_m,
)


@dataclass(frozen=True)
class ProximityObservation:
    worker_track_id: int
    vehicle_track_id: int
    timestamp_s: float
    distance_m: float
    vehicle_speed_m_s: float | None
    vehicle_direction: tuple[float, float] | None
    inside_dynamic_zone: bool | None


class SpatialMonitor:
    """Estimate separation and a speed-dependent zone for tracked vehicles.

    Tracker IDs must identify one object within a session. Same-class ID reuse
    within the allowed gap cannot be detected from detections alone.
    """

    def __init__(
        self,
        calibration: GroundPlaneCalibration,
        *,
        worker_label: str = "person",
        vehicle_label: str = "forklift",
        base_radius_m: float = 1.0,
        lookahead_s: float = 1.0,
        max_extension_m: float = 3.0,
        max_gap_s: float = 0.5,
    ) -> None:
        if not worker_label or not vehicle_label or worker_label == vehicle_label:
            raise ValueError("worker and vehicle labels must be distinct and non-empty")
        dynamic_safety_zone(
            MotionEstimate((0, 0), (0, 0)), base_radius_m=base_radius_m,
            lookahead_s=lookahead_s, max_extension_m=max_extension_m,
        )
        self.calibration = calibration
        self.worker_label = worker_label
        self.vehicle_label = vehicle_label
        self.base_radius_m = base_radius_m
        self.lookahead_s = lookahead_s
        self.max_extension_m = max_extension_m
        self._motion = TrackMotionEstimator(max_gap_s=max_gap_s)
        self._last_timestamp: float | None = None

    def reset(self) -> None:
        self._motion.reset()
        self._last_timestamp = None

    def observe(
        self, detections: list[TrackedDetection], timestamp_s: float
    ) -> list[ProximityObservation]:
        """Process a single frame; omit untracked or uncalibrated objects."""
        if not math.isfinite(timestamp_s) or (
            self._last_timestamp is not None and timestamp_s <= self._last_timestamp
        ):
            raise ValueError("frame timestamps must be finite and strictly increasing")
        if any(det.timestamp_s != timestamp_s for det in detections):
            raise ValueError("detection timestamps must match the frame timestamp")
        if len({det.frame_index for det in detections}) > 1:
            raise ValueError("detections must belong to the same frame")
        relevant = [
            det for det in detections
            if det.track_id >= 0 and det.label in (self.worker_label, self.vehicle_label)
        ]
        ids = [det.track_id for det in detections if det.track_id >= 0]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate track ID in one frame")
        # Validate all boxes before changing motion state: callers can correct
        # and retry a rejected frame without inheriting a partial update.
        projected = [(det, self.calibration.project_box(det.box)) for det in relevant]
        self._motion.forget_stale(timestamp_s)
        # A previously tracked vehicle ID that is now another class must not
        # inherit its prior velocity if the ID is subsequently reused.
        for det in detections:
            if det.track_id >= 0 and det.label != self.vehicle_label:
                self._motion.forget(det.track_id)
        workers: list[tuple[int, tuple[float, float]]] = []
        vehicles = []
        for det, point in projected:
            if point is None:
                # Do not interpolate across an uncalibrated portion of a track.
                self._motion.forget(det.track_id)
                continue
            if det.label == self.worker_label:
                workers.append((det.track_id, point))
            else:
                estimate = self._motion.update(det.track_id, timestamp_s, point)
                vehicles.append((det.track_id, point, estimate))
        self._last_timestamp = timestamp_s
        observations = []
        for vehicle_id, position, estimate in vehicles:
            zone = dynamic_safety_zone(
                estimate, base_radius_m=self.base_radius_m,
                lookahead_s=self.lookahead_s, max_extension_m=self.max_extension_m,
            ) if estimate is not None else None
            for worker_id, point in workers:
                observations.append(ProximityObservation(
                    worker_track_id=worker_id, vehicle_track_id=vehicle_id,
                    timestamp_s=timestamp_s, distance_m=ground_distance_m(position, point),
                    vehicle_speed_m_s=estimate.speed_m_s if estimate is not None else None,
                    vehicle_direction=estimate.direction if estimate is not None else None,
                    inside_dynamic_zone=zone.contains(point) if zone is not None else None,
                ))
        return observations
