from pathlib import Path

import pytest
from pydantic import ValidationError

from warehouse_vpc.common.types import BoundingBox
from warehouse_vpc.zones.geometry import contains
from warehouse_vpc.zones.loader import load_location_profile
from warehouse_vpc.zones.model import LocationProfile, OccupancyRule, Zone

SQUARE = [(0, 0), (100, 0), (100, 100), (0, 100)]
ROOT = Path(__file__).resolve().parents[1]


def _zone(rule: OccupancyRule, min_overlap: float = 0.5) -> Zone:
    return Zone(
        zone_id="z", name="z", purpose="other",
        polygon=SQUARE, occupancy_rule=rule, min_overlap=min_overlap,
    )


# ── original four ────────────────────────────────────────────────────────────

def test_center_inside_and_outside():
    z = _zone(OccupancyRule.CENTER)
    assert contains(z, BoundingBox(40, 40, 60, 60))          # center (50,50) in
    assert not contains(z, BoundingBox(200, 200, 260, 260))  # far away


def test_bottom_center_uses_feet():
    z = _zone(OccupancyRule.BOTTOM_CENTER)
    # Box mostly above the zone, but feet (bottom-center = (50,99)) inside.
    assert contains(z, BoundingBox(40, -50, 60, 99))
    # Feet just below the zone edge -> outside.
    assert not contains(z, BoundingBox(40, 100, 60, 140))


def test_any_overlap():
    z = _zone(OccupancyRule.ANY_OVERLAP)
    assert contains(z, BoundingBox(90, 90, 150, 150))        # clips corner
    assert not contains(z, BoundingBox(150, 150, 200, 200))  # no overlap


def test_overlap_fraction_threshold():
    z = _zone(OccupancyRule.OVERLAP_FRACTION, min_overlap=0.5)
    # Half of a 100x100 box overlaps -> fraction 0.5 -> passes.
    assert contains(z, BoundingBox(50, 0, 150, 100))
    # Only a quarter overlaps -> fails.
    assert not contains(z, BoundingBox(75, 0, 175, 100))


# ── issue 16: collinear polygon rejected at construction ─────────────────────

def test_collinear_polygon_raises():
    with pytest.raises(ValueError, match="degenerate"):
        Zone(zone_id="c", name="c", purpose="other",
             polygon=[(0, 0), (50, 0), (100, 0)])  # all on same line


# ── issue 17: point exactly on polygon boundary counts as inside ──────────────

def test_boundary_point_counts_as_inside():
    z = _zone(OccupancyRule.BOTTOM_CENTER)
    # Feet exactly on the bottom edge of SQUARE (y=100) — should be inside.
    assert contains(z, BoundingBox(40, 50, 60, 100))


# ── issue 18: zero-area bounding box in OVERLAP_FRACTION ─────────────────────

def test_overlap_fraction_zero_area_bbox():
    z = _zone(OccupancyRule.OVERLAP_FRACTION, min_overlap=0.5)
    # Degenerate box with no area -> always False regardless of position.
    assert not contains(z, BoundingBox(50, 50, 50, 50))


# ── issue 19: Zone rejects polygons with fewer than 3 points ─────────────────

def test_zone_too_few_points_raises():
    with pytest.raises(ValueError, match="needs >= 3 points"):
        Zone(zone_id="t", name="t", purpose="other",
             polygon=[(0, 0), (100, 0)])


# ── issue 20: min_overlap out-of-range rejected ──────────────────────────────

def test_min_overlap_above_one_raises():
    with pytest.raises(ValidationError):
        Zone(zone_id="t", name="t", purpose="other",
             polygon=SQUARE, occupancy_rule=OccupancyRule.OVERLAP_FRACTION,
             min_overlap=1.5)


def test_min_overlap_below_zero_raises():
    with pytest.raises(ValidationError):
        Zone(zone_id="t", name="t", purpose="other",
             polygon=SQUARE, occupancy_rule=OccupancyRule.OVERLAP_FRACTION,
             min_overlap=-0.1)


# ── issue 21: LocationProfile.zone() lookup and KeyError ─────────────────────

def test_location_profile_zone_lookup():
    profile = LocationProfile(
        camera_id="cam", frame_width=1280, frame_height=720,
        zones=[Zone(zone_id="aisle_1", name="Aisle", purpose="aisle",
                    polygon=SQUARE)],
    )
    z = profile.zone("aisle_1")
    assert z.zone_id == "aisle_1"


def test_location_profile_zone_missing_raises():
    profile = LocationProfile(
        camera_id="cam", frame_width=1280, frame_height=720, zones=[],
    )
    with pytest.raises(KeyError):
        profile.zone("nonexistent")


# ── issue 22: round-trip load of sample_zones.json ───────────────────────────

def test_load_sample_zones_round_trip():
    profile = load_location_profile(ROOT / "config/cameras/sample_zones.json")
    assert profile.camera_id == "sample"
    assert profile.frame_width == 1280
    assert profile.frame_height == 720
    assert len(profile.zones) >= 1
    assert profile.zones[0].zone_id == "aisle_1"

