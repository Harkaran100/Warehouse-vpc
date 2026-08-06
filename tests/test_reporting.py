"""L8-03: Unit tests for the reporting layer.

Tests Reporter.compute() via ReviewStore fixtures — no raw SQL, no real
pipeline run required. Every test uses tmp_path for full isolation.

Coverage:
  - Empty DB: all counts zero, precision None
  - Events with no labels: unreviewed == total, precision None
  - All CORRECT: precision 1.0
  - All INCORRECT: precision 0.0
  - Mixed CORRECT / INCORRECT: precision calculated correctly
  - NOT_OBSERVABLE excluded from judged and precision denominator
  - All four IncorrectCause values counted and attributed correctly
  - unreviewed = total_events - reviewed (invariant)
  - judged = reviewed - not_observable (invariant)
  - Multiple events, partial review: unreviewed count correct
"""
from __future__ import annotations

import pathlib
from datetime import UTC, datetime

import pytest

from warehouse_vpc.evidence.model import EvidenceRecord
from warehouse_vpc.reporting.reporter import Reporter
from warehouse_vpc.review.model import IncorrectCause, PrimaryLabel, ReviewLabel
from warehouse_vpc.review.store import ReviewStore
from warehouse_vpc.vpd.model import EventOutcome, ProcedureMode
from warehouse_vpc.zones.model import LocationProfile

_NOW = datetime.now(UTC)
_PROFILE = LocationProfile(
    location_profile_id="test-location-profile",
    camera_id="cam1",
    version=1,
    frame_width=1280,
    frame_height=720,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _record(
    event_id: str,
    entry_ts: float = 1.0,
    exit_ts: float = 5.0,
    profile: LocationProfile = _PROFILE,
) -> EvidenceRecord:
    return EvidenceRecord(
        event_id=event_id,
        camera_id="cam1",
        procedure_id="w_saf_004",
        procedure_version=1,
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
        exit_timestamp_s=exit_ts,
        dwell_s=round(exit_ts - entry_ts, 6),
        wall_time_violation="2026-08-04T09:00:13+00:00",
        created_at="2026-08-04T09:00:25+00:00",
        clip_path="data/events/clip.mp4",
        overlay_path="data/events/overlay.jpg",
        location_profile_snapshot_path="data/events/location_profile.json",
    )


def _correct(event_id: str) -> ReviewLabel:
    return ReviewLabel(
        event_id=event_id, primary=PrimaryLabel.CORRECT, cause=None,
        note="", reviewer="tester", reviewed_at=_NOW,
    )


def _incorrect(event_id: str, cause: IncorrectCause, note: str = "test") -> ReviewLabel:
    return ReviewLabel(
        event_id=event_id, primary=PrimaryLabel.INCORRECT, cause=cause,
        note=note, reviewer="tester", reviewed_at=_NOW,
    )


@pytest.fixture()
def db(tmp_path: pathlib.Path):
    """Yields (ReviewStore, db_path) and closes the store after the test."""
    db_path = tmp_path / "test.db"
    store = ReviewStore(db_path)
    store.register_location_profile(_PROFILE)
    yield store, db_path
    store.close()


def _reporter(db_path: pathlib.Path) -> Reporter:
    return Reporter(db_path)


# ---------------------------------------------------------------------------
# Empty DB
# ---------------------------------------------------------------------------

def test_empty_db_all_zero(db):
    store, db_path = db
    r = _reporter(db_path)
    try:
        report = r.compute()
    finally:
        r.close()
    assert report.total_events == 0
    assert report.reviewed == 0
    assert report.correct == 0
    assert report.incorrect == 0
    assert report.not_observable == 0
    assert report.wrong_boundary == 0
    assert report.valid_exception == 0
    assert report.model_error == 0
    assert report.precision is None
    assert report.unreviewed == 0
    assert report.judged == 0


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
    assert report.total_events == 2
    assert report.reviewed == 0
    assert report.unreviewed == 2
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
    assert report.total_events == 2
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
    assert report.total_events == 4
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

def test_unreviewed_invariant(db):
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
    assert report.unreviewed == report.total_events - report.reviewed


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
    assert report.total_events == 6
    assert report.reviewed == 2
    assert report.unreviewed == 4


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
        reports = reporter.compute_all()
        with pytest.raises(ValueError, match="multiple"):
            reporter.compute()
    finally:
        reporter.close()

    assert len(reports) == 2
    assert {report.location_profile_version for report in reports} == {1, 2}
    assert [report.total_events for report in reports] == [1, 1]
