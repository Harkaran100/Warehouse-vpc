# Product & Procedure Specification

**Product:** Warehouse Visual Procedure Compiler
**Version:** 0.2
**Date:** 2026-07-30
**Status:** Founding requirements + semantic baseline (consolidated)
**Initial release:** Warehouse Launch Release

## 1. Purpose

This document defines (a) the functional and non-functional requirements for the first warehouse product and (b) the canonical Visual Procedure Definition (VPD) semantics that both presets and custom requests compile into. It defines required behaviour and measurable outcomes without selecting a system architecture, programming language, database, model provider, or deployment topology.

## 2. Requirement language

- **MUST** — mandatory for the identified release.
- **MUST NOT** — prohibited.
- **SHOULD** — expected unless a documented exception is approved.
- **MAY** — permitted but not required.

Every implementation plan must cite the requirement identifiers it satisfies.

## 3. Release objective

The Warehouse Launch Release must allow a qualified customer to define, validate, and monitor a fixed-camera warehouse procedure and receive evidence-backed events and operational reports. It is successful only when: a preset and a custom request compile into the same VPD; the customer can configure that VPD for a location; shadow mode can measure reliability using event reviews and sampled normal periods; a validated procedure can activate without changing its semantics; events include the triggered rule and evidence; reports separate observed facts, calculated metrics, and customer-configured estimates; and a validated template can be deployed at a second facility without template-specific code.

## 4. Launch scope

### 4.1 Launch templates (first production scope — exactly fourteen)

Templates are grouped into three categories: safety-observable monitoring, compliance and procedure verification, and efficiency and throughput.

| ID | Template | Category | Minimum monitored result |
|---|---|---|---|
| W-SAF-001 | Person without hard hat in PPE zone | Safety | Presence of a person entity without a detected hard-hat attribute in a configured PPE-required zone above the minimum duration threshold |
| W-SAF-002 | Person without hi-vis vest in vehicle area | Safety | Presence of a person entity without a detected hi-vis vest attribute in a configured vehicle-active zone above the minimum duration threshold |
| W-SAF-003 | Forklift near-miss | Safety | RELATION(forklift, NEAR, person) within configured proximity threshold while forklift is MOVING, above minimum co-presence duration |
| W-SAF-004 | Person in forklift travel aisle | Safety | PRESENT(person, forklift_aisle_zone) during SCHEDULE_ACTIVE(forklift_hours) above the configured minimum duration |
| W-SAF-005 | Person in path of reversing forklift | Safety | DIRECTION(forklift, reversing_toward, person_or_approach_zone) while forklift is MOVING, above minimum detection duration |
| W-SAF-006 | Person motionless on floor | Safety | STATIONARY(person, zone) FOR at_least the configured minimum duration |
| W-SAF-007 | Fire or smoke visible in monitored zone | Safety | Presence of smoke or flame visual signatures detected by a fire/smoke classification model above confidence threshold and minimum duration |
| W-SAF-008 | Emergency equipment obstructed | Safety | Continuous occupancy of a configured emergency-equipment zone by a non-equipment entity above the configured coverage condition and duration threshold |
| W-PRO-001 | Inbound receiving procedure | Compliance | Completion, missed step, late step, out-of-order step, uncertain result |
| W-DOC-003 | Dock door open duration | Compliance | Continuous open-state duration and threshold violation |
| W-FLO-002 | Zone blockage | Compliance | Continuous occupancy of a configured zone by a prohibited/obstructing entity |
| W-DOC-001 | Vehicle dock turnaround | Efficiency | Arrival, unloading start, unloading end, dock available, and stage durations |
| W-DOC-002 | Unloading start delay | Efficiency | Time between configured arrival state and unloading-start state |
| W-FLO-001 | Pallet staging dwell | Efficiency | Time a configured pallet/goods unit remains within the staging zone |

Implementation MAY begin with any single template, but the launch release is incomplete until all fourteen satisfy their acceptance tests (Section 9).

### 4.2 Roadmap templates (not build commitments)

The catalogue names the following additional templates for packaging intent only. They MUST NOT be implemented unless a recorded decision promotes them with acceptance criteria.

Safety: W-SAF-R-001 emergency exit / fire lane obstruction; W-SAF-R-002 person in active vehicle zone (general); W-SAF-R-003 restricted zone entry; W-SAF-R-004 person not using designated pedestrian walkway; W-SAF-R-005 person climbing on racking; W-SAF-R-006 overcrowding at dock during vehicle movement; W-SAF-R-007 person entering dock pit or fall-hazard zone.

Compliance and efficiency: W-DOC-004 dock available but unused; W-DOC-005 vehicle queue threshold; W-DOC-006 loading completion delay; W-FLO-003 wrong-zone placement; W-FLO-004 one-way movement violation; W-FLO-005 cross-dock transfer duration; W-INV-001 visible inventory below threshold; W-INV-002 empty location not replenished; W-PRO-002 visible damage inspection; W-PRO-003 shift handoff; W-PRO-004 outbound loading; W-PRO-005 cycle-count procedure; W-PRO-006 end-of-shift dock closing; W-EQP-001 equipment visibly inactive.

### 4.3 Supported video scope

The launch release MUST support: recorded video for development/evaluation; authorized fixed IP camera feeds using RTSP and H.264; one or more fixed views of a workflow; up to six active cameras in a pilot facility. It does not require mobile, body-worn, drone, or proprietary cameras; audio interpretation; person re-identification; or identity recognition.

