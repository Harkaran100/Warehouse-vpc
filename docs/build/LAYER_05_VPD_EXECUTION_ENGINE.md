# Layer 5 — VPD Execution Engine

**Parent plan:** [`00_V1_BUILD_PLAN.md`](00_V1_BUILD_PLAN.md)
**Version:** 0.2
**Date:** 2026-08-06
**Status:** Implemented; Phase 0 verified
**Spec refs:** FR-040 (evaluate supported entities, zones, states, durations), FR-041 (maintain state across time), FR-042 (current state, last confirmed transition, pending transition, timeout), FR-043 (represent uncertainty), FR-044 (COMPLETED / VIOLATED / UNCERTAIN / NOT_OBSERVABLE / CANCELLED_BY_EXCEPTION outcomes), FR-045 (preserve timestamps for each transition), FR-046 (apply schedule before producing an actionable event), FR-047 (no uncoded cause), FR-048–FR-049 (shadow mode — candidate events only, no alerts), NFR-020 (traceable to procedure version and location-profile version), NFR-032 (same canonical format for presets and custom), NFR-033 (no template-specific code fork), NFR-036 (no hidden primitives)

> **Phase 0 documentation note:** Embedded code blocks preserve the original
> construction sequence and may be abridged. The current implementation in
> `src/warehouse_vpc/vpd/`, `src/warehouse_vpc/inference/yolo_tracker.py`, and
> the tests/scripts is authoritative.

## 1. Purpose

Take the per-frame detection stream from Layer 3 and zone membership results from Layer 4 and evaluate them against a declared rule **across time**, producing shadow-mode candidate events when a violation condition is satisfied. Layer 4 answers "is a person in the aisle right now?"; Layer 5 adds "has that been continuously true for long enough, during the active schedule, with a persistent tracked individual — and if so, what event does that produce?"

This is the business logic core of the entire system. It implements the Visual Procedure Definition (VPD) execution semantics defined in spec §8 — the stateful, deterministic engine that turns raw detections into structured, evidence-backed candidate events. Every layer above (evidence capture, review, reporting) consumes what this layer produces.

For v1, the engine implements the two operators required by W-SAF-004:
- `PRESENT(person, forklift_aisle_zone)` — is a tracked person inside the configured zone right now?
- `SCHEDULE_ACTIVE(forklift_hours)` — is the current time inside a declared operating window?

The schedule must be active when a track is admitted. Once admitted, continuous
presence remains observable across schedule close and may satisfy the configured
minimum duration afterward.

**Verified contract (2026-08-06):** the schedule is entry-gated. A qualifying
track may start only while its actual local calendar day/time is scheduled; an
already-open occurrence remains observable after schedule close and may finish
its threshold. No new off-schedule track is admitted. Existing tracks continue
to receive detections and use the configured gap tolerance, so schedule closure
does not masquerade as tracking loss. VPD models are immutable, reject blank
identity/explanation fields and non-finite timing, and v1 accepts only
`within-zone` tracking. Procedure categories are checked against the labels the
configured tracker can actually emit after class filtering.

**Procedure identity amendment (2026-08-07):** every validated
`ProcedureConfig` now has canonical JSON, a SHA-256 content hash, and a
human-readable immutable snapshot. `CandidateEvent` carries the hash actually
executed so downstream recovery cannot associate old evidence with a newly
edited procedure that reused the same ID/version. Re-registering changed
content under an existing procedure ID/version is an integrity error; the
version must be incremented.

## 2. What is a VPD?

A **Visual Procedure Definition** is the system's canonical, versioned, compiled representation of a monitoring rule. It is the contract between the procedure configuration layer (where a customer selects a template or describes a custom rule) and the execution engine (this layer). Everything the engine needs to evaluate a rule is expressed in the VPD — no template-specific code, no hardcoded thresholds.

A full VPD (spec §8.3) has 20+ sections covering identity, source request, entities, zones, schedule, trigger, states, steps, timing, exceptions, completion conditions, violations, evidence policy, actions, reporting fields, confidence policy, and lifecycle. For v1 we implement the **executable subset** — the sections the runtime engine actually reads frame-by-frame:

| Section | v1 scope |
|---|---|
| `identity` | procedure ID, version, name, template ID, mode (SHADOW) |
| `entities` | entity category to watch (e.g. `person`), tracking requirement |
| `zones` | zone ID reference in the location profile |
| `schedule` | named schedule reference from the location profile |
| `timing` | minimum continuous duration before a violation fires |
| `violations` | outcome label, severity, rule text attached to the candidate event |

The customer-facing workflow that compiles a template selection or natural-language request *into* a VPD (spec §6.2–6.3, §8.10) is a later milestone. For v1, the W-SAF-004 VPD is provided directly as a config file. The engine reads config; it does not know it is running W-SAF-004 specifically.

## 3. Outcome / artifact

- A `ProcedureConfig` type: the v1 executable VPD schema (entities, zone ref, schedule ref, timing, violation spec, mode).
- A `Schedule` type and a pure `is_schedule_active()` function implementing `SCHEDULE_ACTIVE`.
- A loader that reads a VPD config file and validates it with Pydantic.
- A hardcoded W-SAF-004 VPD config file at `config/templates/w_saf_004.json`.
- A `TrackedDetection` type extending `Detection` with a YOLO-assigned persistent track ID.
- A `YoloTracker` replacing `YoloDetector` for this and all subsequent layers — same `Detector` interface, `.track()` instead of `.predict()`, emitting `TrackedDetection` objects.
- A `CandidateEvent` type carrying procedure and location-profile ID/version/hash,
  outcome, track ID, zone ID, timestamps, triggering rule text, and mode.
- A `ProcedureEvaluator`: the stateful engine that receives one frame's tracked detections + zone memberships + current time, maintains per-track accumulators, and emits `CandidateEvent` objects when the violation condition is satisfied.
- Unit tests for the evaluator using synthetic detection sequences — no video required.
- A CLI script (`scripts/vpd_test.py`) running the full pipeline: ingestion → tracking → zone membership → evaluator → printed candidate events.

