# P2-014 — Outbound Setup-Operation Bridge

**Status:** Implemented locally with synthetic transport/source/capture seams.
It remains a bounded setup workflow, not an inbound edge API, browser control
channel, RTSP proxy, camera discovery mechanism, or preview system.

## Purpose and authority

P2-005 remains the cloud-owned, audited ledger for source-test and explicit
setup-snapshot requests. P2-014 adds the one authenticated path by which the
paired edge installation polls for its own oldest unexpired request and reports
its terminal safe receipt. The poll payload contains no camera or operation
selector; the cloud derives installation scope from the paired mTLS identity
and returns only that installation's work.

The browser still creates, reads, or cancels deferred work through P2-005. It
does not connect to the edge, invoke an execution method, receive an RTSP
value, or receive frame bytes. The bridge adds no listening socket, generic
command operation, direct URL, credential field, raw frame field, or
continuous-media route.

## Execution and recovery boundary

`LiveSetupOperationExecutor` reuses P2-009's per-camera durable receipt before
it opens the P2-010 protected source or calls the one-shot snapshot seam. It
then stores the exact terminal P2-004 result before reporting it. If a report
response is lost, a later poll reads and re-reports that canonical safe receipt;
it never reopens the source merely to retry cloud delivery. An interrupted
receipt with no terminal result is the only recovery case allowed to re-enter
the bounded execution path.

Before source work, the executor checks local live state. A camera that is
currently monitoring returns the allowlisted `CAMERA_BUSY` terminal receipt;
it does not create a second camera connection. Snapshot work additionally
rechecks the exact locally current credential revision. A replaced/revoked
credential, capture failure, encoder failure, or object-delivery failure is a
safe terminal `SOURCE_UNAVAILABLE` receipt with no evidence identity. A
successful snapshot seam returns only its already-verified evidence ID; it has
no raw-media return type. Its implementation is constrained to the existing
metadata-first `SETUP_SNAPSHOT` object/grant/verification/retention/playback
path, not the live event-evidence finalizer or a new uploader.

## Deliberate scope

The bridge is fully testable without a real camera: source and one-shot
snapshot capture are narrow injected edge seams. P2-027 supplies the approved
real iPhone lab-stream composition only after the local/AWS/security gates;
P2-014 does not open a physical source, embed an endpoint, or accept footage in
tests. P2-017 remains the owner of live-event exact synchronization, so this
ticket does not alter the existing event clip path.

## Verification

Focused synthetic tests cover empty polling, scope substitution, monitoring
exclusion, credential rotation before snapshot capture, capture/encoder/object
failure redaction, and lost-result delivery retry without a second source open.
The Phase 2 Docker PostgreSQL test exercises the P2-005 ledger's authenticated
installation-only oldest-pending selection and expiry behavior. Full Phase 2
edge and cloud suites run after the bridge; all use synthetic seams and no RTSP
endpoint, credential, browser video, or media fixture.
