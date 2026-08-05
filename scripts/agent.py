"""L9-02: Site agent CLI — processes one or more clips unattended.

Loads all configuration once, then runs the full Layers 2–8 pipeline over
every .mp4 file in the given directory (or a single file) and saves events
to warehouse.db.

After the agent finishes, run the review and report CLIs:
    uv run python scripts/review.py --db data/warehouse.db --reviewer <name>
    uv run python scripts/report.py  --db data/warehouse.db

Usage:
    # Single clip
    uv run python scripts/agent.py --clips data/clips/sample1.mp4

    # Whole directory
    uv run python scripts/agent.py --clips data/clips/

    # Custom DB path
    uv run python scripts/agent.py --clips data/clips/ --db data/warehouse.db
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from warehouse_vpc.agent import SiteAgent
from warehouse_vpc.evidence.model import EvidenceConfig

# ── Default config paths ──────────────────────────────────────────────────────

CAMERA_CONFIG    = "config/cameras/sample.json"
DETECTOR_CONFIG  = "config/detector.json"
ZONES_CONFIG     = "config/cameras/sample_zones.json"
SCHEDULE_CONFIG  = "config/cameras/sample_schedule.json"
PROCEDURE_CONFIG = "config/templates/w_saf_004.json"
DEFAULT_DB       = "data/warehouse.db"

EVIDENCE_CONFIG = EvidenceConfig(
    pre_roll_s=5.0,
    post_roll_s=3.0,
    output_dir="data/events",
)


def _collect_clips(path: Path) -> list[Path]:
    """Return a sorted list of .mp4 files from a directory or single file."""
    if path.is_file():
        return [path]
    if path.is_dir():
        clips = sorted(path.glob("*.mp4"))
        if not clips:
            print(f"Error: no .mp4 files found in {path}", file=sys.stderr)
            sys.exit(1)
        return clips
    print(f"Error: path not found: {path}", file=sys.stderr)
    sys.exit(1)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Warehouse VPC site agent — process clips unattended"
    )
    parser.add_argument(
        "--clips", required=True,
        help="Path to a .mp4 file or a directory of .mp4 files",
    )
    parser.add_argument(
        "--db", default=DEFAULT_DB,
        help=f"Path to SQLite DB (default: {DEFAULT_DB})",
    )
    args = parser.parse_args()

    clips = _collect_clips(Path(args.clips))

    print()
    print("=" * 62)
    print("  Warehouse VPC — Site Agent  (shadow mode)")
    print("=" * 62)
    print(f"  Clips    : {len(clips)}")
    print(f"  DB       : {args.db}")
    print(f"  Procedure: W-SAF-004 — person in forklift travel aisle")
    print()

    agent = SiteAgent.from_config(
        camera_config=CAMERA_CONFIG,
        detector_config=DETECTOR_CONFIG,
        zones_config=ZONES_CONFIG,
        schedule_config=SCHEDULE_CONFIG,
        procedure_config=PROCEDURE_CONFIG,
        evidence_config=EVIDENCE_CONFIG,
        db_path=args.db,
    )

    total_frames = 0
    total_events = 0
    failed = 0

    try:
        for i, clip in enumerate(clips, 1):
            print(f"  [{i}/{len(clips)}] {clip.name} ...", end=" ", flush=True)
            result = agent.run(clip)
            if result.succeeded:
                print(
                    f"{result.frames_processed} frames  "
                    f"{result.events_captured} event(s)"
                )
            else:
                print(f"FAILED — {result.error}")
                failed += 1
            total_frames += result.frames_processed
            total_events += result.events_captured
    finally:
        agent.close()

    print()
    print("─" * 62)
    print(f"  Clips processed : {len(clips) - failed}/{len(clips)}")
    print(f"  Total frames    : {total_frames}")
    print(f"  Events captured : {total_events}")
    if failed:
        print(f"  Failed clips    : {failed}")
    if total_events > 0:
        print()
        print("  Next steps:")
        print(f"    uv run python scripts/review.py --db {args.db} --reviewer <name>")
        print(f"    uv run python scripts/report.py  --db {args.db}")
    print()

    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
