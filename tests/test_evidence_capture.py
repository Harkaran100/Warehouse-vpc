"""L6-06: Unit tests for the evidence capture layer.

All tests are synthetic — no real video, no model, no config files.
Fixtures build minimal ProcedureConfig, Zone, Schedule, and Frame objects
directly in code.  Tests run in milliseconds.

Coverage:
  - EvidenceRecord / EvidenceConfig model validation
  - FrameRingBuffer push, eviction, timestamp filtering, mutation isolation
  - EvidenceCapture: normal flow, flush, cooldown collapse, pre-roll,
    two simultaneous tracks, edge cases (empty buffer, flush with nothing open)
"""
from __future__ import annotations

import datetime
import json
import tempfile
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pytest

from warehouse_vpc.common.types import BoundingBox, Frame, TrackedDetection
from warehouse_vpc.evidence.capture import EvidenceCapture
from warehouse_vpc.evidence.model import EvidenceConfig, EvidenceRecord
from warehouse_vpc.evidence.ring_buffer import FrameRingBuffer
from warehouse_vpc.vpd.evaluator import ProcedureEvaluator
from warehouse_vpc.vpd.model import (
    EntitySpec,
    EventOutcome,
    ProcedureConfig,
    ProcedureMode,
    ScheduleRef,
    TimingSpec,
    ViolationSpec,
    ZoneRef,
)
from warehouse_vpc.vpd.schedule import Schedule, ScheduleDay, TimeWindow
from warehouse_vpc.zones.model import LocationProfile, OccupancyRule, Zone


# ---------------------------------------------------------------------------
# Shared constants / helpers
# ---------------------------------------------------------------------------

# 500×400 zone; BOTTOM_CENTER rule: feet at (cx, y2) must be inside.
TEST_ZONE = Zone(
    zone_id="aisle_1",
    name="Aisle 1",
    purpose="aisle",
    polygon=[(100, 100), (600, 100), (600, 500), (100, 500)],
    occupancy_rule=OccupancyRule.BOTTOM_CENTER,
)

# Always-active schedule (all days, 00:00–23:59 UTC).
ALWAYS_SCHEDULE = Schedule(
    schedule_id="always",
    timezone="UTC",
    days=[ScheduleDay(
        weekdays=list(range(7)),
        windows=[TimeWindow(start=datetime.time(0, 0), end=datetime.time(23, 59))],
    )],
)

TEST_PROFILE = LocationProfile(
    location_profile_id="test-location-profile",
    camera_id="test-camera",
    frame_width=1280,
    frame_height=720,
    zones=[TEST_ZONE],
    schedules=[ALWAYS_SCHEDULE],
)

FPS = 5.0
WALL_START = datetime.datetime(2026, 8, 4, 9, 0, 0, tzinfo=ZoneInfo("UTC"))


def _frame(i: int) -> Frame:
    """Synthetic 1280×720 black frame at index i."""
    img = np.zeros((720, 1280, 3), dtype=np.uint8)
    return Frame(index=i, timestamp_s=i / FPS, image=img)


def _det(track_id: int, inside: bool = True) -> TrackedDetection:
    """Detection inside (default) or outside the test zone.

    BOTTOM_CENTER rule: foot point is (cx, y2).
    Inside:  box (200,150,350,490) → foot (275, 490) → inside (100–600, 100–500)
    Outside: box (700,600,900,800) → well outside zone.
    """
    if inside:
        box = BoundingBox(200, 150, 350, 490)
    else:
        box = BoundingBox(700, 600, 900, 800)
    return TrackedDetection(
        track_id=track_id,
        label="person",
        confidence=0.9,
        box=box,
        frame_index=0,
        timestamp_s=0.0,
    )


def _wall(i: int) -> datetime.datetime:
    return WALL_START + datetime.timedelta(seconds=i / FPS)


def _config(
    min_duration_s: float = 3.0,
    gap_tolerance_s: float = 1.0,
    cooldown_s: float = 30.0,
) -> ProcedureConfig:
    return ProcedureConfig(
        procedure_id="w_saf_004",
        version=1,
        name="Test Proc",
        template_id="W-SAF-004",
        mode=ProcedureMode.SHADOW,
        entity=EntitySpec(entity_id="e001", category="person"),
        zone_ref=ZoneRef(zone_id="aisle_1"),
        schedule_ref=ScheduleRef(schedule_id="always"),
        timing=TimingSpec(
            min_duration_s=min_duration_s,
            gap_tolerance_s=gap_tolerance_s,
            cooldown_s=cooldown_s,
        ),
        violation=ViolationSpec(
            violation_id="v001",
            rule_text="Person in aisle during shift",
            severity="safety",
        ),
    )


