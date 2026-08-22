# Phase 1 Administration UI and Tenant-Onboarding Boundary

**Tickets:** P1-036, P1-036a, P1-037, P1-038
**Status:** P1-036 through P1-038 implemented and verified locally
**Last updated:** 2026-08-20
**Depends on:** P1-008–P1-010; P1-036a additionally depends on P1-036

## 1. Purpose and split of responsibility

P1-036 turns the existing static Next.js placeholder into the first usable
administration shell. It lets an already provisioned administrator sign in,
select only server-authorized organization/facility scope, and create or view
facilities. It establishes the generated browser-client boundary used by
P1-037 and P1-038.

P1-036a separately owns the security-sensitive action that must happen before
an ordinary customer administrator can exist: controlled creation of one
organization and its first Organization Administrator. This prevents a
customer UI or tenant administrator from gaining global tenant-creation power.
It records HD-004a and resolves FR-001 without public self-registration,
cross-tenant creation, or a new global platform role.

## 2. Browser and API architecture

The approved architecture remains a statically exported Next.js/TypeScript
application served from a private S3 origin through CloudFront. It is a browser
client only: P1-036 must not add Next.js server actions, route handlers, a Node
backend-for-frontend, or client-side authorization.

The browser communicates with the FastAPI control API through the same
production origin at `/api/v1`. CloudFront routes that path to the approved API
Gateway/Lambda integration; it does not require a permissive CORS policy. Local
development/test configuration may use an explicit non-secret API origin. The
only browser configuration values are public deployment coordinates such as the
Cognito region/user-pool/client identifiers and API origin. They contain no
client secret, AWS credential, tenant ID, role, or durable authorization state.

FastAPI/Pydantic remains the API authority. Cognito proves identity; PostgreSQL
resolves active user status, membership, exact organization/facility scope, and
permissions on every protected request. A selected organization, facility ID,
rendered capability, browser route, or token claim never grants tenant
authority.

## 3. Sign-in and browser-session boundary

The invite-only Cognito public app client permits SRP password authentication
and bounded refresh. P1-036 uses that approved flow, then sends the Cognito
**access token** as a bearer credential only to the control API. The API
continues to reject a valid-looking token if Cognito or PostgreSQL reports the
user disabled, revoked, expired, stale, unknown, or unauthorized.

Access and refresh tokens live in application memory only. They must not be
written to `localStorage`, `sessionStorage`, IndexedDB, cookies, URLs, rendered
HTML, browser diagnostics, analytics, or error messages. A refresh may keep an
open application session alive within the approved eight-hour maximum; a reload,
new tab, or browser restart requires sign-in again. Sign-out discards all
in-memory material. This intentional usability trade-off avoids a persistent
browser bearer-token store while Phase 1 has no server-side session broker.

The UI distinguishes loading, unauthenticated/expired, forbidden, retryable
service failure, safe validation failure, and successful state. It never turns
a forbidden response into a claim that a target exists or that a user should
have access.

## 4. P1-036 human API contract

P1-036 adds these human-facing administration operations, all protected by the
existing `AuthenticatedHumanSession` and current PostgreSQL policy:

| Operation | Purpose | Required authority |
|---|---|---|
| `GET /api/v1/administration/context` | Return the current user's permitted organization/facility coordinates and display metadata for scope selection. | Active membership with a currently assigned supported role; response is server-derived presentation state only. |
| `GET /api/v1/organizations/{organization_id}/facilities` | List only facilities the current user may see in the exact organization. | Organization Administrator sees the organization's facilities; Site Administrator sees only explicitly assigned facilities. |
| `POST /api/v1/organizations/{organization_id}/facilities` | Create one facility from strict display-name/time-zone input. | `facility.create`, Organization Administrator only; mutation and audit commit together. |
| `GET /api/v1/organizations/{organization_id}/facilities/{facility_id}` | Return one exact permitted facility. | `facility.read` at the exact organization/facility coordinate. |

