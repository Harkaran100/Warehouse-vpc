# Phase 4 Model Development Decision Register

**Parent plan:**
[`../build/PHASE_04_WAREHOUSE_MODEL_DEVELOPMENT.md`](../build/PHASE_04_WAREHOUSE_MODEL_DEVELOPMENT.md)

**Execution backlog:**
[`../build/PHASE_04_EXECUTION_TICKETS.md`](../build/PHASE_04_EXECUTION_TICKETS.md)

**Phase 3 closeout:**
[`../audits/PHASE_03_CLOSEOUT_REPORT.md`](../audits/PHASE_03_CLOSEOUT_REPORT.md)

**Version:** 0.15

**Date:** 2026-09-22

**Current progress:** [`../STATUS.md`](../STATUS.md)

**Execution baseline:** `9d21e0a` (`docs: plan Phase 4 model development`)

## 1. Purpose and authority

This register establishes the factual entry boundary, decision owners,
authorization gates and stop conditions for Phase 4. It prevents a current
filename, library default, successful demo or opaque configuration reference
from being treated as an approved model artifact or model-quality result.

This register retains durable decisions and open findings. It does not repeat
the ticket ledger, approval transcript, test counts, or commit chronology; Git
and [`../STATUS.md`](../STATUS.md) own those changing records.

## 2. Status vocabulary

| Status | Meaning |
|---|---|
| `VERIFIED_CURRENT` | Direct repository code/configuration and test evidence supports this current implementation fact. |
| `QUALIFIED_CURRENT` | Demonstrated only within a named earlier exercise and its limitations. |
| `CURRENT_DECISION` | Approved current direction that later tickets must implement and verify. |
| `INHERITED_DECISION` | Founder-approved Phase 3 or roadmap direction that Phase 4 must preserve. |
| `OPEN_GATE` | A later named ticket must present evidence and receive the named approval before acting. |
| `CONDITIONAL` | The work occurs only if a predeclared evidence condition and approval are both satisfied. |
| `UNADMITTED` | A local or proposed input has not passed exact-source, digest and purpose admission. |
| `PROHIBITED` | The action or claim is outside the approved boundary. |

`VERIFIED_CURRENT` is implementation evidence, not warehouse-model accuracy or
release evidence. `UNADMITTED` remains untrusted even when a local digest is
known.

## 3. Authorization boundary

The named gates and their meanings are defined in the parent plan. Current
grant state is recorded only in [`../STATUS.md`](../STATUS.md). A completed
earlier gate never authorizes a new input, training run, paid service, blind
test, promotion, deployment, camera, hardware purchase, customer data use, or
push.

## 4. Current inference and tracking inventory

### 4.1 Executable components

| Component | Status | Current fact | Evidence and limitation |
|---|---|---|---|
| `Detector` interface | `VERIFIED_CURRENT` | A framework-neutral interface exposes `load`, `detect` and effective class names. | `src/warehouse_vpc/inference/detector.py`; it does not define artifact identity or training. |
| `YoloDetector` | `VERIFIED_CURRENT` | Loads a supplied path through Ultralytics and returns per-frame detections. | `src/warehouse_vpc/inference/yolo_detector.py`; no digest/source admission is performed. |
| `YoloTracker` | `VERIFIED_CURRENT` | Calls Ultralytics `track(..., persist=True)` and returns session-local track IDs. | `src/warehouse_vpc/inference/yolo_tracker.py`; it does not pass `tracker=`, so installed Ultralytics 8.4.114 selects its `tracktrack.yaml` default—not the ByteTrack name/comments. |
| Recorded-video composition | `VERIFIED_CURRENT` | `SiteAgent` constructs `YoloTracker`, loads once and resets temporal state at independent upload boundaries. | `src/warehouse_vpc/agent/agent.py`; this is the legacy one-rule path, not the Phase 4 package contract. |
| Live-lab composition | `QUALIFIED_CURRENT` | The Phase 2 lab constructs the same tracker and the live adapter resets it at observation boundaries. | `src/warehouse_vpc/edge/lab_runtime.py`; `src/warehouse_vpc/edge/live_execution.py`; qualified only by the controlled iPhone/Mac shadow exercise. |
| Detector configuration | `VERIFIED_CURRENT` | `config/detector.json` points to `data/models/yolo11s.pt`, uses `mps`, a `0.35` confidence floor and `person`, `truck`, `car`, `bus` filters. | This is a mutable development configuration, not a Phase 4 release decision or warehouse-fitness result. |
| Model-pipeline reference | `VERIFIED_CURRENT` structure; `PARTIAL` provenance | The live contract retains opaque model/pipeline IDs and versions in evidence metadata. | `src/warehouse_vpc/contracts/live.py`; no field binds those names to the weight bytes actually loaded at the edge. C3-002 remains open. |

The earlier walking exercises therefore prove that detection, process-local
tracking, zone timing and evidence capture can compose. They do not qualify the
current tracker for warehouse classes, establish model accuracy or identify a
releasable model package.

### 4.2 Current framework-neutral result surface

