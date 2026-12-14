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
from contextlib import ExitStack
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, model_validator

from warehouse_vpc.common.config import load_detector_config
from warehouse_vpc.common.types import Frame, TrackedDetection
from warehouse_vpc.evidence.identity import EvidenceIdentityContext
from warehouse_vpc.line_crossing import LineCrossingEvaluator
from warehouse_vpc.ppe_association import PPE_LABELS, associate_ppe
from warehouse_vpc.proximity_events import ProximityEventEvaluator
from warehouse_vpc.spatial import GroundPlaneCalibration, Point2D
from warehouse_vpc.spatial_monitor import SpatialMonitor
from warehouse_vpc.vpd.count import ZoneCountConfig, ZoneCountEvaluator
from warehouse_vpc.vpd.count_evidence import CountCandidateRecord, CountCandidateStore
from warehouse_vpc.vpd.stationary import StationaryConfig, StationaryEvaluator
from warehouse_vpc.zones import load_location_profile
from warehouse_vpc.zones.model import LocationProfile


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


class StationaryRule(StationaryConfig):
    """One category-specific metric stationary-duration development rule."""

    rule_id: str = Field(min_length=1)
    category: str = Field(min_length=1)


class LineCrossingRule(BaseModel):
    """One category-specific directional line in post-ingestion pixels."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    rule_id: str = Field(min_length=1)
    category: str = Field(min_length=1)
    start_px: Point2D
    end_px: Point2D
    dead_band_px: float = Field(ge=0, allow_inf_nan=False)
    max_gap_s: float = Field(gt=0, allow_inf_nan=False)
    direction: Literal["both", "NEGATIVE_TO_POSITIVE", "POSITIVE_TO_NEGATIVE"] = "both"

    def validate_geometry(self, width: int, height: int) -> None:
        for x, y in (self.start_px, self.end_px):
            if not math.isfinite(x) or not math.isfinite(y) or not (0 <= x <= width and 0 <= y <= height):
                raise ValueError("line endpoints must be finite and within the frame")
        LineCrossingEvaluator(self.start_px, self.end_px, dead_band=self.dead_band_px,
                              max_gap_s=self.max_gap_s)


class PpeAssociationConfig(BaseModel):
    """Visible PPE labels to compare with person boxes in each frame."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    labels: tuple[str, ...] = Field(min_length=1)
    minimum_coverage: float = Field(gt=0, le=1, allow_inf_nan=False)

    @model_validator(mode="after")
    def validate_labels(self) -> PpeAssociationConfig:
        if len(set(self.labels)) != len(self.labels) or not set(self.labels).issubset(PPE_LABELS):
            raise ValueError("PPE labels must be distinct and supported by the association helper")
        return self


def ppe_candidates(
    detections: list[TrackedDetection], config: PpeAssociationConfig,
) -> list[dict[str, object]]:
    """Describe visible box associations; untracked boxes remain eligible."""
    selected = [(index, det) for index, det in enumerate(detections)
                if det.label == "person" or det.label in config.labels]
    filtered = [det for _, det in selected]

    def describe(index: int) -> dict[str, object]:
        original_index, det = selected[index]
        return {
            "detection_index": original_index, "label": det.label,
            "track_id": det.track_id if det.track_id >= 0 else None,
            "box_xyxy": [det.box.x1, det.box.y1, det.box.x2, det.box.y2],
            "confidence": det.confidence,
        }

    return [
        {
            "status": result.status.value,
            "ppe": describe(result.ppe_index),
            "person_candidates": [describe(index) for index in result.person_indexes],
        }
        for result in associate_ppe(filtered, minimum_coverage=config.minimum_coverage)
    ]


