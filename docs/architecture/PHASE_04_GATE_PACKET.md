# Phase 4 Numeric Gates and Experiment Matrix

**Parent protocol:**
[`PHASE_03_OFFLINE_EVALUATION_PROTOCOL.md`](PHASE_03_OFFLINE_EVALUATION_PROTOCOL.md)

**Data disposition:**
[`../research/PHASE_04_FINAL_DATA_DISPOSITION.md`](../research/PHASE_04_FINAL_DATA_DISPOSITION.md)

**Ticket:** P4-014

**Date:** 2026-09-14

**Status:** Exact proposal approved 2026-09-14 through `G4-GATES`; canonical
packet remains immutable and non-authorizing

## 1. Outcome

P4-014 turns the approved evaluation method into one exact proposal containing
numeric model gates, minimum evidence, confidence handling, regression and
repeatability limits, export tolerances, and the complete bounded experiment
matrix. It does not authorize baseline execution, training, new data,
tracking, blind-final access, paid compute, promotion, or deployment.

The owner-only canonical proposal is 18,698 bytes at SHA-256
`5961711f49f468dacbc718cfec60dfe0f59d7355cfce0295899d5802e7eaa30d`.
It is stored outside Git under `runs/p4-014-gates/` on the modeling volume. Its
runner identity is
`405c2eba689b20d450ad21b52aefb2ea5278b44b76b4d3277b1c79456629a8bb`.
The packet binds the exact P4-013 report, exact admitted YOLO26s bytes, current
model/evaluation/training contracts, and all unresolved evidence gaps.

The numbers are product proposal values for an offline, shadow-only,
human-reviewed product. They are not regulatory limits, an industry standard,
a safety certification, or a claim that the current data can satisfy them.
Changing a number after approval creates a new packet version and invalidates
the old approval before further release-oriented comparison or final access.

## 2. Decision logic

The proposal gives higher recall pressure to observations whose absence could
hide an eligible candidate event, while retaining precision floors because
high false-positive volume makes human review unusable. The product still takes
no autonomous safety action. Phase 4 measures observable model facts only;
Phase 5 separately evaluates rule/event correctness and Phase 10 separately
tests a real camera/site.

Every release-critical value uses a one-sided 95% conservative bound. The
primary interval method is a deterministic 10,000-resample percentile
bootstrap over independent source groups using seed `4014001`. Frames from one
scene/sequence are not independent trials. A point estimate alone cannot pass.
Rate metrics that use negative duration use an exact Poisson rate bound, and a
true one-trial-per-group Bernoulli gate may use a Wilson bound. The method,
grouping, seed, and denominator must be visible in the report.

The current source-aware records also cannot support a qualified precision or
false-positive denominator because every target's annotation completeness is
unknown. P4-014A must therefore qualify a target-complete, group-isolated
development-evaluation set before P4-015. Positive-only records remain valid
training inputs only through the separately qualified masking boundary.

The P4-007 evaluator does not yet implement the selected group bootstrap,
official COCO/per-area reporting, or time-based negative rate. P4-015 must add
those frozen methods before it may emit a release-qualified result. Existing
harness output remains diagnostic and the result stays
`INSUFFICIENT_EVIDENCE` until the methods are implemented and replayed on an
adequate corpus.

## 3. Task and class gates

Each precision and recall floor applies to every listed concrete class
separately. It cannot be satisfied by a task aggregate, parent class, AP50, or
another easier class. The bound—not merely the observed point estimate—must
meet the floor.

| Task | Concrete classes | Precision floor | Recall floor | Calibration ECE ceiling | Minimum per class |
|---|---|---:|---:|---:|---:|
| People | person | 90% | 90% | 10% | 75 independent groups, 100 truth objects, 100 predictions |
| Powered vehicles | forklift, mobile industrial robot | 90% | 90% | 10% | 75 groups, 100 truth objects, 100 predictions |
| Pallets/load units | pallet, small load carrier | 85% | 90% | 10% | 60 groups, 100 truth objects, 100 predictions |
| Visible PPE | eye protection, hard hat, high-visibility garment, protective gloves, safety footwear | 90% | 85% | 10% | 60 groups, 75 truth objects, 75 predictions |
| Class-bounded obstructions | cart, ladder | 80% | 90% | 10% | 50 groups, 75 truth objects, 75 predictions |

`powered-pallet-truck` and `hearing-protection` remain unsupported. Parent
classes such as `powered-vehicle`, `load-unit`, `ppe-item`, and
`obstruction-object` may summarize qualified subclasses but cannot receive
training boxes or conceal a missing subclass result.

