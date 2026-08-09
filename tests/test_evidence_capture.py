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
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

import cv2
import numpy as np
import pytest
from pydantic import ValidationError

from warehouse_vpc.common.types import BoundingBox, Frame, TrackedDetection
from warehouse_vpc.evidence.capture import EvidenceCapture
from warehouse_vpc.evidence.clip_writer import _validate_encoded_clip, write_clip
from warehouse_vpc.evidence.identity import (
    EvidenceIdentityContext,
    SourceKind,
    upload_asset_id,
)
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
from warehouse_vpc.evidence.ring_buffer import FrameRingBuffer
from warehouse_vpc.review.store import ReviewStore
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
TEST_IDENTITY = EvidenceIdentityContext.for_upload(
    "asset_" + "a" * 64,
    processing_run_id="run_" + "b" * 32,
)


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
             pre_roll_s: float = 1.0, post_resolution_s: float = 1.0,
             max_post_activation_s: float = 10.0,
             gap_tolerance_s: float = 1.0,
             identity: EvidenceIdentityContext | None = None,
             ) -> tuple[EvidenceCapture, str]:
    """Build a fully wired EvidenceCapture using a temp output dir."""
    cfg = _config(min_duration_s=min_duration_s, cooldown_s=cooldown_s,
                  gap_tolerance_s=gap_tolerance_s)
    ev_config = EvidenceConfig(
        pre_roll_s=pre_roll_s,
        post_resolution_s=post_resolution_s,
        max_post_activation_s=max_post_activation_s,
        output_dir=tmpdir,
    )
    ring_buf = FrameRingBuffer(max_frames=200)
    evaluator = ProcedureEvaluator(config=cfg, profile=TEST_PROFILE)
    capture = EvidenceCapture(
        config=ev_config,
        evaluator=evaluator,
        ring_buffer=ring_buf,
        fps=FPS,
        identity=identity or EvidenceIdentityContext.for_upload(
            TEST_IDENTITY.source_asset_id or ""
        ),
    )
    return capture, tmpdir


# ---------------------------------------------------------------------------
# EvidenceRecord / EvidenceConfig model tests
# ---------------------------------------------------------------------------

_RECORD_BASE = {
    "event_id": "evt_" + "1" * 32,
    "occurrence_id": "occ_" + "2" * 32,
    "source_kind": SourceKind.UPLOAD,
    "source_asset_id": TEST_IDENTITY.source_asset_id,
    "processing_run_id": TEST_IDENTITY.processing_run_id,
    "stream_session_id": None,
    "camera_id": "sample",
    "procedure_id": "w_saf_004",
    "procedure_version": 1,
    "procedure_hash": _config().content_hash,
    "location_profile_id": "test-location-profile",
    "location_profile_version": 1,
    "location_profile_hash": TEST_PROFILE.content_hash,
    "template_id": "W-SAF-004",
    "mode": ProcedureMode.SHADOW,
    "outcome": EventOutcome.VIOLATED,
    "track_id": 42,
    "zone_id": "aisle_1",
    "entity_category": "person",
    "rule_text": "rule",
    "severity": "safety",
    "entry_timestamp_s": 10.0,
    "violation_timestamp_s": 13.0,
    "observed_through_timestamp_s": 22.5,
    "dwell_s": 12.5,
    "dwell_status": DwellStatus.EXACT,
    "event_status": EventStatus.RESOLVED,
    "event_status_timestamp_s": 22.5,
    "termination_reason": TerminationReason.OBSERVED_EXIT,
    "wall_time_violation": "2026-08-04T09:00:13+00:00",
    "created_at": "2026-08-04T09:00:25+00:00",
    "updated_at": "2026-08-04T09:00:25+00:00",
    "evidence_status": EvidenceStatus.COMPLETE,
    "evidence_end_reason": EvidenceEndReason.POLICY_COMPLETE,
    "clip_start_timestamp_s": 9.0,
    "clip_end_timestamp_s": 24.5,
    "clip_path": "data/events/clip.mp4",
    "overlay_path": "data/events/overlay.jpg",
    "location_profile_snapshot_path": "data/events/location_profile.json",
    "procedure_snapshot_path": "data/events/procedure.json",
}


