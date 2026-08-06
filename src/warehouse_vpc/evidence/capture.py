"""EvidenceCapture — stateful orchestrator for the evidence pipeline.

Sits between the VPD evaluator (Layer 5) and the file system.
On every frame it:
  1. Pushes the frame into the ring buffer (always — pre-roll depends on this).
  2. Asks the evaluator to process detections → CandidateEvent objects.
  3. Opens a new _OpenEvent for each VIOLATED track not already tracked.
     Re-fires from cooldown are silently collapsed (GAP-L5-01 fix).
  4. Detects exits: any open event whose track_id is no longer in the
     evaluator's active_track_ids() set has left the zone.
  5. Accumulates post-roll frames for exited events.
  6. Finalises events whose post-roll window has expired → EvidenceRecord.

flush() must be called at end-of-stream to close events that have not
exited cleanly (track disappeared without a detected exit).

Ring buffer sizing note:
  The ring buffer must be large enough to retain the full pre-roll + dwell
  window at finalisation time.  A buffer of
    ceil((pre_roll_s + expected_max_dwell + post_roll_s) × fps)
  frames guarantees full capture.  The default 50-frame buffer covers
  10 s at 5 fps — adequate for short violations; pre-roll is silently
  truncated for longer dwells (accepted limitation).

Thread safety: NOT thread-safe.  One instance per pipeline thread.
"""
from __future__ import annotations

import dataclasses
import datetime
import json
from dataclasses import dataclass, field
from pathlib import Path

import cv2

from warehouse_vpc.common.types import Frame, TrackedDetection
from warehouse_vpc.evidence.clip_writer import write_clip
from warehouse_vpc.evidence.model import EvidenceConfig, EvidenceRecord
from warehouse_vpc.evidence.renderer import render_frame
from warehouse_vpc.evidence.ring_buffer import FrameRingBuffer
from warehouse_vpc.vpd.evaluator import ProcedureEvaluator


@dataclass
class _OpenEvent:
    """In-flight violation event awaiting exit + post-roll completion.

    Fields are populated at the moment the VIOLATED CandidateEvent first fires
    and are never mutated thereafter (except exit_timestamp_s and
    post_roll_frames which evolve as the track exits and post-roll accumulates).
    """
    candidate_event: object                 # CandidateEvent (typed as object to avoid circular import issues in tests)
    entry_timestamp_s: float                # copied from CandidateEvent — never re-read from evaluator
    violation_timestamp_s: float            # when min_duration threshold was crossed
    wall_time_violation: str                # ISO-8601 string for the EvidenceRecord
    wall_time_dt: datetime.datetime         # original datetime for folder-name formatting
    violation_frame: Frame                  # frame at violation time → overlay still
    violation_detections: list[TrackedDetection]  # detections on violation frame
    exit_timestamp_s: float | None = None
    post_roll_frames: list[tuple[Frame, list[TrackedDetection]]] = field(
        default_factory=list
    )


