# Phase 3 — Model and Training-Stack Assessment

**Parent plan:**
[`../build/PHASE_03_CAPABILITY_RIGHTS_DEFINITION.md`](../build/PHASE_03_CAPABILITY_RIGHTS_DEFINITION.md)

**Capability input:**
[`../product/PHASE_03_CAPABILITY_MATRIX.md`](../product/PHASE_03_CAPABILITY_MATRIX.md)

**Decision register:**
[`../architecture/PHASE_03_DECISION_REGISTER.md`](../architecture/PHASE_03_DECISION_REGISTER.md)

**Ticket:** P3-004

**Version:** 1.2

**Date:** 2026-09-01

**Status:** P3-004 research complete; P3-007 approved Ultralytics YOLO Small as
the starting path and Medium only as a conditional escalation

## 1. Executive finding

Fine-tuning a pretrained detector on selected warehouse data is the strongest
**training strategy hypothesis**. The annotation source of truth remains a
framework-neutral manifest so the product is not bound to one trainer format.

The current Ultralytics path is technically convenient, already integrated,
supports custom training on MPS/CUDA, provides a broad export surface, and has
the lowest initial adapter cost. RF-DETR, Torchvision, RT-DETR, MMDetection,
YOLOX, and PaddleDetection were also compared for model-task breadth,
development/runtime fit, tracking, export, maintenance, and migration cost.
Vendor benchmarks are not product evidence.

After reviewing those tradeoffs, the founder approved Ultralytics YOLO as the
model family and Small as the initial training size. Medium may be evaluated
only if Small fails frozen warehouse-quality requirements. Nano is not part of
the selected path. D3-002 is `APPROVED` as a planning direction; Phase 4 must
still bind the exact YOLO generation, base artifact and digest, separately pin
the tracker, and execute the approved evaluation protocol before promoting a
release. No framework, model, or weight was acquired by this ticket or by
P3-007.

## 2. Research boundary

Sources were checked on **2026-08-30**. Current official repositories,
documentation, model cards and release records were used. Marketing
performance comparisons were excluded.

No account was created, vendor contacted, quote requested,
artifact downloaded, model trained/exported/benchmarked, dependency changed or
external service used.

## 3. Current repository facts

