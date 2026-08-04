"""Schedule types and the SCHEDULE_ACTIVE operator (VPD spec §8.4).

Schedules are location-specific data — the actual operating hours at a given
facility.  They live in the location profile alongside zones, not in the VPD
template.  The VPD holds only a ScheduleRef (schedule_id); the evaluator
resolves that reference to a Schedule object at startup and calls
is_schedule_active() once per frame.

is_schedule_active() is a pure function: given a Schedule and a datetime, it
returns a bool.  No side effects, no I/O, fully deterministic.  This makes it
trivially unit-testable without video or a running pipeline.
"""
from __future__ import annotations

import datetime

from pydantic import BaseModel, ConfigDict, Field


class TimeWindow(BaseModel):
    """A start/end time pair within a single day (24-hour clock).

    start and end are inclusive-start, exclusive-end: [start, end).
    Overnight windows (start > end) are supported — e.g. 22:00–06:00
    means active from 22:00 through midnight until 06:00 the next morning.
    """
    model_config = ConfigDict(extra="forbid")

    start: datetime.time
    end: datetime.time

    def model_post_init(self, _ctx: object) -> None:
        if self.start == self.end:
            raise ValueError(
                f"TimeWindow start and end are identical ({self.start}) — "
                "this window never matches any time. Check for a typo."
            )

    def contains(self, t: datetime.time) -> bool:
        """True if t falls within [start, end).  Handles overnight windows."""
        if self.start <= self.end:
            return self.start <= t < self.end
        # Overnight window: e.g. start=22:00, end=06:00
        return t >= self.start or t < self.end


class ScheduleDay(BaseModel):
    """One or more TimeWindows active on a declared set of weekdays.

    weekdays uses Python's convention: 0 = Monday … 6 = Sunday.
    Multiple windows on the same day are supported (e.g. two shifts).
    """
    model_config = ConfigDict(extra="forbid")

    weekdays: list[int] = Field(min_length=1)
    windows: list[TimeWindow] = Field(min_length=1)

    def model_post_init(self, _ctx: object) -> None:
        for d in self.weekdays:
            if not (0 <= d <= 6):
                raise ValueError(f"weekday must be 0–6, got {d}")


class Schedule(BaseModel):
    """Named, versioned schedule stored in the location profile.

    The VPD template references this by schedule_id only — no operating hours
    are hardcoded in the template.  A second facility deploying the same
    template supplies its own Schedule with its own hours.

    timezone is an IANA timezone name (e.g. "America/Toronto").  The caller
    is responsible for converting wall_time to local time before passing it
    to is_schedule_active(); this keeps is_schedule_active() a pure function
    with no timezone-library dependency.
    """
    model_config = ConfigDict(extra="forbid")

    schedule_id: str
    version: int = Field(default=1, ge=1)
    timezone: str = "UTC"
    days: list[ScheduleDay] = Field(min_length=1)


def is_schedule_active(schedule: Schedule, at: datetime.datetime) -> bool:
    """Return True if `at` falls within any window declared by the schedule.

    This is the SCHEDULE_ACTIVE(schedule) operator from VPD spec §8.4.

    Args:
        schedule: The resolved Schedule object (loaded from the location profile).
        at:       The datetime to test.  Should already be in the facility's
                  local time — the caller handles timezone conversion.
                  Timezone-aware or naive datetimes are both accepted.

    Returns:
        True if the weekday and time-of-day of `at` match any declared window.
        False otherwise — including weekends not listed in the schedule.
    """
    local_time = at.time()
    weekday = at.weekday()  # 0 = Monday … 6 = Sunday
    for day_rule in schedule.days:
        if weekday in day_rule.weekdays:
            for window in day_rule.windows:
                if window.contains(local_time):
                    return True
    return False
