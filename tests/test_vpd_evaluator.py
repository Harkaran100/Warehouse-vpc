"""L5-06: Unit tests for ProcedureEvaluator and is_schedule_active.

All tests are synthetic — no video, no model, no config files.
ProcedureConfig and Zone are constructed directly in test fixtures.
Tests run in milliseconds and cover every branch of the state machine.
"""
from __future__ import annotations

import datetime

import pytest
from pydantic import ValidationError

from warehouse_vpc.common.types import BoundingBox, TrackedDetection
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
from warehouse_vpc.vpd.schedule import Schedule, ScheduleDay, TimeWindow, is_schedule_active
from warehouse_vpc.zones.model import LocationProfile, OccupancyRule, Zone

# ---------------------------------------------------------------------------
# Shared fixtures
# ---------------------------------------------------------------------------

# 100×100 square zone; BOTTOM_CENTER rule: feet at (cx, y2) must be inside.
SQUARE_ZONE = Zone(
    zone_id="aisle_1",
    name="Aisle",
    purpose="aisle",
    polygon=[(0, 0), (100, 0), (100, 100), (0, 100)],
    occupancy_rule=OccupancyRule.BOTTOM_CENTER,
)

# Monday–Friday, 06:00–22:00 UTC (timezone="UTC" so no conversion needed).
WEEKDAY_SCHEDULE = Schedule(
    schedule_id="forklift_hours",
    timezone="UTC",
    days=[ScheduleDay(
        weekdays=[0, 1, 2, 3, 4],
        windows=[TimeWindow(start=datetime.time(6, 0), end=datetime.time(22, 0))],
    )],
)

LOCATION_PROFILE = LocationProfile(
    location_profile_id="test-location-profile",
    camera_id="cam-1",
    version=3,
    frame_width=100,
    frame_height=100,
    zones=[SQUARE_ZONE],
    schedules=[WEEKDAY_SCHEDULE],
)

# Monday 10:00 UTC — inside schedule.
ACTIVE_TIME = datetime.datetime(2026, 8, 3, 10, 0, 0, tzinfo=datetime.UTC)
# Monday 23:00 UTC — outside schedule.
INACTIVE_TIME = datetime.datetime(2026, 8, 3, 23, 0, 0, tzinfo=datetime.UTC)
# Saturday 10:00 UTC — weekend, outside schedule.
WEEKEND_TIME = datetime.datetime(2026, 8, 8, 10, 0, 0, tzinfo=datetime.UTC)


def _config(
    min_duration_s: float = 3.0,
    gap_tolerance_s: float = 1.0,
    cooldown_s: float = 30.0,
) -> ProcedureConfig:
    return ProcedureConfig(
        procedure_id="test-proc",
        version=1,
        name="Test",
        template_id="W-SAF-004",
        mode=ProcedureMode.SHADOW,
        entity=EntitySpec(entity_id="e1", category="person"),
        zone_ref=ZoneRef(zone_id="aisle_1"),
        schedule_ref=ScheduleRef(schedule_id="forklift_hours"),
        timing=TimingSpec(
            min_duration_s=min_duration_s,
            gap_tolerance_s=gap_tolerance_s,
            cooldown_s=cooldown_s,
        ),
        violation=ViolationSpec(
            violation_id="v1",
            outcome=EventOutcome.VIOLATED,
            rule_text="PRESENT(person, aisle_1) FOR >= 3s",
        ),
    )


def _evaluator(cfg: ProcedureConfig | None = None) -> ProcedureEvaluator:
    return ProcedureEvaluator(
        _config() if cfg is None else cfg,
        LOCATION_PROFILE,
    )


def _det(track_id: int, ts: float, inside: bool = True) -> TrackedDetection:
    """Synthetic detection.

    inside=True  → feet at (50, 99) which is inside SQUARE_ZONE.
    inside=False → box far outside the zone.
    """
    box = BoundingBox(40, -50, 60, 99) if inside else BoundingBox(200, 200, 260, 260)
    return TrackedDetection(
        label="person",
        confidence=0.9,
        box=box,
        frame_index=0,
        timestamp_s=ts,
        track_id=track_id,
    )


# ---------------------------------------------------------------------------
# Schedule tests
# ---------------------------------------------------------------------------

def test_schedule_active_in_window():
    assert is_schedule_active(WEEKDAY_SCHEDULE, ACTIVE_TIME)


