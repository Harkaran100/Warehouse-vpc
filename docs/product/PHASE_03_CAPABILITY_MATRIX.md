# Phase 3 — Warehouse Candidate Capability Matrix

**Parent plan:**
[`../build/PHASE_03_CAPABILITY_RIGHTS_DEFINITION.md`](../build/PHASE_03_CAPABILITY_RIGHTS_DEFINITION.md)

**Candidate assessment:**
[`PHASE_03_PRESET_CANDIDATES.md`](PHASE_03_PRESET_CANDIDATES.md)

**Current-capability authority:**
[`../architecture/PHASE_03_DECISION_REGISTER.md`](../architecture/PHASE_03_DECISION_REGISTER.md)

**Ticket:** P3-003

**Version:** 1.1

**Date:** 2026-08-31

**Status:** Capability mapping complete; P3-007 exact-ten catalogue approved;
no implementation decision

## 1. Executive finding

The thirteen advanced candidates and five decision-relevant holds/reframes do
not require eighteen separate execution paths. They reduce to **nine coherent
reusable capability increments**, plus four warehouse model packages. The
existing platform supplies a useful trust/evidence spine and one narrow
person-in-zone/duration rule. It does not yet supply aggregate counts,
multi-entity relationships, calibration, line/direction semantics, visible
absence/state, attributes, multi-rule execution, or warehouse-specific model
outputs.

This distinction matters: most of the candidate catalogue cannot be created by
adding labels and form fields. P3-007 selected a portfolio whose required
model tasks and reusable increments are feasible together. Phase 5 should
execute selected procedures from shared source/model results while preserving
separate rule state, event identity, evidence, review, and denominators.

`ADVANCE` and `HOLD` remain the historical research dispositions from P3-002.
The product decision is the P3-007 portfolio below; approval is not a claim
that any new model output, reusable increment, preset, or runtime exists.

### 1.1 P3-007 approved portfolio

| Order | Approved preset | Candidate source | Primary reusable pressure |
|---:|---|---|---|
| 1 | Person in a configured restricted zone | P-01 | generalized zone/duration and live schedule |
| 2 | Vehicle queue threshold | P-03 | aggregate count and hysteresis |
| 3 | Personnel congestion threshold | P-04 | aggregate count and hysteresis |
| 4 | Person–powered-vehicle proximity exposure | P-05 | two-entity relation, calibration, and uncertainty |
| 5 | Pedestrian/vehicle route-separation breach | P-06 | paired routes, traffic activity, and composition |
| 6 | Powered vehicle in a restricted or pedestrian zone | P-07 | warehouse vehicle output and generalized zone/duration |
| 7 | Blocked emergency exit or configured egress zone | P-08 | bounded visible obstruction/state and abstention |
| 8 | Required visible PPE missing in a designated zone | P-10 | PPE item/person association, visibility, and absence |
| 9 | Pallet/staging-zone dwell beyond target | P-19 | pallet/load-unit tracking and dwell interval |
| 10 | Powered vehicle stationary in a prohibited zone | P-22 | stationary-state and dwell semantics |

Approved alternates are P-02 excessive dock vehicle dwell, P-20 dock
occupancy/turnover, P-12 unguarded open dock, and P-21 directional
pallet/load-unit movement count. P-21 was not selected because it is a narrower
workflow than the approved portfolio, not because it is technically invalid.

P-06's approved name narrows the older “pedestrian outside walkway” shorthand:
the observable event requires a pedestrian outside a configured pedestrian
route and active powered-vehicle traffic in its paired traffic area. P-08 is
only a visible detected obstruction inside a configured egress zone. It may
abstain and may never assert legal clearance, compliance, usability, or the
absence of hidden hazards.

## 2. Classification and non-negotiable boundaries

### 2.1 Capability classification

| Code | Classification | Meaning |
|---|---|---|
| `E` | Existing | Verified current behavior can be reused without changing its meaning. |
| `X` | Existing abstraction, extended implementation | The boundary is reusable, but material new schema/runtime/UI behavior is required. |
| `N` | New reusable core | Industry-neutral capability that should serve multiple presets/packages. |
| `W` | Warehouse/model package | Warehouse entity, task, wording, defaults, or guided configuration above the core. |
| `U` | Unsupported prerequisite | No responsible implementation/claim exists until the named prerequisite is proven. |

An `E` does not mean the whole preset exists. A model class name in generic
weights is not an `E`; current warehouse fitness has not been evaluated.

### 2.2 Preserved platform facts

The following current facts are cited to their implementation authority rather
than repeated as Phase 3 inventions:

