"""Run a development-only zone-count rule on one recorded video.

The JSONL file is created exclusively and contains a start record, zero or
more candidate events, and a completion record. A missing completion record
means processing was interrupted or failed. This is not an alerting system.
"""

from __future__ import annotations

import argparse
import datetime
import json
from contextlib import ExitStack
from dataclasses import asdict
from pathlib import Path
from typing import TextIO

import cv2

from warehouse_vpc.common.config import load_detector_config
from warehouse_vpc.common.types import Frame, TrackedDetection
from warehouse_vpc.evidence.identity import EvidenceIdentityContext
from warehouse_vpc.inference import YoloTracker
from warehouse_vpc.ingestion import FileFrameSource
from warehouse_vpc.vpd.count import ZoneCountConfig, ZoneCountEvaluator, ZoneCountEvent
from warehouse_vpc.vpd.count_evidence import CountCandidateRecord, CountCandidateStore
from warehouse_vpc.zones import load_location_profile
from warehouse_vpc.zones.geometry import contains
from warehouse_vpc.zones.model import Zone


def _wall_start(value: str) -> datetime.datetime:
    try:
        parsed = datetime.datetime.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("wall start must be ISO-8601") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise argparse.ArgumentTypeError("wall start must include a timezone offset")
    return parsed


def _write_record(output: TextIO, record: dict[str, object]) -> None:
    output.write(json.dumps(record, allow_nan=False, sort_keys=True) + "\n")
    output.flush()


def _write_snapshot(
    directory: Path,
    frame: Frame,
    detections: list[TrackedDetection],
    event: ZoneCountEvent,
    zone: Zone,
) -> dict[str, object]:
    """Create an annotated development image and describe its counted boxes."""
    image = frame.image.copy()
    participants: list[dict[str, object]] = []
    for detection in detections:
        if (
            detection.track_id not in event.track_ids
            or detection.label != event.category
            or not contains(zone, detection.box)
        ):
            continue
        box = detection.box
        participants.append({
            "track_id": detection.track_id,
            "box_xyxy": [box.x1, box.y1, box.x2, box.y2],
            "confidence": detection.confidence,
        })
        x1, y1, x2, y2 = (round(value) for value in (box.x1, box.y1, box.x2, box.y2))
        cv2.rectangle(image, (x1, y1), (x2, y2), (0, 255, 255), 2)
        cv2.putText(image, f"ID {detection.track_id}", (x1, max(12, y1 - 4)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 255, 255), 1, cv2.LINE_AA)
    cv2.putText(
        image, f"{event.rule_id}: count {event.observed_count} (min {event.minimum_count})",
        (5, 16), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 255, 255), 1, cv2.LINE_AA,
    )
    encoded, image_bytes = cv2.imencode(".png", image)
    if not encoded:
        raise RuntimeError("Could not encode count candidate snapshot")
    image_path = directory / f"frame-{frame.index:08d}.png"
    with image_path.open("xb") as handle:
        handle.write(image_bytes.tobytes())
    return {"image_path": str(image_path.resolve()), "participants": participants}


