# Phase 4 — Warehouse Model Development

**Parent roadmap:** [`../ROADMAP.md`](../ROADMAP.md)

**Phase 3 closeout:**
[`../audits/PHASE_03_CLOSEOUT_REPORT.md`](../audits/PHASE_03_CLOSEOUT_REPORT.md)

**Capability input:**
[`../product/PHASE_03_CAPABILITY_MATRIX.md`](../product/PHASE_03_CAPABILITY_MATRIX.md)

**Model input:**
[`../research/PHASE_03_MODEL_STACK_ASSESSMENT.md`](../research/PHASE_03_MODEL_STACK_ASSESSMENT.md)

**Data input:**
[`../research/PHASE_03_DATASET_RIGHTS_INVENTORY.md`](../research/PHASE_03_DATASET_RIGHTS_INVENTORY.md)

**Evaluation input:**
[`../architecture/PHASE_03_OFFLINE_EVALUATION_PROTOCOL.md`](../architecture/PHASE_03_OFFLINE_EVALUATION_PROTOCOL.md)

**Execution backlog:**
[`PHASE_04_EXECUTION_TICKETS.md`](PHASE_04_EXECUTION_TICKETS.md)

**Decision register:**
[`../architecture/PHASE_04_DECISION_REGISTER.md`](../architecture/PHASE_04_DECISION_REGISTER.md)

**Model-result contract:**
[`../architecture/PHASE_04_MODEL_RESULT_CONTRACT.md`](../architecture/PHASE_04_MODEL_RESULT_CONTRACT.md)

**Manifest contract:**
[`../architecture/PHASE_04_MODEL_MANIFESTS.md`](../architecture/PHASE_04_MODEL_MANIFESTS.md)

**Model-input admission:**
[`../architecture/PHASE_04_MODEL_INPUT_ADMISSION.md`](../architecture/PHASE_04_MODEL_INPUT_ADMISSION.md)

**Annotation normalization:**
[`../architecture/PHASE_04_ANNOTATION_NORMALIZATION.md`](../architecture/PHASE_04_ANNOTATION_NORMALIZATION.md)

**Dataset grouping and split isolation:**
[`../architecture/PHASE_04_SPLIT_ISOLATION.md`](../architecture/PHASE_04_SPLIT_ISOLATION.md)

**Source-aware curation:**
[`../architecture/PHASE_04_SOURCE_AWARE_CURATION.md`](../architecture/PHASE_04_SOURCE_AWARE_CURATION.md)

**Offline model evaluation:**
[`../architecture/PHASE_04_MODEL_EVALUATION.md`](../architecture/PHASE_04_MODEL_EVALUATION.md)

**Training and smoke harness:**
[`../architecture/PHASE_04_TRAINING_HARNESS.md`](../architecture/PHASE_04_TRAINING_HARNESS.md)

**Version:** 0.8

**Date:** 2026-09-16

**Status:** Founder-approved scope and gates. Live progress and authority are
recorded only in [`../STATUS.md`](../STATUS.md).

**Entry baseline:** Phase 3 founder-approved closeout at `92e7508`

## 1. Purpose

Phase 4 produces a reproducible offline warehouse model-package release for the
model tasks required by the approved ten-rule catalogue. It turns Phase 3's
technical choices into controlled data intake, model training, evaluation,
tracking and artifact-release evidence.

This phase is not the ten-rule product. Phase 5 owns rule execution, guided
configuration and recorded-video product workflows. Phase 4 supplies only
versioned observable model results and their honest limitations.

Planning approval does not authorize dataset or weight acquisition, external
terms, paid services, training, temporary compute, deployment, camera use or
hardware purchase. Those actions remain behind the gates in §15.

## 2. Outcome and exit gate

**Outcome:** one exact model-package release identifies every independently
versioned artifact needed to provide the approved Phase 3 model-task outputs:

- people and supported powered warehouse vehicles;
- pallets and supported load units;
- visible PPE items and the inputs needed for person-item association;
- class-bounded visible obstruction-object observations that Phase 5 may
  intersect with configured egress geometry;
- process-local tracks and motion-quality facts needed by temporal rules; and
- explicit uncertainty, unsupported-class and not-observable behavior.

The package may contain one detector or a small set of task-specific artifacts.
That shape is decided by measured evidence, not assumed in advance. One model is
preferred when it meets every required gate without hiding task regressions;
separate artifacts are allowed only when they materially improve a required
task and remain operationally coherent.

**Exit gate:** the founder approves an immutable model-package release whose
exact data, ontology, source model, trained artifacts, tracker, preprocessing,
thresholds, runtime, exports, code and evaluation reports are digest-bound and
reproducible. Every required task must be `PASS`, or the phase remains open with
an explicit `FAIL` or `INSUFFICIENT_EVIDENCE` result.

Passing Phase 4 means only that the exact package satisfied the approved offline
protocol on named data. It does not prove rule correctness, real-camera
reliability, production accuracy, capacity, compliance, safety effectiveness or
customer readiness.

## 3. Governing authority and entry condition

The following documents govern Phase 4 in descending order when they conflict:

1. [`../01_PRODUCT_FOUNDATION.md`](../01_PRODUCT_FOUNDATION.md)
2. [`../02_PRODUCT_SPEC.md`](../02_PRODUCT_SPEC.md)
3. [`../ROADMAP.md`](../ROADMAP.md)
4. the founder-approved Phase 3 decisions and closeout
5. this founder-approved plan
6. the founder-approved
   [`PHASE_04_EXECUTION_TICKETS.md`](PHASE_04_EXECUTION_TICKETS.md)

The Phase 3 handoff baseline is `92e7508`; the approved Phase 4 planning commit
is `9d21e0a`. On 2026-09-02 the founder approved this plan/backlog and authorized
P4-001 under a one-reviewed-ticket-at-a-time, no-push-without-approval policy.
No later Phase 4 or external-action authority is implied.

P2-029 remains an unpassed and unwaived Phase 8 fixed-camera qualification. No
Phase 4 result may cite the prior iPhone/Mac exercise as fixed-camera,
production, multi-camera or capacity evidence.

## 4. Approved inputs not reopened by this plan

This plan retains the following Phase 3 decisions:

- the exact ten warehouse presets and their prohibited claims;
- Ultralytics YOLO26s as the exact starting training base, with YOLO11s retained
  as the proven comparison/rollback baseline;
- YOLO26m only as a conditional escalation after YOLO26s is evaluated against
  frozen gates;
- Addverb Warehouse, LOCO v1 and Construction-PPE as the current technical data
  stack after the founder-approved P4-009A substitution;
- a framework-neutral canonical dataset/ontology manifest with generated
  trainer-specific views;
- one source/inference result stream feeding isolated rule evaluators later;
- no face recognition, identity inference, protected-trait inference,
  individual productivity scoring or safety-critical machine control;
- local-first development, with temporary compute considered only through a
  separate authorization; and
- permanent server procurement deferred to Phase 9.

Phase 4 may narrow an output to what the evidence supports, but it may not add,
remove or materially redefine an approved preset. A required output that cannot
be supported creates a founder decision or keeps Phase 4 open; it does not
silently change Phase 5.

## 5. Status vocabulary

| Status | Meaning |
|---|---|
| `PLANNED` | The contract or work exists only in this approved plan. |
| `SCAFFOLDED` | Local code and synthetic fixtures exist, but no selected external input was used. |
| `ADMITTED` | An exact input version and digest passed the approved intake boundary for one declared purpose. |
| `QUARANTINED` | The input cannot enter a split or run until its named defect is resolved. |
| `EXCLUDED` | The exact input is deliberately outside the release evidence. |
| `DIAGNOSTIC` | A run informs engineering but cannot satisfy a release gate. |
| `PASS` | The exact immutable evaluation subject meets every frozen requirement. |
| `FAIL` | Adequate evidence shows a frozen requirement was breached. |
| `INSUFFICIENT_EVIDENCE` | The required independent denominator, slice, provenance or repeatability is unavailable. |
| `PROMOTED` | Founder-approved immutable model package eligible for Phase 5 recorded-video integration. |

