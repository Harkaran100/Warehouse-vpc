"""Layer 9 — recorded-upload site-agent orchestration.

The model and static configuration are loaded once. Each independent upload
gets fresh tracker, evaluator, ring-buffer, evidence, and source-time state.
Recoverable source failures return ``ClipResult``; failures of inference,
evidence, persistence, or recovery raise ``AgentFatalError`` so a batch cannot
silently continue with an unhealthy operational core.
"""

from __future__ import annotations

import datetime
import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

from warehouse_vpc.common.config import DetectorConfig, IngestionConfig
from warehouse_vpc.common.types import Frame, TrackedDetection
from warehouse_vpc.evidence import (
    CaptureEndReason,
    EvidenceCapture,
    EvidenceConfig,
    EvidenceRecovery,
    FrameRingBuffer,
)
from warehouse_vpc.evidence.identity import EvidenceIdentityContext
from warehouse_vpc.evidence.model import EvidenceRecord
from warehouse_vpc.inference import YoloTracker
from warehouse_vpc.review.store import ReviewStore
from warehouse_vpc.vpd.evaluator import ProcedureEvaluator
from warehouse_vpc.vpd.model import ProcedureConfig, ProcedureMode
from warehouse_vpc.zones.model import LocationProfile


class AgentFatalError(RuntimeError):
    """A system-level failure after which the batch must stop."""


@dataclass(frozen=True)
class RecordedUploadJob:
    """One recorded asset explicitly bound to its source camera."""

    source_path: Path
    wall_start: datetime.datetime
    camera_id: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "source_path", Path(self.source_path))
        if not self.camera_id.strip():
            raise ValueError("camera_id must be non-blank")


@dataclass(frozen=True)
class ClipResult:
    """Outcome of processing one recorded upload through the full pipeline."""

    source_path: str
    camera_id: str
    frames_processed: int
    events_captured: int
    error: str | None = None
    interrupted: bool = False

    @property
    def succeeded(self) -> bool:
        return self.error is None and not self.interrupted


class _MultipleCaptures:
    """Fan out already-tracked frames to independently owned evidence captures.

    A capture failure remains fatal for the upload; the existing recovery
    journal is responsible for reconciling any unpersisted evidence.
    """

    def __init__(self, captures: list[EvidenceCapture]) -> None:
        self._captures = captures
        self._owners: dict[str, EvidenceCapture] = {}
        self._pending_records: list[EvidenceRecord] = []

    def process_frame(
        self,
        frame: Frame,
        detections: list[TrackedDetection],
        wall_time: datetime.datetime,
    ) -> list[EvidenceRecord]:
        for capture in self._captures:
            produced = capture.process_frame(frame, detections, wall_time)
            for record in produced:
                self._owners[record.event_id] = capture
            self._pending_records.extend(produced)
        records = self._pending_records
        self._pending_records = []
        return records

    def flush(self, timestamp_s: float, reason: CaptureEndReason) -> list[EvidenceRecord]:
        records = self._pending_records
        self._pending_records = []
        for capture in self._captures:
            produced = capture.flush(timestamp_s, reason)
            for record in produced:
                self._owners[record.event_id] = capture
            records.extend(produced)
        return records

    def mark_persisted(self, record: EvidenceRecord) -> None:
        self._owners[record.event_id].mark_persisted(record)

    def close(self) -> None:
        errors: list[Exception] = []
        for capture in self._captures:
            try:
                capture.close()
            except Exception as exc:  # noqa: BLE001 — close every capture before reporting failure
                errors.append(exc)
        if errors:
            raise RuntimeError(f"Failed to close {len(errors)} capture(s): {errors[0]}")