## 4. Prerequisites

- Layer 3 complete (`Detection`, `BoundingBox`, `Detector` interface, `YoloDetector`).
- Layer 4 complete (`Zone`, `LocationProfile`, `contains()`, `load_location_profile()`).
- `config/cameras/sample_profile.json` fitted to the clip with a valid aisle polygon and schedule.
- `ultralytics` installed (done in Layer 1) — `.track()` is built-in, no extra dependencies.

## 5. Design notes (read before building)

### Why tracking is required here, not optional

`YoloDetector.detect()` uses YOLO's `.predict()` — it returns bounding boxes per frame with no identity across frames. Without tracking, the evaluator has two bad choices:

1. **Zone-level timer:** accumulate time as long as *any* person is in the zone. One false-positive detection resets the timer. A single missed frame (motion blur, occlusion, momentary model uncertainty) also resets it. This produces both spurious events and missed events.
2. **Per-detection timer:** treat each frame's box as independent. No continuity. The concept of "person present for 3 continuous seconds" is inexpressible.

With YOLO's ByteTrack (`.track()`), each person is assigned a persistent integer `track_id` that persists across frames as long as the tracker can link detections. The evaluator maintains a `dict[int, TrackState]` — one accumulator per live track. Track 42 entering the zone starts its own timer; if the model misses one frame, we apply a configurable `gap_tolerance_s` to bridge the gap rather than resetting. Track 42 exiting cleanly resets only its own accumulator, not others. This gives correct semantics, robustness to detection gaps, and independent handling of multiple simultaneous people in the zone.

`YoloTracker` replaces `YoloDetector` from this layer onward. It implements the same `Detector` interface — the swap is transparent to all callers above this layer.

### Why the VPD schema is the engine's only configuration

The evaluator has no `if template_id == "W-SAF-004"` branches. It reads `ProcedureConfig` and executes whatever it finds there: watch for entity category E, test zone Z, check schedule S, accumulate for T seconds. This is what NFR-033 ("no template-specific code fork") and NFR-036 ("no hidden primitives") require. A future template that uses `PRESENT(person, restricted_zone)` with a different zone and schedule gets the same engine with a different config file.

### Why the evaluator is pure and deterministic

The evaluator holds state between calls (per-track accumulators) but produces **no side effects** — it returns `CandidateEvent` objects and nothing else. No file I/O, no logging, no randomness. Given the same detection sequence and config, it produces the same events every run. This is what makes unit testing possible without video, and what the spec (§4 principle 5) requires for the "deterministic core."

### Why shadow mode is enforced in the evaluator, not as a flag above it

`ProcedureConfig.mode` is part of the VPD. The evaluator reads it and sets `CandidateEvent.mode` accordingly. It never sends an alert in any mode — that is Layer 6+'s job. But by carrying mode through the event, every downstream layer knows whether it is processing a shadow candidate or an active event, and that information is traceable (FR-034, NFR-020). Shadow-mode suppression of operational actions is enforced at the action layer (Layer 6+), not here.

### Why schedules live in the location profile, not the VPD template

The schedule `forklift_hours` is a location-specific fact — the hours forklifts actually operate at *this* facility. A second facility using the same W-SAF-004 template might have different operating hours. The VPD template holds only a *reference* to the schedule name; the actual `TimeWindow` definitions live in the location profile alongside zones. The evaluator resolves the reference at runtime.

### Why gap tolerance matters

YOLO is a probabilistic model. On a 5 fps stream, a single missed detection means a 200ms gap. Without gap tolerance, a person continuously present in the zone but momentarily undetected (turned sideways, partially occluded) would restart the accumulator. With `gap_tolerance_s` (default: 1.0s), the evaluator bridges gaps shorter than this threshold — the timer continues running. Gaps exceeding this threshold trigger a genuine accumulator reset (person considered to have exited). This is configurable per procedure.

## 6. Steps

### L5-01 — Define the VPD data model (executable subset)

**Goal:** Establish the Pydantic types that represent the v1 executable VPD — the schema the engine reads. No engine logic here; only data structures.

**Actions:**
- Create `src/warehouse_vpc/vpd/model.py`:
  ```python
  """VPD data model — v1 executable subset.

  A Visual Procedure Definition is the canonical, versioned representation
  of a monitoring rule.  This module defines only the sections the execution
  engine reads at runtime; the full VPD structure (source_request,
  confirmation lifecycle, evidence policy, etc.) is a later milestone.
  """
  from __future__ import annotations

  from enum import Enum
  from typing import Literal

  from pydantic import BaseModel, ConfigDict, Field


  class ProcedureMode(str, Enum):
      SHADOW = "SHADOW"          # candidate events only; no operational actions
      REPORTING_ONLY = "REPORTING_ONLY"
      ACTIVE = "ACTIVE"


  class EventOutcome(str, Enum):
      VIOLATED = "VIOLATED"
      COMPLETED = "COMPLETED"
      UNCERTAIN = "UNCERTAIN"
      NOT_OBSERVABLE = "NOT_OBSERVABLE"
      CANCELLED_BY_EXCEPTION = "CANCELLED_BY_EXCEPTION"


  class EntitySpec(BaseModel):
      """Declares what category of object the rule watches."""
      model_config = ConfigDict(extra="forbid", frozen=True)
      entity_id: str
      category: str            # e.g. "person" — must match Detection.label
      tracking_requirement: Literal["within-zone"] = "within-zone"


  class ZoneRef(BaseModel):
      """Reference to a named zone in the location profile."""
      model_config = ConfigDict(extra="forbid", frozen=True)
      zone_id: str             # must match a Zone.zone_id in LocationProfile


  class ScheduleRef(BaseModel):
      """Reference to a named schedule in the location profile."""
      model_config = ConfigDict(extra="forbid", frozen=True)
      schedule_id: str         # must match a Schedule.schedule_id


  class TimingSpec(BaseModel):
      """Duration thresholds for the violation condition."""
      model_config = ConfigDict(extra="forbid", frozen=True)
      min_duration_s: float = Field(gt=0.0, allow_inf_nan=False)
      gap_tolerance_s: float = Field(default=1.0, ge=0.0, allow_inf_nan=False)
      cooldown_s: float = Field(default=30.0, gt=0.0, allow_inf_nan=False)


  class ViolationSpec(BaseModel):
      """What the engine produces when the violation condition is satisfied."""
      model_config = ConfigDict(extra="forbid", frozen=True)
      violation_id: str
      outcome: EventOutcome = EventOutcome.VIOLATED
      rule_text: str           # human-readable rule attached to the candidate event
      severity: str = "safety"  # customer reporting category


  class ProcedureConfig(BaseModel):
      """v1 executable VPD — top-level container.

      This is the config the engine reads.  It carries no camera coordinates,
      no customer identifiers, and no model specifics — those live in the
      LocationProfile (Layer 4).  One config file deploys to any facility
      running W-SAF-004 by pointing at that facility's LocationProfile.
      """
      model_config = ConfigDict(extra="forbid", frozen=True)
      procedure_id: str
      version: int = Field(default=1, ge=1)
      name: str
      template_id: str                     # e.g. "W-SAF-004" or "CUSTOM"
      mode: ProcedureMode = ProcedureMode.SHADOW
      entity: EntitySpec
      zone_ref: ZoneRef
      schedule_ref: ScheduleRef
      timing: TimingSpec
      violation: ViolationSpec
  ```

