# Phase 4 — Warehouse Model Development Execution Tickets

**Parent plan:**
[`PHASE_04_WAREHOUSE_MODEL_DEVELOPMENT.md`](PHASE_04_WAREHOUSE_MODEL_DEVELOPMENT.md)

**Current progress:** [`../STATUS.md`](../STATUS.md)

**Version:** 0.14

**Date:** 2026-09-22

**Scope:** Build and qualify one reproducible offline warehouse model package
without implementing the ten-rule product or claiming real-site performance.

This file defines work. It does not maintain live completion, authorization, or
commit history; Git and `STATUS.md` own those records.

## 1. Execution rules

1. A ticket needs its dependencies and any named approval gate before execution.
2. Each ticket produces one focused commit after implementation and review.
3. Raw media, weights, checkpoints, predictions, protected manifests, and run
   outputs remain in ignored protected storage and never enter Git.
4. Network-capable libraries must not auto-download weights, data, fonts,
   telemetry components, or hosted assets during tests or runs.
5. Every attempted training/evaluation run remains visible; unfavorable runs
   cannot be discarded and the blind final test cannot become a tuning set.
6. Phase 0–3 contracts remain authoritative. Phase 4 cannot weaken identity,
   evidence, retention, shadow, review, or security controls.
7. Data/model authority is exact-source, exact-version, exact-purpose, and
   exact-action authority, not standing permission for other inputs.
8. Training/evaluation binds immutable input, code, configuration, and artifact
   identities. A mutable path or marketing model name is not evidence.
9. YOLO Medium is conditional and requires a capacity-specific Small failure
   plus `G4-MEDIUM`.
10. No push, external deployment, camera use, hardware purchase, customer data,
    or paid compute occurs without its separate authority.

## 2. Dependency map

```text
P4-001 entry controls
   ├──→ P4-002 model-result/ontology contract
   └──→ P4-003 immutable manifests

P4-002 + P4-003 ──→ P4-004 safe intake
P4-004 ──→ P4-005 normalization ──→ P4-006 split isolation
P4-002 + P4-003 ──→ P4-007 evaluation harness
P4-002 + P4-003 ──→ P4-008 training harness

P4-004 through P4-008 + G4-INPUT ──→ P4-009 admitted inputs
P4-009A ──→ P4-010A adapter ──→ P4-010B corpus facts ──→ P4-011A dependencies
P4-010B + P4-011A ──→ P4-012A initial review plan
P4-012A ──→ P4-012B Batch 1 calibration ──→ P4-012C source/class policy
P4-012C ──→ P4-012D source-aware candidate manifests
P4-012D ──→ P4-013 final/temporal evidence disposition
P4-012D + P4-013 ──→ P4-014 gate proposal ──→ G4-GATES

P4-012C + D4-023 ──→ P4-014B development partial-label adapter
P4-014B ──→ P4-015 diagnostic baseline proposal
P4-015 + P4-014B + G4-TRAIN ──→ P4-016 development V1 training

G4-FINAL-DATA ──→ P4-014A complete development-evaluation evidence
P4-014A + G4-GATES ──→ strict P4-015 release baseline
G4-FINAL-DATA ──→ P4-014C temporal evidence ──→ P4-019
G4-FINAL-DATA ──→ P4-014D blind-final custody ──→ P4-021
P4-016 ──→ P4-016A model-result adapter ──→ P4-017 diagnostic evaluation
P4-017 ──→ selected candidate
P4-017 capacity-specific failure + G4-MEDIUM ──→ P4-018 conditional Medium
selected candidate ──→ P4-019 tracker ──→ P4-020 export equivalence
P4-020 + P4-014D ──→ P4-021 blind final
P4-021 ──→ P4-022 promotion ──→ P4-023 closeout
```

External input, gate, training, blind-test, promotion, and closeout boundaries
are serial. Independently executable code work may be reviewed in parallel, but
one integration owner owns shared schemas and protected manifests.

## 3. Durable outputs already established

The exact completion record is in [`../STATUS.md`](../STATUS.md). The active
contracts, rather than old ticket transcripts, define the durable result:

