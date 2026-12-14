"""L9-02: Process one or more recorded uploads unattended.

Every upload requires a trusted camera binding and timezone-aware frame-zero
occurrence time. Use direct arguments for one file or ``--upload-manifest`` for
a directory.
"""

from __future__ import annotations

import argparse
import datetime
import json
import signal
import sys
from pathlib import Path

from warehouse_vpc.agent import RecordedUploadJob, SiteAgent
from warehouse_vpc.edge import (
    EdgeSupervisor,
    ShutdownCause,
)
from warehouse_vpc.edge.installation import EdgeInstallation, EdgeInstallationError
from warehouse_vpc.edge.recorded_adapter import (
    RecordedExecutionSummary,
    RecordedJobStatus,
    RecordedVideoExecutionAdapter,
)
from warehouse_vpc.edge.recovery import assess_edge_startup
from warehouse_vpc.evidence.model import EvidenceConfig

CAMERA_CONFIG = "config/cameras/sample.json"
DETECTOR_CONFIG = "config/detector.json"
PROFILE_CONFIG = "config/cameras/sample_profile.json"
PROCEDURE_CONFIG = "config/templates/w_saf_004.json"
DEFAULT_DB = "data/warehouse.db"

EVIDENCE_CONFIG = EvidenceConfig(
    pre_roll_s=5.0,
    post_resolution_s=2.0,
    max_post_activation_s=10.0,
    output_dir="data/events",
)


def _collect_clips(path: Path) -> list[Path]:
    """Return a deterministic list of uploads from a file or directory."""
    if path.is_file():
        return [path]
    if path.is_dir():
        clips = sorted(path.glob("*.mp4"))
        if not clips:
            raise ValueError(f"no .mp4 files found in {path}")
        return clips
    raise ValueError(f"path not found: {path}")


def _parse_wall_start(raw: object, *, source: str) -> datetime.datetime:
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(f"wall start for '{source}' must be an ISO-8601 string")
    try:
        value = datetime.datetime.fromisoformat(raw.strip())
    except ValueError as exc:
        raise ValueError(f"wall start for '{source}' is not valid ISO-8601: {raw!r}") from exc
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"wall start for '{source}' must include a timezone offset")
    return value


def _parse_camera_id(raw: object, *, source: str) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(f"camera ID for '{source}' must be a non-blank string")
    return raw.strip()