**Acceptance:** `uv run python -c "from warehouse_vpc.vpd.model import ProcedureConfig, ProcedureMode, EventOutcome; print('ok')"` prints `ok`.

> The types are deliberately narrow — only the fields the evaluator actually reads. Everything in the full VPD spec (§8.3) that is not consumed by the runtime engine (source_request, clarification answers, evidence policy, reporting fields, action config) is deferred to later milestones. Adding a field later is a config and model change, not an engine change.
>
> The implemented models are frozen and use stripped non-blank strings for
> identifiers and reviewer-facing text. `none` and `cross-zone` remain canonical
> future tracking concepts, but the v1 executable schema rejects them until
> their distinct state machines exist.

---

### L5-02 — Define the Schedule types and SCHEDULE_ACTIVE evaluator

**Goal:** Implement the `SCHEDULE_ACTIVE(schedule)` operator from spec §8.4. Given a named schedule and a point in time, answer: is the schedule currently active?

**Actions:**
- Create `src/warehouse_vpc/vpd/schedule.py`:
  ```python
  """Schedule types and the SCHEDULE_ACTIVE operator.

  Schedules are location-specific data — the actual operating hours at a
  given facility.  They live in the location profile alongside zones, not
  in the VPD template.  The VPD holds only a reference (schedule_id);
  the evaluator resolves it at runtime from the profile.
  """
  from __future__ import annotations

  import datetime

  from pydantic import BaseModel, Field


  class TimeWindow(BaseModel):
      """A start/end time pair within a single day (24-hour clock)."""
      start: datetime.time   # e.g. 06:00
      end: datetime.time     # e.g. 14:00

      def contains(self, t: datetime.time) -> bool:
          """True if t falls within [start, end).  Handles overnight windows."""
          if self.start <= self.end:
              return self.start <= t < self.end
          # Overnight: e.g. 22:00 – 06:00
          return t >= self.start or t < self.end


  class ScheduleDay(BaseModel):
      """A set of windows active on one or more weekdays (0=Mon … 6=Sun)."""
      weekdays: list[int] = Field(min_length=1)  # 0–6
      windows: list[TimeWindow] = Field(min_length=1)

      def model_post_init(self, _ctx: object) -> None:
          for d in self.weekdays:
              if not (0 <= d <= 6):
                  raise ValueError(f"weekday must be 0–6, got {d}")


  class Schedule(BaseModel):
      """Named, versioned schedule: one or more (day, window) rules.

      Stored in the location profile.  The VPD template references it by
      schedule_id only — no operating hours are hardcoded in the template.
      """
      schedule_id: str
      version: int = Field(default=1, ge=1)
      timezone: str = "UTC"    # IANA timezone name; used by caller to localise
      days: list[ScheduleDay] = Field(min_length=1)


  def is_schedule_active(schedule: Schedule, at: datetime.datetime) -> bool:
      """Return True if `at` (timezone-aware or naive UTC) falls in the schedule.

      This is the SCHEDULE_ACTIVE(schedule) operator from VPD spec §8.4.
      It is a pure function — no side effects, deterministic, trivially testable.
      """
      local_time = at.time()
      weekday = at.weekday()   # 0 = Monday … 6 = Sunday
      for day_rule in schedule.days:
          if weekday in day_rule.weekdays:
              for window in day_rule.windows:
                  if window.contains(local_time):
                      return True
      return False
  ```

**Acceptance:** `uv run python -c "from warehouse_vpc.vpd.schedule import Schedule, is_schedule_active; print('ok')"` prints `ok`. Verified further by unit tests in L5-05.

> The `timezone` field is stored with the schedule but time localisation is the caller's responsibility — the caller passes a `datetime` already adjusted to the correct local time. This keeps `is_schedule_active` a pure function with no dependency on a timezone library, which simplifies testing. A v1 caller running a recorded clip just converts the frame's `timestamp_s` to a `datetime` assuming the configured timezone.
>
> Weekdays use the timestamp's actual local calendar day. After-midnight
> coverage must be configured for that day; it is not inherited from the prior
> day's rule. A wraparound `TimeWindow` can cover the early and late portions of
> the weekdays explicitly attached to it.

---

### L5-03 — VPD loader and W-SAF-004 config file

**Goal:** Create the W-SAF-004 procedure config file and the loader that reads it. This is the only place W-SAF-004 is named; the engine that consumes the config has no knowledge of which template it is running.

