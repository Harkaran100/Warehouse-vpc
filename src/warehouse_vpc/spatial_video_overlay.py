"""Offline development visualization for calibrated spatial observations."""
from __future__ import annotations

import math
from pathlib import Path

import cv2
import numpy as np

from warehouse_vpc.common.types import Frame, TrackedDetection
from warehouse_vpc.proximity_events import DevelopmentProximityEvent
from warehouse_vpc.spatial import GroundPlaneCalibration, MotionEstimate, dynamic_safety_zone
from warehouse_vpc.spatial_monitor import ProximityObservation, SpatialMonitor


def zone_outline(
    monitor: SpatialMonitor, vehicle: TrackedDetection, observation: ProximityObservation,
) -> np.ndarray | None:
    """Project a complete zone outline; omit it if it leaves calibrated ground."""
    position = monitor.calibration.project_box(vehicle.box)
    if position is None or observation.vehicle_speed_m_s is None:
        return None
    direction = observation.vehicle_direction or (0.0, 0.0)
    velocity = (direction[0] * observation.vehicle_speed_m_s,
                direction[1] * observation.vehicle_speed_m_s)
    zone = dynamic_safety_zone(
        MotionEstimate(position, velocity), base_radius_m=monitor.base_radius_m,
        lookahead_s=monitor.lookahead_s, max_extension_m=monitor.max_extension_m,
    )
    inverse = GroundPlaneCalibration(
        monitor.calibration.world_points_m, monitor.calibration.image_points,
    )
    coordinates = []
    for index in range(64):
        angle = 2 * math.pi * index / 64
        along = zone.forward_radius_m * math.cos(angle)
        across = zone.lateral_radius_m * math.sin(angle)
        point = (
            zone.center_m[0] + along * zone.forward[0] - across * zone.forward[1],
            zone.center_m[1] + along * zone.forward[1] + across * zone.forward[0],
        )
        image_point = inverse.project(point)
        if image_point is None:
            return None
        coordinates.append((round(image_point[0]), round(image_point[1])))
    return np.asarray(coordinates, dtype=np.int32).reshape((-1, 1, 2))


def annotate_frame(
    frame: Frame, detections: list[TrackedDetection], observations: list[ProximityObservation],
    events: list[DevelopmentProximityEvent], monitor: SpatialMonitor,
) -> np.ndarray:
    """Draw boxes and only observed estimates without mutating the input frame."""
    image = frame.image.copy()
    font = cv2.FONT_HERSHEY_SIMPLEX
    cv2.putText(image, "DEVELOPMENT ONLY - NOT A SAFETY ALERT", (8, 18), font, 0.45,
                (0, 255, 255), 1, cv2.LINE_AA)
    tracked = {det.track_id: det for det in detections if det.track_id >= 0}
    outlined: set[int] = set()
    for observation in observations:
        vehicle = tracked.get(observation.vehicle_track_id)
        if vehicle is not None and vehicle.track_id not in outlined:
            outline = zone_outline(monitor, vehicle, observation)
            if outline is not None:
                cv2.polylines(image, [outline], True, (255, 190, 0), 2)
            outlined.add(vehicle.track_id)
    for det in detections:
        x1, y1, x2, y2 = (round(v) for v in (det.box.x1, det.box.y1, det.box.x2, det.box.y2))
        cv2.rectangle(image, (x1, y1), (x2, y2), (0, 220, 0), 1)
        cv2.putText(image, f"{det.label} #{det.track_id}", (x1, max(12, y1 - 3)),
                    font, 0.4, (0, 220, 0), 1, cv2.LINE_AA)
    # Pair information is rendered only when the monitor actually returned an
    # observation; an empty result must never imply safe or known separation.
    y = 36
    for observation in observations:
        zone_text = ("ZONE UNKNOWN" if observation.inside_dynamic_zone is None else
                     "IN ZONE" if observation.inside_dynamic_zone else "OUTSIDE ZONE")
        speed_text = ("speed unknown" if observation.vehicle_speed_m_s is None else
                      f"{observation.vehicle_speed_m_s:.2f}m/s")
        text = (f"worker #{observation.worker_track_id} vehicle #{observation.vehicle_track_id}: "
                f"{observation.distance_m:.2f}m, {speed_text}, {zone_text}")
        cv2.putText(image, text, (8, y), font, 0.4, (0, 200, 255), 1, cv2.LINE_AA)
        y += 16
    for event in events:
        text = f"CANDIDATE {event.trigger}: W{event.worker_track_id} V{event.vehicle_track_id}"
        cv2.putText(image, text, (8, y), font, 0.4, (0, 0, 255), 1, cv2.LINE_AA)
        y += 16
    return image


class AnnotatedVideoWriter:
    """Create a new MP4 without overwriting an existing path."""

    def __init__(self, path: Path, *, width: int, height: int, fps: float) -> None:
        if path.suffix.lower() != ".mp4":
            raise ValueError("annotated video output must have an .mp4 extension")
        if not math.isfinite(fps) or fps <= 0 or width <= 0 or height <= 0:
            raise ValueError("video dimensions and frame rate must be positive")
        # Reserve the path exclusively before OpenCV opens the file. A failed
        # encoder may leave an empty/partial file, which is never auto-deleted.
        with path.open("xb"):
            pass
        self._writer = cv2.VideoWriter(
            str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (width, height),
        )
        if not self._writer.isOpened():
            self._writer.release()
            raise RuntimeError(f"cannot open annotated video encoder: {path}")

    def write(self, image: np.ndarray) -> None:
        self._writer.write(image)

    def close(self) -> None:
        self._writer.release()
