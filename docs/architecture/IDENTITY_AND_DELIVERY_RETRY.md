# Identity and Delivery-Retry Contract

**Version:** 1.3
**Date:** 2026-08-13
**Status:** Ratified by P1-001; P1-003 identity core and P1-004 trust policy implemented
**Applies to:** Recorded uploads now; RTSP stream sessions and edge/cloud synchronization later

## 1. Decision

The platform uses at-least-once transport with idempotent effects. Retrying one
already-created delivery operation must converge on its original cloud result.
Independently running inference again is a new processing attempt and remains a
distinct auditable result; Phase 1 must not guess that two independently
produced events describe the same real-world occurrence.

Phase 1 establishes the durable operation identities and acknowledgement rules.
It does not enable customer SMS. The notification identities below reserve the
correct boundary for the later notification phase without selecting a provider
or claiming exactly-once behavior from an external messaging network.

Tracker IDs are diagnostic, session-local data. They never identify durable
sources, occurrences, events, evidence, or delivery operations.

P1-003 implements the shared identity syntax, complete scope objects, RFC 8785
canonical bytes, SHA-256 payload digests, strict timestamp/version primitives,
digest-verifying envelope, and notification identity-only fixtures. The exact
wire rules are governed by
[`PHASE_01_CONTRACT_IDENTITY_CORE.md`](PHASE_01_CONTRACT_IDENTITY_CORE.md).
Feature-specific persistence and delivery remain with their owning tickets.

P1-004 distinguishes one immutable message submission from one logical
operation. Exact replay of the same message ID and canonical envelope is a
transport duplicate. A new message ID with the same operation identity, scope,
semantics, and payload digest is a legitimate retry. Reusing either identity
with conflicting bytes or scope is a permanent integrity/replay failure. The
wire classifiers and compatibility catalogue are governed by
[`PHASE_01_TRUST_CONTRACT_POLICY.md`](PHASE_01_TRUST_CONTRACT_POLICY.md);
authenticated durable enforcement remains with P1-021 and feature persistence.

## 2. Identity boundaries

| Identity | Meaning | Creation and lifetime |
|---|---|---|
| `source_asset_id` | Stable content identity of one recorded upload | SHA-256 of immutable upload bytes in v1; the same bytes at another path retain the same ID |
| `processing_run_id` | One execution attempt under fixed code/configuration inputs | New for every upload processing attempt, including a retry or an attempt that produces no event |
| `stream_session_id` | One uninterrupted observable RTSP connection interval | Future Phase 2 ID; new after disconnect/reconnect, camera replacement, incompatible resolution change, agent restart, or another continuity boundary |
| `occurrence_id` | One rule occurrence admitted by the evaluator | New for each logical activation; never derived from tracker ID and never crosses a source/session boundary |
| `event_id` | Durable customer-visible event record for one occurrence | New when the occurrence activates; lifecycle transitions update that event without changing its ID |
| `evidence_id` | Immutable identity of one finalized evidence artifact/version | Added in Phase 1 when an artifact manifest is finalized; changed bytes require a new artifact version/ID |
| `outbox_item_id` | Stable identity of one synchronization operation | Created once with the durable local outbox row and reused for every transport retry |
| `notification_intent_id` | One future logical notification for an eligible event, action configuration, and destination reference | Created once when a later active-procedure notification becomes eligible; never created for heartbeat or health state |
| `notification_attempt_id` | One future provider submission attempt under a notification intent | New for each intentionally authorized provider attempt; a network retry of that same attempt reuses its provider idempotency/reconciliation identity |

Opaque IDs are globally unique and path-safe. Display names, filenames,
tracker IDs, camera URLs, and database row numbers are not durable identities.

## 3. Current Phase 0 substrate

Phase 0 implements:

- `source_asset_id = asset_<sha256>` for recorded uploads;
- a new random `processing_run_id` for every invocation;
- mutually exclusive upload and future stream-session identity contexts;
- random tracker-independent `occurrence_id` and `event_id` values;
- one event ID across `OPEN`, evidence completion, resolution, and observation
  loss transitions;
- event directories reserved atomically under a contained evidence root; and
- SQLite event insertion that treats an exact duplicate event payload as
  idempotent and rejects an event-ID collision with different content.

Phase 0 does not implement a cloud outbox, `evidence_id`, transport retries, or
semantic deduplication of independent inference runs.

## 4. Reprocessing semantics

Reprocessing the same upload always creates a new `processing_run_id`. If the
new attempt produces an event, it creates a new `occurrence_id`, `event_id`, and
evidence package. Earlier database rows and files are never overwritten.

The stable `source_asset_id` permits audit and comparison without asserting that
the outputs are duplicates. A configuration change is represented by the new
procedure/location-profile version and hash attached to the new result.

Phase 0 verification demonstrated:

- three runs of the same source produced one `source_asset_id`, three
  `processing_run_id` values, three event IDs, and three evidence directories;
- two runs under procedure v2 retained the same procedure hash; and
- a run under procedure v3 retained the same source identity but carried a new
  procedure hash and different violation timestamp.

A later historical-replay feature may group or compare these attempts, but it
must use an explicit product policy. Phase 1 synchronization must not merge them.

## 5. Evidence identity

Phase 1 adds an evidence manifest containing at least:

- `evidence_id` and artifact version;
- `event_id`, artifact kind, MIME type, byte size, and SHA-256 digest;
- edge-relative local path and immutable cloud object key;
- capture status/end reason and media timing metadata; and
- producing camera, configuration, processing-run, and source/session identity.