**Actions:**
- Create `src/warehouse_vpc/vpd/loader.py`:
  ```python
  """Load VPD config and schedules from JSON under config/."""
  from __future__ import annotations

  import json
  from pathlib import Path

  from pydantic import ValidationError

  from warehouse_vpc.vpd.model import ProcedureConfig
  from warehouse_vpc.vpd.schedule import Schedule


  def load_procedure_config(path: str | Path) -> ProcedureConfig:
      """Load and validate a ProcedureConfig from a JSON file."""
      try:
          data = json.loads(Path(path).read_text())
      except FileNotFoundError:
          raise FileNotFoundError(f"Procedure config not found: {path}")
      except json.JSONDecodeError as e:
          raise ValueError(f"Invalid JSON in procedure config {path}: {e}") from e
      try:
          return ProcedureConfig(**data)
      except (ValidationError, ValueError) as e:
          raise ValueError(f"Procedure config validation failed ({path}): {e}") from e


  def load_schedule(path: str | Path) -> Schedule:
      """Load and validate a Schedule from a JSON file."""
      try:
          data = json.loads(Path(path).read_text())
      except FileNotFoundError:
          raise FileNotFoundError(f"Schedule config not found: {path}")
      except json.JSONDecodeError as e:
          raise ValueError(f"Invalid JSON in schedule {path}: {e}") from e
      try:
          return Schedule(**data)
      except (ValidationError, ValueError) as e:
          raise ValueError(f"Schedule validation failed ({path}): {e}") from e
  ```
- Create `config/templates/w_saf_004.json`:
  ```json
  {
    "procedure_id": "proc-w-saf-004-sample",
    "version": 2,
    "name": "Person in forklift travel aisle",
    "template_id": "W-SAF-004",
    "mode": "SHADOW",
    "entity": {
      "entity_id": "person_entity",
      "category": "person",
      "tracking_requirement": "within-zone"
    },
    "zone_ref": {
      "zone_id": "aisle_1"
    },
    "schedule_ref": {
      "schedule_id": "forklift_hours"
    },
    "timing": {
      "min_duration_s": 3.0,
      "gap_tolerance_s": 1.0,
      "cooldown_s": 30.0
    },
    "violation": {
      "violation_id": "person-in-aisle",
      "outcome": "VIOLATED",
      "rule_text": "Person enters aisle_1 while forklift_hours is active and remains present for >= 3s",
      "severity": "safety"
    }
  }
  ```
- Store this schedule inside `config/cameras/sample_profile.json` under `schedules`:
  ```json
  {
    "schedule_id": "forklift_hours",
    "version": 1,
    "timezone": "America/Toronto",
    "days": [
      {
        "weekdays": [0, 1, 2, 3, 4],
        "windows": [
          {"start": "06:00:00", "end": "14:00:00"},
          {"start": "14:00:00", "end": "22:00:00"}
        ]
      }
    ]
  }
  ```
- Update `src/warehouse_vpc/vpd/__init__.py`:
  ```python
  from warehouse_vpc.vpd.loader import load_procedure_config, load_schedule
  from warehouse_vpc.vpd.model import (
      CandidateEvent,
      EntitySpec,
      EventOutcome,
      ProcedureConfig,
      ProcedureMode,
      ScheduleRef,
      TimingSpec,
      ViolationSpec,
      ZoneRef,
  )
  from warehouse_vpc.vpd.schedule import Schedule, TimeWindow, is_schedule_active

  __all__ = [
      "ProcedureConfig",
      "ProcedureMode",
      "EventOutcome",
      "EntitySpec",
      "ZoneRef",
      "ScheduleRef",
      "TimingSpec",
      "ViolationSpec",
      "CandidateEvent",
      "Schedule",
      "TimeWindow",
      "is_schedule_active",
      "load_procedure_config",
      "load_schedule",
  ]
  ```

**Acceptance:**
```sh
uv run python -c "
from warehouse_vpc.vpd import load_procedure_config, load_schedule
p = load_procedure_config('config/templates/w_saf_004.json')
profile = load_location_profile('config/cameras/sample_profile.json')
s = profile.schedule('forklift_hours')
print(p.procedure_id, p.template_id, s.schedule_id)
"
```
prints `proc-w-saf-004-sample W-SAF-004 forklift_hours`.

> The schedule covers all weekday shifts (06:00–22:00). For testing with a recorded clip, this schedule will be active during most reasonable wall-clock test runs. If the test machine's clock is outside those hours, the evaluator will correctly produce no events — verifiable by checking `is_schedule_active` in the test suite (L5-05) with synthetic times, not wall-clock time.

---

### L5-04 — Introduce tracking: TrackedDetection and YoloTracker

**Goal:** Replace per-frame anonymous boxes with per-frame tracked boxes carrying a persistent `track_id`. The `YoloTracker` implements the same `Detector` interface as `YoloDetector` — all callers above are unchanged. Every subsequent layer uses `YoloTracker`.

**Actions:**
- Add `TrackedDetection` to `src/warehouse_vpc/common/types.py`:
  ```python
  @dataclass(frozen=True)
  class TrackedDetection:
      """A Detection with a persistent track_id assigned by the tracker.

      track_id is stable across frames for the lifetime of a track.  It is
      NOT globally unique across runs — it resets when tracking is restarted.
      Callers must not persist track_ids across separate pipeline runs.
      """
      label: str
      confidence: float
      box: BoundingBox
      frame_index: int
      timestamp_s: float
      track_id: int            # ByteTrack persistent ID; -1 if tracking lost
  ```
