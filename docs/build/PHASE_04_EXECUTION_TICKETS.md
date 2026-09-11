# Phase 4 — Warehouse Model Development Execution Tickets

**Parent plan:**
[`PHASE_04_WAREHOUSE_MODEL_DEVELOPMENT.md`](PHASE_04_WAREHOUSE_MODEL_DEVELOPMENT.md)

**Parent roadmap:** [`../ROADMAP.md`](../ROADMAP.md)

**Version:** 0.10

**Date:** 2026-09-11

**Status:** Founder-approved backlog; P4-001–P4-011 and P4-009A committed;
P4-010A is complete as `a3af20a` and P4-010B as `3e33fda`;
founder-authorized P4-011A is accepted and complete as of 2026-09-11;
P4-012A is implemented and reproduced locally; founder acceptance and commit
remain pending, and P4-012B remains separately gated

**Scope:** Build and qualify one reproducible offline warehouse model package
without implementing the ten-rule product or claiming real-site performance

## 1. Execution rules

1. No ticket is executable until the founder approves the parent plan,
   backlog, ticket range and commit/push policy.
2. Each ticket starts from a reviewed clean boundary and produces one focused
   commit only after its findings or implementation receive approval.
3. P4-001–P4-008 use repository code, synthetic fixtures and local test doubles
   only. They do not download or load a new external dataset or model artifact.
4. P4-009 and later obey every named authorization gate in the parent plan.
5. A data/model approval is exact-source, exact-version, exact-purpose and
   exact-action authority; it is not a standing permission for other inputs.
6. Raw media, weights, checkpoints, predictions, protected manifests and run
   outputs remain in ignored local storage and never enter Git.
7. Network-capable libraries must not auto-download weights, data, fonts,
   telemetry components or hosted assets during tests or runs.
8. Every failure and attempted training/evaluation run remains visible. No
   ticket may discard an unfavorable run or tune against the blind final test.
9. Phase 0–3 contracts and regressions remain authoritative. Phase 4 extends
   the model boundary without weakening VPD, evidence, identity, retention,
   audit, shadow or human-review controls.
10. Training/evaluation must use immutable input and configuration identities;
    a mutable path or marketing model name is not evidence.
11. Medium is conditional and cannot begin without `G4-MEDIUM`.
12. No push, external deployment, camera use, customer data, hardware purchase
    or paid compute occurs without separate explicit authority.

## 2. Dependency map

```text
P4-001 entry controls
   ├──→ P4-002 output/ontology contract ─┐
   └──→ P4-003 immutable manifests ───├──→ P4-004 safe intake
                                      │
                                      ├──→ P4-007 evaluation harness
                                      └──→ P4-008 training harness

P4-004 ──→ P4-005 canonical conversion ──→ P4-006 split/leakage controls

P4-004 through P4-008 + G4-INPUT ──→ P4-009 exact admitted inputs
P4-009 ──→ historical P4-010/P4-011/P4-012 source-set evidence
P4-009A Construction-PPE substitution
   └──→ P4-010A adapter ──→ P4-010B corpus facts ──→ P4-011A dependencies
        └──────────────────────────────────────────→ P4-012A audit plan
P4-011A + P4-012A ──→ P4-012B semantic audit and gap matrix
P4-012B ──→ P4-013 blind-final/temporal evidence disposition
P4-012B + P4-013 ──→ P4-014 frozen gate proposal ──→ G4-GATES

G4-GATES ──→ P4-015 baseline ──→ P4-016 YOLO26s training
P4-016 ──→ P4-017 evaluation/refinement ──→ selected YOLO26s candidate
P4-017 capacity-specific failure + G4-MEDIUM ──→ P4-018 conditional Medium

selected P4-017/P4-018 candidate ──→ P4-019 tracker qualification
selected candidate + P4-019 ──→ P4-020 export equivalence
P4-020 ──→ P4-021 one-access blind final evaluation
P4-021 ──→ P4-022 model-package promotion ──→ P4-023 closeout
```

P4-002 and P4-003 may run in parallel after P4-001. P4-007 and P4-008 may run
in parallel after both contracts exist. P4-004–P4-006 are serial. P4-017 and
P4-019 are serial because tracking evidence must bind the final selected
detector. All external input, gate, training, promotion and closeout boundaries
are serial approvals.

## 3. Planned artifacts and ownership

| Artifact | Owning ticket | Purpose |
|---|---|---|
| `docs/architecture/PHASE_04_DECISION_REGISTER.md` | P4-001, updated at named gates | Decisions, authority, findings and stop conditions |
| model-task/ontology contract and fixtures | P4-002 | Framework-neutral output meanings and compatibility |
| source/model/run/release manifest schemas | P4-003 | Immutable identities and C3-002 closure boundary |
| local modeling workspace and intake code | P4-004 | Safe ignored storage, verification and quarantine |
| canonical annotation converter | P4-005 | Source-neutral records and deterministic trainer views |
| group/split/duplicate engine | P4-006 | Leakage-resistant partitions and quarantine |
| evaluation/report package | P4-007 | Phase 3 model-layer metrics and honest outcomes |
| training/run package | P4-008 | Reproducible bounded experiments and attempted-run ledger |
| protected local input/run manifests | P4-009 onward | Exact local evidence; ignored and never committed |
| `docs/research/PHASE_04_DATA_CHARACTERIZATION.md` | P4-010–P4-013 | Objective facts, dependency groups, semantic audit, gaps and final/temporal disposition |
| `docs/architecture/PHASE_04_EVALUATION_GATES.md` | P4-014 | Frozen tolerances, denominators and experiment matrix |
| `docs/audits/PHASE_04_MODEL_EVALUATION.md` | P4-015–P4-021 | Safe baseline/candidate/tracker/export/final results |
| safe model-package release manifest | P4-022 | Exact promoted component references and rollback identity |
| `docs/audits/PHASE_04_CLOSEOUT_REPORT.md` | P4-023 | Independent review and Phase 5 handoff |

