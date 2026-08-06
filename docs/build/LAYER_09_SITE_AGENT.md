# Layer 9 — Site Agent Skeleton

**Parent plan:** [`00_V1_BUILD_PLAN.md`](00_V1_BUILD_PLAN.md)
**Version:** 0.1
**Date:** 2026-08-04
**Status:** Ready to execute
**Spec refs:** NFR-040 (persistent site-agent process), NFR-048 (agent must continue processing after recoverable errors)

---

## 1. Purpose

Layers 2–8 are fully functional but are wired together only by `scripts/evidence_test.py`, which processes one hardcoded clip per run. A human has to invoke it manually for each source, and the tracker, evaluator, ring buffer, and capture objects are rebuilt from scratch every time.

Layer 9 replaces that with a **`SiteAgent`** — a single persistent object that loads all configuration once, then processes any number of source clips sequentially and unattended. Given a directory of clips, it loops through them, runs each through the full Layers 2–8 pipeline, saves events to `warehouse.db`, and prints a per-clip and aggregate summary on completion.

This is the last functional layer of v1. When it passes, the v1 definition of done (§8 of `00_V1_BUILD_PLAN.md`) is satisfied in full:

> "A recorded clip runs through the full pipeline **unattended**."

---

## 2. Outcome / artifact

- A `SiteAgent` class (`src/warehouse_vpc/agent/agent.py`) that encapsulates all pipeline setup and exposes a clean `run(source_path)` method.
- A `scripts/agent.py` CLI that accepts `--clips` (directory or single file) and `--db`, processes every matching file, and prints a summary.
- Every finalized event is persisted immediately instead of being held until the clip ends; failure-time and shutdown flushes are also persisted.
- Graceful shutdown: `SIGINT` (Ctrl+C) and `SIGTERM` flush at the most recently processed frame timestamp before exiting so no in-flight evidence is silently lost.
- Every post-ingestion frame must exactly match the location profile's declared width and height before inference begins.
- A `ClipResult` dataclass for per-clip results used in the summary and tests.
- Unit tests covering the agent logic without running the model.
- `data/warehouse.db` gitignored (already confirmed).

---

## 3. Prerequisites

- Layers 1–8 complete and verified.
- `config/cameras/sample.json`, `config/cameras/sample_profile.json`,
  `config/templates/w_saf_004.json`, and `config/detector.json` all in place.
- At least one `.mp4` clip in `data/clips/` for the end-to-end verification.

---

## 4. Design notes (read before building)

**Why `SiteAgent` loads all configs once, not per clip.**
The YOLO model takes ~0.5–2 s to load on first use. Loading it once and reusing the tracker across all clips is the difference between 2 s overhead and 20 s overhead for 10 clips. The evaluator and ring buffer are reset between clips (different video sources must not bleed state into each other), but the tracker and all static config objects are shared.

**Why the evaluator and ring buffer are reset between clips.**
Each clip is an independent evidence run. An open event from clip A must not carry over into clip B — that would produce a spurious dwell spanning two unrelated recordings with nonsensical timestamps. `ProcedureEvaluator.reset()` clears all accumulated state; a new `FrameRingBuffer` is constructed per clip.

**Why wall-clock time is anchored to clip start, not real system time.**
In v1 every clip is a recording, not a live feed. We don't know when the recording actually happened unless the filename or a config value tells us. Using `datetime.now()` would produce wall-clock timestamps tied to when you ran the agent, not when the event occurred. The agent accepts an optional `--wall-start` ISO-8601 argument that defaults to the system time at clip-processing start — clearly labelled as an anchor, not a verified wall-clock. This is consistent with how `evidence_test.py` handled it.

**Why clips are processed sequentially, not in parallel.**
The model uses the MPS backend (Apple Silicon GPU). Running two inference passes simultaneously on the same device creates scheduling contention and produces slower, less predictable throughput than sequential processing. Sequential also makes the progress output clean and deterministic. Parallel processing is a Milestone 2 concern.

**Why the agent stops on config errors but continues on per-clip errors.**
A missing config file or an invalid zone JSON means the whole run is misconfigured — stopping immediately and reporting the error is the right behaviour. A single corrupt or unreadable clip should not abort the batch. The agent logs the error, marks the clip as `FAILED` in the per-clip summary, and moves on to the next one. This is the NFR-048 requirement: recoverable errors (a bad clip) must not terminate the agent.

