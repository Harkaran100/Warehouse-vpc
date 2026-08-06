"""L6-07: Full pipeline — ingestion → tracking → zones → VPD → evidence capture.

Runs the complete Layer 1–6 stack over the sample clip.  For every violation
dwell detected, writes a clip.mp4, overlay.jpg, and record.json to data/events/.

Usage:
    uv run python scripts/evidence_test.py

Output:
    data/events/w_saf_004/<timestamp>_<track_id>/
        clip.mp4       — annotated video with pre-roll, dwell, post-roll
        overlay.jpg    — still frame at the moment of violation
        record.json    — full EvidenceRecord as JSON
"""
from __future__ import annotations

import argparse
import datetime
import math
import sys
import zoneinfo
from pathlib import Path

from warehouse_vpc.common.config import load_detector_config, load_ingestion_config
from warehouse_vpc.evidence import EvidenceCapture, EvidenceConfig, FrameRingBuffer
from warehouse_vpc.ingestion import FileFrameSource
from warehouse_vpc.inference import YoloTracker
from warehouse_vpc.review.store import ReviewStore
from warehouse_vpc.vpd import load_procedure_config
from warehouse_vpc.vpd.evaluator import ProcedureEvaluator
from warehouse_vpc.zones import load_location_profile

# ── Config paths ─────────────────────────────────────────────────────────────

CAMERA_CONFIG    = "config/cameras/sample.json"
DETECTOR_CONFIG  = "config/detector.json"
PROFILE_CONFIG   = "config/cameras/sample_profile.json"
PROCEDURE_CONFIG = "config/templates/w_saf_004.json"
DEFAULT_DB       = "data/warehouse.db"

# ── Wall-clock anchor ────────────────────────────────────────────────────────

_TORONTO = zoneinfo.ZoneInfo("America/Toronto")
CLIP_WALL_START = datetime.datetime(2026, 8, 3, 9, 0, 0, tzinfo=_TORONTO)

# ── Evidence config ───────────────────────────────────────────────────────────

EVIDENCE_CONFIG = EvidenceConfig(
    pre_roll_s=5.0,
    post_roll_s=3.0,
    output_dir="data/events",
)


