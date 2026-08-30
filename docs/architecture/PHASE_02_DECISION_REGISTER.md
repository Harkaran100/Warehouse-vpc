# Phase 2 Architecture Decision Register

**Planning checkpoint:** Founder-decision closeout before P2-001 technical security design
**Version:** 0.9
**Date:** 2026-08-30
**Status:** Qualified Phase 2 functional closeout approved 2026-08-30; ED2-003 retains P2-029 as unpassed/unwaived and reassigns its representative qualification to the Phase 8 pre-pilot gate; Phase 3 detailed planning authorized only
**Parent plan:** [`../build/PHASE_02_LIVE_VERTICAL_SLICE.md`](../build/PHASE_02_LIVE_VERTICAL_SLICE.md)
**Phase 1 closeout:** [`../audits/PHASE_01_CLOSEOUT_REPORT.md`](../audits/PHASE_01_CLOSEOUT_REPORT.md)
**Phase 1 decision register:** [`PHASE_01_DECISION_REGISTER.md`](PHASE_01_DECISION_REGISTER.md)

## 1. Purpose and authority

This register isolates the decisions needed to make the Phase 2 one-camera
live vertical-slice plan executable. It does not authorize a live RTSP
connection, a camera purchase, a customer deployment, Phase 2 implementation,
or a release action. Those require the approved decisions below and the
separate execution work that follows.

The product foundation, product specification, roadmap, approved Phase 1
architecture, and Phase 1 closeout remain higher authority. A decision recorded
here must preserve the Phase 1 identity, tenant, secret, idempotency, retention,
and continuous-video boundaries. Any later material change requires an
amendment with its reason, privacy/security/cost impact, migration impact, and
founder approval.

## 2. Carry-forward constraints already approved

These are binding inputs, not new decisions to reopen in Phase 2.

| Constraint | Source and Phase 2 consequence |
|---|---|
| One fixed authorized RTSP/H.264 camera on the existing Apple Silicon/macOS/MPS host | Product specification Section 4.3 and Phase 1 HD-008. Phase 2 measures one camera before any pilot-server selection; it does not add CPU fallback, Linux/CUDA qualification, or multi-camera capacity. |
| Edge execution and cloud control | Roadmap Sections 2.1–2.3. Decode, inference, tracking, VPD execution, and initial evidence capture remain on the warehouse LAN. The browser/cloud never receive continuous frames. |
| No continuous video transfer | NFR-027 and NFR-040–NFR-042. Only event clips, event metadata, review labels, and expressly requested setup snapshots may cross the site boundary through the existing bounded object-delivery path. |
| Secret and trust boundaries | Phase 1 HD-006/HD-007 and TD-004/TD-005. RTSP credentials remain write-only in the UI, Secrets Manager-backed in cloud, Keychain-backed on the current host, and available only to the paired installation. |
| Versioned, tenant-scoped configuration | Phase 1 P1-023–P1-025. A live configuration is a new compatible versioned representation; it cannot reinterpret a `NON_LIVE` bundle, bypass acknowledgement, or let browser selection become authority. |
| Stream-session identity and durable delivery | `IDENTITY_AND_DELIVERY_RETRY.md` and TD-013. A continuous observable connection has one stream session; reconnect or another observation discontinuity creates a new session, resets tracker/evaluator state, and preserves exact outbox retry semantics. |
| Fixed retention and evidence access | Phase 1 P1-031/P1-039. Existing verified event-clip and setup-snapshot object kinds, 30-day object retention, 12-month metadata retention, and audited version-specific playback grants are reused. |
| Shadow-only Phase 2 | Roadmap Phase 2 and FR-048–FR-049. Candidate events may be reviewed, but no `ACTIVE` procedure, SMS, external action, automatic discipline, facial recognition, or identity recognition is permitted. |

## 3. Decisions required before the plan becomes executable

### HD2-001 — Controlled camera environment and compatibility envelope

**Decision:** Approved 2026-08-22. Use a controlled iPhone lab stream during
Phase 2 development. The iPhone is mounted and continuously powered on the
same private LAN as the existing Apple Silicon/macOS/MPS host. It is a
development/integration source, not the final evidence that the fixed-camera
warehouse workflow is complete. Final Phase 2 validation requires one
organization-authorized fixed private-LAN camera.

