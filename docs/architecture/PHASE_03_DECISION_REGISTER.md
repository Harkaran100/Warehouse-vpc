# Phase 3 — Decision Register and Current-Capability Inventory

**Parent plan:**
[`../build/PHASE_03_CAPABILITY_RIGHTS_DEFINITION.md`](../build/PHASE_03_CAPABILITY_RIGHTS_DEFINITION.md)
**Execution backlog:**
[`../build/PHASE_03_EXECUTION_TICKETS.md`](../build/PHASE_03_EXECUTION_TICKETS.md)
**Version:** 1.2
**Date:** 2026-09-01
**Status:** P3-001–P3-008 complete; founder closeout approved 2026-09-01
**Evidence boundary:** Repository state at `431e1f7`; Phase 2 qualified closeout
at `311ef07`

**Later source-selection note:** D3-003 remains the historical Phase 3
decision. Phase 4 decision D4-015 later retired SH17 and replaced it with exact
admitted Construction-PPE for current execution.

## 1. Purpose

This document prevents Phase 3 from duplicating existing work or treating a
roadmap intention as implemented capability. It records:

- what the current repository demonstrably supports;
- what is partial, deliberately narrow, planned, or unsupported;
- which reusable boundaries Phase 3 must preserve;
- how later Phase 3 research records evidence and uncertainty; and
- which decisions remain reserved for the founder.

P3-001 performed no preset selection, external market research, model-stack
selection, dataset qualification, implementation, deployment, or acquisition.
P3-007 now records the founder-approved decisions without treating them as
implemented capability.

## 2. Authority and approved execution boundary

On 2026-08-30 the founder authorized P3-001 through P3-006 to execute
ticket-by-ticket without routine intervention, with one focused local commit
per ticket and no push. The authorization includes read-only online research
for competitor capabilities, warehouse pain points, model/training paths, and
dataset rights.

On 2026-08-31 the founder approved the integrated P3-007 decisions recorded in
§6. That approval authorizes documentation and the Phase 4 planning handoff
only after P3-008 closes Phase 3. It does **not** authorize:

- P3-008 closeout;
- accepting third-party terms, creating accounts, contacting vendors, or
  obtaining private quotes;
- downloading datasets or model weights;
- purchasing licenses, data, services, compute, cameras, or hardware;
- training, fine-tuning, benchmarking, implementing, or deploying anything;
- connecting a camera or changing AWS/external state; or
- pushing the Phase 3 commits.

On 2026-09-01 the founder separately authorized P3-008 execution. That grant
authorizes the independent documentation review and approved corrections; it
did not itself approve the final Phase 3 closeout. After the review and
verification completed, the founder separately approved that closeout on
2026-09-01. Phase 3 is closed and detailed Phase 4 planning is authorized.

An affected ticket must stop if it cannot complete within that boundary.

## 3. Status vocabulary

| Status | Meaning |
|---|---|
| `VERIFIED` | Implemented behavior has direct code and test evidence or completed gate evidence. |
| `QUALIFIED` | Demonstrated only inside an explicitly limited exercise; the limitation remains part of the claim. |
| `PARTIAL` | A reusable foundation exists, but material semantics needed by the proposed capability do not. |
| `PLANNED` | The approved roadmap assigns the capability to a later phase; it is not implemented. |
| `UNSUPPORTED` | No current executable capability or approved claim supports it. |
| `PROHIBITED` | Current product/privacy/safety boundaries intentionally disallow it. |
| `UNKNOWN` | Evidence is insufficient; later research must not guess. |

“The schema contains a field,” “a dependency could do it,” and “a class label
exists in generic weights” are not implementation evidence.

## 4. Current-capability inventory

### 4.1 Sources and frame handling

| Capability | Status | Current fact and limitation | Repository evidence |
|---|---|---|---|
| Recorded-video ingestion | `VERIFIED` | File sources decode frames, report honest completion/failure, sample by time, and cap excessive resolution. The Phase 0 agent processes sequential uploads. | `src/warehouse_vpc/ingestion/file_source.py`; `src/warehouse_vpc/agent/agent.py`; `tests/test_ingestion.py`; `tests/test_agent.py` |
| Protected RTSP ingestion | `QUALIFIED` | Protected H.264 RTSP-over-TCP source testing, snapshots, continuous streaming with bounded reconnect, private-address pinning, credential isolation, and safe diagnostics exist. Default live policy exhausts after three consecutive source-unavailable retries, while decode failures are terminal. It was exercised with the authorized iPhone/Mac/AWS lab path, not a fixed production camera. | `src/warehouse_vpc/edge/live_source.py`; `src/warehouse_vpc/edge/rtsp_connector.py`; `src/warehouse_vpc/edge/live_execution.py`; `tests/phase2/edge/test_live_source.py`; `tests/phase2/edge/test_rtsp_connector.py`; `tests/phase2/edge/test_live_execution.py`; `docs/audits/PHASE_02_CLOSEOUT_REPORT.md` |
| Legacy raw-URL RTSP source | `UNSUPPORTED` | `ingestion.RtspFrameSource` remains importable from the Phase 0 package but accepts a raw URL and has only basic retry behavior. It is an unsupported experimental predecessor and must not be reused for the secured live product path. | `src/warehouse_vpc/ingestion/rtsp_source.py`; `src/warehouse_vpc/ingestion/__init__.py`; `docs/build/PHASE_02_LIVE_VERTICAL_SLICE.md` §7; `tests/test_ingestion.py` |
| Audio-independent video use | `VERIFIED` | Source validation permits an audio track but runtime processing subscribes only to decoded video. No audio is retained or evaluated. | `src/warehouse_vpc/edge/live_source.py`; `src/warehouse_vpc/edge/rtsp_connector.py`; `tests/phase2/edge/test_live_source.py`; `tests/phase2/edge/test_rtsp_connector.py` |
| Setup source test and snapshot | `VERIFIED` | One bounded source test records safe facts; a separately authorized still image can be delivered for zone setup. Continuous video is not exposed in the browser. | `src/warehouse_vpc/edge/setup_operations.py`; `src/warehouse_vpc/edge/setup_snapshot.py`; `tests/phase2/edge/test_setup_operations.py`; `tests/phase2/edge/test_setup_snapshot.py`; `web/tests/phase2-camera-setup.test.mjs` |
| Multiple simultaneous camera streams | `PLANNED` | Contracts and storage are camera-scoped, but the proven live slice runs one selected camera and one bounded MPS process. Phase 8 owns representative multi-camera qualification; no concurrency/capacity claim exists. | `docs/ROADMAP.md` Phase 8; `docs/audits/PHASE_02_CLOSEOUT_REPORT.md`; `src/warehouse_vpc/edge/lab_runtime.py` |
| Fixed-camera reliability/capacity | `PLANNED` | P2-029 remains unpassed and unwaived under ED2-003 and is carried to the Phase 8 pre-pilot qualification. | `docs/audits/PHASE_02_CLOSEOUT_REPORT.md`; `docs/ROADMAP.md` |

