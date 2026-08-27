# P2-028 — Protected iPhone lab integration bridge

**Status:** Local implementation and protected connector check complete;
temporary AWS/UI physical workflow and teardown pending
**Date:** 2026-08-26

## Purpose and boundary

This implementation supplies the real decoded-frame connector that P2-010 and
P2-011 intentionally left injectable and composes the missing paired-cloud and
foreground-host bridges needed to exercise it. It does not by itself complete
P2-028: the temporary deployment, authorized UI-to-edge physical-source
exercise, interruption checks, evidence/review workflow, safe aggregate run
record, and teardown still remain.

The connector receives only P2-010's memory-only URI after current-credential,
private-LAN, port, DNS-stability, and numeric-address pinning checks. It uses
OpenCV's in-process FFmpeg backend and never launches a credential-bearing
subprocess. The URI has no public property or representation and is never
placed in process arguments, logs, fixtures, repository data, or diagnostics.

## Enforced connection and media policy

- The FFmpeg demuxer is opened with exact `rtsp_transport=tcp`,
  `allowed_media_types=video`, and `rtsp_flags=filter_src` options.
- FFmpeg rejects all non-video media before OpenCV stream enumeration or
  decoding. A camera may advertise audio, but excluded tracks are deliberately
  unavailable to the decoder and are represented as unobserved; the
  authoritative subscribed-audio count remains zero. Redundant OpenCV
  audio/video stream-selection parameters are not passed because the supported
  host's FFmpeg backend rejects those open parameters before connecting.
- Open and read timeouts are supplied to the FFmpeg backend and checked again
  at the protected boundary.
- The credential URI already contains only the admitted numeric address. After
  open, the connector compares this process's newly opened TCP socket with the
  exact pinned address and port. A missing, ambiguous, redirected, or
  substituted peer closes immediately and fails safely.
- H.264 is admitted. H.265, MJPEG, unknown codecs, malformed BGR frames, and
  any nonzero subscribed-audio result fail before live inference.

These options follow the official OpenCV VideoCapture timeout/audio-selection
properties and FFmpeg RTSP demuxer transport/media controls. They are applied
under a process lock because OpenCV exposes FFmpeg capture options through a
process environment setting; the prior environment is restored immediately
after open.

## Continuous execution and recovery

`ProtectedContinuousRtspSource` reuses the exact acknowledged immutable SHADOW
bundle, protected credential revision, private-address admission, peer check,
and media check on every open. It returns decoded BGR frames only through the
existing P2-011 process-local seam. It has no endpoint, audio, persistence,
browser, cloud-proxy, or discovery API.

The reconnect loop now checks configuration identity before every source open
and again after backoff. A replacement or pause therefore cannot reopen the old
source while disconnected. Source loss remains a bounded retry/gap; an
authentication failure and an invalid decoder remain safe terminal failures.

## Paired cloud and evidence bridge

The lab agent uses the installation's device certificate and private key from
the protected local secret store without writing a plaintext key file. AWS CRT
consumes PEM buffers directly on non-Apple hosts. On macOS, where Apple's TLS
backend requires a PKCS#12 path, the agent writes one randomly encrypted,
mode-0600 package and removes it immediately after the TLS context imports it.
It opens one outbound AWS IoT MQTT request/reply channel, subscribes only to the
installation's exact response topic, and publishes feature envelopes only to
its exact request topic. Health updates remain scoped to the installation's
device SHADOW. An IoT Rule base64-wraps the original request as a separate
field before supplying the authenticated certificate principal and topic to
the existing Lambda feature services, so payload keys cannot collide with
broker authority. Replies are
correlated to one request and reject oversized, malformed, conflicting, or
mixed-shape results.

Camera-secret delivery remains separate on HTTPS and never enters MQTT. The
device certificate authenticates to AWS IoT's credential provider, which
returns a 15-minute memory-only IAM session restricted to the API path
containing that certificate's AWS IoT ID. API Gateway verifies the signed
request and the application rechecks the same certificate's current paired,
active, scope, freshness, replay, rotation, and revocation state. The first
authenticated credential may provision exactly one scoped camera locally; a
second or conflicting camera is rejected before replacing a Keychain secret.
Pairing and certificate rotation also converge an existing per-installation
IoT policy to this authority before activating the certificate, so an upgrade
cannot silently reattach an obsolete default policy.
Configuration polling supplies the complete confirmed profile
document and exact fixed threshold content, and their canonical digests must
match the immutable references before monitoring can start.