## 5. Users and permissions

| Role | Minimum permissions |
|---|---|
| Organization Administrator | Manage organization, facilities, users, retention, integrations |
| Site Administrator | Manage site cameras, zones, templates, activation |
| Procedure Owner | Create, edit, confirm, pause, version assigned procedures |
| Event Reviewer | Review events and sampled normal periods; submit corrections |
| Report Viewer | View reports and evidence permitted by access policy |

A single user MAY hold multiple roles.

## 6. Functional requirements

### 6.1 Facility and camera setup
- **FR-001:** MUST allow an Org Administrator to create an organization and at least one facility.
- **FR-002:** MUST allow a Site Administrator to register a fixed camera or recorded-video source.
- **FR-003:** MUST test whether an authorized source is reachable and decodable.
- **FR-004:** MUST record camera identity, facility, time zone, frame dimensions, schedule, and status.
- **FR-005:** MUST allow named polygonal or rectangular zones on a camera view.
- **FR-006:** MUST allow identifying a local entity by selection, naming, or confirmed examples.
- **FR-007:** MUST identify a setup-blocking condition when the required state is not visible from the camera.
- **FR-008:** MUST keep camera-specific configuration separate from the reusable template.

### 6.2 Preset procedure creation
- **FR-009:** MUST display the fourteen launch templates grouped by category (safety, compliance, efficiency) with a plain-language statement of what each monitors.
- **FR-010:** Each template MUST declare required entities, zones, timings, exceptions, evidence, and report fields.
- **FR-011:** MUST ask the template's required configuration questions before generating a VPD.
- **FR-012:** MUST permit replacing a default threshold with an explicit customer value.
- **FR-013:** MUST NOT activate a template containing an unresolved required field.
- **FR-014:** MUST compile a configured preset into the canonical VPD.

### 6.3 Custom-request creation

> Sequencing note: custom-request (prompt-to-rule) compilation is a planned next stage. The initial build focuses on preset templates (Section 6.2). These requirements remain specified so both entry paths compile into the same VPD.

- **FR-015:** MUST accept a natural-language warehouse event or procedure request.
- **FR-016:** MUST classify a request as `ACCEPTED`, `ACCEPTED_WITH_WARNING`, `CLARIFICATION_REQUIRED`, `REJECTED`, or `HUMAN_VERIFICATION_REQUIRED`.
- **FR-017:** MUST test whether the requested result is observable from fixed-camera video.
- **FR-018:** MUST test whether the result is objective enough to express using supported primitives.
- **FR-019:** MUST identify missing information (entity, zone, state, timing, sequence, completion, exception, evidence, action).
- **FR-020:** MUST ask no more than three clarification questions in one interaction.
- **FR-021:** Each clarification question MUST state why the answer changes the rule or its reliability.
- **FR-022:** When partially observable, MUST identify the unsupported conclusion and offer at least one objective alternative when one exists.
- **FR-023:** MUST reject requests requiring unsupported inference of intent, emotion, honesty, identity, personal characteristics, or individual productivity.
- **FR-024:** MUST reject requests for automatic disciplinary action or safety-critical control.
- **FR-025:** MUST preserve the original user request with the generated definition.
- **FR-026:** MUST show every material clarification or transformation made during compilation.
- **FR-027:** MUST compile an accepted custom request into the same canonical VPD used by presets.

### 6.4 Procedure preview and confirmation
- **FR-028:** MUST render every generated definition as a plain-language rule preview.
- **FR-029:** The preview MUST show trigger, entities, zones, required states/steps, timing, exceptions, completion, violation, evidence, action, confidence policy, and reporting fields.
- **FR-030:** The Procedure Owner MUST be able to edit supported fields before confirmation.
- **FR-031:** MUST identify a change that makes a valid definition incomplete or unsupported.
- **FR-032:** MUST require explicit Procedure Owner confirmation before shadow mode.
- **FR-033:** MUST create an immutable version when a confirmed procedure changes.
- **FR-034:** MUST preserve the procedure version used for every event.

### 6.5 Demonstration and examples
- **FR-035:** MUST allow labelling a clip as correct, incorrect, valid exception, uncertain, or irrelevant.
- **FR-036:** MUST associate each example with the relevant procedure version, camera, and facility.
- **FR-037:** MUST allow identifying the visible start and end of a step within a clip.
- **FR-038:** SHOULD propose candidate steps from demonstrations but MUST require user confirmation before modifying the procedure.
- **FR-039:** Demonstration data MUST NOT silently override an explicit customer rule.

### 6.6 Procedure execution
- **FR-040:** MUST evaluate supported entities, zones, states, counts, relationships, durations, sequences, deadlines, exceptions, completion conditions, and violations.
- **FR-041:** MUST maintain procedure state across time rather than evaluate each frame independently.
- **FR-042:** MUST identify current state, last confirmed transition, pending expected transition, and timeout.
- **FR-043:** MUST represent uncertainty without forcing a pass or violation.
- **FR-044:** MUST produce `COMPLETED`, `VIOLATED`, `UNCERTAIN`, `NOT_OBSERVABLE`, or `CANCELLED_BY_EXCEPTION` as terminal outcomes.
- **FR-045:** MUST preserve timestamps for each confirmed or uncertain transition.
- **FR-046:** MUST apply schedule and declared exceptions before producing an actionable event.
- **FR-047:** MUST NOT claim a cause not encoded in the procedure and supported by evidence.