Paths other than named documentation authorities are provisional. The owning
ticket may refine them if it updates the plan/index and preserves one clear
authority.

## 4. Ticket backlog

### P4-001 — Establish Phase 4 entry controls and decision register

**Status:** Complete and founder-approved 2026-09-02

**Depends on:** Founder approval of the Phase 4 plan and backlog

**Authority class:** Local read-only inspection and documentation

**Commit:** `docs: establish Phase 4 model controls`

Inventory the exact current inference adapters, dependency lock, configured
weight path, model-pipeline references, result types, test boundaries and
ignored artifact paths. Create stable decisions for:

- exact YOLO generation, trainer/runtime version and base artifact;
- canonical ontology/result contract;
- admitted input versions and purposes;
- blind final-test and temporal/tracking evidence;
- numeric tolerances and experiment budget;
- tracker implementation/configuration;
- Small acceptance or conditional Medium escalation;
- export/runtime target;
- model-package promotion; and
- Phase 4 closeout/Phase 5 planning handoff.

Record C3-001 and C3-002 as open inherited findings. Do not download, load,
train or change a dependency.

**Acceptance:** current facts have code/test evidence; decisions and owners are
stable; authorization remains narrow; no current filename is treated as a
verified artifact.

### P4-002 — Define the model-task, ontology and result contract

**Status:** Complete and founder-approved 2026-09-02

**Depends on:** P4-001

**May run in parallel with:** P4-003

**Authority class:** Local code, schemas and synthetic tests

**Commit:** `feat: define warehouse model result contracts`

Define versioned framework-neutral contracts for the task groups in parent-plan
§8. Freeze canonical labels, subtype rules, optional attributes, visibility,
uncertainty, association inputs, motion samples, artifact identity and task
support. Preserve unknown/unmapped/not-observable distinctly.

Do not encode zone membership, dwell, queue, proximity, missing PPE or blocked
egress as model classes when they are deterministic Phase 5 composition facts.
Do not expose Ultralytics result objects above the adapter.

**Acceptance:** round-trip, canonicalization, unknown-field/version,
unsupported-task, uncertainty and backward-compatibility tests pass; every
approved preset maps to required model outputs without claiming the rule exists.

### P4-003 — Define immutable artifact, run and release manifests

**Status:** Complete and founder-approved 2026-09-02; committed locally as
`2387d15`

**Depends on:** P4-001

**May run in parallel with:** P4-002

**Authority class:** Local code, schemas and synthetic tests

**Commit:** `feat: bind model artifact and run identities`

Implement canonical schemas and digest rules for source assets, datasets,
ontology/conversion, splits, base/trained artifacts, training/evaluation runs,
trackers, exports and model-package releases. Include dirty-state, dependency
lock, preprocessing, class map, seeds, checkpoints, attempted-run status and
rollback references.

The runtime-admission seam must compare the actual loaded artifact digest with
the declared model pipeline. This ticket defines and tests the seam; it does not
load an external weight.

**Acceptance:** digests are cross-platform deterministic; mutation, missing
component, incompatible contract, rollback collision and filename-only identity
are rejected; synthetic C3-002 tests fail closed.

### P4-004 — Build the safe local input workspace and intake boundary

**Status:** Complete, founder-approved and pushed as `9939d76` on 2026-09-03

**Depends on:** P4-002 and P4-003

**Authority class:** Local code and synthetic/adversarial archives

**Commit:** `feat: add safe model input admission`

Create the ignored local modeling workspace, permission checks, content-addressed
input identity, quarantine state and bounded extraction/verification flow.
Prevent accidental Git admission and disable implicit network downloads.

Reject path traversal, absolute paths, escaping links, special files, duplicate
archive paths, extension/type mismatch, undeclared executable content,
decompression-limit breaches, digest/size mismatch and mutation during hashing.

**Acceptance:** benign synthetic archives admit deterministically; adversarial
fixtures fail safely; quarantine is idempotent; logs contain no media, secret or
private source content; secret/generated-artifact scans cover the workspace
boundary.

### P4-005 — Normalize annotations into the canonical ontology

**Status:** Complete and pushed as `8fe3e2a` on 2026-09-04

**Depends on:** P4-004

**Authority class:** Local code and synthetic fixtures

**Commit:** `feat: normalize warehouse model annotations`

Implement the minimal source-adapter interface and canonical conversion for
boxes, bounded source flags, visibility, source coordinates and lineage.
Generate deterministic trainer-specific views from the canonical record rather
than making YOLO text the source of truth.

Every mapping records renamed, merged, dropped, unsupported and lossy fields.
Unknown, ambiguous and hidden labels must not become negative labels. Do not
implement selected-dataset adapters until P4-009 admits and inspects their exact
archive layouts.

**Acceptance:** conversion is deterministic and reversible where declared;
coordinate bounds, class collisions, ambiguity, loss accounting and unsupported
tasks are tested; no real dataset is acquired.

### P4-006 — Enforce grouping, duplicate quarantine and split isolation

**Status:** Complete and pushed as `b9db620` on 2026-09-04

**Depends on:** P4-005

**Authority class:** Local code and synthetic fixtures

**Commit:** `feat: prevent warehouse dataset leakage`

Build the connected-group model for sources, facilities, cameras, sequences,
runs, URLs, participants/objects where permitted, derivatives and exact/near
duplicates. Generate immutable training, validation, development-test,
blind-final and gap-analysis partitions only after required grouping exists.

Split seeds may order connected groups but may never split one group. Blind
final identifiers and labels require a separate access role/interface.

**Acceptance:** property tests prove group non-overlap; derivatives and
near-duplicates follow parents; missing group authority quarantines inputs;
re-running produces the same split digest; early blind access is denied.

