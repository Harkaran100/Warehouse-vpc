"""Run count and calibrated proximity development analysis on one video.

One tracker pass feeds both evaluators. JSONL contains metadata, frame records,
and a completion record; an incomplete file is not a successful run. Results
are development observations, not production evidence or operational alerts.
"""

from __future__ import annotations

import argparse
import datetime
import json
import math
from collections.abc import Iterable
from dataclasses import asdict
from pathlib import Path
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, model_validator

from warehouse_vpc.common.config import load_detector_config
from warehouse_vpc.common.types import Frame, TrackedDetection
from warehouse_vpc.proximity_events import ProximityEventEvaluator
from warehouse_vpc.spatial import GroundPlaneCalibration, Point2D
from warehouse_vpc.spatial_monitor import SpatialMonitor
from warehouse_vpc.vpd.count import ZoneCountConfig, ZoneCountEvaluator
from warehouse_vpc.zones import load_location_profile


class CalibrationConfig(BaseModel):
    """Measured ground-plane points for a specific camera and frame size."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    camera_id: str = Field(min_length=1)
    frame_width: int = Field(gt=0, strict=True)
    frame_height: int = Field(gt=0, strict=True)
    image_points: tuple[Point2D, Point2D, Point2D, Point2D]
    world_points_m: tuple[Point2D, Point2D, Point2D, Point2D]


class SpatialConfig(BaseModel):
    """Development spatial geometry and proximity-event parameters."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    worker_label: str = Field(min_length=1)
    vehicle_label: str = Field(min_length=1)
    base_radius_m: float = Field(gt=0, allow_inf_nan=False)
    lookahead_s: float = Field(ge=0, allow_inf_nan=False)
    max_extension_m: float = Field(ge=0, allow_inf_nan=False)
    motion_max_gap_s: float = Field(gt=0, allow_inf_nan=False)
    trigger: Literal["distance", "dynamic_zone"]
    threshold_m: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    minimum_duration_s: float = Field(ge=0, allow_inf_nan=False)
    event_max_gap_s: float = Field(gt=0, allow_inf_nan=False)

    @model_validator(mode="after")
    def validate_trigger(self) -> SpatialConfig:
        if self.worker_label == self.vehicle_label:
            raise ValueError("worker and vehicle labels must be distinct")
        if (self.trigger == "distance") != (self.threshold_m is not None):
            raise ValueError("threshold_m is required only for distance triggers")
        return self


class Tracker(Protocol):
    def reset(self) -> None: ...
    def detect(self, frame: Frame) -> list[TrackedDetection]: ...


def run_frames(
    frames: Iterable[Frame], tracker: Tracker, count: ZoneCountEvaluator,
    monitor: SpatialMonitor, proximity: ProximityEventEvaluator, *,
    output: Path, width: int, height: int, wall_start: datetime.datetime,
    metadata: dict[str, object],
) -> tuple[int, int, int]:
    """Run one stream, returning frame, count-event and proximity-event totals."""
    if wall_start.tzinfo is None or wall_start.utcoffset() is None:
        raise ValueError("wall start must include a timezone offset")
    if width <= 0 or height <= 0:
        raise ValueError("frame dimensions must be positive")
    tracker.reset()
    count.reset()
    monitor.reset()
    proximity.reset()
    frame_count = count_events = proximity_events = 0
    last_timestamp: float | None = None
    try:
        with output.open("x", encoding="utf-8") as stream:
            def write(record: dict[str, object]) -> None:
                stream.write(json.dumps(record, allow_nan=False, sort_keys=True) + "\n")
                stream.flush()

            write({
                "type": "run_started", **metadata,
                "wall_start": wall_start.isoformat(), "development_only": True,
            })
            for frame in frames:
                if (frame.width, frame.height) != (width, height):
                    raise ValueError("frame dimensions do not match profile and calibration")
                if not math.isfinite(frame.timestamp_s) or frame.timestamp_s < 0 or (
                    last_timestamp is not None and frame.timestamp_s <= last_timestamp
                ):
                    raise ValueError("frame timestamps must be nonnegative and strictly increasing")
                wall_time = wall_start + datetime.timedelta(seconds=frame.timestamp_s)
                detections = tracker.detect(frame)
                if any(det.frame_index != frame.index for det in detections):
                    raise ValueError("detections must belong to the current frame")
                observations = monitor.observe(detections, frame.timestamp_s)
                near_events = proximity.evaluate(observations, frame.timestamp_s)
                zone_events = count.evaluate(detections, frame.timestamp_s, wall_time)
                write({
                    "type": "frame", "frame_index": frame.index,
                    "timestamp_s": frame.timestamp_s, "wall_time": wall_time.isoformat(),
                    "count_candidates": [asdict(event) for event in zone_events],
                    "proximity_observations": [asdict(item) for item in observations],
                    "proximity_candidates": [asdict(event) for event in near_events],
                })
                frame_count += 1
                count_events += len(zone_events)
                proximity_events += len(near_events)
                last_timestamp = frame.timestamp_s
            write({
                "type": "run_completed", "frames": frame_count,
                "count_candidates": count_events, "proximity_candidates": proximity_events,
            })
    finally:
        tracker.reset()
        count.reset()
        monitor.reset()
        proximity.reset()
    return frame_count, count_events, proximity_events


