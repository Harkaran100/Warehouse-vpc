# Phase 1 Cloud Domain Schema

**Ticket:** P1-007
**Date:** 2026-08-15
**Status:** Implemented and verified
**Database:** Aurora Serverless v2, PostgreSQL-compatible
**Access layer:** SQLAlchemy 2 Core
**Migration owner:** Alembic cloud revision chain

## 1. Purpose and scope

P1-007 establishes the smallest relational cloud foundation needed by the
ratified Phase 1 contracts. It defines tenant identity and ownership without
guessing the feature records owned by later tickets.

The foundation contains:

- organizations, facilities, users, memberships, and the two ratified roles;
- logical site agents, physical agent installations, and cameras;
- an append-only audit-record base for P1-010;
- server-owned, expiring user-invitation state added by P1-010; and
- immutable evidence manifests and fixed-retention authority added by P1-011;
- digested single-use pairing challenges and pending confirmation state added by
  P1-019; and
- tenant-scoped idempotency receipts for later retry-safe cloud effects.

Configuration bundles, acknowledgements, events, health history, credentials,
and notification state are not P1-007 tables. Their owning tickets add them
through forward migrations once their exact contracts exist. P1-011 now owns
evidence manifests, fixed retention, and deletion lifecycle state; Phase 2 and
Phase 3 tables are not introduced.

## 2. Ownership model

The database enforces the following hierarchy with composite foreign keys:

```text
organization
├── facility
│   ├── logical site agent
│   │   └── physical agent installation (bound once)
│   └── camera
└── user membership
    ├── organization administrator role
    └── site administrator role for one facility
```

Every lower-level tenant record carries its complete authoritative parent
coordinates. A child cannot combine an organization from one tenant with a
facility, agent, installation, or camera from another. These checks are in
PostgreSQL, not only in repository code.

A camera and a logical site agent are facility-owned siblings. A camera is not
permanently assigned to one installation at this layer; later configuration
bundles identify which paired installation operates which camera. This avoids
turning a replaceable runtime assignment into durable camera ownership.

## 3. Record invariants and validation boundaries

P1-007 deliberately splits durable database invariants from request-level
validation. PostgreSQL rejects malformed opaque IDs, blank bounded text,
non-positive schema versions, invalid enum values, inverted timestamps,
incomplete tenant coordinates, duplicate provider identities, and cross-tenant
relationships. Camera dimensions are optional until the agent observes a
stream, but they must be either both absent or both present, positive, and no
larger than 16384 pixels per axis. PostgreSQL foreign keys use restrictive
deletion so an owned record cannot be silently orphaned.

The following semantic and authorization checks belong to later tickets rather
than being duplicated or guessed in this schema layer:

- P1-008 repositories normalize user-entered names, validate semantic IANA time
  zones, and require an explicit tenant scope for every operation;
- P1-009 and P1-010 authenticate users, authorize role changes, and write
  allowlisted audit payloads atomically with protected actions;
- P1-019 through P1-022 authorize pairing and installation lifecycle
  transitions; and
- P1-029 and P1-030 define complete idempotent delivery responses,
  acknowledgements, retries, and conflict behavior.

This boundary preserves database safety now without prematurely implementing
the API and workflow behavior owned by those tickets.

## 4. Identity and immutability

Durable IDs use the opaque prefixes and exact lowercase-hex lengths ratified in
`PHASE_01_CONTRACT_IDENTITY_CORE.md`. Database checks reject malformed IDs.
Primary identities, creation timestamps, and tenant ownership coordinates are
immutable after creation.

An agent installation is the intentional exception needed for confirmed
pairing: it starts unscoped in `UNPAIRED` or `PAIRING_PENDING`, may acquire one
complete organization/facility/logical-agent binding, and can never be rebound
or cleared afterward. Revocation, expiry, or credential rotation changes its
lifecycle state, not its ownership.

Contract scope discriminators are stored exactly as their lowercase wire values:
`facility`, `agent_installation`, and `camera`.

