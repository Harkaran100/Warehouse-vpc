# Phase 4 Model Development Decision Register

**Parent plan:**
[`../build/PHASE_04_WAREHOUSE_MODEL_DEVELOPMENT.md`](../build/PHASE_04_WAREHOUSE_MODEL_DEVELOPMENT.md)

**Execution backlog:**
[`../build/PHASE_04_EXECUTION_TICKETS.md`](../build/PHASE_04_EXECUTION_TICKETS.md)

**Phase 3 closeout:**
[`../audits/PHASE_03_CLOSEOUT_REPORT.md`](../audits/PHASE_03_CLOSEOUT_REPORT.md)

**Version:** 0.11

**Date:** 2026-09-11

**Status:** P4-001–P4-011 and P4-009A committed; P4-010A is complete as
`a3af20a`, P4-010B as `3e33fda` and P4-011A as `c237070`; P4-012A is
implemented and reproduced locally pending founder acceptance/commit; the old
P4-010–P4-012 evidence remains historical and later semantic review remains
gated

**Execution baseline:** `9d21e0a` (`docs: plan Phase 4 model development`)

## 1. Purpose and authority

This register establishes the factual entry boundary, decision owners,
authorization gates and stop conditions for Phase 4. It prevents a current
filename, library default, successful demo or opaque configuration reference
from being treated as an approved model artifact or model-quality result.

The founder approved the Phase 4 plan and backlog on 2026-09-02 and separately
authorized P4-001. P4-002 and P4-003 were separately authorized and completed
on 2026-09-02. P4-004 was separately authorized, completed and pushed as
`9939d76`. P4-005 was separately authorized and completed as `8fe3e2a`;
P4-006 was completed as `b9db620` after its connected grouping and
split-isolation review.
Those authorizations did not extend to P4-009 until the founder granted
`G4-INPUT` on 2026-09-07 for the exact inputs and storage boundary recorded
below. The gate does not authorize P4-010+, release training, paid compute,
deployment, camera use, customer data, hardware, push or a model-performance
claim. P4-007 was completed as `81cc63b`; P4-008 was completed as `8b27a1c`.

One ticket receives one focused commit only after its implementation and review
are presented for founder approval. No Phase 4 commit is pushed without
separate explicit approval.

## 2. Status vocabulary

| Status | Meaning |
|---|---|
| `VERIFIED_CURRENT` | Direct repository code/configuration and test evidence supports this current implementation fact. |
| `QUALIFIED_CURRENT` | Demonstrated only within a named earlier exercise and its limitations. |
| `INHERITED_DECISION` | Founder-approved Phase 3 or roadmap direction that Phase 4 must preserve. |
| `OPEN_GATE` | A later named ticket must present evidence and receive the named approval before acting. |
| `CONDITIONAL` | The work occurs only if a predeclared evidence condition and approval are both satisfied. |
| `UNADMITTED` | A local or proposed input has not passed exact-source, digest and purpose admission. |
| `PROHIBITED` | The action or claim is outside the approved boundary. |

`VERIFIED_CURRENT` is implementation evidence, not warehouse-model accuracy or
release evidence. `UNADMITTED` remains untrusted even when a local digest is
known.

## 3. Entry authorization record

