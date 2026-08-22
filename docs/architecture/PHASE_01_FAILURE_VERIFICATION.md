# Phase 1 Cross-Component Failure and Compatibility Verification

**Ticket:** P1-040
**Status:** Implemented and verified locally

P1-040 is the serial failure gate before security, development-host E2E, and
founder closeout. It adds no product authority or new data flow. It makes the
existing focused failure tests executable as one reproducible gate, with an
explicit run-scoped Docker environment so cloud durability tests cannot be
silently skipped.

Run it with the identifier printed by `make phase1-env`:

```text
make test-phase1-failure RUN_ID=<validated-run-id>
```

The gate covers all Phase 1 cloud, edge, contract, shared, web, and
infrastructure tests. The cloud suite receives the required `--phase1-run-id`;
each test gets an isolated PostgreSQL schema and the run-scoped AWS emulator.
The run is verified and cleaned with `make phase1-env-verify` and
`make phase1-env-clean`.

The required durable-boundary evidence is maintained in the feature-owned
tests: pairing lost-response/restart, configuration tamper/current-previous
compatibility/crash recovery, secret delivery interruption, event and evidence
replay/upload reconciliation, exact retention deletion, edge migration/disk/
corruption/restart recovery, health ordering/skew, and guarded environment
migration/cleanup. The P1-005 verification matrix remains authoritative for
the exact threat-to-test mapping.

Any discovered defect may be repaired only within the approved Phase 1 design.
A finding that changes an approved contract, retention rule, trust boundary, or
deployment decision is escalated rather than silently redesigned.
