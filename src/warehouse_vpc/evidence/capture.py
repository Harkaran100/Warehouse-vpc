"""Bounded single-clip capture with crash-safe lifecycle publication."""

from __future__ import annotations

import datetime
import json
import math
import uuid
from dataclasses import dataclass
from pathlib import Path

import cv2

from warehouse_vpc.common.types import Frame, TrackedDetection
from warehouse_vpc.evidence.atomic_io import (
    atomic_write_text,
    durable_unlink,
    durable_write_text,
    fsync_file,
    publish_directory,
    publish_file,
)
from warehouse_vpc.evidence.clip_writer import write_clip
from warehouse_vpc.evidence.identity import EvidenceIdentityContext, new_opaque_id
from warehouse_vpc.evidence.model import (
    CaptureEndReason,
    DwellStatus,
    EventStatus,
    EvidenceConfig,
    EvidenceEndReason,
    EvidenceRecord,
    EvidenceStatus,
    TerminationReason,
)
from warehouse_vpc.evidence.recovery import CLIP_NAME as _CLIP_NAME
from warehouse_vpc.evidence.recovery import CLIP_PARTIAL_NAME as _CLIP_PARTIAL_NAME
from warehouse_vpc.evidence.recovery import OVERLAY_NAME as _OVERLAY_NAME
from warehouse_vpc.evidence.recovery import PROCEDURE_NAME as _PROCEDURE_NAME
from warehouse_vpc.evidence.recovery import PROFILE_NAME as _PROFILE_NAME
from warehouse_vpc.evidence.recovery import RECORD_NAME as _RECORD_NAME
from warehouse_vpc.evidence.recovery import STORE_PENDING as _STORE_PENDING
from warehouse_vpc.evidence.recovery import (
    TRANSITION_PENDING as _TRANSITION_PENDING,
)
from warehouse_vpc.evidence.recovery import EvidenceRecovery
from warehouse_vpc.evidence.renderer import render_frame
from warehouse_vpc.evidence.ring_buffer import FrameRingBuffer
from warehouse_vpc.evidence.run_lease import RunLease
from warehouse_vpc.vpd.evaluator import ProcedureEvaluator
from warehouse_vpc.vpd.model import CandidateEvent


@dataclass
class _OpenEvent:
    """Lifecycle and artifact state retained until observation terminates."""

    candidate_event: CandidateEvent
    event_id: str
    occurrence_id: str
    entry_timestamp_s: float
    violation_timestamp_s: float
    observed_through_timestamp_s: float
    wall_time_violation: str
    violation_frame: Frame
    violation_detections: list[TrackedDetection]
    created_at: str
    event_dir: Path
    staging_dir: Path
    overlay_path: Path
    profile_snapshot_path: Path
    procedure_snapshot_path: Path
    record_path: Path
    event_status: EventStatus = EventStatus.OPEN
    event_status_timestamp_s: float | None = None
    termination_reason: TerminationReason | None = None
    evidence_status: EvidenceStatus = EvidenceStatus.CAPTURING
    evidence_end_reason: EvidenceEndReason | None = None
    clip_start_timestamp_s: float | None = None
    clip_end_timestamp_s: float | None = None
    clip_path: Path | None = None
    artifacts_initialized: bool = False


