# Phase 2 Live-Workflow Threat Model

**Ticket:** P2-001 — Define Phase 2 live threat model and verification matrix
**Version:** 0.3
**Date:** 2026-08-30
**Status:** Qualified Phase 2 functional closeout approved through P2-028; ED2-003 preserves P2-029 evidence obligations as unverified and reassigns their representative exercise to Phase 8
**Scope:** One authorized RTSP-over-TCP/H.264 camera, one paired Apple Silicon/macOS/MPS installation, and the Phase 2 shadow-only workflow
**Verification matrix:** [PHASE_02_SECURITY_VERIFICATION_MATRIX.md](PHASE_02_SECURITY_VERIFICATION_MATRIX.md)
**Parent plan:** [PHASE_02_LIVE_VERTICAL_SLICE.md](../build/PHASE_02_LIVE_VERTICAL_SLICE.md)
**Founder decisions:** [PHASE_02_DECISION_REGISTER.md](PHASE_02_DECISION_REGISTER.md)
**Phase 1 baseline:** [PHASE_01_THREAT_MODEL.md](PHASE_01_THREAT_MODEL.md) and [PHASE_01_SECURITY_VERIFICATION_MATRIX.md](PHASE_01_SECURITY_VERIFICATION_MATRIX.md)

## 1. Purpose and authority

This document extends, and does not replace, the approved Phase 1 threat model.
It identifies the new data flows and privilege boundaries introduced by one
bounded live-camera workflow, maps credible threats to their implementation
owners, and links each threat to an executable verification obligation in the
companion matrix.

P2-001 completes the *design completeness* gate only. It does not prove that an
RTSP client, cloud account, camera, source test, setup snapshot, live adapter,
or browser workflow is implemented or safe. All threat rows begin as `PLANNED`
unless their later owning ticket and prescribed final gate supply evidence.

The product foundation, product specification, roadmap, Phase 1 approved
architecture, Phase 2 parent plan, and Phase 2 decision register take
precedence over this document. This model cannot silently add a camera protocol,
continuous-video path, new role, cloud provider, retention policy, data
processor, model-training path, or pilot claim.

## 2. Method, risk policy, and lifecycle

The model applies OWASP's four questions and STRIDE-style prompts to each new
data flow and trust boundary. Those prompts help find threats; the product
risk level and the approved Phase 2 boundaries decide treatment.

| Level | Phase 2 meaning | Gate treatment |
|---|---|---|
| `CRITICAL` | A credible secret, private-video, cross-tenant, or control-plane failure that can create broad unauthorized camera observation or irreversible exposure | Blocks the owning ticket, P2-024, P2-028/P2-029 when applicable, and P2-030 closeout |
| `HIGH` | A credible scope, credential, evidence, false-coverage, durable-integrity, or unauthorized-operation failure | Blocks the owning ticket and its required final gate until fixed or formally reassessed below High with evidence |
| `MEDIUM` | Bounded availability, diagnosis, cost, or integrity risk with a compensating control that does not violate a mandatory requirement | Requires an owner, control, evidence, and review date; blocks a gate if it violates a mandatory requirement |
| `LOW` | Limited impact without a mandatory-boundary violation | May be deferred only with a recorded owner and rationale |

| Status | Meaning |
|---|---|
| `PLANNED` | A future owner ticket and required verification are named, but the control is not yet evidenced. |
| `IMPLEMENTED` | The owner merged the control and focused test. |
| `VERIFIED` | The applicable P2-023/P2-024/P2-025 and, where required, P2-027/P2-028/P2-029 gate passed against the audited commit. |
| `TRANSFERRED` | A founder-approved boundary amendment moved an unmet gate intact to the next phase; it is neither verified nor waived. |
| `ACCEPTED` | The founder approved a bounded Medium/Low residual risk, owner, and review date. |
| `BLOCKED` | A required control or test is absent or failed. |

No unresolved product-risk `CRITICAL` or `HIGH` finding may pass P2-024 or
P2-030. A scanner severity is evidence, not an automatic product-risk decision;
any contextual reassessment must record exposure, reachability, compensating
control, owner, review date, and verification command.