### 4.2 Detection and tracking

| Capability | Status | Current fact and limitation | Repository evidence |
|---|---|---|---|
| Framework-neutral detector value/interface seam | `VERIFIED` | VPD/evidence callers consume label, confidence, bounding box, frame index, timestamp, and optional track ID without model-framework types. Runtime composition is still Ultralytics-specific: recorded and lab agents construct `YoloTracker` directly, while live execution adds a separate reset-capable tracker protocol. Replacing the stack requires an adapter and composition change, not a VPD rewrite. | `src/warehouse_vpc/inference/detector.py`; `src/warehouse_vpc/common/types.py`; `src/warehouse_vpc/agent/agent.py`; `src/warehouse_vpc/edge/live_execution.py`; `src/warehouse_vpc/edge/lab_runtime.py`; `tests/test_config.py` |
| Ultralytics YOLO detection | `VERIFIED` | The current adapter loads configured weights and produces box detections. Historical integration evidence exercised real YOLO/MPS inference; it is functional evidence, not warehouse accuracy evidence. The lock resolves Ultralytics 8.4.114; Phase 4 must bind its exact training/runtime release. | `src/warehouse_vpc/inference/yolo_detector.py`; `pyproject.toml`; `uv.lock`; `tests/test_agent.py`; `docs/audits/V1_CLOSEOUT_REPORT.md` |
| Ultralytics process-local tracking | `VERIFIED` | `YoloTracker` requests persistent Ultralytics tracks while one tracker state remains intact. Reset/recovery can reuse IDs even within a persisted stream-session identity, so track IDs are never provenance or people identities. The repository does not pin `tracker=`; locked Ultralytics 8.4.114 currently defaults to `tracktrack.yaml`, not ByteTrack. Tracker-specific behavior must not be assumed until Phase 4/5 pins and evaluates it. | `src/warehouse_vpc/inference/yolo_tracker.py`; `src/warehouse_vpc/edge/live_execution.py`; `uv.lock`; `tests/test_config.py`; `tests/test_agent.py`; `tests/phase2/edge/test_live_execution.py`; finding C3-001 in §8 |
| Configured device and class filtering | `VERIFIED` | Configuration accepts `mps`, `cpu`, or `cuda` and validates a confidence floor and optional class list against loaded weights. Only MPS is the qualified live host. | `src/warehouse_vpc/common/config.py`; `config/detector.json`; `tests/test_config.py`; `docs/audits/PHASE_02_CLOSEOUT_REPORT.md` |
| Current enabled labels | `VERIFIED` | The committed detector configuration enables `person`, `truck`, `car`, and `bus`. This is configuration, not evidence of warehouse fitness or class accuracy. | `config/detector.json` |
| Model-pipeline reference to actual weight binding | `PARTIAL` | Live provenance carries an immutable opaque model/pipeline reference, but edge execution independently loads the local detector configuration and does not verify a weight digest or registry identity against that reference. Current event provenance therefore identifies the declared pipeline, not a cryptographically bound weight artifact. | `src/warehouse_vpc/contracts/live.py`; `src/warehouse_vpc/cloud/live_configurations.py`; `src/warehouse_vpc/edge/live_control.py`; `src/warehouse_vpc/edge/lab_runtime.py`; finding C3-002 in §8 |
| Segmentation, pose, keypoints, oriented boxes, attributes | `UNSUPPORTED` | The shared detection type carries only an axis-aligned box, label, confidence, and optional track ID. | `src/warehouse_vpc/common/types.py`; `src/warehouse_vpc/inference/yolo_detector.py`; `src/warehouse_vpc/inference/yolo_tracker.py` |
| PPE state, forklift/pallet-specific classes, load state, spill/smoke attributes | `UNSUPPORTED` | No current executable model output or typed detector result represents these facts. Generic model possibilities must not be confused with this implementation. | `src/warehouse_vpc/common/types.py`; `config/detector.json`; `src/warehouse_vpc/inference/yolo_detector.py` |
| Re-identification or named-person identity | `PROHIBITED` | Track IDs are session-local object tracks; facial recognition, re-identification, and identity inference are outside the approved product boundary. | `src/warehouse_vpc/common/types.py`; `docs/build/PHASE_03_CAPABILITY_RIGHTS_DEFINITION.md` §4/§14 |
| Model training/fine-tuning pipeline | `PLANNED` | Phase 4 owns a reproducible warehouse model pipeline. The current repository only consumes a configured weight path and has no dataset preparation, annotation conversion, training, experiment tracking, export, or model registry implementation. | `docs/ROADMAP.md` Phase 4; `pyproject.toml`; `config/detector.json`; `src/warehouse_vpc/inference/` |
| Model-quality evaluation harness | `PLANNED` | P3-006 defines the protocol and Phase 4 implements model evaluation. Current functional tests verify adapters and deterministic behavior, not warehouse precision/recall/mAP, calibration, scenario slices, or held-out performance. | `docs/build/PHASE_03_EXECUTION_TICKETS.md` P3-006; `docs/ROADMAP.md` Phase 4; `tests/test_config.py` |

