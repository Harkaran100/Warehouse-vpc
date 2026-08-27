# Phase 1 Paired-Agent Credential Delivery

**Implements:** P1-027
**Depends on:** P1-014, P1-021, P1-026
**Status:** Implemented locally; corrected AWS IoT temporary-IAM deployment validation is owned by P2-028
**Governing decisions:** HD-007, TD-004, and TD-005 in
[`PHASE_01_DECISION_REGISTER.md`](PHASE_01_DECISION_REGISTER.md)

## Boundary

P1-027 delivers one current RTSP credential only to the confirmed paired
installation for its camera. It does not open an RTSP stream, test a camera,
make credentials readable by a browser, or implement rotation/revocation
removal; Phase 2 and P1-028 own those boundaries.

AWS IoT MQTT remains the authenticated control channel, but it never carries an
RTSP secret. The one credential-delivery request and the resulting plaintext
are carried only by the dedicated HTTPS boundary:

```text
edge certificate -- mTLS --> AWS IoT credential provider
                                   |
                                   +--> 15-minute certificate-scoped IAM session
                                                |
edge installation -- signed HTTPS --------------+--> credential endpoint --> Keychain
                                                       |
                                                       +--> active paired-cert/scope gate
                                                       +--> pinned Secrets Manager version
```

`credential.delivery` is an authenticated request envelope with only opaque
credential/camera IDs, complete claimed installation scope, replay coordinates,
and the agent capability advertisement. The generic AWS IoT Rule ingress
explicitly rejects that contract, preventing an accidental MQTT implementation.
The HTTPS response is a typed `CredentialDeliveryResponse`, not a cloud-to-edge
MQTT contract. Its Base64 secret field is hidden from model representations and
is decoded only at the local-secret boundary.

## HTTPS authentication and scope

The certificate-bound delivery path is deliberately not a human bearer route
and does not accept a certificate principal in a header or body. The agent
authenticates its existing installation certificate only to AWS IoT's
credential provider. AWS returns a 15-minute IAM session whose sole
`execute-api:Invoke` resources contain
`${credentials-iot:AwsCertificateId}` in the URL path for credential delivery
and lifecycle.

API Gateway requires SigV4 on both methods, disables its default endpoint, and
has an explicit resource-policy denial for every principal except the one
credential-provider role. The application requires that exact assumed-role
session and matching path parameter, then passes the certificate ID to P1-021's
existing gate. That gate still derives authoritative installation/facility
scope from `agent_device_certificates` and checks current pairing, active or
bounded-cutover state, envelope scope, freshness, and replay. A malformed,
unknown, revoked, wrong-scope, cross-certificate-path, or stale request fails
without target or secret disclosure. Temporary AWS secret material exists only
in process memory and is never written or represented. Certificate activation
also versions a drifted existing per-installation IoT policy before enabling
the certificate; unchanged policies are reused without producing versions.

## Version pinning and recovery

Before the cloud reads from Secrets Manager, it atomically writes one
`credential_delivery_receipts` row keyed by the edge's stable operation ID.
The row records only installation/facility/camera coordinates and provider
secret/version references. It contains no secret bytes.

The first request selects the active credential in the authoritative facility
and pins its exact version. A new message ID with the same operation and
canonical request reuses the receipt. Therefore, if the first HTTPS response is
lost and an administrator rotates the cloud credential before retry, the retry
receives the original pinned version, never an ambiguous newer value.

On the edge, SQLite first stores a non-secret `PENDING` delivery request with a
stable operation ID and canonical request bytes. After a valid HTTPS response,
the secret is written to the existing installation-scoped `RTSP_CREDENTIAL`
`LocalSecretStore` reference (macOS Keychain on the supported host), then the
non-secret received version is recorded in SQLite. A lost network response or a
failure after the protected write but before the SQLite receipt leaves the
request pending; retry reuses the exact operation and safely converges. A
completed local request does not contact cloud again. One local reference is
intentional for the approved Phase 1 one-camera host; P1-028 owns future
replacement/revocation/removal state.

Plaintext exists only during the Secrets Manager read, the protected HTTPS
response, and the immediate Keychain write. It is absent from SQLite,
configuration, provider-reference rows, audit payloads, safe errors, and model
representations.

## Verification and required deployment follow-up

Focused tests cover exact version pinning across rotation, unknown certificate
rejection, wrong IAM role and cross-certificate path denial, strict
camera/facility/install scope, MQTT rejection,
AWS Secrets Manager exact-version reads, response redaction, lost response,
and interruption after Keychain write before the SQLite receipt. Cloud migration
tests use Docker PostgreSQL and secret-adapter tests use the isolated synthetic
AWS Secrets Manager emulator. No test opens an RTSP connection.

Before pilot use, deploy and exercise all of the following with a real AWS
account:

- the AWS IoT credential-provider role alias with a 15-minute session and
  certificate-ID resource policy;
- the credential-delivery Lambda integration with only the exact route and
  Secrets Manager read permission required by the service;
- API Gateway IAM and resource-policy enforcement for active, revoked,
  rotated-cutover, cross-certificate, and unsigned requests; and
- the platform-specific AWS IoT credential-provider mTLS exchange using the
  Keychain-held private key without creating a plaintext key file, followed by
  a signed HTTPS delivery and lost-response retry.

Those are AWS/platform-composition checks, not a plaintext fallback or local
recovery defect. The local Docker environment intentionally does not emulate
AWS IoT credential-provider or API Gateway IAM behavior.