## 5. Shared primitives

`audit_records` is append-only at the database layer. P1-010 owns the
authorization policy, atomic audit writer, allowlisted/redacted payload model,
and complete action catalogue.

`idempotency_receipts` records the immutable operation identity, complete
tenant scope, operation schema, and payload digest under database uniqueness.
It does not prematurely define event acknowledgements or outbox transport
responses; P1-029 and P1-030 add those feature-specific records.

## 6. Migration policy

The ordered cloud chain is:

1. `p1_007_001` — organizations, users, facilities, memberships, and roles;
2. `p1_007_002` — site agents, one-time-bound installations, and cameras; and
3. `p1_007_003` — append-only audit and idempotency foundations;
4. `p1_010_001` — scoped invitations and the invitation audit identity; and
5. `p1_011_001` — evidence manifests, fixed policy, verification identity, and
   forward-only retention/deletion state.
6. `p1_019_001` — digested pairing challenges, rate state, pending binding,
   confirmation expiry, and durable public certificate result.

Alembic is the sole cloud schema authority. The project runner:

- requires an explicit PostgreSQL connection;
- resolves only a known forward target and rejects downgrade requests;
- takes a PostgreSQL transaction-scoped advisory lock so two deployment jobs
  cannot race the migration chain;
- applies transactional DDL so an interrupted migration leaves no partial
  tables or version marker; and
- repairs forward rather than automatically downgrading production state.

Later changes must be additive and backward-compatible for the relevant
deployment window. A migration runs as an explicit serialized deployment job,
never during ordinary API startup or Lambda invocation.

## 7. Aurora connection behavior

Application engines use Psycopg and SQLAlchemy `NullPool`. Closing a request's
connection therefore closes the physical database connection instead of
retaining an idle process that would prevent Aurora Serverless v2 from
auto-pausing at zero ACUs.

Connection acquisition has a bounded three-attempt default retry window for an
Aurora cold resume, with bounded connection timeouts and safe external failure
messages. Retry applies only while acquiring a connection; database statement,
constraint, and ambiguous-commit failures are never replayed blindly.
Non-loopback database URLs must explicitly enable PostgreSQL TLS; plaintext is
accepted only for loopback-bound local and CI test services.

## 8. Verification

CI starts a digest-pinned PostgreSQL 17 service and runs the cloud database
suite on every change. The suite proves:

- fresh creation and every supported forward revision;
- canonical SQLAlchemy metadata and Alembic-head equivalence;
- concurrent runner serialization and partial-DDL rollback;
- downgrade and unknown-revision refusal without schema damage;
- atomic cross-tenant foreign-key rejection;
- valid defaults plus malformed, blank, null, and boundary-value rejection;
- opaque identities, restrictive parent deletion, and immutable ownership;
- one-time installation binding;
- camera dimensions that are either completely unknown or a valid width-height
  pair, never partially specified;
- append-only audit and immutable idempotency records;
- all valid idempotency scope shapes, uniqueness, and invalid scope rejection;
- lowercase contract-scope compatibility;
- bounded cold-resume retry and unavailable-database behavior; and
- no retained idle application connection after work completes.

Local PostgreSQL integration tests can use a verified P1-006 run without
placing its generated credential on the command line:

```bash
uv run pytest -o pythonpath=src tests/phase1/cloud/test_schema_migrations.py \
  --phase1-run-id=<P1-006-run-id>
```

The test harness validates the guarded run manifest and private connection-file
digest before reading the URL, then creates and removes only random
`p1_007_<hex>` schemas inside the synthetic test database.

An independent adversarial review on 2026-08-15 exercised every P1-007 table
across valid/default, malformed/boundary/null, cross-tenant, immutable,
concurrent-migration, failed-migration, and unknown-revision partitions. It
found and fixed one three-valued-SQL edge case that had allowed only one camera
dimension to be supplied. The canonical metadata and migration now require the
paired invariant described above.
