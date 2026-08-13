# Phase 1 Security Verification Matrix

**Ticket:** P1-005 — Approve the Phase 1 threat model and verification matrix
**Version:** 1.0
**Date:** 2026-08-13
**Status:** Approved and verified — P1-005 complete
**Threat model:** [`PHASE_01_THREAT_MODEL.md`](PHASE_01_THREAT_MODEL.md)
**Execution backlog:**
[`../build/PHASE_01_EXECUTION_TICKETS.md`](../build/PHASE_01_EXECUTION_TICKETS.md)

## 1. Purpose

This matrix converts every P1-005 threat into executable ownership. It states
which ticket implements the control, what test must exist, which closeout gate
re-exercises it, and what evidence may claim closure.

Rows are plans until their implementation tickets merge. A named future test is
not evidence that the control already exists.

## 2. Evidence vocabulary and closure rule

| Code | Test/evidence type |
|---|---|
| `UNIT` | Pure authorization, validation, canonicalization, state-machine, or redaction test |
| `STORE` | Database/migration/transaction/object-lifecycle constraint test |
| `CONTRACT` | Independent edge/cloud golden or invalid contract fixture |
| `INTEGRATION` | Isolated Cognito/AWS/service/repository/control-loop test |
| `FAULT` | Timeout, crash, interruption, disk, corruption, or service-failure injection |
| `SECURITY` | Adversarial tenant/replay/secret/upload/IAM/scan test |
| `E2E` | Complete supported-host and isolated-cloud scenario |

A row becomes `VERIFIED` only when:

1. its owning ticket control and focused test are merged;
2. its required gate passes against the audited commit;
3. evidence identifies the command/test, environment, commit SHA, and result;
4. secrets/customer footage are absent; and
5. no unresolved mandatory-control or Critical/High product risk remains.

## 3. Threat-to-verification matrix

### 3.1 Human authentication and tenant authorization

| Threat | Control owner | Required verification | Final gate | Evidence required |
|---|---|---|---|---|
| `AUTH-01` | P1-009, P1-017 | `INTEGRATION/SECURITY`: invite-only signup absence, password/reset/rate behavior, session expiry/revocation | P1-041 | Auth tests plus redacted Cognito/application audit assertions |
| `AUTH-02` | P1-009, P1-010 | `STORE/INTEGRATION`: expired/reused/concurrent invitation and wrong-org claim converge or deny atomically | P1-041 | Invitation state/constraint test and safe denial |
| `AUTH-03` | P1-009, P1-010 | `SECURITY`: disabled user, removed membership, changed role, and stale token denied on every protected action | P1-041 | Authorization matrix keyed by endpoint/action |
| `AUTH-04` | P1-007–P1-010 | `STORE/SECURITY`: substitute every organization/facility/resource ID; cross-tenant FK/query fails | P1-041 | Negative repository/API matrix and atomic constraint result |
| `AUTH-05` | P1-010, P1-011 | `INTEGRATION/SECURITY`: SQL row, S3 manifest/key, audit visibility, and API scope remain identical | P1-041 | Cross-store tenant-isolation test; non-disclosing response |

### 3.2 Pairing and agent trust

| Threat | Control owner | Required verification | Final gate | Evidence required |
|---|---|---|---|---|
| `PAIR-01` | P1-019 | `STORE/SECURITY`: challenge entropy/expiry, reuse, rate/brute force, and concurrent consume | P1-041 | Atomic challenge tests and generic error assertions |
| `PAIR-02` | P1-019, P1-020 | `FAULT/INTEGRATION`: wrong facility/installation, simultaneous confirmation, lost result, restart | P1-040 | One durable binding/result and protected edge receipt |
| `PAIR-03` | P1-014, P1-020, P1-021 | `CONTRACT/SECURITY`: no private-key field; generated key remains local; certs unique per installation | P1-041 | Schema tests, local-store inspection, canary scan |
| `PAIR-04` | P1-022 | `INTEGRATION/SECURITY`: rotate, revoke, reinstall, reset; old cert/topic/config/secret/upload/health denied | P1-041 | Lifecycle matrix with old/new installation identities |
| `PAIR-05` | P1-021 | `SECURITY`: wrong topic, tenant, facility, agent, and claimed payload scope denied without disclosure | P1-041 | IoT policy/authenticated-request isolation tests |
| `PAIR-06` | P1-021, P1-030, P1-033 | `UNIT/STORE/SECURITY`: duplicate, legitimate retry, changed digest/scope, expired/future/out-of-order request | P1-040, P1-041 | Durable receipt/freshness tests and safe fixed error |