| Existing capability | Status/use here | Evidence owner |
|---|---|---|
| Framework-neutral box/track value seam | `E`; extend for attributes/other tasks without leaking framework objects into VPD | `src/warehouse_vpc/inference/detector.py`; `src/warehouse_vpc/common/types.py` |
| Process-local generic tracking | `E` with limitations; no ByteTrack assumption and no identity meaning | `src/warehouse_vpc/inference/yolo_tracker.py`; C3-001 in the decision register |
| Named polygon zones and exact frame coordinates | `E` | `src/warehouse_vpc/zones/model.py`; `src/warehouse_vpc/zones/geometry.py` |
| Recorded named schedules | `E`; live use needs `X` | `src/warehouse_vpc/vpd/schedule.py`; `src/warehouse_vpc/edge/live_evaluator.py` |
| One-entity zone/duration/gap/cooldown evaluation | `E`; parameterization/live generalization needs `X` | `src/warehouse_vpc/vpd/model.py`; `src/warehouse_vpc/vpd/evaluator.py` |
| Immutable configuration and scoped lifecycle | `E`; multi-rule bundle needs `X` | `src/warehouse_vpc/contracts/configuration.py`; `src/warehouse_vpc/contracts/live.py` |
| Bounded evidence, retention, human review, audit and coverage gaps | `E`; additional outputs/denominators need `X` | `src/warehouse_vpc/evidence/`; `src/warehouse_vpc/cloud/live_review.py` |
| Actual weight-to-model-reference binding | `U`; must be closed before model-release provenance | C3-002 in the decision register |
| Multiple simultaneous procedures per camera | Planned; requires `N`/`X`, not existing behavior | `docs/ROADMAP.md` Phase 5 |

Every candidate inherits these controls: immutable profile/procedure/model/
configuration provenance, explicit coverage, bounded evidence, human review,
append-only audit, SHADOW-first operation, no identity, no automated discipline,
and no safety-critical machine control.

## 3. Reusable capability increments

| Increment | Layer and classification | Required semantics | Candidate pressure | Later owner |
|---|---|---|---|---|
| `I-01` typed model-result envelope | detector/model boundary, `X`/`N` | Immutable per-frame boxes, optional attributes/keypoints/masks/state, confidence/uncertainty, stable task/model reference, visibility/quality signals; bind actual artifact digest to declared pipeline. | P-05, P-08–P-21 | Phase 4 model pipeline; Phase 5 integration |
| `I-02` tracker contract and lifecycle | inference core, `X` | Explicit pinned tracker, reset/session semantics, class-aware identities, motion samples, duplicate protections and observable discontinuities; track IDs remain non-identity. | P-02–P-07, P-11, P-19–P-22 | Phase 4/5 |
| `I-03` spatial configuration toolkit | geometry/configuration core, `N` | Positive/negative polygons, interaction regions, directed lines, linked zones, optional ground-plane calibration with version/error bounds, visibility regions and canonical polygon rules. | P-05, P-06, P-09, P-11, P-13, P-18, P-21 | Phase 5; calibration research before metric claims |
| `I-04` temporal/aggregate predicates | VPD core, `N` | Aggregate distinct count, threshold+hysteresis, stationary dwell, state intervals, transitions, directed crossing, velocity/stop windows, gap/cooldown and explicit state reset. | P-02–P-04, P-11, P-19–P-22 | Phase 5 |
| `I-05` relation and composition graph | VPD core, `N` | Typed `AND`/`OR`/`NOT` over observable facts, person–object association, two-entity spatial relation, presence/absence under valid visibility, and deterministic precedence. | P-05, P-06, P-08, P-10, P-12–P-15 | Phase 5 |
| `I-06` uncertainty, visibility and exception semantics | VPD/evidence core, `X`/`N` | `OBSERVED`, `NOT_OBSERVED`, `NOT_OBSERVABLE`, `UNCERTAIN`; per-condition visibility; declared temporary exceptions; schedule/entry policy; no inference of hidden state. | P-05–P-20, P-22 | Phase 5; evaluated in Phase 4/5 |
| `I-07` shared-inference multi-rule runtime | edge/configuration core, `N` | Decode once; execute each required model task once per frame/cadence; route immutable results to independently versioned evaluators; per-rule state/cooldown/event/evidence; resource admission and fail-closed degradation. | Every selected preset | Phase 5 |
| `I-08` guided preset/configuration contract | core schema/renderer, `N`; warehouse content, `W` | Core owns the guided-configuration schema, renderer and confirmation contract. The warehouse package owns preset metadata, vocabulary, questions, defaults and camera guidance. | Every selected preset | Phase 5 |
| `I-09` evaluation/evidence/report isolation | evidence/reporting core, `X`/`N` | Candidate and sampled-normal review, cause taxonomy, model/rule/coverage denominators, per-rule and portfolio reports, simultaneous-event evidence deduplication without provenance merging. | Every selected preset | P3-006 protocol; Phase 4/5/7 implementation |

