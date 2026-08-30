# Phase 2 — One-Camera Live Vertical Slice

**Parent roadmap:** [`../ROADMAP.md`](../ROADMAP.md)
**Version:** 0.8
**Date:** 2026-08-30
**Status:** Qualified functional closeout approved; P2-001–P2-028 and P2-030 complete; ED2-003 preserves P2-029 as unpassed/unwaived and reassigns its representative exercise to Phase 8
**Entry gate:** [`PHASE_01_CLOSEOUT_REPORT.md`](../audits/PHASE_01_CLOSEOUT_REPORT.md)
**Decision register:** [`../architecture/PHASE_02_DECISION_REGISTER.md`](../architecture/PHASE_02_DECISION_REGISTER.md)
**Governs:** The completed Phase 2 functional one-camera live slice and the preserved boundaries of the fixed-camera qualification now assigned to Phase 8

## 1. Purpose

Phase 2 turns the verified Phase 1 platform foundation into one complete,
controlled live-camera workflow. It does not turn the system into a pilot-ready
fleet product. The slice begins with one authorized fixed RTSP/H.264 camera and
ends with an authorized user viewing/reviewing only bounded evidence and a
scoped report through the web UI.

The Phase 1 foundation already proves tenant scope, pairing, protected RTSP
credential delivery, immutable configuration, durable local state, idempotent
event/evidence delivery, health, retention, and a minimum administration UI.
Phase 2 must use those boundaries. It must not reconnect a browser directly to
the camera, put a credential in a configuration bundle, create a second
outbox/evidence pipeline, or enable continuous upload.

## 2. Outcome and gate

**Outcome:** One paired agent on the existing Apple Silicon/macOS/MPS host can
receive an acknowledged immutable live-shadow configuration for one authorized
fixed camera, connect locally using its protected credential, validate a setup
snapshot and camera-specific zone, continuously run W-SAF-004 in `SHADOW`,
record explicit coverage gaps, sync only bounded event evidence/metadata, and
let scoped users review evidence and a minimal report in the web UI.

**Phase gate:** A user can complete the following without editing JSON or
running a developer pipeline script: select the paired agent and registered
camera, test its source, explicitly request/approve a setup snapshot, draw and
validate a zone, confirm W-SAF-004 shadow configuration, start/pause shadow
monitoring, see truthful camera/agent/coverage state, review a candidate event,
and view a scoped result. Raw video never leaves the site; every discontinuity
is visible and cannot produce an inferred event.

## 3. Entry conditions

Implementation starts only when:

1. the Phase 1 closeout remains approved;
2. every decision in the Phase 2 decision register is founder-approved;
3. a private camera intake record identifies the authorized camera owner,
   physical view, network boundary, codec observations, and data authority—no
   endpoint, credential, customer identifier, or footage is committed here;
4. the selected installation is paired, current, and passes the existing MPS
   capability and protected-local-store admission checks;
5. the selected camera has a valid protected credential and no unresolved
   revocation/configuration/edge recovery condition; and
6. the implementation plan identifies a safe controlled test method for source
   loss, reconnect, resolution change, cloud outage, restart, and shutdown.

The founder decision gate is now satisfied. These conditions remain entry
requirements for each later implementation ticket; no ticket may open an RTSP
source or connect to a camera until its own approved execution scope permits it.

## 4. Scope

### 4.1 In scope

- A controlled iPhone RTSP/H.264 lab stream for development/integration and one
  authorized fixed private-LAN RTSP/H.264 camera for final validation, both
  using one paired edge installation on the existing macOS/MPS development host.
- A continuous live-shadow execution adapter hosted by the existing
  `EdgeSupervisor`, with bounded connection/reconnect, explicit stream-session
  boundaries, timestamp policy, and cooperative shutdown.
- An opt-in, local-only developer overlay on the development host for observing
  already-inferred frames, detections/tracks, model confidence, and zone
  context while calibrating the live slice. It is disabled by default and has
  no browser, network, recording, upload, or production-runtime path.
- Versioned, immutable live configuration and capability negotiation that reuse
  the Phase 1 delivery, acknowledgement, rollback, and prior-active-bundle
  semantics without changing a Phase 1 `NON_LIVE` bundle’s meaning.
- Camera source test, explicit setup snapshot capture, immutable
  camera-specific location profile/zone configuration, and W-SAF-004 shadow
  start/pause workflow through the existing authenticated UI/API/client shape.
