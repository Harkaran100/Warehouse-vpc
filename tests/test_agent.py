"""L9-03: Unit tests for the site agent layer.

Pure unit tests (no model, no real clip) cover:
  - ClipResult model: succeeded property, fields
  - SiteAgent.run_upload() error path: non-existent file returns ClipResult with
    succeeded=False and a non-empty error string (tracker is mocked so the
    model weights are never loaded)

Integration tests (require model weights + sample clip) are marked
@pytest.mark.integration and skipped by default.  Run with:
    uv run pytest tests/test_agent.py -v -m integration
"""

from __future__ import annotations

import dataclasses
import datetime
import hashlib
import json
import math
import pathlib
import signal
from typing import Self
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

from scripts.agent import _parse_wall_start, _resolve_upload_jobs
from scripts.agent import main as agent_main
from warehouse_vpc.agent.agent import (
    AgentFatalError,
    ClipResult,
    RecordedUploadJob,
    SiteAgent,
)
from warehouse_vpc.common.types import BoundingBox, Frame, TrackedDetection
from warehouse_vpc.evidence import (
    CaptureEndReason,
    DwellStatus,
    EventStatus,
    EvidenceConfig,
    EvidenceEndReason,
    EvidenceRecord,
    EvidenceStatus,
    RecoveryResult,
    SourceKind,
    TerminationReason,
)
from warehouse_vpc.evidence.identity import EvidenceIdentityContext, upload_asset_id
from warehouse_vpc.review.store import ReviewStore
from warehouse_vpc.vpd.model import EventOutcome, ProcedureConfig, ProcedureMode

_TEST_IDENTITY = EvidenceIdentityContext.for_upload(
    "asset_" + "e" * 64,
    processing_run_id="run_" + "f" * 32,
)
_WALL_START = datetime.datetime(2026, 8, 3, 13, 0, tzinfo=datetime.UTC)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_agent(
    tmp_path: pathlib.Path,
    *,
    enabled_labels: list[str] | None = None,
    source_type: str | None = None,
    procedure_mode: ProcedureMode | None = None,
    additional_procedures: tuple[ProcedureConfig, ...] = (),
) -> SiteAgent:
    """Construct a SiteAgent with a stubbed tracker (no model weights needed)."""
    from warehouse_vpc.common.config import load_detector_config, load_ingestion_config
    from warehouse_vpc.vpd import load_procedure_config
    from warehouse_vpc.zones import load_location_profile

    cam = load_ingestion_config("config/cameras/sample.json")
    det = load_detector_config("config/detector.json")
    profile = load_location_profile("config/cameras/sample_profile.json")
    procedure = load_procedure_config("config/templates/w_saf_004.json")
    if source_type is not None:
        cam = cam.model_copy(update={"source_type": source_type})
    if procedure_mode is not None:
        procedure = procedure.model_copy(update={"mode": procedure_mode})

    ev_config = EvidenceConfig(
        pre_roll_s=2.0,
        post_resolution_s=1.0,
        max_post_activation_s=10.0,
        output_dir=str(tmp_path / "events"),
    )

    # Patch YoloTracker so model weights are never touched.
    with patch("warehouse_vpc.agent.agent.YoloTracker") as MockTracker:
        tracker_instance = MagicMock()
        tracker_instance.class_names = (
            ["person", "forklift"] if enabled_labels is None else enabled_labels
        )
        MockTracker.return_value = tracker_instance

        agent = SiteAgent(
            cam_config=cam,
            det_config=det,
            profile=profile,
            procedure=procedure,
            additional_procedures=additional_procedures,
            evidence_config=ev_config,
            db_path=str(tmp_path / "test.db"),
        )

    return agent


def test_recorded_upload_runs_multiple_procedures_on_one_tracker_pass(
    tmp_path: pathlib.Path,
) -> None:
    from warehouse_vpc.vpd import load_procedure_config

    first_procedure = load_procedure_config("config/templates/w_saf_004.json")
    second_procedure = first_procedure.model_copy(update={"procedure_id": "second-rule"})
    agent = _make_agent(tmp_path, additional_procedures=(second_procedure,))
    captures = [MagicMock(), MagicMock()]
    for capture in captures:
        capture.process_frame.return_value = []
        capture.flush.return_value = []
    shared_detections = []
    agent._tracker.detect.return_value = shared_detections
    try:
        with (
            patch("warehouse_vpc.agent.agent.EvidenceCapture", side_effect=captures) as factory,
            patch(
                "warehouse_vpc.agent.agent.EvidenceIdentityContext.for_upload_path",
                return_value=_TEST_IDENTITY,
            ),
            patch("warehouse_vpc.ingestion.FileFrameSource", _OneFrameSource),
        ):
            result = agent.run_upload(_job("upload.mp4"))

        assert result.succeeded
        agent._tracker.detect.assert_called_once()
        assert factory.call_count == 2
        assert all(c.process_frame.call_args.args[1] is shared_detections for c in captures)
        assert all(c.flush.call_count == 1 and c.close.call_count == 1 for c in captures)
        first_args, second_args = (call.kwargs for call in factory.call_args_list)
        assert first_args["evaluator"].procedure == first_procedure
        assert second_args["evaluator"].procedure == second_procedure
        assert first_args["identity"].source_asset_id == second_args["identity"].source_asset_id
        assert first_args["identity"].processing_run_id != second_args["identity"].processing_run_id
    finally:
        agent.close()