| Tickets | Durable output |
|---|---|
| P4-001–P4-003 | Decision owners, framework-neutral model results, and immutable artifact/run/release identities. |
| P4-004–P4-006 | Safe input admission, loss-visible normalization, grouping, duplicate handling, and split isolation. |
| P4-007–P4-008 | Deterministic offline evaluation and bounded training/smoke harnesses. |
| P4-009/P4-009A | Exact admitted YOLO26s and current Addverb/LOCO/Construction-PPE inputs; SH17 retired. |
| P4-010A/P4-010B/P4-011A | Strict Construction-PPE validation, current corpus facts, and dependency/similarity evidence. |
| P4-012A | Frozen initial semantic-review plan used as the P4-012B calibration input. |

The retired-source P4-010/P4-011/P4-012 results remain historical evidence in
Git. They are not current training-data authority.

## 4. Current transition tickets

### P4-012B — Calibrate the replacement semantic audit

**Depends on:** P4-012A

Execute Batch 1 of the frozen plan and compare its structured judgments with
the founder's calibration review. Preserve the completed ledger but stop the
remaining batches if the rubric conflates domain fit, annotation completeness,
and training eligibility.

**Planned acceptance:** Batch 1 remains traceable; disagreement changes the
method rather than being sampled away; no outcome certifies the corpus, freezes
a mapping, or authorizes training.

**Actual disposition:** Batch 1 exposed a rubric calibration problem. The
remaining 21 manual batches are stopped and replaced by P4-012C/P4-012D. The
traceability criterion was not retained: the detailed Batch 1 ledger and
founder comparison are not digest-bound in current repository evidence. Only
the approved method-retirement decision is current authority.

### P4-012C — Freeze source-aware curation policy

**Depends on:** P4-012B method-retirement decision

Record the Batch 1 disposition and define separate decisions for source/domain
role, per-class annotation completeness, sample eligibility, exclusions, and
residual uncertainty. Define how partially annotated sources may contribute to
one unified YOLO26s experiment without making unlabeled targets into negative
examples. Model-assisted checks may flag or exclude records but cannot certify
or rewrite publisher labels.

**Acceptance:** every source/class has a permitted use or blocking gap; unknown
coverage stays unknown; the policy is compatible with existing normalization
and split contracts; no media is manually re-reviewed and no training manifest
is produced.

### P4-012D — Build source-aware candidate manifests

**Depends on:** P4-012C

Apply the frozen policy deterministically to every admitted source. Produce
immutable candidate and exclusion manifests preserving source,
class-completeness, grouping, duplicate, split, and transformation lineage.
Processing may be restartable, but chunk boundaries cannot alter the final
identity or silently accept a flagged record.

**Acceptance:** unchanged runs produce identical manifests and summaries;
every admitted record is selected, excluded, quarantined, or reported as a gap
with a reason; unsafe cross-source negative labels are impossible; raw media and
protected membership stay outside Git; no training occurs.

## 5. Remaining tickets

### P4-013 — Disposition blind-final and temporal gaps

**Depends on:** P4-012D

Determine whether existing admitted data supplies independent tracking
sequences, hard negatives, and an untouched final test. If not, research the
smallest suitable source or custodial arrangement. Any acquisition requires
`G4-FINAL-DATA`; otherwise record `INSUFFICIENT_EVIDENCE`.

**Acceptance:** final-test custody, grouping, one-access policy, temporal
coverage, and all unresolved gaps are explicit. No founder phone footage,
customer data, or known training source is silently substituted.

**Actual disposition:** `INSUFFICIENT_EVIDENCE`. Exact protected replay found
zero qualified blind-final records, fixed-camera tracking sequences, or safe
hard-negative records. The minimum later evidence and custody boundaries are
recorded in
[`../research/PHASE_04_FINAL_DATA_DISPOSITION.md`](../research/PHASE_04_FINAL_DATA_DISPOSITION.md).
No acquisition, blind access, tracker qualification, or training is authorized.

### P4-014 — Freeze numeric gates and experiment matrix

**Depends on:** P4-012D and P4-013

Use independent denominators and product error costs to propose task/slice,
abstention, regression, repeatability, tracker, and export tolerances. Freeze
seeds, runs, checkpoint selection, resources, and blind-test custody. The
founder approves the packet through `G4-GATES` before P4-015.

**Acceptance:** a digest-bound gate packet exposes minimum evidence,
insufficiency behavior, and every planned experiment; blind data remains closed.

