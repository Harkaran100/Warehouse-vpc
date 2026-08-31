# Phase 3 — Commercial Model and Training-Stack Assessment

**Parent plan:**
[`../build/PHASE_03_CAPABILITY_RIGHTS_DEFINITION.md`](../build/PHASE_03_CAPABILITY_RIGHTS_DEFINITION.md)

**Capability input:**
[`../product/PHASE_03_CAPABILITY_MATRIX.md`](../product/PHASE_03_CAPABILITY_MATRIX.md)

**Decision register:**
[`../architecture/PHASE_03_DECISION_REGISTER.md`](../architecture/PHASE_03_DECISION_REGISTER.md)

**Ticket:** P3-004

**Version:** 1.1

**Date:** 2026-08-31

**Status:** P3-004 research complete; P3-007 approved Ultralytics YOLO Small as
the starting path and Medium only as a conditional escalation

## 1. Executive finding

Fine-tuning a commercially qualified pretrained detector on rights-qualified
warehouse data is the strongest **training strategy hypothesis**. The available
evidence does not support locking that strategy to Ultralytics YOLO or to one
annotation file format.

The current Ultralytics path is technically convenient and already integrated,
but Ultralytics' current official guidance says its code, models,
architectures, training pipelines, and fine-tuned models require either full
AGPL-3.0 compliance or an Enterprise License for proprietary/internal/
commercial use. Its Enterprise price is quote-only, its published standard
term renews annually, and important expiration/competitive-use language needs
legal review. The current unproven `yolo11s.pt` provenance therefore cannot be
treated as a commercially cleared base.

There is a credible permissive alternative: **RF-DETR core Nano through Large**
is published with Apache-2.0 code and Apache-designated weights, supports local
fine-tuning from COCO or YOLO-formatted detection/segmentation data, supports
MPS/CUDA, and exports to portable formats. It is newer and materially heavier
than the current small YOLO artifact, has no integrated tracker, and still
needs dependency/weight provenance review and our own same-data evaluation.
Vendor benchmarks are not product evidence.

The original research recommendation for P3-007 was a bounded decision package:

1. **Primary permissive candidate:** RF-DETR core Nano/Small plus a separately
   pinned, evaluated, non-ReID tracker such as MIT-licensed ByteTrack.
2. **Commercial convenience candidate:** retain Ultralytics only if the founder
   later authorizes obtaining a written Enterprise quote/terms and legal review
   finds the total rights, renewal, termination, competitive-use and cost
   acceptable.
3. **Independent reference path:** Torchvision detection or the Apache-tagged
   PekingU/Hugging Face RT-DETR implementation/weights, subject to exact weight
   and training-data rights review. This provides a non-vendor-specific
   evaluation baseline, not the preferred production UX.

After reviewing those tradeoffs, the founder approved Ultralytics YOLO as the
model family and Small as the initial training size. Medium may be evaluated
only if Small fails frozen warehouse-quality requirements. Nano is not part of
the selected path. D3-002 is `APPROVED` as a planning direction; Phase 4 must
still bind the exact YOLO generation, base artifact and digest, separately pin
the tracker, execute the approved evaluation protocol, and obtain any required
later commercial authorization before purchase, proprietary training, or
deployment. No framework, model, weight, or licence was acquired by this
ticket or by P3-007.

## 2. Research boundary and legal caveat

Sources were checked on **2026-08-30**. Current official licence text,
repositories, documentation, model cards and release records were used.
Marketing performance comparisons were excluded. Public licences and vendor
terms are recorded as facts; their legal effect on this specific company and
product is not decided here.

This is an engineering/rights inventory, not legal advice. `Apache-2.0`, BSD or
MIT on code does not by itself clear:

- pretrained weights or their training-media provenance;
- a fine-tuned output trained with third-party data;
- patents, trademarks, privacy/publicity rights or export controls;
- bundled dependencies, optional hosted services or proprietary model tiers;
- attribution/notice obligations; or
- a customer deployment in a regulated workplace.

No term was accepted, account created, vendor contacted, quote requested,
artifact downloaded, model trained/exported/benchmarked, dependency changed or
external service used.

## 3. Current repository facts

