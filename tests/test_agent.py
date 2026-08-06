"""L9-03: Unit tests for the site agent layer.

Pure unit tests (no model, no real clip) cover:
  - ClipResult model: succeeded property, fields
  - SiteAgent.run() error path: non-existent file returns ClipResult with
    succeeded=False and a non-empty error string (tracker is mocked so the
    model weights are never loaded)

Integration tests (require model weights + sample clip) are marked
@pytest.mark.integration and skipped by default.  Run with:
    uv run pytest tests/test_agent.py -v -m integration
"""
from __future__ import annotations

import dataclasses
import pathlib
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

from warehouse_vpc.agent.agent import ClipResult, SiteAgent
from warehouse_vpc.common.types import Frame
from warehouse_vpc.evidence import EvidenceConfig, EvidenceRecord
from warehouse_vpc.review.store import ReviewStore
from warehouse_vpc.vpd.model import EventOutcome, ProcedureMode


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_agent(tmp_path: pathlib.Path) -> SiteAgent:
    """Construct a SiteAgent with a stubbed tracker (no model weights needed)."""
    from warehouse_vpc.common.config import load_detector_config, load_ingestion_config
    from warehouse_vpc.vpd import load_procedure_config
    from warehouse_vpc.zones import load_location_profile

    cam = load_ingestion_config("config/cameras/sample.json")
    det = load_detector_config("config/detector.json")
    profile = load_location_profile("config/cameras/sample_profile.json")
    procedure = load_procedure_config("config/templates/w_saf_004.json")

    ev_config = EvidenceConfig(
        pre_roll_s=2.0, post_roll_s=1.0,
        output_dir=str(tmp_path / "events"),
    )

    # Patch YoloTracker so model weights are never touched.
    with patch("warehouse_vpc.agent.agent.YoloTracker") as MockTracker:
        tracker_instance = MagicMock()
        tracker_instance.class_names = ["person", "forklift"]
        MockTracker.return_value = tracker_instance

        agent = SiteAgent(
            cam_config=cam,
            det_config=det,
            profile=profile,
            procedure=procedure,
            evidence_config=ev_config,
            db_path=str(tmp_path / "test.db"),
        )

    return agent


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


def _record_for_agent(
    agent: SiteAgent,
    *,
    event_id: str = "event-1",
) -> EvidenceRecord:
    return EvidenceRecord(
        event_id=event_id,
        camera_id=agent._profile.camera_id,
        procedure_id=agent._procedure.procedure_id,
        procedure_version=agent._procedure.version,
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
        exit_timestamp_s=12.5,
        dwell_s=7.5,
        wall_time_violation="2026-08-06T12:00:08+00:00",
        created_at="2026-08-06T12:00:13+00:00",
        clip_path=f"data/events/{event_id}/clip.mp4",
        overlay_path=f"data/events/{event_id}/overlay.jpg",
        location_profile_snapshot_path=(
            f"data/events/{event_id}/location_profile.json"
        ),
    )


class _OneFrameSource:
    """Context-managed source used to control post-frame behavior in tests."""

    frame = _frame()
    after_frame = None

    def __init__(self, path: str, target_fps: float | None = None) -> None:
        self.path = path
        self.target_fps = target_fps

    def __enter__(self) -> _OneFrameSource:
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
    r = ClipResult(source_path="clip.mp4", frames_processed=100, events_captured=2)
    assert r.succeeded is True
    assert r.error is None


def test_clip_result_failed_when_error_set():
    r = ClipResult(
        source_path="clip.mp4",
        frames_processed=0,
        events_captured=0,
        error="File not found",
    )
    assert r.succeeded is False
    assert r.error == "File not found"


def test_clip_result_zero_events_is_still_success():
    r = ClipResult(source_path="clip.mp4", frames_processed=50, events_captured=0)
    assert r.succeeded is True
    assert r.events_captured == 0


def test_clip_result_fields_preserved():
    r = ClipResult(source_path="/data/clips/test.mp4", frames_processed=300, events_captured=3)
    assert r.source_path == "/data/clips/test.mp4"
    assert r.frames_processed == 300
    assert r.events_captured == 3


# ---------------------------------------------------------------------------
# SiteAgent — error path (tracker mocked, no model required)
# ---------------------------------------------------------------------------

def test_agent_run_nonexistent_clip_returns_failed(tmp_path: pathlib.Path):
    """A missing file must return ClipResult(succeeded=False) not raise."""
    agent = _make_agent(tmp_path)
    try:
        result = agent.run(tmp_path / "does_not_exist.mp4")
    finally:
        agent.close()

    assert result.succeeded is False
    assert result.error is not None
    assert len(result.error) > 0
    assert result.frames_processed == 0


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
            patch("warehouse_vpc.ingestion.FileFrameSource", Source),
        ):
            result = agent.run("upload.mp4")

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
    capture.process_frame.return_value = []
    capture.flush.return_value = [record]

    class Source(_OneFrameSource):
        @staticmethod
        def after_frame() -> None:
            raise RuntimeError("premature decode")

    try:
        with (
            patch("warehouse_vpc.agent.agent.EvidenceCapture", return_value=capture),
            patch("warehouse_vpc.ingestion.FileFrameSource", Source),
        ):
            result = agent.run("truncated.mp4")

        assert result.succeeded is False
        assert "premature decode" in result.error
        assert result.events_captured == 1
        assert agent._store.summary()["total"] == 1
        capture.flush.assert_called_once_with(12.5)
    finally:
        agent.close()