#### 4.2.1 Locked inference dependency baseline

This is an installed/locked dependency and artifact inventory. P3-004 owns the
technical comparison; Phase 4 must bind exact versions and artifacts before
reproducible training or release.

| Component | Locked version or configured identity | Current role | Engineering disposition |
|---|---|---|---|
| Python | `>=3.12` project requirement | Application/runtime language | Bind the exact Phase 4 environment. |
| Ultralytics | `8.4.114` | YOLO adapter, training-capable upstream package, and unpinned tracking backend selection | Current integration baseline; exact Phase 4 version remains to be selected. |
| Configured weights | `data/models/yolo11s.pt` | Current local base-weight path; artifact is ignored and not a repository release asset | Origin, digest and exact architecture are unrecorded; replace with a verified artifact manifest before training or release. |
| Torch | `2.13.0` | Tensor execution and MPS/CUDA/CPU device layer | Current locked tensor runtime. |
| torchvision | `0.28.0` | Ultralytics/runtime dependency | Current locked vision dependency. |
| OpenCV Python | `5.0.0.93` | Decode, RTSP integration, image/video handling, overlay/encoding | Current locked media dependency. |
| lapx | `0.9.4` | Ultralytics assignment/tracking dependency | Current assignment dependency; tracker choice is still unpinned. |
| NumPy | `2.5.1` | Frame arrays and numerical interchange | Current locked numerical dependency. |

Sources: `pyproject.toml`, `uv.lock`, `config/detector.json`, and the locked
environment. P3-004 verifies material technical conclusions against current
official sources rather than relying on package names alone.

### 4.3 Zones, schedules, and configuration geometry

| Capability | Status | Current fact and limitation | Repository evidence |
|---|---|---|---|
| Named polygon zones | `VERIFIED` | Immutable location profiles support multiple named polygons in exact frame coordinates. Core/server validation rejects invalid, self-intersecting, zero-area, and out-of-frame polygons; the browser additionally rejects duplicate points. Server models can accept harmless repeated vertices, so duplicate rejection is a UI constraint rather than a universal geometry invariant. | `src/warehouse_vpc/zones/model.py`; `src/warehouse_vpc/cloud/location_profiles.py`; `web/src/app/zone-geometry.ts`; `tests/test_zone_geometry.py`; `tests/phase2/cloud/test_location_profiles.py`; `web/tests/zone-geometry.test.mjs` |
| Zone occupancy modes | `VERIFIED` | Core recorded evaluation supports center, bottom-center, any-overlap, and overlap-fraction membership. The Phase 2 live configuration fixes bottom-center semantics. | `src/warehouse_vpc/zones/geometry.py`; `tests/test_zone_geometry.py`; `src/warehouse_vpc/edge/live_evaluator.py` |
| Zone setup UI | `VERIFIED` | The authenticated UI can trace, number, preview, undo, clear, close, drag, and validate polygon points over a verified snapshot before immutable profile confirmation. | `web/src/app/administration-console.tsx`; `web/src/app/zone-geometry.ts`; `web/tests/zone-geometry.test.mjs`; `web/tests/browser/phase2-authenticated.spec.ts` |
| Named schedules | `VERIFIED` | Core recorded VPD supports timezone-aware weekday/time windows, including overnight windows and entry-time gating. | `src/warehouse_vpc/zones/model.py`; `src/warehouse_vpc/vpd/schedule.py`; `tests/test_vpd_evaluator.py` |
| Schedule-aware Phase 2 live execution | `UNSUPPORTED` | The approved live W-SAF-004 evaluator explicitly ignores wall time and has no schedule condition. | `src/warehouse_vpc/edge/live_evaluator.py`; `tests/phase2/edge/test_live_evaluator.py` |
| Calibration, homography, metric distance/speed | `UNSUPPORTED` | Geometry is pixel/frame-space only. There is no world-coordinate calibration or speed/distance contract. | `src/warehouse_vpc/zones/model.py`; `src/warehouse_vpc/contracts/live.py`; `src/warehouse_vpc/zones/geometry.py` |
| Lines, direction gates, paths, linked-zone topology | `UNSUPPORTED` | Current location configuration contains polygons and schedules only. | `src/warehouse_vpc/zones/model.py`; `src/warehouse_vpc/contracts/live.py` |

