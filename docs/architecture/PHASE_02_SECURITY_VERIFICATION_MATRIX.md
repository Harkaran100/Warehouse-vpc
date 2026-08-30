# Phase 2 Security Verification Matrix

**Ticket:** P2-001 — Define Phase 2 live threat model and verification matrix
**Version:** 0.2
**Date:** 2026-08-30
**Status:** Qualified Phase 2 functional closeout approved through P2-028; P2-029 fixed-camera gates transferred intact and unverified at mandatory Phase 3 entry
**Threat model:** [PHASE_02_THREAT_MODEL.md](PHASE_02_THREAT_MODEL.md)
**Execution backlog:** [PHASE_02_EXECUTION_TICKETS.md](../build/PHASE_02_EXECUTION_TICKETS.md)

## 1. Purpose and closure rule

This matrix turns every Phase 2 threat into future executable ownership. It
names the control owner, required focused verification, final gate, and safe
evidence that may support closure. A planned test is not proof that a control
exists. No row is `IMPLEMENTED` or `VERIFIED` solely because this matrix exists.

A threat becomes `VERIFIED` only when its owning control and focused test are
merged, every listed final gate passes against the audited commit, evidence
identifies the command/test, isolated environment, commit, and result, and the
evidence contains no secret, real footage, private camera fact, or account
identifier. A Critical/High finding or mandatory-boundary failure blocks the
applicable gate.

## 2. Verification vocabulary

| Code | Test or evidence type |
|---|---|
| `UNIT` | Pure validation, canonicalization, state-machine, redaction, or renderer behavior. |
| `STORE` | Migration, transaction, identity, retention, lifecycle, or local durable-store constraint. |
| `CONTRACT` | Golden/invalid cloud-edge/API/generated-client compatibility fixture. |
| `INTEGRATION` | Run-scoped local Docker/emulator/PostgreSQL/service workflow with synthetic sources only. |
| `FAULT` | Controlled source, clock, crash, network, disk, database, object, or cloud interruption. |
| `SECURITY` | Adversarial scope/replay/secret/media/IAM/route/policy/scan test. |
| `BROWSER` | Generated-client and browser behavior assertion with server authority retained. |
| `INFRA` | CDK synth/policy/least-privilege/account-guard test. |
| `HOST` | Approved supported-host behavior with no real source until P2-028. |
| `E2E` | Ordered one-camera workflow; P2-025 is synthetic, P2-028 is iPhone-only, and P2-029 is the authorized fixed camera. |

Focused tests live in the Phase 2 locations defined by the backlog: shared
contracts under `tests/phase2/contracts`, cloud under `tests/phase2/cloud`,
edge under `tests/phase2/edge`, cross-cutting checks under `tests/phase2/shared`,
browser tests with a `phase2-` prefix, infrastructure tests with a `phase2-`
prefix, and host runners as `scripts/phase2_*.py` with safe-behavior tests.
P2-003 owns creation of that harness and the isolation rules. Existing Phase 0
and Phase 1 tests are regressions, not baselines to weaken.

## 3. Threat-to-verification matrix