def test_schedule_inactive_outside_window():
    assert not is_schedule_active(WEEKDAY_SCHEDULE, INACTIVE_TIME)


def test_schedule_inactive_on_weekend():
    assert not is_schedule_active(WEEKDAY_SCHEDULE, WEEKEND_TIME)


def test_schedule_boundary_at_start_is_active():
    # 06:00:00 exactly — inclusive start.
    t = datetime.datetime(2026, 8, 3, 6, 0, 0, tzinfo=datetime.UTC)
    assert is_schedule_active(WEEKDAY_SCHEDULE, t)


def test_schedule_boundary_at_end_is_inactive():
    # 22:00:00 exactly — exclusive end.
    t = datetime.datetime(2026, 8, 3, 22, 0, 0, tzinfo=datetime.UTC)
    assert not is_schedule_active(WEEKDAY_SCHEDULE, t)


def test_overnight_window_uses_the_timestamp_actual_weekday():
    """Weekdays are literal local calendar days, including after midnight.

    A Monday 22:00-06:00 rule covers Monday's early and late segments. Tuesday
    after midnight must be configured as Tuesday rather than inherited from
    Monday.
    """
    schedule = Schedule(
        schedule_id="night",
        timezone="UTC",
        days=[ScheduleDay(
            weekdays=[0],
            windows=[TimeWindow(start=datetime.time(22, 0), end=datetime.time(6, 0))],
        )],
    )

    assert is_schedule_active(
        schedule,
        datetime.datetime(2026, 8, 3, 2, 0, tzinfo=datetime.UTC),
    )
    assert is_schedule_active(
        schedule,
        datetime.datetime(2026, 8, 3, 23, 0, tzinfo=datetime.UTC),
    )
    assert not is_schedule_active(
        schedule,
        datetime.datetime(2026, 8, 4, 2, 0, tzinfo=datetime.UTC),
    )


# ---------------------------------------------------------------------------
# Evaluator: schedule gate
# ---------------------------------------------------------------------------

def test_no_event_when_schedule_inactive():
    ev = _evaluator()
    results = []
    for ts in [0.0, 1.0, 2.0, 3.0, 4.0]:
        results += ev.evaluate([_det(1, ts)], ts, INACTIVE_TIME)
    assert results == []


def test_no_event_on_weekend():
    ev = _evaluator()
    results = []
    for ts in [0.0, 1.0, 2.0, 3.0, 4.0]:
        results += ev.evaluate([_det(1, ts)], ts, WEEKEND_TIME)
    assert results == []


# ---------------------------------------------------------------------------
# Evaluator: threshold
# ---------------------------------------------------------------------------

def test_no_event_below_min_duration():
    ev = _evaluator()
    results = []
    for ts in [0.0, 0.5, 1.0, 1.5, 2.0, 2.5]:
        results += ev.evaluate([_det(1, ts)], ts, ACTIVE_TIME)
    assert results == []


def test_event_fires_at_min_duration():
    ev = _evaluator()
    results = []
    for ts in [0.0, 1.0, 2.0, 3.0, 4.0]:
        results += ev.evaluate([_det(1, ts)], ts, ACTIVE_TIME)
    assert len(results) == 1
    e = results[0]
    assert e.track_id == 1
    assert e.outcome == EventOutcome.VIOLATED
    assert e.mode == ProcedureMode.SHADOW
    assert e.zone_id == "aisle_1"
    assert e.location_profile_id == "test-location-profile"
    assert e.location_profile_version == 3
    assert e.location_profile_hash == LOCATION_PROFILE.content_hash
    assert e.entry_timestamp_s == 0.0
    assert e.violation_timestamp_s == 3.0


def test_event_carries_rule_text():
    ev = _evaluator()
    results = []
    for ts in [0.0, 1.0, 2.0, 3.0]:
        results += ev.evaluate([_det(1, ts)], ts, ACTIVE_TIME)
    assert results[0].rule_text == "PRESENT(person, aisle_1) FOR >= 3s"


# ---------------------------------------------------------------------------
# Evaluator: gap tolerance
# ---------------------------------------------------------------------------

