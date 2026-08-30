# Phase 1 — Commit-Sized Execution Tickets

**Parent plan:** [`PHASE_01_PLATFORM_FOUNDATION.md`](PHASE_01_PLATFORM_FOUNDATION.md)
**Version:** 1.0
**Date:** 2026-08-13
**Status:** Wave D in progress — P1-006–P1-035 complete
**Scope:** Phase 1 production platform foundation only

## 1. Purpose

This document converts the approved Phase 1 work packages into dependency-aware,
commit-sized tickets. It is the day-to-day execution guide; the parent Phase 1
plan remains authoritative for scope, architecture invariants, failure behavior,
security, acceptance, and definition of done.

Every ticket below should result in one reviewable commit after branch squash.
That commit includes the implementation, tests, migrations, fixtures, and
documentation required for the ticket's acceptance criteria. A ticket is not
complete when only its production code exists.

## 2. Guidance for future agents

This plan is a reviewed execution guideline, not an instruction to follow a
known-inferior path blindly. If a future agent finds a safer, simpler, more
efficient, or materially better implementation or dependency order, the agent
must pause the affected ticket, explain the evidence and tradeoffs, and bring
the proposal to the founder before changing the approved approach. The agent
must neither silently deviate nor continue with an approach it believes is
materially worse merely because it appears here.

Routine implementation detail that preserves scope, contracts, dependencies,
and acceptance criteria does not require a new product decision. A change that
alters a gate, public contract, security boundary, storage identity, provider,
user workflow, Phase 1 scope, or future migration path does.

## 3. Ticket and commit rules

1. One ticket produces one final commit. Development branches may contain
   intermediate commits, but they are squashed before integration.
2. Start a ticket only when every listed dependency is merged into the Phase 1
   integration branch.
3. Keep tests and documentation in the same ticket commit as the behavior they
   verify.
4. If a ticket cannot remain cohesive and reviewable, stop and propose a split
   before implementation. Do not hide two independent changes in one commit.
5. Do not combine tickets or reorder a dependency gate without founder review.
6. Preserve Phase 0 behavior behind adapters. Replacing a v1 component requires
   the ADR and evidence required by the parent plan.
7. All repository Python commands retain the documented macOS `chflags nohidden`
   repair until the selected reproducible Phase 1 environment removes that need.
8. Every ticket must leave its targeted tests passing. Integration merges also
   run the affected contract, cloud, edge, and Phase 0 regression subsets.
9. No ticket in this plan enables live RTSP decoding, `ACTIVE` procedures, SMS,
   zone drawing, new templates, model fine-tuning, or continuous-video upload.

Suggested integration branch:

```text
phase1/platform-foundation
```

Suggested ticket branch and worktree naming:

```text
phase1/p1-001-architecture-decisions
phase1/p1-007-cloud-schema
phase1/p1-012-edge-schema
```

Parallel agents share the same default workspace. Give each code-writing agent
its own Git worktree and short-lived ticket branch. The integration owner alone
merges ticket commits and owns conflict resolution.

## 4. Ownership and merge constraints

- One contract owner controls shared wire schemas, canonical serialization, and
  golden fixtures through the first gate.
- One cloud migration owner orders the PostgreSQL migration chain.
- One edge migration owner orders the embedded-store migration chain.
- The integration owner controls dependency manifests, root tooling, shared
  configuration, and cross-cutting contract changes.
- UI code consumes server authorization decisions; it never defines or replaces
  them.
- Customer-controlled names, URLs, and filenames never become storage keys or
  durable identities.
- A branch may request a shared-contract change, but that change is reviewed and
  merged by the contract owner before dependent feature work continues.

The current environment supports the primary agent plus three subagents. A wave
may show four logical lanes, but no more than three implementation lanes should
run concurrently. Start the fourth when a slot becomes available.

## 5. Dependency and parallelism map

```text
SERIAL GATE A
P1-001 decisions → P1-002 repository → P1-003 contract core
                 → P1-004 trust contracts → P1-005 threat model
                                      ↓
PARALLEL FOUNDATION WAVE B
Cloud:    P1-006 → P1-007 → P1-008 → P1-010 → P1-011
                              └────→ P1-009 ───┘
Edge:     P1-012 → P1-013 → P1-014 → P1-015 → P1-016
Platform: P1-017 and P1-018
                                      ↓
SERIAL TRUST SPINE C
P1-019 → P1-020 → P1-021 → P1-022
                                      ↓
PARALLEL FEATURE WAVE D (schedule at most three lanes at once)
Config:      P1-023 → P1-024 → P1-025
Credentials: P1-026 → P1-027 → P1-028
Sync:        P1-029 → P1-030 → P1-031 → P1-032
Health:      P1-033 → P1-034 → P1-035
                                      ↓
CONVERGENCE WAVE E
UI:         P1-036 → P1-037 → P1-038
Onboarding: P1-036 → P1-036a
Retention:  P1-039
                                      ↓
SERIAL CLOSEOUT GATE F
P1-040 integration failures → P1-041 security verification
                             → P1-042 full E2E/regressions
                             → P1-043 closeout report and approval
```

Arrows describe required ordering inside a lane. The explicit dependency list
on each ticket controls when work may actually start.

## 6. Serial Gate A — decisions and shared contracts

No implementation lane begins until P1-001 through P1-005 are approved and
merged. These tickets prevent cloud, edge, and UI branches from inventing
incompatible foundations.

### P1-001 — Decide and document the Phase 1 architecture

**Depends on:** Formally closed Phase 0
**Commit:** `docs: approve Phase 1 architecture decisions`
**References:** NFR-023–NFR-043; Phase 1 P1-00 and approval points 1–7

Maintain the authoritative founder/technical decision inventory in
[`PHASE_01_DECISION_REGISTER.md`](../architecture/PHASE_01_DECISION_REGISTER.md).
Do not mark this ticket complete while that register contains an open decision.

Research alternatives using current primary documentation and realistic initial
costs, then create the approved ADR set for cloud provider/region/environments,
API and web stack, authentication, PostgreSQL, object storage, secret manager,
agent trust/transport, edge database, runtime portability, API versioning,
proportionate observability, deployment, and stable retry keys. Record security,
cost, operations, reversal cost, validation plan, and founder decisions.

The deployment ADR uses AWS CDK v2 in TypeScript, CloudFormation, GitHub Actions
OIDC, a private S3/CloudFront OAC static site, explicit serialized Alembic
migrations, immutable commit-SHA artifacts, and guarded stateful teardown. The
initial dual-stack VPC has no NAT gateway: use outbound-only IPv6 and free
gateway endpoints first, add a paid interface endpoint only after a deployed
connectivity test and founder cost approval, and fail CI on unapproved
fixed-cost network resources. The approved light-use baseline estimate is CAD
15–35/month under the decision register assumptions; CAD 50 is the target
ceiling and projected or actual baseline above CAD 75 requires founder review.

The existing macOS/MPS machine is the approved Phase 1 and initial one-camera
development host. Define narrow boundaries for video source, inference
runtime/device, edge persistence, cloud transport, object storage, and secret
management so later Linux/CUDA deployment does not change domain, VPD, evidence,
or edge/cloud contracts. Do not select or purchase a pilot server in this ticket.

**Acceptance:** No unresolved choice can force incompatible identity, schema,
trust, repository, or deployment patterns in later tickets; initial recurring
cost has explicit founder approval; portability constraints are recorded; and
production hardware selection is explicitly deferred pending live measurements.

### P1-002 — Establish the approved repository and tooling shape

**Depends on:** P1-001
**Commit:** `build: scaffold Phase 1 platform modules`
**References:** NFR-032–NFR-036; Phase 1 architecture Sections 5–6

Create the approved cloud, web, edge-supervisor, shared-contract, infrastructure,
and test boundaries. Add dependency management, local commands, configuration
loading, secret-safe example environment files, baseline lint/type/test tasks,
and CI skeleton without moving v1 logic into cloud modules.

**Acceptance:** A clean checkout can install and run empty cloud/web/edge/shared
test targets; the existing Phase 0 test commands still pass.

**Completion note (2026-08-13):** Added explicit Python cloud, contract, and
edge boundaries; npm web and infrastructure workspaces; a static Next.js shell;
an empty CDK stack; locked Python and Node dependency workflows; secret-safe
environment loading; root lint, type, test, build, and synth commands; isolated
scaffold tests; and a two-lane CI skeleton. Existing Phase 0 code was not moved.
P1-005 rechecked the recorded CDK advisory after an upstream patch became
available. The exact `aws-cdk-lib` 2.265.0 update replaces bundled
`brace-expansion` 5.0.8 with 5.0.9; the locked Node graph now reports zero known
vulnerabilities. P1-005 also defines the continuing dependency-scan and finding
disposition policy rather than treating this one clean result as a permanent
security guarantee.

### P1-003 — Implement contract identity, envelope, and canonical digest rules

**Depends on:** P1-002
**Commit:** `feat: define Phase 1 contract identity core`
**References:** FR-033–FR-034, FR-074–FR-080, NFR-020–NFR-022;
[`IDENTITY_AND_DELIVERY_RETRY.md`](../architecture/IDENTITY_AND_DELIVERY_RETRY.md)

Implement opaque identifiers, tenant/facility/agent scope, schema version,
timestamps, canonical serialization, digests, operation identity, lifecycle
versioning, size limits, and safe structured error envelopes. Add deterministic
and invalid-input tests independent of cloud or edge storage. Reserve future
notification-intent and provider-attempt identities without implementing SMS;
health state must be structurally ineligible to create a notification intent.
Each agent/cloud
envelope declares its contract name and integer schema version; configuration
version, agent software version, model version, and Device Shadow state version
remain separate concepts.

**Acceptance:** Cloud and edge libraries produce identical canonical bytes and
digests; tracker IDs, display names, URLs, and filenames cannot satisfy durable
identity fields; future notification fixtures converge on one intent under
retry/callback replay and health fixtures cannot create an intent.