| Type | Current fields | Phase 4 limitation |
|---|---|---|
| `Frame` | frame index, source-relative timestamp and BGR pixel array | No dataset/artifact/run identity; the image remains process-local. |
| `BoundingBox` | axis-aligned pixel coordinates and derived geometry | No mask, orientation, visibility or calibrated world position. |
| `Detection` | label, confidence, box, frame index and timestamp | No ontology version, source artifact, uncertainty reason, visibility or association facts. |
| `TrackedDetection` | all detection fields plus integer `track_id` | ID is tracker-instance/session-local, may be `-1`, and is not a person/object identity or provenance key. |
| `ModelPipelineReference` | model ID/version and pipeline ID/version | Opaque names are not an actual loaded-artifact digest or complete preprocessing/runtime identity. |

P4-002 owns the new observable-result meaning. P4-003 owns immutable artifact,
run and release identities. Neither ticket may leak Ultralytics result objects
into the VPD, evidence or later rule contracts.

### 4.3 Locked dependency snapshot

The current `uv.lock` resolves this development baseline:

| Component | Locked version | Entry interpretation |
|---|---:|---|
| Ultralytics | 8.4.114 | Current runtime fact only; it is not yet the approved Phase 4 trainer/runtime release. |
| PyTorch | 2.13.0 | Current MPS runtime fact only. |
| Torchvision | 0.28.0 | Current locked dependency fact. |
| OpenCV Python | 5.0.0.93 | Current decode/image dependency fact. |
| NumPy | 2.5.1 | Current array dependency fact. |
| LAPX | 0.9.4 | Present for tracker support; its presence does not prove which tracker is active. |
| Pydantic | 2.13.4 | Current typed-configuration/contract dependency. |
| Shapely | 2.1.2 | Current zone-geometry dependency; Phase 5, not the model, owns zone intersection. |

`pyproject.toml` permits broader compatible ranges than this snapshot. Phase 4
evidence must use an exact lock/environment identity. P4-008 may not resolve a
new dependency merely because a broad declaration allows it.

### 4.4 Local weight observation

Read-only inspection on 2026-09-02 found:

| Fact | Observed value |
|---|---|
| Configured path | `data/models/yolo11s.pt` |
| File state | Present locally and ignored by Git |
| Byte size | 19,313,732 |
| Current local SHA-256 | `85a76fe86dd8afe384648546b56a7a78580c7cb7b404fc595f97969322d502d5` |
| Phase 4 admission | `UNADMITTED` |

The digest identifies the bytes observed locally; it does not establish their
source, expected identity, model generation, architecture, configuration or
approval. P4-001 did not load the file. P4-009 must propose and admit an exact
base artifact under `G4-INPUT`; it may not inherit this file by path or name.

## 5. Test and evidence boundary

| Boundary | Current coverage | What it does not prove |
|---|---|---|
| `tests/test_config.py` | Configuration validation, class-filter behavior and tracker reset use mocked Ultralytics objects. | Actual model identity, tracker selection, tracking quality or warehouse accuracy. |
| Phase 0 agent unit tests | Most tests replace `YoloTracker`, keeping model weights untouched. | Real inference or tracker quality. |
| Phase 0 `integration` tests | Locally load the configured weights and sample clips to exercise recorded-video composition. | Exact source admission, blind evaluation, warehouse task quality or release reproducibility. |
| Phase 2 live-execution tests | Use fake tracker/source/evaluator seams to verify reset, recovery, coverage and evidence behavior. | Real YOLO/tracker accuracy. |
| Controlled Phase 2 lab exercise | Demonstrated one-person live detection, tracking, zone duration and evidence flow. | Fixed-camera, multi-object, new warehouse-class, shift-length, model-accuracy or capacity qualification. |
| Phase 3 evaluation protocol | Defines the required future evidence and honest outcomes. | No Phase 4 evaluation implementation or result exists yet. |

`scripts/smoke_test.py` can automatically download a model alias when its local
file is absent. It is a legacy manual environment script and is prohibited in
Phase 4 execution. P4-008 must provide a non-downloading smoke boundary, and
P4-009 must admit the exact base artifact before any real-model smoke run.

## 6. Repository artifact boundary

The current `.gitignore` protects:

- `data/models/*` except its tracked skeleton;
- `data/clips/*` and `data/events/*` except their tracked skeletons;
- Phase 1/2 local runtime state and local databases;
- global `*.pt` and `*.onnx` files; and
- generated `build/`, test, virtual-environment and frontend output.

P4-004 adds an explicit `data/modeling/` ignore rule and a fixed, validated
owner-only workspace. Initialization and both repository/generated-artifact
security scans fail unless Git confirms that the complete boundary is ignored
and contains no tracked path. The intake implementation permits only an exact
P4-003 source-asset manifest and local source under its `incoming/` directory;
no Phase 4 code may use a filename or the older global extension ignores as
input authority.

## 7. Stable Phase 4 decisions and owners

These entries freeze the decision process and authority. An `OPEN_GATE` is not
permission to choose silently; its owning ticket must present the required
evidence and stop at the named gate.

### D4-001 — Entry and execution policy

**Status:** `INHERITED_DECISION`

