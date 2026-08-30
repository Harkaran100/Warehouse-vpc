# Phase 2 — Commit-Sized Execution Tickets

**Parent plan:** [PHASE_02_LIVE_VERTICAL_SLICE.md](PHASE_02_LIVE_VERTICAL_SLICE.md)
**Decision register:** [PHASE_02_DECISION_REGISTER.md](../architecture/PHASE_02_DECISION_REGISTER.md)
**Version:** 0.2
**Date:** 2026-08-30
**Status:** Phase 2 closed under the founder-approved 2026-08-30 functional boundary; P2-001 through P2-028 and P2-030 complete; ED2-003 preserves P2-029 as unpassed/unwaived and reassigns its representative exercise to the Phase 8 pre-pilot gate.
Repository text alone does not authorize a live-camera connection.
**Scope:** One authorized fixed-camera, shadow-only live vertical slice on the approved Apple Silicon/macOS/MPS development host.

## 1. Purpose

This document turns the approved Phase 2 plan and founder decisions into
dependency-aware, commit-sized execution tickets. It is the day-to-day guide for
Phase 2 once implementation is authorized. The parent plan remains authoritative
for product scope, architecture invariants, failure behavior, security/privacy
boundaries, and the phase definition of done.

The intended Phase 2 outcome is one complete, controlled workflow: an existing
paired agent receives an acknowledged immutable live-shadow configuration for
one authorized camera; it observes locally, records only bounded event evidence
and explicitly requested setup snapshots, makes coverage gaps explicit, and
allows a scoped Site Administrator to configure, operate, review, and report
through the web UI. It is not a fleet, pilot-server, active-enforcement, or
browser-video phase.

Every execution ticket produces one reviewable final commit after branch
squash. That commit includes the implementation, forward migrations, tests,
fixtures, generated contract updates, operational documentation, and only the
safe evidence required by that ticket. Production code alone is never enough to
complete a ticket.

## 2. Authority, entry gates, and non-negotiable boundaries

The following documents govern this backlog in descending order where they
conflict:

1. [Product foundation](../01_PRODUCT_FOUNDATION.md) and
   [product specification](../02_PRODUCT_SPEC.md).
2. [Product roadmap](../ROADMAP.md).
3. [Phase 2 live vertical-slice plan](PHASE_02_LIVE_VERTICAL_SLICE.md).
4. [Phase 2 decision register](../architecture/PHASE_02_DECISION_REGISTER.md).
5. This execution backlog.

The founder decision gate is already complete. In particular, HD2-001 through
HD2-005 approve the controlled private-LAN RTSP/H.264 compatibility envelope,
the triggered-only evidence boundary and retention, the optional local-only
developer overlay, explicit shadow start/pause and recovery policy, temporary
Site Administrator responsibilities, and the required measurement exercise.
Those approvals do not remove the ticket-specific gates below.

### 2.1 External gates

| Gate | Owner ticket | What must be true | What it does not authorize |
|---|---|---|---|
| Security design is executable | P2-001 | A Phase 2 threat model and verification matrix map every new live-data risk to a control, test, and gate. | A source connection, a cloud deployment, or a customer workflow. |
| Controlled AWS integration account | P2-002 | The designated development account, access posture, budget alert, tags, and teardown record meet the existing Phase 1 environment and cost decisions. | Use of real camera credentials or a customer deployment. |
| Isolated local test environment | P2-003 | A fresh local Docker/emulator/PostgreSQL run can test P2 without sharing persistent state with P1 or a real account. | Any real AWS or camera connection. |
| Controlled iPhone lab source | P2-028 | The private operator intake record confirms the mounted, powered, private-LAN development source and authority to test it. | Final Phase 2 acceptance or a pilot claim. |
| Carried fixed-camera qualification | P2-029 / Phase 8 pre-pilot gate | A separate private intake record confirms the fixed camera, physical view, network boundary, temporary candidate hardware, and authority to observe the area. | Permanent hardware purchase, active enforcement, or pilot readiness. |
| Qualified Phase closure | P2-030 / ED2-002 | The founder reviews the functional, security, fault, user-journey, limitation, and transfer evidence. | Phase 3 implementation or a production release. |

Account IDs, endpoints, camera IP addresses, serial numbers, credentials,
customer identifiers, footage, and private intake records are never committed
to this repository, test fixtures, screenshots, logs, diagnostics, reports, or
generated artifacts. A safe aggregate result is sufficient for repository
documentation.

### 2.2 Scope boundaries every ticket must preserve

- One paired installation and one live camera only. There is no multi-camera
  scheduler, fleet service, capacity guarantee, server purchase, Linux/CUDA
  qualification, CPU fallback, or production daemon packaging.
- RTSP-over-TCP and H.264 video only. A source may advertise audio, but the
  connector never subscribes to, decodes, buffers, analyzes, transfers, or
  stores it. There is no ONVIF discovery,
  provisioning, port forwarding, public exposure, cloud proxy, browser-to-camera
  path, or browser live-video/live-detection feed.
- Continuous video stays local. Only triggered event clips, their bounded
  metadata, and explicit setup snapshots may use the existing evidence path.
- The local developer overlay is opt-in and process-local on the approved
  development host. It opens no listener/socket, stores no preview frame,
  produces no cloud/API/browser state, and must never delay the live pipeline.
- All procedures remain SHADOW-only. There is no ACTIVE procedure, notification,
  SMS, automatic action, discipline, facial recognition, identity recognition,
  model training, fine-tuning, or model-accuracy claim.
- The existing Site Administrator is the temporary operator for setup,
  confirmation, start/pause, and review. These remain separate explicit,
  tenant/facility-scoped, audited actions. No new role type is introduced.
- A source interruption, restart, reconnect, resolution change, configuration
  replacement, or credential replacement ends the stream session, records a
  coverage gap, resets tracking/VPD state, and cannot create an inferred event
  across unobserved time.

## 3. Guidance for future implementers

This is an approved execution guideline, not permission to follow a known
inferior route. If evidence shows that a ticket's proposed implementation,
dependency, or safety boundary is materially unsafe, incomplete, or
incompatible with a higher-authority document, pause that ticket and explain
the concrete evidence and tradeoff to the founder. Do not silently weaken the
approved approach, and do not silently broaden the phase.

Before creating a component, future implementers must inspect the existing
boundary that owns the concern. Phase 2 deliberately builds on the following
rather than replacing or duplicating them:

| Existing boundary | Required Phase 2 use |
|---|---|
| P1 configuration publication/application/acknowledgement | Add a compatible live-shadow representation and capability negotiation. A Phase 1 NON_LIVE bundle retains its exact meaning. |
| EdgeSupervisor, host admission, recovery, and local store | Host one continuous execution adapter and extend the existing versioned local store. Do not turn the unpaired idle runtime into a live system with a flag. |
| Existing pairing, agent authentication, certificate lifecycle, credential delivery, and Keychain protection | Preserve outbound-only cloud control and installation-scoped credential authority. Build the RTSP client value only in protected process memory. |
| Existing evidence identity, capture, event lifecycle, manifest, outbox, delivery, object verification, playback grant, and retention paths | Adapt live finalization and setup snapshots into these paths. Do not create a second evidence store, outbox, object protocol, or browser-media path. |
| Existing tracker, procedure evaluator, model/device admission, and renderer | Reuse session-local tracking/VPD semantics, MPS-only admission, and rendering primitives. The existing RTSP source is an experimental predecessor, not an approved live engine. |
| Existing cloud authorization/audit, health, generated human API client, setup UI, and operations UI | Extend server-derived, scoped projections and the generated client. Browser state must never become authority. |

The recorded-video SiteAgent must continue to reject RTSP/live behavior unless a
later ticket explicitly introduces a separate adapter behind the approved
supervisor boundary. Do not repurpose it as the Phase 2 live process. Likewise,
do not rely on the predecessor RTSP source's fixed reconnect loop as the final
session, coverage, configuration, or durability implementation.

Routine implementation detail that preserves approved contracts, security
boundaries, and acceptance criteria needs no new founder decision. A change to
the camera compatibility envelope, evidence/retention policy, authority model,
recovery rules, storage identity, cloud provider/account posture, public API,
or Phase 2 scope does.

## 4. Ticket, test, and merge rules

1. One ticket yields one final reviewable commit. Do not combine independent
   tickets to make a larger commit appear faster.
2. Start a ticket only after every listed dependency is merged into the Phase 2
   integration branch and its acceptance tests pass.
3. Keep implementation, migrations, fixtures, contract generation, tests, and
   applicable documentation in that ticket's commit.
4. Add P2 tests under the matching existing structure:

   | Boundary | New Phase 2 location |
   |---|---|
   | Shared contracts | tests/phase2/contracts and tests/phase2/contracts/fixtures |
   | Cloud services/migrations | tests/phase2/cloud |
   | Edge execution/durability | tests/phase2/edge |
   | Cross-cutting local checks | tests/phase2/shared |
   | Browser behavior | web/tests/browser with a phase2- prefix |
   | CDK/infrastructure | infra/tests with a phase2- prefix |
   | Supported-host/manual runner | scripts/phase2_*.py plus tests that validate its safe behavior |

5. Do not alter, delete, skip, weaken, or re-baseline an existing Phase 0 or
   Phase 1 test merely to make a Phase 2 change pass. If an old test fails,
   treat it as a regression until the cause is understood. Add compatibility
   coverage alongside it; only a separately approved correction to a genuinely
   incorrect prior requirement can change an old test.
6. Normal unit, contract, cloud, edge, browser, and infrastructure tests use
   synthetic frames, fake sources, fake clocks, synthetic credential canaries,
   and the isolated local environment. They never require an RTSP endpoint, a
   real AWS account, a real device certificate, real credentials, or footage.
7. A ticket that changes a shared canonical contract, migration chain, API
   schema, generated client, or Make target must run its own focused tests plus
   every affected existing P0/P1 regression subset. The cross-component gates
   re-run the complete required suites.
8. No ticket may place a secret, RTSP URL, preview frame, raw stream bytes, or
   private-camera fact into a fixture, snapshot, log assertion, audit payload,
   metric, diagnostics output, browser state, documentation example, or commit.
9. Real AWS verification is P2-027 only. Within the completed Phase 2 boundary,
   a real RTSP connection is P2-028 only. P2-029 remains the fixed-camera
   acceptance exercise reassigned by ED2-003 to Phase 8 and requires fresh
   scoped authorization. Earlier tickets test their adapters only through
   controlled fakes.
10. The integration owner controls shared contracts, root tooling, migrations,
    generated API artifacts, and conflict resolution. A parallel lane may
    propose a shared change but does not merge it ahead of its owner.
11. Every cloud HTTP/broker contract ticket updates its OpenAPI source, generated
    client, contract fixtures, and affected browser tests in the same commit.
    If it changes AWS transport, policy, or deployment resources, that same
    ticket also owns the least-privilege CDK change and focused Phase 2
    infrastructure tests. P2-026 owns the complete deployable assembly and
    P2-027 verifies that reviewed assembly in the controlled account.

Suggested branch names are phase2/p2-001-live-security,
phase2/p2-010-source-boundary, and phase2/p2-021-operations-ui. Use separate
short-lived worktrees for concurrent code-writing tickets; merge only after the
listed dependency and test conditions hold.

## 5. Dependency and parallelism map

Arrows describe required ordering within a lane. The explicit dependency list on
each ticket is authoritative.

