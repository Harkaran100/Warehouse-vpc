# Phase 1 Atomic Pairing Challenges

**Ticket:** P1-019  
**Date:** 2026-08-17  
**Status:** Implemented and verified  
**Governing decisions:** HD-006 and TD-004 in
[`PHASE_01_DECISION_REGISTER.md`](PHASE_01_DECISION_REGISTER.md)

## Purpose and boundary

P1-019 implements the cloud half of confirmed pairing. An authorized facility
administrator creates a high-entropy challenge for one logical site agent. An
unpaired installation submits that challenge, its fixed installation identity,
and a canonical DER certificate-signing request. The cloud derives tenant and
facility authority exclusively from the stored challenge, creates one pending
binding, and waits for an authorized administrator to confirm it.

An unpaired installation has no tenant authority. This does not mean pairing is
available without a customer or facility: the challenge is created only within
an authenticated facility scope. It means the edge submission never supplies or
selects that scope. Cameras are facility-owned siblings of site agents and are
not a prerequisite for pairing.

P1-019 does not add edge execution, local private-key storage, network
transport, certificate authentication, IoT policy attachment, camera/RTSP
authority, revocation, or re-enrollment UX. Those remain P1-020 through P1-022
and their owning tickets.

## Lifecycle and policy

```text
ACTIVE --valid CSR--> PENDING --authorized confirm--> CONFIRMED
  |                       |
  | 15-minute expiry       | 15-minute confirmation expiry
  v                       v
EXPIRED                 EXPIRED

ACTIVE --five invalid CSR attempts--> LOCKED
```

- A challenge expires 15 minutes after creation. A pending confirmation expires
  15 minutes after successful consume.
- Five invalid CSR submissions against one active challenge lock that challenge.
  Unknown, expired, consumed, locked, and wrong-installation submissions share
  one non-disclosing rejection.
- `LOCKED`, `EXPIRED`, and `CONFIRMED` challenges never reopen. An authorized
  administrator creates a fresh challenge when another attempt is appropriate;
  there is no developer unlock or permanent account/facility/install ban.
- The submitted CSR is cryptographically parsed as DER and its signature is
  verified before it can create pending state. The challenge itself is stored
  only as a SHA-256 digest and is never placed in audit payloads or errors.
- A pending expiry returns the installation to `UNPAIRED`, still without tenant
  coordinates, so the same locally-held installation identity can use a fresh
  challenge. No tenant authority survives expiry.

`SELECT ... FOR UPDATE` serializes each digest's consume/expiry transition.
Retrying the same challenge with its bound installation returns the durable
pending result; after confirmation it returns the same durable certificate and
endpoint result. A different installation receives only the generic rejection.
This covers a response lost after commit without consuming another challenge or
creating a second installation binding.

The 15-minute lifetime controls challenge activation and pending confirmation.
After confirmation, a same-installation retry is not a new challenge consume:
it is an idempotent retrieval of the already stored public result needed to
recover an interrupted response. It cannot alter scope, issue another
certificate, reveal private material, or work for another installation.

## Confirmation and certificate boundary

Only a current organization or site administrator with the facility-scoped
`pairing.confirm` action can confirm a pending binding. The confirmation action
is audited against the facility, including expiry processing, so its audit target
remains tenant-scoped even when expiry correctly removes the pending binding.

The `DeviceCertificateIssuer` boundary accepts only the stored public CSR and
returns public certificate material plus a validated control endpoint. The
production `AwsIotCertificateIssuer` invokes AWS IoT Core's
`create_certificate_from_csr`; it accepts no caller-provided certificate or
endpoint. One certificate is issued after administrator confirmation and its
durable pairing result is returned on retry. Edge private-key generation and
protected receipt are deliberately P1-020 responsibilities.

The local P1-006 Docker environment does not emulate AWS IoT Core. P1-019
therefore verifies the production adapter's request/response boundary with a
deterministic issuer in Docker-backed PostgreSQL lifecycle tests; it does not
claim a LocalStack IoT integration.

## Persistence and verification

`pairing_challenges` is an additive, forward-only PostgreSQL migration
(`p1_019_001`). Its state-field constraints prevent a challenge from retaining a
CSR, installation identity, certificate, or endpoint in an incompatible state.
The only unscoped database transaction is named `pairing_transaction`: it may
lock a digest, derive scope from its record, and create/reset a pending
installation. Ordinary repositories remain organization/facility scoped.

Docker-backed tests cover normal confirmation, sequential reuse and
same-installation retry, concurrent consume and confirmation, exact active and
pending expiry boundaries, recovery with a fresh challenge after expiry or a
challenge lock, five-attempt lock enforcement in both service and database,
wrong-facility confirmation, generic provider failure with safe retry, the AWS
IoT request shape, and response-loss convergence. Static checks cover the Linux
and macOS type targets.