Execute one founder-authorized ticket at a time. Perform targeted verification
and a separate scope/regression review before presenting it. Commit only after
founder approval of the reviewed work; push only after separate explicit
authorization. No ticket inherits external-action authority from a previous
ticket.

### D4-002 — Exact YOLO generation, runtime and base artifact

**Status:** `VERIFIED_CURRENT`; founder-approved 2026-09-07 under `G4-INPUT`

The selected primary training base is Ultralytics YOLO26s release `v8.4.0`,
official artifact `yolo26s.pt`, 20,422,725 bytes, SHA-256
`646f8bc3fe0a656803d95c294f7852321748cb29d13466a1af8862e2db384a1b`,
from the immutable release URL
`https://github.com/ultralytics/assets/releases/download/v8.4.0/yolo26s.pt`.
Its only declared source-asset purpose is `BASE_MODEL`. The exact runtime lock
for P4-009 is the repository's Ultralytics 8.4.114/PyTorch 2.13.0 environment.

The existing local YOLO11s bytes remain the proven Phase 2 comparison and
rollback baseline. They are not the Phase 4 primary base and do not become
admitted merely because their digest matches an upstream artifact. YOLO26m is
only a later conditional capacity comparison under `G4-MEDIUM`.

### D4-003 — Canonical ontology and result contract

**Status:** `VERIFIED_CURRENT`; founder-approved 2026-09-02

P4-002 defines the framework-neutral contract for T4-01 through T4-06,
explicit unsupported/not-observable outcomes and the boundary between model
observation and Phase 5 rule facts. Its exact approved-preset input map preserves
the approved ten without implementing them. See
[`PHASE_04_MODEL_RESULT_CONTRACT.md`](PHASE_04_MODEL_RESULT_CONTRACT.md).

### D4-004 — Dataset inputs and declared purposes

**Status:** `VERIFIED_CURRENT`; amended by founder-approved P4-009A on
2026-09-10

P4-009 and the P4-009A substitution establish these current inputs in the
protected external workspace:

| Input | Exact admitted identity | Safe admission facts | Declared current role |
|---|---|---|---|
| YOLO26s | Ultralytics `v8.4.0`; 20,422,725 bytes; SHA-256 `646f8bc3fe0a656803d95c294f7852321748cb29d13466a1af8862e2db384a1b`; source manifest `21c7184997a189207c35df8f7546cf455c5752bb0a8ac5118bf785aaec944e30` | Opaque owner-only base artifact; never deserialized by intake | Runtime smoke and later bounded training base |
| LOCO images | v1; 769,055,500 archive bytes; SHA-256 `f3629d989071b824edc63e000f45ccc5826cfbb201a338f16ed87ab3e10bcdcf`; source manifest `3becf1e563fbd4c75eeae9c8ba7073f8001fa6c23d86841355889c48befb14ca` | 5,593 JPEG members; 770,288,692 extracted bytes; inventory `80133ae58c402139604a3438fa787192a9b7d09a50448293ad01481ad61940dc` | Forklift, pallet, pallet-truck and load-carrier training/validation/development-test characterization |
| LOCO annotations | v1 at commit `b460ab8c37f09162f0613c7546948c496e1b1628`; 103,523,578 bytes; SHA-256 `5a794d2e61f308150039e3e1953bc57e8fad208bb3e2b9117245230ec1c22054`; source manifest `685e304fc772eac9112db464ebc58b7f5b5ebcc7d945b64232a07962adce3815` | Opaque bounded JSON source; 5,097 image records and 151,428 annotations are parsed only by the source adapter | Exact annotations for the admitted LOCO images |
| Construction-PPE | Ultralytics dataset version 1.0.0 official archive; 178,415,813 archive bytes; SHA-256 `bef8dcb599aa4e9d9f5e602cb6fa7143d3c84d7f6a0ff40463d7f2a4c2632ccc`; source manifest `75ddb8844b433111de49695ceeea43a6ac07605ffbe5ab48dc044677b1e1ded4` | 2,844 files; 179,301,803 extracted bytes; inventory `6173036c77c7650a5a35b6cea880527a5e764c2d2992f7b4ce28c739d9012737`; 1,416 images, 1,416 matching labels and 10 additional unmatched training-label files | PPE/person training, validation and development-test characterization |
| Addverb Warehouse | Roboflow dataset version 1 YOLO26 export; 902,586,057 archive bytes; SHA-256 `f7bed14c48a8dc30f2ae3c9ca7f0e5b83fd498da3c334ae48674a4c3c3b8e901`; source manifest `899bad6aac4fe81a19ad46473a335d74cb92b62ff3f214e26f64b762f11e33cb` | 42,787 unique members after collapsing three byte-identical YAML paths; 892,130,276 extracted bytes; 21,392 image/label pairs; inventory `cd4efbe4a10e912719506e706f245290f73c6f2ab83290ec852cacab45948451` | Broad warehouse-object training/validation characterization |

