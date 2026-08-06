# Phase 0 — v1 Baseline and Closeout

**Parent roadmap:** [`../ROADMAP.md`](../ROADMAP.md)
**Version:** 0.1
**Date:** 2026-08-06
**Status:** Detailed execution plan — ready for review
**Governs:** Final audit, correction, verification, and closeout of the recorded-video v1

## 1. Purpose

Phase 0 turns the existing nine-layer prototype into a trustworthy, reproducible
baseline before the repository gains cloud services, agent pairing, or new
deployment boundaries. It does not add product features. It verifies that the
implementation, layer documents, product requirements, scripts, and tests agree;
fixes only issues that threaten correctness or the next architecture; and records
all remaining limitations with an owning roadmap phase.

The phase ends with evidence that v1 works as a local, recorded-video,
shadow-mode system. Completion is a gate for Phase 1, not a claim that the product
is ready for a warehouse pilot.

## 2. Governing decisions

- v1 accepts recorded video uploads only. RTSP production behaviour belongs to
  Phase 2 even though an experimental RTSP source exists in the repository.
- v1 runs one W-SAF-004 restricted-zone configuration in `SHADOW` mode.
- The v1 Apple Silicon execution path requires MPS. It fails clearly when MPS is
  unavailable; it does not silently fall back to CPU.
- A future production CPU degraded mode is allowed only when it is measured,
  visible to operators, and still meets the configured monitoring requirement.
- Zone coordinates and schedules belong to the immutable location profile and
  use the post-ingestion frame coordinate space.
- A post-ingestion frame whose actual dimensions differ from the active location
  profile is a processing error, not a condition to scale silently.
- Decode failure before the expected end of a recorded file is a processing
  failure. It must not be reported as normal EOF.
- Each finalized evidence record is persisted immediately. Successfully flushed
  records are persisted before a failed run returns, and event counts include
  only successfully inserted rows.
- Reprocessing the exact same upload must eventually be idempotent from the
  customer's perspective. Phase 0 defines the required identity semantics;
  Phase 1 implements the durable identity and synchronization contract unless
  this audit finds a v1 data-integrity blocker that requires an earlier fix.

## 3. Scope

### 3.1 In scope

- Audit the implementation and documentation for Layers 1–9.
- Reverify Layers 1–4 after the previously approved fixes.
- Perform a full audit of Layers 5–9 and their cross-layer integration.
- Run unit, integration, real-model, and layer-script verification.
- Exercise success, empty-result, malformed-input, partial-failure, and shutdown
  paths in proportion to their data-integrity risk.
- Correct defects that meet the Phase 0 fix policy in Section 5.
- Define stable identity and idempotency invariants for Phase 1.
- Record the v1 environment, fixtures, known limitations, and migration inputs.
- Produce a closeout report and, after explicit approval, a reproducible v1 tag.

### 3.2 Out of scope

- Production RTSP ingestion or reconnect behaviour.
- Cloud accounts, APIs, PostgreSQL, object storage, or web UI.
- Live alerts, SMS, active-mode actions, or health notifications.
- Multi-camera execution.
- New templates, VPD operators, model training, or detector fine-tuning.
- Refactoring solely for style or speculative scale.
- Implementing the final cloud synchronization mechanism.
- Declaring the system pilot-ready.

## 4. Required outputs

Phase 0 produces:

1. A layer audit record covering Layers 1–9.
2. A defect register with severity, evidence, disposition, and owning phase.
3. Passing automated and manual verification evidence.
4. An identity and rerun-idempotency design note usable by Phase 1.
5. A v1 known-limitations and migration section in the closeout report.
6. A reproducible baseline identified by commit SHA, dependency lockfile,
   fixture hashes, platform information, and commands.
7. An approved v1 closeout report under `docs/audits/`.
8. A v1 Git tag only after the closeout report is reviewed and approved.

The execution-phase report should be created as
`docs/audits/V1_CLOSEOUT_REPORT.md`. It must report facts and evidence; it must
not convert an untested assumption into a pass.

