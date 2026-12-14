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
from warehouse_vpc.vpd.walkway_traffic import WalkwayTrafficConfig, WalkwayTrafficEvaluator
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
    rule_id: str = Field(default="proximity", min_length=1)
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
        self, calibration: GroundPlaneCalibration, *,
        stationary: StationaryRule | Iterable[StationaryRule] | None,
        line: LineCrossingRule | Iterable[LineCrossingRule] | None,
    ) -> None:
        self.calibration = calibration
        self.stationary_rules = ((stationary,) if isinstance(stationary, StationaryRule)
                                 else tuple(stationary or ()))
        self.line_rules = ((line,) if isinstance(line, LineCrossingRule) else tuple(line or ()))
        ids = [rule.rule_id for rule in (*self.stationary_rules, *self.line_rules)]
        if len(ids) != len(set(ids)):
            raise ValueError("optional rule IDs must be unique")
        self.stationary = [StationaryEvaluator(rule) for rule in self.stationary_rules]
        self.reset()

    def reset(self) -> None:
        for evaluator in self.stationary:
            evaluator.reset()
        self._lines: dict[tuple[str, int], tuple[LineCrossingEvaluator, float]] = {}

    def evaluate(
        self, detections: list[TrackedDetection], timestamp_s: float,
    ) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
        stationary_events: list[dict[str, object]] = []
        line_events: list[dict[str, object]] = []
        for rule, evaluator in zip(self.stationary_rules, self.stationary, strict=True):
            positions = {
                det.track_id: (
                    self.calibration.project_box(det.box)
                    if det.label == rule.category else None
                )
                for det in detections if det.track_id >= 0
            }
            stationary_events.extend(
                {"rule_id": rule.rule_id, "category": rule.category, **asdict(event)}
                for event in evaluator.evaluate(positions, timestamp_s)
            )
        for rule in self.line_rules:
            for key, (_, last_seen) in tuple(self._lines.items()):
                if key[0] == rule.rule_id and timestamp_s - last_seen > rule.max_gap_s:
                    del self._lines[key]
            for det in detections:
                if det.track_id < 0:
                    continue
                key = (rule.rule_id, det.track_id)
                if det.label != rule.category:
                    self._lines.pop(key, None)
                    continue
                previous = self._lines.get(key)
                line = previous[0] if previous is not None else LineCrossingEvaluator(
                    rule.start_px, rule.end_px, dead_band=rule.dead_band_px,
                    max_gap_s=rule.max_gap_s,
                )
                point = ((det.box.x1 + det.box.x2) / 2, det.box.y2)
                event = line.update(det.track_id, timestamp_s, point)
                self._lines[key] = (line, timestamp_s)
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
    additional_rules: tuple[ZoneCountConfig, ...] = ()


@dataclass(frozen=True)
class SpatialAnalysis:
    """One independently configured spatial monitor and proximity evaluator."""

    rule_id: str
    monitor: SpatialMonitor
    proximity: ProximityEventEvaluator


