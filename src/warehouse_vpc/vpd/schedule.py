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

from warehouse_vpc.zones.model import Schedule, ScheduleDay, TimeWindow

__all__ = ["Schedule", "ScheduleDay", "TimeWindow", "is_schedule_active"]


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