def test_agent_counts_only_records_successfully_inserted(
    tmp_path: pathlib.Path,
):
    agent = _make_agent(tmp_path)
    first = _record_for_agent(agent, event_id="persisted")
    second = dataclasses.replace(first, event_id="db-failure")
    capture = MagicMock()
    capture.process_frame.return_value = [first, second]
    capture.flush.return_value = []
    save_event = agent._store.save_event

    def fail_second(record: EvidenceRecord) -> bool:
        if record.event_id == "db-failure":
            raise RuntimeError("database unavailable")
        return save_event(record)

    agent._store.save_event = fail_second
    try:
        with (
            patch("warehouse_vpc.agent.agent.EvidenceCapture", return_value=capture),
            patch("warehouse_vpc.ingestion.FileFrameSource", _OneFrameSource),
        ):
            result = agent.run("upload.mp4")

        assert result.succeeded is False
        assert "database unavailable" in result.error
        assert result.frames_processed == 1
        assert result.events_captured == 1
        assert agent._store.summary()["total"] == 1
    finally:
        agent.close()


def test_agent_rejects_frame_dimensions_outside_location_profile(
    tmp_path: pathlib.Path,
):
    agent = _make_agent(tmp_path)
    capture = MagicMock()
    capture.flush.return_value = []

    class WrongResolutionSource(_OneFrameSource):
        frame = _frame(width=768, height=432)

    try:
        with (
            patch("warehouse_vpc.agent.agent.EvidenceCapture", return_value=capture),
            patch("warehouse_vpc.ingestion.FileFrameSource", WrongResolutionSource),
        ):
            result = agent.run("wrong-resolution.mp4")

        assert result.succeeded is False
        assert "expects 1280x720" in result.error
        assert "emitted 768x432" in result.error
        assert result.frames_processed == 0
        assert result.events_captured == 0
        agent._tracker.detect.assert_not_called()
        capture.flush.assert_called_once_with(0.0)
    finally:
        agent.close()


def test_signal_flush_uses_last_frame_timestamp_and_persists(
    tmp_path: pathlib.Path,
):
    db_path = tmp_path / "test.db"
    agent = _make_agent(tmp_path)
    record = _record_for_agent(agent)
    capture = MagicMock()
    capture.flush.return_value = [record]
    agent._active_capture = capture
    agent._last_timestamp_s = 44.25

    with pytest.raises(SystemExit) as exc_info:
        agent._handle_signal(2, None)

    assert exc_info.value.code == 0
    capture.flush.assert_called_once_with(44.25)

    store = ReviewStore(db_path)
    try:
        assert store.summary()["total"] == 1
    finally:
        store.close()


# ---------------------------------------------------------------------------
# Integration tests (skipped unless -m integration)
# ---------------------------------------------------------------------------

def _make_agent_from_config(tmp_path: pathlib.Path, db_path: pathlib.Path | None = None) -> SiteAgent:
    return SiteAgent.from_config(
        camera_config="config/cameras/sample.json",
        detector_config="config/detector.json",
        profile_config="config/cameras/sample_profile.json",
        procedure_config="config/templates/w_saf_004.json",
        evidence_config=EvidenceConfig(
            pre_roll_s=2.0, post_roll_s=1.0,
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
        result = agent.run(clip)
    finally:
        agent.close()

    assert result.succeeded is True
    assert result.frames_processed > 0


@pytest.mark.integration
def test_agent_events_saved_to_db(tmp_path: pathlib.Path):
    """Events from a successful run appear in the DB."""
    clip = pathlib.Path("data/clips/sample.mp4")
    if not clip.exists():
        pytest.skip("data/clips/sample.mp4 not present")

    db_path = tmp_path / "test.db"
    agent = _make_agent_from_config(tmp_path, db_path)
    try:
        result = agent.run(clip)
    finally:
        agent.close()

    store = ReviewStore(db_path)
    summary = store.summary()
    trace = store._con.execute(
        """
        SELECT location_profile_id, location_profile_version,
               location_profile_hash, event_schema_version
        FROM events
        LIMIT 1
        """
    ).fetchone()
    store.close()

    assert summary["total"] == result.events_captured
    if result.events_captured:
        assert trace == (
            "sample-camera-profile",
            1,
            agent._profile.content_hash,
            2,
        )


@pytest.mark.integration
def test_agent_consecutive_clips_accumulate_in_db(tmp_path: pathlib.Path):
    """Events from two different clips are both persisted in the same DB.

    Note: ByteTrack assigns track IDs non-deterministically across separate
    agent instances, so the same clip processed twice yields different event_ids.
    Store-level INSERT OR IGNORE idempotency is tested at the unit level in
    test_review.py::test_store_save_event_is_idempotent.
    """
    clip = pathlib.Path("data/clips/sample.mp4")
    if not clip.exists():
        pytest.skip("data/clips/sample.mp4 not present")

    db_path = tmp_path / "test.db"
    agent = _make_agent_from_config(tmp_path, db_path)
    try:
        r1 = agent.run(clip)
        r2 = agent.run(clip)
    finally:
        agent.close()

    store = ReviewStore(db_path)
    total = store.summary()["total"]
    store.close()

    # Both runs must succeed; all events must be saved.
    assert r1.succeeded
    assert r2.succeeded
    assert total == r1.events_captured + r2.events_captured