### P4-007 — Implement the offline model evaluation and report harness

**Status:** Complete as `81cc63b`; independent review clean

**Depends on:** P4-002 and P4-003

**May run in parallel with:** P4-008

**Authority class:** Local code and synthetic predictions

**Commit:** `feat: evaluate warehouse model artifacts`

Implement the Phase 3 model-layer protocol: box/class/localization, critical
slices, PPE visibility/association inputs, class-bounded obstruction,
calibration/abstention, non-overlapping tracking units, source robustness, repeatability,
baseline regression and confidence intervals. Reports retain raw denominators,
attempted runs, exclusions and `PASS`/`FAIL`/`INSUFFICIENT_EVIDENCE`.

Keep model evaluation separate from Phase 5 event/rule metrics. Confidence is
not accuracy, and an aggregate cannot override a critical-slice gate.

**Acceptance:** golden synthetic cases cover perfect, missed, false, duplicate,
wrong-class, localization, insufficient, contaminated and hidden-slice results;
metric versions/digests and deterministic reports are tested.

### P4-008 — Implement the reproducible training and smoke harness

**Status:** Complete as `8b27a1c`; final independent rereview clean after
remediation

**Depends on:** P4-002 and P4-003

**May run in parallel with:** P4-007

**Authority class:** Local code, generated fixtures and test doubles

**Commit:** `feat: orchestrate reproducible model training`

Build a bounded run planner, network-denied trainer interface, deterministic
configuration capture, seed handling, resume rules, checkpoint selection,
failure recording and resource observations. Tests use generated fixtures and a
trainer test double; they must not trigger an Ultralytics auto-download.

Define the later Mac/MPS real-trainer smoke command and safe output summary, but
do not execute it until an exact base artifact is admitted under P4-009.

**Acceptance:** interrupted/resumed/failed runs stay immutable and idempotent;
unplanned parameters, mutable inputs, missing digests, network access and
best-run-only selection fail; generated smoke evidence is reproducible.

### P4-009 — Admit exact model and dataset inputs

**Status:** Complete and committed as `b6e51e5`; `G4-INPUT` founder-granted
2026-09-07

**Depends on:** P4-004 through P4-008

**Authority class:** Exact approved external download and local protected state

**Commit:** `build: admit Phase 4 model inputs`

Before any download, present the exact YOLO base artifact and exact Addverb,
LOCO and SH17 source/version identities, expected storage, declared roles and
cleanup boundary for founder authorization. Acquire each input separately,
verify it before extraction/load, create protected manifests and run the real
trainer/runtime smoke against a tiny admitted slice.

One failed source does not contaminate or roll back another admitted source.
Unexpected identity, content, structure or executable material quarantines only
that source and stops its dependent work.

**Acceptance:** every input is `ADMITTED`, `QUARANTINED` or `EXCLUDED` with an
exact digest and reason; no input media/weight enters Git; no unapproved network
request occurs; the admitted base artifact completes a bounded Mac/MPS smoke or
records an honest blocker.

The authorized primary artifact is YOLO26s v8.4.0, 20,422,725 bytes, SHA-256
`646f8bc3fe0a656803d95c294f7852321748cb29d13466a1af8862e2db384a1b`.
The authorized datasets are LOCO v1 annotated data, SH17 Kaggle version 1 and
Addverb Warehouse version 1 within D4-004's exact source and storage limits.

**Result:** All five physical inputs—base weight, LOCO images, LOCO annotation
JSON, SH17 and Addverb—are admitted by exact hash outside Git. Exact adapters
successfully parse a real sample from each dataset while retaining coverage as
`UNKNOWN`. The network-denied Mac/MPS runtime smoke succeeded against the
verified YOLO26s weight and one verified Addverb image. The safe report binds
the exact runner, sandbox policy, framework versions, model, dataset and source
image. This is an input/runtime result only, not a training or quality claim.

**Supersession:** P4-009A later retired the exact SH17 input and substituted
Construction-PPE. The P4-009 result remains truthful history, but its original
three-dataset set is no longer the current training-data plan.

### P4-010 — Measure deterministic corpus and annotation facts

**Status:** Complete as `cc3e928` for the retired source set; historical after
P4-009A

**Depends on:** P4-009

**Authority class:** Local protected-data analysis

**Commit:** `feat: measure Phase 4 dataset facts`

Run the exact source adapters across every admitted annotation record and
produce deterministic, manifest-bound aggregate facts. Report literal source
labels, image and annotation counts, image/box dimensions, empty annotation
records, invalid or unsupported fields, exact file duplicates, publisher split
structure and source-provided grouping facts.

This ticket measures only objective machine-verifiable facts. It does not infer
that similar images are consecutive frames, freeze semantic label mappings,
judge warehouse relevance, declare unlabeled objects to be negatives or make a
model-task coverage claim.

**Acceptance:** the complete-corpus scan is deterministic and bounded; every
published number traces to exact source, adapter, query and manifest digests;
unsafe or unreadable records remain visible; no image, local path or sensitive
source detail enters the safe report.

**Result:** the deny-network scanner reverified every admitted input before and
after each complete pass. Two unchanged runs produced safe report
`a79196c41ad32bbe8dae1c3197257ebfa5fbfbb52d411196ca4fcd63a25a5d2c`
and protected detail
`6bf26d8211225ef0ce3654b68ee2e8a1eb7e2fdd714fe50d872c340868214417`.
It measured 34,588 annotation records, 278,058 declared annotations and 496
separate unreferenced LOCO images. Two invalid SH17 boxes, LOCO unsupported
fields, exact duplicates and publisher partition/grouping facts remain visible
without changing the source or making semantic/dependency claims. See
[`PHASE_04_DATA_CHARACTERIZATION.md`](../research/PHASE_04_DATA_CHARACTERIZATION.md).