An `evidence_id` identifies immutable bytes. If evidence must be regenerated or
replaced, the new bytes receive a new artifact version and `evidence_id`; the
old object and manifest remain auditable. Cloud object keys must be tenant
scoped and opaque, not constructed from customer-controlled names.

## 6. Outbox operation contract

Creating a sync operation and recording the local event/evidence state it
references must be one durable local transaction. Each outbox row contains:

- `outbox_item_id`;
- organization, facility, agent-installation, and camera scope;
- operation kind and schema version;
- referenced event/evidence/configuration identity;
- canonical payload digest;
- state, attempt count, next-attempt time, and last structured error; and
- creation and acknowledgement timestamps.

Separate logical effects use separate outbox items. Examples include an event
lifecycle snapshot, one evidence artifact upload, one evidence-manifest commit,
and one configuration acknowledgement. A retry never creates a replacement
outbox ID.

## 7. Cloud idempotency behavior

The cloud idempotency key is tenant-scoped `outbox_item_id`. For every ingest
operation:

1. If the key is absent, validate scope/schema/digest and commit the operation
   plus its durable acknowledgement.
2. If the key exists with the same tenant scope, operation kind, schema, and
   canonical digest, return the original acknowledgement without repeating the
   effect.
3. If the key exists with different scope, operation kind, schema, or digest,
   reject it as an integrity/security conflict and quarantine the local item.

A timeout after cloud commit is therefore safe: the edge retries the same item
and receives the original acknowledgement. Idempotency is enforced by a unique
database constraint, not by a read-then-insert race in application code.

Evidence upload is acknowledged only after object storage verifies byte size
and digest and the cloud commits the corresponding manifest state. A partial or
unverified object is not a successful delivery.

## 8. Ordering and lifecycle

Event lifecycle delivery may be delayed or arrive more than once. Every
snapshot carries the event ID, lifecycle status, status timestamp, producing
configuration hashes, and an explicit monotonic transition/version value added
in Phase 1. The cloud may apply a valid forward transition and ignore an exact
replay, but it must reject a conflicting or backward transition.

Evidence delivery can follow event metadata. Until verified evidence arrives,
the cloud event remains visibly awaiting evidence; it must not be shown as a
complete review package.

### 8.1 Future notification boundary

Customer notification delivery is outside Phase 1, but later implementation
must preserve these identities and invariants:

- one stable `notification_intent_id` represents one logical event/action/
  destination notification;
- provider attempts are auditable children of that intent and never create a
  second logical intent merely because a response was lost;
- use a provider-supported idempotency key or delivery-status reconciliation
  when available;
- duplicate or out-of-order provider callbacks update the same attempt/intent
  idempotently;
- if a provider cannot resolve an ambiguous submission, its later phase must
  choose and document a safe policy rather than claim exactly-once SMS; and
- heartbeat, stale, offline, and other agent/camera health states never create a
  customer notification intent.

The `DELAYED EVENT` calculation remains based on the edge-recorded occurrence
time and actual delivery time. Delay labelling changes neither the event nor the
notification-intent identity.

## 9. RTSP session boundary

Future RTSP tracker/evaluator state persists only during one continuous,
observable camera session. A new `stream_session_id`, tracker state, evaluator
state, and affected open-occurrence disposition are required after:

- disconnect/reconnect or agent restart;
- camera/source replacement;
- incompatible resolution or stream-identity change;
- an unobservable gap that invalidates continuity; or
- operator-declared session reset.

An occurrence cannot span this boundary. Available evidence is retained and the
event becomes observation-lost rather than resolved unless an actual resolution
was observed. `source_asset_id` is absent for RTSP contexts.

## 10. Failure handling

- Retryable network/server failures return the outbox item to pending with
  bounded exponential backoff and jitter.
- Authorization, tenant-scope, schema, and digest conflicts are permanent and
  quarantined for operator action.
- Local work is never deleted merely because cloud delivery fails.
- Acknowledgement is persisted before local retention policy may consider an
  artifact delivered.
- An idempotency receipt or compact tombstone cannot expire while its original
  operation remains eligible for retry. Exact retention and compaction periods
  are Phase 1 persistence details, but they must preserve that invariant.
- Outbox backlog, oldest-item age, quarantine count, and last successful sync
  are health signals. They do not send heartbeat SMS.

## 11. Phase 1 acceptance tests

Phase 1 must prove:

1. A timeout after cloud commit followed by retry produces one cloud effect.
2. Concurrent delivery of the same outbox ID produces one effect and identical
   acknowledgements.
3. The same outbox ID with different bytes/digest is rejected and quarantined.
4. Tenant/agent/camera scope mismatch is rejected without disclosing another
   tenant's record.
5. Event metadata can wait visibly for evidence; evidence is complete only
   after digest verification and manifest commit.
6. Agent restart resumes pending items with their original IDs.
7. Independent reprocessing runs remain separate cloud events even when their
   `source_asset_id` and configuration hash match.
8. A changed configuration remains traceable and never mutates earlier event or
   evidence semantics.
9. RTSP reconnect creates a new stream session and cannot continue an old
   tracker/occurrence across the gap.
10. Future notification fixtures prove that provider retry/callback replay
    converges on one intent and that health state cannot create an intent; Phase
    1 tests only the contract boundary and do not send SMS.

## 12. Deferred decisions

Phase 1 may choose concrete PostgreSQL tables, object-key layouts, retry
intervals, and API transport details. Those choices must preserve the invariants
above. Semantic historical-replay deduplication, cross-run occurrence matching,
and production RTSP execution are not Phase 1 synchronization requirements.