- Durable local live-event/evidence/outbox creation; existing idempotent cloud
  event/evidence delivery and verified, scoped playback grants.
- Camera-operation and coverage-gap state, truthful health/UI projection,
  audit records, one event-review flow, and a minimal scoped report.
- Measurement of one-camera decode, inference, latency, memory/thermal, disk,
  outbox, coverage, and cloud synchronization behavior.
- Unit, contract, migration, isolated-cloud, fault, supported-host, and one
  authorized-camera E2E verification that never uploads continuous video.

### 4.2 Explicitly out of scope

- More than one concurrent live camera, a fleet scheduler, capacity guarantees,
  or selection/purchase of pilot hardware.
- Linux/CUDA qualification, CPU fallback, production daemon packaging,
  automatic updates/rollback, backup/restore, or a fleet management service.
- `ACTIVE` procedures, SMS, email, webhook, automatic action, discipline, or
  any notification path.
- Additional templates, custom-request compilation, new VPD primitives, model
  fine-tuning, facial recognition, identity recognition, or training on live
  footage.
- ONVIF discovery/provisioning, audio consumption or persistence,
  browser-to-camera streaming, a browser
  live-detection overlay, public camera exposure, and a cloud proxy for raw
  video.
- Customer-configurable retention, on-premises-only playback, multi-facility
  comparison, or a pilot readiness claim.

## 5. Reuse before replacement

| Existing boundary | Phase 2 use | Required addition |
|---|---|---|
| P1-019–P1-022 pairing, mTLS, rotation, revocation | Keep installation-derived authority and outbound-only control flow | A revoked/rotated identity must stop live execution and lose configuration, credentials, upload, and health authority visibly. |
| P1-026–P1-028 credential lifecycle and Keychain store | Obtain the current credential only inside the paired edge process | Build the RTSP client string only in protected process memory; never persist or serialize it. |
| P1-023–P1-025 configuration | Publish/poll/apply/acknowledge immutable bundles and retain prior active state | Add a forward-compatible live-shadow representation/capability; do not reinterpret `NON_LIVE`. |
| `EdgeSupervisor` and runtime admission | Host one long-running adapter under current MPS, lease, recovery, logging, diagnostics, and shutdown rules | Add a continuous adapter; do not turn the unpaired idle runtime into a live system by a flag alone. |
| `EvidenceIdentityContext`, `YoloTracker`, `ProcedureEvaluator` | Reuse stream-session IDs, per-frame tracking, VPD, evidence, and event traceability | Define exact session/reset/coverage handling around source discontinuities. |
| P1-015/P1-029–P1-032 edge outbox and cloud delivery | Reuse transactional local effects, idempotent events, exact evidence grants, and reconciliation | Adapt live finalization into the existing operation shapes; no second sync protocol. |
| P1-031/P1-039 evidence storage/playback | Reuse allowed event-clip/setup-snapshot kinds, verified manifests, retention, and audited download grants | Add UI/API projection and an edge snapshot request flow, retaining the exact type/size/digest checks. |
| P1-035/P1-038 operations views and generated UI client | Reuse server-side scope, current health, audit, configuration status, and static-client generation | Add camera-operation/coverage/review projections; do not trust client state as authority. |

The existing `RtspFrameSource` remains an experimental predecessor, not the
Phase 2 implementation. It currently reconnects with a fixed retry loop but
does not establish durable session/coverage semantics, distinguish all live
failure states, bind itself to applied configuration, or integrate with edge
operational state and outbox transactions. The Phase 0 `SiteAgent` explicitly
rejects RTSP and remains the recorded-video regression path.

## 6. Live-session architecture

### 6.1 State and observation boundaries

The live adapter owns source connection and frame processing. The supervisor
owns process lifecycle; cloud control remains outbound polling/acknowledgement.
The planned camera-operation lifecycle is:

```text
UNCONFIGURED -> READY -> TESTING -> SETUP_READY -> SHADOW_STARTING
    -> MONITORING -> RECONNECTING -> MONITORING
                       |                |
                       v                v
                  COVERAGE_GAP <---- PAUSED / BLOCKED / FAILED
```

P2-004 determines the final contract names and transition encoding. The
founder-approved control/recovery policy and the following invariants are
fixed:

1. An administrator's explicit start request is required before `MONITORING`
   can exist. An explicit pause removes that request and may never
   auto-resume monitoring.