### P4-011 — Analyze dependency, duplication and split-risk groups

**Status:** Complete as `b050f0f` for the retired source set; historical after
P4-009A

**Depends on:** P4-010

**Authority class:** Local protected-data analysis

**Commit:** `feat: group Phase 4 dataset dependencies`

Use exact hashes, publisher metadata, archive paths, filenames and bounded
perceptual-similarity candidates to identify repeated or potentially dependent
images. Distinguish proven duplicates, source-provided groups, conservative
similarity clusters and unknown relationships. Never claim capture timing,
camera identity or a genuine temporal sequence from visual similarity alone.

Bind confirmed or conservatively related groups so no group can cross the
training, validation, development-test or later final-test boundary. Surface
ambiguous candidates for P4-012 visual review rather than silently merging or
separating them.

**Acceptance:** each group decision has reproducible evidence and an explicit
confidence/unknown state; exact duplicates and cross-split leakage are visible;
similarity limitations are reported; no candidate image enters Git or a safe
aggregate report.

**Result:** two unchanged, deny-network complete-corpus passes produced safe
report `71b0d69c91ae88524761f5378e214048b953a48e86fda58b5f2e0c514697f3fa`
and protected detail
`fb22ef4b094de98f9353574ea3377cb3e5795d45f9eabd00bd1c3b42ed8c3833`.
The frozen evidence yields 5,784 conservative split components and exposes 510
that cross existing publisher partitions. All perceptual results remain
ambiguous: 396,040 protected candidate pairs collapse to 50,852 component
pairs and 233 candidate clusters for a bounded P4-012 review. No image, path,
candidate membership or inferred camera/time/sequence fact enters the safe
report. See
[`PHASE_04_DATA_CHARACTERIZATION.md`](../research/PHASE_04_DATA_CHARACTERIZATION.md).

### P4-012 — Audit semantic fitness and publish the gap matrix

**Status:** Historical Batch 1 result for the retired source set; superseded by
P4-009A and not current Phase 4 progress

**Depends on:** P4-010 and P4-011

**Authority class:** Local protected-data analysis with structured visual review

**Commit:** `docs: audit Phase 4 warehouse data fitness`

Predeclare a stratified sample and review ceiling across every source, literal
class, size band and dependency group, then visually review that sample plus
each anomaly and ambiguous candidate surfaced by P4-010/P4-011 within the
ceiling. Expand a stratum when findings show that the original sample is
insufficient. If required review exceeds the ceiling, record
`INSUFFICIENT_EVIDENCE` instead of sampling the problem away. Record the method,
denominator, reviewed count, findings and residual uncertainty; do not imply
that sampling proves every annotation correct.

Freeze source-specific canonical mappings only where source evidence and visual
review support the same meaning. Quarantine ambiguous labels rather than
inventing semantics. Assess observable annotation disagreement, viewpoint and
domain relevance, occlusion/visibility, negative-example fitness and model-task
coverage. Produce an explicit gap matrix for PPE association, temporal
tracking, hard negatives, class-bounded egress obstruction and independent
fixed-camera final evidence.

**Acceptance:** objective totals remain separate from sampled judgments; all
published numbers and findings trace to immutable manifest/query/sample-policy
digests; no raw image or sensitive path enters Git; gaps and uncertainty cannot
be hidden by aggregate image counts.

**Replacement catch-up sequence (2026-09-10).**

These suffix tickets preserve the historical P4-009–P4-012 identities while
bringing the founder-approved 2026-09-10 source substitution to the same
evidence level. They are intentionally small and serial.

### P4-009A — Replace SH17 with exact Construction-PPE input

**Status:** Complete and committed 2026-09-10; founder-authorized

**Depends on:** P4-004 and the existing protected external workspace

**Authority class:** Exact approved external download and local protected state

**Commit:** `docs: replace SH17 Phase 4 input`

Retire the exact SH17 admitted source, preserve its derived reports only as
historical audit evidence, download Construction-PPE from its exact official
URL, verify the archive before extraction, admit it under tight source-specific
limits, reverify the admitted bytes and remove the redundant incoming copy.

**Acceptance:** SH17's exact content-addressed directory is absent;
Construction-PPE is admitted and reverified by exact digest; no raw media enters
Git; retained datasets are unchanged; disk cleanup and every superseded report
boundary are explicit.

**Result:** Construction-PPE v1 was admitted at SHA-256
`bef8dcb599aa4e9d9f5e602cb6fa7143d3c84d7f6a0ff40463d7f2a4c2632ccc`
with 2,844 files, 179,301,803 extracted bytes and inventory
`6173036c77c7650a5a35b6cea880527a5e764c2d2992f7b4ce28c739d9012737`.
The exact 26 GiB SH17 admitted directory, its 22 derived Batch 1 image renders
and the redundant Construction-PPE incoming ZIP were deleted. Non-media
historical ledgers remain. The current workspace reverified with about 228 GiB
free.

### P4-010A — Validate the Construction-PPE source adapter

**Status:** Complete and committed as `a3af20a` on 2026-09-11

**Depends on:** P4-009A

**Authority class:** Local protected-data implementation and tests

**Commit:** `feat: validate Construction-PPE annotations`

Add one strict, source-specific YOLO adapter for the admitted archive. Validate
the declared split layout, image signatures and dimensions, class IDs, numeric
box rows and one-to-one media/label references without rewriting publisher
annotations. Explicitly classify the ten unmatched training label files and
test malformed, missing, extra and out-of-range cases with synthetic fixtures.
Treat the publisher YAML as source metadata rather than a directly executable
trainer configuration; the canonical converter must generate the eventual
workspace-specific training view.

**Acceptance:** every archive file is accounted for; no orphan label becomes a
training record; all 11 literal source classes remain literal at this stage;
coverage remains `UNKNOWN`; focused tests and the complete Phase 4 suite pass.

