# Layer 9 — Site Agent Skeleton

**Parent plan:** [`00_V1_BUILD_PLAN.md`](00_V1_BUILD_PLAN.md)
**Version:** 0.3
**Date:** 2026-08-09
**Status:** Implemented; Phase 0 audit verified
**Spec refs:** NFR-040 (persistent site-agent process), NFR-048 (agent must continue processing after recoverable errors)

---

> **Phase 0 lifecycle amendment (2026-08-07):** The agent now persists the
> `OPEN / CAPTURING` activation and every later transition immediately. Normal
> uploaded-video EOF, source failure, and signal shutdown pass distinct flush
> reasons. The ring buffer is sized from pre-roll, qualification, and the bounded
> ten-second post-activation policy rather than cooldown or expected dwell.
> Older `post_roll_s` snippets below are superseded by
> `post_resolution_s=2.0` and `max_post_activation_s=10.0`.
> For uploads, the agent now hashes immutable file content once before decoding,
> creates a unique processing-run ID, and passes both into Layer 6. This one-pass
> upload cost does not apply to a future RTSP stream, which receives a stream
> session ID instead. Source identity enables later deduplication but does not
> yet make a rerun customer-idempotent.
> Once during startup, before accepting any clip, the agent now runs evidence
> recovery, persists every pending snapshot, and acknowledges each exact SQLite
> commit. Recovery does not require a new source, create an upload identity, or
> acquire a synthetic observation lease. Per-run
> filesystem leases prevent concurrent agents from recovering one another's
> live packages. A quarantined package or interrupted clip is surfaced in the
> failed `ClipResult` after all recoverable records have been saved.
>
> The Layer 9 audit also made four orchestration contracts explicit:
>
> 1. The loaded YOLO model is reused, but ByteTrack state resets before every
>    independent uploaded clip. For future RTSP input, tracker and evaluator
>    state persist only while one camera stream is continuous. Both reset after
>    disconnect/reconnect, camera replacement, resolution/session change, or
>    another stream-session boundary; continuity is never inferred across the
>    gap.
> 2. Every upload requires a trusted, timezone-aware occurrence time for frame
>    zero. Processing time is not an allowed fallback because it can change
>    schedule evaluation when the same upload is processed later.
> 3. CLI signal handlers only request shutdown. The frame loop reaches a safe
>    boundary, flushes and persists using the last processed timestamp, and
>    reports a fatal non-zero result if that work fails.
> 4. Bad individual sources are recoverable clip failures. Inference, evidence,
>    recovery, tracker-reset, and database failures are agent-fatal and stop the
>    batch, because continuing would claim healthy processing without a healthy
>    operational core.
>
> Three further Phase 0 corrections keep that recorded-upload boundary honest
> without implementing later product scope. `RecordedUploadJob` now binds every
> asset to its asserted camera and occurrence time; the agent rejects a camera
> that does not match its loaded immutable profile before hashing or inference.
> The Phase 0 agent rejects RTSP source configuration and any procedure mode
> other than `SHADOW`. Future RTSP support enters through a separate continuous
> stream-session contract, not by weakening the upload contract.
> Startup failures from configuration, model/device loading, database setup, or
> evidence recovery are caught at the CLI boundary, reported as a concise
> `FATAL` message, and return exit code 2 without an unhandled traceback.
>
> **Current Layer 9 verification:** 30 focused non-integration tests passed;
> the complete non-integration suite passed with 266 tests; and all three agent
> integration tests passed on real MPS. The real consecutive-upload test proved
> that populated ByteTrack frame/tracked/lost/removed state is empty at the next
> upload boundary without reloading the model. The public CLI processed
> `sample.mp4` as 91 frames and one event, rejected a mismatched camera before
> inference with exit 1, and reported a mixed valid/dimension-mismatched
> directory as partial success with exit 1. Ruff and diff validation passed.
>
> Final public-path verification used isolated output under
> `/private/tmp/warehouse-vpc-l9-closeout.T01iDS`. A real `SIGINT` stopped the
> agent after 81 frames with exit 0 and persisted one
> `OBSERVATION_LOST / SHUTDOWN` event plus its truncated clip. A real `SIGTERM`
> stopped a repeated approved sample after 417 frames with exit 0, preserving
> four already-resolved events and finalizing the fifth as
> `OBSERVATION_LOST / SHUTDOWN`; no partial or pending files remained. A
> fast-start sample truncated from 451 to 248 decodable native frames failed
> descriptively with exit 1 after 50 emitted frames and preserved one
> `OBSERVATION_LOST / SOURCE_FAILURE` event and clip. Finally, the normal sample
> produced 91 frames and one event; interactive review stored one `CORRECT`
> label, and reporting showed one judged event at 100% precision with explicit
> truncation and observation-loss warnings.


