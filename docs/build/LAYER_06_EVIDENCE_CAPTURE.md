# Layer 6 — Evidence Capture

**Status:** Implemented; Phase 0 audit verified 2026-08-07

> **Schema-v5 trace amendment (2026-08-07):** each new evidence package includes
> `procedure.json` beside `location_profile.json`, and every lifecycle snapshot
> carries the procedure content hash and snapshot path. Schema-v4 packages
> remain readable with those fields explicitly unavailable rather than falsely
> reconstructed. A staged schema-v5 package is not recoverable as complete
> unless both immutable configuration snapshots are present.

## Purpose

Layer 6 turns a Layer 5 violation activation into one durable, reviewable event
with one short evidence clip. It deliberately keeps the real-world violation
lifecycle separate from the evidence-clip lifecycle:

- a violation may remain open after its review clip is complete;
- a video or camera source may end without proving that the violation resolved;
- missing footage must be labelled rather than presented as a normal exit; and
- a manager sees one clip, not separate activation and resolution clips.

The current v1 executable path still uses uploaded videos. The lifecycle and
bounded-memory design are intended for a future continuous RTSP source, where an
occurrence can last minutes or hours and the stream may disconnect.

## Implemented policy

The pilot defaults are:

```text
pre_roll_s = 5
post_resolution_s = 2
max_post_activation_s = 10
```

For a confirmed violation:

```text
requested_clip_start = max(source_start, entry_time - pre_roll_s)

target_clip_end = min(
    violation_resolved_time + post_resolution_s,
    violation_activation_time + max_post_activation_s
)
```

If the violation has not resolved, only the activation cap applies. With the
current three-second qualification threshold, the usual maximum clip duration is
approximately eighteen seconds: five seconds before entry, three seconds to
qualify, and ten seconds after activation.

The end rule gives the reviewer the shorter of:

- two seconds after the violation resolved; or
- ten seconds after it activated.

No periodic checkpoint clips and no secondary resolution clip are generated in
the pilot.

## Independent lifecycle fields

### Violation state

```text
OPEN
RESOLVED
OBSERVATION_LOST
```

`RESOLVED` means the rule engine concluded the occurrence stopped. In the
current within-zone v1 evaluator, this happens after the track has not been
observed for its configured gap tolerance. The reason is `TRACK_LOST`, and dwell
remains a lower bound because the precise physical exit was not observed.

`OBSERVATION_LOST` means the source ended, failed, or the agent shut down while
the event was still open. It must never be rewritten as `RESOLVED`.

Termination reasons currently include:

```text
TRACK_LOST
OBSERVED_EXIT       # reserved for an operator that can establish one
SOURCE_EOF
SOURCE_FAILURE
SHUTDOWN
PROCESS_RECOVERY   # interrupted process reconciled at next startup
```

The terminology is intentionally entity-neutral. Future procedures may monitor
vehicles, pallets, congestion, or another supported entity rather than a person.

### Evidence state

```text
CAPTURING
COMPLETE
TRUNCATED
FAILED
```

`COMPLETE` means the configured one-clip policy was fulfilled. A clip can be
complete while its event is still `OPEN`; reaching the ten-second cap is a normal
policy endpoint.

`TRUNCATED` means some requested footage was unavailable. The record states why:

```text
SOURCE_EOF
SOURCE_FAILURE
SHUTDOWN
BUFFER_TRUNCATED
```

`FAILED / PROCESS_RECOVERY` is reserved for a package that was published at
activation but whose process stopped before any valid clip could be finalized.
It remains auditable in SQLite but is excluded from the review queue because it
does not contain playable evidence. Recovery also reports this condition as an
operator-visible processing failure.

### Dwell state

```text
EXACT
LOWER_BOUND
```

`dwell_s` is calculated through `observed_through_timestamp_s`. EOF, a source
failure, shutdown, and the current track-gap resolution never fabricate an exit
timestamp. They produce a lower bound.

## Lifecycle sequence

At the activation threshold, Layer 6:

1. creates opaque occurrence/event IDs and a hidden same-filesystem staging
   directory;
2. durably writes the exact location-profile snapshot, activation overlay,
   `OPEN / CAPTURING` record, and SQLite-pending marker;
3. publishes the complete package with one atomic directory rename; and
4. returns that snapshot immediately so Layer 9 can persist it.

