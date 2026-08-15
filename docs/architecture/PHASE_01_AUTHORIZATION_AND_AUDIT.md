# Phase 1 Authorization and Audit Foundation

**Ticket:** P1-010
**Status:** Implemented and verified
**Last updated:** 2026-08-15
**Depends on:** P1-008 tenant repositories and P1-009 human authentication

## 1. Purpose and boundary

P1-010 answers the question that P1-009 intentionally does not: after Cognito
proves who made a request, what may that current internal user do in a specific
organization or facility? PostgreSQL remains authoritative for user status,
membership, roles, invitation state, and audit history. Cognito claims, browser
state, and possession of an opaque resource ID never grant application
authority.

This ticket provides reusable control-plane services rather than speculative
feature endpoints. P1-019 and later cloud feature tickets call the centralized
policy and protected-action executor when they add pairing, configuration,
credential, evidence, health, or retention operations. P1-036 consumes their
checked-in OpenAPI contracts in the administration UI. No Phase 2 live-video or
customer-configurable retention behavior is introduced here.

## 2. Roles, scopes, and actions

The only Phase 1 human roles are:

| Role | Scope | Authority |
|---|---|---|
| Organization Administrator | One organization and all of its facilities | Organization/facility administration, user invitations and roles, cameras, site agents, pairing, credentials, configuration, evidence, health, audit, and fixed-retention administration |
| Site Administrator | One explicitly assigned facility | Facility/camera/site-agent operations, pairing and credential operations, configuration, evidence, health, and facility audit visibility |

A Site Administrator cannot create facilities, invite or revoke users, assign
roles, alter organization settings, or change retention. One user may hold both
roles, or Site Administrator roles for multiple facilities, but every policy
decision evaluates only the exact requested organization/facility coordinate.

`HumanAction` is the finite central permission and audit catalogue. It uses
specific semantic actions such as `camera.set-status`, `pairing.confirm`,
`credential.replace`, and `configuration.publish`; callers do not use a vague
boolean `is_admin` or a browser-provided role string. The role-to-action mapping
is immutable at runtime and defaults to denial.

## 3. Current-state authorization

Every protected operation:

1. starts with the P1-009 `AuthenticatedHumanSession`, which contains only a
   stable internal `user_id` and bounded session timestamps;
2. opens a P1-008 transaction for one validated organization or facility scope;
3. reads the current PostgreSQL user status, organization membership status,
   organization role, and exact facility role;
4. evaluates the requested `HumanAction` through the central immutable policy;
   and
5. exposes the scoped transaction to the domain mutation only after approval.

This fresh lookup means a still-cryptographically-valid Cognito token loses
authority immediately when the internal user is disabled, its membership is
revoked, or its role is removed. A Site Administrator assignment for Facility A
does not confer authority in Facility B. Missing and cross-tenant authority use
the same bounded denial and the API maps it to a secret-safe `403 FORBIDDEN`.

## 4. Invitations and membership lifecycle

Application invitations use a random `inv_` identity, are server-selected for
one organization and optional facility, name exactly one already-mapped
internal user, carry exactly one role, and expire after at most seven days. The
organization/facility and role shape is constrained in PostgreSQL:

- Organization Administrator invitations cannot carry a facility;
- Site Administrator invitations must carry a facility owned by the same
  organization; and
- invitation identity, tenant, invited user, creator, role, expiry, and creation
  time are immutable.

Cognito remains responsible for administrator-created identity delivery and
its temporary password. P1-010 does not store an email address, temporary
password, invitation credential, or Cognito token in PostgreSQL. After the
invited person authenticates, application acceptance requires both the random
invitation ID and the exact mapped internal `user_id`; a copied invitation ID
alone grants nothing.

Acceptance locks the invitation row, verifies current user and invitation
state, checks expiry, activates the server-selected membership, grants only the
recorded role, changes the invitation to `ACCEPTED`, and appends its audit event
in one transaction. Concurrent or repeated acceptance produces one grant and
safe denial for every replay. A wrong-user or wrong-organization attempt does
not consume the invitation. Reactivating a revoked membership removes stale
old role rows before granting the newly invited role, preventing silent
restoration of prior authority.