def test_evidence_record_valid():
    r = EvidenceRecord(**_RECORD_BASE)
    assert r.track_id == 42
    assert r.dwell_s == 12.5
    assert r.schema_version == 5   # default


def test_schema_v4_record_restores_with_honest_missing_procedure_trace():
    legacy = dict(_RECORD_BASE)
    legacy["schema_version"] = 4
    legacy.pop("procedure_hash")
    legacy.pop("procedure_snapshot_path")

    restored = EvidenceRecord.from_dict(legacy)

    assert restored.schema_version == 4
    assert restored.procedure_hash is None
    assert restored.procedure_snapshot_path is None


def test_evidence_record_dwell_inconsistency_raises():
    bad = {**_RECORD_BASE, "dwell_s": 5.0}
    with pytest.raises(ValueError, match="dwell_s"):
        EvidenceRecord(**bad)


def test_evidence_config_empty_output_dir_raises():
    with pytest.raises(Exception, match="output_dir"):
        EvidenceConfig(output_dir="")


def test_evidence_config_whitespace_output_dir_raises():
    with pytest.raises(Exception, match="output_dir"):
        EvidenceConfig(output_dir="   ")


def test_evidence_config_is_immutable_and_rejects_nonfinite_values():
    config = EvidenceConfig()
    with pytest.raises(ValidationError):
        config.max_post_activation_s = 5.0
    with pytest.raises(ValidationError):
        EvidenceConfig(max_post_activation_s=float("inf"))


def test_upload_asset_identity_depends_on_content_not_filename(
    tmp_path: Path,
):
    first = tmp_path / "first-name.mp4"
    renamed = tmp_path / "renamed-upload.mp4"
    changed = tmp_path / "changed.mp4"
    first.write_bytes(b"same uploaded bytes")
    renamed.write_bytes(b"same uploaded bytes")
    changed.write_bytes(b"different uploaded bytes")

    assert upload_asset_id(first) == upload_asset_id(renamed)
    assert upload_asset_id(first) != upload_asset_id(changed)


def test_upload_and_stream_identity_contracts_are_distinct():
    stream = EvidenceIdentityContext.for_stream(
        stream_session_id="stream_" + "c" * 32,
        processing_run_id="run_" + "d" * 32,
    )
    assert stream.source_kind is SourceKind.RTSP
    assert stream.source_asset_id is None

    with pytest.raises(ValueError, match="UPLOAD identity"):
        EvidenceIdentityContext(
            source_kind=SourceKind.UPLOAD,
            source_asset_id="asset_" + "a" * 64,
            processing_run_id="run_" + "b" * 32,
            stream_session_id="stream_" + "c" * 32,
        )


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


def test_clip_highlight_is_limited_to_the_occurrence_interval(tmp_path: Path):
    writer = MagicMock()
    writer.isOpened.return_value = True
    frames = [(_frame(i), [_det(42)]) for i in range(3)]

    with (
        patch(
            "warehouse_vpc.evidence.clip_writer.cv2.VideoWriter",
            return_value=writer,
        ),
        patch(
            "warehouse_vpc.evidence.clip_writer.render_frame",
            side_effect=lambda **kwargs: kwargs["image"],
        ) as render,
        patch("warehouse_vpc.evidence.clip_writer._validate_encoded_clip"),
    ):
        write_clip(
            frames=frames,
            output_path=str(tmp_path / "clip.mp4"),
            fps=FPS,
            zone=TEST_ZONE,
            violating_track_id=42,
            entry_timestamp_s=0.2,
            highlight_through_timestamp_s=0.2,
        )

    highlighted_ids = [
        call.kwargs["violating_track_id"] for call in render.call_args_list
    ]
    assert highlighted_ids == [-1, 42, -1]