No status is inferred from a filename, model-family name, successful process
exit or vendor benchmark.

## 6. In scope

Phase 4 owns:

1. the exact observable model-task and class ontology for the ten presets;
2. typed framework-neutral model-result, model-artifact, run and release
   manifests;
3. exact artifact digest verification and runtime admission, closing C3-002;
4. safe local dataset/archive intake and quarantine;
5. canonical annotation conversion with loss and uncertainty records;
6. source-group, sequence-group, derivative and near-duplicate split controls;
7. dataset characterization, label audit and model-task coverage reporting;
8. reproducible training and checkpoint-selection tooling;
9. model, association and tracking evaluation under the Phase 3 protocol;
10. predeclared numeric gates after exact-data characterization;
11. bounded YOLO26s fine-tuning and error analysis;
12. conditional Medium evaluation only if separately approved;
13. native/export-runtime equivalence evidence;
14. an immutable model-package manifest and rollback identity; and
15. independent security, privacy, regression and closeout review.

## 7. Explicitly out of scope

Phase 4 does not:

- implement the ten VPD rules or multi-rule runtime;
- add the preset-selection/configuration UI;
- activate live monitoring, notifications or automatic external action;
- connect a real camera, run an AWS deployment or change production state;
- purchase permanent hardware or establish a six-camera capacity claim;
- use customer footage by default;
- treat synthetic or public data as real-site validation;
- claim a person is compliant, authorized, unsafe or productive;
- infer missing PPE when the relevant body region is not observable;
- claim an egress route is clear of unknown or hidden hazards;
- perform open-ended hyperparameter search or report only a favorable run; or
- create model-family-specific types in the core VPD/evidence contracts.

## 8. Required model-task boundary

### 8.1 Initial output groups

| Task ID | Observable output | Supports approved presets | Boundary |
|---|---|---|---|
| `T4-01` | person boxes with confidence and visibility/quality facts | restricted person, personnel congestion, proximity, route separation, PPE association | no identity, intent or complete-coverage claim |
| `T4-02` | supported powered-vehicle boxes/subtypes and trackable motion observations | vehicle queue, proximity, route separation, restricted vehicle, stationary vehicle | no engine state, speed or collision prediction |
| `T4-03` | pallet and supported load-unit boxes/subtypes | vehicle/load queue where configured, blocked egress for named visible classes, pallet dwell | no inventory identity, ownership or hidden-load claim |
| `T4-04` | visible required PPE-item detections associated to an observable person region | required visible PPE missing | `missing` is a later composition result; hidden/not-visible is never absence |
| `T4-05` | supported visible obstruction-object boxes or masks not already covered by `T4-02`/`T4-03`; Phase 5 determines configured-zone occupancy | blocked egress | no open-world “clear,” legal egress or compliance assertion |
| `T4-06` | process-local tracks, motion samples, resets and uncertainty | queue, congestion, proximity, route separation, pallet dwell, stationary vehicle | track IDs are session-local and never person/object identities |

P4-002 freezes the exact canonical class names, subtype relationships,
visibility fields, association inputs and abstention rules. It must distinguish
model outputs from Phase 5 deterministic facts. For example, the model detects
a person and visible vest; Phase 5 determines configured-zone membership,
duration and a visible-item association rule.

### 8.2 Package-shape rule

