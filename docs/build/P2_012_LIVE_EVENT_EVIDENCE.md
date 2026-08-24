# P2-012 — Live Event Evidence Finalization

**Status:** Implemented locally; P2-017 owns cloud delivery, while P2-015
owns supervisor-startup/control composition.

## Purpose and boundary

P2-012 turns one already gap-safe `SHADOW` violation from P2-011 into exactly
one local, triggered `EVENT_CLIP` effect. It is deliberately an edge-only
boundary: it creates no source connection, browser/API route, cloud request,
upload grant, or delivery retry loop.

The P2-011 callback now carries a process-local observation containing the
candidate, active scope/run/session coordinates, trusted occurrence instant,
monotonic coordinate, and current evidence ring. That object never enters the
database or outbox. The finalizer uses the ring only to encode the bounded clip
and retains no continuous frame sequence.

## Durable model

Forward-only edge migration `013_edge_live_event_evidence_finalization` adds
`live_event_evidence_finalizations`. Its immutable coordinates retain the exact
camera scope, processing run, stream session, configuration/semantic digests,
confirmation, procedure, profile, model/pipeline, occurrence time, and opaque
event/evidence/outbox identities. A candidate digest makes duplicate callbacks
converge to the same durable effect.

The state machine is intentionally small:

- `STAGING` — an identity is reserved locally, but no event artifact/outbox
  claim is publishable.
- `FINALIZED` — the exact event clip metadata and one existing
  `outbox_operations` record committed in one SQLite transaction; publication
  may then be completed or recovered.
- `BLOCKED` — an allowlisted safe reason is retained and no outbox item exists,
  or a previously committed outbox item is quarantined after artifact recovery
  proves it invalid.

The finalizer requires the active P2-009 monitoring session in both a current
snapshot and the final SQLite transaction. A session/configuration gap,
incorrect provenance, disk-reserve failure, insufficient ring frames, or
encoder failure cannot create a clip or outbox entry. `EVENT_CLIP` is the only
artifact kind, bounded to the existing 250 MiB synchronization maximum. The
founder-approved 30-day media and 12-month metadata policy is unchanged; this
ticket does not introduce a retention bypass.

## Atomicity and recovery

The annotated MP4 encoder writes to an event-specific staging directory. The
file is hashed and size-checked before the final local transaction records its
immutable manifest facts and inserts the existing `outbox_operations` item.
Only afterward is the directory atomically renamed into its final location.
This order means no cloud attempt can precede the local record, and a crash can
only leave either an unpublishable staging reservation or a committed record
with a recoverable staged clip.

`recover()` removes incomplete staging reservations as visible safe blocks. It
publishes a committed staging directory only after verifying its file hash and
size. A missing, tampered, symlinked, or otherwise unverified finalized clip
becomes a visible recovery block and its existing outbox item is quarantined.
P2-017 will add the compatible delivery handler; P2-012 never asks the Phase 1
dispatcher to send an unknown operation.

## Verification

The Phase 2 edge tests cover a controlled event, exact provenance, metadata-only
outbox, duplicate callback convergence, gap boundary, reserve failure, encoder
failure, insufficient frames, database interruption/recovery, and a tampered
artifact quarantine. Phase 1 edge outbox/evidence regression tests remain
unchanged and pass. All tests use synthetic frames and a fake encoder; no RTSP,
camera footage, AWS request, or browser path is involved.