The repository already owns strict display-name, IANA-time-zone, opaque-ID,
tenant-coordinate, pagination, and not-found behavior. P1-036 adds an
administration service and HTTP adapter over those boundaries; it must not add
unscoped queries. Wrong-tenant and nonexistent resource outcomes remain
non-disclosing. Scope-context reads need not create noisy audit history, but
facility creation and every later protected mutation use the P1-010 atomic
protected-action/audit executor.

The checked-in `contracts/openapi/human-api-v1.json` artifact changes from the
current base-session-only description to the deterministic composed **human**
API surface. The composition includes available human routes and excludes agent
enrollment, MQTT, credential-delivery, and other installation/mTLS-only routes.
P1-037 and P1-038 extend this artifact when they add their own human routes;
they do not create a competing schema.

P1-036 generates the TypeScript client under `web/src/generated/` from that
artifact with the exact locked `openapi-typescript-codegen` 0.31.0 generator.
Source code outside that
directory may configure its base URL and bearer-token callback, but may not
redeclare request or response wire schemas. CI regenerates/checks the API
artifact and client and fails on either drift.

## 5. P1-036 user experience and exclusions

The P1-036 shell contains only sign-in/sign-out/session-expiry/error views,
server-derived organization selection, authorized facility list/detail views,
and Organization-Administrator facility creation.

It intentionally does not render pairing, agent status, camera registration,
RTSP credential entry, configuration publication, health, audit history,
revocation, zones, snapshots, event review, reporting, live camera behavior,
or SMS settings. P1-037 owns pairing/camera/credential setup, P1-038 owns
configuration/health/audit/revocation operations, and Phase 2 owns live camera
setup and review workflows.

P1-037 now extends the same browser and generated-client boundary with
facility-scoped agent pairing, camera registration, and write-only credential
setup. Its exact no-secret response and one-time enrollment-challenge policy is
recorded in [`PHASE_01_SETUP_UI.md`](PHASE_01_SETUP_UI.md). It does not add a
new web deployment, BFF, authority source, or browser token store.

## 6. P1-036a controlled first-tenant provisioning

The initial tenant is not created in the browser. A narrowly scoped internal
onboarding operation, invoked only by approved deployment/operations authority,
creates the Cognito identity as needed and coordinates these durable records:

1. organization;
2. stable internal user mapping;
3. active organization membership; and
4. exactly one initial Organization Administrator role.

It is idempotent: retries with the same controlled provisioning operation
converge to the same tenant/administrator rather than create a second tenant or
grant. Because Cognito and PostgreSQL do not share one transaction, P1-036a
must use explicit durable operation state and safe compensation/recovery around
the provider/database boundary. It appends a secret-safe audit record and never
persists, returns, or logs temporary passwords, access tokens, refresh tokens,
or provider exception details.

There is no public tenant-creation endpoint, self-service organization claim,
customer-visible global-admin role, or direct database onboarding script. A
user without the internal authority—including an Organization Administrator of
another tenant—cannot invoke or discover this operation.

### 6.1 Implemented operation, recovery, and authority boundary

The deployment packages `TenantBootstrapService` behind a direct-invocation
Lambda handler. It is not registered with FastAPI, API Gateway, the browser
OpenAPI artifact, CloudFront, or a Cognito group. The deployment supplies both
`WAREHOUSE_VPC_TENANT_BOOTSTRAP_FUNCTION_ARN` and
`WAREHOUSE_VPC_TENANT_BOOTSTRAP_OPERATOR_ROLE_ARN`; CDK adds a Lambda resource
permission for that exact operational IAM role and no browser-facing path. The
deployment validation must also inspect the imported Lambda resource policy and
account IAM policies for broader `lambda:InvokeFunction` grants; an allow
statement cannot override a separate broad IAM allow. The bootstrap Lambda
runtime needs only Cognito `AdminCreateUser`, `AdminGetUser`, and `ListUsers`
for its configured pool plus its existing PostgreSQL access. CloudTrail records
the exact IAM operations principal. No application role or tenant administrator
receives the invocation permission.

