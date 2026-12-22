"""Recorded-video development runner with deterministic synthetic detections."""

from __future__ import annotations

import argparse
import datetime
import json
from pathlib import Path
from typing import ClassVar

import cv2
import numpy as np
import pytest

from scripts import count_video
from warehouse_vpc.common.types import BoundingBox, Frame, TrackedDetection
from warehouse_vpc.evidence.identity import upload_asset_id
from warehouse_vpc.vpd.count_evidence import CountCandidateStore


@pytest.fixture
def input_paths(tmp_path: Path) -> dict[str, Path]:
    video = tmp_path / "input.avi"
    writer = cv2.VideoWriter(str(video), cv2.VideoWriter_fourcc(*"MJPG"), 5.0, (100, 100))
    if not writer.isOpened():
        pytest.skip("OpenCV MJPG video encoder unavailable")
    for _ in range(6):
        writer.write(np.zeros((100, 100, 3), dtype=np.uint8))
    writer.release()
    profile = tmp_path / "profile.json"
    profile.write_text(json.dumps({
        "location_profile_id": "profile", "camera_id": "camera-1", "version": 1,
        "frame_width": 100, "frame_height": 100,
        "zones": [{"zone_id": "zone", "name": "Zone", "purpose": "aisle",
                   "polygon": [[0, 0], [100, 0], [100, 100], [0, 100]]}],
        "schedules": [{"schedule_id": "hours", "timezone": "UTC", "days": [{
            "weekdays": [0], "windows": [{"start": "06:00", "end": "22:00"}],
        }]}],
    }), encoding="utf-8")
    rule = tmp_path / "rule.json"
    rule.write_text(json.dumps({
        "rule_id": "two-people", "category": "person", "zone_id": "zone",
        "schedule_id": "hours", "minimum_count": 2, "minimum_duration_s": 0.4,
        "max_observation_gap_s": 0.5,
    }), encoding="utf-8")
    detector = tmp_path / "detector.json"
    detector.write_text(json.dumps({
        "weights_path": "unused.pt", "device": "cpu", "confidence_floor": 0.2,
        "class_filter": ["person"],
    }), encoding="utf-8")
    return {"video": video, "profile": profile, "rule": rule, "detector": detector}


class _Tracker:
    class_names: ClassVar[list[str]] = ["person"]
    instances: ClassVar[list[_Tracker]] = []

    def __init__(self, **kwargs: object) -> None:
        self.reset_calls = 0
        self.detect_calls = 0
        self.instances.append(self)

    def load(self) -> None:
        pass

    def reset(self) -> None:
        self.reset_calls += 1

    def detect(self, frame: Frame) -> list[TrackedDetection]:
        self.detect_calls += 1
        return [TrackedDetection(
            label="person", confidence=0.9, box=BoundingBox(20 * tid, 10, 20 * tid + 10, 50),
            frame_index=frame.index, timestamp_s=frame.timestamp_s, track_id=tid,
        ) for tid in (1, 2)]


def _run(paths: dict[str, Path], output: Path, wall_start: datetime.datetime) -> tuple[int, int]:
    return count_video.run(
        video=paths["video"], rule_path=paths["rule"], profile_path=paths["profile"],
        detector_path=paths["detector"], wall_start=wall_start, output_path=output,
    )