### 3.1 Warehouse model packages

| Package | Required outputs | Supports | Important limitation |
|---|---|---|---|
| `M-WH-01` people and powered vehicles | person plus warehouse powered-vehicle/forklift classes, boxes/tracks, motion quality | P-01, P-03–P-07, P-11, P-22 | current `car`/`truck` labels are not proof of forklift or warehouse-view fitness |
| `M-WH-02` pallets, trailers and material units | pallet/load-unit/trailer boxes or masks, tracks/state | P-02, P-03 where load-unit queues apply, P-08/P-09 where class-bounded, P-18–P-21 | occlusion/stacking and open-world obstructions require abstention; a generic pallet class is not inventory identity |
| `M-WH-03` PPE attributes | per-item detections plus reliable person association and visibility | P-10 | each PPE item/view needs separate data and metrics; “compliant person” is not one class |
| `M-WH-04` dock/scene/pose states | door/opening/barrier/trailer state; optional segmentation/pose/geometry outputs | P-08, P-12, P-14, P-18, P-20 | may require tasks distinct from box detection and a separate runtime/cadence |

The package split is conceptual, not a mandate for four models. P3-004 selects
training/runtime paths and Phase 4 evidence determines whether tasks can share
one architecture/artifact without degrading honest per-task results.

## 4. Candidate summary matrix

| Candidate | Disposition | Model/task need | Core need | Package need | Present status |
|---|---|---|---|---|---|
| P-01 restricted-person zone | `ADVANCE` | person box/track | generalized zone/duration; live schedule; multi-rule | wording/defaults | closest to current: recorded `E`, live `X` |
| P-02 dock vehicle dwell | `ADVANCE` | trailer/vehicle box+track | state interval/dwell/report | dock/trailer ontology | `X`+`N`+`W` |
| P-03 vehicle queue | `ADVANCE` | vehicle box+track | aggregate count+hysteresis | queue guidance | `N`+`W` |
| P-04 personnel congestion | `ADVANCE` | person box+track | aggregate count+hysteresis | congestion guidance | `N`+`W` |
| P-05 person–vehicle proximity | `ADVANCE` | two entity tracks | relation/calibration/uncertainty | forklift ontology | `N`+`W`; metric distance `U` until calibrated |
| P-06 pedestrian outside walkway | `ADVANCE` | person+vehicle tracks | positive/negative zones and composition | traffic/walkway guidance | `N`+`W` |
| P-07 vehicle in restricted zone | `ADVANCE` | powered-vehicle track | generalized zone/duration | vehicle ontology/defaults | core `X`; model/package `W` |
| P-08 blocked egress zone | `ADVANCE` | bounded obstruction or scene-state task | state/absence/visibility | egress setup and ontology | `N`+`W`; open-world “clear” claim `U` |
| P-09 travel-path obstruction | `HOLD` | open-world occupancy/scene state | state/visibility/exceptions | path setup | `U` until adequate task boundary/data |
| P-10 visible PPE missing | `ADVANCE` | attributes/items+person association | absence under visibility/composition | PPE requirements | `N`+`W` |
| P-11 speed/stop line | `HOLD` | vehicle tracks+timestamps | calibration, line, velocity/stop | site limits/guidance | physical speed `U` until calibrated/evaluated |
| P-12 unguarded open dock | `ADVANCE` | dock/trailer/barrier states | composition/absence/visibility | dock workflow | `N`+`W`; hidden protection never inferred |
| P-14 posture examples | `HOLD` | pose/keypoints+handling context | temporal pattern/uncertainty | ergonomist-review package | task `U`; risk score prohibited |
| P-18 pallet overhang | `HOLD` | pallet/load mask/box/geometry | calibrated boundary/uncertainty | storage setup | “unstable” `U`; narrow visible overhang possible |
| P-19 staging dwell | `ADVANCE` | pallet/load track | state interval/dwell/handoff | staging workflow | `N`+`W` |
| P-20 dock occupancy/turnover | `ADVANCE` | trailer/bay state | transitions/intervals/coverage report | multi-bay setup | `N`+`W` |
| P-21 directional pallet count | `REFRAME` | pallet/load track | directed crossing/dedup/count | dock/count workflow | visual count `N`+`W`; manifest comparison deferred |
| P-22 vehicle stationary dwell | `ADVANCE` | vehicle track/motion | stationary+dwell/schedule | parking/charging workflow | `N`+`W`; engine state unsupported |

