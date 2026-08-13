# Phase 1 Contract Identity Core

**Ticket:** P1-003 — Implement contract identity, envelope, and canonical digest rules
**Version:** 1.1
**Date:** 2026-08-13
**Status:** Implemented and verified
**Governing decisions:** TD-010 and TD-013 in
[`PHASE_01_DECISION_REGISTER.md`](PHASE_01_DECISION_REGISTER.md)
**Retry contract:**
[`IDENTITY_AND_DELIVERY_RETRY.md`](IDENTITY_AND_DELIVERY_RETRY.md)

## 1. Purpose and boundary

This document defines the stable provider-neutral primitives that every Phase 1
edge/cloud message uses. It owns identity syntax, complete scope objects,
canonical bytes and digests, timestamp/version encoding, the shared envelope,
and safe structured errors. Feature payloads remain owned by their consuming
tickets.

P1-003 does not define pairing, credential, configuration, event/evidence,
heartbeat, or health payloads; persist data; call AWS; deploy infrastructure; or
send notifications. P1-004 adds only the approved trust-spine catalogue,
restricted enrollment scope, and trust payloads on this core. Its policy is
recorded in
[`PHASE_01_TRUST_CONTRACT_POLICY.md`](PHASE_01_TRUST_CONTRACT_POLICY.md).

## 2. Identity namespaces

Random identifiers contain 128 random bits encoded as 32 lowercase hexadecimal
characters. They are globally unique, opaque, immutable, and path-safe.
`source_asset_id` is the exception: it contains the full lowercase SHA-256 of
immutable recorded-upload bytes and is therefore stable across paths.

| Meaning | Required form |
|---|---|
| Organization | `org_<32 hex>` |
| Facility | `fac_<32 hex>` |
| Internal user | `usr_<32 hex>` |
| Logical site agent | `agent_<32 hex>` |
| Agent installation | `inst_<32 hex>` |
| Camera | `cam_<32 hex>` |
| Credential reference | `cred_<32 hex>` |
| Configuration bundle | `cfg_<32 hex>` |
| Processing run | `run_<32 hex>` |
| Recorded source asset | `asset_<64 hex SHA-256>` |
| Stream session | `stream_<32 hex>` |
| Occurrence | `occ_<32 hex>` |
| Event | `evt_<32 hex>` |
| Evidence artifact | `evd_<32 hex>` |
| Durable outbox operation | `outbox_<32 hex>` |
| Non-outbox trust operation | `op_<32 hex>` |
| Message instance | `msg_<32 hex>` |
| Diagnostic correlation | `corr_<32 hex>` |
| Future notification intent | `nintent_<32 hex>` |
| Future notification attempt | `nattempt_<32 hex>` |
| Future notification action configuration | `naction_<32 hex>` |
| Future destination reference | `dest_<32 hex>` |

Tracker IDs, display names, filenames, URLs, database row numbers, paths, and
customer-controlled names cannot satisfy any durable identity field. A message
ID identifies one immutable message instance. An operation ID identifies the
logical effect and remains stable across transport retry. A correlation ID is
diagnostic context and can never satisfy an operation field.

The existing Phase 0 evidence identity functions remain available as
compatibility adapters over this registry. Their generated formats and recorded
upload semantics did not change.

## 3. Complete scopes

Contracts use one of five discriminated, immutable scope objects:

1. Enrollment scope: pending installation identity only.
2. Organization scope: `organization_id`.
3. Facility scope: organization and facility.
4. Agent-installation scope: organization, facility, logical site agent, and
   installation.
5. Camera scope: the complete agent-installation scope plus camera.

An object cannot claim a lower-level identity while omitting its parent scope.
Enrollment is the sole exception because an unpaired installation has no tenant
authority yet; P1-004 restricts it to enrollment contracts and the cloud derives
assigned scope from the consumed challenge rather than trusting payload scope.
The scope carried by a message is still a claim: later authentication and
authorization tickets derive authoritative scope from the authenticated actor
or installation and compare it without trusting payload scope.

## 4. Canonical JSON and digest profile

Contract digests are lowercase SHA-256 over RFC 8785 JSON Canonicalization
Scheme (JCS) UTF-8 bytes. The implementation uses the dependency-free
`rfc8785` package behind a project-owned API. Producers and consumers never call
the dependency directly.

The project wrapper additionally rejects:

- duplicate object properties;
- invalid UTF-8 or invalid Unicode scalar content;
- `NaN`, positive/negative infinity, and negative zero;
- integers outside JavaScript's interoperable safe range;
- non-string object keys or non-JSON runtime values;
- nesting deeper than 32 levels;
- an object or array with more than 1,024 members;
- a string field larger than 16 KiB; and
- canonical inline content larger than 120 KiB.

The 120 KiB ceiling remains below AWS IoT Core's 128 KiB MQTT payload maximum.
Consuming contracts may impose smaller limits. Evidence bytes, continuous video,
and other large objects never use the inline envelope.

Existing Phase 0 procedure and location-profile hashes retain their established
algorithm and meaning. They are traceability coordinates inside future payloads;
P1-003 does not silently reinterpret historical hashes. The Phase 1
`payload_digest` covers the typed wire payload.

## 5. Timestamps and versions

Every contract timestamp must be timezone-aware. JSON input uses an RFC 3339
date-time with `T`, a known `Z` or numeric timezone offset, and at most six
fractional digits. It is normalized to UTC and serialized in fixed form with six
fractional digits and `Z`, for example `2026-08-13T17:30:00.000000Z`. Naive
datetimes, numeric or numeric-string epoch values, space-separated date-times,
unknown `-00:00` offsets, and sub-microsecond precision are rejected at the
contract boundary.

Schema, configuration, lifecycle-transition, and evidence-artifact versions are
separate strict positive integers. Boolean, floating-point, zero, negative, and
out-of-range versions are rejected. Agent software, model, pipeline, and Device
Shadow versions remain separate named fields in their owning contracts.

## 6. Shared envelope

Every agent/cloud envelope contains:

```json
{
  "contract_name": "event.lifecycle",
  "schema_version": 1,
  "message_id": "msg_<32 hex>",
  "operation": {
    "kind": "event_snapshot",
    "identity": "outbox_<32 hex>"
  },
  "scope": {
    "scope_kind": "camera",
    "organization_id": "org_<32 hex>",
    "facility_id": "fac_<32 hex>",
    "site_agent_id": "agent_<32 hex>",
    "agent_installation_id": "inst_<32 hex>",
    "camera_id": "cam_<32 hex>"
  },
  "produced_at": "2026-08-13T17:30:00.000000Z",
  "payload_digest": "<64 lowercase SHA-256 hex>",
  "payload": {}
}
```

Models are immutable and reject unknown fields. Construction computes the
payload digest; parsing recomputes and verifies it before a consumer receives
the envelope. Canonical wire serialization rechecks the digest so even nested
collection mutation after construction fails locally rather than emitting a
stale digest. Changing canonical payload values without the matching digest
fails closed. Feature tickets add typed payloads without changing this wrapper.
Formatted validation exceptions hide rejected input values so credential-like
contract fields do not leak merely because an exception is logged; application
boundaries still own safe error mapping and structured redaction.

## 7. Safe structured errors

Public errors contain only an allowlisted code, its fixed bounded public
message, a correlation ID, a code-controlled retry disposition, and up to 16
field-path/reason pairs. Field issues never contain rejected values. Arbitrary
exception messages, stack traces, SQL/AWS details, secret references, URLs,
tokens, and open-ended metadata dictionaries are not representable.

`UNAUTHORIZED`, `FORBIDDEN`, and `NOT_FOUND` remain non-disclosing. Retryable
classification is explicit and bounded retry behavior remains the owning
transport ticket's responsibility.

## 8. Future notification boundary

P1-003 reserves identity-only models for one event/action/destination
notification intent and its provider attempts. Transport retry and provider
callback replay reuse the same attempt and intent identities. A deliberately
new provider submission receives a new attempt identity under the existing
intent.

The intent requires an `event_id`; there is no health-source alternative.
Contract fixtures prove that health input cannot validate as a notification
intent. No SMS provider, queue, persistence, eligibility policy, or delivery
logic is implemented in Phase 1.

## 9. Conformance and change policy

Checked-in fixtures are consumed independently by cloud and edge test targets.
They must produce identical canonical bytes and SHA-256 digests. Official
RFC-derived numeric/string vectors, insertion-order permutations, invalid
Unicode/numbers, tampering, size boundaries, scope completeness, exact ID
patterns, safe errors, and future notification replay are tested.

Changing identity syntax, canonicalization, digest input, timestamp encoding,
or envelope meaning after deployment is a breaking contract change. It requires
an approved schema-version migration and cannot be made as an implementation
refactor.