def test_count_runner_processes_video_and_records_candidate(
    input_paths: dict[str, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(count_video, "YoloTracker", _Tracker)
    output = tmp_path / "events.jsonl"
    start = datetime.datetime(2026, 8, 3, 10, tzinfo=datetime.UTC)
    assert _run(input_paths, output, start) == (6, 1)
    records = [json.loads(line) for line in output.read_text().splitlines()]
    assert [record["type"] for record in records] == [
        "run_started", "zone_count_candidate", "run_completed",
    ]
    assert records[0]["wall_start"] == start.isoformat()
    assert records[1]["track_ids"] == [1, 2]
    assert "snapshot" not in records[1]
    assert records[1]["triggered_at_s"] == pytest.approx(0.4)
    assert records[1]["wall_time"] == (start + datetime.timedelta(seconds=0.4)).isoformat()
    assert records[2]["frames"] == 6
    assert _Tracker.instances[-1].reset_calls == 1
    assert _Tracker.instances[-1].detect_calls == 6


def test_inactive_schedule_emits_no_candidates_and_never_overwrites_output(
    input_paths: dict[str, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(count_video, "YoloTracker", _Tracker)
    output = tmp_path / "events.jsonl"
    start = datetime.datetime(2026, 8, 2, 10, tzinfo=datetime.UTC)
    assert _run(input_paths, output, start) == (6, 0)
    saved = output.read_bytes()
    with pytest.raises(FileExistsError):
        _run(input_paths, output, start)
    assert output.read_bytes() == saved


def test_bad_dimensions_leave_no_false_completion_record(
    input_paths: dict[str, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(count_video, "YoloTracker", _Tracker)
    profile = json.loads(input_paths["profile"].read_text())
    profile["frame_width"] = 120
    input_paths["profile"].write_text(json.dumps(profile))
    output = tmp_path / "events.jsonl"
    with pytest.raises(ValueError, match="dimensions"):
        _run(input_paths, output, datetime.datetime(2026, 8, 3, 10, tzinfo=datetime.UTC))
    assert [json.loads(line)["type"] for line in output.read_text().splitlines()] == ["run_started"]


def test_wall_start_requires_timezone() -> None:
    with pytest.raises(argparse.ArgumentTypeError, match="timezone"):
        count_video._wall_start("2026-08-03T10:00:00")
    assert count_video._wall_start("2026-08-03T10:00:00+00:00").tzinfo is not None


def test_optional_snapshot_contains_counted_boxes_and_annotated_image(
    input_paths: dict[str, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(count_video, "YoloTracker", _Tracker)
    output = tmp_path / "events.jsonl"
    snapshot_dir = tmp_path / "snapshots"
    start = datetime.datetime(2026, 8, 3, 10, tzinfo=datetime.UTC)
    assert count_video.run(
        video=input_paths["video"], rule_path=input_paths["rule"],
        profile_path=input_paths["profile"], detector_path=input_paths["detector"],
        wall_start=start, output_path=output, snapshot_dir=snapshot_dir,
    ) == (6, 1)
    records = [json.loads(line) for line in output.read_text().splitlines()]
    candidate = records[1]
    assert candidate["rule_id"] == "two-people"
    assert candidate["observed_count"] == 2
    snapshot = candidate["snapshot"]
    assert snapshot["participants"] == [
        {"track_id": 1, "box_xyxy": [20, 10, 30, 50], "confidence": 0.9},
        {"track_id": 2, "box_xyxy": [40, 10, 50, 50], "confidence": 0.9},
    ]
    image_path = Path(snapshot["image_path"])
    assert image_path == (snapshot_dir / "frame-00000002.png").resolve()
    image = cv2.imread(str(image_path))
    assert image is not None and np.any(image)


def test_existing_snapshot_directory_is_not_modified(
    input_paths: dict[str, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(count_video, "YoloTracker", _Tracker)
    snapshot_dir = tmp_path / "snapshots"
    snapshot_dir.mkdir()
    existing = snapshot_dir / "frame-00000002.png"
    existing.write_bytes(b"existing")
    output = tmp_path / "events.jsonl"
    with pytest.raises(FileExistsError, match="Snapshot directory"):
        count_video.run(
            video=input_paths["video"], rule_path=input_paths["rule"],
            profile_path=input_paths["profile"], detector_path=input_paths["detector"],
            wall_start=datetime.datetime(2026, 8, 3, 10, tzinfo=datetime.UTC),
            output_path=output, snapshot_dir=snapshot_dir,
        )
    assert existing.read_bytes() == b"existing"
    assert not output.exists()


def test_optional_candidate_database_links_count_metadata_to_jsonl(
    input_paths: dict[str, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(count_video, "YoloTracker", _Tracker)
    start = datetime.datetime(2026, 8, 3, 10, tzinfo=datetime.UTC)
    outputs = []
    for suffix in ("first", "second"):
        output, database = tmp_path / f"{suffix}.jsonl", tmp_path / f"{suffix}.db"
        assert count_video.run(
            video=input_paths["video"], rule_path=input_paths["rule"],
            profile_path=input_paths["profile"], detector_path=input_paths["detector"],
            wall_start=start, output_path=output, candidate_db=database,
        ) == (6, 1)
        entries = [json.loads(line) for line in output.read_text().splitlines()]
        reference = entries[1]["development_record"]
        with CountCandidateStore(database) as store:
            record = store.get(reference["event_id"])
        assert record is not None
        assert record.occurrence_id == reference["occurrence_id"]
        assert record.participant_track_ids == (1, 2)
        assert record.wall_time_triggered == start + datetime.timedelta(seconds=0.4)
        assert record.source_asset_id == upload_asset_id(input_paths["video"])
        assert record.source_asset_id == entries[0]["source_asset_id"]
        assert record.processing_run_id == entries[0]["processing_run_id"]
        outputs.append(record)
    assert outputs[0].source_asset_id == outputs[1].source_asset_id
    assert outputs[0].processing_run_id != outputs[1].processing_run_id
    assert outputs[0].event_id != outputs[1].event_id


def test_existing_candidate_database_is_not_modified(
    input_paths: dict[str, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(count_video, "YoloTracker", _Tracker)
    database = tmp_path / "existing.db"
    database.write_bytes(b"existing")
    output = tmp_path / "events.jsonl"
    with pytest.raises(FileExistsError, match="Candidate database"):
        count_video.run(
            video=input_paths["video"], rule_path=input_paths["rule"],
            profile_path=input_paths["profile"], detector_path=input_paths["detector"],
            wall_start=datetime.datetime(2026, 8, 3, 10, tzinfo=datetime.UTC),
            output_path=output, candidate_db=database,
        )
    assert database.read_bytes() == b"existing"
    assert not output.exists()