The first experiment uses one YOLO26s detector where technically supported.
A PPE specialist or another narrowly scoped artifact may join the package only
when a same-data comparison shows that one artifact cannot meet the required
task gates and the additional artifact's cadence, resource and failure behavior
is explicit. Phase 4 does not add a separate model merely because conceptual
packages were named in Phase 3.

Segmentation, pose, depth and calibration outputs remain absent unless a
required selected task cannot be evaluated honestly without one and a plan
amendment approves that addition. The approved ten do not require physical
speed, collision prediction or ergonomic-risk scoring.

## 9. Data lifecycle

### 9.1 Local storage boundary

P4-004 establishes one ignored, permission-restricted workspace such as:

```text
data/modeling/
├── incoming/
├── quarantine/
├── admitted/
├── derived/
├── splits/
├── runs/
└── releases/
```

The exact path is an implementation decision, but all contents remain ignored
by Git. Tracked files contain schemas, code, synthetic fixtures and safe summary
manifests only. Raw media, annotations containing sensitive source details,
weights, predictions, checkpoints and evidence images never enter the
repository.

### 9.2 Intake and admission

Every archive or artifact is untrusted until intake verifies its approved
source/version, expected digest, byte size, declared purpose and safe type.
Intake must reject traversal paths, links escaping the workspace, special files,
unexpected executable content, decompression beyond declared limits and
post-verification mutation. A rejected or ambiguous input moves to quarantine;
the pipeline may not “best effort” it into training.

Model artifacts receive the same treatment. A serialized weight can execute
loader behavior and is not safe merely because it ends in `.pt`. The exact
artifact is verified before an isolated first load, and the admitted digest is
the identity used by every run and release record.

No selected source or model artifact may be downloaded or admitted until the
founder authorizes the exact input/action. The repository records only a safe
approval reference, never private terms or credentials.

### 9.3 Canonical annotation and split controls

The canonical manifest retains source coordinates, boxes and any approved
attributes, visibility/uncertainty, source lineage, ontology version and group
keys. Trainer-specific YOLO files are deterministic derived views and can be
recreated from the canonical manifest.

Before splitting, connected groups bind together the same source, facility,
camera, sequence, run, URL/media origin, participant/object where available,
derivative family and perceptual near-duplicate cluster. One connected group
belongs to exactly one of training, validation, development test, blind final
test or gap analysis. Missing required grouping produces `QUARANTINED`, not a
random per-image split.

### 9.4 Starting-source roles

| Source | Planned role | Required characterization before use |
|---|---|---|
| Addverb Warehouse | broad person, vehicle, pallet/load-unit starting source | exact archive/version/digest, capture/group reconstruction, derivative detection, class and label audit |
| LOCO v1 | logistics-equipment reinforcement and source-separated evaluation slices | sequence/environment grouping, label mapping, adjacent/near-duplicate control, explicit missing-task limits |
| Construction-PPE | visible PPE/person experiments | exact source/digest, publisher split and filename grouping, orphan-label accounting, person-item/visible-absence audit, construction-versus-warehouse domain slices |

These sources cannot be the untouched final test. P4-010A/P4-010B validated
and measured objective corpus facts, P4-011A established
dependency/similarity groups, and P4-012A froze the initial structured-review
plan. P4-012B Batch 1 exposed that one subjective outcome was conflating domain
fit, annotation completeness, and training eligibility; the remaining manual
batches are stopped and cannot certify the corpus.

P4-012C records that calibration result and freezes source-aware class
completeness and positive-only use policy. Because all current completeness is
`UNKNOWN`, ordinary YOLO export/training remains blocked until the training
path proves exact anchor/target loss masking and P4-013/P4-014 disposition
sufficient negative supervision. The mask must suppress every zero-valued
anchor/class target for an unknown-coverage sample, including other classes at
a foreground anchor; broad class selection is insufficient. P4-012D creates
reproducible candidate manifests across all admitted inputs without silently
treating an unlabeled target as absent. P4-013 qualifies a separate blind
final-test source and temporal evidence or returns
`INSUFFICIENT_EVIDENCE`. It does not default to founder-recorded or customer
footage.