| Boundary | Current authority | Consequence |
|---|---|---|
| Phase 4 plan and backlog | Founder-approved 2026-09-02 in `9d21e0a` | P4 tickets may be authorized individually; planning approval alone performs no implementation. |
| P4-001 | Authorized 2026-09-02 | Read-only inventory, entry controls, decision owners and documentation only. |
| P4-002 | Complete and pushed as `13bde66` | Framework-neutral contracts, synthetic fixtures and tests only. |
| P4-003 | Complete and pushed as `2387d15` | Immutable manifest contracts and synthetic tests only. |
| P4-004 | Complete and pushed as `9939d76` on 2026-09-03 | Ignored local workspace, intake code and synthetic/adversarial tests only; no external input. |
| P4-005 | Complete and pushed as `8fe3e2a` | Canonical annotation conversion, deterministic YOLO view and synthetic tests only; no source-specific adapter or external input. |
| P4-006 | Complete and pushed as `b9db620` | Connected grouping, duplicate quarantine, deterministic split isolation and synthetic tests only; no real input or blind data. |
| P4-007 | Complete and pushed as `81cc63b`; independent review clean | Offline evaluation/report code and synthetic predictions only. |
| P4-008 | Complete and pushed as `8b27a1c`; final independent rereview clean after remediation | Generated fixtures and trainer doubles only; no model framework, real artifact, data, network or training. |
| `G4-INPUT` and P4-009 | Founder-granted 2026-09-07; complete as `b6e51e5` | Historical intake of YOLO26s v8.4.0, LOCO v1 annotated data, SH17 v1 and Addverb Warehouse v1; the SH17 portion was superseded by P4-009A. |
| P4-009A | Founder-authorized 2026-09-10; complete and committed | Retired and deleted the exact SH17 admitted payload, safely admitted Construction-PPE v1, removed its redundant incoming copy and left the prior derived reports as historical evidence. |
| P4-010A | Founder-authorized 2026-09-10; complete as `a3af20a` on 2026-09-11 | Strictly validates the exact Construction-PPE layout, literal classes, images and YOLO rows; isolates unmatched labels; executes no publisher metadata and performs no characterization or training. |
| P4-010B | Founder-authorized; complete as `3e33fda` on 2026-09-11 | Deterministically characterizes the current Addverb/LOCO/Construction-PPE inputs without semantic, split, negative-example or model-quality claims. |
| P4-011A | Founder-authorized and accepted; complete 2026-09-11 | Recomputes exact, source-provided and ambiguous dependency evidence for all current media without inventing camera, scene, sequence or time identity. |
| P4-010 and P4-011 | Prior source-set results committed as `cc3e928` and `b050f0f` | Still truthful for the retired input set, but not current evidence for training or later gates; P4-010A/P4-010B/P4-011A provide the replacement technical evidence. |
| P4-012 Batch 1 | Historical result for the retired source set | The sealed Batch 1 ledger is retained for audit history but no longer advances current P4-012; a replacement plan and review are required. |
| `G4-FINAL-DATA`, `G4-GATES`, `G4-TRAIN`, `G4-COMPUTE`, `G4-MEDIUM`, `G4-PROMOTE`, `G4-CLOSE` | Not granted | Each remains a separate later evidence and founder-decision boundary. |
| Stage/commit P4-001 | Founder-authorized 2026-09-02 | Completed and pushed as `4bfd413`. |
| Stage/commit P4-002 | Founder-authorized 2026-09-02 | Completed and pushed as `13bde66`. |
| Stage/commit P4-003 | Founder-authorized 2026-09-02 | Completed and pushed as `2387d15`. |
| Stage/commit P4-004 | Founder-authorized 2026-09-03 | Completed and pushed as `9939d76`. |
| Stage/commit P4-005 | Founder-authorized 2026-09-04 | Completed and pushed as `8fe3e2a`. |
| Stage/commit P4-006 | Founder-authorized 2026-09-04 | Completed and pushed as `b9db620`. |
| Stage/commit P4-007 | Founder-authorized 2026-09-05 | Completed and pushed as `81cc63b`. |
| Stage/commit P4-008 | Founder-authorized | Completed and pushed as `8b27a1c`; P4-009 remained a separate commit. |
| Stage/commit P4-009 | Founder-authorized 2026-09-08 | Completed locally as `b6e51e5`; push remains separately gated. |
| Push | Not authorized | Local commits remain local until explicitly approved for push. |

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
sample selection, and P4-012B owns sampled semantic and label-quality
conclusions. None of these inputs is blind-final evidence.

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
dependency groups, and P4-012B performs the structured semantic audit and gap
matrix. P4-013 then proves adequate independent temporal/tracking and
blind-final coverage or records
`INSUFFICIENT_EVIDENCE`. Any additional acquisition requires
`G4-FINAL-DATA`; prior phone footage and training sources cannot silently become
the final test.