## 5. Detailed candidate contracts

The records below specify the minimum complete contract. “Actions” are
human-review and later non-safety-critical workflow actions only.

### P-01 — Person in configured restricted zone

- **Input/task:** `person` boxes and process-local tracks (`E`), generalized
  entity selector and artifact-bound model reference (`X`).
- **VPD/configuration:** polygon membership, continuous duration, gap tolerance
  and cooldown (`E`); optional schedule and explicit exceptions in live mode,
  camera-fit/feet visibility question (`X`/`N`).
- **Evidence/review/report/action:** current bounded clip, immutable profile,
  review and coverage spine (`E`); sampled normals/per-rule recall (`I-09`).
- **Shared execution/conflict:** share person inference/tracking and polygon
  tests; keep state per rule+zone+track. Overlapping zones may emit distinct
  business events and must be disclosed rather than silently deduplicated.
- **Data/evaluation/site:** current base comparison plus person/occlusion/
  boundary slices; Phase 10 confirms view/zone/exception fit.
- **Prohibited:** identity, authorization, intent, discipline or complete-area
  coverage claims.

### P-02 — Excessive dock vehicle dwell

- **Input/task:** supported trailer/truck/vehicle detection and tracking
  (`M-WH-02`); current generic classes are unevaluated.
- **VPD/configuration:** dock polygon, occupied-entry/exit state, target dwell,
  hysteresis, schedule/maintenance exceptions and completed/open intervals
  (`I-04`, `I-06`). Ask whether trailer, tractor, or either defines occupancy.
- **Evidence/report/action:** entry/threshold/exit evidence references, open and
  completed dwell denominators, coverage gaps; supports process investigation.
- **Shared execution/conflict:** share vehicle results with P-03/P-05/P-07/
  P-11/P-20/P-22; P-02 vehicle dwell and P-20 bay state may share intervals but
  retain different threshold/event/report identities.
- **Data/evaluation/site:** dock angles, partial trailers, coupled/uncoupled
  tractors, empty/occupied negatives and interval boundary error; real site
  defines true bay polygon and operating exceptions.
- **Prohibited:** delay cause, billable detention, shipment or productive-work
  conclusion without external system facts.

### P-03 — Vehicle queue threshold

- **Input/task:** supported vehicle tracks (`M-WH-01`/`02`).
- **VPD/configuration:** distinct in-zone count, class grouping, enter/leave
  hysteresis, minimum threshold duration, queue polygon and overflow warning
  (`I-04`).
- **Evidence/report/action:** threshold-crossing clip, count trace/peak and
  observed-duration denominator; supports flow/capacity investigation.
- **Shared execution/conflict:** same vehicle pass; tracker reset must reset or
  explicitly reconcile count state. Multiple queue rules isolate thresholds.
- **Data/evaluation/site:** count MAE/bias alone is insufficient—evaluate
  threshold events, occlusion, fragmentation and outside-view overflow.
- **Prohibited:** total facility demand or capacity claim from one view.

### P-04 — Personnel congestion threshold

- **Input/task:** person boxes/tracks (`E` input, warehouse evaluation pending).
- **VPD/configuration:** same reusable aggregate/hysteresis primitive as P-03,
  with zone, allowed count, duration, schedule and event cooldown (`I-04`).
- **Evidence/report/action:** threshold interval evidence, observed peak and
  sampled crowded/non-crowded periods; aggregate process action only.
- **Shared execution/conflict:** share person results with P-01/P-05/P-06/P-10;
  no cross-rule state or individual histories.
- **Data/evaluation/site:** dense/occluded/partial-view scenes and threshold
  event boundaries; site defines legitimate gatherings and camera capacity.
- **Prohibited:** individual productivity, attendance or performance scoring.

### P-05 — Person–powered-vehicle proximity exposure

- **Input/task:** synchronized person and powered-vehicle tracks, motion/
  visibility quality (`M-WH-01`, `I-01`, `I-02`).
- **VPD/configuration:** typed pair relation, duration/gap/cooldown; either
  calibrated ground distance with recorded error bounds or an explicitly
  image/zone-based interaction region (`I-03`, `I-05`, `I-06`).
- **Evidence/report/action:** pair-labelled evidence without identity, distance
  method/version, uncertainty, observed exposure duration and coverage gaps.
- **Shared execution/conflict:** share tracks, compute pair relations once per
  frame where possible, but isolate severity bands/rule events. Do not merge
  events solely because one person appears in several rules.
- **Data/evaluation/site:** paired association, depth/occlusion, vehicle types,
  stationary/moving and hard negatives; site calibration/view validation is
  mandatory for metric thresholds.