def _wall_start(value: str) -> datetime.datetime:
    try:
        result = datetime.datetime.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("wall start must be ISO-8601") from exc
    if result.tzinfo is None or result.utcoffset() is None:
        raise argparse.ArgumentTypeError("wall start must include a timezone offset")
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--video", required=True, type=Path)
    parser.add_argument("--detector", required=True, type=Path)
    parser.add_argument("--profile", required=True, type=Path)
    parser.add_argument("--count-rule", required=True, type=Path)
    parser.add_argument("--calibration", required=True, type=Path)
    parser.add_argument("--spatial-config", required=True, type=Path)
    parser.add_argument("--wall-start", required=True, type=_wall_start)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--target-fps", type=float)
    args = parser.parse_args(argv)

    profile = load_location_profile(args.profile)
    calibration_config = CalibrationConfig.model_validate_json(args.calibration.read_text())
    if (calibration_config.camera_id != profile.camera_id or
            (calibration_config.frame_width, calibration_config.frame_height) !=
            (profile.frame_width, profile.frame_height)):
        raise ValueError("calibration camera and dimensions must match the location profile")
    calibration = GroundPlaneCalibration(
        calibration_config.image_points, calibration_config.world_points_m,
    )
    spatial = SpatialConfig.model_validate_json(args.spatial_config.read_text())
    count_config = ZoneCountConfig.model_validate_json(args.count_rule.read_text())
    detector = load_detector_config(args.detector)

    from warehouse_vpc.inference import YoloTracker
    from warehouse_vpc.ingestion import FileFrameSource

    tracker = YoloTracker(
        weights_path=detector.weights_path, device=detector.device,
        confidence_floor=detector.confidence_floor, class_filter=detector.class_filter,
    )
    tracker.load()
    labels = tracker.class_names
    required = {spatial.worker_label, spatial.vehicle_label, count_config.category}
    if not required.issubset(labels):
        raise ValueError(f"Tracker does not enable required labels: {sorted(required - set(labels))}")
    count = ZoneCountEvaluator(count_config, profile, enabled_labels=labels)
    monitor = SpatialMonitor(
        calibration, worker_label=spatial.worker_label, vehicle_label=spatial.vehicle_label,
        base_radius_m=spatial.base_radius_m, lookahead_s=spatial.lookahead_s,
        max_extension_m=spatial.max_extension_m, max_gap_s=spatial.motion_max_gap_s,
    )
    proximity = ProximityEventEvaluator(
        min_duration_s=spatial.minimum_duration_s, max_gap_s=spatial.event_max_gap_s,
        threshold_m=spatial.threshold_m, trigger=spatial.trigger,
    )
    metadata: dict[str, object] = {
        "schema_version": 1, "video": str(args.video), "camera_id": profile.camera_id,
        "location_profile_hash": profile.content_hash,
        "count_configuration": count_config.model_dump(mode="json"),
        "count_config_hash": count_config.content_hash,
        "spatial_configuration": spatial.model_dump(mode="json"),
        "calibration": calibration_config.model_dump(mode="json"),
        "detector_configuration": detector.model_dump(mode="json"),
    }
    with FileFrameSource(str(args.video), target_fps=args.target_fps) as source:
        result = run_frames(
            source.frames(), tracker, count, monitor, proximity, output=args.output,
            width=profile.frame_width, height=profile.frame_height,
            wall_start=args.wall_start, metadata=metadata,
        )
    print(f"Processed {result[0]} frames; {result[1]} count and {result[2]} proximity candidates")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