### D4-006 — Numeric tolerances and experiment boundary

**Status:** `OPEN_GATE`

P4-014 owns task-specific tolerances, denominators, confidence methods,
critical slices, seed/run matrix and resource ceiling after data
characterization. `G4-GATES` is required before the release baseline or blind
final access. No arbitrary accuracy percentage, mAP or current confidence floor
is a product gate.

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

**Status:** `VERIFIED_CURRENT` locally; founder acceptance pending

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
sequence is P4-010A, P4-010B, P4-011A, P4-012A and P4-012B; later Phase 4 work
remains blocked until that sequence produces current evidence.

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
current dependency evidence, P4-012A owns the current review plan and P4-012B
owns current visual judgments.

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
temporal-sequence identity all remain unknown. P4-012A must freeze a current
bounded review plan before P4-012B displays or judges replacement-source images.

### D4-019 — Replacement semantic-audit selection contract

**Status:** `VERIFIED_CURRENT` locally; founder acceptance and commit pending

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
training-readiness or model-performance claim. Those judgments remain gated to
P4-012B under the frozen rubric and expansion ceilings.

## 8. Open inherited and entry findings

| Finding | Severity/status | Current impact | Owner and closure |
|---|---|---|---|
| C3-001 — tracker is not explicitly pinned while ByteTrack names/comments conflict with the installed Ultralytics default | High / open | Tracker-specific claims and release evidence are prohibited; dependency changes could alter behavior. | P4-019 selects, pins and tests the tracker; Phase 5 consumes only that explicit contract. |
| C3-002 — opaque model/pipeline names are not bound to the weight bytes actually loaded | High / open; synthetic seam implemented in P4-003 | Current legacy loading/event provenance still cannot support a model-artifact release claim. | P4-015 exercises admission with admitted bytes; P4-022 closes the real release path. |
| F4-001-01 — planned `data/modeling/` storage was not explicitly ignored or validated | Medium / resolved locally in P4-004; founder acceptance pending | No remaining implementation gap in the local workspace boundary; real inputs remain separately unauthorized. | P4-004 adds and tests the ignored, permission-restricted intake/quarantine boundary; final acceptance is recorded after founder approval. |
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

## 10. P4-001 verification and review

### 10.1 Verification evidence

- `.venv/bin/python -m pytest -q tests/test_config.py
  tests/phase2/contracts/test_live_contract_core.py
  tests/phase2/edge/test_live_execution.py -m 'not integration'` passed **75**
  tests. The suite used mocks/fakes and did not load or download model weights.
- Direct installed-environment inspection confirmed Ultralytics 8.4.114 sets
  `tracker: tracktrack.yaml`, that file sets `tracker_type: tracktrack`, and
  `YoloTracker` supplies no `tracker=` override.
- Read-only filesystem inspection confirmed the configured local weight path,
  byte count, ignored state and current digest without loading the artifact.
- Local Markdown target validation checked all six affected documents with
  **zero missing targets**; `git diff --check` passed.
- The repository Gitleaks scan passed **3 scopes, 1,867 files and 20,309,852
  bytes**.
- The change set contains documentation only. No dependency, runtime source,
  test, configuration, ignored artifact, model, dataset, account, deployment,
  camera or hardware state changed.

### 10.2 Separate scope and regression review

The final review challenged every P4-001 acceptance item against the parent
ticket, Phase 3 handoff and repository evidence. It confirmed that the register
covers the current adapters, dependency lock, configured weight path,
model-pipeline reference, result types, test boundaries and ignored paths; all
ten named later decisions have stable owners/gates; C3-001 and C3-002 remain
explicitly open; and no filename/default/demo is treated as release evidence.

The review also synchronized stale “all implementation unauthorized” wording
after P4-001 authorization and retained two newly exposed Medium entry
findings: the not-yet-protected modeling workspace and the legacy
auto-downloading smoke script. Both are safely blocked and assigned to later
tickets rather than expanded into P4-001 code changes.