def test_agent_rejects_duplicate_procedure_ids(tmp_path: pathlib.Path) -> None:
    from warehouse_vpc.vpd import load_procedure_config

    duplicate = load_procedure_config("config/templates/w_saf_004.json")
    with pytest.raises(ValueError, match="unique procedure_id"):
        _make_agent(tmp_path, additional_procedures=(duplicate,))


def test_multiple_captures_acknowledge_their_own_records() -> None:
    from warehouse_vpc.agent.agent import _MultipleCaptures

    first, second = MagicMock(), MagicMock()
    first_record, second_record = MagicMock(), MagicMock()
    first_record.event_id = "first"
    second_record.event_id = "second"
    first.process_frame.return_value = [first_record]
    second.process_frame.return_value = [second_record]
    captures = _MultipleCaptures([first, second])
    records = captures.process_frame(_frame(), [], _WALL_START)
    assert records == [first_record, second_record]
    for record in records:
        captures.mark_persisted(record)
    first.mark_persisted.assert_called_once_with(first_record)
    second.mark_persisted.assert_called_once_with(second_record)


def test_multiple_captures_flush_records_created_before_another_rule_fails() -> None:
    from warehouse_vpc.agent.agent import _MultipleCaptures

    first, second = MagicMock(), MagicMock()
    record = MagicMock()
    record.event_id = "first"
    first.process_frame.return_value = [record]
    second.process_frame.side_effect = RuntimeError("rule failed")
    first.flush.return_value = []
    second.flush.return_value = []
    captures = _MultipleCaptures([first, second])
    with pytest.raises(RuntimeError, match="rule failed"):
        captures.process_frame(_frame(), [], _WALL_START)
    assert captures.flush(12.5, CaptureEndReason.SOURCE_FAILURE) == [record]
    captures.mark_persisted(record)
    first.mark_persisted.assert_called_once_with(record)


def test_multiple_procedures_produce_independent_real_evidence(
    tmp_path: pathlib.Path,
) -> None:
    from warehouse_vpc.vpd import load_procedure_config

    first = load_procedure_config("config/templates/w_saf_004.json")
    second = first.model_copy(update={
        "procedure_id": "fast-rule",
        "timing": first.timing.model_copy(update={"min_duration_s": 1.0}),
    })
    agent = _make_agent(tmp_path, additional_procedures=(second,))

    class FourFrameSource(_OneFrameSource):
        def frames(self):
            for index in range(4):
                yield dataclasses.replace(_frame(timestamp_s=float(index)), index=index)

    def detect(frame: Frame) -> list[TrackedDetection]:
        return [TrackedDetection(
            label="person", confidence=0.9, box=BoundingBox(300, 150, 350, 250),
            frame_index=frame.index, timestamp_s=frame.timestamp_s, track_id=1,
        )]

    agent._tracker.detect.side_effect = detect
    try:
        with (
            patch(
                "warehouse_vpc.agent.agent.EvidenceIdentityContext.for_upload_path",
                return_value=_TEST_IDENTITY,
            ),
            patch("warehouse_vpc.ingestion.FileFrameSource", FourFrameSource),
        ):
            result = agent.run_upload(_job("upload.mp4"))

        assert result.succeeded
        assert result.frames_processed == 4
        assert result.events_captured == 2
        rows = agent._store._con.execute(
            "SELECT procedure_id, violation_ts, source_asset_id, "
            "processing_run_id FROM events ORDER BY violation_ts"
        ).fetchall()
        assert [(row[0], row[1]) for row in rows] == [
            ("fast-rule", 1.0), (first.procedure_id, 3.0),
        ]
        assert rows[0][2] == rows[1][2] == _TEST_IDENTITY.source_asset_id
        assert rows[0][3] != rows[1][3]
    finally:
        agent.close()


def test_agent_rejects_procedure_category_disabled_by_detector(
    tmp_path: pathlib.Path,
) -> None:
    with pytest.raises(ValueError, match="class_filter"):
        _make_agent(tmp_path, enabled_labels=["truck", "car"])


def test_agent_rejects_rtsp_configuration_in_phase_zero(
    tmp_path: pathlib.Path,
) -> None:
    with pytest.raises(ValueError, match="recorded uploads only"):
        _make_agent(tmp_path, source_type="rtsp")


def test_agent_rejects_non_shadow_procedure_in_phase_zero(
    tmp_path: pathlib.Path,
) -> None:
    with pytest.raises(ValueError, match="requires procedure mode SHADOW"):
        _make_agent(tmp_path, procedure_mode=ProcedureMode.ACTIVE)


def _frame(
    *,
    timestamp_s: float = 12.5,
    width: int = 1280,
    height: int = 720,
) -> Frame:
    return Frame(
        index=0,
        timestamp_s=timestamp_s,
        image=np.zeros((height, width, 3), dtype=np.uint8),
    )


def _job(
    source_path: str | pathlib.Path,
    *,
    camera_id: str = "sample",
    wall_start: datetime.datetime = _WALL_START,
) -> RecordedUploadJob:
    return RecordedUploadJob(
        source_path=pathlib.Path(source_path),
        camera_id=camera_id,
        wall_start=wall_start,
    )


