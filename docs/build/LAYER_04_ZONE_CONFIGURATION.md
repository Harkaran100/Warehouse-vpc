# Layer 4 — Zone Configuration

**Parent plan:** [`00_V1_BUILD_PLAN.md`](00_V1_BUILD_PLAN.md)
**Version:** 0.2
**Date:** 2026-08-06
**Status:** Implemented; Phase 0 verified
**Spec refs:** FR-005 (named polygonal/rectangular zones on a camera view), FR-008 (keep camera-specific config separate from the reusable template), NFR-020 (output traceable to a location-profile version)

> **Phase 0 documentation note:** Embedded code blocks preserve the original
> construction sequence and may be abridged. The current immutable implementation
> in `src/warehouse_vpc/zones/` and `tests/test_zone_geometry.py` is authoritative.

## 1. Purpose

Turn raw pixel coordinates into named places. Layer 3 tells us "a person is at pixel (640, 470)"; Layer 4 answers "is that inside the forklift aisle?" It defines named polygonal zones on a camera view, stores them as versioned per-camera configuration, and tests whether a detection falls inside a zone. This is the bridge from geometry to meaning that the rule engine (Layer 5) depends on.

## 2. Outcome / artifact

- A `Zone` type: a named polygon with an occupancy rule.
- A `LocationProfile` type: the immutable versioned zones and schedules for one camera.
- A stable `location_profile_id` plus a canonical SHA-256 content hash.
- Zone-membership tests for a `Detection` (center-point and overlap-fraction rules).
- A JSON zone config format under `config/cameras/`, kept separate from any template.
- A CLI script that overlays zones + detections on a real frame and reports which detections fall inside each zone.

**Verified contract (2026-08-06):** profiles, zones, schedules, and nested
collections are immutable and reject unknown fields. Polygon geometry must be
finite, non-degenerate, and contained within the declared post-ingestion frame:
`0 <= x <= frame_width` and `0 <= y <= frame_height`. A violation identifies the
zone, point, and expected dimensions during profile loading, before Layer 9 can
start. Runtime frames must separately match the profile dimensions exactly.

## 3. Prerequisites

- Layer 3 complete (`Detection` objects with `BoundingBox`).
- `shapely` installed (done in Layer 1) for robust polygon geometry.
- The sample clip and detector config in place.

## 4. Design notes (read before building)

- **Why zones are the "location profile," not the template.** The spec draws a hard line (FR-008, NFR-033): the reusable template ("person in a zone during a schedule") contains no coordinates. The actual polygon of *this* aisle on *this* camera is location data. Keeping them separate is what lets one template deploy to a second facility without code changes. Layer 4 owns the location half of that split.
- **Why polygons, not rectangles.** A forklift aisle, a dock apron, or a vehicle lane is rarely a clean rectangle in a camera's perspective view. Polygons (a list of points) express real floor regions accurately. A rectangle is just a 4-point polygon, so we lose nothing.
- **Why an occupancy rule per zone.** "Is the object in the zone?" has more than one correct answer depending on the case. A person is "in" the aisle if their **feet** (bottom-center of the box) are in it. A pallet blocking a lane might count if **any overlap** exists. The spec's `occupancy_rule` (§8.3) names these; we implement the two v1 needs and leave the rest declared.
- **Why bottom-center for people.** A person's bounding box includes their whole body; the box center floats around their chest. Whether someone is standing *in* a floor zone is decided by where they **stand**, so the bottom-center (their feet) is the correct test point. Using box center would trigger a zone from an aisle away.
- **Why versioned profiles.** The spec requires every event to trace to a location-profile version (NFR-020). If someone redraws the aisle, past events must still reference the polygon that was live when they fired. So the profile carries a version, and edits create a new one rather than mutating in place.
- **Why the profile is immutable and hashed.** Frozen strict models and tuple-backed
  nested collections prevent runtime mutation. Canonical JSON hashing detects
  accidental reuse of the same profile ID/version with changed content.
- **Why schedules are inside the profile.** Operating hours are location-specific
  evaluation input. One profile hash therefore identifies all current v1 location semantics.
- **Why shapely.** Point-in-polygon and overlap-area math is subtle (concave shapes, edges, winding). `shapely` is the standard, battle-tested library for it. Hand-rolling this is a classic source of off-by-a-pixel bugs.

## 5. Steps

### L4-01 — Define the Zone and LocationProfile types

**Goal:** Establish the versioned, named-polygon data model that represents one camera's places.

