# Phase 1 Immutable Configuration Publication

**Implements:** P1-023
**Depends on:** P1-004, P1-007–P1-010, P1-022
**Status:** Implemented and verified

## Purpose and boundary

P1-023 establishes cloud-side, facility-scoped desired configuration as an
immutable history. It makes it possible for an authorized administrator to
publish a versioned non-live bundle for one paired installation without
silently changing a previously published result.

It does not deliver a bundle to an agent, apply it on the edge, record an edge
acknowledgement, deliver camera credentials, open RTSP, or begin monitoring.
Those responsibilities remain respectively with P1-024, P1-025, P1-026–P1-028,
and Phase 2.

## Published record

`configuration_bundles` is an additive PostgreSQL table. Each row records:

- one opaque bundle ID and strictly increasing version per installation;
- complete organization, facility, site-agent, and installation coordinates;
- an append-only `PUBLISHED` state;
- a canonical digest of the validated draft and a digest of the complete wire
  bundle;
- the exact JSON bundle, publishing user, and publication time.

The row has unique installation/version and installation/content-digest
constraints. A database trigger rejects updates and deletion, not merely the
application service. Retrying an exact same draft returns the existing bundle
and version; a distinct draft receives the next monotonic version. The
installation row is locked while publication chooses that version, so concurrent
publishers cannot make duplicate or unordered history.

## Bundle contract

The version-1 `configuration.bundle` cloud-to-edge contract contains a bundle
ID/version and a canonical, digested draft. The draft contains:

- complete installation scope;
- a minimum/maximum compatible bundle-schema range and required capabilities;
- sorted, unique camera IDs and credential-reference IDs; and
- the literal `NON_LIVE` mode.

Strict Pydantic models reject unknown fields, non-canonical references, invalid
digest, or an inverted compatibility range. The checked-in golden fixture is
redacted and contains neither RTSP syntax nor secret values.

The cloud validates that its own current bundle representation falls within the
published range. P1-024 will evaluate that declaration against the current
agent advertisement supplied on the authenticated polling request. Capability
advertisements are not stored as installation metadata, so publication must not
guess a historical or future edge capability.

## Scope, authorization, and references

Only a current, authorized facility administrator can publish, under the
existing `configuration.publish` authorization action. The draft's facility,
site agent, and installation must match a current `PAIRED` installation in that
facility. A camera reference must resolve to that same facility; another
tenant's camera cannot satisfy it. The operation receives an append-only,
secret-safe audit record.

Credential IDs are a safe reference shape, not secret material. P1-026 owns
credential records and delivery, so a nonempty credential list is currently
rejected as unresolved. An empty credential list is valid for the approved
non-live Phase 1 bundle. When P1-026 exists it can resolve credential IDs
without changing the bundle's identity, integrity, or immutable-history rules.

## Failure behavior

Publication fails closed when scope, pairing state, authorization, camera
resolution, credential resolution, or the declared compatibility range is
invalid. It never writes a partial bundle. Database/migration failure leaves no
published row because the bundle write and success audit share one transaction.

## Verification

Focused Docker-backed PostgreSQL coverage proves:

- authorization and cross-facility rejection;
- paired-state validation and unresolved credential rejection;
- canonical/digest and non-live wire constraints;
- exact duplicate convergence and monotonic versions, including concurrent
  distinct publications;
- trigger-enforced database immutability; and
- fresh/upgrade migrations and metadata parity through `p1_023_001`.
