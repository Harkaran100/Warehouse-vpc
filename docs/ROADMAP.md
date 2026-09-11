# Product Roadmap

**Product:** Warehouse Visual Procedure Compiler
**Date:** 2026-08-06
**Updated:** 2026-09-11
**Status:** Approved high-level sequence through Phase 13; Phase 1 and qualified Phase 2 closeouts formally approved; Phase 3 P3-001–P3-008 complete and founder-approved; Phase 4 P4-001–P4-011 and P4-009A are committed, P4-010A is complete as `a3af20a`, P4-010B as `3e33fda`, P4-011A as `c237070`, and P4-012A is implemented and reproduced locally pending founder acceptance/commit; replacement semantic review remains ticket-gated and each implementation phase requires its own build plan

This roadmap defines the intended order, outcome, dependencies, and exit gate
for the warehouse product beyond the v1 prototype. It is deliberately not a
task-level implementation plan. The active phase and its immediately following
phase may be decomposed into detailed architecture, work packages, acceptance
tests, and rollout steps so dependencies are explicit without over-planning
distant work.

For the v1 prototype definition of done, see
[`build/00_V1_BUILD_PLAN.md`](build/00_V1_BUILD_PLAN.md).

---

## 1. Planning model

Planning uses three horizons:

1. **All phases:** outcome, dependency, product gate, and major risk.
2. **Next phase:** user journeys, architecture decisions, scope, non-scope,
   work packages, acceptance criteria, security, operations, and migration.
3. **Next vertical slice:** exact implementation tasks and tests.

Later phases may change when pilot evidence invalidates an assumption. A
roadmap item does not authorize implementation until its phase build plan is
approved.

---

## 2. Approved product architecture

The product uses an **edge-execution, cloud-control** architecture.

### 2.1 Site data plane

A standardized, off-the-shelf server deployed inside the warehouse network:

- reads authorized RTSP camera streams over the local network;
- performs decoding, inference, tracking, VPD execution, and evidence capture;
- stores a durable local event/outbox record and triggered evidence;
- records camera outages and unobservable coverage gaps;
- continues monitoring when the cloud connection is unavailable;
- synchronizes queued events after connectivity returns.

Continuous raw camera streams MUST NOT leave the warehouse network.

### 2.2 Cloud control plane

The cloud hosts:

- organization, facility, user, and role management;
- camera registration and encrypted RTSP credential management;
- location-profile, zone, template, and VPD authoring/versioning;
- procedure lifecycle and activation approval;
- event review, labels, reporting, and SMS delivery;
- current site-agent/camera health plus meaningful health transitions and
  coverage gaps (not an unbounded history of routine heartbeats);
- central PostgreSQL metadata and event storage;
- object storage for triggered clips, overlays, and immutable snapshots.

RTSP credentials are entered through the cloud UI. They MUST be encrypted in
transit and at rest, delivered only to the paired site agent, masked after
entry, restricted to authorized administrators, audited when created or
changed, and excluded from logs, errors, analytics, and support exports.

### 2.3 Edge/cloud boundary

The site server retains a durable embedded store for offline operation and an
idempotent upload outbox. PostgreSQL is the cloud system of record; it does not
replace the edge store. Triggered event clips are uploaded when connectivity
permits; explicitly requested setup snapshots may also be uploaded. No
continuous footage is uploaded.

The cloud publishes immutable, versioned configuration bundles. The edge must
validate and acknowledge the exact bundle before the cloud displays it as
active. Every event identifies the camera, stream session, VPD version,
location-profile version/hash, and model/pipeline version that produced it.

### 2.4 Health and delayed notifications

Camera and agent health are shown in the UI; missing heartbeats do not send SMS
notifications.

The site agent publishes a compact health observation approximately once per
minute and publishes material changes immediately. AWS IoT Device Shadow holds
the latest reported snapshot and its timestamp; routine unchanged observations
are not copied into permanent history. PostgreSQL records durable health-state
transitions, configuration rejections, and camera coverage gaps. The cloud
derives `STALE`/`OFFLINE` from the observation age, with camera disconnection
visible within five minutes. The cadence and thresholds remain configurable so
they can be tuned from pilot measurements without changing the contract.

An SMS is sent only for an event produced by an `ACTIVE` procedure. If the SMS
is delivered more than three minutes after the occurrence time recorded by the
edge, it MUST be labelled `DELAYED EVENT` and show both occurrence and delivery
times. This applies when the edge observed the event but cloud synchronization
or notification delivery was delayed.