## 5. Finding classification and fix policy

Every finding receives one of these severities:

| Severity | Meaning | Phase 0 disposition |
|---|---|---|
| Blocker | Can corrupt or lose event/evidence/review data, silently produce a materially wrong rule result, invalidate the full pipeline, or prevent a reproducible baseline | Must fix before the Phase 0 gate |
| High | Breaks a documented v1 contract, hides a processing failure, defeats traceability, or creates an unsafe foundation for Phase 1 | Fix in Phase 0 unless a reviewed design dependency makes Phase 1 the earliest safe owner |
| Medium | Real edge case with bounded impact and an explicit operator-visible workaround | Fix if small and isolated; otherwise document and assign an owner phase |
| Low | Clarity, maintainability, or convenience issue with no present correctness impact | Document; do not expand Phase 0 solely to fix it |

A finding may be deferred only when the closeout report states:

- the observable impact;
- why v1 remains trustworthy without the fix;
- the temporary constraint or workaround;
- the owning roadmap phase; and
- the acceptance test that will close it later.

## 6. Audit method

Each layer audit compares five sources:

1. Product requirements in `docs/02_PRODUCT_SPEC.md`.
2. The v1 contract in `docs/build/00_V1_BUILD_PLAN.md`.
3. The layer's design and definition of done.
4. The implementation and configuration files.
5. Automated tests and the actual layer script output.

For every documented behaviour, the audit records `IMPLEMENTED`, `PARTIAL`,
`NOT_IMPLEMENTED`, `CONTRADICTED`, or `NOT_IN_V1_SCOPE`. Passing tests alone do
not prove a requirement when the test does not exercise the stated behaviour.

## 7. Work packages

### P0-01 — Freeze and inventory the candidate baseline

**Goal:** Establish exactly what is being audited without overwriting user data.

**Actions:**

- Record the starting commit and all uncommitted files.
- Confirm Python, macOS, architecture, Torch, Ultralytics, OpenCV, and MPS
  availability.
- Record the `uv.lock` hash and installed dependency versions.
- Inventory source, tests, scripts, configuration, video fixtures, model
  weights, SQLite databases, and evidence outputs.
- Hash the sample clips, relevant JSON configuration, and model weights used by
  the real-model tests.
- Use isolated temporary databases and evidence directories wherever a test can
  write data. Do not delete or overwrite existing customer-like evidence.
- Record expected frame dimensions, FPS, frame counts, and known event counts as
  test expectations only after they are measured from the selected fixture.

**Verification:** Another checkout at the recorded commit can identify the same
environment inputs and fixtures from the inventory.

### P0-02 — Reverify Layers 1–4

**Goal:** Confirm earlier audit fixes remain correct after integration changes.

**Required checks:**

| Layer | Checks |
|---|---|
| 1 — Environment | Editable package import, documented `chflags` recovery, locked dependencies, MPS availability, explicit failure without the required v1 device, real YOLO smoke test |
| 2 — Ingestion | Timestamp monotonicity, target-FPS sampling, downscale-only behaviour, original dimensions retained when already within bounds, explicit open/decode failures, corrupt/truncated input distinguished from normal EOF, resource cleanup |
| 3 — Inference | Detector abstraction, configured model/device, confidence and class filtering, normalized stable output types, tracker reset boundaries, no YOLO result leakage above the adapter |
| 4 — Location profile | Strict JSON/schema validation, immutable ID/version/hash/snapshot traceability, polygon validity, supported occupancy semantics, zone/profile frame bounds, runtime actual-dimension match |

**Verification:** Layer unit tests and scripts pass, and every previous finding is
marked resolved, still deferred, or reopened with evidence.

### P0-03 — Audit Layer 5: VPD execution

**Goal:** Prove the temporal rule engine is deterministic and implements the v1
rule without hidden template-specific logic.

**Required checks:**

- VPD and schedule configuration reject missing, malformed, and incompatible
  references before processing begins.