**Result:** The exact admitted source reverified before and after two complete
adapter runs. Both runs produced safe report SHA-256
`79f525ae13334f5d260e527a1d919f2c9c0c0b8a1962f0c8dc2acc572d3bf9b1`.
All 2,844 files are accounted for as 1,416 image-backed samples, 1,426 label
files and the two publisher metadata/documentation files. The 1,416 usable
labels contain 11,521 boxes. Ten unmatched training labels containing 93 boxes
are classified as `UNREFERENCED_LABEL_NO_MEDIA` and excluded from samples.
All 11 publisher classes remain literal and coverage remains `UNKNOWN`.

The strict scan also found 113 otherwise valid boxes where independently
six-decimal-rounded YOLO center and size values reconstruct no more than
`5.000001e-7` beyond a normalized frame edge. The source numbers remain
unchanged; only conversion to pixels snaps that bounded sub-pixel drift to the
edge. Larger overflow remains rejected. This is adapter validation evidence,
not P4-010B corpus characterization or a semantic-quality claim.

The 77-test focused adapter/normalization suite, all 336 Phase 4 tests and the
full 1,414-test repository suite pass; 172 environment-dependent integration
tests skip as designed. Ruff and strict Linux/macOS Mypy checks also pass.

### P4-010B — Recompute deterministic corpus facts

**Status:** Complete as `3e33fda` on 2026-09-11

**Depends on:** P4-010A

**Authority class:** Local protected-data analysis

**Commit:** `build: characterize replacement Phase 4 data`

Run the exact-source scanner twice on the current Addverb, LOCO and
Construction-PPE stack. Publish new source counts, label/box facts, rejected or
orphan records, dimensions, empty labels and stable artifact digests. Mark the
old Addverb/LOCO/SH17 report historical without deleting it.

**Acceptance:** both complete deny-network runs are byte-identical; all current
inputs reverify before and after each pass; new safe and protected report
identities replace the old source-set identities for later work.

**Result:** Two complete deny-network scans produced identical safe report
SHA-256 `16df78c8cadf9bd5502375c632f342ae50fc8e39f278b161969cb819a262a107`
and protected-detail SHA-256
`ad802e610f0d91ef8cdb530ad8e7077771862cc45d7dc256d4017a78d9186620`.
The current stack contains 28,401 images and 213,585 media-backed annotations:
Addverb 21,392/50,636, LOCO 5,593 media with 5,097 referenced records and
151,428 annotations, and Construction-PPE 1,416/11,521. LOCO's 496
unreferenced images remain unqualified. Construction-PPE's ten label-only
files and 93 rows remain separately isolated and cannot become training
records. No semantic mapping, negative-example, split or model-quality claim
was made.

### P4-011A — Recompute dependency and split-risk groups

**Status:** Founder-accepted, complete and committed as `c237070` on 2026-09-11

**Depends on:** P4-010B

**Authority class:** Local protected-data analysis

**Commit:** `build: regroup replacement Phase 4 data`

Re-run exact duplicates, publisher grouping and bounded near-duplicate
candidate analysis on the current source set. Pay specific attention to
Construction-PPE's existing publisher partitions and filename variants without
inventing camera, time or sequence relationships.

**Acceptance:** two unchanged runs agree exactly; no connected component can
cross a later split; ambiguous candidates remain protected review inputs; the
old SH17-bound dependency report remains historical only.

**Result:** Two complete deny-network runs produced identical safe report
SHA-256 `cdf6d315a4760091e5aade9f7f8072f78e7b2dd91406238af81c320e7a7dca30`
and protected-detail SHA-256
`8e36c734fc7dcb17900bf7e29c76b6dc33446b398e8fd54c7264f2e2de9dd7b9`.
All 28,401 current images were scanned. Automatic evidence produced 6,278
components, 3,589 non-singletons, 305 within-source publisher-partition
crossings and zero cross-source components. The bounded index retained 396,249
ambiguous pairs across 51,061 component pairs; none is automatically classified
as a duplicate. Construction-PPE's 1,416 filename stems were unique and remain
context only. Its ten label-only records were accounted for but excluded from
media analysis.

### P4-012A — Rebuild the semantic-audit plan

**Status:** Implemented and reproduced locally 2026-09-11; founder acceptance
and commit pending

**Depends on:** P4-010B and P4-011A

**Authority class:** Local protected-data analysis without visual judgment

**Commit:** `build: plan replacement Phase 4 semantic audit`

Generate a new component-diverse, source/class/anomaly-stratified audit plan
from the replacement reports. Do not carry forward old Batch 1 completion or
its expansion triggers as current progress. Freeze small review batches,
ceilings, disagreement handling and stop rules before displaying images.

**Acceptance:** the plan binds only current report identities, covers all
literal Construction-PPE classes and anomalies, fits the declared ceilings and
can resume safely at batch boundaries.

**Result:** Two unchanged deny-network executions produced identical safe
report SHA-256
`45e9f88566430cda7261549db6d8713b13b140a8414d25dcd6da37bcfcee0375`
and protected-plan SHA-256
`d5a18cc35c3b6e9dede699cb7315b6d2301f53fd8d522dd6766e56318f1ae02b`.
The plan selects 1,094 of 28,401 eligible images into 21 full 50-image batches
and one final 44-image batch. It predeclares 438 similarity-pair reviews that
cover all 288 candidate clusters, ten exact-duplicate controls and at least 110
blind independent re-reviews. Source selection is Addverb 784,
Construction-PPE 232 and LOCO 78. Construction-PPE selection covers all 11
literal source classes and the known frame-edge quantization anomaly; all ten
label-only records and their 93 annotations remain nonvisual insufficient
evidence. This freezes review work only: no image was displayed or judged, no
mapping or fitness claim was made, and no training was authorized.