### 6.7 Shadow mode
- **FR-048:** Every new camera-procedure pair MUST begin in `SHADOW`.
- **FR-049:** Shadow mode MUST create candidate events without sending alerts or triggering external actions.
- **FR-050:** MUST present candidate positive events for review.
- **FR-051:** The review queue MUST contain only fired candidate events. Random normal-period sampling is deferred to Milestone 2 (Layer 8 reporting); `MISSED_EVENT` labelling is not supported in v1 shadow mode.
- **FR-052:** Review items MUST use a two-step label flow. The primary label MUST be `CORRECT` or `INCORRECT`. If `INCORRECT` is selected, the reviewer MUST choose exactly one cause: `WRONG_BOUNDARY`, `VALID_EXCEPTION`, `NOT_OBSERVABLE`, or `MODEL_ERROR`. Cause labels MUST NOT appear in the primary step.
- **FR-053:** The reviewer MUST be able to add a free-text note when submitting any label. Cause selection (`WRONG_BOUNDARY`, `VALID_EXCEPTION`, `NOT_OBSERVABLE`, `MODEL_ERROR`) takes the place of field-level corrections in v1; per-field correction (start/end time, step, entity, zone) is deferred to Milestone 2.
- **FR-054:** MUST report reviewed sample size, precision, estimated recall, false actionable alert rate, boundary error, and unresolved count.
- **FR-055:** MUST prevent `ACTIVE` status until the Procedure Owner approves activation.
- **FR-056:** MUST recommend `SHADOW`, `REPORTING_ONLY`, or `ACTIVE` based on activation thresholds.
- **FR-057:** MUST NOT lower an activation threshold without recording a new version and receiving approval.
- **FR-058a:** Efficiency templates (W-DOC-001, W-DOC-002, W-FLO-001) MAY enter `REPORTING_ONLY` mode immediately upon Procedure Owner confirmation, providing dashboard metrics before shadow validation completes. Real-time alerts for efficiency templates MUST still require shadow completion and activation approval.
- **FR-058b:** Safety templates (W-SAF-001, W-SAF-002, W-SAF-003, W-SAF-004, W-SAF-005, W-SAF-006, W-SAF-007, W-SAF-008) and compliance templates (W-PRO-001, W-DOC-003, W-FLO-002) MUST complete shadow mode and receive Procedure Owner activation approval before any live alerts are sent.

### 6.8 Location adaptation and correction hierarchy
- **FR-059:** MUST maintain a location profile (zones, camera config, local references, schedules, thresholds, exceptions, reference examples, adaptation version).
- **FR-060:** A correction MUST be assigned to one or more causes: zone, entity, state, threshold, exception, procedure logic, camera visibility, model error, or unknown.
- **FR-061:** MUST preserve whether an adaptation applies to one camera, facility, customer, template, or the shared product.
- **FR-062:** MUST validate an adaptation before applying it to active monitoring.
- **FR-063:** MUST NOT initiate a full per-location foundation-model fine-tune by default.
- **FR-064:** MAY create a lightweight local classifier/adapter only when labelled-data, evaluation, rollback, and cost requirements are defined.
- **FR-065:** MUST return a procedure to `NEEDS_REVALIDATION` when a camera moves, the procedure changes, or performance falls below the active threshold.
- **FR-066:** When shadow review reveals false positives or missed events, corrections MUST follow this required sequence before any model change is considered:
  1. **Configuration correction** — adjust zone boundaries, duration thresholds, confidence thresholds, or declared exceptions. The reviewer labels the clip with a cause (`WRONG_BOUNDARY`, `THRESHOLD_TOO_LOW`, `VALID_EXCEPTION`, etc.) and the system updates the location profile. Takes effect immediately, no model change required.
  2. **Confidence threshold calibration** — after sufficient reviewed examples exist, calibrate the per-camera activation threshold using the observed precision/recall curve for that camera-procedure pair.
  3. **Lightweight local adapter** — only after configuration correction and threshold calibration are exhausted and the site has accumulated sufficient labelled examples (minimum defined before implementation). Requires labelled-data, evaluation, rollback, and cost criteria to be met.
  4. **Shared model update** — only using opted-in customer data, only after multiple sites have exhausted configuration-level fixes, and only after data-rights requirements are satisfied.
- **FR-067:** The review UI MUST present configuration correction as the first and default action when a reviewer labels a false positive.

### 6.9 Reference example library
- **FR-068:** Every reviewed clip MUST be stored as a labelled example associated with its template ID, camera ID, facility ID, procedure version, reviewer, and review timestamp.
- **FR-069:** The system MUST support labels: `CORRECT`, `INCORRECT`, `VALID_EXCEPTION`, `WRONG_BOUNDARY`, `UNCERTAIN`, `MISSED_EVENT`, and `IRRELEVANT`.
- **FR-070:** Labelled examples MUST be used for confidence threshold calibration at the camera-procedure pair level.
- **FR-071:** Labelled examples from opted-in customers MAY be used for lightweight adapter training or shared model improvement, subject to training consent requirements (Section 6.13).
- **FR-072:** The reference library MUST record which examples were used in each training run and make this log visible to the contributing customer.
- **FR-073:** MUST support deletion of a customer's contributed examples from the reference library upon customer request or opt-out.