## 10. Training and experiment policy

D4-023 adds a bounded development V1 lane using only the currently admitted
data. For that lane, the exact P4-012C source mappings define which classes may
contribute zero-target loss within each source; classes absent from that
source's mapping remain masked. This assumption is development-only because
annotation completeness remains `UNKNOWN`. It cannot satisfy P4-014's negative
or evaluation gates, and it does not authorize training by itself.

- Start from the exact, digest-bound YOLO26s v8.4.0 base artifact.
- Pin the trainer/runtime dependency, preprocessing, input shape, class map,
  augmentation policy, checkpoint-selection rule and random seeds.
- Run a synthetic/tiny-fixture smoke test before any selected dataset.
- Run the unchanged base artifact as the declared baseline where its identity
  and input boundary are admissible; otherwise record `NOT_COMPARABLE` and use
  an approved replacement baseline.
- Freeze a bounded experiment matrix before training. Every attempted run and
  failure remains in the run index.
- Use at least three predeclared seeds for a stochastic candidate used in a
  promotion decision, as required by the Phase 3 protocol.
- Select checkpoints from validation evidence only. The blind final test is
  accessed once for one frozen promotion candidate.
- Do not tune after final-test access. A failure requires a new generation and
  a new independently protected final test.
- Medium is not an automatic retry. It requires evidence that YOLO26s is limited
  by model capacity rather than data, ontology, labels, thresholds, tracking or
  implementation, followed by explicit founder approval.

Mac/MPS is the supported development and smoke-test path. The plan does not
assume a full run will finish locally within a specific time. P4-008 measures a
bounded smoke run first. If the estimated full experiment cannot be completed
within the approved operating window, the ticket stops with a temporary-compute
proposal; it does not rent compute automatically.

## 11. Evaluation and promotion gates

The Phase 3 offline protocol remains authoritative. P4-007 implements its model
layer without weakening it.

### 11.1 Before numeric gates are frozen

P4-010B reports exact machine-verifiable corpus and annotation facts. P4-011A
reports proven duplicates, source groups, conservative similarity clusters and
unknown dependency relationships without inferring capture timing. P4-012C
freezes how each source/class may contribute without manufacturing negative
labels. P4-012D applies that policy to deterministic candidate manifests and a
visible exclusion/gap report. P4-014 then proposes task-specific tolerances and
minimum denominators based on the resulting evidence and product error costs.

The former Addverb/LOCO/SH17 characterization is historical. For the stopped
manual review, only the approved method-retirement decision is retained; the
detailed Batch 1 judgments are not digest-bound or replayable evidence. Current
source facts and limitations are kept in
[`PHASE_04_DATA_CHARACTERIZATION.md`](../research/PHASE_04_DATA_CHARACTERIZATION.md).

The founder must approve the tolerance packet before blind final-test access.
No default “90%,” “95%,” mAP or confidence threshold is silently treated as a
product gate.

### 11.2 Required evidence families

- boxes: per-class precision/recall and localization with confidence bounds;
- small/occluded/boundary objects: mandatory critical slices;
- PPE: item visibility and person-item association, with hidden regions kept
  out of absence claims;
- tracking: continuity, switches, fragmentation, reset and motion-state error;
- class-bounded obstruction: supported-class recall and false-clear risk,
  without open-world clearance claims;
- calibration/abstention: confidence calibration, coverage-risk and explicit
  uncertainty;
- source robustness: every admitted source/domain separately visible;
- repeatability: all predeclared seeds and reruns, not the best run alone;
- baseline regression: no critical task/slice can be traded for aggregate gain;
  and
- export equivalence: native and proposed Phase 5 runtime outputs remain within
  a frozen tolerance.

### 11.3 Honest outcomes