**Compatibility envelope:** Require RTSP-over-TCP and H.264 for the first
slice, with no audio subscription, decoding, buffering, analysis, transfer, or
storage and no ONVIF discovery/provisioning, port-forwarding, public camera
exposure, or browser-to-camera connection. A camera may advertise an audio
track when it cannot disable one, but the connector must select video only and
must fail closed if any audio track is subscribed. This audio enforcement was
clarified by founder approval on 2026-08-26. The camera’s endpoint,
credentials, serial number, IP address, and any footage stay out of the
repository, tests, logs, diagnostics, and planning documents. A private
operator intake record holds the approved camera owner, physical view, network
reachability, codec/resolution/FPS observations, and consent/authority to
observe the area.

**Why it matters:** Camera protocol, network ownership, permitted footage, and
the ability to reproduce a disconnect/resolution test determine both the live
adapter and the safety test design. The prior `RtspFrameSource` is not itself a
supported live product path: it has only basic reconnect behavior and no
coverage-gap, session, configuration, or durable-operation contract.

**Implementation consequence:** The live source must be built against the
portable source/configuration/session interfaces, not iPhone-specific behavior.
Automated tests use fake sources, the iPhone exercises real live integration,
and the fixed camera closes the Phase 2 acceptance gate. No credential or
endpoint is committed to this repository.

### HD2-002 — Real-footage and setup-snapshot data boundary

**Decision:** Approved 2026-08-22. Use the existing Phase 1 data boundary for
the first live slice: continuous video remains local and is never uploaded;
only triggered event clips and an administrator's explicit setup-snapshot
request may upload through the existing exact-size/type/digest-verified
evidence path. Retain event clips and setup snapshots for 30 days and evidence
metadata for 12 months.

**Implementation consequence:** Each uploaded object remains encrypted,
tenant/facility/camera scoped, and available only through audited
version-specific playback grants. The decision register does not reopen separate
product constraints on training, facial recognition, or identity use; those
remain governed by the higher-authority product documents.

**Why it matters:** Phase 2 introduces actual camera pixels and must not let a
convenient setup or debug path broaden Phase 1’s narrow evidence boundary.

### HD2-002A — Development-only local inference overlay

**Decision:** Approved 2026-08-22. Phase 2 may provide an opt-in graphical
overlay on the existing macOS/MPS development host. It is a local developer
calibration and diagnosis aid: it renders already-decoded, already-inferred
frames with detection/tracker boxes, labels, model confidence, and applicable
zone context while a developer observes the edge process.

**Boundary:** The overlay is disabled by default and may be enabled only by an
explicit host-local development setting. It is a process-local desktop window,
not a service: it has no listener, socket, browser endpoint, remote-control
API, cloud configuration field, or cloud telemetry stream. The application does
not record, cache, export, upload, or log preview frames. It receives frames
through a bounded best-effort post-inference path, so a slow, failed, or closed
window drops preview work rather than delaying decode, inference, event
evaluation, evidence finalization, or shutdown. RTSP credentials and source
URLs are never rendered or logged.

**Interpretation:** This is not a production feature or a later-phase support
commitment. It does not change the event/evidence policy, train or fine-tune a
model, or make a model score a calibrated probability. It helps developers
choose and document operational detection/event thresholds from controlled
observations; those choices still require measured false-positive and
false-negative evidence.

**Implementation consequence:** P2-013 owns the isolated visualizer and its
negative tests. Normal and final-acceptance runtime modes remain overlay-free;
the browser continues to receive only bounded setup snapshots, verified event
evidence, and operational state.

### HD2-003 — Live monitoring control and recovery policy

**Decision:** Approved 2026-08-22. A current Site Administrator explicitly
requests `SHADOW` start and explicitly pauses monitoring through the
authenticated UI. The paired edge polls and acknowledges the immutable live
configuration; it never accepts an inbound browser command.

**Recovery policy:** A monitoring request may resume automatically after a
process restart or bounded RTSP reconnect only while the last acknowledged
live configuration still requests `SHADOW` and remains valid: pairing,
credential, configuration capability, profile/frame-space, host admission,
and safety conditions must all pass. An explicit pause never resumes
automatically. Credential, configuration, pairing, disk-reserve, or startup
failure blocks monitoring visibly rather than falling back or retrying
indefinitely.