- **Prohibited:** collision prediction, physical “near miss” certainty, speed
  claim without calibration, identity or fault.

### P-06 — Pedestrian outside walkway during active traffic

- **Input/task:** person and powered-vehicle presence/tracks (`M-WH-01`).
- **VPD/configuration:** positive walkway and monitored traffic polygons,
  outside-set membership, observed vehicle motion or motion within a bounded
  configured recent-activity window, duration and declared reroute exceptions
  (`I-03`, `I-05`, `I-06`). A schedule may gate evaluation but cannot
  substitute for the observed traffic condition.
- **Evidence/report/action:** person/zone/traffic-condition provenance and clip;
  route/layout review.
- **Shared execution/conflict:** share P-01/P-05/P-07 results; zone topology
  must reject gaps/overlaps that make “outside” ambiguous.
- **Data/evaluation/site:** boundary/feet, occlusion and authorized reroute
  cases; site must confirm all relevant permitted paths inside the view.
- **Prohibited:** claim that a person was outside every valid facility route or
  intentionally violated policy.

### P-07 — Powered vehicle in restricted/pedestrian zone

- **Input/task:** powered-vehicle class/tracks (`M-WH-01`).
- **VPD/configuration:** generalized P-01 zone/duration predicate (`X`) with
  vehicle taxonomy, debounce, schedule and temporary-access exceptions.
- **Evidence/report/action:** existing evidence/review spine plus vehicle-class
  and exception result; route/barrier review.
- **Shared execution/conflict:** share vehicle pass; person-only and
  vehicle-only rules may use the same polygon but require independent rule
  identity and wording.
- **Data/evaluation/site:** warehouse vehicle types, partial vehicles, zone
  boundary and permitted-access negatives.
- **Prohibited:** operator identity, intent or automatic vehicle control.

### P-08 — Blocked emergency exit or confirmed egress zone

- **Input/task:** class-bounded obstruction detection, segmentation, or learned
  scene-state/change output with visibility quality (`M-WH-02`/`04`).
- **VPD/configuration:** persistent occupied state, duration, schedule/
  temporary-work exception, known-normal reference, camera-moved invalidation
  and explicit not-observable (`I-05`, `I-06`).
- **Evidence/report/action:** threshold and current-state still/clip, state
  method/model, coverage and false-clear sampling; remove/review obstruction.
- **Shared execution/conflict:** may share object/scene outputs with P-09/P-12/
  P-18, but egress evidence and critical wording remain separate.
- **Data/evaluation/site:** broad obstruction types plus clean, shadow, door,
  person and camera-shift negatives; site confirms only the visible keep-clear
  polygon, not the whole exit route.
- **Prohibited:** “exit compliant,” “egress guaranteed clear,” or negative
  conclusion when visibility/model coverage is insufficient.

### P-09 — Obstruction in marked travel path (`HOLD`)

- **Input/task:** same open-world/class-bounded choices as P-08; currently `U`
  for “any obstruction.”
- **VPD/configuration:** path occupancy/duration, permitted staging schedule,
  minimum observable size and not-observable state (`I-05`, `I-06`).
- **Evidence/report/action:** object/changed-region evidence and path coverage;
  housekeeping/flow review.
- **Shared execution/conflict:** reuse P-08 state engine; do not count it as a
  distinct preset if only the zone name changes and workflow is not distinct.
- **Data/evaluation/site:** open-world objects, floor/lighting, allowable
  staging and size impact. Hold until a bounded task avoids false-clear claims.
- **Prohibited:** general clear-path certification.

### P-10 — Required visible PPE missing in a designated zone

- **Input/task:** separately evaluated PPE item/attribute outputs, person
  association and per-item visibility (`M-WH-03`, `I-01`).
- **VPD/configuration:** person-in-zone AND required-item `NOT_OBSERVED` only
  when the relevant region is observable; item list, duration, schedule and
  task/role exceptions (`I-05`, `I-06`).
- **Evidence/report/action:** overlay must show association and visibility/
  abstention, with metrics by PPE type/view/zone; aggregate coaching/process
  review.
- **Shared execution/conflict:** share person tracks; run each needed PPE task
  once and route attributes to rules. Multiple PPE requirements may share one
  event clip but never one review label unless the procedure defines it.
- **Data/evaluation/site:** item-specific positives, absent-item negatives,
  occlusion, tiny scale, lookalikes and association errors; site validates view.
- **Prohibited:** universal “PPE compliant,” hidden-item absence, identity or
  automatic discipline.

### P-11 — Vehicle speed or stop-line compliance (`HOLD`)

- **Input/task:** reliable vehicle tracks and monotonic timestamps (`I-02`).
- **VPD/configuration:** versioned ground calibration/error bound, directed
  lines, velocity smoothing or stop-region/duration, tolerance and camera-move
  invalidation (`I-03`, `I-04`).