## 1. Purpose

Layers 2–8 are fully functional but are wired together only by `scripts/evidence_test.py`, which processes one hardcoded clip per run. A human has to invoke it manually for each source, and the tracker, evaluator, ring buffer, and capture objects are rebuilt from scratch every time.

Layer 9 replaces that with a **`SiteAgent`** — a single persistent object that loads all configuration once, then processes any number of source clips sequentially and unattended. Given a directory of clips, it loops through them, runs each through the full Layers 2–8 pipeline, saves events to `warehouse.db`, and prints a per-clip and aggregate summary on completion.

This is the last functional layer of v1. When it passes, the v1 definition of done (§8 of `00_V1_BUILD_PLAN.md`) is satisfied in full:

> "A recorded clip runs through the full pipeline **unattended**."

---

## 2. Outcome / artifact

- A `SiteAgent` class (`src/warehouse_vpc/agent/agent.py`) that encapsulates all
  pipeline setup and exposes `run_upload(RecordedUploadJob(...))`.
- A `scripts/agent.py` CLI that accepts `--clips`, `--db`, and explicit source
  occurrence time, processes every matching file, and prints a summary.
- Every activation and lifecycle advance is persisted immediately; EOF,
  failure-time, and shutdown advances are also persisted.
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

**Why model weights are reused while tracker state is not.**
The YOLO model takes ~0.5–2 s to load. `SiteAgent` loads its weights once and
reuses that model allocation, but calls `YoloTracker.reset()` before every
independent upload so ByteTrack IDs and motion history cannot leak between
unrelated recordings. The evaluator, ring buffer, evidence capture, and source
time state are also new per upload. With future RTSP input, these temporal
objects instead live for one uninterrupted camera stream and reset together at
disconnect/reconnect, camera replacement, resolution/session change, or any
other boundary that invalidates continuity.

**Why the evaluator and ring buffer are reset between clips.**
Each clip is an independent evidence run. An open event from clip A must not carry over into clip B — that would produce a spurious dwell spanning two unrelated recordings with nonsensical timestamps. `ProcedureEvaluator.reset()` clears all accumulated state; a new `FrameRingBuffer` is constructed per clip.

**Why occurrence time is required rather than defaulted.**
In v1 every clip is a recording. Schedule admission must use when the recording
happened, not when inference happened to run. A single-file CLI run therefore
requires `--camera-id` and `--wall-start` with an ISO-8601 timezone offset.
Directory runs require `--upload-manifest`; every exact filename maps to an
object containing `camera_id` and a timezone-aware `wall_start`. Missing, extra,
naive, malformed, or wrongly bound entries fail before inference. Future RTSP
frames derive camera/session identity and occurrence time from the continuous
stream-session contract rather than this upload-only interface.

**Why there is no agent-level timezone.** An upload's timezone-aware occurrence
timestamp identifies its absolute instant, and the location profile's schedule
timezone controls local calendar evaluation. A separate `wall_tz` setting would
duplicate those authorities and could make the same event evaluate differently
depending on agent configuration. Future RTSP sessions likewise provide
timestamped instants; facility-local interpretation remains profile-owned.