**Completion note (2026-08-13):** Added exact opaque identity namespaces and
Phase 0 compatibility adapters, complete scope models, RFC 8785 canonical JSON
with bounded strict parsing, SHA-256 payload digests, normalized UTC timestamps,
separate strict versions, a digest-verifying shared envelope, allowlisted safe
errors, and notification identity-only fixtures. Independent cloud and edge
targets consume the same checked-in canonical fixture. No feature-specific
schema, persistence, AWS integration, live RTSP, or notification delivery was
introduced. The resulting wire rules are recorded in
[`PHASE_01_CONTRACT_IDENTITY_CORE.md`](../architecture/PHASE_01_CONTRACT_IDENTITY_CORE.md).

### P1-004 — Define the contract policy and trust-spine catalogue

**Depends on:** P1-003
**Commit:** `feat: add versioned edge cloud contracts`
**References:** FR-001–FR-005, FR-074–FR-080, FR-085a, NFR-031a,
NFR-040–NFR-043; Phase 1 P1-01

Define pairing/enrollment, authenticated agent request, replay-protection, and
structured-error schemas. Add supported-version negotiation plus redacted golden
valid/invalid fixtures consumed independently by cloud and edge tests. Agents
advertise supported schemas and capabilities; the cloud publishes only a
compatible representation and supports the current and immediately previous
approved agent contract. Strictly reject unsupported configuration/command
semantics, preserve the prior active bundle, and expose `UPGRADE_REQUIRED`.
Keep the shared envelope and compatibility rules stable. Configuration,
credential, event/evidence, and heartbeat/health contracts are added by their
consuming Phase 1 tickets; do not speculate on Phase 2/3 messages.

**Acceptance:** Independent cloud and edge test targets agree on the trust-spine
fixtures; current cloud accepts current and immediately previous supported agent
fixtures; incompatible schema/capability payloads reject with the same safe
reason while the prior bundle remains active; and a feature catalogue can be
added without changing the shared envelope.

**Completion note (2026-08-13):** Added an extensible two-version contract
catalogue, strict agent schema/capability advertisement and negotiation,
restricted pre-tenant enrollment scope, enrollment claim/result schemas,
authenticated-request metadata, provider-neutral public trust material,
envelope direction/name/version/operation/scope/payload-type policy, replay and freshness
classification, and fixed safe replay errors. Synthetic/redacted fixtures prove
current/previous selection and identical cloud/edge outcomes without inventing
feature payloads or a historical production schema. Incompatibility returns no
representation and structurally requires prior active configuration retention;
P1-024 later enforces the durable pointer. Pairing persistence, X.509
authentication, replay receipts, AWS integration, configuration, credentials,
events/evidence, health, RTSP, and SMS remain with their owning tickets. The
wire policy is documented in
[`PHASE_01_TRUST_CONTRACT_POLICY.md`](../architecture/PHASE_01_TRUST_CONTRACT_POLICY.md).

### P1-005 — Approve the Phase 1 threat model and verification matrix

**Depends on:** P1-004
**Commit:** `docs: define Phase 1 threat and verification model`
**References:** NFR-023–NFR-031a; Phase 1 Sections 10, 12, and 13

Document actual Phase 1 assets, trust boundaries, abuse cases, required controls,
security-test owners, fault-injection boundaries, synthetic canary strategy,
test isolation, and evidence needed to close each threat. Include tenant
substitution, pairing abuse, replay, revoked credentials, secret leakage,
malicious uploads, clock skew, disk exhaustion, database corruption, and
cross-facility agent access. Do not require production-fleet controls or scan
channels that the implemented foundation does not contain.

**Acceptance:** Every required Phase 1 threat and failure has a prevention or
detection control, an owning ticket, and a gate test; no real credential or
customer footage is required.

**Completion note (2026-08-13):** Added the scoped Phase 1 threat
model and security verification matrix covering assets, actors, data flow,
trust boundaries, forty threat/abuse cases, implementation and gate ownership,
durable-boundary fault injection, synthetic canaries, isolated cleanup, lean
scan policy, evidence rules, and review triggers. The existing High CDK
transitive advisory was removed through an exact patch update and both Node and
installed locked Python dependency baselines are clean. No AWS resource,
production credential, customer footage, live RTSP, or later-phase feature was
introduced. The founder approved the completed model, matrix, risk gates, scan
policy, and evidence expectations; Gate A is closed and P1-006, P1-012, and
P1-017 may begin. See
[`PHASE_01_THREAT_MODEL.md`](../architecture/PHASE_01_THREAT_MODEL.md) and
[`PHASE_01_SECURITY_VERIFICATION_MATRIX.md`](../architecture/PHASE_01_SECURITY_VERIFICATION_MATRIX.md).

## 7. Parallel Foundation Wave B

After Gate A, cloud, edge, and platform/runtime lanes may use separate
worktrees. Tickets remain sequential inside their own lane unless their explicit
dependencies allow otherwise.

### Cloud lane

#### P1-006 — Create the isolated platform development environment

**Depends on:** P1-002, P1-005
**Commit:** `build: add isolated Phase 1 service environment`
**References:** NFR-023–NFR-031a, NFR-040–NFR-043

Provision the selected local/test PostgreSQL, object-storage, secret-manager,
authentication test mode, and cloud API dependencies with scoped setup/cleanup,
health checks, synthetic seed data, and no production credentials.

**Acceptance:** One documented command starts and verifies an isolated stack;
cleanup can target only resources created by that test run.

**Completion note (2026-08-14):** Added one-command, run-scoped local service
environments using pinned PostgreSQL 17 and Moto images on unique Compose
projects with random loopback ports and health checks. Each run creates only
synthetic PostgreSQL, S3, Secrets Manager, and invite-only Cognito test data;
proves test authentication; writes private generated connection settings; and
records exact container, volume, network, and logical service identities in a
guarded manifest. Verification checks live ownership, health, records, and
digests. Cleanup validates the exact manifest and Docker ownership labels before
removing only recorded resources, is retry-safe for already absent resources,
and leaves no run state after success. Locked FastAPI, Mangum, SQLAlchemy,
Alembic, Psycopg, Boto3, and HTTPX dependencies establish the approved cloud
implementation boundary. Focused isolation/security tests, the live
start/re-verify/cleanup smoke cycle, repository lint/type/tests/build/synth, and
Phase 0 regressions pass. No AWS resource, production credential, customer
identifier/footage, RTSP connection, or production architecture change was
introduced.

#### P1-007 — Add the tenant-scoped cloud schema and migrations

**Depends on:** P1-004, P1-006
**Commit:** `feat: add Phase 1 cloud domain schema`
**References:** FR-001–FR-005, FR-074–FR-080, FR-105–FR-114,
NFR-020–NFR-026; Phase 1 P1-02

Create the tenant and identity foundation migrations for organizations,
facilities, users/roles, agents, installations, cameras, and shared audit and
idempotency primitives. Feature-specific bundle, acknowledgement, event,
evidence, health, and deletion tables may be added through additive migrations
in their owning tickets rather than guessed up front. Enforce ownership,
immutable identities, and schema versions in Aurora Serverless v2 PostgreSQL.
Use SQLAlchemy for cloud persistence and Alembic as the sole ordered cloud
migration chain. Configure application connections so idle workers do not
silently defeat the approved zero-ACU auto-pause behavior, and exercise database
cold-resume retry/timeouts in integration tests.

**Acceptance:** Fresh creation and supported upgrades pass; cross-tenant foreign
keys fail atomically; the migration chain supports additive feature tables; and
no speculative Phase 2/3 table is introduced.

**Completion note (2026-08-15):** Added the canonical tenant, facility, user,
membership, role, logical-agent, physical-installation, camera, append-only
audit, and tenant-scoped idempotency foundation through three ordered Alembic
revisions and matching SQLAlchemy Core metadata. PostgreSQL composite foreign
keys enforce complete ownership, opaque IDs and tenant coordinates are
immutable, and an unpaired installation may bind exactly once without becoming
reassignable. The explicit migration runner uses a transaction-scoped advisory
lock, rejects unknown/backward targets, rolls failed DDL back atomically, and
never runs at application startup. Application engines use Psycopg with
`NullPool`, bounded acquisition timeouts, and cold-resume retry without
replaying statements. Digest-pinned PostgreSQL CI and local P1-006 integration
tests cover fresh/every-step upgrades, metadata drift, concurrent migration,
failure rollback, cross-tenant atomicity, identity/scope checks, immutable and
append-only behavior, cold resume, safe timeout, and physical connection
cleanup. A second adversarial PostgreSQL review covers every foundation table's
valid/default, malformed/boundary/null, cross-tenant, immutable, uniqueness,
and restrictive-deletion paths; it also corrected and regression-tested the
invariant that camera dimensions must be either both absent or both valid.
Feature-specific Phase 1 and all Phase 2/3 tables remain deferred to their
owning tickets. See
[`PHASE_01_CLOUD_DOMAIN_SCHEMA.md`](../architecture/PHASE_01_CLOUD_DOMAIN_SCHEMA.md).

#### P1-008 — Implement tenant-scoped domain repositories

**Depends on:** P1-007
**Commit:** `feat(P1-008): enforce tenant-scoped cloud persistence`
**References:** FR-001–FR-005, FR-105–FR-114, NFR-024

Implement organization/facility/camera/agent repositories and transaction
helpers that require an explicit authorized scope. Prevent unscoped lookup
helpers and raw customer names from controlling storage keys.

**Acceptance:** Unit and database tests prove normal ownership, cross-tenant
denial, non-disclosing not-found behavior, and atomic scope enforcement.

**Completion note (2026-08-15):** Added organization, facility, camera,
logical-site-agent, and read-only paired-installation repositories behind one
explicit organization/facility-scoped transaction capability. Facility scopes
are revalidated against the database inside the unit of work, every resource
query retains complete tenant coordinates, generated opaque IDs keep customer
names out of keys, and list methods use bounded keyset pagination. Input
validation covers normalized display names, semantic IANA time zones, camera
dimensions, statuses, identities, and cursors. Database errors are sanitized at
the execution boundary, caught failed statements poison the transaction, and
all failure paths roll back atomically. Real PostgreSQL tests prove normal CRUD,
wrong-level capability denial, cross-tenant/nonexistent equivalence,
non-disclosing failures, rollback, pagination, immutable records, and scoped
installation reads. Authentication, RBAC/audit, and installation lifecycle
mutation remain with their owning tickets. See
[`PHASE_01_TENANT_REPOSITORIES.md`](../architecture/PHASE_01_TENANT_REPOSITORIES.md).

