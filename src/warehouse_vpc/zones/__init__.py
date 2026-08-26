from warehouse_vpc.zones.model import (
    LocationProfile,
    OccupancyRule,
    Schedule,
    ScheduleDay,
    TimeWindow,
    Zone,
)

__all__ = [
    "LocationProfile",
    "OccupancyRule",
    "Schedule",
    "ScheduleDay",
    "TimeWindow",
    "Zone",
    "contains",
    "load_location_profile",
]


def __getattr__(name: str) -> object:
    """Load edge-only geometry helpers only when a caller requests them."""

    if name == "contains":
        from warehouse_vpc.zones.geometry import contains

        return contains
    if name == "load_location_profile":
        from warehouse_vpc.zones.loader import load_location_profile

        return load_location_profile
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
