# Phase 2 Synthetic Local Vertical-Slice Verification

**Ticket:** P2-025 — Pass the isolated local Phase 2 vertical-slice scenario
**Status:** Complete locally 2026-08-25; no real source, AWS, or MPS measurement was used
**Depends on:** P2-024

## Gate command

Create fresh P2 and P1 isolated environments, then run:

```sh
make test-phase2-e2e RUN_ID=<phase2-run-id> PHASE1_RUN_ID=<phase1-run-id>
```

The gate invokes the ordered P2 synthetic scenario, the P1 durable failure
boundary, Phase 0 unit/fault regressions excluding the real-MPS integration
marker, and a fresh generated-artifact scan. It requires neither a live RTSP
endpoint nor a camera, MPS hardware, a real AWS account, or hand-edited JSON.

## Composed synthetic scenario

| Step | Composed integration evidence | What it proves |
|---|---|---|
| 1 | `test_composed_configuration_evidence_delivery_and_review_journey` invokes the cloud setup-operation, verified snapshot, profile, confirmation, publish, and start services in one test state. | One server-authorized bundle is produced from the same completed setup/profile history. |
| 2 | The same test stages that exact bundle in edge SQLite, opens one processing/session boundary, and finalizes one synthetic triggered clip. | Configuration, session, candidate, and evidence identities remain joined across the cloud-to-edge boundary. |
| 3 | The existing edge dispatcher calls the real cloud event-ingest, manifest-authorization, and version-verification services through a controlled in-process transport. | The actual outbox and cloud idempotency/evidence paths converge to one verified cloud effect. |
| 4 | The same cloud event is listed, immutably reviewed, and counted by the live-review service. | Review/report consumes the delivered event rather than an independently seeded look-alike. |
| 5 | Separate source, reconnect/configuration-boundary, credential/storage-block, and PAUSE selectors. | Explicit safety behaviors supplement the composed journey without being represented as cross-component composition. |

The composed cloud test and all selected supplements run in the P2-003
Docker/PostgreSQL environment and use synthetic frames, fakes, or controlled
test adapters. The browser and infrastructure boundaries remain separate Phase
2 targets; the gate does not claim that a browser drives the composed backend
test. The runner writes only ignored JUnit and generated artifacts.

## Scope boundary

This gate demonstrates local synthetic composition only. It does not establish
a camera connection, MPS cadence, real-cloud behavior, a pilot claim, hardware
capacity, model accuracy, active enforcement, or Phase 2 closeout. P2-026,
P2-027, and P2-028 own those later boundaries.

## Completion evidence

On 2026-08-25, the scenario was strengthened from sixteen independently seeded
selectors to one cross-boundary cloud-to-edge-to-cloud evidence/review test plus
five explicitly labeled safety supplements. The complete vertical-slice target,
Phase 2 browser suite, and infrastructure suite passed against an isolated
P2-003 environment. The broader E2E target continues to own the P1 durable
failure boundary, Phase 0 non-integration unit/fault suite, and generated-
artifact scan. The result is synthetic-only and is not evidence of a camera
connection, MPS performance, AWS deployment, capacity, model accuracy, pilot
readiness, or active enforcement.