### 4.4 VPD/rule semantics

| Capability | Status | Current fact and limitation | Repository evidence |
|---|---|---|---|
| Template-independent core evaluator | `VERIFIED` | Recorded `ProcedureEvaluator` is parameterized by immutable procedure/profile data and contains no W-SAF-004 branch. | `src/warehouse_vpc/vpd/evaluator.py`; `tests/test_vpd_evaluator.py` |
| Present-in-zone for duration | `VERIFIED` | One tracked entity category, one named zone, one required named schedule, minimum continuous duration, gap tolerance, and cooldown produce a candidate violation. An all-hours schedule can emulate no restriction; the schedule reference itself is not optional. Multiple tracks accumulate independently. | `src/warehouse_vpc/vpd/model.py`; `src/warehouse_vpc/vpd/evaluator.py`; `tests/test_vpd_evaluator.py` |
| Multiple zones in one live W-SAF-004 profile | `VERIFIED` | The Phase 2 live evaluator tests the tracked person against every confirmed zone and keeps `(zone, track)` presence separately. | `src/warehouse_vpc/edge/live_evaluator.py`; `tests/phase2/edge/test_live_evaluator.py` |
| Multiple simultaneous procedures per camera | `PLANNED` | Recorded `SiteAgent` accepts one `ProcedureConfig`; the live bundle contains one `ProcedureReference`, one threshold policy, and one evaluator. Phase 5 owns shared inference and isolated multi-rule execution. | `src/warehouse_vpc/agent/agent.py`; `src/warehouse_vpc/contracts/live.py`; `src/warehouse_vpc/edge/lab_runtime.py`; `docs/ROADMAP.md` Phase 5 |
| Count/occupancy thresholds | `PLANNED` | Two founding candidates require count thresholds, but the current evaluator exposes no aggregate count predicate or capacity threshold. Phase 3 must define the reusable semantics before Phase 5 implements them. | `docs/02_PRODUCT_SPEC.md` §4.1; `src/warehouse_vpc/vpd/model.py`; `src/warehouse_vpc/vpd/evaluator.py`; `tests/test_vpd_evaluator.py` |
| Entity relationships/proximity | `UNSUPPORTED` | No relation operator links two tracked entity types or measures separation/overlap between them. | `src/warehouse_vpc/vpd/model.py`; `src/warehouse_vpc/vpd/evaluator.py`; `src/warehouse_vpc/common/types.py` |
| Ordered sequences, transitions, direction, line crossing | `UNSUPPORTED` | No current VPD operator or configuration represents ordered steps or zone-to-zone transitions. | `src/warehouse_vpc/vpd/model.py`; `src/warehouse_vpc/vpd/evaluator.py`; `src/warehouse_vpc/zones/model.py` |
| Absence/missing-object rule | `UNSUPPORTED` | Current evaluation begins from positive tracked detections and does not prove absence under known coverage. | `src/warehouse_vpc/vpd/evaluator.py`; `src/warehouse_vpc/contracts/live.py` |
| Exception predicates | `PARTIAL` | `CANCELLED_BY_EXCEPTION` exists as an outcome and review supports `VALID_EXCEPTION`, but the executable VPD has no declared exception predicate. | `src/warehouse_vpc/vpd/model.py`; `src/warehouse_vpc/review/model.py`; `src/warehouse_vpc/vpd/evaluator.py` |
| Completed/uncertain/not-observable outcomes | `PARTIAL` | Outcome vocabulary exists, but current evaluator emits its configured violation and live W-SAF-004 emits only `VIOLATED`. Coverage/evidence states preserve uncertainty separately. | `src/warehouse_vpc/vpd/model.py`; `src/warehouse_vpc/vpd/evaluator.py`; `src/warehouse_vpc/edge/live_evaluator.py`; `src/warehouse_vpc/edge/live_state.py` |
| Operational `ACTIVE` mode and non-safety-critical actions | `PLANNED` | Mode vocabulary exists, but current agents require SHADOW. Phase 7 owns activation, lifecycle, SMS, and operations readiness after validation. Automatic discipline and safety-critical machine control remain prohibited. | `src/warehouse_vpc/vpd/model.py`; `src/warehouse_vpc/agent/agent.py`; `docs/01_PRODUCT_FOUNDATION.md` §8/§13; `docs/02_PRODUCT_SPEC.md` §3; `docs/ROADMAP.md` Phase 7 |

### 4.5 Evidence, review, reporting, and action

