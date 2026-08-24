# P2-009 — Durable Live Edge State

**Status:** Implemented locally; P2-010 owns source admission, P2-011 owns the
continuous adapter, P2-014 owns setup-operation transport, P2-015 owns live
configuration application/control, and P2-016 owns cloud reporting.

## Purpose

P2-009 extends the existing versioned `EdgeOperationalStore` with the minimum
secret-free facts needed to make a future one-camera live adapter restart-safe.
It neither opens a source nor starts monitoring. It supplies the durable
coordinates that later source, supervisor, evidence, outbox, and cloud-control
work must use rather than establishing a second store, outbox, or secret path.

## Durable boundary

Migration `012_edge_live_state` adds these forward-only local tables:

| Table | Retained facts | Deliberately excluded |
|---|---|---|
| `live_configuration_applications` | Immutable bundle/digest/confirmation/profile identities, requested state, and safe acknowledgement/block facts | Credential material, source address, polygon content, frames |
| `live_processing_runs` | Live run identity, configuration identity, lifecycle, and tracker generation | Inference/frame telemetry and model output |
| `live_stream_sessions` | One valid-observation session identity, run/configuration provenance, boundary/end reason | Media bytes and connection details |
| `live_coverage_gaps` | Explicit unobserved interval, prior session, and allowlisted reason | Any claim that a gap was observed normally |
| `live_setup_operation_receipts` | Idempotent setup-operation identity, request/result digest, and strict canonical safe result | URL, credential, raw frame, arbitrary diagnostics |
| `live_camera_operational_state` | Current bounded requested/acknowledged/observed state and active recovery coordinates | Browser authority, per-frame history, health history |

The generic Phase 1 `processing_runs` table remains unchanged. Its existing
recorded/evidence contract requires a stream-session coordinate when a row is
created, whereas the approved live design begins an adapter run before the
first valid frame creates a session. `live_processing_runs` models only that
missing live lifecycle; it does not create a parallel evidence or delivery
path. P2-012 will bind finalized live effects into the existing event/evidence
and durable-outbox transactions.

## Safety and recovery rules

- A live run requires a paired, provisioned camera and an acknowledged
  `SHADOW` application. A stream session requires that run and begins only at a
  valid-frame boundary.
- Ending a session atomically ends its run and opens at most one coverage gap.
  A later valid new session closes the gap. Tracking/VPD generation belongs to
  the ended session and is never restored.
- An explicit `PAUSED` acknowledgement remains paused across recovery and
  cannot start a run automatically.
- Restart closes every unclosed session with `RECOVERY_RESTART`, interrupts its
  run, leaves the gap open, and moves a previously acknowledged SHADOW request
  only to `SHADOW_STARTING`. A later adapter must revalidate before it starts a
  new run/session.
- An incomplete setup operation becomes `INTERRUPTED`, rather than appearing
  successful or disappearing. Exact duplicate operations and terminal receipts
  converge; materially different reuse of an opaque identity fails closed.
- A configuration block retains only one allowlisted reason:
  `CONFIGURATION_INVALID`, `CAPABILITY_UNSUPPORTED`,
  `CREDENTIAL_UNAVAILABLE`, `CONFIRMATION_STALE`,
  `PROFILE_FRAME_MISMATCH`, `HOST_ADMISSION_FAILED`, or `DISK_RESERVE_LOW`.
  Arbitrary diagnostic text cannot enter this persistence boundary.
- Configuration replacement closes an existing session before the replacement
  can enter `SHADOW_STARTING`; its revalidation interval is represented as the
  existing safe `BLOCKED_CONFIGURATION` gap reason.

All state-changing operations use the established immediate SQLite transaction
and foreign-key checks. The focused tests inject a failure at each transition
commit boundary and verify that SQLite rolls back the partial effect.

## Follow-on integration contract

Later tickets must call `LiveEdgeState.recover_after_restart()` during
supervisor-owned startup, not infer state from process memory. They may report
only `LiveRuntimeSnapshot`'s bounded facts through the existing outbound control
plane. No caller may treat a `SHADOW_STARTING` state as active monitoring or
reuse a previous stream-session/tracker identity after a gap.