## 3. Decision facts versus implementation claims

HD2-001 through HD2-005 are approved founder decisions. They constrain future
work; they are not test evidence and do not make an unimplemented behavior
safe. The distinction is intentional:

| Approved decision fact | Later implementation claim that still requires evidence |
|---|---|
| One controlled RTSP-over-TCP/H.264 source on the private LAN; WarehouseProof consumes no audio and uses no ONVIF | P2-010 proves video-only source admission and protocol enforcement even when a camera advertises audio; P2-028/P2-029 prove the allowed physical sources only at their gates. |
| Triggered clips and explicit setup snapshots are the only transferable pixels; objects retain for 30 days and metadata for 12 months | P2-012/P2-014/P2-017 prove bounded capture and reuse of the existing evidence/retention paths; P2-024 verifies absence of bypasses. |
| A process-local developer overlay is optional, disabled by default, and not network accessible | P2-013 proves its isolation and non-blocking behavior; it is never evidence that browser video is allowed. |
| A Site Administrator explicitly starts/pauses shadow monitoring; bounded recovery may resume only while every safety condition remains valid | P2-007/P2-015/P2-016 prove distinct requested and operational state, acknowledgement, blocking, recovery, and audit. |
| One eight-observable-hour fixed-camera exercise qualifies the representative release before permanent procurement | P2-029 supplies safe aggregate measurement only; it cannot by itself establish capacity, model accuracy, activation readiness, or pilot readiness. |

## 4. System model

### 4.1 New and reused data flows

```mermaid
flowchart LR
    ADMIN[Scoped Site Administrator browser]
    CLOUD[Existing authenticated cloud API and control plane]
    CONFIG[Immutable live-shadow configuration]
    EDGE[Existing paired EdgeSupervisor]
    SEC[Keychain-backed credential in protected process memory]
    SOURCE[Authorized private-LAN RTSP/H.264 source]
    LIVE[Phase 2 continuous execution adapter]
    LOCAL[Existing SQLite, evidence, and durable outbox]
    OBJ[Existing verified object/evidence path]
    REVIEW[Existing scoped review and playback-grant path]
    OVERLAY[Opt-in process-local developer overlay]
    CI[Controlled AWS account and CI/CDK boundary]

    ADMIN -->|authenticated scoped setup, confirmation, start/pause, review| CLOUD
    CLOUD -->|outbound paired control and acknowledged bundle| EDGE
    EDGE -->|validated live configuration| CONFIG
    EDGE -->|retrieve current credential locally| SEC
    SEC -->|memory-only client construction| LIVE
    SOURCE -->|RTSP/TCP H.264 video selected; audio never subscribed| LIVE
    LIVE -->|transactional event/evidence/outbox effects| LOCAL
    LOCAL -->|existing bounded grants and verified objects| OBJ
    OBJ -->|authorized event evidence only| REVIEW
    CLOUD -->|server-derived safe projections only| ADMIN
    LIVE -. bounded post-inference best-effort handoff .-> OVERLAY
    CI -->|least-privilege deploy/verify only| CLOUD
```

The diagram does not authorize any arrow by itself. In particular, it has no
browser-to-camera, cloud-to-camera, inbound-edge, continuous-frame upload,
overlay network, audio-consumption, ONVIF, or generic media-upload arrow.

### 4.2 Explicit Phase 2 absences

- No real source connection before P2-028; no final fixed-camera exercise
  before P2-029.
- No browser live video, live detections, raw-frame endpoint, cloud proxy,
  public camera exposure, port forwarding, or inbound edge listener.
- No audio subscription, decoding, buffering, analysis, transfer, or storage;
  no ONVIF discovery/provisioning, another camera, CPU fallback,
  Linux/CUDA qualification, server purchase, or capacity guarantee.
- No `ACTIVE` procedure, notification/SMS/email/webhook, automatic action,
  discipline, facial recognition, identity recognition, model training, or
  fine-tuning.
