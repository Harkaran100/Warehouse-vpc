"""L8-03: Unit tests for the reporting layer.

Tests Reporter.compute() via ReviewStore fixtures — no raw SQL, no real
pipeline run required. Every test uses tmp_path for full isolation.

Coverage:
  - Empty DB: all counts zero, precision None
  - All fired events split into reviewable, capturing, and failed evidence
  - Events with no labels: unreviewed eligible == review eligible
  - All CORRECT: precision 1.0
  - All INCORRECT: precision 0.0
  - Mixed CORRECT / INCORRECT: precision calculated correctly
  - NOT_OBSERVABLE excluded from judged and precision denominator
  - All four IncorrectCause values counted and attributed correctly
  - Judged false positives exclude NOT_OBSERVABLE
  - Review and evidence count invariants
  - judged = reviewed - not_observable (invariant)
  - Read-only opening, explicit schema migration, and missing-path rejection
  - Malformed legacy labels and partial trace identities fail descriptively
"""
from __future__ import annotations

import hashlib
import pathlib
import sqlite3
from datetime import UTC, datetime

import pytest

from scripts.report import _format_generated_at, _print_report
from warehouse_vpc.evidence.model import (
    DwellStatus,
    EventStatus,
    EvidenceEndReason,
    EvidenceRecord,
    EvidenceStatus,
    SourceKind,
    TerminationReason,
)
from warehouse_vpc.reporting.reporter import Reporter, ReportingDataError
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
    name="Reporting test procedure",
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
_SOURCE_ASSET_ID = "asset_" + "c" * 64
_PROCESSING_RUN_ID = "run_" + "d" * 32