### 3.3 Configuration integrity

| Threat | Control owner | Required verification | Final gate | Evidence required |
|---|---|---|---|---|
| `CFG-01` | P1-023, P1-024 | `CONTRACT/STORE`: tampered, wrong-scope, unsupported-schema/capability bundle rejected | P1-040 | Rejection reason and unchanged active digest |
| `CFG-02` | P1-023–P1-025 | `STORE/INTEGRATION`: downgrade/replay/stale status and rolling current/previous compatibility | P1-040 | Monotonic version/status and previous-support fixture |
| `CFG-03` | P1-024, P1-025 | `FAULT`: crash before/after stage, validation, pointer swap, acknowledgement | P1-040 | Restart proves complete old or new bundle, never partial |

### 3.4 Secret lifecycle

| Threat | Control owner | Required verification | Final gate | Evidence required |
|---|---|---|---|---|
| `SEC-01` | P1-026, P1-036, P1-037 | `CONTRACT/SECURITY`: API/OpenAPI/UI state never returns current plaintext; write/replace-only | P1-041 | Browser/API snapshots contain masked safe metadata only |
| `SEC-02` | P1-026, P1-027 | `INTEGRATION/SECURITY`: wrong organization/facility/agent/install/version retrieval denied | P1-041 | Paired-agent-only delivery matrix, generic denial |
| `SEC-03` | P1-017, P1-026–P1-028 | `SECURITY`: runtime canary traverses every output channel; scan finds zero occurrences | P1-041, P1-042 | Channel inventory, command, zero-match result, commit SHA |
| `SEC-04` | P1-014, P1-027, P1-028 | `INTEGRATION/SECURITY`: restart/offline Keychain retrieval; SQLite/files absent; replace/revoke removes old item | P1-041 | Local filesystem/DB inspection and secret-store tests |
| `SEC-05` | P1-026–P1-028 | `FAULT`: Secrets Manager unavailable and delivery interruption before/after local commit | P1-040 | No plaintext fallback; visible retry state; one active version |

### 3.5 Synchronization and uploads

| Threat | Control owner | Required verification | Final gate | Evidence required |
|---|---|---|---|---|
| `SYNC-01` | P1-029–P1-031 | `UNIT/INTEGRATION/SECURITY`: traversal key/name, wrong MIME, oversize, truncated/corrupt bytes, digest mismatch | P1-041 | Grant/verification rejection; object never becomes available |
| `SYNC-02` | P1-029, P1-031 | `CONTRACT/SECURITY`: non-event/continuous payload cannot obtain a route, grant, manifest, or accepted object | P1-041, P1-042 | API/schema/IaC absence plus negative upload test |
| `SYNC-03` | P1-029, P1-030 | `STORE/FAULT`: concurrent duplicate, timeout replay, changed digest/kind/scope under same key | P1-040 | One effect/original ack; conflicts quarantined |
| `SYNC-04` | P1-030–P1-032 | `FAULT`: interrupt registration, grant, upload, verify, manifest commit, ack persistence | P1-040 | Reconciliation converges; local bytes retained until verified ack |
| `SYNC-05` | P1-011, P1-030, P1-031 | `SECURITY`: guessed/reused/expired URL, wrong method/key/size/type and cross-tenant manifest | P1-041 | Bounded grant denial and access audit |
| `SYNC-06` | P1-029–P1-032 | `STORE/FAULT`: duplicate, delayed, backward, conflicting lifecycle/evidence sequence | P1-040 | Monotonic event state and correct awaiting-evidence projection |