### P4-012B — Audit replacement semantic fitness and gaps

**Status:** Not authorized

**Depends on:** P4-012A

**Authority class:** Local protected-data analysis with structured visual review

**Commit:** `docs: audit replacement Phase 4 data fitness`

Execute the frozen batches and publish current mapping and gap evidence.
Specifically test whether `helmet`, `gloves`, `vest`, `boots`, `goggles` and
`Person` support the intended canonical meanings; keep `none` and every
`no_*` label literal until reviewed evidence establishes safe use. Assess
person-to-PPE association, visible absence, annotation completeness, domain
relevance and hard-negative fitness.

**Acceptance:** every judgment is traceable to a frozen unit and independent
review; ambiguous labels are quarantined rather than guessed; the final gap
matrix separates measured evidence from uncertainty and makes no corpus-wide
or model-performance claim.

### P4-013 — Close or formally disposition blind-final and temporal gaps

**Status:** Not authorized; may require `G4-FINAL-DATA`

**Depends on:** P4-012B

**Authority class:** Read-only research first; exact acquisition only after
separate approval

**Commit:** `docs: qualify Phase 4 evaluation inputs`

Using the P4-012B gap report, determine whether existing admitted data supplies
independent tracking sequences, required hard negatives and an untouched final
test. If not, research the smallest suitable external source or custodial
evaluation arrangement without contacting a vendor or downloading content.

Present any exact acquisition proposal for `G4-FINAL-DATA`. If no responsible
source exists, record `INSUFFICIENT_EVIDENCE` and keep the affected task/phase
open. Do not substitute the founder's phone, customer footage or a known public
training source merely to complete the ticket.

**Acceptance:** final-test custody, grouping, one-access policy and temporal
coverage are explicit; any acquired source passes P4-004–P4-006; unresolved
gaps are blocking rather than buried.

### P4-014 — Freeze numeric gates and the experiment matrix

**Status:** Not authorized; proposal requires founder `G4-GATES` approval

**Depends on:** P4-012B and P4-013

**Authority class:** Local analysis and founder decision

**Commit:** `docs: approve Phase 4 evaluation gates`

Use exact independent denominators and product error costs to propose per-task,
critical-slice, abstention, regression, repeatability, tracker and export
tolerances. Declare confidence methods, minimum evidence, threshold-selection
boundary, run/seed/checkpoint matrix, resource ceiling and blind-test custodian.
Select and digest-bind the official COCO/per-area evaluator if any approved
gate or external claim will use official COCO metric semantics; the P4-007
diagnostic interpolated box AP is not a substitute.

No arbitrary percentage, vendor benchmark or model confidence becomes a gate.
The founder approves, rejects or requests a bounded revision before P4-015.

**Acceptance:** one signed/digest-bound gate packet exists; achievable intervals
and insufficiency behavior are shown; the blind test remains unopened; no
training has begun.

### P4-015 — Run the immutable baseline evaluation

**Status:** Blocked on approved P4-014 / `G4-GATES`

**Depends on:** P4-014 approval

**Authority class:** Local admitted-data inference/evaluation

**Commit:** `test: establish Phase 4 model baseline`

Evaluate the exact admitted base artifact through the frozen development-test
boundary without training. Record every required class/task as measured,
unsupported or insufficient. Confirm the actual loaded digest and result
contract, producing diagnostic C3-002 closure evidence before release use.

Do not give unsupported warehouse classes credit or reinterpret a generic
vehicle class as a forklift/powered-vehicle result.

**Acceptance:** the run/report manifests are immutable; all denominators and
source slices are visible; rerun behavior is within tolerance; the baseline is
either qualified or explicitly `NOT_COMPARABLE`.

### P4-016 — Fine-tune the bounded YOLO26s candidate set

**Status:** Blocked on `G4-TRAIN`; paid compute separately blocked

**Depends on:** P4-015

**Authority class:** Exact approved training run

**Commit:** `feat: train Phase 4 YOLO26s candidates`

Execute only the frozen Small experiment matrix using training/validation data.
Retain every seed, checkpoint-selection decision, failure and resource record.
Do not access the blind final test or change the ontology, splits, augmentations,
gates or candidate count mid-ticket.

Start local-first. If the authorized local run cannot complete within its
declared resource/operating boundary, stop and request `G4-COMPUTE`; do not
silently reduce evidence or rent infrastructure.

**Acceptance:** every planned run has a terminal immutable record; selected
checkpoint candidates are validation-chosen; outputs remain ignored and
digest-bound; no best-run cherry-picking occurred.

### P4-017 — Evaluate YOLO26s and perform bounded pre-final correction

**Status:** Not authorized

**Depends on:** P4-016

**Authority class:** Local evaluation; no new source or model-size authority

**Commit:** `test: qualify Phase 4 YOLO26s`

Evaluate every predeclared Small seed on development-test data, classify errors
and compare against baseline/critical slices. A bounded correction may fix a
demonstrated code, mapping or label defect only before the final candidate is
frozen and with a new generation identity. Open-ended tuning is prohibited.

If Small cannot meet a gate, determine whether the evidence identifies data,
ontology, implementation, threshold, tracker or model-capacity limitation. Only
a capacity-specific finding can propose P4-018.

**Acceptance:** all run results and negative evidence are retained; one Small
candidate is frozen for final evaluation or the task records `FAIL`/
`INSUFFICIENT_EVIDENCE`; blind data remains unopened until the frozen access.

### P4-018 — Conditionally evaluate YOLO Medium

**Status:** Conditional; blocked on `G4-MEDIUM`

**Depends on:** P4-017 capacity-specific Small failure

**Authority class:** One separately approved bounded comparison

**Commit:** `test: evaluate conditional YOLO Medium`

Run Medium only against the same immutable data, ontology, preprocessing,
experiment-selection and evaluation boundaries used for Small, changing only
the approved model-capacity variable and its necessary resource settings.

