# Phase 4 Model Development Decision Register

**Parent plan:**
[`../build/PHASE_04_WAREHOUSE_MODEL_DEVELOPMENT.md`](../build/PHASE_04_WAREHOUSE_MODEL_DEVELOPMENT.md)

**Execution backlog:**
[`../build/PHASE_04_EXECUTION_TICKETS.md`](../build/PHASE_04_EXECUTION_TICKETS.md)

**Phase 3 closeout:**
[`../audits/PHASE_03_CLOSEOUT_REPORT.md`](../audits/PHASE_03_CLOSEOUT_REPORT.md)

**Version:** 0.1

**Date:** 2026-09-06

**Status:** P4-001–P4-008 complete locally; P4-008 final independent rereview is
clean after remediation and stage/commit is not authorized as of 2026-09-06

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
Those authorizations do not extend to P4-009 or later implementation, external
research, downloading or loading a new model or dataset, training, paid
compute, deployment, camera use, customer data, hardware, push or any
model-performance claim. P4-007 was completed locally as `81cc63b`. P4-008
synthetic implementation and independent review were authorized on 2026-09-05;
its stage/commit and every P4-009+ action remain separately gated.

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
| P4-003 | Complete and founder-approved 2026-09-02 | Immutable manifest contracts and synthetic tests only; completed locally as `2387d15`. |
| P4-004 | Complete and pushed as `9939d76` on 2026-09-03 | Ignored local workspace, intake code and synthetic/adversarial tests only; no external input. |
| P4-005 | Complete as `8fe3e2a` on 2026-09-04 | Canonical annotation conversion, deterministic YOLO view and synthetic tests only; no source-specific adapter or external input. |
| P4-006 | Complete locally as `b9db620` on 2026-09-04 | Connected grouping, duplicate quarantine, deterministic split isolation and synthetic tests only; no real input or blind data. |
| P4-007 | Complete locally as `81cc63b`; independent review clean | Offline evaluation/report code and synthetic predictions only. |
| P4-008 | Complete locally; final independent rereview clean after remediation | Generated fixtures and trainer doubles only; no model framework, real artifact, data, network or training. |
| `G4-INPUT` and P4-009 | Not granted | No model or dataset download, admission, extraction or real-model smoke run. |
| `G4-FINAL-DATA`, `G4-GATES`, `G4-TRAIN`, `G4-COMPUTE`, `G4-MEDIUM`, `G4-PROMOTE`, `G4-CLOSE` | Not granted | Each remains a separate later evidence and founder-decision boundary. |
| Stage/commit P4-001 | Founder-authorized 2026-09-02 | Completed locally as `4bfd413`; push remains separately gated. |
| Stage/commit P4-002 | Founder-authorized 2026-09-02 | Completed locally as `13bde66`; push remains separately gated. |
| Stage/commit P4-003 | Founder-authorized 2026-09-02 | Completed locally as `2387d15`; push remains separately gated. |
| Stage/commit P4-004 | Founder-authorized 2026-09-03 | Completed and pushed as `9939d76`. |
| Stage/commit P4-005 | Founder-authorized 2026-09-04 | Completed locally as `8fe3e2a`. |
| Stage/commit P4-006 | Founder-authorized 2026-09-04 | Complete as `b9db620`. |
| Stage/commit P4-007 | Founder-authorized 2026-09-05 | Completed locally as `81cc63b`; push remains gated. |
| Stage/commit P4-008 | Not authorized | Independent review is complete; keep P4-008 unstaged until founder approval is granted. |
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

**Status:** `VERIFIED_CURRENT`; complete and founder-approved 2026-09-02

P4-003 defines canonical source, conversion, dataset, split, run, artifact,
tracker, export and release manifests plus a closed-graph validator. Generic
base weights carry no warehouse qualification. A release must bind clean,
successful training/evaluation/export lineage, compatible preset tasks and an
exact promoted rollback. The runtime-admission seam rejects bytes or a declared
pipeline that differ from the promoted release. See
[`PHASE_04_MODEL_MANIFESTS.md`](PHASE_04_MODEL_MANIFESTS.md).

This local contract evidence does not close C3-002 by itself. P4-013 must
exercise actual admitted bytes and P4-020 must bind the real promoted release.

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

## 8. Open inherited and entry findings

| Finding | Severity/status | Current impact | Owner and closure |
|---|---|---|---|
| C3-001 — tracker is not explicitly pinned while ByteTrack names/comments conflict with the installed Ultralytics default | High / open | Tracker-specific claims and release evidence are prohibited; dependency changes could alter behavior. | P4-017 selects, pins and tests the tracker; Phase 5 consumes only that explicit contract. |
| C3-002 — opaque model/pipeline names are not bound to the weight bytes actually loaded | High / open; synthetic seam implemented in P4-003 | Current legacy loading/event provenance still cannot support a model-artifact release claim. | P4-013 exercises admission with admitted bytes; P4-020 closes the real release path. |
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
0–3 regression. C3-002 remains honestly open until P4-013 exercises admitted
real bytes and P4-020 binds the promoted real package.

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
real authentication/storage and one-access blind custody belong to P4-011 and
P4-019.

**Review disposition:** `CLEAN` for the authorized P4-006 synthetic boundary.
No known Critical, High, Medium or Low implementation defect remains. P4-006
stage/commit was founder-authorized on 2026-09-04. P4-007 was later completed
as `81cc63b`; P4-008 local synthetic implementation/review is separately
authorized. Push and P4-009+ remain gated.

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
clean. No known Critical, High, Medium or Low P4-008 defect remains. P4-008
remains unstaged and uncommitted until the founder separately approves its
commit.
