# Phase 2 Live Contract Core

**Status:** Implemented by P2-004
**Authority:** [Phase 2 decision register](PHASE_02_DECISION_REGISTER.md),
[live vertical-slice plan](../build/PHASE_02_LIVE_VERTICAL_SLICE.md), and
[security verification matrix](PHASE_02_SECURITY_VERIFICATION_MATRIX.md)

## Purpose

`warehouse_vpc.contracts.live` is the compatibility-first, provider-neutral
wire vocabulary used by later Phase 2 cloud and edge tickets. It is deliberately
not an RTSP client, command endpoint, persistence model, object-upload path, or
browser API.

The separate `live-shadow.*` catalogue requires exact version `1` and the
`live-shadow.h264-no-audio`, `live-shadow.mps`, and `live-shadow.rtsp-tcp`
capabilities. `live-shadow.h264-no-audio` means the agent selects H.264 video
and has no subscribed or processed audio path; it does not require every camera
to omit audio from its RTSP advertisement. The catalogue therefore cannot
reinterpret the existing `configuration.bundle` version-1 `NON_LIVE`
representation. Existing Phase 1 configuration continues without any changed
fields or meaning.

## Immutable configuration identity

A `LiveShadowSemanticConfiguration` binds one complete `CameraScope`, one
credential revision, exact `FrameSpace`, immutable profile revision/hash,
W-SAF-004 shadow procedure revision/hash, evidence-policy revision/hash,
model/pipeline identity, and threshold-policy revision/hash. Its RFC 8785
SHA-256 digest is the semantic identity.

The executable bundle carries the complete confirmed location-profile document,
including its zones, frame space, source-test operation, setup-snapshot
operation, and verified setup-snapshot evidence identity. Its canonical digest
must equal the semantic profile reference. It also carries the exact fixed
Phase 2 W-SAF-004 threshold content; the evaluator may not infer either profile
content or threshold behavior from a digest, default in another component, or
mutable database lookup.

`ProcedureConfirmationReference` binds its operation identity to that exact
digest. `LiveShadowConfigurationBundle` rejects a mismatch, so changing the
camera, credential, frame space/profile, procedure, evidence, model/pipeline,
or threshold policy invalidates the prior confirmation. `desired_state` is
outside the semantic identity: a later `SHADOW`/`PAUSED` control bundle can
reuse a confirmation only when all semantic fields remain identical.

## Safe operational facts

The setup request/result models have an operation ID, complete camera scope,
terminal state, and bounded freshness. A source test can return only dimensions,
H.264, sampled count, and cadence; a snapshot can return only an `EvidenceId`.
Both model the explicit `CAMERA_BUSY` terminal result required when monitoring
owns the camera.

Camera observations retain requested, acknowledged, and observed state
separately. Coverage gaps make absent observation explicit, distinguishing
pause, configuration block, agent offline, source authentication, decode, and
source-availability failures. Live provenance uses the established processing
run, session, configuration, event, evidence, and outbox identities together
with exact profile/procedure/model/confirmation references.

## Negative boundary

There is intentionally no contract field for an RTSP URI, source URL, secret,
credential value, browser endpoint, frame/media bytes, display filename, cloud
resource identifier, audio, ONVIF, identity/facial recognition, training, or
continuous-video upload. Strict frozen models reject unknown fields, and their
safe errors are allowlisted by the existing contract layer.

The fixtures at `tests/phase2/contracts/fixtures/live_contract_core.json`
exercise happy, invalid, scope-substitution, oversized, redaction,
old/current/next capability, provenance, operational-state, and Phase 1
NON_LIVE compatibility cases. They use synthetic non-routable canaries only.