While the event continues, frames remain in the JPEG-compressed ring buffer.
Layer 9 sizes this buffer from the bounded policy instead of guessing a maximum
real-world dwell duration.

When the first clip endpoint is reached, Layer 6 writes one annotated MP4 to a
temporary sibling path, flushes it, and atomically renames it to `clip.mp4`.
A transition journal makes the clip/record boundary recoverable before the
record advances to `COMPLETE` (or `TRUNCATED`). If the violation is still open,
only lightweight lifecycle metadata remains in memory. Later resolution updates
the same event record atomically; it does not write another clip.

Active occurrence ownership and unfinished evidence work are separate. A
tracker ID maps only to the currently observable occurrence. As soon as that
occurrence resolves, Layer 6 releases the tracker ID and retains any remaining
post-resolution work by opaque event ID. A rapid re-entry that reuses the same
tracker ID can therefore create a new occurrence while the prior clip finishes.
The clips may overlap for context, but highlighting is limited to each
occurrence's own entry-through-last-observed interval so reused IDs do not make
the earlier occurrence appear to continue into the later one.

## End-of-source behavior

`EvidenceCapture.flush(final_timestamp_s, reason)` accepts:

```text
SOURCE_EOF
SOURCE_FAILURE
SHUTDOWN
```

The actual clip ends at the last available frame when the source stops before
the target endpoint.

| Source condition | Event state | Evidence state |
|---|---|---|
| Ends after rule resolution but before the extra two seconds | `RESOLVED` | `TRUNCATED` |
| Ends while the rule remains active | `OBSERVATION_LOST` | `TRUNCATED` |
| Ends after the ten-second clip cap | `OBSERVATION_LOST` if still open | remains `COMPLETE` |
| Decode or camera failure | `OBSERVATION_LOST / SOURCE_FAILURE` | available footage is retained |
| Planned agent shutdown | `OBSERVATION_LOST / SHUTDOWN` | available footage is retained |

A valid uploaded-video EOF and a decode failure remain distinct. Layer 2 reports
their different source outcomes; Layer 9 passes the matching reason into Layer 6.

For future RTSP operation, reconnection is a source-supervision concern. A gap
must not be hidden by stitching post-reconnect frames onto a pre-gap clip as if
the footage were continuous. Reconnection starts a new observation session.

## Durable storage contract

`EvidenceRecord` schema version 4 is an immutable snapshot of the current event
state. Multiple snapshots for the same event ID are expected lifecycle advances,
not separate events.

Layer 7 keeps one current event row for review and an append-only
`event_transitions` history. It permits only forward state changes:

```text
OPEN -> RESOLVED | OBSERVATION_LOST
CAPTURING -> COMPLETE | TRUNCATED
          -> FAILED (interrupted process with no finalized clip)
```

Identity, procedure/profile trace, entry time, activation time, and original
wall-clock anchor cannot change during an advance. A completed clip cannot be
replaced by a differently classified clip state.

The review queue excludes `CAPTURING` and `FAILED` rows. Managers receive a
single playable clip when evidence reaches `COMPLETE` or `TRUNCATED`; an
early-ending clip can be shown with a small “Footage ended early” indicator.

### Crash recovery and database acknowledgement

Every published snapshot carries `.store.pending.json` until Layer 9 confirms
that the exact `updated_at` version committed to SQLite. An older database
acknowledgement cannot clear a newer pending lifecycle snapshot.

At startup, Layer 6 scans the evidence root before new frames are accepted:

- advisory per-run leases prevent it from touching packages owned by another
  active worker;
- a complete hidden staging package is published; an incomplete one is moved to
  an `.orphaned--*` quarantine and reported;
- a pending clip/record transition is completed when its finalized artifact is
  present;
- a stale `OPEN` event becomes `OBSERVATION_LOST / PROCESS_RECOVERY`; and
- stale `CAPTURING` evidence with no valid final clip becomes
  `FAILED / PROCESS_RECOVERY` rather than masquerading as reviewable evidence.

Recovery returns every still-pending snapshot for immediate SQLite persistence.
This adds a few small journal writes and filesystem flushes at activation and
state transitions; it does not retain extra unbounded frames or whole clips in
memory.

## Files

