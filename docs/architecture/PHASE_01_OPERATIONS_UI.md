# Phase 1 Operations Administration UI

**Ticket:** P1-038
**Status:** Implemented and verified locally
**Depends on:** P1-025, P1-035, P1-036, P1-037

## Purpose

P1-038 completes the Phase 1 human administration surface without creating a
second configuration, health, audit, credential, or agent-trust implementation.
The static browser composes existing server-authorized services through the
generated human API client. It remains a non-live control-plane workflow.

## Included operations

- Publish an immutable `NON_LIVE` configuration for one paired installation.
  The server derives the complete installation scope and fixes the Phase 1
  compatibility shape to schema version 1 with `configuration.non-live`; the
  browser cannot claim scope or execution capability.
- Read configuration history and truthful selected/delivered/applied/rejected/
  stale acknowledgement state. Cloud publication is never rendered as
  edge-active without an exact acknowledgement.
- Select only an older, previously applied immutable bundle as a rollback
  target. Rollback changes desired selection and preserves history; the edge
  still validates it on its next poll.
- Display P1-035 current agent/platform facts and bounded outbox diagnostics.
  It does not claim camera-stream connectivity, coverage, or video health.
- Read bounded facility-scoped, keyset-paginated audit history under current
  `audit.read` authority.
- Revoke an installation after explicit browser confirmation. PostgreSQL
  authority is removed immediately; incomplete AWS IoT certificate cleanup is
  displayed as reconciliation pending rather than success.

The P1-037 camera-credential revoke control is reused. P1-038 adds no duplicate
credential lifecycle route and never renders RTSP credentials, Secret Manager
references, CSRs, certificates, certificate ARNs, control endpoints, signed
URLs, or provider exceptions.

## API and authority

All routes use the P1-036 Cognito access-token/FastAPI boundary and re-evaluate
PostgreSQL authority at the exact organization/facility scope. Organization and
assigned Site Administrators use the existing `configuration.*`, `health.read`,
`audit.read`, and `pairing.revoke` actions. Browser selection, route IDs, and
rendered capabilities remain presentation state only.

The API response models expose only opaque IDs, bounded statuses, safe error
codes, and safe audit payloads. Reads and mutations retain the existing
append-only audit boundary. The UI refreshes server projections after each
mutation and does not optimistically mutate selected, applied, health, or trust
state.

## Exclusions

This ticket does not add RTSP reachability, zones, snapshots, VPD authoring,
live execution, camera coverage gaps, evidence playback, review, reports, SMS,
agent rotation UI, factory-reset UI, or a trust-lifecycle background worker.
P1-039 owns retention enforcement; Phase 2 owns live-camera operation.

## Verification

Tests cover strict human request schemas; server-derived scope; cross-tenant
and invalid input denial; generated OpenAPI/client drift; non-secret response
models; configuration selected/applied/rejected/stale display; rollback target
rules; current health facts; audit pagination; explicit agent revocation; static
build behavior; and ephemeral browser-token storage. Existing P1-023 through
P1-025, P1-028, P1-035, and P1-037 PostgreSQL/fault tests remain the domain
verification for the reused services.
