# P2-015 — Live Shadow Control and Recovery

**Status:** Implemented and verified locally with the P2-003 isolated Docker environment. P2-016 owns cloud camera-state/coverage reporting; P2-028 owns a real RTSP connector and controlled camera exercise.

## Purpose and boundary

P2-015 joins the separate P2-007 immutable desired-state ledger, P2-009 durable local state, and P2-011 continuous adapter without changing the Phase 1 `NON_LIVE` configuration protocol. A paired edge installation polls outward for its selected live bundle. The browser cannot contact the edge, select a camera for the edge, or open a source.

The edge stages the exact canonical secret-free bundle before it acknowledges or blocks it. It checks the advertised live schema/capabilities, current protected credential revision, disk/durability reserve, and MPS admission. A failure produces one allowlisted durable block; a partial start is impossible.

## Control and recovery policy

- `SHADOW` becomes eligible for a supervisor-hosted adapter only after the exact bundle is locally acknowledged.
- `PAUSED` is acknowledged but never admitted for automatic monitoring or restart recovery.
- A blocked bundle is not reported as active on the next poll. Once its prerequisite recovers, cloud redelivers the same immutable bundle for a fresh validation/acknowledgement.
- Restart recovery first closes interrupted state through `LiveEdgeState`, then revalidates the exact stored bundle before an adapter can be prepared.
- The local bundle copy is canonical and immutable, contains no RTSP value, credential material, media, or raw frame, and lets recovery avoid reconstructing semantics from mutable state.

## Verification

`tests/phase2/edge/test_live_control.py` covers acknowledged shadow admission, credential blocking/recovery, explicit pause non-resumption, and no-change polling. `tests/phase2/cloud/test_live_configuration_polling.py` uses isolated PostgreSQL to prove authenticated selected-bundle delivery and no-change convergence.

`make test-phase2 RUN_ID=<phase2-environment-run-id>` now requires and forwards the run ID to cloud tests, preventing accidental silent skips of Docker-backed coverage. The complete Phase 2 suite passed with 12 contract, 21 cloud, 83 edge, 14 shared, web, and infrastructure tests.
