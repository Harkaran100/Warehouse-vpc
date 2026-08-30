# Product & Procedure Specification

**Product:** Warehouse Visual Procedure Compiler
**Version:** 0.4
**Date:** 2026-08-30
**Status:** Founding requirements + semantic baseline (consolidated)
**Initial release:** Warehouse Pilot Release

## 1. Purpose

This document defines (a) the functional and non-functional requirements for the warehouse product and (b) the canonical Visual Procedure Definition (VPD) semantics that both presets and future custom requests compile into. It defines required behaviour and measurable outcomes. The approved edge-execution/cloud-control boundary is recorded in `ROADMAP.md`; provider and implementation choices remain phase-level decisions.

## 2. Requirement language

- **MUST** — mandatory for the identified release.
- **MUST NOT** — prohibited.
- **SHOULD** — expected unless a documented exception is approved.
- **MAY** — permitted but not required.

Every implementation plan must cite the requirement identifiers it satisfies.

## 3. Release objective

The first warehouse pilot release must allow a qualified customer to configure, validate, and monitor an approved preset procedure from fixed cameras and receive evidence-backed events, SMS notifications after activation, and operational reports. It is successful only when the customer can configure the procedure for a location; shadow mode can measure reliability using event reviews and sampled normal periods; a validated procedure can activate without changing its semantics; events include the triggered rule and evidence; reports separate observed facts, calculated metrics, and customer-configured estimates; and the same template can be deployed at another camera without template-specific execution code. Custom-request compilation is a later phase and must target the same canonical VPD when introduced.

## 4. Launch scope

### 4.1 Initial pilot catalogue target

The first pilot catalogue targets ten selectable warehouse presets. Phase 3
fixes the exact catalogue only after mapping customer value, observability,
commercial data/model rights, required entity outputs, reusable VPD primitives,
configuration, evidence, and evaluation. The founding four candidates below
remain inputs to that decision; this specification does not invent six filler
rules merely to reach the target. Detector and end-to-end procedure performance
still require separate qualification on each pilot camera.

| ID | Template | Category | Minimum monitored result |
|---|---|---|---|
| W-SAF-004 | Person in configured restricted zone | Safety | `PRESENT(person, zone)` during an optional confirmed schedule above the configured minimum duration; the v1 forklift-aisle rule is one configuration |
| W-DOC-004 | Excessive dock vehicle dwell | Efficiency | Continuous presence of a supported truck/car entity in a configured dock zone beyond the configured target duration |
| W-DOC-005 | Vehicle queue threshold | Efficiency | `COUNT(vehicle, queue_zone)` at or above the configured threshold for the configured duration |
| W-SAF-009 | Personnel congestion threshold | Safety-observable | `COUNT(person, zone)` above the configured threshold for the configured duration |

W-SAF-004 is the stable v1 identifier. The identifiers assigned to the three
post-v1 founding candidates are provisional until the detailed Phase 3 plan
fixes the ten-preset catalogue, schemas, and migration requirements.

The controlled pilot may begin with a qualified subset of the ten presets; it
does not need to activate all ten at once. Before any preset is enabled for a
customer, it must satisfy its acceptance criteria in Section 9 and complete
per-camera shadow validation. The product must allow one camera to monitor
several selected procedures while preserving independent definition,
lifecycle, evidence, review, health, and audit state for each procedure.

### 4.2 Catalogue expansion (not an arbitrary count)

Additional warehouse templates are promoted only through a recorded product decision that identifies customer value, observability, required model outputs, existing or new VPD primitives, configuration questions, evidence, metrics, and acceptance tests. A missing shared capability is implemented and validated before the template is treated as configuration-only. PPE, forklift, pallet, and other warehouse-specific model work is allowed when the relevant template and training/evaluation data are approved.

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
- **FR-001:** MUST provide a controlled internal onboarding operation that creates an
  organization and assigns its first Organization Administrator. That
  Organization Administrator MUST be able to create at least one facility. The
  customer-facing application MUST NOT offer public or cross-tenant
  organization creation.
- **FR-002:** MUST allow a Site Administrator to register a fixed camera or recorded-video source.
- **FR-003:** MUST test whether an authorized source is reachable and decodable.
- **FR-003a:** RTSP credentials MUST be entered through the authenticated cloud UI, encrypted in transit and at rest, delivered only to the paired site agent, masked after entry, restricted to authorized administrators, audited when created or changed, and excluded from logs, errors, analytics, and support exports.
- **FR-004:** MUST record camera identity, facility, time zone, frame dimensions, schedule, and status.
- **FR-005:** MUST allow named polygonal or rectangular zones on a camera view.
- **FR-006:** MUST allow identifying a local entity by selection, naming, or confirmed examples.
- **FR-007:** MUST identify a setup-blocking condition when the required state is not visible from the camera.
- **FR-008:** MUST keep camera-specific configuration separate from the reusable template.