def _record_for_agent(
    agent: SiteAgent,
    *,
    event_id: str = "event-1",
) -> EvidenceRecord:
    resolved_event_id = "evt_" + hashlib.sha256(event_id.encode()).hexdigest()[:32]
    return EvidenceRecord(
        event_id=resolved_event_id,
        occurrence_id="occ_" + resolved_event_id.removeprefix("evt_"),
        source_kind=SourceKind.UPLOAD,
        source_asset_id="asset_" + "e" * 64,
        processing_run_id="run_" + "f" * 32,
        stream_session_id=None,
        camera_id=agent._profile.camera_id,
        procedure_id=agent._procedure.procedure_id,
        procedure_version=agent._procedure.version,
        procedure_hash=agent._procedure.content_hash,
        location_profile_id=agent._profile.location_profile_id,
        location_profile_version=agent._profile.version,
        location_profile_hash=agent._profile.content_hash,
        template_id=agent._procedure.template_id,
        mode=ProcedureMode.SHADOW,
        outcome=EventOutcome.VIOLATED,
        track_id=7,
        zone_id=agent._procedure.zone_ref.zone_id,
        entity_category="person",
        rule_text=agent._procedure.violation.rule_text,
        severity=agent._procedure.violation.severity,
        entry_timestamp_s=5.0,
        violation_timestamp_s=8.0,
        observed_through_timestamp_s=12.5,
        dwell_s=7.5,
        dwell_status=DwellStatus.EXACT,
        event_status=EventStatus.RESOLVED,
        event_status_timestamp_s=12.5,
        termination_reason=TerminationReason.OBSERVED_EXIT,
        wall_time_violation="2026-08-06T12:00:08+00:00",
        created_at="2026-08-06T12:00:13+00:00",
        updated_at="2026-08-06T12:00:13+00:00",
        evidence_status=EvidenceStatus.COMPLETE,
        evidence_end_reason=EvidenceEndReason.POLICY_COMPLETE,
        clip_start_timestamp_s=3.0,
        clip_end_timestamp_s=13.5,
        clip_path=f"data/events/{event_id}/clip.mp4",
        overlay_path=f"data/events/{event_id}/overlay.jpg",
        location_profile_snapshot_path=(f"data/events/{event_id}/location_profile.json"),
        procedure_snapshot_path=f"data/events/{event_id}/procedure.json",
    )


class _OneFrameSource:
    """Context-managed source used to control post-frame behavior in tests."""

    frame = _frame()
    after_frame = None

    def __init__(self, path: str, target_fps: float | None = None) -> None:
        self.path = path
        self.target_fps = target_fps
        self.effective_fps = target_fps or 5.0

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def frames(self):
        yield self.frame
        if self.after_frame is not None:
            self.after_frame()


# ---------------------------------------------------------------------------
# ClipResult model
# ---------------------------------------------------------------------------


def test_clip_result_succeeded_when_no_error():
    r = ClipResult(
        source_path="clip.mp4",
        camera_id="sample",
        frames_processed=100,
        events_captured=2,
    )
    assert r.succeeded is True
    assert r.error is None


def test_clip_result_failed_when_error_set():
    r = ClipResult(
        source_path="clip.mp4",
        camera_id="sample",
        frames_processed=0,
        events_captured=0,
        error="File not found",
    )
    assert r.succeeded is False
    assert r.error == "File not found"


def test_clip_result_zero_events_is_still_success():
    r = ClipResult(
        source_path="clip.mp4",
        camera_id="sample",
        frames_processed=50,
        events_captured=0,
    )
    assert r.succeeded is True
    assert r.events_captured == 0


def test_clip_result_fields_preserved():
    r = ClipResult(
        source_path="/data/clips/test.mp4",
        camera_id="sample",
        frames_processed=300,
        events_captured=3,
    )
    assert r.source_path == "/data/clips/test.mp4"
    assert r.frames_processed == 300
    assert r.events_captured == 3


def test_cli_wall_start_requires_timezone() -> None:
    with pytest.raises(ValueError, match="timezone offset"):
        _parse_wall_start("2026-08-03T09:00:00", source="sample.mp4")
    parsed = _parse_wall_start(
        "2026-08-03T09:00:00-04:00",
        source="sample.mp4",
    )
    assert parsed.utcoffset() == datetime.timedelta(hours=-4)


def test_single_upload_job_requires_explicit_camera_binding(
    tmp_path: pathlib.Path,
) -> None:
    clip = tmp_path / "upload.mp4"
    clip.touch()
    with pytest.raises(ValueError, match="--camera-id is required"):
        _resolve_upload_jobs(
            clip,
            [clip],
            wall_start="2026-08-03T09:00:00-04:00",
            camera_id=None,
            manifest_path=None,
        )

    [job] = _resolve_upload_jobs(
        clip,
        [clip],
        wall_start="2026-08-03T09:00:00-04:00",
        camera_id="sample",
        manifest_path=None,
    )
    assert job.camera_id == "sample"
    assert job.source_path == clip


