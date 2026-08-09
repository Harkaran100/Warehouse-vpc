"""L7-05: Unit tests for the shadow review layer.

Coverage:
  ReviewLabel model
    - CORRECT with no cause is valid
    - INCORRECT with a cause is valid (all four causes)
    - INCORRECT without cause raises ValueError
    - CORRECT with a cause raises ValueError
    - note field preserved on both label types

  ReviewStore
    - empty store: next_unlabelled() returns None
    - empty store: summary() returns zeros
    - save_event() inserts a row; next_unlabelled() returns it
    - save_event() accepts an exact immutable repeat without inserting it again
    - next_unlabelled() returns the oldest event first
    - save_label(CORRECT) removes event from queue; summary correct
    - save_label(INCORRECT + cause) stores cause correctly; summary correct
    - multiple events: labelling one leaves others in queue
    - summary counts across multiple events and labels
"""
from __future__ import annotations

import dataclasses
import hashlib
import pathlib
import sqlite3
from datetime import UTC, datetime, timedelta, timezone

import pytest

from warehouse_vpc.evidence.model import (
    DwellStatus,
    EventStatus,
    EvidenceEndReason,
    EvidenceRecord,
    EvidenceStatus,
    SourceKind,
    TerminationReason,
)
from warehouse_vpc.review.model import IncorrectCause, PrimaryLabel, ReviewLabel
from warehouse_vpc.review.store import ReviewStore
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
from warehouse_vpc.zones.model import LocationProfile

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_NOW = datetime.now(UTC)
_PROFILE = LocationProfile(
    location_profile_id="test-location-profile",
    camera_id="cam1",
    version=1,
    frame_width=1280,
    frame_height=720,
)
_PROCEDURE = ProcedureConfig(
    procedure_id="w_saf_004",
    version=1,
    name="Review test procedure",
    template_id="W-SAF-004",
    mode=ProcedureMode.SHADOW,
    entity=EntitySpec(entity_id="person", category="person"),
    zone_ref=ZoneRef(zone_id="aisle_1"),
    schedule_ref=ScheduleRef(schedule_id="shift"),
    timing=TimingSpec(min_duration_s=3.0),
    violation=ViolationSpec(
        violation_id="restricted-entry",
        rule_text="Person in aisle during shift",
    ),
)
_SOURCE_ASSET_ID = "asset_" + "a" * 64
_PROCESSING_RUN_ID = "run_" + "b" * 32


def _event_id(seed: str) -> str:
    if seed.startswith("evt_") and len(seed) == 36:
        return seed
    return "evt_" + hashlib.sha256(seed.encode()).hexdigest()[:32]


def _label(
    event_id: str = "evt1",
    primary: PrimaryLabel = PrimaryLabel.CORRECT,
    cause: IncorrectCause | None = None,
    note: str = "",
) -> ReviewLabel:
    return ReviewLabel(
        event_id=_event_id(event_id),
        primary=primary,
        cause=cause,
        note=note,
        reviewer="tester",
        reviewed_at=_NOW,
    )


