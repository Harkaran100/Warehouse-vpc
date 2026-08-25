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

## Ordered synthetic scenario

| Step | Feature-owned integration evidence | What it proves |
|---|---|---|
| 1–2 | protected source-test, setup-operation, and verified snapshot tests | A bounded fake source produces only safe facts; one explicit snapshot follows a valid test. |
| 3 | immutable location-profile test | A named frame-aware zone is scoped, immutable, and audited. |
| 4–6 | confirmation/publish, configuration-poll, and edge-control tests | W-SAF-004 confirmation, immutable bundle delivery, acknowledgement, and requested SHADOW remain separate and durable. |
| 7–8 | live-execution, finalization, and existing-dispatcher tests | A fake-source session produces one bounded event/evidence effect through the existing exact-sync path. |
| 9 | review/report tests plus Phase 2 browser tests | A scoped reviewer labels immutable evidence and sees truthful report denominators through the generated static client. |
| 10–12 | reconnect/configuration boundary, credential/storage blocking, and explicit-pause tests | A discontinuity opens a gap and resets state; unsafe credential/configuration conditions block; pause cannot auto-resume. |

Every selected Python test runs in the P2-003 Docker/PostgreSQL/AWS-emulator
environment and uses synthetic frames, fakes, or controlled test adapters. The
browser and infrastructure boundaries run from their existing Phase 2 test
targets. The runner writes only ignored JUnit and generated artifacts.

## Scope boundary

This gate demonstrates local synthetic composition only. It does not establish
a camera connection, MPS cadence, real-cloud behavior, a pilot claim, hardware
capacity, model accuracy, active enforcement, or Phase 2 closeout. P2-026,
P2-027, and P2-028 own those later boundaries.

## Completion evidence

On 2026-08-25, `make test-phase2-e2e` passed in fresh isolated P2-003 and
P1-006 environments. The run completed all sixteen ordered scenario selectors,
the Phase 2 browser and infrastructure suites, the P1 durable failure boundary,
the Phase 0 non-integration unit/fault suite, and the generated-artifact scan.
Both environments were cleaned through their exact run-scoped cleanup commands.
The result is synthetic-only and is not evidence of a camera connection, MPS
performance, AWS deployment, capacity, model accuracy, pilot readiness, or
active enforcement.
