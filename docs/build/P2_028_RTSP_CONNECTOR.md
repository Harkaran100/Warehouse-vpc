# P2-028 — Protected iPhone lab integration bridge

**Status:** Complete; controlled lab workflow verified, original resources
removed, and a later temporary follow-up deployment awaits guarded cleanup
**Date:** 2026-08-29

## Purpose and boundary

This implementation supplies the real decoded-frame connector that P2-010 and
P2-011 intentionally left injectable and composes the paired-cloud and
foreground-host bridges needed to exercise it. The original temporary
deployment, authorized UI-to-edge physical-source exercise, interruption
checks, evidence/review workflow, safe aggregate run record, and teardown are
complete. A later authorized temporary deployment was used for final
browser/recovery verification and remains subject to the same guarded cleanup.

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

The MQTT connection deliberately uses a clean session. After a provider
reconnect it restores the exact response subscription before releasing queued
work. Each asynchronous subscription completion is bound to the current
interruption generation, so a delayed acknowledgement from an older network
flap cannot reopen a newer interrupted channel.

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
production daemon or fleet scheduler. The P2-013 local overlay is not
constructed by default; the existing exact host-local opt-in may construct it
for controlled development diagnosis, and it remains disabled for final
acceptance. The foreground macOS loop pumps only that opt-in desktop presenter
on the main thread while inference continues through the bounded non-blocking
handoff. CPU fallback is unavailable.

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

## Controlled run result

The authorized AWS/UI-to-edge exercise passed on 2026-08-29. The normal web
workflow paired one foreground installation, stored one write-only camera
credential, admitted the private H.264 source with zero audio subscriptions,
completed a bounded source test and explicit verified snapshot, created and
confirmed an immutable named-zone profile, published PAUSED, and required a
separate SHADOW start. The MPS host acknowledged MONITORING without CPU
fallback. The local-only development overlay was used only for bounded
diagnosis and was disabled for final acceptance.

The safe aggregate local record contained nine bounded stream sessions totaling
about 99 minutes. Fourteen unique triggered event/evidence records finalized
about 94 seconds of bounded clip media. Cloud verification found fourteen
unique exact object versions, no missing version, fifty-six acknowledged
outbox effects, and zero pending effects. The review surface displayed only
verified retained evidence and accepted immutable human review. These are
workflow facts, not model-accuracy, precision, capacity, compliance, or pilot
claims.

Controlled source loss/reconnection, agent restart, configuration blocking,
explicit pause/restart, and cloud-connection interruption all behaved safely.
Source and agent interruptions opened explicit gaps and started new stream
sessions where required. During the cloud-only interruption, local monitoring
continued, durable effects became retryable, the clean-session MQTT response
subscription restored automatically, and the same foreground agent drained its
outbox without a restart, duplicate event, or missing object version.

The first independent review corrected four bounded defects: Secrets Manager
rollback authority, stale MQTT resubscription completion, adjacent-edge zone
retracing, and post-revocation operational refreshes. A second full-boundary
review then corrected the remaining failure-honesty and recovery gaps. A
candidate whose clip cannot be retained is now delivered as an immutable
event-only `FAILED` record with one bounded reason and remains in the report
denominator; it never receives a fake media manifest. Inference, evidence, and
unexpected runtime failures are separate visible safe-stop states, close their
session and coverage interval honestly, and prevent the exact failed
configuration from restarting until a newer audited SHADOW request exists.

Setup-snapshot delivery now journals one exact bounded JPEG before any remote
effect and reconciles lost upload or completion responses without recapturing
or creating an ambiguous object version. Media PUT clients ignore ambient
proxy and CA environment settings, and permanent safe cloud rejections are no
longer mislabeled as retryable transport loss. The browser now clears
sensitive drafts and visibly returns to sign-in after session expiry, keeps
rotation-required installations out of operational reads, displays bounded
failed-evidence counts, and reserves the loading cursor for work that is
actually running. Browser tests exercise the temporary-password challenge and
expired-session behavior. Real private endpoint text was replaced with named
synthetic documentation addresses, and the RTSP peer test explicitly preserves
fail-closed behavior when an unrelated connection makes peer attribution
ambiguous.

The fresh PostgreSQL migration test exposed and corrected one Alembic naming-
convention error before acceptance: the migration now replaces the exact
existing live-operation checks and preserves an unknown legacy failure reason
as unknown instead of inventing one. The final integrity pass also prevents a
terminal edge-declared evidence failure from later receiving an upload grant,
keeps completion races from overwriting that result, and maps permanent
completion failures to a bounded stop instead of an endless retry. It rejects
replay of a known older live configuration while exact-current redelivery
preserves the active run/session and newer audited rollback remains possible.
Replacement and restart close pre-first-frame runs, every already-detected
candidate receives a durable finalization attempt before a failure blocks the
configuration, and verified/expired setup JPEG bytes are securely removed from
the local SQLite store. The complete durable Phase 2 security and composed E2E
boundaries then passed: 20 contract, 76 cloud, 190 edge, and 28
shared tests; the full 12-test web unit and 10-test browser suites; and all 28
infrastructure tests. They also passed 349 Phase 1 cloud tests, 308 Phase 1
edge/contract/shared tests, 274 Phase 0 unit tests, the real MPS host gate,
Linux/macOS type checks, dependency audits, repository/generated-artifact
secret scans, CI policy checks, OpenAPI generation, and AWS policy synthesis.

Two final follow-up corrections were then verified. Status-driven browser
polling now refreshes pairing, setup operations, configuration acknowledgement,
live state, health/coverage, and review totals without manual page refreshes,
while hidden tabs suspend requests and explicit security actions remain manual.
Expired unconfirmed pairing attempts now recover atomically when the same
installation submits a new valid challenge. The UI derives and displays the
expired deadline honestly, removes the stale confirmation action, and performs
a targeted pairing refresh if confirmation loses a race with expiry. Active
pending, paired, revoked, and rotation-required states remain fail-closed. The
focused real-PostgreSQL pairing suite passed all 15 scenarios, all 16 browser
scenarios passed, and the complete repository gate passed. The final
implementation head is `760358e`; it is pushed and locally verified but was not
deployed for another manual repetition of the already-covered expiry path.

## Cleanup and retained inputs

The camera credential and installation were revoked through the normal web
workflow. Read-only provider checks confirmed that the secret was absent and
the certificate inactive before the exact certificate and per-installation IoT
policy were removed. The marker-owned local runtime, Keychain slots, event
clips, and temporary operator helpers were then deleted. The guarded AWS
teardown emptied the three exact application buckets and deleted only the
temporary application stack.

Post-teardown verification confirmed that the original application stack and
temporary `app`/`agent` DNS records were absent. A later temporary application
deployment supported final browser/recovery checks and awaits guarded cleanup;
its exact provider state must be reverified immediately before that cleanup. The
registered domain, public hosted zone, reusable two-name certificate, deployment
bootstrap, and account budget alert remain intentionally preserved. No real
private camera/RTSP endpoint, credential, image, footage, private camera detail,
account identifier, or deployment output is present in automated tests or this
record. P2-029's authorized fixed-camera eight-hour exercise remains separate
and was transferred intact to Phase 3 entry under ED2-002, then reassigned by
ED2-003 to the Phase 8 pre-pilot qualification on
2026-08-30; it was not passed or waived.