**Completed:** the exact non-authorizing packet and its rationale are in
[`../architecture/PHASE_04_GATE_PACKET.md`](../architecture/PHASE_04_GATE_PACKET.md).
The founder approved its exact SHA-256
`5961711f49f468dacbc718cfec60dfe0f59d7355cfce0295899d5802e7eaa30d`
through `G4-GATES` on 2026-09-14. This freezes the comparison standard without
authorizing any downstream execution.

### P4-014A — Qualify complete development-evaluation evidence

**Depends on:** P4-014 and an exact `G4-FINAL-DATA` approval

Acquire or designate only the approved bounded package, then prove target-level
annotation completeness, independent grouping, per-class/slice positive and
not-observable coverage, hard-lookalike coverage, and the frozen
record/duration minimums. Current unknown or missing annotations may not be
reinterpreted as evaluation truth or negative supervision.

**Acceptance:** a digest-bound development-evaluation manifest satisfies the
exact P4-014 positive, negative, observability, group, class, and slice
minimums, or returns `INSUFFICIENT_EVIDENCE`; no training occurs.

**Current-data disposition:** the bounded execution completed and returned
`INSUFFICIENT_EVIDENCE`, preserving the previously identified gaps. D4-023
defers new-data acquisition and permits a separate development-only V1; this
does not convert P4-014A into a pass.

### P4-014B — Implement and qualify partial-label loss masking

**Development dependency:** P4-012C and D4-023. Strict qualification still
depends on a passing P4-014A boundary.

Implement the smallest trainer adapter that suppresses every zero-valued
class/anchor loss for unknown cross-source targets, including other classes at
a foreground anchor. Under D4-023, zero-target loss is permitted only for
classes explicitly mapped by that sample's source in the exact current P4-012C
policy. Keep sample-composing augmentation prohibited.

**Development acceptance:** synthetic/adversarial tests bind each sample and
batch to the exact current policy, prove cross-source unknowns remain masked,
prove source-owned zeros reach the actual pinned Ultralytics loss, and reject
composition, identity drift, class-order drift, or an unbound mask. This is not
qualified hard-negative evidence. A bounded current-data smoke run belongs to
the authorized P4-016 execution rather than unused standalone scaffolding.

**Strict acceptance:** after P4-014A passes, repeat qualification with its
separately qualified negative evidence before using the adapter for promotion.

### P4-014C — Qualify temporal tracking evidence

**Depends on:** P4-014 and an exact `G4-FINAL-DATA` approval

Acquire or designate only the approved bounded package, then prove fixed-camera
sequence continuity, exact frame order/timing, independent grouping, target
class coverage, track annotations, occlusion/reappearance, entry/exit,
stationary/moving transitions, and reset/recovery cases against the P4-014
minimums. No tracker is selected in this ticket.

**Acceptance:** a digest-bound temporal-evidence manifest satisfies every
P4-014 sequence/track/link/scenario minimum or records
`INSUFFICIENT_EVIDENCE`; developer/customer identities and cross-session
identity are absent.

### P4-014D — Establish blind-final custody

**Depends on:** P4-014 and an exact `G4-FINAL-DATA` approval

Have an independent custodian acquire or designate the exact protected final
boundary without giving developers data-bearing access. Bind task/slice
coverage, independent source groups and capture contexts, permitted interface,
aggregate-only release, one-attempt accounting, and the rule that any partial
or failed data read consumes access.

**Acceptance:** a digest-bound custody manifest proves zero developer access,
the P4-014 evidence minimums, and one still-unused data-bearing attempt, or
records `INSUFFICIENT_EVIDENCE`; no model is evaluated.

### P4-015 — Run the immutable baseline evaluation

**Development dependency:** P4-014B and `G4-GATES`. Release-comparison use
still depends on a passing P4-014A boundary.

For the D4-023 lane, produce a diagnostic baseline or explicit
`NOT_COMPARABLE` result from the current grouped data; it cannot satisfy the
frozen release gates. For strict qualification, evaluate the exact admitted
unchanged base artifact against a passing P4-014A development-test boundary.
Unsupported tasks remain unsupported and a generic vehicle cannot be credited
as a warehouse class.

**Acceptance:** exact run/report manifests expose all denominators and source
slices, implement the frozen grouped-confidence/COCO/negative-rate methods, and
produce qualified or explicit `NOT_COMPARABLE` results.