class OptionalRules:
    """Stream-scoped optional helpers; track changes never join class histories."""

    def __init__(
        self, calibration: GroundPlaneCalibration, *, stationary: StationaryRule | None,
        line: LineCrossingRule | None,
    ) -> None:
        self.calibration = calibration
        self.stationary_rule = stationary
        self.line_rule = line
        self.stationary = StationaryEvaluator(stationary) if stationary is not None else None
        self.reset()

    def reset(self) -> None:
        if self.stationary is not None:
            self.stationary.reset()
        self._lines: dict[int, tuple[LineCrossingEvaluator, float]] = {}

    def evaluate(
        self, detections: list[TrackedDetection], timestamp_s: float,
    ) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
        stationary_events: list[dict[str, object]] = []
        line_events: list[dict[str, object]] = []
        if self.stationary is not None and self.stationary_rule is not None:
            positions = {
                det.track_id: (
                    self.calibration.project_box(det.box)
                    if det.label == self.stationary_rule.category else None
                )
                for det in detections if det.track_id >= 0
            }
            stationary_events = [
                {"rule_id": self.stationary_rule.rule_id, "category": self.stationary_rule.category,
                 **asdict(event)} for event in self.stationary.evaluate(positions, timestamp_s)
            ]
        if self.line_rule is not None:
            rule = self.line_rule
            for track_id, (_, last_seen) in tuple(self._lines.items()):
                if timestamp_s - last_seen > rule.max_gap_s:
                    del self._lines[track_id]
            for det in detections:
                if det.track_id < 0:
                    continue
                if det.label != rule.category:
                    self._lines.pop(det.track_id, None)
                    continue
                previous = self._lines.get(det.track_id)
                line = previous[0] if previous is not None else LineCrossingEvaluator(
                    rule.start_px, rule.end_px, dead_band=rule.dead_band_px,
                    max_gap_s=rule.max_gap_s,
                )
                point = ((det.box.x1 + det.box.x2) / 2, det.box.y2)
                event = line.update(det.track_id, timestamp_s, point)
                self._lines[det.track_id] = (line, timestamp_s)
                if event is not None and (rule.direction == "both" or event.direction == rule.direction):
                    line_events.append({"rule_id": rule.rule_id, "category": rule.category,
                                        **asdict(event)})
        return stationary_events, line_events


class Tracker(Protocol):
    def reset(self) -> None: ...
    def detect(self, frame: Frame) -> list[TrackedDetection]: ...


@dataclass(frozen=True)
class LocalCountPersistence:
    """Optional separate metadata database for one recorded upload."""

    database: Path
    identity: EvidenceIdentityContext
    rule: ZoneCountConfig
    profile: LocationProfile


