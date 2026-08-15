# Phase 1 Tenant-Scoped Cloud Repositories

**Ticket:** P1-008
**Date:** 2026-08-15
**Status:** Implemented and verified
**Depends on:** P1-007 cloud domain schema

## 1. Purpose and scope

P1-008 is the only ordinary application persistence boundary for the P1-007
organization, facility, camera, logical-site-agent, and paired-installation
records. It converts a validated organization or facility contract scope into a
short-lived transaction capability and prevents convenient unscoped lookups.

The repositories do not authenticate users or decide permissions. P1-009 proves
human identity and P1-010 decides whether that actor may construct the scope for
an operation. Possession of an identifier alone is never authorization.

## 2. Scope model

Every transaction requires an immutable `OrganizationScope` or `FacilityScope`
from the shared contract core. The scope is revalidated at the repository
boundary so a model created through an unsafe construction path cannot bypass
opaque-ID checks.

An organization scope can:

- create, read, and rename that exact organization; and
- create and page through facilities owned by that organization.

A facility scope can:

- read and update that exact facility;
- create, read, update, and page through its cameras;
- create, read, rename, and page through its logical site agents; and
- read paired installation records belonging to its logical site agents.

Before any facility-scoped repository is exposed, the transaction proves that
the complete organization/facility coordinate exists. A wrong-tenant pair and a
nonexistent pair both return the same bounded not-found failure. Every later SQL
statement still includes the complete scope, and P1-007 composite foreign keys
remain the final database guard.

## 3. Transaction and failure semantics

`CloudRepositoryStore.transaction(scope)` owns connection acquisition,
transaction commit or rollback, and connection closure. The yielded capability
does not expose an arbitrary SQL method or raw connection and becomes unusable
after the context exits.

All writes in one transaction commit together. A caller exception, integrity
conflict, database failure, or invalid scope rolls the complete unit of work
back. SQLAlchemy and PostgreSQL details never cross the repository boundary:

- missing and out-of-scope resources use one fixed `RepositoryNotFoundError`;
- constraint and uniqueness failures use one fixed `RepositoryConflictError`;
  and
- other statement failures use one fixed `RepositoryPersistenceError`.

Sanitization occurs at statement execution rather than only when the context
exits. If application code catches a failed statement, the transaction remains
poisoned and cannot execute more SQL or commit partial work.

The reusable SQLAlchemy engine retains P1-007 `NullPool` behavior, so repository
transactions do not hold an idle physical connection that prevents Aurora
Serverless v2 from auto-pausing.

## 4. Input and identity rules

- Organization IDs supplied by the bootstrap scope and all lookup cursors are
  exact opaque contract identities.
- New facility, camera, and logical-agent IDs are generated inside the
  repository. Customer display names never become database, filesystem, or
  object-storage keys.
- Display names are trimmed, normalized to Unicode NFC, limited to 200
  characters, and reject control, format, line-separator, and paragraph-separator
  characters before trimming.
- Time zones must be exact recognized IANA names and are stored separately from
  customer display text.
- Camera dimensions must be either both absent or both integers from 1 through
  16384.
- Lists use deterministic opaque-ID keyset pagination and enforce a maximum of
  200 records per call. No unbounded list helper exists.
- Returned records are frozen value objects and cannot mutate stored state.

## 5. Deliberately deferred ownership

P1-008 does not add a speculative API, authorization policy, pairing state
machine, or feature table:

- P1-009 owns Cognito sessions, internal-user mapping, and `/api/v1`;
- P1-010 now owns membership/role authorization, scoped invitation state, and
  atomic protected-action audit;
- P1-019 through P1-022 own installation creation, binding, and trust lifecycle
  transitions; and
- later feature tickets add configuration, evidence, health, retention, and
  delivery repositories with their own migrations and contracts.

Paired installations are therefore read-only through P1-008 repositories.
Lifecycle mutation cannot be introduced accidentally before its authorization
and state-transition contracts exist.

## 6. Verification

Unit and real-PostgreSQL tests cover:

- strict display-name, time-zone, dimension, identity, cursor, and limit
  validation;
- generated opaque IDs and immutable returned records;
- normal create/read/update and bounded keyset pagination;
- wrong-level scope capability denial;
- wrong-tenant and nonexistent-scope equivalence;
- cross-tenant read, update, list, and create denial without disclosure;
- caller-triggered rollback of multiple writes;
- immediate database-error sanitization, poisoned-transaction behavior, and
  rollback after a caught integrity failure;
- read-only tenant-scoped installation access; and
- transaction/store closure behavior.

The full P1-007 migration and schema suite remains active underneath these
tests, preserving database-level ownership and immutability as defense in depth.

An independent adversarial review on 2026-08-15 found and corrected three
boundary issues before closeout: database errors are now sanitized immediately
rather than only at context exit; facility scope can no longer invoke an
organization-level rename; and leading/trailing controls plus Unicode line or
paragraph separators are rejected before display-name trimming. Closed
transactions also clear their retained connection reference. Regression tests
cover each corrected path.
