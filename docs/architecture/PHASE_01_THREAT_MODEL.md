# Phase 1 Threat Model

**Ticket:** P1-005 — Approve the Phase 1 threat model and verification matrix
**Version:** 1.0
**Date:** 2026-08-13
**Status:** Approved and verified — P1-005 complete
**Scope:** Phase 1 production-platform foundation only
**Verification matrix:**
[`PHASE_01_SECURITY_VERIFICATION_MATRIX.md`](PHASE_01_SECURITY_VERIFICATION_MATRIX.md)
**Governing decisions:**
[`PHASE_01_DECISION_REGISTER.md`](PHASE_01_DECISION_REGISTER.md)
**Trust contracts:**
[`PHASE_01_TRUST_CONTRACT_POLICY.md`](PHASE_01_TRUST_CONTRACT_POLICY.md)

## 1. Purpose and authority

This document defines the security model that Phase 1 cloud, edge, storage,
identity, configuration, synchronization, health, and administration tickets
must implement. It identifies the assets and boundaries in the approved
architecture, describes credible abuse and failure cases, and assigns each
required control to an implementation ticket and a final gate.

P1-005 closes threat-model completeness, not the threats themselves. A threat
whose control belongs to a later ticket remains `PLANNED` until that ticket
implements its focused tests and P1-040–P1-042 run the applicable failure,
security, and end-to-end gates.

This model is subordinate to the product requirements and Phase 1 decision
register. It cannot silently add live RTSP, multi-camera scheduling, SMS,
customer training, production-fleet operations, or another cloud/provider
boundary.

## 2. Method and risk policy

The model uses OWASP's four-question structure—what is being built, what can go
wrong, what will be done, and whether verification is sufficient—and applies
STRIDE-style prompts to each data flow and trust boundary. STRIDE is a discovery
aid, not the severity formula and not a substitute for product-specific abuse
cases.

### 2.1 Product-risk levels

| Level | Phase 1 meaning | Gate treatment |
|---|---|---|
| `CRITICAL` | Credible broad compromise, irreversible loss, or unsafe control of multiple tenants/installations | Blocks implementation promotion and Phase 1 closeout |
| `HIGH` | Credible tenant-isolation, credential, private-evidence, authorization, or durable-integrity failure | Blocks P1-041 and P1-043 until remediated or reassessed below High with evidence |
| `MEDIUM` | Bounded exposure or recoverable availability/integrity failure with compensating controls | Requires an owner, control, evidence, and deadline; blocks if it violates a mandatory pilot NFR |
| `LOW` | Limited impact with no mandatory-control violation | May be deferred with a recorded owner and rationale |

Scanner severity is evidence, not an automatic product-risk decision. A finding
may be reassessed only after recording its dependency path, deployed exposure,
untrusted-input reachability, available fix, compensating controls, owner, and
review date. A raw finding must never be silently suppressed.

No unresolved product-risk `CRITICAL` or `HIGH` finding may pass P1-041 or
P1-043. A mandatory Phase 1 security/data-handling requirement blocks the gate
even if someone labels the implementation defect Medium.

### 2.2 Threat lifecycle

| Status | Meaning |
|---|---|
| `PLANNED` | Required control/test has an owning future ticket |
| `IMPLEMENTED` | Owning ticket has implemented the control and focused test |
| `VERIFIED` | Applicable P1-040/P1-041/P1-042 gate evidence passed |
| `ACCEPTED` | Founder approved a bounded Medium/Low residual risk, owner, and review date |
| `BLOCKED` | Required control or evidence is missing or failed |

P1-005 threat rows begin as `PLANNED`. Documentation wording cannot promote a
row to `IMPLEMENTED` or `VERIFIED`.

## 3. System model

### 3.1 Phase 1 data flow

