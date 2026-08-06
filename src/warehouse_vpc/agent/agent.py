"""Layer 9 — Site agent skeleton.

SiteAgent loads all pipeline configuration and the YOLO model once at
construction, then processes one recorded clip per run() call.

Design:
  - Tracker and all static config objects are shared across clips
    (model load is expensive — ~0.5–2 s; load once, reuse many).
  - ProcedureEvaluator and FrameRingBuffer are reset between clips
    so state from one recording never bleeds into the next.
  - A failed clip (unreadable file, codec error) returns a ClipResult
    with succeeded=False and continues the batch — it does not abort.
  - SIGINT and SIGTERM both call flush() before exiting so in-flight
    evidence is not silently lost.

ClipResult is the typed output of one run() call and the unit used by
the CLI to build the aggregate summary.
"""
from __future__ import annotations

import datetime
import math
import signal
import zoneinfo
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from warehouse_vpc.common.config import DetectorConfig, IngestionConfig
from warehouse_vpc.evidence import EvidenceCapture, EvidenceConfig, FrameRingBuffer
from warehouse_vpc.evidence.model import EvidenceRecord
from warehouse_vpc.inference import YoloTracker
from warehouse_vpc.review.store import ReviewStore
from warehouse_vpc.vpd.evaluator import ProcedureEvaluator
from warehouse_vpc.vpd.model import ProcedureConfig
from warehouse_vpc.zones.model import LocationProfile


@dataclass(frozen=True)
class ClipResult:
    """Outcome of processing one clip through the full pipeline.

    succeeded   — True when the clip was processed without error.
    error       — None on success; exception message on failure.
    """
    source_path: str
    frames_processed: int
    events_captured: int
    error: str | None = None

    @property
    def succeeded(self) -> bool:
        return self.error is None


class SiteAgent:
    """Persistent pipeline agent for v1 shadow-mode operation.

    Construct via from_config() to load everything from JSON files on disk.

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
        self._procedure = procedure
        self._evidence_config = evidence_config
        self._profile = profile
        self._wall_tz = zoneinfo.ZoneInfo(wall_tz)
        self._store = ReviewStore(db_path)
        self._store.register_location_profile(profile)

        # Load the model once — expensive; shared across all clips.
        self._tracker = YoloTracker(
            weights_path=det_config.weights_path,
            device=det_config.device,
            confidence_floor=det_config.confidence_floor,
            class_filter=det_config.class_filter,
        )
        self._tracker.load()

        # Set during run(); used by the signal handler to flush in-flight events
        # at the timestamp of the most recently processed frame.
        self._active_capture: EvidenceCapture | None = None
        self._last_timestamp_s: float | None = None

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

        # Resolve both references before loading the model so configuration
        # errors stop startup immediately and cheaply.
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
        """Process one clip end-to-end and return a ClipResult.

        Args:
            source_path:  Path to a clip file (any OpenCV-readable format).
            wall_start:   Wall-clock datetime for frame 0.  Defaults to
                          datetime.now(UTC) at call time.  This is an anchor
                          for EvidenceRecord wall-time fields, not a verified
                          timestamp from the recording device.

        Returns:
            ClipResult with succeeded=True on success, or succeeded=False and
            a non-empty error string if the clip could not be processed.
        """
        from warehouse_vpc.ingestion import FileFrameSource

        source_path = Path(source_path)
        if wall_start is None:
            wall_start = datetime.datetime.now(datetime.UTC)

        fps = self._cam_config.target_fps or 5.0

        # Per-clip objects: fresh evaluator and ring buffer every time.
        buffer_seconds = (
            self._evidence_config.pre_roll_s
            + self._procedure.timing.min_duration_s
            + self._procedure.timing.cooldown_s
            + self._evidence_config.post_roll_s
            + 5.0  # safety margin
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
                    wall_time = wall_start + datetime.timedelta(
                        seconds=frame.timestamp_s
                    )
                    tracked = self._tracker.detect(frame)
                    new_records = capture.process_frame(frame, tracked, wall_time)
                    self._last_timestamp_s = frame.timestamp_s
                    total_frames += 1
                    self._persist_records(new_records, persisted_event_ids)

            flushed_records = capture.flush(self._final_timestamp_s())
            self._persist_records(flushed_records, persisted_event_ids)

        except Exception as exc:
            error = str(exc)
            # Preserve all evidence that was successfully observed before the
            # failure.  A flush writes any open evidence packages; persisting
            # the returned records makes them visible to review and reporting.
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

    def _persist_records(
        self,
        records: Iterable[EvidenceRecord],
        persisted_event_ids: set[str],
    ) -> None:
        """Store records immediately and track only successful inserts."""
        for record in records:
            if self._store.save_event(record):
                persisted_event_ids.add(record.event_id)

    def _final_timestamp_s(self) -> float:
        """Return the last processed frame timestamp, or zero before frame 0."""
        return self._last_timestamp_s if self._last_timestamp_s is not None else 0.0

    def _validate_frame_dimensions(self, width: int, height: int) -> None:
        """Reject frames outside the profile's post-ingestion coordinate space."""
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

    # ------------------------------------------------------------------
    # Cleanup
    # ------------------------------------------------------------------

    def close(self) -> None:
        """Close the database connection.  Always call when done."""
        self._store.close()

    # ------------------------------------------------------------------
    # Signal handler
    # ------------------------------------------------------------------

    def _handle_signal(self, signum: int, frame: object) -> None:
        """Flush any in-flight evidence and close the store before exit."""
        if self._active_capture is not None:
            try:
                records = self._active_capture.flush(self._final_timestamp_s())
                self._persist_records(records, set())
            except Exception:
                pass
        self._store.close()
        raise SystemExit(0)
