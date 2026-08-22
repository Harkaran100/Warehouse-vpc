# Phase 1 Fixed Evidence Retention Enforcement

**Ticket:** P1-039
**Status:** Implemented and verified locally
**Last updated:** 2026-08-22
**Depends on:** P1-010, P1-011, and P1-031

## Purpose

P1-039 executes the fixed Phase 1 retention contract already established by
P1-011. It is a trusted scheduled cloud maintenance boundary, not a browser or
agent API. Every organization keeps the same immutable `FIXED_PHASE_1` policy:
verified evidence is application-accessible for 30 days and its authoritative
manifest metadata is retained for 12 calendar months. No organization override,
retention editor, training-consent path, or training pipeline is introduced.

P1-011's existing protected playback path continues to authorize and audit every
allowed evidence read before issuing a short-lived, exact-version grant. P1-039
does not duplicate that access path; it enforces the expiration and cleanup it
relies on.

## Scheduled deletion and reconciliation

One bounded run selects at most 200 due manifests across organizations. For each
candidate, it opens the normal exact facility scope before it changes state. The
forward-only lifecycle is:

```text
RETAINED -> DUE -> DELETING -> DELETED
                     \-> FAILED -> DELETING
```

The network deletion occurs outside the PostgreSQL transaction. This avoids
holding a database connection while waiting on S3 and leaves a durable
`DELETING` record for crash recovery. A later run resumes `DELETING` work; S3
deletion is idempotent. A bounded provider failure becomes `FAILED` with only
`STORAGE_UNAVAILABLE`, then is retried by a later pass.

The S3 adapter accepts only the manifest's validated opaque key. It lists and
removes every returned current/noncurrent version and delete marker for exactly
that key, page by page. A malformed response, unexpected key, pagination loop,
provider exception, or per-object delete error fails closed; it cannot broaden a
deletion to a prefix neighbour. This application reconciliation complements the
P1-011 bucket lifecycle rules for current versions, noncurrent versions, delete
markers, and abandoned multipart uploads.

## Metadata cleanup and historical receipts

Metadata is removed only after PostgreSQL has recorded `DELETED` and its fixed
12-calendar-month metadata deadline has elapsed. Cleanup is globally bounded,
but the deletion predicate is the exact manifest identity; it never accepts a
caller-supplied tenant or object key.

P1-031's `evidence_delivery_receipts` are append-only audit/idempotency history.
P1-039 removes only their foreign-key dependency on the removable manifest so a
receipt cannot block documented metadata expiration. The receipt table, its
append-only trigger, opaque evidence identity, and all other ownership foreign
keys remain intact.

## Verification

Focused coverage proves:

- temporary storage failure becomes visible `FAILED`, is retried, and reaches
  `DELETED`;
- a due object deletes only its exact key/version, while expired, already
  deleted metadata is purged;
- every listed object version and delete marker is removed across pagination;
- an unexpected key fails closed without any delete request;
- batch size is bounded; and
- migration head, every forward migration step, metadata parity, and the CLI
  migration path retain delivery receipts while releasing their manifest foreign
  key.

The established P1-011 authorization tests remain the evidence for audited
human playback access; this ticket deliberately adds no unaudited alternate
access mechanism.