Do not use Medium to bypass a data, label, ontology, tracker, split or
implementation defect. If no `G4-MEDIUM` decision is needed, mark this ticket
`NOT_APPLICABLE` with the passing Small evidence reference.

**Acceptance:** same-boundary comparison and incremental resource/evidence value
are explicit; one candidate is selected without hidden runs.

### P4-019 — Select and qualify the tracker contract

**Status:** Not authorized

**Depends on:** Selected P4-017 or P4-018 candidate and admitted temporal
evidence

**Authority class:** Local recorded-sequence evaluation

**Commit:** `feat: pin warehouse tracking behavior`

Compare the smallest justified set of non-ReID tracker configurations using the
same detector outputs and temporal sequences. Pin one exact implementation and
configuration. Define process-local identity, reset, reconnect, class-switch,
motion sample, discontinuity and model-package compatibility behavior.

Correct stale ByteTrack naming/comments if another tracker is selected. Track
IDs remain non-identity and never cross a stream-session boundary.

**Acceptance:** continuity, switches, fragmentation, reset, occlusion, motion
and reproducibility gates pass; C3-001 is closed; runtime cannot fall back to an
unpinned framework default.

### P4-020 — Verify native and export-runtime equivalence

**Status:** Not authorized

**Depends on:** Selected model candidate and P4-019

**Authority class:** Local export and evaluation; temporary compute separately
gated

**Commit:** `test: verify Phase 4 model export equivalence`

Select the minimum Phase 5 runtime artifact and verify export/load identity,
class ordering, preprocessing, confidence/NMS behavior, shapes, predictions,
tracker inputs, latency/resource observations and failure behavior against the
native candidate. Phase 6 owns Linux/CUDA portability and hardware-envelope
claims.

**Acceptance:** the exact export digest meets frozen equivalence tolerances on
the approved evaluation boundary; unsupported operators, numerical drift or
fallback are explicit; no automatic download or network runtime is required.

### P4-021 — Run the one-access blind final evaluation

**Status:** Blocked on a frozen candidate and approved `G4-GATES`

**Depends on:** P4-020

**Authority class:** One controlled blind-final access

**Commit:** `test: run Phase 4 blind final evaluation`

Submit exactly one frozen model/tracker/export package to the protected final-
test boundary. The training/tuning path receives only the predeclared signed
report, not reusable final labels or exploratory media. Record the custodian,
access event, package digest, evaluation-code digest and complete favorable and
unfavorable results.

No threshold, mapping, preprocessing, artifact or gate changes are permitted
after access. A failed or insufficient final result keeps Phase 4 open and
requires a new model generation plus a new independently protected final test;
it cannot return to P4-017 with the same final set.

**Acceptance:** exactly one authorized access is logged; all task/slice gates
have honest terminal outcomes; no final asset or label leaks into the developer
workspace or Git; the report binds the evaluated P4-020 package exactly.

### P4-022 — Promote one immutable model-package release

**Status:** Blocked on complete evidence and `G4-PROMOTE`

**Depends on:** Passing P4-021

**Authority class:** Local release metadata and founder decision

**Commit:** `build: promote Phase 4 warehouse model package`

Assemble the exact model artifact(s), tracker, ontology, preprocessing,
threshold policy, result contract, dependency lock, evaluation report and
rollback identity into one canonical release manifest. Verify actual artifacts
before promotion and produce a safe repository summary without committing
weights or protected data.

The founder approves or rejects the exact package. Promotion does not deploy it
or authorize Phase 5 implementation.

**Acceptance:** all required tasks pass; the one blind final access is logged;
every component/digest resolves locally; rollback is exact; C3-002 is closed in
the real runtime-admission path; no mutable alias is release authority.

### P4-023 — Independently review and close Phase 4

**Status:** Not authorized

**Depends on:** P4-022

**Authority class:** Independent review, documentation and founder decision

**Commit:** `docs: close Phase 4 model development`

Independently review the complete Phase 4 interval for scope, source/split
integrity, duplicate leakage, blind-test custody, label/ontology loss,
reproducibility, run completeness, metric math, hidden slices, tracker/reset,
artifact admission, export equivalence, security/privacy, repository contents,
claim boundaries, Phase 0–3 regressions and external-action records.

Correct only approved in-scope defects. A changed model choice, dataset scope,
numeric gate, preset meaning or external authorization returns to its owning
decision instead of being silently fixed in closeout.

**Acceptance:** full tests/scans pass; no Critical/High issue remains; all
attempted runs and exact evidence are traceable; the founder approves `G4-CLOSE`
and Phase 5 detailed planning only. Training success does not itself close the
phase.

## 5. Verification ownership matrix

| Requirement | Primary tickets | Final proof |
|---|---|---|
| Framework-neutral observable output boundary | P4-002 | P4-023 contract and regression audit |
| Exact loaded artifact/pipeline identity | P4-003, P4-015, P4-022 | C3-002 closed by real admission test |
| Safe untrusted input handling | P4-004 | adversarial archive/model fixtures and security review |
| Canonical loss-visible conversion | P4-005 | source-adapter golden fixtures and P4-010 audit |
| Leakage-resistant immutable splits | P4-006 | property tests and P4-023 manifest audit |
| Honest model metrics and insufficiency | P4-007, P4-014 | synthetic golden reports plus frozen gate packet |
| Reproducible bounded training | P4-008, P4-016 | attempted-run ledger and multi-seed evidence |
| Exact source/data characterization | P4-009–P4-013 | admitted manifests and safe aggregate report |
| No final-test tuning | P4-006, P4-013–P4-022 | custody/access ledger and closeout audit |
| Small-first/conditional Medium | P4-016–P4-018 | capacity-specific decision or not-applicable record |
| Explicit non-ReID tracker | P4-019 | C3-001 closure tests |
| Native/export equivalence | P4-020 | frozen comparison report |
| One-access blind final evidence | P4-021 | custody log and exact-package final report |
| Immutable release and rollback | P4-022 | founder-approved canonical package manifest |
| No code/data/claim regression | Every ticket | full repository and independent P4-023 review |