def _record(
    event_id: str = "evt1",
    camera_id: str = "cam1",
    entry_ts: float = 10.0,
    exit_ts: float = 22.5,
) -> EvidenceRecord:
    resolved_event_id = _event_id(event_id)
    return EvidenceRecord(
        event_id=resolved_event_id,
        occurrence_id="occ_" + resolved_event_id.removeprefix("evt_"),
        source_kind=SourceKind.UPLOAD,
        source_asset_id=_SOURCE_ASSET_ID,
        processing_run_id=_PROCESSING_RUN_ID,
        stream_session_id=None,
        camera_id=camera_id,
        procedure_id="w_saf_004",
        procedure_version=1,
        procedure_hash=_PROCEDURE.content_hash,
        location_profile_id="test-location-profile",
        location_profile_version=1,
        location_profile_hash=_PROFILE.content_hash,
        template_id="W-SAF-004",
        mode=ProcedureMode.SHADOW,
        outcome=EventOutcome.VIOLATED,
        track_id=1,
        zone_id="aisle_1",
        entity_category="person",
        rule_text="Person in aisle during shift",
        severity="safety",
        entry_timestamp_s=entry_ts,
        violation_timestamp_s=entry_ts + 3.0,
        observed_through_timestamp_s=exit_ts,
        dwell_s=round(exit_ts - entry_ts, 6),
        dwell_status=DwellStatus.EXACT,
        event_status=EventStatus.RESOLVED,
        event_status_timestamp_s=exit_ts,
        termination_reason=TerminationReason.OBSERVED_EXIT,
        wall_time_violation="2026-08-04T09:00:13+00:00",
        created_at="2026-08-04T09:00:25+00:00",
        updated_at="2026-08-04T09:00:25+00:00",
        evidence_status=EvidenceStatus.COMPLETE,
        evidence_end_reason=EvidenceEndReason.POLICY_COMPLETE,
        clip_start_timestamp_s=max(0.0, entry_ts - 1.0),
        clip_end_timestamp_s=exit_ts + 1.0,
        clip_path="data/events/clip.mp4",
        overlay_path="data/events/overlay.jpg",
        location_profile_snapshot_path="data/events/location_profile.json",
        procedure_snapshot_path="data/events/procedure.json",
    )


@pytest.fixture()
def store(tmp_path: pathlib.Path) -> ReviewStore:
    s = ReviewStore(tmp_path / "test.db", evidence_checker=lambda _path: None)
    s.register_location_profile(_PROFILE)
    s.register_procedure(_PROCEDURE)
    yield s
    s.close()


# ---------------------------------------------------------------------------
# ReviewLabel model tests
# ---------------------------------------------------------------------------

def test_label_correct_no_cause_is_valid():
    lbl = _label(primary=PrimaryLabel.CORRECT, cause=None)
    assert lbl.primary == PrimaryLabel.CORRECT
    assert lbl.cause is None


def test_label_incorrect_with_wrong_boundary_is_valid():
    lbl = _label(primary=PrimaryLabel.INCORRECT, cause=IncorrectCause.WRONG_BOUNDARY, note="zone too wide")
    assert lbl.cause == IncorrectCause.WRONG_BOUNDARY


def test_label_incorrect_with_valid_exception_is_valid():
    lbl = _label(primary=PrimaryLabel.INCORRECT, cause=IncorrectCause.VALID_EXCEPTION, note="shift changeover")
    assert lbl.cause == IncorrectCause.VALID_EXCEPTION


def test_label_incorrect_with_not_observable_is_valid():
    lbl = _label(primary=PrimaryLabel.INCORRECT, cause=IncorrectCause.NOT_OBSERVABLE, note="pillar blocked view")
    assert lbl.cause == IncorrectCause.NOT_OBSERVABLE


def test_label_incorrect_with_model_error_is_valid():
    lbl = _label(primary=PrimaryLabel.INCORRECT, cause=IncorrectCause.MODEL_ERROR, note="shadow misdetected")
    assert lbl.cause == IncorrectCause.MODEL_ERROR


def test_label_incorrect_without_cause_raises():
    with pytest.raises(ValueError, match="cause is required"):
        _label(primary=PrimaryLabel.INCORRECT, cause=None)


def test_label_correct_with_cause_raises():
    with pytest.raises(ValueError, match="cause must be None"):
        _label(primary=PrimaryLabel.CORRECT, cause=IncorrectCause.MODEL_ERROR)


def test_label_incorrect_requires_nonblank_note():
    with pytest.raises(ValueError, match="note is required"):
        _label(
            primary=PrimaryLabel.INCORRECT,
            cause=IncorrectCause.MODEL_ERROR,
            note="   ",
        )


def test_label_requires_nonblank_reviewer():
    with pytest.raises(ValueError, match="reviewer must be a non-empty string"):
        dataclasses.replace(_label(), reviewer="   ")


@pytest.mark.parametrize(
    "reviewed_at",
    [
        datetime(2026, 8, 4, 9, 0, tzinfo=UTC).replace(tzinfo=None),
        datetime(2026, 8, 4, 10, 0, tzinfo=timezone(timedelta(hours=1))),
    ],
)
def test_label_requires_utc_review_timestamp(reviewed_at: datetime):
    with pytest.raises(ValueError, match="timezone-aware UTC"):
        dataclasses.replace(_label(), reviewed_at=reviewed_at)