- Create `src/warehouse_vpc/inference/yolo_tracker.py`:
  ```python
  """YOLO11s tracker implementation using ByteTrack (Ultralytics built-in)."""
  from __future__ import annotations

  from ultralytics import YOLO

  from warehouse_vpc.common.types import BoundingBox, Frame, TrackedDetection
  from warehouse_vpc.inference.detector import Detector


  class YoloTracker(Detector):
      """Wraps YOLO .track() to produce TrackedDetection objects with stable IDs.

      Implements the same Detector interface as YoloDetector.
      Replaces YoloDetector from Layer 5 onward.
      """

      def __init__(
          self,
          weights_path: str,
          device: str = "mps",
          confidence_floor: float = 0.35,
          class_filter: list[str] | None = None,
      ) -> None:
          self._weights_path = weights_path
          self._device = device
          self._confidence_floor = confidence_floor
          self._class_filter = set(class_filter) if class_filter is not None else None
          self._model: YOLO | None = None

      def load(self) -> None:
          model = YOLO(self._weights_path)
          # Reject configured labels the loaded model cannot produce.
          ...
          self._model = model

      @property
      def class_names(self) -> list[str]:
          """Labels this configured tracker can emit after filtering."""
          if self._model is None:
              raise RuntimeError("load() must be called first")
          labels = list(self._model.names.values())
          if self._class_filter is None:
              return labels
          return [label for label in labels if label in self._class_filter]

      def detect(self, frame: Frame) -> list[TrackedDetection]:
          """Run tracking on one frame; returns TrackedDetection objects."""
          if self._model is None:
              raise RuntimeError("load() must be called first")
          results = self._model.track(
              source=frame.image,
              device=self._device,
              conf=self._confidence_floor,
              persist=True,       # maintains tracker state across calls
              verbose=False,
          )
          detections: list[TrackedDetection] = []
          for r in results:
              names = r.names
              if r.boxes.id is None:
                  # Tracker returned boxes without IDs (first frame or tracker reset)
                  track_ids = [-1] * len(r.boxes)
              else:
                  track_ids = [int(tid) for tid in r.boxes.id]
              for box, tid in zip(r.boxes, track_ids):
                  label = names[int(box.cls)]
                  if self._class_filter is not None and label not in self._class_filter:
                      continue
                  x1, y1, x2, y2 = (float(v) for v in box.xyxy[0])
                  detections.append(
                      TrackedDetection(
                          label=label,
                          confidence=float(box.conf),
                          box=BoundingBox(x1, y1, x2, y2),
                          frame_index=frame.index,
                          timestamp_s=frame.timestamp_s,
                          track_id=tid,
                      )
                  )
          return detections
  ```
- Update `src/warehouse_vpc/inference/__init__.py`:
  ```python
  from warehouse_vpc.inference.detector import Detector
  from warehouse_vpc.inference.yolo_detector import YoloDetector
  from warehouse_vpc.inference.yolo_tracker import YoloTracker

  __all__ = ["Detector", "YoloDetector", "YoloTracker"]
  ```

**Acceptance:** `uv run python -c "from warehouse_vpc.inference import YoloTracker; print('ok')"` prints `ok`.

> `persist=True` is the key flag — it tells the Ultralytics tracker to maintain ByteTrack state between `.track()` calls on the same `YoloTracker` instance. Without it, every call starts a fresh tracker and IDs reset each frame, which is equivalent to no tracking. The tracker state is held inside the YOLO model object, so the `YoloTracker` instance must not be recreated mid-stream.

> Track IDs of `-1` indicate the tracker could not assign a persistent ID (typically the very first frame or after a hard tracking loss). The evaluator in L5-05 treats `-1` tracks as anonymous and does not accumulate time for them — this is the correct conservative behaviour.

---

### L5-05 — Define CandidateEvent and implement the ProcedureEvaluator

**Goal:** Build the stateful engine from tracked detections, current time,
`ProcedureConfig`, and one complete immutable `LocationProfile`. The evaluator
resolves its zone and schedule internally and emits events carrying that profile trace.

**Actions:**
- Add `CandidateEvent` to `src/warehouse_vpc/vpd/model.py` (append below `ProcedureConfig`):
  ```python
  from dataclasses import dataclass as _dataclass


  @_dataclass(frozen=True)
  class CandidateEvent:
      """Output of the ProcedureEvaluator when a violation condition is met.

      Carries everything needed to identify, trace, and review the event.
      mode=SHADOW means no operational action is permitted (FR-048, FR-049).
      """
      procedure_id: str
      procedure_version: int
      location_profile_id: str
      location_profile_version: int
      location_profile_hash: str
      template_id: str
      mode: ProcedureMode
      outcome: EventOutcome
      track_id: int
      zone_id: str
      entity_category: str
      entry_timestamp_s: float      # when the track first entered the zone
      violation_timestamp_s: float  # when the min_duration threshold was crossed
      rule_text: str
      severity: str
  ```