~~~text
SERIAL GATE A — executable safety and local verification foundation
P2-001 ─┬─→ P2-002  AWS integration-account controls
        └─→ P2-003  isolated Phase 2 test harness → P2-004 live contract core
                                                            │
                                                            ▼
PARALLEL FOUNDATION WAVE B
Cloud setup:       P2-005 → P2-006 → P2-007 → P2-008
Edge live:         P2-009 → P2-010 → P2-011 ─┬─→ P2-012
                                               └─→ P2-013
                                                            │
                                                            ▼
INTEGRATION SPINE WAVE C
P2-014 setup-operation bridge
P2-007 + P2-009 + P2-011 ─→ P2-015 live control/recovery bridge
P2-008 + P2-011 + P2-015 ─→ P2-016 camera-state/coverage reporting
P2-012 + P2-015 ───────────→ P2-017 live event/evidence delivery
P2-008 + P2-017 ───────────→ P2-018 review/report cloud services
                                                            │
                                                            ▼
UI CONVERGENCE WAVE D
Setup:        P2-014 → P2-019
Profile/config:P2-006 + P2-007 + P2-019 → P2-020
Operations:   P2-015 + P2-016 + P2-020 → P2-021
Review/report:P2-018 + P2-019 → P2-022
                                                            │
                                                            ▼
SERIAL VERIFICATION AND LIVE-EXERCISE GATE E
P2-023 failure/compatibility → P2-024 security/privacy
                             → P2-025 local vertical-slice E2E
P2-002 + P2-025             → P2-026 deployable AWS assembly
P2-026                       → P2-027 controlled AWS verification
P2-027                       → P2-028 iPhone lab-stream integration
P2-028                       → P2-030 qualified closeout under ED2-002
P2-028                       → P2-029 carried Phase 8 pre-pilot gate (ED2-003)
~~~

P2-005, P2-009, and P2-010 may be developed in parallel once P2-004 is merged.
P2-006 through P2-008 follow the cloud setup/configuration chain. One migration
owner and one contract owner sequence shared changes. P2-011 through P2-013 are
intentionally separated so a local preview cannot make the live safety/evidence
path harder to review.

## 6. Serial Gate A — safety, account, test, and contract foundation

No live feature lane starts until P2-001, P2-003, and P2-004 are merged. P2-002
may run in parallel, but P2-026 cannot start until it is complete.

### P2-001 — Define Phase 2 live threat model and verification matrix

**Depends on:** Approved Phase 1 closeout and HD2-001 through HD2-005
**Commit:** docs: define Phase 2 live security verification
**References:** Phase 2 plan Sections 3, 6, 8, 10–14; decision register
HD2-001–HD2-005; NFR-008, NFR-012–NFR-014, NFR-025–NFR-031a, and
NFR-040–NFR-043

Create the Phase 2 threat model and security-verification matrix before a live
implementation begins. Map source admission, private-LAN restrictions, credential
redaction, source-process errors, camera/installation substitution, setup
operations, setup snapshots, coverage state, cloud outages, overlay isolation,
continuous-video negative guarantees, retention, review, and AWS-account
boundaries to an owner ticket, control, adversarial test, and final gate.

Record the distinction between an approved founder decision and an implementation
claim. The decision gate is closed; this ticket must not reopen a decision or
pretend that an untested RTSP client, AWS account, or camera is already safe.
Define synthetic canaries and safe aggregate evidence formats. Establish the
required negative tests for raw stream bytes and credentials across every output
channel actually added in Phase 2.

**Acceptance:** Every Phase 2 data flow, privilege boundary, threat, and
founder constraint has a named control and verification owner; all high-risk
conditions in parent-plan Section 8 have an explicit test/gate; the scope
exclusions are mechanically testable where code could otherwise violate them;
and no live endpoint, credential, footage, account identifier, or code is
introduced.

**Completion note (2026-08-23):** Added the scoped Phase 2 threat model and
security verification matrix. They cover the one-camera data flow, live-source
and overlay trust boundaries, twenty-one threats, exact future control/test/gate
ownership, synthetic canaries, safe aggregate evidence, and mechanically
testable negative guarantees. The documents distinguish the approved HD2
decisions from unverified implementation claims. No source endpoint, credential,
footage, account identifier, AWS deployment, camera connection, or runtime code
was introduced. P2-002 and P2-003 may now begin independently; live feature
work remains gated on P2-003 and P2-004, and a real source remains gated on
P2-028. See
[`PHASE_02_THREAT_MODEL.md`](../architecture/PHASE_02_THREAT_MODEL.md) and
[`PHASE_02_SECURITY_VERIFICATION_MATRIX.md`](../architecture/PHASE_02_SECURITY_VERIFICATION_MATRIX.md).

### P2-002 — Establish the controlled AWS development-account posture

**Depends on:** P2-001
**Commit:** docs: establish Phase 2 AWS integration controls
**References:** Phase 1 HD-001–HD-003 and TD-010; Phase 2 plan Sections 3 and
8; P2-026–P2-027

Prepare the approved AWS development environment before any real-cloud
verification. Add a safe operator runbook for the designated, non-pilot AWS
development account. It must require a separately controlled account record
outside the repository, root-account MFA and recovery contacts, named
least-privilege human/deployer roles, no long-lived CI access keys, the approved
US East region posture, resource tags for environment/owner/phase, and a
documented teardown/retention rule for test resources.

Carry forward the Phase 1 light-use cost posture rather than assuming an AWS free
tier: enable billing visibility and budget alerts, compare the forecast to the
CAD 50/month target ceiling, and require founder review before any projected or
actual recurring baseline exceeds CAD 75/month or introduces a NAT gateway or
paid interface endpoint. The account setup record stores account-specific facts
privately; this repository stores neither account IDs nor billing data.

Keep the local Docker/PostgreSQL/AWS-emulator workflow as the default for
development and automated tests. Define a narrow P2-027 deploy/verify/teardown
checklist for synthetic cloud effects only. It must preserve the existing CDK,
OIDC, KMS, S3, Cognito, IoT, Secrets Manager, audit, and private-object posture;
it must not create a public camera endpoint or make a real camera a dependency
of the account setup.

**Acceptance:** A designated operator can complete and privately evidence the
account-control checklist; budget/tag/least-privilege/teardown checks are
defined; local tests remain the default; the infrastructure synth/guard tests
cover any repository-side deployment guard added by this ticket; and no real
deployment, camera connection, credential, or account-specific value is
committed.

**Completion note (2026-08-23):** Added the controlled-account runbook,
non-sensitive development resource tags, and focused infrastructure synthesis
coverage. The account owner privately evidenced the designated-account
checklist, including recovery/MFA, temporary local CLI authentication, the
approved region, billing-alert posture, and no permanent access key. The local
infrastructure test, lint, typecheck, and synthesis gates passed; the repository
secret scan passed. No deployment, real camera connection, credential, account
identifier, billing data, or footage was introduced. P2-026 remains responsible
for the separate narrowly scoped OIDC deployment role and deployable assembly;
P2-027 owns real-cloud verification.

### P2-003 — Scaffold the isolated Phase 2 verification environment

**Depends on:** P2-001
**Commit:** test: scaffold Phase 2 isolated verification
**References:** P1-006, P1-040–P1-042; Phase 2 plan Section 11

Create the Phase 2 test taxonomy and local run-scoped harness before live
features spread tests across ad hoc locations. Reuse or safely extend the
existing P1 Docker/PostgreSQL/AWS-emulator machinery with a distinct Phase 2
run identity, private generated settings, and cleanup path. It must not share
state with another P2 run, a P1 run, or real AWS.

Add Phase 2 test packages, fixture helpers, deterministic fake clock/source
interfaces, synthetic in-memory frame builders, credential/URL canaries, and a
minimal passing scaffold test under each relevant boundary. Add focused Make
targets for contracts, cloud, edge, shared, web, infrastructure, and the whole
Phase 2 local suite, plus phase2-env, phase2-env-verify, and phase2-env-clean.
The final gate tickets extend these targets with failure, security, and E2E
orchestration; this ticket does not make a real camera or account prerequisite.

Do not change the behavior or assertions of Phase 0/Phase 1 targets. The
existing P1 environment and targets continue to be usable as-is. Generated run
data belongs under ignored build paths and is scanned before closeout.

**Acceptance:** A clean checkout can create, verify, and clean an isolated
Phase 2 local run; all new scaffold targets execute only synthetic/local
dependencies; the required Phase 2 directory structure exists; P0/P1 focused
targets still pass unchanged; and an accidental real endpoint, credential, or
camera fixture is rejected by tests/guards.

**Completion note (2026-08-23):** Added the Phase 2 test taxonomy, deterministic
in-memory clock/frame/source helpers, non-routable credential/URI canaries, and
fixture-tree guard. The local runner reuses P1-006's pinned Docker wrapper and
emulator choices while using a distinct `.phase2` state root, P2-003 Compose
project, private generated settings, manifest, and exact cleanup path. Added
focused Make targets and browser/infra scaffolds. The full P2 target passed; a
real local PostgreSQL/Moto create→verify→cleanup cycle passed and left no run
state; the existing P0/P1 suites, lint, cross-platform typecheck, build/synth,
and generated-artifact scan passed. No AWS authentication/deployment, RTSP
connection, camera fixture, credential, or footage was introduced.

### P2-004 — Define the compatible live contract core

**Depends on:** P2-001, P2-003
**Commit:** feat: define Phase 2 live contract core
**References:** Phase 2 plan Sections 6–7 and 10–13; P1-003–P1-004,
P1-023–P1-025, P1-029–P1-035

Define versioned, canonical, bounded shared contracts and redacted golden
fixtures for the Phase 2 live slice. The core must cover:

- a live-shadow configuration representation/capability advertisement that
  binds one installation, one camera, a credential reference/version, exact
  frame space, immutable location-profile identity, W-SAF-004 procedure,
  evidence policy, model/pipeline identity, confirmation identity, and desired
  SHADOW or PAUSED state;
- an explicit semantic configuration identity so a procedure confirmation cannot
  survive a changed camera, profile/frame space, procedure, evidence, model, or
  threshold policy. A later start/pause control bundle may reference the same
  confirmed semantic identity only while it is unchanged;
- idempotent source-test and setup-snapshot operation request/result contracts
  with safe facts, bounded diagnostics, operation identity, scope, and terminal
  state, including result freshness and an explicit camera-busy outcome for an
  operation that cannot run alongside monitoring;
- camera operational-state and coverage-gap contracts that distinguish requested
  control state from acknowledged observed state, and distinguish agent offline,
  paused, blocked configuration, source authentication, decode failure, and
  source unavailability;
- live event/evidence provenance extensions that reuse existing event, evidence,
  stream-session, configuration, profile, procedure, and outbox identities; and
- safe structured errors, size limits, canonicalization, forward capability
  negotiation, and an explicit unsupported-version outcome.

NON_LIVE version-1 configuration remains literal and unchanged. The new
representation cannot serialize RTSP plaintext, source URLs, browser endpoints,
raw frame data, display filenames, or cloud-provider internals. It defines
facts; cloud/edge/UI tickets own persistence and behavior.

**Acceptance:** Canonical happy-path, invalid, cross-scope, oversized,
redaction, old-version/current-version, and next-version fixtures converge at
cloud and edge consumers; a legacy NON_LIVE fixture retains identical canonical
meaning; no safe result can contain a secret/URL/frame; and all existing
contract tests pass without modification.