```mermaid
flowchart LR
    U[Invited administrator browser]
    CF[Private-origin CloudFront static UI]
    API[API Gateway + FastAPI Lambda]
    COG[Cognito user pool]
    DB[Aurora PostgreSQL]
    SM[AWS Secrets Manager]
    OBJ[Private versioned S3 + KMS]
    IOT[AWS IoT Core]
    EDGE[macOS edge supervisor]
    KC[macOS Keychain]
    SQL[Edge SQLite + durable outbox]
    EVD[Local event evidence]
    V1[Recorded-video v1 adapter]
    CI[GitHub Actions OIDC + CDK]

    U -->|TLS static assets| CF
    U -->|TLS tokens and API requests| API
    API -->|validate issuer, audience, subject| COG
    API -->|tenant-scoped SQL| DB
    API -->|credential create/replace only| SM
    API -->|authorized manifests and grants| OBJ
    API -->|scoped control and health| IOT
    EDGE <-->|outbound mutual TLS| IOT
    EDGE -->|short-lived bounded HTTPS upload| OBJ
    EDGE --> KC
    EDGE --> SQL
    EDGE --> EVD
    EDGE --> V1
    CI -->|short-lived scoped deployment role| API
    CI --> CF
    CI --> DB
```

The arrow from CI to a component means deployment or migration authority, not
application data-plane access. The edge-to-object-store arrow is authorized by
the cloud; the agent does not receive broad bucket credentials.

### 3.2 Explicit Phase 1 absences

- No production RTSP connection is opened.
- Camera metadata and an RTSP credential may be stored/delivered, but no cloud
  or edge endpoint performs a connection test.
- No continuous video upload route, message, object key, or UI action exists.
- No `ACTIVE` procedure or customer SMS path exists.
- No face recognition or customer-training pipeline exists.
- No automatic OTA, production Linux/CUDA qualification, fleet backup/restore,
  inbound warehouse listener, or multi-camera scheduler exists.
- No public signup, public S3 object, durable playback URL, or stored-secret
  readback exists.

Tests must verify relevant absences rather than merely hide them in the UI.

## 4. Protected assets and classification

| Asset | Classification | Required property |
|---|---|---|
| Human password, session/token material | `SECRET` | Cognito-owned; never persisted in application records or output channels |
| Agent private key and current X.509 credential | `SECRET` | One installation; protected locally; independently revocable |
| Pairing challenge | `SECRET` | Short-lived, single-use, pending-installation scoped |
| RTSP username/password/URI secret material | `SECRET` | Secrets Manager and local secret store only; no browser readback or ordinary persistence |
| Presigned upload/playback URL | `SECRET` | Short-lived, operation-specific, never logged or persisted as a durable object locator |
| Organization membership, role, invitations | `SENSITIVE AUTHORITY` | PostgreSQL source of truth; server-side authorization |
| Tenant/facility/installation/camera scope | `SENSITIVE AUTHORITY` | Derived from authenticated authority; payload scope is never trusted alone |
| Configuration bundle and exact active digest | `INTEGRITY CRITICAL` | Immutable, scoped, compatible, transactional apply/rollback |
| Event/evidence/outbox/idempotency records | `CUSTOMER SENSITIVE` | Tenant scoped, immutable identities, durable at-least-once convergence |
| Triggered clips and setup-safe synthetic media | `CUSTOMER SENSITIVE` | Private, encrypted, authorized, fixed retention |
| Audit records | `CUSTOMER SENSITIVE` | Append-only semantics, authorized access, no secrets |
| Health, diagnostics, logs, metrics | `OPERATIONAL SENSITIVE` | Bounded, allowlisted, redacted, no customer SMS |
| Deployment roles, migration authority, KMS policy | `PLATFORM AUTHORITY` | Least privilege, short-lived, reviewed, guarded teardown |

## 5. Actors and security assumptions

### 5.1 Intended actors

- Invited Organization Administrator.
- Invited Site Administrator with facility-bounded authority.
- One confirmed site-agent installation using its own certificate.
- Founder/developer operating the shared non-production environment.
- GitHub Actions using a repository/environment-scoped OIDC role.
- Approved AWS managed services acting within configured policies.

### 5.2 Adversarial or failure actors

