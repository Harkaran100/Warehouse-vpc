"""Immutable, versioned location-profile data model."""
from __future__ import annotations

import datetime
import hashlib
import json
import math
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from shapely.geometry import Polygon as _ShapelyPolygon  # type: ignore[import-untyped]


class OccupancyRule(str, Enum):
    CENTER = "CENTER"                    # box center inside polygon
    BOTTOM_CENTER = "BOTTOM_CENTER"      # box bottom-center (feet) inside polygon
    ANY_OVERLAP = "ANY_OVERLAP"          # any box/polygon overlap
    OVERLAP_FRACTION = "OVERLAP_FRACTION"  # overlap area >= min_overlap


class Zone(BaseModel):
    """A named polygon in post-ingestion pixel coordinates."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    zone_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    purpose: Literal["arrival", "dock", "staging", "restricted", "aisle", "exit", "other"]
    polygon: tuple[tuple[float, float], ...]  # pixel points, >= 3
    occupancy_rule: OccupancyRule = OccupancyRule.BOTTOM_CENTER
    min_overlap: float = Field(default=0.5, ge=0.0, le=1.0)  # used only by OVERLAP_FRACTION

    def model_post_init(self, _ctx: object) -> None:
        if len(self.polygon) < 3:
            raise ValueError(f"Zone {self.zone_id} needs >= 3 points")
        for point_index, (x, y) in enumerate(self.polygon):
            if not math.isfinite(x) or not math.isfinite(y):
                raise ValueError(
                    f"Zone {self.zone_id} point {point_index} ({x}, {y}) "
                    "contains a non-finite coordinate"
                )
        p = _ShapelyPolygon(self.polygon)
        if not p.is_valid or p.area == 0:
            raise ValueError(
                f"Zone {self.zone_id} polygon is degenerate "
                f"(collinear or self-intersecting)"
            )


class TimeWindow(BaseModel):
    """One immutable schedule window, inclusive start and exclusive end."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    start: datetime.time
    end: datetime.time

    def model_post_init(self, _ctx: object) -> None:
        if self.start == self.end:
            raise ValueError(
                f"TimeWindow start and end are identical ({self.start}) — "
                "this window never matches any time. Check for a typo."
            )

    def contains(self, value: datetime.time) -> bool:
        if self.start <= self.end:
            return self.start <= value < self.end
        return value >= self.start or value < self.end


class ScheduleDay(BaseModel):
    """Immutable schedule windows for one or more weekdays."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    weekdays: tuple[int, ...] = Field(min_length=1)
    windows: tuple[TimeWindow, ...] = Field(min_length=1)

    def model_post_init(self, _ctx: object) -> None:
        for weekday in self.weekdays:
            if not 0 <= weekday <= 6:
                raise ValueError(f"weekday must be 0–6, got {weekday}")


class Schedule(BaseModel):
    """Named schedule stored inside a location profile."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schedule_id: str = Field(min_length=1)
    version: int = Field(default=1, ge=1)
    timezone: str = Field(default="UTC", min_length=1)
    days: tuple[ScheduleDay, ...] = Field(min_length=1)


class LocationProfile(BaseModel):
    """Exact immutable location configuration used to evaluate a camera.

    ``location_profile_id`` remains stable across revisions. ``version`` must
    increase whenever any profile content changes. ``content_hash`` identifies
    the exact validated content and protects against accidental version reuse.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    location_profile_id: str = Field(min_length=1)
    camera_id: str = Field(min_length=1)
    version: int = Field(default=1, ge=1)
    frame_width: int = Field(..., gt=0)
    frame_height: int = Field(..., gt=0)
    zones: tuple[Zone, ...] = ()
    schedules: tuple[Schedule, ...] = ()

    @field_validator("location_profile_id", "camera_id")
    @classmethod
    def _identifier_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("identifier must not be blank")
        return value

    @model_validator(mode="after")
    def _validate_local_content(self) -> LocationProfile:
        zone_ids = [zone.zone_id for zone in self.zones]
        if len(zone_ids) != len(set(zone_ids)):
            dupes = {item for item in zone_ids if zone_ids.count(item) > 1}
            raise ValueError(
                f"Duplicate zone_id(s) in {self.camera_id}: {dupes}"
            )

        schedule_ids = [schedule.schedule_id for schedule in self.schedules]
        if len(schedule_ids) != len(set(schedule_ids)):
            dupes = {
                item for item in schedule_ids if schedule_ids.count(item) > 1
            }
            raise ValueError(
                f"Duplicate schedule_id(s) in {self.camera_id}: {dupes}"
            )

        for zone in self.zones:
            for point_index, (x, y) in enumerate(zone.polygon):
                if not (0.0 <= x <= self.frame_width) or not (
                    0.0 <= y <= self.frame_height
                ):
                    raise ValueError(
                        f"Zone {zone.zone_id} point {point_index} ({x}, {y}) is "
                        f"outside profile frame {self.frame_width}x{self.frame_height}; "
                        f"expected 0 <= x <= {self.frame_width} and "
                        f"0 <= y <= {self.frame_height}"
                    )
        return self

    @property
    def canonical_json(self) -> str:
        """Canonical JSON used to identify this exact validated profile."""
        return json.dumps(
            self.model_dump(mode="json"),
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        )

    @property
    def content_hash(self) -> str:
        """SHA-256 digest of the canonical validated profile."""
        return hashlib.sha256(self.canonical_json.encode("utf-8")).hexdigest()

    def snapshot_json(self) -> str:
        """Human-readable JSON whose parsed content reproduces content_hash."""
        return json.dumps(
            self.model_dump(mode="json"),
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )

    def zone(self, zone_id: str) -> Zone:
        for z in self.zones:
            if z.zone_id == zone_id:
                return z
        raise KeyError(f"No zone {zone_id} in camera {self.camera_id}")

    def schedule(self, schedule_id: str) -> Schedule:
        for schedule in self.schedules:
            if schedule.schedule_id == schedule_id:
                return schedule
        raise KeyError(
            f"No schedule {schedule_id} in location profile "
            f"{self.location_profile_id} v{self.version}"
        )