```text
src/warehouse_vpc/evidence/model.py
src/warehouse_vpc/evidence/ring_buffer.py
src/warehouse_vpc/evidence/renderer.py
src/warehouse_vpc/evidence/clip_writer.py
src/warehouse_vpc/evidence/atomic_io.py
src/warehouse_vpc/evidence/run_lease.py
src/warehouse_vpc/evidence/capture.py
tests/test_evidence_capture.py
scripts/evidence_test.py
```

Each event package contains:

```text
<resolved-output-root>/<opaque-event-id>/
    clip.mp4
    overlay.jpg
    location_profile.json
    record.json
```

Raw procedure, camera, profile, tracker, timestamp, and customer-controlled IDs
are never used as filesystem path components. The output root is resolved once;
each `evt_<random-128-bit-id>` directory is resolved, checked to be an immediate
child of that root, and created with collision rejection.

Schema-v4 identity fields are:

```text
source_kind          UPLOAD now; RTSP reserved for the live source
source_asset_id      SHA-256 content identity for an uploaded recording
processing_run_id    unique processing attempt
stream_session_id    one future uninterrupted RTSP observation session
occurrence_id        logical occurrence, independent of tracker ID
event_id             opaque customer-facing event identity
track_id             run-local diagnostic metadata only
```

Renaming an upload does not change `source_asset_id`. Reprocessing it does create
a new processing run and new occurrence/event IDs. That is the accepted behavior
unless a future historical-replay product explicitly requires semantic
comparison across independent inference runs. Phase 1 idempotency applies to
retrying delivery of the same stable event/evidence operation, not to merging
separate reprocessing results.

### Encoded-clip validation

Before encoding, Layer 6 verifies that every selected frame is a non-empty BGR
`uint8` image with consistent dimensions, a strictly increasing frame index,
and a finite, strictly increasing timestamp. FPS and occurrence-highlight timing
must also be finite and internally consistent.

`write_clip` then encodes the private `clip.partial.mp4`, releases the writer,
and validates the result before publication. Validation requires a non-empty
file, successful reopen, the requested dimensions and FPS, and a complete
frame-by-frame decode with exactly the submitted frame count. A failed
validation removes the temporary file, leaves `clip.mp4` unpublished, and
surfaces a processing failure; the existing recovery journal preserves the
event without claiming reviewable evidence.

## Verified behavior

Synthetic tests cover:

- activation is emitted durably before clip completion;
- resolution plus configured post-roll;
- ten-second activation cap while an event remains open;
- exactly one clip across later lifecycle updates;
- valid EOF while an event is active;
- source failure while an event is active;
- EOF after resolution but before post-roll completion;
- lower-bound dwell semantics;
- missing pre-context caused by an undersized buffer;
- simultaneous tracks and cooldown re-fire collapse;
- rapid re-entry with a reused tracker ID creates a distinct occurrence while
  the earlier event finishes its post-resolution evidence;
- reused tracker IDs are highlighted only inside the matching occurrence
  interval in overlapping clips;
- malicious procedure IDs cannot escape the configured evidence root;
- same tracker/time inputs allocate different occurrence/event directories;
- upload content identity is independent of filename; and
- upload and RTSP session identity contracts cannot be mixed;
- a partially written initial package is never published and is quarantined on
  recovery;
- active-run leases prevent concurrent recovery from changing live packages;
- recovery refuses symlinked event packages outside the evidence root;
- stale captures become explicit failed recovery records;
- a crash after clip publication but before record publication completes from
  its transition journal;
- SQLite-pending markers survive until the exact snapshot is acknowledged;
- inconsistent frame shape/order/timing is rejected before encoding;
- a temporary MP4 must reopen with the expected dimensions, FPS, and fully
  decodable frame count before atomic publication;
- simulated silent frame loss and corrupt-output validation never publish a
  final clip;
- configuration immutability and non-finite-value rejection; and
- Layer 7 forward lifecycle persistence under one event ID.

The Layer 6 real-video check is `scripts/evidence_test.py --no-db`. The full site
agent check also verifies that all lifecycle snapshots reach SQLite immediately.

## Remaining Phase 0 hardening

No approved Layer 6 Phase 0 hardening item remains. Independent reprocessing is
intentionally a new processing result; exact delivery retries are owned by the
Phase 1 outbox/cloud idempotency contract.
