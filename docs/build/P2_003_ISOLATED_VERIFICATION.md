# P2-003 — Isolated Phase 2 Verification Environment

**Ticket:** P2-003 — Scaffold the isolated Phase 2 verification environment

**Scope:** Local development and automated tests only

## Purpose

P2-003 establishes the one synthetic-only verification foundation for the live
vertical slice before any live workflow code is added. It keeps Phase 2 tests
under a dedicated taxonomy, provides deterministic fake inputs, and can start a
separate local PostgreSQL/Moto run when a later cloud test needs durable service
boundaries.

This is not a camera, RTSP, browser-video, or AWS integration environment. It
does not authenticate to AWS, read an ambient AWS credential, connect to an
endpoint, decode media, or create a cloud resource. Real AWS verification is
P2-026; a real source remains P2-027.

## Test layout and targets

| Boundary | Location | Focused target |
|---|---|---|
| Contracts | `tests/phase2/contracts` | `make test-phase2-contracts` |
| Cloud | `tests/phase2/cloud` | `make test-phase2-cloud` |
| Edge | `tests/phase2/edge` | `make test-phase2-edge` |
| Shared helpers/environment | `tests/phase2/shared` | `make test-phase2-shared` |
| Static browser behavior | `web/tests/browser/phase2-*.spec.ts` | `make test-phase2-web` |
| CDK/infrastructure | `infra/tests/phase2-*.test.ts` | `make test-phase2-infra` |
| All Phase 2 scaffolds | all of the above | `make test-phase2` |

The existing Phase 0 and Phase 1 paths are unchanged. Do not place a Phase 2
test in a Phase 1 directory or weaken a prior test to accommodate it.

## Synthetic helpers

`tests/phase2/shared/fakes.py` owns the initial deterministic test vocabulary:

- an explicitly advanced timezone-aware fake clock;
- a finite in-memory frame source and tiny deterministic byte frames; and
- non-routable source credential/URI canaries.

They have no URI, socket, file, decoder, or credential field. Future tests may
extend these helpers only with data that remains synthetic, bounded, and
non-routable. A canary is a leak-detection marker, not a usable source value.
The shared fixture-tree guard fails if Phase 2 test locations acquire an RTSP
URI, non-loopback HTTP endpoint, AWS access-key-shaped value, private key, or
video fixture.

## Local service lifecycle

The P2 environment reuses the pinned PostgreSQL and Moto image choices and the
shell-free Docker wrapper proven in P1-006, but it is deliberately separate:

- a fresh UUIDv4 run is stored under ignored `.phase2/runs/<run-id>`;
- its Docker Compose project is exactly `wvpc-p2-003-<run-suffix>`, never a
  Phase 1 project;
- generated settings and the manifest are owner-only (`0600`), run-bound, and
  ignored by Git;
- PostgreSQL and Moto publish only random `127.0.0.1` ports; and
- cleanup targets only the manifest-validated P2 Compose project and refuses a
  changed Compose definition or invalid manifest.

Run a complete local smoke cycle with Docker Desktop running:

```sh
make phase2-env
make phase2-env-verify RUN_ID=<run-id printed by phase2-env>
make phase2-env-clean RUN_ID=<same-run-id>
```

`phase2-env` produces synthetic database/emulator settings and source canaries
only. Later cloud tests may request the validated `phase2_local_environment`
fixture with `--phase2-run-id=<run-id>`; that fixture does not print its private
generated settings. It does not seed a camera, RTSP credential, image, clip, or
customer record.

If startup fails, inspect only the bounded ignored run directory, then use its
exact `phase2-env-clean` command. Do not substitute `docker system prune`, a
prefix-based Docker command, broad cleanup, a real AWS account, or a real
camera for this lifecycle.

## P2-003 acceptance boundary

The scaffold provides structure and safe local primitives; it is not evidence
that a live adapter, cloud contract, UI workflow, or final camera flow works.
P2-004 onward add behavior and focused tests. P2-023 through P2-025 compose the
later failure, security/privacy, and local vertical-slice gates.