- Schedule evaluation handles boundaries, overnight windows, weekdays, and the
  configured time zone as documented.
- Presence duration uses frame timestamps rather than frame count or wall-clock
  processing time.
- Multiple tracks accumulate independently.
- Gap tolerance, cooldown, exit/reset, schedule transitions, and track expiry do
  not create duplicate or stale events.
- The same synthetic observation sequence produces the same semantic result.
- Tracker IDs are treated as run-local implementation data, not durable event
  identity.
- Events contain procedure version and immutable location-profile identity.
- `SHADOW` is preserved downstream and no operational action is possible.
- Unknown detector labels and incompatible zone/profile inputs fail clearly.

**Verification:** Unit tests cover boundary timestamps, multiple tracks, gaps,
schedule on/off transitions, no-detection input, and repeated equivalent input.
The Layer 5 script produces the expected candidate event on the approved clip.

### P0-04 — Audit Layer 6: evidence capture

**Goal:** Prove every returned event is backed by valid, traceable evidence and
partial failures cannot masquerade as success.

**Required checks:**

- Ring-buffer capacity and ordering preserve the configured pre-roll.
- Post-roll completes at the correct timestamp and EOF/shutdown flushes an open
  event using the last processed timestamp.
- Simultaneous or overlapping events do not corrupt one another's files.
- Clip and overlay dimensions, FPS, codecs, and file extensions agree.
- Evidence filenames cannot collide or escape the configured output directory.
- The JSON/database record references files that were successfully finalized.
- A clip-write, overlay-write, filesystem, or serialization failure is surfaced
  and does not produce a false successful record.
- The record preserves event time, rule text, versions, profile hash/snapshot,
  evidence interval, and shadow mode.
- Evidence capture does not send alerts or mutate review labels.

**Verification:** Unit tests use temporary output directories and include normal
completion, EOF flush, multiple events, empty input, and injected write failure.
The Layer 6 script produces an openable clip and overlay matching its record.

### P0-05 — Audit Layer 7: review persistence

**Goal:** Prove event and human-review records remain durable, attributable, and
distinguishable.

**Required checks:**

- SQLite schema creation and migrations are repeatable and transactional.
- Event insertion is idempotent by current event ID and never silently replaces
  an existing event with different content.
- Foreign keys and immutable profile snapshots preserve traceability.
- Review labels are constrained to the supported v1 values.
- A correction never erases the original model result.
- Reviewer identity, timestamp, optional cause, and note are retained.
- Queue ordering and reviewed/unreviewed filtering are deterministic.
- Invalid labels, duplicate reviews, missing events, and unavailable evidence
  receive explicit behaviour and tests.
- SQL queries are parameterized and connections close on success and failure.

**Verification:** `tests/test_review.py` passes against isolated databases. An
event created by Layer 6 can be reviewed through the CLI and queried afterward
without altering its original system fields.

### P0-06 — Audit Layer 8: reporting

**Goal:** Confirm reports calculate only supported v1 metrics and make their
denominators explicit.

**Required checks:**

- Event totals and reviewed/unreviewed counts match the underlying rows.
- Precision is calculated only from reviewed `CORRECT` and `INCORRECT` events.
- Empty denominators return an explicit unavailable result rather than zero or
  division failure.
- Review causes and procedure/profile versions are not silently combined when
  that changes meaning.
- Output distinguishes observed counts from calculated metrics.
- v1 does not claim recall because it lacks sampled normal-period review and
  missed-event labelling.
- Query errors and malformed legacy rows are surfaced rather than omitted.

**Verification:** Reporting unit tests cover empty, partially reviewed, fully
reviewed, and mixed-version datasets. The report CLI matches direct database
counts for the generated test run.

### P0-07 — Audit Layer 9: site-agent orchestration

**Goal:** Prove the unattended recorded-video wrapper composes Layers 2–8
without losing finalized work or hiding failures.

**Required checks:**

- Static configuration and model loading occur once where documented.
- Per-clip evaluator, evidence buffer, and appropriate tracker state reset so
  one upload cannot leak state into the next.