| Capability | Status | Current fact and limitation | Repository evidence |
|---|---|---|---|
| Bounded event evidence | `VERIFIED` | Candidate events create bounded pre/post-roll annotated clips, overlays, immutable profile/procedure snapshots, lifecycle state, and crash-safe recovery. | `src/warehouse_vpc/evidence/`; `tests/test_evidence_capture.py` |
| Separate simultaneous event identity | `VERIFIED` | Multiple tracked occurrences receive distinct event/occurrence identities and lifecycle records. | `src/warehouse_vpc/evidence/identity.py`; `src/warehouse_vpc/evidence/capture.py`; `tests/test_evidence_capture.py` |
| Protected live evidence delivery | `VERIFIED` | Live clips are finalized, checksummed, queued durably, uploaded with exact-version authorization, reconciled after ambiguous outcomes, retained privately, and joined to immutable provenance. | `src/warehouse_vpc/edge/live_evidence.py`; `src/warehouse_vpc/edge/live_evidence_sync.py`; `tests/phase2/edge/test_live_evidence.py`; `tests/phase2/edge/test_live_evidence_sync.py`; `tests/phase2/cloud/test_live_evidence_delivery.py` |
| Evidence integrity and retention | `VERIFIED` | Exact manifests, versioned object storage, verified eligibility, bounded playback grants, fixed retention, and safe failure states exist. | `docs/architecture/PHASE_01_EVIDENCE_STORAGE_AND_RETENTION.md`; `src/warehouse_vpc/cloud/evidence.py`; `src/warehouse_vpc/cloud/retention.py`; `tests/phase1/cloud/test_evidence_objects.py`; `tests/phase1/cloud/test_retention.py` |
| Human review | `VERIFIED` | Review is append-only per event with `CORRECT` or `INCORRECT` and bounded causes including wrong boundary, valid exception, not observable, and model error. | `src/warehouse_vpc/review/model.py`; `src/warehouse_vpc/review/store.py`; `src/warehouse_vpc/cloud/live_review.py`; `tests/test_review.py`; `tests/phase2/cloud/test_live_review_reporting.py` |
| Recorded-video review metrics | `VERIFIED` | Local reports expose fired, evidence lifecycle, review eligibility, reviewed/unreviewed, correct/incorrect/not-observable cause counts, and judged precision. They do not include live coverage gaps. | `src/warehouse_vpc/reporting/reporter.py`; `tests/test_reporting.py` |
| Live review/coverage report | `VERIFIED` | Cloud live reports expose candidate, reviewed/unreviewed, evidence-state, failure-reason, and coverage-gap counts. They do not currently expose correct/incorrect cause breakdown or calculate precision; `unreviewed_count` is broader than review-eligible evidence. | `src/warehouse_vpc/cloud/live_review.py`; `tests/phase2/cloud/test_live_review_reporting.py` |
| Unified multi-rule evaluation report | `PLANNED` | No single current report combines per-rule review metrics, missed-event sampling, live coverage, and multi-rule denominators. Phase 5 must define this without merging incompatible scopes. | `docs/ROADMAP.md` Phase 5; `src/warehouse_vpc/reporting/reporter.py`; `src/warehouse_vpc/cloud/live_review.py` |
| Recall/missed-event measurement | `PLANNED` | Event stores know only emitted candidates. Phase 7 owns sampled-normal review and missed-event labelling; there is no current sampled negative/ground-truth workflow. | `src/warehouse_vpc/reporting/reporter.py`; `src/warehouse_vpc/cloud/live_review.py`; `docs/02_PRODUCT_SPEC.md` FR-051; `docs/ROADMAP.md` Phase 7 |
| Notification intent/attempt identity | `PARTIAL` | Provider-neutral immutable notification intent and attempt identities exist and are tested, but they are future-use contracts rather than a delivery workflow. | `src/warehouse_vpc/contracts/notifications.py`; `tests/phase1/contracts/test_errors_and_notifications.py` |
| Notification delivery and escalation | `PLANNED` | No current SMS/provider delivery, escalation policy, or activated notification lifecycle exists. Phase 7 owns this work after validation. | `docs/02_PRODUCT_SPEC.md` §3; `docs/ROADMAP.md` Phase 7; `src/warehouse_vpc/contracts/notifications.py` |
| Automated discipline or safety-critical intervention | `PROHIBITED` | No present or future product mode may infer discipline or control safety-critical machinery automatically. | `docs/01_PRODUCT_FOUNDATION.md` §13.2; `docs/build/PHASE_03_CAPABILITY_RIGHTS_DEFINITION.md` §14 |

### 4.6 Cloud, edge, administration, and lifecycle foundations