def test_label_note_preserved():
    lbl = _label(primary=PrimaryLabel.CORRECT, note="looked fine to me")
    assert lbl.note == "looked fine to me"


def test_label_reviewer_preserved():
    lbl = ReviewLabel(
        event_id=_event_id("e1"), primary=PrimaryLabel.CORRECT, cause=None,
        note="", reviewer="alice", reviewed_at=_NOW,
    )
    assert lbl.reviewer == "alice"


# ---------------------------------------------------------------------------
# ReviewStore — empty state
# ---------------------------------------------------------------------------

def test_store_empty_queue_returns_none(store: ReviewStore):
    assert store.next_unlabelled() is None


def test_store_empty_summary_is_zeros(store: ReviewStore):
    assert store.summary() == {"total": 0, "reviewed": 0, "correct": 0}


# ---------------------------------------------------------------------------
# ReviewStore — save_event
# ---------------------------------------------------------------------------

def test_store_save_event_appears_in_queue(store: ReviewStore):
    store.save_event(_record())
    event = store.next_unlabelled()
    assert event is not None
    assert event["event_id"] == _event_id("evt1")
    assert event["camera_id"] == "cam1"


def test_store_save_event_idempotent(store: ReviewStore):
    assert store.save_event(_record()) is True
    assert store.save_event(_record()) is False  # exact immutable repeat
    assert store.summary()["total"] == 1


def test_store_rolls_back_event_and_transition_together(store: ReviewStore):
    store._con.executescript(
        """
        CREATE TRIGGER force_transition_failure
        BEFORE INSERT ON event_transitions
        BEGIN
            SELECT RAISE(ABORT, 'forced transition failure');
        END;
        """
    )
    store._con.commit()

    with pytest.raises(sqlite3.DatabaseError, match="forced transition failure"):
        store.save_event(_record())

    assert store._con.in_transaction is False
    assert store._con.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 0
    assert (
        store._con.execute("SELECT COUNT(*) FROM event_transitions").fetchone()[0]
        == 0
    )

    store._con.execute("DROP TRIGGER force_transition_failure")
    store._con.commit()
    assert store.save_event(_record()) is True
    assert store._con.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 1
    assert (
        store._con.execute("SELECT COUNT(*) FROM event_transitions").fetchone()[0]
        == 1
    )


def test_store_advances_open_event_without_creating_second_event(
    store: ReviewStore,
):
    final = _record()
    open_capturing = dataclasses.replace(
        final,
        observed_through_timestamp_s=13.0,
        dwell_s=3.0,
        dwell_status=DwellStatus.LOWER_BOUND,
        event_status=EventStatus.OPEN,
        event_status_timestamp_s=None,
        termination_reason=None,
        evidence_status=EvidenceStatus.CAPTURING,
        evidence_end_reason=None,
        clip_start_timestamp_s=None,
        clip_end_timestamp_s=None,
        clip_path=None,
    )
    assert store.save_event(open_capturing) is True
    assert store.next_unlabelled() is None
    assert store.save_event(final) is False
    assert store.summary()["total"] == 1
    assert store.next_unlabelled()["event_status"] == "RESOLVED"
    transitions = store._con.execute(
        "SELECT COUNT(*) FROM event_transitions WHERE event_id = ?",
        (_event_id("evt1"),),
    ).fetchone()[0]
    assert transitions == 2


def test_store_rejects_event_id_collision(store: ReviewStore):
    store.save_event(_record())
    changed = dataclasses.replace(_record(), rule_text="different rule")
    with pytest.raises(ValueError, match="collision"):
        store.save_event(changed)


def test_store_rejects_profile_version_reuse_with_changed_content(
    store: ReviewStore,
):
    changed = _PROFILE.model_copy(update={"frame_width": 640})
    with pytest.raises(ValueError, match="version conflict"):
        store.register_location_profile(changed)


def test_store_rejects_procedure_version_reuse_with_changed_content(
    store: ReviewStore,
):
    changed = _PROCEDURE.model_copy(
        update={"timing": TimingSpec(min_duration_s=5.0)}
    )
    with pytest.raises(ValueError, match="Procedure version conflict"):
        store.register_procedure(changed)