def test_directory_upload_manifest_requires_exact_camera_and_time_mapping(
    tmp_path: pathlib.Path,
) -> None:
    clips_dir = tmp_path / "clips"
    clips_dir.mkdir()
    first = clips_dir / "first.mp4"
    second = clips_dir / "second.mp4"
    first.touch()
    second.touch()
    manifest = tmp_path / "wall-starts.json"
    manifest.write_text(
        """
        {
          "first.mp4": {
            "camera_id": "sample",
            "wall_start": "2026-08-03T09:00:00-04:00"
          },
          "second.mp4": {
            "camera_id": "sample",
            "wall_start": "2026-08-04T10:30:00-04:00"
          }
        }
        """
    )

    jobs = _resolve_upload_jobs(
        clips_dir,
        [first, second],
        wall_start=None,
        camera_id=None,
        manifest_path=str(manifest),
    )
    assert [job.source_path for job in jobs] == [first, second]
    assert jobs[0].wall_start.hour == 9
    assert all(job.camera_id == "sample" for job in jobs)

    manifest.write_text(
        '{"first.mp4": {"camera_id": "sample", "wall_start": "2026-08-03T09:00:00-04:00"}}'
    )
    with pytest.raises(ValueError, match="missing.*second.mp4"):
        _resolve_upload_jobs(
            clips_dir,
            [first, second],
            wall_start=None,
            camera_id=None,
            manifest_path=str(manifest),
        )


# ---------------------------------------------------------------------------
# SiteAgent — error path (tracker mocked, no model required)
# ---------------------------------------------------------------------------


def test_agent_run_nonexistent_clip_returns_failed(tmp_path: pathlib.Path):
    """A missing file must return ClipResult(succeeded=False) not raise."""
    agent = _make_agent(tmp_path)
    try:
        result = agent.run_upload(_job(tmp_path / "does_not_exist.mp4"))
    finally:
        agent.close()

    assert result.succeeded is False
    assert result.error is not None
    assert len(result.error) > 0
    assert result.frames_processed == 0


def test_agent_requires_timezone_aware_upload_start(tmp_path: pathlib.Path):
    agent = _make_agent(tmp_path)
    try:
        with pytest.raises(ValueError, match="timezone-aware"):
            agent.run_upload(
                _job(
                    tmp_path / "upload.mp4",
                    wall_start=_WALL_START.replace(tzinfo=None),
                )
            )
        agent._tracker.reset.assert_not_called()
    finally:
        agent.close()


def test_agent_rejects_upload_bound_to_different_camera(
    tmp_path: pathlib.Path,
) -> None:
    agent = _make_agent(tmp_path)
    try:
        with pytest.raises(ValueError, match="does not match.*camera 'sample'"):
            agent.run_upload(_job("other-camera.mp4", camera_id="camera-b"))
        agent._tracker.reset.assert_not_called()
    finally:
        agent.close()


def test_agent_resets_tracker_for_each_independent_upload(
    tmp_path: pathlib.Path,
):
    agent = _make_agent(tmp_path)
    capture = MagicMock()
    capture.recover_interrupted.return_value = []
    capture.recovery_errors = ()
    capture.process_frame.return_value = []
    capture.flush.return_value = []
    try:
        with (
            patch("warehouse_vpc.agent.agent.EvidenceCapture", return_value=capture),
            patch(
                "warehouse_vpc.agent.agent.EvidenceIdentityContext.for_upload_path",
                return_value=_TEST_IDENTITY,
            ),
            patch("warehouse_vpc.ingestion.FileFrameSource", _OneFrameSource),
        ):
            first = agent.run_upload(_job("first.mp4"))
            second = agent.run_upload(_job("second.mp4"))

        assert first.succeeded
        assert second.succeeded
        assert agent._tracker.reset.call_count == 2
        expected_wall_time = _WALL_START + datetime.timedelta(seconds=12.5)
        assert all(
            call.args[2] == expected_wall_time for call in capture.process_frame.call_args_list
        )
    finally:
        agent.close()


def test_agent_uses_effective_source_fps_for_evidence_timing(
    tmp_path: pathlib.Path,
) -> None:
    class SixFpsSource(_OneFrameSource):
        def __init__(self, path: str, target_fps: float | None = None) -> None:
            super().__init__(path, target_fps)
            self.effective_fps = 6.0

    agent = _make_agent(tmp_path)
    capture = MagicMock()
    capture.process_frame.return_value = []
    capture.flush.return_value = []
    ring_buffer = MagicMock()
    buffer_seconds = (
        agent._evidence_config.pre_roll_s
        + agent._procedure.timing.min_duration_s
        + agent._evidence_config.max_post_activation_s
        + 5.0
    )
    try:
        with (
            patch(
                "warehouse_vpc.agent.agent.EvidenceIdentityContext.for_upload_path",
                return_value=_TEST_IDENTITY,
            ),
            patch("warehouse_vpc.ingestion.FileFrameSource", SixFpsSource),
            patch(
                "warehouse_vpc.agent.agent.FrameRingBuffer",
                return_value=ring_buffer,
            ) as ring_type,
            patch(
                "warehouse_vpc.agent.agent.EvidenceCapture",
                return_value=capture,
            ) as capture_type,
        ):
            result = agent.run_upload(_job("six-fps.mp4"))

        assert result.succeeded
        ring_type.assert_called_once_with(max_frames=math.ceil(buffer_seconds * 6.0))
        assert capture_type.call_args.kwargs["fps"] == 6.0
        assert capture_type.call_args.kwargs["ring_buffer"] is ring_buffer
    finally:
        agent.close()


def test_agent_registers_exact_location_profile(tmp_path: pathlib.Path):
    agent = _make_agent(tmp_path)
    try:
        row = agent._store._con.execute(
            """
            SELECT location_profile_id, version, content_hash
            FROM location_profiles
            """
        ).fetchone()
        assert row == (
            agent._profile.location_profile_id,
            agent._profile.version,
            agent._profile.content_hash,
        )
    finally:
        agent.close()