**Review disposition:** `CLEAN` for P4-001 scope. No new Critical or High defect
was introduced or left unowned. The inherited High findings remain intentional
release blockers for their named later tickets; they do not prevent this
entry-control ticket from completing.

## 11. P4-001 acceptance disposition

**Complete and founder-approved 2026-09-02.**

The ticket satisfies its inventory, decision-owner, authorization, stop,
evidence and review requirements. At that approval point, P4-002 and P4-003
remained unauthorized until the founder selected the next ticket. P4-002 was
subsequently completed and founder-approved. P4-003 was then separately
authorized, reviewed and founder-approved as `2387d15`. No current filename,
alias, library default or earlier demo is accepted as a verified Phase 4
artifact or model-quality claim.

## 12. P4-003 verification and review

### 12.1 Verification evidence

- The focused P4-003 suite passed **18** synthetic manifest, graph, rollback and
  runtime-admission tests; the combined Phase 4 contract suite passed **34**.
- The full non-integration Python regression suite passed **1,109** tests, with
  **172** intentional environment/integration skips and **3** integration tests
  deliberately deselected so this ticket did not load model weights.
- Ruff passed over `src`, `tests` and `scripts`. Strict Mypy passed **229**
  source files on both Linux and macOS targets after the Phase 4 modeling
  package and tests were added to the project gate.
- The web and infrastructure suites passed **56** JavaScript/TypeScript/browser
  tests. The workspace build, local CDK synthesis, OpenAPI drift check and CI
  security check passed.
- Candidate and generated-artifact Gitleaks scans passed. Git diff/whitespace
  hygiene passed, and approved P4-002 source/test files remain unchanged.

### 12.2 Separate semantic, security and scope review

The review challenged the first implementation against every P4-003 acceptance
condition and corrected the draft before final verification. In particular, it:

- removed false warehouse qualification from generic base weights;
- allowed the approved future multi-dataset training shape while requiring
  exact dataset, conversion, sealed-split and consumed-partition agreement;
- prevented training from consuming blind-final data and required every
  promoted component to have blind-final evidence;
- bound class maps and preprocessing to a unique pipeline ID/version and exact
  ontology-contract digest;
- required selected trained bytes, architecture and clean successful
  training/evaluation/export lineage before release;
- required compatible preset tasks, tracker classes and exact promoted
  rollback history;
- revalidated nested model objects so an unsafe `model_copy` cannot bypass the
  wire validators; and
- verified that the manifest module imports no model framework or network
  client and exposes no filename/path identity escape hatch.

The final scope pass found no dataset/model acquisition, artifact load,
training, inference, dependency change, network call, deployment, camera use,
customer data, secret, generated artifact admission, P4-002 rewrite or Phase
0–3 regression. C3-002 remains honestly open until P4-015 exercises admitted
real bytes and P4-022 binds the promoted real package.

**Review disposition:** `CLEAN` for P4-003 scope. No known Critical, High,
Medium or Low implementation defect remains.

## 13. P4-003 acceptance disposition

P4-003 is complete and founder-approved, with every ticket acceptance condition
covered. It was committed locally as `2387d15`. P4-004 was subsequently
authorized, but all external model/data actions remain unauthorized.

## 14. P4-004 verification and review

### 14.1 Verification evidence

- The focused P4-004 suite passed **51** synthetic and adversarial admission
  tests; the combined Phase 4 suite passed **85** tests.
- The full Python regression suite passed **1,163** tests, with **172**
  intentional environment-dependent skips. The two reported warnings are
  pre-existing dependency deprecations.
- Ruff passed over `src`, `tests` and `scripts`. Strict Mypy passed **231**
  source files on both Linux and macOS targets. JavaScript/TypeScript lint and
  type checking, OpenAPI drift and CI security checks passed.
- The existing web, browser and infrastructure suites passed **56** tests. The
  workspace build and local CDK synthesis passed without deployment.