**Development disposition:** `NOT_COMPARABLE`. The exact P4-014 experiment
requires complete development-evaluation evidence, while the exact P4-014A
report records zero qualified records/groups, no qualified manifest, and no
baseline-execution authority. P4-015 therefore loaded no model, read no raw
records, made no predictions, and persisted one canonical owner-only report.
This completes the D4-023 development-lane disposition only; it is not a
release baseline or performance result.

### P4-016 — Fine-tune bounded YOLO26s candidates

**Depends on:** P4-015, P4-014B, and `G4-TRAIN`

Run only the bounded Small experiment matrix on the current training/validation
data. Retain every seed, failure, checkpoint decision, and resource observation.
The D4-023 run is a development V1 and cannot be promoted. Start local-first;
paid compute requires `G4-COMPUTE`.

Before retrying the CUDA smoke after a provider-startup failure, qualify the
same final image against the managed-runtime compatibility boundary in
`PHASE_04_AWS_TRAINING_COMPUTE.md`: realistic root-owned local mounts first,
then one bounded SageMaker preflight that performs no training. Do not use a
successful image-time ownership check as evidence about runtime-mounted
`/opt/ml` paths. The preflight has its own compute-only canonical packet and
submission record, invokes only `sagemaker-preflight`, is capped at ten
minutes, and cannot authorize or enter the trainer.

**Acceptance:** every planned run has an immutable terminal record and selected
checkpoints are validation-chosen; the blind final test remains inaccessible.

The local-first estimate triggered the already-declared temporary-compute
boundary. AWS preparation follows the non-authorizing
[`PHASE_04_AWS_TRAINING_COMPUTE.md`](../architecture/PHASE_04_AWS_TRAINING_COMPUTE.md)
proposal. It adds a separate Linux/CUDA execution profile without weakening or
replacing the existing Mac/MPS smoke action. No resource creation, image/data
upload, paid job, Spot/on-demand fallback or spend is allowed until an exact
action packet receives `G4-COMPUTE` approval. Submitting any training job also
requires the independent `G4-TRAIN` gate named above; neither gate implies the
other.

### P4-016A — Qualify the model-result adapter

**Development dependency:** P4-016. Strict release qualification additionally
depends on a passing P4-014A boundary.

Implement and qualify the exact artifact-bound adapter from raw candidate
detections into `WarehouseModelResultV1`. The adapter owns canonical class
mapping, per-task supported/unsupported/not-observable status, uncertainty,
PPE item-to-person association, and honest visibility handling. A missed or
unobservable PPE item may not be converted into a missing-PPE conclusion.

**Acceptance:** adversarial and complete-development-evaluation tests prove
deterministic result bytes, exact candidate-artifact binding, correct PPE
association/visibility behavior, and conservative abstention. No rule outcome,
promotion, deployment, or training occurs.

**Development disposition (2026-10-23):** the exact adapter is implemented and
verified by adversarial tests plus integration against all three retained
candidate checkpoints. It preserves the frozen class order, exact artifact
binding, conservative uncertainty, PPE association/visibility, and unsupported
tracking boundary. The development implementation is complete; strict release
qualification remains blocked because P4-014A recorded
`INSUFFICIENT_EVIDENCE` for the complete evaluation boundary.

### P4-017 — Evaluate YOLO26s and allow bounded pre-final correction

**Depends on:** P4-016A

Evaluate all predeclared seeds, compare against baseline and critical slices,
and classify errors. One bounded correction may address a demonstrated code,
mapping, or label defect before candidate freeze; open-ended tuning is barred.

**Acceptance:** favorable and unfavorable results remain visible; one Small
candidate freezes or the ticket records `FAIL`/`INSUFFICIENT_EVIDENCE`.

**Actual disposition (2026-10-23):** all three predeclared Small seeds were
evaluated over the same 3,574-image frozen validation membership. Seed 3 was
the aggregate diagnostic leader at mAP50–95 `0.497427`, precision `0.760561`,
and recall `0.702242`, but its lead over Seed 2 was only `0.0011` mAP50–95 and
the seeds split per-class leadership. Every seed had zero matched
small-load-carrier recall, while pallet recall remained weak. The ticket
therefore records `INSUFFICIENT_EVIDENCE`; no candidate is frozen for release.
At the founder's direction, Seed 3 checkpoint SHA-256
`85df01f6c69b86ed061a861ec6fc4be6670b2b966dd11870033ee6d2f29b6c3d`
is retained as the provisional development model only. The diagnostic report
SHA-256 is
`4e7d90364d1553f3a56be68d911323b41ed04e04dfea129d8447a0a6458e2b15`;
the provisional selection record SHA-256 is
`633e4a928d278524907dcca5e4e6359a8568294365125db469d92c098d850841`.
Neither record authorizes deployment, promotion, production claims, or blind-
final access.