- Unauthenticated internet client.
- Authenticated user attempting another organization/facility's identifiers.
- Stolen or stale human session.
- Unpaired, revoked, reinstalled, or compromised edge installation.
- Network participant replaying, delaying, dropping, or reordering messages.
- Malicious metadata/upload producer supplying paths, media declarations, sizes,
  digests, timestamps, or identifiers.
- Compromised dependency, CI workflow, developer token, or deployment role.
- Ordinary cloud, disk, database, process, and network failures.

### 5.3 Assumptions that must be verified later

- AWS managed-service TLS, KMS, Cognito, IoT, and IAM controls are correctly
  configured; service selection alone proves nothing.
- The supported macOS account and Keychain are controlled by the operator. Full
  endpoint compromise cannot be solved by this application, but credential
  scope, rotation, revocation, least privilege, and diagnostics limit impact.
- The warehouse LAN and future RTSP camera are not trusted application identity
  authorities. Phase 2 must extend this model before opening a stream.
- The shared development cloud environment may contain multiple synthetic test
  tenants; logical isolation is required even without real customers.

## 6. Trust boundaries

| Boundary | Crossing | Required enforcement |
|---|---|---|
| `TB-01` Public browser ↔ static UI/API | Untrusted parameters, tokens, responses | TLS, Cognito authentication, strict API schema, server-side authorization, safe errors |
| `TB-02` Cognito identity ↔ application authority | External issuer/subject mapped to internal user/membership | Signature/issuer/audience/expiry validation; PostgreSQL roles remain authoritative |
| `TB-03` Tenant/facility logical boundary | Shared API, database, bucket, logs | Complete scope, tenant-constrained repositories/FKs/object authorization, non-disclosing denial |
| `TB-04` Lambda ↔ AWS data services | SQL, secrets, objects, KMS, IoT operations | Least-privilege IAM, private resources, bounded inputs, audit, failure visibility |
| `TB-05` Cloud ↔ edge control plane | Enrollment, configuration, credential, health messages | Outbound mTLS, one installation identity, topic/scope policy, versions, replay controls |
| `TB-06` Edge ↔ S3 data plane | Triggered evidence bytes | Short-lived operation-specific grant, opaque key, size/type/digest verification |
| `TB-07` Edge process ↔ local protected state | Keychain, SQLite, evidence, logs | Contained paths, OS permissions, explicit migrations, transactions, bounded diagnostics |
| `TB-08` Repository/CI ↔ AWS deployment | Source, artifacts, CDK, migrations | Pinned actions, OIDC, reviewed diff, serialized migrations, guarded stateful teardown |
| `TB-09` Tests ↔ shared/ephemeral resources | Synthetic tenants, buckets, databases, agents | Run-specific namespace, scoped cleanup, no production credentials/customer footage |
| `TB-10` Camera metadata ↔ future camera LAN | RTSP metadata only in Phase 1 | No fetch, DNS resolution, socket, snapshot, or connection-test execution in Phase 1 |

## 7. Threat register

The verification matrix is authoritative for exact test evidence and gates.
Controls below name their first implementation owners.

### 7.1 Human authentication and tenant authorization

| ID | Threat/abuse case | Initial risk | Required prevention/detection | Owners |
|---|---|---|---|---|
| `AUTH-01` | Password guessing, credential stuffing, reset abuse, or stolen human session | High | Invite-only Cognito policy, strong password/rate controls, bounded revocable sessions, auth audit | P1-009, P1-017 |
| `AUTH-02` | Invitation theft, reuse, expiry bypass, wrong-organization claim, or concurrent acceptance | High | Random expiring single-use invite, atomic consume, server-selected membership, audit | P1-009, P1-010 |
| `AUTH-03` | Disabled user, removed role, or stale token retains authority | High | Validate token plus current internal membership/role; deny and audit revoked/stale authority | P1-009, P1-010 |
| `AUTH-04` | User substitutes organization/facility/resource IDs or exploits an IDOR | High | Server-derived complete scope, tenant-scoped repositories, composite constraints, non-disclosing denial | P1-007–P1-010 |
| `AUTH-05` | Database/object/audit paths disagree on tenant ownership or reveal another tenant's existence | High | Same authoritative scope at every store, opaque keys, authorization before lookup/result disclosure | P1-010, P1-011 |