#### P1-009 — Integrate authenticated user sessions

**Depends on:** P1-006, P1-007
**Commit:** `feat(P1-009): add authenticated cloud sessions`
**References:** NFR-023–NFR-025; Phase 1 P1-03

Integrate the selected identity mechanism, session/token validation, user
mapping, revocation/staleness handling, and secure test identities. Authentication
proves identity only; resource authorization remains server-side.
Establish the FastAPI human API under `/api/v1`, check in its deterministic
OpenAPI artifact, and fail CI when the application and artifact drift. Do not
generate a speculative client before a UI consumes the API.

**Acceptance:** Valid, expired, revoked, malformed, and stale sessions have
tested outcomes and no endpoint trusts a browser-supplied tenant as authority.

**Implemented:** Cognito CDK policy disables public signup, enforces the approved
password/session bounds, and enables revocation without a browser client secret.
The cloud boundary strictly verifies canonical Cognito RS256 access tokens,
maps immutable issuer/subject identities to active internal users, confirms
current provider status, and exposes only `GET /api/v1/session`. Safe HTTP
failures disclose neither credentials nor dependency details. The deterministic
checked-in OpenAPI artifact is a CI gate; client generation remains deferred to
the first UI consumer. See
[`PHASE_01_HUMAN_AUTHENTICATION.md`](../architecture/PHASE_01_HUMAN_AUTHENTICATION.md).

#### P1-010 — Add RBAC and append-only audit foundations

**Depends on:** P1-008, P1-009
**Commit:** `feat(P1-010): enforce Phase 1 RBAC and audit trails`
**References:** FR-105–FR-114, NFR-024, NFR-026

Implement Organization Administrator and Site Administrator permissions,
central authorization policy, append-only audit events, actor/resource scope,
and secret-safe audit payloads for Phase 1 actions.

**Acceptance:** An authorization matrix covers allowed, denied, stale, revoked,
and cross-tenant cases; audited actions cannot commit without their audit record
where the contract requires atomicity.

**Implemented:** Added a finite immutable action/role policy for Organization
Administrator and exact-facility Site Administrator authority, with current
PostgreSQL status/membership/role checks on every protected operation. Added
server-owned seven-day invitations bound to one mapped internal user and exact
role/scope, atomic row-locked acceptance, revoked-membership cleanup, role and
membership administration, explicit pending-invitation revocation, and
last-organization-administrator protection.
Protected mutations and secret-safe append-only audit rows now commit in one
transaction; related revoked/disabled denials are audited without allowing an
unaffiliated cross-tenant actor to write into another tenant. Action/scope shape
and current audit-target ownership also fail closed. Added the
`p1_010_001` migration, bounded audit reads, safe HTTP `403` mapping, real
PostgreSQL concurrency/rollback/tenant tests, and architecture documentation.
See
[`PHASE_01_AUTHORIZATION_AND_AUDIT.md`](../architecture/PHASE_01_AUTHORIZATION_AND_AUDIT.md).

#### P1-011 — Establish cloud object and retention foundations

**Depends on:** P1-007, P1-008, P1-010
**Commit:** `feat(P1-011): add scoped evidence retention foundations`
**References:** NFR-026–NFR-031; Phase 1 Sections 6.3 and 10.4

Provision one private, versioned Amazon S3 Standard evidence bucket per
environment in the selected AWS Region with every public-access block enabled.
Encrypt it with one customer-managed symmetric KMS key per environment and
enable S3 Bucket Keys. Do not create per-customer buckets or keys in Phase 1.

Create the immutable UUID-based object namespace, evidence manifest records,
fixed retention policy records, and deletion lifecycle state without
implementing a customer policy editor or training pipeline. Customer-controlled
names, URLs, and filenames must not become object keys. Triggered evidence and
explicitly requested setup artifacts are permitted object kinds;
continuous-video object kinds are rejected. Agent upload and authenticated
playback use short-lived, operation-specific presigned URLs. Verify the
authorized key, size, media type, and checksum before PostgreSQL records the S3
version as verified.

Defaults are 30 days for clips and 12 months for metadata. Lifecycle
configuration must expire both current and noncurrent evidence versions, remove
expired delete markers, and abort incomplete multipart uploads so versioning
cannot bypass retention. Customer-configurable overrides are unavailable in
Phase 1.

**Implemented:** Added a private, TLS-only, bucket-owner-enforced, versioned S3
Standard bucket with one rotating environment KMS key, S3 Bucket Keys, and
current/noncurrent/delete-marker/multipart lifecycle coverage. Added immutable
tenant/camera-scoped manifests, exact opaque namespaces, fixed 30-day object and
12-month metadata authority, verified-version identity, and a database-enforced
forward-only deletion lifecycle with premature metadata-deletion refusal.
Short-lived PUT grants sign exact size/type/checksum/metadata/KMS requirements;
verification fails closed on every mismatch. Human playback reuses current-
state `evidence.read` authorization and atomic secret-safe audit to grant only
the verified S3 version. Provider failures and signed URLs remain secret-safe,
continuous footage is rejected, and no retention editor or premature agent
endpoint was added. See
[`PHASE_01_EVIDENCE_STORAGE_AND_RETENTION.md`](../architecture/PHASE_01_EVIDENCE_STORAGE_AND_RETENTION.md).

**Acceptance:** Cross-tenant or public object access fails; expired or
scope-mismatched presigned operations fail; checksum/size/media-type mismatch is
never marked verified; unknown or continuous-video object kinds are rejected;
current and noncurrent versions expire under the fixed policy; defaults are 30
days for clips and 12 months for metadata; customer-configurable overrides are
unavailable in Phase 1.

### Edge lane

#### P1-012 — Add the versioned edge operational schema

**Depends on:** P1-004
**Commit:** `feat: add Phase 1 edge operational store`
**References:** NFR-040–NFR-043; identity/retry contract Sections 5–8

Using SQLite through Python's direct `sqlite3` interface, add explicit numbered,
transactional migrations for agent identity, active/previous bundle, credential
metadata, processing runs, events, evidence manifests, outbox operations,
acknowledgements, health buffer, retry, and quarantine. Preserve the Phase 0
SQLite schema through an explicit adapter or import boundary. Keep one ordered
edge migration registry, test every supported step, and add recovery around
complex migrations; do not introduce SQLAlchemy or Alembic into the edge agent
without a later evidence-backed ADR.

**Acceptance:** Fresh, upgrade, failed-migration, and newer-schema refusal tests
leave either the complete prior or complete new state recoverable.

**Completion:** Complete — the edge store now uses one three-step direct-
`sqlite3` migration registry with bounded `BEGIN IMMEDIATE` writes, an exact
schema fingerprint, integrity and foreign-key gates, source-identity-bound
recovery snapshots, a canonical code-owned registry, restricted migration and
transaction sessions, and a fail-only private migration test seam. SQLite
authorization and recursive undeletable-identity triggers protect store,
installation, camera, and bundle coordinates from replacement or deletion. The
Phase 0 adapter provides lifecycle-bound coherent read snapshots. Storage tests
cover fresh creation, every supported upgrade, failed migrations with
concurrent writers, preserved first-good backups across failed retries,
cross-store recovery-artifact rejection, newer-schema refusal, busy writers,
transaction and migration escape attempts, replacement/upsert probes, opaque
identifiers, complete camera ownership, immutable coordinates, and lexical
relative-path rejection.

`local_relative_path` is lexically constrained metadata only; it is not a
symlink-containment guarantee. Filesystem resolution, symlink containment, and
exclusive creation remain owned by P1-015/P1-016. Lifecycle-specific
status/timestamp transition constraints are likewise deferred to their owning
identity, processing, evidence, retry, quarantine, and health tickets; P1-012
does not guess those combinations and enforces only ratified identity, scope,
referential-integrity, and immutability rules.

#### P1-013 — Separate the supervisor from recorded-video execution

**Depends on:** P1-002, P1-012
**Commit:** `refactor(P1-013): separate edge supervisor runtime`
**References:** NFR-040–NFR-043, NFR-048; Phase 1 Sections 6.2 and P1-07

Create the supervisor lifecycle, control-loop interfaces, bounded shutdown,
service state, and recorded-video execution adapter boundary. Do not add network
calls to detector, tracker, evaluator, or evidence capture.

**Acceptance:** Supervisor tests can use a fake execution adapter; the real v1
recorded pipeline still runs unchanged through the adapter.

**Completion:** Complete — added a typed, one-use `EdgeSupervisor` with
explicit `NEW` → `STARTING` → `RUNNING`/`STOPPING` → `STOPPED`/`FAILED`
lifecycle state, first-request-wins shutdown identity, a configurable bounded
shutdown deadline, and secret-safe terminal handling for adapter exceptions and
shutdown-delivery failures. Execution runs behind a narrow adapter protocol so
finite recorded work and a future continuous RTSP workload share process
lifecycle controls without adding network calls to ingestion, inference,
tracking, VPD evaluation, or evidence capture.

The recorded-video adapter creates and closes the unchanged Layer 9 `SiteAgent`,
preserves sequential upload processing, camera/profile rejection, recoverable
source failure, fatal batch-stop, evidence-flushing interruption, aggregate
counts, and CLI exit behavior. The CLI now routes `SIGINT` and `SIGTERM` through
the supervisor. Tests cover fake finite and continuous-style adapters, normal
completion, stop-before-run, repeated shutdown, startup and close failures,
fatal and rejected jobs, shutdown during startup, non-cooperative timeout, and
secret-bearing exception suppression. A real MPS sample run processed 91 frames
and persisted one evidence event through the adapter. Future RTSP reconnects
remain inside a long-running adapter and reset only stream-session tracker state;
P1-013 does not enable live video. See
[`PHASE_01_EDGE_SUPERVISOR.md`](../architecture/PHASE_01_EDGE_SUPERVISOR.md).

#### P1-014 — Protect local identity and single-instance state

**Depends on:** P1-012, P1-013
**Commit:** `feat: protect edge installation state`
**References:** NFR-025, NFR-031a; Phase 1 Sections 8.1 and 10.2–10.3

Implement installation identity bootstrap, approved protected local storage,
filesystem permissions, single-instance locking, restart-safe state transitions,
and factory-reset boundaries. Do not store reusable cloud user credentials.