| Capability | Status | Current fact and limitation | Repository evidence |
|---|---|---|---|
| Tenant/facility/camera scope | `VERIFIED` | Human and agent operations bind organization, facility, installation, camera, procedure/configuration, and evidence identity with authorization and audit. | `src/warehouse_vpc/cloud/authorization.py`; `src/warehouse_vpc/contracts/scope.py`; `src/warehouse_vpc/contracts/identity.py`; `tests/phase1/cloud/test_authorization_audit.py`; `tests/phase2/contracts/test_live_contract_core.py` |
| Human authentication and administration | `VERIFIED` | Cognito-backed sessions, invitation/password challenge handling, facility/camera/agent setup, credential replacement/revocation, and audited administration exist. | `src/warehouse_vpc/cloud/auth.py`; `src/warehouse_vpc/cloud/administration.py`; `src/warehouse_vpc/cloud/setup.py`; `web/src/app/administration-console.tsx`; `tests/phase1/cloud/test_auth.py`; `tests/phase1/cloud/test_administration.py`; `web/tests/browser/phase2-authenticated.spec.ts` |
| Agent pairing and trust lifecycle | `VERIFIED` | Short-lived single-use enrollment, explicit confirmation, mTLS-scoped agent requests, credential rotation/revocation, and local secret protection exist. | `src/warehouse_vpc/cloud/pairing.py`; `src/warehouse_vpc/cloud/agent_auth.py`; `src/warehouse_vpc/edge/pairing.py`; `src/warehouse_vpc/edge/trust_lifecycle.py`; `tests/phase1/cloud/test_pairing.py`; `tests/phase1/edge/test_pairing.py`; `tests/phase1/edge/test_trust_lifecycle.py` |
| Immutable configuration publication | `VERIFIED` | Exact semantic digests, compatibility negotiation, explicit PAUSED/SHADOW desired state, acknowledgement, stale-message rejection, and provenance exist. | `src/warehouse_vpc/contracts/configuration.py`; `src/warehouse_vpc/contracts/live.py`; `tests/phase1/contracts/test_configuration_bundle.py`; `tests/phase2/contracts/test_live_contract_core.py`; `tests/phase2/cloud/test_live_shadow_configurations.py`; `tests/phase2/edge/test_live_control.py` |
| Health, coverage gaps, retry/recovery | `VERIFIED` | Current/offline status, explicit coverage gaps, durable outboxes, bounded retry, reconnect, process recovery, and deliberate no-auto-resume behavior exist. | `src/warehouse_vpc/edge/live_state.py`; `src/warehouse_vpc/edge/live_status.py`; `src/warehouse_vpc/edge/live_execution.py`; `src/warehouse_vpc/edge/outbox_sync.py`; `tests/phase2/edge/test_live_state.py`; `tests/phase2/edge/test_live_execution.py`; `tests/phase2/edge/test_live_status.py` |
| Preset catalogue and guided ten-rule configuration | `PLANNED` | The UI exposes the one Phase 2 live procedure flow. Phase 5 owns the warehouse catalogue, multi-select, per-rule setup guidance, and conflict explanation. | `web/src/app/administration-console.tsx`; `src/warehouse_vpc/contracts/live.py`; `docs/ROADMAP.md` Phase 5 |
| Multi-rule lifecycle/configuration bundle | `PLANNED` | Current bundles bind one procedure and threshold policy. Phase 5 must add an atomic set of independently versioned rule instances sharing inference without sharing state/evidence. | `src/warehouse_vpc/contracts/configuration.py`; `src/warehouse_vpc/contracts/live.py`; `docs/ROADMAP.md` Phase 5 |
| Linux/CUDA edge portability | `PARTIAL` | Core configuration names CPU/CUDA and the detector boundary is provider-neutral, but the qualified live compatibility/admission path requires MPS. Phase 6 owns portability proof. | `src/warehouse_vpc/common/config.py`; `src/warehouse_vpc/inference/detector.py`; `src/warehouse_vpc/contracts/live.py`; `src/warehouse_vpc/edge/live_execution.py`; `docs/audits/PHASE_02_CLOSEOUT_REPORT.md`; `docs/ROADMAP.md` Phase 6 |
| Production/pilot/capacity readiness | `PLANNED` | Current evidence is only a qualified development slice. Phases 6–10 own portability, operations, temporary qualification, permanent hardware, and controlled pilot evidence. | `docs/ROADMAP.md`; `docs/audits/PHASE_02_CLOSEOUT_REPORT.md` |

## 5. Reusable boundaries Phase 3 must preserve

Later recommendations must build on these separations rather than replacing
them with one implementation per preset:

1. `Detector` and framework-neutral detection/tracking values separate model
   packages from rule evaluation.
2. Immutable camera profiles separate facility geometry/schedules from reusable
   procedure meaning.
3. VPD configuration separates objective rule semantics from template names.
4. Configuration, procedure, model-pipeline, threshold, stream-session, event,
   evidence, and review identities remain independently versioned and
   traceable.
5. One source/inference pass should feed multiple procedure evaluators in Phase
   5; each rule must retain independent state, cooldown, evidence, review, and
   reporting scope.
6. Cloud/edge contracts remain provider-neutral where already designed;
   warehouse vocabulary belongs in a package above the trust spine.
7. Shadow review and explicit coverage denominators remain mandatory. A new
   model or preset cannot bypass evidence, retention, audit, or human review.

## 6. Phase 3 decision ledger

| Decision ID | Decision required | Owner | Current status | Decision point |
|---|---|---|---|---|
| D3-001 | Exact ten initial warehouse presets and approved alternates | Founder | `APPROVED` on 2026-08-31; exact portfolio and alternates are in §6.1 | P3-007 complete |
| D3-002 | Model/training-stack path | Founder | `APPROVED` on 2026-08-31: Ultralytics YOLO Small is the starting path; Medium is conditional; exact generation, artifact digest, tracker, and release evidence remain Phase 4 controls | P3-007 complete; acquisition remains later |
| D3-003 | Dataset shortlist, exclusions, and later acquisition authority | Founder | `APPROVED` on 2026-08-31 for Phase 4 planning around Addverb Warehouse, LOCO v1, and SH17; exact versions, digests, manifests, acquisition, and untouched final-test data remain later controls | P3-007 complete; acquisition remains later |
| D3-004 | Offline model and recorded-rule evaluation protocol | Founder | `APPROVED` on 2026-08-31; numeric task/rule gates are deliberately deferred until data characterization and must be frozen before blind final-test access | P3-007 complete |
| D3-005 | Phase 4 planning/spend boundary | Founder | `APPROVED` on 2026-08-31 as local-first and no-spend; any later paid compute, data, or service requires a separate decision | P3-007 complete; no spend authorized |
| D3-006 | Phase 4 detailed-planning handoff | Founder | `EFFECTIVE` on 2026-09-01 after founder approval of the completed P3-008 closeout | Phase 3 closed; detailed Phase 4 planning authorized |

### 6.1 Approved initial preset portfolio

The approved first catalogue contains exactly ten selectable presets:

1. person in a configured restricted zone;
2. vehicle queue threshold;
3. personnel congestion threshold;
4. person–powered-vehicle proximity exposure;
5. pedestrian/vehicle route-separation breach;
6. powered vehicle in a restricted or pedestrian zone;
7. blocked emergency exit or configured egress zone;
8. required visible PPE missing in a designated zone;
9. pallet/staging-zone dwell beyond target; and
10. powered vehicle stationary in a prohibited zone.

The approved alternates are excessive dock vehicle dwell, dock occupancy and
turnover, unguarded open dock, and directional pallet/load-unit movement count.
The last item is deliberately an alternate rather than a first-ten preset
because it is narrower than the approved dwell, congestion, interaction, PPE,
and egress workflows.

“Route-separation breach” means a pedestrian is outside the configured
pedestrian route while powered-vehicle traffic is active in the paired traffic
area. It is distinct from a generic restricted-zone rule because it evaluates
two configured routes and the presence of active vehicle traffic. “Blocked
egress” is limited to visible detected obstruction within a configured zone;
it never claims that an exit is legally clear, compliant, usable, or free of a
hidden obstruction.

### 6.2 Approved model, data, evaluation, and planning direction

- **Model:** start Phase 4 planning with the Ultralytics YOLO Small family.
  Consider Medium only if Small fails frozen warehouse-quality requirements.
  Phase 4 must bind the exact generation, base artifact and digest, tracker,
  preprocessing, runtime, export, and release provenance before comparing or
  promoting an artifact.
- **Data:** plan the initial technical corpus around exact, source-grouped
  versions of Addverb Warehouse, LOCO v1, and SH17. Normalize ontology, audit
  labels, quarantine duplicates/derivatives, and preserve an independent real
  fixed-camera final test. NVIDIA synthetic warehouse data is an optional
  later gap-analysis source, not an initial dependency.
- **Evaluation:** use the P3-006 protocol. Per-class, source, error, tracking,
  calibration, rule, fault, and repeatability evidence remains mandatory.
  Phase 4 may set numeric gates only after characterizing the exact datasets
  and error costs, and before accessing the blind final test.
- **Execution:** plan locally first and spend nothing by default. Any paid
  compute, data, external service, deployment, or hardware is
  a separate later action requiring explicit authority.
- **Handoff:** P3-008 must independently review agreement among the decision
  register, source research, capability matrix, evaluation protocol, roadmap,
  and product documents. Only a clean P3-008 closeout authorizes detailed
  Phase 4 planning.

These decisions do not download data or weights, train a model,
implement a preset, prove warehouse performance, authorize customer use, or
support safety/compliance/capacity claims.

## 7. Research record templates

### 7.1 External fact record

Every material current external fact records:

| Field | Requirement |
|---|---|
| Record ID | Stable ticket-local identifier |
| Claim | One precise paraphrased fact, not a marketing inference |
| Publisher/owner | Organization responsible for the source |
| Source | Canonical URL or official document identifier |
| Source type | Binding term, official documentation, official dataset/model card, original paper, regulator/standard, or secondary discovery context |
| Version/date | Applicable version/effective date when published |
| Accessed | Calendar date checked |
| Supports | Exact conclusion this source supports |
| Does not support | Nearby claim a reader might incorrectly infer |
| Status | Verified, ambiguous, stale, secondary-only, or superseded |
| Record class | Repository fact, external fact, hypothesis, recommendation, legal question, founder decision, or later-phase work |
| Uncertainty | What is unknown and how it could change the conclusion |
| Decision owner | Researcher, founder, legal reviewer, or later-phase owner; research never impersonates another owner |
| Stop/escalation | Trigger and affected action when this evidence is insufficient |
| Private record | Safe reference only; never private terms/contact data in the repository |

Search snippets and generated summaries may locate evidence but cannot serve as
the final source. Material licensing and technical claims use current official
sources whenever available.

### 7.2 Preset candidate record

Each candidate records: stable ID/name, warehouse pain point, intended user,
objective fixed-camera observation, evidence-supported value hypothesis,
entities/model tasks, preliminary zones/timing/relations, evidence/review/action
shape, false-positive/false-negative/not-observable/misuse risk, similarity to
other candidates, source records, and one of `ADVANCE`, `HOLD`, `REFRAME`, or
`REJECT`. Scoring must explicitly cover all ten parent-plan dimensions:
customer value, fixed-camera observability, model feasibility, data readiness,
capability reuse, configuration burden, evaluation feasibility, operational
risk, compute implications, and industry portability.

### 7.3 Capability status record

Each required capability records: owning candidate(s), semantic description,
current status using §3, code/test evidence when existing, proposed layer
(`core`, `warehouse package`, `model package`, `UI`, `evidence/reporting`),
multi-rule sharing/isolation implications, data/evaluation dependency, later
phase owner, and unresolved risk.

### 7.4 Rights record

Every model/tool/dataset component is assessed separately for code, weights,
media, annotations, metadata, trained outputs, exports, and deployment. Record
canonical terms, owner, version/date, commercial/private use, modification,
redistribution, attribution, source/share-alike, field-of-use, termination,
audit, privacy/provenance, account/acceptance requirement, uncertainty, and one
of:

- `CANDIDATE`;
- `UNDER_REVIEW`;
- `QUALIFIED_FOR_DECISION`;
- `APPROVED_FOR_LATER_ACQUISITION` (founder only);
- `EXCLUDED`; or
- `LEGAL_REVIEW_REQUIRED`.

### 7.5 Cost record

Record currency, billing unit, public/list/estimate/quote-required status,
one-time and recurring components, volume assumptions, date, tax/support/data
exclusions, likely range, and uncertainty. Do not contact a vendor or disclose
private pricing.

