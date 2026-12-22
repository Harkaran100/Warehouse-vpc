"""Synthetic tests of one-pass recorded count and spatial analysis."""

from __future__ import annotations

import datetime
import json
from pathlib import Path
from typing import ClassVar

import numpy as np
import pytest
from pydantic import ValidationError

from scripts import combined_analysis
from scripts.combined_analysis import (
    CalibrationConfig,
    LineCrossingRule,
    LocalCountPersistence,
    OptionalRules,
    PpeAssociationConfig,
    SpatialConfig,
    StationaryRule,
    run_frames,
)
from warehouse_vpc.common.types import BoundingBox, Frame, TrackedDetection
from warehouse_vpc.evidence.identity import EvidenceIdentityContext
from warehouse_vpc.proximity_events import ProximityEventEvaluator
from warehouse_vpc.spatial import GroundPlaneCalibration
from warehouse_vpc.spatial_monitor import SpatialMonitor
from warehouse_vpc.vpd.count import ZoneCountConfig, ZoneCountEvaluator
from warehouse_vpc.vpd.count_evidence import CountCandidateStore
from warehouse_vpc.vpd.walkway_traffic import WalkwayTrafficConfig, WalkwayTrafficEvaluator
from warehouse_vpc.zones import load_location_profile
from warehouse_vpc.zones.model import Zone

START = datetime.datetime(2026, 8, 3, 13, tzinfo=datetime.UTC)


class FakeTracker:
    class_names: ClassVar[list[str]] = ["person", "forklift"]

    def __init__(self, **kwargs: object) -> None:
        self.reset_calls = 0
        self.frame_calls: list[int] = []

    def load(self) -> None:
        pass

    def reset(self) -> None:
        self.reset_calls += 1

    def detect(self, frame: Frame) -> list[TrackedDetection]:
        self.frame_calls.append(frame.index)
        return [TrackedDetection(
            label=label, confidence=0.9, box=box, frame_index=frame.index,
            timestamp_s=frame.timestamp_s, track_id=track_id,
        ) for track_id, label, box in (
            (1, "person", BoundingBox(300, 150, 320, 250)),
            (2, "person", BoundingBox(330, 150, 350, 250)),
            (3, "forklift", BoundingBox(360, 150, 380, 250)),
        )]


def _components() -> tuple[ZoneCountEvaluator, SpatialMonitor, ProximityEventEvaluator]:
    profile = load_location_profile("config/cameras/sample_profile.json")
    rule = ZoneCountConfig(
        rule_id="two-workers", category="person", zone_id="aisle_1",
        schedule_id="forklift_hours", minimum_count=2,
        minimum_duration_s=0.5, max_observation_gap_s=1,
    )
    calibration = GroundPlaneCalibration(
        image_points=((0, 0), (1280, 0), (1280, 720), (0, 720)),
        world_points_m=((0, 0), (12.8, 0), (12.8, 7.2), (0, 7.2)),
    )
    return (
        ZoneCountEvaluator(rule, profile),
        SpatialMonitor(calibration, max_gap_s=1),
        ProximityEventEvaluator(threshold_m=2, min_duration_s=0, max_gap_s=1),
    )


def _frames() -> list[Frame]:
    image = np.zeros((720, 1280, 3), dtype=np.uint8)
    return [Frame(index=index, timestamp_s=index * 0.5, image=image) for index in range(3)]


def test_one_tracker_stream_feeds_both_evaluators_and_resets(tmp_path: Path) -> None:
    tracker = FakeTracker()
    count, monitor, proximity = _components()
    output = tmp_path / "analysis.jsonl"
    result = run_frames(
        _frames(), tracker, count, monitor, proximity, output=output,
        width=1280, height=720, wall_start=START, metadata={"camera_id": "sample"},
    )
    assert result == (3, 1, 2)
    assert tracker.frame_calls == [0, 1, 2]
    assert tracker.reset_calls == 2
    records = [json.loads(line) for line in output.read_text().splitlines()]
    assert [record["type"] for record in records] == [
        "run_started", "frame", "frame", "frame", "run_completed",
    ]
    assert records[0]["development_only"] is True
    assert "candidate_database" not in records[0]
    assert records[1]["visible_ppe_associations"] is None
    assert records[2]["count_candidates"][0]["track_ids"] == [1, 2]
    assert "development_record" not in records[2]["count_candidates"][0]
    assert len(records[1]["proximity_candidates"]) == 2
    assert records[1]["proximity_observations"][0]["vehicle_speed_m_s"] is None
    assert records[2]["wall_time"] == (START + datetime.timedelta(seconds=0.5)).isoformat()
    assert records[-1]["proximity_candidates"] == 2


