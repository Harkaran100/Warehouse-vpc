# Phase 1 Foundation End-to-End Verification

**Ticket:** P1-042
**Status:** Implemented and verified locally

P1-042 is the final engineering gate before the founder closeout report. It
adds no product authority, live-camera behavior, or cloud data flow. It turns
the approved Section 15 foundation scenario and Phase 0 regression obligations
into reproducible commands on the existing Apple Silicon macOS/MPS host.

Start a fresh P1-006 environment, then run the gate with its printed run ID:

```text
make phase1-env
make test-phase1-e2e RUN_ID=<validated-run-id>
make phase1-env-verify RUN_ID=<validated-run-id>
make phase1-env-clean RUN_ID=<validated-run-id>
```

`test-phase1-e2e` deliberately treats the completed P1-041 security gate as a
prerequisite rather than silently re-running scans. It executes the ordered
foundation scenario against the run-scoped PostgreSQL and AWS emulator, then
executes the complete Phase 0 regression matrix on the supported host.

## Foundation scenario evidence

The scenario selects the feature-owned integration tests in the same order as
the approved acceptance sequence. Each test owns an isolated tenant, database,
edge installation, or object scope; this prevents a passing earlier step from
masking a later authorization or retry failure.

| Steps | Evidence command | Required result |
|---|---|---|
| 1. Test tenant/facility administrator | `test_tenant_bootstrap.py::test_bootstrap_converges_to_one_audited_tenant_and_ordinary_facility_flow` | One controlled tenant bootstrap and ordinary scoped facility flow. |
| 2. Install supported-host agent | `scripts/phase1_e2e_host.py` runtime lifecycle | Actual MPS admission, unpaired install/start/status/diagnostics/restart/stop/uninstall. |
| 3. Pair | `test_pairing.py::test_confirmed_pairing_is_single_use_idempotent_and_audited` | One durable installation binding and audit. |
| 4–5. Register camera and mask credential | setup and credential create/replace tests | Camera metadata is scoped; plaintext credential is never retained or returned. |
| 6. Deliver credential | `test_configuration_polling.py::test_credential_delivery_pins_one_version_to_a_retried_paired_operation` | Only the paired agent receives the stable authorized version. |
| 7–8. Apply valid configuration; reject incompatible configuration | configuration acknowledgement and incompatible-publication tests | Exact applied digest is projected; invalid bundle cannot replace prior active state. |
| 9–11. Create recorded event/evidence/outbox; survive interruption and ambiguous retry | Phase 0 outbox adaptation, evidence delivery, and lost-PUT reconciliation tests | One bounded event/object effect and original acknowledgement; no duplicate object upload. |
| 12. Become stale/offline | `test_health.py::test_server_time_projects_stale_offline_and_revoked_once` | Staleness is explicit and no SMS path exists. |
| 13–14. Rotate credentials then revoke agent | trust-lifecycle, camera credential, pairing revocation, and revoked-agent request tests | Protected rotation succeeds; revoked identity loses configuration, secret, upload, and heartbeat authority. |
| 15. Scan every output channel | `test_observability_canary.py::test_runtime_canary_traverses_every_implemented_output_channel` | Synthetic canary is rejected from logs, errors, metrics, audit, diagnostics, exports, and snapshots. |

The selector is maintained in `make test-phase1-foundation-scenario` and writes
`build/reports/pytest-phase1-foundation-scenario.xml`. Its fresh local execution
passed 21 tests: the canary test runs once for each implemented canary class.

## Supported-host and Phase 0 regression evidence

`make test-phase0-regression` runs:

1. all Phase 0 unit/fault tests (`tests/test_*.py -m 'not integration'`),
   including damaged-source and cooperative shutdown behavior;
2. the three real-model MPS tests in `tests/test_agent.py -m integration`; and
3. `scripts/phase1_e2e_host.py`, which uses a private run directory beneath
   `build/phase1-e2e/` for the actual MPS runtime lifecycle and public Layers
   1–9 scripts.

The host runner executes smoke, ingestion, inference, zone overlay, VPD,
evidence, recorded-agent, review, and reporting paths. It validates SQLite
integrity and confirms at least one reviewed `CORRECT` event before writing a
secret-safe `summary.json`. The runner uses only the approved recorded
`data/clips/sample.mp4`; it starts the Phase 1 runtime unpaired and idle, never
opens RTSP, never accepts a real credential, and records
`continuous_video_transfer: false` in its summary.

Fresh local evidence passed: 272 Phase 0 unit tests, 3 real-MPS integration
tests, all 21 scenario tests, and every host runner stage. Raw JUnit output,
the retained redacted runtime diagnostic, SQLite databases, clips, overlays, and
summaries stay under ignored `build/` paths and are not committed. The runtime's
own temporary diagnostic copy is removed with the unpaired runtime; the runner
retains `runtime-diagnostic.zip` alongside `summary.json` for this exact run.

## Scope boundary

This gate proves Phase 1's recorded/synthetic platform foundation, not Phase 2
live monitoring. It does not create a production RTSP connection, continuous
video transfer, live inference workflow, camera setup snapshot, review UI, SMS,
or a pilot-server claim. P1-043 records this evidence and requires founder
approval before Phase 2 begins.