**Completion note (2026-08-23):** Added the separate version-1
`live-shadow.*` contract catalogue and strict, immutable live configuration,
semantic-confirmation, setup-operation, operational/coverage, and provenance
models. The core reuses established opaque IDs, camera scope, canonical hashing,
safe errors, evidence kinds, and existing Phase 1 configuration unchanged.
Phase 2 fixtures prove cloud/edge parsing convergence, confirmation invalidation,
scope substitution rejection, bounded diagnostics, source-field redaction,
version negotiation, state/gap semantics, provenance, and literal legacy
`NON_LIVE` compatibility. No connection, secret, source URL, media byte,
browser route, storage behavior, or cloud action was added.

## 7. Parallel Foundation Wave B — cloud domain and edge execution

The foundation lanes may run in parallel after P2-004. They must share only
approved contract fixtures and forward-only migration ordering.

### Cloud setup and configuration lane

#### P2-005 — Add scoped source-test and setup-snapshot cloud operations

**Depends on:** P2-004
**Commit:** feat: manage camera setup operations
**References:** HD2-001–HD2-002; Phase 2 plan Section 7.2; P1-026–P1-031

Add forward cloud migration, repositories, authorized APIs, operation receipts,
and audit records for two explicit, edge-polled setup operations: bounded source
test and one setup-snapshot request. An operation is bound to the current
paired installation, facility-scoped camera, current credential reference, and
requesting Site Administrator. It is not a generic remote-command channel.

The server issues an idempotent, bounded request that an edge later polls. It
stores only safe source facts such as outcome, dimensions, sampled cadence,
codec fact when available, and stable safe reason. A setup snapshot request is
allowed only after a suitable successful source-test result and creates at most
one exact snapshot operation. Its bytes travel solely through the existing
metadata-first evidence manifest/object path; the operation stores a verified
evidence reference, never bytes, an RTSP value, or a presigned URL.

Define cancellation/expiry/terminal-result semantics, installation/camera
substitution rejection, and response-loss replay behavior. P2-014 owns edge
poll/execution; this ticket must not open a source.

**Acceptance:** An authorized caller can request, observe, retry safely, and
audit a bounded source test or one snapshot without direct edge connectivity;
wrong tenant/facility/installation/camera/credential state, replay, expiry,
concurrent duplicate, unsafe result, and unverified snapshot attempts fail
safely; and no operation response or persisted row contains a secret, URL,
frame, or continuous-video reference.

**Completion note (2026-08-23):** Added the forward-only `p2_005_001`
migration and `CameraSetupOperationService` with a finite, per-camera ledger
for `source_test` and `setup_snapshot`. Requests bind the current paired
installation, exact camera scope, active credential revision, and requesting
Site Administrator; identical opaque operation IDs replay safely and a partial
unique index serializes pending work. The human API can create, read, and
cancel deferred requests only. It neither connects to a source nor accepts an
edge result. A later P2-014 authenticated edge path will use the internal
receipt transaction. Snapshot success accepts a verified existing
`SETUP_SNAPSHOT` evidence identity only. Local Docker/PostgreSQL tests cover
scope/authority, expiry, fresh source-test and verified-evidence gates,
idempotency, audit, and secret/media redaction.

#### P2-006 — Add immutable camera location profiles and zone validation

**Depends on:** P2-004, P2-005
**Commit:** feat: add immutable camera location profiles
**References:** FR-003–FR-008, FR-032–FR-034; Phase 2 plan Sections 6–7

Add the cloud migration, repository, server authorization, API contract use,
and append-only audit behavior for camera-specific immutable location profiles.
A profile references one facility-scoped camera and one verified setup snapshot
and source-test frame specification. It stores the exact dimensions and a
canonical semantic/hash identity for named zones and W-SAF-004-compatible
configuration facts.

Validate geometry server-side: finite coordinates, minimum valid polygon shape,
non-self-intersection, in-frame bounds, non-degenerate area, unique normalized
zone names, scope, and exact source-test/snapshot provenance. A new profile is a
new immutable version. Resolution changes never silently rescale an old zone:
they require a new source test, setup snapshot, and profile. The ticket exposes
only server-authorized operations; P2-020 owns drawing interaction.

**Acceptance:** Valid profiles are immutable and canonically identified;
cross-tenant/facility/camera/snapshot substitution, invalid polygons, stale
source observations, mutable-update attempts, and wrong-frame dimensions fail
safely and audibly; prior profiles remain historically readable under scope;
and cloud migration/recovery tests prove no partial profile becomes selectable.

**Completion note (2026-08-23):** Added the forward-only `p2_006_001`
migration, immutable `CameraLocationProfileService`, safe live contract
content, Site Administrator authorization, and human create/list/historical
read API.  Profile creation locks the exact camera, requires the still-fresh
successful P2-005 source-test result and its verified same-camera setup
snapshot, stores the exact frame space and canonical semantic digest, and
reuses Phase 0 polygon validation for finite, non-self-intersecting,
non-degenerate in-frame geometry.  No profile update/delete route exists;
revisions preserve the stable profile identity, advance atomically, and are
audited.  Docker/PostgreSQL coverage proves provenance, scope, freshness,
geometry, immutability, concurrency, historical reads, migration compatibility,
and secret/media absence.

#### P2-007 — Publish confirmed immutable live-shadow configurations

**Depends on:** P2-004, P2-006
**Commit:** feat: publish confirmed live shadow configurations
**References:** HD2-003–HD2-004; FR-032–FR-034, FR-040–FR-042; P1-023–P1-025

Extend the existing configuration publication boundary with a compatible
live-shadow form. A scoped Site Administrator prepares a validated semantic
configuration for one paired installation and one camera only after a current
credential, verified frame-space/profile, supported capability, and W-SAF-004
inputs resolve. The server renders the plain-language W-SAF-004 preview and
records a separate explicit confirmation action, actor, time, scope, and exact
semantic digest before it permits a SHADOW request.

Publish immutable bundle history with canonical digest, monotonic version,
capability range, confirmation reference, desired SHADOW or PAUSED state, and
safe validation/rejection statuses. Start and pause create auditable desired
state changes that the edge must poll and acknowledge; neither is an inbound
browser command. A semantic change invalidates the old confirmation. A pure
control transition may reference the same confirmation only when the confirmed
semantic identity is exact and still valid.

Any operating detection/event threshold exposed by this phase is part of the
versioned semantic configuration, never a side effect of the local overlay. A
threshold change therefore invalidates the prior confirmation and requires the
same explicit confirmation path as another semantic change. This ticket adds no
automatic calibration, probability claim, training, or fine-tuning path.

Retain the P1 rollback model without rewriting history. A prior live bundle may
not be revived if credential status, pairing, capability, frame space/profile,
confirmation, or safety policy is no longer valid. Keep all P1 NON_LIVE
publication/application behavior unchanged.

**Acceptance:** Only an authorized, explicit, exactly bound confirmation can
lead to a publishable SHADOW request; start/pause/confirmation/configuration
produce distinct audit actions; exact retries converge; non-live compatibility,
wrong scope, revoked credential, stale profile, unsupported capability, and
confirmation mismatch fail closed; and no bundle/response/audit exposes a
credential or source address.

**Completion note (2026-08-24):** Added the forward-only `p2_007_001`
migration and a separate `LiveShadowConfigurationService` ledger so P1
`NON_LIVE` publication/polling remains unchanged.  A Site Administrator can
preview and separately confirm one exact safe semantic configuration; the
server records the confirmation actor/time/scope/digest and only then permits
an immutable initial `PAUSED` bundle plus separately audited desired `START`
and `PAUSE` transitions.  The service locks each paired installation, advances
monotonic history, preserves exact retry convergence, rejects conflicting
operation identities, current credential/profile/frame substitution, and stale
profile revisions, and exposes no source or secret fields.  The fixed live
compatibility declaration is persisted now; P2-015 owns comparison against a
live authenticated edge capability report before application.  Docker coverage
proves the confirmation/history/audit/retry/fail-closed/API behavior, and the
complete P1 Docker failure gate remains green.

#### P2-008 — Project bounded camera operation and coverage state in cloud

**Depends on:** P2-004, P2-007
**Commit:** feat: project camera operation and coverage state
**References:** HD2-003, HD2-005; FR-085a, FR-085c, FR-110–FR-114;
NFR-012–NFR-014; P1-033–P1-035

Add cloud persistence and scoped read models for current camera operational
state, requested-versus-acknowledged live control state, active stream session,
configuration/profile identity, material failure/recovery facts, and explicit
coverage gaps. Reuse authenticated edge transport and current-state projection
patterns. Persist meaningful transitions and gap start/end/reason, not an
unbounded per-frame or routine-heartbeat history.

The projection must distinguish a missing agent observation from a camera source
failure, configuration block, credential/source-authentication failure, decode
failure, resolution mismatch, explicit pause, and ordinary recovered monitoring.
It must derive staleness server-side and make a disconnected camera visible
within the NFR-012 five-minute limit without allowing the edge to claim its own
customer-facing health label.

**Acceptance:** Idempotent/out-of-order reports cannot move the current state
or last-observed fact backward; one gap has coherent start/end/session
provenance; agent and camera failures remain distinguishable; scoped reads and
audits are correct; no frames, URLs, secrets, or high-cardinality telemetry are
stored; and migration/failure tests cover crash/replay/stale behavior.

**Completion note (2026-08-24):** Added the forward-only `p2_008_001`
migration and separate camera-operation projection tables for one current row,
material transitions, and explicit coverage gaps. The trusted internal service
binds every report to the paired installation, camera, and currently selected
P2-007 configuration/profile; it converges exact retries, ignores out-of-order
facts, derives freshness on the server, and stores no media, source URL,
credential, or heartbeat history. Scoped human `GET` reads are audited; no
agent/browser write route exists. P2-016 remains the owner of authenticated
edge report delivery and P2-021 remains the owner of UI display. Docker tests
cover monotonicity, stale/offline state, gaps, audit, API safety, and migration
metadata parity.

### Edge live-execution lane

#### P2-009 — Add durable edge live-run, session, operation, and gap state

**Depends on:** P2-004
**Commit:** feat: persist Phase 2 live edge state
**References:** Phase 2 plan Sections 6 and 10; P1-012–P1-016 and P1-024–P1-025

Extend the existing EdgeOperationalStore through forward-only migrations for
live configuration application facts, processing runs, stream sessions,
coverage gaps, setup-operation receipts, safe operational status, and the
minimal recovery coordinates needed by the existing durable outbox. Reuse
existing opaque identities and transaction/recovery conventions. Do not create
a parallel Phase 0 ReviewStore, a second outbox, or a local secrets table.

Define recoverable local states so restart can distinguish a prior explicit
pause from a recoverable SHADOW request, an incomplete setup operation, an
unclosed source session, and a blocked configuration. A crash cannot resurrect
tracking/VPD state or mark unobserved time as observed. Persist only safe
identifiers/facts; credentials remain in the protected secret store and preview
frames stay out of persistence.

**Acceptance:** Fresh install, P1-to-P2 upgrade, crash at every transaction
boundary, restart, corrupt/incomplete live rows, duplicate operation receipt,
explicit pause, and old-store compatibility tests converge to a safe durable
state; no migration stores a secret/frame; and existing P1 local-store/outbox
tests pass unchanged.