def run(
    *,
    video: Path,
    rule_path: Path,
    profile_path: Path,
    detector_path: Path,
    wall_start: datetime.datetime,
    output_path: Path,
    target_fps: float | None = None,
    snapshot_dir: Path | None = None,
    candidate_db: Path | None = None,
) -> tuple[int, int]:
    """Process one upload, returning decoded frame and candidate event counts."""
    if wall_start.tzinfo is None or wall_start.utcoffset() is None:
        raise ValueError("wall start must include a timezone offset")
    if snapshot_dir is not None and snapshot_dir.exists():
        raise FileExistsError(f"Snapshot directory already exists: {snapshot_dir}")
    if candidate_db is not None:
        if candidate_db.exists():
            raise FileExistsError(f"Candidate database already exists: {candidate_db}")
        for suffix in ("-journal", "-wal", "-shm"):
            companion = candidate_db.with_name(candidate_db.name + suffix)
            if companion.exists():
                raise FileExistsError(f"Candidate database companion already exists: {companion}")
        if candidate_db.resolve() == output_path.resolve() or (
            snapshot_dir is not None and candidate_db.resolve() == snapshot_dir.resolve()
        ):
            raise ValueError("Candidate database must differ from output and snapshot paths")
    config = ZoneCountConfig.model_validate_json(rule_path.read_text(encoding="utf-8"))
    profile = load_location_profile(profile_path)
    detector = load_detector_config(detector_path)
    tracker = YoloTracker(
        weights_path=detector.weights_path,
        device=detector.device,
        confidence_floor=detector.confidence_floor,
        class_filter=detector.class_filter,
    )
    tracker.load()
    evaluator = ZoneCountEvaluator(config, profile, enabled_labels=tracker.class_names)
    tracker.reset()
    evaluator.reset()
    identity = EvidenceIdentityContext.for_upload_path(video) if candidate_db is not None else None
    frame_count = 0
    event_count = 0
    source = FileFrameSource(str(video), target_fps=target_fps)
    with source, ExitStack() as resources:
        output = resources.enter_context(output_path.open("x", encoding="utf-8"))
        if snapshot_dir is not None:
            snapshot_dir.mkdir()
        store = None
        if candidate_db is not None:
            # Reserve a new file exclusively; SQLite's default open would
            # otherwise silently reuse a pre-existing database.
            with candidate_db.open("xb"):
                pass
            store = resources.enter_context(CountCandidateStore(candidate_db))
        _write_record(output, {
            "type": "run_started",
            "video": str(video),
            "wall_start": wall_start.isoformat(),
            "camera_id": profile.camera_id,
            "rule_id": config.rule_id,
            "rule_hash": config.content_hash,
            "rule_configuration": config.model_dump(mode="json"),
            "detector_configuration": detector.model_dump(mode="json"),
            "location_profile_id": profile.location_profile_id,
            "location_profile_version": profile.version,
            "location_profile_hash": profile.content_hash,
            "effective_fps": source.effective_fps,
            "development_only": True,
            "snapshot_directory": str(snapshot_dir.resolve()) if snapshot_dir else None,
            "candidate_database": str(candidate_db.resolve()) if candidate_db else None,
            "source_asset_id": identity.source_asset_id if identity else None,
            "processing_run_id": identity.processing_run_id if identity else None,
        })
        for frame in source.frames():
            if (frame.width, frame.height) != (profile.frame_width, profile.frame_height):
                raise ValueError(
                    "Source frame dimensions do not match the location profile: "
                    f"{frame.width}x{frame.height} vs "
                    f"{profile.frame_width}x{profile.frame_height}"
                )
            frame_wall_time = wall_start + datetime.timedelta(seconds=frame.timestamp_s)
            detections = tracker.detect(frame)
            for event in evaluator.evaluate(detections, frame.timestamp_s, frame_wall_time):
                candidate: dict[str, object] = {
                    "type": "zone_count_candidate",
                    "frame_index": frame.index,
                    "wall_time": frame_wall_time.isoformat(),
                    **asdict(event),
                }
                if snapshot_dir is not None:
                    candidate["snapshot"] = _write_snapshot(
                        snapshot_dir, frame, detections, event, profile.zone(config.zone_id),
                    )
                if store is not None and identity is not None:
                    record = CountCandidateRecord.from_candidate(
                        event, rule=config, profile=profile, identity=identity, wall_start=wall_start,
                    )
                    store.save(record)
                    candidate["development_record"] = {
                        "schema_version": record.schema_version,
                        "event_id": record.event_id,
                        "occurrence_id": record.occurrence_id,
                    }
                _write_record(output, candidate)
                event_count += 1
            frame_count += 1
        _write_record(output, {
            "type": "run_completed", "frames": frame_count, "events": event_count,
        })
    return frame_count, event_count


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--video", required=True, type=Path)
    parser.add_argument("--rule", required=True, type=Path, help="ZoneCountConfig JSON")
    parser.add_argument("--profile", required=True, type=Path)
    parser.add_argument("--detector", required=True, type=Path)
    parser.add_argument("--wall-start", required=True, type=_wall_start)
    parser.add_argument("--output", required=True, type=Path, help="New JSONL file")
    parser.add_argument("--target-fps", type=float, default=None)
    parser.add_argument(
        "--snapshot-dir", type=Path,
        help="Create a new directory of annotated development snapshots (optional)",
    )
    parser.add_argument(
        "--candidate-db", type=Path,
        help="Create a new SQLite database of development count metadata (optional)",
    )
    args = parser.parse_args(argv)
    frames, events = run(
        video=args.video, rule_path=args.rule, profile_path=args.profile,
        detector_path=args.detector, wall_start=args.wall_start,
        output_path=args.output, target_fps=args.target_fps, snapshot_dir=args.snapshot_dir,
        candidate_db=args.candidate_db,
    )
    print(f"Processed {frames} frames; wrote {events} candidate events to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
