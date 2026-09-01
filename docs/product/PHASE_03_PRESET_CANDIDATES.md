# Phase 3 — Warehouse Preset Candidate Assessment

**Parent plan:**
[`../build/PHASE_03_CAPABILITY_RIGHTS_DEFINITION.md`](../build/PHASE_03_CAPABILITY_RIGHTS_DEFINITION.md)
**Decision controls:**
[`../architecture/PHASE_03_DECISION_REGISTER.md`](../architecture/PHASE_03_DECISION_REGISTER.md)
**Ticket:** P3-002
**Version:** 1.1
**Date:** 2026-08-31
**Status:** P3-002 research complete; P3-007 exact-ten decision recorded in §7.1

## 1. Executive finding

Twenty-six materially distinct warehouse candidates were assessed. The
evidence supports advancing **thirteen**, holding **nine**, reframing **one**,
and rejecting **three**. This is deliberately broader than the ten-preset
target. P3-003 must map the advanced candidates and material holds to complete
capability contracts before P3-007 recommends an exact ten.

The strongest initial portfolio is not “ten safety alerts.” It combines:

- simple, explainable zone/duration rules that reuse the current platform;
- vehicle/pedestrian interaction and PPE capabilities repeatedly offered by
  industrial-vision competitors;
- legally important egress/dock observations with careful non-certification
  wording; and
- operational dwell, queue, utilization, and staging observations that can
  demonstrate value without claiming injury prevention.

No competitor claim, regulatory requirement, or score proves that a candidate
will work from a particular camera. Competitor pages establish only that the
market recognizes a problem/use-case category. Regulator and injury sources
establish the underlying hazard, not that computer vision is an adequate
control. Every promoted preset still requires model/data evidence and later
per-camera shadow validation.

## 2. Research method and claim boundary

### 2.1 Source use

Sources were checked on 2026-08-30. Current first-party competitor pages were
used to discover capability categories and product packaging. Their accuracy,
ROI, incident-reduction, deployment-time, and customer-result statements were
not treated as verified facts.

Government sources were used for hazard and industry context:

- BLS reports that U.S. warehousing and storage recorded a 2024 total
  recordable injury/illness rate of 4.8 per 100 full-time workers and 32 fatal
  occupational injuries. This supports material safety pain, not a particular
  product or detection method.
- OSHA's warehouse guidance identifies powered industrial trucks, material
  handling, loading docks, walking-working surfaces, ergonomics, egress, and
  fire protection as warehouse concerns.
- NIOSH identifies force, repetition, awkward posture, lifting, pushing,
  pulling, carrying, and duration as ergonomics risk factors. A camera pose is
  not equivalent to a NIOSH lifting assessment because important variables such
  as weight, grip, repetition, and force can be invisible.

### 2.2 Score

Every candidate receives 1 (weak) through 5 (strong) on the same ten
parent-plan dimensions:

| Code | Dimension | A high score means |
|---|---|---|
| `V` | Customer value | A clear operational decision and credible pain source exist. |
| `O` | Fixed-camera observability | The fact is objective and commonly visible without identity, intent, or hidden state. |
| `M` | Model feasibility | Required outputs are standard or plausibly trainable without speculative inference. |
| `D` | Data readiness | Relevant commercial data/labels appear plausible; rights remain P3-005. |
| `R` | Capability reuse | The work strengthens reusable model/VPD/UI primitives. |
| `C` | Configuration burden | A site administrator can define it with understandable zones/timing/options. |
| `E` | Evaluation feasibility | Correct, incorrect, missed, uncertain, and not-observable cases can be labelled. |
| `S` | Operational safety | Misuse and false-result risks can be bounded through wording, shadow review, and allowed actions. |
| `K` | Compute fit | It can plausibly share source/model outputs without a costly one-off stack. |
| `P` | Portability | The core primitive is useful beyond one warehouse label or workflow. |

The total is a comparison aid, not an automatic selection algorithm:

- `ADVANCE`: strong enough for complete P3-003 mapping;
- `HOLD`: valid pain point, but a material observability, model/data,
  configuration, or product-risk gap prevents the initial recommendation;
- `REFRAME`: the original request needs a narrower observable meaning before
  it can advance; or
- `REJECT`: prohibited, materially duplicative, or too dependent on identity,
  intent, hidden state, or individual productivity.

A high total cannot override a hard safety/privacy boundary. A lower-scoring
candidate may remain a strategic hold rather than disappear.

## 3. External fact records

### 3.1 Hazard and operational context