def test_inactive_schedule_only_suppresses_count(tmp_path: Path) -> None:
    tracker = FakeTracker()
    count, monitor, proximity = _components()
    sunday = datetime.datetime(2026, 8, 2, 13, tzinfo=datetime.UTC)
    assert run_frames(
        _frames(), tracker, count, monitor, proximity, output=tmp_path / "events.jsonl",
        width=1280, height=720, wall_start=sunday, metadata={},
    ) == (3, 0, 2)


def test_walkway_traffic_rule_uses_same_tracker_stream(tmp_path: Path) -> None:
    class MovingTracker(FakeTracker):
        def detect(self, frame: Frame) -> list[TrackedDetection]:
            values = super().detect(frame)
            values[1] = TrackedDetection(
                label="person", confidence=0.9, box=BoundingBox(490, 150, 510, 250),
                frame_index=frame.index, timestamp_s=frame.timestamp_s, track_id=2,
            )
            x = 420 + frame.index * 30
            values[2] = TrackedDetection(
                label="forklift", confidence=0.9, box=BoundingBox(x, 150, x + 20, 250),
                frame_index=frame.index, timestamp_s=frame.timestamp_s, track_id=3,
            )
            return values

    tracker = MovingTracker()
    count, monitor, proximity = _components()
    base = load_location_profile("config/cameras/sample_profile.json")
    walkway_zone = Zone(zone_id="walkway", name="Walkway", purpose="aisle",
                        polygon=((200, 100), (400, 100), (400, 450), (200, 450)))
    profile = base.model_copy(update={"zones": (*base.zones, walkway_zone)})
    config = WalkwayTrafficConfig(
        rule_id="walkway-traffic", person_label="person", vehicle_label="forklift",
        observation_zone_id="aisle_1", walkway_zone_id="walkway", traffic_zone_id="aisle_1",
        schedule_id="forklift_hours", minimum_vehicle_speed_m_s=0.1,
        minimum_duration_s=0.5, max_gap_s=1,
    )
    evaluator = WalkwayTrafficEvaluator(config, profile, monitor.calibration)
    output = tmp_path / "analysis.jsonl"
    run_frames(_frames(), tracker, count, monitor, proximity, output=output,
               width=1280, height=720, wall_start=START, metadata={}, walkway_traffic=evaluator)
    records = [json.loads(line) for line in output.read_text().splitlines()]
    events = records[3]["walkway_traffic_candidates"]
    assert len(events) == 1
    assert events[0]["person_track_id"] == 2
    assert events[0]["qualifying_vehicle_track_ids"] == [3]
    assert events[0]["motion_estimation_window_s"] == 2
    assert records[-1]["walkway_traffic_candidates"] == 1
    assert tracker.frame_calls == [0, 1, 2]


def test_optional_count_database_links_to_jsonl_without_reusing_track_schema(tmp_path: Path) -> None:
    tracker = FakeTracker()
    count, monitor, proximity = _components()
    profile = load_location_profile("config/cameras/sample_profile.json")
    rule = ZoneCountConfig(
        rule_id="two-workers", category="person", zone_id="aisle_1",
        schedule_id="forklift_hours", minimum_count=2,
        minimum_duration_s=0.5, max_observation_gap_s=1,
    )
    identity = EvidenceIdentityContext.for_upload("asset_" + "a" * 64)
    database, output = tmp_path / "count.db", tmp_path / "analysis.jsonl"
    persistence = LocalCountPersistence(database=database, identity=identity,
                                        rule=rule, profile=profile)
    assert run_frames(
        _frames(), tracker, count, monitor, proximity, output=output,
        width=1280, height=720, wall_start=START, metadata={}, count_persistence=persistence,
    ) == (3, 1, 2)
    entries = [json.loads(line) for line in output.read_text().splitlines()]
    reference = entries[2]["count_candidates"][0]["development_record"]
    assert entries[0]["source_asset_id"] == identity.source_asset_id
    assert entries[0]["processing_run_id"] == identity.processing_run_id
    with CountCandidateStore(database) as store:
        record = store.get(reference["event_id"])
    assert record is not None
    assert record.occurrence_id == reference["occurrence_id"]
    assert record.participant_track_ids == (1, 2)
    assert record.rule_hash == rule.content_hash
    assert record.wall_time_triggered == START + datetime.timedelta(seconds=0.5)