The five current admitted inputs total 1,974,003,673 source bytes. Every completed
source was hashed before extraction or use. Construction-PPE annotation
coverage remains `UNKNOWN`; P4-010A/P4-010B own adapter validation and objective
source-wide facts, P4-011A owns dependency grouping, P4-012A owns the frozen
sample selection, P4-012C owns source/class use policy, and P4-012D owns the
candidate and exclusion manifests. None of these inputs is blind-final
evidence.

The external APFS workspace remains owner-only with ownership enforcement. On
2026-09-08 the founder separately authorized deletion of the five redundant
incoming copies and two rejected quarantine attempts after P4-009 verification.
All five canonical admitted inputs passed complete post-cleanup rehash and
inventory verification. After P4-009A the volume had about 228 GiB free with
4.4 GiB used by the protected modeling workspace; admitted source blobs,
extracted payloads, manifests and historical reports remain.

LOCO's publisher image ZIP marks all 5,593 JPEG members as mode `0755`. The
default archive policy quarantined it before extraction. P4-009 permits an
explicit, manifest-bound exception only for signature-validated image members;
intake rewrites every extracted image as owner-only mode `0600` and continues
to reject executable permission metadata on text or any other content. The
admitted COCO document contains 5,097 image records and 151,428 annotations;
the 496-image archive difference remains visible for source-adapter
characterization and cannot be silently treated as labeled training data.

Construction-PPE required no executable-bit, filename or duplicate-path
normalization. Its archive has ten publisher-supplied training label files with
no matching image. Admission preserves those bytes without treating them as
usable records. P4-010A classified them as
`UNREFERENCED_LABEL_NO_MEDIA` and excluded them from training samples.
Addverb's separate default-off rule still collapses only byte-identical duplicate archive paths.
Neither path permits scripts, executable content or silent annotation rewriting.

### D4-005 — Blind-final and temporal evidence

**Status:** `OPEN_GATE`

P4-010B measures objective corpus facts, P4-011A establishes evidence-backed
dependency groups, P4-012C freezes source/class policy, and P4-012D produces
source-aware candidate and gap manifests. P4-013 then proves adequate
independent temporal/tracking and
blind-final coverage or records
`INSUFFICIENT_EVIDENCE`. Any additional acquisition requires
`G4-FINAL-DATA`; prior phone footage and training sources cannot silently become
the final test.

### D4-006 — Numeric tolerances and experiment boundary

**Status:** `APPROVED_CURRENT`; founder-approved 2026-09-14 under `G4-GATES`

P4-014 owns task-specific tolerances, denominators, confidence methods,
critical slices, seed/run matrix and resource ceiling after data
characterization. It now has a digest-bound, non-authorizing proposal. The
protected 18,698-byte packet has SHA-256
`5961711f49f468dacbc718cfec60dfe0f59d7355cfce0295899d5802e7eaa30d`
and runner identity
`405c2eba689b20d450ad21b52aefb2ea5278b44b76b4d3277b1c79456629a8bb`.
Its rationale is maintained in
[`PHASE_04_GATE_PACKET.md`](PHASE_04_GATE_PACKET.md).

The founder approved the exact proposal above through `G4-GATES` on
2026-09-14. The canonical packet remains immutable in its non-authorizing
`PROPOSED` state; the approval is this external digest-bound decision rather
than a mutation of the approved bytes. It grants no acquisition, training,
tracking, blind access, paid compute, promotion, or deployment authority, and
P4-015 still cannot execute until P4-014A supplies its required evidence. The
packet also records that P4-014A
target-complete development-evaluation qualification and P4-014B partial-label
adapter qualification must precede P4-016. It also records that the exact
candidate-bound result adapter—including PPE person-item association and
visibility/abstention behavior—must pass P4-016A before P4-017. Raw YOLO boxes
alone do not satisfy the product result contract. No mAP, AP50, current
confidence floor, or point estimate alone is a product gate.

P4-014C now owns temporal-evidence qualification before P4-019, and P4-014D
owns independent blind-final custody before P4-021. Each acquisition or
designation remains blocked on its own exact `G4-FINAL-DATA` approval.

### D4-007 — Tracker implementation and configuration

**Status:** `OPEN_GATE`

P4-019 must select, explicitly pin and evaluate the tracker against the final
selected detector and temporal evidence. Re-identification is prohibited and
track IDs remain session-local. Until then, code/comments may refer only to
generic process-local tracking, and current default behavior is diagnostic.

### D4-008 — Small acceptance and conditional Medium

**Status:** `INHERITED_DECISION` with a `CONDITIONAL` branch

P4-017 evaluates Small first. P4-018 may evaluate Medium only when evidence
isolates a model-capacity limitation and the founder grants `G4-MEDIUM`. Data,
label, ontology, split, threshold, tracker or implementation defects cannot be
bypassed by selecting a larger model.

### D4-009 — Export/runtime target

**Status:** `OPEN_GATE`

P4-020 selects the minimum Phase 5 recorded-video runtime representation after
the detector and tracker are frozen, then proves native/export equivalence. It
does not establish Linux/CUDA, server or multi-camera capacity.

### D4-010 — Model-package promotion

**Status:** `OPEN_GATE`