`PASS`, `FAIL` and `INSUFFICIENT_EVIDENCE` are all valid results. Overall mAP or
an attractive demo cannot override a failed critical class, hidden denominator,
data contamination, unrepeatable run, tracker failure or incorrect artifact
identity.

## 12. Reproducibility and artifact identities

P4-003 defines immutable schemas for:

- source and dataset manifests;
- ontology and conversion manifests;
- split/group manifests;
- base and trained model artifacts;
- training and evaluation runs;
- tracker configuration;
- export artifacts and equivalence reports; and
- the final model-package release.

The model-package identity is a digest of references to immutable component
identities, not a mutable directory name. A runtime admits a package only when
the actual loaded artifact digest, declared model pipeline, class map,
preprocessing, tracker and compatible result contract agree. This closes C3-002
only at the promoted real-artifact gate without coupling VPD to Ultralytics
objects: P4-003 defines the seam, while P4-015 and P4-022 exercise and close it.

A promoted release records its predecessor and rollback target. Re-training a
similarly named model is never rollback.

## 13. Security, privacy and repository controls

- Treat archives, annotations, converters, weights and checkpoints as untrusted
  input.
- Verify content before extraction/load; bound size/count/decompression and
  reject traversal, symlink, special-file and mutation races.
- Never execute scripts or notebooks included in a dataset archive.
- Run the first load of a new serialized model in an isolated, network-denied
  development boundary where practical.
- Keep media, weights, predictions and protected manifests outside Git and
  outside cloud services unless separately authorized.
- Never place credentials, account data, private terms, worker names or
  participant identifiers in tracked manifests or logs.
- Use pseudonymous grouping keys only where needed for leakage prevention; they
  never become product identity features.
- Preserve source retention/deletion and quarantine decisions without logging
  sensitive media content.
- Dependency, secret, generated-artifact and repository scans remain release
  gates.
- Training code cannot weaken the existing edge/cloud trust, evidence,
  retention or review contracts.

## 14. Work packages

| Package | Goal | Tickets | Exit evidence |
|---|---|---|---|
| A — entry and contracts | Freeze decisions, ontology, model-result and artifact identities. | P4-001–P4-003 | Approved decision register and tested schemas |
| B — safe data foundation | Safely intake, normalize, group, split and quarantine inputs. | P4-004–P4-006 | Synthetic-fixture pipeline and leakage tests |
| C — reproducible tooling | Implement evaluation, reporting, training and smoke boundaries. | P4-007–P4-008 | Deterministic synthetic runs and safe reports |
| D — admitted evidence | Acquire only authorized exact inputs, measure objective facts, group dependencies, freeze source-aware policy, build candidate manifests, and close final-test/tracking gaps. | P4-009–P4-013, including catch-up tickets | Immutable input manifests, deterministic aggregates, source-aware candidates, and gap disposition |
| E — frozen experiment | Approve numeric gates, run baseline, train YOLO26s, and qualify its exact model-result adapter. | P4-014–P4-016A | Signed gate packet, baseline/candidate runs, and qualified result adapter |
| F — qualification | Evaluate/refine, qualify tracking and conditionally consider Medium. | P4-017–P4-019 | Complete error, repeatability and tracker evidence |
| G — release | Verify export equivalence, run one blind final evaluation, promote one package and independently close the phase. | P4-020–P4-023 | Immutable final evidence, package, regression/security evidence and closeout |

## 15. Authorization gates