### 7.2 Pairing, installation identity, and control transport

| ID | Threat/abuse case | Initial risk | Required prevention/detection | Owners |
|---|---|---|---|---|
| `PAIR-01` | Pairing challenge is guessed, stolen, brute-forced, expired, or reused | High | High entropy, short expiry, rate control, single-use atomic consume, generic denial, audit | P1-019 |
| `PAIR-02` | Concurrent confirmation, wrong-facility binding, or lost response issues ambiguous/duplicate authority | High | Explicit authorized confirmation, conditional transaction, stable pending installation, idempotent result | P1-019, P1-020 |
| `PAIR-03` | Private key leaves the installation or one credential is shared across agents | Critical | Local key generation/protected receipt, one cert per installation, schemas exclude private keys, leak scans | P1-014, P1-020, P1-021 |
| `PAIR-04` | Revoked, rotated, reset, or reinstalled agent retains old tenant access | High | Explicit lifecycle state, certificate/policy revocation, local removal, new installation identity, denial tests | P1-022 |
| `PAIR-05` | Agent publishes/subscribes or requests secrets/config across facility scope | High | Certificate-derived authoritative scope, least-privilege IoT topic/policy, payload-scope comparison | P1-021 |
| `PAIR-06` | Message replay, changed bytes under reused identity, out-of-order delivery, or forged/old timestamp | High | Message and operation identities, canonical digests, durable receipts, bounded freshness/skew, safe conflict | P1-021, P1-030, P1-033 |

### 7.3 Configuration integrity

| ID | Threat/abuse case | Initial risk | Required prevention/detection | Owners |
|---|---|---|---|---|
| `CFG-01` | Bundle is tampered, wrong scope, unsupported, or capability-incompatible | High | Immutable canonical digest, exact scope, schema/capability negotiation, structured reject, retain active bundle | P1-023, P1-024 |
| `CFG-02` | Old valid bundle is replayed/downgraded or status moves backward | High | Immutable versions, active pointer preconditions, monotonic status, current/previous compatibility policy | P1-023–P1-025 |
| `CFG-03` | Crash during apply produces partial configuration or a false acknowledgement | High | Stage/validate then transactional swap; recover old or new complete state; acknowledge exact active digest | P1-024, P1-025 |

### 7.4 RTSP and platform secret lifecycle

| ID | Threat/abuse case | Initial risk | Required prevention/detection | Owners |
|---|---|---|---|---|
| `SEC-01` | Browser/API reads back an existing RTSP secret or receives it in ordinary state | High | Write/replace-only UI/API, masked metadata, secret absent from domain/bundle/OpenAPI response | P1-026, P1-036, P1-037 |
| `SEC-02` | Wrong tenant/facility/installation retrieves a camera credential | Critical | Server-derived scope, confirmed paired installation, opaque reference, one authorized secret version | P1-026, P1-027 |
| `SEC-03` | Secret appears in logs, errors, metrics, audit rows, exports, diagnostics, fixtures, or snapshots | High | Allowlisted structures, centralized redaction, unsafe-field rejection, synthetic canary scan | P1-017, P1-026–P1-028 |
| `SEC-04` | Plaintext enters SQLite/files or a replaced/revoked secret remains usable locally | High | `LocalSecretStore`, Keychain on macOS, no ordinary persistence, atomic replace/remove, restart/offline tests | P1-014, P1-027, P1-028 |
| `SEC-05` | Secret-manager outage or interrupted delivery causes plaintext fallback, split versions, or silent loss | High | Fail closed, stable version reference, idempotent same-agent retry, visible state, no plaintext error | P1-026–P1-028 |

### 7.5 Event/evidence synchronization and upload