| Fact | Verified repository state | Consequence |
|---|---|---|
| Runtime adapter | `YoloDetector`/`YoloTracker` construct Ultralytics objects, then emit framework-neutral boxes/tracks. | A new adapter/composition path is required, but VPD/evidence need not be rewritten. |
| Locked package | `uv.lock` resolves `ultralytics==8.4.114`. | Exact Phase 4 trainer/runtime version must be selected and pinned. |
| Configured artifact | `config/detector.json` points to ignored local `data/models/yolo11s.pt`. | Origin, digest and exact architecture are not recorded. |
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
| U-01 | [Training docs](https://docs.ultralytics.com/modes/train) document custom training, checkpoint/resume, CPU/CUDA and Apple MPS. | Strong technical development fit for the current Mac and later CUDA. | Warehouse accuracy or reproducibility in this repository. | Verified documentation fact |
| U-02 | [Export docs](https://docs.ultralytics.com/modes/export) list PyTorch, ONNX, TensorRT, CoreML, OpenVINO and other targets. | Broad technical export surface. | That every target works equivalently for our model. | Verify selected export in Phase 4 |
| U-03 | [Tracking docs](https://docs.ultralytics.com/modes/track) say TrackTrack is the current default and ByteTrack can be selected explicitly; tracker state is runtime state separate from model weights. | Confirms C3-001 and an explicit tracker pin is necessary. | Which tracker is best for warehouse sequences. | Must evaluate; ReID remains disallowed |
| U-04 | [Detection dataset docs](https://docs.ultralytics.com/datasets/detect) define normalized YOLO box labels and support custom training. | Candidate labels can be converted into the current stack. | A reason to make YOLO text the canonical source of truth. | Format fact only |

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
| RF-05 | [RF-DETR releases](https://github.com/roboflow/rf-detr/releases) show active 2026 releases and breaking dependency/API changes; latest stable viewed was v1.9.4. | Active maintenance and visible change history. | Long-term API stability. | Pin exact versions; migration risk remains |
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

## 5. Component separation matrix

| Path/component | Code/runtime | Base artifact | Fine-tuned output | Export/deployment | Research status |
|---|---|---|---|---|---|
| Ultralytics YOLO Small | Current repository integration and lowest adapter effort | Replace the unrecorded local artifact with an exact source/digest manifest | Phase 4 training output | Verify native/export equivalence on selected targets | `SELECTED` |
| RF-DETR core N/S/M/L | Separate adapter and tracker required | Bind exact variant/version/digest | Candidate comparison output only if needed | Documented local/ONNX paths require proof | `REFERENCE` |
| Torchvision detector | More assembly and separate tracker | Exact pretrained or random-init artifact must be recorded | Candidate comparison output only if needed | PyTorch/ONNX target-specific | `REFERENCE` |
| PekingU RT-DETR via Transformers | Separate adapter and tracker | Exact model-card artifact must be recorded | Candidate comparison output only if needed | PyTorch/export path to verify | `REFERENCE` |
| MMDetection/RTMDet | Broad but config-heavy ecosystem | Model-specific artifact required | Not planned initially | MMDeploy path adds integration burden | `HOLD` |
| YOLOX 0.3 | Older integration path | Older checkpoint provenance must be recorded | Not planned | Older export/MPS maintenance risk | `EXCLUDED` |
| Standalone ByteTrack | Detector-independent tracker component | No detector artifact | Not applicable | Application-integrated stateful component | `CANDIDATE`; pin and evaluate |

## 6. Technical comparison

Ratings are research judgements from documented capabilities and current
repository fit, not benchmark results.

| Criterion | Ultralytics YOLO | RF-DETR core | Torchvision | PekingU RT-DETR/Transformers | MMDetection/RTMDet | YOLOX | PaddleDetection |
|---|---|---|---|---|---|---|---|
| Detection fine-tuning | Excellent UX | Strong documented UX | Capable, more assembly | Documented, more assembly | Powerful/config-heavy | Capable/older | Capable |
| Detection/segmentation/pose breadth | Broad single vendor stack | Detection+segmentation; keypoints preview | Detection+segmentation+person keypoints | Detection mainly | Broad | Detection | Broad |
| Custom YOLO labels | Native | Native or COCO | converter needed | COCO-style converter | converter/config needed | COCO-style | converter/framework specific |
| Tracking | Built-in multiple choices, but current default drifted | Separate tracker required | Separate tracker required | Separate tracker required | separate MMTracking-style integration | separate/in-repo examples | toolkit tracking options |
| Mac/MPS development | Explicitly documented and already exercised here | Explicitly documented; not exercised here | PyTorch MPS, model-specific proof needed | PyTorch MPS plausible, model proof needed | macOS possible; MPS/deploy path weak | MPS fix still unmerged/current risk | poor fit to current MPS seam |
| Later Linux/CUDA | Strong docs/export surface | Documented training and TensorRT/ONNX path | Strong PyTorch/ONNX foundation | PyTorch/CUDA; export proof needed | CUDA-focused | CUDA/export docs, older | CUDA/Paddle deployment |
| Adapter effort | Lowest | Moderate | High | Moderate/high | High | Moderate/high | Highest |
| Model-package breadth fit | Broad integrated stack | Boxes+masks, emerging keypoints; scene attributes still custom | Multiple task primitives, separate models | Boxes primarily | Broad research toolbox | Boxes only | Broad |
| Maintenance evidence | Active current vendor | Active, fast-changing 2026 project | Mature active foundation | Mature library + external model | active repo, old tagged release | old stable release | current release |
| Lock-in | High tool/workflow coupling | Medium library/model lineage | Low | Medium HF APIs/model lineage | Medium/high ecosystem complexity | High maintenance fork burden | High migration cost |
| Main blocker | exact artifact, tracker and our evaluation | our evaluation, dependency BOM, maturity/size | base-artifact provenance and engineering effort | artifact provenance and edge fit | complexity/MPS/maintenance | maintenance/MPS | framework migration |

No candidate is “best” based on COCO scores. The warehouse decision must use
P3-006's same-data, same-split, same-input-boundary tests and include tracker,
export and resource behavior.

## 7. Is “YOLO base + warehouse fine-tuning” the best route?

### 7.1 What is correct in the hypothesis

- Starting from a reproducibly identified general detector is normally a more
  efficient hypothesis than training a production detector from random
  initialization when labelled warehouse data is limited.
- Warehouse boxes for people, forklifts, trailers, pallets and PPE items can be
  represented in common COCO JSON or normalized YOLO text and converted.
- The current detector seam already supports boxes/tracks, so a fine-tuned box
  detector is the shortest route to several advanced candidates.
- A general base model and warehouse data still need same-boundary comparison;
  fine-tuning can regress generic person/vehicle behavior or overfit a source.

### 7.2 What should change

- “YOLO” is an architecture/tool family. The current Ultralytics implementation
  is the selected starting path, while the framework-neutral product contracts
  remain independent of it.
- Store a canonical immutable annotation manifest and ontology, with tested
  converters to COCO/YOLO as needed. Do not make purchased data unusable outside
  one trainer merely because its download offers a YOLO export.
- Evaluate the selected YOLO Small baseline on the exact same data and edge
  boundary used for any comparison candidate.
- Use a separately selected/pinned tracker. Detection labels alone do not train
  or validate tracking continuity.
- PPE association, open-dock/guard state, open-world obstruction, pose and
  overhang may require attribute, segmentation, pose or state models. One
  fine-tuned box detector should not be forced to claim invisible semantics.
- Preserve a from-random-init experiment only as a diagnostic if data volume
  later supports it; it is not the recommended initial production path.

**Conclusion:** fine-tuning YOLO Small is the selected starting strategy. Medium
is evaluated only if Small fails frozen warehouse-quality requirements.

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
- code, base-weight, dataset/annotation and dependency record IDs;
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
- known class/task/scenario limitations.

This closes C3-002 only when runtime admission verifies the actual artifact and
compatible manifest—not when a filename contains a model name.

## 10. Engineering-effort record

| Path | Main expected effort | Honest disposition |
|---|---|---|
| Ultralytics YOLO Small | artifact binding, dataset preparation, training/evaluation, tracker pinning and export proof | selected starting path |
| RF-DETR core | new adapter, tracker composition, evaluation, export and larger-runtime characterization | reference path only |
| Torchvision/RT-DETR | more assembly, artifact binding, custom training, tracker and export work | independent reference if needed |
| MMDetection/YOLOX/Paddle | ecosystem integration, maintenance and export work | held/excluded for initial path |
| Data/training/label services | data preparation, labels, compute and storage | not estimated or authorized here |

## 11. Recommendation and decision gates

### 11.1 Technical shortlist and D3-002 disposition

| Rank/type | Path | Why it remains | Gate before Phase 4 execution |
|---|---|---|---|
| Selected starting path | Ultralytics YOLO Small with an exact pinned model/tracker | Lowest migration cost, current integration, mature custom-training workflow, MPS/CUDA and export surface | exact version/artifact/digest; tracker pin; P3-005 data; reproducible smoke/training/export plan |
| Conditional size escalation | Ultralytics YOLO Medium | Same integration with more capacity and resource demand | only if Small fails a frozen warehouse-quality gate; repeat resource/export evaluation |
| Independent reference | RF-DETR core, Torchvision detector, or PekingU RT-DETR | Reduces vendor-specific conclusions and provides technical comparison paths | exact artifacts plus adapter/tracker/export feasibility |

P3-007 selected Ultralytics YOLO Small. Phase 4 should implement only that
approved starting path, keep a portable evaluation boundary, and consider
Medium only if Small fails a frozen quality gate.

### 11.2 Rejected/held paths

- **RF-DETR Plus:** excluded initially because core variants are sufficient for
  evaluation and Plus introduces a separate PML/platform-plan dependency.
- **YOLOX:** excluded from the shortlist because old release/MPS maintenance
  risk removes its main advantage over newer choices.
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
| M-STOP-01 | Current local `yolo11s.pt` has no provenance record or digest. | High; blocking new training reliance | YOLO base and required P3-006 comparison execution | Phase 4 registers and verifies the exact artifact |
| M-STOP-02 | The tracker implementation/configuration is not pinned. | High technical; blocking reproducible temporal evaluation | YOLO training/evaluation pipeline | Phase 4 selects, pins and records the tracker independently |
| M-STOP-03 | The selected data sources have not been acquired or characterized. | High; blocking training | every path | separately authorized acquisition plus exact manifests and P3-006 split controls |
| M-STOP-04 | No candidate has our export/Linux/warehouse evaluation evidence. | High technical; blocking release | final model-package release | P3-006 protocol and authorized Phase 4 evaluation |

## 12. Ticket acceptance

- The current path and six credible alternative families were assessed using
  current official sources; weak options were retained with reasons rather than
  silently omitted.
- Code, architecture/configuration, base weights, fine-tuned outputs,
  tracking, exports and deployment were not conflated.
- Technical fit covers required tasks, class extension, tracking, Mac/MPS,
  Linux/CUDA, export, reproducibility, maintenance and current adapter impact.
- The founder's fine-tuning hypothesis is supported in architecture-neutral
  form and corrected where a YOLO label format would create unnecessary
  lock-in.
- D3-002 is approved in favor of Ultralytics YOLO with Small as the starting
  size and Medium only as a conditional escalation. Exact artifact binding,
  tracker selection, evaluation, acquisition, and deployment remain later
  controls rather than open Phase 3 product decisions.
- No account, contact, quote, purchase, download, training,
  export, benchmark, integration, code/dependency/configuration change,
  deployment, or spend occurred.