| Gate | Required before | Decision/authority |
|---|---|---|
| `G4-PLAN` | any P4 execution ticket | founder approves this plan, backlog, initial ticket range and commit/push policy |
| `G4-INPUT` | P4-009 download/intake | founder authorizes each exact source/model artifact and its declared use; expected identity/storage boundary is recorded first |
| `G4-FINAL-DATA` | acquiring additional target-complete development-evaluation, hard-negative, blind-test, or temporal evidence | founder approves the exact proposed source/action after the P4-012D/P4-013 gap analysis |
| `G4-GATES` | P4-015 baseline used for release comparison or any blind final-test access | founder approves the P4-014 numeric tolerances, minimum evidence and frozen experiment matrix |
| `G4-TRAIN` | P4-016 training on selected data | founder authorizes the exact local training experiment; any paid compute remains separate |
| `G4-COMPUTE` | temporary paid compute or external service | founder approves provider, scope, budget ceiling, storage/cleanup and teardown evidence |
| `G4-MEDIUM` | P4-018 conditional Medium work | YOLO26s has a capacity-specific failure and founder approves one bounded comparison |
| `G4-PROMOTE` | P4-022 model-package promotion | blind final evidence packet is complete and founder approves the exact package |
| `G4-CLOSE` | P4-023 closeout commit | independent review is clean and founder approves Phase 4 closeout/Phase 5 planning handoff |

An authorization applies only to its named action and exact inputs. It does not
implicitly authorize a later gate, push, cloud deployment or hardware purchase.

## 16. Dependencies and parallelism

```text
P4-001 entry controls
   ├──→ P4-002 model-task/ontology contract
   └──→ P4-003 artifact/run/release manifests

P4-002 + P4-003 ──→ P4-004 safe local intake
P4-004 ──→ P4-005 canonical conversion ──→ P4-006 split/leakage controls

P4-002 + P4-003 ──→ P4-007 evaluation harness
P4-002 + P4-003 ──→ P4-008 training harness and local smoke

P4-004 through P4-008 + G4-INPUT ──→ P4-009 admitted inputs
P4-009 ──→ historical P4-010/P4-011/P4-012 source-set evidence
P4-009A ──→ P4-010A adapter ──→ P4-010B objective corpus facts
P4-010B ──→ P4-011A dependency/similarity groups
P4-010B + P4-011A ──→ P4-012A initial review plan
P4-012A ──→ P4-012B Batch 1 calibration ──→ P4-012C source/class policy
P4-012C ──→ P4-012D source-aware candidate manifests
P4-012D ──→ P4-013 final/temporal data

P4-012D + P4-013 ──→ P4-014 frozen gate proposal ──→ G4-GATES
P4-012C + D4-023 ──→ P4-014B development partial-label adapter
P4-014B ──→ P4-015 diagnostic baseline proposal
P4-015 + P4-014B + G4-TRAIN ──→ P4-016 development V1 training

G4-FINAL-DATA ──→ P4-014A complete development-evaluation evidence
P4-014A + G4-GATES ──→ strict P4-015 release baseline
G4-FINAL-DATA ──→ P4-014C temporal evidence
G4-FINAL-DATA ──→ P4-014D blind-final custody

P4-016 ──→ P4-016A model-result adapter
P4-016A ──→ P4-017 diagnostic evaluation/refinement ──→ development candidate
P4-014A pass + repeated strict evaluation ──→ release-qualified candidate
P4-017 capacity-specific failure + G4-MEDIUM ──→ P4-018 conditional Medium

selected P4-017/P4-018 candidate + P4-014C ──→ P4-019 tracker qualification
selected candidate + P4-019 ──→ P4-020 export equivalence
P4-020 + P4-014D ──→ P4-021 one-access blind final evaluation
P4-021 + G4-PROMOTE ──→ P4-022 model-package promotion
P4-022 ──→ P4-023 independent closeout
```

P4-002 and P4-003 may run in parallel after P4-001. P4-007 and P4-008 may
also run in parallel once both contracts exist. P4-004–P4-006 are serial because
conversion cannot precede safe intake and split authority cannot precede
canonical lineage. External input work, gate freezing and training remain
serial decision points. Tracker qualification follows final detector selection
so its evidence binds the exact promoted detector rather than a discarded
candidate.

Parallel tickets may not edit the same manifest authority or run against a
mutable shared dataset workspace. One integration owner resolves ontology,
schema and digest changes.

