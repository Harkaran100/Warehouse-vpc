# Phase 1 Cloud Camera Credential Management

**Implements:** P1-026
**Depends on:** P1-010, P1-011, P1-017, P1-022
**Status:** Implemented and verified

## Boundary

P1-026 creates and replaces one cloud-managed RTSP credential per camera. It
does not test an RTSP endpoint, open a stream, deliver plaintext to the edge, or
implement revocation/removal; P1-027 and P1-028 own those boundaries.

The full RTSP URI, including username and password, is write-only secret
material. AWS Secrets Manager receives it through `CredentialSecretStore`.
PostgreSQL has only an opaque credential ID, current version, safe Secret
Manager references, bounded username hint, rotation time, and actor identity.
Configuration bundles retain only the credential ID.

## Authorization and API

Organization and site administrators use `credential.create` and
`credential.replace`. Each mutation verifies camera scope and persists metadata
and its success audit atomically. Audit payloads include only a classified
camera identity.

The human API has write-only POST and PUT credential routes. Responses use
`CameraCredentialMetadata`, which cannot represent an RTSP URI or secret value.
There is deliberately no credential GET/readback route. Even masked metadata
reads require current `camera.read` authorization.

## Rotation and failure handling

Creation allocates the opaque credential ID and version one. Replacement keeps
the ID and increments its version. If the cloud transaction cannot commit after
a new secret write, a new secret is deleted or a replacement's prior
`AWSCURRENT` version is restored. If that compensation itself fails, the API
returns a bounded failure rather than claiming success; operations must be
reconciled before retrying. Secret-store errors fail closed with no plaintext
database, file, log, error, or fallback channel.

Forward-only `p1_026_001` adds `camera_credentials`, with full scope foreign
keys and one credential metadata row per camera. P1-023 now accepts a
credential reference only when it is active in the same facility.

## Verification

Synthetic-canary tests prove authorized create/replace, versioning, denied
authority, URI validation, no API readback, metadata-only responses, migration
parity, and AWS Secrets Manager emulator storage. No test opens a camera
network connection.

P1-027 now owns the paired HTTPS delivery boundary; see
[`PHASE_01_CREDENTIAL_DELIVERY.md`](PHASE_01_CREDENTIAL_DELIVERY.md). Before
pilot use, validate deployed Secrets Manager IAM and the documented AWS IoT
temporary-IAM delivery composition with real device credentials. This is an operational
integration prerequisite, not a local code-recovery defect.

P1-028 now owns revocation, local removal, reassignment, and the final canary
verification boundary; see
[`PHASE_01_CREDENTIAL_LIFECYCLE.md`](PHASE_01_CREDENTIAL_LIFECYCLE.md).
