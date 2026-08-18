# Phase 1 Configuration Reconciliation and Rollback

**Implements:** P1-025
**Depends on:** P1-023, P1-024
**Status:** Implemented and verified

## Purpose

P1-025 closes the control loop after immutable P1-023 publication and P1-024
transactional edge application. It records authenticated edge outcomes, projects
truthful cloud state, and authorizes safe rollback without rewriting history.

## Status and acknowledgement

There is one mutable desired-state selection per installation. The selected
bundle is `AVAILABLE_TO_AGENT` until its exact acknowledgement arrives, then
`DELIVERED` with `APPLIED` or `REJECTED`. Old acknowledgements are retained as
stale history and never make a newer selection look delivered or active.

`configuration.acknowledgement` is an authenticated version-1 edge-to-cloud
contract. It carries a stable outbox ID, exact bundle identity and digest, result,
safe rejection error, active and prior-active identities, correlation ID, and
current capability advertisement. An `APPLIED` result must exactly name the
acknowledged bundle as active. The redacted configuration fixture covers it.

The edge persists each successful P1-024 apply and its `outbox_operations`
record in the same SQLite transaction before submission. A lost response leaves
it pending; retry reuses the exact outbox ID, operation identity, and canonical
payload. Cloud appends the first valid acknowledgement and returns the same
accepted receipt for an exact retry.
Scope or payload conflicts are rejected through the P1-021 mTLS trust boundary.

## Rollback and verification

The existing protected `configuration.rollback` action selects only an older
bundle in the same paired installation that this installation previously
acknowledged as `APPLIED`. The selection and append-only audit event commit
together; fresh P1-024 capability negotiation remains the final edge check.

Forward-only `p1_025_001` adds selected-state and append-only acknowledgement
tables and backfills existing bundles as `MIGRATED` selections. SQLite and
Docker PostgreSQL tests cover validation, retries, idempotency, stale status,
rollback enforcement, immutable history, and migration parity.

Before pilot use, validate deployed AWS IoT per-installation mTLS policy,
topic isolation, IoT Rule/Lambda composition, and a lost MQTT receipt retry.
This is deployment validation, not a remaining local recovery defect.