P4-022 may promote exactly one digest-bound model package only after the
one-access P4-021 blind evaluation passes and the founder grants `G4-PROMOTE`.
Promotion is metadata/release authority, not deployment authority.

### D4-011 — Phase closeout and Phase 5 handoff

**Status:** `OPEN_GATE`

P4-023 performs the independent full-interval review. `G4-CLOSE` may be granted
only when every required task has an honest terminal outcome, no Critical/High
finding remains and the exact release evidence is reproducible. Closeout
authorizes Phase 5 detailed planning only, not implementation or deployment.

### D4-012 — Immutable model-manifest and runtime-admission contract

**Status:** `VERIFIED_CURRENT`; complete and founder-approved 2026-09-02

P4-003 defines canonical source, conversion, dataset, split, run, artifact,
tracker, export and release manifests plus a closed-graph validator. Generic
base weights carry no warehouse qualification. A release must bind clean,
successful training/evaluation/export lineage, compatible preset tasks and an
exact promoted rollback. The runtime-admission seam rejects bytes or a declared
pipeline that differ from the promoted release. See
[`PHASE_04_MODEL_MANIFESTS.md`](PHASE_04_MODEL_MANIFESTS.md).

This local contract evidence does not close C3-002 by itself. P4-015 must
exercise actual admitted bytes and P4-022 must bind the real promoted release.

### D4-013 — Local-only model-input admission boundary

**Status:** `VERIFIED_CURRENT`

P4-004 fixes `data/modeling/` as the ignored, owner-only workspace and requires
every future input to bind a valid P4-003 source-asset manifest before
content-addressed admission. The implementation performs stable streaming
hashing, exact size/digest comparison, bounded ZIP preflight and extraction,
portable path/type checks, disk-reserve enforcement, deterministic inventory
identity, bounded tamper reverification and profile-separated idempotent
quarantine. Its repository and
generated-artifact scan integration verifies the Git boundary without copying
private input contents. See
[`PHASE_04_MODEL_INPUT_ADMISSION.md`](PHASE_04_MODEL_INPUT_ADMISSION.md).

This is file-integrity and archive-safety evidence only. It does not acquire,
load, normalize, train or evaluate a real input, and it does not authorize
P4-009's `G4-INPUT` action.

### D4-014 — Three-stage exact-data characterization boundary

**Status:** `HISTORICAL_SUPERSEDED`; these results remain valid only for the
retired Addverb/LOCO/SH17 source set

The former combined P4-010 scope is separated so objective measurements cannot
be confused with inferred dependencies or sampled visual judgments:

1. P4-010 measures deterministic complete-corpus and annotation facts only.
2. P4-011 analyzes exact duplicates, evidence-backed source groups and bounded
   similarity candidates without inventing timing, camera or sequence facts.
3. P4-012 performs a predeclared stratified visual audit, resolves only
   supported semantic mappings and publishes the model-task gap matrix with
   residual uncertainty.

Each ticket receives its own implementation review and commit. P4-012 cannot
claim exhaustive label correctness from a sample, and P4-013 cannot close
blind-final or temporal gaps until all three characterization records agree.

P4-009A changed the current admitted source set after these runs completed.
The following facts are retained as an audit record and must not be cited as
current Construction-PPE characterization.

P4-010 was founder-authorized and executed locally on 2026-09-08. Two complete
deny-network scans produced identical safe-report and protected-detail bytes.
The result preserves 496 LOCO media files absent from the annotation document,
two SH17 source boxes rejected by the strict adapter, LOCO unsupported fields,
exact byte duplicates and publisher grouping/split facts without deciding their
semantics. It was accepted and committed as `cc3e928`. See
[`PHASE_04_DATA_CHARACTERIZATION.md`](../research/PHASE_04_DATA_CHARACTERIZATION.md).

P4-011 was founder-authorized and executed locally on 2026-09-09. Two unchanged
complete deny-network scans produced identical safe-report and protected-detail
bytes across all 35,084 images. The result binds 5,784 whole split components,
exposes 510 components crossing publisher partitions and keeps all 396,040
perceptual pairs as protected ambiguous P4-012 candidates. It explicitly leaves
camera, capture-time, facility, physical-scene and temporal-sequence identities
unknown. It was accepted and committed as `b050f0f`.

### D4-015 — SH17 retirement and Construction-PPE substitution

**Status:** `VERIFIED_CURRENT`; founder-approved and executed 2026-09-10

The founder retired SH17 after the initial semantic-review work showed that its
domain noise did not justify further review or training effort for the current
warehouse model. This is a project source-selection decision, not a claim that
every SH17 image or annotation is defective.

P4-009A deleted only the exact SH17 content-addressed admitted directory
`4747f51cac891a59a55c354a7b0f3c3addb4478ab214e74c16f26a6a205abf73`,
reclaiming about 26 GiB. The 11 selected SH17 images and their 11 rendered
review copies were also removed from the superseded Batch 1 display material.
The non-media P4-010, P4-011 and P4-012 JSON reports and ledgers remain
owner-only historical evidence, are explicitly superseded and cannot support
current training, evaluation or release claims.