### 7.6 Stop and escalation record

Each stop or escalation records:

| Field | Requirement |
|---|---|
| Record ID | Stable ticket-local identifier |
| Trigger | Exact fact, ambiguity, term, missing evidence, or requested action that crossed a stop condition |
| Evidence | Repository or external source records supporting the stop |
| Affected scope | Ticket, candidate, component, claim, decision ID, and blocked downstream action |
| Severity | Critical, High, Medium, or Low with rationale |
| Blocking status | Blocking, excluded path, legal review required, or non-blocking limitation |
| Permitted alternatives | Read-only/in-scope paths that do not bypass the condition |
| Required owner | Founder, legal reviewer, external rights holder, or named later phase |
| Unblock condition | Specific evidence or authorization required; “use best judgement” is insufficient |
| Disposition | Open, resolved with evidence, excluded, deferred, or superseded |

## 8. Independent findings and verification performed for P3-001

### 8.1 Findings retained for later work

| Finding | Severity | Disposition | Later owner |
|---|---|---|---|
| C3-001 — Code comments and names say ByteTrack, but no tracker is pinned and locked Ultralytics 8.4.114 defaults to TrackTrack. Algorithm behavior can therefore change with dependency resolution; track IDs may also reset within one persisted stream-session identity during recovery. | High inventory-integrity risk; not a P3-001 runtime regression | Inventory corrected. P3-003 may assume only generic process-local tracking; P3-004 must assess the dependency path; Phase 4/5 must explicitly select, pin, test, and document the tracker before warehouse rule implementation. | P3-003, P3-004, Phase 4/5 |
| C3-002 — The live semantic bundle records an opaque model/pipeline identity, but the edge does not bind it to a verified local weight digest or model registry entry. | High provenance limitation for future model releases | Recorded as `PARTIAL`; no current model-artifact provenance claim is permitted. The selected Phase 4 model pipeline and Phase 5 contracts must close this before release. | P3-003/P3-006 handoff, Phase 4/5 |
| C3-003 — Core/server geometry accepts harmless repeated vertices while browser setup rejects duplicate points. | Low consistency limitation | Inventory wording distinguishes browser and server behavior. No Phase 3 code change is justified; Phase 5 configuration design must choose one canonical rule if it matters to preset contracts. | P3-003/Phase 5 |

### 8.2 Verification evidence

- Repository inspection covered all `src/warehouse_vpc` packages,
  configuration samples, web administration sources, Phase 0–2 tests,
  governing plans, and locked dependency declarations.
- `.venv/bin/python -m pytest --collect-only -q tests/test_*.py tests/phase1
  tests/phase2` collected **1,250 tests**. Collection is structural evidence
  only; P3-001 does not convert test names into model-quality evidence.
- The focused capability suite used this exact invocation:

  ```sh
  .venv/bin/python -m pytest -q tests/test_config.py tests/test_ingestion.py tests/test_zone_geometry.py tests/test_vpd_evaluator.py tests/test_evidence_capture.py tests/test_review.py tests/test_reporting.py tests/test_agent.py -m 'not integration' tests/phase2/edge/test_live_source.py tests/phase2/edge/test_rtsp_connector.py tests/phase2/edge/test_live_evaluator.py tests/phase2/edge/test_live_execution.py tests/phase2/edge/test_live_evidence.py tests/phase2/edge/test_live_control.py tests/phase2/cloud/test_live_review_reporting.py tests/phase2/contracts/test_live_contract_core.py
  ```

  It completed with **357 passed, 5 skipped, 3 deselected**.
  The five skips require a separately created `--phase2-run-id` durable-cloud
  integration environment; the three deselections were explicitly marked
  model/video integration tests. No executed behavior failed.
- Direct locked-environment inspection found `tracker: tracktrack.yaml` in
  `.venv/lib/python3.12/site-packages/ultralytics/cfg/default.yaml` and
  `tracker_type: tracktrack` in its referenced tracker configuration. This
  current-environment fact explains C3-001; P3-004 must still use official
  upstream sources for a model-stack decision.
- `node --test web/tests/zone-geometry.test.mjs
  web/tests/phase2-camera-setup.test.mjs` passed **5/5** targeted UI contract
  tests. Node emitted one non-failing package-module-type performance warning.
- Three independent read-only reviewers challenged code capability accuracy,
  governing product/scope consistency, and evidence/test sufficiency. Their
  substantive findings are corrected or retained in §8.1; the governing
  plan/backlog authorization and Product Foundation catalogue conflict were
  synchronized in this ticket.
- All three reviewers returned `CLEAN` after the corrections: no remaining
  material capability overstatement, missing boundary, evidence gap, or scope
  conflict was found.
- The pinned Gitleaks repository candidate scan passed across **3 scopes, 1,840
  files, and 19,449,689 bytes**. Referenced-file checks and `git diff --check`
  passed.
- Final independent reviewer disposition is completed before commit and
  recorded below.
- No external research, runtime code change, dataset/model content, account,
  purchase, training, deployment, camera connection, or push occurred.

## 9. P3-001 acceptance disposition

**Accepted:** P3-001 satisfies its inventory, evidence-control, decision-control,
independent-review, and repository-safety acceptance criteria. P3-002 and
P3-004 are unblocked under their existing read-only research authority. C3-001
and C3-002 remain explicit later-phase constraints, not hidden P3-001 fixes.