def test_existing_count_database_or_sidecar_never_overwritten(tmp_path: Path) -> None:
    count, monitor, proximity = _components()
    profile = load_location_profile("config/cameras/sample_profile.json")
    rule = ZoneCountConfig(
        rule_id="two-workers", category="person", zone_id="aisle_1",
        schedule_id="forklift_hours", minimum_count=2,
        minimum_duration_s=0.5, max_observation_gap_s=1,
    )
    database, output = tmp_path / "count.db", tmp_path / "analysis.jsonl"
    sidecar = tmp_path / "count.db-wal"
    sidecar.write_bytes(b"existing")
    persistence = LocalCountPersistence(
        database=database, identity=EvidenceIdentityContext.for_upload("asset_" + "a" * 64),
        rule=rule, profile=profile,
    )
    with pytest.raises(FileExistsError, match="already exists"):
        run_frames(_frames(), FakeTracker(), count, monitor, proximity, output=output,
                   width=1280, height=720, wall_start=START, metadata={},
                   count_persistence=persistence)
    assert sidecar.read_bytes() == b"existing"
    assert not database.exists() and not output.exists()


def test_optional_rules_share_stream_and_report_distinct_candidates(tmp_path: Path) -> None:
    class MovingTracker(FakeTracker):
        def detect(self, frame: Frame) -> list[TrackedDetection]:
            values = super().detect(frame)
            if frame.index > 0:
                values[0] = TrackedDetection(
                    label="person", confidence=0.9, box=BoundingBox(300, 150, 320, 280),
                    frame_index=frame.index, timestamp_s=frame.timestamp_s, track_id=1,
                )
            return values

    tracker = MovingTracker()
    count, monitor, proximity = _components()
    stationary = StationaryRule(
        rule_id="parked", category="forklift", max_displacement_m=0.2,
        minimum_duration_s=0.5, max_gap_s=1,
    )
    line = LineCrossingRule(
        rule_id="aisle-line", category="person", start_px=(200, 260), end_px=(400, 260),
        dead_band_px=1, max_gap_s=1, direction="NEGATIVE_TO_POSITIVE",
    )
    line.validate_geometry(1280, 720)
    optional = OptionalRules(monitor.calibration, stationary=stationary, line=line)
    output = tmp_path / "analysis.jsonl"
    run_frames(_frames(), tracker, count, monitor, proximity, output=output,
               width=1280, height=720, wall_start=START, metadata={}, optional_rules=optional)
    records = [json.loads(line) for line in output.read_text().splitlines()]
    frame = records[2]
    assert frame["stationary_candidates"][0]["track_id"] == 3
    assert frame["stationary_candidates"][0]["rule_id"] == "parked"
    assert frame["line_crossing_candidates"][0]["track_id"] == 1
    assert frame["line_crossing_candidates"][0]["direction"] == "NEGATIVE_TO_POSITIVE"
    assert records[-1]["stationary_candidates"] == 1
    assert records[-1]["line_crossing_candidates"] == 1
    assert tracker.frame_calls == [0, 1, 2]


