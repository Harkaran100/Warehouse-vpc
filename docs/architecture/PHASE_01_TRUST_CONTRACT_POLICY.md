# Phase 1 Trust Contract Policy

**Ticket:** P1-004 — Define the contract policy and trust-spine catalogue
**Version:** 1.0
**Date:** 2026-08-13
**Status:** Implemented and verified
**Depends on:**
[`PHASE_01_CONTRACT_IDENTITY_CORE.md`](PHASE_01_CONTRACT_IDENTITY_CORE.md)
**Governing decisions:** HD-006, TD-004, TD-010, TD-011, and TD-013 in
[`PHASE_01_DECISION_REGISTER.md`](PHASE_01_DECISION_REGISTER.md)

## 1. Purpose and boundary

This document defines the provider-neutral trust language that later cloud and
edge tickets implement. It owns the extensible contract catalogue, schema and
capability negotiation, pending enrollment scope, enrollment payload shapes,
authenticated request metadata, replay fingerprints/classification, and safe
compatibility results.

P1-004 does not consume or persist pairing challenges, issue a real X.509
certificate, authenticate a request, retain a replay receipt, call AWS, apply a
configuration, open an RTSP stream, upload evidence, publish health, or send a
notification. Those behaviors remain with their consuming tickets.

## 2. Trust-spine catalogue

Every registered contract definition declares:

- a stable contract name;
- edge-to-cloud or cloud-to-edge direction;
- one stable operation kind;
- the scope kinds allowed for that contract; and
- the current and, when one exists, immediately previous approved wire
  representation.

Each representation declares its integer schema version and the explicit
capabilities required to execute it. Definitions are uniquely named and sorted;
representations are unique and newest-first. A definition contains at most two
approved representations so an obsolete version cannot remain supported by
accident.

The initial catalogue contains only the contracts needed by this trust spine:

| Contract | Direction | Required scope | Version |
|---|---|---|---|
| `trust.agent_request` | Edge → cloud | Agent installation | 1 |
| `trust.agent_response` | Cloud → edge | Agent installation | 1 |
| `trust.enrollment_claim` | Edge → cloud | Enrollment | 1 |
| `trust.enrollment_result` | Cloud → edge | Enrollment | 1 |

There is no invented historical version 0 or speculative version 2. Synthetic
conformance fixtures exercise a current/previous pair without falsely claiming
that a second production representation has already been approved.

Configuration, acknowledgement, credential, event/evidence, upload-completion,
heartbeat, and health definitions are registered by their consuming tickets.
Adding one appends a catalogue definition and typed payload; it does not change
the shared P1-003 envelope.

## 3. Capability advertisement and negotiation

An agent advertisement contains:

- a bounded semantic software version;
- supported schema versions grouped by contract name; and
- sorted, unique capability tokens.

Capability tokens are constrained extensible strings rather than one closed
enum. An unknown advertised capability is harmless. A representation may be
selected only when its contract version is mutually supported and all of its
required capabilities are advertised.

The cloud selects the newest compatible approved representation. If the newest
mutual version requires a missing capability but the immediately previous
representation is executable, the cloud selects that previous representation.
If no version is mutually supported, the result is `UPGRADE_REQUIRED` with
`UNSUPPORTED_SCHEMA`. If a mutual version exists but none is executable, the
result is `UPGRADE_REQUIRED` with `UNSUPPORTED_CAPABILITY`.

An incompatible result contains no candidate configuration or command and
requires `preserve_active_configuration = true`. P1-004 therefore makes it
structurally impossible for negotiation failure to authorize replacement
content. P1-024 later proves transactionally that the durable active bundle
pointer remains unchanged.

Unknown fields inside an existing advertisement, request, enrollment payload,
or representation fail strict validation. Extensible catalogue registration is
not permission to ignore unknown execution semantics.

At a consumer boundary, catalogue policy validation also requires the concrete
payload model expected for that contract. A valid payload from one contract
cannot be relabeled with another contract name even when its envelope direction,
version, operation, and scope would otherwise pass policy validation.

## 4. Enrollment authority boundary

An unpaired installation has no organization or facility authority. It cannot
truthfully use `AgentInstallationScope` before the cloud validates its
short-lived challenge. P1-004 therefore adds one restricted `EnrollmentScope`
containing only the pending `agent_installation_id`.

Only enrollment contracts may use this scope. The cloud later derives the
authoritative tenant/facility binding from its single-use challenge record; it
never accepts tenant authority from an unpaired payload.

An enrollment claim contains:

- the bounded, URL-safe enrollment challenge;
- a canonical base64-DER certificate signing request; and
- the agent capability advertisement.

The installation generates and retains its private key locally. The enrollment
schema has no private-key field and rejects unknown fields. P1-004 validates the
bounded canonical base64-DER shape; P1-019 must cryptographically parse the DER,
prove it is a certificate signing request, and reject any other ASN.1 object
before certificate issuance. The challenge is excluded from model
representations, contract validation exception strings hide input values, and
application/observability tickets must continue to classify the challenge as a
secret. Its value remains present in the encrypted wire payload because the
cloud must consume it.

Enrollment results are discriminated as:

- `PAIRING_PENDING`, with the pending installation and confirmation expiry;
- `PAIRED`, with complete assigned scope, public device certificate, mTLS MQTT
  transport, and a provider-neutral DNS control endpoint; or
- `REJECTED`, with only a safe structured error.

The schemas represent explicit administrator confirmation but do not implement
it. P1-019 owns atomic challenge creation/consumption and confirmation. P1-020
owns agent execution and protected local receipt.
P1-019 also owns cryptographic validation and issuance of the bounded PEM
certificate material; P1-004 validates its wire shape only.

## 5. Authenticated requests and authoritative scope