def test_gap_within_tolerance_does_not_reset():
    """A gap shorter than gap_tolerance_s should not reset the accumulator."""
    ev = _evaluator(_config(min_duration_s=3.0, gap_tolerance_s=1.5))
    results = []
    for ts in [0.0, 1.0, 2.0]:
        results += ev.evaluate([_det(1, ts)], ts, ACTIVE_TIME)
    # Gap of 0.8s — within tolerance of 1.5s.
    results += ev.evaluate([], 2.8, ACTIVE_TIME)
    # Back in zone — accumulator should continue from entry_timestamp_s=0.0.
    for ts in [3.5, 4.0]:
        results += ev.evaluate([_det(1, ts)], ts, ACTIVE_TIME)
    assert len(results) == 1
    assert results[0].entry_timestamp_s == 0.0


def test_gap_exceeding_tolerance_resets_accumulator():
    """A gap longer than gap_tolerance_s should expire the track."""
    ev = _evaluator(_config(min_duration_s=3.0, gap_tolerance_s=1.0))
    results = []
    for ts in [0.0, 1.0, 2.0]:
        results += ev.evaluate([_det(1, ts)], ts, ACTIVE_TIME)
    # Gap of 2.0s — exceeds tolerance of 1.0s; track should be expired.
    results += ev.evaluate([], 4.0, ACTIVE_TIME)
    # Re-enters zone: accumulator starts fresh from t=4.5.
    for ts in [4.5, 5.0, 5.5]:
        results += ev.evaluate([_det(1, ts)], ts, ACTIVE_TIME)
    # Only 1.0s of new accumulation — no event.
    assert results == []


# ---------------------------------------------------------------------------
# Evaluator: multiple tracks
# ---------------------------------------------------------------------------

def test_two_independent_tracks_fire_independently():
    """Each track accumulates independently; both should fire."""
    ev = _evaluator()
    results = []
    # Track 1 enters at t=0, Track 2 enters at t=2.
    for ts in [0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0]:
        dets = [_det(1, ts)]
        if ts >= 2.0:
            dets.append(_det(2, ts))
        results += ev.evaluate(dets, ts, ACTIVE_TIME)
    track_ids = {e.track_id for e in results}
    assert 1 in track_ids
    assert 2 in track_ids


def test_track2_entry_time_is_independent():
    """Track 2's entry_timestamp_s should be when it entered, not track 1's."""
    ev = _evaluator()
    results = []
    for ts in [0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0]:
        dets = [_det(1, ts)]
        if ts >= 2.0:
            dets.append(_det(2, ts))
        results += ev.evaluate(dets, ts, ACTIVE_TIME)
    ev2_events = [e for e in results if e.track_id == 2]
    assert len(ev2_events) == 1
    assert ev2_events[0].entry_timestamp_s == 2.0


# ---------------------------------------------------------------------------
# Evaluator: untracked detections
# ---------------------------------------------------------------------------

def test_untracked_detection_ignored():
    """track_id == -1 must never accumulate time or fire events."""
    ev = _evaluator()
    results = []
    for ts in [0.0, 1.0, 2.0, 3.0, 4.0]:
        results += ev.evaluate([_det(-1, ts)], ts, ACTIVE_TIME)
    assert results == []


# ---------------------------------------------------------------------------
# Evaluator: cooldown
# ---------------------------------------------------------------------------

def test_cooldown_prevents_immediate_refiring():
    """Only one event per entry within the cooldown window."""
    ev = _evaluator(_config(min_duration_s=2.0, cooldown_s=10.0))
    results = []
    for ts in [0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0]:
        results += ev.evaluate([_det(1, ts)], ts, ACTIVE_TIME)
    assert len(results) == 1


def test_second_event_fires_after_cooldown():
    """After cooldown_s has passed, a re-fire is permitted."""
    ev = _evaluator(_config(min_duration_s=2.0, cooldown_s=5.0))
    results = []
    # First event fires at t=2.
    for ts in [0.0, 1.0, 2.0]:
        results += ev.evaluate([_det(1, ts)], ts, ACTIVE_TIME)
    assert len(results) == 1
    # Continue presence through cooldown (5s) + new threshold (2s).
    for ts in [3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0]:
        results += ev.evaluate([_det(1, ts)], ts, ACTIVE_TIME)
    # Second event should have fired after cooldown reset at t=7 + 2s = t=9.
    assert len(results) == 2


# ---------------------------------------------------------------------------
# Evaluator: detection outside zone produces no event
# ---------------------------------------------------------------------------

