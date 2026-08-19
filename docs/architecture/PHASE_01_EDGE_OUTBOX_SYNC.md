# Phase 1 Durable Edge Outbox Reconciliation

**Ticket:** P1-032 — Reconcile the durable edge outbox
**Status:** Implemented and verified
**Depends on:** P1-016, P1-030, P1-031
**Governing decisions:** TD-013 and the identity and delivery-retry contract Sections 6–11

## Boundary

P1-032 is the paired edge delivery worker. It consumes the durable P1-015
event/evidence outbox, sends the P1-030 event contract, and sequences the
P1-031 evidence flow:

```text
event.lifecycle acknowledgement
        ↓
evidence.manifest acknowledgement + one short-lived PUT grant
        ↓
reconcile exact object version, or authoritatively prove absence → PUT
        ↓
durably enqueue evidence.upload_completion
        ↓
completion acknowledgement after cloud byte verification
```

It does not grant credentials, delete local evidence, send configuration
acknowledgements, or provide a generic file-transfer route. P1-025 retains its
specific configuration-acknowledgement adapter; P1-039 owns retention deletion.

## Durable state and crash recovery

Each dispatch attempt changes SQLite from `PENDING`/`RETRYABLE_FAILURE` (or a
retained crashed `IN_FLIGHT` row) to a numbered `IN_FLIGHT` attempt before it
does network work. A valid cloud acknowledgement is persisted in
`acknowledgements` and the item becomes `ACKNOWLEDGED` in the same SQLite
transaction. The original outbox ID and canonical payload are never replaced.

The forward-only edge migrations `008_edge_evidence_upload_recovery` and
`009_edge_outbox_wire_payloads` add `evidence_upload_progress` and the first
authenticated cloud payload for each legacy P1-015 item. Upload progress
contains only a manifest outbox ID, evidence ID, state, and eventually the S3
object version plus its separately durable completion outbox ID. The wire table
contains only the typed canonical payload/digest and contract coordinates. They
never store a presigned URL, object credentials, or a local file path.

P1-015 predates the authenticated synchronization contracts, so its immutable
local canonical record is source provenance rather than the exact cloud wire
payload. Before its first network request P1-032 creates and freezes the typed
wire payload. Every later retry restores those bytes rather than rebuilding
them from current agent state. In particular, an agent software/capability
advertisement change during an outage cannot change the cloud digest of an
already-created outbox item.

The key ambiguous boundary is a crash or lost response around an object PUT:

1. Before a manifest acknowledgement is durable locally, retry the same
   manifest operation; P1-031 returns the same logical acknowledgement.
2. Once it is durable, the dispatcher asks its transport to reconcile the exact
   manifest object. A returned version is used to create the completion item.
3. Only an authoritative `absent` result permits a new grant and PUT. A timeout
   or unavailable reconciliation result is retryable and never causes a blind
   re-upload.
4. The completion operation is a different logical effect, so it receives a
   new durable outbox ID. Its exact S3 version is frozen in its canonical
   payload before submission.

This gives at-least-once delivery with idempotent cloud effects: cloud exact
replay returns its original receipt, while local restart resumes the original
operation identities. Local evidence is retained throughout.

## Ordering, retries, and quarantine

An evidence manifest is deferred until its referenced event lifecycle item is
acknowledged. This prevents an orphaned object manifest from reaching cloud.
The dispatcher uses a configurable bounded exponential backoff: a five-second
initial delay, 20% positive jitter, and a fifteen-minute maximum delay. It does
not impose a permanent retry-count ban; connectivity can recover after a long
outage.

Network/service failures and an unavailable reconciliation authority are marked
`RETRYABLE_FAILURE` with a bounded next-attempt time. Local payload/path/digest
failures, malformed/conflicting responses, scope/schema/digest conflicts, and
remote terminal verification failures are `QUARANTINED` with a stable reason
and correlation ID. The item, local evidence, and immutable attempt history are
kept for operator action; no code path deletes them.

P1-015 also retains overlay, procedure, and location-profile sidecars for local
traceability. As specified by P1-029, they have no approved P1-031 cloud byte
representation. P1-032 therefore records their pre-existing outbox items as
`UNSUPPORTED_EVIDENCE_ARTIFACT` quarantine rather than inventing a generic
upload route or silently dropping them. Triggered `video/mp4` clips are the
currently dispatchable recorded-evidence kind; explicitly requested future
setup images require their own valid Phase 1 source/adaptation path.

## Transport and deployment boundary

`EdgeOutboxTransport` is the narrow paired-agent port. Its production adapter
must use the approved AWS IoT mTLS/MQTT request/reply path for the three typed
contracts and must expose the same exact-object reconciliation authority; it
must never put bucket credentials or a presigned URL into SQLite, logs, or an
unbounded generic API. The dispatcher is tested through this port so its crash,
network, and SQLite behavior is deterministic without pretending the local
Docker/fake environment is AWS.

Before pilot use, validate the deployed AWS IoT request/reply composition and
the reconciliation call with real mTLS plus S3 versioning/KMS. This is an
operational deployment verification, not a fallback or an unaddressed local
recovery defect.

## Verification

Focused edge tests cover:

- causal event → manifest → completion sequencing and all three durable local
  acknowledgements;
- lost PUT response followed by reconciliation without a second upload;
- a retry after an agent capability-version change reusing the first frozen
  typed wire payload byte-for-byte;
- bounded retry state; stable original IDs; restart-eligible work; and
  permanent remote/local conflicts;
- unsupported legacy sidecars becoming visible quarantine while their local
  bytes remain intact; and
- fresh and stepwise SQLite migration coverage, including the new progress
  table.

The focused suite, edge-store migration suite, lint, and Darwin type checking
pass locally. The full Phase 1 suite remains the integration gate.