### 3.6 Data, paths, retention, and access

| Threat | Control owner | Required verification | Final gate | Evidence required |
|---|---|---|---|---|
| `DATA-01` | P1-011, P1-031, P1-039 | `STORE/FAULT`: current/noncurrent versions, delete markers, multipart remnants, metadata/object mismatch | P1-040, P1-041 | Scoped deletion/reconciliation reaches confirmed terminal state |
| `DATA-02` | P1-010, P1-011, P1-036, P1-039 | `SECURITY`: cross-tenant enumerate/playback/access, expired URL, missing audit | P1-041 | Denials reveal no target; every allowed access audited |
| `DATA-03` | P1-012, P1-015, P1-016 | `UNIT/SECURITY`: traversal, absolute/symlink escape, customer names, collision, partial directory | P1-040, P1-041 | Containment/exclusive-create tests and intact prior evidence |

### 3.7 Edge durability and runtime

| Threat | Control owner | Required verification | Final gate | Evidence required |
|---|---|---|---|---|
| `EDGE-01` | P1-013, P1-016 | `FAULT`: low/reserve/full disk at DB/outbox/evidence/log boundaries | P1-040 | Explicit degraded/failure state; no silent discard |
| `EDGE-02` | P1-012, P1-016 | `STORE/FAULT`: corrupt DB and failure at each supported migration boundary | P1-040 | Blocked/degraded startup and recoverable prior state |
| `EDGE-03` | P1-013, P1-016 | `FAULT`: second process, kill/restart, shutdown timeout at durable boundaries | P1-040 | One owner; original IDs/state resume without duplicate effect |
| `EDGE-04` | P1-018 | `INTEGRATION/E2E`: missing accelerator, explicit MPS capability, no CPU fallback, portable adapter checks | P1-042 | Supported-host capability output and Phase 0 MPS regression |

### 3.8 Operations, metadata, deployment, health, and privacy

| Threat | Control owner | Required verification | Final gate | Evidence required |
|---|---|---|---|---|
| `OPS-01` | P1-007–P1-010 | `UNIT/SECURITY`: hostile URL/hostname/IP metadata creates no DNS/socket/fetch side effect | P1-041 | Mock/network guard proves metadata-only behavior |
| `OPS-02` | P1-017 | `UNIT/SECURITY`: forbidden fields/dimensions, retention defaults, log rotation/diagnostic bound | P1-041 | Schema/serializer/IaC assertions and bounded size test |
| `OPS-03` | P1-006, P1-017 | `SECURITY`: dependency and secret scans, pinned actions, OIDC branch/environment/IAM scope | P1-041 | Fresh scan reports, workflow/IAM assertions, exception register |
| `OPS-04` | P1-006, P1-007 | `STORE/FAULT/SECURITY`: broad cleanup/teardown rejected; migrations serialize/fail promotion | P1-040, P1-041 | Scoped target and retained-state assertions |
| `OPS-05` | P1-006, P1-007, P1-013, P1-016 | `FAULT`: cloud/DB cold resume/Secrets/S3/IoT outage and recovery | P1-040 | Bounded retry, local durability, no fallback/loss/storm |
| `HLT-01` | P1-033–P1-035 | `UNIT/INTEGRATION`: forged scope, duplicate, delayed, out-of-order, missed and skewed heartbeat | P1-040, P1-041 | Accurate Shadow/current projection and durable transitions |
| `HLT-02` | P1-017, P1-033–P1-035 | `CONTRACT/STORE/SECURITY`: health cannot create notification intent; healthy minute updates do not append rows | P1-041 | Zero SMS/intent path and bounded relational history |
| `PRIV-01` | P1-006, P1-029, P1-039 | `SECURITY`: fixture inventory, model/schema/route scan, training disabled, cleanup | P1-041, P1-042 | Only synthetic/approved samples; no face/training implementation |