The direct event has exactly an opaque `operation_id`, organization display
name, and initial-administrator email. Its result contains only the operation
ID and terminal status—never an email, temporary password, access/refresh
token, Cognito subject, organization ID, or internal user ID.

`tenant_bootstrap_operations` is the durable recovery record. It stores a
digest of normalized input, preallocated opaque organization and user IDs,
organization display name, provider identity once known, and state. It never
stores the recipient email or a credential. A PostgreSQL advisory lock
serializes an operation without keeping a database transaction open during a
Cognito call. Cognito's immutable
`custom:tenant_bootstrap_operation_id` marker lets a retry recover only the
account created for that operation.

The sequence reserves the operation; creates or recovers the marked identity
with delivery suppressed; atomically writes the organization, internal user,
active membership, Organization Administrator assignment, and audit record;
then sends the Cognito invitation. A retry after a lost delivery response can
send another invitation, but cannot create another tenant, mapping, membership,
or grant.

The application audit row uses a per-operation non-login internal actor with
no membership or role, not the newly invited customer administrator. This is a
truthful application audit identity; CloudTrail retains the precise IAM caller.
It introduces neither a platform-administrator role nor an authenticable
global user.

## 7. Verification and documentation gates

P1-036 must add real PostgreSQL/API tests for allowed Organization Administrator
access, exact Site Administrator visibility, wrong-tenant IDs, stale/revoked
users, malformed inputs, safe errors, and atomic facility/audit rollback. It
also adds deterministic OpenAPI/client drift checks, static-output checks,
browser-flow tests, built-browser/generated-client secret scans, and AWS/CDK
tests for the private static origin, approved API path composition, and absence
of a broad CORS bypass.

P1-036a verifies first success, exact retry, provider/database recovery,
concurrent requests, IAM-only/non-browser reachability, audit atomicity, and
the subsequent ordinary P1-036 facility flow. P1-040 cannot begin until
P1-036a joins the completed Wave E surface.

## 8. Implemented P1-036 composition and operational follow-up

The implemented service uses the existing exact-scope repositories and P1-010
protected-action executor. Its only cross-organization query is a
purpose-limited current-user discovery read: it is anchored to the validated
internal user ID and returns active memberships only where that user has an
active Organization Administrator role or explicit Site Administrator facility
assignment. Every follow-on facility read or write opens an ordinary scoped
transaction and re-evaluates PostgreSQL authority.

Facility creation supplies a generated facility target to the atomic executor,
so the facility row and successful audit record commit or roll back together.
The audit payload carries the classified facility identity only; user-entered
display names and time zones are not copied into audit telemetry.

`HumanAdministrationDelivery` is opt-in deployment composition. A deployment
must supply both `WAREHOUSE_VPC_HUMAN_API_FUNCTION_ARN` and
`WAREHOUSE_VPC_HUMAN_WEB_ASSET_PATH` (the built `web/out` directory), or neither
one. It creates a private/versioned S3 static origin, CloudFront origin access
control, a same-origin `/api/v1/*` CloudFront behavior to HTTP API/Lambda, and a
deploy-time `runtime-config.json` containing only the Cognito region, user-pool
ID, and public client ID. It deliberately creates no permissive CORS policy.

Before pilot use, deploy this composition with the real human Lambda and
invite-provisioned Cognito account, then verify SRP sign-in, refresh during one
open browser session, forced re-login after reload, API Gateway/Lambda token
validation, and CloudFront `/api/v1` routing. This is an AWS integration
validation prerequisite, not an unaddressed local code defect.

Before the first customer tenant, also deploy the P1-036a direct-invocation
Lambda with its exact operator-role resource permission and least-privilege
Cognito/database runtime policy. Validate a real suppressed-create, database
commit, invitation delivery, lost-response retry, CloudTrail identity, and the
new administrator's ordinary P1-036 facility flow. This is the remaining AWS
pilot validation prerequisite for P1-036a, not a remaining local recovery
defect.