**Actions:**
- Create `src/warehouse_vpc/zones/model.py`:
  ```python
  """Zone and location-profile data model."""
  from __future__ import annotations

  from enum import Enum

  from pydantic import BaseModel, Field


  class OccupancyRule(str, Enum):
      CENTER = "CENTER"              # box center inside polygon
      BOTTOM_CENTER = "BOTTOM_CENTER"  # box bottom-center (feet) inside polygon
      ANY_OVERLAP = "ANY_OVERLAP"   # any box/polygon overlap
      OVERLAP_FRACTION = "OVERLAP_FRACTION"  # overlap area >= min_overlap


  class Zone(BaseModel):
      zone_id: str
      name: str
      purpose: str                    # arrival, dock, staging, restricted, aisle, ...
      polygon: list[tuple[float, float]]  # pixel points, >= 3
      occupancy_rule: OccupancyRule = OccupancyRule.BOTTOM_CENTER
      min_overlap: float = 0.5        # used only by OVERLAP_FRACTION

      def model_post_init(self, _ctx: object) -> None:
          if len(self.polygon) < 3:
              raise ValueError(f"Zone {self.zone_id} needs >= 3 points")


  class LocationProfile(BaseModel):
      location_profile_id: str
      camera_id: str
      version: int = Field(default=1, ge=1)
      frame_width: int
      frame_height: int
      zones: list[Zone] = []
      schedules: list[Schedule] = []

      def zone(self, zone_id: str) -> Zone:
          for z in self.zones:
              if z.zone_id == zone_id:
                  return z
          raise KeyError(f"No zone {zone_id} in camera {self.camera_id}")
  ```

**Acceptance:** `uv run python -c "from warehouse_vpc.zones.model import Zone, LocationProfile, OccupancyRule; print('ok')"` prints `ok`.

> Storing `frame_width/height` on the profile lets later layers validate that a zone was drawn for the same resolution the ingestion layer emits. **Layer 2 caps the long edge of every frame at 1280px before yielding it** — so all zones must be defined in that coordinate space, not native camera resolution. A 4K source (3840×2160) produces 1280×720 frames; a 1080p source (1920×1080) also produces 1280×720 frames; a source already at or below 1280px passes through unchanged. Zone coordinates must always match the actual emitted frame dimensions stored in `frame_width`/`frame_height`.

### L4-02 — Implement zone-membership geometry

**Goal:** Given a `Detection` and a `Zone`, decide containment per the zone's occupancy rule.

**Actions:**
- Create `src/warehouse_vpc/zones/geometry.py`:
  ```python
  """Zone-membership tests using shapely."""
  from __future__ import annotations

  from shapely.geometry import Point, Polygon, box as shapely_box

  from warehouse_vpc.common.types import BoundingBox
  from warehouse_vpc.zones.model import OccupancyRule, Zone


  def _polygon(zone: Zone) -> Polygon:
      return Polygon(zone.polygon)


  def contains(zone: Zone, bbox: BoundingBox) -> bool:
      """True if bbox satisfies the zone's occupancy rule."""
      poly = _polygon(zone)
      rule = zone.occupancy_rule

      if rule == OccupancyRule.CENTER:
          cx, cy = bbox.center
          return poly.contains(Point(cx, cy))

      if rule == OccupancyRule.BOTTOM_CENTER:
          cx = (bbox.x1 + bbox.x2) / 2.0
          return poly.contains(Point(cx, bbox.y2))

      rect = shapely_box(bbox.x1, bbox.y1, bbox.x2, bbox.y2)
      if rule == OccupancyRule.ANY_OVERLAP:
          return poly.intersects(rect)

      if rule == OccupancyRule.OVERLAP_FRACTION:
          if rect.area <= 0:
              return False
          return (poly.intersection(rect).area / rect.area) >= zone.min_overlap

      raise ValueError(f"Unhandled occupancy rule: {rule}")
  ```

**Acceptance:** verified by the unit test in L4-04 and the CLI in L4-05.

> Each rule maps to the smallest correct shapely operation. `BOTTOM_CENTER` builds a point at `(center-x, bottom-y)` — the feet — which is why a person is judged by where they stand.

### L4-03 — Load location profiles from config

**Goal:** Read a camera's zones from JSON so geometry is data, editable without code changes.

**Actions:**
- Create `src/warehouse_vpc/zones/loader.py`:
  ```python
  """Load a LocationProfile from JSON under config/cameras/."""
  from __future__ import annotations

  import json
  from pathlib import Path

  from warehouse_vpc.zones.model import LocationProfile


  def load_location_profile(path: str | Path) -> LocationProfile:
      data = json.loads(Path(path).read_text())
      return LocationProfile(**data)
  ```