**Completion note (2026-08-24):** Added the forward-only
`012_edge_live_state` migration and a strict `LiveEdgeState` transaction
boundary for immutable live-configuration application facts, pre-frame live
runs, valid-frame stream sessions, explicit coverage gaps, setup receipts, and
bounded runtime state. It preserves the Phase 1 recorded/evidence run and
outbox contracts, rejects opaque-ID substitution, accepts setup results only as
strict safe P2-004 models, and recovers an interrupted process into an open
gap/new-session-required state while preserving an explicit pause. Synthetic
fault, upgrade, malformed-row, duplicate, secret-canary, and Phase 1 edge
regression tests cover the durable boundary. No source, RTSP value, credential,
frame, browser endpoint, or cloud delivery path was added.

#### P2-010 — Implement protected RTSP source admission and bounded source test

**Depends on:** P2-004, P2-009
**Commit:** feat: add protected live source boundary
**References:** HD2-001; Phase 2 plan Sections 5–6 and 8; P2-001

Implement the narrow live-source boundary behind an injectable interface. It
receives a current credential only from the paired edge protected-secret path
and constructs any connection value only in process memory. It enforces the
approved RTSP-over-TCP/H.264/video-only compatibility envelope, bounded open and
decode timeouts, private-LAN network admission, redacted errors, and cooperative
close. Do not shell out with a credential-bearing command line or expose a
generic fetch/URL-proxy interface.

The admission design must validate and pin the connection target according to a
documented private-network policy, reject unsupported schemes/hosts/address
classes and DNS/re-resolution surprises, and never follow arbitrary redirects
or use camera discovery. It returns only safe facts. A bounded source test
opens, samples only the allowed amount needed to establish safe dimensions and
cadence facts, then closes; it neither starts monitoring nor records video.

The existing RtspFrameSource can be studied or adapted only after it meets this
contract. It is not grandfathered as a live implementation. Automated tests use
fake sources/resolvers/decoders and synthetic canaries only; this ticket opens
no real source.

**Completion note (2026-08-24):** Added the edge-only protected live-source
boundary and its documented private-LAN admission policy. It reuses the Phase 1
Keychain/local credential metadata path, pins eligible RFC1918/ULA resolution,
rejects changed DNS answers and peer substitution before/after connector open,
requires RTSP-over-TCP/H.264 with zero subscribed audio through an injectable
connector, bounds a
twelve-frame source test, maps adapter failures to P2-004 safe diagnostics,
and always attempts close. It creates no source persistence, listener, proxy,
browser path, camera discovery, real connector, or real source test. Synthetic
resolver/connector tests cover malformed endpoint, address/DNS substitution,
credential/current-scope checks, codec/subscribed-audio, timeout/close, decoder/auth
errors, exact facts, and secret canary redaction.

**Acceptance:** Tests prove private-LAN admission, RTSP-over-TCP/video-only
selection, timeout/close, malformed URI, DNS/address substitution, source
authentication, unsupported codec, decoder error, redaction, and exact bounded
source-test behavior; credential/URL canaries appear in no output channel; and
no browser/cloud listener, ONVIF path, or continuous recording is introduced.

#### P2-011 — Run one continuous live-shadow adapter under EdgeSupervisor

**Depends on:** P2-009, P2-010
**Commit:** feat: run continuous live shadow adapter
**References:** HD2-003, HD2-005; Phase 2 plan Sections 5–6 and 10;
P1-013, P1-016, P1-018

Implement one supervisor-hosted continuous execution adapter using the existing
MPS-only host admission, detector, tracker, VPD evaluator, evidence-ring
boundary, bounded queues, lifecycle, and shutdown controls. It must make a
processing run at adapter start and a new stream session only after valid frames
resume. It records trusted occurrence timing plus monotonic processing timing.
It must bind occurrence-time admission to the existing clock-health facts: an
unacceptable offset or wall-clock jump enters a documented, visible no-event
safe state until trustworthy time is restored, while monotonic timing preserves
ordering without inventing a trusted occurrence instant.

Implement the approved state machine: an explicit acknowledged SHADOW request
is necessary for monitoring; source loss/staleness/reconnect/restart,
credential/configuration change, and resolution change end the old session,
open a coverage gap, flush only honest available evidence, reset tracker/VPD
state, and prevent inference during the gap. Resolution mismatch blocks rather
than scaling zones. Reconnect is bounded; CPU fallback, busy spinning, and
invented observed coverage are forbidden.

This ticket provides safe execution callbacks for later evidence/status/control
integration. It uses fake frames/source failures in automated tests and does not
connect to an actual camera.

**Acceptance:** Deterministic fake-source tests prove one uninterrupted
connection has one session, boundaries reset tracking/evaluation, stale frames
and reconnect exhaustion are visible, resolution changes block safely, bounded
queues preserve pipeline liveness, MPS admission never falls back to CPU, and
shutdown/restart or a clock-offset/backward/forward-jump condition cannot emit
an event with an untrustworthy or gap-spanning occurrence time.

**Completion note (2026-08-24):** Added the supervisor-hosted continuous
live-shadow adapter and its secret-free fake source seam. It reuses P2-009
durable processing run/session/gap state, P1 supervisor lifecycle, MPS-only
host admission, tracker/evaluator reset contracts, and the evidence-ring seam;
it provides no real connector, endpoint, browser/cloud path, or CPU fallback.
Fresh configured-size frames open a session; loss, staleness, shutdown,
resolution/configuration boundary, reconnect exhaustion, and unsafe time have
explicit safe behavior. Synthetic tests prove all stated boundaries, including
configuration change during detector work and forward/backward clock jumps.

#### P2-012 — Finalize live event evidence atomically through the existing outbox

**Depends on:** P2-009, P2-011
**Commit:** feat: finalize live event evidence safely
**References:** HD2-002–HD2-003; P1-015 and P1-029–P1-032; Phase 2 plan
Sections 6.2 and 8

Adapt post-gap-safe live candidate events into the existing event, evidence
capture, immutable manifest, and durable outbox path. Preserve exact camera,
processing-run, stream-session, configuration, confirmation, profile,
procedure, model/pipeline, occurrence, and evidence provenance. Event state and
the existing outbox operations commit atomically before any cloud attempt.

Use only approved triggered event-clip artifact types and bounds. Evidence
finalization must behave honestly when a gap, shutdown, low disk, encoder
failure, database fault, or insufficient buffered frames occurs: it may record
the available valid result/status or block safely, but cannot manufacture
coverage, silently merge sessions, or upload continuous frames. Reuse the
existing disk-reserve and retry/quarantine semantics instead of making a live
delivery path. The existing fixed 30-day evidence-object and 12-month metadata
retention rules apply unchanged.

**Acceptance:** Controlled event, gap-at-boundary, encoder fault, disk reserve,
database interruption, crash/restart, duplicate callback, and unverified
artifact tests result in either one durable, correctly attributed local effect
or a visible safe block/quarantine; raw continuous frames never enter the
outbox; and existing Phase 0/P1 evidence/outbox tests remain intact.

**Completion note (2026-08-24):** Added the forward-only live evidence
finalization journal, triggered annotated-MP4 adapter, exact immutable local
provenance/outbox record, and safe staging/recovery/quarantine behavior. P2-011
now passes only a process-local candidate observation to this boundary; its
ring never reaches persistence or the outbox. Synthetic tests cover the stated
success and fault cases, while P2-017 remains responsible for compatible cloud
delivery.

#### P2-013 — Add the opt-in local-only developer inference overlay

**Depends on:** P2-001, P2-011
**Commit:** feat: add local inference development overlay
**References:** HD2-002A; Phase 2 plan Section 6.4

Add the approved local graphical overlay as an isolated development-host adapter
after inference/tracking results exist. Reuse existing rendering primitives where
they fit. It may render the current post-inference frame with detection/tracker
boxes, labels, model confidence, and relevant zone context.

The overlay is default-off and enabled only by an explicit local development
setting. It is a process-local desktop window with a bounded best-effort handoff
queue. It may drop preview work when disabled, slow, failed, or closed; it must
not change frame ordering, VPD outcome, evidence capture, coverage state,
shutdown, memory/disk persistence, control-plane traffic, or final acceptance
mode. It opens no listener/socket and does not render/log source URLs or
credentials.

**Acceptance:** Tests prove default-off behavior, explicit local enablement,
bounded/drop-first handoff, non-blocking pipeline behavior, clean close,
absence of network/API/cloud/configuration/health/outbox/persistence effects,
and absence of frames/credentials in logs. The normal and final-acceptance
runtime paths run with no overlay dependency.

**Completion note (2026-08-24):** Added the strict host-local opt-in overlay
adapter, a bounded background desktop handoff, and an in-memory renderer for
zone/detection/tracker/class/confidence context. P2-011 retains no overlay by
default and treats it as a post-inference non-authoritative sink; disabled,
slow, failed, or closed preview work is dropped without changing the pipeline.
The adapter exposes no network, cloud, browser, source, credential,
persistence, logging, or evidence/outbox boundary.

## 8. Integration Spine Wave C — outbound control, recovery, status, delivery, and review

These tickets join the separately tested cloud and edge foundations without
introducing an inbound browser-to-edge control path.

### P2-014 — Execute source-test and setup-snapshot operations through outbound edge polling

**Depends on:** P2-005, P2-009, P2-010, P2-012
**Commit:** feat: execute bounded camera setup operations
**References:** HD2-001–HD2-002; Phase 2 plan Section 7.2; P1-021,
P1-027, P1-029–P1-032

Connect the cloud setup-operation ledger to authenticated outbound edge polling.
The edge may select only its own current, scoped, idempotent operation; it never
accepts an inbound browser command. It obtains the current protected credential,
runs the bounded source test, durably records/reports the safe result, and
handles response loss without reopening an operation indefinitely.

Setup operations are serialized per camera and are exclusive with live
monitoring. The edge must reject or safely defer a source test/snapshot when the
camera is monitoring rather than opening a second source connection. An
administrator first pauses monitoring through the normal desired-state path;
that resulting boundary is visible as a gap before a fresh setup operation can
run. Cloud state is advisory for this check—the edge's current durable state is
authoritative.

Before execution and before finalization, the edge rechecks the operation's
exact credential/configuration/profile preconditions under the same durable
per-camera serialization. A configuration or credential replacement invalidates
an in-flight setup operation safely rather than allowing it to produce a result
for a different camera state.

For an authorized snapshot operation only, capture one bounded image after a
valid source test and route it through the existing metadata-first setup-snapshot
manifest, exact-object authorization, verification, retention, and playback
grant path. The operation result is complete only after the verified evidence
reference is available or a safe terminal failure is recorded. It must never
become a periodic preview, stream relay, or download API.

**Acceptance:** End-to-end fake-source tests cover poll loss, response loss,
retry, crash/restart, duplicate operation, credential rotation/revocation,
scope substitution, invalid/stale source test, concurrent monitoring/setup
request, configuration/credential replacement race, snapshot encoder/object
failure, and exactly-once visible outcome; a snapshot has verified bounded
provenance; no direct edge command, URL, credential, raw frame, or continuous
upload exists.

**Completion note (2026-08-24):** Added the authenticated installation-scoped
poll/result contracts and a narrow outbound edge executor. It persists a local
receipt before reporting, so a lost report replays the exact safe receipt
without reopening the source. It rejects a setup operation while monitoring,
rechecks snapshot credential currentness, and maps capture/delivery failures to
safe terminal state. Tests cover cloud/edge scope substitution, empty work,
monitoring exclusion, expiry, capture failure, and response-loss recovery; no
browser-to-edge route, generic command, URL, credential, raw frame, or
continuous upload was added.

### P2-015 — Apply live configurations and enforce start/pause/recovery policy

