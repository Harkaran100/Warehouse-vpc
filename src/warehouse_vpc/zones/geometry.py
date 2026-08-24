"""Zone-membership tests using shapely."""
from __future__ import annotations

import functools

from shapely.geometry import Point, Polygon  # type: ignore[import-untyped]
from shapely.geometry import box as shapely_box

from warehouse_vpc.common.types import BoundingBox
from warehouse_vpc.zones.model import OccupancyRule, Zone


@functools.lru_cache(maxsize=256)
def _polygon(zone_id: str, polygon: tuple[tuple[float, float], ...]) -> Polygon:
    """Build and cache a shapely Polygon for a zone. Built once per unique (zone_id, polygon) pair."""
    p = Polygon(polygon)
    if not p.is_valid:
        raise RuntimeError(
            f"Zone {zone_id} has an invalid polygon "
            f"(self-intersecting or otherwise malformed)"
        )
    return p


def contains(zone: Zone, bbox: BoundingBox) -> bool:
    """True if bbox satisfies the zone's occupancy rule."""
    poly = _polygon(zone.zone_id, tuple(map(tuple, zone.polygon)))
    rule = zone.occupancy_rule

    if rule == OccupancyRule.CENTER:
        cx, cy = bbox.center
        return bool(poly.covers(Point(cx, cy)))

    if rule == OccupancyRule.BOTTOM_CENTER:
        cx = (bbox.x1 + bbox.x2) / 2.0
        return bool(poly.covers(Point(cx, bbox.y2)))

    rect = shapely_box(bbox.x1, bbox.y1, bbox.x2, bbox.y2)
    if rule == OccupancyRule.ANY_OVERLAP:
        return bool(poly.intersects(rect))

    if rule == OccupancyRule.OVERLAP_FRACTION:
        if rect.area <= 0:
            return False
        return bool((poly.intersection(rect).area / rect.area) >= zone.min_overlap)

    raise ValueError(f"Unhandled occupancy rule: {rule}")
