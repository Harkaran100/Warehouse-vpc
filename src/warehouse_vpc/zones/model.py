"""Zone and location-profile data model."""
from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field, model_validator
from shapely.geometry import Polygon as _ShapelyPolygon


class OccupancyRule(str, Enum):
    CENTER = "CENTER"                    # box center inside polygon
    BOTTOM_CENTER = "BOTTOM_CENTER"      # box bottom-center (feet) inside polygon
    ANY_OVERLAP = "ANY_OVERLAP"          # any box/polygon overlap
    OVERLAP_FRACTION = "OVERLAP_FRACTION"  # overlap area >= min_overlap


class Zone(BaseModel):
    zone_id: str
    name: str
    purpose: Literal["arrival", "dock", "staging", "restricted", "aisle", "exit", "other"]
    polygon: list[tuple[float, float]]        # pixel points, >= 3
    occupancy_rule: OccupancyRule = OccupancyRule.BOTTOM_CENTER
    min_overlap: float = Field(default=0.5, ge=0.0, le=1.0)  # used only by OVERLAP_FRACTION

    def model_post_init(self, _ctx: object) -> None:
        if len(self.polygon) < 3:
            raise ValueError(f"Zone {self.zone_id} needs >= 3 points")
        p = _ShapelyPolygon(self.polygon)
        if not p.is_valid or p.area == 0:
            raise ValueError(
                f"Zone {self.zone_id} polygon is degenerate "
                f"(collinear or self-intersecting)"
            )


class LocationProfile(BaseModel):
    camera_id: str
    version: int = Field(default=1, ge=1)
    frame_width: int = Field(..., gt=0)
    frame_height: int = Field(..., gt=0)
    zones: list[Zone] = []

    @model_validator(mode="after")
    def _unique_zone_ids(self) -> "LocationProfile":
        ids = [z.zone_id for z in self.zones]
        if len(ids) != len(set(ids)):
            dupes = {i for i in ids if ids.count(i) > 1}
            raise ValueError(
                f"Duplicate zone_id(s) in {self.camera_id}: {dupes}"
            )
        return self

    def zone(self, zone_id: str) -> Zone:
        for z in self.zones:
            if z.zone_id == zone_id:
                return z
        raise KeyError(f"No zone {zone_id} in camera {self.camera_id}")