- Actual frame dimensions are checked before inference on every frame.
- Each finalized event is persisted immediately.
- Failure-time flush records are persisted before a failure result returns.
- `events_captured` counts only successfully inserted event records.
- The last processed timestamp is retained for EOF, exception, and shutdown
  flushes.
- `SIGINT` and `SIGTERM` follow a bounded, testable shutdown path.
- Missing, corrupt, truncated, unsupported, and dimension-mismatched clips
  return failures rather than successful zero-event results.
- A failure in inference, evidence, or persistence identifies the failed clip
  and does not incorrectly mark later work successful.
- Processing a directory is deterministic in ordering and reports partial
  success accurately.

**Known design item:** Tracker-generated IDs can change between reruns. Current
v1 event IDs therefore do not establish customer-visible rerun idempotency. This
is documented for Phase 1 unless the audit finds that reruns are already part of
the ordinary v1 workflow and can silently duplicate production-like records.

**Verification:** Agent tests cover success, no event, bad dimensions, ingestion
failure, inference failure, persistence failure, flush failure, and interruption.
The agent script produces a database usable by the review and report scripts.

### P0-08 — Cross-layer failure and invariant audit

**Goal:** Exercise failures at boundaries where isolated layer tests can pass but
the complete pipeline can still lose or misstate data.

Run or construct tests for:

1. Valid clip with an event.
2. Valid clip with no event.
3. Empty or missing source.
4. Corrupt or deliberately truncated source.
5. Invalid camera, detector, VPD, schedule, or location-profile JSON.
6. Zone outside configured frame bounds.
7. Actual decoded dimensions different from the profile.
8. Inference exception after an event begins.
9. Evidence filesystem failure after an event becomes final.
10. Database failure after evidence files are finalized.
11. Shutdown while an event is open.
12. Reprocessing the same clip with the same and then a changed configuration.

For each scenario, record whether the run succeeds or fails, what is persisted,
what is recoverable, what the operator sees, and whether a retry duplicates data.

### P0-09 — Define identity and rerun semantics

**Goal:** Give Phase 1 an explicit identity contract without prematurely
implementing cloud synchronization in v1.

The design note must distinguish:

| Identity | Required meaning |
|---|---|
| `source_asset_id` | Stable identity for an uploaded recording, derived from immutable upload metadata and/or content digest rather than filename alone |
| `processing_run_id` | Unique execution attempt; a retry remains auditable even when it produces no new customer-visible event |
| `stream_session_id` | Future identity for one continuous observable RTSP session, ending on disconnect, source replacement, or incompatible resolution change |
| `event_id` | Durable customer-visible semantic event identity, independent of run-local tracker IDs |
| `evidence_id` | Identity and digest for one evidence artifact/version |
| `outbox_item_id` | Stable synchronization-operation identity used as an idempotency key |

Required semantics:

- Reprocessing the same source with the same procedure, profile, model/pipeline,
  and materially equivalent observed interval must not create a duplicate
  customer-visible event.
- Each processing attempt remains separately auditable.
- Reprocessing under a changed procedure/profile/model is a distinct evaluation
  and must not overwrite the earlier result.
- Tracker IDs may be stored as diagnostic provenance but cannot be part of the
  durable deduplication contract.
- An idempotency collision with different content is an integrity error, never
  an update or silent success.
- Database, API, and object-storage retries converge on one logical record and
  one verified artifact.

The note must compare candidate event-fingerprint approaches and select one in
the Phase 1 architecture decision process. It must not claim exact timestamp
equality is stable until measured against real reruns.

### P0-10 — Correct approved blockers and regressions

**Goal:** Apply the minimum changes needed to make the baseline trustworthy.

For each approved fix:

- add a failing regression test first when practical;
- change the lowest responsible layer;
- rerun that layer's unit tests and script;
- rerun every dependent layer's tests;
- rerun the full suite before marking the finding resolved;
- update the layer document when the contract changes; and
- keep unrelated refactors out of the fix.