def test_store_requires_registered_matching_procedure(store: ReviewStore):
    unregistered = _PROCEDURE.model_copy(
        update={"procedure_id": "different-procedure"}
    )
    record = dataclasses.replace(
        _record(),
        procedure_id=unregistered.procedure_id,
        procedure_hash=unregistered.content_hash,
    )
    with pytest.raises(ValueError, match="is not registered"):
        store.save_event(record)

    wrong_hash = dataclasses.replace(_record(), procedure_hash="0" * 64)
    with pytest.raises(ValueError, match="procedure_hash does not match"):
        store.save_event(wrong_hash)


def test_store_next_unlabelled_returns_oldest_first(store: ReviewStore):
    # Insert newer event first, then older — should return older
    store.save_event(_record(event_id="evt_new", entry_ts=50.0, exit_ts=60.0))
    store.save_event(_record(event_id="evt_old", entry_ts=1.0, exit_ts=5.0))
    event = store.next_unlabelled()
    assert event["event_id"] == _event_id("evt_old")


def test_store_queue_uses_creation_time_across_source_timelines(
    store: ReviewStore,
):
    first_created = dataclasses.replace(
        _record(event_id="first-created", entry_ts=100.0, exit_ts=110.0),
        created_at="2026-08-04T09:00:00+00:00",
        updated_at="2026-08-04T09:00:00+00:00",
    )
    second_created = dataclasses.replace(
        _record(event_id="second-created", entry_ts=1.0, exit_ts=5.0),
        created_at="2026-08-04T09:01:00+00:00",
        updated_at="2026-08-04T09:01:00+00:00",
    )
    store.save_event(second_created)
    store.save_event(first_created)

    assert store.next_unlabelled()["event_id"] == first_created.event_id


def test_store_event_fields_round_trip(store: ReviewStore):
    store.save_event(_record(event_id="e42"))
    event = store.next_unlabelled()
    assert event["event_id"] == _event_id("e42")
    assert event["occurrence_id"].startswith("occ_")
    assert event["source_kind"] == "UPLOAD"
    assert event["source_asset_id"] == _SOURCE_ASSET_ID
    assert event["processing_run_id"] == _PROCESSING_RUN_ID
    assert event["stream_session_id"] is None
    assert event["procedure_hash"] == _PROCEDURE.content_hash
    assert event["camera_id"] == "cam1"
    assert event["template_id"] == "W-SAF-004"
    assert event["rule_text"] == "Person in aisle during shift"
    assert event["entry_ts"] == pytest.approx(10.0)
    assert event["exit_ts"] == pytest.approx(22.5)
    assert event["dwell_s"] == pytest.approx(12.5)


def test_store_rejects_camera_profile_mismatch_with_clear_error(
    store: ReviewStore,
):
    with pytest.raises(ValueError, match="camera/profile mismatch") as exc_info:
        store.save_event(_record(camera_id="cam_north"))

    message = str(exc_info.value)
    assert "cam_north" in message
    assert "cam1" in message
    assert "test-location-profile" in message
    assert store._con.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 0


# ---------------------------------------------------------------------------
# ReviewStore — save_label
# ---------------------------------------------------------------------------

def test_store_correct_label_removes_from_queue(store: ReviewStore):
    store.save_event(_record())
    store.save_label(_label(event_id="evt1", primary=PrimaryLabel.CORRECT))
    assert store.next_unlabelled() is None


def test_store_correct_label_summary(store: ReviewStore):
    store.save_event(_record())
    store.save_label(_label(event_id="evt1", primary=PrimaryLabel.CORRECT))
    assert store.summary() == {"total": 1, "reviewed": 1, "correct": 1}


def test_store_incorrect_label_removes_from_queue(store: ReviewStore):
    store.save_event(_record())
    store.save_label(_label(
        event_id="evt1",
        primary=PrimaryLabel.INCORRECT,
        cause=IncorrectCause.WRONG_BOUNDARY,
        note="zone too wide",
    ))
    assert store.next_unlabelled() is None