- Create an example profile `config/cameras/sample_profile.json` (replace the polygon with real coordinates after L4-05 shows the frame):
  ```json
  {
    "location_profile_id": "sample-camera-profile",
    "camera_id": "sample",
    "version": 1,
    "frame_width": 1280,
    "frame_height": 720,
    "zones": [
      {
        "zone_id": "aisle_1",
        "name": "Forklift travel aisle",
        "purpose": "aisle",
        "occupancy_rule": "BOTTOM_CENTER",
        "polygon": [[400, 467], [867, 467], [867, 700], [400, 700]]
      }
    ]
  }
  ```
- Update `src/warehouse_vpc/zones/__init__.py`:
  ```python
  from warehouse_vpc.zones.geometry import contains
  from warehouse_vpc.zones.loader import load_location_profile
  from warehouse_vpc.zones.model import (
      LocationProfile,
      OccupancyRule,
      Zone,
  )

  __all__ = [
      "Zone",
      "LocationProfile",
      "OccupancyRule",
      "contains",
      "load_location_profile",
  ]
  ```

**Acceptance:** `.venv/bin/python -c "from warehouse_vpc.zones import load_location_profile; print(load_location_profile('config/cameras/sample_profile.json').camera_id)"` prints `sample`.

> The starter polygon is a guess. L4-05 renders the actual frame so you can read off real coordinates for the aisle in your clip and correct the file — config, not code.

### L4-04 — Unit-test the geometry

**Goal:** Prove each occupancy rule behaves correctly with deterministic, synthetic boxes — no video needed.

**Actions:**
- Create `tests/test_zone_geometry.py`:
  ```python
  from warehouse_vpc.common.types import BoundingBox
  from warehouse_vpc.zones.geometry import contains
  from warehouse_vpc.zones.model import OccupancyRule, Zone

  SQUARE = [(0, 0), (100, 0), (100, 100), (0, 100)]


  def _zone(rule: OccupancyRule, min_overlap: float = 0.5) -> Zone:
      return Zone(
          zone_id="z", name="z", purpose="test",
          polygon=SQUARE, occupancy_rule=rule, min_overlap=min_overlap,
      )


  def test_center_inside_and_outside():
      z = _zone(OccupancyRule.CENTER)
      assert contains(z, BoundingBox(40, 40, 60, 60))       # center (50,50) in
      assert not contains(z, BoundingBox(200, 200, 260, 260))  # far away


  def test_bottom_center_uses_feet():
      z = _zone(OccupancyRule.BOTTOM_CENTER)
      # Box mostly above the zone, but feet (bottom-center = (50,99)) inside.
      assert contains(z, BoundingBox(40, -50, 60, 99))
      # Feet just below the zone edge -> outside.
      assert not contains(z, BoundingBox(40, 100, 60, 140))


  def test_any_overlap():
      z = _zone(OccupancyRule.ANY_OVERLAP)
      assert contains(z, BoundingBox(90, 90, 150, 150))     # clips corner
      assert not contains(z, BoundingBox(150, 150, 200, 200))


  def test_overlap_fraction_threshold():
      z = _zone(OccupancyRule.OVERLAP_FRACTION, min_overlap=0.5)
      # Half of a 100x100 box (area 10000) overlaps -> fraction 0.5 -> passes.
      assert contains(z, BoundingBox(50, 0, 150, 100))
      # Only a quarter overlaps -> fails.
      assert not contains(z, BoundingBox(75, 0, 175, 100))
  ```
- Run:
  ```sh
  uv run pytest tests/test_zone_geometry.py -v
  ```

**Acceptance:** All four tests pass.

> These synthetic tests are the reason zone logic can be trusted without eyeballing video: every rule has a known-answer case, so a future refactor that breaks containment fails immediately.

### L4-05 — CLI overlay: zones + detections on a real frame

**Goal:** Render one real frame with zone polygons and detection boxes drawn, and report which detections land in which zone — the visual proof and the tool for reading off real coordinates.

