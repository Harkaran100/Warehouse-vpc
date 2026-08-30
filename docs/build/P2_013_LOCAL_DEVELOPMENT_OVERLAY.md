# P2-013 — Local Development Inference Overlay

**Status:** Implemented locally. It is a development-host visualizer only; it
is not a product, cloud, browser, evidence, or final-acceptance feature.

## Purpose and opt-in

P2-013 provides the founder-approved HD2-002A calibration aid: a developer may
observe already-inferred frames with current detection/tracker labels,
confidence, and locally supplied zone context on the macOS development host.
The sole setting is `WAREHOUSE_VPC_ENABLE_LOCAL_DEVELOPMENT_OVERLAY`; it is
strictly `0` (the default) or `1`. No cloud configuration, API request,
browser route, persisted record, health payload, audit event, or environment
mode can enable it.

`LocalDevelopmentOverlay.from_environment()` makes this opt-in explicit for a
future local composition root. P2-011 accepts the adapter only as an optional
in-process dependency and remains overlay-free by default. Normal and final
acceptance paths therefore have no overlay dependency.

## Boundary and behavior

The adapter receives only one `Frame`, its already-produced
`TrackedDetection` values, and optional local `Zone` geometry. It has no
source-address, credential, configuration, network, logging, persistence,
cloud, browser, or outbox interface. Its concrete presenter is one OpenCV
desktop window; it opens no listener or socket and writes no preview media.

P2-011 hands a frame to it only after tracker/evaluator work and the final
configuration-boundary recheck. The adapter uses a daemon worker and a bounded
latest-preview queue (one item by default, at most four). `offer()` never waits
for drawing: disabled, busy, failed, closed, and slow conditions simply drop or
replace preview work. The original inference frame is never mutated by the
renderer, and no preview frame is retained after it has been drawn, replaced,
or closed.

Shutdown clears queued work, signals the worker, and makes a bounded best-effort
window close. Window, rendering, and overlay-callback failures are intentionally
silent local drops; they cannot alter inference, VPD candidates, evidence,
coverage, outbox state, or supervisor outcome.

The macOS P2-028 composition pumps only the desktop presentation on its main
thread because Cocoa windows cannot be created safely by the background
handoff worker. Inference still offers frames through the same bounded,
non-blocking latest-preview queue; rendering and display remain outside the
inference thread and have no authoritative effect.

## Verification

Synthetic tests prove default-off operation, strict explicit enablement,
in-memory rendering of zone/detection/class/confidence context, bounded
drop-first handoff, non-blocking behavior under a blocked window, closed/failing
window behavior, idempotent close, and P2-011 integration. They also verify
that a normal live run with the overlay creates no live evidence finalization or
outbox operation. Tests use fake windows and synthetic frames; no desktop,
RTSP source, credential, network, cloud, browser, or footage is used.