def run_frames(
    frames: Iterable[Frame], tracker: Tracker, count: ZoneCountEvaluator,
    monitor: SpatialMonitor, proximity: ProximityEventEvaluator, *,
    output: Path, width: int, height: int, wall_start: datetime.datetime,
    metadata: dict[str, object], optional_rules: OptionalRules | None = None,
    ppe_config: PpeAssociationConfig | None = None,
    count_persistence: LocalCountPersistence | None = None,
) -> tuple[int, int, int]:
    """Run one stream, returning frame, count-event and proximity-event totals."""
    if wall_start.tzinfo is None or wall_start.utcoffset() is None:
        raise ValueError("wall start must include a timezone offset")
    if width <= 0 or height <= 0:
        raise ValueError("frame dimensions must be positive")
    if count_persistence is not None:
        database = count_persistence.database
        if database.resolve() == output.resolve():
            raise ValueError("candidate database and JSONL output must differ")
        for path in (database, *(database.with_name(database.name + suffix)
                                 for suffix in ("-journal", "-wal", "-shm"))):
            if path.exists():
                raise FileExistsError(f"candidate database path already exists: {path}")
    tracker.reset()
    count.reset()
    monitor.reset()
    proximity.reset()
    if optional_rules is not None:
        optional_rules.reset()
    frame_count = count_events = proximity_events = stationary_count = line_count = 0
    last_timestamp: float | None = None
    try:
        with ExitStack() as resources:
            stream = resources.enter_context(output.open("x", encoding="utf-8"))
            store = None
            if count_persistence is not None:
                with count_persistence.database.open("xb"):
                    pass
                store = resources.enter_context(CountCandidateStore(count_persistence.database))

            def write(record: dict[str, object]) -> None:
                stream.write(json.dumps(record, allow_nan=False, sort_keys=True) + "\n")
                stream.flush()

            start_record: dict[str, object] = {
                "type": "run_started", **metadata,
                "wall_start": wall_start.isoformat(), "development_only": True,
            }
            if count_persistence is not None:
                start_record.update({
                    "candidate_database": str(count_persistence.database.resolve()),
                    "source_asset_id": count_persistence.identity.source_asset_id,
                    "processing_run_id": count_persistence.identity.processing_run_id,
                })
            write(start_record)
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
                stationary_events, line_events = (
                    optional_rules.evaluate(detections, frame.timestamp_s)
                    if optional_rules is not None else ([], [])
                )
                associations = ppe_candidates(detections, ppe_config) if ppe_config else None
                count_records = []
                for event in zone_events:
                    candidate = asdict(event)
                    if store is not None and count_persistence is not None:
                        record = CountCandidateRecord.from_candidate(
                            event, rule=count_persistence.rule, profile=count_persistence.profile,
                            identity=count_persistence.identity, wall_start=wall_start,
                        )
                        store.save(record)
                        candidate["development_record"] = {
                            "schema_version": record.schema_version, "event_id": record.event_id,
                            "occurrence_id": record.occurrence_id,
                        }
                    count_records.append(candidate)
                write({
                    "type": "frame", "frame_index": frame.index,
                    "timestamp_s": frame.timestamp_s, "wall_time": wall_time.isoformat(),
                    "count_candidates": count_records,
                    "proximity_observations": [asdict(item) for item in observations],
                    "proximity_candidates": [asdict(event) for event in near_events],
                    "stationary_candidates": stationary_events,
                    "line_crossing_candidates": line_events,
                    "visible_ppe_associations": associations,
                })
                frame_count += 1
                count_events += len(zone_events)
                proximity_events += len(near_events)
                stationary_count += len(stationary_events)
                line_count += len(line_events)
                last_timestamp = frame.timestamp_s
            write({
                "type": "run_completed", "frames": frame_count,
                "count_candidates": count_events, "proximity_candidates": proximity_events,
                "stationary_candidates": stationary_count, "line_crossing_candidates": line_count,
            })
    finally:
        tracker.reset()
        count.reset()
        monitor.reset()
        proximity.reset()
        if optional_rules is not None:
            optional_rules.reset()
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
    parser.add_argument("--stationary-rule", type=Path, help="optional stationary rule JSON")
    parser.add_argument("--line-crossing-rule", type=Path, help="optional image-line rule JSON")
    parser.add_argument("--ppe-config", type=Path, help="optional visible-PPE association JSON")
    parser.add_argument(
        "--candidate-db", type=Path,
        help="create a new SQLite database for development count metadata",
    )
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
    stationary = (StationaryRule.model_validate_json(args.stationary_rule.read_text())
                  if args.stationary_rule else None)
    line = (LineCrossingRule.model_validate_json(args.line_crossing_rule.read_text())
            if args.line_crossing_rule else None)
    ppe = (PpeAssociationConfig.model_validate_json(args.ppe_config.read_text())
           if args.ppe_config else None)
    if line is not None:
        line.validate_geometry(profile.frame_width, profile.frame_height)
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
    if stationary is not None:
        required.add(stationary.category)
    if line is not None:
        required.add(line.category)
    if ppe is not None:
        required.update(("person", *ppe.labels))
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
        "stationary_configuration": stationary.model_dump(mode="json") if stationary else None,
        "line_crossing_configuration": line.model_dump(mode="json") if line else None,
        "ppe_association_configuration": ppe.model_dump(mode="json") if ppe else None,
    }
    persistence = (
        LocalCountPersistence(
            database=args.candidate_db, identity=EvidenceIdentityContext.for_upload_path(args.video),
            rule=count_config, profile=profile,
        ) if args.candidate_db else None
    )
    with FileFrameSource(str(args.video), target_fps=args.target_fps) as source:
        result = run_frames(
            source.frames(), tracker, count, monitor, proximity, output=args.output,
            width=profile.frame_width, height=profile.frame_height,
            wall_start=args.wall_start, metadata=metadata,
            optional_rules=OptionalRules(calibration, stationary=stationary, line=line),
            ppe_config=ppe,
            count_persistence=persistence,
        )
    print(f"Processed {result[0]} frames; {result[1]} count and {result[2]} proximity candidates")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