## 4. Fault-injection boundary matrix

P1-040 must exercise both sides of every applicable durable boundary. “After”
means the durable effect committed but the caller did not necessarily receive a
response.

| Boundary | Inject before/after | Required convergence | Owner |
|---|---|---|---|
| Invitation consume + membership create | Transaction commit | One membership or safe denial | P1-009, P1-010 |
| Pairing challenge consume + installation bind | Conditional transaction | One confirmed binding; challenge never revives | P1-019 |
| Certificate issue + agent receipt | Cloud commit/local protected write | Retry returns same authority; no duplicate install identity | P1-019, P1-020 |
| Agent rotation/revocation | New credential activation/old denial | Exactly one authorized generation; old access denied | P1-022 |
| Bundle publication | Immutable version/pointer commit | One published digest | P1-023 |
| Bundle local apply | Stage/validate/active swap | Complete old or complete new state | P1-024 |
| Configuration acknowledgement | Edge commit/cloud receipt | Exact active digest reported once | P1-025 |
| Secret create/replace/delivery | Secrets Manager and local Keychain writes | One active referenced version; no plaintext fallback | P1-026–P1-028 |
| Event/evidence + outbox creation | Edge SQLite transaction | Referenced state and outbox exist together or neither | P1-029 |
| Cloud ingest + idempotency receipt | PostgreSQL transaction | One effect and durable original acknowledgement | P1-030 |
| Evidence upload + verification | Object write/manifest verification | Partial object unavailable; verified bytes converge once | P1-031 |
| Edge acknowledgement persistence | Receipt before local retention eligibility | Retry/restart retains original item until ack durable | P1-032 |
| Health Shadow + transition persistence | Current-state update/transition insert | Accurate latest state and one meaningful transition | P1-034 |
| Retention deletion | Metadata state/object delete/final confirmation | No cross-scope delete; retry reaches confirmed result | P1-039 |
| Alembic migration + artifact promotion | Migration job completion | Incompatible artifact never promotes; state retained | P1-006, P1-007 |

## 5. Synthetic canary strategy

### 5.1 Generation

Tests generate a unique value per run and secret class using the form:

```text
WVPC_CANARY_<RUN_ID>_<SECRET_CLASS>_<RANDOM_SUFFIX>
```

The value must be synthetic, nonfunctional, and long enough to avoid accidental
matches. Tests generate, use, and destroy it inside their isolated scope. Do not
check a reusable credential, valid token, private key, or real camera URI into
the repository.

Classes include `RTSP`, `PAIRING`, `SESSION`, `DEVICE`, and `PRESIGNED`. A test
may embed a canary inside a syntactically valid synthetic container, but it must
never contact a real camera/customer system.

### 5.2 Required scan channels

- Cloud and edge structured logs.
- User-facing and internal safe-error serializations.
- CloudWatch metric names/dimensions and captured test metrics.
- PostgreSQL audit rows and ordinary safe exports.
- SQLite ordinary tables/exports except an explicitly approved encrypted local
  secret-store adapter, which is inspected separately.
- Diagnostic/support packages.
- Contract and API snapshots, test reports, build output, and synthesized IaC.
- Browser-rendered state and generated clients.

A replacement token such as `[REDACTED]` does not count as leakage, but the
original canary must have zero matches. Scans must fail closed if a required
channel could not be collected.

## 6. Test isolation and cleanup policy

1. Create a unique run ID before creating any mutable resource.
2. Derive synthetic tenant, facility, agent, installation, camera, database,
   bucket prefix, and artifact names from that run ID using valid opaque IDs.
3. Use no production AWS account, credential, customer identifier, customer
   footage, or real RTSP endpoint.