**Depends on:** P2-007, P2-009, P2-011
**Commit:** feat: apply live shadow control safely
**References:** HD2-003–HD2-004; Phase 2 plan Sections 6–7 and 10;
P1-024–P1-025 and P1-027–P1-028

Extend the existing configuration poll/apply/acknowledgement path to stage,
validate, and atomically apply compatible live-shadow bundles. Validate exact
scope, capability/schema, confirmation identity, profile/frame dimensions,
credential current/revoked state, MPS host admission, local disk/durability
reserve, and safe source conditions before monitoring can begin. A rejected
bundle leaves a complete prior safe state or a visible blocked state; it cannot
partially start a camera.

An explicit Site Administrator SHADOW request becomes monitoring only after the
edge acknowledges the exact bundle. An explicit PAUSED request stops observation
safely and may never auto-resume. After restart or bounded source reconnect,
automatic monitoring resume is allowed only while the last acknowledged bundle
still requests SHADOW and every pairing, trust, credential, confirmation,
configuration, profile/frame, host, and safety check passes. Every start,
pause, block, recovery, and acknowledgement retains its correct separate
authority/provenance.

**Acceptance:** Current/previous bundle, crash-during-apply, retry/lost
acknowledgement, incompatible capability, revoked/rotated credential, stale
confirmation, profile mismatch, disk/MPS failure, explicit pause, restart, and
bounded reconnect tests preserve the approved requested-versus-acknowledged
state and never start a source before safe acknowledgement. P1 NON_LIVE apply
and rollback behavior remains unchanged.

**Completion note (2026-08-24):** Added the separate authenticated
`live-shadow.configuration-poll` bridge; it reads only P2-007's selected
immutable live ledger and leaves Phase 1 `NON_LIVE` polling untouched. The edge
durably stores the exact canonical, secret-free bundle before acknowledgement,
checks live capability, protected credential currentness, disk reserve, and MPS
admission, and records only a bounded block on failure. A blocked bundle is
redelivered after recovery; an explicit pause is never restart-admitted. The
P2-011 adapter can be prepared only from an exact acknowledged `SHADOW` bundle.
The P2-003 Make target now requires its run ID, so cloud coverage cannot silently
skip. Docker cloud and synthetic recovery/control tests pass; no real source,
browser-to-edge command, AWS deployment, or live-camera connection was added.

### P2-016 — Report camera state and coverage gaps through the existing control plane

**Depends on:** P2-008, P2-011, P2-015
**Commit:** feat: report live camera coverage state
**References:** HD2-003, HD2-005; NFR-012–NFR-014; P1-021 and P1-033–P1-035

Wire the live adapter's durable material state into the existing authenticated
outbound observation/control channel. Report only bounded secret-free camera
facts: requested/acknowledged state, stream-session identity, last observable
frame/processing fact, active configuration/profile identity, safe blocker or
recovery reason, clock-safety condition, and coverage-gap transitions. Reuse current-state cadence and
material-change patterns; do not emit per-frame telemetry or use an unbounded
new topic/history.

Cloud projection must retain the P2-008 distinction between agent health and
camera health. A source outage becomes visible within five minutes even when the
edge stays paired. Repeated, delayed, or out-of-order messages must converge
without closing/reopening a gap incorrectly or making stale information appear
current.

**Acceptance:** Local-to-cloud integration tests cover current state, material
change, source loss, stale observation, reconnect, restart, pause, config block,
credential failure, out-of-order/replay, cloud outage/retry, and five-minute
visibility derivation. Payload/log/metric scans prove no credential, URL, frame,
or high-cardinality unbounded frame telemetry is emitted.

### P2-017 — Deliver live events and evidence through the existing exact-sync path

**Depends on:** P2-012, P2-015
**Commit:** feat: synchronize live evidence exactly
**References:** HD2-002–HD2-003; P1-029–P1-032; Phase 2 plan Sections 6.2 and
10

Connect live event finalization to the existing authenticated metadata ingest,
manifest authorization, exact-object delivery, completion verification, and
edge outbox reconciliation path. The integration must preserve one durable
effect for one event/evidence identity and carry the exact live provenance
defined by P2-004. Do not create a parallel live uploader or alter the object
types, the fixed 30-day evidence-object retention, or the fixed 12-month
metadata retention policy.

Exercise cloud/object outage, ambiguous PUT response, partial object, manifest
conflict, restart, duplicate event callback, evidence-before-event ordering, and
credential/configuration revocation. Monitoring may continue only while the
existing durable store and disk/evidence safety conditions permit it; otherwise
it blocks visibly. No retry can transform a failed event into a continuous-video
transfer or silently merge evidence from distinct stream sessions.

**Acceptance:** Docker/emulator integration tests prove one exact cloud event
and verified artifact under retry/restart ambiguity, correct live provenance,
safe quarantine for invalid work, and no duplicate/orphan reviewable object.
Continuous-video, preview, secret, and URL negative tests pass without changing
the established P1 sync assertions.

**Completion note (2026-08-24):** Added the durable compatibility materializer
inside the existing edge dispatcher. A verified P2-012 finalization is expanded
atomically into the established event-lifecycle and evidence-manifest lanes;
the existing manifest authorization, object reconciliation, completion, retry,
and quarantine logic remains the only transport path. A forward-only local
link records the one-to-one journal handoff, while cloud retains the exact live
configuration, session, semantic-confirmation, procedure/profile, model, and
candidate provenance in an immutable companion row without changing fixed
object or metadata retention. Synthetic and Docker/PostgreSQL coverage prove
restart/duplicate convergence, tampered-artifact quarantine, P1 dispatcher
ordering, cloud idempotency, and provenance redaction.

### P2-018 — Add scoped cloud review labels and minimal one-camera reporting

**Depends on:** P2-008, P2-017
**Commit:** feat: add live review and scoped reporting
**References:** HD2-004; FR-048–FR-053, FR-074–FR-081; Phase 2 plan Section 7.3

Add the cloud migration, authorized service/API contracts, server-side read
models, and audit records for Phase 2 event review and a minimal scoped report.
The review queue returns only finalized candidate events inside the caller's
tenant/facility/camera scope with verified evidence availability and complete
configuration/session provenance. Playback remains the existing audited exact
version-specific grant; the service never returns a bucket key, broad URL, or
raw stream.

Preserve the Phase 0 two-step label: CORRECT or INCORRECT, then exactly one
applicable cause for INCORRECT and an optional bounded note. A review is an
append-only human judgement; it cannot rewrite the original event, evidence,
configuration, or coverage history. The report is bounded to the one
camera/procedure/scope and explicitly shows reviewed/unreviewed count,
candidate/evidence state, and coverage gaps. It makes no model-accuracy,
activation, capacity, or compliance claim.

Review notes are bounded plain text and must be rendered/returned through the
same safe text handling as other human input. They cannot become markup,
script, a URL-bearing playback control, or another path to alter original
provenance.

**Acceptance:** Scope/role/disabled-user denial, event/evidence substitution,
missing or unverified evidence, two-step label transition, idempotent submit,
concurrent review, append-only history, unsafe-note rendering, grant/audit
behavior, report denominator, gap inclusion, and no-claim wording tests pass;
old events remain immutable; and no secret/URL/frame is exposed.

**Completion note (2026-08-24):** Added one immutable review result per live
event, using the existing authorization, audit, verified-evidence, retention,
and exact version-specific playback-grant boundaries. The scoped queue joins
only P2-017 provenance with verified retained evidence; the report retains a
truthful denominator for awaiting, verified, and failed evidence plus P2-016
coverage gaps. Review retries converge through a caller operation identity,
while conflicting or unsafe plain-text input is rejected without changing
event/evidence/configuration history. The established OpenAPI artifact and
generated client expose only bounded server-authorized review/report actions.

## 9. UI Convergence Wave D — bounded human workflows

The web tickets extend the existing static administration UI and generated human
API client. Before coding, implementers must read the repository web guidance
and inspect the existing setup/operations components and client generation. They
must not create a second API client, embed source credentials, or add browser
video state.

### P2-019 — Add bounded camera source-test and setup-snapshot UI

**Depends on:** P2-014
**Commit:** feat: add camera setup operation UI
**References:** HD2-001–HD2-002; Phase 2 plan Section 7.2; P1-036–P1-037

Extend the existing facility-scoped camera setup workflow so a Site
Administrator can select a paired installation and registered camera, request a
bounded source test, observe only safe result/progress states, and explicitly
request one setup snapshot after a successful test. Use the generated client
against server-authorized operation endpoints and polling/status semantics.

Render a verified snapshot only through the existing short-lived audited
playback-grant path. Clearly distinguish pending, expired, rejected, blocked,
failed, and verified states. Do not provide a live preview, stream URL, source
test credentials, manual raw JSON input, browser camera connection, or direct
edge command.

**Acceptance:** Browser/API tests prove scope-derived access, accessible
operation status/error handling, retry-safe UI behavior, verified-snapshot-only
rendering, no credential/source address/browser stream state, and generated
client/OpenAPI synchronization. Existing pairing/credential UI tests remain
unchanged.

**Completion note (2026-08-24):** Extended the existing static administration
console and generated human API client with an in-memory, retry-safe source-test
and setup-snapshot workflow. The browser submits generated opaque operation IDs,
polls only scoped server receipts, shows bounded safe facts/diagnostics, and can
request a snapshot only after a successful source-test receipt. It holds a
snapshot grant only in the current page, removes it at expiry, and renders only
a successful snapshot through the existing audited, exact-version P1 playback
service. The API composes the established setup-operation ledger with that P1
grant service; it introduces no source connection, credentials, raw JSON input,
camera URL, continuous media, or browser-to-edge command path. Added Docker API
coverage for verified snapshot, installation/camera substitution, disabled user,
and audit behavior, plus static-browser contract coverage.

### P2-020 — Add zone/profile, W-SAF-004 confirmation, and configuration UI

**Depends on:** P2-006, P2-007, P2-019
**Commit:** feat: configure confirmed live shadow monitoring
**References:** HD2-003–HD2-004; FR-003–FR-008, FR-032–FR-034;
Phase 2 plan Section 7

Extend the setup UI from a verified snapshot to an accessible named-zone drawing
and validation workflow. The browser may collect geometry for the selected
image/frame dimensions, but server validation remains authoritative. It must
show the immutable profile/version and prevent silent reuse after a changed
frame space.

Expose the exact W-SAF-004 plain-language preview, then require a separate
explicit Site Administrator confirmation action before a SHADOW configuration
can be requested. Keep profile save, procedure confirmation, configuration
publication, start, and pause visibly separate actions. Show safe validation,
capability, credential, profile, and confirmation failures; do not expose
configuration internals, RTSP secrets, or a camera stream.

**Acceptance:** Browser tests cover polygon input errors, snapshot/profile
provenance, server-validation feedback, frame mismatch, explicit confirmation,
confirmed versus unconfirmed configuration publication, scope/role denial,
accessible keyboard/error states, and generated-client drift. A UI action cannot
substitute for a separate audit-required confirmation or direct edge command.

**Completion note (2026-08-24):** Extended the existing static administration
console and generated human API client with the P2-006 immutable-profile and
P2-007 live-shadow workflow; no parallel profile, configuration, policy, or
control service was added. A Site Administrator can begin a draft only from a
verified in-memory setup snapshot, collect named polygon points through a
pointer overlay or labelled coordinate fields, and submit the exact source-test
and snapshot provenance to the existing authoritative server validator. The UI
lists immutable revisions and visibly blocks reuse when a newer successful
source test has a different frame space.