class EvidenceCapture:
    """Orchestrates ring buffer, evaluator, clip writer, and JSON records.

    One EvidenceRecord is produced per violation dwell regardless of how many
    VIOLATED signals the evaluator fires (cooldown re-fires are collapsed).

    Usage:
        capture = EvidenceCapture(config, evaluator, ring_buffer, fps=5.0)
        for frame, detections, wall_time in stream:
            records = capture.process_frame(frame, detections, wall_time)
            for r in records:
                ...  # handle finalised evidence
        final_records = capture.flush(final_timestamp_s)
    """

    def __init__(
        self,
        config: EvidenceConfig,
        evaluator: ProcedureEvaluator,
        ring_buffer: FrameRingBuffer,
        fps: float,
    ) -> None:
        """Initialise EvidenceCapture.

        Args:
            config:       Loaded EvidenceConfig (pre/post roll, output dir).
            evaluator:    Fully-constructed ProcedureEvaluator for this stream.
            ring_buffer:  Pre-created FrameRingBuffer.  Caller controls sizing.
            fps:          Source frame rate written into the MP4 container.

        The zone and profile identity are taken from ``evaluator``. This keeps
        the evidence trace inseparable from the exact configuration evaluated.
        """
        self._config = config
        self._evaluator = evaluator
        self._profile = evaluator.location_profile
        self._zone = evaluator.zone
        self._ring_buffer = ring_buffer
        self._fps = fps
        self._camera_id = self._profile.camera_id
        self._open_events: dict[int, _OpenEvent] = {}

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def process_frame(
        self,
        frame: Frame,
        detections: list[TrackedDetection],
        wall_time: datetime.datetime,
    ) -> list[EvidenceRecord]:
        """Process one frame and return any EvidenceRecords finalised this frame.

        Args:
            frame:       Current Frame (index + timestamp_s + image).
            detections:  TrackedDetection objects produced by the tracker for
                         this frame.
            wall_time:   Real-world datetime for this frame.  Used for the
                         violation wall-clock timestamp and folder naming.

        Returns:
            A (usually empty) list of EvidenceRecord objects for events whose
            post-roll window expired this frame.
        """
        # Step 1 — always push to ring buffer first (pre-roll depends on this).
        self._ring_buffer.push(frame, detections)

        # Step 2 — ask the evaluator to process detections.
        events = self._evaluator.evaluate(detections, frame.timestamp_s, wall_time)

        # Step 3 — open new _OpenEvent for VIOLATED tracks not already tracked.
        wall_time_iso = wall_time.isoformat()
        for ev in events:
            if ev.track_id not in self._open_events:
                self._open_events[ev.track_id] = _OpenEvent(
                    candidate_event=ev,
                    entry_timestamp_s=ev.entry_timestamp_s,
                    violation_timestamp_s=ev.violation_timestamp_s,
                    wall_time_violation=wall_time_iso,
                    wall_time_dt=wall_time,
                    violation_frame=frame,
                    violation_detections=list(detections),
                )

        # Step 4 — detect exits: track gone from evaluator's active set.
        active_ids = self._evaluator.active_track_ids()
        for track_id, open_ev in self._open_events.items():
            if open_ev.exit_timestamp_s is None and track_id not in active_ids:
                open_ev.exit_timestamp_s = frame.timestamp_s

        # Step 5 — accumulate post-roll frames (strictly after exit timestamp).
        for open_ev in self._open_events.values():
            if (
                open_ev.exit_timestamp_s is not None
                and frame.timestamp_s > open_ev.exit_timestamp_s
            ):
                open_ev.post_roll_frames.append((frame, list(detections)))

        # Step 6 — finalise events whose post-roll window has expired.
        ready = [
            tid for tid, open_ev in self._open_events.items()
            if open_ev.exit_timestamp_s is not None
            and frame.timestamp_s >= open_ev.exit_timestamp_s + self._config.post_roll_s
        ]
        records: list[EvidenceRecord] = []
        for tid in ready:
            open_ev = self._open_events.pop(tid)
            record = self._finalise(open_ev)
            if record is not None:
                records.append(record)

        return records

    def flush(self, final_timestamp_s: float) -> list[EvidenceRecord]:
        """Close all open events and write evidence.

        Call at end-of-stream (EOF or camera disconnect) to prevent silent
        evidence loss for events that have not yet received an exit signal.
        Tracks that were still in the zone at EOF are given
        exit_timestamp_s = final_timestamp_s.

        Args:
            final_timestamp_s: Timestamp of the last processed frame.

        Returns:
            EvidenceRecord objects for all events that were still open.
        """
        for open_ev in self._open_events.values():
            if open_ev.exit_timestamp_s is None:
                open_ev.exit_timestamp_s = final_timestamp_s

        records: list[EvidenceRecord] = []
        for open_ev in list(self._open_events.values()):
            record = self._finalise(open_ev)
            if record is not None:
                records.append(record)
        self._open_events.clear()
        return records

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _finalise(self, ev: _OpenEvent) -> EvidenceRecord | None:
        """Write clip, overlay still, JSON record; return EvidenceRecord.

        Returns None (and skips all I/O) if no frames are available — this
        can happen at the very start of a stream before the ring buffer fills.
        """
        # Assemble clip frames:
        #   pre + body: ring buffer frames from pre-roll start up to (and
        #               including) exit_timestamp_s — these are already
        #               compressed and will be decoded on demand.
        #   post-roll:  accumulated explicitly in ev.post_roll_frames, which
        #               contains only frames AFTER exit_timestamp_s (no overlap
        #               with the ring buffer slice).
        exit_ts: float = ev.exit_timestamp_s  # type: ignore[assignment]  # guaranteed set
        pre_roll_start = max(0.0, ev.entry_timestamp_s - self._config.pre_roll_s)

        pre_and_body = [
            (f, d)
            for f, d in self._ring_buffer.frames_since(pre_roll_start)
            if f.timestamp_s <= exit_ts
        ]
        clip_frames = pre_and_body + ev.post_roll_frames

        if not clip_frames:
            # Ring buffer was empty and no post-roll accumulated — skip.
            return None

        # Build output paths.
        folder = _format_folder(ev.wall_time_dt, ev.candidate_event.track_id)
        event_dir = (
            Path(self._config.output_dir)
            / ev.candidate_event.procedure_id
            / folder
        )
        event_dir.mkdir(parents=True, exist_ok=True)

        clip_path = event_dir / "clip.mp4"
        overlay_path = event_dir / "overlay.jpg"
        profile_snapshot_path = event_dir / "location_profile.json"
        record_path = event_dir / "record.json"

        # Preserve the exact immutable profile used to evaluate this event.
        profile_snapshot_path.write_text(
            self._profile.snapshot_json(),
            encoding="utf-8",
        )

        # Write annotated MP4 clip.
        write_clip(
            frames=clip_frames,
            output_path=str(clip_path),
            fps=self._fps,
            zone=self._zone,
            violating_track_id=ev.candidate_event.track_id,
            entry_timestamp_s=ev.entry_timestamp_s,
        )

        # Write overlay still — the violation frame annotated.
        elapsed_s = ev.violation_timestamp_s - ev.entry_timestamp_s
        overlay_img = render_frame(
            image=ev.violation_frame.image,
            zone=self._zone,
            detections=ev.violation_detections,
            violating_track_id=ev.candidate_event.track_id,
            elapsed_s=elapsed_s,
        )
        cv2.imwrite(str(overlay_path), overlay_img)

        # Build EvidenceRecord.
        dwell_s = round(exit_ts - ev.entry_timestamp_s, 6)
        created_at = datetime.datetime.now(datetime.UTC).isoformat()
        event_id = (
            f"{ev.candidate_event.procedure_id}"
            f"_pv{ev.candidate_event.procedure_version}"
            f"_{ev.candidate_event.location_profile_id}"
            f"_lv{ev.candidate_event.location_profile_version}"
            f"_{ev.candidate_event.location_profile_hash[:12]}"
            f"_{ev.candidate_event.track_id}"
            f"_{ev.entry_timestamp_s:.3f}"
        )
        record = EvidenceRecord(
            event_id=event_id,
            camera_id=self._camera_id,
            procedure_id=ev.candidate_event.procedure_id,
            procedure_version=ev.candidate_event.procedure_version,
            location_profile_id=ev.candidate_event.location_profile_id,
            location_profile_version=ev.candidate_event.location_profile_version,
            location_profile_hash=ev.candidate_event.location_profile_hash,
            template_id=ev.candidate_event.template_id,
            mode=ev.candidate_event.mode,
            outcome=ev.candidate_event.outcome,
            track_id=ev.candidate_event.track_id,
            zone_id=ev.candidate_event.zone_id,
            entity_category=ev.candidate_event.entity_category,
            rule_text=ev.candidate_event.rule_text,
            severity=ev.candidate_event.severity,
            entry_timestamp_s=ev.entry_timestamp_s,
            violation_timestamp_s=ev.violation_timestamp_s,
            exit_timestamp_s=exit_ts,
            dwell_s=dwell_s,
            wall_time_violation=ev.wall_time_violation,
            created_at=created_at,
            clip_path=str(clip_path),
            overlay_path=str(overlay_path),
            location_profile_snapshot_path=str(profile_snapshot_path),
        )

        # Serialise record to JSON. Convert Enum fields to their string values.
        record_dict = dataclasses.asdict(record)
        record_dict["mode"] = record.mode.value
        record_dict["outcome"] = record.outcome.value
        record_path.write_text(json.dumps(record_dict, indent=2))

        return record


def _format_folder(wall_time: datetime.datetime, track_id: int) -> str:
    """Format event folder name as YYYYMMDD_HHMMSS_mmm_{track_id}.

    Millisecond precision prevents collisions when two events for the
    same procedure fire within the same second.
    """
    ms = wall_time.microsecond // 1000
    return wall_time.strftime(f"%Y%m%d_%H%M%S_{ms:03d}") + f"_{track_id}"
