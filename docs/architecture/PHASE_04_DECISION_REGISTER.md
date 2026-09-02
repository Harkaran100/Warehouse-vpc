# Phase 4 Model Development Decision Register

**Parent plan:**
[`../build/PHASE_04_WAREHOUSE_MODEL_DEVELOPMENT.md`](../build/PHASE_04_WAREHOUSE_MODEL_DEVELOPMENT.md)

**Execution backlog:**
[`../build/PHASE_04_EXECUTION_TICKETS.md`](../build/PHASE_04_EXECUTION_TICKETS.md)

**Phase 3 closeout:**
[`../audits/PHASE_03_CLOSEOUT_REPORT.md`](../audits/PHASE_03_CLOSEOUT_REPORT.md)

**Version:** 0.1

**Date:** 2026-09-02

**Status:** P4-001–P4-002 complete and founder-approved; P4-003 implemented
locally under founder authorization and awaiting review 2026-09-02

**Execution baseline:** `9d21e0a` (`docs: plan Phase 4 model development`)

## 1. Purpose and authority

This register establishes the factual entry boundary, decision owners,
authorization gates and stop conditions for Phase 4. It prevents a current
filename, library default, successful demo or opaque configuration reference
from being treated as an approved model artifact or model-quality result.

The founder approved the Phase 4 plan and backlog on 2026-09-02 and separately
authorized P4-001. P4-002 was separately authorized on 2026-09-02 for local
contracts, synthetic fixtures and tests. P4-003 was separately authorized on
2026-09-02 for local manifest contracts, synthetic fixtures and tests. It does
not authorize P4-004 or later implementation,
external research, downloading or loading a new model or dataset, training,
paid compute, deployment, camera use, customer data, hardware, push or any
model-performance claim.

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
| P4-002 | Complete and founder-approved 2026-09-02 | Framework-neutral contracts, synthetic fixtures and tests only; stage/commit authorized, push remains gated. |
| P4-003 | Authorized 2026-09-02; implemented locally, review pending | Immutable manifest contracts and synthetic tests only; no acquisition, load, training or runtime integration. |
| P4-004–P4-008 | Not authorized | No intake, conversion, split, evaluation or training-harness implementation begins yet. |
| `G4-INPUT` and P4-009 | Not granted | No model or dataset download, admission, extraction or real-model smoke run. |
| `G4-FINAL-DATA`, `G4-GATES`, `G4-TRAIN`, `G4-COMPUTE`, `G4-MEDIUM`, `G4-PROMOTE`, `G4-CLOSE` | Not granted | Each remains a separate later evidence and founder-decision boundary. |
| Stage/commit P4-001 | Founder-authorized 2026-09-02 | Completed locally as `4bfd413`; push remains separately gated. |
| Stage/commit P4-002 | Founder-authorized 2026-09-02 | Completed locally as `13bde66`; push remains separately gated. |
| Stage/commit P4-003 | Not authorized | Keep the reviewed P4-003 change unstaged until founder approval. |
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

The proposed `data/modeling/` workspace does not yet have an explicit ignore
rule or validated directory boundary, and the current extension list is not a
complete model/data artifact policy. No Phase 4 input may be placed there until
P4-004 creates and tests the safe ignored workspace. Until then, the only
permitted Phase 4 changes are tracked source, schema, synthetic fixtures and
safe documentation under an authorized ticket.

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

**Status:** `OPEN_GATE`

YOLO Small is the inherited starting direction. The current `yolo11s.pt` name,
local bytes and Ultralytics 8.4.114 lock are inventory facts, not the Phase 4
choice. P4-009 must present the exact model generation, base artifact identity,
expected digest, trainer/runtime lock and purpose for `G4-INPUT` approval before
download, admission or load.

### D4-003 — Canonical ontology and result contract

**Status:** `VERIFIED_CURRENT`; founder-approved 2026-09-02

P4-002 defines the framework-neutral contract for T4-01 through T4-06,
explicit unsupported/not-observable outcomes and the boundary between model
observation and Phase 5 rule facts. Its exact approved-preset input map preserves
the approved ten without implementing them. See
[`PHASE_04_MODEL_RESULT_CONTRACT.md`](PHASE_04_MODEL_RESULT_CONTRACT.md).

### D4-004 — Dataset inputs and declared purposes

**Status:** `OPEN_GATE`

Addverb Warehouse, LOCO v1 and SH17 remain the inherited technical starting
stack. P4-009 owns exact source/version/digest/purpose admission under
`G4-INPUT`. Selection by source name does not authorize acquisition or prove
task coverage.

### D4-005 — Blind-final and temporal evidence

**Status:** `OPEN_GATE`