A camera outage is different: the system cannot infer what occurred while no
frames were observable. It records a coverage gap, resets affected temporal
and tracking state, and resumes from the first observable frame after recovery.

### 2.5 Future-industry constraint

The product and roadmap remain warehouse-specific. Core concepts—camera,
location profile, zone, entity, VPD operator, procedure, evidence, event,
review, notification, and metric—must not depend on one warehouse template.
Warehouse vocabulary, models, onboarding guidance, and template packages sit
above those reusable contracts so another industry could be added later
without forking the execution platform. Cross-industry features are not part
of this roadmap.

---

## 3. Initial preset catalogue target

The first pilot catalogue targets ten selectable warehouse presets. After
mapping customer value, observability, model outputs, VPD capabilities,
evidence, and evaluation, P3-007 approved:

1. **Person in a configured restricted zone** — optional schedule and minimum
   presence duration; the v1 forklift-aisle setup is one configuration.
2. **Vehicle queue threshold** — powered-vehicle count in a configured approach or
   yard zone at or above a configured count for a configured duration.
3. **Personnel congestion threshold** — person count in a configured zone
   above a configured limit for a configured duration.
4. **Person–powered-vehicle proximity exposure** — calibrated physical-distance
   or explicitly image-defined interaction geometry, with uncertainty
   boundaries.
5. **Pedestrian/vehicle route-separation breach** — a pedestrian outside the
   configured pedestrian route while vehicle traffic is active nearby.
6. **Powered vehicle in a restricted or pedestrian zone.**
7. **Blocked emergency exit or configured egress zone** — visible detected
   obstruction only, never a clearance or compliance claim.
8. **Required visible PPE missing in a designated zone.**
9. **Pallet/staging-zone dwell beyond target.**
10. **Powered vehicle stationary in a prohibited zone.**

Excessive dock vehicle dwell, dock occupancy/turnover, unguarded open dock,
and directional pallet/load-unit movement count are approved alternates.
A new template is easy only when its entities, model outputs, VPD operators,
configuration, evidence, and reporting semantics already exist. Otherwise the
missing shared capability is built and validated first. Every promoted template
requires acceptance criteria and shadow validation at a real camera before
customer activation.

---

## 4. Phase sequence

```text
Phase 0  v1 baseline and closeout
   ↓
Phase 1  production platform foundation
   ↓
Phase 2  one-camera live vertical slice
   ↓
Phase 3  warehouse capability and rights definition
   ↓
Phase 4  warehouse model development
   ↓
Phase 5  ten-rule multi-rule product
   ↓
Phase 6  platform portability and provisional hardware requirements
   ↓
Phase 7  pilot operations readiness
   ↓
Phase 8  pre-pilot release and temporary-hardware qualification
   ↓
Phase 9  permanent pilot-server procurement and acceptance
   ↓
Phase 10 controlled single-site pilot
   ↓
Phase 11 operational intelligence
   ↓
Phase 12 multi-site commercial hardening
   ↓
Phase 13 guided custom-request compiler
```

Reliability, security, data handling, observability, and cost measurement are
continuous requirements, not a final cleanup phase.

---

## Phase 0 — v1 Baseline and Closeout

**Detailed plan:**
[`build/PHASE_00_V1_CLOSEOUT.md`](build/PHASE_00_V1_CLOSEOUT.md)

**Outcome:** Preserve a trustworthy recorded-video baseline before changing
deployment topology.

- Complete the remaining layer audits and record known limitations.
- Resolve only defects that threaten data integrity or the next architecture.
- Preserve deterministic sample-video and real-model regression tests.
- Define stable source, processing-run, stream-session, event, and exact-delivery
  retry identities for the next-phase design.
- Identify a reproducible v1 baseline and document migration assumptions. Any
  release tag remains a separately authorized release-management action.

**Gate:** The v1 definition of done passes, Layers 1–9 have an explicit audit
status, and every deferred issue has an owner phase.

---

## Phase 1 — Production Platform Foundation

**Detailed plan:**
[`build/PHASE_01_PLATFORM_FOUNDATION.md`](build/PHASE_01_PLATFORM_FOUNDATION.md)

**Approved architecture decisions:**
[`architecture/PHASE_01_DECISION_REGISTER.md`](architecture/PHASE_01_DECISION_REGISTER.md)

**Outcome:** Establish the edge/cloud contracts and minimum product foundation
without yet claiming a live customer deployment or purchasing production
hardware.