def test_clip_writer_rejects_inconsistent_input_before_encoding(tmp_path: Path):
    first = _frame(0)
    wrong_size = Frame(
        index=1,
        timestamp_s=0.2,
        image=np.zeros((400, 640, 3), dtype=np.uint8),
    )

    with (
        patch("warehouse_vpc.evidence.clip_writer.cv2.VideoWriter") as writer,
        pytest.raises(ValueError, match="do not match first frame"),
    ):
        write_clip(
            frames=[(first, []), (wrong_size, [])],
            output_path=str(tmp_path / "clip.mp4"),
            fps=FPS,
            zone=TEST_ZONE,
            violating_track_id=42,
            entry_timestamp_s=0.0,
            highlight_through_timestamp_s=0.2,
        )

    writer.assert_not_called()


def test_encoded_validation_rejects_silent_frame_loss(tmp_path: Path):
    path = tmp_path / "clip.partial.mp4"
    path.write_bytes(b"non-empty encoded bytes")
    capture = MagicMock()
    capture.isOpened.return_value = True

    def get_property(property_id: int) -> float:
        return {
            cv2.CAP_PROP_FRAME_WIDTH: 6.0,
            cv2.CAP_PROP_FRAME_HEIGHT: 4.0,
            cv2.CAP_PROP_FPS: 5.0,
        }.get(property_id, 0.0)

    capture.get.side_effect = get_property
    decoded = np.zeros((4, 6, 3), dtype=np.uint8)
    capture.read.side_effect = [(True, decoded), (False, None)]

    with (
        patch(
            "warehouse_vpc.evidence.clip_writer.cv2.VideoCapture",
            return_value=capture,
        ),
        pytest.raises(RuntimeError, match="expected 2, decoded 1"),
    ):
        _validate_encoded_clip(
            path,
            expected_frame_count=2,
            expected_width=6,
            expected_height=4,
            expected_fps=5.0,
        )

    capture.release.assert_called_once_with()


# ---------------------------------------------------------------------------
# EvidenceCapture core flow tests
# ---------------------------------------------------------------------------

def test_normal_violation_produces_record():
    """Activation, resolution, and one completed clip share one event ID."""
    with tempfile.TemporaryDirectory() as tmpdir:
        capture, _ = _capture(tmpdir, min_duration_s=3.0, post_resolution_s=1.0)
        records = []
        # Frames 0–19: track present (4.0 s). VIOLATED fires at frame 15 (t=3.0).
        # Frames 20–34: absent. Exit detected at frame 25 (t=5.0, gap=1.2>tol=1.0).
        # Resolution at t=5.0; one-second post-resolution ends at t=6.0.
        for i in range(36):
            dets = [_det(42)] if i < 20 else []
            records.extend(capture.process_frame(_frame(i), dets, _wall(i)))

        assert len({record.event_id for record in records}) == 1
        assert records[0].event_status is EventStatus.OPEN
        assert records[0].evidence_status is EvidenceStatus.CAPTURING
        r = records[-1]
        assert r.track_id == 42
        assert r.zone_id == "aisle_1"
        assert r.procedure_id == "w_saf_004"
        assert r.entry_timestamp_s == pytest.approx(0.0)
        assert r.violation_timestamp_s == pytest.approx(3.0)
        assert r.event_status_timestamp_s == pytest.approx(5.0)
        assert r.observed_through_timestamp_s == pytest.approx(3.8)
        assert r.dwell_s == pytest.approx(3.8)
        assert r.dwell_status is DwellStatus.LOWER_BOUND
        assert r.event_status is EventStatus.RESOLVED
        assert r.termination_reason is TerminationReason.TRACK_LOST
        assert r.evidence_status is EvidenceStatus.COMPLETE
        assert r.clip_end_timestamp_s == pytest.approx(6.0)
        assert r.schema_version == 5
        assert r.procedure_hash == _config().content_hash
        procedure_snapshot = Path(r.procedure_snapshot_path or "")
        assert procedure_snapshot.exists()
        restored_procedure = ProcedureConfig.model_validate_json(
            procedure_snapshot.read_text()
        )
        assert restored_procedure.content_hash == r.procedure_hash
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
        assert data["schema_version"] == 5
        assert data["procedure_hash"] == _config().content_hash
        assert data["event_status"] == "RESOLVED"
        assert data["evidence_status"] == "COMPLETE"
        snapshot = Path(r.location_profile_snapshot_path)
        assert snapshot.exists()
        restored = LocationProfile.model_validate_json(snapshot.read_text())
        assert restored.content_hash == r.location_profile_hash