def test_detection_outside_zone_ignored():
    ev = _evaluator()
    results = []
    for ts in [0.0, 1.0, 2.0, 3.0, 4.0]:
        results += ev.evaluate([_det(1, ts, inside=False)], ts, ACTIVE_TIME)
    assert results == []


# ---------------------------------------------------------------------------
# Evaluator: non-entity label ignored
# ---------------------------------------------------------------------------

def test_wrong_label_ignored():
    ev = _evaluator()
    results = []
    for ts in [0.0, 1.0, 2.0, 3.0, 4.0]:
        det = TrackedDetection(
            label="truck", confidence=0.9,
            box=BoundingBox(40, -50, 60, 99),
            frame_index=0, timestamp_s=ts, track_id=1,
        )
        results += ev.evaluate([det], ts, ACTIVE_TIME)
    assert results == []


# ---------------------------------------------------------------------------
# Evaluator: startup validation (issues 3, 4, 5)
# ---------------------------------------------------------------------------

def test_missing_zone_reference_raises():
    wrong_zone = Zone(
        zone_id="wrong_zone", name="Wrong", purpose="aisle",
        polygon=[(0, 0), (100, 0), (100, 100), (0, 100)],
    )
    profile = LOCATION_PROFILE.model_copy(update={"zones": (wrong_zone,)})
    with pytest.raises(ValueError, match="zone"):
        ProcedureEvaluator(_config(), profile)


def test_missing_schedule_reference_raises():
    wrong_schedule = Schedule(
        schedule_id="wrong_schedule",
        timezone="UTC",
        days=[ScheduleDay(
            weekdays=[0],
            windows=[TimeWindow(start=datetime.time(6, 0), end=datetime.time(22, 0))],
        )],
    )
    profile = LOCATION_PROFILE.model_copy(update={"schedules": (wrong_schedule,)})
    with pytest.raises(ValueError, match="schedule"):
        ProcedureEvaluator(_config(), profile)


def test_invalid_timezone_raises():
    bad_schedule = Schedule(
        schedule_id="forklift_hours",
        timezone="Not/ATimezone",
        days=[ScheduleDay(
            weekdays=[0],
            windows=[TimeWindow(start=datetime.time(6, 0), end=datetime.time(22, 0))],
        )],
    )
    profile = LOCATION_PROFILE.model_copy(update={"schedules": (bad_schedule,)})
    with pytest.raises(ValueError, match="timezone"):
        ProcedureEvaluator(_config(), profile)


def test_unknown_entity_category_raises():
    with pytest.raises(ValueError, match="category"):
        ProcedureEvaluator(
            _config(), LOCATION_PROFILE,
            enabled_labels=["truck", "car"],
        )


@pytest.mark.parametrize("tracking_requirement", ["none", "cross-zone"])
def test_unsupported_tracking_requirement_fails_schema_validation(
    tracking_requirement: str,
):
    with pytest.raises(ValidationError, match="tracking_requirement"):
        EntitySpec(
            entity_id="e1",
            category="person",
            tracking_requirement=tracking_requirement,
        )


@pytest.mark.parametrize("tracking_requirement", ["none", "cross-zone"])
def test_evaluator_defensively_rejects_bypassed_tracking_requirement(
    tracking_requirement: str,
):
    cfg = _config()
    cfg = cfg.model_copy(update={
        "entity": cfg.entity.model_copy(
            update={"tracking_requirement": tracking_requirement}
        )
    })
    with pytest.raises(NotImplementedError, match="within-zone"):
        ProcedureEvaluator(cfg, LOCATION_PROFILE)


def test_valid_entity_category_passes():
    ev = ProcedureEvaluator(
        _config(), LOCATION_PROFILE,
        enabled_labels=["person", "truck"],
    )
    assert ev.active_track_count() == 0


# ---------------------------------------------------------------------------
# Evaluator: reset()
# ---------------------------------------------------------------------------

def test_reset_clears_accumulators():
    ev = _evaluator()
    for ts in [0.0, 1.0, 2.0]:
        ev.evaluate([_det(1, ts)], ts, ACTIVE_TIME)
    assert ev.active_track_count() == 1
    ev.reset()
    assert ev.active_track_count() == 0