| ID | Threat/abuse case | Initial risk | Required prevention/detection | Owners |
|---|---|---|---|---|
| `SYNC-01` | Malicious filename/key, MIME confusion, oversized upload, corrupt bytes, or digest forgery | High | Cloud-generated opaque key, bounds, allowlisted media, declared size/digest, post-upload verification | P1-029–P1-031 |
| `SYNC-02` | Continuous or non-triggered footage is uploaded through a generic data path | Critical | No generic video route/grant; manifest must reference eligible triggered evidence; absence and negative tests | P1-029, P1-031 |
| `SYNC-03` | Duplicate delivery or idempotency key reuse creates duplicate/mutated effects | High | Transactional outbox, tenant-scoped unique receipt, exact replay returns original ack, conflicts quarantine | P1-029, P1-030 |
| `SYNC-04` | Timeout/lost acknowledgement/partial upload loses work or marks incomplete evidence available | High | Durable retry state, immutable grant/key, verify before complete, reconciliation, local retention until ack | P1-030–P1-032 |
| `SYNC-05` | SQL authorization and S3 key/grant authorization disagree, or presigned URL is reused too broadly | High | One authoritative manifest scope, operation-specific short TTL, exact method/key/size/type, access audit | P1-011, P1-030, P1-031 |
| `SYNC-06` | Delayed/out-of-order lifecycle update moves an event backward or detaches evidence | High | Monotonic transition version, immutable IDs, valid transition checks, visible awaiting-evidence state | P1-029–P1-032 |

### 7.6 Data access, retention, and paths

| ID | Threat/abuse case | Initial risk | Required prevention/detection | Owners |
|---|---|---|---|---|
| `DATA-01` | S3 versioning, multipart remnants, or metadata/object disagreement defeats deletion | High | Fixed current/noncurrent lifecycle, deletion states/retry/reconciliation, final confirmation | P1-011, P1-031, P1-039 |
| `DATA-02` | Unauthorized evidence playback, enumeration, or unaudited access | High | Authorize before lookup/grant, opaque key, short playback URL, access audit, non-disclosing denial | P1-010, P1-011, P1-036, P1-039 |
| `DATA-03` | Customer filename/name/path escapes an edge root or overwrites another event | High | Opaque IDs, contained paths, atomic exclusive create, safe local manifests, reject traversal/symlinks | P1-012, P1-015, P1-016 |

### 7.7 Edge availability and durable state

| ID | Threat/failure | Initial risk | Required prevention/detection | Owners |
|---|---|---|---|---|
| `EDGE-01` | Low/full disk silently drops evidence, outbox work, logs, or database commits | High | Reserve checks, explicit failed/degraded state, bounded logs, retain finalized records, recovery test | P1-013, P1-016 |
| `EDGE-02` | Corrupt database or failed migration starts with partial/incorrect state | High | Versioned migrations, transaction/backup strategy, integrity check, explicit blocked/degraded startup | P1-012, P1-016 |
| `EDGE-03` | Two supervisors or crash/shutdown races duplicate work or lose durable state | High | Single-instance lease, bounded shutdown, transaction boundaries, restart recovery, original IDs | P1-013, P1-016 |
| `EDGE-04` | Missing MPS silently falls back to CPU or runtime/platform coupling blocks later migration | Medium | Explicit capability gate, no fallback, narrow adapters, diagnostics, Phase 0/MPS regression | P1-018 |

### 7.8 Cloud, metadata, observability, and deployment

| ID | Threat/failure | Initial risk | Required prevention/detection | Owners |
|---|---|---|---|---|
| `OPS-01` | Camera metadata/RTSP fields trigger SSRF, DNS, socket, or snapshot behavior in Phase 1 | High | Store/validate metadata only; no connection-test/fetch route; negative network-effect tests | P1-007–P1-010 |
| `OPS-02` | Logs/metrics expose identity or create unbounded cardinality/cost and disk use | Medium | Allowlisted structured events, forbidden dimensions, explicit retention/rotation, bounded diagnostics | P1-017 |
| `OPS-03` | Compromised dependency, workflow, long-lived CI key, or overbroad OIDC role changes platform state | High | Locked dependencies, audits, secret scan, pinned actions, short-lived scoped OIDC, reviewed CDK diff | P1-006, P1-017 |
| `OPS-04` | IaC teardown or migration damages shared state; incompatible code promotes after failure | High | Guard stateful deletion, environment scope, serialized additive migration, fail promotion, forward repair | P1-006, P1-007 |
| `OPS-05` | Cloud/Aurora/Secrets/S3/IoT outage or cold resume causes loss, plaintext fallback, or retry storm | High | Bounded retry/backoff, local durability, explicit state, cold-resume tests, no fallback secret channel | P1-006, P1-007, P1-013, P1-016 |