def test_flush_marks_active_event_observation_lost_and_clip_truncated():
    """EOF preserves footage without inventing a violation resolution."""
    with tempfile.TemporaryDirectory() as tmpdir:
        capture, _ = _capture(tmpdir, min_duration_s=3.0)
        mid_records = []
        # 20 frames with track present — VIOLATED fires but track never exits
        for i in range(20):
            mid_records.extend(
                capture.process_frame(_frame(i), [_det(42)], _wall(i))
            )
        assert len(mid_records) == 1
        assert mid_records[0].event_status is EventStatus.OPEN

        flush_records = capture.flush(final_timestamp_s=19 / FPS)
        assert len(flush_records) == 1
        r = flush_records[0]
        assert r.track_id == 42
        assert r.event_status is EventStatus.OBSERVATION_LOST
        assert r.termination_reason is TerminationReason.SOURCE_EOF
        assert r.event_status_timestamp_s == pytest.approx(19 / FPS)
        assert r.observed_through_timestamp_s == pytest.approx(19 / FPS)
        assert r.dwell_status is DwellStatus.LOWER_BOUND
        assert r.evidence_status is EvidenceStatus.TRUNCATED
        assert r.evidence_end_reason is EvidenceEndReason.SOURCE_EOF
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
            gap_tolerance_s=0.5, post_resolution_s=0.5,
        )
        records = []
        # 60 frames (12 s): track present first 50 frames, then exits.
        for i in range(60):
            dets = [_det(42)] if i < 50 else []
            records.extend(capture.process_frame(_frame(i), dets, _wall(i)))

        assert len({record.event_id for record in records}) == 1
        assert len(list(Path(tmpdir).rglob("clip.mp4"))) == 1


def test_rapid_reentry_with_reused_track_id_creates_new_occurrence(
    tmp_path: Path,
):
    """Resolved post-roll must not reserve the tracker ID for the old event."""
    capture, _ = _capture(
        str(tmp_path),
        min_duration_s=0.2,
        gap_tolerance_s=0.3,
        post_resolution_s=2.0,
    )
    records = []

    # First occurrence activates at 0.2s and resolves at 0.6s. Its evidence
    # remains pending until 2.6s.
    for i in range(4):
        detections = [_det(42)] if i < 2 else []
        records.extend(capture.process_frame(_frame(i), detections, _wall(i)))

    # The tracker reuses ID 42 immediately. The new occurrence qualifies well
    # before the old occurrence's two-second post-resolution window finishes.
    for i in range(4, 7):
        records.extend(capture.process_frame(_frame(i), [_det(42)], _wall(i)))

    activations = [
        record
        for record in records
        if record.event_status is EventStatus.OPEN
        and record.evidence_status is EvidenceStatus.CAPTURING
    ]
    assert len(activations) == 2
    assert activations[0].event_id != activations[1].event_id
    assert activations[0].occurrence_id != activations[1].occurrence_id
    assert activations[0].track_id == activations[1].track_id == 42
    assert not Path(activations[0].overlay_path).parent.joinpath("clip.mp4").exists()

    for i in range(7, 15):
        records.extend(capture.process_frame(_frame(i), [_det(42)], _wall(i)))

    first_event = [
        record for record in records if record.event_id == activations[0].event_id
    ]
    assert first_event[-1].event_status is EventStatus.RESOLVED
    assert first_event[-1].evidence_status is EvidenceStatus.COMPLETE
    assert Path(first_event[-1].clip_path).is_file()

    [second_final] = capture.flush(2.8, CaptureEndReason.SOURCE_EOF)
    assert second_final.event_id == activations[1].event_id
    assert second_final.event_status is EventStatus.OBSERVATION_LOST
    assert second_final.evidence_status is EvidenceStatus.TRUNCATED
    assert len(list(tmp_path.glob("evt_*"))) == 2
    capture.close()