## 6. Progress ledger

| Ticket | Package | Status | Blocking gate/dependency |
|---|---|---|---|
| P4-001 | A — entry | Complete and approved | `G4-PLAN` granted 2026-09-02 |
| P4-002 | A — contract | Complete and approved | P4-001 |
| P4-003 | A — manifests | Complete and approved | P4-001 |
| P4-004 | B — intake | Complete and pushed as `9939d76` | P4-002, P4-003 |
| P4-005 | B — conversion | Complete and pushed as `8fe3e2a` | P4-004 |
| P4-006 | B — splits | Complete and pushed as `b9db620` | P4-005 |
| P4-007 | C — evaluation | Complete and pushed as `81cc63b`; independent review clean | P4-002, P4-003 |
| P4-008 | C — training harness | Complete and pushed as `8b27a1c`; final independent rereview clean after remediation | P4-002, P4-003 |
| P4-009 | D — admitted inputs | Complete as `b6e51e5` | `G4-INPUT` granted 2026-09-07; P4-004–P4-008 complete |
| P4-009A | D — replacement input | Complete and committed | Founder-authorized 2026-09-10; Construction-PPE admitted, SH17 deleted |
| P4-010 | D — objective facts | Historical as `cc3e928` | Superseded source set |
| P4-010A | D — replacement adapter | Complete as `a3af20a` | P4-009A |
| P4-010B | D — replacement facts | Complete as `3e33fda` | P4-010A |
| P4-011 | D — dependency groups | Historical as `b050f0f` | Superseded source set |
| P4-011A | D — replacement dependencies | Founder-accepted and complete 2026-09-11 | P4-010B |
| P4-012 | D — semantic audit/gaps | Historical Batch 1 only | Superseded source set |
| P4-012A | D — replacement audit plan | Implemented and reproduced locally; acceptance/commit pending | P4-010B, P4-011A complete |
| P4-012B | D — replacement semantic audit | Blocked | P4-012A |
| P4-013 | D — final/temporal inputs | Blocked | P4-012B, possibly `G4-FINAL-DATA` |
| P4-014 | E — gates | Blocked | P4-012B, P4-013, founder approval |
| P4-015 | E — baseline | Blocked | `G4-GATES` |
| P4-016 | E — Small training | Blocked | P4-015, `G4-TRAIN` |
| P4-017 | F — Small evaluation | Blocked | P4-016 |
| P4-018 | F — Medium | Conditional | capacity-specific failure, `G4-MEDIUM` |
| P4-019 | F — tracking | Blocked | frozen candidate, temporal data |
| P4-020 | G — export | Blocked | candidate, P4-019 |
| P4-021 | G — blind final | Blocked | P4-020, approved `G4-GATES` |
| P4-022 | G — promotion | Blocked | passing P4-021, `G4-PROMOTE` |
| P4-023 | G — closeout | Blocked | P4-022, `G4-CLOSE` |

## 7. Current authorization record

- Phase 4 detailed-planning authority: **Granted 2026-09-01**
- This plan/backlog: **Founder-approved 2026-09-02**
- P4-001 entry-control implementation: **Authorized 2026-09-02**
- P4-002 implementation and stage/commit: **Founder-approved 2026-09-02**
- P4-003 implementation and stage/commit: **Founder-approved 2026-09-02; completed as `2387d15`**
- P4-004 implementation, review and push: **Complete as `9939d76` on 2026-09-03**
- P4-005 implementation/review: **Complete as `8fe3e2a` on 2026-09-04**
- P4-006 implementation/review and stage/commit: **Complete and pushed as `b9db620` on 2026-09-04**
- P4-007 implementation/review and stage/commit: **Complete as `81cc63b`; independent review clean 2026-09-05**
- P4-008 implementation/review: **Complete as `8b27a1c`; final independent rereview clean after remediation 2026-09-06**
- P4-009 implementation and `G4-INPUT`: **Founder-authorized 2026-09-07; exact inputs and real Mac/MPS smoke complete as `b6e51e5`**
- P4-010 implementation and local protected-data analysis: **Complete as
  `cc3e928`**
- P4-011 implementation and local protected-data analysis: **Founder-authorized
  2026-09-09; accepted and committed as `b050f0f`**
- P4-012 pre-Batch 1 setup and Batch 1: **Founder-authorized 2026-09-10;
  completed for the retired source set and retained as historical evidence**
- P4-009A source substitution: **Founder-authorized, completed and committed
  2026-09-10**
- P4-010A implementation and protected-data validation: **Complete as
  `a3af20a` on 2026-09-11**
- P4-010B implementation and protected-data analysis: **Complete as `3e33fda`
  on 2026-09-11**
- P4-011A implementation and protected-data analysis: **Founder-authorized,
  accepted and complete as `c237070` on 2026-09-11**
- P4-012A implementation and protected-data analysis: **Founder-authorized;
  implemented and reproduced locally 2026-09-11; acceptance/commit pending**
- P4-012B and later implementation tickets: **Not authorized**
- Dataset/model acquisition: **Authorized only for the exact current YOLO26s,
  Addverb, LOCO and Construction-PPE inputs in the protected external workspace**
- Training/evaluation on selected external data: **Not authorized**
- Temporary compute/spend/external services: **Not authorized**
- Camera/AWS/deployment/hardware/customer data: **Not authorized**
- Planning package stage/commit: **Completed as `9d21e0a`**
- P4-001 stage/commit: **Authorized 2026-09-02**
- Push: **Not authorized**