class SiteAgent:
    """Persistent v1 pipeline agent for sequential recorded uploads."""

    def __init__(
        self,
        *,
        cam_config: IngestionConfig,
        det_config: DetectorConfig,
        profile: LocationProfile,
        procedure: ProcedureConfig,
        additional_procedures: Sequence[ProcedureConfig] = (),
        evidence_config: EvidenceConfig,
        db_path: str | Path,
    ) -> None:
        self._cam_config = cam_config
        self._procedure = procedure
        self._procedures = (procedure, *additional_procedures)
        self._evidence_config = evidence_config
        self._profile = profile

        if cam_config.source_type != "file":
            raise ValueError(
                "Phase 0 SiteAgent accepts recorded uploads only; camera "
                f"configuration source_type must be 'file', got "
                f"'{cam_config.source_type}'. RTSP sessions are enabled in "
                "their roadmap phase behind a separate session contract."
            )
        ids = [item.procedure_id for item in self._procedures]
        if len(ids) != len(set(ids)):
            raise ValueError("Each procedure must have a unique procedure_id")
        for item in self._procedures:
            if item.mode is not ProcedureMode.SHADOW:
                raise ValueError(
                    "Phase 0 SiteAgent requires procedure mode SHADOW, got "
                    f"'{item.mode.value}' for procedure "
                    f"'{item.procedure_id}'. Non-shadow execution is enabled "
                    "only with the later notification/action controls."
                )

        # Model weights load once. ByteTrack state is reset at each upload
        # boundary by run_upload() without reconstructing this model.
        self._tracker = YoloTracker(
            weights_path=det_config.weights_path,
            device=det_config.device,
            confidence_floor=det_config.confidence_floor,
            class_filter=det_config.class_filter,
        )
        self._tracker.load()
        self._enabled_labels = tuple(self._tracker.class_names)

        # Validate the complete executable bundle before accepting a clip.
        for item in self._procedures:
            ProcedureEvaluator(
                item,
                self._profile,
                enabled_labels=list(self._enabled_labels),
            )

        self._store = ReviewStore(db_path)
        try:
            self._store.register_location_profile(profile)
            for item in self._procedures:
                self._store.register_procedure(item)
            self._recover_startup_evidence()
        except BaseException:
            self._store.close()
            raise

        self._active_capture: EvidenceCapture | _MultipleCaptures | None = None
        self._last_timestamp_s: float | None = None
        self._shutdown_requested = False
        self._shutdown_signal: int | None = None
        self._closed = False

    @classmethod
    def from_config(
        cls,
        *,
        camera_config: str | Path,
        detector_config: str | Path,
        profile_config: str | Path,
        procedure_config: str | Path,
        additional_procedure_configs: Sequence[str | Path] = (),
        evidence_config: EvidenceConfig,
        db_path: str | Path,
    ) -> SiteAgent:
        """Load all configuration from JSON files and return a ready agent."""
        from warehouse_vpc.common.config import (
            load_detector_config,
            load_ingestion_config,
        )
        from warehouse_vpc.vpd import load_procedure_config
        from warehouse_vpc.zones import load_location_profile

        cam = load_ingestion_config(camera_config)
        det = load_detector_config(detector_config)
        profile = load_location_profile(profile_config)
        procedure = load_procedure_config(procedure_config)
        additional = tuple(load_procedure_config(path) for path in additional_procedure_configs)

        profile.zone(procedure.zone_ref.zone_id)
        profile.schedule(procedure.schedule_ref.schedule_id)

        return cls(
            cam_config=cam,
            det_config=det,
            profile=profile,
            procedure=procedure,
            additional_procedures=additional,
            evidence_config=evidence_config,
            db_path=db_path,
        )

    def request_shutdown(self, signum: int) -> None:
        """Request cooperative shutdown at the next safe processing boundary."""
        if not self._shutdown_requested:
            self._shutdown_requested = True
            self._shutdown_signal = signum

    @property
    def shutdown_requested(self) -> bool:
        return self._shutdown_requested

    @property
    def shutdown_signal(self) -> int | None:
        return self._shutdown_signal

    def run_upload(self, job: RecordedUploadJob) -> ClipResult:
        """Process one independent recorded upload end-to-end.

        The job's camera identity must match this agent's immutable location
        profile. ``wall_start`` is the trusted occurrence time for source frame
        zero and must be timezone-aware because it controls schedule admission.
        """
        from warehouse_vpc.ingestion import FileFrameSource

        if self._closed:
            raise AgentFatalError("Cannot run a closed SiteAgent")
        self._validate_upload_job(job)
        source_path = job.source_path
        wall_start = job.wall_start

        if self._shutdown_requested:
            return ClipResult(
                source_path=str(source_path),
                camera_id=job.camera_id,
                frames_processed=0,
                events_captured=0,
                interrupted=True,
            )

        try:
            identity = EvidenceIdentityContext.for_upload_path(source_path)
        except OSError as exc:
            return ClipResult(
                source_path=str(source_path),
                camera_id=job.camera_id,
                frames_processed=0,
                events_captured=0,
                error=str(exc),
            )

        try:
            self._tracker.reset()
        except Exception as exc:
            raise AgentFatalError(
                f"Failed to reset tracker for upload '{source_path}': {exc}"
            ) from exc

        source = FileFrameSource(
            str(source_path),
            target_fps=self._cam_config.target_fps,
        )
        capture: EvidenceCapture | _MultipleCaptures | None = None
        self._last_timestamp_s = None
        persisted_event_ids: set[str] = set()
        total_frames = 0

        try:
            try:
                with source:
                    fps = source.effective_fps
                    captures: list[EvidenceCapture] = []
                    try:
                        for index, item in enumerate(self._procedures):
                            buffer_seconds = (
                                self._evidence_config.pre_roll_s
                                + item.timing.min_duration_s
                                + self._evidence_config.max_post_activation_s
                                + 5.0
                            )
                            ring_buffer = FrameRingBuffer(
                                max_frames=math.ceil(buffer_seconds * fps)
                            )
                            evaluator = ProcedureEvaluator(
                                item,
                                self._profile,
                                enabled_labels=list(self._enabled_labels),
                            )
                            # Each capture owns its lease and run identity. They
                            # still refer to the same content-addressed upload.
                            if index == 0:
                                item_identity = identity
                            else:
                                assert identity.source_asset_id is not None
                                item_identity = EvidenceIdentityContext.for_upload(
                                    identity.source_asset_id
                                )
                            captures.append(EvidenceCapture(
                                config=self._evidence_config,
                                evaluator=evaluator,
                                ring_buffer=ring_buffer,
                                fps=fps,
                                identity=item_identity,
                            ))
                        capture = captures[0] if len(captures) == 1 else _MultipleCaptures(captures)
                    except Exception as exc:
                        for initialized in captures:
                            initialized.close()
                        raise AgentFatalError(
                            f"Failed to initialize evidence processing for '{source_path}': {exc}"
                        ) from exc

                    self._active_capture = capture
                    for frame in source.frames():
                        if self._shutdown_requested:
                            break
                        self._validate_frame_dimensions(frame.width, frame.height)
                        wall_time = wall_start + datetime.timedelta(seconds=frame.timestamp_s)
                        try:
                            tracked = self._tracker.detect(frame)
                        except Exception as exc:
                            raise AgentFatalError(
                                f"Inference failed for '{source_path}' at "
                                f"{frame.timestamp_s:.3f}s: {exc}"
                            ) from exc
                        try:
                            # Capture may already have durably written one
                            # procedure's event before another one fails.
                            # Its failure flush must include this source frame.
                            self._last_timestamp_s = frame.timestamp_s
                            new_records = capture.process_frame(
                                frame,
                                tracked,
                                wall_time,
                            )
                        except Exception as exc:
                            raise AgentFatalError(
                                f"Evidence processing failed for '{source_path}' "
                                f"at {frame.timestamp_s:.3f}s: {exc}"
                            ) from exc
                        total_frames += 1
                        self._persist_or_raise(
                            new_records,
                            persisted_event_ids,
                            capture,
                            source_path,
                        )
                        if self._shutdown_requested:
                            break
            except AgentFatalError as exc:
                if capture is None:
                    raise
                self._flush_after_fatal(
                    exc,
                    capture,
                    persisted_event_ids,
                    source_path,
                )
            except (OSError, OverflowError, RuntimeError, ValueError) as exc:
                if capture is not None:
                    self._flush_or_raise(
                        capture,
                        persisted_event_ids,
                        source_path,
                        CaptureEndReason.SOURCE_FAILURE,
                    )
                return ClipResult(
                    source_path=str(source_path),
                    camera_id=job.camera_id,
                    frames_processed=total_frames,
                    events_captured=len(persisted_event_ids),
                    error=str(exc),
                )

            if self._shutdown_requested:
                self._flush_or_raise(
                    capture,
                    persisted_event_ids,
                    source_path,
                    CaptureEndReason.SHUTDOWN,
                )
                return ClipResult(
                    source_path=str(source_path),
                    camera_id=job.camera_id,
                    frames_processed=total_frames,
                    events_captured=len(persisted_event_ids),
                    interrupted=True,
                )

            self._flush_or_raise(
                capture,
                persisted_event_ids,
                source_path,
                CaptureEndReason.SOURCE_EOF,
            )
            return ClipResult(
                source_path=str(source_path),
                camera_id=job.camera_id,
                frames_processed=total_frames,
                events_captured=len(persisted_event_ids),
            )
        finally:
            self._active_capture = None
            self._last_timestamp_s = None
            if capture is not None:
                try:
                    capture.close()
                except Exception as exc:
                    raise AgentFatalError(
                        f"Failed to close evidence processing for '{source_path}': {exc}"
                    ) from exc

    def _recover_startup_evidence(self) -> None:
        """Reconcile and persist evidence once before accepting any upload."""
        recovery = EvidenceRecovery(self._evidence_config.output_dir)
        try:
            result = recovery.recover()
            for record in result.records:
                self._store.save_event(record)
                recovery.mark_persisted(record)
        except Exception as exc:
            raise AgentFatalError(f"Evidence recovery failed during agent startup: {exc}") from exc
        if result.errors:
            raise AgentFatalError(
                "Evidence recovery found packages requiring operator attention: "
                + "; ".join(result.errors)
            )

    def _persist_or_raise(
        self,
        records: Iterable[EvidenceRecord],
        persisted_event_ids: set[str],
        capture: EvidenceCapture | _MultipleCaptures,
        source_path: Path,
    ) -> None:
        try:
            self._persist_records(records, persisted_event_ids, capture)
        except Exception as exc:
            raise AgentFatalError(
                f"Database persistence failed for '{source_path}': {exc}"
            ) from exc

    def _flush_or_raise(
        self,
        capture: EvidenceCapture | _MultipleCaptures,
        persisted_event_ids: set[str],
        source_path: Path,
        reason: CaptureEndReason,
    ) -> None:
        try:
            records = capture.flush(self._final_timestamp_s(), reason)
            self._persist_records(records, persisted_event_ids, capture)
        except Exception as exc:
            raise AgentFatalError(
                f"Failed to flush/persist evidence for '{source_path}' after {reason.value}: {exc}"
            ) from exc

    def _flush_after_fatal(
        self,
        original: AgentFatalError,
        capture: EvidenceCapture | _MultipleCaptures,
        persisted_event_ids: set[str],
        source_path: Path,
    ) -> None:
        reason = (
            CaptureEndReason.SHUTDOWN
            if self._shutdown_requested
            else CaptureEndReason.SOURCE_FAILURE
        )
        try:
            self._flush_or_raise(
                capture,
                persisted_event_ids,
                source_path,
                reason,
            )
        except AgentFatalError as flush_error:
            raise AgentFatalError(f"{original}; additionally {flush_error}") from flush_error
        raise original

    def _persist_records(
        self,
        records: Iterable[EvidenceRecord],
        persisted_event_ids: set[str],
        capture: EvidenceCapture | _MultipleCaptures,
        *,
        count_toward_result: bool = True,
    ) -> None:
        for record in records:
            self._store.save_event(record)
            capture.mark_persisted(record)
            if count_toward_result:
                persisted_event_ids.add(record.event_id)

    def _final_timestamp_s(self) -> float:
        return self._last_timestamp_s if self._last_timestamp_s is not None else 0.0

    @staticmethod
    def _validate_wall_start(wall_start: datetime.datetime) -> None:
        if not isinstance(wall_start, datetime.datetime):
            raise TypeError("wall_start must be a datetime")
        if wall_start.tzinfo is None or wall_start.utcoffset() is None:
            raise ValueError(
                "wall_start must be timezone-aware because it controls schedule evaluation"
            )

    def _validate_upload_job(self, job: RecordedUploadJob) -> None:
        if not isinstance(job, RecordedUploadJob):
            raise TypeError("run_upload requires a RecordedUploadJob")
        self._validate_wall_start(job.wall_start)
        if job.camera_id != self._profile.camera_id:
            raise ValueError(
                f"Upload camera '{job.camera_id}' does not match loaded location "
                f"profile '{self._profile.location_profile_id}' v"
                f"{self._profile.version} for camera "
                f"'{self._profile.camera_id}'. Select the correct profile "
                "before processing this upload."
            )

    def _validate_frame_dimensions(self, width: int, height: int) -> None:
        if width == self._profile.frame_width and height == self._profile.frame_height:
            return
        raise ValueError(
            "Post-ingestion frame resolution mismatch for camera "
            f"'{self._profile.camera_id}': location profile "
            f"'{self._profile.location_profile_id}' v{self._profile.version} "
            f"expects {self._profile.frame_width}x{self._profile.frame_height}, "
            f"but the source emitted {width}x{height}. Redraw the profile for "
            "the emitted resolution or correct the camera/source configuration."
        )

    def close(self) -> None:
        """Close the database connection; safe to call more than once."""
        if self._closed:
            return
        self._store.close()
        self._closed = True
