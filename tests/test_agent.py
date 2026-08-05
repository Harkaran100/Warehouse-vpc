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

import pathlib
from unittest.mock import MagicMock, patch

import pytest

from warehouse_vpc.agent.agent import ClipResult, SiteAgent
from warehouse_vpc.common.config import DetectorConfig, IngestionConfig
from warehouse_vpc.evidence import EvidenceConfig, FrameRingBuffer
from warehouse_vpc.review.store import ReviewStore
from warehouse_vpc.vpd.evaluator import ProcedureEvaluator
from warehouse_vpc.vpd.model import ProcedureConfig
from warehouse_vpc.vpd.schedule import Schedule
from warehouse_vpc.zones.model import LocationProfile, Zone


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_agent(tmp_path: pathlib.Path) -> SiteAgent:
    """Construct a SiteAgent with a stubbed tracker (no model weights needed)."""
    from warehouse_vpc.common.config import load_detector_config, load_ingestion_config
    from warehouse_vpc.vpd import load_procedure_config, load_schedule
    from warehouse_vpc.zones import load_location_profile

    cam = load_ingestion_config("config/cameras/sample.json")
    det = load_detector_config("config/detector.json")
    profile = load_location_profile("config/cameras/sample_zones.json")
    procedure = load_procedure_config("config/templates/w_saf_004.json")
    schedule = load_schedule("config/cameras/sample_schedule.json")
    zone = profile.zone(procedure.zone_ref.zone_id)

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
            schedule=schedule,
            zone=zone,
            evidence_config=ev_config,
            db_path=str(tmp_path / "test.db"),
        )

    return agent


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


# ---------------------------------------------------------------------------
# Integration tests (skipped unless -m integration)
# ---------------------------------------------------------------------------

def _make_agent_from_config(tmp_path: pathlib.Path, db_path: pathlib.Path | None = None) -> SiteAgent:
    return SiteAgent.from_config(
        camera_config="config/cameras/sample.json",
        detector_config="config/detector.json",
        zones_config="config/cameras/sample_zones.json",
        schedule_config="config/cameras/sample_schedule.json",
        procedure_config="config/templates/w_saf_004.json",
        evidence_config=EvidenceConfig(
            pre_roll_s=2.0, post_roll_s=1.0,
            output_dir=str(tmp_path / "events"),
        ),
        db_path=str(db_path or tmp_path / "test.db"),
    )


@pytest.mark.integration
def test_agent_run_sample_clip_succeeds(tmp_path: pathlib.Path):
    """Full pipeline run on sample1.mp4 — requires model weights."""
    clip = pathlib.Path("data/clips/sample1.mp4")
    if not clip.exists():
        pytest.skip("data/clips/sample1.mp4 not present")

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
    clip = pathlib.Path("data/clips/sample1.mp4")
    if not clip.exists():
        pytest.skip("data/clips/sample1.mp4 not present")

    db_path = tmp_path / "test.db"
    agent = _make_agent_from_config(tmp_path, db_path)
    try:
        result = agent.run(clip)
    finally:
        agent.close()

    store = ReviewStore(db_path)
    summary = store.summary()
    store.close()

    assert summary["total"] == result.events_captured


@pytest.mark.integration
def test_agent_consecutive_clips_accumulate_in_db(tmp_path: pathlib.Path):
    """Events from two different clips are both persisted in the same DB.

    Note: ByteTrack assigns track IDs non-deterministically across separate
    agent instances, so the same clip processed twice yields different event_ids.
    Store-level INSERT OR IGNORE idempotency is tested at the unit level in
    test_review.py::test_store_save_event_is_idempotent.
    """
    clip = pathlib.Path("data/clips/sample1.mp4")
    if not clip.exists():
        pytest.skip("data/clips/sample1.mp4 not present")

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