def run_frames(
    frames: Iterable[Frame], tracker: Tracker, count: ZoneCountEvaluator,
    monitor: SpatialMonitor, proximity: ProximityEventEvaluator, *,
    output: Path, width: int, height: int, wall_start: datetime.datetime,
    metadata: dict[str, object], optional_rules: OptionalRules | None = None,
    ppe_config: PpeAssociationConfig | None = None,
    count_persistence: LocalCountPersistence | None = None,
    additional_counts: tuple[ZoneCountEvaluator, ...] = (),
    additional_spatial: tuple[SpatialAnalysis, ...] = (),
    primary_spatial_id: str = "proximity",
    walkway_traffic: WalkwayTrafficEvaluator | None = None,
) -> tuple[int, int, int]:
    """Run one stream, returning frame, count-event and proximity-event totals."""
    if wall_start.tzinfo is None or wall_start.utcoffset() is None:
        raise ValueError("wall start must include a timezone offset")
    if width <= 0 or height <= 0:
        raise ValueError("frame dimensions must be positive")
    spatial_analyses = (SpatialAnalysis(primary_spatial_id, monitor, proximity), *additional_spatial)
    spatial_ids = [analysis.rule_id for analysis in spatial_analyses]
    if any(not rule_id.strip() for rule_id in spatial_ids) or len(set(spatial_ids)) != len(spatial_ids):
        raise ValueError("spatial rule IDs must be nonempty and unique")
    counts = (count, *additional_counts)
    if len({id(evaluator) for evaluator in counts}) != len(counts):
        raise ValueError("count evaluators must have independent state")
    if (len({id(analysis.monitor) for analysis in spatial_analyses}) != len(spatial_analyses)
            or len({id(analysis.proximity) for analysis in spatial_analyses}) != len(spatial_analyses)):
        raise ValueError("spatial evaluators must have independent state")
    persisted_rules = {}
    if count_persistence is not None:
        persisted_rules = {rule.rule_id: rule for rule in
                           (count_persistence.rule, *count_persistence.additional_rules)}
        if len(persisted_rules) != 1 + len(count_persistence.additional_rules):
            raise ValueError("count rule IDs must be unique")
        database = count_persistence.database
        if database.resolve() == output.resolve():
            raise ValueError("candidate database and JSONL output must differ")
        for path in (database, *(database.with_name(database.name + suffix)
                                 for suffix in ("-journal", "-wal", "-shm"))):
            if path.exists():
                raise FileExistsError(f"candidate database path already exists: {path}")
    tracker.reset()
    for evaluator in counts:
        evaluator.reset()
    for analysis in spatial_analyses:
        analysis.monitor.reset()
        analysis.proximity.reset()
    if optional_rules is not None:
        optional_rules.reset()
    if walkway_traffic is not None:
        walkway_traffic.reset()
    frame_count = count_events = proximity_events = stationary_count = line_count = 0
    walkway_count = 0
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
                observation_records = []
                proximity_records = []
                for analysis in spatial_analyses:
                    observations = analysis.monitor.observe(detections, frame.timestamp_s)
                    near_events = analysis.proximity.evaluate(observations, frame.timestamp_s)
                    prefix = {"rule_id": analysis.rule_id} if len(spatial_analyses) > 1 else {}
                    observation_records.extend({**prefix, **asdict(item)} for item in observations)
                    proximity_records.extend({**prefix, **asdict(event)} for event in near_events)
                zone_events = [event for evaluator in counts
                               for event in evaluator.evaluate(detections, frame.timestamp_s, wall_time)]
                stationary_events, line_events = (
                    optional_rules.evaluate(detections, frame.timestamp_s)
                    if optional_rules is not None else ([], [])
                )
                associations = ppe_candidates(detections, ppe_config) if ppe_config else None
                walkway_candidates = (
                    walkway_traffic.evaluate(detections, frame.timestamp_s, wall_time)
                    if walkway_traffic is not None else []
                )
                count_records = []
                for event in zone_events:
                    candidate = asdict(event)
                    if store is not None and count_persistence is not None:
                        record = CountCandidateRecord.from_candidate(
                            event, rule=persisted_rules[event.rule_id], profile=count_persistence.profile,
                            identity=count_persistence.identity, wall_start=wall_start,
                        )
                        store.save(record)
                        candidate["development_record"] = {
                            "schema_version": record.schema_version, "event_id": record.event_id,
                            "occurrence_id": record.occurrence_id,
                        }
                    count_records.append(candidate)
                frame_record: dict[str, object] = {
                    "type": "frame", "frame_index": frame.index,
                    "timestamp_s": frame.timestamp_s, "wall_time": wall_time.isoformat(),
                    "count_candidates": count_records,
                    "proximity_observations": observation_records,
                    "proximity_candidates": proximity_records,
                    "stationary_candidates": stationary_events,
                    "line_crossing_candidates": line_events,
                    "visible_ppe_associations": associations,
                }
                if walkway_traffic is not None:
                    frame_record["walkway_traffic_candidates"] = [
                        asdict(event) for event in walkway_candidates
                    ]
                write(frame_record)
                frame_count += 1
                count_events += len(zone_events)
                proximity_events += len(proximity_records)
                stationary_count += len(stationary_events)
                line_count += len(line_events)
                walkway_count += len(walkway_candidates)
                last_timestamp = frame.timestamp_s
            completion: dict[str, object] = {
                "type": "run_completed", "frames": frame_count,
                "count_candidates": count_events, "proximity_candidates": proximity_events,
                "stationary_candidates": stationary_count, "line_crossing_candidates": line_count,
            }
            if walkway_traffic is not None:
                completion["walkway_traffic_candidates"] = walkway_count
            write(completion)
    finally:
        tracker.reset()
        for evaluator in counts:
            evaluator.reset()
        for analysis in spatial_analyses:
            analysis.monitor.reset()
            analysis.proximity.reset()
        if optional_rules is not None:
            optional_rules.reset()
        if walkway_traffic is not None:
            walkway_traffic.reset()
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
    parser.add_argument("--count-rule", required=True, type=Path, action="append",
                        help="count rule JSON; repeat for multiple rules")
    parser.add_argument("--calibration", required=True, type=Path)
    parser.add_argument("--spatial-config", required=True, type=Path, action="append",
                        help="spatial rule JSON; repeat with distinct rule IDs")
    parser.add_argument("--wall-start", required=True, type=_wall_start)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--target-fps", type=float)
    parser.add_argument("--stationary-rule", type=Path, action="append", default=[],
                        help="stationary rule JSON; repeat for multiple rules")
    parser.add_argument("--line-crossing-rule", type=Path, action="append", default=[],
                        help="image-line rule JSON; repeat for multiple rules")
    parser.add_argument("--ppe-config", type=Path, help="optional visible-PPE association JSON")
    parser.add_argument("--walkway-traffic-rule", type=Path,
                        help="optional bounded walkway/recent vehicle-motion rule JSON")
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
    spatial_configs = [SpatialConfig.model_validate_json(path.read_text())
                       for path in args.spatial_config]
    count_configs = [ZoneCountConfig.model_validate_json(path.read_text())
                     for path in args.count_rule]
    for name, rules in (("spatial", spatial_configs), ("count", count_configs)):
        ids = [rule.rule_id for rule in rules]
        if len(set(ids)) != len(ids):
            raise ValueError(f"{name} rule IDs must be unique")
    stationary = [StationaryRule.model_validate_json(path.read_text())
                  for path in args.stationary_rule]
    line = [LineCrossingRule.model_validate_json(path.read_text())
            for path in args.line_crossing_rule]
    optional_rules = OptionalRules(calibration, stationary=stationary, line=line)
    ppe = (PpeAssociationConfig.model_validate_json(args.ppe_config.read_text())
           if args.ppe_config else None)
    walkway_config = (
        WalkwayTrafficConfig.model_validate_json(args.walkway_traffic_rule.read_text())
        if args.walkway_traffic_rule else None
    )
    for rule in line:
        rule.validate_geometry(profile.frame_width, profile.frame_height)
    detector = load_detector_config(args.detector)

    from warehouse_vpc.inference import YoloTracker
    from warehouse_vpc.ingestion import FileFrameSource

    tracker = YoloTracker(
        weights_path=detector.weights_path, device=detector.device,
        confidence_floor=detector.confidence_floor, class_filter=detector.class_filter,
    )
    tracker.load()
    labels = tracker.class_names
    required = {label for rule in spatial_configs for label in (rule.worker_label, rule.vehicle_label)}
    required.update(rule.category for rule in count_configs)
    required.update(rule.category for rule in stationary)
    required.update(rule.category for rule in line)
    if ppe is not None:
        required.update(("person", *ppe.labels))
    if walkway_config is not None:
        required.update((walkway_config.person_label, walkway_config.vehicle_label))
    if not required.issubset(labels):
        raise ValueError(f"Tracker does not enable required labels: {sorted(required - set(labels))}")
    counts = [ZoneCountEvaluator(rule, profile, enabled_labels=labels) for rule in count_configs]
    spatial_analyses = [SpatialAnalysis(
        rule_id=spatial.rule_id,
        monitor=SpatialMonitor(
            calibration, worker_label=spatial.worker_label, vehicle_label=spatial.vehicle_label,
            base_radius_m=spatial.base_radius_m, lookahead_s=spatial.lookahead_s,
            max_extension_m=spatial.max_extension_m, max_gap_s=spatial.motion_max_gap_s,
        ),
        proximity=ProximityEventEvaluator(
            min_duration_s=spatial.minimum_duration_s, max_gap_s=spatial.event_max_gap_s,
            threshold_m=spatial.threshold_m, trigger=spatial.trigger,
        ),
    ) for spatial in spatial_configs]
    walkway = (WalkwayTrafficEvaluator(walkway_config, profile, calibration)
               if walkway_config is not None else None)
    metadata: dict[str, object] = {
        "schema_version": 1, "video": str(args.video), "camera_id": profile.camera_id,
        "location_profile_hash": profile.content_hash,
        "count_configuration": count_configs[0].model_dump(mode="json"),
        "count_config_hash": count_configs[0].content_hash,
        "spatial_configuration": spatial_configs[0].model_dump(mode="json"),
        "count_configurations": [rule.model_dump(mode="json") for rule in count_configs],
        "count_config_hashes": [rule.content_hash for rule in count_configs],
        "spatial_configurations": [rule.model_dump(mode="json") for rule in spatial_configs],
        "calibration": calibration_config.model_dump(mode="json"),
        "detector_configuration": detector.model_dump(mode="json"),
        "stationary_configuration": stationary[0].model_dump(mode="json") if len(stationary) == 1 else None,
        "line_crossing_configuration": line[0].model_dump(mode="json") if len(line) == 1 else None,
        "stationary_configurations": [rule.model_dump(mode="json") for rule in stationary],
        "line_crossing_configurations": [rule.model_dump(mode="json") for rule in line],
        "ppe_association_configuration": ppe.model_dump(mode="json") if ppe else None,
    }
    if walkway_config is not None:
        metadata["walkway_traffic_configuration"] = walkway_config.model_dump(mode="json")
    persistence = (
        LocalCountPersistence(
            database=args.candidate_db, identity=EvidenceIdentityContext.for_upload_path(args.video),
            rule=count_configs[0], profile=profile, additional_rules=tuple(count_configs[1:]),
        ) if args.candidate_db else None
    )
    with FileFrameSource(str(args.video), target_fps=args.target_fps) as source:
        result = run_frames(
            source.frames(), tracker, counts[0], spatial_analyses[0].monitor,
            spatial_analyses[0].proximity, output=args.output,
            width=profile.frame_width, height=profile.frame_height,
            wall_start=args.wall_start, metadata=metadata,
            optional_rules=optional_rules,
            ppe_config=ppe,
            count_persistence=persistence,
            additional_counts=tuple(counts[1:]),
            primary_spatial_id=spatial_analyses[0].rule_id,
            additional_spatial=tuple(spatial_analyses[1:]),
            walkway_traffic=walkway,
        )
    print(f"Processed {result[0]} frames; {result[1]} count and {result[2]} proximity candidates")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