P4-010 must characterize actual admitted evidence. P4-011 then proves adequate
independent temporal/tracking and blind-final coverage or records
`INSUFFICIENT_EVIDENCE`. Any additional acquisition requires
`G4-FINAL-DATA`; prior phone footage and training sources cannot silently become
the final test.

### D4-006 — Numeric tolerances and experiment boundary

**Status:** `OPEN_GATE`

P4-012 owns task-specific tolerances, denominators, confidence methods,
critical slices, seed/run matrix and resource ceiling after data
characterization. `G4-GATES` is required before the release baseline or blind
final access. No arbitrary accuracy percentage, mAP or current confidence floor
is a product gate.

### D4-007 — Tracker implementation and configuration

**Status:** `OPEN_GATE`

P4-017 must select, explicitly pin and evaluate the tracker against the final
selected detector and temporal evidence. Re-identification is prohibited and
track IDs remain session-local. Until then, code/comments may refer only to
generic process-local tracking, and current default behavior is diagnostic.

### D4-008 — Small acceptance and conditional Medium

**Status:** `INHERITED_DECISION` with a `CONDITIONAL` branch

P4-015 evaluates Small first. P4-016 may evaluate Medium only when evidence
isolates a model-capacity limitation and the founder grants `G4-MEDIUM`. Data,
label, ontology, split, threshold, tracker or implementation defects cannot be
bypassed by selecting a larger model.

### D4-009 — Export/runtime target

**Status:** `OPEN_GATE`

P4-018 selects the minimum Phase 5 recorded-video runtime representation after
the detector and tracker are frozen, then proves native/export equivalence. It
does not establish Linux/CUDA, server or multi-camera capacity.

### D4-010 — Model-package promotion

**Status:** `OPEN_GATE`

P4-020 may promote exactly one digest-bound model package only after the
one-access P4-019 blind evaluation passes and the founder grants `G4-PROMOTE`.
Promotion is metadata/release authority, not deployment authority.

### D4-011 — Phase closeout and Phase 5 handoff

**Status:** `OPEN_GATE`

P4-021 performs the independent full-interval review. `G4-CLOSE` may be granted
only when every required task has an honest terminal outcome, no Critical/High
finding remains and the exact release evidence is reproducible. Closeout
authorizes Phase 5 detailed planning only, not implementation or deployment.

### D4-012 — Immutable model-manifest and runtime-admission contract

**Status:** `VERIFIED_CURRENT` locally; founder review pending

P4-003 defines canonical source, conversion, dataset, split, run, artifact,
tracker, export and release manifests plus a closed-graph validator. Generic
base weights carry no warehouse qualification. A release must bind clean,
successful training/evaluation/export lineage, compatible preset tasks and an
exact promoted rollback. The runtime-admission seam rejects bytes or a declared
pipeline that differ from the promoted release. See
[`PHASE_04_MODEL_MANIFESTS.md`](PHASE_04_MODEL_MANIFESTS.md).

This local contract evidence does not close C3-002 by itself. P4-013 must
exercise actual admitted bytes and P4-020 must bind the real promoted release.

## 8. Open inherited and entry findings

| Finding | Severity/status | Current impact | Owner and closure |
|---|---|---|---|
| C3-001 — tracker is not explicitly pinned while ByteTrack names/comments conflict with the installed Ultralytics default | High / open | Tracker-specific claims and release evidence are prohibited; dependency changes could alter behavior. | P4-017 selects, pins and tests the tracker; Phase 5 consumes only that explicit contract. |
| C3-002 — opaque model/pipeline names are not bound to the weight bytes actually loaded | High / open; synthetic seam implemented in P4-003 | Current legacy loading/event provenance still cannot support a model-artifact release claim. | P4-013 exercises admission with admitted bytes; P4-020 closes the real release path. |
| F4-001-01 — planned `data/modeling/` storage is not yet explicitly ignored or validated | Medium / open | Real Phase 4 inputs/runs cannot safely enter the proposed workspace. | P4-004 creates and tests the ignored, permission-restricted intake/quarantine boundary. |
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
authorized and is implemented locally awaiting review. No current filename,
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
0–3 regression. C3-002 remains honestly open until P4-013 exercises admitted
real bytes and P4-020 binds the promoted real package.

**Review disposition:** `CLEAN` for P4-003 scope. No known Critical, High,
Medium or Low implementation defect remains.

## 13. P4-003 acceptance disposition

P4-003 is implemented and separately reviewed locally, with every ticket
acceptance condition covered. It remains unapproved and unstaged until the
founder reviews this result and explicitly authorizes stage/commit. P4-004 and
all external model/data actions remain unauthorized.