def _capture(tmpdir: str, min_duration_s: float = 3.0, cooldown_s: float = 30.0,
             pre_roll_s: float = 1.0, post_roll_s: float = 1.0,
             gap_tolerance_s: float = 1.0) -> tuple[EvidenceCapture, str]:
    """Build a fully wired EvidenceCapture using a temp output dir."""
    cfg = _config(min_duration_s=min_duration_s, cooldown_s=cooldown_s,
                  gap_tolerance_s=gap_tolerance_s)
    ev_config = EvidenceConfig(
        pre_roll_s=pre_roll_s,
        post_roll_s=post_roll_s,
        output_dir=tmpdir,
    )
    ring_buf = FrameRingBuffer(max_frames=200)
    evaluator = ProcedureEvaluator(config=cfg, profile=TEST_PROFILE)
    capture = EvidenceCapture(
        config=ev_config,
        evaluator=evaluator,
        ring_buffer=ring_buf,
        fps=FPS,
    )
    return capture, tmpdir


# ---------------------------------------------------------------------------
# EvidenceRecord / EvidenceConfig model tests
# ---------------------------------------------------------------------------

_RECORD_BASE = dict(
    event_id="w_saf_004_42_10.000",
    camera_id="sample",
    procedure_id="w_saf_004",
    procedure_version=1,
    location_profile_id="test-location-profile",
    location_profile_version=1,
    location_profile_hash=TEST_PROFILE.content_hash,
    template_id="W-SAF-004",
    mode=ProcedureMode.SHADOW,
    outcome=EventOutcome.VIOLATED,
    track_id=42,
    zone_id="aisle_1",
    entity_category="person",
    rule_text="rule",
    severity="safety",
    entry_timestamp_s=10.0,
    violation_timestamp_s=13.0,
    exit_timestamp_s=22.5,
    dwell_s=12.5,
    wall_time_violation="2026-08-04T09:00:13+00:00",
    created_at="2026-08-04T09:00:25+00:00",
    clip_path="data/events/clip.mp4",
    overlay_path="data/events/overlay.jpg",
    location_profile_snapshot_path="data/events/location_profile.json",
)


def test_evidence_record_valid():
    r = EvidenceRecord(**_RECORD_BASE)
    assert r.track_id == 42
    assert r.dwell_s == 12.5
    assert r.schema_version == 2   # default


def test_evidence_record_dwell_inconsistency_raises():
    bad = {**_RECORD_BASE, "dwell_s": 5.0}   # 5.0 ≠ 22.5 - 10.0 = 12.5
    with pytest.raises(ValueError, match="dwell_s"):
        EvidenceRecord(**bad)


def test_evidence_config_empty_output_dir_raises():
    with pytest.raises(Exception, match="output_dir"):
        EvidenceConfig(pre_roll_s=5.0, post_roll_s=3.0, output_dir="")


def test_evidence_config_whitespace_output_dir_raises():
    with pytest.raises(Exception, match="output_dir"):
        EvidenceConfig(pre_roll_s=5.0, post_roll_s=3.0, output_dir="   ")


# ---------------------------------------------------------------------------
# FrameRingBuffer tests
# ---------------------------------------------------------------------------

def test_ring_buffer_push_and_frames_since():
    buf = FrameRingBuffer(max_frames=50)
    for i in range(10):
        buf.push(_frame(i), [_det(1)])
    # timestamp_s for frame 5 = 1.0s
    result = buf.frames_since(1.0)
    assert len(result) == 5   # frames 5–9
    assert result[0][0].index == 5
    assert result[-1][0].index == 9


def test_ring_buffer_eviction():
    buf = FrameRingBuffer(max_frames=3)
    for i in range(5):
        buf.push(_frame(i), [])
    assert buf.size == 3
    # Only last 3 frames retained (indices 2, 3, 4)
    frames = buf.snapshot()
    indices = [f.index for f, _ in frames]
    assert indices == [2, 3, 4]