### 6.2 Preset procedure creation
- **FR-009:** MUST display the currently approved template catalogue grouped by category with a plain-language statement of what each template monitors.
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
- **FR-051:** The v1 review queue contains only fired candidate events. Random normal-period sampling and `MISSED_EVENT` labelling are introduced for pilot-operations readiness in Roadmap Phase 7 and exercised in the controlled pilot in Phase 10.
- **FR-052:** Review items MUST use a two-step label flow. The primary label MUST be `CORRECT` or `INCORRECT`. If `INCORRECT` is selected, the reviewer MUST choose exactly one cause: `WRONG_BOUNDARY`, `VALID_EXCEPTION`, `NOT_OBSERVABLE`, or `MODEL_ERROR`. Cause labels MUST NOT appear in the primary step.
- **FR-053:** The reviewer MUST be able to add a free-text note when submitting any label. Cause selection (`WRONG_BOUNDARY`, `VALID_EXCEPTION`, `NOT_OBSERVABLE`, `MODEL_ERROR`) takes the place of field-level corrections in v1; per-field correction (start/end time, step, entity, zone) is introduced in the pilot workflow.
- **FR-054:** MUST report reviewed sample size, precision, estimated recall, false actionable alert rate, boundary error, and unresolved count.
- **FR-055:** MUST prevent `ACTIVE` status until the Procedure Owner approves activation.
- **FR-056:** MUST recommend `SHADOW`, `REPORTING_ONLY`, or `ACTIVE` based on activation thresholds.
- **FR-057:** MUST NOT lower an activation threshold without recording a new version and receiving approval.
- **FR-058a:** An efficiency template MAY enter `REPORTING_ONLY` mode upon Procedure Owner confirmation when its reporting semantics are complete. Real-time alerts still require shadow completion and activation approval.
- **FR-058b:** Safety-observable and compliance templates MUST complete shadow mode and receive Procedure Owner activation approval before any live alerts are sent.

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
- **FR-082:** A Procedure Owner MUST be able to configure no action, a dashboard-only event, or SMS for an approved `ACTIVE` procedure. Other channels are later catalogue decisions.
- **FR-083:** Shadow mode MUST suppress all operational actions except validation-review requests.
- **FR-084:** `REPORTING_ONLY` procedures MUST suppress real-time operational alerts.
- **FR-085:** MUST record action attempt, destination category, time, status, and related event.
- **FR-085a:** Missing camera or agent heartbeats MUST be displayed in the health UI and MUST NOT produce SMS notifications in the pilot.
- **FR-085b:** When an event SMS is delivered more than 180 seconds after the edge-recorded occurrence time, the message MUST be labelled `DELAYED EVENT` and display the occurrence and delivery times.
- **FR-085c:** A camera coverage gap MUST NOT generate an inferred event. Events observed after recovery begin at the first observable frame; only an event actually observed at the edge and delivered late may use the delayed-event policy.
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

**7.2 Latency.** NFR-008: a real-time event SHOULD be created within 60s of its condition becoming final. NFR-008a: notification latency MUST be measured from the edge-recorded occurrence time; delivery after 180 seconds MUST be disclosed as delayed. NFR-009: a facility/90-day report query SHOULD return within 10s at launch scale. NFR-010: a correction SHOULD be acknowledged within 2s excluding media transfer.

**7.3 Availability and recovery.** NFR-011: SHOULD achieve 99.5% monthly availability excluding authorized outages/maintenance. NFR-012: camera disconnection MUST be visible within 5 minutes. NFR-013: MUST resume monitoring after interruption without changing the definition. NFR-014: MUST mark coverage gaps so reports don't treat unobserved time as normal.

**7.4 Scale.** NFR-015: pilot MUST support six concurrent active cameras at one facility. NFR-016: first production SHOULD support twenty-five concurrent active cameras at one facility. NFR-017: SHOULD support ten facilities under one organization. NFR-018: execution cost MUST be measurable by customer, facility, camera, procedure, and stage.

**7.5 Explainability and audit.** NFR-019: a reviewer MUST determine why an event exists without reading model logs or source code. NFR-020: every output MUST be traceable to a procedure version and location-profile version. NFR-021: a definition/threshold change MUST NOT alter previously stored event semantics. NFR-022: human corrections and system results MUST remain distinguishable.

