# Phase 1 Edge Recovery and Resource Diagnostics

**Ticket:** P1-016 — Add edge recovery and resource diagnostics
**Status:** Implemented
**Depends on:** P1-014 installation protection; P1-015 transactional local outbox

## Purpose

P1-016 makes a local edge restart explicit and safe. It preserves already
captured evidence and durable outbox work when the process is interrupted, the
local SQLite state is damaged or unsupported, or the protected state volume has
insufficient storage. It does not add cloud delivery, RTSP execution,
credentials, customer notifications, or automatic deletion/recovery that could
hide data loss.

## Startup assessment

The recorded-video command first reopens the protected installation through
P1-014. It then performs `assess_edge_startup` before starting the execution
adapter.

1. Check free space in the protected state volume before a new recorded-video
   execution begins.
2. Open the versioned operational store. SQLite's journal protocol recovers an
   interrupted transaction before schema/integrity validation is accepted.
3. Refuse a corrupted, legacy Phase 0, newer-schema, or otherwise unavailable
   operational database without replacing or deleting it.
4. Count retained pending/in-flight/retryable outbox operations and bounded
   undelivered health observations. P1-032 will later dispatch the exact same
   outbox identities; this ticket does not retry or acknowledge them.

The report is one of `ready`, `recoverable`, `degraded`, or `blocked`:

| State | Meaning | Execution action |
|---|---|---|
| `ready` | Valid store, sufficient reserve, no recovery condition | Start normally |
| `recoverable` | SQLite recovered a journal and/or retained outbox work exists | Start, preserve and report the condition |
| `degraded` | Valid store but the bounded undelivered health buffer is full | Start without discarding retained work; later health publisher reports the condition |
| `blocked` | Disk reserve is below policy, or store integrity/schema/opening is unsafe | Do not start a new workload |

The user-facing command prints stable path-free codes only. A corrupt database
is never renamed, overwritten, reset, or auto-repaired. The pre-existing
explicit migration backup/recovery mechanism remains the only supported schema
recovery path.

## Resource policy

The policy is code-owned, conservative, and injectable/configurable by the
deployment boundary:

- reserve at least **512 MiB** of free local disk before a new recorded-video
  execution begins;
- retain at most **240** undelivered health observations (about four hours at
  the approved one-minute cadence); and
- retain at most **1 MiB** of undelivered canonical health payload bytes.

The 512 MiB reserve is a safe development-host baseline rather than an
evidence-retention promise. Pilot hardware measurement can tune it without
changing event, evidence, outbox, or cloud identities. Evidence and outbox
records are never evicted to meet it. Phase 2's continuous RTSP runtime must
recheck reserve at its evidence-write boundary, including if evidence is placed
on a different volume; this recorded-video Phase 1 ticket intentionally does
not retrofit a per-frame/per-clip guard into the Phase 0 capture path.

The health buffer is intentionally lower priority than events. An insert that
would exceed either health bound fails with a stable capacity error and leaves
every undelivered row intact. Before adding a new observation, it prunes only
rows already marked delivered; it has no general deletion API. P1-033 owns its
versioned heartbeat payload and P1-034 its cloud projection; they consume this
bounded primitive rather than creating an unbounded heartbeat history.

## Diagnostics and privacy

`EdgeRecoveryReport.diagnostic_fields()` produces only the existing classified
observability vocabulary: schema version, runtime state, stable issue codes,
and aggregate counts/bytes. It contains no filesystem path, database error
text, credential, camera URL, frame, clip, raw payload, or customer input.
P1-017's explicit-request, bounded diagnostic package serializes these fields
through the shared redaction/classification boundary.

## Verified failure cases

Tests cover a real process interruption that leaves a SQLite journal, pending
outbox retention, low disk before database creation, corrupted database,
legacy Phase 0 database misuse, full health buffer, safe diagnostic
serialization, and bootstrap refusal without destructive replacement. The
full Phase 0 and Phase 1 suites remain the regression gate.

## Deferred work

- P1-032: network retry, acknowledgement durability, retry scheduling,
  quarantine, and outbox reconciliation.
- P1-033–P1-035: actual heartbeat payload production, cloud health projection,
  and UI health presentation.
- Phase 2: camera/RTSP disconnect detection and coverage-gap reporting.
- Phases 7–9: measured pilot reserve tuning, host backup/restore, candidate
  capacity, permanent-host acceptance, and automated update/rollback; Phase 12
  owns multi-site fleet hardening.