**Acceptance:** Concurrent launch, crash/restart, permission, tamper, and scoped
reset tests cannot create two active identities or leak protected state.

**Completion:** Implemented a private local installation root, one opaque
unpaired installation record, path/permission validation, descriptor-owned
cross-process supervisor lease, bounded reset of unpaired state, and a
macOS-Keychain-backed local-secret interface. The recorded-video CLI now
bootstraps this state and holds the runtime lease before constructing its Phase
0 adapter. Pairing, certificate receipt, RTSP delivery, and paired reset remain
with their explicitly dependent tickets. See
[`PHASE_01_EDGE_INSTALLATION.md`](../architecture/PHASE_01_EDGE_INSTALLATION.md).

#### P1-015 — Add transactional v1 event/outbox adaptation

**Depends on:** P1-003, P1-012, P1-013
**Commit:** `feat: adapt v1 events to durable edge outbox`
**References:** FR-074–FR-080, NFR-041–NFR-042; identity/retry contract

Map Phase 0 records to versioned Phase 1 event/evidence identities and create
the first outbox operation in the same transaction as sync-eligible local state.
Independent reprocessing remains independent; exact retry retains one outbox ID.

**Acceptance:** Failure at every transaction boundary yields neither an event
without required outbox state nor an outbox reference to missing local state.

**Completion:** Implemented the local-only Phase 0 review-snapshot adapter.
It validates an explicitly provisioned paired installation/camera binding,
preserves v1 event/run identities, creates canonical digested operational-event
and finalized evidence-manifest records, and creates their pending outbox
operations in the same transaction. Exact repeat reuses the original work;
later lifecycle transitions create the required additional event operation;
independent reprocessing remains distinct. Cloud transport, pairing, retries,
and RTSP remain deferred. See
[`PHASE_01_EDGE_OUTBOX_ADAPTATION.md`](../architecture/PHASE_01_EDGE_OUTBOX_ADAPTATION.md).

#### P1-016 — Add edge recovery and resource diagnostics

**Depends on:** P1-014, P1-015
**Commit:** `feat: harden edge recovery diagnostics`
**References:** NFR-011–NFR-014, NFR-042; Phase 1 failure matrix

Implement startup recovery, corruption detection, disk-reserve checks, bounded
health buffering, safe degraded/blocking states, and diagnostic outputs with
redaction hooks. Never discard retained work silently under pressure.

**Acceptance:** Restart, low/full disk, corrupted database, interrupted write,
and retained-outbox scenarios produce explicit recoverable or blocking states.

**Completion:** Implemented a local-only startup assessment with stable
`ready`/`recoverable`/`degraded`/`blocked` states. It validates SQLite's normal
journal recovery and exact schema, blocks low-reserve/corrupt/legacy/newer or
unavailable operational state without deleting it, and reports retained
outbox work for P1-032 to resume under its original identities. It also adds a
bounded undelivered-health primitive that refuses new lower-priority health
rows rather than evicting them. Recorded-video startup invokes the assessment
after P1-014 protected-installation bootstrap. Cloud delivery, RTSP, and
heartbeat schema/publishing remain deferred. See
[`PHASE_01_EDGE_RECOVERY.md`](../architecture/PHASE_01_EDGE_RECOVERY.md).

### Platform and runtime lane

#### P1-017 — Add structured observability and redaction primitives

**Depends on:** P1-002, P1-005
**Commit:** `feat: add secret safe platform observability`
**References:** NFR-026, NFR-031a, NFR-037

Implement shared structured logging, essential metrics, safe errors,
request/operation correlation, field classification, redaction, and canary
scanning for the actual cloud and edge outputs introduced in Phase 1. Send cloud
JSON logs to CloudWatch with 14-day development/test retention and 30-day future
pilot retention. Rotate local edge logs at the earlier of 14 days or 100 MB and
do not continuously upload them. An explicitly requested local diagnostic
package is bounded and sanitized.

Use AWS service metrics and a small low-cardinality custom set. Prohibit
customer, camera, request, event, evidence, and outbox IDs as CloudWatch metric
dimensions; per-camera cost accounting uses bounded application usage records.
Provision only actionable platform alarms and route them to founder/developer
operational email, never the customer SMS path. Defer Sentry/Datadog,
distributed tracing/X-Ray, hosted OpenTelemetry collectors, browser session
replay, continuous edge-log shipping, fleet analytics, and elaborate cost
dimensions while preserving correlation/export boundaries.

**Acceptance:** Synthetic secrets are absent from every implemented log, error,
metric, audit, diagnostic, export, and test snapshot; unsafe fields fail tests
instead of being silently serialized; retention and edge-size limits are
enforced; high-cardinality metric definitions are rejected; correlation follows
an interrupted evidence operation; every alarm is exercised; and no operational
alarm invokes customer SMS.

**Completion note (2026-08-14):** Added a provider-neutral, fail-closed field
classification/redaction boundary; correlated cloud/edge JSON logging; fixed
safe-error serialization; essential low-cardinality CloudWatch EMF metrics;
14-day development/test and 30-day future-pilot cloud retention; local edge log
rotation at both the 14-day and 100 MiB limits; explicitly requested 5 MiB,
JSON-only sanitized diagnostics; and three actionable platform alarms routed
only through an optional founder/developer email subscription. Runtime canaries
cover all eight implemented output channels and reject incomplete collection.
Locked Python/Node dependency audits, selected Ruff security rules, and the
immutable official Gitleaks v8.29.1 container scan committed, index,
working-tree, and required generated outputs without automatic fixes. No AWS deployment, customer SMS route,
continuous edge upload, production credential, customer data, or deferred
observability vendor was introduced. See
[`PHASE_01_OBSERVABILITY.md`](../architecture/PHASE_01_OBSERVABILITY.md).

#### P1-018 — Establish the portable development-host runtime

**Depends on:** P1-001, P1-002, P1-013
**Commit:** `build: package the Phase 1 site agent`
**References:** NFR-040–NFR-043, NFR-048; Phase 1 P1-11

Create the approved reproducible runtime for the existing macOS/MPS development
host with validated device configuration, explicit capability reporting,
filesystem/network boundaries, bounded logs, version reporting, and clean
uninstall/re-enrollment separation. Keep platform-specific setup outside domain,
VPD, evidence, and wire-contract code. Record, but do not implement or claim,
the future Linux/CUDA qualification checklist.

**Acceptance:** A clean checkout on the existing supported development host
installs, starts, stops, restarts, and removes the unpaired runtime from
documented commands without source edits or silent device fallback; no server
purchase, production daemon, OTA update, or backup system is introduced.

**Completion note (2026-08-16):** Added the manual `warehouse-vpc-edge` runtime
and documented Make lifecycle. It validates the configured `mps` device and an
actual MPS tensor operation before starting, reuses the P1-014 installation
lease and P1-016 recovery gate, and uses P1-017 bounded logs/diagnostics. The
started supervisor is intentionally unpaired and idle: it has no camera, RTSP,
network, cloud credential, or live-inference behavior. Safe removal refuses
active or paired state; Linux/CUDA qualification is recorded but deferred.
See
[`PHASE_01_DEVELOPMENT_HOST_RUNTIME.md`](../architecture/PHASE_01_DEVELOPMENT_HOST_RUNTIME.md).

## 8. Serial Trust Spine C — pairing and agent authorization

These tickets intentionally reunify cloud and edge before credentials,
configuration, health, or uploads use the trust channel.

### P1-019 — Implement atomic cloud pairing challenges

**Depends on:** P1-007–P1-010, P1-017
**Commit:** `feat: add single use agent pairing challenges`
**References:** NFR-023–NFR-026; Phase 1 Sections 8.1, 9.1, and P1-04
**Status:** Implemented and verified — see
[`PHASE_01_PAIRING_CHALLENGES.md`](../architecture/PHASE_01_PAIRING_CHALLENGES.md).

Add authenticated facility-scoped challenge creation, expiry, atomic consume,
rate limits, non-disclosing errors, and audit events. Bind successful consume to
one installation public identity.

**Acceptance:** Normal, expired, reused, concurrently consumed, brute-force,
wrong-facility, and timeout-after-commit tests preserve single-use semantics.

**Completion note (2026-08-17):** Added the forward-only `p1_019_001` cloud
pairing-challenge migration and a digest-only, row-locked pairing service. An
authorized facility administrator creates the high-entropy, 15-minute
challenge; successful consume cryptographically validates the public CSR and
derives scope only from the stored challenge. Five invalid CSR attempts lock
only that challenge, while expiry returns the unscoped installation to a safe
reusable state for a fresh administrator-created challenge. Confirmation is
authorized and audited at facility scope, issues only provider-returned public
certificate material through the AWS IoT Core boundary, and preserves one
pending/confirmed result across same-installation retry, response loss, and
concurrent confirmation. Docker-backed PostgreSQL tests cover every ticket
acceptance case plus exact expiry, sequential reuse, provider failure, and
database state invariants. No edge enrollment execution, private-key receipt,
IoT authentication/policy, camera/RTSP authority, revocation, or re-enrollment
UX was introduced. See
[`PHASE_01_PAIRING_CHALLENGES.md`](../architecture/PHASE_01_PAIRING_CHALLENGES.md).

### P1-020 — Implement edge enrollment and pairing completion

**Depends on:** P1-014, P1-019
**Commit:** `feat: pair edge installations to facilities`
**References:** NFR-040–NFR-043; Phase 1 Sections 8.1 and 9.1
**Status:** Implemented and verified — see
[`PHASE_01_EDGE_PAIRING.md`](../architecture/PHASE_01_EDGE_PAIRING.md).

Implement local key proof, outbound enrollment, protected receipt of assigned
identity/trust material, retry after ambiguous response, and the explicit
`UNPAIRED → PAIRING_PENDING → PAIRED` lifecycle.

**Acceptance:** Network interruption at every boundary converges to one pairing
or an explicit retryable state without creating a second installation identity.