def test_no_finished_evidence_before_post_resolution_expires():
    """The OPEN event is durable, but its clip is not exposed prematurely."""
    with tempfile.TemporaryDirectory() as tmpdir:
        capture, _ = _capture(tmpdir, min_duration_s=3.0, post_resolution_s=2.0)
        records = []
        # Track exits at frame 20. post_roll=2.0s → needs t>=7.0 (frame 35).
        # Check no record at frame 25 (t=5.0) — post-roll not yet complete.
        for i in range(28):   # stop before post-roll expires
            dets = [_det(42)] if i < 20 else []
            records.extend(capture.process_frame(_frame(i), dets, _wall(i)))

        assert records
        assert all(r.evidence_status is EvidenceStatus.CAPTURING for r in records)


def test_pre_roll_included_in_clip():
    """Clip must include frames before entry_timestamp_s (pre-roll)."""
    with tempfile.TemporaryDirectory() as tmpdir:
        capture, _ = _capture(
            tmpdir,
            min_duration_s=3.0,
            pre_roll_s=1.0,
            post_resolution_s=1.0,
        )
        records = []
        for i in range(40):
            dets = [_det(42)] if i < 20 else []
            records.extend(capture.process_frame(_frame(i), dets, _wall(i)))

        completed = [r for r in records if r.evidence_status is EvidenceStatus.COMPLETE]
        assert len(completed) == 1
        # Clip starts at max(0, entry - pre_roll) = max(0, 0 - 1) = 0.
        # Clip ends at exit + post_roll = 5.0 + 1.0 = 6.0.
        # At FPS=5, that's 30 frames. Clip file must be non-trivially sized.
        assert completed[0].clip_path is not None
        assert Path(completed[0].clip_path).stat().st_size > 5000


def test_two_simultaneous_tracks_produce_two_records():
    """Two tracks violating independently must produce two separate EvidenceRecords."""
    with tempfile.TemporaryDirectory() as tmpdir:
        capture, _ = _capture(tmpdir, min_duration_s=3.0, post_resolution_s=1.0)
        records = []
        # Both track 42 and track 99 present frames 0–19, absent frames 20–34.
        for i in range(35):
            dets = [_det(42), _det(99)] if i < 20 else []
            records.extend(capture.process_frame(_frame(i), dets, _wall(i)))

        final = [r for r in records if r.evidence_status is EvidenceStatus.COMPLETE]
        assert len(final) == 2
        track_ids = {r.track_id for r in final}
        assert track_ids == {42, 99}
        # Each record gets its own folder
        paths = {Path(r.clip_path).parent for r in final if r.clip_path is not None}
        assert len(paths) == 2, "Both records must have separate output folders"


def test_tiny_ring_buffer_marks_missing_start_as_truncated():
    with tempfile.TemporaryDirectory() as tmpdir:
        cfg = _config(min_duration_s=3.0)
        ev_config = EvidenceConfig(
            pre_roll_s=1.0,
            post_resolution_s=1.0,
            output_dir=tmpdir,
        )
        # Tiny ring buffer that holds zero frames — simulates buffer empty at finalise
        ring_buf = FrameRingBuffer(max_frames=1)
        evaluator = ProcedureEvaluator(config=cfg, profile=TEST_PROFILE)
        capture = EvidenceCapture(
            config=ev_config, evaluator=evaluator,
            ring_buffer=ring_buf, fps=FPS, identity=TEST_IDENTITY,
        )
        records = []
        for i in range(35):
            dets = [_det(42)] if i < 20 else []
            records.extend(capture.process_frame(_frame(i), dets, _wall(i)))

        # With max_frames=1 the ring buffer only holds the current frame.
        # pre_and_body will be at most 1 frame, post_roll_frames accumulates normally.
        finished = [r for r in records if r.evidence_status is EvidenceStatus.TRUNCATED]
        assert len(finished) == 1
        assert finished[0].evidence_end_reason is EvidenceEndReason.BUFFER_TRUNCATED