### 6.10 Events and evidence
- **FR-074:** Every event MUST contain organization, facility, camera, procedure id, version, event type, outcome, timestamps, confidence, and lifecycle status.
- **FR-075:** Every actionable event MUST identify the exact trigger, step, transition, deadline, exception evaluation, or violation condition that produced it.
- **FR-076:** Every actionable event MUST include the configured evidence frame or clip.
- **FR-077:** Evidence MUST include the configured pre- and post-event window when source video is available.
- **FR-078:** The user MUST be able to open the event, review evidence, and submit a correction.
- **FR-079:** Correcting an event MUST NOT erase the original system result.
- **FR-080:** MUST preserve original result, human correction, reviewer, correction time, and resulting adaptation decision.
- **FR-081:** MUST support an `UNCERTAIN_REVIEW` queue separate from actionable violations.

### 6.11 Actions and integrations
- **FR-082:** A Procedure Owner MUST be able to configure no action, dashboard-only event, email, webhook, or supported messaging notification.
- **FR-083:** Shadow mode MUST suppress all operational actions except validation-review requests.
- **FR-084:** `REPORTING_ONLY` procedures MUST suppress real-time operational alerts.
- **FR-085:** MUST record action attempt, destination category, time, status, and related event.
- **FR-086:** MUST allow disabling actions without deleting the procedure.
- **FR-087:** MUST NOT initiate automatic discipline or safety-critical machine control.

### 6.12 Reporting
- **FR-088:** MUST provide event frequency, procedure count, completion rate, violation rate, uncertain rate, and duration distributions.
- **FR-089:** Reports MUST support grouping by facility, camera, zone, procedure, shift, day, week, and configured period.
- **FR-090:** Reports MUST distinguish `OBSERVED`, `CALCULATED`, and `ESTIMATED` statements.
- **FR-091:** Every calculated metric MUST identify its source observations and formula.
- **FR-092:** Every estimated metric MUST identify each customer input, unit, value, effective date, and owner.
- **FR-093:** MUST NOT present an estimated impact as audited savings.
- **FR-094:** MUST allow configuring a target duration and a cost per excess minute/hour.
- **FR-095:** MUST calculate total excess time and estimated impact using the customer configuration.
- **FR-096:** MUST compare a procedure across periods only when definition and measurement basis are compatible.
- **FR-097:** MUST identify a procedure-version change in a trend report.
- **FR-098:** A weekly report MUST list the highest-frequency violation, largest total delay, largest uncertainty source, and change from the previous comparable period.

### 6.13 Training consent
- **FR-099:** The default for every customer MUST be that their clips and labelled examples are NEVER used for any model training purpose.
- **FR-100:** Training data use MUST require explicit opt-in by an Organization Administrator. Opt-in MUST be a conscious, separate action — not a default or a buried setting.
- **FR-101:** The opt-in consent screen MUST state: what data is used (reviewed labelled clips only), that footage is never shared with other customers, that the customer benefits from shared model improvements, and that they may withdraw at any time.
- **FR-102:** Withdrawal of consent MUST trigger deletion of the customer's contributed examples from the training pipeline and any training sets they appear in.
- **FR-103:** MUST NOT include clips from opted-out customers in any training job.
- **FR-104:** MUST provide each opted-in customer a log showing which of their clips were used and in which training run.

### 6.14 Multi-location, administration, and audit
- **FR-105 – FR-109 (multi-location):** A confirmed reusable template MUST be deployable to another camera/facility; the new deployment MUST require local zones, objects, schedules, thresholds, exceptions, and evidence validation, and MUST enter shadow mode independently; template and local configuration MUST remain separate versioned objects; cross-location reports MUST compare only compatible definitions and identify material configuration differences.
- **FR-110 – FR-114 (admin/audit):** MUST preserve an audit record for procedure creation, confirmation, activation, pause, version change, correction, threshold change, action change, and retention change; MUST allow an authorized administrator to pause a camera/procedure/facility/action without deleting events or history; MUST display camera/procedure/action health; MUST flag reports containing incomplete camera coverage or processing gaps.

## 7. Non-functional requirements

**7.1 Reliability and evaluation.** NFR-001: an `ACTIVE` pair MUST show ≥95% precision on the evaluation set. NFR-002: ≥90% estimated recall using labelled events and random normal-period audits. NFR-003: no more than one false actionable alert in seven consecutive operating days during activation. NFR-004: required boundary timestamps MUST have mean absolute error ≤30s for activation. NFR-005: 100% of actionable events MUST include version, triggered rule, timestamps, and required available evidence. NFR-006: metrics MUST be calculated separately per camera-procedure pair. NFR-007: MUST NOT combine unreviewed events with reviewed ground truth when reporting precision/recall.

**7.2 Latency.** NFR-008: a real-time event SHOULD be created within 60s of its condition becoming final. NFR-009: a facility/90-day report query SHOULD return within 10s at launch scale. NFR-010: a correction SHOULD be acknowledged within 2s excluding media transfer.

**7.3 Availability and recovery.** NFR-011: SHOULD achieve 99.5% monthly availability excluding authorized outages/maintenance. NFR-012: camera disconnection MUST be visible within 5 minutes. NFR-013: MUST resume monitoring after interruption without changing the definition. NFR-014: MUST mark coverage gaps so reports don't treat unobserved time as normal.