Every reconnect or restart creates a new stream session, records a coverage
gap, resets session-scoped tracking/VPD state, and produces no inferred event
for unobservable time. The UI must distinguish the administrator's requested
state from the edge's acknowledged operational state and recovery/block reason.

**Why it matters:** The choice determines whether a later recovery can silently
resume observation, what administrators must explicitly acknowledge, and how to
avoid treating an outage as normal coverage.

### HD2-004 — Minimum user roles for the live workflow

**Decision:** Approved 2026-08-23. Phase 2 introduces no new human role types.
The existing tenant/facility-scoped Site Administrator temporarily performs
camera setup, W-SAF-004 confirmation, shadow start/pause, and event review for
the one-camera shadow slice. Organization Administrator authority remains as
already defined by Phase 1; this decision does not broaden scope.

**Required controls:** This is a temporary implementation of the Procedure
Owner and Event Reviewer *responsibilities*, not their removal. The Site
Administrator must make separate, explicit, audited actions to confirm the
exact immutable W-SAF-004 configuration before shadow start and to submit the
existing two-step event-review result. The confirmation, start/pause request,
and review action must each retain actor, time, tenant/facility/camera scope,
and applicable configuration/event/evidence identities. A camera change,
configuration publication, or start request cannot silently stand in for
procedure confirmation; a review cannot alter the original event.

No Site Administrator may read RTSP plaintext, issue a direct edge command, or
broaden tenant/facility scope. Phase 7 must revisit whether operational practice
requires separately assignable Procedure Owner and Event Reviewer roles.

**Why it matters:** The product workflow still requires procedure confirmation
before shadow mode and an independently meaningful review step. This decision
keeps those gates and their audit evidence while avoiding a premature role-model
expansion for a one-camera, shadow-only evaluation.

### HD2-005 — Measurement window and success interpretation

**Decision:** Approved 2026-08-23. Run at least one controlled, shift-length
shadow exercise with a minimum of eight observable hours on the existing Apple
Silicon/macOS/MPS development host. Development integration may use the approved
iPhone lab source, but the final acceptance exercise uses the authorized fixed
private-LAN camera required by HD2-001.

**Required exercise:** Include safe, deliberate bounded reconnect, restart,
cloud-outage, resolution-change, credential-revocation, and pause/resume tests.
Record decode cadence, inference throughput, end-to-end event/evidence latency,
MPS memory/thermal observations, local disk/outbox growth, coverage-gap time,
and cloud synchronization behavior. Compare measurements to NFR-008 (event
within 60 seconds), NFR-012 (disconnection visible within five minutes), and
NFR-014 (unobserved time is marked).

**Interpretation:** The laptop is the Phase 2 inference host to be measured,
not a claim that it has server-GPU throughput. It must use MPS and fail visibly
rather than silently falling back to CPU. Insufficient sustained cadence,
latency, memory, or thermal headroom is a valid Phase 2 finding for Phase 3
hardware selection.

**Boundary:** Results inform Phase 3 hardware selection only. They do not
authorize a server purchase, claim multi-camera capacity or 99.5% availability,
or establish model accuracy/performance for activation.

**Current assignment:** ED2-003 supersedes this workload/host/phase assignment.
The preserved exercise now qualifies the representative release on temporary
candidate hardware in Phase 8 before Phase 9 permanent procurement.

## 4. Execution disposition after the iPhone lab gate

### ED2-001 — Defer P2-029 and issue an interim P2-030 report

**Status:** Historical interim disposition; superseded by ED2-002 on 2026-08-30.

**Decision:** Approved 2026-08-29. The founder directed that P2-029's
fixed-camera eight-observable-hour exercise be deferred and that P2-030 proceed
only far enough to produce an evidence-backed interim report.

**Effect:** P2-029 remains an approved, executable ticket and retains every
fixed-camera, duration, fault, measurement, privacy, and safe-aggregate
acceptance condition. It is not cancelled, passed, or waived. P2-030 may record
the work proven through P2-028, current limitations, open security-matrix rows,
AWS cleanup posture, and exact conditions for resuming the final gate.

**Closure boundary:** The interim report cannot mark Phase 2 complete, record
final founder acceptance, select or purchase Phase 3 hardware, claim sustained
fixed-camera behavior or capacity, or authorize Phase 3 implementation. Final
P2-030 acceptance still depends on successful P2-029 evidence and a separate
founder closeout decision.