def test_activation_cap_finishes_one_clip_while_event_remains_open():
    with tempfile.TemporaryDirectory() as tmpdir:
        capture, _ = _capture(
            tmpdir,
            min_duration_s=1.0,
            max_post_activation_s=2.0,
        )
        records = []
        for i in range(20):
            records.extend(capture.process_frame(_frame(i), [_det(42)], _wall(i)))

        completed = [r for r in records if r.evidence_status is EvidenceStatus.COMPLETE]
        assert len(completed) == 1
        assert completed[0].event_status is EventStatus.OPEN
        assert completed[0].clip_end_timestamp_s == pytest.approx(3.0)
        assert len(list(Path(tmpdir).rglob("clip.mp4"))) == 1

        final = capture.flush(3.8, CaptureEndReason.SHUTDOWN)
        assert len(final) == 1
        assert final[0].event_status is EventStatus.OBSERVATION_LOST
        assert final[0].evidence_status is EvidenceStatus.COMPLETE
        assert final[0].evidence_end_reason is EvidenceEndReason.POLICY_COMPLETE
        assert len(list(Path(tmpdir).rglob("clip.mp4"))) == 1


def test_source_failure_before_target_saves_available_clip():
    with tempfile.TemporaryDirectory() as tmpdir:
        capture, _ = _capture(tmpdir, min_duration_s=1.0)
        for i in range(10):
            capture.process_frame(_frame(i), [_det(42)], _wall(i))

        [record] = capture.flush(1.8, CaptureEndReason.SOURCE_FAILURE)
        assert record.event_status is EventStatus.OBSERVATION_LOST
        assert record.termination_reason is TerminationReason.SOURCE_FAILURE
        assert record.evidence_status is EvidenceStatus.TRUNCATED
        assert record.evidence_end_reason is EvidenceEndReason.SOURCE_FAILURE
        assert record.clip_end_timestamp_s == pytest.approx(1.8)
        assert record.clip_path is not None and Path(record.clip_path).exists()


def test_untrusted_procedure_id_cannot_escape_evidence_root(tmp_path: Path):
    output_root = tmp_path / "events"
    config = _config(min_duration_s=1.0).model_copy(
        update={"procedure_id": "../../outside"}
    )
    capture = EvidenceCapture(
        config=EvidenceConfig(output_dir=str(output_root)),
        evaluator=ProcedureEvaluator(config=config, profile=TEST_PROFILE),
        ring_buffer=FrameRingBuffer(max_frames=100),
        fps=FPS,
        identity=TEST_IDENTITY,
    )

    updates = []
    for i in range(7):
        updates.extend(capture.process_frame(_frame(i), [_det(42)], _wall(i)))

    assert len(updates) == 1
    record = updates[0]
    event_dir = Path(record.overlay_path).resolve().parent
    assert event_dir.parent == output_root.resolve()
    assert event_dir.name == record.event_id
    assert record.procedure_id == "../../outside"  # metadata is preserved
    assert ".." not in event_dir.parts


def test_same_track_and_wall_time_allocate_distinct_occurrences(tmp_path: Path):
    output_root = str(tmp_path / "events")
    first, _ = _capture(output_root, min_duration_s=1.0)
    second, _ = _capture(output_root, min_duration_s=1.0)

    first_updates = []
    second_updates = []
    for i in range(7):
        first_updates.extend(first.process_frame(_frame(i), [_det(42)], _wall(i)))
        second_updates.extend(second.process_frame(_frame(i), [_det(42)], _wall(i)))

    first_record = first_updates[0]
    second_record = second_updates[0]
    assert first_record.event_id != second_record.event_id
    assert first_record.occurrence_id != second_record.occurrence_id
    assert Path(first_record.overlay_path).parent != Path(second_record.overlay_path).parent


def test_eof_after_resolution_but_before_postroll_keeps_resolution():
    with tempfile.TemporaryDirectory() as tmpdir:
        capture, _ = _capture(
            tmpdir,
            min_duration_s=1.0,
            gap_tolerance_s=0.2,
            post_resolution_s=2.0,
        )
        for i in range(9):
            detections = [_det(42)] if i < 7 else []
            capture.process_frame(_frame(i), detections, _wall(i))

        [record] = capture.flush(1.6, CaptureEndReason.SOURCE_EOF)
        assert record.event_status is EventStatus.RESOLVED
        assert record.termination_reason is TerminationReason.TRACK_LOST
        assert record.evidence_status is EvidenceStatus.TRUNCATED
        assert record.evidence_end_reason is EvidenceEndReason.SOURCE_EOF