def test_agent_persists_finalized_event_before_reading_next_frame(
    tmp_path: pathlib.Path,
):
    """A later source failure must not orphan an already-finalized event."""
    agent = _make_agent(tmp_path)
    record = _record_for_agent(agent)
    capture = MagicMock()
    capture.recover_interrupted.return_value = []
    capture.recovery_errors = ()
    capture.process_frame.return_value = [record]
    capture.flush.return_value = []
    observed: dict[str, int] = {}

    class Source(_OneFrameSource):
        @staticmethod
        def after_frame() -> None:
            observed["db_events_before_next_frame"] = agent._store.summary()["total"]
            raise RuntimeError("decoder failed after first frame")

    try:
        with (
            patch("warehouse_vpc.agent.agent.EvidenceCapture", return_value=capture),
            patch(
                "warehouse_vpc.agent.agent.EvidenceIdentityContext.for_upload_path",
                return_value=_TEST_IDENTITY,
            ),
            patch("warehouse_vpc.ingestion.FileFrameSource", Source),
        ):
            result = agent.run_upload(_job("upload.mp4"))

        assert result.succeeded is False
        assert result.events_captured == 1
        assert observed["db_events_before_next_frame"] == 1
        assert agent._store.summary()["total"] == 1
    finally:
        agent.close()


def test_agent_persists_records_flushed_after_source_failure(
    tmp_path: pathlib.Path,
):
    agent = _make_agent(tmp_path)
    record = _record_for_agent(agent)
    capture = MagicMock()
    capture.recover_interrupted.return_value = []
    capture.recovery_errors = ()
    capture.process_frame.return_value = []
    capture.flush.return_value = [record]

    class Source(_OneFrameSource):
        @staticmethod
        def after_frame() -> None:
            raise RuntimeError("premature decode")

    try:
        with (
            patch("warehouse_vpc.agent.agent.EvidenceCapture", return_value=capture),
            patch(
                "warehouse_vpc.agent.agent.EvidenceIdentityContext.for_upload_path",
                return_value=_TEST_IDENTITY,
            ),
            patch("warehouse_vpc.ingestion.FileFrameSource", Source),
        ):
            result = agent.run_upload(_job("truncated.mp4"))

        assert result.succeeded is False
        assert "premature decode" in result.error
        assert result.events_captured == 1
        assert agent._store.summary()["total"] == 1
        capture.flush.assert_called_once_with(
            12.5,
            CaptureEndReason.SOURCE_FAILURE,
        )
    finally:
        agent.close()


def test_agent_counts_only_records_successfully_inserted(
    tmp_path: pathlib.Path,
):
    agent = _make_agent(tmp_path)
    first = _record_for_agent(agent, event_id="persisted")
    failed_event_id = "evt_" + hashlib.sha256(b"db-failure").hexdigest()[:32]
    second = dataclasses.replace(
        first,
        event_id=failed_event_id,
        occurrence_id="occ_" + failed_event_id.removeprefix("evt_"),
    )
    capture = MagicMock()
    capture.recover_interrupted.return_value = []
    capture.recovery_errors = ()
    capture.process_frame.return_value = [first, second]
    capture.flush.return_value = []
    save_event = agent._store.save_event

    def fail_second(record: EvidenceRecord) -> bool:
        if record.event_id == failed_event_id:
            raise RuntimeError("database unavailable")
        return save_event(record)

    agent._store.save_event = fail_second
    try:
        with (
            patch("warehouse_vpc.agent.agent.EvidenceCapture", return_value=capture),
            patch(
                "warehouse_vpc.agent.agent.EvidenceIdentityContext.for_upload_path",
                return_value=_TEST_IDENTITY,
            ),
            patch("warehouse_vpc.ingestion.FileFrameSource", _OneFrameSource),
            pytest.raises(AgentFatalError, match="database unavailable"),
        ):
            agent.run_upload(_job("upload.mp4"))

        assert agent._store.summary()["total"] == 1
    finally:
        agent.close()


def test_agent_treats_inference_failure_as_fatal(tmp_path: pathlib.Path):
    agent = _make_agent(tmp_path)
    capture = MagicMock()
    capture.recover_interrupted.return_value = []
    capture.recovery_errors = ()
    capture.flush.return_value = []
    agent._tracker.detect.side_effect = RuntimeError("MPS device lost")
    try:
        with (
            patch("warehouse_vpc.agent.agent.EvidenceCapture", return_value=capture),
            patch(
                "warehouse_vpc.agent.agent.EvidenceIdentityContext.for_upload_path",
                return_value=_TEST_IDENTITY,
            ),
            patch("warehouse_vpc.ingestion.FileFrameSource", _OneFrameSource),
            pytest.raises(AgentFatalError, match="Inference failed"),
        ):
            agent.run_upload(_job("upload.mp4"))

        capture.flush.assert_called_once_with(
            0.0,
            CaptureEndReason.SOURCE_FAILURE,
        )
    finally:
        agent.close()