**Why it matters:** This allows the completed work to be summarized now without
turning missing fixed-camera evidence into an implied success or losing the
gate needed for later hardware and pilot decisions.

### ED2-002 — Close the functional slice and transfer fixed-camera qualification

**Current status:** Historical closeout assignment; its Phase 3 ownership is
superseded by ED2-003 without changing the qualified Phase 2 closeout.

**Decision:** Approved 2026-08-30. Close Phase 2 as the successfully verified
functional live slice through P2-028 and complete P2-030 under this amended
boundary. Transfer P2-029's complete fixed-camera eight-observable-hour scope,
fault matrix, safe measurements, privacy conditions, and acceptance criteria to
the mandatory Phase 3 entry qualification.

**Evidence basis:** The authorized P2-028 workflow proved protected RTSP/H.264
admission, setup, immutable zone/procedure configuration, MPS-only monitoring,
triggered evidence, cloud delivery, review, pause, coverage gaps, reconnect,
restart, and cloud-interruption recovery. It did not prove sustained behavior
on a permanently installed camera or supply hardware/capacity measurements.

**Transfer rule:** P2-029 is not passed, cancelled, or waived. Its affected
security-matrix and non-functional rows remain unverified. Before pilot-server
selection or purchase, Linux/CUDA qualification on the selected host,
multi-camera capacity work or claims, or an external pilot, the Phase 3 entry
record must satisfy the original P2-029 acceptance criteria and record current
AWS cleanup/cost posture.

**Authorization boundary:** This decision authorizes detailed Phase 3 planning
only. It does not authorize Phase 3 implementation, another live connection or
AWS mutation, hardware purchase, production use, active alerts, a customer
pilot, or a release.

**Why it matters:** Phase 2 can close on the functionality it actually proved
without pretending the missing longevity and fixed-camera evidence exists. The
measurement stays attached to the decisions that depend on it.

### ED2-003 — Reassign the carried qualification after roadmap expansion

**Decision:** Approved 2026-08-30. Preserve the qualified Phase 2 closeout and
every P2-029 fixed-camera, eight-observable-hour, fault, privacy,
safe-measurement, and no-false-coverage obligation, but reassign that
qualification from Phase 3 entry to the Phase 8 pre-pilot release gate.

**Reason:** The approved roadmap now defines the licensed warehouse capability,
develops the representative model, builds the ten-rule multi-rule product, and
completes software operations readiness before permanent infrastructure
purchase. Measuring only the legacy MPS/W-SAF-004 workload before those changes
would not provide sound evidence for the eventual server decision.

**Updated workload and host boundary:** Phase 8 applies the preserved P2-029
exercise to the representative Phase 3–7 model, multi-rule, and operational
release on temporary, borrowed, rented, or returnable candidate hardware. This
supersedes only the legacy workload, host, and phase assignment. It does not
weaken the original authority intake, duration, fault matrix, privacy,
safe-aggregate evidence, coverage-gap, or no-premature-claim conditions.

**Procurement boundary:** Phases 3–7 may define a provisional hardware envelope
and use separately authorized temporary compute, but they do not purchase the
permanent pilot server or claim real-camera, six-camera, availability, pilot, or
production performance. Phase 9 may purchase the permanent server only after a
candidate class passes Phase 8. A customer pilot remains Phase 10 work.

**Historical integrity:** ED2-002 remains the record of how Phase 2 was closed.
ED2-003 is a later ownership amendment; P2-029 is still not passed, cancelled,
or waived.

## 5. Decision closeout rule

Every currently required HD2 decision, the qualified functional-closeout
amendment, and the later roadmap reassignment have a recorded founder answer.
The commit-sized execution backlog is
recorded in
[PHASE_02_EXECUTION_TICKETS.md](../build/PHASE_02_EXECUTION_TICKETS.md), whose
work packages retain the recorded footage, local-preview, authority,
camera-connectivity, recovery, and measurement boundaries. The P2-001 ticket
there owns the technical threat model and verification matrix; it does not
reopen a founder decision. The roadmap amendment authorizes detailed Phase 3
planning only; it does not authorize implementation, dataset acquisition or
training spend, an RTSP connection, an AWS mutation, temporary compute, a camera
or server purchase, or a customer deployment.
