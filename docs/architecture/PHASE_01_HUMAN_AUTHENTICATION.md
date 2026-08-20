# Phase 1 Human Authentication Boundary

**Ticket:** P1-009
**Status:** Implemented
**Last updated:** 2026-08-15

## 1. Purpose and scope

P1-009 establishes human identity proof for the Phase 1 cloud control plane. It
does not decide what a user may do. Amazon Cognito owns passwords, sign-in,
token issuance, and provider account status; PostgreSQL maps the immutable
Cognito identity to a stable internal user and remains authoritative for
application status. P1-010 now adds current-state organization/facility RBAC,
server-owned invitation acceptance, and atomic authorization audit events; see
[`PHASE_01_AUTHORIZATION_AND_AUDIT.md`](PHASE_01_AUTHORIZATION_AND_AUDIT.md).

The first FastAPI human surface is `/api/v1/session`. It exists to prove the
end-to-end authentication boundary and establish the versioned OpenAPI
workflow, not to pre-build later administration endpoints.

## 2. Identity and session flow

For every protected request:

1. The API accepts one bearer credential and never accepts tenant authority in
   a browser claim, path, request body, or query parameter.
2. The verifier rejects oversized or malformed JWT containers and rejects
   attacker-selected algorithms or key metadata.
3. The Cognito RS256 signature is resolved from the canonical regional user
   pool JWKS endpoint. Keys are cached for five minutes with bounded cache size
   and network timeout so normal requests do not refetch keys while rotation is
   still discovered.
4. Issuer, signature, `token_use=access`, app-client ID, expiry, issuance time,
   token IDs, and Cognito subject are validated. Access tokens are limited to
   the configured 15-minute lifetime and the originating authentication may be
   no older than eight hours.
5. The immutable `(issuer, sub)` pair maps to exactly one active internal
   `user_id`. Email and display name are never durable identities.
6. Cognito `GetUser` verifies that the provider still accepts the presented
   access token, covering disabled users and revoked provider sessions that an
   otherwise valid signed JWT cannot reveal by offline verification alone.
7. The endpoint returns only internal user and bounded session timestamps. It
   returns no bearer token, provider subject, organization, facility, role, or
   browser-supplied authority.

Invalid, expired, malformed, revoked, stale, unknown, and disabled sessions all
converge on the same safe `401 UNAUTHORIZED` response. Cognito/JWKS/database
dependency failures return a safe retryable `503 SERVICE_UNAVAILABLE`; no
dependency exception text or token value crosses the HTTP boundary.

## 3. Cognito policy

The CDK foundation provisions one environment-scoped user pool and public
browser app client with:

- public self-registration disabled;
- email sign-in and verified-email recovery;
- password-only first-pilot authentication with MFA intentionally off;
- a 16-character password minimum with upper, lower, number, and symbol
  requirements;
- seven-day temporary passwords;
- SRP password authentication and no app-client secret;
- user-existence error prevention and token revocation enabled;
- 15-minute access/ID tokens and an eight-hour refresh/absolute session window;
- deletion protection and retained pool state in pilot, while development/test
  pools remain disposable.

An app-client secret is deliberately absent because a browser cannot protect a
shared secret. P1-010 owns the implemented server-selected application
invitation, membership, role, and acceptance state. Cognito continues to own
administrator-created identity delivery and its temporary password; neither is
copied into PostgreSQL.

## 4. API and deployment boundary

`create_human_api()` receives a provider-neutral authenticator and contains no
database URL, AWS credential, tenant lookup, or Lambda event logic. The same app
can run on a laptop or behind another ASGI server. `create_lambda_handler()` is
the thin Mangum adapter for the approved Lambda/API Gateway deployment path.
Actual API deployment, IAM, DNS, and promotion remain with their later
infrastructure tickets.

The first operation is `GET /api/v1/session`. Swagger UI, ReDoc, and a public
`/openapi.json` route are disabled. The canonical schema is checked in at
`contracts/openapi/human-api-v1.json`; `make openapi-check` regenerates it in
memory and fails on drift. That artifact deliberately describes the base
`create_human_api()` session surface only. Later feature routes are composed
through `create_cloud_api()` when their concrete service dependencies exist;
for example P1-035's authenticated health routes are specified in
[`PHASE_01_PLATFORM_HEALTH_API.md`](PHASE_01_PLATFORM_HEALTH_API.md). This
keeps the base authentication artifact free of unavailable infrastructure
dependencies until P1-036 introduces a real UI client/composed API contract.
The approved P1-036 browser-session, generated-client, and first-tenant
onboarding boundaries are specified in
[`PHASE_01_ADMINISTRATION_UI.md`](PHASE_01_ADMINISTRATION_UI.md).

Every response carries a validated or newly generated `X-Correlation-ID`.
Invalid caller-provided correlation values are replaced rather than reflected.
Authenticated and error responses use `Cache-Control: no-store` so browser or
intermediary caches do not retain session metadata.

## 5. Verification and limitations

Focused tests cover valid, expired, stale, malformed, incorrectly signed,
wrong-issuer/client/token-kind, missing-claim, oversized, and algorithm/header
confusion cases; provider revocation/disable responses; active/disabled/unknown
PostgreSQL mappings; safe API failures; correlation handling; deterministic
OpenAPI; and synthesized Cognito policy.

P1-006's local emulator supplies an invite-only confirmed test identity and
verifies password-token issuance without persisting its password or token. The
emulator does not provide a reliable Cognito JWKS endpoint, so cryptographic
verification uses generated RSA keys in isolated tests while provider-status
behavior uses a controlled client boundary. P1-041 retains deployed-AWS tests
for actual Cognito JWKS rotation, revocation, reset/rate behavior, and cold/warm
Lambda execution before the pilot gate.

Current provider-status enforcement performs one Cognito `GetUser` call per
protected API request. That is deliberately strict and appropriate for the
single-pilot Phase 1 load. If measured load later justifies caching, any design
must preserve bounded disable/revocation latency rather than silently weakening
the security contract.

The verified repository runtime remains Python 3.12. FastAPI 0.141 currently
emits a test-only notice about its future HTTPX2 test client, and Mangum 0.21
emits an upstream `asyncio.get_event_loop()` deprecation warning while its
Lambda adapter smoke test still passes. Neither warning changes Phase 1 runtime
behavior. Reassess the maintained releases before any Python-runtime upgrade;
do not hide the warnings or perform an unrelated client/adapter migration in
this ticket.