- **Evidence/report/action:** trajectory samples, calibration/version,
  uncertainty and clip; supports safety-process review.
- **Shared execution/conflict:** share vehicle motion; different limits retain
  separate procedure state. Calibration changes invalidate dependent rules.
- **Data/evaluation/site:** compare against an independent speed/stop reference,
  frame cadence, perspective, turns and occlusion. Remains held until this is
  operationally supportable.
- **Prohibited:** enforcement-grade citation, exact physical speed without
  validated calibration, operator identity or machine control.

### P-12 — Configured visible guard absent at an open dock

- **Input/task:** opening/door, trailer and visible guard/barrier states with
  per-state visibility (`M-WH-04`).
- **VPD/configuration:** opening visible-open AND trailer not present AND guard
  not observed, sustained for duration; active-work/maintenance exceptions
  (`I-05`, `I-06`). Site declares which protection is visibly testable.
- **Evidence/report/action:** all component states/uncertainties and clip;
  restore/review visible control.
- **Shared execution/conflict:** share dock state with P-02/P-20. Absence may be
  evaluated only when the expected guard region and trailer state are visible.
- **Data/evaluation/site:** door, trailer, barrier, glare/backlight and partial
  state combinations; site must confirm hidden controls are outside the claim.
- **Prohibited:** dock-safe/unsafe or regulatory compliance conclusion.

### P-14 — Manual-lift/posture examples (`HOLD`)

- **Input/task:** pose/keypoints, body visibility and probable material-
  handling context (`M-WH-04`); currently unsupported.
- **VPD/configuration:** narrow visible pose pattern, duration/repetition window,
  task zone and uncertainty—not an ergonomic risk score.
- **Evidence/report/action:** representative examples and exposure denominator
  for qualified ergonomist review; review taxonomy must separate wrong pose,
  wrong task and not observable.
- **Shared execution/conflict:** pose may require a distinct model/cadence and
  resource admission; share person localization but not box-only assumptions.
- **Data/evaluation/site:** body-joint visibility, task diversity, load context
  and demographics/privacy review. Hidden weight/force/grip remain unavailable.
- **Prohibited:** NIOSH/compliance score, diagnosis, individual productivity or
  automatic coaching/discipline.

### P-18 — Visible pallet/load overhang (`HOLD`)

- **Input/task:** pallet/rack/load boxes, masks, oriented geometry or narrow
  condition classifier (`M-WH-02`/`04`).
- **VPD/configuration:** configured storage boundary, overhang direction/
  tolerance, persistence and camera calibration/visibility (`I-03`, `I-06`).
- **Evidence/report/action:** visible contour/boundary and uncertainty; storage
  inspection workflow.
- **Shared execution/conflict:** share pallet outputs with P-19/P-21 and scene
  outputs with P-08. Segmentation/OBB cost must be admitted separately.
- **Data/evaluation/site:** rack/pallet/load geometry, benign overhang, depth and
  occlusion. Retain hold unless wording and data narrow it to visible geometry.
- **Prohibited:** structural stability, load weight or collapse prediction.

### P-19 — Pallet/staging-zone dwell

- **Input/task:** pallet/load-unit detection and tracking (`M-WH-02`).
- **VPD/configuration:** staging polygon, entry/exit state, dwell target,
  handoff/reset rule, schedule and permitted-buffer exceptions (`I-04`, `I-06`).
- **Evidence/report/action:** dwell interval, threshold clip, open/completed
  counts and coverage denominator; process/layout investigation.
- **Shared execution/conflict:** share pallet tracks with P-21; occlusion or
  tracker reset must create explicit uncertainty rather than silently join
  intervals.
- **Data/evaluation/site:** stacked/occluded pallets, handoffs, track fragments,
  empty staging and interval boundary error; site defines staging semantics.
- **Prohibited:** inventory identity/status, order ownership or delay cause.

### P-20 — Dock-bay occupancy and idle-turnover gap

- **Input/task:** trailer/vehicle or learned bay-state output (`M-WH-02`/`04`).
- **VPD/configuration:** versioned occupied/unoccupied/uncertain state,
  hysteresis, transitions, operating schedule and maintenance exceptions
  (`I-04`, `I-06`).
- **Evidence/report/action:** state-change evidence, completed intervals,
  observed-time denominator and multi-bay rollup; process analysis.
- **Shared execution/conflict:** share dock state with P-02/P-12; occupancy is
  one base fact feeding independent dwell, protection and utilization rules.