Each correction receives its own coherent commit or a small group of tightly
related commits. Documentation-only planning changes remain separate from
Phase 0 implementation commits.

### P0-11 — Run the final verification matrix

**Goal:** Produce repeatable proof for the v1 definition of done.

On this macOS repository, run the documented flag repair before Python tests or
scripts:

```sh
chflags nohidden .venv .venv/lib .venv/lib/python3.12 \
  .venv/lib/python3.12/site-packages \
  .venv/lib/python3.12/site-packages/_editable_impl_warehouse_vpc.pth
```

Minimum automated checks:

```sh
.venv/bin/python -m pytest tests -v
.venv/bin/ruff check src tests scripts
```

Minimum layer-script checks, using the approved matching sample configuration:

```sh
.venv/bin/python scripts/smoke_test.py
.venv/bin/python scripts/ingest_test.py
.venv/bin/python scripts/inference_test.py
.venv/bin/python scripts/zone_test.py
.venv/bin/python scripts/vpd_test.py
.venv/bin/python scripts/evidence_test.py --no-db
.venv/bin/python scripts/agent.py --clips data/clips/sample.mp4 --db <isolated-db-path>
.venv/bin/python scripts/review.py --db <isolated-db-path> --reviewer closeout
.venv/bin/python scripts/report.py --db <isolated-db-path>
```

`<isolated-db-path>` must be an explicit temporary or closeout-only path, not an
existing database. Interactive review verification must record the label used
and then verify the stored row. If a script cannot direct all output to an
isolated location, Phase 0 must either add that capability or preserve and
inventory the existing output before running it.

The closeout report records commands, exit codes, relevant summaries, fixture
hashes, output locations, and any platform-specific exclusions. A skipped test
requires a reason and prevents the relevant requirement from being marked
verified.

### P0-12 — Closeout report and baseline approval

**Goal:** Make the Phase 0 gate reviewable and durable.

The report must include:

- audited commit and environment;
- layer-by-layer status and evidence;
- all defects fixed during Phase 0;
- remaining limitations and owning phases;
- identity/idempotency decision inputs;
- full verification results;
- v1 migration constraints for the edge/cloud split;
- whether the v1 definition of done is satisfied; and
- a recommendation to approve or reject the baseline.

Only after explicit approval should the repository receive an annotated v1
baseline tag. Creating or pushing a tag is not authorized merely by this plan.

## 8. Execution order

```text
P0-01 inventory
   ↓
P0-02 Layers 1–4 reverification
   ↓
P0-03 → P0-07 Layers 5–9 audits
   ↓
P0-08 cross-layer scenarios
   ↓
P0-09 identity contract
   ↓
P0-10 approved fixes and regressions
   ↓
P0-11 final verification
   ↓
P0-12 report and approval
```

An audit may discover a blocker in an earlier layer. Fix and reverify that
dependency before continuing upward; do not compensate for it in a later layer.

## 9. Phase gate

Phase 0 is complete only when all of the following are true:

- Layers 1–9 have an explicit evidence-backed audit status.
- No open Blocker or High finding threatens v1 integrity or Phase 1 migration.
- All unit and applicable integration tests pass.
- All nine layer paths are exercised through their scripts or an explicitly
  equivalent test.
- A sample recording completes the full unattended pipeline.
- Its event evidence is openable, traceable, reviewable, and reportable.
- Invalid dimensions and corrupt/truncated sources fail descriptively.
- Failure and shutdown paths preserve every successfully finalized event.
- No v1 path can send an operational alert.
- Rerun/idempotency semantics are documented with a Phase 1 owner.
- Every remaining limitation has impact, workaround, owner phase, and future
  acceptance condition.
- The closeout report identifies a reproducible commit and has been approved.

## 10. Definition of done

Phase 0 is done when the Phase 0 gate passes and the approved closeout report is
committed. Phase 1 may then begin. A tag is a release-management action performed
only after separate confirmation; it is not required to draft or review the
Phase 1 plan.
