# Phase 1 — Agent trust lifecycle

**Implements:** P1-022
**Depends on:** P1-021
**Governing decisions:** HD-006 and TD-004

## Purpose

P1-022 establishes the cloud and edge lifecycle state for the one AWS IoT
X.509 identity assigned to each installed edge instance. It keeps the durable
logical `site_agent_id` separate from an `agent_installation_id`: normal
certificate rotation retains both identities, while a deliberate
reset/re-enrollment creates a new installation identity and preserves the
logical agent history.

There is no new unauthenticated edge endpoint. Enrollment remains the narrow
HTTPS bootstrap exception; lifecycle messages use the P1-021 outbound mTLS
trust channel and the broker-derived principal is authoritative.

## Administrative actions

Organization Administrators and authorized Site Administrators may perform the
facility-scoped `pairing.rotate` and `pairing.revoke` actions. Each action uses
the existing protected-action executor and creates an append-only audit event.
The later administration UI owns presentation; this ticket owns the domain
actions and their safe failure behavior.

## Rotation

Rotation is administrator initiated in Phase 1; there is no unattended
calendar scheduler. The edge generates a fresh P-256 key locally and retains
it under a staged Keychain reference before asking the cloud to issue a
replacement certificate. The cloud validates the CSR, creates an inactive AWS
IoT certificate, records its public ARN/principal in PostgreSQL, and only then
activates it.

The intended successful rotation is:

```text
current ACTIVE certificate
       |
       +-- authorized rotation + fresh edge CSR --> ISSUED
                                                   |
                          activate new credential -+-> CUTOVER (15 minutes)
                                                         |
                       new mTLS connection proves key ---+-> ACTIVE (new)
                                                          +-> RETIRING (old)
                                                                  |
                                                       AWS disable succeeds
                                                                  v
                                                            RETIRED (old)
```

The new certificate is eligible only during the fixed 15-minute `CUTOVER`
window; the current certificate remains active until the replacement proves
itself. The cloud authorizer rejects an expired `CUTOVER` certificate even if
AWS cleanup has not yet completed, so an unconfirmed replacement never gains
an indefinite second authority. A lost response or provider failure leaves
durable `ISSUED`/`RETIRING` state and is retried with the same CSR and operation
identity. A suspected compromise is not rotation: it uses immediate revocation
without an overlap.

The edge copies the current credential into
`DEVICE_PREVIOUS_PRIVATE_KEY`/`DEVICE_PREVIOUS_CERTIFICATE` before changing
either active slot. It keeps both the previous and
`DEVICE_NEXT_PRIVATE_KEY`/`DEVICE_NEXT_CERTIFICATE` material until cloud has
confirmed retirement. The immutable SQLite receipt stores only operation ID,
public certificate principal, digest, cutover expiry, and time; a lost
confirmation response therefore resumes that exact operation instead of issuing
a second replacement. SQLite never holds private-key or certificate bytes.

## Revocation, reset, and re-enrollment

Revocation first changes the cloud installation state to `REVOKED`. P1-021
then denies every config, credential, upload, and heartbeat request immediately
from PostgreSQL, regardless of the timing of AWS IoT propagation. Public
certificate records move to `REVOKING`; each explicit lifecycle reconciliation
attempt disables their AWS IoT certificates and then records `REVOKED`. An AWS
interruption is visible and retryable, never a reason to restore cloud
authority. The later operational-readiness section states the missing worker
responsibility explicitly.

Only after the edge has received the cloud-confirmed revoked state may an
explicit local factory reset remove protected keys/certificates and the local
database. It creates a new unpaired `agent_installation_id`. An administrator
then creates and confirms a fresh challenge for the same logical
`site_agent_id`; a facility reassignment remains the separately audited
revoke-and-pair exception. Offline paired reset is refused.

## Implementation boundary and operational readiness

The repository provides the durable cloud lifecycle service, AWS IoT
certificate provider operations, the P1-021 authorization rule, protected edge
storage, and narrow `RotationTransport`/`RotationConfirmation` boundaries. It
does not add a general agent HTTP route: a deployment-specific MQTT client and
broker/Lambda composition implement those narrow boundaries using the existing
P1-021 trust channel. The test transport is deliberately local and does not
claim to prove an AWS IoT connection.

Before pilot use, an AWS integration environment must validate all of the
following with the deployed account, region, IoT Rule, Lambda, and real edge
client:

- a current certificate can submit the rotation CSR only in association with
  the separately authorized administrator action, without a new general agent
  HTTP endpoint;
- the new certificate can connect over its exact per-installation MQTT policy,
  submit the broker-authenticated confirmation, and receive only its own
  response, including an explicit mapping of cloud cutover expiry to
  `RotationConfirmation(expired=True)`;
- the old certificate is disabled in AWS IoT after confirmation, and a repeated
  deactivation is safe after a lost response or process interruption;
- an AWS outage leaves PostgreSQL fail-closed, records a retryable operation,
  and invokes `reconcile(operation_id=...)` until provider state converges; and
- alarms or an operator-visible queue identify `ISSUING`, `CUTOVER`,
  `RETIRING`, and `REVOKING` operations that exceed their expected age.

`reconcile()` is an idempotent service operation, not a deployed scheduler.
When revocation returns `complete=False`, the caller must retain the returned
operation ID and invoke reconciliation through an approved operational worker
or control-plane action. No background worker is supplied by this ticket.

## Cutover-expiry recovery

The 15-minute window begins only when cloud has durably activated the
replacement and marks the operation `CUTOVER`. An expired replacement is denied
by the P1-021 authorizer even if AWS IoT has not yet processed deactivation.
Cloud marks its certificate and operation `EXPIRED`; reconciliation disables
that provider certificate and retains a public `RETIRED` history record.

The lifecycle boundary exposes an explicit expired result for the P1-021
rotation adapter to carry to the edge. The deployment adapter must map cloud
cutover expiry to `RotationConfirmation(expired=True)`. The edge then restores
the protected previous pair into its active slots, removes the unsuccessful
next/previous staging entries, and reports a bounded retryable expiry outcome.
A new attempt requires a fresh administrator-authorized rotation; it cannot
silently create a replacement. If a stale operation is encountered when a fresh
rotation is requested, cloud similarly marks that replacement expired before
reserving the new operation. This preserves the former valid credential,
prevents indefinite overlap, and permits recovery without re-enrollment.

## Persistence and verification

The forward cloud migration adds public certificate history and durable
rotation/revocation operations. It backfills P1-021 confirmed pairings that
already had a provider principal. A legacy confirmed pairing without a
principal remains fail-closed and must re-enroll.

The edge migration adds immutable, secret-free rotation receipts. Current tests
cover authorization of the 15-minute cutover, old-certificate retirement,
expired-cutover provider cleanup and fresh rotation, protected predecessor
restore, durable fail-closed revocation during provider outage, protected local
staging, lost retirement confirmation, post-revocation factory reset, migration
continuity, replay protection, and secret absence from SQLite. Docker validates
PostgreSQL behavior; the AWS integration validation remains mandatory before
pilot use.