For one paired installation with an active credential, the UI derives the fixed
W-SAF-004 semantic configuration from the selected immutable profile and shows
the existing server-rendered preview. Confirmation and PAUSED publication stay
separate explicit actions; this ticket adds no Start/Pause control, direct edge
command, browser video, source value, secret, free-form policy/threshold input,
or configuration internals. The deterministic OpenAPI/client now includes the
already-existing profile and configuration routes. Static browser coverage
checks accessible geometry controls, separate preview/confirmation/publication
paths, frame-change protection, generated client use, and absence of live video
or control usage.

### P2-021 — Add truthful live operations and coverage UI

**Depends on:** P2-015, P2-016, P2-020
**Commit:** feat: add live camera operations UI
**References:** HD2-003–HD2-005; FR-085a, FR-085c, FR-110–FR-114;
NFR-012–NFR-014; P1-038

Extend the existing operations views with one-camera live state. Show
configuration/profile/confirmation provenance, requested versus edge-
acknowledged SHADOW or PAUSED state, stream session, camera/agent state,
safe blocker/recovery reason, and explicit coverage gaps. Start and pause issue
audited desired-state requests through the server; the browser neither commands
the edge directly nor presents a request as monitoring before edge
acknowledgement.

Preserve existing non-live configuration, health, audit, rollback, and
revocation views. Do not add a browser live-view or local-overlay control. The
UI must make an unobserved interval legible and never display it as normal
coverage.

**Acceptance:** Browser/API tests prove requested/acknowledged distinction,
separate start/pause audits, paused-no-auto-resume display, source/agent/config/
credential/clock-safety failure distinctions, stale/gap visibility, scope/role denial,
accessible safe errors, no direct-edge/network-video path, and no regression to
P1 operations behavior.

**Completion note (2026-08-24):** Extended the existing static administration
console and generated human client with the P2-008 current-operation and
coverage-gap reads plus the existing P2-007 audited control request. The UI
shows selected configuration/profile provenance, requested versus edge-
acknowledged state, observed state, session, freshness, bounded safe failures,
clock safety, and explicit open/historical gaps. Start and pause retain their
opaque operation IDs for retry and do not claim monitoring before a current
edge acknowledgement. The pre-existing operation response now exposes its
persisted clock-safety fact; no parallel browser state model, edge route, or
video path was added.

### P2-022 — Add evidence review queue and minimal scoped report UI

**Depends on:** P2-018, P2-019
**Commit:** feat: add Phase 2 review and report UI
**References:** HD2-002, HD2-004; Phase 2 plan Section 7.3

Add the scoped Phase 2 review queue, verified evidence playback surface,
two-step review label flow, append-only result history, and one-camera report to
the static administration UI. Reuse the current authentication/session,
generated client, and exact playback-grant handling. Display event evidence
state, immutable provenance, and coverage-gap context alongside the review
without implying a model-performance conclusion.

The UI may display only verified event evidence and explicit setup snapshots.
It must never request or render continuous video, a live camera, source data,
or a local developer overlay. It cannot alter original events/configuration or
hide unreviewed/gap denominators.

**Acceptance:** Browser tests cover scope isolation, expired/revoked playback
grant handling, verified-evidence-only exact event playback,
correct/incorrect/cause/note flow, immutable original event, report
counts/gaps/unreviewed visibility, accessible failure states, safe plain-text
note rendering, generated-client drift, and absence of a live camera, browser
source data, or secret state.

**Completion note (2026-08-24):** Extended the existing static administration
console and generated human client with the P2-018 scoped queue, report, submit,
and exact playback-grant operations. Added the narrow P2-018 immutable
review-history read so completed results survive a browser refresh; it reuses
the established store, audit executor, review table, and `live-event-review.read`
action, with no migration or parallel review model. The console derives scopes
from the existing confirmed live-shadow configuration, shows report denominators
and gaps without a performance claim, filters rendering to `VERIFIED` evidence,
and permits one user-requested, non-autoplay exact event clip only after a
short-lived grant that has no required headers. Playback grants remain page-memory
only and are cleared on expiry, failure, selection change, and sign-out. Review
notes are bounded plain text and original events/configurations remain immutable.

## 10. Serial Verification and Live-Exercise Gate E

No real AWS deployment begins until the local failure, security, and synthetic
vertical-slice gates pass. No real RTSP source opens until P2-028. The optional
local overlay is disabled during final acceptance.

### P2-023 — Run Phase 2 cross-component failure and compatibility verification

**Depends on:** P2-005–P2-022
**Commit:** test: verify Phase 2 failure boundaries
**References:** Phase 2 plan Sections 10–12; P2-001 verification matrix;
P1-040

Build the required Phase 2 failure/compatibility gate and its safe test report.
It must run against a fresh P2 local environment and include all relevant
contract, cloud, edge, shared, web, infrastructure, P1, and Phase 0 regression
subsets. Add the phase2 failure command(s) so a missing run identity or Docker
dependency fails loudly rather than silently skipping durable cloud tests.

Exercise migration from a supported P1 state, legacy NON_LIVE behavior, current
and next live contract compatibility, configuration apply/rollback/crash,
confirmation/profile/frame mismatch, source test/snapshot operation ambiguity,
source loss/stale frames/reconnect exhaustion, restart, resolution change,
credential rotation/revocation, disk/database/evidence fault, cloud/object
outage, exact delivery ambiguity, clock offset/wall-clock jump, fixed-retention
deletion/recovery, configuration/setup-operation races, coverage semantics,
review/report denominators, and browser requested-versus-acknowledged state.

**Acceptance:** Every documented failure has the required durable state and a
named test; P0/P1 assertions pass unchanged; no open critical/high
data-integrity or false-coverage defect remains; and the report demonstrates
that all local tests use fakes/emulators rather than a real camera or AWS.

**Completion note (2026-08-24):** Added `make test-phase2-failure`, which
requires independent, verified P2 `RUN_ID` and P1 `PHASE1_RUN_ID` values and
then composes the existing P2 suite, P1-040 durable gate, and Phase 0
regression runner. Added the safe named-test mapping at
`docs/architecture/PHASE_02_FAILURE_VERIFICATION.md`; it reports all required
failure/compatibility boundaries without duplicating their owned fixtures or
logic. The completed local execution used fresh Docker environments, fakes,
emulators, and the established recorded-video regression only—no real camera
or AWS account. Serial execution also exposed a macOS editable-package
visibility defect in existing test runners; they now repair that local Python
path before child processes, while the host runner explicitly passes only this
checkout's `src` directory to its own children. No product authority, media
flow, or existing P0/P1 assertion changed.

### P2-024 — Complete Phase 2 security, privacy, and negative-boundary verification

**Depends on:** P2-023
**Commit:** test: verify Phase 2 live security controls
**References:** P2-001; HD2-001–HD2-004; Phase 2 plan Section 8; P1-041

Run the complete P2-023 durable-boundary suite followed by fresh locked
dependency audits, repository/generated-artifact secret scans, CI-workflow
checks, and the Phase 2 adversarial matrix. Include source URL/credential
canaries in every newly implemented output channel; source admission and
DNS/address substitution tests; tenant/facility/installation/camera/event/
evidence/profile/operation substitution; replay/revocation; exact object/grant
constraints; source/snapshot bounds; overlay no-listener/no-persistence/no-
network checks; safe review-note handling; fixed-retention deletion/recovery;
and continuous-video negative tests.

Prove continuous raw stream bytes cannot enter object types, manifests, outbox
payloads, broker messages, database rows, logs, metrics, diagnostics, support
exports, browser bundles/state, report artifacts, or public routes. Record
findings and dispositions without placing canaries or sensitive values in
documentation.

**Acceptance:** No credential/URL canary appears in a tested output; no
continuous-video/live-browser path is present; scope/replay/revocation and
source-admission controls hold; fresh supply-chain/repository/generated/CI scans
pass; no critical/high security or privacy finding remains; and no existing
security test was weakened to achieve the result.

**Completion note (2026-08-25):** Added `make test-phase2-security`, which
requires fresh P2 and P1 run identities, re-runs the complete P2-023 durable
boundary, clears only stale generated JUnit XML, and then runs fresh dependency,
repository/generated-artifact, and CI scans. The gate adds the complete
eight-class synthetic canary taxonomy plus a fail-closed four-channel inventory
for fresh JUnit reports, static browser output, generated human API client, and
CDK synthesis. Focused source, evidence, overlay, review, browser, and fixture
tests retain ownership of their dynamic output paths and are re-run by P2-023.
Fresh isolated execution passed with no Critical/High security, privacy,
false-coverage, or data-integrity finding; the P1/P2 environments were cleaned.
No real source, AWS account, camera, account fact, credential, footage, or
canary value was used or retained.

### P2-025 — Pass the isolated local Phase 2 vertical-slice scenario

**Depends on:** P2-024
**Commit:** test: verify Phase 2 locally end to end
**References:** Phase 2 plan Section 12; P1-042

Create a safe local, synthetic, run-scoped vertical-slice scenario runner and
Make target. It composes the actual Phase 2 cloud/edge/UI integration using a
deterministic fake source, synthetic frames/canaries, local Docker/PostgreSQL/
AWS-emulator services, and the browser test boundary. It may not open RTSP,
require MPS hardware, use real AWS, or create an evidence file outside ignored
test paths.

The ordered scenario must prove setup source test, one verified synthetic setup
snapshot, immutable profile/zone, explicit W-SAF-004 confirmation, live bundle
publish/poll/apply/acknowledgement, requested SHADOW, one bounded candidate
event/evidence cloud effect, scoped review/report, source loss/reconnect gap and
reset, outage/ambiguous retry, credential/configuration safe block, and pause.
It also re-runs the appropriate Phase 0/P1 regression gates rather than
declaring P2 green in isolation.

**Acceptance:** The documented synthetic sequence completes without hand-edited
JSON or a developer pipeline script; every assertion maps to a stable
integration-grade test; all required P0/P1 regressions pass intact; generated
artifacts are ignored/scanned; and the result makes no claim about a real
camera, MPS performance, AWS deployment, or pilot readiness.

**Completion note (2026-08-25):** Added `make test-phase2-vertical-slice-scenario`
and `make test-phase2-e2e`. A follow-up independent review replaced the original
chain of sixteen independently seeded selectors with one composed cloud setup
polling/execution → profile/configuration polling/control → continuous edge
execution/evidence/outbox → cloud verification/review test and five explicitly
labeled source/recovery safety supplements. The browser and
infrastructure suites remain separate boundaries and are not described as part
of the in-process composition. The E2E gate re-runs the P1 durable failure
boundary, Phase 0 unit/fault assertions excluding only the real-MPS integration
marker, and a fresh generated-artifact scan. It opens no RTSP connection, uses
no camera or real AWS account, requires no MPS hardware, and retains no non-
ignored evidence artifact.

### P2-026 — Assemble the deployable controlled AWS environment

**Depends on:** P2-002, P2-025
**Commit:** feat: assemble Phase 2 AWS deployment
**References:** P2-002; Phase 1 TD-001–TD-007 and TD-012; Phase 2 plan Sections
3, 8, and 11

Turn the locally verified cloud domain, edge contracts, and static UI into one
reviewable development-only AWS composition before any real account deployment.
Add a repository/branch-scoped GitHub OIDC deployment identity and a bounded
local operator-assumption path, with no long-lived access key. Define the exact
tagged resource inventory and a permissions boundary so deployment cannot create
an unapproved NAT gateway, paid interface endpoint, public evidence path, or
unbounded cleanup authority.