def test_store_incorrect_label_summary(store: ReviewStore):
    store.save_event(_record())
    store.save_label(_label(
        event_id="evt1",
        primary=PrimaryLabel.INCORRECT,
        cause=IncorrectCause.MODEL_ERROR,
        note="shadow",
    ))
    summary = store.summary()
    assert summary == {"total": 1, "reviewed": 1, "correct": 0}


def test_store_incorrect_cause_stored_correctly(store: ReviewStore):
    """Verify cause value is actually written to the DB."""
    import sqlite3 as _sqlite3
    store.save_event(_record())
    store.save_label(_label(
        event_id="evt1",
        primary=PrimaryLabel.INCORRECT,
        cause=IncorrectCause.VALID_EXCEPTION,
        note="shift changeover",
    ))
    con = _sqlite3.connect(str(store._path))
    row = con.execute("SELECT primary_label, cause, note FROM review_labels").fetchone()
    con.close()
    assert row == ("INCORRECT", "VALID_EXCEPTION", "shift changeover")


def test_store_rejects_label_before_evidence_is_reviewable(store: ReviewStore):
    final = _record()
    capturing = dataclasses.replace(
        final,
        observed_through_timestamp_s=13.0,
        dwell_s=3.0,
        dwell_status=DwellStatus.LOWER_BOUND,
        event_status=EventStatus.OPEN,
        event_status_timestamp_s=None,
        termination_reason=None,
        evidence_status=EvidenceStatus.CAPTURING,
        evidence_end_reason=None,
        clip_start_timestamp_s=None,
        clip_end_timestamp_s=None,
        clip_path=None,
    )
    store.save_event(capturing)

    with pytest.raises(ValueError, match="not reviewable.*CAPTURING"):
        store.save_label(_label())

    assert (
        store._con.execute("SELECT COUNT(*) FROM review_labels").fetchone()[0]
        == 0
    )


def test_store_allows_only_one_review_per_event(store: ReviewStore):
    store.save_event(_record())
    store.save_label(_label())

    with pytest.raises(ValueError, match="already been reviewed"):
        store.save_label(_label(note="duplicate submission"))

    assert (
        store._con.execute("SELECT COUNT(*) FROM review_labels").fetchone()[0]
        == 1
    )
    assert store.summary() == {"total": 1, "reviewed": 1, "correct": 1}


def test_store_rejects_terminal_evidence_path_replacement(store: ReviewStore):
    final = _record()
    store.save_event(final)
    changed_path = dataclasses.replace(
        final,
        clip_path="data/events/different-clip.mp4",
        updated_at="2026-08-04T09:01:00+00:00",
    )

    with pytest.raises(ValueError, match="terminal evidence artifact is immutable"):
        store.save_event(changed_path)

    stored_path = store._con.execute(
        "SELECT clip_path FROM events WHERE event_id = ?",
        (final.event_id,),
    ).fetchone()[0]
    assert stored_path == final.clip_path


def test_store_allows_later_resolution_without_replacing_finished_clip(
    store: ReviewStore,
):
    resolved = _record()
    clip_finished_while_open = dataclasses.replace(
        resolved,
        event_status=EventStatus.OPEN,
        event_status_timestamp_s=None,
        termination_reason=None,
        updated_at="2026-08-04T09:00:20+00:00",
    )
    assert store.save_event(clip_finished_while_open) is True
    assert store.save_event(resolved) is False
    assert store.next_unlabelled()["clip_path"] == resolved.clip_path


def test_missing_or_empty_evidence_blocks_review_until_restored(
    tmp_path: pathlib.Path,
):
    clip = tmp_path / "clip.mp4"
    local_store = ReviewStore(tmp_path / "availability.db")
    local_store.register_location_profile(_PROFILE)
    local_store.register_procedure(_PROCEDURE)
    record = dataclasses.replace(_record(), clip_path=str(clip))
    local_store.save_event(record)
    try:
        queued = local_store.next_unlabelled()
        assert queued["review_available"] is False
        assert "does not exist" in queued["review_blocked_reason"]
        with pytest.raises(ValueError, match="evidence unavailable"):
            local_store.save_label(_label())

        clip.touch()
        queued = local_store.next_unlabelled()
        assert queued["review_available"] is False
        assert "clip is empty" in queued["review_blocked_reason"]

        clip.write_bytes(b"validated evidence payload")
        assert local_store.next_unlabelled()["review_available"] is True
        local_store.save_label(_label())
        assert local_store.summary()["reviewed"] == 1
    finally:
        local_store.close()