**7.4 Scale.** NFR-015: pilot MUST support six concurrent active cameras at one facility. NFR-016: first production SHOULD support twenty-five concurrent active cameras at one facility. NFR-017: SHOULD support ten facilities under one organization. NFR-018: execution cost MUST be measurable by customer, facility, camera, procedure, and stage.

**7.5 Explainability and audit.** NFR-019: a reviewer MUST determine why an event exists without reading model logs or source code. NFR-020: every output MUST be traceable to a procedure version and location-profile version. NFR-021: a definition/threshold change MUST NOT alter previously stored event semantics. NFR-022: human corrections and system results MUST remain distinguishable.

**7.6 Security and data handling (minimum controls before production use).** NFR-023: all access MUST require authentication. NFR-024: authorization MUST enforce organization and facility boundaries. NFR-025: video and metadata MUST be encrypted in transit and at rest. NFR-026: administrative and evidence access MUST be audit logged. NFR-027: default configuration MUST retain event clips rather than continuous raw video. NFR-028: default event-clip retention MUST be 30 days unless configured otherwise. NFR-029: default event-metadata retention MUST be 12 months unless configured otherwise. NFR-030: MUST NOT perform facial recognition in the launch release. NFR-031: MUST support deletion per retention policy.

**7.7 Compatibility and maintainability.** NFR-032: preset and custom procedures MUST use the same canonical format and execution semantics. NFR-033: a template-specific code fork MUST NOT be required to deploy the same template at a second facility. NFR-034: definitions MUST be versioned independently from model, infrastructure, and UI releases. NFR-035: replacing a model component MUST NOT require rewriting confirmed definitions. NFR-036: a new template MUST declare which existing primitives it uses and MUST NOT introduce a hidden primitive.

**7.8 Cost.** NFR-037: processing, verification, and evidence-storage cost MUST be observable per active camera. NFR-038: at maturity, direct processing and evidence-storage cost SHOULD remain below 20% of deployment recurring revenue. NFR-039: SHOULD avoid running the highest-cost verification continuously when a lower-cost stage can safely reduce the evaluated video.

**7.9 Deployment architecture.** NFR-040: the system MUST support a per-site server deployment model in which all camera stream reading, object detection, and VPD procedure execution run locally on the site server over LAN. Raw camera streams MUST NOT be transmitted over WAN. NFR-041: only triggered event clips (15–30 seconds), event metadata, and reviewed labels MUST be transmitted to the central cloud. Continuous raw video MUST NOT be uploaded. NFR-042: the site server MUST continue running inference and producing local alerts during internet outages; event clips and metadata MUST queue locally and upload when connectivity is restored. NFR-043: the cloud layer MUST host the web application, dashboard, reporting, reference library, and model training pipeline.

**7.10 On-premises footage mode.** NFR-044: the system MUST support an on-premises footage mode in which event clips are stored only on the site server and never uploaded to cloud storage. NFR-045: in on-premises mode, the web application MUST stream clips on demand directly from the site server to the reviewer's browser via an authenticated, encrypted connection. The product experience MUST be identical to the cloud-storage mode from the customer's perspective. NFR-046: on-premises mode MUST be supported via an outbound tunnel from the site server (requiring no inbound firewall rule changes) so that no WAN-inbound access is required. NFR-047: in on-premises mode, only event metadata (no video) is transmitted to cloud; all reporting and alerting functions MUST remain available.

**7.11 OTA model updates.** NFR-048: every site server MUST run a persistent agent process separate from the inference engine that polls a central model registry for updates. NFR-049: the agent MUST download new model weights in the background while the current model continues processing; it MUST hot-swap to the new model without stopping monitoring. NFR-050: the agent MUST validate a checksum of downloaded weights before applying them. NFR-051: the previous model version MUST be cached on the site server to enable instant rollback without re-downloading. NFR-052: rollouts MUST support staged deployment: canary (one or two sites), early access (a defined subset), and general fleet. NFR-053: per-site model adapters MUST be stored separately in the model registry and delivered only to the sites they apply to. NFR-054: the central dashboard MUST show the current model version and update status for every site server in the fleet.

## 8. Visual Procedure Definition (VPD) semantics

### 8.1 Canonical terms

| Term | Definition |
|---|---|
| VPD | Versioned canonical representation of an objective procedure or event rule |
| Template | Reusable VPD pattern with required config fields, defaults, evaluation tests, and reporting fields |
| Procedure instance | A confirmed VPD bound to one customer and one location profile |
| Location profile | Versioned camera/facility-specific zones, entity references, schedules, thresholds, exceptions, adaptation info |
| Entity | A visible object or object category relevant to a procedure |
| Zone | A named region in a camera view |
| State | A visually testable condition of an entity, zone, or procedure |
| Observation | Time-bounded evidence that supports, contradicts, or cannot resolve a state |
| Transition | Change from one procedure state to another |
| Step | Named state or transition required by a procedure |
| Trigger | Condition that begins a procedure instance or timer |
| Completion / Violation condition | Boolean/temporal condition that ends a procedure successfully or as a deviation |
| Exception | Declared condition that cancels, pauses, or changes evaluation |
| Evidence policy | Frames, clips, regions, timestamps, and rule details required to support an output |
| Action | Response permitted after an event becomes final |
| Reporting metric | Deterministic calculation over observations, outcomes, or customer inputs |
| Confidence policy | Rule for accepting, reviewing, abstaining from, or rejecting a candidate observation |
| Shadow / Reporting-only / Active mode | Validation state, report-contributing state, and alert-permitted state |