**Why finalized events are persisted immediately.**
Evidence finalization writes the clip, overlay, record, and profile snapshot, but it does not insert the event into SQLite. Holding all returned records until EOF can orphan evidence if a later frame fails and cannot work for a future live stream that has no normal EOF. `SiteAgent` therefore calls `ReviewStore.save_event()` as soon as each record is returned. A failure-time flush is persisted before the failed `ClipResult` is returned, and `events_captured` counts only new rows that were successfully inserted.

**Why frame dimensions are checked on every frame.**
Zone polygons use the location profile's post-ingestion pixel coordinate space. Evaluating a frame with any other dimensions silently moves the effective zone. The check occurs before inference on every emitted frame so a bad upload—and, later, an RTSP resolution change after reconnect—fails with the expected and actual dimensions instead of producing incorrect events.

**Why `SIGTERM` is handled the same as `SIGINT`.**
In v1 the agent runs in the foreground. When a process manager (launchd, systemd, Docker) stops the container, it sends `SIGTERM`. Without a handler, Python exits immediately, leaving any in-flight `_OpenEvent` in `EvidenceCapture` without calling `flush()`. The clip and overlay would be partially written and the event record would never reach the DB. The signal handler calls `flush()` and closes the store before exiting.

**Why `ClipResult` is a dataclass, not just a print statement.**
Layer 8's `Reporter` already queries the DB. `ClipResult` is the per-run view that the agent itself maintains — events captured per clip, whether the clip succeeded or failed, how many frames it processed. This is also what makes the agent testable: tests can assert on `ClipResult` fields without reading the DB or parsing stdout.

---

## 5. Steps

### L9-01 — Define ClipResult and SiteAgent

**Goal:** A typed result model for per-clip outcomes and a `SiteAgent` class that loads config once and processes one clip per `run()` call.

**Actions:**
- Create `src/warehouse_vpc/agent/agent.py`:

```python
"""Layer 9 — Site agent skeleton.

SiteAgent loads all pipeline configuration once at construction and
processes one recorded clip per run() call.  The tracker and all static
config objects are shared across clips; the evaluator and ring buffer
are reset between clips to prevent state bleed.

ClipResult is the per-clip output: frame count, event count, and any
error that prevented completion.
"""
from __future__ import annotations

import datetime
import math
import signal
import zoneinfo
from dataclasses import dataclass, field
from pathlib import Path

from warehouse_vpc.common.config import DetectorConfig, IngestionConfig, load_detector_config
from warehouse_vpc.evidence import EvidenceCapture, EvidenceConfig, FrameRingBuffer
from warehouse_vpc.evidence.model import EvidenceRecord
from warehouse_vpc.inference import YoloTracker
from warehouse_vpc.review.store import ReviewStore
from warehouse_vpc.vpd import load_procedure_config
from warehouse_vpc.vpd.evaluator import ProcedureEvaluator
from warehouse_vpc.vpd.model import ProcedureConfig
from warehouse_vpc.zones import load_location_profile
from warehouse_vpc.zones.model import LocationProfile


@dataclass(frozen=True)
class ClipResult:
    """Outcome of processing one clip through the full pipeline."""
    source_path: str
    frames_processed: int
    events_captured: int
    error: str | None = None          # None = success; message = failed clip

    @property
    def succeeded(self) -> bool:
        return self.error is None


class SiteAgent:
    """Persistent pipeline agent for v1 shadow-mode operation.

    Loads tracker, configs, zone, procedure, and schedule once.
    Call run() once per clip; the evaluator and ring buffer are reset
    between clips to prevent state bleed across recordings.

    Usage:
        agent = SiteAgent.from_config(
            camera_config="config/cameras/sample.json",
            detector_config="config/detector.json",
            profile_config="config/cameras/sample_profile.json",
            procedure_config="config/templates/w_saf_004.json",
            evidence_config=EvidenceConfig(),
            db_path="data/warehouse.db",
        )
        result = agent.run("data/clips/sample.mp4")
        agent.close()
    """

    def __init__(
        self,
        *,
        cam_config: IngestionConfig,
        det_config: DetectorConfig,
        profile: LocationProfile,
        procedure: ProcedureConfig,
        evidence_config: EvidenceConfig,
        db_path: str | Path,
        wall_tz: str = "UTC",
    ) -> None:
        self._cam_config = cam_config
        self._det_config = det_config
        self._profile = profile
        self._procedure = procedure
        self._evidence_config = evidence_config
        self._wall_tz = zoneinfo.ZoneInfo(wall_tz)
        self._store = ReviewStore(db_path)
        self._store.register_location_profile(profile)

        # Tracker loaded once — model weight load is expensive.
        self._tracker = YoloTracker(
            weights_path=det_config.weights_path,
            device=det_config.device,
            confidence_floor=det_config.confidence_floor,
            class_filter=det_config.class_filter,
        )
        self._tracker.load()

        # Active state — used by the signal handler for a correctly timed flush.
        self._active_capture: EvidenceCapture | None = None
        self._last_timestamp_s: float | None = None

        # Graceful shutdown on SIGINT / SIGTERM.
        signal.signal(signal.SIGINT, self._handle_signal)
        signal.signal(signal.SIGTERM, self._handle_signal)

    # ------------------------------------------------------------------
    # Factory
    # ------------------------------------------------------------------

    @classmethod
    def from_config(
        cls,
        *,
        camera_config: str | Path,
        detector_config: str | Path,
        profile_config: str | Path,
        procedure_config: str | Path,
        evidence_config: EvidenceConfig,
        db_path: str | Path,
        wall_tz: str = "UTC",
    ) -> "SiteAgent":
        from warehouse_vpc.common.config import load_ingestion_config

        cam = load_ingestion_config(camera_config)
        det = load_detector_config(detector_config)
        profile = load_location_profile(profile_config)
        procedure = load_procedure_config(procedure_config)
        profile.zone(procedure.zone_ref.zone_id)
        profile.schedule(procedure.schedule_ref.schedule_id)

        return cls(
            cam_config=cam,
            det_config=det,
            profile=profile,
            procedure=procedure,
            evidence_config=evidence_config,
            db_path=db_path,
            wall_tz=wall_tz,
        )

    # ------------------------------------------------------------------
    # Main run loop
    # ------------------------------------------------------------------

    def run(
        self,
        source_path: str | Path,
        wall_start: datetime.datetime | None = None,
    ) -> ClipResult:
        """Process one clip end-to-end.

        Args:
            source_path:  Path to the .mp4 (or any OpenCV-readable) clip.
            wall_start:   Wall-clock datetime for frame 0.  Defaults to
                          datetime.now(UTC) at the moment run() is called.
                          This anchors the ISO-8601 wall-time fields on
                          EvidenceRecord.  It is an anchor, not a verified
                          wall-clock from the recording device.

        Returns:
            ClipResult with frame count, event count, and any error.
        """
        from warehouse_vpc.ingestion import FileFrameSource

        source_path = Path(source_path)
        if wall_start is None:
            wall_start = datetime.datetime.now(datetime.timezone.utc)

        fps = self._cam_config.target_fps or 5.0

        # Per-clip objects — reset between runs to prevent state bleed.
        buffer_seconds = (
            self._evidence_config.pre_roll_s
            + self._procedure.timing.min_duration_s
            + self._procedure.timing.cooldown_s
            + self._evidence_config.post_roll_s
            + 5.0
        )
        ring_buffer = FrameRingBuffer(max_frames=math.ceil(buffer_seconds * fps))
        evaluator = ProcedureEvaluator(
            self._procedure,
            self._profile,
            known_labels=self._tracker.class_names,
        )
        capture = EvidenceCapture(
            config=self._evidence_config,
            evaluator=evaluator,
            ring_buffer=ring_buffer,
            fps=fps,
        )
        self._active_capture = capture
        self._last_timestamp_s = None

        persisted_event_ids: set[str] = set()
        total_frames = 0

        try:
            source = FileFrameSource(str(source_path), target_fps=fps)
            with source:
                for frame in source.frames():
                    self._validate_frame_dimensions(frame.width, frame.height)
                    wall_time = wall_start + datetime.timedelta(seconds=frame.timestamp_s)
                    tracked = self._tracker.detect(frame)
                    new_records = capture.process_frame(frame, tracked, wall_time)
                    self._last_timestamp_s = frame.timestamp_s
                    total_frames += 1
                    self._persist_records(new_records, persisted_event_ids)

            flushed_records = capture.flush(self._final_timestamp_s())
            self._persist_records(flushed_records, persisted_event_ids)

        except Exception as exc:
            error = str(exc)
            try:
                flushed_records = capture.flush(self._final_timestamp_s())
                self._persist_records(flushed_records, persisted_event_ids)
            except Exception as flush_exc:
                error = (
                    f"{error}; additionally failed to flush/persist evidence: "
                    f"{flush_exc}"
                )
            return ClipResult(
                source_path=str(source_path),
                frames_processed=total_frames,
                events_captured=len(persisted_event_ids),
                error=error,
            )
        finally:
            self._active_capture = None
            self._last_timestamp_s = None

        return ClipResult(
            source_path=str(source_path),
            frames_processed=total_frames,
            events_captured=len(persisted_event_ids),
        )

    def _persist_records(self, records, persisted_event_ids: set[str]) -> None:
        for record in records:
            if self._store.save_event(record):
                persisted_event_ids.add(record.event_id)

    def _final_timestamp_s(self) -> float:
        return self._last_timestamp_s if self._last_timestamp_s is not None else 0.0

    def _validate_frame_dimensions(self, width: int, height: int) -> None:
        if width != self._profile.frame_width or height != self._profile.frame_height:
            raise ValueError(
                "Post-ingestion frame resolution mismatch: "
                f"expected {self._profile.frame_width}x{self._profile.frame_height}, "
                f"got {width}x{height}"
            )

    # ------------------------------------------------------------------
    # Cleanup
    # ------------------------------------------------------------------

    def close(self) -> None:
        """Close the DB connection.  Call when done with all clips."""
        self._store.close()

    # ------------------------------------------------------------------
    # Signal handler
    # ------------------------------------------------------------------

    def _handle_signal(self, signum: int, frame: object) -> None:
        """Flush any in-flight evidence and close the store before exiting."""
        if self._active_capture is not None:
            try:
                records = self._active_capture.flush(self._final_timestamp_s())
                self._persist_records(records, set())
            except Exception:
                pass
        self._store.close()
        raise SystemExit(0)
```