- Create `src/warehouse_vpc/vpd/evaluator.py`:
  ```python
  """ProcedureEvaluator — stateful VPD execution engine (v1).

  Implements the PRESENT + SCHEDULE_ACTIVE + FOR >= min_duration pattern
  required by W-SAF-004.  The engine is parameterised entirely by
  ProcedureConfig + Schedule — no template-specific branches.
  """
  from __future__ import annotations

  import datetime
  from dataclasses import dataclass, field

  from warehouse_vpc.common.types import TrackedDetection
  from warehouse_vpc.vpd.model import CandidateEvent, ProcedureConfig
  from warehouse_vpc.vpd.schedule import Schedule, is_schedule_active
  from warehouse_vpc.zones.geometry import contains
  from warehouse_vpc.zones.model import Zone


  @dataclass
  class _TrackState:
      """Accumulator for one active track inside the zone."""
      entry_timestamp_s: float          # when the track first entered the zone
      last_seen_s: float                # timestamp of the most recent detection
      event_fired: bool = False         # True after the first event fires
      last_event_s: float = -1.0        # timestamp of last fired event (for cooldown)


  class ProcedureEvaluator:
      """Stateful evaluator for a single ProcedureConfig.

      Call .evaluate() once per frame in order.  Collect returned
      CandidateEvent objects for downstream processing.

      The evaluator is NOT thread-safe.  Use one instance per camera stream.
      """

      def __init__(
          self,
          config: ProcedureConfig,
          zone: Zone,
          schedule: Schedule,
      ) -> None:
          self._cfg = config
          self._zone = zone
          self._schedule = schedule
          self._tracks: dict[int, _TrackState] = {}

      def evaluate(
          self,
          detections: list[TrackedDetection],
          frame_timestamp_s: float,
          wall_time: datetime.datetime,
      ) -> list[CandidateEvent]:
          """Evaluate one frame and return any new CandidateEvents.

          Args:
              detections:       TrackedDetection objects for this frame.
              frame_timestamp_s: Elapsed seconds in the source video for this frame.
              wall_time:        Datetime (local, timezone-aware or naive) used for
                                SCHEDULE_ACTIVE evaluation.  For recorded clips,
                                pass the clip's recording datetime offset by
                                frame_timestamp_s.

          Returns:
              A (possibly empty) list of CandidateEvent objects produced this frame.
          """
          schedule_active = is_schedule_active(self._schedule, wall_time)
          timing = self._cfg.timing
          events: list[CandidateEvent] = []

          # Identify which track IDs are currently in the zone for our entity.
          entity_cat = self._cfg.entity.category
          present_track_ids: set[int] = set()

          for det in detections:
              if det.label != entity_cat or det.track_id == -1:
                  continue
              if not contains(self._zone, det.box):
                  continue
              # Entry-gated schedule: admit new tracks only while active, but
              # keep observing an occurrence that began before schedule close.
              if schedule_active or det.track_id in self._tracks:
                  present_track_ids.add(det.track_id)

          # Update accumulators for tracks currently in the zone.
          for tid in present_track_ids:
              if tid not in self._tracks:
                  # New track entered the zone.
                  self._tracks[tid] = _TrackState(
                      entry_timestamp_s=frame_timestamp_s,
                      last_seen_s=frame_timestamp_s,
                  )
              else:
                  # Track already known — update last_seen.
                  self._tracks[tid].last_seen_s = frame_timestamp_s

          # Expire tracks that have not been seen within gap_tolerance.
          expired = [
              tid for tid, state in self._tracks.items()
              if frame_timestamp_s - state.last_seen_s > timing.gap_tolerance_s
          ]
          for tid in expired:
              del self._tracks[tid]

          # Check each active track for violation.
          for tid, state in self._tracks.items():
              duration = frame_timestamp_s - state.entry_timestamp_s

              # Already fired for this track entry; respect cooldown.
              if state.event_fired:
                  if frame_timestamp_s - state.last_event_s < timing.cooldown_s:
                      continue
                  # Cooldown passed — allow re-fire and reset entry reference.
                  state.entry_timestamp_s = frame_timestamp_s
                  state.event_fired = False
                  continue

              if duration >= timing.min_duration_s:
                  events.append(CandidateEvent(
                      procedure_id=self._cfg.procedure_id,
                      procedure_version=self._cfg.version,
                      template_id=self._cfg.template_id,
                      mode=self._cfg.mode,
                      outcome=self._cfg.violation.outcome,
                      track_id=tid,
                      zone_id=self._cfg.zone_ref.zone_id,
                      entity_category=entity_cat,
                      entry_timestamp_s=state.entry_timestamp_s,
                      violation_timestamp_s=frame_timestamp_s,
                      rule_text=self._cfg.violation.rule_text,
                      severity=self._cfg.violation.severity,
                  ))
                  state.event_fired = True
                  state.last_event_s = frame_timestamp_s

          return events

      def active_track_count(self) -> int:
          """Number of tracks currently being accumulated (diagnostic use)."""
          return len(self._tracks)
  ```
- Update `src/warehouse_vpc/vpd/__init__.py` to export `ProcedureEvaluator`.

**Acceptance:** imports succeed; evaluator behaviour verified in L5-06.

> **Phase 0 audit resolutions:** timezone conversion is enforced by the
> evaluator; zone and schedule references resolve from the immutable location
> profile at startup; entity categories are checked against tracker labels
> enabled after `class_filter`; and schedule boundaries use explicit entry-gated
> semantics. Tracks already admitted continue to receive detections after close,
> may bridge only genuine short detection gaps, and expire normally after a long
> gap. New tracks are not admitted while the schedule is inactive.

> The evaluator processes only tracks with `track_id != -1`. Anonymous detections are not accumulated — this is conservative (may miss a genuine event on the first frame) but correct (prevents a transient untracked box from firing a spurious event). The gap tolerance and cooldown are both read from `ProcedureConfig.timing` — no magic constants in the engine.

---

### L5-06 — Unit-test the evaluator and schedule

**Goal:** Prove the evaluator's state machine is correct using synthetic detection sequences — no video, no model, no zone config files needed.