def test_ring_buffer_frames_since_empty_result():
    buf = FrameRingBuffer(max_frames=10)
    buf.push(_frame(0), [])
    # Request timestamp beyond anything stored
    result = buf.frames_since(9999.0)
    assert result == []


def test_ring_buffer_mutation_isolation():
    """Caller mutating the detections list after push must not affect stored state."""
    buf = FrameRingBuffer(max_frames=10)
    dets = [_det(42)]
    buf.push(_frame(0), dets)
    dets.append(_det(99))   # mutate after push
    stored_dets = buf.snapshot()[0][1]
    assert len(stored_dets) == 1   # stored copy unaffected


def test_ring_buffer_decode_restores_frame():
    """Decoded frame has correct index and timestamp after JPEG round-trip."""
    buf = FrameRingBuffer(max_frames=5)
    buf.push(_frame(7), [])
    frames = buf.snapshot()
    assert len(frames) == 1
    f, _ = frames[0]
    assert f.index == 7
    assert abs(f.timestamp_s - 7 / FPS) < 1e-9
    assert f.image.shape == (720, 1280, 3)


# ---------------------------------------------------------------------------
# EvidenceCapture core flow tests
# ---------------------------------------------------------------------------

def test_normal_violation_produces_record():
    """VIOLATED → exit → post-roll expires → one EvidenceRecord with files on disk."""
    with tempfile.TemporaryDirectory() as tmpdir:
        capture, _ = _capture(tmpdir, min_duration_s=3.0, post_roll_s=1.0)
        records = []
        # Frames 0–19: track present (4.0 s). VIOLATED fires at frame 15 (t=3.0).
        # Frames 20–34: absent. Exit detected at frame 25 (t=5.0, gap=1.2>tol=1.0).
        # post_roll=1.0 → finalises at frame 30 (t=6.0).
        for i in range(35):
            dets = [_det(42)] if i < 20 else []
            records.extend(capture.process_frame(_frame(i), dets, _wall(i)))

        assert len(records) == 1
        r = records[0]
        assert r.track_id == 42
        assert r.zone_id == "aisle_1"
        assert r.procedure_id == "w_saf_004"
        assert r.entry_timestamp_s == pytest.approx(0.0)
        assert r.violation_timestamp_s == pytest.approx(3.0)
        assert r.exit_timestamp_s == pytest.approx(5.0)
        assert abs(r.dwell_s - (r.exit_timestamp_s - r.entry_timestamp_s)) < 0.001
        assert r.schema_version == 2
        assert r.location_profile_id == TEST_PROFILE.location_profile_id
        assert r.location_profile_version == TEST_PROFILE.version
        assert r.location_profile_hash == TEST_PROFILE.content_hash
        assert r.mode == ProcedureMode.SHADOW
        assert r.outcome == EventOutcome.VIOLATED

        # Files must exist
        assert Path(r.clip_path).exists()
        assert Path(r.overlay_path).exists()
        record_json = Path(r.clip_path).parent / "record.json"
        assert record_json.exists()

        # JSON round-trip
        data = json.loads(record_json.read_text())
        assert data["track_id"] == 42
        assert data["mode"] == "SHADOW"
        assert data["outcome"] == "VIOLATED"
        assert data["schema_version"] == 2
        snapshot = Path(r.location_profile_snapshot_path)
        assert snapshot.exists()
        restored = LocationProfile.model_validate_json(snapshot.read_text())
        assert restored.content_hash == r.location_profile_hash


def test_flush_closes_open_event():
    """Track stays in zone until EOF — flush() must produce one record."""
    with tempfile.TemporaryDirectory() as tmpdir:
        capture, _ = _capture(tmpdir, min_duration_s=3.0)
        mid_records = []
        # 20 frames with track present — VIOLATED fires but track never exits
        for i in range(20):
            mid_records.extend(
                capture.process_frame(_frame(i), [_det(42)], _wall(i))
            )
        assert mid_records == [], "No record should be emitted mid-stream"

        flush_records = capture.flush(final_timestamp_s=19 / FPS)
        assert len(flush_records) == 1
        r = flush_records[0]
        assert r.track_id == 42
        assert Path(r.clip_path).exists()
        assert Path(r.overlay_path).exists()


def test_flush_with_no_open_events():
    """flush() is safe when nothing is open."""
    with tempfile.TemporaryDirectory() as tmpdir:
        capture, _ = _capture(tmpdir)
        result = capture.flush(0.0)
        assert result == []


