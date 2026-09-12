# Phase 3 — Offline Model and Recorded-Rule Evaluation Protocol

**Parent plan:**
[`../build/PHASE_03_CAPABILITY_RIGHTS_DEFINITION.md`](../build/PHASE_03_CAPABILITY_RIGHTS_DEFINITION.md)

**Capability input:**
[`../product/PHASE_03_CAPABILITY_MATRIX.md`](../product/PHASE_03_CAPABILITY_MATRIX.md)

**Model input:**
[`../research/PHASE_03_MODEL_STACK_ASSESSMENT.md`](../research/PHASE_03_MODEL_STACK_ASSESSMENT.md)

**Dataset input:**
[`../research/PHASE_03_DATASET_RIGHTS_INVENTORY.md`](../research/PHASE_03_DATASET_RIGHTS_INVENTORY.md)

**Decision register:**
[`PHASE_03_DECISION_REGISTER.md`](PHASE_03_DECISION_REGISTER.md)

**Ticket:** P3-006

**Version:** 1.2

**Date:** 2026-09-01

**Status:** Protocol approved by P3-007; numeric gates must be frozen in Phase 4
after exact-data characterization and before blind final-test access

**Current-source note:** Dataset names below record the original Phase 3 input.
D4-015 replaces SH17 with Construction-PPE; the evaluation controls remain
unchanged and apply to the replacement source.

## 1. Outcome

This protocol defines reproducible evidence gates for Phase 4 model development
and Phase 5 recorded-video multi-rule development. It does not approve a model,
dataset, rule, operating threshold, camera, site, capacity or production use.

The protocol has three deliberately separate evidence layers:

1. **Entity/model evidence — Phase 4:** can an exact model artifact detect,
   classify, associate or abstain on the observable warehouse facts needed by
   selected presets on admitted offline data?
2. **Recorded-rule/system evidence — Phase 5:** given recorded frames and an
   exact model-result stream, do tracking, geometry, timing, relationships,
   multi-rule state and evidence capture produce the correct events and honest
   uncertainty?
3. **Real-site evidence — Phase 10:** does one exact camera/configuration/rule
   set satisfy approved shadow criteria under its real operating conditions?

Passing layer 1 cannot imply layer 2. Passing layers 1 and 2 cannot imply layer
3, warehouse safety, compliance, alert readiness, capacity or activation.

The current Addverb Warehouse, LOCO v1, and Construction-PPE starting stack
cannot by itself justify numeric model-quality or false-alert tolerances, and
none provides the required independent real fixed-camera final test. The exact
ten are selected, but their datasets, error costs, prevalence, and independent
denominators have not yet been characterized. This protocol therefore approves
**evidence and process gates now**, plus formulas and minimum information for
later numeric gates. It does not manufacture percentages from public
benchmarks.

## 2. Evaluation principles and authority