def test_injected_checker_supports_future_cloud_evidence(tmp_path: pathlib.Path):
    cloud_store = ReviewStore(
        tmp_path / "cloud.db",
        evidence_checker=lambda uri: None if uri.startswith("cloud://") else "bad URI",
    )
    cloud_store.register_location_profile(_PROFILE)
    cloud_store.register_procedure(_PROCEDURE)
    cloud_store.save_event(
        dataclasses.replace(_record(), clip_path="cloud://triggered/event/clip.mp4")
    )
    try:
        assert cloud_store.next_unlabelled()["review_available"] is True
        cloud_store.save_label(_label())
    finally:
        cloud_store.close()


# ---------------------------------------------------------------------------
# ReviewStore — multiple events
# ---------------------------------------------------------------------------

def test_store_labelling_one_leaves_others_in_queue(store: ReviewStore):
    store.save_event(_record(event_id="evt1", entry_ts=10.0, exit_ts=20.0))
    store.save_event(_record(event_id="evt2", entry_ts=30.0, exit_ts=40.0))
    store.save_label(_label(event_id="evt1", primary=PrimaryLabel.CORRECT))
    event = store.next_unlabelled()
    assert event is not None
    assert event["event_id"] == _event_id("evt2")


def test_store_summary_multiple_events_mixed_labels(store: ReviewStore):
    store.save_event(_record(event_id="e1", entry_ts=1.0, exit_ts=5.0))
    store.save_event(_record(event_id="e2", entry_ts=6.0, exit_ts=10.0))
    store.save_event(_record(event_id="e3", entry_ts=11.0, exit_ts=15.0))

    store.save_label(_label(event_id="e1", primary=PrimaryLabel.CORRECT))
    store.save_label(_label(
        event_id="e2",
        primary=PrimaryLabel.INCORRECT,
        cause=IncorrectCause.WRONG_BOUNDARY,
        note="edge case",
    ))
    # e3 unreviewed

    summary = store.summary()
    assert summary["total"] == 3
    assert summary["reviewed"] == 2
    assert summary["correct"] == 1


def test_store_all_unlabelled_with_no_labels(store: ReviewStore):
    store.save_event(_record(event_id="e1", entry_ts=1.0, exit_ts=5.0))
    store.save_event(_record(event_id="e2", entry_ts=6.0, exit_ts=10.0))
    summary = store.summary()
    assert summary == {"total": 2, "reviewed": 0, "correct": 0}
    # Both events still in queue
    store.save_label(_label(event_id="e1", primary=PrimaryLabel.CORRECT))
    store.save_label(_label(event_id="e2", primary=PrimaryLabel.CORRECT))
    assert store.next_unlabelled() is None


def test_store_save_label_orphan_event_raises(store: ReviewStore):
    """Unknown event IDs fail with an actionable domain error."""
    with pytest.raises(ValueError, match="unknown event"):
        store.save_label(_label(event_id="does_not_exist", primary=PrimaryLabel.CORRECT))