def _resolve_upload_jobs(
    clips_path: Path,
    clips: list[Path],
    *,
    wall_start: str | None,
    camera_id: str | None,
    manifest_path: str | None,
) -> list[RecordedUploadJob]:
    if clips_path.is_file():
        if wall_start is None:
            raise ValueError("--wall-start is required when --clips is one file")
        if camera_id is None:
            raise ValueError("--camera-id is required when --clips is one file")
        if manifest_path is not None:
            raise ValueError("--upload-manifest is only valid for a clips directory")
        return [
            RecordedUploadJob(
                source_path=clips[0],
                wall_start=_parse_wall_start(wall_start, source=clips[0].name),
                camera_id=_parse_camera_id(camera_id, source=clips[0].name),
            )
        ]

    if wall_start is not None:
        raise ValueError(
            "directory processing requires --upload-manifest so each upload "
            "has its own occurrence time and camera binding"
        )
    if camera_id is not None:
        raise ValueError("directory processing requires camera_id in every --upload-manifest entry")
    if manifest_path is None:
        raise ValueError("--upload-manifest is required when --clips is a directory")
    path = Path(manifest_path)
    try:
        raw_manifest = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read upload manifest '{path}': {exc}") from exc
    if not isinstance(raw_manifest, dict):
        raise TypeError("upload manifest must be a JSON object keyed by filename")
    if not all(isinstance(name, str) for name in raw_manifest):
        raise TypeError("upload manifest keys must be clip filenames")

    expected = {clip.name for clip in clips}
    provided = set(raw_manifest)
    missing = sorted(expected - provided)
    extra = sorted(provided - expected)
    if missing or extra:
        details: list[str] = []
        if missing:
            details.append(f"missing {missing}")
        if extra:
            details.append(f"unknown {extra}")
        raise ValueError("upload manifest filenames do not match clips: " + "; ".join(details))

    jobs: list[RecordedUploadJob] = []
    expected_fields = {"wall_start", "camera_id"}
    for clip in clips:
        entry = raw_manifest[clip.name]
        if not isinstance(entry, dict):
            raise TypeError(f"upload manifest entry for '{clip.name}' must be an object")
        entry_fields = set(entry)
        if entry_fields != expected_fields:
            missing_fields = sorted(expected_fields - entry_fields)
            unknown_fields = sorted(entry_fields - expected_fields)
            details = []
            if missing_fields:
                details.append(f"missing {missing_fields}")
            if unknown_fields:
                details.append(f"unknown {unknown_fields}")
            raise ValueError(
                f"upload manifest entry for '{clip.name}' has invalid fields: " + "; ".join(details)
            )
        jobs.append(
            RecordedUploadJob(
                source_path=clip,
                wall_start=_parse_wall_start(
                    entry["wall_start"],
                    source=clip.name,
                ),
                camera_id=_parse_camera_id(
                    entry["camera_id"],
                    source=clip.name,
                ),
            )
        )
    return jobs


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Warehouse VPC site agent — process recorded uploads unattended"
    )
    parser.add_argument(
        "--clips",
        required=True,
        help="Path to an .mp4 file or a directory of .mp4 files",
    )
    parser.add_argument(
        "--db",
        default=DEFAULT_DB,
        help=f"Path to SQLite DB (default: {DEFAULT_DB})",
    )
    parser.add_argument(
        "--events-dir",
        default=EVIDENCE_CONFIG.output_dir,
        help=f"Evidence root (default: {EVIDENCE_CONFIG.output_dir})",
    )
    parser.add_argument(
        "--detector-config",
        default=DETECTOR_CONFIG,
        help="Detector configuration JSON (default: config/detector.json)",
    )
    parser.add_argument(
        "--camera-config",
        default=CAMERA_CONFIG,
        help="Camera ingestion configuration JSON (default: config/cameras/sample.json)",
    )
    parser.add_argument(
        "--profile-config",
        default=PROFILE_CONFIG,
        help="Location profile JSON for procedure zone and schedule references",
    )
    parser.add_argument(
        "--procedure-config",
        default=PROCEDURE_CONFIG,
        help="Primary shadow procedure configuration JSON",
    )
    parser.add_argument(
        "--additional-procedure-config",
        action="append",
        default=[],
        help="Additional shadow procedure configuration JSON; may be repeated",
    )
    parser.add_argument(
        "--edge-state-dir",
        help=(
            "Private Phase 1 edge-installation state directory "
            "(default: .warehouse-vpc-edge beside --db)"
        ),
    )
    occurrence_group = parser.add_mutually_exclusive_group()
    occurrence_group.add_argument(
        "--wall-start",
        help=("Timezone-aware ISO-8601 occurrence time for frame zero of one upload"),
    )
    occurrence_group.add_argument(
        "--upload-manifest",
        help=(
            "JSON object mapping each directory filename to an object containing "
            "camera_id and timezone-aware wall_start"
        ),
    )
    parser.add_argument(
        "--camera-id",
        help="Source camera identity for one uploaded file",
    )
    args = parser.parse_args()

    clips_path = Path(args.clips)
    try:
        clips = _collect_clips(clips_path)
        jobs = _resolve_upload_jobs(
            clips_path,
            clips,
            wall_start=args.wall_start,
            camera_id=args.camera_id,
            manifest_path=args.upload_manifest,
        )
    except (TypeError, ValueError) as exc:
        parser.error(str(exc))

    print()
    print("=" * 62)
    print("  Warehouse VPC — Site Agent  (shadow mode)")
    print("=" * 62)
    print(f"  Clips    : {len(clips)}")
    print(f"  DB       : {args.db}")
    print(f"  Procedures: {1 + len(args.additional_procedure_config)}")
    print()

    evidence_config = EvidenceConfig(
        pre_roll_s=EVIDENCE_CONFIG.pre_roll_s,
        post_resolution_s=EVIDENCE_CONFIG.post_resolution_s,
        max_post_activation_s=EVIDENCE_CONFIG.max_post_activation_s,
        output_dir=args.events_dir,
    )

    edge_state_dir = (
        Path(args.edge_state_dir)
        if args.edge_state_dir is not None
        else Path(args.db).parent / ".warehouse-vpc-edge"
    )
    try:
        installation = EdgeInstallation.bootstrap(edge_state_dir)
    except EdgeInstallationError as exc:
        # The installation boundary only produces bounded, path-free errors;
        # never continue without the single-instance protection it establishes.
        print(f"FATAL — protected edge installation startup failed: {exc}")
        return 2
    recovery = assess_edge_startup(installation.paths.database_path)
    if not recovery.may_start_execution:
        codes = ", ".join(code.value for code in recovery.codes)
        print(f"FATAL — edge recovery blocked startup [{codes}]")
        return 2
    if recovery.codes:
        codes = ", ".join(code.value for code in recovery.codes)
        print(f"  Edge recovery: {recovery.state.value} [{codes}]")

    def create_agent() -> SiteAgent:
        return SiteAgent.from_config(
            camera_config=args.camera_config,
            detector_config=args.detector_config,
            profile_config=args.profile_config,
            procedure_config=args.procedure_config,
            additional_procedure_configs=args.additional_procedure_config,
            evidence_config=evidence_config,
            db_path=args.db,
        )

    adapter = RecordedVideoExecutionAdapter(create_agent, jobs)
    supervisor: EdgeSupervisor[RecordedExecutionSummary] = EdgeSupervisor(
        adapter,
        runtime_lease=installation.new_lease(),
    )

    previous_handlers: dict[int, signal.Handlers] = {}

    def request_shutdown(signum: int, _frame: object) -> None:
        cause = ShutdownCause.SIGINT if signum == signal.SIGINT else ShutdownCause.SIGTERM
        supervisor.request_shutdown(cause, signal_number=signum)

    for signum in (signal.SIGINT, signal.SIGTERM):
        previous_handlers[signum] = signal.getsignal(signum)
        signal.signal(signum, request_shutdown)

    try:
        supervisor_result = supervisor.run()
    finally:
        for signum, previous in previous_handlers.items():
            signal.signal(signum, previous)

    adapter_result = supervisor_result.adapter_result
    summary = adapter_result.payload if adapter_result is not None else None
    if summary is not None:
        for outcome in summary.outcomes:
            prefix = (
                f"  [{outcome.index}/{outcome.total}] "
                f"{outcome.job.source_path.name} [{outcome.job.camera_id}] ... "
            )
            if outcome.status is RecordedJobStatus.SUCCEEDED:
                assert outcome.clip_result is not None
                print(
                    prefix
                    + f"{outcome.clip_result.frames_processed} frames  "
                    + f"{outcome.clip_result.events_captured} event(s)"
                )
            elif outcome.status is RecordedJobStatus.INTERRUPTED:
                assert outcome.clip_result is not None
                print(
                    prefix
                    + "STOPPED — shutdown requested after "
                    + f"{outcome.clip_result.frames_processed} frames; evidence flushed"
                )
            elif outcome.status is RecordedJobStatus.REJECTED:
                print(prefix + f"REJECTED — {outcome.error}")
            elif outcome.status is RecordedJobStatus.FATAL:
                print(prefix + f"FATAL — {outcome.error}")
            else:
                print(prefix + f"FAILED — {outcome.error}")

    fatal_error = supervisor_result.failure_message
    if supervisor_result.failure_code == "recorded_agent_startup_failed":
        print(f"FATAL — site agent startup failed: {fatal_error}")
    elif summary is None and fatal_error is not None:
        print(
            "FATAL — edge supervisor failed "
            f"[{supervisor_result.failure_code}]: {fatal_error}"
        )

    attempted = summary.attempted if summary is not None else 0
    succeeded = summary.succeeded if summary is not None else 0
    failed = summary.failed if summary is not None else 0
    interrupted = summary.interrupted if summary is not None else False
    total_frames = summary.total_frames if summary is not None else 0
    total_events = summary.total_events if summary is not None else 0

    print()
    print("─" * 62)
    print(f"  Clips attempted : {attempted}/{len(clips)}")
    print(f"  Clips succeeded : {succeeded}")
    print(f"  Total frames    : {total_frames}")
    print(f"  Events captured : {total_events}")
    if failed:
        print(f"  Failed clips    : {failed}")
    if interrupted:
        print(f"  Shutdown signal : {summary.shutdown_signal if summary is not None else None}")
    if fatal_error is not None:
        print("  Agent health     : FATAL — batch stopped; inspect DB/evidence recovery")
    if total_events > 0:
        print()
        print("  Next steps:")
        print(f"    .venv/bin/python scripts/review.py --db {args.db} --reviewer <name>")
        print(f"    .venv/bin/python scripts/report.py --db {args.db}")
    print()

    if fatal_error is not None:
        return 2
    if failed:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