- **Data/evaluation/site:** closed-door, partial-trailer, nearby vehicle, night
  and maintenance cases; site confirms bay-state definition.
- **Prohibited:** productive utilization, labor efficiency or causation from
  visible occupancy alone.

### P-21 — Directional pallet/load-unit crossing count (`REFRAME`)

- **Input/task:** pallet/load-unit tracks with fragmentation quality
  (`M-WH-02`, `I-02`).
- **VPD/configuration:** directed line or linked-zone transition, de-duplication
  window, enter/exit counters, uncertainty and reset semantics (`I-03`, `I-04`).
- **Evidence/report/action:** sampled crossing evidence, counts with uncertain/
  coverage denominator and reconciliation export; later system integration may
  supply expected quantity.
- **Shared execution/conflict:** share tracks with P-19; independent direction/
  line counters. A track crossing multiple configured lines creates scoped
  facts, not duplicated inventory objects.
- **Data/evaluation/site:** crossing sequences, reversals, occlusion, carried/
  stacked units and alternate paths; site confirms all valid movement paths.
- **Prohibited:** shipment completeness or manifest discrepancy until an
  authoritative external expected count and integration exist.

### P-22 — Powered vehicle stationary in a prohibited/limited zone

- **Input/task:** powered-vehicle track and image/world motion estimate
  (`M-WH-01`, `I-02`).
- **VPD/configuration:** polygon, stationary tolerance, minimum/maximum dwell,
  schedule and work/charging exceptions (`I-04`, `I-06`).
- **Evidence/report/action:** stationary interval and motion method, clip,
  observed-time denominator; parking/route/dispatch review.
- **Shared execution/conflict:** share vehicle pass and motion with P-03/P-05/
  P-07/P-11; independent zone and exception state.
- **Data/evaluation/site:** slow versus stopped vehicles, camera vibration,
  partial occlusion and legitimate work stops; site sets observable threshold.
- **Prohibited:** engine-running state, fuel/emissions, operator identity or
  fault.

## 6. Deferred and rejected candidate boundaries

| Candidate | Capability disposition | Re-entry condition or hard boundary |
|---|---|---|
| P-13 dock-edge person exposure | Deferred hold | Requires proven P-12 dock/open-edge state plus calibrated hazard geometry; then reuses P-05 relation semantics. |
| P-15 beneath elevated/suspended load | Deferred hold | Requires a narrow observable load/elevation task, reliable visibility and conservative abstention; never certifies lift safety. |
| P-16 climbing racks/pallets | Deferred hold | Requires behavior/pose sequence data and access-equipment context; no intent/misconduct claim. |
| P-17 spill/debris/trip hazard | Deferred hold | Requires qualified floor-state data across reflections, debris scale and lighting; never certifies a clean floor. |
| P-23 smoke/flame-like visual | Deferred hold outside initial safety path | Only a supplemental human-review signal with specialized evidence and explicit separation from certified alarms. |
| P-24 phone use | Rejected | Privacy/surveillance risk and weak observability; needs a separately approved narrow safety/privacy case to reopen. |
| P-25 individual productivity | `PROHIBITED` | No re-entry under the current product boundary; aggregate process observations are the allowed substitute. |
| P-26 unauthorized identity | `PROHIBITED` as defined | Use P-01 “any visible person in configured restricted zone”; no face/re-identification/authorization inference. |

## 7. Shared inference, state and evidence contract

One-camera/many-rule execution should follow this logical boundary:

```text
one decoded frame + one immutable source timestamp
    -> admitted model tasks, each executed once at its declared cadence
    -> immutable typed result envelope with model/artifact provenance
    -> shared geometric/association facts
    -> independently versioned rule evaluators
    -> independent state, cooldown, event identity and review result
    -> bounded evidence material reused only by exact referenced version
    -> per-rule report plus explicit portfolio compute/coverage report
```

Required rules:

1. A failed optional model task may degrade only dependent rules, but the UI and
   reports must show those rules as not observable; it may not create a silent
   “normal” result.
2. A source/tracker reset closes or marks uncertain all dependent open state.
   Track IDs may be reused and are never joined across reset by numeric value.
3. Evidence bytes may be physically deduplicated only when every procedure
   retains its exact event/configuration/model/profile references and review
   outcome. One review judgement must not silently grade another procedure.
4. Conflicting resource/cadence requirements are rejected at configuration
   admission or surfaced as an explicit reduced-coverage plan; no silent frame
   dropping or model substitution.
5. Overlapping rules may intentionally emit simultaneous candidates. Later
   notification aggregation may reduce operator noise, but immutable events and
   denominators remain separate.
6. A configuration/model/profile change starts new rule state and provenance;
   no occurrence spans incompatible versions.