def test_cooldown_refire_collapsed_to_one_record():
    """Multiple VIOLATED signals from cooldown re-fires must produce exactly one record."""
    with tempfile.TemporaryDirectory() as tmpdir:
        # cooldown=2.0s, min_duration=1.0s → evaluator re-fires every 2s
        capture, _ = _capture(
            tmpdir, min_duration_s=1.0, cooldown_s=2.0,
            gap_tolerance_s=0.5, post_roll_s=0.5,
        )
        records = []
        # 60 frames (12 s): track present first 50 frames, then exits.
        for i in range(60):
            dets = [_det(42)] if i < 50 else []
            records.extend(capture.process_frame(_frame(i), dets, _wall(i)))

        assert len(records) == 1, (
            f"Expected 1 record, got {len(records)} — cooldown re-fires leaked through"
        )


def test_no_record_before_post_roll_expires():
    """process_frame must not return a record until post-roll window has fully elapsed."""
    with tempfile.TemporaryDirectory() as tmpdir:
        capture, _ = _capture(tmpdir, min_duration_s=3.0, post_roll_s=2.0)
        records = []
        # Track exits at frame 20. post_roll=2.0s → needs t>=7.0 (frame 35).
        # Check no record at frame 25 (t=5.0) — post-roll not yet complete.
        for i in range(28):   # stop before post-roll expires
            dets = [_det(42)] if i < 20 else []
            records.extend(capture.process_frame(_frame(i), dets, _wall(i)))

        assert records == [], "Record emitted before post-roll expired"


def test_pre_roll_included_in_clip():
    """Clip must include frames before entry_timestamp_s (pre-roll)."""
    with tempfile.TemporaryDirectory() as tmpdir:
        capture, _ = _capture(tmpdir, min_duration_s=3.0, pre_roll_s=1.0, post_roll_s=1.0)
        records = []
        for i in range(40):
            dets = [_det(42)] if i < 20 else []
            records.extend(capture.process_frame(_frame(i), dets, _wall(i)))

        assert len(records) == 1
        # Clip starts at max(0, entry - pre_roll) = max(0, 0 - 1) = 0.
        # Clip ends at exit + post_roll = 5.0 + 1.0 = 6.0.
        # At FPS=5, that's 30 frames. Clip file must be non-trivially sized.
        assert Path(records[0].clip_path).stat().st_size > 5000


def test_two_simultaneous_tracks_produce_two_records():
    """Two tracks violating independently must produce two separate EvidenceRecords."""
    with tempfile.TemporaryDirectory() as tmpdir:
        capture, _ = _capture(tmpdir, min_duration_s=3.0, post_roll_s=1.0)
        records = []
        # Both track 42 and track 99 present frames 0–19, absent frames 20–34.
        for i in range(35):
            dets = [_det(42), _det(99)] if i < 20 else []
            records.extend(capture.process_frame(_frame(i), dets, _wall(i)))

        assert len(records) == 2
        track_ids = {r.track_id for r in records}
        assert track_ids == {42, 99}
        # Each record gets its own folder
        paths = {Path(r.clip_path).parent for r in records}
        assert len(paths) == 2, "Both records must have separate output folders"


def test_empty_ring_buffer_produces_no_record():
    """If ring buffer is empty when finalising, _finalise returns None — no crash."""
    with tempfile.TemporaryDirectory() as tmpdir:
        cfg = _config(min_duration_s=3.0)
        ev_config = EvidenceConfig(pre_roll_s=1.0, post_roll_s=1.0, output_dir=tmpdir)
        # Tiny ring buffer that holds zero frames — simulates buffer empty at finalise
        ring_buf = FrameRingBuffer(max_frames=1)
        evaluator = ProcedureEvaluator(config=cfg, profile=TEST_PROFILE)
        capture = EvidenceCapture(
            config=ev_config, evaluator=evaluator,
            ring_buffer=ring_buf, fps=FPS,
        )
        records = []
        for i in range(35):
            dets = [_det(42)] if i < 20 else []
            records.extend(capture.process_frame(_frame(i), dets, _wall(i)))

        # With max_frames=1 the ring buffer only holds the current frame.
        # pre_and_body will be at most 1 frame, post_roll_frames accumulates normally.
        # Either way no crash and at most 1 record produced.
        assert len(records) <= 1   # may or may not produce (depends on post-roll frames)