- No new evidence store, outbox, object protocol, broad bucket credential,
  durable public URL, retention override, or private intake record in source
  control.

Where code could otherwise violate an absence, the matrix requires a negative
test, route/schema/policy assertion, or repository scan rather than relying on
documentation alone.

## 5. Protected assets and actors

| Asset | Classification | Required property |
|---|---|---|
| RTSP URI, username, password, and derived client string | `SECRET` | Write-only in the UI; held only by the existing secret stores and protected edge process memory; never logged, persisted normally, rendered, or returned. |
| Raw frames and overlay frames | `RESTRICTED LIVE MEDIA` | Stay local; no cache, export, upload, log, diagnostic, browser state, or generic object path. |
| Triggered event clips and explicit setup snapshots | `CUSTOMER SENSITIVE` | Use existing exact kind/size/type/digest verification, tenant scope, encryption, 30-day object retention, and audited playback grants. |
| Camera, installation, profile, configuration, stream-session, event, and evidence identities | `INTEGRITY CRITICAL` | Server/edge-derived complete scope and immutable provenance; never substituted from browser or source metadata. |
| Requested/acknowledged operational state and coverage gaps | `SAFETY CRITICAL` | Truthful, audited, bounded, monotonic representation; a gap is never normal observation. |
| Occurrence time and monotonic timing | `INTEGRITY CRITICAL` | Unsafe clock conditions block event attribution and normal-coverage claims. |
| Local overlay setting and frames | `LOCAL DEVELOPMENT ONLY` | Explicit host-local opt-in, default off, no listener/socket/persistence/telemetry, best effort only. |
| Account controls, CI/CDK authority, budgets, and private camera intake | `PLATFORM AUTHORITY` | Least privilege, safe aggregates in the repository, no account IDs/endpoints/credentials/intake details committed. |

Adversarial and failure actors include an internet client, scoped user attempting
identifier substitution, malicious or misconfigured camera/source, untrusted
LAN participant, stale/revoked or compromised installation, cloud/network/disk/
database failure, a slow or broken local overlay, and a compromised dependency
or deployment identity. The private LAN and camera are not application identity
authorities.

## 6. Trust boundaries

| Boundary | Crossing | Required enforcement |
|---|---|---|
| `P2-TB-01` Browser to cloud setup/control/review | Untrusted parameters and authenticated human requests | Existing token and complete-scope authorization; separate explicit/audited setup, confirmation, start, pause, and review actions; safe errors only. |
| `P2-TB-02` Cloud control to paired edge | Versioned live configuration, setup requests, state/evidence acknowledgements | Existing outbound mTLS identity and replay controls; immutable capability-compatible bundle; no direct browser command or inbound listener. |
| `P2-TB-03` Edge protected process to camera LAN | Credential-derived RTSP/TCP H.264 source connection | Installation/current-credential authority, source admission allowlist and private-LAN enforcement, explicit video-only subscription with no audio processing, bounded safe errors; no DNS/SSRF-like side effect before admission. |
| `P2-TB-04` Live adapter to local durable state | Frames, sessions, event/evidence effects, coverage state | Existing contained store and transactional event/outbox boundary; one session per observable connection; reserve/corruption/restart protection. |
| `P2-TB-05` Edge to existing evidence/object path | Setup snapshot or triggered event evidence only | Existing opaque operation-specific grants, manifest verification, idempotency, retention, and audited playback; no continuous or generic media transfer. |
| `P2-TB-06` Edge live adapter to local overlay | Best-effort post-inference frame/result handoff | Process-local default-off handoff with no listener, socket, persistence, logging, remote control, or pipeline backpressure. |
| `P2-TB-07` Cloud to browser review/report projection | Safe state, verified evidence access, labels, notes, report | Server-derived tenant/facility scope, short audited playback grants, safe bounded note rendering, no RTSP/raw-frame/live state. |
| `P2-TB-08` Repository/CI to controlled AWS environment | IaC, migration, deploy/verification authority | Existing OIDC/least-privilege/CDK protections plus designated-account, tag, budget, and teardown controls; no account-specific facts in the repository. |