def test_optional_rules_clear_history_when_track_category_changes() -> None:
    _, monitor, _ = _components()
    line = LineCrossingRule(
        rule_id="line", category="person", start_px=(0, 10), end_px=(100, 10),
        dead_band_px=0, max_gap_s=2,
    )
    stationary = StationaryRule(
        rule_id="idle", category="person", max_displacement_m=1,
        minimum_duration_s=1, max_gap_s=2,
    )
    rules = OptionalRules(monitor.calibration, stationary=stationary, line=line)

    def det(label: str, y: float, t: float) -> TrackedDetection:
        return TrackedDetection(label=label, confidence=0.9, box=BoundingBox(20, 0, 30, y),
                                frame_index=int(t), timestamp_s=t, track_id=1)

    assert rules.evaluate([det("person", 5, 0)], 0) == ([], [])
    assert rules.evaluate([det("forklift", 15, 1)], 1) == ([], [])
    assert rules.evaluate([det("person", 15, 2)], 2) == ([], [])


def test_multiple_optional_rules_keep_independent_track_state() -> None:
    _, monitor, _ = _components()
    stationary = [
        StationaryRule(rule_id="short", category="person", max_displacement_m=1,
                       minimum_duration_s=1, max_gap_s=3),
        StationaryRule(rule_id="long", category="person", max_displacement_m=1,
                       minimum_duration_s=2, max_gap_s=3),
    ]
    lines = [
        LineCrossingRule(rule_id="up", category="person", start_px=(0, 10), end_px=(100, 10),
                         dead_band_px=0, max_gap_s=3, direction="NEGATIVE_TO_POSITIVE"),
        LineCrossingRule(rule_id="down", category="person", start_px=(0, 10), end_px=(100, 10),
                         dead_band_px=0, max_gap_s=3, direction="POSITIVE_TO_NEGATIVE"),
    ]
    rules = OptionalRules(monitor.calibration, stationary=stationary, line=lines)

    def person(y: float, t: int) -> TrackedDetection:
        return TrackedDetection(label="person", confidence=0.9, box=BoundingBox(20, 0, 30, y),
                                frame_index=t, timestamp_s=t, track_id=1)

    assert rules.evaluate([person(5, 0)], 0) == ([], [])
    stationary_events, crossing_events = rules.evaluate([person(15, 1)], 1)
    assert [event["rule_id"] for event in stationary_events] == ["short"]
    assert [event["rule_id"] for event in crossing_events] == ["up"]
    stationary_events, crossing_events = rules.evaluate([person(15, 2)], 2)
    assert [event["rule_id"] for event in stationary_events] == ["long"]
    assert crossing_events == []
    rules.reset()
    assert rules.evaluate([person(15, 3)], 3) == ([], [])


def test_multiple_optional_rules_reject_duplicate_ids() -> None:
    _, monitor, _ = _components()
    stationary = StationaryRule(rule_id="same", category="person", max_displacement_m=1,
                                minimum_duration_s=1, max_gap_s=2)
    line = LineCrossingRule(rule_id="same", category="person", start_px=(0, 10),
                            end_px=(100, 10), dead_band_px=0, max_gap_s=2)
    with pytest.raises(ValueError, match="IDs must be unique"):
        OptionalRules(monitor.calibration, stationary=[stationary], line=[line])


def test_visible_ppe_outputs_matches_ambiguity_and_unmatched_without_missing_claims(
    tmp_path: Path,
) -> None:
    class PpeTracker(FakeTracker):
        def detect(self, frame: Frame) -> list[TrackedDetection]:
            values = super().detect(frame)
            for index, box in enumerate((BoundingBox(300, 150, 350, 250),
                                         BoundingBox(330, 150, 380, 250))):
                values[index] = TrackedDetection(
                    label="person", confidence=0.9, box=box, frame_index=frame.index,
                    timestamp_s=frame.timestamp_s, track_id=index + 1,
                )
            for box in (BoundingBox(305, 160, 310, 170), BoundingBox(335, 160, 340, 170),
                        BoundingBox(800, 160, 810, 170)):
                values.append(TrackedDetection(
                    label="hard-hat", confidence=0.8, box=box, frame_index=frame.index,
                    timestamp_s=frame.timestamp_s, track_id=-1,
                ))
            return values

    tracker = PpeTracker()
    count, monitor, proximity = _components()
    output = tmp_path / "analysis.jsonl"
    run_frames(_frames(), tracker, count, monitor, proximity, output=output,
               width=1280, height=720, wall_start=START, metadata={},
               ppe_config=PpeAssociationConfig(labels=("hard-hat",), minimum_coverage=0.5))
    records = [json.loads(line) for line in output.read_text().splitlines()]
    associations = records[1]["visible_ppe_associations"]
    assert [item["status"] for item in associations] == ["MATCHED", "AMBIGUOUS", "UNMATCHED"]
    assert [person["track_id"] for person in associations[1]["person_candidates"]] == [1, 2]
    assert associations[2]["person_candidates"] == []
    assert associations[0]["ppe"]["track_id"] is None
    assert associations[0]["ppe"]["detection_index"] == 3
    assert tracker.frame_calls == [0, 1, 2]