- The final repository Gitleaks scan passed **3 scopes, 1,899 files and
  21,014,113 bytes**. Its controlled two-detection self-test passed. The most
  recent generated-output scan passed **4 scopes, 935 files and 100,717,998
  bytes**; the focused scanner regression suite passed **25** tests.
- Markdown target and Git whitespace checks passed after the final ticket
  evidence update.

### 14.2 Separate semantic, security and scope review

The review challenged the complete implementation against the P4-004 threat
and acceptance boundary. Before final verification it corrected the draft to:

- bind admission to a fully revalidated P4-003 source-asset manifest rather
  than caller-provided loose hashes or filenames;
- impose non-widenable absolute bounds and preflight ZIP central-directory
  size before constructing the archive member list;
- preserve a bounded disk reserve before source copy and archive extraction,
  and retain the effective policy and limits in the admission identity;
- prove stable source identity around streaming copy and re-hash retained
  sources and extracted inventories through a bounded traversal before reuse;
- reject traversal, absolute and platform-ambiguous paths, links, special
  files, executable permissions/signatures, nested/model content and
  undeclared or mismatched member types;
- reject ancestor case aliases and post-admission extra directories, and defer
  TAR/TAR-gzip/NPZ parsing until an exact approved source requires a separately
  reviewed profile;
- verify both advertised and parsed ZIP entry counts, normalize malformed ZIP
  parser failures to bounded quarantine reasons, and reject null-truncated and
  extended Windows device names;
- reject every tracked or actual unignored workspace file before repository
  materialization, including exact-file `.gitignore` exceptions, and preserve
  compression-ratio limits in admitted-record validation and reverification;
- make quarantine content-addressed, profile-separated and idempotent without
  logging private source or member details; and
- fail the secret scan when the protected workspace is tracked, unignored,
  permissive, substituted, has an unsafe first-level child or is even
  represented by a broken symbolic link.

The final scope pass found no real input, dataset/model acquisition, model
load, normalization, training, inference, dependency change, network call,
cloud action, camera use, customer data, secret exposure, generated-artifact
admission or P4-002/P4-003 contract rewrite. The implementation creates no
workspace until explicitly called and contains no framework or network import.

**Review disposition:** `CLEAN` for P4-004 scope. No known Critical, High,
Medium or Low implementation defect remains. This is input-integrity evidence,
not approval of any real dataset/model or a model-quality claim.

## 15. P4-004 acceptance disposition

Implementation and review are complete under the founder's P4-004
authorization. The change was founder-approved, committed and pushed as
`9939d76` on 2026-09-03. All real-input, training, spend, deployment and
hardware actions remain unauthorized.

## 16. P4-005 implementation boundary

P4-005 implements one framework-neutral canonical source record, exact
P4-003-manifest references, explicit mapping/loss outcomes and a deterministic
YOLO label view. Unknown, ambiguous, hidden, dropped, incomplete or otherwise
unsupported annotations block the whole sample from becoming a misleading
negative label.

The minimal adapter protocol is exercised only with synthetic records. Exact
Addverb, LOCO and SH17 archive adapters remain deferred to P4-009, after their
separately authorized bytes have passed P4-004 admission and their actual
layouts can be inspected. P4-005 performs no acquisition, extraction, split,
training, inference, deployment or workspace mutation.

### 16.1 Verification and review

- The focused suite passed **44** tests and the complete Phase 4 suite passed
  **129** tests.
- The final full Python regression passed **1,207** tests with **172**
  intentional environment-dependent skips and two pre-existing dependency
  warnings. Ruff and strict Linux/macOS Mypy passed, as did the existing 56
  web/infrastructure tests, OpenAPI drift, build, local synthesis, dependency
  audits, CI security checks and repository/generated-artifact secret scans.
- Self-review first found that canonical geometry did not replay the declared
  source conversion. The independent pass then found four required integrity
  issues: constructed YOLO text could be empty or malformed while claiming
  positive labels, JSON versions were coercible, identity/rename effects could
  be altered, and a maximum-size source record could exceed the canonical
  serialization limit after conversion.