### 8.2 Semantic requirements

1. Every monitored request MUST compile into a VPD.
2. Presets and custom requests MUST use the same VPD fields and execution semantics.
3. A VPD MUST represent only observable conditions and deterministic calculations over them.
4. A VPD MUST NOT contain unsupported conclusions about intent, motivation, emotion, honesty, identity, productivity, or causation.
5. A required but unresolved field makes the VPD incomplete.
6. The user MUST confirm the VPD before monitoring.
7. Every confirmed change creates a new immutable VPD version.
8. Every event references the VPD version and location-profile version used to evaluate it.
9. A VPD remains reusable; camera-specific coordinates and local examples belong to the location profile.

### 8.3 VPD structure

A VPD contains these top-level sections:

```text
identity | source_request | classification | scope | entities | zones |
schedule | trigger | states | steps | timing | exceptions | completion |
violations | evidence | actions | reporting | confidence | lifecycle | validation
```

Key sections:

- **identity:** `procedure_id`, `version`, `name`, `template_id` (or `CUSTOM`), `industry` (`WAREHOUSING`), `procedure_family` (`DOCK`, `FLOW`, `INVENTORY`, `PROCEDURE`, `EQUIPMENT`), `owner_role`.
- **source_request:** original text/selected template, clarification answers, material transformations, compiler warnings, confirmation actor and time. Preserved for traceability; not the executable rule.
- **classification:** `ACCEPTED`, `ACCEPTED_WITH_WARNING`, `CLARIFICATION_REQUIRED`, `REJECTED`, `HUMAN_VERIFICATION_REQUIRED`. Only the first two proceed. `HUMAN_VERIFICATION_REQUIRED` may propose a review-only reframe that, if confirmed, is classified separately and gathers evidence without making the restricted final decision.
- **scope:** organization, facility, camera/group, monitored area, valid schedule, procedure owner, review role. The reusable template contains no customer identifiers or camera coordinates.
- **entities:** `entity_id`, `category` (vehicle, pallet, goods unit, dock door, person, cart, obstruction, …), `role`, `cardinality`, `required_attributes`, `local_reference_required`, `tracking_requirement` (none / within-zone / cross-zone). A person entity is allowed **only** when the rule evaluates a visible process state — never identity or individual productivity.
- **zones:** `zone_id`, `purpose` (arrival, dock, staging, restricted, transfer, inspection, custom), `geometry_source`, `occupancy_rule` (any overlap / centre / configured percentage / full containment), `required_visibility`. Geometry belongs to the location profile.

### 8.4 State operators (launch subset)

A state is an objective proposition over a declared subject. Operators used by the fourteen launch templates:

```text
PRESENT(entity, zone)    ABSENT(entity, zone)     ENTERED(entity, zone)
EXITED(entity, zone)     STATE(entity, value)     COUNT(entity, zone) <cmp> number
OCCUPIED(zone)           CLEAR(zone)              OBSERVABLE(subject)
STATIONARY(entity)       MOVING(entity)           NO_NEW_MOVEMENT(entity, from_zone, to_zone)
SCHEDULE_ACTIVE(schedule)
RELATION(entity_a, NEAR, entity_b)               DIRECTION(entity, toward, zone_or_entity)
ATTRIBUTE_ABSENT(entity, attribute)
```

Comparisons: `EQUAL`, `NOT_EQUAL`, `GREATER_THAN`, `GREATER_THAN_OR_EQUAL`, `LESS_THAN`, `LESS_THAN_OR_EQUAL`.

`NO_NEW_MOVEMENT` becomes true only after no qualifying transition is observed for the continuous duration attached to the step. `SCHEDULE_ACTIVE` reads a confirmed schedule from the location profile; it does not infer a schedule from video. `RELATION(NEAR)` requires a configured distance threshold in the location profile; the proximity measurement MUST identify its method (e.g. bounding-box gap, calibrated ground-plane distance). `DIRECTION` requires a configured approach zone or heading window. `ATTRIBUTE_ABSENT` evaluates whether a declared PPE or object attribute is undetected on the entity; it does not evaluate identity.

**Reserved / deferred operators** (defined but not required by launch templates; do not implement without a scope decision): `RELATION(entity_a, relation, entity_b)` with relations `OVERLAPS`/`INSIDE`/`CROSSES`/`BLOCKS`/`CONTACTS`, and full multi-directional `DIRECTION` beyond reversing-toward. Any relation requiring distance/overlap MUST define its threshold.

### 8.5 Triggers, steps, timing

- **Trigger types:** state becomes true; entity enters a zone; scheduled time; prior step completes; manual start; external approved event. A trigger MUST define whether repeated truth creates one continuous instance, a new instance after a reset condition, or is ignored while active.
- **Step fields:** `step_id`, `name`, `entry_condition`, `success_condition`, `required`, `predecessors`, `parallel_group`, `minimum_duration`, `maximum_duration`, `repeat_policy`, `uncertainty_policy`. A procedure may contain one step and still be a VPD.
- **Timing constructs:** `FOR at_least`, `WITHIN … AFTER`, `BEFORE deadline`, `BETWEEN … AND …`, `CONTINUOUS_FOR`, `TOTAL_DURATION from_state TO to_state`, `RESET_WHEN`, `PAUSE_WHEN`. All durations MUST include units; all deadlines MUST identify a time zone or relative reference.