Setup snapshots and triggered event clips use short-lived, exact-object S3
grants with pinned S3 hosts, required length/type/checksum/metadata/KMS headers,
and exact returned object-version verification. Event upload recovery queries
the exact object key and reconciles one matching immutable version before any
retry. The Lambda role has only the object, KMS, response-topic, and SHADOW
authority required by these paths. The private data plane continues to have no
NAT gateway. Deployment resolves and pins the account-specific ATS IoT data
endpoint, whose public DNS supplies IPv6 for the egress-only route; the generic
Botocore IoT data hostname is never used.

## Bounded foreground lab runner

`warehouse_vpc.edge.lab_runtime` composes installation pairing, credential
synchronization, setup polling/snapshot capture, live configuration, protected
RTSP, MPS-only tracking/evaluation, triggered evidence finalization, durable
outbox delivery, status, heartbeat, and cooperative shutdown for one camera.
It is an operator-controlled foreground process with a maximum duration, not a
production daemon or fleet scheduler. The local overlay is not constructed and
CPU fallback is unavailable.

The reviewed operator entry points are `make p2-lab-install`,
`make p2-lab-pair`, `make p2-lab-run`, and `make p2-lab-clean-revoked`.
Pairing prompts for its one-time
challenge without echo, retains it only in process memory, and remains open
until the administrator confirms the pending installation or the 15-minute
confirmation window expires. The same in-memory challenge then retrieves and
protects the issued device credential automatically; it is never written to
disk or printed. A paired installation can be revoked from the pairing list
even before it has reported platform health. No source URI or camera credential
is accepted on a command line. The run begins only after the temporary
deployment is made from a reviewed local checkpoint and the installation is
paired through the normal administration workflow.

Cleanup is deliberately separate from browser revocation. Only after the
website reports that exact installation's cloud revocation complete, a local
operator supplies the same installation ID and explicit confirmation to the
cleanup target. A dedicated lab-operation lock proves the foreground runner is
stopped. Cleanup then removes every old Keychain slot and the entire
marker-owned lab runtime; the cloud retains its revoked audit record. The
cleanup target is not a remote wipe and is never run as part of ordinary agent
startup.

## Verification

Synthetic connector tests prove numeric pinning, actual-peer matching,
redirect/port substitution rejection, TCP/video-only OpenCV options, disabled
audio processing, H.264/H.265 classification, setup and continuous frame
seams, timeout/error redaction, environment restoration, close behavior, and
safe continuous error mapping. The existing protected-source and execution
tests cover advertised-audio tolerance with zero subscriptions and
configuration replacement during reconnect.

The broader local suite also proves strict request/reply correlation,
certificate-scoped temporary-IAM response bounds, exact upload grants and
ambiguous-upload reconciliation,
database-backed setup-snapshot verification, complete configuration digest
authority, one-camera credential admission, W-SAF-004 evaluation, evidence
encoding/finalization, live boundary rechecks, bounded runner shutdown, and
least-privilege infrastructure policy. The complete Phase 2 contract, cloud,
edge, shared/security, web/browser, and infrastructure gates pass, as do strict
Linux/macOS type checks and the Phase 0 synthetic regression.

The controlled iPhone connector check passed on 2026-08-26. The connector
matched the actual TCP peer to the pinned target, admitted H.264 video at
1280x720, decoded 12 setup frames plus a continuous frame, and subscribed to
zero audio tracks. The stream was then closed. The first safe pre-network
attempt also exposed redundant OpenCV stream-selection parameters that this
host backend rejects; those parameters were removed while retaining FFmpeg's
stronger video-only admission, and the successful check was performed after
that correction.

No real endpoint, credential, image, footage, private camera detail, account
identifier, or deployment output is present in automated tests or this record.
The controlled connector check does not complete P2-028.

## Remaining acceptance work

1. Create a reviewed local checkpoint, revalidate the signed-in non-root AWS
   session, and run the deployment preflight.
2. Deploy the temporary development stack and run its synthetic verification.
3. Install/pair the foreground lab agent, then use the normal web UI for source
   test, explicit setup snapshot, zone/profile confirmation, and SHADOW start.
4. Observe MPS inference and one safe candidate/evidence/review flow, then run
   the approved source-loss/reconnect, restart, cloud-outage/retry,
   credential/configuration block, and explicit-pause checks.
5. Record only safe aggregate results, rerun the applicable local gates, and
   tear down the ticket-scoped AWS resources while preserving the separately
   approved reusable domain/bootstrap resources.
