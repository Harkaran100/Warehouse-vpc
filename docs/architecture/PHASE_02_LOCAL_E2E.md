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
| 1 | `test_composed_configuration_evidence_delivery_and_review_journey` requests cloud setup operations, then executes and reports them through the real edge setup poller/executor using controlled source and snapshot adapters. | The completed source test and bound verified snapshot are the same operations that authorize the location profile. |
| 2 | The cloud confirms, publishes, and starts a bundle; the real edge configuration poller/control service fetches, validates, persists, and acknowledges that exact bundle. | Server authority crosses the actual configuration delivery and edge admission boundary. |
| 3 | The real continuous live adapter and supervisor consume that persisted bundle, evaluate a synthetic frame, and finalize the emitted candidate through the evidence observer. | Configuration, processing/session, candidate, and evidence identities remain joined across the execution boundary. |
| 4 | The existing edge dispatcher calls the real cloud event-ingest, manifest-authorization, and version-verification services through a controlled in-process transport. | The actual outbox and cloud idempotency/evidence paths converge to one verified cloud effect. |
| 5 | The same cloud event is listed, immutably reviewed, and counted by the live-review service. | Review/report consumes the delivered event rather than an independently seeded look-alike. |
| 6 | Separate source, reconnect/configuration-boundary, credential/storage-block, and PAUSE selectors. | Explicit safety behaviors supplement the composed journey without being represented as cross-component composition. |

The composed cloud test and all selected supplements run in the P2-003
Docker/PostgreSQL environment and use synthetic frames, fakes, or controlled
test adapters. The browser and infrastructure boundaries remain separate Phase
2 targets; the gate does not claim that a browser drives the composed backend
test. The runner writes only ignored JUnit and generated artifacts.

## Scope boundary

This gate demonstrates local synthetic composition only. It does not establish
a camera connection, MPS cadence, real-cloud behavior, a pilot claim, hardware
capacity, model accuracy, active enforcement, or Phase 2 closeout. P2-027 and
P2-028 owned the later Phase 2 boundaries; P2-029 retains the fixed-camera
qualification now assigned by ED2-003 to the Phase 8 pre-pilot gate.

## Completion evidence

On 2026-08-25, the scenario was strengthened from sixteen independently seeded
selectors to one cross-boundary cloud-to-edge-to-cloud evidence/review test plus
five explicitly labeled safety supplements. The composed test now exercises the
real setup polling/executor, configuration polling/control, continuous live
adapter/supervisor, evidence finalization, and delivery seams. The complete
vertical-slice target,
Phase 2 browser suite, and infrastructure suite passed against an isolated
P2-003 environment. The broader E2E target continues to own the P1 durable
failure boundary, Phase 0 non-integration unit/fault suite, and generated-
artifact scan. The result is synthetic-only and is not evidence of a camera
connection, MPS performance, AWS deployment, capacity, model accuracy, pilot
readiness, or active enforcement.