**Completion note (2026-08-17):** Added the HTTPS-only agent enrollment route
around the existing canonical enrollment envelopes, with challenge-only
pre-pairing authority and cloud-derived assigned scope. The edge now creates a
stable local P-256 proof key in `LocalSecretStore`, validates every returned
certificate against that key, and commits `PAIRED` plus a non-secret receipt
only after protected certificate write. The forward-only edge migration stores
only endpoint, certificate digest, and receipt time; no challenge, certificate,
or private key enters SQLite. Network loss, Keychain failure, and interruption
between Keychain and SQLite converge via same-challenge retry to one local
installation identity and one cloud pairing. See
[`PHASE_01_EDGE_PAIRING.md`](../architecture/PHASE_01_EDGE_PAIRING.md).

### P1-021 — Authenticate agent requests and reject replay

**Depends on:** P1-020
**Commit:** `feat: authenticate scoped agent requests`
**References:** NFR-024–NFR-025, NFR-031a; Phase 1 Section 10.2

Apply the approved agent-auth mechanism, facility scope derivation, request
nonce/time or equivalent replay control, credential status checks, and safe
denials to control, secret, upload, and heartbeat endpoints.

**Acceptance:** Forged, replayed, cross-facility, expired, and revoked requests
are denied and audited without revealing another tenant's resources.

**Implemented and verified:** Confirmed pairing durably records the AWS IoT
certificate principal and ARN, recovers interrupted inactive issuance before
activation, and grants concrete account/Region-scoped per-installation MQTT
policy only. A source-restricted AWS IoT Rule invokes the packaged ingress
Lambda with broker-derived principal and topic; the cloud gate derives scope,
requires current `PAIRED` state, rejects topic mismatch, persists atomic
message/operation receipts under a deployment-owned freshness window, and
writes trigger-protected secret-free append-only denials. See
[`PHASE_01_AGENT_REQUEST_AUTHENTICATION.md`](../architecture/PHASE_01_AGENT_REQUEST_AUTHENTICATION.md).

### P1-022 — Add agent rotation, revocation, and re-enrollment

**Depends on:** P1-021
**Commit:** `feat: manage agent trust lifecycle`
**References:** NFR-024–NFR-026; Phase 1 P1-04

Implement device-credential rotation, revocation propagation, reinstall,
factory reset, and audited re-enrollment while preserving logical agent history
and changing installation identity when required.

**Acceptance:** A revoked installation loses config, secret, upload, and
heartbeat access; rotation does not change logical `site_agent_id`; reset does
not retain former tenant authority.

**Implemented and verified (2026-08-17):** An authorized administrator starts
a fixed 15-minute certificate cutover only after AWS activates the replacement.
The edge preserves the former protected key/certificate until cloud retirement
succeeds. If cloud expires an unconfirmed replacement, the edge restores its
former credential, the cloud fail-closes and records the failed replacement,
and a fresh administrator-authorized rotation can proceed. PostgreSQL fails
revocation closed before durable AWS disable reconciliation; local reset is
permitted only after that revoked state, and a fresh pairing receives a new
installation identity under the durable logical site agent. The required AWS
integration validation is recorded in the lifecycle document. See
[`PHASE_01_AGENT_TRUST_LIFECYCLE.md`](../architecture/PHASE_01_AGENT_TRUST_LIFECYCLE.md).

## 9. Parallel Feature Wave D

The following are four logical lanes. Schedule no more than three at once. Each
lane uses its own worktree and merges only after affected integration tests pass.

### Configuration lane

#### P1-023 — Publish immutable cloud configuration bundles

**Depends on:** P1-004, P1-007–P1-010, P1-022
**Commit:** `feat: publish immutable configuration bundles`
**References:** FR-033–FR-034, FR-059, NFR-020–NFR-022; Phase 1 P1-05
**Status:** Implemented and verified — see
[`PHASE_01_CONFIGURATION_PUBLICATION.md`](../architecture/PHASE_01_CONFIGURATION_PUBLICATION.md).

Implement draft validation, authorized publication, monotonic versions,
canonical digest, scope, compatibility ranges, safe credential references, and
immutable history, including the versioned configuration-bundle wire schema,
redacted golden fixtures, and additive cloud migration for bundle state. Phase 1
bundles remain explicitly non-live.

**Completion note (2026-08-18):** Added the forward-only `p1_023_001` cloud
migration, trigger-enforced append-only `configuration_bundles` history, and a
strict version-1 `configuration.bundle` contract with canonical content and
bundle digests. Authorized facility users publish only for a current paired
installation; camera references resolve only inside that facility, unresolved
credential references fail closed until P1-026, and every valid bundle is
literal `NON_LIVE`. Exact retries return the original immutable version while
distinct concurrent publications serialize to monotonic versions. P1-024 owns
agent polling/application and P1-025 owns acknowledgement/rollback. See
[`PHASE_01_CONFIGURATION_PUBLICATION.md`](../architecture/PHASE_01_CONFIGURATION_PUBLICATION.md).

**Acceptance:** Published content cannot mutate; duplicate exact publication is
defined; wrong-scope, unresolved, or incompatible bundles cannot publish.

#### P1-024 — Apply configuration transactionally at the edge

**Depends on:** P1-014, P1-022, P1-023
**Commit:** `feat: apply edge configuration transactionally`
**References:** NFR-020–NFR-022, NFR-040–NFR-043

Implement polling/download, integrity and compatibility validation,
transactional apply, retained prior bundle, exact active digest after restart,
and safe structured rejection without opening an RTSP stream.

**Acceptance:** Tamper, wrong scope, unsupported version, missing reference, and
crash-during-apply tests leave a complete prior or complete new configuration.

**Completion note (2026-08-18):** Added strict version-1 configuration polling
and response contracts over the existing authenticated trust channel. The cloud
selects the newest immutable compatible bundle from the current request
advertisement, otherwise returns `NO_CHANGE` or safe `UPGRADE_REQUIRED` without
replacement content. The paired edge verifies response/request binding, exact
scope, canonical bundle and draft digests, capability/schema requirements, and
local camera/credential references before one SQLite transaction appends or
verifies immutable local history and atomically swaps the active/previous
pointer. Restart revalidates stored canonical bytes and exact active digest;
tamper, wrong scope, unsupported, missing-reference, and fault-injected crash
paths retain the complete prior state. It remains literal `NON_LIVE` and opens
no RTSP source. P1-025 owns acknowledgement/status/rollback. See
[`PHASE_01_CONFIGURATION_APPLICATION.md`](../architecture/PHASE_01_CONFIGURATION_APPLICATION.md).

#### P1-025 — Synchronize configuration status and rollback

**Depends on:** P1-023, P1-024
**Commit:** `feat: reconcile configuration acknowledgements`
**References:** FR-033–FR-034, NFR-021; Phase 1 Section 8.2
**Status:** Implemented and verified — see
[`PHASE_01_CONFIGURATION_RECONCILIATION.md`](../architecture/PHASE_01_CONFIGURATION_RECONCILIATION.md).

Implement idempotent acknowledgement, delivered/applied/rejected/stale cloud
projection, the versioned acknowledgement wire schema and golden fixtures, the
additive acknowledgement migration, structured reasons, prior-active identity,
and rollback to a prior compatible immutable bundle without rewriting history.

**Acceptance:** Lost acknowledgement responses retry to the same result; the
cloud never displays a bundle as active before the exact edge acknowledgement.

**Completion note (2026-08-18):** Added the version-1 authenticated
configuration acknowledgement/result contracts and redacted golden fixture; a
durable edge acknowledgement outbox adapter; and forward-only `p1_025_001`
cloud selection/append-only acknowledgement persistence. Exact retries preserve
the outbox ID and canonical payload, while cloud returns the same accepted
receipt. Status separates unavailable, delivered/applied, delivered/rejected,
and stale historical acknowledgements, so an old acknowledgement never makes a
new desired bundle appear active. Authorized rollback selects only an older,
same-installation immutable bundle previously proven `APPLIED`; history remains
append-only. See
[`PHASE_01_CONFIGURATION_RECONCILIATION.md`](../architecture/PHASE_01_CONFIGURATION_RECONCILIATION.md).

### Credential lane

#### P1-026 — Store masked camera credentials through the cloud

**Depends on:** P1-010, P1-011, P1-017, P1-022
**Commit:** `feat: manage masked RTSP credentials`
**References:** FR-002–FR-004, FR-003a, NFR-025–NFR-026, NFR-031a
**Status:** Implemented and verified — see
[`PHASE_01_CREDENTIAL_MANAGEMENT.md`](../architecture/PHASE_01_CREDENTIAL_MANAGEMENT.md).

Implement camera metadata plus authorized credential create/replace APIs,
the versioned credential metadata/delivery schemas and redacted fixtures,
secret-manager storage, the additive credential-reference migration,
reference-only domain rows, masked metadata, no readback, rotation metadata, and
atomic audit behavior. Do not test RTSP reachability.

**Acceptance:** Only authorized administrators can submit or replace a canary;
no API, database export, audit payload, or error can return plaintext.

**Completion note (2026-08-19):** Added reference-only `camera_credentials`
metadata and forward-only `p1_026_001` migration; authenticated write-only
credential create/replace API routes; AWS Secrets Manager storage behind a
narrow adapter; versioned safe metadata contracts; authorization/audit; and
synthetic-canary coverage. RTSP URI material never enters PostgreSQL,
configuration, normal API responses, audits, errors, or logs, and no RTSP
network connection is opened. P1-027 owns paired-agent plaintext delivery. See
[`PHASE_01_CREDENTIAL_MANAGEMENT.md`](../architecture/PHASE_01_CREDENTIAL_MANAGEMENT.md).

#### P1-027 — Deliver credentials only to the paired agent

**Depends on:** P1-014, P1-021, P1-026
**Commit:** `feat: deliver camera secrets to paired agents`
**References:** FR-003a, NFR-025, NFR-031a
**Status:** Implemented and verified — see
[`PHASE_01_CREDENTIAL_DELIVERY.md`](../architecture/PHASE_01_CREDENTIAL_DELIVERY.md).

Implement agent-specific protected delivery, version receipt/status, minimal
plaintext lifetime, approved local protection, retry for the same version, and
strict facility/camera scope. Configuration carries only the credential ID.

**Acceptance:** Only the currently paired authorized agent receives the current
version; interrupted delivery is safely retryable and secret bytes never enter
structured errors.

