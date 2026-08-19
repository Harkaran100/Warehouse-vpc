# Phase 1 — Platform health diagnostics API

**Owner:** P1-035
**Status:** Implemented and verified
**Depends on:** P1-010, P1-025, P1-032, P1-034

## Purpose

P1-035 exposes a human-authorized, current operational view of each site-agent
installation. It composes P1-034's server-derived health projection, P1-025's
desired/acknowledged configuration state, and bounded edge synchronization
facts. It is the API boundary P1-038's operations UI will consume.

It is not a camera-stream-health, video, evidence, credential, or telemetry
history API. A response may say an agent is stale or an outbox is quarantined;
it does not claim that a camera stream is connected or that video coverage is
complete.

## Authority and routes

Both routes require a valid P1-009 bearer session and current P1-010
`health.read` authority at the exact organization/facility coordinate:

- `GET /api/v1/organizations/{organization_id}/facilities/{facility_id}/agents/health`
  returns the current view for the facility's installations. Its `limit` is
  bounded from 1 through 200 and defaults to 100.
- `GET /api/v1/organizations/{organization_id}/facilities/{facility_id}/agents/{agent_installation_id}/health`
  returns one installation or a non-disclosing `NOT_FOUND` response.

Organization Administrators and assigned Site Administrators are authorized by
the existing immutable role matrix. Authorization is always read from current
PostgreSQL membership/role state, never from a browser role, token claim, or
opaque route ID. Each successful facility or installation read uses the P1-010
protected-action executor and appends one secret-safe `health.read` audit
record. Correlation middleware preserves the normal no-store response and
safe-error behavior.

These routes are composed when `PlatformHealthService` is supplied to
`create_cloud_api()`. The checked-in base human OpenAPI artifact intentionally
covers only `create_human_api()`'s session surface; this document is the
authoritative P1-035 route and response contract until P1-036 composes the UI
client/API contract.

## Current facts only

The API reads one `agent_health_current` projection; P1-034 evaluates
stale/offline state with cloud server time during that read. It returns bounded
facts from the validated latest heartbeat: storage capacity, process and
accelerator status, clock offset, issue codes, pending outbox count, oldest
pending age, open-quarantine count, and last successful sync/control contact.

It also returns separate configuration coordinates so operators can distinguish
the cloud-selected bundle, the latest acknowledgement, and the edge-reported
active bundle. It does not scan routine heartbeat history, query edge SQLite,
or infer a value when an older agent did not report it.

## Heartbeat representation v2

P1-035 completes the diagnostic contract specified by
[`IDENTITY_AND_DELIVERY_RETRY.md`](IDENTITY_AND_DELIVERY_RETRY.md): in addition
to pending count and oldest age, the heartbeat now reports bounded
`outbox_quarantine_count` and `last_successful_sync_at` facts. The trusted
catalogue accepts representations 2 and 1 during rollout. New edge heartbeats
are version 2; retained version-1 buffered rows preserve and deliver version 1.
For a version-1 snapshot, the API returns `null` for the two newer facts rather
than inventing a quarantine count or successful-sync time.

The edge computes the quarantine count from unreleased local quarantine entries
and last successful sync from its durable acknowledgement records, both scoped
to its installation. No URL, credential, path, media byte, certificate, or
individual outbox item is transmitted.

## Verification

Tests cover the version-2/current-and-previous representation boundary, local
aggregate collection, durable version-preserving delivery, authenticated API
routes, current authorization denial, exact-facility isolation, safe current
health projection, audit insertion, and absence of a camera-health claim.
Docker-backed PostgreSQL tests exercise the real authorization, audit, and
projection schema. Full Phase 0 and Phase 1 regressions remain the commit gate.