## 7. Threat register

The companion matrix is authoritative for exact test ownership, test form, final
gate, and safe evidence. All rows are `PLANNED` at P2-001 completion.

### 7.1 Source admission and secret handling

| ID | Threat or failure | Initial risk | Required prevention/detection | Owners |
|---|---|---|---|---|
| `LIVE-01` | A supplied source URI, hostname, redirect, scheme, port, or resolved address causes SSRF-like fetches, public/internet connection, cloud/browser proxy, or unapproved private target access | Critical | Strict RTSP/TCP/H.264-only source admission, private-LAN policy, no redirect/discovery/proxy path, safe validation before connection, negative network-effect tests | P2-001, P2-010, P2-024, P2-028, P2-029 |
| `LIVE-02` | Audio is subscribed, decoded, buffered, analyzed, transferred, or stored; or ONVIF, an unsupported codec/protocol, a second camera, or implicit CPU fallback is admitted as a convenient source/runtime variation | High | Exact compatibility/capability gate, video-only subscription even when audio is advertised, no audio data path, one configured camera, MPS-only admission, explicit reject/block states | P2-004, P2-010, P2-011, P2-028, P2-029 |
| `LIVE-03` | URI/credential/client string leaks through process arguments, library exceptions, logs, metrics, diagnostics, environment, SQLite/files, browser/generated artifacts, or overlay rendering | Critical | Existing write-only/Keychain boundary, memory-only construction, argument-free process integration, centralized safe errors/redaction, synthetic canary traversal and generated-artifact scan | P2-010, P2-013, P2-024 |
| `LIVE-04` | Wrong tenant/facility/installation/camera/credential version can source-test, snapshot, configure, monitor, or recover another camera | Critical | Complete server/installation-derived scope, paired current identity and credential-version checks, opaque references, non-disclosing denial, audited allowed actions | P2-005, P2-007, P2-010, P2-014, P2-015, P2-024 |

### 7.2 Configuration, control, and setup workflow

| ID | Threat or failure | Initial risk | Required prevention/detection | Owners |
|---|---|---|---|---|
| `CFG2-01` | A non-live bundle is reinterpreted, a tampered/wrong-scope/incompatible live bundle applies, or a replay/downgrade changes active behavior | High | New explicit live capability/version, canonical immutable digest, exact scope, stage/validate/atomic swap, old/new complete-state recovery, capability rejection | P2-004, P2-007, P2-009, P2-015, P2-023 |
| `CTRL-01` | Configuration publication, camera change, or a browser request silently substitutes for separate procedure confirmation, start, pause, or review authority | High | Separate server-authorized/audited actions with exact identities; browser remains non-authoritative; pause removes requested monitoring | P2-007, P2-018, P2-019–P2-022, P2-025 |
| `CTRL-02` | Restart/reconnect auto-resumes after explicit pause, revoked trust/credential, invalid profile/frame space, unsafe host/disk condition, or configuration change | High | Requested versus acknowledged state, complete safety revalidation, bounded retry, visible block reason, no implicit pause override | P2-015, P2-016, P2-023, P2-029 |
| `SETUP-01` | A source test or snapshot opens a second connection while monitoring, accepts a stale/invalid test, or creates unbounded/periodic preview capture | High | Per-camera operation exclusivity, monitoring pause/defer behavior, bounded test state, explicit single snapshot request only after valid test | P2-005, P2-010, P2-014, P2-019, P2-023 |
| `SETUP-02` | Snapshot bytes, dimensions, type, size, identity, grant, or profile-zone frame space are forged, cross-scoped, corrupt, or reused outside the setup flow | High | Existing verified object/manifests/grants plus frame-aware immutable profile validation and exact snapshot kind/limits | P2-005, P2-006, P2-014, P2-020, P2-024 |

### 7.3 Observation truthfulness, durability, and evidence