Construction-PPE v1 replaces SH17 in the current technical stack. The official
archive was downloaded separately, verified at SHA-256
`bef8dcb599aa4e9d9f5e602cb6fa7143d3c84d7f6a0ff40463d7f2a4c2632ccc`,
safely admitted and completely reverified before its redundant incoming copy
was removed. No training or semantic qualification occurred. The catch-up
sequence is P4-010A, P4-010B, P4-011A, P4-012A, the P4-012B calibration, and
P4-012C/P4-012D; later Phase 4 work depends on that current evidence.

SFCHD is not a planned dependency or promised later input. It may be evaluated
in the future only if measured evidence shows a remaining PPE coverage gap; the
current roadmap does not assume that it will be needed.

### D4-016 — Strict Construction-PPE adapter and bounded YOLO edge drift

**Status:** `VERIFIED_CURRENT`; complete as `a3af20a`

P4-010A binds its source-specific adapter to the exact admitted
Construction-PPE v1 archive. The adapter treats `data.yaml` only as bounded
metadata: it validates the exact split declarations and 11 literal class names
but never follows its download value or uses it as executable trainer input.
Every declared image is signature- and dimension-checked, every media-backed
label row is parsed, every archive entry is accounted for and coverage remains
`UNKNOWN` until later semantic review.

Two complete validations produced the same safe report digest
`79f525ae13334f5d260e527a1d919f2c9c0c0b8a1962f0c8dc2acc572d3bf9b1`:
1,416 media-backed samples contain 11,521 source boxes, while ten unmatched
training labels contain 93 boxes and remain isolated as
`UNREFERENCED_LABEL_NO_MEDIA`. They cannot become training records.

The scan identified 113 boxes whose independently six-decimal-rounded YOLO
center and size reconstruct by at most `5.000001e-7` outside a normalized frame
edge. Source values remain immutable. Canonical pixel conversion may snap only
that bounded representation drift to the edge; any larger overflow fails
closed. This tolerance is below 0.017 pixel at the maximum supported
32,768-pixel dimension and does not establish semantic correctness or model
fitness.

The final local verification passed 77 focused tests, all 336 Phase 4 tests and
all 1,414 runnable repository tests, with 172 environment-dependent integration
tests skipped as designed. Ruff and strict Linux/macOS Mypy checks passed.

### D4-017 — Deterministic replacement-source characterization

**Status:** `VERIFIED_CURRENT`; complete as `3e33fda`

P4-010B replaces only the objective corpus-fact layer for the current
Addverb/LOCO/Construction-PPE source set. Two complete network-denied scans
reverified every source before and after measurement and produced identical
safe-report SHA-256
`16df78c8cadf9bd5502375c632f342ae50fc8e39f278b161969cb819a262a107`
and protected-detail SHA-256
`ad802e610f0d91ef8cdb530ad8e7077771862cc45d7dc256d4017a78d9186620`.
The immutable Addverb/LOCO/SH17 artifacts remain readable historical evidence.

The current source set contains 28,401 images and 213,585 media-backed
annotations. Construction-PPE contributes 1,416 image-backed records with
11,521 annotations; its ten label-only files and 93 rows remain in a separate
`UNREFERENCED_LABEL_NO_MEDIA` denominator. LOCO's 496 unreferenced images also
remain separately visible and unqualified. Neither population may silently
become a training sample or a proven negative.

This result approves no label mapping and makes no claim about annotation
correctness, semantic fitness, dependencies, split safety, negative-example
fitness, model accuracy or production readiness. P4-011A separately owns the
current dependency evidence, while P4-012C/P4-012D own current source-aware
curation policy and candidate manifests.

### D4-018 — Replacement-source dependency and split-risk evidence

**Status:** `ACCEPTED_CURRENT`; complete as `c237070` on 2026-09-11

P4-011A binds only the exact P4-010B report/detail and the current
Addverb/LOCO/Construction-PPE inputs. Two complete network-denied runs returned
identical safe report SHA-256
`cdf6d315a4760091e5aade9f7f8072f78e7b2dd91406238af81c320e7a7dca30`
and protected-detail SHA-256
`8e36c734fc7dcb17900bf7e29c76b6dc33446b398e8fd54c7264f2e2de9dd7b9`.
The runner identity is
`9f514cd7f435345e9964950c31d60f6e81064cac43d38d09953aa4d7a8b6335b`
and the frozen dependency policy is
`c6228b588c0a1df27c785a4297a0ff85beee5ef3f2ee2605b47fd4588337a671`.

All 28,401 current images were reread. Exact/source-provided evidence creates
6,278 whole split components, including 3,589 non-singletons and 305 components
crossing publisher partitions within one source; none crosses a source dataset.
Construction-PPE's 1,416 filename stems are unique and context-only. Its ten
label-only records contain no media and are excluded from dependency analysis.

The bounded perceptual index retains 396,249 ambiguous pairs across 51,061
component pairs and makes no duplicate judgment from similarity alone. It found
zero cross-source candidate pairs under this descriptor, which is not proof of
source independence. Camera, capture-time, facility, physical-scene and
temporal-sequence identity all remain unknown. P4-012C/P4-012D must preserve
these unknowns when policy and candidate manifests are produced.

