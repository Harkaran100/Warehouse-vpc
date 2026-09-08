# Phase 4 Offline Model Evaluation and Report Harness

**Parent protocol:**
[`PHASE_03_OFFLINE_EVALUATION_PROTOCOL.md`](PHASE_03_OFFLINE_EVALUATION_PROTOCOL.md)

**Model-result contract:**
[`PHASE_04_MODEL_RESULT_CONTRACT.md`](PHASE_04_MODEL_RESULT_CONTRACT.md)

**Manifest contract:**
[`PHASE_04_MODEL_MANIFESTS.md`](PHASE_04_MODEL_MANIFESTS.md)

**Execution ticket:** `P4-007`

**Version:** 0.1

**Date:** 2026-09-04

**Status:** Complete locally with synthetic predictions; independent review
clean and stage/commit founder-authorized 2026-09-05

## 1. Outcome

P4-007 implements a deterministic, framework-neutral evaluator for the exact
`WarehouseModelResultV1` contract. It compares one selected prediction set with
an immutable ground-truth corpus, retains every attempted run, emits canonical
report and detail artifacts, and returns only `PASS`, `FAIL`, or
`INSUFFICIENT_EVIDENCE`.

This is an offline model-layer tool. It does not load YOLO, read media, download
data, train a model, implement a warehouse rule, measure a real camera, deploy
anything, or prove model quality. P4-014 still owns numeric release gates;
P4-015 and later tickets own real model results.

## 2. Exact evaluation boundary

Every report binds:

- the exact P4-003 model-artifact, dataset, split and ontology-conversion
  manifest references;
- the P4-002 artifact and pipeline identity used by every frame result;
- the exact split-partition membership and duplicate-report records;
- a deterministic ground-truth corpus identity that deliberately excludes the
  candidate model identity, so two model artifacts can be compared over the
  same corpus;
- the metric-suite version and exact evaluation-implementation digest;
- caller-supplied class operating points and measurement settings;
- a separate caller-supplied gate policy;
- every successful, failed or aborted evaluation attempt; and
- the selected prediction, error-detail and report byte identities.

The evaluator rejects a result whose model artifact or frame identity differs
from its declared subject. Every successful attempt must cover every included
sample. Failed and aborted attempts may retain partial predictions but cannot
be selected.

## 3. Ground truth, exclusions and observability

Included samples record independent-group, source-asset, frame and scenario
slice identities plus task-level observability, concrete class boxes, optional
PPE person/item associations, and exact person-region visibility truth.
Tracking evidence is recorded separately as uniquely identified,
non-overlapping temporal units rather than repeated on every frame.

The evaluator fails closed when:

- a ground-truth class is outside the measurement policy;
- a box exceeds its exact frame space;
- a hidden/not-observable task is given positive object ground truth;
- PPE association/visibility truth lacks observable people and PPE authority;
- non-overlapping tracking units are missing when tracking evaluation is
  selected, or supplied when it is not selected; or
- included and excluded sample identities overlap.

Excluded samples remain visible by bounded reason and count but never enter a
metric denominator. Dataset contamination and duplicate leakage are explicit
integrity findings and force an overall `FAIL`, even when numeric metrics pass.

`NO_OBSERVATION` preserves the P4-002 meaning: it is no emitted output, not a
negative claim. Only `PRODUCED` counts as a task decision. `UNCERTAIN`,
`NOT_OBSERVABLE`, `UNSUPPORTED`, and `NO_OBSERVATION` count as abstentions.
Predictions for ground-truth tasks declared not observable are excluded from
box accuracy and counted separately; an asserted `PRODUCED` task in that case
is also an unsafe decision.

## 4. Detection measurements

Detections are deterministically matched one-to-one within sample and class at
the recorded operating IoU threshold. Operating predictions use the exact
per-class confidence threshold in the measurement policy. Reports retain:

- frames and independent groups;
- ground-truth objects and operating predictions;
- true positives, false positives and false negatives;
- duplicate, wrong-class, localization and generic false-positive categories;
- unresolved, out-of-policy, not-observable and uncertain object counts;
- precision, recall, F1 and false positives per frame;
- duplicate, wrong-class and localization-failure rates; and
- class-confidence expected calibration error with fixed bins.

Every missed target is retained even when its overlapping prediction was also
classified as a duplicate, wrong class or localization failure. This makes the
prediction error and the unmet ground-truth obligation independently visible.

`DIAGNOSTIC_INTERPOLATED_BOX_MAP_50_95` is a deterministic 101-point
interpolated, all-area box AP average over the exact 0.50:0.05:0.95 IoU family
for the supplied scorable corpus. It is deliberately named diagnostic, not
official COCO mAP: the current ground-truth contract does not yet carry
individual crowd/ignore or area-range authority. P4-009 and P4-010–P4-012 must
admit, measure and audit those source fields. P4-014 must select and bind an
official
COCO/per-area implementation before any release gate or external claim that
requires official COCO semantics.

## 5. PPE, tracking and abstention measurements