Compose the approved private dual-stack/no-NAT network, zero-minimum-capacity
Aurora PostgreSQL writer, forward-only serialized migration runner, Lambda/API
application boundary, Cognito identity, IoT request/status boundary, Secrets
Manager credential boundary, private KMS/versioned evidence storage, bounded
observability, and private static administration delivery. Deployment inputs
that contain account/operator facts remain outside Git; application artifacts
are immutable and identified by the source commit.

Provide guarded package, synth, policy, deploy, verify, and teardown commands.
The commands must resolve exact stacks/resources before mutation, reject the
wrong account/region/environment, preserve the P2-002 cost thresholds, emit
only safe aggregate evidence, and never connect to RTSP or accept camera media.
Local tests must prove the role trust/policy, private network, zero-ACU/no-NAT
database posture, migration serialization, API/device/secret/object authority,
retention, tags, and teardown guards without requiring AWS credentials.

**Acceptance:** The repository can produce one immutable, complete development
deployment and exact resource inventory from a clean checkout; all local
failure/security/E2E and infrastructure policy gates pass; an independent
review finds no unapproved public, fixed-cost, destructive, secret, or media
path; deployment remains a separately authorized P2-027 operation; and no real
AWS resource is created by ordinary build/test commands.

**Completion note (2026-08-25):** Added separate asset-free deployment-bootstrap
and complete development templates; exact OIDC/signed-in-operator trust and permissions
boundary; private dual-stack/no-NAT data plane; zero-minimum Aurora writer;
serialized migrations; fully composed human, broker-authentication, isolated
credential, bootstrap, and evidence Lambdas; TLS 1.2 administration delivery;
the initial API Gateway mTLS credential composition; exact pinned ARM64/static
packaging; and account/region/confirmation-
guarded deploy, verify, and teardown tooling. Focused Python and infrastructure
tests, lint, typecheck, and local synthesis pass. The independent review removed
an implicit CDK bootstrap asset, corrected the S3 endpoint boundary, bounded all
runtime roles, isolated credential delivery from the public administration
Lambda, and made DNS/certificate/truststore inputs explicit. P2-028's first
real paired delivery later proved that AWS IoT-issued certificates are limited
to AWS IoT services and cannot supply API Gateway's independent client trust
chain. The corrected assembly now uses AWS IoT's 15-minute credential provider,
certificate-ID-scoped SigV4 routes, and the unchanged application pairing gate.
No AWS
resource, account identifier, endpoint, credential, or media was created or
committed. See [P2_026_DEPLOYABLE_AWS_ASSEMBLY.md](P2_026_DEPLOYABLE_AWS_ASSEMBLY.md).

### P2-027 — Deploy and verify the controlled AWS integration environment

**Depends on:** P2-026
**Commit:** test: verify Phase 2 AWS integration environment
**References:** P2-002; Phase 1 HD-001–HD-003 and TD-010; Phase 2 plan Sections
3, 8, and 11

Use the designated development AWS account only after its private control
checklist is complete and local gates are green. Synthesize and review the
approved CDK changes, apply forward migrations through the documented controlled
path, deploy only tagged development resources, and validate real AWS
integration for the existing private control/evidence architecture using
synthetic metadata/evidence canaries. Keep account-specific values and
credentials outside the repository.

Verify the intended IAM/IoT/API/Cognito/Secrets Manager/KMS/S3/CloudWatch
boundaries, configuration/control/status paths, exact bounded object verification,
retention posture, alarms/budget visibility, and deployer permissions. Test
teardown or safe resource cleanup according to P2-002 without destroying a
shared stateful environment outside its approved scope. Record a safe aggregate
deployment result and actual/forecast cost observation.

This ticket is deliberately cloud-only: it does not connect to RTSP, store
camera credentials, use customer footage, or claim live-camera performance.

**Acceptance:** The controlled account has a reproducible deploy/verify/cleanup
record; real cloud services enforce the intended least-privilege/private-object/
audit boundaries; synthetic integration effects are exact and scoped; no
unapproved fixed-cost resource or budget breach is introduced; and all local
security/failure gates remain green.

**Completion note (2026-08-26):** Deployed the immutable reviewed application
to the designated development account, ran the serialized migration, and
verified all 92 expected resources plus real IAM, IoT, API, Cognito, Secrets
Manager, KMS, S3, CloudWatch, DNS, certificate, synthetic mTLS rejection,
retention, budget, and private-database boundaries with synthetic canaries
only. That gate did not claim an AWS IoT-issued certificate could compose with
API Gateway mTLS; P2-028's first real credential delivery exposed and corrected
that provider-composition assumption. Independent review
corrected the camera-secret ARN scope and live IAM simulation confirmed the
result. All synthetic identities, certificates, and objects were removed; all
local regression gates remained green. The guarded teardown deleted the exact
temporary application stack and service records while preserving the domain,
hosted zone, issued certificate, and reusable deployment bootstrap. See
[P2_027_CONTROLLED_AWS_VERIFICATION.md](P2_027_CONTROLLED_AWS_VERIFICATION.md).

### P2-028 — Exercise the controlled iPhone lab stream on the MPS host

**Depends on:** P2-027
**Commit:** test: verify Phase 2 lab camera integration
**References:** HD2-001–HD2-005; Phase 2 plan Sections 3, 11, and 12
**Status:** Complete — the controlled iPhone completed the bounded AWS/UI-to-edge
workflow on the MPS host, including verified evidence/review and the required
fault exercises. Discovered defects were corrected and reverified. The original
ticket-scoped resources were removed; a later temporary follow-up deployment
used for final browser/recovery checks awaits the same guarded cleanup while the
reusable domain, hosted zone, certificate, bootstrap, and budget alert remain
preserved. See
[P2_028_RTSP_CONNECTOR.md](P2_028_RTSP_CONNECTOR.md).

Run a controlled short-duration integration exercise with the approved mounted,
powered iPhone RTSP/H.264 source on the same private LAN as the existing
Apple-Silicon/macOS/MPS host. Before connection, complete the private operator
intake record and verify its authority, network/codec observations, scope, and
no-repository-data rule. Use the actual paired installation and controlled AWS
environment only after P2-027.

Execute the bounded UI-to-edge workflow: source test, explicit snapshot,
profile/zone, explicit confirmation, acknowledged shadow start, live inference,
candidate event/evidence/review, coverage-gap/reconnect/reset, controlled
restart, cloud outage/retry where safe, credential/configuration block, and
explicit pause. The local overlay may be used only as the approved opt-in,
local-only development diagnosis aid; it remains off by default and must be off
for the final fixed-camera exercise.

When a threshold is considered, record controlled representative false-positive
and false-negative observations outside the repository. Any resulting change
must be published as a new confirmed semantic configuration, then re-exercised;
the overlay must not adjust it implicitly. This is a calibration record only,
not model training, fine-tuning, calibrated-probability evidence, or an
accuracy claim.

Record only safe aggregate run/version/duration/cadence/latency/gap/recovery
facts and any defects. Keep endpoints, credentials, frames, footage, intake
details, and private screenshots outside the repository. This is a development
integration result, not final validation and not a capacity/model-accuracy
claim.

**Acceptance:** The controlled lab source completes the documented bounded
workflow with MPS admission and no CPU fallback; every induced interruption has
the intended gap/session/reset behavior; no continuous video or secret leaves
the site; any discovered defect is fixed and reverified through the applicable
local gates; and the safe record explicitly states that fixed-camera acceptance
remains pending.

**Completion note (2026-08-29):** The authorized private H.264 source completed
pairing, write-only credential delivery, bounded source/snapshot setup, guided
zone/profile confirmation, explicit PAUSED publication and SHADOW start, MPS
monitoring, triggered evidence delivery, verified playback/review, and the
required interruption/recovery matrix. Safe aggregates, independent review,
full local gates, exact revocation/cleanup, guarded AWS teardown, and retained
domain/bootstrap/budget checks are recorded in the ticket build record. This is
a development integration result only; P2-029 still owns, at the Phase 8
pre-pilot gate, fixed-camera duration, latency, thermal, and final measurement
evidence.

The closing full-boundary review also made failed candidates durable in the
review denominator, separated source/inference/evidence/runtime safe-stop
states, prohibited restart of an exact processing-failed configuration,
journaled exact setup-snapshot recovery, isolated media uploads from ambient
proxy settings, and completed browser behavior coverage for temporary-password
and expired-session paths. A fresh real-PostgreSQL run caught and corrected the
new migration's exact constraint-name handling before the entire Phase 2
security and composed regression boundaries passed again. No real private
camera/RTSP endpoint, credential, frame, or footage remains in the current tree
or final P2-028 record.

Two post-closeout usability/recovery checks completed the browser workflow.
Status-driven polling now updates pairing, setup operations, configuration
acknowledgement, live state, health/coverage, and review totals without a page
refresh while suspending hidden-tab requests. Expired unconfirmed pairing now
recovers atomically when the same installation submits a new valid challenge;
the UI displays the expired state, removes its confirmation action, and refreshes
after a deadline-race rejection. An unexpired pending attempt and every paired,
revoked, or rotation-required installation remain fail-closed. The final focused
gate passed all 15 durable pairing tests and all 16 browser scenarios, followed
by the complete repository check. The implementation head is `760358e`; that
final pairing-recovery commit is pushed and locally verified but was not added
to the temporary AWS deployment.

### P2-029 — Run the authorized fixed-camera eight-observable-hour shadow exercise

**Depends on:** P2-028, ED2-003, and the approved Phase 3–7 representative release
**Commit:** test: measure the Phase 2 one-camera live slice
**References:** HD2-001–HD2-005; ED2-003; NFR-008, NFR-012–NFR-014; Phase 2
plan Sections 11–12; Roadmap Phase 8

Run at least eight observable hours on one organization-authorized fixed
private-LAN RTSP/H.264 camera using temporary, borrowed, rented, or returnable
candidate hardware and the controlled AWS development environment. Exercise the
representative Phase 3–7 model, multi-rule, and operational release rather than
the legacy MPS-only single-rule workload. Complete a separate private
camera/footage authority intake before the run. The overlay is disabled. Do not
store raw footage, endpoint, credential, camera identifier, or personal data in
the repository.

During the authorized exercise, complete the final user journey on that fixed
camera: source test, explicit snapshot, frame-aware profile, applicable
representative procedure confirmations, acknowledged SHADOW start, controlled
candidate events, bounded evidence delivery, audited playback/review, and
scoped report. Each candidate must be produced through the approved procedure
flow, not inserted directly into storage or an API fixture.

Measure safe aggregate decode receipt and inference cadence, end-to-end
candidate/evidence latency, accelerator/host memory and thermal observations,
local disk/outbox growth, coverage-gap duration/reason, reconnects,
configuration/credential state, and cloud synchronization. Safely exercise
bounded reconnect, restart, cloud outage, resolution change, credential
revocation, and pause/resume.
Compare results to the stated event-within-60-seconds, disconnect-visible-within-
five-minutes, and explicit-unobserved-time requirements.

Reuse P2-028's product workflow rather than creating a second live path. P2-029
may add only the bounded measurement tooling needed to accumulate at least eight
observable hours and record the required safe cadence, latency, memory, thermal,
disk, and recovery aggregates. The representative detector/procedure semantics
are fixed for the exercise and must not be changed merely to obtain a passing
result. The ticket must not weaken safety gates or introduce a second live path.
Any product defect found during the exercise is corrected and reverified as
part of this ticket.