def main() -> int:
    parser = argparse.ArgumentParser(description="Evidence capture test (Layers 1-6 + L7 store)")
    parser.add_argument("--db", default=DEFAULT_DB,
                        help=f"Path to SQLite DB (default: {DEFAULT_DB})")
    parser.add_argument("--no-db", action="store_true",
                        help="Skip writing events to the DB")
    args = parser.parse_args()

    store: ReviewStore | None = None
    if not args.no_db:
        store = ReviewStore(args.db)
        print(f"DB: {args.db}")

    # ── Load all configs ──────────────────────────────────────────────────────
    cam       = load_ingestion_config(CAMERA_CONFIG)
    det_cfg   = load_detector_config(DETECTOR_CONFIG)
    profile   = load_location_profile(PROFILE_CONFIG)
    procedure = load_procedure_config(PROCEDURE_CONFIG)
    zone      = profile.zone(procedure.zone_ref.zone_id)

    # ── Build tracker ─────────────────────────────────────────────────────────
    tracker = YoloTracker(
        weights_path=det_cfg.weights_path,
        device=det_cfg.device,
        confidence_floor=det_cfg.confidence_floor,
        class_filter=det_cfg.class_filter,
    )
    tracker.load()

    # ── Build evaluator ───────────────────────────────────────────────────────
    evaluator = ProcedureEvaluator(
        procedure,
        profile,
        known_labels=tracker.class_names,
    )

    # ── Size ring buffer to cover pre_roll + expected dwell + post_roll ───────
    fps = cam.target_fps
    buffer_seconds = (
        EVIDENCE_CONFIG.pre_roll_s
        + procedure.timing.min_duration_s
        + procedure.timing.cooldown_s
        + EVIDENCE_CONFIG.post_roll_s
        + 5.0   # safety margin
    )
    max_frames = math.ceil(buffer_seconds * fps)

    ring_buffer = FrameRingBuffer(max_frames=max_frames)

    # ── Build EvidenceCapture ─────────────────────────────────────────────────
    capture = EvidenceCapture(
        config=EVIDENCE_CONFIG,
        evaluator=evaluator,
        ring_buffer=ring_buffer,
        fps=fps,
    )

    # ── Print pipeline summary ────────────────────────────────────────────────
    print("=" * 60)
    print("Evidence Capture Test — Layer 1–6 Pipeline")
    print("=" * 60)
    print(f"Procedure : {procedure.procedure_id} v{procedure.version} [{procedure.mode.value}]")
    print(f"Rule      : {procedure.violation.rule_text}")
    print(f"Zone      : {zone.zone_id} ({zone.name})")
    print(f"Thresholds: min={procedure.timing.min_duration_s}s  "
          f"gap={procedure.timing.gap_tolerance_s}s  "
          f"cooldown={procedure.timing.cooldown_s}s")
    print(f"Evidence  : pre={EVIDENCE_CONFIG.pre_roll_s}s  "
          f"post={EVIDENCE_CONFIG.post_roll_s}s  "
          f"output={EVIDENCE_CONFIG.output_dir}")
    print(f"Buffer    : {max_frames} frames ({buffer_seconds:.0f}s @ {fps}fps)")
    print(f"Source    : {cam.location} @ {fps}fps")
    print()

    # ── Main loop ─────────────────────────────────────────────────────────────
    total_frames = 0
    total_person_dets = 0
    all_records = []
    last_timestamp_s = 0.0

    source = FileFrameSource(cam.location, target_fps=fps)
    with source:
        for frame in source.frames():
            wall_time = CLIP_WALL_START + datetime.timedelta(seconds=frame.timestamp_s)
            tracked = tracker.detect(frame)
            person_dets = [d for d in tracked if d.label == "person"]

            records = capture.process_frame(frame, tracked, wall_time)
            all_records.extend(records)

            total_frames += 1
            total_person_dets += len(person_dets)
            last_timestamp_s = frame.timestamp_s

    # ── Flush any open events at EOF ──────────────────────────────────────────
    flush_records = capture.flush(last_timestamp_s)
    if flush_records:
        print(f"flush() closed {len(flush_records)} open event(s) at EOF")
    all_records.extend(flush_records)

    # ── Persist records to ReviewStore ────────────────────────────────────────
    if store is not None:
        store.register_location_profile(profile)
        for r in all_records:
            store.save_event(r)
        db_summary = store.summary()
        print(f"DB: {db_summary['total']} event(s) stored  "
              f"({db_summary['reviewed']} reviewed so far)")
        store.close()

    # ── Print results ─────────────────────────────────────────────────────────
    print(f"Frames processed  : {total_frames}")
    print(f"Person detections : {total_person_dets}")
    print(f"Evidence records  : {len(all_records)}")
    print()

    if all_records:
        for r in all_records:
            event_dir = Path(r.clip_path).parent
            record_json = event_dir / "record.json"
            print(f"  ── Record (track={r.track_id}) ──────────────────────")
            print(f"    mode     : {r.mode.value}")
            print(f"    outcome  : {r.outcome.value}")
            print(f"    zone     : {r.zone_id}")
            print(f"    profile  : {r.location_profile_id} "
                  f"v{r.location_profile_version} [{r.location_profile_hash[:12]}]")
            print(f"    entry    : {r.entry_timestamp_s:.2f}s")
            print(f"    violated : {r.violation_timestamp_s:.2f}s")
            print(f"    exit     : {r.exit_timestamp_s:.2f}s")
            print(f"    dwell    : {r.dwell_s:.2f}s")
            print(f"    wall     : {r.wall_time_violation}")

            clip_size   = Path(r.clip_path).stat().st_size // 1024
            overlay_size = Path(r.overlay_path).stat().st_size // 1024
            print(f"    clip     : {r.clip_path}  ({clip_size} KB)")
            print(f"    overlay  : {r.overlay_path}  ({overlay_size} KB)")
            print(f"    profile  : {r.location_profile_snapshot_path}")
            print(f"    json     : {record_json}")
            print()
    else:
        print("  No evidence records produced.")
        print("  Possible reasons:")
        print(f"    - No person visible in zone '{zone.zone_id}' for "
              f">= {procedure.timing.min_duration_s}s continuously")
        print("    - Zone polygon does not overlap with detections in this clip")

    return 0


if __name__ == "__main__":
    sys.exit(main())