# ---------------------------------------------------------------------------
# Atomic publication and interrupted-run recovery
# ---------------------------------------------------------------------------

def _activate(capture: EvidenceCapture) -> EvidenceRecord:
    updates = []
    for i in range(6):
        updates.extend(capture.process_frame(_frame(i), [_det(42)], _wall(i)))
    assert len(updates) == 1
    return updates[0]


def test_initial_event_package_is_atomically_published_and_acknowledged(
    tmp_path: Path,
):
    capture, _ = _capture(str(tmp_path), min_duration_s=1.0)
    record = _activate(capture)
    event_dir = Path(record.overlay_path).parent

    assert event_dir.is_dir()
    assert {"record.json", "location_profile.json", "overlay.jpg"} <= {
        path.name for path in event_dir.iterdir()
    }
    assert not list(tmp_path.glob(".staging--*"))
    assert (event_dir / ".store.pending.json").is_file()

    capture.mark_persisted(record)
    assert not (event_dir / ".store.pending.json").exists()
    capture.close()


def test_partial_initial_package_is_never_public_and_is_quarantined(
    tmp_path: Path,
):
    capture, _ = _capture(str(tmp_path), min_duration_s=1.0)
    with (
        patch("warehouse_vpc.evidence.capture.cv2.imwrite", return_value=False),
        pytest.raises(RuntimeError, match="cv2.imwrite failed"),
    ):
        _activate(capture)

    assert not list(tmp_path.glob("evt_*"))
    assert len(list(tmp_path.glob(".staging--*"))) == 1
    capture.close()

    recovery, _ = _capture(str(tmp_path), min_duration_s=1.0)
    assert recovery.recover_interrupted() == []
    assert recovery.recovery_errors
    assert not list(tmp_path.glob(".staging--*"))
    assert len(list(tmp_path.glob(".orphaned--*"))) == 1
    recovery.close()


def test_recovery_skips_packages_owned_by_an_active_run(tmp_path: Path):
    active, _ = _capture(str(tmp_path), min_duration_s=1.0)
    active_record = _activate(active)
    recovery, _ = _capture(str(tmp_path), min_duration_s=1.0)

    assert recovery.recover_interrupted() == []
    stored = EvidenceRecord.from_dict(
        json.loads(
            (Path(active_record.overlay_path).parent / "record.json").read_text()
        )
    )
    assert stored.event_status is EventStatus.OPEN
    assert stored.evidence_status is EvidenceStatus.CAPTURING

    recovery.close()
    active.close()


def test_recovery_terminalizes_stale_open_capture_and_persists_it(
    tmp_path: Path,
):
    interrupted, _ = _capture(str(tmp_path), min_duration_s=1.0)
    open_record = _activate(interrupted)
    store = ReviewStore(tmp_path / "review.db")
    store.register_location_profile(TEST_PROFILE)
    store.register_procedure(_config(min_duration_s=1.0))
    assert store.save_event(open_record) is True
    interrupted.mark_persisted(open_record)
    interrupted.close()

    recovery, _ = _capture(str(tmp_path), min_duration_s=1.0)
    [record] = recovery.recover_interrupted()
    assert record.event_id == open_record.event_id
    assert record.event_status is EventStatus.OBSERVATION_LOST
    assert record.termination_reason is TerminationReason.PROCESS_RECOVERY
    assert record.evidence_status is EvidenceStatus.FAILED
    assert record.evidence_end_reason is EvidenceEndReason.PROCESS_RECOVERY
    assert record.clip_path is None

    assert store.save_event(record) is False
    recovery.mark_persisted(record)
    assert not (
        Path(record.overlay_path).parent / ".store.pending.json"
    ).exists()
    assert store.next_unlabelled() is None
    assert store.summary()["total"] == 0
    store.close()
    recovery.close()