2. `MONITORING` exists only after the exact live bundle is validated and
   acknowledged locally.
3. An uninterrupted observable connection has one `stream_session_id`.
4. Reconnect, camera replacement, resolution change, credential replacement,
   configuration replacement, or a process restart ends the old session and
   starts a new one only after valid frames resume.
5. A bounded reconnect or restart may re-enter `MONITORING` automatically only
   if the last acknowledged configuration still requests `SHADOW` and all
   pairing, credential, configuration capability, profile/frame-space, host
   admission, and safety checks remain valid.
6. A boundary flushes available evidence honestly, resets tracker and evaluator
   state, and opens a coverage gap. The system never infers an event, resolution,
   or normal observation during that gap.
7. Resolution changes never silently scale a zone. They block/pause execution
   until a setup/profile workflow confirms an exact new frame space.
8. A bounded failure/retry policy must be visible to users and health; it may
   not spin indefinitely, fall back to CPU, retain a revoked credential, or
   conceal a missing frame stream.

### 6.2 Time, identity, evidence, and local durability

The edge records a trusted timezone-aware occurrence instant from its controlled
clock together with monotonic processing timing. It assigns a new processing run
at adapter start and a new stream session at every observation boundary.
Events retain the existing immutable camera, configuration, procedure,
location-profile, model/pipeline, stream-session, lifecycle, and evidence
identities. Tracker IDs remain session-local diagnostics only.

Live event/evidence finalization must commit local event state and its existing
outbox operations transactionally before cloud delivery. On a cloud outage,
monitoring continues only while local safety conditions (disk reserve, durable
store, evidence finalization) hold. The existing dispatcher reconciles exact
retry outcomes; it never reuploads blindly or merges independent observed
occurrences.

### 6.3 Camera health and coverage gaps

Phase 1 intentionally exposes agent/platform health but does not claim camera
stream health. Phase 2 adds a separate, bounded camera-operation projection:
last observable frame, current operation state, active stream session,
configuration/profile identity, last failure/recovery fact, and explicit gap
start/end/reason. It must distinguish agent offline from camera unavailable,
configuration blocked, source auth failure, decode failure, and a paused camera.
Routine per-frame telemetry is not persisted as an unbounded cloud history.

### 6.4 Development-only local inference overlay

The approved development host may run an explicit, host-local graphical
visualizer after the inference/tracking result has been produced. It can show
the current frame with detections/tracks, labels, model confidence, and zone
context so a developer can check framing and make evidence-based operational
threshold choices during controlled integration and fault testing.

It is deliberately outside the product data plane: the setting is local to the
approved development host and is not representable in a cloud configuration,
browser request, API response, persisted event, outbox operation, audit event,
or health payload. The visualizer opens no listener or socket, has no remote
control surface, and the application writes, caches, exports, uploads, and logs
no preview frame. It receives a bounded best-effort post-inference handoff;
when disabled, slow, failed, or closed, it may drop preview frames but may not
block, alter, or retain the live pipeline, VPD result, evidence, coverage, or
shutdown behavior. Normal and final-acceptance runtime modes run without it.

The visualizer is a calibration aid, not a model-training or model-fine-tuning
facility. A displayed model score is diagnostic, not a statement of calibrated
probability. Any threshold decision must be documented against controlled
observations including false positives and false negatives.

## 7. Configuration, setup, and human workflow

### 7.1 Live configuration

The cloud publishes a new immutable configuration representation with an
explicit live-shadow capability/version. It must bind exactly one camera,
credential reference/version, camera frame space, immutable location profile,
W-SAF-004 procedure, evidence policy, and requested shadow state to one paired
installation. Credential plaintext, direct URL, browser endpoint, and cloud
provider internals are not representable in the bundle.

The edge stages and validates the bundle, verifies current credential and host
admission, and atomically keeps either the old complete configuration or the
new complete configuration. A rejected or incompatible live bundle leaves the
last acknowledged safe state unchanged and projects a safe error. Selecting a
prior bundle uses the existing rollback model; an old live bundle cannot revive
if its credential, camera/profile frame dimensions, capability, trust, or
retention conditions are invalid.

### 7.2 Setup path

The UI reuses the existing facility-scoped setup screen and generated client:

1. An authorized administrator selects a paired installation and registered
   camera with current credential metadata.
2. The edge performs an authorized bounded source test and returns only safe
   facts: reachability/decode result, dimensions, sample cadence, codec facts
   if available, and safe failure code. It returns no RTSP URI or plaintext.