When visible-PPE evaluation is authorized, person/item associations are scored
only after both observations match their ground-truth objects. The report
retains association true/false positives, false negatives, uncertain
association candidates, precision and recall. Person-region visibility is
independently compared with explicit visibility truth, including false-visible
and false-not-observable errors. False-visible uses only expected-hidden region
opportunities as its denominator; false-not-observable uses only
expected-observable opportunities. It never turns a hidden body region or
unmatched item into a missing-PPE compliance conclusion.

When process-local tracking is authorized, the report aggregates exact,
non-overlapping temporal evaluation units for eligible/correct links,
ground-truth tracks, ID switches, fragmentation, event effects, boundary-count
effects and reset-state errors. Units cannot overlap within one source
sequence, cross an admitted independent-group boundary, or collapse to one
frame, preventing the same or non-temporal evidence from being misattributed.
Fragmentations per track is an unbounded point count rate—one track can
fragment more than once—so it never receives a binomial Wilson interval.
P4-007 does not manufacture HOTA from per-frame snapshots. P4-019 must bind the
selected tracker and temporal ground truth and may supply the approved HOTA
implementation alongside these units.

Emitted-object candidate resolution/abstention and task coverage, abstention,
decided-error risk and unsafe-decision rate are reported separately from class
confidence. Candidate resolution describes only emitted candidates; it is not
scene/object coverage and does not include silent misses. Recall and task
coverage preserve those separate obligations. A confidence score is never
called accuracy. The current contract reports the frozen operating point; a
later gate requiring a full coverage-risk curve remains insufficient until its
threshold-sweep inputs and metric implementation are explicitly added.

## 6. Scope and gate behavior

The harness always reports an aggregate plus every source, declared scenario
slice and evaluated concrete class. A gate names one exact scope and metric.
Missing scopes, missing metrics, inadequate independent groups, zero
denominators and unavailable confidence bounds produce
`INSUFFICIENT_EVIDENCE`; they do not silently pass or become zero.

Every metric carries its own eligible independent-group count; unrelated
groups cannot satisfy a gate. A Wilson interval is emitted only when each
eligible independent group contributes exactly one Bernoulli trial. Correlated
frames or multiple objects per group still receive an honest point estimate,
but no interval until P4-014 binds an approved cluster-aware method. Bounds are
used conservatively: lower for success metrics and upper for error metrics.
Point estimates without a justified bound cannot satisfy a gate that requires
one.

All caller-supplied gates are mandatory. Therefore an aggregate pass cannot
override a failed or insufficient critical class, source or slice gate. No
numeric threshold is embedded as a product default.

## 7. Repeatability and baseline regression

Successful attempts in the same repeatability group are compared by their
canonical prediction-artifact digest. Too few successful attempts are
`INSUFFICIENT_EVIDENCE`; differing prediction bytes are `FAIL`. The policy
records the required count rather than selecting only the most favorable run.

A regression check accepts only an explicitly qualified immutable baseline and
is comparable only when candidate and baseline bind the same dataset, split,
conversion, partition membership, duplicate report, ground-truth corpus and
measurement policy. The candidate model identity may and normally will differ.
Each regression declares its own minimum independent groups and whether it
requires conservative confidence bounds. A missing/unqualified baseline,
incompatible boundary, inadequate groups, missing bound, missing scope or
absent denominator is reported as insufficient rather than guessed.

## 8. Artifacts and P4-003 integration

P4-007 returns content-addressed immutable bytes for:

1. the candidate-independent ground-truth corpus;
2. the measurement policy;
3. the separate gate policy;
4. every attempt that produced prediction records;
5. a typed error-detail JSONL artifact whose first record binds the corpus,
   selected predictions and exact error count; and
6. the exact qualified baseline report when regression is requested; and
7. the canonical report.

Each evaluation record has its own unique record ID; P4-003 retry identity is
the pair `(RunRecord.run_id, RunRecord.attempt)`, so retries of one stable run
remain distinct. The manifest helper parses the exact corpus, policies,
predictions and qualified baseline, semantically replays the evaluation, and
requires byte-identical artifacts before it binds the selected
prediction/report pair to that attempt's exact successful P4-003 `RunRecord`.
Another successful run or a rewritten count/verdict cannot be substituted.
Filenames and mutable paths are never identity.

## 9. Blind-final and claim controls

The developer interface rejects a blind-final corpus. Only the typed
`BLIND_FINAL_CUSTODIAN` path may evaluate it. This type boundary is defense in
depth, not authorization by itself; P4-021 must supply the protected storage,
one-access execution and disclosure controls.

A P4-007 report carries the literal claim `offline-model-evaluation-only`. It
cannot establish a warehouse rule, model release, production readiness,
capacity, compliance, safety, camera fitness or pilot result.

## 10. Verification boundary

The focused synthetic suite covers perfect, missed, false-positive, duplicate,
wrong-class and localization cases; hidden/not-observable inputs; missing
critical slices; contamination; PPE association and visibility; object
abstention; non-overlapping tracking units; metric-specific independent groups;
conservative confidence gates; exclusions; failed-run retention;
repeatability; qualified baseline regression; adversarial report parsing;
manifest-time semantic replay; blind access; deterministic artifacts; retry
identity; and exact P4-003 run binding.

The suite uses no model weights, external datasets, network, media, training,
camera, cloud resource or paid service. Real metrics remain impossible until
later separately authorized tickets admit exact inputs and model artifacts.
