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
import pathlib
from datetime import UTC, datetime, timezone

import pytest

from warehouse_vpc.evidence.model import EvidenceRecord
from warehouse_vpc.review.model import IncorrectCause, PrimaryLabel, ReviewLabel
from warehouse_vpc.review.store import ReviewStore
from warehouse_vpc.vpd.model import EventOutcome, ProcedureMode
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


def _label(
    event_id: str = "evt1",
    primary: PrimaryLabel = PrimaryLabel.CORRECT,
    cause: IncorrectCause | None = None,
    note: str = "",
) -> ReviewLabel:
    return ReviewLabel(
        event_id=event_id,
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
    return EvidenceRecord(
        event_id=event_id,
        camera_id=camera_id,
        procedure_id="w_saf_004",
        procedure_version=1,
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
        exit_timestamp_s=exit_ts,
        dwell_s=round(exit_ts - entry_ts, 6),
        wall_time_violation="2026-08-04T09:00:13+00:00",
        created_at="2026-08-04T09:00:25+00:00",
        clip_path="data/events/clip.mp4",
        overlay_path="data/events/overlay.jpg",
        location_profile_snapshot_path="data/events/location_profile.json",
    )


@pytest.fixture()
def store(tmp_path: pathlib.Path) -> ReviewStore:
    s = ReviewStore(tmp_path / "test.db")
    s.register_location_profile(_PROFILE)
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


def test_label_note_preserved():
    lbl = _label(primary=PrimaryLabel.CORRECT, note="looked fine to me")
    assert lbl.note == "looked fine to me"


def test_label_reviewer_preserved():
    lbl = ReviewLabel(
        event_id="e1", primary=PrimaryLabel.CORRECT, cause=None,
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
    assert event["event_id"] == "evt1"
    assert event["camera_id"] == "cam1"


def test_store_save_event_idempotent(store: ReviewStore):
    assert store.save_event(_record()) is True
    assert store.save_event(_record()) is False  # exact immutable repeat
    assert store.summary()["total"] == 1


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


def test_store_next_unlabelled_returns_oldest_first(store: ReviewStore):
    # Insert newer event first, then older — should return older
    store.save_event(_record(event_id="evt_new", entry_ts=50.0, exit_ts=60.0))
    store.save_event(_record(event_id="evt_old", entry_ts=1.0, exit_ts=5.0))
    event = store.next_unlabelled()
    assert event["event_id"] == "evt_old"


def test_store_event_fields_round_trip(store: ReviewStore):
    store.save_event(_record(event_id="e42", camera_id="cam_north"))
    event = store.next_unlabelled()
    assert event["event_id"] == "e42"
    assert event["camera_id"] == "cam_north"
    assert event["template_id"] == "W-SAF-004"
    assert event["rule_text"] == "Person in aisle during shift"
    assert event["entry_ts"] == pytest.approx(10.0)
    assert event["exit_ts"] == pytest.approx(22.5)
    assert event["dwell_s"] == pytest.approx(12.5)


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


# ---------------------------------------------------------------------------
# ReviewStore — multiple events
# ---------------------------------------------------------------------------

def test_store_labelling_one_leaves_others_in_queue(store: ReviewStore):
    store.save_event(_record(event_id="evt1", entry_ts=10.0, exit_ts=20.0))
    store.save_event(_record(event_id="evt2", entry_ts=30.0, exit_ts=40.0))
    store.save_label(_label(event_id="evt1", primary=PrimaryLabel.CORRECT))
    event = store.next_unlabelled()
    assert event is not None
    assert event["event_id"] == "evt2"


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
    """save_label with an event_id that doesn't exist must raise (FK enforcement)."""
    import sqlite3 as _sqlite3
    with pytest.raises(_sqlite3.IntegrityError):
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
    finally:
        migrated.close()


_EXPECTED_TRACE_COLUMNS = {
    "location_profile_id",
    "location_profile_version",
    "location_profile_hash",
    "profile_snapshot_path",
    "event_schema_version",
    "record_json",
}