| ID | Threat or failure | Initial risk | Required prevention/detection | Owners |
|---|---|---|---|---|
| `OBS-01` | Authentication/open/decode failure, stale frame, source loss, reconnect storm, or resolution change produces a false healthy/monitoring state | High | Explicit bounded source state/retry, safe failure reason, last-observable-frame projection, frame-space block, no false event | P2-010, P2-011, P2-016, P2-023, P2-029 |
| `OBS-02` | An event spans an unobserved interval or tracker/evaluator state crosses reconnect, restart, source replacement, configuration replacement, credential replacement, or resolution boundary | Critical | New stream session at every observation boundary, explicit coverage gap, reset/flush semantics, no inferred unseen behavior | P2-009, P2-011, P2-012, P2-016, P2-023, P2-029 |
| `OBS-03` | Unsafe offset or wall-clock jump creates an untrustworthy occurrence time, reorders effects, or claims normal coverage | High | Controlled clock admission, timezone-aware occurrence instant plus monotonic timing, visible no-event safe state, bounded diagnostics | P2-004, P2-011, P2-016, P2-023 |
| `EDGE2-01` | Disk reserve, SQLite/migration, evidence finalization, cloud outage, crash, or shutdown loses/mutates live event/evidence state or creates duplicate cloud effects | High | Existing transactional local event/outbox, reserve/corruption/recovery rules, exact dispatcher reconciliation, bounded safe stop | P2-009, P2-012, P2-017, P2-023, P2-025 |
| `EVID-01` | Continuous frames, preview media, generic uploads, or non-triggered clips obtain an object route, broker message, manifest, grant, report field, support archive, or storage object | Critical | Reuse only allowed event-clip/setup-snapshot kinds; deny all generic/continuous kinds and paths; repository/API/IaC/output negative tests | P2-004, P2-012, P2-014, P2-017, P2-024, P2-025 |
| `EVID-02` | Event evidence or setup snapshots bypass fixed retention, verified availability, exact playback authorization, tenant scope, or deletion/recovery reconciliation | High | Existing manifest/object/retention lifecycle, 30-day object and 12-month metadata policy, audited exact-version grants, scoped deletion recovery | P2-012, P2-014, P2-017, P2-018, P2-023, P2-024 |

### 7.4 Overlay, review, and privacy boundaries

| ID | Threat or failure | Initial risk | Required prevention/detection | Owners |
|---|---|---|---|---|
| `OVERLAY-01` | The developer overlay opens a network/control surface, persists/exports/logs frames, exposes source secrets, alters inference/evidence, or blocks normal shutdown | High | Host-local default-off setting, no listener/socket/persistence/telemetry, post-inference best-effort drop behavior, secret-free renderer, process-boundary tests | P2-013, P2-024, P2-028 |
| `REVIEW-01` | Unauthorized user enumerates or plays evidence, labels/reviews another scope, modifies original event/configuration, injects unsafe note content, or receives live camera data | High | Existing scope-before-lookup and audited grant; immutable provenance; two-step review constraints; bounded safely rendered notes; no live-media API/UI shape | P2-018, P2-022, P2-024, P2-025 |
| `PRIV-01` | Real footage, identifiers, credentials, or private intake facts enter fixtures, documentation, test output, telemetry, repository history, or support artifacts | High | Synthetic-only automated fixtures/canaries, safe aggregate evidence, output-channel inventory/scans, private records outside repository | P2-001, P2-003, P2-024, P2-028, P2-029 |
| `PRIV-02` | The live slice grows a facial/identity or model-training/fine-tuning path, or a diagnostic score is presented as validated performance | High | Schema/route/dependency absence assertions, no identity fields, no training sink, calibration record without performance claim, closeout wording review | P2-007, P2-013, P2-024, P2-030 |

### 7.5 Cloud account and delivery boundary