### 7.9 Health and privacy boundaries

| ID | Threat/abuse case | Initial risk | Required prevention/detection | Owners |
|---|---|---|---|---|
| `HLT-01` | Forged, stale, duplicate, or out-of-order heartbeat produces false current health | Medium | Certificate scope, receive time, bounded sequence/version, Shadow current state, transition persistence | P1-033–P1-035 |
| `HLT-02` | Health state creates customer SMS or unbounded heartbeat/history/metric records | Medium | Health structurally ineligible for notification intent, Shadow latest, persist transitions only | P1-017, P1-033–P1-035 |
| `PRIV-01` | Real customer footage/credential enters tests or Phase 1 enables face recognition/training use | High | Synthetic/approved recorded fixtures only, no training pipeline, no facial identity schema/model/path | P1-006, P1-029, P1-039 |

## 8. Dependency and scan baseline

P1-005 performed a current, non-mutating dependency review before defining the
future scan gates:

| Baseline | Result | Disposition |
|---|---|---|
| `npm audit --json` on CDK 2.264.0 | One High `GHSA-rgw5-rvv9-x895`; bundled `brace-expansion` 5.0.8 | Remediated in P1-005 by exact `aws-cdk-lib` 2.265.0 patch upgrade |
| Published CDK 2.265.0 tarball inspection | Bundled `brace-expansion` 5.0.9 | Confirmed outside advisory range before repository update |
| `npm audit --json` after update | Zero known vulnerabilities across the locked Node graph | Passed on 2026-08-13; future scans still required |
| `pip-audit` against the installed locked `.venv` site-packages | No known third-party vulnerabilities; unpublished local package skipped | Baseline passed; P1-017 must add a reproducible lock-derived CI invocation |

No vulnerability exception is required for the resolved Node finding. Automated
`audit fix` is prohibited: upgrades must be explicit, locked, reviewed, and
followed by full tests/build/synth.

## 9. Required control and gate ownership

- P1-006–P1-039 implement their assigned controls and focused tests.
- P1-017 establishes the lean scan/redaction/observability baseline. Phase 1
  does not require paid GitHub Code Security, Sentry, Datadog, or a hosted
  scanner.
- P1-040 executes cross-component failures and durable-boundary fault injection.
- P1-041 executes tenant isolation, pairing abuse, replay, revoked-agent,
  canary, upload, dependency, secret, and infrastructure security verification.
- P1-042 executes the complete development-host scenario and Phase 0/MPS
  regressions.
- P1-043 records final evidence, residual risks, cost, and founder approval.

## 10. Review triggers

Update this model before or with any change that:

- opens a real RTSP stream, camera test, or snapshot path;
- adds SMS, another notification channel, or an `ACTIVE` procedure;
- introduces customer training use, face/person identity, or a new data
  processor;
- adds public signup, MFA/SSO, enterprise identity, or another human role;
- changes cloud provider/region, tenant-isolation model, evidence residency, or
  encryption/key model;
- adds a generic upload, durable public URL, inbound edge listener, automatic
  OTA, Linux/CUDA pilot host, or multi-camera scheduler;
- changes retention, secret persistence, pairing, replay, or idempotency
  semantics; or
- accepts a Critical/High scanner or product-risk finding.

Routine implementation must update the verification matrix when a test path,
ticket owner, or evidence artifact changes.

## 11. P1-005 approval statement

The founder approved the risk-gate policy, contextual scanner triage, lean free
tooling, bounded evidence model, completed threat inventory, and linked
verification matrix. P1-005 is complete and Gate A permits P1-006, P1-012, and
P1-017 to begin their independent Wave B lanes.