- Fixes now validate exact geometry, strict integer versions, locally provable
  identity/rename effects, record size at construction, and YOLO row grammar,
  canonical numbers, class indices, counts, ordering, normalized bounds and
  required loss accounting.
- The re-review caught and corrected a valid floating-point boundary case. Its
  final stress pass accepted one million randomized valid boxes and continued
  to reject meaningfully out-of-frame labels.
- A later focused adversarial review found three additional required issues:
  a globally complete PPE-only source could create false forklift negatives;
  valid source YOLO boxes could drift a final binary place past the right or
  bottom frame edge; and Pydantic `model_copy` could defer validation of a
  tampered nested record until a later parse.
- Those findings are fixed with explicit per-class completeness, bounded
  frame-edge reconstruction tolerance, recursive nested revalidation and
  self-revalidation before canonical serialization. The new tests prove that
  disjoint class sets block export, meaningful overflow still fails and
  tampered in-memory records cannot produce canonical bytes.
- The resulting focused review found no known Critical, High, Medium or Low
  P4-005 defect, and no real adapter, I/O, training, framework/model load,
  network path or workspace mutation was introduced.

P4-009 must verify that each real source conversion exhaustively represents
the admitted source label schema before its adapter may declare complete
coverage. Downstream consumers must also resolve the exact referenced
conversion manifest to independently replay class mappings. Those deferred
real-input trust checks do not block this synthetic boundary ticket. P4-005 was
founder-approved and committed locally as `8fe3e2a`; push remains separately
gated.

## 17. P4-006 grouping and split-isolation boundary

P4-006 implements a framework-neutral connected-group engine over exact source
manifests, canonical annotation identity, hashed source/facility/camera/
sequence/run/origin keys, permitted pseudonymous participant/object keys,
derivative lineage, exact media digests and thresholded near-duplicate
observations. Any incomplete grouping authority quarantines the complete
connected component rather than allowing a random image-level placement.

Eligible connected groups are assigned whole to deterministic TRAIN,
VALIDATION, DEVELOPMENT_TEST, BLIND_FINAL_TEST and GAP_ANALYSIS partitions.
Canonical grouping, duplicate, policy and partition artifacts bind their exact
inputs by digest and byte size. A developer call cannot generate a blind-final
partition; the custodian call seals that membership through a separate
interface and omits its identifiers from developer-visible output.

The detailed contract, trust boundaries and deferred real-data responsibilities
are recorded in
[`PHASE_04_SPLIT_ISOLATION.md`](PHASE_04_SPLIT_ISOLATION.md).

### 17.1 Verification and review

- The focused P4-006 suite passed **15** synthetic and property tests; the
  complete Phase 4 suite passed **144** tests.
- The full Python regression passed **1,222** tests with **172** intentional
  environment-dependent skips and two pre-existing dependency warnings.
- Ruff passed across `src`, `tests` and `scripts`. Strict Mypy passed **235**
  source files for both Linux and macOS.
- The existing web/browser/infrastructure boundary passed **56** tests. Node
  lint and type checking, the workspace build, local CDK synthesis, OpenAPI
  drift and CI security checks passed. Synthesis did not deploy anything.
- The repository Gitleaks scan passed **3 scopes, 1,917 files and 21,616,930
  bytes**. Its controlled two-detection self-test passed. The generated-output
  scan passed **4 scopes, 896 files and 101,214,461 bytes**.
- Git whitespace validation passed after the documentation update.

The implementation review found and corrected four integrity issues before the
final gates: the grouping request did not initially bind the exact canonical
annotation bytes; an empty duplicate report was reusable without binding its
grouping record; a malformed split identity could reach the blind custodian
before complete validation; and constructed artifact wrappers did not
recursively prove immutable bytes and a valid nested identity. The final code
now binds those authorities, validates complete split inputs before custodian
side effects, rejects coercible schema versions and revalidates artifact
identity against the exact payload.

