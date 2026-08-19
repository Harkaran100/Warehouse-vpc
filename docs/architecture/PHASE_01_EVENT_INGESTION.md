# Phase 1 Idempotent Cloud Event Ingestion

**Implements:** P1-030
**Depends on:** P1-008, P1-021, and P1-029
**Governing decisions:** TD-013 and the identity and delivery-retry contract

## Boundary

P1-030 accepts authenticated `event.lifecycle` metadata once into the cloud.
It creates no object-storage grant, accepts no evidence bytes, and does not run
the edge dispatcher, backoff, or quarantine workflow. P1-031 owns bounded
evidence-object delivery; P1-032 owns durable edge-outbox dispatch and
reconciliation.

The resulting cloud event is explicitly `AWAITING_EVIDENCE`. It is not a
complete review package merely because its lifecycle metadata was accepted.

## Two receipt layers

P1-021 and P1-030 intentionally retain different records:

- `agent_request_receipts` proves that the mTLS-authenticated request envelope
  was accepted by the trust gate and classifies message replay safely.
- P1-030's `idempotency_receipts` and immutable `event_lifecycle_receipts`
  prove that the event effect itself committed and retain its original logical
  acknowledgement.

The first record is not evidence that event persistence completed. An
interruption after P1-021 has stored its receipt but before P1-030 begins is
safe: a retry is a legitimate authenticated operation retry, and P1-030 still
performs its feature transaction. Feature code must therefore never use
P1-021's `should_execute` flag as a reason to skip its idempotent persistence.

## Authenticated operation and response

The service validates the version-1 `event.lifecycle` envelope, requires its
operation identity to equal its payload `outbox_item_id`, and delegates
certificate status, broker-topic binding, freshness, replay classification, and
installation-scope derivation to `AgentRequestAuthenticator`. The AWS IoT
mTLS/MQTT request path remains the approved agent transport; payload scope is
validated against the paired certificate-derived installation scope and is not
an authority source.

`event.lifecycle_result` is the cloud-to-edge response contract. It binds the
request message ID to the stable outbox ID, event ID, accepted lifecycle
transition, and `AWAITING_EVIDENCE` state. Retried deliveries receive the same
logical acknowledgement; a new response envelope nonce does not create another
event effect.

## Atomic persistence and ordering

One tenant/facility-scoped PostgreSQL transaction does all of the following:

1. Inserts the camera-scoped shared idempotency identity: outbox ID, complete
   scope, operation kind/schema, and canonical payload digest.
2. Inserts or advances the compact `event_lifecycle_events` current projection.
   Event provenance—installation, camera, run, optional configuration, source
   or stream identity, occurrence time—is immutable.
3. Inserts an append-only `event_lifecycle_receipts` record that is both the
   transition history and the durable original acknowledgement.

At transaction entry, a transaction-scoped advisory lock over the facility and
outbox ID serializes concurrent deliveries of the same logical operation. The
second delivery therefore reads the first transaction's durable receipt instead
of racing its effect creation; unrelated operations remain independent.

Database uniqueness covers the outbox ID and the pair `(event_id,
transition_version)`. The current projection has an immutable-coordinate
trigger and a forward-transition trigger. A valid later version may advance the
current lifecycle state. A duplicate, delayed, changed, or backward transition
cannot overwrite it.

P1-031's forward-only migration replaces the current `AWAITING_EVIDENCE`-only
database guard with verified/failed evidence-state rules. It preserves the
immutable event coordinates and no-backward-lifecycle rule while allowing the
separate evidence state to change without inventing another lifecycle
transition. See [`PHASE_01_EVIDENCE_OBJECT_DELIVERY.md`](PHASE_01_EVIDENCE_OBJECT_DELIVERY.md).

For an existing outbox ID, P1-030 compares scope, camera, operation kind,
schema version, and canonical digest. Exact equality returns the persisted
receipt. Any difference is an integrity conflict with no cross-tenant detail.
The future P1-032 dispatcher classifies such permanent failures for local
quarantine.

## Migration and verification

Forward-only migration `p1_030_001` adds the current event projection and
append-only receipt tables, their foreign keys, check constraints, uniqueness,
and guard triggers. It is additive to the P1-029 manifest provenance migration.

Docker-backed PostgreSQL tests cover normal and concurrent duplicate delivery,
lost-response retry, interruption after generic authentication receipt,
changed digest and scope denial, camera ownership, valid forward transition,
backward-transition rollback, migration-chain upgrades, metadata parity, and
the migration CLI. Contract tests cover the registered response contract.

The current macOS editable-virtualenv visibility issue remains a development
host prerequisite: use the documented complete `chflags nohidden` repair. The
Docker suite uses an explicit temporary source path only when the managed host
continues to mark that path hidden; this is not an application fallback and does
not affect CI or the future Linux/CUDA deployment.