| ID | Source and current fact | Supports | Does not support |
|---|---|---|---|
| H-01 | [BLS Warehousing and Storage, NAICS 493](https://www.bls.gov/iag/tgs/iag493.htm): 2024 total recordable rate 4.8 per 100 FTE workers; 32 fatal occupational injuries. | Warehousing safety is a material problem and not merely a competitor-created category. | Which hazards caused every case, customer willingness to pay, or computer-vision effectiveness. |
| H-02 | [BLS private-industry summary](https://www.bls.gov/iif/): 2024 private-industry total recordable rate 2.3 per 100 FTE workers. | Context for H-01's warehouse rate. | A causal comparison or forecast. |
| H-03 | [OSHA Warehousing — Hazards and Solutions](https://www.osha.gov/warehousing/hazards-solutions): identifies PIT/pedestrian, aisle/dock clearance, material handling, loading-dock, ergonomics, exit, and fire hazards/controls. | Candidate discovery and regulator-recognized pain categories. | That cameras satisfy OSHA controls or establish compliance. |
| H-04 | [OSHA 29 CFR 1910.37](https://www.osha.gov/laws-regs/regulations/standardnumber/1910/1910.37): exit routes must remain free and unobstructed. | Blocked-egress observations have a precise operational condition. | Certification of an exit route from a camera image. |
| H-05 | [OSHA Forklift Loading Docks eTool](https://www.osha.gov/etools/powered-industrial-trucks/workplace/loading-docks): identifies dock-edge falls, wet/icy surfaces, pedestrians, obstacles, and safe distance from edges. | Dock-edge and interaction candidates address recognized hazards. | That one fixed camera observes all required dock conditions. |
| H-06 | [NIOSH ergonomics risk factors](https://www.cdc.gov/niosh/ergonomics/about/index.html): lifting/carrying, awkward posture, repetition, force, and duration contribute to WMSD risk. | Ergonomic observation is valuable but multi-factor. | A definitive unsafe-lift judgement from pose alone. |
| H-07 | [NIOSH Revised Lifting Equation](https://www.cdc.gov/niosh/ergonomics/about/rnle.html): lifting assessment uses weight, hand location, travel distance, asymmetry, frequency, duration, and coupling. | Explains why generic “bad lift” video labels are incomplete. | A camera-only lifting-risk score without those inputs. |

### 3.2 Competitor capability signals

| ID | First-party source | Capability categories publicly offered | Evidence treatment |
|---|---|---|---|
| C-01 | [Protex AI — warehouse safety](https://www.protex.ai/industries/ai-warehouse-safety) | PPE, restricted areas, blocked exits/routes, spills, material handling, ergonomic posture, forklift speed/turning/proximity. | Product-category signal only; performance/ROI claims unverified. |
| C-02 | [Protex AI and DHL](https://www.protex.ai/news/ai-powered-safety-solutions-dhl-partners-with-protex-ai-to-drive-safety-innovation-in-logistics) | Forklift speed, defined walkways, PPE, obstructed pathways, near-miss/non-compliance reporting. | Shows a logistics deployment narrative, not independently verified effectiveness. |
| C-03 | [Visionify — warehousing](https://www.visionify.ai/industries/warehousing) | Forklift/person near-miss, speed, vehicle operation/restricted zones, PPE, multi-scenario configuration per camera, alerts and analytics. | Capability/packaging inspiration only. |
| C-04 | [Intenseye — warehouses](https://www.intenseye.com/industry/warehouses) | Vehicle/pedestrian proximity, unsafe climbing, stacking, hard-hat use, blocked aisles, suspended-load zones, risky lifts/postures. | Capability breadth signal; self-reported outcomes excluded. |
| C-05 | [Voxel — warehouse injury use cases](https://www.voxelai.com/industry-insights/reduce-warehouse-injuries-with-ai) | Existing-camera industrial safety focused on warehouse injury risks. | Vendor-authored category context; numeric claims excluded. |
| C-06 | [viAct — warehouse](https://www.viact.ai/industry/warehouse-ai-safety-solution) | Proximity, walkway obstruction, posture, restricted areas, housekeeping, PPE, staging/inventory flow and storage utilization. | Broad capability signal; hardware/wearable claims are outside our fixed-camera scope. |
| C-07 | [inviol — AI safety walks](https://www.inviol.com/solution/ai-safety-walks) | Blocked fire exits, trip hazards, overhanging pallets, proximity, exclusion zones, PPE, loading zones, speed and ergonomic observations. | Useful candidate signal; not proof of accuracy or demand. |
| C-08 | [Surveily — warehousing](https://surveily.com/industries/warehousing) | Worker/vehicle near-miss, vehicle zones/restricted areas and clear vehicle pathways. | Confirms repeated safety packaging patterns. |
| C-09 | [DeepObserve — warehousing/logistics](https://www.deepobserve.ai/deepobserve-warehousing.html) | Dock utilization, loading/unloading, queue/wait, truck dwell, and pallet/carton counting in zones. | Operational-vision category signal; site proof remains required. |
| C-10 | [Pakket — warehouse intelligence](https://www.pakket.ai/) | Forklift utilization, pallet/staging dwell, congestion, dock flow, pallet counts and safety-zone overlap. | Operational-pain/product-positioning signal; performance claims excluded. |

Repeated offerings across unrelated vendors increase confidence that buyers
recognize the category. They do not prove feature quality, market size, or that
we should copy a competitor's wording, alerts, surveillance posture, or
technology.

## 4. Candidate scoring matrix

| ID | Candidate | V | O | M | D | R | C | E | S | K | P | Total | Disposition |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| P-01 | Person in configured restricted zone | 5 | 5 | 5 | 4 | 5 | 5 | 5 | 4 | 5 | 5 | 48 | `ADVANCE` |
| P-02 | Excessive dock vehicle dwell | 5 | 5 | 4 | 4 | 5 | 5 | 5 | 5 | 5 | 5 | 48 | `ADVANCE` |
| P-03 | Vehicle queue threshold | 4 | 5 | 4 | 4 | 5 | 4 | 5 | 5 | 5 | 5 | 46 | `ADVANCE` |
| P-04 | Personnel congestion threshold | 4 | 5 | 5 | 5 | 5 | 4 | 5 | 4 | 5 | 5 | 47 | `ADVANCE` |
| P-05 | Person–powered-vehicle proximity exposure | 5 | 4 | 3 | 4 | 5 | 3 | 4 | 3 | 5 | 5 | 41 | `ADVANCE` |
| P-06 | Pedestrian outside walkway during active vehicle traffic | 5 | 4 | 3 | 4 | 5 | 4 | 4 | 4 | 5 | 5 | 43 | `ADVANCE` |
| P-07 | Powered vehicle in restricted/pedestrian zone | 4 | 5 | 4 | 4 | 5 | 5 | 5 | 4 | 5 | 5 | 46 | `ADVANCE` |
| P-08 | Blocked emergency exit or confirmed egress zone | 5 | 4 | 3 | 3 | 5 | 5 | 4 | 4 | 5 | 5 | 43 | `ADVANCE` |
| P-09 | Obstruction in marked travel aisle/path | 4 | 3 | 2 | 3 | 5 | 4 | 3 | 4 | 5 | 5 | 38 | `HOLD` |
| P-10 | Required PPE missing in designated zone | 5 | 4 | 3 | 4 | 5 | 4 | 4 | 3 | 4 | 5 | 41 | `ADVANCE` |
| P-11 | Powered-vehicle speed or stop-line compliance | 5 | 3 | 3 | 3 | 5 | 3 | 4 | 3 | 5 | 5 | 39 | `HOLD` |
| P-12 | Unguarded open dock doorway | 5 | 4 | 3 | 3 | 4 | 4 | 4 | 3 | 4 | 5 | 39 | `ADVANCE` |
| P-13 | Person exposure near an open dock edge | 5 | 3 | 3 | 3 | 5 | 3 | 3 | 3 | 4 | 5 | 37 | `HOLD` |
| P-14 | Manual-lift/posture risk observation | 5 | 3 | 2 | 3 | 4 | 3 | 3 | 2 | 3 | 4 | 32 | `HOLD` |
| P-15 | Person beneath elevated/suspended load zone | 5 | 3 | 2 | 2 | 4 | 3 | 3 | 2 | 4 | 5 | 33 | `HOLD` |
| P-16 | Person climbing racking/pallets without access equipment | 4 | 4 | 3 | 3 | 4 | 4 | 4 | 3 | 4 | 5 | 38 | `HOLD` |
| P-17 | Spill/debris/trip-hazard observation | 4 | 2 | 2 | 2 | 4 | 4 | 2 | 3 | 4 | 5 | 32 | `HOLD` |
| P-18 | Unstable/overhanging pallet or storage observation | 4 | 3 | 2 | 2 | 4 | 3 | 3 | 3 | 4 | 5 | 33 | `HOLD` |
| P-19 | Pallet/staging-zone dwell beyond target | 5 | 5 | 3 | 3 | 5 | 5 | 5 | 5 | 5 | 5 | 46 | `ADVANCE` |
| P-20 | Dock-bay occupancy and idle-turnover gap | 5 | 5 | 4 | 4 | 5 | 5 | 5 | 5 | 5 | 5 | 48 | `ADVANCE` |
| P-21 | Pallet movement count versus expected shipment | 5 | 4 | 3 | 3 | 5 | 3 | 5 | 5 | 4 | 5 | 42 | `REFRAME` |
| P-22 | Powered vehicle parked/idle in prohibited zone | 4 | 5 | 3 | 3 | 5 | 5 | 5 | 5 | 5 | 5 | 45 | `ADVANCE` |
| P-23 | Smoke/flame-like visual observation | 5 | 3 | 2 | 3 | 3 | 4 | 3 | 1 | 4 | 5 | 33 | `HOLD` |
| P-24 | Handheld-phone use by a worker/operator | 2 | 2 | 2 | 2 | 2 | 3 | 2 | 1 | 4 | 4 | 24 | `REJECT` |
| P-25 | Individual picker productivity/idle-time score | 3 | 4 | 4 | 4 | 3 | 3 | 4 | 1 | 5 | 4 | 35 | `REJECT` |
| P-26 | “Unauthorized person” identified in an area | 3 | 2 | 2 | 2 | 2 | 2 | 2 | 1 | 3 | 4 | 23 | `REJECT` |

Totals compare the current definitions only. They do not imply percentage
confidence, accuracy, priority, cost, or readiness.

## 5. Candidate records

### P-01 — Person in configured restricted zone (`ADVANCE`)

- **Pain/user:** EHS or operations owner needs evidence when any person enters
  a camera-visible restricted area.
- **Observable result:** a `person` track occupies a confirmed polygon longer
  than the configured duration, optionally during an approved schedule.
- **Decision supported:** review access controls, layout, signage, timing, and
  recurring exposure by zone; do not identify or discipline a person.
- **Capability shape:** person boxes/tracks, polygon occupancy, duration,
  schedule, cooldown, evidence and coverage. The recorded core already supports
  this shape; live schedule support does not.
- **Risks:** occlusion, feet outside frame, temporary authorized work, wrong
  zone, non-optional current recorded schedule, and wording that implies
  authorization/identity.
- **Evidence:** founding candidate; C-01/C-03/C-04/C-06/C-07/C-08.

### P-02 — Excessive dock vehicle dwell (`ADVANCE`)

- **Pain/user:** dock/yard managers need to see when a visibly occupied bay
  exceeds a configured service or detention target.
- **Observable result:** a supported trailer/truck/vehicle remains in one dock
  polygon beyond the selected duration.
- **Decision supported:** investigate loading delay, scheduling, labor,
  equipment, or carrier process with video evidence.
- **Capability shape:** vehicle/trailer class, dock zone, presence/dwell,
  entry/exit timing, target and operational report. The current `truck`/`car`
  outputs are not yet proven for dock viewpoints or trailers.
- **Risks:** partial vehicle visibility, coupled trailers, bay occlusion, a
  stopped vehicle outside the true dock position, and implying causation for
  the delay.
- **Evidence:** founding candidate; C-09/C-10 and H-03/H-05.

### P-03 — Vehicle queue threshold (`ADVANCE`)

- **Pain/user:** yard or receiving owners need evidence that a defined queue
  has exceeded an operational capacity/response threshold.
- **Observable result:** the number of supported vehicle tracks inside a queue
  zone meets/exceeds a configured count for a configured duration.
- **Decision supported:** open capacity, change appointments/flow, or analyze
  recurring congestion.
- **Capability shape:** class grouping, per-frame distinct count, threshold,
  duration/hysteresis, queue zone and denominator/coverage reporting.
- **Risks:** track fragmentation/double count, vehicles spanning the zone,
  occlusion, overflow outside view, and confusing a visible queue with total
  facility demand.
- **Evidence:** founding candidate; C-09/C-10.

### P-04 — Personnel congestion threshold (`ADVANCE`)

- **Pain/user:** safety/operations owners need evidence of sustained crowding in
  a configured passage, workstation, muster, or staging area.
- **Observable result:** distinct visible person tracks in a zone exceed a
  configured count for a duration.
- **Decision supported:** adjust layout, breaks, staffing flow, or zone limits;
  never score individuals.
- **Capability shape:** count/hysteresis, person tracks, zone and duration. It
  shares the aggregate-count primitive with P-03.
- **Risks:** occlusion and density undercount, split tracks, camera perspective,
  normal short-lived gatherings, and misuse as worker surveillance.
- **Evidence:** founding candidate; C-06/C-10 operational congestion signals.

### P-05 — Person–powered-vehicle proximity exposure (`ADVANCE`)

- **Pain/user:** EHS teams need reviewable evidence of repeated close
  interactions between pedestrians and forklifts/industrial vehicles.
- **Observable result:** a visible person and supported powered-vehicle track
  enter a calibrated or conservatively image-defined interaction region for a
  duration.
- **Decision supported:** improve separation, barriers, routes, blind-corner
  controls, training, or camera placement.
- **Capability shape:** reliable forklift/vehicle class, two-entity relations,
  perspective-aware distance or overlap zones, synchronized tracks, severity
  tiers and separate event state.
- **Risks:** pixel distance is not physical distance; depth/occlusion and vehicle
  motion state matter. Call it “proximity exposure,” not collision prediction
  or near-miss certainty.
- **Evidence:** H-03; C-01/C-02/C-03/C-04/C-06/C-07/C-08.

### P-06 — Pedestrian outside walkway during active traffic (`ADVANCE`)

- **Pain/user:** EHS/warehouse managers need evidence that marked pedestrian
  routing and vehicle separation are failing.
- **Observable result:** a person is outside confirmed pedestrian polygons and
  within a monitored vehicle-traffic area while at least one supported powered
  vehicle is observed moving or has moved within a bounded configured
  recent-activity window. A schedule may enable or suppress evaluation, but it
  does not by itself prove active vehicle traffic.
- **Decision supported:** alter markings/barriers/routes or reinforce a
  confirmed procedure.
- **Capability shape:** positive/negative zone membership, person and vehicle
  presence, schedule/traffic-state configuration, exception handling.
- **Risks:** “outside every walkway” is unsafe if camera coverage is incomplete;
  temporary authorized reroutes must be configurable.
- **Evidence:** H-03; C-02/C-03/C-06.

### P-07 — Powered vehicle in restricted/pedestrian zone (`ADVANCE`)

- **Pain/user:** safety/operations owners need evidence when a powered vehicle
  enters a no-vehicle or pedestrian-only region.
- **Observable result:** a supported vehicle track occupies a confirmed
  restricted polygon beyond a debounce duration.
- **Decision supported:** review routing, barriers, markings and vehicle-zone
  design.
- **Capability shape:** same zone/duration primitive as P-01 with a vehicle
  entity; a warehouse-specific forklift class is likely required.
- **Risks:** ambiguous vehicle taxonomy and temporary authorized access.
- **Evidence:** C-01/C-03/C-06/C-08.

### P-08 — Blocked emergency exit or confirmed egress zone (`ADVANCE`)

- **Pain/user:** facility/EHS owners need continuous evidence when materials or
  equipment occupy a deliberately configured egress keep-clear area.
- **Observable result:** one or more supported obstruction classes or a learned
  changed-region/object occupies the confirmed keep-clear polygon for a
  duration.
- **Decision supported:** remove obstruction and analyze recurring location,
  shift and material-flow causes.
- **Capability shape:** persistent-object/scene-change detection, egress zone,
  duration, authorized temporary exception and regular normal-state sampling.
- **Risks:** open-world objects, shadows/doors, small protrusions, camera moved,
  and false “compliant” inference when the image is blocked. The product reports
  visible obstruction only; it does not certify an exit route.
- **Evidence:** H-03/H-04; C-01/C-02/C-06/C-07.

### P-09 — Obstruction in marked travel aisle/path (`HOLD`)

- **Pain/user:** operations/EHS owners need clear pedestrian and vehicle paths.
- **Observable result:** an object occupies a configured path polygon beyond a
  duration.
- **Why hold:** the workflow is distinct from emergency egress, but “any
  obstruction” is an open-world detection/scene-change problem and permitted
  staging varies by time. Advance only if P3-003 can define object-independent
  occupancy or an adequate class set without false-compliance claims.
- **Evidence:** H-03/H-05; C-01/C-02/C-04/C-06/C-07/C-08.

### P-10 — Required PPE missing in designated zone (`ADVANCE`)

- **Pain/user:** EHS owners need reviewable evidence that configured PPE rules
  are not visibly met in selected hazard zones.
- **Observable result:** a visible person in a confirmed zone lacks one
  configured, camera-observable PPE attribute for a duration.
- **Decision supported:** review PPE availability, signage, task design and
  coaching at an aggregate/site level.
- **Capability shape:** PPE item/attribute detection, association to a person,
  per-zone requirements, confidence/visibility abstention, evidence and sampled
  normals.
- **Risks:** occlusion, tiny objects, viewing angle, visually similar clothing,
  task exceptions and use for individual discipline. Each PPE type needs
  separate data/evaluation; “PPE compliant” is not one universal class.
- **Evidence:** H-03; C-01/C-02/C-03/C-04/C-06/C-07.

### P-11 — Powered-vehicle speed or stop-line compliance (`HOLD`)

- **Pain/user:** safety teams want evidence of speeding or failure to stop at
  high-risk intersections.
- **Observable result:** a supported vehicle crosses calibrated points/lines
  faster than a configured site limit or fails a defined stop-duration test.
- **Why hold:** useful and repeatedly sold, but physical speed requires
  calibration, stable camera/time, ground-plane mapping and explicit error
  tolerance. Stop-line logic requires line/direction/velocity primitives not
  yet implemented.
- **Evidence:** H-03/H-05; C-01/C-02/C-03/C-07/C-08.

### P-12 — Unguarded open dock doorway (`ADVANCE`)

- **Pain/user:** dock/EHS owners need evidence when an elevated open dock door
  is visibly missing the configured barrier/protection state while not actively
  serving a trailer.
- **Observable result:** the confirmed dock opening appears open, no docked
  trailer fills the opening, and the configured visible guard/barrier is absent
  for a duration.
- **Decision supported:** restore guard/door state and analyze recurring dock
  procedure failure.
- **Capability shape:** door/opening state, trailer presence, barrier state,
  multi-condition rule, exceptions for active authorized work, evidence.
- **Risks:** hidden restraint/protection, glare/backlighting and partial trailer
  views. Wording must remain “configured visible guard not observed,” not “dock
  unsafe” or compliant/noncompliant.
- **Evidence:** H-03/H-05.

### P-13 — Person exposure near an open dock edge (`HOLD`)

- **Pain/user:** EHS owners need evidence of pedestrians close to an exposed
  dock edge.
- **Observable result:** person bottom-center enters a calibrated hazard zone
  while the opening is visibly exposed.
- **Why hold:** high value, but requires reliable dock-state composition and
  perspective-aware distance. It should not advance before P-12's state can be
  evaluated and site controls are understood.
- **Evidence:** H-03/H-05; C-07 loading-zone signal.

### P-14 — Manual-lift/posture risk observation (`HOLD`)

- **Pain/user:** ergonomics/EHS teams need representative examples and exposure
  trends for awkward lifts/postures.
- **Observable result:** a configured task zone shows a visible pose pattern
  such as deep trunk bend/twist or overhead reach during a probable handling
  action.
- **Why hold:** fixed video cannot infer load weight, force, grip, repetition or
  individual capability. A future preset could surface “posture examples for
  ergonomist review,” but must not calculate a NIOSH risk/compliance conclusion
  from pose alone.
- **Evidence:** H-03/H-06/H-07; C-01/C-04/C-06/C-07.

### P-15 — Person beneath elevated/suspended load zone (`HOLD`)

- **Pain/user:** lift-zone owners need evidence of person/load overlap during
  overhead material movement.
- **Observable result:** a person track occupies a confirmed exclusion zone
  while a supported elevated/suspended load state is visible.
- **Why hold:** load/elevation/support state can be visually ambiguous and
  highly safety-critical. Advance only with a narrow task/camera definition and
  a detector/data path that abstains safely.
- **Evidence:** C-04/C-06.

### P-16 — Person climbing racking/pallets without access equipment (`HOLD`)

- **Pain/user:** EHS/operations teams need reviewable examples of unsafe access
  methods in picking/storage areas.
- **Observable result:** a person pose/trajectory intersects a confirmed rack or
  pallet climb region without configured access equipment visible.
- **Why hold:** behavior/pose, rack geometry, ladders and occlusion make it more
  complex than zone presence. The objective wording is viable but data and
  false-positive risk need evidence.
- **Evidence:** C-04/C-06.

### P-17 — Spill/debris/trip-hazard observation (`HOLD`)

- **Pain/user:** housekeeping/EHS owners need persistent floor-hazard examples
  between manual inspections.
- **Observable result:** a supported spill/debris appearance or material change
  persists inside a configured floor polygon.
- **Why hold:** appearance, floor reflection, shadows, debris size and camera
  resolution vary widely. “No event” cannot certify a clean floor.
- **Evidence:** H-03; C-01/C-06/C-07.

### P-18 — Unstable/overhanging pallet or storage observation (`HOLD`)

- **Pain/user:** storage/EHS owners need visible evidence of pallet overhang or
  unusual stack geometry.
- **Observable result:** a pallet/load contour exceeds a confirmed rack/staging
  boundary or matches a narrowly defined visible instability condition.
- **Why hold:** true stability depends on weight/support/depth not always
  visible. Overhang may be definable; “unstable” is too strong without a
  specific geometry rule.
- **Evidence:** H-03; C-04/C-07.

### P-19 — Pallet/staging-zone dwell beyond target (`ADVANCE`)

- **Pain/user:** floor/dock operations owners need evidence of material waiting
  too long in staging and blocking flow.
- **Observable result:** a supported pallet/load-unit track or persistent
  instance remains in a confirmed staging polygon beyond the configured target.
- **Decision supported:** adjust release timing, labor, putaway, layout or
  upstream/downstream process.
- **Capability shape:** pallet/load-unit detection/tracking, zone dwell,
  handoff/re-identification boundary, operational reports and exceptions.
- **Risks:** stacked/occluded pallets, track loss, permitted buffers and no WMS
  meaning. Report visible dwell, not inventory status or cause.
- **Evidence:** C-06/C-10.

### P-20 — Dock-bay occupancy and idle-turnover gap (`ADVANCE`)

- **Pain/user:** dock managers need a visible timeline of occupied, available,
  and idle-between-vehicle periods.
- **Observable result:** confirmed dock polygon transitions between supported
  occupied and unoccupied states; duration is reported per state.
- **Decision supported:** compare utilization, turnover gaps and recurring
  bottlenecks with evidence.
- **Capability shape:** state transitions, dwell, completed intervals,
  denominator/coverage, multi-bay reports and uncertainty.
- **Risks:** closed door/occlusion, trailer outside zone, maintenance periods,
  and equating visible occupancy with productive work.
- **Evidence:** C-09/C-10.

### P-21 — Pallet movement count versus expected shipment (`REFRAME`)

- **Pain/user:** dock/quality owners want evidence of quantity discrepancies
  before departure.
- **Original problem:** count pallet movements and compare with a manifest.
- **Reframe:** initial visual preset should count directional pallet/load-unit
  crossings with uncertainty and evidence. Manifest/BOL/WMS comparison is a
  later integration using customer system facts, not camera inference.
- **Capability shape:** line/direction crossing, track de-duplication,
  enter/exit count, confidence/uncertainty and later external expected-count
  input.
- **Risks:** occlusion, double count, partial pallets, returns and loading path
  outside view.
- **Evidence:** C-09/C-10.

### P-22 — Powered vehicle parked/idle in prohibited zone (`ADVANCE`)

- **Pain/user:** operations/EHS owners need evidence of vehicles blocking
  egress, travel, charging, dock or pedestrian areas.
- **Observable result:** a supported powered vehicle remains nearly stationary
  inside a confirmed no-parking/maximum-idle zone for a duration.
- **Decision supported:** change parking/charging layout, route policy or
  dispatch process.
- **Capability shape:** vehicle class, zone presence, motion/idle state,
  duration, schedules/exceptions and evidence.
- **Risks:** intentional work/charging, temporary stops and inability to infer
  engine state. Call it visible stationary dwell, not “engine idling.”
- **Evidence:** C-03/C-06 and operational parking-duration signal in competitor
  research.

### P-23 — Smoke/flame-like visual observation (`HOLD`)

- **Pain/user:** facility teams value rapid review of visible smoke/flame-like
  conditions.
- **Observable result:** a specialized detector emits a smoke/flame-like visual
  candidate for human review.
- **Why hold:** severe false-negative consequences and certified alarm-system
  boundaries make it inappropriate as an initial safety preset. It could later
  supplement—not replace—approved fire systems with explicit non-life-safety
  wording and independent model/data evidence.
- **Evidence:** H-03 and competitor fire/smoke category signals.

### P-24 — Handheld-phone use (`REJECT`)

- **Reason:** small-object/hand association is view-sensitive, context and
  permitted use are hard to observe, and the feature strongly invites
  individual behavioral surveillance. It adds little reusable initial
  capability relative to higher-value hazards.
- **Reconsider only if:** a customer-validated safety workflow provides narrow
  zone/task meaning, worker/privacy governance, suitable data, and aggregate
  coaching rather than discipline.

### P-25 — Individual picker productivity/idle-time score (`REJECT`)

- **Reason:** explicitly conflicts with the approved prohibition on individual
  employee productivity scoring. Video cannot see task assignment, system
  delay, quality, accessibility, or legitimate reasons for waiting.
- **Allowed alternative:** aggregate zone/process dwell and congestion such as
  P-19/P-20, with coverage denominators and no individual identity.

### P-26 — “Unauthorized person” identified in an area (`REJECT`)

- **Reason:** authorization/identity is hidden unless separately supplied, and
  facial/re-identification use is prohibited. It duplicates P-01 once safely
  reframed to “any visible person in a configured restricted zone.”

### 5.1 Comparable candidate risk ledger

The detailed records above remain authoritative. This compact ledger makes the
four required risk types explicit for every candidate. “Not observable” means
the camera cannot support a conclusion in that condition; it is not a negative
result.

| ID | Typical false positive | Typical false negative | Not observable when | Primary misuse boundary |
|---|---|---|---|---|
| P-01 | authorized work appears as restricted entry | occluded or truncated person | zone/person feet are outside usable view | no identity or authorization conclusion |
| P-02 | nearby stopped vehicle appears docked | trailer is hidden/partially framed | dock position is not visible | no cause or detention-fee conclusion |
| P-03 | fragmented tracks inflate count | occlusion hides queued vehicles | queue extends outside view | no total-demand/capacity claim |
| P-04 | track splits inflate crowd count | dense occlusion undercounts people | zone is blocked or too distant | no individual productivity judgement |
| P-05 | image-plane overlap exaggerates closeness | depth/occlusion hides exposure | ground relation cannot be calibrated | no collision prediction or “near miss” certainty |
| P-06 | authorized reroute appears outside walkway | person/vehicle presence is missed | relevant route/traffic is outside view | no intent or rule-compliance conclusion |
| P-07 | permitted temporary access appears prohibited | vehicle class/zone occupancy is missed | vehicle or polygon is occluded | no operator identity/discipline |
| P-08 | shadow/door state appears as an object | unsupported/small obstruction is missed | egress area is blocked from view | no exit-route or OSHA compliance certification |
| P-09 | permitted staging appears as obstruction | open-world object is unsupported | path surface is not visible | no clear-path certification |
| P-10 | occluded PPE appears absent | tiny/hidden PPE is missed | required body/item region is not visible | no universal PPE-compliance or discipline claim |
| P-11 | perspective/timestamp error inflates speed | low cadence/occlusion hides movement | ground plane or stop line is uncalibrated | no enforcement-grade speed finding |
| P-12 | glare/partial trailer view implies open exposure | guard/barrier is hidden | opening and protection state are not jointly visible | no dock-safety certification |
| P-13 | perspective makes person appear near edge | person/open-edge state is missed | calibrated edge relation is unavailable | no fall prediction |
| P-14 | benign pose resembles risky handling | brief/occluded posture is missed | load/task/required body joints are not visible | no ergonomic/NIOSH risk score or diagnosis |
| P-15 | unrelated elevated object appears as load | load/person relation is hidden | elevation/support state is ambiguous | no overhead-lift safety certification |
| P-16 | normal step/reach resembles climbing | rack/body/access equipment is hidden | task geometry is not visible | no intent or misconduct judgement |
| P-17 | reflection/shadow resembles spill | small/transparent hazard is missed | floor resolution/lighting is inadequate | no clean-floor certification |
| P-18 | benign overhang/angle appears unstable | depth hides hazardous geometry | support, depth, or contour is unavailable | no structural stability conclusion |
| P-19 | track loss restarts/extends dwell | occlusion loses a pallet interval | staging area or handoff is outside view | no inventory status or delay-cause claim |
| P-20 | nearby vehicle appears to occupy a bay | door/occlusion hides occupancy | dock state is not visible | no productive-utilization conclusion |
| P-21 | split/reversed tracks double count | occlusion or alternate path misses movement | all valid crossings are not in view | no shipment reconciliation without system facts |
| P-22 | legitimate work stop appears prohibited | vehicle motion/track is lost | complete zone and vehicle are unavailable | no engine-idling or operator-fault claim |
| P-23 | steam/dust/light resembles smoke/flame | subtle/occluded condition is missed | image/lighting cannot support classification | never replace or weaken certified fire systems |
| P-24 | held object resembles a phone | small/hidden phone is missed | hands/object/context are not resolvable | no individual behavior surveillance |
| P-25 | legitimate delay appears idle | off-camera work is omitted | assignments/system state are not visible | prohibited individual productivity scoring |
| P-26 | any person is labelled unauthorized | authorized state is unavailable | identity/authorization source is absent | prohibited identity/re-identification inference |

## 6. Portfolio analysis

### 6.1 Advanced set by reusable capability

| Capability family | Advanced candidates | Why it matters |
|---|---|---|
| Single-entity polygon presence/dwell | P-01, P-02, P-07, P-22 | Extends proven current semantics to new entity packages and operational wording. |
| Aggregate count/hysteresis | P-03, P-04 | One reusable count primitive serves vehicle and person workflows. |
| Multi-entity/conditional zones | P-05, P-06, P-12 | Builds reusable relations and multi-condition rules rather than one-off templates. |
| Attribute association | P-10 | Introduces per-person visible attributes with abstention and zone-specific requirements. |
| Persistent object/state | P-08, P-12, P-19, P-20 | Supports housekeeping/egress plus dock/staging operational state and dwell. |
| Operational intervals/reporting | P-02, P-19, P-20, P-22 | Produces observable time-based value without guessing financial impact or cause. |

P-12 appears in two families because it requires both visible state and
multi-condition semantics. This is desirable shared-capability pressure, not a
reason to create a template-specific branch.

### 6.2 What competitor research suggests

- Vehicle/pedestrian proximity, restricted/operation zones, PPE, speed, blocked
  paths and ergonomics are common industrial-safety packages.
- Multi-scenario selection per camera is already a visible buyer expectation,
  supporting the approved Phase 5 multi-rule direction.
- Competitors frequently bundle alerts and automated intervention. Our initial
  differentiation should be trustworthy evidence, explicit coverage gaps,
  immutable rule/configuration provenance, and human-reviewed shadow metrics—not
  premature real-time action.
- Operational vendors emphasize dock dwell/utilization, queue, staging dwell,
  congestion and pallet counting. These may create clearer measurable value
  than a catalogue made entirely of safety candidates.
- Several competitor pages use broad terms such as “near miss,” “unsafe
  behavior,” “compliance,” or “root cause.” Our preset language should be more
  objective and narrower unless the underlying state is truly measured.

### 6.3 Deliberate exclusions and non-duplication

- P-01 and P-07 share the same zone primitive but are distinct workflows and
  entity/model packages (person exclusion versus vehicle route control).
- P-08 and P-09 are distinct because emergency egress has a specific critical
  keep-clear owner while a general travel aisle is an operational/housekeeping
  workflow. P-09 remains held so the catalogue does not count a superficial
  duplicate.
- P-02 measures one vehicle's dock dwell; P-20 measures bay-state intervals and
  utilization. They may later share implementation but support different
  operational decisions.
- P-03 and P-04 deliberately reuse count semantics but have different entities,
  owners, risks and configuration. P3-003 must prove they remain product-distinct.
- Phone use, individual productivity and identity-based authorization are not
  advanced merely because competitors may offer analogous behavior/security
  features.

## 7. Recommendation to P3-003 and D3-001

P3-003 should fully map:

- all thirteen `ADVANCE` candidates;
- P-09, P-11, P-14, P-18 and P-21 as material holds/reframe because their
  reusable capability decisions could change the final portfolio; and
- hard exclusion boundaries from P-23 through P-26 where capability wording
  could otherwise drift into certification, surveillance or identity.

P3-003 should not assume that all advanced candidates use one box detector.
PPE association, open-world obstruction, trailer/door/barrier state,
person–vehicle geometry and pallet tracking may require different output tasks
or model packages. The current unpinned tracking backend and missing actual
weight-to-model-reference binding from C3-001/C3-002 remain constraints.

P3-002 made **no exact-ten decision**. After the capability, model, data, and
evaluation evidence was completed, P3-007 approved the disposition in §7.1.

### 7.1 Later P3-007 disposition

The founder approved the following exact ten on 2026-08-31:

1. P-01 person in a configured restricted zone;
2. P-03 vehicle queue threshold;
3. P-04 personnel congestion threshold;
4. P-05 person–powered-vehicle proximity exposure;
5. P-06 pedestrian/vehicle route-separation breach;
6. P-07 powered vehicle in a restricted or pedestrian zone;
7. P-08 blocked emergency exit or configured egress zone;
8. P-10 required visible PPE missing in a designated zone;
9. P-19 pallet/staging-zone dwell beyond target; and
10. P-22 powered vehicle stationary in a prohibited zone.

P-02, P-20, P-12, and P-21 are approved alternates. P-06's product name
replaces the research shorthand “pedestrian outside walkway” and requires
paired pedestrian/vehicle areas plus active vehicle traffic. P-08 remains a
narrow visible-obstruction observation and makes no clearance or compliance
claim. The capability matrix and decision register are the authorities for
these approved meanings.

## 8. Ticket acceptance

- Twenty-six candidates exceed the required genuine longlist of fifteen.
- Every candidate was assessed with the same ten dimensions.
- Source-backed pain/capability facts are separated from vendor claims and
  product hypotheses.
- Closely related candidates are distinguished by workflow and decision, with
  a general-aisle candidate held to avoid filler.
- Prohibited identity/productivity uses and high-consequence certification
  language are rejected or held.
- No competitor was contacted; no account, private material, accepted term,
  dataset/model download, purchase, implementation, deployment, or product
  performance claim occurred.
- The exact ten were not chosen by P3-002; the later P3-007 disposition is
  recorded in §7.1.