The final scope pass found no source-specific adapter, external input, download,
model/framework load, trainer, inference, network call, filesystem workspace
mutation, cloud action, camera use, customer data, dependency change or model
claim. The remaining real-data detector-completeness proof belongs to P4-009;
real authentication/storage and one-access blind custody belong to P4-013 and
P4-021.

**Review disposition:** `CLEAN` for the authorized P4-006 synthetic boundary.
No known Critical, High, Medium or Low implementation defect remains. P4-006
stage/commit was founder-authorized on 2026-09-04. P4-007 was later completed
as `81cc63b`; P4-008 local synthetic implementation/review is separately
authorized. At that review point, push and P4-009+ remained gated; the current
authorization record in section 3 supersedes that historical boundary.

## 18. P4-007 offline model-evaluation boundary

P4-007 implements a framework-neutral evaluator over the exact P4-002 result
and P4-003 identity contracts. It emits deterministic ground-truth, policy,
prediction, error-detail and report artifacts; measures boxes, classes,
localization, source/slice behavior, PPE associations and region visibility,
object/task abstention, and non-overlapping temporal tracking units; and
applies only explicitly supplied metric, confidence, repeatability and
qualified-baseline regression gates.

The evaluator never treats confidence as accuracy, `NO_OBSERVATION` as a
negative scene fact, a missing scope as a passing result, or aggregate success
as authority to override a critical gate. Integrity findings force failure;
missing evidence returns `INSUFFICIENT_EVIDENCE`. Model metrics remain separate
from Phase 5 event/rule correctness and Phase 10 real-camera performance.

The exact definitions, artifact boundary and deliberate limitations are in
[`PHASE_04_MODEL_EVALUATION.md`](PHASE_04_MODEL_EVALUATION.md).

### 18.1 Current verification state

- The focused P4-007 synthetic suite covers every ticket golden case plus PPE,
  tracking, metric-specific independent groups, confidence bounds, exclusions,
  repeatability, qualified baseline comparison, adversarial strict parsing,
  blind access and exact P4-003 run/manifest binding.
- The 33-test focused suite and all 177 Phase 4 tests pass; Ruff and strict
  Mypy pass for the new modeling surface and focused test.
- The final repository suite passes with 1,255 passed and 172 expected skips;
  `make check` also passes its full lint, typing, application, infrastructure,
  dependency, secret and CI-security boundary.
- No external dataset, model weight, network access, media, trainer, inference,
  filesystem workspace mutation, cloud action, deployment, camera, customer
  data, spend or model-performance claim was introduced.

**Review disposition:** `CLEAN`. No known Critical, High, Medium or Low P4-007
defect remains after three independent review/remediation passes. P4-007
stage/commit was founder-authorized on 2026-09-05; push remains separately
gated.

## 19. P4-008 reproducible training and smoke boundary

P4-008 implements a framework-neutral, deterministic orchestration contract
around P4-003's manifest identities. It freezes exact bounded plans, preserves
every attempt and failure, requires explicit restart/resume semantics, selects
checkpoints only from the predeclared validation rule, records resource
observations and reports all planned seeds without a best-run-only escape.
Every run manifest binds the exact attempt request, strict content-addressed
loaders replay ledgers and ledger-bound reports, and plan admission proves the
declared maximum P4-003 manifest and complete history fit their immutable
artifact limits before execution. An unexpected capacity exception is retained
as a small terminal failed attempt rather than escaping after trainer work.

Synthetic trainer doubles receive an in-process deny guard. A real model smoke
or candidate plan instead requires an operating-system-enforced deny-all
runner. P4-008 does not implement or execute the real Ultralytics adapter; that
requires exact P4-009 admission and `G4-INPUT` authority.

The exact definitions and P4-009 handoff are in
[`PHASE_04_TRAINING_HARNESS.md`](PHASE_04_TRAINING_HARNESS.md).

### 19.1 Current verification state