| Fact | Verified repository state | Consequence |
|---|---|---|
| Runtime adapter | `YoloDetector`/`YoloTracker` construct Ultralytics objects, then emit framework-neutral boxes/tracks. | A new adapter/composition path is required, but VPD/evidence need not be rewritten. |
| Locked package | `uv.lock` resolves `ultralytics==8.4.114`; installed metadata is AGPL-3.0. | Present dependency has a commercial-rights question now, not only after training. |
| Configured artifact | `config/detector.json` points to ignored local `data/models/yolo11s.pt`. | Origin, licence, digest and exact architecture are not recorded. |
| Model provenance | Live configuration carries an opaque model/pipeline reference but does not verify the loaded weight digest (C3-002). | Every future model path needs a signed/hashed artifact manifest before release. |
| Tracking | No tracker is pinned; locked Ultralytics currently defaults to TrackTrack despite ByteTrack names/comments (C3-001). | Select and pin tracking independently; do not depend on framework defaults. |
| Devices | Current slice is MPS-qualified; configuration names CPU/CUDA but Linux/CUDA is unqualified. | Candidate must support Mac development and later Linux/CUDA evaluation without claiming current portability. |
| Required tasks | Capability mapping needs boxes/tracks first, with possible attributes, segmentation, pose and scene-state outputs. | One box detector cannot be assumed to implement the full catalogue. |

Repository evidence: `pyproject.toml`, `uv.lock`, `config/detector.json`,
`src/warehouse_vpc/inference/`, `src/warehouse_vpc/agent/agent.py`,
`src/warehouse_vpc/edge/lab_runtime.py`, and C3-001/C3-002 in the Phase 3
decision register.

## 4. External source records

All records have record class `external fact`; access date is 2026-08-30.

### 4.1 Ultralytics