### P4-018 — Conditionally evaluate YOLO Medium

**Depends on:** a capacity-specific P4-017 failure and `G4-MEDIUM`

Compare Medium on the same immutable boundary, changing only capacity and its
necessary resource settings. It cannot bypass a data, ontology, tracker, split,
or implementation defect.

**Acceptance:** the comparison isolates incremental capacity value or records
the ticket as not applicable.

### P4-019 — Select and qualify the tracker

**Depends on:** a selected detector and P4-014C

Compare the smallest justified non-ReID tracker configurations and pin one
implementation/configuration. Track IDs remain process-local and reset at
stream-session discontinuities.

**Acceptance:** continuity, switch, fragmentation, reset, occlusion, motion,
and reproducibility gates pass; the runtime cannot use an unpinned default.

### P4-020 — Verify native/export equivalence

**Depends on:** the selected detector and P4-019

Verify artifact identity, class order, preprocessing, confidence/NMS, shapes,
predictions, tracker inputs, resource observations, and failures between native
and selected export runtimes.

**Acceptance:** the exact export meets frozen equivalence tolerances without
automatic downloads or silent fallback.

### P4-021 — Run the one-access blind final evaluation

**Depends on:** P4-020, P4-014D, and approved `G4-GATES`

Submit exactly one frozen package to the protected final-test boundary. No
threshold, mapping, preprocessing, artifact, or gate changes follow access.

**Acceptance:** exactly one access is logged and all task/slice gates have
honest terminal outcomes; a failure requires a new generation and new final set.

### P4-022 — Promote one immutable model package

**Depends on:** passing P4-021 and `G4-PROMOTE`

Bind the exact model artifact(s), tracker, ontology, preprocessing, thresholds,
result contract, dependency lock, evaluation report, and rollback identity in
one canonical release manifest. Promotion is not deployment.

**Acceptance:** every component resolves by digest, required tasks pass, and
the founder approves the exact package without committing weights or data.

### P4-023 — Independently review and close Phase 4

**Depends on:** P4-022 and `G4-CLOSE`

Review the complete Phase 4 interval for scope, source/split integrity,
leakage, final-test custody, ontology loss, reproducibility, run completeness,
metric math, tracker/reset behavior, artifact admission, export equivalence,
security/privacy, repository contents, claim boundaries, and regressions.

**Acceptance:** tests/scans pass; no Critical/High issue remains; exact evidence
is traceable; the founder approves Phase 4 closeout and Phase 5 planning only.

## 6. Verification ownership

| Requirement | Primary tickets | Final proof |
|---|---|---|
| Observable model-result boundary | P4-002, P4-016A | Qualified adapter and P4-023 contract review |
| Exact loaded artifact identity | P4-003, P4-015, P4-022 | Runtime admission and release manifest |
| Safe untrusted input handling | P4-004 | Adversarial fixtures and security review |
| Loss-visible conversion and source completeness | P4-005, P4-012C/D | Canonical views and candidate manifests |
| Leakage-resistant splits | P4-006, P4-011A, P4-012D | Group/split manifests and final audit |
| Honest model metrics | P4-007, P4-014 | Golden reports and frozen gates |
| Reproducible training | P4-008, P4-016 | Attempted-run ledger and multi-seed evidence |
| Independent final/temporal evidence | P4-013, P4-021 | Custody and one-access record |
| Explicit non-ReID tracking | P4-019 | Tracker qualification |
| Native/export equivalence | P4-020 | Frozen comparison report |
| Immutable release and rollback | P4-022 | Approved package manifest |

## 7. Commit and artifact policy

Each ticket produces one focused commit after review and never stages another
ticket's work. Generated media, weights, checkpoints, predictions, logs, and
protected manifests stay in ignored storage. A ticket or plan approval does not
authorize a push or external mutation.