| Threat | Control owner | Required verification | Final gate | Safe evidence required |
|---|---|---|---|---|
| `LIVE-01` | P2-010 | `UNIT/SECURITY`: reject non-RTSP/TCP, public/non-private/unapproved endpoints, redirects, hostname/address ambiguity, and any DNS/socket effect before admission; prove no cloud/browser proxy route | P2-024, P2-028, P2-029 | Synthetic source-admission matrix, guarded network mock result, route/policy absence assertion, redacted safe failure code |
| `LIVE-02` | P2-004, P2-010, P2-011 | `CONTRACT/UNIT/HOST`: admit an audio-advertising source only with video selected and zero audio subscriptions; reject subscribed audio, ONVIF, unsupported codec/protocol, second-camera config, missing MPS, and CPU fallback; retain safe blocked state | P2-023, P2-028, P2-029 | Capability/configuration fixture results and safe MPS admission output without host identifiers |
| `LIVE-03` | P2-010, P2-013 | `SECURITY`: traverse per-run URI/user/password/client-string canaries through all new process errors, logs, metrics, diagnostics, ordinary persistence, browser/API/generated artifacts, and overlay labels | P2-024 | Channel inventory, zero-match scan, and redacted safe-error assertions; no raw scanner output committed |
| `LIVE-04` | P2-005, P2-007, P2-010, P2-014, P2-015 | `CONTRACT/INTEGRATION/SECURITY`: substitute tenant, facility, installation, camera, credential version, profile, and configuration IDs on every setup/test/snapshot/control/recovery request | P2-024, P2-025 | Non-disclosing denials, permitted-action audit assertion, and no-source-open assertion |
| `CFG2-01` | P2-004, P2-007, P2-009, P2-015 | `CONTRACT/STORE/FAULT`: reject tampered, wrong-scope, non-live reinterpretation, unsupported capability, replay/downgrade, and partial apply; restart proves complete old or new state only | P2-023, P2-025 | Canonical digest/version fixture, rejection reason, unchanged active state, atomic-recovery result |
| `CTRL-01` | P2-007, P2-018–P2-022 | `INTEGRATION/BROWSER/SECURITY`: require distinct scoped/audited procedure confirmation, start, pause, and two-step review; attempt substitutions and review mutation | P2-024, P2-025 | Action/audit matrix with actor/time/scope/identity and immutable-original assertions |
| `CTRL-02` | P2-015, P2-016 | `FAULT/INTEGRATION`: explicit pause plus restart/reconnect; invalid trust/credential/config/profile/host/disk state; bounded retry exhaustion | P2-023, P2-025, P2-029 | Requested versus acknowledged/blocked state and no-auto-resume assertions |
| `SETUP-01` | P2-005, P2-010, P2-014, P2-019 | `UNIT/INTEGRATION/FAULT`: setup while monitoring, concurrent requests, stale/failed source test, repeated snapshot request, and source-open counter | P2-023, P2-025, P2-028 | One-operation/one-source assertion, safe defer/reject state, exact explicit snapshot operation record |
| `SETUP-02` | P2-005, P2-006, P2-014, P2-020 | `STORE/CONTRACT/SECURITY`: malformed/oversize/wrong-kind/corrupt/cross-scope snapshot, expired/reused grant, invalid dimensions, and mismatched zone frame space | P2-023, P2-024, P2-025 | Verified-manifest rejection, exact scoped grant behavior, immutable profile/frame-space result |
| `OBS-01` | P2-010, P2-011, P2-016 | `FAULT/UNIT`: auth/open/decode failures, stale frames, source loss, reconnect storm/exhaustion, and resolution change; assert no event or false healthy state | P2-023, P2-025, P2-029 | Bounded operation/coverage transition sequence and safe error codes |
| `OBS-02` | P2-009, P2-011, P2-012, P2-016 | `STORE/FAULT/E2E`: inject reconnect, restart, source/config/credential replacement, and resolution boundary between candidate frames; assert new session/reset/gap/no cross-gap event | P2-023, P2-025, P2-029 | Session/gap/event provenance fixture and one-boundary-per-discontinuity result |
| `OBS-03` | P2-004, P2-011, P2-016 | `UNIT/FAULT`: unsafe initial clock offset and forward/backward wall-clock jump while monotonic processing continues | P2-023, P2-024, P2-025 | Visible no-event safe state, monotonic ordering, and absence of untrustworthy occurrence attribution |
| `EDGE2-01` | P2-009, P2-012, P2-017 | `STORE/FAULT`: disk reserve/full, SQLite/migration fault, evidence-finalization interruption, cloud/object outage, ambiguous acknowledgement, crash, restart, and shutdown | P2-023, P2-025, P2-029 | Transaction/recovery assertions: complete local effect or none, retained pending work, one cloud effect, bounded stop |
| `EVID-01` | P2-004, P2-012, P2-014, P2-017 | `CONTRACT/SECURITY/INFRA`: attempt continuous/raw/preview/generic object, route, grant, broker, manifest, report, diagnostic, or support path; scan API/OpenAPI/client/IaC/output shape | P2-024, P2-025, P2-028, P2-029 | Structural absence checks, denied operation, raw-frame canary zero-match result |
| `EVID-02` | P2-012, P2-014, P2-017, P2-018 | `STORE/SECURITY/FAULT`: cross-scope playback, expired/reused exact-version grant, object/metadata mismatch, 30-day deletion, 12-month metadata expiry, delete/recovery interruption | P2-023, P2-024, P2-027 | Scoped audited access and confirmed retention/reconciliation states |
| `OVERLAY-01` | P2-013 | `UNIT/SECURITY/HOST`: default off; listener/socket/remote-control/persistence/export/logging absent; slow/failing/closed overlay drops handoff without changing inference, evidence, coverage, or shutdown | P2-024, P2-028 | Local process-boundary assertions, no-network/no-write result, non-blocking timing/state fixture |
| `REVIEW-01` | P2-018, P2-022 | `INTEGRATION/BROWSER/SECURITY`: tenant/facility/event/evidence substitution, playback without verified evidence, review mutation, unsafe note payload, and browser live-media field/route attempt | P2-024, P2-025 | Non-disclosing denials, audited permitted grant, immutable event/configuration, safely rendered bounded note, route/state absence |
| `PRIV-01` | P2-003, P2-024 | `SECURITY`: fixture/documentation/report/generated-artifact/output-channel inventory contains only synthetic canaries and safe aggregates; source/open network guard rejects real endpoint use in automated suites | P2-024, P2-030 | Inventory and zero-match scans; no private record, footage, endpoint, or credential committed |
| `PRIV-02` | P2-007, P2-013 | `SECURITY/BROWSER`: schema/route/model/dependency checks reject facial/identity/training fields/sinks; overlay/report wording does not claim calibrated probability or model accuracy | P2-024, P2-030 | Structural absence test and safe calibration-record/report review |
| `AWS2-01` | P2-002, P2-026, P2-027 | `INFRA/SECURITY`: account guard/runbook completeness, OIDC/no static CI key, least-privilege policy, tags, budget threshold, NAT/interface-endpoint prohibition, guarded teardown, no committed account fact | P2-026, P2-027, P2-030 | Redacted private checklist attestation, synth/policy results, aggregate cost disposition only |
| `CLOUD2-01` | P2-012, P2-015–P2-018 | `INTEGRATION/FAULT`: cloud/object outage, timeout/ambiguous result, delayed/reordered acknowledgement/projection, recovery with durable outbox | P2-023, P2-025, P2-029 | Exact idempotency receipt/effect, truthful awaiting/degraded/coverage state, reconciliation result |