**Completion note (2026-08-19):** Added an HTTPS-only, API-Gateway-mTLS-bound
credential-delivery boundary; exact certificate-fingerprint binding and
P1-021-derived paired scope; forward-only `p1_027_001` cloud/edge receipt
migrations; exact Secrets Manager version pinning; and Keychain-before-SQLite
recovery. MQTT ingress rejects credential delivery, so IoT control messages and
shadows cannot carry RTSP plaintext. Docker and synthetic-secret tests cover
scope denial, version-pinned retry across rotation, response loss, protected
write interruption, migration parity, and redaction. Real AWS API Gateway mTLS
and Keychain-backed HTTPS client composition are documented pilot prerequisites.
P2-028's real provider check superseded the API-Gateway-native-mTLS portion:
AWS IoT now authenticates the same device certificate, issues a 15-minute
certificate-ID-scoped IAM session, and API Gateway accepts only its two signed
HTTPS operations. The application pairing/scope/replay gate and all secret
handling remain unchanged.

#### P1-028 — Enforce credential rotation, revocation, and leak scanning

**Depends on:** P1-017, P1-022, P1-027
**Commit:** `feat: harden camera credential lifecycle`
**References:** FR-003a, NFR-026, NFR-031a
**Status:** Implemented and verified — see
[`PHASE_01_CREDENTIAL_LIFECYCLE.md`](../architecture/PHASE_01_CREDENTIAL_LIFECYCLE.md).

Implement replacement/revocation propagation, approved offline-removal policy,
local cleanup state, support-export redaction, and canary scans across every
output channel actually implemented in Phase 1, including logs, errors, metrics,
audits, database exports, and diagnostics.

**Acceptance:** Revoked/reassigned credentials cannot be retrieved or retained
outside the approved policy; the canary appears in no tested output channel.

**Completion note (2026-08-19):** Added fail-closed cloud revocation,
idempotent provider-secret deletion, retained revoked metadata with one-active-
credential-per-camera enforcement, and a no-secret mTLS lifecycle endpoint.
The edge durably retries Keychain removal after a lost response or
post-removal interruption, while retaining its current item through an offline
period under HD-007. Existing delivery receipts cannot bypass revoked state.
Docker migration, cloud/edge lifecycle, replacement, denial, redaction, and
synthetic-canary coverage are included; real AWS mTLS/Keychain composition is a
documented pilot prerequisite.

### Synchronization lane

#### P1-029 — Finalize evidence identities and manifests

**Depends on:** P1-003–P1-004, P1-011, P1-015, P1-022
**Commit:** `feat: add immutable evidence manifests`
**References:** FR-074–FR-080, NFR-020–NFR-022; identity/retry contract Section 5
**Status:** Implemented and verified — see
[`PHASE_01_EVIDENCE_MANIFESTS.md`](../architecture/PHASE_01_EVIDENCE_MANIFESTS.md).

Add `evidence_id`, artifact version, digest, byte size, MIME type, timing,
capture state, trusted cloud key, source/session/run/config identities, and the
Phase 0-to-Phase 1 mapping. Define the versioned event lifecycle, evidence
manifest, and upload-completion schemas with golden fixtures, and add the cloud
evidence-manifest migration. Changed bytes require a new identity.

**Acceptance:** Manifest validation rejects missing traceability, unsafe paths,
unsupported media, wrong digests, and attempts to reuse one evidence ID for
different bytes.

**Completion note (2026-08-18):** Added version-1 authenticated event lifecycle,
evidence-manifest, and upload-completion contracts with redacted fixtures and
strict source/session, media, size, digest, timing, and identity validation.
The forward-only `p1_029_001` migration makes synchronization provenance
immutable on the P1-011 cloud manifest while preserving pre-route internal
manifests as an explicitly all-null legacy shape. P1-030 owns authenticated
event ingest; P1-031 owns cloud object grants and upload completion.

#### P1-030 — Ingest event metadata idempotently in the cloud

**Depends on:** P1-008, P1-021, P1-029
**Commit:** `feat: ingest idempotent cloud events`
**References:** FR-074–FR-080, NFR-041–NFR-042; identity/retry contract Sections 6–8
**Status:** Implemented and verified — see
[`PHASE_01_EVENT_INGESTION.md`](../architecture/PHASE_01_EVENT_INGESTION.md).

Implement authenticated event lifecycle ingest with tenant-scoped
`outbox_item_id`, canonical digest, monotonic transition version, exact replay,
conflict rejection, and durable original acknowledgements enforced by the
feature's additive cloud migration and database constraints.

**Acceptance:** Concurrent duplicates and timeout-after-commit produce one
effect; conflicting digest/scope/backward transitions fail atomically and safely.

**Completion note (2026-08-18):** Added the forward-only `p1_030_001` cloud
migration with an immutable event-lifecycle receipt/history and guarded current
event projection. The authenticated AWS IoT request path now binds the stable
outbox ID to tenant/camera scope, operation/schema, and canonical digest in the
same PostgreSQL transaction as the cloud event effect and its durable logical
acknowledgement. Exact replay converges on that receipt; changed scope/digest,
camera mismatch, and delayed/backward transitions fail without a partial
feature effect. Docker-backed concurrent, timeout, post-auth interruption,
scope, ordering, migration, and metadata-parity coverage is included.

#### P1-031 — Upload and verify bounded evidence objects

**Depends on:** P1-011, P1-029, P1-030
**Commit:** `feat: verify evidence object delivery`
**References:** FR-076–FR-080, NFR-027, NFR-041–NFR-042
**Status:** Implemented and verified — see
[`PHASE_01_EVIDENCE_OBJECT_DELIVERY.md`](../architecture/PHASE_01_EVIDENCE_OBJECT_DELIVERY.md).

Implement metadata-first authorization, bounded expiring object upload,
trusted key generation, size/content-type constraints, digest verification,
manifest commit, and visible pending/failed/verified/deleted states.

**Acceptance:** Partial, oversized, wrong-type, wrong-key, wrong-digest, and
cross-tenant uploads never become reviewable or acknowledged as complete.

**Completion note (2026-08-19):** Added the forward-only `p1_031_001` cloud
migration, authenticated manifest authorization, short-lived exact-object PUT
grants, immutable delivery receipts, and completion-time S3 metadata
verification. The cloud stores no presigned URL: exact manifest retry receives
a fresh grant for the same opaque object key. Completion commits either the
verified exact S3 version or a terminal, visible verification failure together
with the event evidence state; partial/not-found uploads stay pending and
retryable. Docker-backed tests cover exact retry, lost response, partial/wrong
key, wrong size/type/checksum/metadata, scope substitution, state/receipt
guards, migration chain, and metadata parity.

#### P1-032 — Reconcile the durable edge outbox

**Depends on:** P1-016, P1-030, P1-031
**Commit:** `feat: synchronize the durable edge outbox`
**References:** NFR-041–NFR-042; identity/retry contract Sections 6–11
**Status:** Implemented and verified — see
[`PHASE_01_EDGE_OUTBOX_SYNC.md`](../architecture/PHASE_01_EDGE_OUTBOX_SYNC.md).

Implement dispatcher state, bounded exponential backoff with jitter,
acknowledgement durability, restart resume, evidence sequencing, retry
classification, permanent quarantine, and reconciliation without blind
re-upload or local deletion.

**Acceptance:** Fault injection before/after every network, database, and object
commit converges to one cloud event/object or a visible permanent quarantine.

**Completion note (2026-08-19):** Added the paired edge dispatcher, bounded
five-second-to-fifteen-minute exponential backoff with jitter, immutable retry
history, durable acknowledgements, restart resume, event-before-evidence
sequencing, and stable permanent quarantine. Forward-only edge migrations
persist only minimal evidence-upload recovery coordinates and the first typed
wire payload for each legacy item, so a retry cannot change its cloud digest
after an agent upgrade. A lost PUT response reconciles an exact object version
before completion and never causes blind re-upload or local deletion. P1-015 sidecars with no
approved P1-031 cloud byte contract are visibly quarantined rather than
silently dropped or sent over a generic path. See
[`PHASE_01_EDGE_OUTBOX_SYNC.md`](../architecture/PHASE_01_EDGE_OUTBOX_SYNC.md).

### Health lane

#### P1-033 — Produce bounded edge heartbeat observations

**Depends on:** P1-016, P1-021, P1-022
**Commit:** `feat: publish edge health observations`
**References:** FR-085a, NFR-011–NFR-014, NFR-037

Collect software/config version, control contact, outbox backlog/age, disk,
process, accelerator, and clock offset into bounded, secret-free heartbeat
messages. Define their versioned heartbeat/health schemas and golden fixtures.
Use an approximately 60-second configurable default cadence and publish material
changes immediately. The edge does not choose the cloud UI state. Fleet
analytics and elaborate cost dimensions are deferred.

**Acceptance:** Low disk, missing accelerator, rejected config, clock skew,
backlog, and stopped control contact are represented without frames, URLs, or
credentials.

**Status:** Implemented and verified — see
[`PHASE_01_EDGE_HEARTBEATS.md`](../architecture/PHASE_01_EDGE_HEARTBEATS.md).

**Completion note (2026-08-19):** Added the initial version-1
`health.heartbeat` contract and redacted fixture; P1-035 extends it with a
compatible version-2 representation for quarantine count and last successful
sync. The paired edge collector reports configuration, outbox, disk, process,
accelerator, clock, and measured-control facts through a durable approximately
60-second/material-change publisher. Heartbeats are canonical, bounded,
secret-free SQLite observations with stable message and sequence identities.
The publication decision and buffer append commit together and retain P1-016's
existing 240-row/1-MiB lower-priority limit; full buffers fail visibly without
eviction. The edge emits facts only—P1-034 owns authenticated cloud ingest,
Device Shadow, stale/offline projection, and transition history. Missing MPS is
explicitly reportable and never claims CPU fallback. See
[`PHASE_01_EDGE_HEARTBEATS.md`](../architecture/PHASE_01_EDGE_HEARTBEATS.md).

#### P1-034 — Ingest heartbeats and project current health

**Depends on:** P1-007–P1-008, P1-021, P1-033
**Commit:** `feat: project agent health in the cloud`
**References:** FR-085a, FR-110–FR-114, NFR-011–NFR-014