def _event_id(seed: str) -> str:
    if seed.startswith("evt_") and len(seed) == 36:
        return seed
    return "evt_" + hashlib.sha256(seed.encode()).hexdigest()[:32]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _record(
    event_id: str,
    entry_ts: float = 1.0,
    exit_ts: float = 5.0,
    profile: LocationProfile = _PROFILE,
) -> EvidenceRecord:
    resolved_event_id = _event_id(event_id)
    return EvidenceRecord(
        event_id=resolved_event_id,
        occurrence_id="occ_" + resolved_event_id.removeprefix("evt_"),
        source_kind=SourceKind.UPLOAD,
        source_asset_id=_SOURCE_ASSET_ID,
        processing_run_id=_PROCESSING_RUN_ID,
        stream_session_id=None,
        camera_id="cam1",
        procedure_id="w_saf_004",
        procedure_version=1,
        procedure_hash=_PROCEDURE.content_hash,
        location_profile_id=profile.location_profile_id,
        location_profile_version=profile.version,
        location_profile_hash=profile.content_hash,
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


def _correct(event_id: str) -> ReviewLabel:
    return ReviewLabel(
        event_id=_event_id(event_id), primary=PrimaryLabel.CORRECT, cause=None,
        note="", reviewer="tester", reviewed_at=_NOW,
    )


def _incorrect(event_id: str, cause: IncorrectCause, note: str = "test") -> ReviewLabel:
    return ReviewLabel(
        event_id=_event_id(event_id), primary=PrimaryLabel.INCORRECT, cause=cause,
        note=note, reviewer="tester", reviewed_at=_NOW,
    )


@pytest.fixture()
def db(tmp_path: pathlib.Path):
    """Yields (ReviewStore, db_path) and closes the store after the test."""
    db_path = tmp_path / "test.db"
    store = ReviewStore(db_path, evidence_checker=lambda _path: None)
    store.register_location_profile(_PROFILE)
    store.register_procedure(_PROCEDURE)
    yield store, db_path
    store.close()


def _reporter(db_path: pathlib.Path) -> Reporter:
    return Reporter(db_path)


# ---------------------------------------------------------------------------
# Empty DB
# ---------------------------------------------------------------------------

def test_empty_db_all_zero(db):
    _store, db_path = db
    r = _reporter(db_path)
    try:
        report = r.compute()
    finally:
        r.close()
    assert report.total_fired == 0
    assert report.review_eligible == 0
    assert report.awaiting_evidence == 0
    assert report.evidence_failed == 0
    assert report.evidence_complete == 0
    assert report.evidence_truncated == 0
    assert report.observation_lost == 0
    assert report.reviewed == 0
    assert report.correct == 0
    assert report.incorrect == 0
    assert report.not_observable == 0
    assert report.wrong_boundary == 0
    assert report.valid_exception == 0
    assert report.model_error == 0
    assert report.precision is None
    assert report.unreviewed_eligible == 0
    assert report.judged_false_positives == 0
    assert report.judged == 0
    assert report.generated_at.utcoffset() is not None
    assert report.generated_at.utcoffset().total_seconds() == 0
    assert _format_generated_at(report.generated_at).endswith("Z")


# ---------------------------------------------------------------------------
# Events with no labels
# ---------------------------------------------------------------------------

def test_no_labels_unreviewed_equals_total(db):
    store, db_path = db
    store.save_event(_record("e1"))
    store.save_event(_record("e2", entry_ts=10.0, exit_ts=15.0))
    r = _reporter(db_path)
    try:
        report = r.compute()
    finally:
        r.close()
    assert report.total_fired == 2
    assert report.review_eligible == 2
    assert report.reviewed == 0
    assert report.unreviewed_eligible == 2
    assert report.precision is None


# ---------------------------------------------------------------------------
# All CORRECT
# ---------------------------------------------------------------------------

def test_all_correct_precision_100(db):
    store, db_path = db
    store.save_event(_record("e1"))
    store.save_event(_record("e2", entry_ts=10.0, exit_ts=15.0))
    store.save_label(_correct("e1"))
    store.save_label(_correct("e2"))
    r = _reporter(db_path)
    try:
        report = r.compute()
    finally:
        r.close()
    assert report.total_fired == 2
    assert report.reviewed == 2
    assert report.correct == 2
    assert report.incorrect == 0
    assert report.judged == 2
    assert report.precision == pytest.approx(1.0)


# ---------------------------------------------------------------------------
# All INCORRECT
# ---------------------------------------------------------------------------

def test_all_incorrect_precision_zero(db):
    store, db_path = db
    store.save_event(_record("e1"))
    store.save_label(_incorrect("e1", IncorrectCause.MODEL_ERROR))
    r = _reporter(db_path)
    try:
        report = r.compute()
    finally:
        r.close()
    assert report.correct == 0
    assert report.incorrect == 1
    assert report.judged_false_positives == 1
    assert report.judged == 1
    assert report.precision == pytest.approx(0.0)


# ---------------------------------------------------------------------------
# Mixed labels
# ---------------------------------------------------------------------------

def test_mixed_precision_calculated_correctly(db):
    store, db_path = db
    for i in range(4):
        store.save_event(_record(f"e{i}", entry_ts=float(i * 10), exit_ts=float(i * 10 + 5)))
    store.save_label(_correct("e0"))
    store.save_label(_correct("e1"))
    store.save_label(_correct("e2"))
    store.save_label(_incorrect("e3", IncorrectCause.WRONG_BOUNDARY))
    r = _reporter(db_path)
    try:
        report = r.compute()
    finally:
        r.close()
    assert report.total_fired == 4
    assert report.reviewed == 4
    assert report.correct == 3
    assert report.incorrect == 1
    assert report.judged == 4
    assert report.precision == pytest.approx(0.75)


# ---------------------------------------------------------------------------
# NOT_OBSERVABLE excluded from precision
# ---------------------------------------------------------------------------

def test_not_observable_excluded_from_judged(db):
    store, db_path = db
    store.save_event(_record("e1"))
    store.save_event(_record("e2", entry_ts=10.0, exit_ts=15.0))
    store.save_label(_correct("e1"))
    store.save_label(_incorrect("e2", IncorrectCause.NOT_OBSERVABLE, note="occlusion"))
    r = _reporter(db_path)
    try:
        report = r.compute()
    finally:
        r.close()
    assert report.reviewed == 2
    assert report.not_observable == 1
    assert report.judged == 1           # only e1 is judged
    assert report.judged_false_positives == 0
    assert report.precision == pytest.approx(1.0)   # 1/1


def test_all_not_observable_precision_none(db):
    store, db_path = db
    store.save_event(_record("e1"))
    store.save_label(_incorrect("e1", IncorrectCause.NOT_OBSERVABLE, note="blocked"))
    r = _reporter(db_path)
    try:
        report = r.compute()
    finally:
        r.close()
    assert report.judged == 0
    assert report.judged_false_positives == 0
    assert report.precision is None


# ---------------------------------------------------------------------------
# All four IncorrectCause values counted separately
# ---------------------------------------------------------------------------

def test_all_causes_counted(db):
    store, db_path = db
    causes = [
        IncorrectCause.WRONG_BOUNDARY,
        IncorrectCause.VALID_EXCEPTION,
        IncorrectCause.NOT_OBSERVABLE,
        IncorrectCause.MODEL_ERROR,
    ]
    for i, cause in enumerate(causes):
        store.save_event(_record(f"e{i}", entry_ts=float(i * 10), exit_ts=float(i * 10 + 5)))
        store.save_label(_incorrect(f"e{i}", cause))
    r = _reporter(db_path)
    try:
        report = r.compute()
    finally:
        r.close()
    assert report.wrong_boundary == 1
    assert report.valid_exception == 1
    assert report.not_observable == 1
    assert report.model_error == 1
    assert report.incorrect == 4
    assert report.correct == 0


# ---------------------------------------------------------------------------
# Invariants
# ---------------------------------------------------------------------------

def test_unreviewed_eligible_invariant(db):
    store, db_path = db
    for i in range(5):
        store.save_event(_record(f"e{i}", entry_ts=float(i * 10), exit_ts=float(i * 10 + 5)))
    store.save_label(_correct("e0"))
    store.save_label(_correct("e1"))
    r = _reporter(db_path)
    try:
        report = r.compute()
    finally:
        r.close()
    assert (
        report.unreviewed_eligible
        == report.review_eligible - report.reviewed
    )


def test_judged_invariant(db):
    store, db_path = db
    store.save_event(_record("e1"))
    store.save_event(_record("e2", entry_ts=10.0, exit_ts=15.0))
    store.save_label(_correct("e1"))
    store.save_label(_incorrect("e2", IncorrectCause.NOT_OBSERVABLE, note="blocked"))
    r = _reporter(db_path)
    try:
        report = r.compute()
    finally:
        r.close()
    assert report.judged == report.reviewed - report.not_observable


def test_partial_review_unreviewed_count(db):
    store, db_path = db
    for i in range(6):
        store.save_event(_record(f"e{i}", entry_ts=float(i * 10), exit_ts=float(i * 10 + 5)))
    store.save_label(_correct("e0"))
    store.save_label(_correct("e1"))
    r = _reporter(db_path)
    try:
        report = r.compute()
    finally:
        r.close()
    assert report.total_fired == 6
    assert report.reviewed == 2
    assert report.unreviewed_eligible == 4


def test_profile_versions_are_reported_separately(db):
    store, db_path = db
    profile_v2 = _PROFILE.model_copy(update={"version": 2, "frame_width": 640})
    store.register_location_profile(profile_v2)
    store.save_event(_record("v1-event", profile=_PROFILE))
    store.save_event(
        _record("v2-event", entry_ts=10.0, exit_ts=15.0, profile=profile_v2)
    )

    reporter = _reporter(db_path)
    try:
        statements: list[str] = []
        reporter._con.set_trace_callback(statements.append)
        reports = reporter.compute_all()
        reporter._con.set_trace_callback(None)
        with pytest.raises(ValueError, match="multiple"):
            reporter.compute()
    finally:
        reporter.close()

    assert len(reports) == 2
    assert {report.location_profile_version for report in reports} == {1, 2}
    assert [report.total_fired for report in reports] == [1, 1]
    assert len({report.generated_at for report in reports}) == 1
    aggregation_queries = [
        statement
        for statement in statements
        if "FROM events e" in statement
        and "GROUP BY e.camera_id" in statement
    ]
    assert len(aggregation_queries) == 1


def test_reporting_run_uses_one_stable_snapshot(db, monkeypatch):
    store, db_path = db
    store.save_event(_record("snapshot-event"))
    store.close()
    with sqlite3.connect(db_path) as con:
        assert con.execute("PRAGMA journal_mode = WAL").fetchone()[0] == "wal"

    reporter = _reporter(db_path)
    original_validate_labels = reporter._validate_labels

    def validate_then_advance_evidence() -> None:
        original_validate_labels()
        with sqlite3.connect(db_path) as writer:
            writer.execute(
                """
                UPDATE events
                SET evidence_status = 'TRUNCATED'
                WHERE event_id = ?
                """,
                (_event_id("snapshot-event"),),
            )

    monkeypatch.setattr(
        reporter,
        "_validate_labels",
        validate_then_advance_evidence,
    )
    try:
        snapshot_report = reporter.compute()
        assert reporter.generated_at == snapshot_report.generated_at
    finally:
        reporter.close()

    assert snapshot_report.evidence_complete == 1
    assert snapshot_report.evidence_truncated == 0

    later_reporter = _reporter(db_path)
    try:
        later_report = later_reporter.compute()
    finally:
        later_reporter.close()
    assert later_report.evidence_complete == 0
    assert later_report.evidence_truncated == 1


# ---------------------------------------------------------------------------
# Evidence lifecycle visibility
# ---------------------------------------------------------------------------

def test_all_fired_events_and_evidence_states_are_reported(db, capsys):
    store, db_path = db
    for index, event_id in enumerate(("complete", "truncated", "capturing", "failed")):
        store.save_event(
            _record(
                event_id,
                entry_ts=float(index * 10 + 1),
                exit_ts=float(index * 10 + 6),
            )
        )

    with sqlite3.connect(db_path) as con:
        con.execute(
            "UPDATE events SET evidence_status = 'TRUNCATED' WHERE event_id = ?",
            (_event_id("truncated"),),
        )
        con.execute(
            """
            UPDATE events
            SET evidence_status = 'CAPTURING', event_status = 'OPEN',
                termination_reason = NULL
            WHERE event_id = ?
            """,
            (_event_id("capturing"),),
        )
        con.execute(
            """
            UPDATE events
            SET evidence_status = 'FAILED', event_status = 'OBSERVATION_LOST',
                termination_reason = 'PROCESS_RECOVERY'
            WHERE event_id = ?
            """,
            (_event_id("failed"),),
        )

    reporter = _reporter(db_path)
    try:
        report = reporter.compute()
    finally:
        reporter.close()

    assert report.total_fired == 4
    assert report.review_eligible == 2
    assert report.evidence_complete == 1
    assert report.evidence_truncated == 1
    assert report.awaiting_evidence == 1
    assert report.evidence_failed == 1
    assert report.observation_lost == 1
    assert report.unreviewed_eligible == 2

    _print_report(report)
    output = capsys.readouterr().out
    assert "Total events fired     : 4" in output
    assert "Review eligible        : 2" in output
    assert "Awaiting evidence      : 1" in output
    assert "Evidence failed        : 1" in output
    assert "Truncated clips    : 1" in output
    assert "Observation lost       : 1" in output
    assert "WARNING: 1 reviewable clip(s) are truncated" in output


def test_unknown_evidence_status_is_rejected(db):
    store, db_path = db
    store.save_event(_record("bad-status"))
    with sqlite3.connect(db_path) as con:
        con.execute(
            "UPDATE events SET evidence_status = 'LOST' WHERE event_id = ?",
            (_event_id("bad-status"),),
        )

    reporter = _reporter(db_path)
    try:
        with pytest.raises(ReportingDataError, match="unsupported evidence_status"):
            reporter.compute_all()
    finally:
        reporter.close()


# ---------------------------------------------------------------------------
# Read-only database handling and schema validation
# ---------------------------------------------------------------------------

def test_missing_database_is_rejected_without_creating_it(tmp_path):
    missing = tmp_path / "typo.db"
    with pytest.raises(FileNotFoundError, match="does not exist"):
        Reporter(missing)
    assert not missing.exists()


def test_reporter_connection_rejects_writes(db):
    _store, db_path = db
    reporter = _reporter(db_path)
    try:
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            reporter._con.execute("DELETE FROM events")
    finally:
        reporter.close()


def test_reporter_requires_separate_layer7_migration(db):
    store, db_path = db
    store.close()
    with sqlite3.connect(db_path) as con:
        con.execute("PRAGMA user_version = 4")

    with pytest.raises(ReportingDataError, match="Layer 7 migration"):
        Reporter(db_path)

    with sqlite3.connect(db_path) as con:
        assert con.execute("PRAGMA user_version").fetchone()[0] == 4


# ---------------------------------------------------------------------------
# Malformed legacy data and traceability
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    ("primary", "cause", "note"),
    [
        ("MAYBE", None, ""),
        ("INCORRECT", None, "missing cause"),
        ("CORRECT", "MODEL_ERROR", "impossible combination"),
        ("INCORRECT", "MODEL_ERROR", ""),
    ],
)
def test_malformed_raw_labels_are_rejected(db, primary, cause, note):
    store, db_path = db
    store.save_event(_record("malformed-label"))
    with sqlite3.connect(db_path) as con:
        con.execute(
            """
            INSERT INTO review_labels
                (event_id, primary_label, cause, note, reviewer, reviewed_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                _event_id("malformed-label"),
                primary,
                cause,
                note,
                "legacy-reviewer",
                _NOW.isoformat(),
            ),
        )

    reporter = _reporter(db_path)
    try:
        with pytest.raises(ReportingDataError, match="malformed"):
            reporter.compute_all()
    finally:
        reporter.close()


def test_label_on_non_reviewable_event_is_rejected(db):
    store, db_path = db
    store.save_event(_record("bad-label-state"))
    store.save_label(_correct("bad-label-state"))
    with sqlite3.connect(db_path) as con:
        con.execute(
            "UPDATE events SET evidence_status = 'FAILED' WHERE event_id = ?",
            (_event_id("bad-label-state"),),
        )

    reporter = _reporter(db_path)
    try:
        with pytest.raises(ReportingDataError, match="non-reviewable"):
            reporter.compute_all()
    finally:
        reporter.close()


def test_duplicate_raw_labels_are_rejected(db):
    store, db_path = db
    store.save_event(_record("duplicate-label"))
    store.close()
    with sqlite3.connect(db_path) as con:
        con.execute("DROP INDEX uq_review_labels_event")
        for reviewer in ("first", "second"):
            con.execute(
                """
                INSERT INTO review_labels
                    (event_id, primary_label, cause, note, reviewer, reviewed_at)
                VALUES (?, 'CORRECT', NULL, '', ?, ?)
                """,
                (_event_id("duplicate-label"), reviewer, _NOW.isoformat()),
            )

    reporter = _reporter(db_path)
    try:
        with pytest.raises(ReportingDataError, match="2 review labels"):
            reporter.compute_all()
    finally:
        reporter.close()


def test_partial_profile_trace_is_rejected_descriptively(tmp_path):
    db_path = tmp_path / "partial-trace.db"
    with sqlite3.connect(db_path) as con:
        con.executescript(
            """
            CREATE TABLE events (
                event_id TEXT PRIMARY KEY,
                camera_id TEXT,
                procedure_id TEXT,
                procedure_version INTEGER,
                procedure_hash TEXT,
                location_profile_id TEXT,
                location_profile_version INTEGER,
                location_profile_hash TEXT,
                event_status TEXT,
                evidence_status TEXT
            );
            CREATE TABLE review_labels (
                label_id INTEGER PRIMARY KEY,
                event_id TEXT,
                primary_label TEXT,
                cause TEXT,
                note TEXT,
                reviewer TEXT,
                reviewed_at TEXT
            );
            PRAGMA user_version = 5;
            """
        )
        con.execute(
            """
            INSERT INTO events VALUES
                (?, 'cam1', 'procedure', 1, ?, 'profile', 1, NULL,
                 'RESOLVED', 'COMPLETE')
            """,
            (_event_id("partial-trace"), "a" * 64),
        )

    reporter = _reporter(db_path)
    try:
        with pytest.raises(
            ReportingDataError,
            match="missing location_profile_hash",
        ):
            reporter.compute_all()
    finally:
        reporter.close()