An Organization Administrator can explicitly revoke a still-pending invitation
only through that invitation's exact organization or facility scope. Revocation
locks the organization, changes the invitation to `REVOKED`, and appends the
audit event in one transaction; a revoked invitation can never be accepted.

Role and membership revocation serialize on the organization row. Revoking a
role cancels matching pending invitations, and revoking a membership removes
every role assignment and cancels every pending invitation for that user in the
same transaction. An unused earlier invitation therefore cannot silently
restore revoked authority. The service refuses to remove the last active
Organization Administrator, preventing an organization from being accidentally
orphaned.

Identity-provider account creation/delivery and the public administration HTTP
workflow remain outside this persistence foundation: the later administration
API composes Cognito's admin-created user with this service rather than adding a
second password or email store.

## 5. Atomic append-only audit

`ProtectedActionExecutor` is the required service boundary for human protected
mutations. An allowed domain change and its `SUCCEEDED` audit record share one
PostgreSQL transaction. If the mutation fails, nothing commits. If audit
insertion fails, the mutation rolls back. Database triggers reject every update
or deletion of an existing audit row.

Each record contains:

- an opaque operation ID;
- organization and optional facility scope;
- the authenticated internal actor;
- one allowlisted action;
- an allowlisted resource type with the exact matching opaque identity;
- `SUCCEEDED`, `DENIED`, or `FAILED` result; and
- a bounded, allowlisted, secret-safe payload plus UTC occurrence time.

Audit payloads pass through the shared P1-017 output classifier. Unknown fields,
prohibited media, malformed identities, secret-like material in non-secret
fields, excessive depth, and payloads over 4 KiB fail closed. Recognized secret
fields retain only `[REDACTED]`; the source value is never persisted.

The repository proves that each target currently belongs to the transaction's
exact organization/facility scope before inserting its polymorphic audit
reference. Callers cannot select the occurrence timestamp or bypass the
secret-safe serializer by constructing payload bytes directly.

Denials caused by a disabled/revoked user with a historical relationship to the
tenant are recorded in that tenant's audit history without running the domain
mutation. A user with no relationship to a target tenant cannot write a denial
row into that tenant merely by guessing an opaque organization ID. Cross-tenant
and nonexistent responses remain non-disclosing.

Audit reads require the same organization/facility scope and use bounded
descending keyset pagination. A facility reader never receives organization-
wide or sibling-facility audit rows.

P1-011 composes this boundary for evidence playback. `evidence.read` is checked
against current state and exact facility ownership before an exact-version S3
grant is created. The successful audit and protected operation commit together;
the allowlisted payload stores only the opaque evidence ID and never the signed
URL.

## 6. Migration and verification

Alembic revision `p1_010_001` adds `user_invitations`, its immutable-authority
trigger and lookup index, and extends the audit resource-identity constraint to
the new `inv_` namespace. It upgrades transactionally from `p1_007_003` and the
canonical SQLAlchemy metadata remains exactly equal to migration head.

Real PostgreSQL and unit tests cover:

- the complete immutable role/action matrix;
- allowed organization and exact-facility actions;
- disabled user, revoked membership, removed/stale role, wrong facility,
  cross-tenant, and nonexistent authority;
- safe HTTP authorization denial;
- protected-action/audit success and rollback when audit persistence fails;
- organization/facility audit isolation and append-only enforcement;
- secret canary removal, field allowlisting, identity validation, and payload
  bounds;
- invitation scope constraints, expiry, wrong organization, wrong user, reuse,
  explicit revocation, concurrent acceptance, and accept-versus-revoke races;
- exact role grants, revoked-membership reactivation safety, cancellation of
  pending grants on access revocation, and last-admin protection; and
- fresh/stepwise migration, metadata parity, concurrent migration, and failed
  migration rollback.