**Actions:**
- Create `tests/test_vpd_evaluator.py`:
  ```python
  """Unit tests for ProcedureEvaluator and is_schedule_active."""
  import datetime

  import pytest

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
  from warehouse_vpc.zones.model import OccupancyRule, Zone


  # --- Helpers ---

  SQUARE_ZONE = Zone(
      zone_id="aisle_1", name="Aisle", purpose="aisle",
      polygon=[(0, 0), (100, 0), (100, 100), (0, 100)],
      occupancy_rule=OccupancyRule.BOTTOM_CENTER,
  )

  WEEKDAY_SCHEDULE = Schedule(
      schedule_id="forklift_hours",
      timezone="UTC",
      days=[ScheduleDay(
          weekdays=[0, 1, 2, 3, 4],
          windows=[TimeWindow(
              start=datetime.time(6, 0),
              end=datetime.time(22, 0),
          )],
      )],
  )

  def _config(min_duration_s: float = 3.0, gap_tolerance_s: float = 1.0,
              cooldown_s: float = 30.0) -> ProcedureConfig:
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

  def _det(track_id: int, ts: float, inside: bool = True) -> TrackedDetection:
      """Synthetic detection; inside=True places feet at (50,99) — inside SQUARE_ZONE."""
      box = BoundingBox(40, -50, 60, 99) if inside else BoundingBox(200, 200, 260, 260)
      return TrackedDetection(
          label="person", confidence=0.9, box=box,
          frame_index=0, timestamp_s=ts, track_id=track_id,
      )

  ACTIVE_TIME = datetime.datetime(2026, 8, 4, 10, 0, 0)   # Monday 10:00 — in schedule
  INACTIVE_TIME = datetime.datetime(2026, 8, 4, 23, 0, 0)  # Monday 23:00 — out of schedule


  # --- Schedule tests ---

  def test_schedule_active_in_window():
      assert is_schedule_active(WEEKDAY_SCHEDULE, ACTIVE_TIME)

  def test_schedule_inactive_outside_window():
      assert not is_schedule_active(WEEKDAY_SCHEDULE, INACTIVE_TIME)

  def test_schedule_inactive_on_weekend():
      saturday = datetime.datetime(2026, 8, 8, 10, 0, 0)
      assert not is_schedule_active(WEEKDAY_SCHEDULE, saturday)


  # --- Evaluator tests ---

  def _evaluator(cfg: ProcedureConfig | None = None) -> ProcedureEvaluator:
      return ProcedureEvaluator(_config() if cfg is None else cfg,
                                SQUARE_ZONE, WEEKDAY_SCHEDULE)


  def test_no_event_below_min_duration():
      ev = _evaluator()
      # Feed 2.5 seconds of presence — below 3s threshold.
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
      assert results[0].track_id == 1
      assert results[0].outcome == EventOutcome.VIOLATED


  def test_no_event_when_schedule_inactive():
      ev = _evaluator()
      results = []
      for ts in [0.0, 1.0, 2.0, 3.0, 4.0]:
          results += ev.evaluate([_det(1, ts)], ts, INACTIVE_TIME)
      assert results == []


  def test_gap_within_tolerance_does_not_reset():
      ev = _evaluator(_config(min_duration_s=3.0, gap_tolerance_s=1.5))
      results = []
      # Present for 2s, gap of 1s (within tolerance), present again.
      for ts in [0.0, 1.0, 2.0]:
          results += ev.evaluate([_det(1, ts)], ts, ACTIVE_TIME)
      # Gap frame: no detection for track 1.
      results += ev.evaluate([], 2.8, ACTIVE_TIME)
      # Back in zone — accumulator should continue from entry_timestamp_s=0.
      for ts in [3.5, 4.0]:
          results += ev.evaluate([_det(1, ts)], ts, ACTIVE_TIME)
      assert len(results) == 1


  def test_gap_exceeding_tolerance_resets_accumulator():
      ev = _evaluator(_config(min_duration_s=3.0, gap_tolerance_s=1.0))
      results = []
      for ts in [0.0, 1.0, 2.0]:
          results += ev.evaluate([_det(1, ts)], ts, ACTIVE_TIME)
      # Gap of 2.0s — exceeds tolerance of 1.0s; track should be expired.
      results += ev.evaluate([], 4.0, ACTIVE_TIME)
      # Re-enters zone — accumulator starts fresh.
      for ts in [4.5, 5.0, 5.5]:
          results += ev.evaluate([_det(1, ts)], ts, ACTIVE_TIME)
      # Only 1.5s of new accumulation — no event.
      assert results == []


  def test_two_independent_tracks():
      ev = _evaluator()
      results = []
      # Track 1 enters at t=0, Track 2 enters at t=2.
      for ts in [0.0, 1.0, 2.0, 3.0, 4.0, 5.0]:
          dets = [_det(1, ts)]
          if ts >= 2.0:
              dets.append(_det(2, ts))
          results += ev.evaluate(dets, ts, ACTIVE_TIME)
      track_ids = {e.track_id for e in results}
      assert 1 in track_ids   # Track 1 crossed 3s threshold
      assert 2 in track_ids   # Track 2 crossed 3s threshold


  def test_untracked_detection_ignored():
      ev = _evaluator()
      results = []
      for ts in [0.0, 1.0, 2.0, 3.0, 4.0]:
          results += ev.evaluate([_det(-1, ts)], ts, ACTIVE_TIME)
      assert results == []


  def test_cooldown_prevents_immediate_refiring():
      ev = _evaluator(_config(min_duration_s=2.0, cooldown_s=10.0))
      results = []
      for ts in [0.0, 1.0, 2.0, 3.0, 4.0, 5.0]:
          results += ev.evaluate([_det(1, ts)], ts, ACTIVE_TIME)
      # Only one event should have fired despite continuous presence.
      assert len(results) == 1
  ```
- Run:
  ```sh
  uv run pytest tests/test_vpd_evaluator.py -v
  ```

**Acceptance:** All tests pass.

> These synthetic tests cover every branch of the evaluator's state machine: below threshold, at threshold, schedule gate, gap tolerance (pass and fail), two simultaneous tracks, untracked detections, cooldown. They run in milliseconds with no model or video. This test suite is the primary guard against regressions when thresholds or state logic change.

---

### L5-07 — CLI integration script

**Goal:** Run the full pipeline — ingestion → tracking → zone membership → evaluator — over the sample clip and print any candidate events. This is the end-to-end proof that all five layers compose correctly.

