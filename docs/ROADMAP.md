# Product Roadmap

**Product:** Warehouse Visual Procedure Compiler
**Date:** 2026-08-06
**Updated:** 2026-08-30
**Status:** Approved high-level sequence; Phase 1 and qualified Phase 2 closeouts formally approved; Phase 3 detailed planning authorized and each implementation phase requires its own build plan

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

## 3. Initial preset catalogue

The first pilot catalogue contains four templates selected because they reuse
base detector outputs and a small set of VPD primitives:

1. **Person in a configured restricted zone** — optional schedule and minimum
   presence duration; the v1 forklift-aisle setup is one configuration.
2. **Excessive dock vehicle dwell** — truck/car presence in a dock zone beyond
   a configured target duration.
3. **Vehicle queue threshold** — truck/car count in a configured approach or
   yard zone at or above a configured count for a configured duration.
4. **Personnel congestion threshold** — person count in a configured zone
   above a configured limit for a configured duration.

The catalogue is not held to an arbitrary template count. A new template is
easy only when its entities, model outputs, VPD operators, configuration,
evidence, and reporting semantics already exist. Otherwise the missing shared
capability is built and validated first. Every promoted template requires
acceptance criteria and shadow validation at a real camera.

---

## 4. Phase sequence

```text
Phase 0  v1 baseline and closeout
   ↓
Phase 1  production platform foundation
   ↓
Phase 2  one-camera live vertical slice
   ↓
Phase 3  pilot-ready single-site product
   ↓
Phase 4  VPD, template, and model capability expansion
   ↓
Phase 5  operational intelligence
   ↓
Phase 6  guided custom-request compiler
   ↓
Phase 7  multi-site commercial hardening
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
The approved Phase 2 plan has progressed through P2-028's controlled iPhone/MPS
lab integration. The qualified Phase 2 closeout was approved on 2026-08-30;
the fixed-camera qualification transferred intact to the Phase 3 entry gate.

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
verification and authorized iPhone/MPS workflow. P2-029's unchanged fixed-camera
eight-observable-hour qualification is transferred—not passed or waived—to the
mandatory Phase 3 entry gate. The evidence and exact boundary are recorded in
[`audits/PHASE_02_CLOSEOUT_REPORT.md`](audits/PHASE_02_CLOSEOUT_REPORT.md). No
repository status statement itself authorizes a camera connection or a
production deployment.

---

## Phase 3 — Pilot-Ready Single-Site Product

**Planning status:** Detailed planning is authorized by the qualified Phase 2
closeout. Before pilot-server selection or purchase, Linux/CUDA qualification
on the selected host, multi-camera capacity work or claims, or an external
pilot, complete the transferred P2-029 fixed-camera qualification and record its
safe aggregate measurements, fault results, AWS cleanup/cost posture, and
hardware constraints.

**Outcome:** A warehouse can operate the product on the standardized site
server with up to six cameras and the approved initial catalogue.

- Complete the transferred fixed-camera qualification, select and purchase the
  pilot-server class from its live measurements,
  then qualify Linux/CUDA packaging and explicit accelerator behavior.
- Support up to six concurrent fixed cameras with measured capacity and
  per-camera isolation.
- Add the remaining initial templates through shared `PRESENT`, `ENTERED`,
  `COUNT`, schedule, and duration semantics.
- Complete the procedure lifecycle: draft, configuration, confirmation,
  shadow, reporting-only where permitted, active, paused, revalidation, and
  archived.
- Add sampled normal-period review and per-camera/procedure validation metrics.
- Require Procedure Owner approval before activation.
- Send SMS only for active procedures; record attempts and delivery state.
- Mark event SMS as delayed when delivery occurs more than three minutes after
  the edge-recorded occurrence time. Do not send heartbeat SMS.
- Add health and coverage-gap UI, customer-configurable retention/deletion,
  evidence access audit, backup/restore, update/rollback, and operational
  diagnostics.
- Provide installation, camera qualification, onboarding, support, and incident
  procedures for the pilot.

**Gate:** One external warehouse can configure up to six cameras, validate at
least one camera-procedure pair in shadow mode, approve it, receive correctly
timed or clearly delayed SMS events, review evidence, and operate without
routine engineering intervention.

---

## Phase 4 — VPD, Template, and Model Capability Expansion

**Outcome:** Expand warehouse coverage through reusable capabilities rather
than template-specific code.

- Maintain a capability matrix mapping templates to entities, model outputs,
  VPD operators, configuration questions, evidence, metrics, and tests.
- Add temporal and spatial primitives in validated increments: occupancy,
  entry/exit, stationary/moving, proximity, direction, and multi-step state
  transitions.
- Promote additional templates only when customer value and observability are
  established.
- Build warehouse-specific detector/fine-tuning capabilities for PPE,
  forklifts, pallets, and other validated needs, with dataset rights,
  evaluation, versioning, rollback, and per-site qualification.
- Use reviewed examples first for configuration and threshold calibration;
  train adapters or shared models only when simpler corrections are exhausted.
- Keep template definitions independent of model and deployment releases.

**Gate:** Each promoted template compiles into the canonical VPD without an
execution-code fork and passes its shadow-validation criteria on at least one
qualified real site.

---

## Phase 5 — Operational Intelligence

**Outcome:** Managers can use the accumulated observations to make and verify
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

## Phase 6 — Guided Custom-Request Compiler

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

## Phase 7 — Multi-Site Commercial Hardening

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

## 5. Explicitly deferred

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
