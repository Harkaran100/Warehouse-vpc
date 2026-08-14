# P1-006 — Isolated Phase 1 Service Environment

**Ticket:** P1-006 — Create the isolated platform development environment

**Scope:** Local development and automated tests only

**Production architecture:** Unchanged; the approved AWS decisions remain authoritative

## Purpose

This environment gives cloud and integration tickets a reproducible, isolated
PostgreSQL and AWS-compatible service boundary without creating an AWS resource
or reading an AWS credential. Every run has a unique UUIDv4, Docker Compose
project, random loopback ports, private generated settings, synthetic seed data,
and an exact cleanup manifest.

The environment satisfies NFR-023–NFR-031a and NFR-040–NFR-043 only as a secure
test foundation. It does not itself implement production authentication,
authorization, evidence upload, RTSP credential delivery, or synchronization.

## Selected local/test services

| Production decision | Local/test implementation | Boundary preserved |
|---|---|---|
| Aurora PostgreSQL | Pinned PostgreSQL 17 container | PostgreSQL protocol; SQLAlchemy, Alembic, and Psycopg dependencies are locked |
| Private S3 | Moto S3 API | Boto3/S3 operations and opaque bucket/object identities |
| AWS Secrets Manager | Moto Secrets Manager API | Boto3 secret create/read API; only a generated canary is used |
| Invite-only Cognito | Moto Cognito IDP API | Invite-only pool/client/user and password-auth token issuance in test mode |
| API Gateway/Lambda/FastAPI | Locked FastAPI, HTTPX, Mangum, Pydantic, and AWS SDK dependencies | Application and Lambda adapters can be implemented by their owning tickets |

Moto is a local API emulator, not a production provider choice or a claim of
complete AWS behavioral equivalence. Deployed AWS integration, IAM, encryption,
Aurora auto-pause/cold-resume, and service-outage tests remain with their owning
tickets and the Phase 1 gates.

## Prerequisites

1. Docker Desktop is running.
2. The repository dependencies are installed with `make bootstrap`.
3. On this macOS repository, the normal `chflags nohidden` repair remains part
   of the Make targets.

Docker Desktop's CLI may live under `~/.docker/bin`; the Make targets add that
directory to `PATH` without changing the user's shell configuration.

## Start and verify with one command

```sh
make phase1-env
```

This command:

1. creates a canonical UUIDv4 run ID and an owner-only state directory;
2. creates a unique Compose project and generated PostgreSQL password;
3. starts pinned PostgreSQL and Moto images on random `127.0.0.1` ports;
4. waits for both container health checks;
5. seeds one synthetic PostgreSQL scope row, one non-video JSON object, one
   canary secret, and one invite-only Cognito test user;
6. proves the test user can obtain a token, then discards its password and token;
7. records every Docker and logical service resource in the run manifest; and
8. independently verifies container ownership/health, exact PostgreSQL seed
   cardinality and identities, exact S3 content/type/metadata, the secret canary,
   and the invite-only Cognito pool/client/confirmed-user settings.

Successful output includes only the run ID and safe local paths, never the
generated database password, canary value, or token:

```text
P1-006 isolated environment ready: <run-id>
Connection settings: .phase1/runs/<run-id>/connection.env
Verify: make phase1-env-verify RUN_ID=<run-id>
Cleanup: make phase1-env-clean RUN_ID=<run-id>
```

The generated `connection.env` is mode `0600`, ignored by Git, explicitly sets
`WAREHOUSE_VPC_ENVIRONMENT=test` and `WAREHOUSE_VPC_AUTH_MODE=test`, and contains
only synthetic local credentials. It must never be copied into CI deployment,
a shared AWS account, or a pilot environment.

## Re-verify one run

Use the exact UUID printed by the start command:

```sh
make phase1-env-verify RUN_ID=<run-id>
```

Verification fails when a container is unhealthy, a Docker ownership label no
longer matches, a seed is absent, duplicated, or changed, private settings do not
match their checksums, or a claimed service setting disagrees with the live run.
Every service-resource section and nested seed inventory has an exact key schema;
unexpected credential-bearing or other fields fail before Docker or service
access. The live secret must independently match the run-bound
`WVPC_CANARY_<run-id>_RTSP_<24-lowercase-hex>` form as well as its recorded ARN
and digest.
PostgreSQL verification passes the password as opaque Psycopg data and fixes the
host and ownership-derived port separately; it never parses the generated URL as
connection authority. Verification does not repair or broaden a run automatically.

## Exact cleanup

```sh
make phase1-env-clean RUN_ID=<run-id>
```

Cleanup loads only `.phase1/runs/<run-id>/manifest.json`, validates the ticket,
test environment, UUIDv4, Compose project, checksum, and canonical Compose
inventory, and checks each live Docker object's exact project and logical-resource
labels. The checksum detects accidental local changes; it is not cleanup
authorization. Live ownership and the fixed Compose definition remain
authoritative. Cleanup reconciles missing crash/retry identities without allowing
an already-recorded logical resource to substitute a new Docker ID, atomically
persists the exact discovered inventory, and then removes only those exact
container IDs, volume names, and network IDs. Ready runs require the complete
canonical inventory before cleanup begins; failed/starting runs safely accept any
canonical subset created before startup stopped. It never uses a prefix, wildcard,
account query, repository root, home directory, or unresolved environment variable.

The run's PostgreSQL data, emulated bucket/object, emulated secret, and Cognito
objects live only inside those recorded containers/volumes. After Docker reports
no resources for that project, cleanup removes only the run's three local files
and then removes empty run-state directories. Missing already-removed resources
are safe on retry; a mismatched resource is retained and reported.

If startup or seeding fails, the command writes `status: failed` and the exact
resources discovered so far to the manifest. Diagnose the retained bounded run,
then invoke the printed cleanup form with that run ID. Do not use `docker system
prune`, broad Compose-project prefixes, or recursive deletion as a substitute.

## Data and network boundaries

- All data is generated for the run. No customer identifier, footage, RTSP URL,
  production token, private key, or working camera credential is accepted.
- The seeded S3 object is a small JSON declaration with
  `contains_customer_footage: false`; there is no video route or media seed.
- PostgreSQL and Moto publish random host ports bound only to `127.0.0.1`.
- Containers share only their unique per-run Compose bridge and publish only
  loopback ports. They have no Docker socket mount, restart policy, production
  configuration, or production AWS credential. Docker Desktop does not publish
  host ports from an `internal` bridge, so local isolation comes from the unique
  network/project, loopback binding, synthetic-only data, and explicit emulator
  credentials rather than an unusable internal-network flag.
- Boto3 sessions use hard-coded nonfunctional emulator credentials and an
  explicit loopback endpoint, so ambient AWS credentials are not consulted.
- The PostgreSQL seed uses an environment-owned `p1_006_environment` schema.
  P1-007 owns the Alembic cloud schema and may replace this seed with its own
  migrations/fixtures without changing run isolation or cleanup semantics.

## Repository verification

Focused unit/security coverage is part of `make test-cloud`. It verifies UUID
and path containment, private file permissions, manifest tamper rejection,
live-label ownership checks, partial-inventory reconciliation, substitution and
extra-resource refusal, exact resource removal, pinned images, loopback ports,
opaque PostgreSQL password handling, exact synthetic seed state, health checks,
the dedicated bridge, absence of Docker-socket mounts, and explicit test-only
generated settings.

The acceptance smoke cycle is:

```sh
make phase1-env
make phase1-env-verify RUN_ID=<run-id>
make phase1-env-clean RUN_ID=<run-id>
```