### 8.6 Exceptions, completion, violations, evidence

- **Exception:** `exception_id`, `condition`, `effect` (cancel/pause/suppress action/change threshold/route to review), `scope`, `priority`, `evidence_required`. Free-text exceptions are not executable; they must compile into a condition or remain unresolved.
- **Completion:** one of — all required steps completed; declared Boolean over steps; declared final state reached; manual confirmation after visible evidence; external approved event plus required visible states. MUST define resulting outcome and end timestamp.
- **Violation:** `violation_id`, `condition`, `severity` (customer reporting category, not a safety certification), `finality` (immediate / final after deadline / human review), `action_policy`, `reporting_policy`. A violation MUST NOT be final while required evidence is unobservable — it becomes `UNCERTAIN` or `NOT_OBSERVABLE`.
- **Evidence:** required start/completion/violation frames or clips; seconds before/after; zone and entity overlays; procedure rule text; transition timestamps; confidence/uncertainty; missing-source handling. Evidence must support the stated event; a clip that merely occurred near the event time is insufficient.

### 8.7 Actions and confidence

- **Launch actions:** `NONE`, `DASHBOARD_EVENT`, `EMAIL`, `WEBHOOK`, `SUPPORTED_MESSAGE`, `REVIEW_REQUEST`. Actions declare eligible lifecycle modes, minimum confidence, delay/debounce, deduplication period, destination category, retry policy, and escalation prohibition where applicable. `SHADOW` permits only `REVIEW_REQUEST`; `REPORTING_ONLY` suppresses real-time notifications.
- **Confidence policy:** minimum confidence for a confirmed observation; range routed to review; range that produces abstention; handling of conflicting camera evidence; minimum visible duration; evaluation thresholds for `REPORTING_ONLY` and `ACTIVE`. Confidence is not accuracy; a confidence score must not replace measured precision and recall.

### 8.8 Lifecycle

Allowed states: `DRAFT`, `NEEDS_CLARIFICATION`, `CONFIGURATION_REQUIRED`, `READY_FOR_CONFIRMATION`, `SHADOW`, `REPORTING_ONLY`, `ACTIVE`, `PAUSED`, `NEEDS_REVALIDATION`, `ARCHIVED`, `REJECTED`.

| From | To | Required condition |
|---|---|---|
| DRAFT | NEEDS_CLARIFICATION | Required semantic information is missing |
| DRAFT | REJECTED | Request is unsupported or prohibited |
| DRAFT | CONFIGURATION_REQUIRED | Semantics complete; local configuration missing |
| NEEDS_CLARIFICATION | DRAFT | User supplies an answer |
| CONFIGURATION_REQUIRED | READY_FOR_CONFIRMATION | Required local configuration complete |
| READY_FOR_CONFIRMATION | SHADOW | Procedure Owner confirms |
| SHADOW | REPORTING_ONLY | Reporting threshold and owner approval satisfied |
| SHADOW | ACTIVE | Active threshold and owner approval satisfied |
| REPORTING_ONLY | ACTIVE | Active threshold and owner approval satisfied |
| SHADOW, REPORTING_ONLY, ACTIVE | PAUSED | Authorized user pauses |
| ACTIVE, REPORTING_ONLY | NEEDS_REVALIDATION | Material change or performance decline |
| NEEDS_REVALIDATION | SHADOW | Updated definition or location profile confirmed |
| Any non-archived state | ARCHIVED | Authorized owner archives |

An archived version remains referentially available to historical events.

### 8.9 Validation record

Validation contains: evaluation period; reviewed positive candidates; reviewed random normal periods; ground-truth event count; true positives; false positives; false negatives; precision; estimated recall; false actionable alert rate; boundary timestamp error; unresolved reviews; reviewer completion rate; approval actor and time; permitted operational mode.

### 8.10 Compilation pipeline

```text
Original request → observability analysis → objectivity analysis → primitive mapping
→ missing-field analysis → clarification or reframe → VPD generation
→ plain-language preview → local configuration → user confirmation → shadow mode
```

The system must preserve the original request and every material transformation.

- **Observability test — a conclusion is observable only when:** the subject can appear in an authorized view; the visible condition has a defined positive/negative state; the required duration or transition can be measured; valid evidence can be retained/presented; camera limitations can produce an explicit uncertain result. *Example (observable): "Measure how long a truck occupies Dock 4," after Dock 4 and the vehicle category are configured.*
- **Objectivity test — a request is objective only when** two trained reviewers can apply the written rule to the same evidence and usually reach the same result. *Objective: "Flag when no unloading movement is visible within five minutes after a vehicle reaches Dock 4." Subjective (rejected): "Flag workers who are unloading too slowly."*

## 9. Launch-template acceptance criteria

### Safety-observable templates

**W-SAF-001 Person without hard hat in PPE zone** — use a configured PPE-required zone and a person-detection + PPE-attribute model; detect a person entity in the zone where the hard-hat attribute is absent (`ATTRIBUTE_ABSENT(person, hard_hat)`); apply the minimum detection duration to suppress single-frame noise; produce an alert for human review; attach evidence including a frame with the person and zone overlay. Requires a PPE detection model component in addition to the base object detector. The rule evaluates visible PPE state — it does not identify individuals.

