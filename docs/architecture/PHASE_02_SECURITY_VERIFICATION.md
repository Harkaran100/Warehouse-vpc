# Phase 2 Security, Privacy, and Negative-Boundary Verification

**Ticket:** P2-024 — Complete Phase 2 security, privacy, and negative-boundary verification
**Status:** Complete locally 2026-08-25; the gate passed against the audited ticket commit
**Depends on:** P2-023
**Threat model:** [PHASE_02_THREAT_MODEL.md](PHASE_02_THREAT_MODEL.md)
**Verification matrix:** [PHASE_02_SECURITY_VERIFICATION_MATRIX.md](PHASE_02_SECURITY_VERIFICATION_MATRIX.md)

## 1. Gate command and isolation

Run the gate only with fresh, verified isolated P1 and P2 environments:

```sh
make test-phase2-security RUN_ID=<phase2-run-id> PHASE1_RUN_ID=<phase1-run-id>
```

The gate requires both run identities, clears only stale generated JUnit XML,
and then runs in order:

1. P2-023's complete P2/P1/Phase-0 durable-boundary suite.
2. Fresh locked Python and Node dependency audits, repository and generated
   artifact secret scans, and CI workflow validation.
3. The P2-024 output inventory against fresh JUnit reports, static browser
   export, generated human client, and CDK synthesis output.

It uses synthetic inputs and local emulators only. It does not open RTSP, use
a camera, deploy AWS resources, or print a canary, source URI, credential,
frame, account fact, or private intake record.

## 2. Adversarial evidence ownership

| Boundary | Required focused evidence re-run by the gate |
|---|---|
| Source admission, DNS/pinned-peer substitution, advertised-audio tolerance with subscribed-audio/codec rejection, secret-safe errors | `tests/phase2/edge/test_live_source.py` |
| No cross-gap event, atomic local state, setup-operation scope substitution, safe recovery | `tests/phase2/edge/test_live_state.py`, `test_live_execution.py`, `test_setup_operations.py` |
| Triggered-only event clips, exact evidence synchronization, retention/recovery | `tests/phase2/edge/test_live_evidence.py`, `test_live_evidence_sync.py`, `tests/phase2/cloud/test_live_evidence_delivery.py`, plus P1 retention tests |
| Tenant/facility/camera/event/evidence scope, verified exact grants, immutable safe review notes | `tests/phase2/cloud/test_live_review_reporting.py`, `test_setup_snapshot_playback.py`, and browser Phase 2 tests |
| Overlay default-off/no-listener/no-persistence/non-blocking guarantee | `tests/phase2/edge/test_live_overlay.py` |
| Browser has no camera/source/continuous-media surface; infrastructure remains deployment-free | `web/tests/phase2-*.test.mjs`, `web/tests/browser/phase2-scaffold.spec.ts`, and `infra/tests/phase2-*.test.ts` |
| Real fixtures, credentials, video, endpoint, and private-record exclusion | `tests/phase2/shared/test_fixture_guard.py` and repository/generated scans |

The complete P2-023 suite also reruns the P1 durable security boundary and
Phase 0 regression suite; no prior assertion is weakened or re-baselined.

## 3. Canary and output inventory

For a fresh run ID, P2-024 constructs one unique synthetic canary for every
class required by the threat model: RTSP URI, username, password, source host,
frame bytes, snapshot bytes, account, and private intake.  The inventory fails
closed when any required collectable output channel is unavailable, empty,
contains a symbolic link, or includes any fresh marker.

The inventory covers four generated/collectable channels: JUnit reports,
static browser export, generated human API client, and CDK synthesis. Focused
tests own safe errors, SQLite state, API responses, review/report projections,
and overlay behavior; the gate reruns those tests before the inventory. There
are no Phase 2 metrics, diagnostics, support-export, or browser-to-camera
implementations. Their absence is maintained by the API/browser/infrastructure
negative tests above rather than treated as an uninspected channel.

The command reports only channel and file counts. Raw scanner output, canaries,
credentials, URLs, footage, private identifiers, and test databases remain out
of the repository.

## 4. Completion rule

P2-024 may be marked complete only after the command passes at the audited
commit, the threat-matrix checks above have current passing evidence, and no
Critical/High security, privacy, false-coverage, or data-integrity finding is
open. A passing local gate does not authorize AWS deployment, a real source,
fixed-camera observation, active enforcement, a capacity claim, or Phase 2
closeout.

## 5. Completion evidence

On 2026-08-25, the complete gate passed in fresh, isolated P2-003 and P1-006
local environments. It completed the P2/P1/Phase-0 durable-boundary suites,
fresh locked Python and Node dependency audits, repository and generated-output
secret scans, CI workflow validation, and the four-channel output inventory.
No Critical or High security, privacy, false-coverage, or data-integrity finding
was identified. The environments were then cleaned through their exact
run-scoped cleanup commands. This is local synthetic verification only and does
not authorize P2-027 or any live-source exercise.