def test_inference_failure_after_activation_persists_failure_flush(
    tmp_path: pathlib.Path,
) -> None:
    agent = _make_agent(tmp_path)
    terminal = dataclasses.replace(
        _record_for_agent(agent),
        event_status=EventStatus.OBSERVATION_LOST,
        event_status_timestamp_s=12.5,
        termination_reason=TerminationReason.SOURCE_FAILURE,
        evidence_status=EvidenceStatus.TRUNCATED,
        evidence_end_reason=EvidenceEndReason.SOURCE_FAILURE,
    )
    activated = dataclasses.replace(
        terminal,
        event_status=EventStatus.OPEN,
        event_status_timestamp_s=None,
        termination_reason=None,
        evidence_status=EvidenceStatus.CAPTURING,
        evidence_end_reason=None,
        clip_start_timestamp_s=None,
        clip_end_timestamp_s=None,
        clip_path=None,
    )
    capture = MagicMock()
    capture.process_frame.return_value = [activated]
    capture.flush.return_value = [terminal]

    class TwoFrameSource(_OneFrameSource):
        def frames(self):
            yield self.frame
            yield dataclasses.replace(_frame(timestamp_s=13.0), index=2)

    agent._tracker.detect.side_effect = [[], RuntimeError("MPS device lost")]
    try:
        with (
            patch("warehouse_vpc.agent.agent.EvidenceCapture", return_value=capture),
            patch(
                "warehouse_vpc.agent.agent.EvidenceIdentityContext.for_upload_path",
                return_value=_TEST_IDENTITY,
            ),
            patch("warehouse_vpc.ingestion.FileFrameSource", TwoFrameSource),
            pytest.raises(AgentFatalError, match="Inference failed"),
        ):
            agent.run_upload(_job("upload.mp4"))

        capture.flush.assert_called_once_with(
            12.5,
            CaptureEndReason.SOURCE_FAILURE,
        )
        row = agent._store._con.execute(
            """
            SELECT event_status, termination_reason, evidence_status,
                   evidence_end_reason
            FROM events
            """
        ).fetchone()
        assert row == (
            EventStatus.OBSERVATION_LOST.value,
            TerminationReason.SOURCE_FAILURE.value,
            EvidenceStatus.TRUNCATED.value,
            EvidenceEndReason.SOURCE_FAILURE.value,
        )
        assert (
            agent._store._con.execute("SELECT COUNT(*) FROM event_transitions").fetchone()[0] == 2
        )
    finally:
        agent.close()


def test_agent_treats_evidence_initialization_failure_as_fatal(
    tmp_path: pathlib.Path,
):
    agent = _make_agent(tmp_path)
    try:
        with (
            patch(
                "warehouse_vpc.agent.agent.EvidenceCapture",
                side_effect=OSError("evidence disk unavailable"),
            ),
            patch(
                "warehouse_vpc.agent.agent.EvidenceIdentityContext.for_upload_path",
                return_value=_TEST_IDENTITY,
            ),
            patch("warehouse_vpc.ingestion.FileFrameSource", _OneFrameSource),
            pytest.raises(AgentFatalError, match="evidence disk unavailable"),
        ):
            agent.run_upload(_job("upload.mp4"))
    finally:
        agent.close()


def test_agent_rejects_frame_dimensions_outside_location_profile(
    tmp_path: pathlib.Path,
):
    agent = _make_agent(tmp_path)
    capture = MagicMock()
    capture.recover_interrupted.return_value = []
    capture.recovery_errors = ()
    capture.flush.return_value = []

    class WrongResolutionSource(_OneFrameSource):
        frame = _frame(width=768, height=432)

    try:
        with (
            patch("warehouse_vpc.agent.agent.EvidenceCapture", return_value=capture),
            patch(
                "warehouse_vpc.agent.agent.EvidenceIdentityContext.for_upload_path",
                return_value=_TEST_IDENTITY,
            ),
            patch("warehouse_vpc.ingestion.FileFrameSource", WrongResolutionSource),
        ):
            result = agent.run_upload(_job("wrong-resolution.mp4"))

        assert result.succeeded is False
        assert "expects 1280x720" in result.error
        assert "emitted 768x432" in result.error
        assert result.frames_processed == 0
        assert result.events_captured == 0
        agent._tracker.detect.assert_not_called()
        capture.flush.assert_called_once_with(
            0.0,
            CaptureEndReason.SOURCE_FAILURE,
        )
    finally:
        agent.close()


def test_agent_recovers_and_persists_pending_package_during_startup_without_clip(
    tmp_path: pathlib.Path,
):
    seed_agent = _make_agent(tmp_path)
    recovered = _record_for_agent(seed_agent, event_id="startup-recovered")
    seed_agent.close()

    event_dir = tmp_path / "events" / recovered.event_id
    event_dir.mkdir()
    serialized = json.dumps(recovered.to_dict(), indent=2)
    (event_dir / "record.json").write_text(serialized)
    marker = event_dir / ".store.pending.json"
    marker.write_text(serialized)

    recovered_agent = _make_agent(tmp_path)
    try:
        assert recovered_agent._store.summary()["total"] == 1
        assert not marker.exists()
        assert not (tmp_path / "events" / ".runs").exists()
    finally:
        recovered_agent.close()


def test_agent_refuses_startup_when_recovery_requires_operator_attention(
    tmp_path: pathlib.Path,
) -> None:
    with (
        patch("warehouse_vpc.agent.agent.EvidenceRecovery") as recovery_type,
        pytest.raises(AgentFatalError, match="requires operator attention"),
    ):
        recovery_type.return_value.recover.return_value = RecoveryResult(
            (),
            ("package requires operator attention",),
        )
        _make_agent(tmp_path)