def test_evaluator_works_correctly_after_reset():
    """After reset(), the evaluator must behave identically to a fresh instance.

    Regression guard: ensures reset() leaves no ghost state that could cause
    the same track ID to either fire early (inherited entry_timestamp_s) or
    never fire (inherited event_fired=True).
    """
    ev = _evaluator(_config(min_duration_s=3.0))
    # Accumulate track 1 to just below threshold, then reset.
    for ts in [0.0, 1.0, 2.0]:
        ev.evaluate([_det(1, ts)], ts, ACTIVE_TIME)
    ev.reset()
    # Re-use the same track_id=1 after reset (simulates post-reconnect ByteTrack).
    results = []
    for ts in [0.0, 1.0, 2.0, 3.0, 4.0]:
        results += ev.evaluate([_det(1, ts)], ts, ACTIVE_TIME)
    # Must fire exactly once at t=3.0 with fresh entry_timestamp_s=0.0.
    assert len(results) == 1
    assert results[0].entry_timestamp_s == 0.0
    assert results[0].violation_timestamp_s == 3.0


def test_entry_admitted_while_active_can_finish_after_schedule_closes():
    """Schedule gates admission, not completion of an open occurrence."""
    ev = _evaluator(_config(min_duration_s=3.0, gap_tolerance_s=1.0))

    results = []
    results += ev.evaluate([_det(1, 0.0)], 0.0, ACTIVE_TIME)
    results += ev.evaluate([_det(1, 1.0)], 1.0, ACTIVE_TIME)
    results += ev.evaluate([_det(1, 2.0)], 2.0, INACTIVE_TIME)
    results += ev.evaluate([_det(1, 3.0)], 3.0, INACTIVE_TIME)

    assert len(results) == 1
    assert results[0].entry_timestamp_s == 0.0
    assert results[0].violation_timestamp_s == 3.0


def test_schedule_inactive_does_not_admit_a_new_track():
    """An existing track may continue, but a new off-schedule entry may not."""
    ev = _evaluator(_config(min_duration_s=3.0, gap_tolerance_s=1.0))

    results = []
    results += ev.evaluate([_det(1, 0.0)], 0.0, ACTIVE_TIME)
    for ts in [1.0, 2.0, 3.0, 4.0]:
        results += ev.evaluate(
            [_det(1, ts), _det(2, ts)],
            ts,
            INACTIVE_TIME,
        )

    assert [event.track_id for event in results] == [1]
    assert ev.active_track_ids() == {1}


def test_entry_gated_track_bridges_short_detection_gap_after_schedule_closes():
    ev = _evaluator(_config(min_duration_s=3.0, gap_tolerance_s=1.0))

    results = []
    for ts in [0.0, 1.0, 2.0]:
        results += ev.evaluate([_det(1, ts)], ts, ACTIVE_TIME)
    results += ev.evaluate([], 2.5, INACTIVE_TIME)
    results += ev.evaluate([_det(1, 3.0)], 3.0, INACTIVE_TIME)

    assert len(results) == 1
    assert results[0].entry_timestamp_s == 0.0
    assert results[0].violation_timestamp_s == 3.0


def test_entry_gated_track_expires_after_long_gap_while_schedule_inactive():
    ev = _evaluator(_config(min_duration_s=3.0, gap_tolerance_s=1.0))

    ev.evaluate([_det(1, 0.0)], 0.0, ACTIVE_TIME)
    ev.evaluate([_det(1, 1.0)], 1.0, ACTIVE_TIME)
    assert ev.evaluate([], 2.1, INACTIVE_TIME) == []
    assert ev.active_track_count() == 0

    results = []
    for ts in [3.0, 4.0, 5.0, 6.0]:
        results += ev.evaluate([_det(1, ts)], ts, INACTIVE_TIME)
    assert results == []
    assert ev.active_track_count() == 0


def test_schedule_reactivation_does_not_reset_an_open_occurrence():
    ev = _evaluator(_config(min_duration_s=6.0, gap_tolerance_s=1.0))

    results = []
    results += ev.evaluate([_det(1, 0.0)], 0.0, ACTIVE_TIME)
    for ts in [1.0, 2.0, 3.0]:
        results += ev.evaluate([_det(1, ts)], ts, INACTIVE_TIME)
    for ts in [4.0, 5.0, 6.0]:
        results += ev.evaluate([_det(1, ts)], ts, ACTIVE_TIME)

    assert len(results) == 1
    assert results[0].entry_timestamp_s == 0.0
    assert results[0].violation_timestamp_s == 6.0