3. An administrator explicitly requests one setup snapshot. The edge captures
   one bounded JPEG/PNG frame only after a valid source test, then uses the
   existing manifest/grant/verification path; no periodic preview or live
   browser feed exists.
4. The UI displays the verified snapshot through an authorized short-lived
   playback grant, lets the Site Administrator draw/validate named zones, and
   stores a new immutable location-profile version with its exact frame
   dimensions.
5. The Site Administrator separately confirms the W-SAF-004 plain-language
   preview for that exact immutable configuration, then requests `SHADOW`.
   Start occurs only after edge acknowledgement; pause preserves history and
   stops observation safely.

### 7.3 Review and report path

The web review queue lists only tenant/facility-authorized finalized candidate
events with verified available evidence and explicit configuration/session
provenance. Evidence playback uses the existing audited exact-version grant.
The review flow preserves the Phase 0 two-step result (`CORRECT`/`INCORRECT`,
then one cause if incorrect) and a free-text note, without rewriting the
original event or configuration. The initial report is scoped to the one
camera/procedure and clearly reports reviewed count, unreviewed count, coverage
gaps, and event/evidence status; it makes no model-performance or activation
claim from insufficient data.

### 7.4 Temporary Phase 2 authority model

Phase 2 adds no new Procedure Owner or Event Reviewer role type. Within the
existing tenant/facility scope, the Site Administrator temporarily performs
camera setup, explicit procedure confirmation, shadow start/pause, and the
existing two-step event review. These remain distinct user actions, not a
combined permission: the system audits each actor, time, scope, and exact
configuration/event/evidence identity. A configuration change or start request
cannot substitute for procedure confirmation, and a review cannot modify the
original candidate event. The user cannot view RTSP plaintext or command the
edge directly. Phase 7 re-evaluates whether these responsibilities need
separately assignable roles.

## 8. Security, privacy, and operational boundaries

Phase 2 extends the Phase 1 threat model rather than replacing it. The plan
must add tests and controls for:

- RTSP credential exposure through FFmpeg/OpenCV errors, command lines,
  environment, process inspection, logs, diagnostics, metrics, browser state,
  and generated artifacts;
- source URL/host validation and private-LAN-only connection rules that prevent
  unapproved outbound fetches, SSRF-like metadata behavior, or a browser/cloud
  camera proxy;
- tenant/facility/installation/camera substitution in every source-test,
  snapshot, live-config, coverage, review, and playback operation;
- source authentication failure, invalid/changed codec, stale frames, decoder
  error, reconnect storms, resolution change, clock error, low disk, database
  failure, cloud outage, credential rotation/revocation, configuration rollback,
  and process crash;
- exact proof that no continuous object, route, grant, broker topic, event,
  log, metric, diagnostic, support archive, or report can contain raw stream
  bytes or a live preview; and
- real-footage consent, bounded retention, audited access, no facial/identity
  use, no training path, and safe deletion/recovery behavior.

Synthetic camera/credential canaries remain mandatory for automated tests.
Real camera endpoints, credentials, customer names, camera identifiers, and
footage are never test fixtures or committed evidence.

## 9. Planned work packages

These are high-level planning packages. The dependency-aware, commit-sized
execution backlog is now drafted in
[PHASE_02_EXECUTION_TICKETS.md](PHASE_02_EXECUTION_TICKETS.md). That backlog
retains these packages as its intent, but splits them into safe cloud, edge,
UI, verification, AWS-account, lab-stream, and final-measurement tickets. The
documented founder decision gate is complete; execution still requires separate
authorization and its own ticket dependencies.