## 8. Configuration question families

The Phase 5 UI should generate preset-specific questions from reusable fields:

| Family | Questions/controls | Applies to |
|---|---|---|
| Camera fit | Is the entire decision area visible? Required object/body scale? Occlusion/lighting? Fixed view? | all |
| Geometry | Which polygon(s), positive/negative relation, line direction, linked zones, visibility region or calibration? | all spatial candidates |
| Entity/task | Which supported vehicle/load/PPE/state type? What counts as occupancy? | P-02/03/05/07/08/10/12/18–22 |
| Temporal | Minimum duration, gap tolerance, cooldown, count hysteresis, stop/stationary tolerance, interval close policy? | all temporal candidates |
| Schedule/exception | Operating window, maintenance, temporary work, permitted staging/access/charging? | all where context changes meaning |
| Uncertainty | When must the rule abstain? What camera/model condition blocks a conclusion? | all, especially absence/state/metric rules |
| Evidence/review | Pre/post roll, review cause taxonomy, retention policy, sampled normals and report owner? | all |
| Multi-rule cost/conflict | Which model tasks are shared/new, estimated cadence, degraded-rule behavior, overlapping event explanation? | every multi-selected camera |

Defaults are package recommendations, not concealed meaning. The confirmation
screen must state the exact observable result and what it does not conclude.

## 9. Dataset, evaluation and real-site dependencies

| Need | Dataset/evaluation implication | Real-site dependency |
|---|---|---|
| Base person/vehicle classes | class AP/precision/recall plus scale, occlusion, viewpoint and difficult negatives; compare current base | per-camera detection/coverage shadow proof |
| Forklift/trailer/pallet classes | selected warehouse labels and ontology reconciliation | facility vehicle/load variants and view geometry |
| Counts/tracks/intervals | sequence data, track fragmentation/ID-switch, threshold-event and boundary-time metrics | congestion/occlusion and operating-threshold validation |
| Proximity/speed/lines | calibrated sequences and independent physical reference where metric | site ground plane, camera stability and error tolerance |
| PPE association | item-specific and person-associated labels, visibility/absence negatives | PPE appearance, task exceptions and item pixel size |
| Scene/absence/state | all component-state combinations, camera-shift, lighting and false-clear testing | exact door/guard/egress/bay configuration |
| Pose/overhang | pose/segmentation/geometry task data with strong context labels | task/rack/load geometry and qualified expert interpretation |
| Multi-rule runtime | same-frame multi-task replay, resource/failure injection, state/evidence isolation | final camera mix/capacity remains Phase 8/10 |

P3-005 may qualify sources against these needs. P3-006 defines the metrics and
data controls. Neither ticket may turn offline evidence into a customer camera,
capacity, safety, or activation claim.

## 10. Recommendation and acceptance

### 10.1 P3-007 portfolio disposition and later-phase controls

- Treat box detection plus generic tracking as one task family, not the whole
  warehouse model strategy.
- Prioritize data research for people, powered warehouse vehicles,
  trailers, pallets/load units and PPE association. Treat dock/scene state,
  pose and visible overhang as separate task/data questions.
- The selected portfolio shares `I-01` through `I-09`; implementation must not
  create template-specific evaluator implementations or inference paths. Each
  configured rule still requires an isolated evaluator instance and independent
  state, cooldown, evidence, review and reporting scope.
- Preserve P-08/P-12 language as visible observations with abstention; never
  optimize selection for the appearance of compliance coverage.
- Do not approve physical proximity/speed semantics without calibration and
  error evidence; image-defined zones remain the safer initial alternative.
- Close C3-001 tracker selection and C3-002 model-artifact binding before a
  trained warehouse model is treated as a reproducible release.

### 10.2 Ticket acceptance

- All thirteen advanced candidates and the five decision-relevant holds/
  reframe have comparable complete contracts.
- Current behavior is separated from extended, new reusable, warehouse-package
  and unsupported work, with current evidence citations.
- Missing model tasks, calibration, VPD semantics, UI questions, uncertainty,
  evidence/report fields and real-site dependencies are not hidden as simple
  configuration.
- Nine reusable increments prevent one execution path per preset while keeping
  warehouse vocabulary outside the industry-neutral core.
- Shared inference, independent state/evidence, resource conflicts and failure
  isolation are explicit.
- Deferred/rejected interpretations remain visible, including identity,
  productivity, compliance, hidden-state and safety-control prohibitions.
- P3-003 itself made no exact-ten selection. P3-007 later approved the §1.1
  portfolio by documentation only; no implementation design ticket,
  code/schema/API/UI/dependency change, dataset/model acquisition, training,
  deployment, spend, or product-performance claim occurred.
