# Phase 4 Reproducible Training and Smoke Harness

**Parent plan:**
[`../build/PHASE_04_WAREHOUSE_MODEL_DEVELOPMENT.md`](../build/PHASE_04_WAREHOUSE_MODEL_DEVELOPMENT.md)

**Manifest contract:**
[`PHASE_04_MODEL_MANIFESTS.md`](PHASE_04_MODEL_MANIFESTS.md)

**Model-result contract:**
[`PHASE_04_MODEL_RESULT_CONTRACT.md`](PHASE_04_MODEL_RESULT_CONTRACT.md)

**Execution ticket:** `P4-008`

**Version:** 0.1

**Date:** 2026-09-06

**Status:** Complete locally with generated fixtures and trainer doubles;
final independent rereview clean after remediation; stage/commit not authorized

## 1. Outcome

P4-008 implements a deterministic, framework-neutral training orchestrator
around the immutable P4-003 manifest identities. It freezes bounded plans,
creates exact attempts, records all terminal outcomes and partial checkpoints,
selects a successful checkpoint only from predeclared validation evidence, and
emits a complete attempted-run ledger plus safe summary. Ledgers and plan
reports have strict content-addressed loaders so a process restart cannot turn
non-canonical, detached or altered bytes into accepted experiment history.

This ticket does **not** load YOLO, train on real media, read a model weight,
download an artifact, invoke Ultralytics, access a network, execute the future
Mac/MPS command, or make a performance/capacity claim. The real trainer adapter
and executable smoke entry point remain P4-009 work after exact inputs receive
`G4-INPUT` authorization and admission.

## 2. Frozen plan boundary

`TrainingPlanV1` binds:

- one clean repository identity and exact execution environment/dependency
  locks;
- the exact base-model, dataset, split and ontology-conversion manifest
  references;
- the exact pipeline and augmentation-policy identity;
- a closed, canonical parameter set;
- explicit epoch, wall-time, training/validation sample and checkpoint limits;
- one validation-only checkpoint metric, direction and deterministic tie
  breaker;
- every predeclared stable run identity and seed set;
- a finite attempt limit, a closed set of approved trainer-owned failure codes
  and an explicit resumable subset; and
- a trainer identity that disables automatic downloads and telemetry.

Freezing revalidates the complete P4-003 manifest collection. Every dataset
must have exactly one selected split and conversion, both `TRAIN` and
`VALIDATION` must exist and be consumed, and the pipeline/conversion ontology
digests must agree. Mutable paths and filenames are not accepted as input
identity.

Synthetic smoke plans are capped at two epochs, 64 training samples, 64
validation samples and ten minutes. The later admitted-model smoke is stricter:
one epoch, 64 samples per partition, ten minutes, Darwin/arm64/MPS, and
operating-system network denial. A promotion-oriented candidate plan requires
at least three distinct predeclared seed sets.

## 3. Attempt and retry semantics

Each `TrainingAttemptRequestV1` binds the frozen plan digest, one planned run,
its exact seed set, attempt number and immutable request time.

- Attempt 1 is `INITIAL` and has no checkpoint.
- A later `RESTART` deliberately starts without a checkpoint.
- A later `RESUME` is accepted only when the immediately preceding attempt
  ended with a predeclared resumable failure and the request binds the exact
  ID, step, format and byte digest of one retained checkpoint from that attempt.
- Attempts are contiguous, capped and impossible after success.
- Repeating the exact same request returns the existing record without calling
  the trainer again. Reusing the same run/attempt identity with different
  request bytes fails.
- Each P4-003 run manifest binds its `RunRecord.configuration` to the exact
  attempt-request identity—not merely the shared plan—so `INITIAL`, `RESTART`
  and `RESUME` provenance and any resume checkpoint remain distinguishable.

Backend exceptions, malformed boundaries and malformed receipts become safe
failed attempt records. Their raw exception text is not retained. Thus a
trainer failure cannot disappear merely because it failed before producing a
normal receipt. A validated receipt must also serialize under the canonical
JSON profile; negative zero, invalid Unicode and other non-canonical trainer
metadata are recorded as `invalid-trainer-receipt`, not misreported as an
artifact-capacity failure.

Trainer-owned failure codes must use the separate `trainer-...` namespace and
must appear in the frozen plan. They cannot impersonate harness-owned failures
such as `network-access-denied`. An unknown trainer code is reduced to the safe
`unapproved-trainer-failure-code`; its raw value is not copied into the ledger
or safe summary. The harness evaluates all receipt deviations before it builds
a record. If several fields contradict the frozen plan, it records one
sanitized `invalid-trainer-receipt` with unavailable resource observations
instead of allowing one deviation to hide another or escape terminal history.

## 4. Network and trainer boundary

P4-008 supplies `NetworkDenyGuard` to generated-fixture trainer doubles; every
declared access raises `NetworkAccessDenied`. A boundary mismatch, declared
network attempt, automatic-download attempt, telemetry-capable adapter,
unexpected parameter or changed input/configuration/environment identity fails
the attempt and produces no selected model.

The in-process guard is intentionally valid only for synthetic tests. It is not
claimed as containment for third-party model code. Any admitted-model smoke or
real training plan requires an operating-system-enforced deny-all runner. P4-009
must implement and verify that runner before importing or invoking the real
trainer adapter.

## 5. Checkpoints and honest experiment completeness

The trainer returns content identities and validation measurements for every
retained checkpoint. The orchestrator—not the trainer—applies the frozen metric
direction and tie breaker. The selected `TRAINED` output preserves the exact
chosen checkpoint bytes and receives a deterministic artifact identity.