| Package | Goal | Depends on | Key acceptance evidence |
|---|---|---|---|
| A — safety, account, test, and contract foundation | Establish executable security design, controlled AWS-account posture, isolated local test harness, and compatible contracts. | Phase 1 closeout and approved HD2 decisions | P2-001–P2-004 make later implementation safe, testable, and backward compatible. |
| B — cloud domain and state | Add setup operations, immutable frame-aware profiles, confirmed live configuration, and bounded camera/coverage projections. | Package A | P2-005–P2-008 preserve scope, audit, and no-secret/no-frame cloud boundaries. |
| C — edge live execution | Add durable local session/operation state, protected source admission, continuous MPS execution, event finalization, and optional local overlay. | Package A | P2-009–P2-013 prove safe fake-source behavior without a real camera. |
| D — outbound integration and review | Join cloud/edge setup, control/recovery, coverage, exact delivery, and server-side review/report behavior. | Packages B and C | P2-014–P2-018 prove one bounded, outbound-controlled workflow. |
| E — human workflow | Extend the static generated-client UI for setup, profiles/configuration, operations/coverage, review, and report. | Package D and its owning cloud services | P2-019–P2-022 keep server authority and exclude browser video. |
| F — local verification | Run cross-component failure, security/privacy, and synthetic local vertical-slice gates. | Packages B–E | P2-023–P2-025 prove all implemented boundaries before real-cloud work. |
| G — controlled integration and measurement | Assemble and verify controlled AWS, run the iPhone lab integration, and define the fixed-camera qualification. | Package F and controlled account/camera gates | P2-026–P2-028 produced the functional evidence; ED2-002 transferred P2-029 and ED2-003 later reassigned it to Phase 8. |
| H — closeout | Record results, limitations, carried evidence, later-phase handoff, and founder gate. | Functional portion of Package G and ED2-002 | P2-030 closes the qualified Phase 2 functional boundary without representing P2-029 as passed. |

## 10. Required failure behavior

| Condition | Required behavior |
|---|---|
| Credential missing, replaced, revoked, or wrong installation | Do not open the source; block/pause live execution with a secret-safe status. The old credential cannot remain usable. |
| Configuration tamper, incompatibility, or failed apply | Keep the prior valid complete configuration or remain safely blocked; acknowledge a safe rejection. |
| RTSP authentication/open/decode failure | Record safe camera-operation failure; no URL/credential leakage; no event or false healthy state. |
| Unsafe clock offset or wall-clock jump | Enter the documented visible no-event safe state, preserve monotonic ordering, and never assign an untrustworthy occurrence time or claim normal observation. |
| Setup operation while monitoring | Reject or safely defer it rather than opening a second source connection; an administrator pauses through the normal audited path before a fresh setup operation. |
| Frame gap, reconnect, source loss, or resolution change | End the stream session, record a coverage gap, reset tracker/evaluator, flush available evidence honestly, and never infer unseen behavior. |
| Reconnect exhaustion | Remain visible as blocked/degraded/offline according to the approved policy; retry only within the bounded policy. |
| Edge process crash/restart/shutdown | Recover durable state, retain pending outbox/evidence, create no duplicate cloud effect, and require/reapply only valid current configuration. |
| Cloud/object-store outage | Continue only with safe local reserve/durability; queue exact operations and reconcile later without continuous upload or blind duplicate PUT. |
| Disk reserve/database/evidence failure | Stop/pause safely before data integrity is compromised; expose a bounded diagnostic state and retain prior committed work. |
| Unauthorized UI/API/object access | Return safe non-disclosing failure, make no camera request or storage grant, and audit permitted access only. |

## 11. Testing and measurement strategy

Every implementation package owns focused tests; the final gate composes them
against a run-scoped cloud environment and the supported host. Required layers:

1. **Unit/contract:** live bundle validation, capability/version negotiation,
   source state machine, session identity, timestamp/coverage semantics,
   redaction, safe errors, Site Administrator action separation/scope/audit,
   report denominators, and local overlay default-off/local-only/non-blocking
   behavior.
2. **Store/migration:** cloud and edge schema upgrades, atomic event/outbox and
   coverage state, rollback/recovery, event immutability, label history, and
   retention/access constraints.
3. **Fault/security:** source lost response, repeated reconnect, stale frame,
   resolution change, unsafe clock offset/jump, setup/monitoring or
   setup/configuration race, rotation/revocation, corrupt/oversize snapshot,
   cloud failure, S3 failure, restart, disk reserve, retention
   deletion/recovery, credential canary, tenant/ID substitution, replay, and
   continuous-video negative tests.
4. **Browser/API:** generated-client drift, server authorization, write-only
   credential behavior, no browser stream or live-detection state,
   snapshot/zone/shadow flow, evidence playback/audit, review, and
   coverage/report visibility, including safe bounded review-note rendering.
5. **Supported-host E2E:** actual MPS admission, an iPhone lab-stream exercise
   during development, then an authorized fixed-camera final validation, with
   bounded live flow, deliberate fault injection where safe, ignored local
   evidence, verified cloud effects, and teardown.