- Define the organization → facility → site agent → camera → procedure domain.
- Separate the edge runtime, cloud API/control plane, and web application.
- Introduce cloud PostgreSQL and object storage while retaining a local edge
  store and durable upload outbox.
- Define idempotent configuration, event, evidence, health, and acknowledgement
  synchronization contracts.
- Add authentication, initial role-based authorization, audit foundations,
  fixed initial retention, encryption, and secrets management.
- Implement cloud-entered RTSP credentials with paired-agent-only delivery.
- Use the existing macOS/MPS machine as the Phase 1 and initial one-camera
  development host.
- Keep video source, inference runtime/device, edge persistence, cloud transport,
  object storage, and secret management behind narrow portability boundaries so
  later Linux/CUDA deployment does not change product or synchronization logic.
- Defer pilot-server purchase, production edge-service packaging, automated
  edge-agent updates and software rollback, backup/restore, CPU fallback, and
  capacity commitments until live one-camera measurements demonstrate what is
  needed. This does not defer Phase 1 cloud deployment rollback or immutable
  configuration-bundle rollback.

**Gate:** A paired edge agent and cloud account can exchange authenticated,
versioned configuration and health data through an outbound-only connection,
without transmitting continuous video; the foundation runs reproducibly on the
existing development host and does not encode macOS/MPS into portable core
contracts.

**Closeout status:** The evidence-backed Phase 1 closeout report is formally
approved at [`audits/PHASE_01_CLOSEOUT_REPORT.md`](audits/PHASE_01_CLOSEOUT_REPORT.md).
The approved Phase 2 plan progressed through P2-028's controlled iPhone/MPS lab
integration. The qualified Phase 2 closeout was approved on 2026-08-30. Its
unpassed fixed-camera qualification was first transferred to Phase 3 entry and
was subsequently reassigned by ED2-003 to the Phase 8 pre-pilot gate so it can
exercise the representative release before permanent server purchase.

---

## Phase 2 — One-Camera Live Vertical Slice

**Detailed plan (founder-approved):**
[`build/PHASE_02_LIVE_VERTICAL_SLICE.md`](build/PHASE_02_LIVE_VERTICAL_SLICE.md)

**Decision register (approved):**
[`architecture/PHASE_02_DECISION_REGISTER.md`](architecture/PHASE_02_DECISION_REGISTER.md)

**Execution backlog:**
[build/PHASE_02_EXECUTION_TICKETS.md](build/PHASE_02_EXECUTION_TICKETS.md)

**Outcome:** Run one real RTSP camera through setup, shadow monitoring, evidence
upload, review, and reporting from the web UI.

- Run the first development slice on the existing macOS/MPS host and measure
  sustained inference throughput, decode behavior, thermals, memory, storage,
  and end-to-end latency before making a hardware purchase.
- Use an opt-in, development-host-only inference overlay to inspect detections,
  tracks, confidence, and zone context during controlled calibration; it is
  disabled by default and never becomes a browser, network, recording, or
  production-runtime feature.
- Harden RTSP ingestion for bounded latency, reconnection, stale frames,
  resolution changes, credential redaction, and explicit health states.
- Record coverage gaps; never count unobserved time as normal or infer an event
  inside a camera outage.
- Reset tracking and affected temporal state after an observation gap.
- Continuously persist events locally and synchronize them idempotently.
- Provide UI flows to register/test a camera, view an approved setup snapshot,
  draw and validate zones, configure the restricted-zone template, preview the
  exact rule, publish immutable versions, and start shadow mode.
- Upload only triggered event clips, their bounded metadata, explicitly requested
  setup snapshots, and event metadata. The local developer overlay never uploads.
- Provide the web review queue, evidence playback, labels, and a minimal scoped
  report.

**Gate:** One external-style camera can run continuously in shadow mode and be
configured and reviewed through the UI without editing JSON or invoking a
developer script.

**Closeout status:** The founder approved the qualified Phase 2 functional
closeout on 2026-08-30. P2-001–P2-028 are complete, including the controlled AWS
verification and authorized iPhone/MPS workflow. P2-029's fixed-camera
eight-observable-hour qualification remains unpassed and unwaived; ED2-003
reassigned it from the original Phase 3 entry position to the Phase 8 pre-pilot
gate. The evidence and exact boundary are recorded in
[`audits/PHASE_02_CLOSEOUT_REPORT.md`](audits/PHASE_02_CLOSEOUT_REPORT.md). No
repository status statement itself authorizes a camera connection or a
production deployment.