- The focused synthetic suite covers canonical plan freezing, manifest graph
  closure, fixed seeds and parameters, checkpoint selection, idempotent replay,
  interruption, restart/resume, resource limits, network/download rejection,
  malformed adapters, strict process-style reload, forged-record rejection,
  canonical receipt classification, exact report/ledger replay, maximum
  output/ledger bounds and all-run completeness.
- The orchestration source has no model-framework, network, filesystem or
  process dependency and cannot load or download an artifact.
- No real model weight, dataset, media, trainer, cloud service, camera,
  deployment, paid compute or performance/capacity claim is used.

**Review disposition:** `CLEAN`. Three Medium findings from the second
independent adversarial review were remediated locally: simultaneous receipt
deviations now produce a representable sanitized terminal record, trainer
failure codes have a closed frozen-plan namespace, and wall time is
independently checked from immutable timestamps. The final independent review
found one further Medium replay-integrity asymmetry and one Low stale status;
both were corrected, then independently rereviewed clean. Verification passed
70 combined P4-008/P4-003 tests, 229 Phase 4 tests and 1,307 repository tests
with 172 expected skips; lint, type checks and supporting local gates were
clean. No known Critical, High, Medium or Low P4-008 defect remains. P4-008 was
later founder-approved and committed as `8b27a1c`.

## 20. P4-009 exact-input and real-runtime boundary

P4-009 extends P4-004 only where the exact admitted sources required an
explicit fail-closed intake rule. It adds bounded standalone JSON admission,
image execute-bit normalization, JPEG-signature/`.png` name normalization and
byte-identical duplicate-path collapse. Every exception is opt-in per source,
recorded in the admitted policy and covered by rejection tests; none permits
execution or trusts an extension without checking content.

The exact Addverb YOLO, SH17 VOC and LOCO COCO source adapters validate stable
regular files, bounded syntax and media size, safe Unicode, source schemas, actual image dimensions,
bounding-box geometry and annotation counts. Unsupported source semantics are
retained explicitly. A one-sample replay against each admitted source passed:
Addverb `640×640` with 2 annotations, SH17 `4896×3264` with 15 annotations and
LOCO `1280×720` with 33 annotations. All three correctly retain coverage as
`UNKNOWN`; these are parser/integrity checks, not quality samples.

The P4-009 real-runtime branch re-verifies the exact model and dataset records,
copies one verified Addverb image and the base weight into an owner-only
temporary directory, and executes YOLO26s on Apple MPS through macOS
`sandbox-exec` with all network access denied. Its immutable safe report binds
the model, dataset, source manifests, source image, framework versions, sandbox
profile and exact runner-source bundle. Temporary model/image copies are
removed before the result returns.

The first real invocation failed safely because resolving the virtual-
environment Python symlink selected the dependency-free system interpreter.
That attempt remains visible as a failed report. The launcher now preserves the
virtual-environment entry path and has a regression test. A pre-hardening
successful report also remains visible. The final, code-bound 2026-09-08 run
succeeded on `arm64`/MPS with PyTorch 2.13.0 and Ultralytics 8.4.114, processed
one `640×640` admitted image in 28,412 ms, and observed zero detections. Zero is
valid for this plumbing smoke and makes no accuracy, capacity, warehouse-
fitness or release claim. Real training is deliberately deferred until
P4-010–P4-012 characterize the sources and P4-014 freezes evaluation gates.

No raw media, weight, report or protected manifest enters Git. No AWS resource,
camera, deployment, customer data or paid compute is used by P4-009.

The final P4-009-focused suite passes 105 tests, the complete Phase 4 suite
passes 283 tests, and the repository-wide suite passes 1,361 tests with 172
intentional environment-dependent skips. The full project check also passes
lint, Linux/macOS typing, OpenAPI drift, web/browser and infrastructure tests,
build/synthesis, dependency audits, secret scans and CI-security validation.

**Review disposition:** `CLEAN`. No known Critical, High, Medium or Low P4-009
defect remains. Stage/commit remains founder-gated.