Store the latest reported snapshot and timestamps in AWS IoT Device Shadow;
implement idempotent/out-of-order ingest, the additive durable-transition
migration, server-side
`HEALTHY/DEGRADED/STALE/OFFLINE/UNPAIRED/REVOKED` projection, and safe
current-health queries. Persist only meaningful health transitions,
configuration rejection/recovery, and later camera coverage gaps in PostgreSQL;
routine unchanged observations must not accumulate as relational history. Treat
IoT lifecycle connect/disconnect events as advisory acceleration, not the sole
health authority.

**Acceptance:** Late heartbeats cannot move last-seen backward; routine healthy
observations update one current snapshot without growing PostgreSQL history;
material transitions persist exactly once; simulated failure states match the
documented projection and invoke no SMS path.

**Status:** Implemented and verified — see
[`PHASE_01_CLOUD_HEALTH.md`](../architecture/PHASE_01_CLOUD_HEALTH.md).

**Completion note (2026-08-19):** Added the typed AWS IoT Rule heartbeat
adapter, monotonic authenticated ingestion, one current PostgreSQL projection,
meaningful append-only transition history, and an AWS IoT Device Shadow
adapter. The defaults are configurable at two minutes stale and five minutes
offline. Routine observations replace the current row rather than accumulating
telemetry history; exact retries and late observations cannot move last-seen
backward. P1-033 buffered rows now freeze one operation identity before
delivery, issue fresh authenticated envelope metadata on each retry, and are
marked delivered only after cloud acceptance. See
[`PHASE_01_CLOUD_HEALTH.md`](../architecture/PHASE_01_CLOUD_HEALTH.md).

#### P1-035 — Expose health and backlog diagnostics through the API

**Depends on:** P1-010, P1-025, P1-032, P1-034
**Commit:** `feat: expose scoped platform health`
**References:** FR-085a, FR-110–FR-114, NFR-018

Add authorized facility/agent health, active configuration, storage,
accelerator, clock, outbox backlog, quarantine, and last-sync queries with
audit/observability hooks and no camera-stream health claim.

**Acceptance:** Role/scope tests prevent cross-tenant access, and every status
can be traced to bounded stored observations rather than an agent-provided label.

**Status:** Implemented and verified — see
[`PHASE_01_PLATFORM_HEALTH_API.md`](../architecture/PHASE_01_PLATFORM_HEALTH_API.md).

**Completion note (2026-08-19):** Added exact-facility authenticated current
health collection and installation endpoints with P1-010 `health.read` checks,
secret-safe audit records, and bounded configuration/storage/accelerator/clock
and synchronization diagnostics. Added heartbeat representation 2 for
quarantine count and last successful sync, while retaining representation 1
compatibility for buffered/rolling-upgrade agents. The API reads one current
projection and makes no camera-stream-health claim. See
[`PHASE_01_PLATFORM_HEALTH_API.md`](../architecture/PHASE_01_PLATFORM_HEALTH_API.md).

## 10. Convergence Wave E — UI, retention, and operations

### P1-036 — Add the authenticated administration shell

**Depends on:** P1-008–P1-010
**Commit:** `feat: add organization facility admin UI`
**References:** FR-001–FR-002, NFR-023–NFR-026; Phase 1 P1-10

Build the statically exported Next.js administration shell: Cognito SRP sign-in,
in-memory browser session/refresh handling, sign-out and expiry behavior,
authorized organization selection, facility create/list/view, access-denied
behavior, common UI states, and server-derived scope. The UI has no Next.js
server actions, route handlers, or independent authorization logic.

Add the narrowly scoped human API/service endpoints required to discover the
current user's authorized organization/facility coordinates and to create or
read facilities. Every request re-evaluates current PostgreSQL authority;
browser IDs, roles, capabilities, and selected scope are never authority.
Facility creation is an atomic authorized/audited mutation. This ticket does
not add arbitrary organization creation: P1-036a owns controlled first-tenant
provisioning.

Compose a deterministic checked-in **human** FastAPI OpenAPI artifact, generate
the TypeScript browser client from it, and fail CI on both API-artifact and
generated-client drift. Agent enrollment and mTLS-only endpoints never enter
the browser client. Add the approved static-site/API deployment composition:
private S3 behind CloudFront, API Gateway/Lambda, non-secret environment
configuration, and same-origin production `/api/v1` requests rather than
permissive browser CORS. The UI must not maintain a handwritten duplicate wire
schema or persist access/refresh tokens in browser storage.

**Acceptance:** A test administrator completes the flow through the UI; browser
parameter manipulation cannot bypass server authorization; static output has no
Node server dependency; generated API client/artifact drift fails CI; and a
provisioned administrator can create and view a facility without a direct
database edit or developer script. Pairing, camera metadata, credentials,
configuration, health, audit history, revocation, zones, events, and reports
retain their P1-037/P1-038 or later owners. See
[`PHASE_01_ADMINISTRATION_UI.md`](../architecture/PHASE_01_ADMINISTRATION_UI.md).

**Status:** Implemented and verified locally — PostgreSQL authorization/audit,
OpenAPI/client drift, static/browser, and CDK composition coverage pass. Real
AWS Cognito/API Gateway/CloudFront pilot validation is tracked as the documented
operational follow-up in the architecture record.

### P1-036a — Add controlled first-tenant provisioning

**Depends on:** P1-008–P1-010, P1-036
**Commit:** `feat: add controlled tenant bootstrap`
**References:** FR-001, NFR-023–NFR-026; HD-004, HD-004a; Phase 1 P1-10

Implement the internal, narrowly authorized onboarding operation that creates
one organization and maps/grants its first Organization Administrator. It is
not a public API and is not a customer administration screen. It uses a
least-privilege internal deployment/operations authority, creates the Cognito
identity and PostgreSQL organization, user mapping, active membership, and
Organization Administrator role atomically or compensates safely on failure,
and records a secret-safe audit trail. It is retry-safe and cannot be invoked by
an unaffiliated user or by an administrator of another tenant.

**Acceptance:** A controlled provision request converges to one organization and
one initial administrator across retries/failures; it exposes no credential or
tenant details; ordinary browser users cannot invoke it; and the provisioned
administrator completes P1-036's ordinary facility flow. No public signup,
self-service organization claim, global platform-administrator role, or direct
database onboarding script is introduced.

**Status:** Implemented and verified locally — durable PostgreSQL recovery,
provider-adapter, direct-IAM-only handler, audit, concurrency, migration, and
ordinary P1-036 facility-flow coverage pass. Real AWS IAM/Cognito/Lambda and
CloudTrail validation before pilot use is recorded in
[`PHASE_01_ADMINISTRATION_UI.md`](../architecture/PHASE_01_ADMINISTRATION_UI.md).

### P1-037 — Add pairing and camera credential administration UI

**Depends on:** P1-022, P1-026–P1-028, P1-036
**Commit:** `feat: add agent and camera setup UI`
**References:** FR-002–FR-004, FR-003a, NFR-031a

Add enrollment challenge, pairing status, camera metadata, credential
create/replace/mask, rotation metadata, and explicit revoke confirmations. No
camera connection test or setup snapshot is included.

**Acceptance:** All Phase 1 setup flows work without direct database edits or
developer scripts; no rendered or browser-inspectable state contains a secret.

**Status:** Implemented and verified locally — added the facility-scoped setup
projection and generated human API for logical agent creation, one-time
challenge creation, pending-pairing confirmation, camera metadata registration,
masked credential create/replace metadata, and explicit credential-revoke
confirmation. The only one-time rendered bearer value is the approved pairing
challenge; RTSP secrets, CSRs, certificates, provider references, and control
endpoints never enter a browser read model. PostgreSQL authorization/audit,
Docker pairing-status, HTTP filtering, static/browser, OpenAPI/client drift,
and secret-boundary coverage pass. See
[`PHASE_01_SETUP_UI.md`](../architecture/PHASE_01_SETUP_UI.md).

### P1-038 — Add configuration, health, audit, and revocation UI

**Depends on:** P1-025, P1-035, P1-036–P1-037
**Commit:** `feat: complete Phase 1 administration UI`
**References:** FR-033–FR-034, FR-085a, FR-110–FR-114

Add non-live bundle publication/status, applied/rejected/stale distinction,
agent health/backlog, permitted audit history, rollback, agent revocation, and
credential revocation flows. Exclude zones, events, reports, and SMS settings.

**Acceptance:** A test user completes every P1-10 flow and sees the exact edge
acknowledgement/health truth rather than optimistic UI state.

**Status:** Implemented and verified locally — the existing immutable
configuration publication/reconciliation, current health, audit, credential,
and trust-lifecycle services are composed through strict human API routes and
the generated static client. The UI publishes only `NON_LIVE` schema-v1
configuration, distinguishes selected/delivered/applied/rejected/stale state,
offers only previously applied rollback targets, shows bounded platform facts
and facility audit history, and requires explicit agent-revocation confirmation.
It does not add RTSP, zones, evidence, reports, SMS, agent rotation, reset, or
background provider reconciliation. See
[`PHASE_01_OPERATIONS_UI.md`](../architecture/PHASE_01_OPERATIONS_UI.md).

### P1-039 — Enforce fixed retention and evidence-access auditing

**Depends on:** P1-010–P1-011, P1-031
**Commit:** `feat: enforce cloud evidence retention`
**References:** NFR-026–NFR-031

Apply the approved fixed initial defaults, object lifecycle controls, scoped
metadata cleanup/reconciliation, retry visibility, and evidence-access auditing.
Do not build customer-configurable retention policy UI or organization-specific
overrides in Phase 1. Training consent remains disabled and no training pipeline
is introduced.

**Acceptance:** Fixed defaults delete only due scoped data; metadata/object
disagreement is visible and retryable; evidence access is audited; and policy
customization is explicitly unavailable.

**Status:** Implemented and verified locally — the trusted scheduled retention
service claims only due immutable manifests, deletes all S3 versions and delete
markers for their exact validated opaque keys, records bounded retry-visible
storage failure, and purges only confirmed-deleted metadata after its fixed
deadline. Existing protected, audited evidence playback remains the sole human
access path. P1-031 delivery receipts remain append-only history but no longer
block 12-month manifest cleanup. See
[`PHASE_01_RETENTION_ENFORCEMENT.md`](../architecture/PHASE_01_RETENTION_ENFORCEMENT.md).

## 11. Serial Closeout Gate F

No Phase 2 live RTSP work begins until all four closeout tickets pass and the
founder approves the Phase 1 report.