# ---------------------------------------------------------------------------
# VPD schema: immutable, strict, and finite
# ---------------------------------------------------------------------------

def test_procedure_config_and_nested_models_are_immutable():
    cfg = _config()

    with pytest.raises(ValidationError, match="frozen"):
        cfg.name = "Changed without a version"
    with pytest.raises(ValidationError, match="frozen"):
        cfg.zone_ref.zone_id = "another-zone"
    with pytest.raises(ValidationError, match="frozen"):
        cfg.timing.min_duration_s = 99.0
    with pytest.raises(ValidationError, match="frozen"):
        cfg.violation.rule_text = "Changed without a version"


@pytest.mark.parametrize(
    ("section", "field"),
    [
        (None, "procedure_id"),
        (None, "name"),
        (None, "template_id"),
        ("entity", "entity_id"),
        ("entity", "category"),
        ("zone_ref", "zone_id"),
        ("schedule_ref", "schedule_id"),
        ("violation", "violation_id"),
        ("violation", "rule_text"),
        ("violation", "severity"),
    ],
)
def test_procedure_config_rejects_blank_strings(
    section: str | None,
    field: str,
):
    data = _config().model_dump(mode="python")
    target = data if section is None else data[section]
    target[field] = "   "

    with pytest.raises(ValidationError, match=field):
        ProcedureConfig.model_validate(data)


@pytest.mark.parametrize(
    "field",
    ["min_duration_s", "gap_tolerance_s", "cooldown_s"],
)
@pytest.mark.parametrize("value", [float("inf"), float("-inf"), float("nan")])
def test_timing_rejects_non_finite_values(field: str, value: float):
    values = {
        "min_duration_s": 3.0,
        "gap_tolerance_s": 1.0,
        "cooldown_s": 30.0,
    }
    values[field] = value

    with pytest.raises(ValidationError, match=field):
        TimingSpec(**values)


# ---------------------------------------------------------------------------
# Evaluator: timezone conversion (issue 3)
# ---------------------------------------------------------------------------

def test_naive_utc_datetime_converted_to_local_schedule():
    """Schedule in America/Toronto (UTC-4 in summer).

    A naive datetime of 01:00 UTC = 21:00 Toronto local time.
    A schedule of 06:00-22:00 Toronto time should be ACTIVE at 01:00 UTC.
    """
    toronto_schedule = Schedule(
        schedule_id="forklift_hours",
        timezone="America/Toronto",
        days=[ScheduleDay(
            weekdays=[0, 1, 2, 3, 4],
            windows=[TimeWindow(start=datetime.time(6, 0), end=datetime.time(22, 0))],
        )],
    )
    cfg = ProcedureConfig(
        procedure_id="test-proc",
        version=1,
        name="Test",
        template_id="W-SAF-004",
        mode=ProcedureMode.SHADOW,
        entity=EntitySpec(entity_id="e1", category="person"),
        zone_ref=ZoneRef(zone_id="aisle_1"),
        schedule_ref=ScheduleRef(schedule_id="forklift_hours"),
        timing=TimingSpec(min_duration_s=3.0, gap_tolerance_s=1.0, cooldown_s=30.0),
        violation=ViolationSpec(
            violation_id="v1",
            outcome=EventOutcome.VIOLATED,
            rule_text="test",
        ),
    )
    profile = LOCATION_PROFILE.model_copy(update={"schedules": (toronto_schedule,)})
    ev = ProcedureEvaluator(cfg, profile)
    # Tuesday 2026-08-04 01:00 UTC = Monday 2026-08-03 21:00 Toronto.
    # Monday 21:00 is inside 06:00-22:00 → event should fire.
    # Without timezone conversion, 01:00 UTC is outside the window → no event.
    utc_time = datetime.datetime(2026, 8, 4, 1, 0, 0)  # noqa: DTZ001
    results = []
    for ts in [0.0, 1.0, 2.0, 3.0, 4.0]:
        results += ev.evaluate([_det(1, ts)], ts, utc_time)
    assert len(results) == 1, (
        "Expected event: Tue 01:00 UTC = Mon 21:00 Toronto is inside the schedule"
    )