## 4. Negative guarantees by code surface

The following conditions must be tested wherever the named surface exists. A
future ticket adds the focused test in the same commit as that surface; P2-024
re-runs the complete inventory.

| Forbidden content or behavior | Surfaces requiring a negative assertion | Primary owners |
|---|---|---|
| RTSP URI, credentials, or derived client string | Process launch/arguments/environment, exceptions, logs, metrics, audit, diagnostics, SQLite/files, browser/API/OpenAPI/generated client, overlay, reports, fixtures, test output | P2-010, P2-013, P2-024 |
| Continuous frame/raw preview bytes | Cloud routes, broker messages, grants, manifests, object kinds/keys, event payloads, outbox, logs/metrics/diagnostics/support artifacts, browser/API/client/report state | P2-004, P2-012, P2-014, P2-017, P2-024 |
| Browser/cloud camera control or media path | OpenAPI/API routes, generated client, browser state/UI, CloudFront/API/IoT policies, network listeners, source/process interfaces | P2-004, P2-010, P2-019–P2-022, P2-024 |
| Audio consumption or persistence, ONVIF, public source, port forwarding, second camera, CPU fallback | Source/config schemas, connector track selection, capability gates, dependencies, runtime admission, evidence artifacts, infrastructure, and supported-host runner | P2-004, P2-010, P2-011, P2-024, P2-028 |
| Facial/identity/training/fine-tuning or active/notification behavior | Contracts, persistence, routes, UI text/actions, model integrations, reports, IaC | P2-007, P2-013, P2-018–P2-022, P2-024 |

## 5. Isolation, canary, and evidence rules

P2-003 must provide a unique synthetic run identity and canaries in the format
defined by the threat model. Tests use fake sources, deterministic fake clocks,
in-memory synthetic frame builders, emulated/local cloud services, and synthetic
credential/URI/media canaries only. They never require real AWS, a real camera,
real device certificate, real credential, private intake record, or footage.

Cleanup enumerates only resources created for the validated run, refuses an
unknown/mismatched environment or run, and retains only bounded sanitized
failure evidence. No test may broaden a cleanup target, reuse a real endpoint,
or weaken an existing Phase 0/1 test to accommodate Phase 2 work.

Repository evidence records safe test names/commands, commit, isolated
environment class, result, and concise aggregate measurements. Raw frame data,
real identifiers, credentials, URLs, private intake records, and bulky raw scan
output remain outside the repository.

## 6. Cross-document validation and P2-001 completion statement

Before P2-001 is complete:

1. every threat ID in `PHASE_02_THREAT_MODEL.md` appears exactly once in
   Section 3 of this matrix;
2. every row has at least one owner, required verification, and final gate;
3. every owner/gate ticket exists in the execution backlog;
4. every high-risk condition in parent-plan Section 8 and every code-enforceable
   scope exclusion has a row or Section 4 negative guarantee; and
5. no row represents a future implementation claim as completed.

Those design conditions are met. P2-002–P2-028 subsequently implemented and
verified their owned controls and applicable gates. Under the founder-approved
2026-08-30 boundary amendment, P2-029 remains the traceable owner of the
fixed-camera measurement obligations transferred to mandatory Phase 3 entry;
they are not marked verified or waived. P2-030 records the qualified functional
closeout. Any row whose final gate includes P2-029 stays unverified until that
entry qualification passes.