---

## Phase 3 — Warehouse Capability and Rights Definition

**Planning status:** The detailed plan and P3-001–P3-006 read-only research
execution were founder-approved and completed on 2026-08-30. The founder
approved P3-007 on 2026-08-31 and approved the completed P3-008 closeout on
2026-09-01. Phase 3 is closed and detailed Phase 4 planning is authorized.
This roadmap does not authorize
implementation, dataset acquisition, training spend, another AWS deployment,
a camera connection, or hardware procurement.

**Detailed planning:**
[`build/PHASE_03_CAPABILITY_RIGHTS_DEFINITION.md`](build/PHASE_03_CAPABILITY_RIGHTS_DEFINITION.md)
defines the approved Phase 3 gate and research controls;
[`build/PHASE_03_EXECUTION_TICKETS.md`](build/PHASE_03_EXECUTION_TICKETS.md)
breaks the work into eight tickets. P3-001–P3-008 are complete and the founder
approved the Phase 3 closeout on 2026-09-01.

**Outcome:** Fix the commercially defensible warehouse capability target before
training a model or committing the product to hardware.

- Select the ten initial warehouse presets based on customer value,
  observability, and reusable capability rather than filling an arbitrary count.
- Map those presets to required entities, model outputs, VPD primitives,
  configuration questions, evidence, metrics, and acceptance evidence.
- Inventory candidate datasets, annotations, pretrained weights, frameworks,
  and training tools with their commercial rights, restrictions, provenance,
  and required notices.
- Choose the model/training licensing path and define independent offline
  evaluation without claiming real-site performance.
- Preserve the industry-neutral execution contracts; warehouse vocabulary,
  model packages, and presets remain separable product layers.

**Gate:** Passed on 2026-09-01. P3-007 approved the ten-preset catalogue,
capability matrix, model and technical data direction, evaluation plan, and
local-first/no-spend boundary; P3-008 independently reviewed and closed the
phase. Detailed Phase 4 planning is authorized. No permanent server is
purchased and no model training begins at this gate.

---

## Phase 4 — Warehouse Model Development

**Planning status:** The detailed model-development plan and dependency backlog
were founder-approved on 2026-09-02. P4-001–P4-011 are committed. On
2026-09-10, founder-approved P4-009A retired SH17 and admitted Construction-PPE;
the earlier P4-010–P4-012 artifacts remain historical. P4-010A strict adapter
validation is complete as `a3af20a`, and P4-010B replacement characterization
is complete as `3e33fda`. P4-011A replacement dependency analysis is complete
as `c237070`. P4-012A's replacement audit plan is implemented and reproduced
locally, with founder acceptance and commit pending; P4-012B must execute that
frozen plan to reach the remaining semantic evidence boundary.
The backlog now contains twenty-nine ticket identities: the original 23 plus
six small substitution/catch-up tickets. Objective corpus measurement,
dependency/similarity grouping and structured semantic audit remain separately
reviewable. Later Phase 4 execution remains ticket-gated;
no additional external input acquisition, training, spend or deployment is
authorized.

See
[`build/PHASE_04_WAREHOUSE_MODEL_DEVELOPMENT.md`](build/PHASE_04_WAREHOUSE_MODEL_DEVELOPMENT.md)
and [`build/PHASE_04_EXECUTION_TICKETS.md`](build/PHASE_04_EXECUTION_TICKETS.md).

**Outcome:** Produce a reproducible, versioned warehouse model-artifact set that
supplies the approved Phase 3 model-task outputs on approved data.

- Prepare only approved datasets and annotation mappings.
- Train or fine-tune through a reproducible pipeline with separate training,
  validation, and held-out evaluation data.
- Record dataset, code, configuration, weight, class-map, metric, limitation,
  license, and artifact provenance for every candidate release.
- Keep model releases independent of template and deployment releases.
- Use temporary, usage-based training compute only when separately authorized;
  do not purchase the permanent site server in this phase.

**Gate:** One exact, approved model-package release reproducibly identifies the
independently versioned model artifacts that together provide the required
model-task outputs on held-out data with documented limitations. This is offline
evidence, not an activation, capacity, pilot, or production-accuracy claim.

---

## Phase 5 — Ten-Rule Multi-Rule Product

**Outcome:** Turn the approved model-package release and capability matrix into
an intuitive recorded-video product with ten selectable warehouse presets.