def test_ppe_configuration_rejects_unsupported_and_duplicate_labels() -> None:
    for labels in (("forklift",), ("hard-hat", "hard-hat")):
        with pytest.raises(ValidationError):
            PpeAssociationConfig(labels=labels, minimum_coverage=0.5)


def test_enabled_ppe_with_no_ppe_detection_emits_no_absence_claim(tmp_path: Path) -> None:
    tracker = FakeTracker()
    count, monitor, proximity = _components()
    output = tmp_path / "analysis.jsonl"
    run_frames(_frames(), tracker, count, monitor, proximity, output=output,
               width=1280, height=720, wall_start=START, metadata={},
               ppe_config=PpeAssociationConfig(labels=("hard-hat",), minimum_coverage=0.5))
    records = [json.loads(line) for line in output.read_text().splitlines()]
    assert records[1]["visible_ppe_associations"] == []


def test_incomplete_stream_and_existing_output_are_safe(tmp_path: Path) -> None:
    tracker = FakeTracker()
    count, monitor, proximity = _components()
    output = tmp_path / "events.jsonl"
    frames = _frames()
    frames[1] = Frame(index=1, timestamp_s=0, image=frames[1].image)
    with pytest.raises(ValueError, match="timestamps"):
        run_frames(frames, tracker, count, monitor, proximity, output=output,
                   width=1280, height=720, wall_start=START, metadata={})
    records = [json.loads(line) for line in output.read_text().splitlines()]
    assert [record["type"] for record in records] == ["run_started", "frame"]
    original = output.read_bytes()
    with pytest.raises(FileExistsError):
        run_frames(_frames(), tracker, count, monitor, proximity, output=output,
                   width=1280, height=720, wall_start=START, metadata={})
    assert output.read_bytes() == original
    assert tracker.reset_calls == 4


def test_spatial_configuration_validates_trigger_and_calibration() -> None:
    values = {
        "worker_label": "person", "vehicle_label": "forklift", "base_radius_m": 1,
        "lookahead_s": 1, "max_extension_m": 2, "motion_max_gap_s": 1,
        "trigger": "distance", "threshold_m": 2, "minimum_duration_s": 0,
        "event_max_gap_s": 1,
    }
    assert SpatialConfig.model_validate(values).threshold_m == 2
    with pytest.raises(ValidationError):
        SpatialConfig.model_validate({**values, "trigger": "dynamic_zone"})
    with pytest.raises(ValidationError):
        CalibrationConfig.model_validate({
            "camera_id": "cam", "frame_width": 0, "frame_height": 100,
            "image_points": [(0, 0)] * 4, "world_points_m": [(0, 0)] * 4,
        })