Official box comparison uses `pycocotools.cocoeval` over IoU 0.50:0.05:0.95
with per-class and per-area results. The frozen operating IoU is 0.50. AP is a
required comparison diagnostic, not the sole release gate; AP50 alone cannot
pass the packet.

## 4. Critical slices and decision safety

Every recall slice requires at least 30 independent groups and 40 eligible
trials for every applicable concrete class, and each class must pass
separately. The proposed minimum is 85% for crowded, low-light, small,
occluded, and fixed-camera people; 85% for low-light, small, occluded, and
fixed-camera powered vehicles; 80% for small, occluded, and fixed-camera load
units; 80% for small, partially visible, and fixed-camera PPE; 80% for
occluded class-bounded obstructions; and 85% for fixed-camera class-bounded
obstructions.

Each supported task and applicable concrete class has its own hard-negative
gate: no more than 2% of its verified negative sampled frames may contain a
target false positive, using at least 50 independent groups and 18,000 sampled
frames. A shared aggregate cannot hide a task- or class-specific failure. This
remains a raw model diagnostic, not a claim about false rule events per hour.

In addition to those numeric critical gates, reporting is mandatory for every
eligible task/class cell across source, real-versus-synthetic origin,
viewpoint, lighting, object-area band, occlusion, truncation, crowding,
negative-scene type, warehouse subtype, and visibility. Temporal reporting
separately covers duration band, entry/exit, motion, source interruption, and
recovery. Each one-dimension-by-task-class cell needs 30 independent groups and
40 eligible trials; inapplicable cells are explicit and insufficient cells
cannot be merged away. Applicability and exact values freeze before execution.
Rule and multi-rule scenario gates remain Phase 5 work because Phase 4 does not
yet execute product rules.

For all task decisions, decision coverage must be at least 80%, error risk
among decided cases no more than 10%, and unsafe decisions on cases that should
be not-observable no more than 2%. Each needs at least 75 groups, 100 decision
cases, and 50 not-observable cases. PPE separately requires:

- at least 90% association precision and recall;
- at least 90% visibility-state accuracy;
- no more than 5% false-visible and 10% false-not-observable outcomes;
- at least 70% decision coverage, no more than 10% decided error, and no more
  than 2% unsafe decisions; and
- at least 75 groups, 100 association trials, and 50 not-observable trials.

Every applicable PPE class must pass these gates separately. They evaluate
visible item/person association and visibility; they do not convert “no
detected item” into a compliance or missing-PPE conclusion.

## 5. Minimum missing evidence

The current evidence has no target-complete development-evaluation boundary,
and P4-013 values are zero for qualified hard-negative records, temporal
sequences, tracks, and blind-final records. The proposal therefore
remains blocked by evidence even if `G4-GATES` approves its future thresholds.

### 5.1 Hard negatives

The smallest acceptable package contains at least 50 independent source
groups, 18,000 verified negative sampled frames, two hours of verified
negative duration, and five declared hard-lookalike categories. Every target's
annotation completeness must be explicit. Unknown or omitted labels never mean
absence.

### 5.2 Tracking

Tracker qualification requires at least 30 independent fixed-camera
sequences, 100 ground-truth tracks, 5,000 eligible links, and at least 20 cases
each for occlusion/reappearance, entry/exit, and stationary/moving transitions,
plus ten reset/recovery cases. Proposed floors are HOTA 70%, detection accuracy
75%, association accuracy 75%, no more than 0.05 ID switches per track, no more
than 0.10 fragmentations per track, and zero reset-state errors. Cross-session
identity is prohibited.

### 5.3 Blind final

The protected final boundary must satisfy every task/slice denominator and
contain at least 150 independent source groups across three capture contexts.
Developers must have had zero prior access. One data-bearing attempt is
permitted and any partial or failed read consumes it. Only the predeclared
aggregate/slice report leaves custody.

Acquiring any exact new evidence requires a later `G4-FINAL-DATA` approval. The
packet does not choose a source or authorize acquisition.

## 6. Regression, repeatability, and export

- Every three-seed candidate run is retained: `4016001`, `4016002`, and
  `4016003`. Native inference is repeated twice and must be byte-identical.
- Each run selects the earliest checkpoint maximizing the validation-only
  `validation.minimum-gate-margin`. The candidate is the highest gate margin,
  then lowest seed on an exact tie. This rule does not hide the other runs.
- A critical metric may degrade by at most two percentage points against a
  qualified comparable baseline; a supporting metric may degrade by at most
  three. Unsafe-decision degradation and new integrity/safety error categories
  are both zero. Unsupported base tasks are `NOT_COMPARABLE`, not zero.