class EvidenceCapture:
    """Orchestrate evaluation, evidence files, lifecycle, and recovery journals."""

    def __init__(
        self,
        config: EvidenceConfig,
        evaluator: ProcedureEvaluator,
        ring_buffer: FrameRingBuffer,
        fps: float,
        identity: EvidenceIdentityContext,
    ) -> None:
        if not math.isfinite(fps) or fps <= 0:
            raise ValueError(f"fps must be finite and > 0, got {fps}")
        self._config = config
        self._evaluator = evaluator
        self._profile = evaluator.location_profile
        self._procedure = evaluator.procedure
        self._zone = evaluator.zone
        self._ring_buffer = ring_buffer
        self._fps = fps
        self._identity = identity
        self._camera_id = self._profile.camera_id
        self._output_root = Path(config.output_dir).expanduser().resolve()
        self._output_root.mkdir(parents=True, exist_ok=True)
        if not self._output_root.is_dir():
            raise ValueError(f"Evidence output root is not a directory: '{self._output_root}'")
        self._lease = RunLease(self._output_root, identity.processing_run_id)
        self._closed = False
        # A tracker ID owns only the currently observable occurrence. Once that
        # occurrence resolves, its remaining clip work moves to the event-ID
        # map so a rapid re-entry with the reused tracker ID can start a new
        # occurrence without overwriting or being collapsed into the first.
        self._active_events_by_track: dict[int, _OpenEvent] = {}
        self._pending_evidence_by_event: dict[str, _OpenEvent] = {}
        self._recovery_errors: list[str] = []

    @property
    def recovery_errors(self) -> tuple[str, ...]:
        """Operator-visible problems found during the latest recovery scan."""
        return tuple(self._recovery_errors)

    def process_frame(
        self,
        frame: Frame,
        detections: list[TrackedDetection],
        wall_time: datetime.datetime,
    ) -> list[EvidenceRecord]:
        """Process one frame and return every durable lifecycle advancement."""
        self._ring_buffer.push(frame, detections)
        candidate_events = self._evaluator.evaluate(
            detections,
            frame.timestamp_s,
            wall_time,
        )
        observations = self._evaluator.active_track_observations()
        resolutions = self._evaluator.drain_resolutions()
        records: list[EvidenceRecord] = []

        for candidate in candidate_events:
            if candidate.track_id in self._active_events_by_track:
                continue
            open_event = self._new_open_event(candidate, frame, detections, wall_time)
            self._active_events_by_track[candidate.track_id] = open_event
            records.append(self._initialise_artifacts(open_event))

        for track_id, observed_timestamp_s in observations.items():
            open_event = self._active_events_by_track.get(track_id)
            if open_event is not None:
                open_event.observed_through_timestamp_s = max(
                    open_event.observed_through_timestamp_s,
                    observed_timestamp_s,
                )

        for resolution in resolutions:
            open_event = self._active_events_by_track.pop(
                resolution.track_id,
                None,
            )
            if open_event is None:
                continue
            open_event.observed_through_timestamp_s = max(
                open_event.observed_through_timestamp_s,
                resolution.last_observed_timestamp_s,
            )
            open_event.event_status = EventStatus.RESOLVED
            open_event.event_status_timestamp_s = resolution.resolved_timestamp_s
            open_event.termination_reason = TerminationReason.TRACK_LOST
            records.append(self._write_snapshot(open_event))
            if open_event.evidence_status is EvidenceStatus.CAPTURING:
                self._pending_evidence_by_event[open_event.event_id] = open_event

        active_ready = [
            track_id
            for track_id, open_event in self._active_events_by_track.items()
            if open_event.evidence_status is EvidenceStatus.CAPTURING
            and frame.timestamp_s >= self._target_clip_end(open_event)
        ]
        for track_id in active_ready:
            open_event = self._active_events_by_track[track_id]
            records.append(
                self._finish_clip(
                    open_event,
                    available_through_s=frame.timestamp_s,
                    requested_status=EvidenceStatus.COMPLETE,
                    requested_reason=EvidenceEndReason.POLICY_COMPLETE,
                )
            )

        pending_ready = [
            event_id
            for event_id, open_event in self._pending_evidence_by_event.items()
            if frame.timestamp_s >= self._target_clip_end(open_event)
        ]
        for event_id in pending_ready:
            open_event = self._pending_evidence_by_event.pop(event_id)
            records.append(
                self._finish_clip(
                    open_event,
                    available_through_s=frame.timestamp_s,
                    requested_status=EvidenceStatus.COMPLETE,
                    requested_reason=EvidenceEndReason.POLICY_COMPLETE,
                )
            )

        return records

    def flush(
        self,
        final_timestamp_s: float,
        reason: CaptureEndReason = CaptureEndReason.SOURCE_EOF,
    ) -> list[EvidenceRecord]:
        """Finalize available evidence without pretending the event resolved."""
        if not math.isfinite(final_timestamp_s) or final_timestamp_s < 0:
            raise ValueError("final_timestamp_s must be finite and >= 0")

        termination_reason = TerminationReason(reason.value)
        evidence_reason = EvidenceEndReason(reason.value)
        records: list[EvidenceRecord] = []

        active_events = list(self._active_events_by_track.values())
        pending_events = list(self._pending_evidence_by_event.values())
        for open_event in active_events + pending_events:
            if not open_event.artifacts_initialized:
                self._initialise_artifacts(open_event)
            if open_event.event_status is EventStatus.OPEN:
                open_event.event_status = EventStatus.OBSERVATION_LOST
                open_event.event_status_timestamp_s = max(
                    final_timestamp_s,
                    open_event.observed_through_timestamp_s,
                )
                open_event.termination_reason = termination_reason

            if open_event.evidence_status is EvidenceStatus.CAPTURING:
                record = self._finish_clip(
                    open_event,
                    available_through_s=final_timestamp_s,
                    requested_status=EvidenceStatus.TRUNCATED,
                    requested_reason=evidence_reason,
                )
            else:
                record = self._write_snapshot(open_event)

            records.append(record)

        self._active_events_by_track.clear()
        self._pending_evidence_by_event.clear()

        return records

    def mark_persisted(self, record: EvidenceRecord) -> None:
        """Acknowledge SQLite persistence of exactly this lifecycle snapshot."""
        EvidenceRecovery(self._output_root).mark_persisted(record)

    def recover_interrupted(self) -> list[EvidenceRecord]:
        """Compatibility wrapper; site-agent recovery runs before uploads."""
        result = EvidenceRecovery(self._output_root).recover()
        self._recovery_errors = list(result.errors)
        return list(result.records)

    def close(self) -> None:
        """Release this processing run's cross-process recovery lease."""
        if self._closed:
            return
        self._lease.close()
        self._closed = True

    def _new_open_event(
        self,
        candidate: CandidateEvent,
        frame: Frame,
        detections: list[TrackedDetection],
        wall_time: datetime.datetime,
    ) -> _OpenEvent:
        created_at = datetime.datetime.now(datetime.UTC).isoformat()
        event_id, occurrence_id, event_dir, staging_dir = self._allocate_event_directory()
        return _OpenEvent(
            candidate_event=candidate,
            event_id=event_id,
            occurrence_id=occurrence_id,
            entry_timestamp_s=candidate.entry_timestamp_s,
            violation_timestamp_s=candidate.violation_timestamp_s,
            observed_through_timestamp_s=candidate.violation_timestamp_s,
            wall_time_violation=wall_time.isoformat(),
            violation_frame=frame,
            violation_detections=list(detections),
            created_at=created_at,
            event_dir=event_dir,
            staging_dir=staging_dir,
            overlay_path=event_dir / _OVERLAY_NAME,
            profile_snapshot_path=event_dir / _PROFILE_NAME,
            procedure_snapshot_path=event_dir / _PROCEDURE_NAME,
            record_path=event_dir / _RECORD_NAME,
        )

    def _initialise_artifacts(self, event: _OpenEvent) -> EvidenceRecord:
        """Stage and atomically publish the OPEN/CAPTURING event package."""
        if event.event_dir.exists() and not event.staging_dir.exists():
            record = self._read_record(event.record_path)
            event.artifacts_initialized = True
            return record

        durable_write_text(
            event.staging_dir / _PROFILE_NAME,
            self._profile.snapshot_json(),
        )
        durable_write_text(
            event.staging_dir / _PROCEDURE_NAME,
            self._procedure.snapshot_json(),
        )
        elapsed_s = event.violation_timestamp_s - event.entry_timestamp_s
        overlay = render_frame(
            image=event.violation_frame.image,
            zone=self._zone,
            detections=event.violation_detections,
            violating_track_id=event.candidate_event.track_id,
            elapsed_s=elapsed_s,
        )
        staged_overlay = event.staging_dir / _OVERLAY_NAME
        if not cv2.imwrite(str(staged_overlay), overlay):
            raise RuntimeError(f"cv2.imwrite failed for '{staged_overlay}'")
        fsync_file(staged_overlay)

        record = self._snapshot(event)
        serialized = self._record_json(record)
        durable_write_text(event.staging_dir / _RECORD_NAME, serialized)
        durable_write_text(event.staging_dir / _STORE_PENDING, serialized)
        publish_directory(event.staging_dir, event.event_dir, self._output_root)
        event.artifacts_initialized = True
        return record

    def _target_clip_end(self, event: _OpenEvent) -> float:
        activation_cap = event.violation_timestamp_s + self._config.max_post_activation_s
        if event.event_status is EventStatus.RESOLVED:
            assert event.event_status_timestamp_s is not None
            return min(
                event.event_status_timestamp_s + self._config.post_resolution_s,
                activation_cap,
            )
        return activation_cap

    def _finish_clip(
        self,
        event: _OpenEvent,
        *,
        available_through_s: float,
        requested_status: EvidenceStatus,
        requested_reason: EvidenceEndReason,
    ) -> EvidenceRecord:
        requested_start = max(
            0.0,
            event.entry_timestamp_s - self._config.pre_roll_s,
        )
        target_end = self._target_clip_end(event)
        actual_limit = min(available_through_s, target_end)
        clip_frames = [
            (frame, detections)
            for frame, detections in self._ring_buffer.frames_since(requested_start)
            if frame.timestamp_s <= actual_limit
        ]
        if not clip_frames:
            raise RuntimeError(f"No buffered frames available for event '{event.event_id}'")

        actual_start = clip_frames[0][0].timestamp_s
        actual_end = clip_frames[-1][0].timestamp_s
        frame_period = 1.0 / self._fps
        lost_requested_start = actual_start > requested_start + frame_period

        event.evidence_status = requested_status
        event.evidence_end_reason = requested_reason
        if lost_requested_start:
            event.evidence_status = EvidenceStatus.TRUNCATED
            event.evidence_end_reason = EvidenceEndReason.BUFFER_TRUNCATED
        event.clip_path = event.event_dir / _CLIP_NAME
        event.clip_start_timestamp_s = actual_start
        event.clip_end_timestamp_s = actual_end

        record = self._snapshot(event)
        serialized = self._record_json(record)
        atomic_write_text(event.event_dir / _TRANSITION_PENDING, serialized)
        atomic_write_text(event.event_dir / _STORE_PENDING, serialized)

        temporary_clip = event.event_dir / _CLIP_PARTIAL_NAME
        write_clip(
            frames=clip_frames,
            output_path=str(temporary_clip),
            fps=self._fps,
            zone=self._zone,
            violating_track_id=event.candidate_event.track_id,
            entry_timestamp_s=event.entry_timestamp_s,
            highlight_through_timestamp_s=(event.observed_through_timestamp_s),
        )
        publish_file(temporary_clip, event.clip_path)
        atomic_write_text(event.record_path, serialized)
        durable_unlink(event.event_dir / _TRANSITION_PENDING)
        return record

    def _write_snapshot(self, event: _OpenEvent) -> EvidenceRecord:
        record = self._snapshot(event)
        serialized = self._record_json(record)
        atomic_write_text(event.event_dir / _TRANSITION_PENDING, serialized)
        atomic_write_text(event.event_dir / _STORE_PENDING, serialized)
        atomic_write_text(event.record_path, serialized)
        durable_unlink(event.event_dir / _TRANSITION_PENDING)
        return record

    def _snapshot(self, event: _OpenEvent) -> EvidenceRecord:
        candidate = event.candidate_event
        return EvidenceRecord(
            event_id=event.event_id,
            occurrence_id=event.occurrence_id,
            source_kind=self._identity.source_kind,
            source_asset_id=self._identity.source_asset_id,
            processing_run_id=self._identity.processing_run_id,
            stream_session_id=self._identity.stream_session_id,
            camera_id=self._camera_id,
            procedure_id=candidate.procedure_id,
            procedure_version=candidate.procedure_version,
            procedure_hash=candidate.procedure_hash,
            location_profile_id=candidate.location_profile_id,
            location_profile_version=candidate.location_profile_version,
            location_profile_hash=candidate.location_profile_hash,
            template_id=candidate.template_id,
            mode=candidate.mode,
            outcome=candidate.outcome,
            track_id=candidate.track_id,
            zone_id=candidate.zone_id,
            entity_category=candidate.entity_category,
            rule_text=candidate.rule_text,
            severity=candidate.severity,
            entry_timestamp_s=event.entry_timestamp_s,
            violation_timestamp_s=event.violation_timestamp_s,
            observed_through_timestamp_s=event.observed_through_timestamp_s,
            dwell_s=round(
                event.observed_through_timestamp_s - event.entry_timestamp_s,
                6,
            ),
            dwell_status=DwellStatus.LOWER_BOUND,
            event_status=event.event_status,
            event_status_timestamp_s=event.event_status_timestamp_s,
            termination_reason=event.termination_reason,
            wall_time_violation=event.wall_time_violation,
            created_at=event.created_at,
            updated_at=datetime.datetime.now(datetime.UTC).isoformat(),
            evidence_status=event.evidence_status,
            evidence_end_reason=event.evidence_end_reason,
            clip_start_timestamp_s=event.clip_start_timestamp_s,
            clip_end_timestamp_s=event.clip_end_timestamp_s,
            clip_path=str(event.clip_path) if event.clip_path is not None else None,
            overlay_path=str(event.overlay_path),
            location_profile_snapshot_path=str(event.profile_snapshot_path),
            procedure_snapshot_path=str(event.procedure_snapshot_path),
        )

    def _allocate_event_directory(self) -> tuple[str, str, Path, Path]:
        """Reserve a hidden staging directory for one collision-proof event."""
        for _ in range(10):
            event_id = new_opaque_id("evt")
            occurrence_id = new_opaque_id("occ")
            event_dir = self._contained_event_dir(event_id)
            staging_name = (
                f".staging--{self._identity.processing_run_id}--{event_id}--{uuid.uuid4().hex}"
            )
            staging_dir = (self._output_root / staging_name).resolve()
            if staging_dir.parent != self._output_root:
                raise RuntimeError("Resolved staging path escaped output root")
            if event_dir.exists():
                continue
            try:
                staging_dir.mkdir(exist_ok=False)
            except FileExistsError:
                continue
            return event_id, occurrence_id, event_dir, staging_dir
        raise RuntimeError("Could not allocate a unique evidence staging directory")

    def _contained_event_dir(self, event_id: str) -> Path:
        event_dir = (self._output_root / event_id).resolve()
        if event_dir.parent != self._output_root:
            raise ValueError(f"Event path escaped output root: '{event_dir}'")
        return event_dir

    @staticmethod
    def _record_json(record: EvidenceRecord) -> str:
        return json.dumps(record.to_dict(), indent=2)

    @staticmethod
    def _read_record(path: Path) -> EvidenceRecord:
        return EvidenceRecord.from_dict(json.loads(path.read_text(encoding="utf-8")))