def test_cli_loads_configurations_and_rejects_mismatched_camera(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import warehouse_vpc.inference
    import warehouse_vpc.ingestion

    class FakeSource:
        def __init__(self, path: str, target_fps: float | None = None) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args: object) -> None:
            pass

        def frames(self):
            return iter(_frames())

    monkeypatch.setattr(warehouse_vpc.inference, "YoloTracker", FakeTracker)
    monkeypatch.setattr(warehouse_vpc.ingestion, "FileFrameSource", FakeSource)
    calibration = {
        "camera_id": "sample", "frame_width": 1280, "frame_height": 720,
        "image_points": [[0, 0], [1280, 0], [1280, 720], [0, 720]],
        "world_points_m": [[0, 0], [12.8, 0], [12.8, 7.2], [0, 7.2]],
    }
    spatial = {
        "worker_label": "person", "vehicle_label": "forklift", "base_radius_m": 1,
        "lookahead_s": 1, "max_extension_m": 2, "motion_max_gap_s": 1,
        "trigger": "distance", "threshold_m": 2, "minimum_duration_s": 0,
        "event_max_gap_s": 1,
    }
    rule = {
        "rule_id": "two-workers", "category": "person", "zone_id": "aisle_1",
        "schedule_id": "forklift_hours", "minimum_count": 2,
        "minimum_duration_s": 0.5, "max_observation_gap_s": 1,
    }
    for name, data in (("calibration", calibration), ("spatial", spatial), ("rule", rule)):
        (tmp_path / f"{name}.json").write_text(json.dumps(data))
    output = tmp_path / "analysis.jsonl"
    input_video = tmp_path / "synthetic.avi"
    input_video.write_bytes(b"synthetic upload identity")
    database = tmp_path / "count.db"
    args = [
        "--video", str(input_video), "--detector", "config/detector.json",
        "--profile", "config/cameras/sample_profile.json",
        "--count-rule", str(tmp_path / "rule.json"),
        "--calibration", str(tmp_path / "calibration.json"),
        "--spatial-config", str(tmp_path / "spatial.json"),
        "--wall-start", START.isoformat(), "--output", str(output),
        "--candidate-db", str(database),
    ]
    assert combined_analysis.main(args) == 0
    entries = [json.loads(line) for line in output.read_text().splitlines()]
    assert entries[-1]["count_candidates"] == 1
    event_id = entries[2]["count_candidates"][0]["development_record"]["event_id"]
    with CountCandidateStore(database) as store:
        assert store.get(event_id) is not None
    (tmp_path / "rule2.json").write_text(json.dumps({**rule, "rule_id": "one-worker",
                                                       "minimum_count": 1}))
    (tmp_path / "spatial2.json").write_text(json.dumps({**spatial, "rule_id": "narrow",
                                                          "threshold_m": 0.1}))
    multi_output = tmp_path / "multi.jsonl"
    multi_database = tmp_path / "multi.db"
    multi_args = [*args, "--output", str(multi_output), "--candidate-db", str(multi_database),
                  "--count-rule", str(tmp_path / "rule2.json"),
                  "--spatial-config", str(tmp_path / "spatial2.json")]
    assert combined_analysis.main(multi_args) == 0
    multi = [json.loads(line) for line in multi_output.read_text().splitlines()]
    assert len(multi[0]["count_configurations"]) == 2
    assert len(multi[0]["spatial_configurations"]) == 2
    assert {event["rule_id"] for event in multi[2]["count_candidates"]} == {
        "two-workers", "one-worker",
    }
    assert {event["rule_id"] for event in multi[1]["proximity_candidates"]} == {"proximity"}
    assert {item["rule_id"] for item in multi[2]["proximity_observations"]} == {
        "proximity", "narrow",
    }
    with CountCandidateStore(multi_database) as store:
        for event in multi[2]["count_candidates"]:
            saved = store.get(event["development_record"]["event_id"])
            assert saved is not None and saved.rule.rule_id == event["rule_id"]
    with pytest.raises(ValueError, match="count rule IDs must be unique"):
        combined_analysis.main([*args, "--count-rule", str(tmp_path / "rule.json")])
    with pytest.raises(ValueError, match="spatial rule IDs must be unique"):
        combined_analysis.main([*args, "--spatial-config", str(tmp_path / "spatial.json")])
    ppe_config = tmp_path / "ppe.json"
    ppe_config.write_text(json.dumps({"labels": ["hard-hat"], "minimum_coverage": 0.5}))
    with pytest.raises(ValueError, match="required labels.*hard-hat"):
        combined_analysis.main([*args, "--ppe-config", str(ppe_config)])
    calibration["camera_id"] = "different"
    (tmp_path / "calibration.json").write_text(json.dumps(calibration))
    with pytest.raises(ValueError, match="camera and dimensions"):
        combined_analysis.main(args)
