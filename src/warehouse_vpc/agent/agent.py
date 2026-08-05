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
from dataclasses import dataclass
from pathlib import Path

from warehouse_vpc.common.config import DetectorConfig, IngestionConfig
from warehouse_vpc.evidence import EvidenceCapture, EvidenceConfig, FrameRingBuffer
from warehouse_vpc.evidence.model import EvidenceRecord
from warehouse_vpc.inference import YoloTracker
from warehouse_vpc.review.store import ReviewStore
from warehouse_vpc.vpd.evaluator import ProcedureEvaluator
from warehouse_vpc.vpd.model import ProcedureConfig
from warehouse_vpc.vpd.schedule import Schedule
from warehouse_vpc.zones.model import LocationProfile, Zone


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
            zones_config="config/cameras/sample_zones.json",
            schedule_config="config/cameras/sample_schedule.json",
            procedure_config="config/templates/w_saf_004.json",
            evidence_config=EvidenceConfig(),
            db_path="data/warehouse.db",
        )
        result = agent.run("data/clips/sample1.mp4")
        agent.close()
    """

    def __init__(
        self,
        *,
        cam_config: IngestionConfig,
        det_config: DetectorConfig,
        profile: LocationProfile,
        procedure: ProcedureConfig,
        schedule: Schedule,
        zone: Zone,
        evidence_config: EvidenceConfig,
        db_path: str | Path,
        wall_tz: str = "UTC",
    ) -> None:
        self._cam_config = cam_config
        self._procedure = procedure
        self._schedule = schedule
        self._zone = zone
        self._evidence_config = evidence_config
        self._camera_id = profile.camera_id
        self._wall_tz = zoneinfo.ZoneInfo(wall_tz)
        self._store = ReviewStore(db_path)

        # Load the model once — expensive; shared across all clips.
        self._tracker = YoloTracker(
            weights_path=det_config.weights_path,
            device=det_config.device,
            confidence_floor=det_config.confidence_floor,
            class_filter=det_config.class_filter,
        )
        self._tracker.load()

        # Set during run(); used by the signal handler to flush in-flight events.
        self._active_capture: EvidenceCapture | None = None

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
        zones_config: str | Path,
        schedule_config: str | Path,
        procedure_config: str | Path,
        evidence_config: EvidenceConfig,
        db_path: str | Path,
        wall_tz: str = "UTC",
    ) -> "SiteAgent":
        """Load all configuration from JSON files and return a ready agent."""
        from warehouse_vpc.common.config import (
            load_detector_config,
            load_ingestion_config,
        )
        from warehouse_vpc.vpd import load_procedure_config, load_schedule
        from warehouse_vpc.zones import load_location_profile

        cam = load_ingestion_config(camera_config)
        det = load_detector_config(detector_config)
        profile = load_location_profile(zones_config)
        procedure = load_procedure_config(procedure_config)
        schedule = load_schedule(schedule_config)
        zone = profile.zone(procedure.zone_ref.zone_id)

        return cls(
            cam_config=cam,
            det_config=det,
            profile=profile,
            procedure=procedure,
            schedule=schedule,
            zone=zone,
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
            wall_start = datetime.datetime.now(datetime.timezone.utc)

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
            self._zone,
            self._schedule,
            known_labels=self._tracker.class_names,
        )

        capture = EvidenceCapture(
            config=self._evidence_config,
            evaluator=evaluator,
            zone=self._zone,
            ring_buffer=ring_buffer,
            fps=fps,
            camera_id=self._camera_id,
        )
        self._active_capture = capture

        records: list[EvidenceRecord] = []
        total_frames = 0
        last_ts = 0.0

        try:
            source = FileFrameSource(str(source_path), target_fps=fps)
            with source:
                for frame in source.frames():
                    wall_time = wall_start + datetime.timedelta(
                        seconds=frame.timestamp_s
                    )
                    tracked = self._tracker.detect(frame)
                    new_records = capture.process_frame(frame, tracked, wall_time)
                    records.extend(new_records)
                    total_frames += 1
                    last_ts = frame.timestamp_s

            flush = capture.flush(last_ts)
            records.extend(flush)

        except Exception as exc:
            # Best-effort flush before reporting failure.
            try:
                records.extend(capture.flush(last_ts))
            except Exception:
                pass
            return ClipResult(
                source_path=str(source_path),
                frames_processed=total_frames,
                events_captured=len(records),
                error=str(exc),
            )
        finally:
            self._active_capture = None

        for record in records:
            self._store.save_event(record)

        return ClipResult(
            source_path=str(source_path),
            frames_processed=total_frames,
            events_captured=len(records),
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
                records = self._active_capture.flush(0.0)
                for r in records:
                    self._store.save_event(r)
            except Exception:
                pass
        self._store.close()
        raise SystemExit(0)