- Add only the shared temporal and spatial VPD capabilities required by the ten
  presets; do not create template-specific execution forks.
- Allow one camera/source pipeline to evaluate several independently versioned
  procedures without duplicating decode and inference work unnecessarily.
- Provide plain-language preset selection, configuration, zone, preview,
  confirmation, evidence, and review flows.
- Preserve independent procedure lifecycle, state, evidence, audit, and failure
  isolation when several rules share one source.
- Validate the complete multi-rule workflow with controlled recorded video.

**Gate:** All ten approved presets compile into the canonical VPD, are
configurable through the product UI, and pass their recorded-video acceptance
evidence; one source can run multiple selected presets without an execution-code
fork. This does not establish real-site reliability.

---

## Phase 6 — Platform Portability and Provisional Hardware Requirements

**Outcome:** Demonstrate that the representative warehouse workload is portable
beyond the development Mac and define a provisional hardware envelope without
buying the permanent pilot server.

- Qualify reproducible Linux/CUDA packaging and explicit accelerator behavior
  on temporary or usage-based compute.
- Replay representative recorded streams and simultaneous rule mixes to measure
  relative decode, inference, memory, storage, and recovery demand.
- Produce a hardware requirement range, shortlist, and cost envelope while
  avoiding a production capacity claim.
- Retain portable source, model, persistence, and cloud boundaries rather than
  introducing candidate-hardware-specific product logic.

**Gate:** The representative workload runs reproducibly on temporary Linux/CUDA
compute and yields a reviewable candidate-server shortlist. No permanent server
is purchased and no six-camera production claim is made.

---

## Phase 7 — Pilot Operations Readiness

**Outcome:** Complete the product and operating controls needed before exposing
an external warehouse to a pilot.

- Complete separately assignable operational responsibilities and the procedure
  lifecycle through shadow, reporting-only, active, pause, revalidation, and
  archive.
- Add sampled normal-period review, per-camera/procedure validation metrics, and
  owner approval before activation.
- Implement SMS only for approved active procedures, including delayed-event
  disclosure and no heartbeat SMS.
- Complete configurable retention/deletion, evidence-access audit,
  backup/restore, diagnostics, update/rollback, onboarding, support, and incident
  procedures.
- Verify these controls through synthetic and recorded workflows without an
  external pilot or permanent-server purchase.

**Gate:** The software and operating procedures satisfy the internal pilot
readiness review, with no unresolved critical/high safety, security, privacy,
or data-integrity finding. External activation remains unauthorized.

---

## Phase 8 — Pre-Pilot Release and Temporary-Hardware Qualification

**Outcome:** Qualify the complete representative release on temporary,
borrowed, rented, or returnable candidate hardware before permanent purchase.

- Complete the carried P2-029 eight-observable-hour fixed-camera qualification
  using the representative Phase 3–7 model, multi-rule, and operational
  workload while preserving its duration, fault, privacy, safe-measurement, and
  no-false-coverage conditions.
- Verify the fixed-camera user journey, reconnect/restart/cloud-outage fault
  matrix, security/privacy gates, update/rollback, backup/restore, and current
  AWS cleanup/cost posture.
- Measure up to six representative concurrent camera workloads with explicit
  per-camera isolation and honest headroom on candidate hardware.
- Reject unsuitable hardware without turning provisional measurements into a
  capacity or availability promise.

**Gate:** A candidate server class and the complete release pass the pre-pilot
qualification with traceable safe evidence. No permanent server has yet been
purchased and no customer pilot has begun.

---

## Phase 9 — Permanent Pilot-Server Procurement and Acceptance

**Outcome:** Make the final major pre-pilot infrastructure purchase only after
the candidate class has passed Phase 8.

- Select and purchase the proven server configuration within an approved budget.
- Install the exact versioned software/model/configuration delivery path and
  reproduce the relevant Phase 8 acceptance checks on the purchased unit.
- Record asset, warranty/return, recovery, update, support, and operating-cost
  information without embedding one vendor into product contracts.

**Gate:** The permanent pilot server reproduces the approved workload and
recovery envelope. Purchase does not by itself authorize a customer deployment.

---

## Phase 10 — Controlled Single-Site Pilot

**Outcome:** One qualified warehouse operates the product through the standard
onboarding, validation, approval, event, evidence, and support workflows.

- Install the accepted site server and configure authorized fixed cameras.
- Begin every camera-procedure pair in shadow mode and use reviewed candidate
  events plus sampled normal periods to measure reliability.