4. Tests may share an approved development environment only when every
   operation remains tenant/run scoped and parallel-safe.
5. Cleanup must enumerate the exact resources recorded by the run. Never use an
   unresolved variable, broad prefix, account-wide query, workspace root, home
   directory, or recursive wildcard as a destructive target.
6. Destructive cleanup validates environment/account/region/run ownership and
   refuses a missing or mismatched guard.
7. A failed test retains only bounded sanitized evidence needed for diagnosis;
   a later scoped cleanup may remove it.
8. Cleanup failure is visible and retryable. It does not broaden the next
   cleanup attempt.

## 7. Proportionate scan policy

P1-017 owns implementation of the baseline; P1-041 requires a fresh successful
run against the candidate commit.

| Scan | Phase 1 policy |
|---|---|
| Python dependencies | `pip-audit` against a reproducible environment/export derived from the locked `uv.lock`; no automatic fixes |
| Node dependencies | `npm audit` against `package-lock.json`; production and development/build dependencies included; no automatic fixes |
| Repository secrets | Gitleaks or a demonstrably equivalent local/CI scanner over committed content and candidate changes |
| Python code | Existing Ruff/mypy plus selected Ruff security rules; targeted authorization/validation tests remain primary |
| TypeScript code | Existing ESLint/TypeScript plus targeted API/IaC tests |
| Infrastructure | CDK assertions and a lean security-rule layer after real resources exist; synth/diff reviewed |
| Dynamic security | Targeted authenticated API abuse tests in the isolated environment; no generic production scan target |

Paid CodeQL/GitHub Code Security, Sentry, Datadog, hosted DAST, and a full SIEM
are not required for Phase 1. Their absence does not weaken the mandatory
tenant, secret, upload, replay, and IAM tests above.

If an advisory service is unavailable, ordinary CI reports the scan as
unavailable rather than clean. P1-041 requires a fresh completed dependency
result; cached output alone cannot close the gate.

## 8. Finding and exception record

Every scan or test finding records:

- stable finding/advisory ID and discovery date;
- affected package/component and exact dependency/resource path;
- raw severity and contextual product risk;
- runtime/deployed exposure and untrusted-input reachability;
- remediation or compensating control;
- owner, target ticket/date, and verification command;
- status and founder approval when acceptance is permitted.

Critical/High product risks cannot receive a Phase 1 closeout exception. A
Medium/Low exception expires on its review date and becomes open again unless
renewed with current evidence.

### 8.1 P1-005 resolved dependency finding

| ID | Finding | Resolution | Verification |
|---|---|---|---|
| `DEP-001` | `GHSA-rgw5-rvv9-x895` in CDK 2.264.0 bundled `brace-expansion` 5.0.8 | Exact patch upgrade to `aws-cdk-lib` 2.265.0, which bundles 5.0.9 | `npm audit --json`: zero findings; infra tests/build/synth required before ticket completion |

`DEP-001` is remediated, not accepted or suppressed.

## 9. Gate evidence packaging

Checked-in evidence consists of:

- this model and matrix;
- test code and synthetic/redacted fixtures;
- approved finding/exception records;
- migration and recovery procedures; and
- the final closeout summary identifying commit SHA, commands, environments,
  results, limitations, and residual risks.

Bulky raw scan output remains a bounded CI artifact. It must not be committed
when it contains transient paths, unnecessary environment metadata, or another
secret surface. The closeout report records its tool/version, completion time,
result, retention/location reference, and associated commit.

## 10. Cross-document validation rule

Before P1-005 is marked complete:

- every threat ID in `PHASE_01_THREAT_MODEL.md` appears exactly once in Section
  3 of this matrix;
- every row has at least one implementation owner and one P1-040/P1-041/P1-042
  gate;
- every named ticket exists in the execution backlog;
- no row claims an unimplemented future control is complete; and
- P1-005 status updates identify P1-006 and P1-017 as the first newly unblocked
  Wave B work.