The common authenticated request payload contains a bounded request kind, a
diagnostic correlation ID, and the agent capability advertisement. The P1-003
envelope supplies the remaining security coordinates:

- `message_id`: one immutable request submission and replay nonce;
- `operation.identity`: the stable logical effect across retry;
- `produced_at`: the request freshness coordinate;
- `payload_digest`: the exact canonical typed payload; and
- complete agent-installation scope.

Payload scope is a claim. P1-021 derives authoritative organization, facility,
logical-agent, and installation scope from the validated installation
certificate and compares it with the complete claimed scope. It must deny a
mismatch without revealing another tenant's existence.

The contract does not add another nonce field because `message_id` already has
that single-use message meaning. It does not prescribe the request-age or clock
skew durations; the authenticated endpoint supplies its approved window. The
shared classifier rejects invalid windows and distinguishes current, expired,
and excessive future-skew requests.

## 6. Replay versus legitimate retry

A request fingerprint records only bounded trust coordinates:

- installation identity;
- contract and schema version;
- message ID;
- operation kind and stable operation identity;
- payload digest;
- full canonical-envelope digest; and
- production timestamp.

The pure classifier produces:

| Condition | Classification | Meaning |
|---|---|---|
| No prior matching receipt | `FIRST_SEEN` | Candidate first processing |
| Same message ID and exact envelope digest | `EXACT_MESSAGE_DUPLICATE` | Transport duplicate |
| New message ID, same operation/scope/semantics/digest | `LEGITIMATE_OPERATION_RETRY` | Retry the original logical effect |
| Same message ID with changed envelope | `MESSAGE_ID_CONFLICT` | Replay/integrity violation |
| Same operation ID with changed contract/schema/kind/digest | `OPERATION_ID_CONFLICT` | Idempotency-key integrity violation |
| Same operation ID under another installation | `SCOPE_CONFLICT` | Authorization/replay violation |

Exact duplicates and legitimate retries are not errors. Conflicts map to the
non-disclosing `REPLAY_DETECTED` safe error. An old request maps to
`REQUEST_EXPIRED`; excessive future clock skew maps to `INVALID_REQUEST` until
the authenticated endpoint and health projection add their operational state.
`REQUEST_EXPIRED` is retryable at the logical-operation level: the agent creates
a fresh message ID and timestamp while retaining the original operation ID and
canonical payload. It must not resend the identical expired message forever.

P1-004 defines classification only. P1-021 owns authenticated durable receipt
lookup, atomic acceptance, time-window enforcement, certificate status, audit,
and denial. P1-030 owns durable outbox idempotency for event ingestion.

## 7. Safe response policy

Compatibility and trust failures use the allowlisted P1-003 error model. P1-004
adds fixed public messages for `REPLAY_DETECTED` and `REQUEST_EXPIRED`. Errors
carry a correlation ID and retry disposition but cannot carry a challenge,
certificate request, private key, token, URL, payload value, exception string,
stack trace, AWS detail, or cross-tenant identity.

All contract models now hide rejected input from their formatted validation
errors. This is defense in depth, not permission to log arbitrary model dumps.
P1-017 owns structured logging, centralized redaction, retention, and canary
scans at the application boundaries.

## 8. Conformance fixtures

Checked-in fixtures use only synthetic/redacted values and are independently
consumed by cloud and edge tests. They prove:

- identical canonical bytes and SHA-256 digests;
- current representation selection;
- immediately previous representation selection;
- safe unsupported-schema and missing-capability outcomes;
- preservation of the active configuration on incompatibility;
- strict rejection of unsorted versions and unknown execution fields;
- rejection of private-key-bearing enrollment payloads;
- rejection of incomplete authenticated scope; and
- rejection of arbitrary unsafe error messages.

Actual trust contracts start at schema version 1. The fixture's synthetic
`test.feature` versions 2 and 1 test the compatibility algorithm without adding
a configuration, command, credential, event, evidence, or health schema early.

## 9. Human API/OpenAPI ownership

TD-001 and TD-010 still require the human control API under `/api/v1`, a
deterministic FastAPI OpenAPI artifact, a generated TypeScript client when a UI
consumes it, and CI drift failure. P1-004 does not create an empty human API or
generated client merely to claim that boundary exists.

The first cloud HTTP API ticket owns `/api/v1` and deterministic OpenAPI
generation. P1-009 creates that API and artifact; P1-020 adds the challenge-
authorized, agent-initiated `POST /api/v1/agent/enrollment` adapter around the
already-approved enrollment contracts. It intentionally does not use the human
bearer dependency: the challenge is the temporary pre-pairing authority and
tenant scope still comes only from P1-019. Generated-client drift becomes a
required gate when P1-036 introduces the first administration UI consumer.
This sequencing preserves the approved architecture while avoiding speculative
empty schemas.

## 10. Change policy and later owners

Removing, renaming, making optional fields required, or changing field meaning
inside one approved schema version is forbidden. Backward-compatible optional
fields require fixture coverage and must not alter execution without an
advertised capability. Breaking meaning requires a new schema version.

The cloud supports the current and immediately previous approved agent
representation. Previous support cannot be removed while an affected pilot
installation remains deployed and unconfirmed as upgraded.

Later implementation ownership remains:

- P1-019: cloud challenge/confirmation persistence and atomic consumption;
- P1-020: edge enrollment execution and protected identity receipt;
- P1-021: X.509 authentication, authoritative scope, replay receipts/windows;
- P1-022: credential rotation, revocation, reinstall, and reset;
- P1-023–P1-025: configuration contracts, publication, apply, status, rollback;
- P1-026–P1-028: credential contracts and protected delivery;
- P1-029–P1-032: event/evidence and durable outbox synchronization; and
- P1-033–P1-035: heartbeat and health contracts/projection.