def test_recovery_completes_transition_after_clip_publish_crash(tmp_path: Path):
    interrupted, _ = _capture(str(tmp_path), min_duration_s=1.0)
    initial = _activate(interrupted)
    interrupted.mark_persisted(initial)

    from warehouse_vpc.evidence import capture as capture_module

    real_atomic_write = capture_module.atomic_write_text

    def fail_record_publication(path: Path, text: str) -> None:
        if path.name == "record.json":
            raise RuntimeError("simulated crash before record publication")
        real_atomic_write(path, text)

    with (
        patch(
            "warehouse_vpc.evidence.capture.atomic_write_text",
            side_effect=fail_record_publication,
        ),
        pytest.raises(RuntimeError, match="simulated crash"),
    ):
        interrupted.flush(1.0, CaptureEndReason.SOURCE_FAILURE)

    event_dir = Path(initial.overlay_path).parent
    assert (event_dir / "clip.mp4").is_file()
    assert (event_dir / ".transition.pending.json").is_file()
    interrupted.close()

    recovery, _ = _capture(str(tmp_path), min_duration_s=1.0)
    [record] = recovery.recover_interrupted()
    assert record.event_status is EventStatus.OBSERVATION_LOST
    assert record.termination_reason is TerminationReason.SOURCE_FAILURE
    assert record.evidence_status is EvidenceStatus.TRUNCATED
    assert record.evidence_end_reason is EvidenceEndReason.SOURCE_FAILURE
    assert record.clip_path is not None and Path(record.clip_path).is_file()
    assert not (event_dir / ".transition.pending.json").exists()
    recovery.close()


def test_failed_encoded_clip_validation_is_never_published(tmp_path: Path):
    capture, _ = _capture(str(tmp_path), min_duration_s=1.0)
    initial = _activate(capture)
    event_dir = Path(initial.overlay_path).parent

    with (
        patch(
            "warehouse_vpc.evidence.clip_writer._validate_encoded_clip",
            side_effect=RuntimeError("simulated corrupt encoded clip"),
        ),
        pytest.raises(RuntimeError, match="simulated corrupt encoded clip"),
    ):
        capture.flush(1.0, CaptureEndReason.SOURCE_FAILURE)

    assert not (event_dir / "clip.mp4").exists()
    assert not (event_dir / "clip.partial.mp4").exists()
    stored = EvidenceRecord.from_dict(
        json.loads((event_dir / "record.json").read_text(encoding="utf-8"))
    )
    assert stored.evidence_status is EvidenceStatus.CAPTURING
    capture.close()


def test_old_database_ack_cannot_clear_a_newer_pending_snapshot(tmp_path: Path):
    capture, _ = _capture(
        str(tmp_path),
        min_duration_s=1.0,
        gap_tolerance_s=0.2,
        post_resolution_s=2.0,
    )
    initial = _activate(capture)

    updates = []
    for i in range(6, 9):
        updates.extend(capture.process_frame(_frame(i), [], _wall(i)))
    [resolved] = updates
    marker = Path(resolved.overlay_path).parent / ".store.pending.json"

    capture.mark_persisted(initial)
    assert marker.is_file()
    capture.mark_persisted(resolved)
    assert not marker.exists()
    capture.close()


def test_recovery_refuses_symlinked_event_package(tmp_path: Path):
    output_root = tmp_path / "events"
    outside = tmp_path / "outside"
    outside.mkdir()
    sentinel = outside / "record.json"
    sentinel.write_text("outside must not be read or changed", encoding="utf-8")
    output_root.mkdir()
    linked_event = output_root / ("evt_" + "9" * 32)
    linked_event.symlink_to(outside, target_is_directory=True)

    recovery, _ = _capture(str(output_root), min_duration_s=1.0)
    assert recovery.recover_interrupted() == []
    assert any("symlinked event package" in error for error in recovery.recovery_errors)
    assert sentinel.read_text(encoding="utf-8") == "outside must not be read or changed"
    assert linked_event.is_symlink()
    recovery.close()