The protocol follows the repository's honest-claim boundary and the general
testing principle that the intended use, test set, method, uncertainty and
limitations must be documented. NIST's [AI RMF](https://www.nist.gov/publications/artificial-intelligence-risk-management-framework-ai-rmf-10)
and [Measure guidance](https://airc.nist.gov/airmf-resources/airmf/5-sec-core/)
support objective, repeatable, documented test/evaluation/verification/
validation processes; they do not certify this product or prescribe its
thresholds.

The following are mandatory:

- evaluation requirements and tolerances are frozen before final-test access;
- source admission and provenance are gates, not report footnotes;
- every denominator is visible; insufficient evidence is a result, not zero;
- class, source and critical scenario slices cannot be hidden by an aggregate;
- model confidence is a ranking/calibration input, not measured accuracy;
- uncertain and not-observable outcomes are preserved rather than forced into
  positive/negative labels;
- all runs, including failed and unfavorable runs, are retained in the run
  index; and
- no person re-identification, facial recognition, protected-trait, emotion,
  intent or individual-productivity evaluation is allowed.

## 3. Unit under evaluation

An evaluation never names a model only by a marketing family such as “YOLO” or
“RF-DETR.” The immutable evaluation subject is:

`dataset manifests + ontology + preprocessing + artifact digest + runtime
environment + tracker + thresholds + post-processing + rule/config versions +
evaluation code digest`

Changing any material component creates a new evaluation subject. At minimum,
the identity contains:

- repository commit and dirty-state flag;
- model architecture/package and exact dependency lock;
- base/fine-tuned weight origin, digest, admission record and model-card version;
- training configuration, random seed, source checkpoint and epoch/checkpoint
  selection rule;
- input resolution/aspect handling, colour conversion, normalization and
  sampling cadence;
- detector class map, confidence/NMS/post-processing settings;
- pinned tracker implementation/configuration and reset/session policy;
- export/runtime target and numerical precision;
- procedure, profile, calibration, model-pipeline and threshold-policy IDs;
- dataset/split/source manifest digests; and
- evaluation implementation/container or environment digest.

C3-001 (unpinned tracker identity) and C3-002 (declared pipeline not bound to
the loaded weight digest) must be closed before any result is a releasable model
gate. A report produced before that closure is diagnostic only.

## 4. Required immutable records

### 4.1 Dataset/source manifest

One manifest entry exists per original source/version and contains the P3-005
source-admission fields plus:

- stable source asset ID and original digest;
- source, facility/layout, capture event, camera, sequence/run, timestamp/day,
  simulated seed and original split where available;
- creator/participant/object identity group keys where legally permitted and
  necessary only for leakage prevention; keys must be pseudonymous and must
  never enable product identity inference;
- annotation version, annotator/adjudication method and gold-audit result;
- derivative parent IDs, transform/augmentation recipe and tool digest;
- perceptual-near-duplicate connected-component ID;
- admitted purpose: train, validation, development test, blind final test or
  gap analysis; and
- source/privacy disposition with approver and prohibited uses.

An asset without a required group key is `QUARANTINED`, not assigned randomly.
`LEGAL_REVIEW_REQUIRED`, `EXCLUDED` and merely public sources cannot enter an
evaluation split. `QUALIFIED_FOR_DECISION` still requires founder approval and
a later acquisition manifest.

### 4.2 Ontology and ground-truth manifest

The ontology is versioned separately from media. It defines:

- exact class/state/attribute meaning, inclusions, exclusions and aliases;
- box/mask/keypoint/track/event geometry conventions;
- occluded, truncated, ignored, crowd, ambiguous, uncertain and
  `NOT_OBSERVABLE` treatment;
- PPE wearer association and visible/missing/not-visible distinction;
- track start/end and deliberate non-identity semantics;
- rule-event start/end, boundary tolerance, valid exception and coverage-gap
  labels; and
- conversion mapping from each source ontology, including unmapped/dropped
  classes and loss of information.

Conversion never silently turns `unknown` into `absent`, merges forklift and
generic truck, treats every hat as PPE, or interprets a generic object box as a
load/guard/dock state.

### 4.3 Run and result manifest

Every attempted run records start/end, status/failure, all identities in §3,
hardware/software environment, resource observations, wall time, output
digests and exact metric implementation. A training comparison reports every
predeclared seed; it cannot select the best seed and omit the rest.

The result artifact contains machine-readable predictions, matched/unmatched
ground truth, per-asset errors, slice metrics, confidence intervals, abstentions
and an error-taxonomy assignment. Evidence clips remain protected media and are
referenced by immutable IDs/digests rather than committed to Git.

## 5. Split and leakage protocol

### 5.1 Group graph

Before splitting, build a graph whose edges join assets sharing any of:

- original file/video, adjacent sequence or burst;
- facility/layout, capture event or synchronized camera run;
- source URL/media ID, simulation seed or derivative parent;
- the same participant, tracked object/load, staged event or repeated scene
  where the available lawful metadata permits grouping; or
- exact or perceptual near-duplicate similarity above a predeclared detector
  threshold.

Every connected component belongs to exactly one split. For the provisional
training stack, LOCO frames stay grouped by source sequence/environment;
Addverb assets require reconstructed source/scene/camera and derivative groups;
and Construction-PPE assets retain publisher partitions, filename families,
and every known derivative relationship. None may be randomized per image. If NVIDIA synthetic data
is later added, all synchronized views from one simulation run stay together.
A cropped, colour-shifted, resized, augmented, or relabelled derivative always
follows its parent.

### 5.2 Partitions

| Partition | Permitted use | Forbidden use |
|---|---|---|
| Training | parameter fitting and training-time augmentation | threshold/gate claims on the same assets |
| Validation | model/checkpoint/hyperparameter selection, calibration and operating-point selection | final claim or repeated promotion after final-test failure |
| Development test | harness debugging, error taxonomy and pre-final regression | training, checkpoint selection or reported final evidence |
| Blind final test | one frozen evaluation of one pre-registered candidate packet | exploration, manual inspection before lock, threshold adjustment, cherry-picking or training |
| Gap-analysis-only | qualitative failure discovery where admitted purpose/scope allow | numeric gate, training, validation or final claim unless requalified and repartitioned before use |

The final-test asset list/labels are held by a separate custodian or automated
blind runner. Model developers receive only the signed aggregate/error report
allowed by the protocol. One final-test access event is logged. A failed run
returns the work to validation and requires a materially new candidate version;
the same final test cannot become an iterative dashboard.

### 5.3 Final-test refresh

A new final test is required when:

- labels/assets were disclosed beyond the custodian boundary;
- the set was queried repeatedly or used to choose a model/threshold;
- duplicate/source contamination is discovered;
- ontology or selected preset semantics materially change;
- a material new camera/view/domain becomes part of the intended use; or
- statistical power/critical-slice coverage no longer supports the approved
  tolerances.

The old set remains versioned for regression history but is marked `WORN` and
cannot support a new release gate.

## 6. Common evaluation conditions

Comparisons use the same decoded frames, permitted pixels, ontology, split,
input-size policy, evaluation code and resource accounting. Model-specific
normalization is allowed and recorded; cropping away difficult regions or
changing the sample population is not.

Required scenarios/slices are declared before execution:

- source and real versus synthetic;
- fixed overhead, fixed oblique, eye-level/mobile and out-of-scope viewpoint;
- daylight/bright, low light, glare/backlight and lighting transitions;
- object pixel area/height bands derived from the admitted dataset distribution;
- occlusion/truncation/crowding levels;
- empty/normal scenes and hard look-alike negatives;
- warehouse vehicle/load/PPE/dock subtype;
- stationary/moving, entry/exit and long-duration intervals;
- valid visibility versus `NOT_OBSERVABLE`;
- camera/source interruption and recovery; and
- every selected rule alone and in approved multi-rule combinations.

A report may add exploratory slices but may not remove a required slice after
seeing poor results. A slice with too few independent groups is reported as
`INSUFFICIENT_EVIDENCE`; it is not merged away.

## 7. Phase 4 entity/model evaluation

### 7.1 Package-specific tasks and decisions

| Package/task | Required outputs | Primary measurements | Decision enabled | Important limitation |
|---|---|---|---|---|
| M-WH-01 person/powered vehicles | class boxes, confidence, tracks/motion quality | class AP, operating-point precision/recall, misses/false positives, HOTA decomposition, ID switches/fragmentation | whether people/forklift facts can feed zone/count/relation rules | generic vehicle success does not prove forklift subclasses or physical distance |
| M-WH-02 pallets/trailers/load units | boxes or masks, tracks and explicit visible states | class/mask AP, operating-point errors, state confusion, track/event-impact metrics | whether dwell/count/dock inputs are observable | pallet identity/inventory and hidden load stability remain unsupported |
| M-WH-03 PPE | item detection, wearer association, visibility and abstention | per-item and joint association precision/recall, false-missing rate, visibility-state confusion, coverage-risk curve | whether “required visible item missing” can be evaluated | an item box without correct person association is not a correct PPE fact |
| M-WH-04 dock/scene/pose | component/state boxes/masks/keypoints plus uncertainty | per-state macro metrics, false-clear rate, keypoint/pose error where applicable, abstention | whether dock/egress/guard/pose prerequisites merit implementation | no hidden guard, intent, ergonomic risk or safety certification claim |

COCO-style AP averaged over IoU 0.50:0.95 and per-class/per-area results are
used for detector comparison; the same metric implementation is frozen for all
candidates. The official COCO-style implementation reports the 0.50:0.95
family (see the [COCO metric implementation](https://github.com/tensorflow/models/blob/master/research/object_detection/metrics/coco_tools.py)).
AP50 may appear as a diagnostic but cannot hide poor localization or serve as
the only gate.

### 7.2 Operating-point metrics

The validation set chooses one threshold policy per model-task/class or an
explicit shared policy. Once selected, the threshold is frozen before the blind
test. On the blind set report:

- true/false positives and false negatives with exact denominators;
- precision, recall and F1 at the frozen operating point;
- false positives per frame and per hour for time-based negative sequences;
- missed occurrences per independent event/track, not only per frame;
- duplicate detections and class/state confusion;
- latency and throughput distributions under a separately declared reference
  host, without making a Phase 8 capacity claim; and
- one-sided confidence bounds for every release-critical error or success rate.

Frame metrics and occurrence metrics are both required. Thousands of adjacent
frames showing one easy object do not equal thousands of independent examples.

### 7.3 Tracking

Tracking uses the published HOTA family with detection and association
components, plus raw ID-switch and fragmentation counts. The
[HOTA paper](https://pmc.ncbi.nlm.nih.gov/articles/PMC7881978/) explains why
detection and association behavior should remain decomposable rather than
hidden in one score.

Also report rule-impact counts:

- ground-truth events missed because a track broke before duration;
- false events caused by ID changes, duplicate tracks or cross-class switches;
- count inflation/deflation at zone/line boundaries;
- event-boundary error attributable to track birth/death; and
- state lost or duplicated at tracker reset/recovery.

Track IDs remain camera/session-local opaque continuity handles. Evaluation
must not train or reward identity recovery across stream sessions, cameras or
facilities and must not enable ReID.

### 7.4 Calibration, uncertainty and abstention

Reliability diagrams and a predeclared calibration error measure are reported
per high-value class/state at the frozen operating point. The measure, bins or
continuous estimator and sample limits are fixed before the final run. A score
of `0.8` must never be presented as “80% accurate” without calibration evidence.

Tasks that require absence, association, scene state or small PPE items must
support `UNCERTAIN`/`NOT_OBSERVABLE`. Report:

- coverage (fraction receiving a positive/negative decision);
- risk/error among decided examples;
- abstention rate by slice and class; and
- failures where the system decided when it should have abstained.

An apparently better precision created by abstaining on most difficult cases
is visible in the coverage-risk curve and cannot pass by precision alone.

### 7.5 Baselines and repeatability

The current Phase 2 base is included only if the exact local weight's origin,
provenance and digest are resolved. It runs through the same frame/split boundary
with its current person/car/truck/bus configuration and receives no warehouse
credit for unsupported labels. If it cannot be legally/provenance-qualified,
freeze an admitted replacement baseline and record that continuity with
Phase 2 performance is **not comparable**.

For each training candidate, pre-register checkpoint selection and run at least
three independent training seeds when stochastic training is used. Report all
runs, mean/spread and the promoted artifact's position within them. One
deterministic inference rerun on the promoted artifact must reproduce
predictions exactly or within a predeclared numerical tolerance for the export
runtime. A best-run-only result fails the repeatability gate.

## 8. Phase 5 recorded-rule/system evaluation

### 8.1 Two complementary inputs

Every rule family is tested with:

1. **model-independent result fixtures** that inject exact boxes/tracks/states
   and isolate VPD/configuration/evidence correctness; and
2. **end-to-end recorded video** using the promoted model artifact to expose
   model/tracker/system interactions.

A failure in the second path cannot be dismissed because the first path passes.
A failure in the first path is a rule/system defect even if one video happens
to look correct.

### 8.2 Ground-truth event contract

Each recorded scenario includes independent, adjudicated facts and expected
events:

- rule instance, camera, profile/configuration and schedule;
- all relevant object tracks/states and visibility intervals;
- zone/line/relation membership source of truth;
- event start/end, minimum-duration completion point and allowed boundary
  tolerance;
- `VIOLATED`, `COMPLETED`, `CANCELLED_BY_EXCEPTION`, `UNCERTAIN` or
  `NOT_OBSERVABLE` expectation as applicable;
- expected coverage gap and recovery behavior; and
- expected evidence window/provenance.

Boundary tolerance is not an arbitrary global number. For a rule it is derived
and frozen from the maximum of the ground-truth timestamp resolution, frame
interval and declared evaluator cadence, plus any explicitly justified tracker
latency. The rule's business duration (for example, three seconds) is not copied
into the matching tolerance.

### 8.3 Event matching and metrics

Predicted and ground-truth events are matched one-to-one within the same rule,
camera, configuration and occurrence scope using the predeclared temporal
overlap/boundary rule. Greedy order is forbidden where it changes results; use
a deterministic maximum matching with a documented tie-break.

Report per rule and scenario slice:

- ground-truth event count, emitted candidate count and matched count;
- event precision, recall and F1 with confidence bounds;
- false events per monitored hour and missed events per eligible occurrence;
- duplicate/fragmented event count;
- start/completion/end boundary error and detection latency distributions;
- correct exception, uncertainty and not-observable handling;
- coverage-gap time excluded from the eligible denominator, with the excluded
  time/count shown separately; and
- reviewed evidence correctness and evidence-state failures.

Controlled scenario sets receive complete event annotation, so every eligible
event contributes to recall. For long nominal-operation footage where complete
annotation is not feasible, define a stratified temporal sampling frame before
model execution, draw windows independently of model candidates, retain the
random seed and inclusion probability, and have reviewers label both missed
events and true normal periods while blind to model confidence. Report weighted
estimates and confidence bounds. Event-triggered clips alone can estimate
candidate precision but can never estimate recall or the normal false-alert
denominator.

### 8.4 Rule-family suites

| Reusable suite | Candidate examples | Required deterministic scenarios |
|---|---|---|
| zone/duration/schedule | P-01, P-07, P-22 | enter/leave before and after threshold; boundary grazing; gap tolerance; cooldown; schedule open/closed; multiple tracks |
| aggregate count/hysteresis | P-03, P-04 | threshold below/at/above; simultaneous entry/exit; track split/merge; oscillation; occlusion; reset |
| state interval/dwell | P-02, P-19, P-20, P-22 | open/close intervals; handoff; prolonged dwell; disappearance; source gap; configuration replacement |
| relationship/composition | P-05, P-06, P-10, P-12 | each component alone; all components; wrong association; hidden component; uncertain/exception; multiple pairs |
| line/transition/count | P-11, P-20, P-21 | both directions; touch/no-cross; recross; fragmented track; simultaneous objects; calibration invalid |
| scene/absence/overhang/pose | P-08, P-09, P-12, P-14, P-18 | every visible state combination; hard false-clear; partial visibility; abstention; out-of-scope condition |

Only suites for founder-selected presets become Phase 5 exit gates, but shared
primitives must retain all applicable unit/property/fault tests. A held or
unsupported candidate does not gain a product claim because its generic suite
exists.

### 8.5 Multi-rule concurrency and isolation

Each selected rule passes alone and in predeclared portfolios sharing one
decode/inference result stream. Scenarios include one frame/track satisfying
zero, one and several rules; simultaneous independent objects; overlapping
zones; a failing/paused rule beside a healthy rule; and configuration update or
tracker reset during active state.

The gate requires:

- one logical model-task execution per declared cadence, not one per rule;
- independent rule identity, version, state, cooldown, event and report
  denominator;
- no state, exception or acknowledgement bleed between rule instances;
- deterministic precedence/conflict handling from the confirmed bundle;
- bounded evidence media may be physically deduplicated only if every event
  retains its exact immutable manifest/provenance and access scope; and
- resource overload causes admission rejection or explicit coverage gaps, not
  silent frame/rule loss.

Throughput/resource observations in this suite select engineering candidates;
they do not prove final multi-camera capacity.

### 8.6 Evidence correctness

For every matched and sampled unmatched event verify:

- clip start/end and pre/post-roll remain within the authorized bound;
- the relevant occurrence is visible, or the evidence is honestly marked
  failed/not observable;
- overlay and source coordinates correspond to the exact immutable profile;
- camera, rule, procedure, model artifact, threshold, tracker, configuration,
  stream session, event and evidence digests join correctly;
- concurrent events do not overwrite, cross-link or lose review state;
- checksum/version/retention metadata is correct; and
- no continuous feed, audio, raw credential, secret or unrelated sensitive
  context enters the report.

Evidence correctness is a gate independent of event correctness. A correctly
detected event with wrong/missing provenance or clip contents fails the system
release.

### 8.7 Fault and recovery cases

Recorded/system tests inject source loss, decode failure, model exception,
tracker reset, process restart, configuration incompatibility, stale/replayed
messages, clock distrust, outbox/network interruption, evidence-upload
ambiguity and storage rejection. Expected results include explicit coverage
gaps, durable retry where authorized, idempotency and deliberate PAUSED state
after unsafe recovery. No recovery test may auto-resume monitoring contrary to
the current control model.

## 9. Numeric gate-setting protocol

### 9.1 Why numbers are not approved in Phase 3

The exact ten presets are approved, but their error costs, expected event
prevalence, independent final-test size and fixed-camera domains are unknown.
The admitted training sources and any optional synthetic video cannot
determine an acceptable missed-person,
false-PPE, dock false-clear, or false-alert rate for a customer facility.
Consequently, a 90%, 95%, or mAP target here would be arbitrary and misleading.

### 9.2 Required decision inputs

Before approving a numeric gate, the founder/product owner and technical owner
must record for each rule/task:

- intended observable claim and explicit non-claim;
- cost/severity of false positive, false negative and wrong decisive output;
- acceptable false events per monitored hour and missed eligible events;
- expected prevalence/exposure and required decision/abstention coverage;
- critical classes/slices that may not be averaged;
- reference camera/input boundary and allowed latency/resource envelope;
- independent positive-event, negative-hour and group counts available;
- confidence level and interval method; and
- baseline and allowed regression/non-inferiority margin.

### 9.3 Formula and gate result

For an operating-point success rate such as recall, approve a minimum
`R_min`; the blind-test gate compares the predeclared one-sided lower confidence
bound `LCB(successes, eligible_trials, confidence)` with `R_min`.

For an error rate such as false events per hour, approve a maximum `F_max`; the
gate compares the one-sided upper rate bound
`UCB(false_events, eligible_negative_hours, confidence)` with `F_max`.
Use one named, versioned binomial/Poisson or cluster-bootstrap method selected
before final access. Cluster bootstrap units are independent source groups, not
frames.

The minimum sample/exposure is the smallest predeclared independent denominator
for which the chosen interval could meet the tolerance even with the permitted
errors. If the dataset cannot supply it, the result is
`INSUFFICIENT_EVIDENCE`, not `PASS` or `FAIL`.

A release gate is:

- `PASS` only when admission/provenance/repeatability/evidence gates pass, every
  required class/slice has sufficient evidence, all lower/upper bounds meet
  their tolerance, and no prohibited regression occurs;
- `FAIL` when a properly powered required metric breaches its frozen tolerance
  or an integrity/safety invariant fails; or
- `INSUFFICIENT_EVIDENCE` when admission, denominators, slice coverage,
  calibration or final-test independence is inadequate.

Overall AP/F1 improvement cannot compensate for a critical-slice breach.
Confidence intervals quantify sampling uncertainty, not distribution shift,
annotation correctness or real-site generalization.

## 10. Regression and promotion policy

Every promoted artifact is compared with the last qualified baseline on the
same immutable boundary. Promotion requires:

- no admission/provenance/control regression;
- no statistically or operationally material regression beyond the approved
  margin for any critical class, slice, abstention or rule metric;
- no new error-taxonomy category without disposition;
- all previously fixed model/rule/fault tests pass;
- repeat-run and export/runtime equivalence meet their frozen tolerances; and
- a signed promotion record links the exact artifact and report digests.

If the baseline cannot run on the new ontology, report the comparison as
`NOT_COMPARABLE` and retain a bridge set/mapping; do not fabricate an uplift.
Rollback means returning to the previous exact artifact/configuration, not
retraining a similarly named model.

## 11. Error taxonomy

Every false/missed/uncertain sample can carry multiple causal tags while one
primary adjudicated cause is required:

- admission/provenance or split contamination;
- annotation/ontology ambiguity or ground-truth error;
- source/decode/coverage failure;
- class confusion, missed object, duplicate object or localization error;
- scale, occlusion, lighting, viewpoint or out-of-domain condition;
- attribute/state/association/visibility error;
- track birth/death, ID switch, fragmentation, reset or class-switch error;
- calibration/geometry/line/zone error;
- temporal threshold, hysteresis, cooldown or event-matching error;
- multi-rule state/conflict/resource isolation error;
- evidence capture/provenance/delivery/retention error; or
- unsupported/unobservable request that should have abstained.

Error analysis reports counts and representative protected references; it must
not publish identifiable worker media or cherry-pick only favorable examples.

## 12. Minimum evaluation report

Every Phase 4/5 report includes:

1. decision requested, intended use and prohibited claims;
2. all manifests/digests from §§3–4 and final-test access log;
3. source/privacy disposition and excluded/quarantined counts;
4. split/group/near-duplicate statistics and contamination checks;
5. ontology/conversion mappings and adjudication quality;
6. complete attempted-run index and resource/runtime environment;
7. aggregate, per-class, per-source and required-slice metrics with raw
   denominators and confidence intervals;
8. calibration, abstention, negative-exposure and insufficiency results;
9. baseline/regression comparison and all stochastic-run results;
10. tracking/event/evidence/fault outcomes where applicable;
11. error taxonomy, unresolved limitations and data gaps; and
12. `PASS`, `FAIL` or `INSUFFICIENT_EVIDENCE` per gate with approver/signature.

The public summary may omit protected media but not unfavorable denominators,
failed runs, coverage gaps or limitations.

## 13. Claims and phase handoff

Passing Phase 4 permits only: “this exact model artifact satisfied the approved
offline entity/task protocol on the named admitted datasets."

Passing Phase 5 permits only: “this exact recorded-video system configuration
satisfied the approved model-independent and end-to-end rule protocol on the
named offline scenarios.”

Neither permits:

- “warehouse ready,” “prevents accidents,” “ensures compliance,” “accurate in
  production,” or “works on any camera”;
- customer alerting, active procedure mode or automated discipline;
- six-camera/server capacity or Linux/CUDA production readiness; or
- replacing the Phase 10 per-camera real-site shadow gate.

P3-007 approved this protocol and its evidence-gate structure on 2026-08-31.
Numeric tolerances may be approved only after the exact data is characterized,
task/rule error costs and available independent denominators are presented,
and the values are frozen before blind final-test access. P3-006 itself
approved no number, and P3-007 did not add an arbitrary 90%, 95%, or mAP gate.

## 14. P3-006 acceptance check

- Entity/model, recorded-rule/system and real-site evidence are separate.
- Dataset/source/version/admission and model/run/result manifests are immutable.
- Source/scene/sequence/camera/run/seed/derivative/near-duplicate leakage
  controls and blind final-test custody are explicit.
- Model, tracking, calibration, abstention, scenario, negative, repeatability,
  baseline and regression measurements have named decisions and limitations.
- Rule ground truth, deterministic event matching, boundary timing, missed
  events, multi-rule isolation, evidence correctness and fault behavior are
  defined.
- The existing base is included only if its actual weight provenance/digest are
  resolved; otherwise the lack of comparability is reported honestly.
- Numeric gate formulas and minimum information are defined without silently
  approving arbitrary thresholds.
- No dataset was acquired, evaluation run, model trained, product threshold
  approved or real-site/capacity/safety claim created.
