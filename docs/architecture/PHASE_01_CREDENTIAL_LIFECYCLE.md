# Phase 1 Credential Rotation, Revocation, and Leak Verification

**Implements:** P1-028
**Depends on:** P1-017, P1-022, P1-027
**Governing decisions:** HD-007, TD-004, TD-005, and TD-011

## Boundary

P1-028 completes the Phase 1 RTSP credential lifecycle. It does not open an
RTSP connection, add automatic camera-side rotation, or store plaintext in a
database, configuration bundle, audit record, log, metric, diagnostic, support
export, or browser response.

Cloud credential replacement is administrator initiated. It creates a newer
Secrets Manager version under the same active credential identity. The paired
edge reconciles a no-secret lifecycle response over the P1-027
IoT-certificate-scoped HTTPS
boundary; if its protected local version is older, it performs the existing
version-pinned delivery and atomically replaces the Keychain item before
recording the new local metadata version.

Revocation first changes the cloud credential state to `REVOKED` in the
authorized/audited database transaction. Delivery—including a pre-existing
P1-027 delivery receipt—is then denied before a secret read. Provider deletion
is attempted only after this fail-closed state change and is idempotent on a
subsequent revoke/reconciliation attempt.

## Offline and local-removal policy

HD-007 requires the current macOS agent to keep its credential through a cloud
outage so local monitoring can resume after restart. Therefore P1-028 does not
invent a time-to-live or delete a credential merely because the edge is
offline. The cloud remains authoritative: an edge that reconnects receives an
authenticated no-secret `REVOKED` result and removes the installation-scoped
`RTSP_CREDENTIAL` Keychain item immediately.

Before the protected removal, edge SQLite stores a non-secret `PENDING`
lifecycle operation. After Keychain removal it changes the operation to
`COMPLETED` and marks only the matching credential metadata rows `REMOVED`.
A crash after Keychain removal and before SQLite commit retries the same stable
operation; Keychain removal is idempotent, so it converges without restoring or
duplicating a plaintext value. A transport failure does not remove the local
item, preserving the approved offline behavior.

The request and result contain only opaque credential/camera IDs, exact paired
scope, operation/replay coordinates, `ACTIVE`/`REVOKED`, and an optional active
version. They never contain an RTSP value. MQTT remains excluded from secret
delivery; lifecycle status is the same narrow signed HTTPS family as P1-027.

## Cloud history and reassignment

`p1_028_001` retains revoked metadata rows but replaces the former one-row-per-
camera constraint with a PostgreSQL partial unique index: a camera has at most
one `ACTIVE` credential per facility. A revoked credential can never be
delivered again, while an authorized administrator can create a fresh active
credential for that camera. Immutable delivery receipts retain provider
references only and cannot bypass the active-status gate.

## Verification

Tests cover authorized and denied revocation, fail-closed cloud status before
provider cleanup, idempotent cleanup retry, active reassignment, existing-
receipt denial after revocation, strict paired certificate/facility/camera
status lookup, newer-version refresh, lost lifecycle response, and interruption
after Keychain removal before its SQLite receipt. Docker PostgreSQL proves the
forward migration and canonical metadata parity.

The P1-017 runtime synthetic-canary inventory remains the required scan across
cloud/edge logs, safe errors, metrics, audit payloads, diagnostics, ordinary
exports, and test snapshots. Credential lifecycle payloads are secret-free;
the canary is never accepted into their persisted rows or safe responses.

Before pilot use, exercise the deployed API Gateway IAM lifecycle endpoint,
AWS IoT 15-minute credential exchange, Secrets Manager deletion IAM, and the
native Keychain-backed HTTPS client with a real current, revoked, and
replacement certificate. This is AWS/platform composition validation, not a
local plaintext-recovery gap.