**Actions:**
- Create `scripts/zone_test.py`:
  ```python
  """L4-05: overlay zones + detections on one frame and report membership."""
  import sys

  import cv2

  from warehouse_vpc.common.config import (
      load_detector_config,
      load_ingestion_config,
  )
  from warehouse_vpc.ingestion import FileFrameSource
  from warehouse_vpc.inference import YoloDetector
  from warehouse_vpc.zones import contains, load_location_profile

  CAMERA_CONFIG = "config/cameras/sample.json"
  DETECTOR_CONFIG = "config/detector.json"
  PROFILE_CONFIG = "config/cameras/sample_profile.json"
  OUT = "data/events/zone_overlay.jpg"
  TARGET_FRAME = 40  # sample a frame likely to contain activity


  def main() -> int:
      cam = load_ingestion_config(CAMERA_CONFIG)
      det_cfg = load_detector_config(DETECTOR_CONFIG)
      profile = load_location_profile(PROFILE_CONFIG)

      detector = YoloDetector(
          weights_path=det_cfg.weights_path, device=det_cfg.device,
          confidence_floor=det_cfg.confidence_floor,
          class_filter=det_cfg.class_filter,
      )
      detector.load()

      source = FileFrameSource(cam.location, target_fps=cam.target_fps)
      chosen = None
      dets = []
      with source:
          for frame in source.frames():
              if frame.index == TARGET_FRAME:
                  chosen = frame
                  dets = detector.detect(frame)
                  break
      if chosen is None:
          print("Target frame not reached.")
          return 1

      img = chosen.image.copy()

      # Draw zones.
      for z in profile.zones:
          pts = [(int(x), int(y)) for x, y in z.polygon]
          for i in range(len(pts)):
              cv2.line(img, pts[i], pts[(i + 1) % len(pts)], (0, 165, 255), 3)
          cv2.putText(img, z.name, pts[0], cv2.FONT_HERSHEY_SIMPLEX,
                      1.2, (0, 165, 255), 3)

      # Draw detections; color by whether they fall in any zone.
      membership: dict[str, int] = {z.zone_id: 0 for z in profile.zones}
      for d in dets:
          inside = [z.zone_id for z in profile.zones if contains(z, d.box)]
          color = (0, 0, 255) if inside else (0, 255, 0)
          cv2.rectangle(img, (int(d.box.x1), int(d.box.y1)),
                        (int(d.box.x2), int(d.box.y2)), color, 2)
          for zid in inside:
              membership[zid] += 1

      cv2.imwrite(OUT, img)
      print(f"Frame {TARGET_FRAME}: {len(dets)} detections")
      for zid, n in membership.items():
          print(f"  zone {zid}: {n} detection(s) inside")
      print(f"Overlay written to {OUT}")
      return 0


  if __name__ == "__main__":
      sys.exit(main())
  ```
- Run and open the overlay:
  ```sh
  uv run python scripts/zone_test.py
  open data/events/zone_overlay.jpg
  ```
- Read the real aisle coordinates off the image and correct `config/cameras/sample_profile.json`, then re-run so at least one detection registers inside the zone.

**Acceptance:** An overlay image is written showing zone polygons (orange) and detections (red inside a zone, green outside); the printed membership count for the aisle is non-zero after the polygon is fitted to the clip.

## 6. Verification checklist

- [x] `Zone`, `LocationProfile`, `OccupancyRule` import.
- [x] A zone with < 3 points is rejected at load.
- [x] `contains` passes all four geometry unit tests.
- [x] A location profile loads from JSON.
- [x] Snapshot JSON round-trips to the same SHA-256 content hash.
- [x] Profile, zones, schedules, and nested collections cannot be mutated.
- [x] The overlay script writes an image with zones and detections drawn.
- [x] After fitting the polygon to the clip, at least one detection reports inside the aisle.
- [x] People are judged by feet (`BOTTOM_CENTER`), confirmed visually on the overlay.
- [x] Non-finite, negative, or over-frame polygon coordinates fail profile validation descriptively.
- [x] Points exactly on the declared frame boundary remain valid.

## 7. Definition of done

Layer 4 is done when the verification checklist passes: zones load from per-camera config, the geometry unit tests are green, and the overlay visually confirms that detections are correctly classified as inside or outside a named zone using the right occupancy rule. The rule engine (Layer 5) can now ask "is a person in the aisle?" instead of dealing in pixels.

## 8. Handoff to Layer 5

Layer 5 will consume the detection-in-zone signal over time and maintain procedure state — implementing `PRESENT(person, aisle_zone)` and `SCHEDULE_ACTIVE(schedule)`, applying a minimum duration, and producing a shadow candidate event for W-SAF-004. Layer 4 answers "in the zone right now?"; Layer 5 adds "for long enough, during the active schedule?"