### D4-019 — Replacement semantic-audit selection contract

**Status:** `CALIBRATION_ONLY`

P4-012A binds its plan exclusively to the exact P4-010B and P4-011A
report/detail identities. Its deterministic policy combines source, literal
label, object-area, object-count, publisher partition, dependency-risk and
known-anomaly coverage with bounded cluster-aware candidate-pair sampling.
Pair endpoints stay in the same review batch. The plan includes ten
exact-duplicate controls and predeclares a ten-percent blind independent
rereview without assigning judgments in advance.

Two unchanged network-denied runs produced safe report SHA-256
`45e9f88566430cda7261549db6d8713b13b140a8414d25dcd6da37bcfcee0375`
and protected-plan SHA-256
`d5a18cc35c3b6e9dede699cb7315b6d2301f53fd8d522dd6766e56318f1ae02b`.
The plan selects 1,094 of 28,401 eligible images: Addverb 784,
Construction-PPE 232 and LOCO 78. It creates 22 resumable batches, covers all
288 ambiguous similarity clusters through 438 candidate-pair reviews and
requires at least 110 blind re-reviews. The final batch has 44 images; the
other 21 have 50.

Construction-PPE selection covers all 11 literal source classes and the known
frame-edge quantization anomaly. Its ten media-less label records and 93
annotations are recorded separately as `INSUFFICIENT_EVIDENCE_NO_MEDIA`; they
cannot enter a visual audit or become training records. P4-012A displays no
image and makes no semantic mapping, annotation-correctness, negative-fitness,
training-readiness or model-performance claim.

P4-012B Batch 1 showed that the rubric collapsed domain fit, annotation
completeness, and training eligibility into one outcome. The remaining manual
batches are stopped. The detailed Batch 1 ledger and founder comparison are not
digest-bound in current repository evidence, so their individual judgments are
not replayable. Only the approved method-retirement decision is retained; it
cannot certify the corpus or authorize training.

### D4-020 — Source-aware curation replaces repeated manual batch review

**Status:** `CURRENT_DECISION`

P4-012C must freeze separate source/domain, per-class completeness, sample-use,
exclusion, and uncertainty decisions. P4-012D must apply them deterministically
to all admitted records while preserving grouping and split constraints. A
model-assisted check may flag a record and propose exclusion only with a
visible policy reason; it cannot certify a record or rewrite publisher
annotations. The first training experiment remains one unified YOLO26s
baseline; a person-crop PPE specialist is conditional on measured failure of
that baseline's approved PPE or association gates.

### D4-021 — Unknown coverage permits positive-only evidence, not negatives

**Status:** `VERIFIED_CURRENT`

P4-012C binds a canonical source-aware policy at the SHA-256 recorded in
[`PHASE_04_SOURCE_AWARE_CURATION.md`](PHASE_04_SOURCE_AWARE_CURATION.md).

All current source and per-class completeness remains `UNKNOWN`. Approved
publisher boxes may become positive-only candidates, but missing boxes never
become negative labels. Unreferenced/no-media records are excluded and
adapter-rejected records are quarantined.

The policy assigns every current literal label a positive, contextual,
out-of-scope or blocking-gap disposition. Powered pallet-truck mapping and
hearing-protection evidence remain blocked. Direct ordinary YOLO training is
prohibited until a later adapter suppresses every zero-valued anchor/class
loss term on unknown-coverage samples—including other classes at foreground
anchors—and the P4-013/P4-014 gates disposition sufficient separately
qualified negative supervision. Model assistance may flag or propose
policy-reasoned exclusion, but cannot certify records or rewrite annotations.
The complete boundary is maintained in
[`PHASE_04_SOURCE_AWARE_CURATION.md`](PHASE_04_SOURCE_AWARE_CURATION.md).

### D4-022 — Current inputs do not close final, temporal, or negative gaps

**Status:** `VERIFIED_CURRENT`; disposition `INSUFFICIENT_EVIDENCE`

P4-013 replayed the exact P4-010B, P4-011A, and P4-012D protected evidence in a
deny-network, source-bound runner. The current owner-only aggregate report is
6,523 bytes at SHA-256
`7a6c3a9495a34dacfc14e9db6fd87a01908235733f8915d00bde2fc98012e599`;
its runner binding is
`6e0c4de971c00a7454d86eab03b0f82e83eba4000e12ef5746ebab6b37df4644`.

None of the 553 publisher test-partition records is an independent blind-final
record. Existing publisher filename/path groupings are context only and do not
supply continuous fixed-camera sequences, timing, or track truth. All 28,411
curation records retain unknown annotation completeness and prohibited
negative supervision. Qualified final records, temporal sequences, and hard
negative records therefore remain zero.

[`../research/PHASE_04_FINAL_DATA_DISPOSITION.md`](../research/PHASE_04_FINAL_DATA_DISPOSITION.md)
defines the minimum later evidence and atomic one-access custody boundary.
`G4-FINAL-DATA` remains required for any new input; P4-013 authorizes no
acquisition, blind access, tracker qualification, or training. P4-014 may only
propose the numeric gates and experiment matrix against this explicit gap.