### P1-040 — Run cross-component failure and compatibility verification

**Depends on:** P1-023–P1-039, P1-036a
**Commit:** `test: verify Phase 1 failure boundaries`
**References:** Phase 1 Sections 12–14 and P1-12

Complete golden-contract compatibility, cloud/edge migrations, authorization,
pairing races, bundle crash/tamper, outbox timeout, object-store failure, restart,
disk-pressure, corruption, clock-skew, and rolling current/next version tests.
Fix only issues within approved Phase 1 scope; raise architecture changes.

**Acceptance:** Every required failure has the documented durable state and no
open critical/high data-integrity defect remains.

**Status:** Implemented and verified locally — `make test-phase1-failure`
requires a run-scoped P1-006 environment and executes the complete cloud,
edge, contract, shared, web, and infrastructure suites without silently
skipping durable cloud coverage. See
[`PHASE_01_FAILURE_VERIFICATION.md`](../architecture/PHASE_01_FAILURE_VERIFICATION.md).

### P1-041 — Complete the Phase 1 security verification

**Depends on:** P1-040
**Commit:** `test: verify Phase 1 security controls`
**References:** NFR-023–NFR-031a; Phase 1 Sections 10 and 13

Run tenant isolation, ID substitution, replay, revoked-agent, pairing abuse,
secret canary, upload constraints, object authorization, support-export,
dependency, and secret scans selected by P1-005. Record findings and approved
dispositions.

**Acceptance:** Canary secrets appear nowhere, continuous-video upload is absent
by design/test, and no open critical/high security finding remains.

**Status:** Implemented and verified locally — `make test-phase1-security`
requires the P1-006 run-scoped environment, re-executes the complete P1-040
durable-boundary suite, and then performs fresh locked Python and Node dependency
audits, repository and generated-artifact secret scans, and CI workflow security
checks. The existing feature-owned adversarial tests cover tenant/ID isolation,
replay and revocation, pairing abuse, plaintext/canary boundaries including
support exports, bounded event-only evidence uploads, exact object authorization,
retention, metadata safety, health, and privacy boundaries. The one local
generated-test-report hygiene finding is resolved; no Critical or High security
finding is open and no exception was accepted. See
[`PHASE_01_SECURITY_VERIFICATION.md`](../architecture/PHASE_01_SECURITY_VERIFICATION.md).

### P1-042 — Pass the development-host E2E and Phase 0 regressions

**Depends on:** P1-041
**Commit:** `test: verify the Phase 1 foundation end to end`
**References:** Phase 1 Sections 13, 15, and 19

Automate and record the complete 15-step foundation scenario on the existing
supported development host, including ambiguous sync retry and revocation. Run
all Phase 0 unit, MPS integration, layer-script, damaged-source, shutdown, and
recorded-video end-to-end regressions using the documented `chflags` requirement
where needed.

**Acceptance:** The Phase 1 scenario and complete Phase 0 regression matrix pass
with traceable versions, commands, artifacts, and no continuous-video transfer.

**Status:** Implemented and verified locally — `make test-phase1-e2e` requires
the P1-006 run-scoped environment and executes the ordered 15-step foundation
scenario through its owning integration tests, then the complete Phase 0 unit,
real-MPS, public layer-script, recorded-video, damaged-source, and shutdown
regressions. The supported-host runner creates only ignored private `build/`
evidence and proves the MPS-only unpaired runtime lifecycle without opening a
camera stream. See
[`PHASE_01_FOUNDATION_E2E.md`](../architecture/PHASE_01_FOUNDATION_E2E.md).

### P1-043 — Produce and approve the Phase 1 closeout report

**Depends on:** P1-042
**Commit:** `docs: record Phase 1 platform closeout`
**References:** Phase 1 Section 19

Record the audited implementation commit, ADRs, contracts, environment,
migrations, security/failure evidence, E2E result, known limitations, deferred
Phase 2 owners, recurring cost measurement, and recommendation. Update this
ticket ledger, the parent plan, roadmap, index, and README to the approved state.

**Acceptance:** Founder approval is recorded, every Phase 1 definition-of-done
condition is evidenced, no critical/high gate finding remains, and Phase 2 is
marked ready without implying live RTSP is already implemented. Any release tag
or remote action remains separately authorized.

**Status:** Complete — founder approval recorded 2026-08-22. The
[`PHASE_01_CLOSEOUT_REPORT.md`](../audits/PHASE_01_CLOSEOUT_REPORT.md) records
the audited implementation, decisions, contracts, environment, migrations,
verification gates, limitations, Phase 2 owners, cost posture, and recommendation.
Phase 2 planning is authorized; Phase 2 implementation, live RTSP, any release
tag, and remote release action remain separately unauthorized.

## 12. Decision checkpoints

The following checkpoints require founder review even when their ticket's code
and tests are otherwise ready:

1. P1-001: complete ADR set, recurring cost, and provider/framework choices.
2. P1-005: threat model and gate evidence expectations.
3. P1-018: runtime portability boundaries and deferred Linux/CUDA qualification.
4. P1-019–P1-022: pairing, revocation, and re-enrollment experience.
5. P1-026–P1-028: credential offline-storage, rotation, and removal policy.
6. P1-029–P1-032: final idempotency keys, conflict, quarantine, and retention
   behavior.
7. P1-039: fixed retention defaults, region, deletion, and deferred customization.
8. P1-043: Phase 1 gate result before the Phase 2 one-camera live slice.

## 13. Progress ledger

Update the matching row in the ticket commit that changes a ticket to
`Complete`. `Blocked` requires a named dependency or founder decision, not
merely difficult work.

| Ticket | Wave/lane | Status | Depends on |
|---|---|---|---|
| P1-001 | A — serial decisions | Complete | Phase 0 closed |
| P1-002 | A — serial repository | Complete | P1-001 |
| P1-003 | A — serial contract core | Complete | P1-002 |
| P1-004 | A — serial trust contracts | Complete | P1-003 |
| P1-005 | A — serial threat model | Complete | P1-004 |
| P1-006 | B — cloud environment | Complete | P1-002, P1-005 |
| P1-007 | B — cloud schema | Complete | P1-004, P1-006 |
| P1-008 | B — cloud repositories | Complete | P1-007 |
| P1-009 | B — cloud authentication | Complete | P1-006, P1-007 |
| P1-010 | B — cloud RBAC/audit | Complete | P1-008, P1-009 |
| P1-011 | B — cloud objects/retention | Complete | P1-007, P1-008, P1-010 |
| P1-012 | B — edge schema | Complete | P1-004 |
| P1-013 | B — edge supervisor | Complete | P1-002, P1-012 |
| P1-014 | B — edge identity | Complete | P1-012, P1-013 |
| P1-015 | B — edge adapter/outbox | Complete | P1-003, P1-012, P1-013 |
| P1-016 | B — edge recovery | Complete | P1-014, P1-015 |
| P1-017 | B — observability | Complete | P1-002, P1-005 |
| P1-018 | B — portable development runtime | Complete | P1-001, P1-002, P1-013 |
| P1-019 | C — serial cloud pairing | Complete | P1-007–P1-010, P1-017 |
| P1-020 | C — serial edge pairing | Complete | P1-014, P1-019 |
| P1-021 | C — serial agent auth | Complete | P1-020 |
| P1-022 | C — serial trust lifecycle | Complete | P1-021 |
| P1-023 | D — configuration | Complete | P1-004, P1-007–P1-010, P1-022 |
| P1-024 | D — configuration | Complete | P1-014, P1-022, P1-023 |
| P1-025 | D — configuration | Complete | P1-023, P1-024 |
| P1-026 | D — credentials | Complete | P1-010, P1-011, P1-017, P1-022 |
| P1-027 | D — credentials | Complete | P1-014, P1-021, P1-026 |
| P1-028 | D — credentials | Complete | P1-017, P1-022, P1-027 |
| P1-029 | D — synchronization | Complete | P1-003, P1-004, P1-011, P1-015, P1-022 |
| P1-030 | D — synchronization | Complete | P1-008, P1-021, P1-029 |
| P1-031 | D — synchronization | Complete | P1-011, P1-029, P1-030 |
| P1-032 | D — synchronization | Complete | P1-016, P1-030, P1-031 |
| P1-033 | D — health | Complete | P1-016, P1-021, P1-022 |
| P1-034 | D — health | Complete | P1-007, P1-008, P1-021, P1-033 |
| P1-035 | D — health | Complete | P1-010, P1-025, P1-032, P1-034 |
| P1-036 | E — administration UI | Implemented and verified | P1-008–P1-010 |
| P1-036a | E — controlled onboarding | Implemented and verified | P1-008–P1-010, P1-036 |
| P1-037 | E — setup UI | Implemented and verified | P1-022, P1-026–P1-028, P1-036 |
| P1-038 | E — operations UI | Implemented and verified | P1-025, P1-035–P1-037 |
| P1-039 | E — fixed retention | Implemented and verified | P1-010, P1-011, P1-031 |
| P1-040 | F — serial failure gate | Implemented and verified | P1-023–P1-039, P1-036a |
| P1-041 | F — serial security gate | Implemented and verified | P1-040 |
| P1-042 | F — serial E2E gate | Implemented and verified | P1-041 |
| P1-043 | F — serial closeout | Complete — founder approved 2026-08-22 | P1-042 |

## 14. Phase boundary reminder

Phase 1 proves the production platform boundary using recorded or synthetic
fixtures. It does not process a production RTSP stream. Live decode,
reconnection, stale frames, resolution changes, coverage gaps, setup snapshots,
zone drawing, evidence review UI, reports, `ACTIVE` procedures, SMS, additional
templates, and multi-camera scheduling retain their Phase 2/3 owners.

Phase 1 also does not select or purchase production hardware, qualify
Linux/CUDA, build production service supervision, automate OTA updates or
rollback, automate edge backup/restore, enable CPU fallback, or claim
multi-camera capacity. Phase 2 measures the real one-camera workload on the
existing macOS/MPS host; current Roadmap Phases 6–9 own portability, temporary
qualification, permanent pilot-server, and operating decisions, while Phase 12
owns multi-site fleet hardening. Future agents must preserve the portability boundaries
now without pulling those deferred implementations back into this phase.