- Native/export comparison uses at least 50 groups and 500 frames spanning all
  critical slices. Class, task status, abstention, and object-count differences
  are zero; the largest permitted box-coordinate difference is one pixel and
  confidence difference is 0.001.

## 7. Frozen experiment matrix

Every entry currently has `execution_authorized=false`, network access denied,
and paid compute denied.

| Experiment | Boundary | Maximum |
|---|---|---|
| P4-015 unchanged-base evaluation | complete development evaluation; unsupported classes remain unsupported | one run, one attempt, two hours |
| P4-014B partial-label adapter qualification | positive evidence plus qualified hard negatives | one run, one attempt, one hour |
| P4-016 real training smoke | same evidence boundary | one seed, one epoch, two attempts, ten minutes each |
| P4-016 YOLO26s candidates | exact adapter/data/configuration | three seeds, 80 epochs each, twelve resumable two-hour attempts per seed |
| P4-016A model-result adapter qualification | trained candidates and complete development evaluation | one run, one attempt, two hours |
| P4-017 candidate evaluation | all three candidate artifacts on the frozen development boundary | three runs, one attempt each, two hours each |
| P4-019 tracker qualification | qualified temporal evidence | one run, one attempt, two hours |
| P4-020 export equivalence | frozen selected detector and evaluation boundary | one run, one attempt, two hours |
| P4-021 blind final | frozen candidate and one-access custodian | one data-bearing run, one attempt, four hours |

The multi-attempt ceiling makes local Mac/MPS training resumable in bounded
two-hour windows. It is a maximum, not an estimate or a requirement to consume
all attempts. A resource failure may lead to a revised packet or a separately
approved compute proposal; it does not silently change batch size, epochs,
seeds, model size, or spending authority.

The proposed local boundary is Darwin/arm64/MPS at 640×640, batch size four,
two workers, checkpoint every epoch, and early-stop patience of 15 epochs. It
caps process resident memory at 12 GiB and each run's retained artifacts at
50 GiB, keeps in-memory dataset caching off, and permits only the separately
qualified `single-sample-mask-safe-v1` augmentation policy. Mosaic, MixUp,
copy-paste, or any other sample-composing augmentation remains disabled.

## 8. Required sequence correction

The gate review gives every missing prerequisite an explicit work owner:

1. **P4-014A — qualify complete development-evaluation evidence:** after
   approval of an exact `G4-FINAL-DATA` action, admit and verify target-complete,
   group-isolated positive, not-observable, and hard-negative evaluation
   evidence satisfying the packet's per-class/slice minimums. Current unknown
   annotations cannot be relabelled to fill this boundary.
2. **P4-014B — implement and qualify partial-label loss masking:** suppress all
   zero-valued class/anchor loss for unknown-coverage targets, including other
   classes at a foreground anchor; prohibit sample-composing augmentation until
   exact mask propagation is proven.
3. **P4-016A — qualify the model-result adapter:** raw YOLO detections do not
   supply the complete product result. After training, qualify the exact
   artifact-bound class mapping, task status/uncertainty, PPE person-item
   association, and region visibility/not-observable behavior before candidate
   evaluation.
4. **P4-014C — qualify temporal tracking evidence:** under an exact later
   `G4-FINAL-DATA` approval, prove the required fixed-camera sequences, tracks,
   links, transitions, occlusions, and reset cases before tracker selection.
5. **P4-014D — establish blind-final custody:** under a separate exact later
   `G4-FINAL-DATA` approval, establish an independent, aggregate-only,
   one-access final boundary before P4-021 without developer data access.

P4-015 and P4-014B may proceed after P4-014A and their named approvals.
P4-016 cannot train until both pass and the founder separately grants
`G4-TRAIN`. P4-017 cannot begin until P4-016A passes. P4-019 requires P4-014C,
and P4-021 requires P4-014D.

## 9. Insufficiency and approval behavior

Any missing scope, eligible denominator, independent-group count, conservative
bound, source/slice result, exact artifact identity, or required evidence role
returns `INSUFFICIENT_EVIDENCE`. An adequately powered breach returns `FAIL`.
Only complete satisfaction returns `PASS`; aggregate improvement cannot offset
a critical failure.

The founder granted `G4-GATES` on 2026-09-14 for the exact packet SHA-256
`5961711f49f468dacbc718cfec60dfe0f59d7355cfce0295899d5802e7eaa30d`.
That decision approves these gates for later baseline and candidate comparison;
it does not mutate the canonical proposal bytes. It does not approve new data,
training, tracker choice, blind access, paid compute, Medium, promotion,
deployment, or a performance claim. Those remain their separately named gates,
and P4-015 remains blocked until P4-014A supplies complete development evidence.
