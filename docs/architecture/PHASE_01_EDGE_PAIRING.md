# Phase 1 Edge Enrollment and Protected Pairing Receipt

**Ticket:** P1-020
**Date:** 2026-08-17
**Status:** Implemented and verified
**Depends on:** P1-014 and P1-019
**Governing decisions:** HD-006 and TD-004 in
[`PHASE_01_DECISION_REGISTER.md`](PHASE_01_DECISION_REGISTER.md)

## Purpose and boundary

P1-020 completes the edge half of confirmed pairing. It reuses the stable,
unscoped `inst_…` identity created by P1-014, generates its device key locally,
and sends a public proof of that key with the administrator-created challenge to
the P1-019 pairing service. The only agent-initiated HTTP operation is
`POST /api/v1/agent/enrollment` over HTTPS.

The route accepts the existing canonical `trust.enrollment_claim` envelope and
returns `trust.enrollment_result`. It has no human bearer dependency because an
unpaired installation has no tenant authority yet. The short-lived enrollment
challenge is the pre-pairing authority; P1-019 looks up its digest and derives
organization, facility, and logical-agent scope exclusively from its cloud
record. The edge request cannot select or claim those coordinates.

This ticket does not add mTLS request authentication, AWS IoT policy
attachment, control/health traffic, RTSP/camera authority, credential rotation,
or revocation. Those remain P1-021 and P1-022.

## Key proof and local receipt

The edge uses a locally generated NIST P-256 key. This is an implementation
choice within TD-004’s approved one-X.509-identity-per-installation policy; it
does not change the provider-neutral CSR contract. Its PKCS#8 PEM private key
is written only through `LocalSecretStore` under `DEVICE_PRIVATE_KEY`. The
canonical base64-DER CSR includes the opaque installation ID as its common name
and is the only proof sent to the cloud. No private key enters a contract,
SQLite, ordinary file, log, or error.

On `PAIRED`, the edge parses the returned certificate and verifies that its
public key exactly matches the locally retained key before it writes the PEM to
`DEVICE_CERTIFICATE` in the local protected store. The SQLite `pairing_receipts`
table contains only the complete cloud-derived scope held in
`agent_installations`, the non-secret control endpoint, certificate SHA-256,
and receipt timestamp. It never contains certificate bytes, a private key, or
the enrollment challenge.

## Recovery and lifecycle

```text
UNPAIRED --claim accepted--> PAIRING_PENDING --confirmed protected receipt--> PAIRED
    |                                 |                                      |
    | transport/lost response          | Keychain or SQLite failure             |
    +------------- retry same challenge+------------- retry same challenge ----+
```

The private key is generated and protected before the first network attempt.
The challenge is deliberately not persisted: it is short-lived secret input,
so a restart or ambiguous response is recovered by resubmitting the same
administrator-displayed challenge. P1-019 recognizes that same installation
and returns its already durable pending or confirmed result; this neither
consumes a second challenge nor creates a new installation identity.

For a confirmed result the write order is:

1. verify the returned certificate against the stable local key;
2. replace the Keychain certificate; then
3. in one SQLite transaction bind the immutable scope, set `PAIRED`, and insert
   the non-secret receipt metadata.

A failure before or during step 2 leaves no local paired state. A failure after
step 2 but before step 3 leaves an unpaired/pending local record with a safe
extra Keychain certificate; retrying the same challenge obtains the same cloud
result, replaces that identical public certificate, and commits the single
local receipt. The agent therefore never treats a database record as paired
without its protected credential, and it never records an unverified or
key-mismatched certificate as paired.

The installation lease spans key generation, outbound submission, Keychain
receipt, and the local SQLite transaction so two local processes cannot create
competing enrollment attempts. A paired installation validates that both
protected credential items and its immutable receipt remain coherent and then
returns the existing receipt without sending another enrollment request.

## Verification and operational note

Focused edge tests cover pending and confirmed lifecycles, lost network
response, Keychain failure, failure after Keychain-before-SQLite receipt,
certificate/key mismatch, stable CSR public key across retry, no challenge or
credential bytes in SQLite, and no second request after local pairing.
Cloud route tests cover canonical envelopes, scope derivation, typed pending
and confirmed results, non-disclosing rejection, and malformed input without
echoing a supplied challenge.

The current macOS host still has the documented Keychain `errSecParam` issue.
The P1-020 logic is tested against the existing fake Keychain boundary and
Docker-backed cloud environment. There is no plaintext fallback: a real macOS
pairing attempt remains intentionally blocked until that host prerequisite is
repaired and the native Keychain round-trip succeeds.
