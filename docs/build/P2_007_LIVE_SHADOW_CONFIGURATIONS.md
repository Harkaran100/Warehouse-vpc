# P2-007 — Confirmed Live-Shadow Configurations

**Ticket:** P2-007 — Publish confirmed immutable live-shadow configurations
**Status:** Implemented locally; P2-015 owns edge delivery, acknowledgement, and recovery application.

## Purpose

This ticket turns one exact, already-validated camera profile into a separately
confirmed, append-only desired-state history for W-SAF-004 shadow monitoring.
It does not connect to a camera or command an edge process.  It gives the
later P2-015 delivery bridge one safe thing to poll and acknowledge.

## Durable constraints

- The semantic configuration names one paired installation and one
  facility-scoped camera, an active exact credential version, an exact current
  P2-006 profile revision and frame space, W-SAF-004 procedure facts, the
  fixed Phase 2 evidence policy, model/pipeline identity, and threshold-policy
  identity.  Its canonical digest is the confirmation boundary.
- A Site Administrator first obtains a safe plain-language preview and then
  performs a distinct confirmation.  Confirmation records the actor, time,
  scope, semantic document, digest, and preview.  Repeating the exact semantic
  confirmation converges to that same immutable record.
- Publication begins in `PAUSED`.  Separate `PUBLISH`, `START`, and `PAUSE`
  requests append later immutable bundles and advance a per-installation,
  monotonic version.  They retain the same confirmation only while the exact
  semantics remain valid.  A changed profile, frame, credential, threshold,
  procedure, evidence policy, or pipeline requires a new confirmation.
- Current state is a projection only; it points at history and never rewrites
  it.  Exact client-operation retries return their original result, including
  after a later semantic invalidation.  A reused operation identity with a
  different requested action fails closed.
- The P2 representation has an explicit schema/capability requirement separate
  from Phase 1 `NON_LIVE` configuration bundles.  This ticket intentionally
  does not reinterpret, alter, or deliver Phase 1 configuration.  P2-015 will
  compare the declared requirements to a live authenticated edge capability
  report before application.
- Cloud records and API responses contain only safe semantic references and
  capability names.  They contain no credential value, provider reference,
  source address, media, browser-video route, or direct browser-to-edge command.

## Ownership boundary

The human API supports preview, confirmation, PAUSED publication, desired
start/pause requests, and scoped historical reads.  It cannot itself start a
camera, infer that a command was applied, receive media, or revive a prior
bundle.  P2-015 owns authenticated edge polling, acknowledgement, capability
negotiation, safe recovery, and any future rollback application conditions;
P2-020 owns the browser interaction.

## Verification

`tests/phase2/cloud/test_live_shadow_configurations.py` uses the P2-003
disposable Docker PostgreSQL environment.  It covers confirmation, immutable
PAUSED/SHADOW history, distinct audit actions, retry convergence, stale-profile
and revoked-credential failure, safe API output, and migration-head use.  The
Phase 2 contract/shared/web/infra gates and the complete Docker-backed Phase 1
failure gate also pass without changing Phase 1 behavior.