**W-SAF-002 Person without hi-vis vest in vehicle area** — use a configured vehicle-active zone and a person-detection + PPE-attribute model; detect a person entity in the zone where the hi-vis vest attribute is absent (`ATTRIBUTE_ABSENT(person, hi_vis_vest)`); apply the minimum detection duration; produce an event for human review; attach evidence. Requires a PPE detection model component. The rule evaluates zone presence and visible PPE state — it does not identify individuals.

**W-SAF-003 Forklift near-miss** — use a configured monitored zone; detect simultaneous presence of a moving forklift entity and a person entity where `RELATION(forklift, NEAR, person)` is satisfied within the configured proximity threshold; apply the minimum co-presence duration to suppress transient detections; produce an event for immediate human review; attach evidence. Requires the NEAR spatial-relation operator (§8.4) with a configured distance threshold, and a vehicle-class detection model. The proximity threshold MUST be defined in the location profile before activation.

**W-SAF-004 Person in forklift travel aisle** — use a configured forklift-aisle zone and a confirmed forklift-hours schedule; detect `PRESENT(person, forklift_aisle_zone)` during `SCHEDULE_ACTIVE(forklift_hours)`; apply the minimum duration threshold; produce an alert for human review; attach evidence. The rule evaluates zone presence during a schedule — it does not identify individuals.

**W-SAF-005 Person in path of reversing forklift** — use a configured monitored zone; detect a moving forklift entity satisfying `DIRECTION(forklift, reversing_toward, approach_zone)` where the approach zone contains a person entity; apply the minimum detection duration; produce an event for immediate human review; attach evidence. Requires the DIRECTION operator (§8.4) and a vehicle-class detection model. The approach zone and heading window MUST be defined in the location profile before activation.

**W-SAF-006 Person motionless on floor** — use a configured monitored zone; detect a person entity satisfying `STATIONARY(person, zone) FOR at_least` the configured minimum duration; produce an event for human review clearly presented as requiring visual verification before any action is taken; attach evidence. The minimum duration threshold MUST be set to reduce false alerts from normal floor-level work activity. The rule evaluates stationary position duration — it does not assess medical status, wellness, or individual identity. The alert is not an automated emergency dispatch and MUST NOT be connected to safety-critical control systems.

**W-SAF-007 Fire or smoke visible in monitored zone** — use a configured monitored zone; detect the presence of smoke or flame visual signatures using a dedicated fire/smoke classification model component above the configured confidence threshold and minimum detection duration; produce an alert for immediate human review; attach evidence. Requires a dedicated fire/smoke detection model component separate from the base object detector. This alert is a visual detection event requiring human verification — it is not a certified fire-detection system and MUST NOT replace or substitute for compliant fixed fire-detection equipment.

**W-SAF-008 Emergency equipment obstructed** — use a configured emergency-equipment zone (covering a fire extinguisher, AED, first-aid station, emergency shower, or similar); detect continuous occupancy by a non-equipment entity above the configured coverage condition; apply the duration threshold; produce an alert for human review; attach evidence to every event.

### Compliance templates

**W-DOC-003 Dock door open duration** — monitor one configured door; distinguish open/closed/uncertain; measure continuous open duration; reset or preserve the timer per the confirmed rule; produce a violation only after the threshold is satisfied.

**W-FLO-002 Zone blockage** — use a configured zone and obstructing-entity category; measure continuous obstruction above the configured coverage condition; apply the duration threshold; exclude declared valid uses of the zone.

**W-PRO-001 Inbound receiving procedure** — represent at least four confirmed steps; enforce required order where configured; enforce step deadlines where configured; allow parallel steps where configured; identify completed/missing/late/out-of-order/uncertain/exception-cancelled outcomes; attach evidence to each confirmed or uncertain step; preserve a complete state-transition history.

### Efficiency templates

**W-DOC-001 Vehicle dock turnaround** — identify the configured arrival state, unloading start, unloading end, and dock availability; calculate each stage duration; represent an unobservable boundary as uncertain; attach evidence to every boundary; meet activation targets before active alerts.

**W-DOC-002 Unloading start delay** — use the configured arrival state as timer start and the confirmed visible unloading-start state as timer end; apply the configured delay threshold; exclude declared exceptions; report observed and excess duration.

**W-FLO-001 Pallet staging dwell** — identify a configured pallet/goods-unit category; detect entry into the staging zone; track continued presence or explicitly report loss of observability; detect exit; calculate dwell and excess dwell.

## 10. Explicitly deferred requirements

Not launch commitments and MUST NOT be inferred as such: mobile application; proprietary edge appliance; proprietary camera; facial recognition; individual worker tracking across the facility; full multi-camera identity continuity; automatic procedure learning without user confirmation; unlimited custom procedures; certified safety detection; machine-control integration; third-party template marketplace; cross-industry templates; automated customer billing; five-nines availability; complete security certification program.

## 11. Release gate

The Warehouse Launch Release may be declared ready for a pilot only when: all mandatory requirements needed by the pilot's selected launch template are implemented; the selected camera-procedure pair completes shadow evaluation; evaluation includes positive candidates and sampled normal periods; evidence and audit records are complete; the procedure owner confirms the definition and activation mode; known gaps are stated in the pilot scope; no excluded use is enabled; and for safety-observable templates, the alert is clearly presented as requiring human review and not as a certified safety output.