The live measurement report records source/camera capabilities privately and
publishes only safe aggregate facts: run/version IDs, duration, frames received
and processed, sampling/inference cadence, end-to-end event/evidence latency,
MPS memory/thermal observations, disk/outbox use, coverage gaps, reconnects,
configuration/credential state, cloud delay, and test disposition. It never
includes continuous video, a credential, endpoint, camera IP, or customer
identifier.

## 12. One-camera acceptance scenario

The P2-029 fixed-camera measurement gate now assigned to Phase 8 must preserve
this ordered scenario while applying it to the representative Phase 3–7
release workload:

1. Authorize the controlled camera and pair the approved temporary candidate
   host.
2. Register camera metadata and write its credential through the existing
   write-only UI.
3. Run the paired edge source test; display only safe source facts.
4. Explicitly request and verify one setup snapshot through the bounded
   evidence path.
5. Draw/validate camera-specific zones and confirm the applicable immutable
   representative shadow configurations.
6. Publish, poll, apply, and acknowledge the compatible live bundle.
7. Start shadow monitoring and prove a continuous observable stream has one
   session while its tracker/VPD state persists.
8. Produce a real shadow candidate, finalize bounded evidence locally, and
   deliver one exact event/evidence effect to cloud.
9. Review the event through an audited playback grant and include it in the
   scoped report.
10. Induce a controlled source loss/reconnect; record coverage gap, reset
    session state, and prove no inferred event spans it.
11. Exercise a bounded cloud outage/retry and an ambiguous upload response;
    prove local durability and one cloud effect.
12. Rotate/revoke credential or configuration as applicable; prove monitoring
    blocks safely and no old authority continues.
13. Pause monitoring, verify no continuous video leaves site, and retain only
    documented bounded run evidence.

## 13. Requirement traceability

| Requirement | Phase 2 ownership |
|---|---|
| FR-003–FR-008 | P2-005, P2-006, P2-014, and P2-019–P2-020 source test, snapshot, profile/zone, and camera-specific configuration. |
| FR-032–FR-034, FR-040–FR-042 | P2-004, P2-007, P2-011, P2-015, and P2-020–P2-021 immutable confirmed W-SAF-004 shadow configuration and continuous stateful execution. |
| FR-048–FR-053, FR-074–FR-081 | P2-012, P2-017, P2-018, and P2-022 shadow evidence, immutable events, review labels, and scoped output. |
| FR-085a/FR-085c, FR-110–FR-114 | P2-008, P2-016, and P2-021 camera operation, coverage gaps, pause/audit, and truthful display. |
| NFR-008, NFR-012–NFR-014 | P2-011, P2-016, P2-028, and P2-029 measured event latency, disconnection visibility, recovery, and no inferred coverage. |
| NFR-025–NFR-031a, NFR-040–NFR-043 | All packages preserve encryption, scope, audit, triggered-only transfer, retention, edge execution, local outbox, and secret boundaries. |
| NFR-037–NFR-039 | P2-002, P2-026, P2-027, and P2-029 record one-camera processing/evidence cost inputs without making a capacity or revenue claim. |

## 14. Decision checkpoints and definition of done

The HD2-001 through HD2-005 founder decision gate and P2-001–P2-028 are
complete. The controlled iPhone/MPS result proves the development integration
workflow but does not substitute for P2-029's separately authorized fixed-camera
measurement. Founder decision ED2-002 approved the qualified functional
closeout on 2026-08-30, completed P2-030, and transferred every P2-029
condition. ED2-003 preserves those conditions, updates the representative
workload/temporary-host boundary, and reassigns the gate to Phase 8. The gate is
not passed or waived.

The original definition of done required a traceable implementation and test
record, all required live-camera safety/fault/security gates, the UI-driven
one-camera journey, explicit coverage gaps, no continuous video transfer, no
open Critical/High finding, fixed-camera measurements without a premature
hardware/pilot claim, and founder approval. ED2-002 amends the phase boundary:
the functional conditions proven through P2-028 close Phase 2, while the
unperformed fixed-camera measurement and its dependent rows remain carried to
Phase 8. This must never be reported as satisfying the original measurement.

The evidence and founder approval are recorded in
[`PHASE_02_CLOSEOUT_REPORT.md`](../audits/PHASE_02_CLOSEOUT_REPORT.md). Detailed
Phase 3 planning may begin; fixed-camera, permanent-procurement, capacity, and
pilot claims remain gated by their current roadmap owners.