### D4-023 — Build a development V1 from the current admitted data

**Status:** `CURRENT_DECISION`; development-only

On 2026-09-16 the founder declined additional data acquisition for the first
working model and selected a best-effort development V1 from the already
admitted Addverb Warehouse, LOCO, and Construction-PPE inputs. This changes the
near-term development sequence, not the approved release standard.

For this development run only, a source may contribute zero-target loss for
the canonical classes that the current P4-012C policy explicitly maps from
that source. Missing classes owned by a different source remain masked. This
is an explicit engineering assumption about publisher consistency; it does
not change any source's `UNKNOWN` annotation-completeness status and does not
become qualified hard-negative or evaluation evidence.

The assumption must be digest-bound to the exact current curation policy,
carried per sample, and enforced by the P4-014B loss adapter. Sample-composing
augmentations remain prohibited. The resulting baseline, training runs,
weights, and measurements must be marked development/diagnostic and may not
authorize deployment, promotion, production claims, warehouse accuracy claims,
or satisfaction of P4-014's frozen evidence gates.

No additional data is required for this development lane. `G4-TRAIN` is still
required before training. P4-014A/P4-014C/P4-014D and the strict P4-015–P4-023
qualification path are deferred, not cancelled; they remain mandatory before
any model-package promotion.

### D4-024 — Temporary AWS training compute

**Status:** `OPEN_GATE`

The local-first P4-016 estimate justifies preparing a separate Linux/CUDA
execution path for one temporary SageMaker `ml.g5.2xlarge` in `us-east-1`.
Preparation is governed by
[`PHASE_04_AWS_TRAINING_COMPUTE.md`](PHASE_04_AWS_TRAINING_COMPUTE.md).
The existing Mac/MPS action remains exact and supported; the cloud path may not
silently reinterpret it.

The proposal prefers one on-demand compatibility smoke followed by sequential
Managed Spot candidate attempts after checkpoint restoration is qualified. It
does not authorize infrastructure, an image/data upload, training, spend,
fallback, promotion or deployment. Temporary infrastructure, staging and spend
remain blocked on an exact `G4-COMPUTE` packet; job submission additionally
requires the separate `G4-TRAIN` approval to be current.

The approved P4-014 gate packet records a two-worker candidate ceiling, while
the bounded Mac smoke later proved that its effective worker count must be
zero. The Mac action retains zero; the proposed CUDA candidate path may use two
only after its separate worker/ordering qualification. Neither profile may
silently alter the shared batch size, seed, membership or partial-label
semantics.

## 8. Open inherited and entry findings

| Finding | Severity/status | Current impact | Owner and closure |
|---|---|---|---|
| C3-001 — tracker is not explicitly pinned while ByteTrack names/comments conflict with the installed Ultralytics default | High / open | Tracker-specific claims and release evidence are prohibited; dependency changes could alter behavior. | P4-019 selects, pins and tests the tracker; Phase 5 consumes only that explicit contract. |
| C3-002 — opaque model/pipeline names are not bound to the weight bytes actually loaded | High / open; synthetic seam implemented in P4-003 | Current legacy loading/event provenance still cannot support a model-artifact release claim. | P4-015 exercises admission with admitted bytes; P4-022 closes the real release path. |
| F4-001-01 — planned `data/modeling/` storage was not explicitly ignored or validated | Resolved in P4-004 | The protected external-workspace path is supported without weakening the Git boundary. | Retain regression coverage in the input-admission tests. |
| F4-001-02 — legacy `scripts/smoke_test.py` can auto-download by mutable model alias | Medium / open | The script cannot be used by Phase 4 because it bypasses exact-input authorization and network-denial rules. | P4-008 creates a non-downloading harness; P4-009 performs separately approved admission. |

These are not P4-001 runtime regressions. P4-001 exposes them and assigns
closure rather than broadening this documentation ticket into code or artifact
changes.

## 9. Stop conditions

The active ticket stops and reports a blocker when:

- a model or dataset source/version/digest/purpose is not exactly authorized;
- a command could auto-download, contact an external service or emit telemetry;
- media, weights, predictions, checkpoints or protected manifests could enter
  Git or an unapproved cloud service;
- a mutable name/path/default is being treated as artifact or tracker identity;
- blind-final labels/media become visible to the training or tuning path;
- a data/split defect is being reframed as a model-capacity problem;
- numeric gates or experiment scope would change after final-test access;
- a result requires an unsupported, identity, compliance, safety-effectiveness,
  production, capacity or real-site claim;
- paid compute, deployment, camera use, customer data or hardware is required;
  or
- a ticket needs authority belonging to a later gate.

The permitted response is to preserve the evidence, mark the affected result
`FAIL` or `INSUFFICIENT_EVIDENCE` where applicable, and request the exact owner
decision. Silent fallback is not permitted.

## 10. Verification history

Ticket-level review transcripts and test counts are retained in Git history and
the owning test suites. They are intentionally not duplicated in this active
decision register. Current progress is recorded in
[`../STATUS.md`](../STATUS.md).