| ID | Threat or failure | Initial risk | Required prevention/detection | Owners |
|---|---|---|---|---|
| `AWS2-01` | Wrong/shared account, broad human/CI role, untagged resource, uncontrolled cost, NAT/interface endpoint, unsafe teardown, or committed account fact undermines the controlled integration environment | High | Private account record, MFA/recovery and least privilege, OIDC only, tags/budget alerts/cost threshold, guarded teardown, synth/policy checks | P2-002, P2-026, P2-027, P2-030 |
| `CLOUD2-01` | Cloud/object outage, ambiguous acknowledgement, retry, or delayed projection causes blind duplicate PUT/delivery, lost local work, unsafe continued monitoring, or false coverage/report state | High | Existing immutable identities/idempotency receipts/outbox reconciliation, local reserve gate, truthful awaiting/degraded state, fault injection | P2-012, P2-015–P2-018, P2-023, P2-025, P2-029 |

## 8. Synthetic canaries and safe aggregate evidence

Automated tests must generate per-run nonfunctional values in the form:

```text
WVPC_P2_CANARY_<RUN_ID>_<CLASS>_<RANDOM_SUFFIX>
```

Classes are `RTSP_URI`, `RTSP_USER`, `RTSP_PASSWORD`, `SOURCE_HOST`,
`FRAME_BYTES`, `SNAPSHOT_BYTES`, `ACCOUNT`, and `PRIVATE_INTAKE`. The values
must be synthetic and must not resolve, authenticate, encode real footage, or
name a real camera/account/person. A syntactically useful fake URI may contain
a canary but must be guarded so tests cannot perform DNS, socket, or external
camera effects.

Every Phase 2 output channel added by a ticket must be scanned or asserted for
the applicable canary and for raw-frame absence: structured logs, safe errors,
metrics, audit rows, SQLite ordinary tables/exports, diagnostics, support
archives, contract/API/browser snapshots, generated clients/IaC, test reports,
overlay labels, and repository documentation/examples. Existing protected secret
stores are tested separately for absence from ordinary persistence. A missing
collectable channel fails the relevant security gate; `[REDACTED]` is allowed,
but the original canary must have zero matches.

Checked-in evidence is limited to the model, matrix, synthetic tests/fixtures,
safe commands, concise pass/fail outcomes, approved finding records, and safe
aggregate measurements. It never includes a real endpoint, credential, account
ID, camera identifier, private intake record, frame, clip, or raw scan output
that could contain one.

## 9. Required control and gate ownership

- P2-002 establishes the controlled AWS integration-account posture.
- P2-003 establishes the isolated synthetic environment, canary helpers, and
  safe collection/cleanup mechanics required by later tests.
- P2-004 through P2-022 implement the controls named in their threat rows and
  add focused tests without weakening Phase 0/1 tests.
- P2-023 verifies failure/compatibility behavior, P2-024 re-exercises security
  and privacy controls, and P2-025 composes the synthetic local user journey.
- P2-026 assembles and locally verifies the bounded AWS deployment; P2-027
  verifies the controlled AWS environment, P2-028 the approved iPhone
  lab source, and P2-029 owns the authorized fixed-camera measurement now
  assigned by ED2-003 to Phase 8. Those gates produce safe aggregate evidence
  only.
- P2-030 records the qualified functional threat disposition, residual risks,
  transferred measurement limits, and founder review. It does not convert an
  iPhone development result into a fixed-camera, pilot, or production claim.

The 2026-08-30 founder-approved closeout amendment does not change any threat
severity, mitigation, or evidence requirement in this model. Rows whose final
evidence depends on P2-029 are `TRANSFERRED`, not `VERIFIED`, and must pass in
Phase 8 before permanent procurement or pilot execution.

## 10. Review triggers and P2-001 completion statement

Update this model and its verification matrix before or with any change that
alters a source protocol/compatibility envelope, source admission rule, evidence
kind/retention/access boundary, trust/authority/role model, live recovery or
session semantics, public API, cloud provider/account posture, overlay data
path, camera count, training/identity use, or Phase 2 scope. A discovered
material conflict pauses the affected ticket for founder direction; it is not
silently worked around.

P2-001 is complete when every Phase 2 flow, privilege boundary, high-risk
condition from parent-plan Section 8, and code-enforceable scope exclusion has
a named threat/control/test/gate owner in the companion matrix. This document
and the matrix meet that design requirement. They introduce no live endpoint,
credential, footage, account identifier, camera connection, or runtime code.