**7.6 Security and data handling (minimum controls before pilot use).** NFR-023: all access MUST require authentication. NFR-024: authorization MUST enforce organization and facility boundaries. NFR-025: video, metadata, and credentials MUST be encrypted in transit and at rest. NFR-026: administrative, credential-change, and evidence access MUST be audit logged. NFR-027: only triggered clips and explicitly requested setup snapshots may be uploaded; continuous raw video MUST NOT be uploaded. NFR-028: default event-clip retention MUST be 30 days unless configured otherwise. NFR-029: default event-metadata retention MUST be 12 months unless configured otherwise. NFR-030: MUST NOT perform facial recognition in the launch release. NFR-031: MUST support deletion per retention policy. NFR-031a: RTSP secrets MUST never appear in logs, errors, analytics, or support exports and MUST be deliverable only to the paired site agent.

**7.7 Compatibility and maintainability.** NFR-032: preset and custom procedures MUST use the same canonical format and execution semantics. NFR-033: a template-specific code fork MUST NOT be required to deploy the same template at a second facility. NFR-034: definitions MUST be versioned independently from model, infrastructure, and UI releases. NFR-035: replacing a model component MUST NOT require rewriting confirmed definitions. NFR-036: a new template MUST declare which existing primitives it uses and MUST NOT introduce a hidden primitive.

**7.8 Cost.** NFR-037: processing, verification, and evidence-storage cost MUST be observable per active camera. NFR-038: at maturity, direct processing and evidence-storage cost SHOULD remain below 20% of deployment recurring revenue. NFR-039: SHOULD avoid running the highest-cost verification continuously when a lower-cost stage can safely reduce the evaluated video.

**7.9 Deployment architecture.** NFR-040: all camera stream reading, object detection, tracking, VPD execution, and initial evidence capture MUST run on the standardized site server over the warehouse LAN. Raw camera streams MUST NOT be transmitted over WAN. NFR-041: triggered event clips, event metadata, and reviewed labels MUST synchronize to the cloud when connectivity permits; health data and explicitly requested setup snapshots MAY also be transmitted. No continuous footage may be uploaded. NFR-042: the site server MUST continue inference and queue events/evidence in a durable local outbox during cloud-connectivity outages; queued records MUST synchronize idempotently after recovery. Cloud SMS is delayed until synchronization and must follow NFR-008a. NFR-043: the cloud hosts authentication, configuration, the web application, event review, reporting, notification delivery, the reference library, central PostgreSQL, and model/configuration distribution. The edge retains a durable embedded operational store.

**7.10 Deferred on-premises-only evidence mode.** An on-premises-only evidence mode is not required for the first pilot. If promoted by a later customer requirement, event clips remain on the site server, metadata may synchronize to the cloud, and browser playback must use an authenticated outbound-only path without transmitting continuous footage. Promotion requires a separate security, networking, availability, and support decision.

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

A state is an objective proposition over a declared subject. The initial catalogue uses `PRESENT`, `ENTERED`, `COUNT`, `SCHEDULE_ACTIVE`, comparisons, and duration constructs. The wider canonical operator vocabulary is:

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

`NO_NEW_MOVEMENT` becomes true only after no qualifying transition is observed for the continuous duration attached to the step. `SCHEDULE_ACTIVE` reads a confirmed schedule from the location profile; it does not infer a schedule from video. A schedule weekday refers to the timestamp's actual local calendar day; after-midnight coverage must be explicitly configured for that day and is not inherited from the prior day. For the initial restricted-zone template, the schedule gates admission: an occurrence may start only while active, but an already-admitted occurrence remains observable and may finish its duration threshold after schedule close. `RELATION(NEAR)` requires a configured distance threshold in the location profile; the proximity measurement MUST identify its method (e.g. bounding-box gap, calibrated ground-plane distance). `DIRECTION` requires a configured approach zone or heading window. `ATTRIBUTE_ABSENT` evaluates whether a declared PPE or object attribute is undetected on the entity; it does not evaluate identity.

**Reserved / deferred operators** (defined but not required by launch templates; do not implement without a scope decision): `RELATION(entity_a, relation, entity_b)` with relations `OVERLAPS`/`INSIDE`/`CROSSES`/`BLOCKS`/`CONTACTS`, and full multi-directional `DIRECTION` beyond reversing-toward. Any relation requiring distance/overlap MUST define its threshold.

### 8.5 Triggers, steps, timing