def test_store_migrates_legacy_events_without_false_backfill(
    tmp_path: pathlib.Path,
):
    import sqlite3 as _sqlite3

    db_path = tmp_path / "legacy.db"
    con = _sqlite3.connect(db_path)
    con.executescript(
        """
        CREATE TABLE events (
            event_id TEXT PRIMARY KEY,
            camera_id TEXT NOT NULL,
            template_id TEXT NOT NULL,
            procedure_id TEXT NOT NULL,
            procedure_version INTEGER NOT NULL,
            entry_ts REAL NOT NULL,
            exit_ts REAL NOT NULL,
            dwell_s REAL NOT NULL,
            rule_text TEXT NOT NULL,
            severity TEXT NOT NULL,
            clip_path TEXT,
            overlay_path TEXT,
            created_at TEXT NOT NULL
        );
        CREATE TABLE review_labels (
            label_id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id TEXT NOT NULL REFERENCES events(event_id),
            primary_label TEXT NOT NULL,
            cause TEXT,
            note TEXT NOT NULL DEFAULT '',
            reviewer TEXT NOT NULL,
            reviewed_at TEXT NOT NULL
        );
        INSERT INTO events VALUES (
            'legacy-1', 'cam1', 'W-SAF-004', 'proc', 1,
            1.0, 2.0, 1.0, 'rule', 'safety', NULL, NULL, 'old'
        );
        """
    )
    con.commit()
    con.close()

    migrated = ReviewStore(db_path)
    try:
        columns = {
            row[1] for row in migrated._con.execute("PRAGMA table_info(events)")
        }
        assert set(_EXPECTED_TRACE_COLUMNS) <= columns
        row = migrated._con.execute(
            """
            SELECT location_profile_id, location_profile_version,
                   location_profile_hash
            FROM events WHERE event_id = 'legacy-1'
            """
        ).fetchone()
        assert row == (None, None, None)
        assert migrated.next_unlabelled()["location_profile_id"] is None
        assert migrated._con.execute("PRAGMA user_version").fetchone()[0] == 5
        indexes = {
            row[1]
            for row in migrated._con.execute("PRAGMA index_list(review_labels)")
        }
        assert "uq_review_labels_event" in indexes
    finally:
        migrated.close()


def test_store_refuses_newer_schema_without_downgrading_it(
    tmp_path: pathlib.Path,
):
    db_path = tmp_path / "future.db"
    con = sqlite3.connect(db_path)
    con.execute("CREATE TABLE future_marker (value TEXT)")
    con.execute("PRAGMA user_version = 99")
    con.commit()
    con.close()

    with pytest.raises(RuntimeError, match="newer than this application supports"):
        ReviewStore(db_path)

    con = sqlite3.connect(db_path)
    try:
        assert con.execute("PRAGMA user_version").fetchone()[0] == 99
        assert con.execute(
            "SELECT name FROM sqlite_master WHERE name = 'future_marker'"
        ).fetchone() == ("future_marker",)
    finally:
        con.close()


def test_failed_migration_rolls_back_all_schema_changes(tmp_path: pathlib.Path):
    db_path = tmp_path / "duplicate-v4.db"
    old = ReviewStore(db_path, evidence_checker=lambda _path: None)
    old.register_location_profile(_PROFILE)
    old.register_procedure(_PROCEDURE)
    old.save_event(_record())
    old.save_label(_label())
    old.close()

    con = sqlite3.connect(db_path)
    con.execute("DROP INDEX uq_review_labels_event")
    con.execute(
        """
        INSERT INTO review_labels
            (event_id, primary_label, cause, note, reviewer, reviewed_at)
        SELECT event_id, primary_label, cause, note, reviewer, reviewed_at
        FROM review_labels
        """
    )
    con.execute("ALTER TABLE events DROP COLUMN procedure_hash")
    con.execute("ALTER TABLE events DROP COLUMN procedure_snapshot_path")
    con.execute("PRAGMA user_version = 4")
    con.commit()
    con.close()

    with pytest.raises(RuntimeError, match="duplicate reviews exist"):
        ReviewStore(db_path)

    con = sqlite3.connect(db_path)
    try:
        assert con.execute("PRAGMA user_version").fetchone()[0] == 4
        columns = {row[1] for row in con.execute("PRAGMA table_info(events)")}
        assert "procedure_hash" not in columns
        assert "procedure_snapshot_path" not in columns
        assert con.execute("SELECT COUNT(*) FROM review_labels").fetchone()[0] == 2
    finally:
        con.close()


_EXPECTED_TRACE_COLUMNS = {
    "occurrence_id",
    "source_kind",
    "source_asset_id",
    "processing_run_id",
    "stream_session_id",
    "procedure_hash",
    "procedure_snapshot_path",
    "location_profile_id",
    "location_profile_version",
    "location_profile_hash",
    "profile_snapshot_path",
    "event_schema_version",
    "record_json",
}