**Why camera identity is part of the upload job.** Dimensions cannot prove which
camera produced a recording. A same-resolution clip from another camera could
otherwise be evaluated against the wrong zones and saved under the wrong camera.
One Phase 0 `SiteAgent` owns one immutable profile/procedure bundle, so every job
must assert the matching camera. The exact profile ID, version, and hash are then
carried automatically into evidence. A later cloud job dispatcher can select
the correct agent bundle using the same camera identity without changing the
recorded-upload contract.

The Phase 0 directory manifest shape is deliberately small:

```json
{
  "sample.mp4": {
    "camera_id": "sample",
    "wall_start": "2026-08-03T09:00:00-04:00"
  }
}
```

The manifest is trusted operator input for recorded uploads. It enables the
camera/profile consistency check but does not claim to infer camera provenance
from pixels.

For Layer 9 recorded uploads, `IngestionConfig.source_type` and `target_fps` are
ingestion policy, while `RecordedUploadJob.source_path` is the specific asset to
process. The config's `location` field remains the default source used by the
lower-layer standalone scripts; Layer 9 deliberately does not treat that one
fixture path as upload provenance. Future RTSP connection details belong to the
separate camera stream-session configuration and credential flow described in
the roadmap.

**Why evidence uses effective rather than requested FPS.** Recorded-file
sampling uses an integer frame stride, so the actual emitted cadence can differ
from `target_fps` (for example, 12 FPS sampled with stride 2 emits 6 FPS even
when 5 FPS was requested). Layer 9 opens the source first, then uses its
`effective_fps` to size the evidence ring and encode review clips. Frame
timestamps remain authoritative for rule timing. This does not change which
frames are selected and does not define future RTSP behavior; live streams need
timestamp-driven buffering because their cadence can fluctuate.

**Why clips are processed sequentially, not in parallel.**
The model uses the MPS backend (Apple Silicon GPU). Running two inference passes simultaneously on the same device creates scheduling contention and produces slower, less predictable throughput than sequential processing. Sequential also makes the progress output clean and deterministic. Parallel processing is a Milestone 2 concern.

**Why source failures and operational-core failures differ.**
A missing, corrupt, truncated, unsupported, or dimension-mismatched upload is a
recoverable `ClipResult` failure: available evidence is flushed and persisted,
then the batch may try the next independent upload. Invalid configuration and
failures in tracker reset, inference, evidence processing/recovery, or database
persistence are agent-fatal. The CLI stops the batch and exits 2 rather than
silently treating later clips as safely processed. A batch containing only
recoverable clip failures exits 1; complete success or a safely completed
operator-requested shutdown exits 0.

**Why lifecycle snapshots are persisted immediately.**
Holding an event until exit or EOF can orphan a long-running live-camera occurrence. `SiteAgent` calls `ReviewStore.save_event()` for the activation and each forward lifecycle advance as soon as Layer 6 returns it. A failure-time flush is persisted before the failed `ClipResult` is returned, and `events_captured` counts unique event rows rather than transition count.

**Why recovery runs once at startup.** A process can stop between publishing
evidence files and committing their matching SQLite snapshot. Layer 6 retains
transition and database-pending journals; `EvidenceRecovery` reconciles them
after the store opens and before any new upload is accepted. It runs even when
no upload arrives and scans the evidence root once rather than once per clip.
The agent removes a pending marker only after the exact snapshot commits.

**Why frame dimensions are checked on every frame.**
Zone polygons use the location profile's post-ingestion pixel coordinate space. Evaluating a frame with any other dimensions silently moves the effective zone. The check occurs before inference on every emitted frame so a bad upload—and, later, an RTSP resolution change after reconnect—fails with the expected and actual dimensions instead of producing incorrect events.

**Why `SIGTERM` is handled the same as `SIGINT`.**
Both signals request cooperative shutdown; the signal handler itself performs
no database or evidence I/O. The normal frame loop observes the flag at a safe
boundary, flushes with `SHUTDOWN` at the last successfully processed timestamp,
persists every returned snapshot, and only then closes resources. A flush or
persistence error becomes `AgentFatalError` and CLI exit 2 instead of being
swallowed by an unconditional signal exit.