## 17. Stop and escalation conditions

Stop the affected ticket when:

- an exact input has no approved identity, digest, declared purpose or storage
  boundary;
- archive/model loading would require executing untrusted bundled code;
- required source/sequence/derivative groups cannot be reconstructed;
- duplicate or split contamination cannot be bounded;
- a class mapping would turn unknown, hidden or ambiguous into absent;
- PPE association, obstruction, tracking or a critical class lacks adequate
  independent evidence;
- the blind final test is unavailable, exposed early or contaminated;
- a proposed tolerance is unsupported by error cost or independent sample size;
- training would exceed the authorized run/compute boundary;
- Small fails but evidence does not isolate model capacity as the cause;
- the actual loaded artifact cannot be bound to the declared model pipeline;
- native/export results exceed the frozen equivalence tolerance;
- a result would require changing an approved preset or prohibited claim;
- a critical/high security, privacy, data-integrity or false-claim issue exists;
  or
- the action would require unapproved spending, external state, camera use,
  deployment, hardware or customer data.

The ticket reports `FAIL`, `INSUFFICIENT_EVIDENCE` or a decision request. It
does not broaden its own authority.

## 18. Verification strategy

Every implementation ticket adds proportionate unit, property, integration and
fault tests. Synthetic fixtures must cover benign and adversarial archives,
ontology loss, unknown labels, group leakage, duplicate families, corrupted
weights, digest mismatch, resumed/failed runs, blind-test denial, task slices,
tracker reset and export mismatch.

The final gate includes:

- Phase 4 test suites with no silent integration skips;
- all Phase 0–3 regression gates;
- Linux and Darwin type checks for new shared code;
- deterministic manifest and report golden fixtures;
- dependency, repository, generated-artifact and secret scans;
- an inventory proving no dataset media or weight entered Git;
- an attempted-run ledger including failures;
- reproducibility reruns on the promoted artifacts; and
- independent evidence, scope and security review before founder closeout.

## 19. Definition of done

Phase 4 is complete only when:

1. Every required ticket in the current execution backlog is complete, or a
   conditional ticket is explicitly marked not applicable with evidence.
2. Every required model task in §8 has an immutable output contract and honest
   `PASS`; no aggregate score hides a critical failure.
3. Selected inputs and every derivative have exact manifests, grouping,
   quarantine, split and privacy dispositions.
4. The blind final test remained isolated until the one frozen access.
5. The training and evaluation subject is reproducible from exact code,
   configuration, environment, data and artifact identities.
6. The tracker is explicitly selected, pinned and evaluated without ReID.
7. C3-002 is closed by verifying the loaded artifact against the model pipeline
   and release manifest.
8. Native and selected export/runtime results meet their frozen equivalence
   requirements.
9. One exact model package is founder-approved and has a rollback identity.
10. No runtime code claims a rule, real camera, capacity, safety, compliance or
    production result that Phase 4 did not test.
11. No unauthorized external action, spend, deployment, camera, customer data
    or hardware use occurred.
12. An independent closeout finds no unresolved Critical/High issue and the
    founder approves the Phase 5 planning handoff.

## 20. Artifact and commit policy

Each execution ticket should produce one focused commit after review. A ticket
does not stage, commit or push another ticket's work. Generated data, media,
weights, checkpoints, predictions, run logs and protected manifests stay in
ignored local storage; only safe code, schemas, synthetic fixtures,
documentation and approved non-sensitive release metadata may be tracked.

No push is implied by plan or ticket approval. Every external mutation and push
requires explicit authority.

## 21. Current progress and authority

This plan is approved. Current ticket progress, granted authority, and active
non-claims are maintained only in [`../STATUS.md`](../STATUS.md). Nothing in
this plan grants a later ticket, external action, training run, spend,
deployment, camera use, hardware purchase, or model promotion.
