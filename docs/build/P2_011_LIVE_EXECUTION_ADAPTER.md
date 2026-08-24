# P2-011 — Continuous live-shadow execution adapter

**Status:** Implemented locally; P2-012 owns durable live-event and evidence
finalization, P2-013 owns the opt-in developer overlay, and P2-015 owns remote
control/recovery delivery.

## Purpose and boundary

P2-011 adapts one already-admitted live source to the existing edge supervisor.
It is the local execution boundary between P2-010's protected source admission
and later evidence/status/control integrations. It accepts decoded synthetic
frames through an injected process-local source seam; it does not accept a URI,
credential, browser command, cloud request, or camera connection directly.

The adapter requires explicit acknowledged `SHADOW` state before starting its
processing run. A stream session is durable only after the first fresh frame
matches the immutable configured frame space. It reuses the existing MPS host
admission, tracker reset contract, stateful evaluator shape, JPEG evidence-ring
seam, bounded supervisor lifecycle, and durable P2-009 run/session/gap state.
No CPU fallback exists.

## Observation boundaries

- A source loss, stale frame, authenticated-source failure, shutdown, or
  configuration replacement cannot leave an active session claiming coverage.
  A valid reconnection receives a new run, stream-session identity, tracker
  generation, evaluator, and evidence ring.
- The adapter has a small latest-frame queue. A decoder may supply a bounded
  batch; when it outruns inference, the oldest pending frames are discarded
  rather than causing unbounded lag or a busy loop.
- Every incoming frame must equal the configured frame space. A mismatch ends
  any existing session with a `RESOLUTION_CHANGED` gap, blocks the
  configuration, and never scales zones or infers the mismatched frame.
- A configuration replacement is rechecked both before and immediately after
  detector work. This prevents evidence or a candidate from crossing a control
  boundary that arrived while detector work was in flight.

The P2-009 durable session vocabulary records a local process stop as
`SHUTDOWN`; its corresponding coverage gap remains the contract-level
`AGENT_OFFLINE` fact. This is an explicit compatibility bridge, not inferred
coverage.

## Time and callbacks

Candidate callbacks receive an aware occurrence instant and a monotonic timing
coordinate inside a process-local observation that is bound to the active
scope/run/session and current evidence ring. P2-012 may consume that ring only
to make a triggered artifact; it never reaches persistence or an outbound
callback. A missing/excessive clock-offset estimate, non-advancing monotonic
coordinate, or wall-clock advance inconsistent with monotonic time enters the
bounded `CLOCK_UNTRUSTED` callback state. No frame in that state reaches the
evaluator. Tracker/evaluator/ring state reset when time becomes unsafe and when
it becomes trustworthy again, so no candidate may span that discontinuity.

The only remote-capable callbacks remain allowlisted safe states and P2-012's
durable result path. P2-011 itself persists neither pixels nor evidence output,
opens no listener, and has no browser, cloud, or real-camera path. P2-013 adds
only an optional process-local post-inference visualizer.

## Verification

Synthetic fake-source tests cover supervisor execution, one uninterrupted
connection/one session, shutdown closure, reconnection gaps/reset, stale retry
exhaustion and backoff, MPS failure without source open or CPU fallback,
resolution block, bounded queue discards, clock offset plus forward/backward
jump suppression, and a configuration replacement during detection. Focused
Phase 1 supervisor and P2-009 state regression tests are run alongside this
ticket's tests. No actual source, credential, endpoint, footage, or AWS action
is used.