No development-test or blind-final result can select a checkpoint through this
interface. Checkpoint identities, steps and byte records are unique and must
fit the P4-003 manifest contract. The structural ceiling is 255 checkpoints per
attempt because the selected `TRAINED` artifact occupies the 256th P4-003
output slot. Plan admission applies the stricter actual limit by proving that a
manifest filled with maximal valid UTF-8 output metadata still fits P4-003's
120 KiB canonical envelope. Impossible steps, empty successful work and
unacknowledged resource-limit overruns fail closed.

`TrainingRunLedgerV1` retains every attempt. `TrainingPlanReportV1` lists every
predeclared run and remains `INCOMPLETE` while any seed is absent or still has
attempts available. It reports `COMPLETE_SUCCEEDED` only when all planned runs
succeed and `COMPLETE_WITH_FAILURE` when all runs are terminal but at least one
failed or aborted. It never names a single cross-seed “best run,” so omitted or
unfavorable seeds cannot be hidden behind one successful artifact.

Every retained record is rechecked against the frozen plan before replay,
summary or manifest export. That semantic check recomputes request identity,
checkpoint selection and trained-artifact identity and verifies exact
repository, environment, seeds, bounds and checkpoint policy. The plan report
binds the exact ledger digest and its strict loader byte-replays the report from
that plan and ledger. Duplicate or omitted run summaries therefore cannot be
substituted. Plan admission also conservatively proves that the maximum
declared run/attempt/checkpoint ledger fits the 8 MiB immutable artifact limit,
so an accepted maximum cannot fail serialization only after training runs.
An additional fail-safe converts any unexpected manifest or ledger capacity
exception into a small immutable `artifact-capacity-exceeded` attempt instead
of allowing completed trainer work to disappear without a terminal record.

## 6. Resource and claim boundary

Every receipt records bounded wall time, peak resident bytes, optional peak
accelerator bytes, completed epochs, processed training/validation samples and
checkpoint count. An explicit `COMPLETE`, `PARTIAL` or `UNAVAILABLE` status
prevents absent telemetry from looking like measured zero. Successful training
requires a complete observation. Wall time is checked twice: against the
trainer's resource counter and independently against the receipt's start and
completion timestamps. The same timestamp-duration bound is rechecked whenever
a ledger is loaded, summarized or exported. These are engineering observations
from one attempt; they do not establish training throughput, server sizing,
production capacity or real-camera performance.

Replay validation is bidirectional for the harness-owned
`resource-bound-exceeded` diagnosis: at least one recorded counter, retained
checkpoint count or timestamp duration must actually exceed the frozen plan.
This prevents a reconstructed in-bounds failure from borrowing a trusted
harness diagnosis.

The safe per-attempt output is limited to run/attempt identity, terminal status
and safe failure code, resource-observation status, completed epochs, wall
time, checkpoint count and the selected artifact digest. It contains no input
path, source locator, exception text, media, credential or private metadata.

## 7. Mac/MPS handoff

`MacMpsSmokeDefinitionV1` freezes the future command contract:

- `G4-INPUT` must be granted;
- the exact base artifact and a tiny dataset slice must already be admitted;
- the host is Darwin/arm64 using MPS;
- the runner denies all network access at the operating-system boundary;
- at most one epoch, 64 samples per partition and ten minutes are permitted;
  and
- output uses the safe summary in §6.

P4-008 only defines this contract. P4-009 owns the protected manifest arguments,
real adapter/entry point, operating-system isolation evidence and actual smoke
execution. If those prerequisites are absent, no real command is available to
run.

## 8. Verification

The focused synthetic suite covers:

- canonical plan freezing and strict schema parsing;
- exact manifest-graph and partition/ontology checks;
- dirty repository, unplanned parameter and changed-input rejection;
- synthetic and Mac/MPS bound enforcement;
- three-seed candidate-plan completeness;
- validation-only deterministic checkpoint selection;
- failed, aborted, restarted, resumed and idempotently replayed attempts;
- invalid, throwing and network-seeking trainer doubles;
- resource overrun and malformed checkpoint rejection;
- plan-aware rejection of reconstructed repository, environment, resource,
  selection and artifact-identity substitutions;
- strict canonical ledger/report reload, exact report-to-ledger replay and
  serialize/reload/resume behavior;
- boolean-version, duplicate-key and non-canonical artifact rejection;
- non-canonical trainer-receipt classification, including negative-zero metric
  and invalid-Unicode cases;
- namespace and frozen-plan enforcement for trainer failure codes, including
  harness-code impersonation and unknown token-shaped value redaction;
- safe terminal recording for receipts with multiple simultaneous deviations;
- reported-counter and independent timestamp-duration wall-time enforcement,
  including reconstructed-ledger rejection;
- the structural 255-checkpoint/256-output ceiling, maximal UTF-8 manifest
  boundary, pre-execution ledger-size admission and terminal capacity fallback;
- full-plan reporting that exposes missing and failed seeds;
- deterministic generated ledger bytes; and
- absence of model-framework, network, filesystem and process dependencies in
  the orchestration module.

These tests demonstrate the synthetic orchestration contract only. P4-009 must
separately demonstrate the admitted real-artifact smoke without weakening this
boundary.

Final independent rereview on 2026-09-06 found no remaining Critical, High,
Medium or Low issue after remediation. Verification passed 70 combined
P4-008/P4-003 tests, 229 Phase 4 tests and 1,307 full-repository tests with 172
expected skips. Ruff, strict Linux/Darwin Mypy, Node lint/typecheck, web/infra
tests, builds, CDK synthesis, export parity, secret scans and the whitespace
check were clean. No real input, model, training, network, cloud resource or
spend was used.