- Update `src/warehouse_vpc/agent/__init__.py`:
```python
from warehouse_vpc.agent.agent import ClipResult, SiteAgent

__all__ = ["ClipResult", "SiteAgent"]
```

**Acceptance:** `uv run python -c "from warehouse_vpc.agent.agent import SiteAgent, ClipResult; print('ok')"` prints `ok`.

---

### L9-02 — Build the agent CLI

**Goal:** A script that accepts a clips directory (or single file) and runs `SiteAgent` over every matching file, printing a per-clip row and an aggregate summary.

**Actions:**
- Create `scripts/agent.py`:

```python
#!/usr/bin/env python
"""L9-02: Site agent CLI — processes one or more clips unattended.

Loads configuration once, then runs the full Layers 2–8 pipeline over
every .mp4 file in the given directory (or a single file) and saves
events to warehouse.db.

Usage:
    # Process a single clip
    .venv/bin/python scripts/agent.py --clips data/clips/sample.mp4

    # Process all clips in a directory
    .venv/bin/python scripts/agent.py --clips data/clips/

    # Specify a different DB path
    .venv/bin/python scripts/agent.py --clips data/clips/ --db data/warehouse.db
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
PROFILE_CONFIG   = "config/cameras/sample_profile.json"
PROCEDURE_CONFIG = "config/templates/w_saf_004.json"
DEFAULT_DB       = "data/warehouse.db"

EVIDENCE_CONFIG = EvidenceConfig(
    pre_roll_s=5.0,
    post_roll_s=3.0,
    output_dir="data/events",
)


def _collect_clips(path: Path) -> list[Path]:
    """Return a sorted list of .mp4 files from a directory or a single file."""
    if path.is_file():
        return [path]
    if path.is_dir():
        clips = sorted(path.glob("*.mp4"))
        if not clips:
            print(f"No .mp4 files found in {path}")
            sys.exit(1)
        return clips
    print(f"Path not found: {path}")
    sys.exit(1)


def main() -> int:
    parser = argparse.ArgumentParser(description="Site agent — process clips unattended")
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
    print(f"  Clips   : {len(clips)}")
    print(f"  DB      : {args.db}")
    print(f"  Procedure: W-SAF-004 — person in forklift travel aisle")
    print()

    agent = SiteAgent.from_config(
        camera_config=CAMERA_CONFIG,
        detector_config=DETECTOR_CONFIG,
        profile_config=PROFILE_CONFIG,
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
                print(f"{result.frames_processed} frames  "
                      f"{result.events_captured} event(s)")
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
    if total_events > 0:
        print(f"  → Run: .venv/bin/python scripts/review.py --db {args.db} --reviewer <name>")
        print(f"  → Run: .venv/bin/python scripts/report.py --db {args.db}")
    print()

    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
```