Interpret weak sustained cadence, latency, memory, thermal, disk, or recovery
headroom as a rejected Phase 8 candidate or a Phase 9 selection constraint. Do
not purchase the permanent server, claim 99.5% availability, declare general
model accuracy, or start fine-tuning in this ticket.

**Acceptance:** A safe aggregate measurement record shows at least eight
observable hours, the required fixed-camera user journey, fault matrix,
provenance, coverage gaps, and comparison to NFR-008/NFR-012/NFR-014; all
external footage/credential controls hold; defects are remediated and relevant
gates re-run; and the result contains no premature capacity, pilot, accuracy,
or hardware-purchase claim.

**Current disposition:** ED2-002 originally transferred this ticket to Phase 3
entry. Founder decision ED2-003 on 2026-08-30 preserves the ticket as unpassed
and unwaived, reassigns it to the Phase 8 pre-pilot gate, and requires the
representative Phase 3–7 release workload on temporary candidate hardware. Its
duration, fault, privacy, safe-measurement, and no-premature-claim conditions
remain acceptance requirements.

### P2-030 — Produce the Phase 2 closeout report and obtain founder approval

**Depends on:** P2-028 and founder decision ED2-002; P2-029 later reassigned by ED2-003
**Commit:** docs: record Phase 2 live-slice closeout
**References:** Phase 2 plan Section 14; P2-001–P2-029; ED2-002/ED2-003;
Roadmap amendment and Phase 8 gate
**Closeout report:** [PHASE_02_CLOSEOUT_REPORT.md](../audits/PHASE_02_CLOSEOUT_REPORT.md)

Produce the evidence-backed Phase 2 closeout report. It records all ticket
commits, contracts/migrations, safe test commands and outcomes, threat/security
matrix disposition, AWS integration posture and cost observation, lab and
fixed-camera safe aggregate measurements, user-journey result, known
limitations, unresolved non-critical findings, privacy/retention confirmation,
and the exact current later-phase owners.

By founder direction on 2026-08-29, P2-030 may first produce an interim report
covering the evidence available through P2-028. That report must name P2-029 as
deferred, keep its matrix rows and measurement claims open, and state that
Phase 2 is not closed and Phase 3 is not ready for execution. It does not
satisfy the final acceptance criteria below.

On 2026-08-30, founder decision ED2-002 superseded that interim disposition.
P2-030 recorded a qualified functional closeout through P2-028 and originally
transferred P2-029 into the mandatory Phase 3 entry qualification. ED2-003 later
reassigned the still-unverified obligations to Phase 8 so the representative
release workload is measured before permanent procurement.

Update this backlog's ledger, the parent plan, decision register if a
non-founder implementation clarification was necessary, roadmap, documentation
index, and README only after the evidence is reviewed. Explicitly retain the
later-phase work now assigned by the Roadmap amendment: capability rights and
model/product development in Phases 3–5, portability in Phase 6, operational
readiness in Phase 7, candidate qualification in Phase 8, permanent procurement
in Phase 9, and the controlled pilot in Phase 10.

**Acceptance:** The founder approval/rejection is recorded; every Phase 2
definition-of-done condition has traceable evidence; no critical/high safety,
security, privacy, or false-coverage finding remains; no continuous-video path
is possible; and Phase 3 is marked ready for planning only, without implying a
production release or a hardware/capacity/model claim.

**Qualified acceptance (2026-08-30):** Complete under ED2-002. P2-001 through
P2-028 provide the functional evidence; the original P2-029 measurement
conditions are carried rather than represented as satisfied. ED2-003 changes
their current owner to Phase 8. Detailed Phase 3 planning is authorized only.

## 11. Required quality gates and evidence ownership

The table below prevents a cross-cutting requirement from becoming an orphaned
task.

| Requirement / risk | Primary implementation tickets | Verification gate |
|---|---|---|
| Live RTSP security, private-LAN admission, redaction, no audio consumption/ONVIF/browser proxy | P2-001, P2-010 | P2-024, P2-028, P2-029 |
| Setup test and one explicit snapshot only | P2-004, P2-005, P2-010, P2-014, P2-019 | P2-023–P2-025, P2-028 |
| Immutable frame-aware zones/profiles | P2-006, P2-007, P2-020 | P2-023, P2-025, P2-029 |
| Separate confirmation, start, pause, and review audit actions | P2-007, P2-018, P2-020–P2-022 | P2-023–P2-025 |
| Non-live compatibility and atomic live configuration | P2-004, P2-007, P2-009, P2-015 | P2-023, P2-025 |
| One session per continuous observation and explicit gaps/reset | P2-009, P2-011, P2-016 | P2-023, P2-028, P2-029 |
| Trusted occurrence time and clock-jump safety | P2-004, P2-011, P2-016 | P2-023–P2-025 |
| Triggered-only local evidence and exact delivery | P2-012, P2-017 | P2-023–P2-029 |
| Fixed retention and safe deletion/recovery | P2-012, P2-014, P2-017 | P2-023, P2-024, P2-027 |
| Local-only overlay isolation | P2-013 | P2-024, P2-028 |
| Controlled threshold calibration without model training | P2-007, P2-013, P2-028 | P2-028, P2-029 |
| Truthful state/coverage UI | P2-008, P2-016, P2-021 | P2-023, P2-025, P2-029 |
| Scoped review, playback, labels, and report | P2-018, P2-022 | P2-023–P2-025 |
| Deployable AWS composition and real-cloud verification | P2-002, P2-026, P2-027 | P2-026, P2-027, P2-030 |
| MPS-only one-camera measurement, no capacity claim | P2-011, P2-028, P2-029 | P2-029, P2-030 |
| P0/P1 non-regression | Every shared ticket | P2-003, P2-023–P2-025 |

After ED2-003, every P2-029 reference in this table denotes carried Phase 8
pre-pilot evidence. It is not a verified Phase 2 result.

## 12. Progress ledger

Update the matching row in the same commit that completes a ticket. A ticket is
Blocked only for a named unmet dependency, external gate, or new founder
decision—not because implementation is difficult. P2-001 through P2-028 are
complete. P2-029 remains unpassed/unwaived and is assigned to the Phase 8
pre-pilot gate under ED2-003. P2-030 and the qualified Phase 2 functional
closeout are complete.

| Ticket | Wave/lane | Status | Depends on |
|---|---|---|---|
| P2-001 | A — live security design | Complete | P1 closeout, approved HD2 decisions |
| P2-002 | A — AWS account controls | Complete | P2-001 |
| P2-003 | A — isolated test harness | Complete | P2-001 |
| P2-004 | A — live contract core | Complete | P2-001, P2-003 |
| P2-005 | B — cloud setup operations | Complete | P2-004 |
| P2-006 | B — cloud profile/zone | Complete | P2-004, P2-005 |
| P2-007 | B — cloud live configuration | Complete | P2-004, P2-006 |
| P2-008 | B — cloud camera coverage | Complete | P2-004, P2-007 |
| P2-009 | B — edge live store | Complete | P2-004 |
| P2-010 | B — protected source | Complete | P2-004, P2-009 |
| P2-011 | B — live execution adapter | Complete | P2-009, P2-010 |
| P2-012 | B — live evidence finalization | Complete | P2-009, P2-011 |
| P2-013 | B — local developer overlay | Complete | P2-001, P2-011 |
| P2-014 | C — setup-operation bridge | Complete | P2-005, P2-009, P2-010, P2-012 |
| P2-015 | C — live control/recovery bridge | Complete | P2-007, P2-009, P2-011 |
| P2-016 | C — camera state/coverage reporting | Complete | P2-008, P2-011, P2-015 |
| P2-017 | C — live event/evidence delivery | Complete | P2-012, P2-015 |
| P2-018 | C — cloud review/report | Complete | P2-008, P2-017 |
| P2-019 | D — setup UI | Complete | P2-014 |
| P2-020 | D — profile/configuration UI | Complete | P2-006, P2-007, P2-019 |
| P2-021 | D — operations UI | Complete | P2-015, P2-016, P2-020 |
| P2-022 | D — review/report UI | Complete | P2-018, P2-019 |
| P2-023 | E — failure/compatibility gate | Complete | P2-005–P2-022 |
| P2-024 | E — security/privacy gate | Complete | P2-023 |
| P2-025 | E — local vertical-slice E2E | Complete | P2-024 |
| P2-026 | E — deployable AWS assembly | Complete | P2-002, P2-025 |
| P2-027 | E — controlled AWS verification | Complete | P2-026 |
| P2-028 | E — iPhone lab integration | Complete | P2-027 |
| P2-029 | E — fixed-camera measurement | Carried — Phase 8 pre-pilot gate; not passed/waived | P2-028, ED2-003 |
| P2-030 | E — closeout/approval | Complete — qualified founder approval 2026-08-30 | P2-028, ED2-002 |

## 13. Phase boundary reminder

Phase 2 proves one real, controlled, shadow-only live camera workflow. It does
not prove a pilot product, a capacity number, a production host, model
performance, or a general video platform.

Current phase ownership is governed by the 2026-08-30 Roadmap amendment and
ED2-003. Phases 3–5 own commercially permitted capability definition, model
development, and the recorded-video ten-rule product. Phase 6 defines only a
provisional portable hardware envelope, Phase 7 completes software operations
readiness, and Phase 8 owns the carried fixed-camera qualification on temporary
candidate hardware. Permanent pilot-server procurement is Phase 9 and the
controlled external pilot is Phase 10.

The Phase 2 local overlay and measurement exercise remain
calibration/diagnosis tools, not a training or fine-tuning path. No reassignment
turns Phase 2 evidence into a model, capacity, pilot, or production claim.

## 14. Independent planning review

This backlog was independently checked on 2026-08-23 against the complete
Phase 2 parent plan, HD2-001 through HD2-005, the Phase 2 roadmap outcome, the
Phase 1 closeout, and the relevant reusable Phase 1 boundaries.

The review confirmed a one-to-one set of 29 ticket headers, dependency entries,
and ledger rows. It also confirmed the required ordering: local/synthetic
verification before real AWS; real AWS before the iPhone lab stream; the lab
stream before the authorized fixed-camera measurement; and founder approval only
after the final measurement.

The review corrected the following planning defects before execution:

1. Replaced duplicate high-level P2 ticket numbers in the parent plan with
   packages, so only this document owns execution-ticket identifiers.
2. Reordered the cloud ticket numbering into the actual source-setup → profile
   → live-configuration → coverage-state dependency chain.
3. Corrected the roadmap wording so the local developer overlay is never listed
   as an uploadable evidence artifact.
4. Updated stale parent-plan ticket references to the final ticket ownership.
5. Added explicit ownership for threshold-calibration records, fixed
   30-day/12-month retention inheritance, generated-client/IaC changes, and
   the no-weakening-existing-tests rule.
6. Added clock-offset/wall-clock-jump admission and occurrence-time safety,
   including cloud projection and failure-gate coverage.
7. Made setup operations per-camera exclusive with monitoring, so a request
   cannot quietly open a second live source connection.
8. Added explicit retention-deletion/recovery and safe review-note rendering
   coverage to the failure and security gates.
9. Required the final fixed-camera exercise to complete the real user journey,
   including one procedure-produced event through evidence, review, and report,
   and added setup/configuration race coverage.

No additional founder decision or unowned Phase 2 scope requirement was
identified. Future implementation evidence can still reveal a material design
issue; the escalation rule in Section 3 then applies.