**Actions:**
- Create `scripts/vpd_test.py`:
  ```python
  """L5-07: full pipeline test — ingestion → tracking → zones → VPD evaluator."""
  import datetime
  import sys

  from warehouse_vpc.common.config import load_detector_config, load_ingestion_config
  from warehouse_vpc.ingestion import FileFrameSource
  from warehouse_vpc.inference import YoloTracker
from warehouse_vpc.vpd import load_procedure_config
from warehouse_vpc.zones import load_location_profile
  from warehouse_vpc.vpd.evaluator import ProcedureEvaluator
  from warehouse_vpc.zones import contains, load_location_profile

  CAMERA_CONFIG = "config/cameras/sample.json"
  DETECTOR_CONFIG = "config/detector.json"
  PROFILE_CONFIG = "config/cameras/sample_profile.json"
  PROCEDURE_CONFIG = "config/templates/w_saf_004.json"

  # Treat the clip as recorded on a weekday morning so the schedule is active.
  CLIP_WALL_START = datetime.datetime(2026, 8, 3, 9, 0, 0)  # Monday 09:00


  def main() -> int:
      cam = load_ingestion_config(CAMERA_CONFIG)
      det_cfg = load_detector_config(DETECTOR_CONFIG)
      profile = load_location_profile(PROFILE_CONFIG)
      procedure = load_procedure_config(PROCEDURE_CONFIG)
      zone = profile.zone(procedure.zone_ref.zone_id)

      tracker = YoloTracker(
          weights_path=det_cfg.weights_path,
          device=det_cfg.device,
          confidence_floor=det_cfg.confidence_floor,
          class_filter=det_cfg.class_filter,
      )
      tracker.load()

      evaluator = ProcedureEvaluator(procedure, profile)

      source = FileFrameSource(cam.location, target_fps=cam.target_fps)
      total_frames = 0
      total_detections = 0
      all_events = []

      with source:
          for frame in source.frames():
              wall_time = CLIP_WALL_START + datetime.timedelta(seconds=frame.timestamp_s)
              tracked = tracker.detect(frame)
              person_tracks = [d for d in tracked if d.label == "person"]

              events = evaluator.evaluate(tracked, frame.timestamp_s, wall_time)
              all_events.extend(events)

              total_frames += 1
              total_detections += len(person_tracks)

      print(f"Frames processed : {total_frames}")
      print(f"Person detections: {total_detections}")
      print(f"Active tracks now: {evaluator.active_track_count()}")
      print(f"Candidate events : {len(all_events)}")
      print()

      if all_events:
          for ev in all_events:
              duration = ev.violation_timestamp_s - ev.entry_timestamp_s
              print(
                  f"  [{ev.mode.value}] {ev.outcome.value} | "
                  f"track={ev.track_id} | zone={ev.zone_id} | "
                  f"entry={ev.entry_timestamp_s:.1f}s | "
                  f"duration={duration:.1f}s | "
                  f"rule: {ev.rule_text}"
              )
      else:
          print("  No candidate events produced.")
          print("  (Check: is a person visible in the aisle for >= 3 continuous seconds?)")
          print("  (Check: is the clip's wall_time within the forklift_hours schedule?)")

      return 0


  if __name__ == "__main__":
      sys.exit(main())
  ```
- Run:
  ```sh
  uv run python scripts/vpd_test.py
  ```

**Acceptance:** Script runs without error. If the sample clip contains a person visible in the aisle polygon for >= 3 continuous seconds, at least one `[SHADOW] VIOLATED` event is printed. If the clip does not have qualifying footage, the script prints the diagnostic hint rather than failing — absence of events is not a bug if the clip genuinely has no qualifying footage.

> `CLIP_WALL_START` is a fixed Monday morning datetime so the schedule is always active for the recorded clip, regardless of when the test is actually run. This makes the script deterministic on wall-clock time. The unit tests in L5-06 own the schedule-gate logic; this script owns the integration proof.

## 7. Verification checklist

- [x] `ProcedureConfig`, `ProcedureMode`, `EventOutcome`, `CandidateEvent` import.
- [x] `Schedule`, `TimeWindow`, `is_schedule_active` import.
- [x] `load_procedure_config('config/templates/w_saf_004.json')` validates and returns `procedure_id = "proc-w-saf-004-sample"`.
- [x] `load_location_profile('config/cameras/sample_profile.json').schedule('forklift_hours')` resolves.
- [x] `TrackedDetection` imports from `warehouse_vpc.common.types`.
- [x] `YoloTracker` imports from `warehouse_vpc.inference` and implements the `Detector` interface.
- [x] `YoloTracker.detect()` returns `TrackedDetection` objects with non-`(-1)` track IDs on most frames.
- [x] All evaluator unit tests pass (`pytest tests/test_vpd_evaluator.py -v`).
- [x] All zone geometry tests still pass (`pytest tests/test_zone_geometry.py -v`).
- [x] `vpd_test.py` runs end-to-end without error on MPS.
- [x] Shadow mode is respected: no operational action is taken, events are labelled `mode=SHADOW`.
- [x] Candidate events carry procedure ID/version and location-profile ID/version/hash.

## 8. Definition of done

Layer 5 is done when the verification checklist passes: the VPD schema is defined, the W-SAF-004 config file loads and validates, the schedule evaluator correctly gates on operating hours, `YoloTracker` provides persistent track IDs, the `ProcedureEvaluator` accumulates per-track time and emits `CandidateEvent` objects when the violation condition is satisfied, all unit tests are green, and the full pipeline CLI script runs end-to-end over the sample clip producing the correct output. No code path sends an alert. The evidence capture layer (Layer 6) can now consume `CandidateEvent` objects and save clips.

## 10. Layer 6 resolution of the dwell handoff

### GAP-L5-01 — Resolved without fabricating exact dwell

**Observed:** `CandidateEvent` captures the timestamps at the instant the minimum-duration threshold is crossed (`entry_timestamp_s`, `violation_timestamp_s`). If a person stays in the zone for 10 seconds, the event still shows `entry=1.4s, violation=4.4s, duration=3.0s` — the actual dwell time is lost.

**Impact:** `CandidateEvent` remains an activation message; downstream lifecycle
state is required to distinguish a threshold crossing from a longer occurrence.

**Implemented resolution (2026-08-07):** The evaluator publishes expired-track
metadata containing both the time gap tolerance concluded and the last confirmed
in-zone observation. Layer 6 advances the existing event to `RESOLVED /
TRACK_LOST`, retains one bounded clip, and records dwell through the last
confirmed observation as `LOWER_BOUND`. Source EOF/failure/shutdown instead
produce `OBSERVATION_LOST`; they do not create a false exit or exact dwell.

An exact dwell remains reserved for a future operator that can establish an
observable completion boundary. This prevents a lost track from being presented
as a physically observed exit.

---

## 9. Handoff to Layer 6

Layer 6 will consume `CandidateEvent` objects from this layer and:
- Save one bounded pre-context/post-activation video clip from the frame buffer.
- Render a zone + bounding box overlay on the evidence frame.
- Write a structured event record (JSON or SQLite) containing all `CandidateEvent` fields plus evidence paths.

Layer 5 produces the event; Layer 6 captures the evidence. Layer 5 has no knowledge of how evidence is stored.