**Acceptance:** `.venv/bin/python scripts/agent.py --clips data/clips/sample.mp4 --db data/warehouse.db` processes the clip, prints the per-clip row, and exits 0.

---

### L9-03 — Unit tests

**Goal:** Test `ClipResult` and the `SiteAgent` logic without running the model or touching the filesystem beyond a temp DB.

**Actions:**
- Create `tests/test_agent.py` covering:
  - `ClipResult.succeeded` is True when error is None
  - `ClipResult.succeeded` is False when error is set
  - `SiteAgent.run()` on a valid clip returns a `ClipResult` with succeeded=True and events_captured >= 0
  - `SiteAgent.run()` on a non-existent path returns a `ClipResult` with succeeded=False and a non-empty error
  - Events from a successful run appear in the DB (save_event called)
  - Finalized events are persisted before the source requests another frame
  - Records produced by a failure-time flush are persisted before return
  - `events_captured` counts only successfully inserted rows
  - Shutdown flushes with the most recently received frame timestamp
  - A frame whose post-ingestion dimensions differ from the profile fails before inference
  - Exact duplicate events are idempotent and event-ID conflicts are rejected
  - Stored events carry the registered profile ID/version/hash and schema version 2
- Tests that need a real clip use `data/clips/sample.mp4` and are marked `@pytest.mark.integration`.
- Pure unit tests (ClipResult model, error path) require no external files.

**Acceptance:** `uv run pytest tests/test_agent.py -v` exits 0 with all tests passing.

---

### L9-04 — End-to-end verification

**Goal:** Confirm the full v1 pipeline runs unattended over multiple clips and the entire chain — agent → review → report — produces correct output.

**Actions:**
1. Place at least one `.mp4` clip in `data/clips/` (already done — `sample.mp4`).
2. Run the agent over the clips directory:
   ```bash
   .venv/bin/python scripts/agent.py --clips data/clips/ --db data/warehouse.db
   ```
   Expected: per-clip rows printed, aggregate summary shown, exit 0.
3. Review the events:
   ```bash
   .venv/bin/python scripts/review.py --db data/warehouse.db --reviewer dev
   ```
   Label at least one event.
4. Run the report:
   ```bash
   .venv/bin/python scripts/report.py --db data/warehouse.db
   ```
   Expected: non-zero event count, non-None precision, no ESTIMATED section.
5. Confirm the three-command workflow completes without errors.

**Acceptance:** All three commands exit 0; report shows at least one reviewed event with valid precision.

---

## 6. Artifact produced

A `SiteAgent` that processes a directory of clips unattended, saves all events to `warehouse.db`, and hands off to the existing review and reporting CLIs. This is the v1 prototype's final component — the process that makes the pipeline operable without manual per-clip invocation.

---

## 7. Verification checklist

- [ ] `uv run python -c "from warehouse_vpc.agent.agent import SiteAgent, ClipResult; print('ok')"` — passes
- [ ] `uv run pytest tests/test_agent.py -v` — all tests pass, exit 0
- [ ] `uv run pytest tests/ -v` — full suite green (no regressions)
- [ ] `.venv/bin/python scripts/agent.py --clips data/clips/sample.mp4` — processes clip, exits 0
- [ ] `.venv/bin/python scripts/agent.py --clips data/clips/` — processes all clips in directory
- [ ] A non-existent clip path produces `FAILED — ...` row, not an unhandled exception
- [ ] Ctrl+C mid-clip: flush uses the last processed frame timestamp and persists returned records
- [ ] A late decode failure preserves already-finalized and failure-flushed events in the DB
- [ ] A frame/profile resolution mismatch fails before inference with expected and actual dimensions
- [ ] Re-running the agent on the same clips does not duplicate events in the DB
- [ ] `scripts/review.py` and `scripts/report.py` work correctly on the DB produced by the agent

---

## 8. Definition of done

Layer 9 is complete when:
1. `SiteAgent.from_config()` loads all pipeline components once and returns a ready agent.
2. `SiteAgent.run(path)` processes a clip end-to-end and returns a `ClipResult`.
3. A failed clip logs an error and continues — it does not abort the batch.
4. `SIGINT` and `SIGTERM` flush in-flight evidence before exiting.
5. Re-running on the same clips is idempotent.
6. All unit tests pass.
7. The three-command end-to-end verification in L9-04 completes without errors.
8. v1 definition of done point 1 is satisfied: "A recorded clip runs through the full pipeline unattended."