| ID | Official source and fact | Supports | Does not support | Status/uncertainty |
|---|---|---|---|---|
| U-01 | [Ultralytics licensing](https://www.ultralytics.com/license) says code, models, architectures, training pipelines and trained/fine-tuned models require either AGPL-3.0 compliance or an Enterprise License for proprietary/internal/commercial use. It says Enterprise pricing is tailored/quote-only. | Current path needs an explicit commercial disposition; training from scratch with that pipeline does not avoid the vendor's stated licensing position. | Legal conclusion about AGPL scope or that a quote will be acceptable. | `LEGAL_REVIEW_REQUIRED` |
| U-02 | [Enterprise Software License](https://www.ultralytics.com/legal/enterprise-software-license) grants commercial use/distribution and licensee ownership of its modifications/trained models under the agreement; the published standard term is one year, auto-renews absent 45-day notice, and limits unsold/internal use after expiry. It also restricts licence transfer/sublicensing and notice removal, limits indemnity in combinations/modifications, and includes co-marketing/testimonial language. No express audit clause was located in the public standard text. | Enterprise can be a proprietary path and has material renewal, termination, distribution, publicity and risk-allocation dependencies. | Terms of a future negotiated order, price, negotiated waiver, or perpetual right for new customers. | `LEGAL_REVIEW_REQUIRED`; written agreement controls |
| U-03 | [Ultralytics Terms](https://www.ultralytics.com/legal/terms-of-service) distinguish model licences from platform services and contain a competitive-use restriction for non-public services/features under commercial/platform use. | Platform/cloud use and local model licence must be reviewed separately; potential competitive-product wording matters. | That the restriction applies identically to a negotiated local Enterprise licence. | `LEGAL_REVIEW_REQUIRED` |
| U-04 | [Training docs](https://docs.ultralytics.com/modes/train) document custom training, checkpoint/resume, CPU/CUDA and Apple MPS. | Strong technical development fit for the current Mac and later CUDA. | Warehouse accuracy, reproducibility in this repository, or commercial permission. | Verified documentation fact |
| U-05 | [Export docs](https://docs.ultralytics.com/modes/export) list PyTorch, ONNX, TensorRT, CoreML, OpenVINO and other targets. | Broad technical export surface. | Rights to deploy the exported artifact or that every target works for our model. | Verify selected export in Phase 4 |
| U-06 | [Tracking docs](https://docs.ultralytics.com/modes/track) say TrackTrack is the current default and ByteTrack can be selected explicitly; tracker state is runtime state separate from model weights. | Confirms C3-001 and an explicit tracker pin is necessary. | Which tracker is best for warehouse sequences. | Must evaluate; ReID remains disallowed |
| U-07 | [Detection dataset docs](https://docs.ultralytics.com/datasets/detect) define normalized YOLO box labels and support custom training. | Candidate labels can be converted into the current stack. | Dataset/media rights or a reason to make YOLO text the canonical source of truth. | Format fact only |

### 4.2 PyTorch and Torchvision foundation path

| ID | Official source and fact | Supports | Does not support | Status/uncertainty |
|---|---|---|---|---|
| PT-01 | [PyTorch licence](https://github.com/pytorch/pytorch/blob/main/LICENSE) permits source/binary redistribution with notice and non-endorsement conditions; current packaging also carries third-party licence notices. | Permissive framework foundation. | Rights for any separately downloaded model/dataset or patent clearance. | Notices/dependencies still require inventory |
| PT-02 | [Torchvision repository/model notice](https://github.com/pytorch/vision) uses a BSD licence for code but explicitly warns pretrained models may have separate terms derived from training data. | Code can be a low-lock-in adapter/training foundation; weights must be reviewed separately. | Commercial clearance of COCO-pretrained weights. | Code `QUALIFIED_FOR_DECISION`; weights `UNDER_REVIEW` |
| PT-03 | [Torchvision fine-tuning tutorial](https://docs.pytorch.org/tutorials/intermediate/torchvision_tutorial) documents custom detection/segmentation datasets and replacing prediction heads. | Credible custom-training path for Faster R-CNN/Mask R-CNN and related models. | Real-time edge fit or warehouse performance. | Technical candidate |
| PT-04 | [PyTorch MPS docs](https://docs.pytorch.org/docs/stable/notes/mps.html) support training/inference on Apple MPS; Apple still describes the backend as beta. | Mac development is plausible across PyTorch-native candidates. | Full operator/performance parity with CUDA. | Candidate-specific smoke tests required |
| PT-05 | [PyTorch ONNX docs](https://docs.pytorch.org/docs/stable/onnx) provide the current `torch.export`-based ONNX path. | Portable export foundation. | Successful export for every detection architecture/operator. | Exact candidate export gate required |

### 4.3 RF-DETR permissive candidate

| ID | Official source and fact | Supports | Does not support | Status/uncertainty |
|---|---|---|---|---|
| RF-01 | [RF-DETR repository](https://github.com/roboflow/rf-detr) states the open-source package and Apache-designated Nano through Large detection weights are Apache-2.0; Plus XL/2XL detection components use PML 1.0. | A current permissive code/base-weight candidate exists; Plus can be excluded cleanly. | Rights for every dependency, external dataset or future renamed artifact. | Core `QUALIFIED_FOR_DECISION`; Plus `EXCLUDED` initially |
| RF-02 | [RF-DETR training docs](https://rfdetr.roboflow.com/latest/learn/train/) support local detection/segmentation fine-tuning and COCO or YOLO-format datasets. | Direct fit with the proposed fine-tuning strategy and convertible labels. | Warehouse fitness or a need to use Roboflow hosted services. | Local path only; no platform account needed for research recommendation |
| RF-03 | [RF-DETR training parameters](https://rfdetr.roboflow.com/latest/learn/train/training-parameters/) list `mps`, `cuda` and `cpu`; current training uses PyTorch Lightning. | Mac development and later CUDA path are documented. | That the current Mac has adequate training capacity or every operator is stable. | Phase 4 smoke/evaluation required |
| RF-04 | [RF-DETR export documentation](https://rfdetr.roboflow.com/latest/learn/export/) and current repository docs list ONNX and downstream TensorRT/CoreML/ExecuTorch paths. | Plausible edge/server portability. | Export correctness, latency or capacity on our eventual server. | Phase 4 export equivalence required |
| RF-05 | [RF-DETR releases](https://github.com/roboflow/rf-detr/releases) show active 2026 releases and breaking dependency/API changes; latest stable viewed was v1.9.0. | Active maintenance and visible change history. | Long-term API stability. | Pin exact versions; migration risk remains |
| RF-06 | [RF-DETR security policy](https://github.com/roboflow/rf-detr/security) calls it an actively developed research project, recommends current dependencies and warns about unsafe pickle-based weights. | Explicit artifact-security controls are needed. | Production readiness. | Prefer trusted/digested artifacts and safe serialization where possible |
| RF-07 | [DINOv2 repository](https://github.com/facebookresearch/dinov2) states its standard code/model weights are Apache-2.0, while separately named variants may have separate licences. | Core backbone provenance has a permissive upstream record. | That every RF-DETR backbone artifact is the standard DINOv2 release or that all future DINO variants are cleared. | Bind exact upstream/artifact; exclude separately restricted variants |

### 4.4 Other credible alternatives

| ID | Official source and fact | Supports | Does not support | Status/uncertainty |
|---|---|---|---|---|
| ALT-01 | [PekingU RT-DETR model card](https://huggingface.co/PekingU/rtdetr_r50vd) labels the model Apache-2.0 and [Transformers RT-DETR docs](https://huggingface.co/docs/transformers/model_doc/rt_detr) support custom fine-tuning in PyTorch. | Independent permissive real-time detector reference; PyTorch/MPS seam is plausible. | Warehouse/edge fit, complete output-right analysis, or tracking. | `CANDIDATE`; exact model-card and training provenance need review |
| ALT-02 | [MMDetection](https://github.com/open-mmlab/mmdetection) is Apache-2.0 and supports detection/segmentation with a large model zoo; [MMDeploy](https://github.com/open-mmlab/mmdeploy) is Apache-2.0 and supports ONNX/TensorRT-style backends. | Broad modular research stack and RTMDet path. | Uniform rights across model-zoo weights/configs or low integration burden. | `HOLD`; model-by-model rights, older release/export stack, weak MPS path |
| ALT-03 | [MMDetection releases](https://github.com/open-mmlab/mmdetection/releases) show latest tagged v3.3.0 from January 2024 while repository activity continues. | Maintenance/version risk can be evaluated honestly. | Abandonment; current commits still exist. | Pinning/support review needed |
| ALT-04 | [YOLOX](https://github.com/Megvii-BaseDetection/YOLOX) is Apache-2.0 with custom training and ONNX/TensorRT deployment, but latest release is [0.3.0 from April 2022](https://github.com/Megvii-BaseDetection/YOLOX/releases). | A permissive YOLO-family implementation exists. | Current MPS support, maintained dependencies or best technical fit. | `EXCLUDED` from shortlist for maintenance/MPS risk, not licence alone |
| ALT-05 | [ByteTrack](https://github.com/FoundationVision/ByteTrack) is MIT-licensed and accepts detector boxes; current Ultralytics also exposes a ByteTrack choice. | Tracking can be selected separately from detector architecture. | Warehouse tracking quality or permission to enable ReID. | `CANDIDATE`; pin and evaluate without ReID |
| ALT-06 | [PaddleDetection](https://github.com/PaddlePaddle/PaddleDetection) is Apache-2.0, supports RT-DETR/tracking and released v2.9.0 in 2026. | Maintained permissive non-PyTorch alternative exists. | Compatibility with the current PyTorch/MPS seam or low migration cost. | `HOLD`; framework migration adds little current value |

## 5. Component rights matrix

`Qualified` below means qualified for a founder/legal decision, not approved for
acquisition or commercial deployment.

| Path/component | Code | Architecture/config | Base weights | Fine-tuned output | Export/deployment | Notices/renewal/termination | Research status |
|---|---|---|---|---|---|---|---|
| Current Ultralytics under AGPL | AGPL-3.0 | vendor says AGPL | vendor says AGPL; current local origin unknown | vendor says AGPL | vendor says proprietary/private deployment requires Enterprise | full AGPL obligations require legal analysis | `EXCLUDED` for closed proprietary path |
| Ultralytics Enterprise | commercial agreement | included during term | included portfolio during term | published agreement says licensee owns trained models | commercial embedding/distribution permitted within agreement; licence itself not transferable/sublicensable | annual quote, auto-renewal, post-expiry, notice, indemnity and co-marketing terms; no public audit clause located; negotiated text controls | `LEGAL_REVIEW_REQUIRED`; commercial candidate |
| RF-DETR core N/S/M/L | Apache-2.0 | Apache-designated core | publisher states Apache-2.0 | not expressly separated; depends on code/base/data rights | local code and documented exports; target dependencies separate | Apache notice/source requirements; no framework subscription identified | `QUALIFIED_FOR_DECISION`, subject to exact BOM/legal review |
| RF-DETR Plus XL/2XL detection | PML 1.0 package | PML path | PML path | needs PML interpretation | platform-plan dependency | subscription/usage terms | `EXCLUDED` initially; unnecessary complexity |
| Torchvision architecture, no pretrained weights | BSD-style code | code licence | none/random init | company output subject to data and dependencies | PyTorch/ONNX target-specific | notices, third-party packages | `CANDIDATE`; training cost/data burden high |
| Torchvision pretrained detection weights | BSD code | code licence | official warning says separate terms may derive from data | unresolved | technically exportable candidate | exact weight/data terms unresolved | `LEGAL_REVIEW_REQUIRED` before use |
| PekingU RT-DETR via Transformers | Transformers Apache; model implementation source to inventory | model card Apache | model card Apache | not separately established; data rights remain | PyTorch/export path to verify | notices and exact artifact provenance | `CANDIDATE`, not yet qualified |
| MMDetection/RTMDet | Apache code | config/model implementations vary by component | each model-zoo artifact needs review | data/component dependent | MMDeploy/dependencies separate | Apache notices plus large BOM | `HOLD` |
| YOLOX 0.3 | Apache code | Apache repo | checkpoint provenance/data must be reviewed | data dependent | documented older export stack | notices; maintenance risk | `EXCLUDED` from shortlist |
| Standalone ByteTrack | MIT code | tracker algorithm code | no detector weight required for non-ReID use | not applicable | app-integrated tracker | MIT notice | `CANDIDATE`; evaluate/pin |

## 6. Technical comparison

Ratings are research judgements from documented capabilities and current
repository fit, not benchmark results.

| Criterion | Ultralytics Enterprise | RF-DETR core | Torchvision | PekingU RT-DETR/Transformers | MMDetection/RTMDet | YOLOX | PaddleDetection |
|---|---|---|---|---|---|---|---|
| Detection fine-tuning | Excellent UX | Strong documented UX | Capable, more assembly | Documented, more assembly | Powerful/config-heavy | Capable/older | Capable |
| Detection/segmentation/pose breadth | Broad single vendor stack | Detection+segmentation; keypoints preview | Detection+segmentation+person keypoints | Detection mainly | Broad | Detection | Broad |
| Custom YOLO labels | Native | Native or COCO | converter needed | COCO-style converter | converter/config needed | COCO-style | converter/framework specific |
| Tracking | Built-in multiple choices, but current default drifted | Separate tracker required | Separate tracker required | Separate tracker required | separate MMTracking-style integration | separate/in-repo examples | toolkit tracking options |
| Mac/MPS development | Explicitly documented and already exercised here | Explicitly documented; not exercised here | PyTorch MPS, model-specific proof needed | PyTorch MPS plausible, model proof needed | macOS possible; MPS/deploy path weak | MPS fix still unmerged/current risk | poor fit to current MPS seam |
| Later Linux/CUDA | Strong docs/export surface | Documented training and TensorRT/ONNX path | Strong PyTorch/ONNX foundation | PyTorch/CUDA; export proof needed | CUDA-focused | CUDA/export docs, older | CUDA/Paddle deployment |
| Adapter effort | Lowest | Moderate | High | Moderate/high | High | Moderate/high | Highest |
| Model-package breadth fit | Broad but paid/copyright dependency | Boxes+masks, emerging keypoints; scene attributes still custom | Multiple task primitives, separate models | Boxes primarily | Broad research toolbox | Boxes only | Broad |
| Maintenance evidence | Active current vendor | Active, fast-changing 2026 project | Mature active foundation | Mature library + external model | active repo, old tagged release | old stable release | current release |
| Lock-in | High contractual/tool UX | Medium library/model lineage; permissive core | Low | Medium HF APIs/model lineage | Medium/high ecosystem complexity | Low legal, high maintenance fork burden | High migration cost |
| Public framework licence cost | `QUOTE_REQUIRED` annually | No licence fee identified for Apache core | No licence fee identified | No licence fee identified | No licence fee identified | No licence fee identified | No licence fee identified |
| Main blocker | commercial terms/cost/legal | our evaluation, dependency BOM, maturity/size | base-weight rights and engineering effort | weight/output provenance and edge fit | complexity/MPS/maintenance | maintenance/MPS | framework migration |

No candidate is “best” based on COCO scores. The warehouse decision must use
P3-006's same-data, same-split, same-input-boundary tests and include tracker,
export and resource behavior.

## 7. Is “YOLO base + warehouse fine-tuning” the best route?

### 7.1 What is correct in the hypothesis

- Starting from a rights-qualified general detector is normally a more
  efficient hypothesis than training a production detector from random
  initialization when labelled warehouse data is limited.
- Warehouse boxes for people, forklifts, trailers, pallets and PPE items can be
  represented in common COCO JSON or normalized YOLO text and converted.
- The current detector seam already supports boxes/tracks, so a fine-tuned box
  detector is the shortest route to several advanced candidates.
- A general base model and warehouse data still need same-boundary comparison;
  fine-tuning can regress generic person/vehicle behavior or overfit a source.

### 7.2 What should change

- “YOLO” is an architecture/tool family, not a data right or commercial
  licence. The current Ultralytics implementation is one path, not the product
  requirement.
- Store a canonical immutable annotation manifest and ontology, with tested
  converters to COCO/YOLO as needed. Do not make purchased data unusable outside
  one trainer merely because its download offers a YOLO export.
- Select the detector after RF-DETR core and any legally available Ultralytics
  baseline are evaluated on the exact same qualified data and edge boundary.
- Use a separately selected/pinned tracker. Detection labels alone do not train
  or validate tracking continuity.
- PPE association, open-dock/guard state, open-world obstruction, pose and
  overhang may require attribute, segmentation, pose or state models. One
  fine-tuned box detector should not be forced to claim invisible semantics.
- Preserve a from-random-init experiment only as a diagnostic if data volume
  later supports it; it is not the recommended initial production path.

**Conclusion:** fine-tuning is the recommended strategy, while Ultralytics YOLO
is one commercially gated candidate rather than the default winner.

## 8. Tracking recommendation

C3-001 must be closed independently of detector choice:

1. Define a framework-neutral tracker contract consuming immutable detections.
2. Begin evaluation with a pinned non-ReID ByteTrack implementation/config
   because it has a simple box-association boundary and an MIT official source.
3. Record tracker source/version/config digest in the model pipeline manifest.
4. Reset state at source/model/profile incompatibility and never join identities
   by reused numeric track ID.
5. Evaluate fragmentation, switches, threshold events and recovery on warehouse
   sequences; do not select it from MOT leaderboard claims.
6. Keep appearance ReID disabled because cross-time person identity is not a
   product need and conflicts with the approved privacy boundary.

This is a research recommendation, not authorization to copy or integrate the
tracker in Phase 3.

## 9. Reproducibility, artifact and export requirements

Any Phase 4 candidate must produce an immutable manifest containing:

- framework/trainer/model architecture and exact source/version/commit;
- code, base-weight, dataset/annotation and dependency rights record IDs;
- base-weight origin and digest, or recorded random initialization;
- canonical class ontology and lossless converter version;
- dataset manifest/split/group digests and exclusion decisions;
- seed, deterministic settings, augmentations, hyperparameters, epochs,
  optimizer/scheduler, device type and software/hardware environment;
- training/checkpoint selection history, not only the winning run;
- final weight digest plus safe serialization format/status;
- preprocessing/postprocessing, confidence/NMS and input-shape contract;
- tracker implementation/config digest as a separate component;
- export toolchain, opset/precision/calibration data, exported artifact digest;
- native-versus-export output equivalence results; and
- known class/task/scenario/rights limitations.

This closes C3-002 only when runtime admission verifies the actual artifact and
compatible manifest—not when a filename contains a model name.

## 10. Cost and commercial-dependency record

| Path | Public licence cost fact | Other expected cost categories | Honest disposition |
|---|---|---|---|
| Ultralytics Enterprise | Annual fee is quote-only; published standard terms set renewal/notice/expiry rules. | legal review, potential support/SLA, training compute, data/labels, migration if not renewed | `QUOTE_REQUIRED`; no contact authorized |
| Ultralytics AGPL | No licence fee, but vendor says full AGPL compliance for the larger project/model path. | open-source compliance/legal/process cost | not compatible with the currently intended closed proprietary product absent founder/legal change |
| RF-DETR core | No framework/model licence fee identified for Apache-designated core code/weights. | integration, evaluation, compute, notices/BOM, larger-model runtime, security maintenance | licence price is not total cost |
| Torchvision/RT-DETR permissive reference | No framework licence fee identified. | more engineering, base-weight/data rights review, compute/export/tracking | low licence lock-in, higher build burden |
| MMDetection/YOLOX/Paddle | No framework licence fee identified for named code repos. | ecosystem integration, maintenance fork, export and model-weight review | engineering cost outweighs current advantage |
| Data/training/label services | P3-005/P3-007 only. | dataset rights, external labelling, compute/storage and legal review | not estimated or authorized here |

No “free” path is cost-free, and no paid licence establishes model quality.

## 11. Recommendation and decision gates

### 11.1 Historical research shortlist for D3-002

| Rank/type | Path | Why it remains | Gate before Phase 4 execution |
|---|---|---|---|
| Primary permissive candidate | RF-DETR core Nano/Small + pinned non-ReID tracker | Current permissive publisher record, active maintenance, YOLO/COCO custom training, MPS/CUDA and export path, boxes/masks breadth | Founder approval; legal/BOM confirmation; exact weights/version; P3-005 data; reproducible smoke/export plan |
| Commercial convenience candidate | Ultralytics Enterprise, exact pinned YOLO model/tracker | Lowest migration cost and broad mature workflow | Founder separately authorizes quote/contact; written terms and cost reviewed by legal; exact current weight provenance replaced/bound |
| Independent reference | Torchvision detector or PekingU RT-DETR via Transformers | Reduces vendor-specific conclusions and supplies a permissive comparison | exact base-weight/data rights and adapter/export feasibility qualified |

This table preserves the decision evidence; it is not the selected path. P3-007
chose Ultralytics YOLO Small. Phase 4 should implement only the approved path,
keep a portable evaluation boundary, and consider Medium only if Small fails a
frozen quality gate.

### 11.2 Rejected/held paths

- **Ultralytics AGPL inside a closed proprietary product:** rejected under the
  vendor's current stated licence position unless founder/legal strategy
  changes.
- **RF-DETR Plus:** excluded initially because core variants are sufficient for
  evaluation and Plus introduces a separate PML/platform-plan dependency.
- **YOLOX:** excluded from the shortlist because old release/MPS maintenance
  risk removes its main advantage over newer permissive choices.
- **MMDetection/RTMDet:** held as a research fallback; its breadth does not
  justify the ecosystem/deployment/MPS burden for the first warehouse model.
- **PaddleDetection:** held because a second tensor/training framework creates
  migration cost with no demonstrated product advantage.
- **Hosted AutoML/platform training:** not assessed or authorized; local
  reproducibility and data control remain the initial requirement.
- **Training from scratch as the primary plan:** not recommended until data
  quantity/evidence makes it rational.

### 11.3 Stop/escalation records

| ID | Trigger | Severity/status | Affected scope | Unblock owner/condition |
|---|---|---|---|---|
| M-STOP-01 | Current local `yolo11s.pt` has no provenance/right record. | High; blocking commercial/new training reliance | Ultralytics base and required P3-006 comparison execution | Founder/legal approves exact rights path and Phase 4 registers a verified artifact |
| M-STOP-02 | Proprietary Ultralytics use requires quote-only Enterprise terms under vendor guidance. | High; `LEGAL_REVIEW_REQUIRED` | commercial Ultralytics path | separately authorized contact; written quote/agreement; founder and legal approval |
| M-STOP-03 | RF-DETR trained-output implications and complete dependency/weight BOM have not received legal review. | Medium; non-blocking to recommendation, blocking acquisition/use | RF-DETR Phase 4 execution | exact stable version/artifact inventory and legal disposition after D3-002/D3-003 |
| M-STOP-04 | Warehouse data rights/coverage are not yet qualified. | High; blocking training | every path | P3-005 and founder approval for later acquisition |
| M-STOP-05 | No candidate has our Mac/export/Linux/warehouse evaluation evidence. | High technical; blocking selection/deployment | final production stack | P3-006 protocol and authorized Phase 4 evaluation |

## 12. Ticket acceptance

- The current path and six credible alternative families were assessed using
  current official sources; weak options were retained with reasons rather than
  silently omitted.
- Code, architecture/configuration, base weights, fine-tuned outputs,
  tracking, exports and deployment were not conflated.
- Proprietary/internal use, source-disclosure, attribution/notices, renewal,
  termination, support, quote and lock-in questions are visible.
- Technical fit covers required tasks, class extension, tracking, Mac/MPS,
  Linux/CUDA, export, reproducibility, maintenance and current adapter impact.
- The founder's fine-tuning hypothesis is supported in architecture-neutral
  form and corrected where a YOLO label format would create unnecessary
  lock-in.
- D3-002 is approved in favor of Ultralytics YOLO with Small as the starting
  size and Medium only as a conditional escalation. Exact artifact binding,
  tracker selection, evaluation, acquisition, and deployment remain later
  controls rather than open Phase 3 product decisions.
- No term acceptance, account, contact, quote, purchase, download, training,
  export, benchmark, integration, code/dependency/configuration change,
  deployment, spend or legal conclusion occurred.
