"""L5-07: Full pipeline — ingestion → tracking → zones → VPD evaluator.

Runs the complete Layer 1–5 stack over the sample clip and prints any
shadow-mode candidate events produced.  This is the end-to-end proof
that all five layers compose correctly.

Usage:
    uv run python scripts/vpd_test.py
"""
from __future__ import annotations

import datetime
import sys
import zoneinfo

from warehouse_vpc.common.config import load_detector_config, load_ingestion_config
from warehouse_vpc.inference import YoloTracker
from warehouse_vpc.ingestion import FileFrameSource
from warehouse_vpc.vpd import load_procedure_config
from warehouse_vpc.vpd.evaluator import ProcedureEvaluator
from warehouse_vpc.zones import load_location_profile

CAMERA_CONFIG = "config/cameras/sample.json"
DETECTOR_CONFIG = "config/detector.json"
PROFILE_CONFIG = "config/cameras/sample_profile.json"
PROCEDURE_CONFIG = "config/templates/w_saf_004.json"

# Treat the clip as recorded on a Monday morning in Toronto so the schedule
# is active.  Datetime is tz-aware so the evaluator converts it correctly
# (naive datetimes are treated as UTC, which would be 05:00 EDT — before the
# 06:00 schedule window start).
_TORONTO = zoneinfo.ZoneInfo("America/Toronto")
CLIP_WALL_START = datetime.datetime(2026, 8, 3, 9, 0, 0, tzinfo=_TORONTO)  # Monday 09:00 Toronto


def main() -> int:
    cam = load_ingestion_config(CAMERA_CONFIG)
    det_cfg = load_detector_config(DETECTOR_CONFIG)
    profile = load_location_profile(PROFILE_CONFIG)
    procedure = load_procedure_config(PROCEDURE_CONFIG)
    zone = profile.zone(procedure.zone_ref.zone_id)
    schedule = profile.schedule(procedure.schedule_ref.schedule_id)

    tracker = YoloTracker(
        weights_path=det_cfg.weights_path,
        device=det_cfg.device,
        confidence_floor=det_cfg.confidence_floor,
        class_filter=det_cfg.class_filter,
    )
    tracker.load()

    evaluator = ProcedureEvaluator(
        procedure,
        profile,
        enabled_labels=tracker.class_names,
    )

    print(f"Procedure : {procedure.procedure_id} v{procedure.version} [{procedure.mode.value}]")
    print(f"Template  : {procedure.template_id}")
    print(f"Profile   : {profile.location_profile_id} v{profile.version} "
          f"[{profile.content_hash[:12]}]")
    print(f"Rule      : {procedure.violation.rule_text}")
    print(f"Zone      : {zone.zone_id} ({zone.name})")
    print(f"Schedule  : {schedule.schedule_id} ({schedule.timezone})")
    print(f"Thresholds: min={procedure.timing.min_duration_s}s  "
          f"gap={procedure.timing.gap_tolerance_s}s  "
          f"cooldown={procedure.timing.cooldown_s}s")
    print(f"Source    : {cam.location} @ {cam.target_fps} fps")
    print()

    source = FileFrameSource(cam.location, target_fps=cam.target_fps)
    total_frames = 0
    total_person_dets = 0
    all_events = []

    with source:
        for frame in source.frames():
            wall_time = CLIP_WALL_START + datetime.timedelta(seconds=frame.timestamp_s)
            tracked = tracker.detect(frame)
            person_dets = [d for d in tracked if d.label == "person"]
            events = evaluator.evaluate(tracked, frame.timestamp_s, wall_time)
            all_events.extend(events)
            total_frames += 1
            total_person_dets += len(person_dets)

    print(f"Frames processed  : {total_frames}")
    print(f"Person detections : {total_person_dets}")
    print(f"Active tracks now : {evaluator.active_track_count()}")
    print(f"Candidate events  : {len(all_events)}")
    print()

    if all_events:
        for ev in all_events:
            duration = ev.violation_timestamp_s - ev.entry_timestamp_s
            print(
                f"  [{ev.mode.value}] {ev.outcome.value}"
                f"  track={ev.track_id}"
                f"  zone={ev.zone_id}"
                f"  profile={ev.location_profile_id}@v{ev.location_profile_version}"
                f"  entry={ev.entry_timestamp_s:.2f}s"
                f"  violation={ev.violation_timestamp_s:.2f}s"
                f"  duration={duration:.2f}s"
            )
            print(f"    rule: {ev.rule_text}")
    else:
        print("  No candidate events produced.")
        print("  Possible reasons:")
        print("    - No person visible in the aisle zone for >= "
              f"{procedure.timing.min_duration_s}s continuously")
        print("    - Aisle zone polygon does not overlap with people in the clip")
        print("    - Run scripts/zone_test.py to inspect zone placement")

    return 0


if __name__ == "__main__":
    sys.exit(main())