def test_agent_runs_recovery_once_at_startup_not_before_each_upload(
    tmp_path: pathlib.Path,
) -> None:
    with patch("warehouse_vpc.agent.agent.EvidenceRecovery") as recovery_type:
        recovery_type.return_value.recover.return_value = RecoveryResult((), ())
        agent = _make_agent(tmp_path)

    capture = MagicMock()
    capture.process_frame.return_value = []
    capture.flush.return_value = []
    try:
        with (
            patch("warehouse_vpc.agent.agent.EvidenceCapture", return_value=capture),
            patch(
                "warehouse_vpc.agent.agent.EvidenceIdentityContext.for_upload_path",
                return_value=_TEST_IDENTITY,
            ),
            patch("warehouse_vpc.ingestion.FileFrameSource", _OneFrameSource),
        ):
            agent.run_upload(_job("first.mp4"))
            agent.run_upload(_job("second.mp4"))

        recovery_type.assert_called_once_with(str(tmp_path / "events"))
        recovery_type.return_value.recover.assert_called_once_with()
    finally:
        agent.close()


def test_cli_reports_camera_binding_rejection_as_recoverable_failure(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    clip = tmp_path / "upload.mp4"
    clip.touch()
    agent = MagicMock()
    agent.run_upload.side_effect = ValueError("camera binding mismatch")
    monkeypatch.setattr(
        "sys.argv",
        [
            "agent.py",
            "--clips",
            str(clip),
            "--camera-id",
            "camera-b",
            "--wall-start",
            "2026-08-03T09:00:00-04:00",
            "--db",
            str(tmp_path / "review.db"),
            "--events-dir",
            str(tmp_path / "events"),
        ],
    )

    with patch("scripts.agent.SiteAgent.from_config", return_value=agent):
        assert agent_main() == 1

    assert "REJECTED — camera binding mismatch" in capsys.readouterr().out
    agent.close.assert_called_once_with()


def test_cli_reports_startup_failure_without_unhandled_exception(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    clip = tmp_path / "upload.mp4"
    clip.touch()
    monkeypatch.setattr(
        "sys.argv",
        [
            "agent.py",
            "--clips",
            str(clip),
            "--camera-id",
            "sample",
            "--wall-start",
            "2026-08-03T09:00:00-04:00",
            "--db",
            str(tmp_path / "review.db"),
            "--events-dir",
            str(tmp_path / "events"),
        ],
    )

    with patch(
        "scripts.agent.SiteAgent.from_config",
        side_effect=AgentFatalError("MPS is unavailable"),
    ):
        assert agent_main() == 2

    output = capsys.readouterr().out
    assert "FATAL — site agent startup failed: MPS is unavailable" in output
    assert "Traceback" not in output


def test_cli_refuses_an_unsafe_edge_installation_root_before_starting_agent(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    clip = tmp_path / "upload.mp4"
    clip.touch()
    target = tmp_path / "edge-target"
    target.mkdir()
    unsafe_root = tmp_path / "edge-link"
    unsafe_root.symlink_to(target, target_is_directory=True)
    monkeypatch.setattr(
        "sys.argv",
        [
            "agent.py",
            "--clips",
            str(clip),
            "--camera-id",
            "sample",
            "--wall-start",
            "2026-08-03T09:00:00-04:00",
            "--db",
            str(tmp_path / "review.db"),
            "--events-dir",
            str(tmp_path / "events"),
            "--edge-state-dir",
            str(unsafe_root),
        ],
    )

    with patch("scripts.agent.SiteAgent.from_config") as create_agent:
        assert agent_main() == 2

    output = capsys.readouterr().out
    assert "FATAL — protected edge installation startup failed" in output
    assert "Traceback" not in output
    create_agent.assert_not_called()


def test_cooperative_shutdown_flushes_and_persists_at_last_frame(
    tmp_path: pathlib.Path,
):
    agent = _make_agent(tmp_path)
    record = _record_for_agent(agent)
    capture = MagicMock()
    capture.recover_interrupted.return_value = []
    capture.recovery_errors = ()
    capture.flush.return_value = [record]

    def request_shutdown(*_args: object) -> list[EvidenceRecord]:
        agent.request_shutdown(signal.SIGTERM)
        return []

    capture.process_frame.side_effect = request_shutdown
    try:
        with (
            patch("warehouse_vpc.agent.agent.EvidenceCapture", return_value=capture),
            patch(
                "warehouse_vpc.agent.agent.EvidenceIdentityContext.for_upload_path",
                return_value=_TEST_IDENTITY,
            ),
            patch("warehouse_vpc.ingestion.FileFrameSource", _OneFrameSource),
        ):
            result = agent.run_upload(_job("upload.mp4"))

        assert result.interrupted
        assert not result.succeeded
        assert result.frames_processed == 1
        assert result.events_captured == 1
        assert agent.shutdown_signal == signal.SIGTERM
        capture.flush.assert_called_once_with(
            12.5,
            CaptureEndReason.SHUTDOWN,
        )
        assert agent._store.summary()["total"] == 1
    finally:
        agent.close()


def test_cooperative_shutdown_flush_failure_is_fatal(
    tmp_path: pathlib.Path,
):
    agent = _make_agent(tmp_path)
    capture = MagicMock()
    capture.recover_interrupted.return_value = []
    capture.recovery_errors = ()
    capture.flush.side_effect = OSError("disk full")

    def request_shutdown(*_args: object) -> list[EvidenceRecord]:
        agent.request_shutdown(signal.SIGINT)
        return []

    capture.process_frame.side_effect = request_shutdown
    try:
        with (
            patch("warehouse_vpc.agent.agent.EvidenceCapture", return_value=capture),
            patch(
                "warehouse_vpc.agent.agent.EvidenceIdentityContext.for_upload_path",
                return_value=_TEST_IDENTITY,
            ),
            patch("warehouse_vpc.ingestion.FileFrameSource", _OneFrameSource),
            pytest.raises(AgentFatalError, match="disk full"),
        ):
            agent.run_upload(_job("upload.mp4"))
    finally:
        agent.close()


# ---------------------------------------------------------------------------
# Integration tests (skipped unless -m integration)
# ---------------------------------------------------------------------------


def _make_agent_from_config(
    tmp_path: pathlib.Path, db_path: pathlib.Path | None = None
) -> SiteAgent:
    return SiteAgent.from_config(
        camera_config="config/cameras/sample.json",
        detector_config="config/detector.json",
        profile_config="config/cameras/sample_profile.json",
        procedure_config="config/templates/w_saf_004.json",
        evidence_config=EvidenceConfig(
            pre_roll_s=2.0,
            post_resolution_s=1.0,
            max_post_activation_s=10.0,
            output_dir=str(tmp_path / "events"),
        ),
        db_path=str(db_path or tmp_path / "test.db"),
    )


@pytest.mark.integration
def test_agent_run_sample_clip_succeeds(tmp_path: pathlib.Path):
    """Full pipeline run on sample.mp4 — requires model weights."""
    clip = pathlib.Path("data/clips/sample.mp4")
    if not clip.exists():
        pytest.skip("data/clips/sample.mp4 not present")

    agent = _make_agent_from_config(tmp_path)
    try:
        result = agent.run_upload(_job(clip))
    finally:
        agent.close()

    assert result.succeeded is True
    assert result.frames_processed > 0
    assert result.events_captured > 0


@pytest.mark.integration
def test_agent_events_saved_to_db(tmp_path: pathlib.Path):
    """Events from a successful run appear in the DB."""
    clip = pathlib.Path("data/clips/sample.mp4")
    if not clip.exists():
        pytest.skip("data/clips/sample.mp4 not present")

    db_path = tmp_path / "test.db"
    agent = _make_agent_from_config(tmp_path, db_path)
    try:
        result = agent.run_upload(_job(clip))
    finally:
        agent.close()

    store = ReviewStore(db_path)
    summary = store.summary()
    trace = store._con.execute(
        """
        SELECT location_profile_id, location_profile_version,
               location_profile_hash, event_schema_version,
               procedure_hash, procedure_snapshot_path,
               source_kind, source_asset_id, processing_run_id,
               stream_session_id, occurrence_id, event_id
        FROM events
        LIMIT 1
        """
    ).fetchone()
    store.close()

    assert result.events_captured > 0
    assert summary["total"] == result.events_captured
    assert trace[:4] == (
        "sample-camera-profile",
        1,
        agent._profile.content_hash,
        5,
    )
    assert trace[4] == agent._procedure.content_hash
    assert pathlib.Path(trace[5]).name == "procedure.json"
    assert trace[6] == "UPLOAD"
    assert trace[7] == upload_asset_id(clip)
    assert trace[8].startswith("run_")
    assert trace[9] is None
    assert trace[10].startswith("occ_")
    assert trace[11].startswith("evt_")


@pytest.mark.integration
def test_agent_consecutive_clips_accumulate_in_db(tmp_path: pathlib.Path):
    """Events from two different clips are both persisted in the same DB.

    Independent inference runs intentionally create distinct event identities,
    while ByteTrack must restart from clean temporal state for each upload.
    """
    clip = pathlib.Path("data/clips/sample.mp4")
    if not clip.exists():
        pytest.skip("data/clips/sample.mp4 not present")

    db_path = tmp_path / "test.db"
    agent = _make_agent_from_config(tmp_path, db_path)
    original_reset = agent._tracker.reset
    reset_observations: list[tuple[bool, bool]] = []

    def observed_reset() -> None:
        predictor = getattr(agent._tracker._model, "predictor", None)
        trackers = getattr(predictor, "trackers", ())
        had_temporal_state = any(
            tracker.frame_id > 0
            or tracker.tracked_stracks
            or tracker.lost_stracks
            or tracker.removed_stracks
            for tracker in trackers
        )
        original_reset()
        reset_observations.append(
            (
                had_temporal_state,
                all(
                    tracker.frame_id == 0
                    and not tracker.tracked_stracks
                    and not tracker.lost_stracks
                    and not tracker.removed_stracks
                    for tracker in trackers
                ),
            )
        )

    agent._tracker.reset = observed_reset
    try:
        r1 = agent.run_upload(_job(clip))
        r2 = agent.run_upload(_job(clip))
    finally:
        agent.close()

    store = ReviewStore(db_path)
    total = store.summary()["total"]
    processing_run_ids = [
        row[0]
        for row in store._con.execute(
            """
            SELECT processing_run_id
            FROM events
            ORDER BY created_at, event_id
            """
        )
    ]
    store.close()

    # Both runs must succeed; all events must be saved.
    assert r1.succeeded
    assert r2.succeeded
    assert r1.events_captured > 0
    assert r2.events_captured > 0
    assert total == r1.events_captured + r2.events_captured
    assert len(reset_observations) == 2
    assert reset_observations[1] == (True, True)
    assert len(set(processing_run_ids)) == 2