- **Trigger types:** state becomes true; entity enters a zone; scheduled time; prior step completes; manual start; external approved event. A trigger MUST define whether repeated truth creates one continuous instance, a new instance after a reset condition, or is ignored while active.
- **Step fields:** `step_id`, `name`, `entry_condition`, `success_condition`, `required`, `predecessors`, `parallel_group`, `minimum_duration`, `maximum_duration`, `repeat_policy`, `uncertainty_policy`. A procedure may contain one step and still be a VPD.
- **Timing constructs:** `FOR at_least`, `WITHIN … AFTER`, `BEFORE deadline`, `BETWEEN … AND …`, `CONTINUOUS_FOR`, `TOTAL_DURATION from_state TO to_state`, `RESET_WHEN`, `PAUSE_WHEN`. All durations MUST include units; all deadlines MUST identify a time zone or relative reference.

### 8.6 Exceptions, completion, violations, evidence

- **Exception:** `exception_id`, `condition`, `effect` (cancel/pause/suppress action/change threshold/route to review), `scope`, `priority`, `evidence_required`. Free-text exceptions are not executable; they must compile into a condition or remain unresolved.
- **Completion:** one of — all required steps completed; declared Boolean over steps; declared final state reached; manual confirmation after visible evidence; external approved event plus required visible states. MUST define resulting outcome and end timestamp.
- **Violation:** `violation_id`, `condition`, `severity` (customer reporting category, not a safety certification), `finality` (immediate / final after deadline / human review), `action_policy`, `reporting_policy`. A violation MUST NOT be final while required evidence is unobservable — it becomes `UNCERTAIN` or `NOT_OBSERVABLE`.
- **Evidence:** required start/completion/violation frames or clips; bounded seconds before/after; zone and entity overlays; procedure rule text; transition timestamps; confidence/uncertainty; missing-source handling; source asset or stream-session identity; processing-run identity; and tracker-independent occurrence/event identity. Evidence must support the stated event; a clip that merely occurred near the event time is insufficient. A clip reaching its configured endpoint does not imply that an ongoing real-world violation resolved. Source loss must preserve available evidence while explicitly distinguishing `OBSERVATION_LOST`/truncated evidence from a rule resolution. Customer/configuration identifiers must never be interpolated into local evidence paths without containment enforcement.

### 8.7 Actions and confidence

- **Initial actions:** `NONE`, `DASHBOARD_EVENT`, `SMS`, `REVIEW_REQUEST`. Actions declare eligible lifecycle modes, minimum confidence, delay/debounce, deduplication period, destination category, retry policy, and escalation prohibition where applicable. `SHADOW` permits only `REVIEW_REQUEST`; `REPORTING_ONLY` suppresses real-time notifications. Email, webhook, and additional messaging channels require later promotion.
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

## 9. Initial-template acceptance criteria

**W-SAF-004 Person in configured restricted zone** — use a configured zone, optional confirmed schedule, and explicit minimum duration; detect `PRESENT(person, zone)` while the schedule is active; create an evidence-backed event for human review; never infer authorization or identity. The v1 forklift travel aisle is one location-specific configuration of this template.

**W-DOC-004 Excessive dock vehicle dwell** — use a configured dock zone and supported truck/car category; establish an observable entry, continuous presence, and exit or explicitly return `NOT_OBSERVABLE`; calculate dwell and excess dwell against the configured target; attach evidence supporting the boundaries.

**W-DOC-005 Vehicle queue threshold** — use a configured yard, gate, or approach zone and supported truck/car categories; evaluate `COUNT(vehicle, zone) >= threshold` continuously for the configured duration; reset according to the confirmed rule; attach evidence showing the counted entities and zone.

**W-SAF-009 Personnel congestion threshold** — use a configured controlled zone; evaluate `COUNT(person, zone) > limit` continuously for the configured duration; create an evidence-backed event for human review; never identify individuals or convert the result into an employee-performance conclusion.

## 10. Explicitly deferred requirements

Not pilot commitments and MUST NOT be inferred as such: mobile application; proprietary edge appliance; proprietary camera; on-premises-only evidence mode; facial recognition; individual worker tracking across the facility; full multi-camera identity continuity; automatic procedure learning without user confirmation; unlimited custom procedures; certified safety detection; machine-control integration; third-party template marketplace; cross-industry templates; automated customer billing; five-nines availability; complete security certification program.

## 11. Release gate

The Warehouse Pilot Release may be declared ready only when: all mandatory requirements needed by the pilot's selected launch template are implemented; the selected camera-procedure pair completes shadow evaluation; evaluation includes positive candidates and sampled normal periods; evidence and audit records are complete; the procedure owner confirms the definition and activation mode; known gaps are stated in the pilot scope; no excluded use is enabled; and for safety-observable templates, the alert is clearly presented as requiring human review and not as a certified safety output.