- Calibrate and approve each pair independently; activate only procedures that
  meet the approved criteria and retain explicit human ownership.
- Verify correct or clearly delayed SMS behavior, coverage gaps, retention,
  recovery, support, and incident response in the actual operating context.
- Record customer workflow, review burden, limitations, and evidence of value.

**Gate:** One external warehouse operates at least one validated procedure
without routine engineering intervention and without a critical safety,
security, privacy, or data-integrity finding.

---

## Phase 11 — Operational Intelligence

**Outcome:** Managers can use accumulated observations to make and verify
warehouse operating decisions.

- Add event-log filtering by facility, camera, procedure, zone, shift, and date.
- Add duration distributions, congestion/queue trends, dock comparisons,
  uncertainty and coverage reporting, and compatible-period comparisons.
- Preserve strict separation between observed facts, deterministic
  calculations, and estimates based on customer-supplied assumptions.
- Add scheduled warehouse reports and CSV/PDF export.
- Identify definition, profile, model, and coverage changes that affect trend
  comparability.

**Gate:** A site manager can create a weekly operational report without
engineering assistance and trace every metric to its source events and
configuration versions.

---

## Phase 12 — Multi-Site Commercial Hardening

**Outcome:** Operate a secure, supportable warehouse product across multiple
facilities and customers.

- Harden tenant and facility isolation and complete the external security
  review.
- Add centralized fleet health, staged agent/model/config releases, rollback,
  and compatibility enforcement.
- Support multiple facilities per organization and increased measured camera
  capacity without cross-camera identity tracking.
- Add disaster recovery, service objectives, cost allocation, data export,
  retention enforcement, consent, and customer offboarding.
- Add customer-selected warehouse-system integrations only after pilot demand
  identifies the first required systems.
- Validate repeatable onboarding, support burden, unit economics, and expansion
  from one facility to another.

**Gate:** A production customer can expand a validated warehouse procedure to a
second facility through the standard product and operations process, with no
template-specific execution fork and no critical security finding.

---

## Phase 13 — Guided Custom-Request Compiler

**Outcome:** A warehouse user can describe a supported visual procedure in
natural language and produce the same confirmed VPD used by presets.

- Perform observability and objectivity checks before compilation.
- Ask targeted questions for missing entities, zones, timing, sequence,
  exceptions, evidence, and actions.
- Reject or reframe unsupported intent, identity, productivity, causation, and
  safety-critical control requests.
- Compile only through a supported primitive and model-capability allowlist.
- Preserve the original request, clarifications, warnings, and transformations.
- Show a deterministic plain-language preview and require Procedure Owner
  confirmation before shadow mode.
- Test accepted, clarification-required, rejected, adversarial, and
  semantically equivalent requests.

**Gate:** A user can configure a novel but supported warehouse rule without
selecting a preset, and the resulting VPD passes the same validation and shadow
workflow as a preset.

---

## 5. 2026-08-30 roadmap amendment and legacy phase references

The founder approved this higher-granularity sequence to finish the licensed
warehouse model, ten-rule product, and operating controls before permanent
server purchase. It continues every completed Phase 0–2 contract and does not
rewrite their implementation history.

Earlier documents may retain historical references to the roadmap in force when
they were approved. Current ownership is:

- prior Phase 3 pilot capability is divided across current Phases 5–10;
- prior Phase 4 model/template expansion begins in current Phases 3–5 and
  continues only through evidence-backed later promotions;
- prior Phase 5 operational intelligence is current Phase 11;
- prior Phase 6 guided compilation is current Phase 13; and
- prior Phase 7 multi-site commercial hardening is current Phase 12.

Under founder decision ED2-003, P2-029 remains unpassed and unwaived but is no
longer a Phase 3 entry gate. Its preserved fixed-camera, duration, fault,
privacy, and safe-measurement obligations move to Phase 8, where they must
exercise the representative release workload before the Phase 9 permanent
server purchase. Phase 3–7 work may not use this reassignment to claim live
camera, capacity, pilot, or production evidence.

---

## 6. Explicitly deferred

- Cross-industry product packages
- Mobile application
- Proprietary cameras or proprietary edge hardware
- On-premises-only evidence mode unless promoted by a customer requirement
- Facial recognition or cross-facility person identity
- Employee productivity scoring or automatic discipline
- Safety-critical machine control
- Unlimited arbitrary visual requests
- Third-party template marketplace
- Cloud-provider commitment before the relevant phase build plan
- Automated billing and speculative third-party integrations