**Why `ClipResult` is a dataclass, not just a print statement.**
Layer 8's `Reporter` already queries the DB. `ClipResult` is the per-run view that the agent itself maintains — events captured per clip, whether the clip succeeded or failed, how many frames it processed. This is also what makes the agent testable: tests can assert on `ClipResult` fields without reading the DB or parsing stdout.

---

## 5. Historical build steps

> The embedded snippets below record the original Layer 9 construction plan;
> they are not the current API contract. The Phase 0 amendments and production
> files named above are authoritative. In particular, current code requires
> an explicit camera-bound `RecordedUploadJob`, performs recovery once at
> startup, resets tracker state per upload, enforces `SHADOW`, uses cooperative
> signal shutdown, and distinguishes recoverable source failures from fatal
> agent failures.

### L9-01 — Define ClipResult and SiteAgent

**Goal:** A typed result model for per-clip outcomes and a `SiteAgent` class that loads config once and processes one clip per `run()` call.

**Actions:**
- Create `src/warehouse_vpc/agent/agent.py`:

```python
"""Layer 9 — Site agent skeleton.

SiteAgent loads all pipeline configuration and model weights once. Each
recorded upload receives fresh tracker, evaluator, ring-buffer, evidence,
and source-time state so independent observations cannot bleed together.

ClipResult is the per-clip output: frame count, event count, and any
error that prevented completion.
"""
from __future__ import annotations

import datetime
import math
import signal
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
        result = agent.run_upload(
            RecordedUploadJob(
                source_path=Path("data/clips/sample.mp4"),
                camera_id="sample",
                wall_start=datetime.datetime.fromisoformat(
                    "2026-08-03T09:00:00-04:00"
                ),
            )
        )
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
    ) -> None:
        self._cam_config = cam_config
        self._det_config = det_config
        self._profile = profile
        self._procedure = procedure
        self._evidence_config = evidence_config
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

        # Active state — used by cooperative shutdown at a safe loop boundary.
        self._active_capture: EvidenceCapture | None = None
        self._last_timestamp_s: float | None = None
        self._shutdown_requested = False
        self._shutdown_signal: int | None = None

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
        )

    # ------------------------------------------------------------------
    # Main run loop
    # ------------------------------------------------------------------

    def run(
        self,
        source_path: str | Path,
        *,
        wall_start: datetime.datetime,
    ) -> ClipResult:
        """Process one clip end-to-end.

        Args:
            source_path:  Path to the .mp4 (or any OpenCV-readable) clip.
            wall_start:   Trusted, timezone-aware occurrence time for frame 0.

        Returns:
            ClipResult with frame count, event count, and any error.
        """
        from warehouse_vpc.ingestion import FileFrameSource

        source_path = Path(source_path)
        if wall_start.tzinfo is None or wall_start.utcoffset() is None:
            raise ValueError("wall_start must be timezone-aware")
        self._tracker.reset()

        fps = self._cam_config.target_fps or 5.0

        # Per-clip objects — reset between runs to prevent state bleed.
        buffer_seconds = (
            self._evidence_config.pre_roll_s
            + self._procedure.timing.min_duration_s
            + self._evidence_config.max_post_activation_s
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
    # Cooperative signal request
    # ------------------------------------------------------------------

    def request_shutdown(self, signum: int) -> None:
        """Request shutdown; the frame loop performs flush/persist safely."""
        self._shutdown_requested = True
        self._shutdown_signal = signum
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
    .venv/bin/python scripts/agent.py --clips data/clips/sample.mp4 \
        --camera-id sample --wall-start 2026-08-03T09:00:00-04:00

    # Process all clips in a directory
    .venv/bin/python scripts/agent.py --clips data/clips/ \
        --upload-manifest <manifest.json>

    # Specify a different DB path
    .venv/bin/python scripts/agent.py --clips data/clips/ \
        --upload-manifest <manifest.json> --db data/warehouse.db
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
    post_resolution_s=2.0,
    max_post_activation_s=10.0,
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
            result = agent.run_upload(upload_jobs[clip])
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

**Current acceptance:** `.venv/bin/python scripts/agent.py --clips
data/clips/sample.mp4 --camera-id sample
--wall-start 2026-08-03T09:00:00-04:00 --db
data/warehouse.db` processes the clip, prints the per-clip row, and exits 0.

---

### L9-03 — Unit tests

**Goal:** Test `ClipResult` and the `SiteAgent` logic without running the model or touching the filesystem beyond a temp DB.

**Actions:**
- Create `tests/test_agent.py` covering:
  - `ClipResult.succeeded` is True when error is None
  - `ClipResult.succeeded` is False when error is set
  - `SiteAgent.run_upload()` on a valid camera-bound job returns a `ClipResult`
    with succeeded=True and events_captured >= 0
  - `SiteAgent.run_upload()` on a non-existent path returns a `ClipResult` with
    succeeded=False and a non-empty error
  - Events from a successful run appear in the DB (save_event called)
  - Finalized events are persisted before the source requests another frame
  - Records produced by a failure-time flush are persisted before return
  - `events_captured` counts only successfully inserted rows
  - Shutdown flushes with the most recently received frame timestamp
  - A frame whose post-ingestion dimensions differ from the profile fails before inference
  - Exact duplicate events are idempotent and event-ID conflicts are rejected
  - Stored events carry the registered profile ID/version/hash and current
    event schema version 5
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
   .venv/bin/python scripts/agent.py --clips data/clips/ \
       --upload-manifest <manifest.json> --db data/warehouse.db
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

- [x] `uv run python -c "from warehouse_vpc.agent.agent import SiteAgent, ClipResult; print('ok')"` — passes
- [x] `uv run pytest tests/test_agent.py -v` — all tests pass, exit 0
- [x] `uv run pytest tests/ -v` — full suite green (no regressions)
- [x] `.venv/bin/python scripts/agent.py --clips data/clips/sample.mp4
  --camera-id sample --wall-start 2026-08-03T09:00:00-04:00` — processes one
  camera-bound clip, exits 0
- [x] `.venv/bin/python scripts/agent.py --clips data/clips/
  --upload-manifest <manifest.json>` — processes every exactly mapped and
  camera-bound clip
- [x] A non-existent clip path produces `FAILED — ...` row, not an unhandled exception
- [x] Ctrl+C mid-clip: flush uses the last processed frame timestamp and persists returned records
- [x] A late decode failure preserves already-finalized and failure-flushed events in the DB
- [x] A frame/profile resolution mismatch fails before inference with expected and actual dimensions
- [x] Processing two uploads on one agent resets ByteTrack state before each
- [x] Missing or timezone-naive occurrence time fails before inference
- [x] `scripts/review.py` and `scripts/report.py` work correctly on the DB produced by the agent

---

## 8. Definition of done

Layer 9 is complete when:
1. `SiteAgent.from_config()` loads all pipeline components once and returns a ready agent.
2. `SiteAgent.run_upload(RecordedUploadJob(...))` validates camera and occurrence
   identity, processes a clip end-to-end, and returns a `ClipResult`.
3. Every upload begins with fresh tracker, evaluator, ring-buffer, evidence, and
   source-time state while retaining the already-loaded model weights.
4. A recoverable bad-source result may continue the batch; an operational-core
   failure stops it with a fatal result.
5. `SIGINT` and `SIGTERM` cooperatively flush and persist in-flight evidence;
   failure to do so is fatal rather than swallowed.
6. Evidence recovery runs once during startup without requiring a new upload.
7. Phase 0 rejects RTSP configuration and non-`SHADOW` procedures explicitly.
8. All unit and real-MPS integration tests pass.
9. The three-command end-to-end verification in L9-04 completes without errors.
10. v1 definition of done point 1 is satisfied: "A recorded clip runs through
   the full pipeline unattended."
