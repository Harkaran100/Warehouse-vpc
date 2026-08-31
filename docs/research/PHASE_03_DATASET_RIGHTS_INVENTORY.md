# Phase 3 — Warehouse Dataset and Annotation Rights Inventory

**Parent plan:**
[`../build/PHASE_03_CAPABILITY_RIGHTS_DEFINITION.md`](../build/PHASE_03_CAPABILITY_RIGHTS_DEFINITION.md)

**Capability input:**
[`../product/PHASE_03_CAPABILITY_MATRIX.md`](../product/PHASE_03_CAPABILITY_MATRIX.md)

**Model-stack input:**
[`PHASE_03_MODEL_STACK_ASSESSMENT.md`](PHASE_03_MODEL_STACK_ASSESSMENT.md)

**Decision register:**
[`../architecture/PHASE_03_DECISION_REGISTER.md`](../architecture/PHASE_03_DECISION_REGISTER.md)

**Ticket:** P3-005

**Version:** 1.1

**Date:** 2026-08-31

**Status:** P3-005 research complete; P3-007 approved the Addverb Warehouse,
LOCO v1, and SH17 technical starting stack for Phase 4 planning

## 1. Executive finding

There is no public, rights-clear dataset bundle that can responsibly supply the
ten-rule warehouse product. Public data can reduce the cost of a first model
experiment, but it cannot replace a later rights-cleared, fixed-camera
warehouse evaluation set.

Two sources are sufficiently documented to reach the founder decision gate:

1. **LOCO v1** is the strongest real warehouse box-detection source. It has
   5,593 annotated images across five logistics environments, 152,421 COCO-box
   annotations, useful forklift/pallet/pallet-truck/load-carrier classes, and a
   publisher-applied CC0 record. Its walking-camera capture, narrow ontology,
   likely adjacent-frame similarity, and limited environment count prevent it
   from serving as the untouched final test.
2. **NVIDIA PhysicalAI SDG-Warehouse (2026 RGB tier)** is the strongest
   rights-documented synthetic warehouse video source found. Its CC BY 4.0
   record, reproducible run/seed grouping, fixed overhead views, rare-event
   scenarios and explicit sim-to-real warning make it useful for gap analysis
   and controlled synthetic augmentation. The current release is roughly
   2.24 TiB and publishes RGB video plus run metadata; the advertised boxes,
   masks, depth and calibration artifacts are not yet released. It cannot
   prove real-camera performance.

Neither source covers PPE association, dock-door/guard states, open-world
obstruction, calibrated proximity/speed, pose, or pallet overhang adequately.
The most relevant real warehouse community dataset found on Roboflow has 8,301
images and the desired forklift/person/pallet classes, but it supplies no
source or capture-provenance description. Its displayed CC BY 4.0 selector is
not enough to establish that the uploader can license all media. It therefore
remains `LEGAL_REVIEW_REQUIRED`, outside the commercial shortlist.

The research recommendation before founder selection was consequently:

- start only with approved, exact-version portions of LOCO and/or the NVIDIA
  synthetic release after a separately authorized acquisition manifest;
- keep a framework-neutral, COCO-like canonical annotation/rights manifest and
  generate trainer-specific COCO or YOLO views from it;
- commission or commercially license a small, independently held-out,
  fixed-camera warehouse set through a provider that warrants capture,
  participant, annotation and trained-output rights;
- use an external labelling provider under a data-processing/confidentiality
  agreement rather than assuming founder labelling; and
- select the first ten presets partly by what can be evaluated honestly, not by
  forcing unsupported datasets to fit attractive rules.

After reviewing the technical options, the founder approved Addverb Warehouse,
LOCO v1, and SH17 as the starting sources for the YOLO training path. Section
1.1 records how that direction affects the plan without changing the
source-specific research facts above. D3-003 is now `APPROVED` as a technical
planning direction.
No dataset, media, annotation, model or weight was downloaded, copied,
transformed, accepted or purchased.

### 1.1 Founder-approved technical training stack

The initial Phase 4 data plan should evaluate these three sources together:

1. **Addverb Warehouse** is the primary broad warehouse source for `person`,
   `forklift`, `pallet`, `pallet jack`, `cart`, `AMR`, and `ladder` examples.
2. **LOCO v1** reinforces logistics-equipment coverage with more extensively
   documented `forklift`, `pallet truck`, `pallet`, `small load carrier`, and
   `stillage` boxes across five logistics environments.
3. **SH17** supplies the initial PPE/body-part source for people, helmets,
   vests, gloves, shoes, and related visible-item experiments.

This is a technical source selection, not authority to merge every image or
train immediately. Phase 4 must still bind exact source versions and digests,
normalize class names, preserve source/sequence groups, identify augmented and
near-duplicate images, audit label consistency, and keep all three sources out
of the untouched real fixed-camera final test. NVIDIA synthetic warehouse data
remains an optional later augmentation/gap-analysis source, not part of this
initial three-source stack.

## 2. Boundary and interpretation rules

Sources were checked on **2026-08-30**. Canonical publisher records, official
dataset cards, repository licences and original papers were preferred. A
marketplace label or search result was treated as discovery context unless the
publisher record also established provenance.

This is an engineering and rights inventory, not legal advice. A Creative
Commons licence can grant copyright permissions, but it does not itself prove
that the person applying it owns every upstream image, annotation or consent.
It also does not erase privacy, publicity, moral, trademark or personal-data
rights. Creative Commons' own [CC0 deed](https://creativecommons.org/publicdomain/zero/1.0/)
and [CC BY 4.0 deed](https://creativecommons.org/licenses/by/4.0/) make those
limitations explicit.

The following rules govern every disposition:

- media, annotations, metadata, repository code and bundled weights are
  separate works unless an authoritative record clearly covers them together;
- public visibility and technical downloadability are not permission;
- `CC BY` requires a durable attribution/change record; `CC BY-SA` permits
  commercial adaptation but adds ShareAlike obligations whose effect on
  training outputs requires legal review; `NC` is incompatible with the
  intended proprietary commercial path;
- no source with absent, contradictory, non-commercial or unverified upstream
  rights enters the commercial training shortlist;
- identifiable-worker footage receives privacy/publicity review even when the
  publisher states that workplace permission was obtained;
- pre-existing train/validation/test labels are hints, not our split authority;
  source, scene, sequence, camera, run, seed and near-duplicate groups control
  the eventual split; and
- a public benchmark used during model selection cannot later be renamed the
  untouched final test.

## 3. Targeted data needs

The search was bounded to the P3-003 model packages and decision-relevant
candidate rules.

| Data need | Candidate pressure | Required label shape | Minimum scene/negative coverage |
|---|---|---|---|
| People and powered warehouse vehicles | P-01, P-03–P-07, P-11, P-22 | boxes, class, sequence tracks; calibration only for metric claims | overhead/oblique fixed views; forklifts, pallet jacks, people; occlusion, parked vehicles, empty aisles, adjacent non-vehicle equipment |
| Pallets, trailers and load units | P-02, P-18–P-21 | boxes or masks, tracks and visible load/state labels | empty/loaded/stacked/occluded pallets, docks with and without trailers, packaging/rack negatives |
| PPE and person association | P-10 | per-item boxes/attributes, wearer association and visibility/not-observable labels | helmets/vests plus genuinely missing items; occlusion, tiny items, visitors, similar clothing, regional/site variation |
| Dock, egress, guard and scene state | P-08, P-09, P-12 | component masks/boxes and explicit state combinations | every visible component combination; open/closed/blocked/clear and hard false-clear negatives |
| Tracking and temporal rules | P-02–P-07, P-19–P-22 | continuous sequences, object IDs, event start/end and camera/source grouping | long occlusion, entries/exits, crowding, stops, repeat crossings and source interruptions |
| Pose and load geometry | P-14, P-18 | keypoints/pose or masks plus task/load context | warehouse viewpoints, handling objects, partial visibility and expert-labelled uncertainty |
| Calibration-dependent facts | P-05, P-11 | synchronized frames plus independent distance/speed/ground-plane reference | varied positions/depths and recorded reference error; image-only labels are insufficient |

## 4. Decision shortlist

| Source | Status | Permitted recommendation now | Primary limitation |
|---|---|---|---|
| LOCO v1 | `QUALIFIED_FOR_DECISION` | Candidate training/validation and gap-analysis source for forklifts, pallet trucks, pallets and load carriers | only five environments; walking-camera capture; adjacent-frame/source leakage risk; no people/PPE/dock states |
| NVIDIA PhysicalAI SDG-Warehouse, pinned 2026 RGB revision | `QUALIFIED_FOR_DECISION` | Candidate synthetic augmentation and temporal/scenario gap analysis | synthetic domain gap; huge transfer/storage footprint; dense label artifact tier not released |
| Open Images V7, exact per-image subset only | `LEGAL_REVIEW_REQUIRED` | Possible source discovery for generic people/vehicles/items after per-image rights verification | Google disclaims image-licence verification; web imagery does not establish warehouse fit |
| Addverb Technologies Warehouse on Roboflow | `LEGAL_REVIEW_REQUIRED` | High-priority later provenance inquiry; no use now | excellent ontology but no capture/source/consent/quality description |
| 6D-ViCuT | `LEGAL_REVIEW_REQUIRED` | Possible box-tracking/occlusion gap source | real operator/privacy review; reconstructed packing area; unusual RGB-D/head-mounted emphasis |
| TRUDI | `LEGAL_REVIEW_REQUIRED` | Possible trailer/container gap source | ShareAlike interpretation; mostly port, aerial and mobile views rather than fixed warehouse CCTV |
| Mendeley PPE v6 | `LEGAL_REVIEW_REQUIRED` | Possible PPE source only if every upstream component is reconstructed and cleared | combines GitHub, Kaggle, Roboflow and new photos without an item-level source/rights manifest |
| All other reviewed sources | `EXCLUDED` for current proprietary shortlist | Research context only | non-commercial, no licence, conflicting provenance, task mismatch or excessive uncertainty |

`QUALIFIED_FOR_DECISION` is not acquisition approval. Only the founder can set
`APPROVED_FOR_LATER_ACQUISITION`, and acquisition still requires a later
authorized action with exact version, digest, terms and storage cost.

## 5. Candidate qualification records

### DS-01 — LOCO: Logistics Objects in Context

| Field | Record |
|---|---|
| Publisher/version/source | Technical University of Munich Chair of Materials Handling, Material Flow, Logistics; LOCO v1 repository and linked archive; [canonical repository](https://github.com/tum-fml/loco), [original paper](https://mediatum.ub.tum.de/download/1578845/1578845.pdf) |
| Stated owner/licensor | Repository maintained by Christopher Mayershofer and TUM project authors; exact future archive must retain the publisher record |
| Media rights | Repository describes “the dataset” under CC0 1.0 and links the annotated media archive. Later acquisition must verify that the downloaded archive carries the same dataset/version/licence record and inventory any third-party marks or people. |
| Annotation/metadata rights | COCO-format annotations are in the CC0 repository; no separate restriction stated. |
| Code | No training pipeline is required by this recommendation; any helper code must receive its own digest/licence inventory. |
| Bundled weights | None required or qualified. |
| Commercial/adaptation/redistribution | CC0 permits commercial copying, modification and redistribution without permission; CC0 gives no warranty and does not clear third-party/privacy rights. Scholarly citation remains required by project policy even where not legally mandatory. |
| Coverage/quality | 37,988 images from five logistics environments; 5,593 manually annotated images and 152,421 instances; forklift, pallet truck, pallet, small load carrier and stillage boxes in COCO format. Capture was performed while walking with low-cost cameras. |
| Leakage/limitations | Adjacent frames and repeated objects/environments can inflate random-image splits. Group by original sequence/environment and run near-duplicate checks. It lacks person, PPE, trailer/dock-state, track-ID, pose and calibration labels. |
| Intended use | Training/validation and gap analysis for M-WH-01/M-WH-02; never the sole source or untouched final test. |
| Status | `QUALIFIED_FOR_DECISION`; later archive identity, digest, privacy/mark review and acquisition approval required. |

### DS-02 — NVIDIA PhysicalAI SDG-Warehouse

| Field | Record |
|---|---|
| Publisher/version/source | NVIDIA, 2026, exact Hugging Face revision `a71871bc...`; [official dataset card](https://huggingface.co/datasets/nvidia/PhysicalAI-WorldModel-Synthetic-Warehouse-Operations-Scenes/blob/a71871bc1cbef57e6ba7d06b531a109e3508900a/README.md) |
| Media rights | Dataset card designates the synthetic RGB video tier CC BY 4.0. |
| Annotation/metadata rights | Run/camera Parquet metadata is included under the dataset-level CC BY 4.0 record. The advertised depth, masks, 2D/3D boxes and camera artifacts are not part of the current release and therefore are not qualified. |
| Code | Isaac Sim/generation code and WebDataset tooling are not included in this data-rights recommendation; inventory them independently if later used. |
| Bundled weights | None qualified. |
| Commercial/adaptation/redistribution | CC BY 4.0 permits commercial sharing/adaptation with attribution, licence link and change indication. No real-person privacy issue is present in synthetic pixels. |
| Coverage/quality | About 123,000 clips/412 hours, 1920×1080 at 30 fps, five-to-ten synchronized views per run, deterministic seeds; forklift–human near miss, warehouse fire/evacuation, forklift–shelf collision and box pickup. Includes ceiling CCTV-like views. |
| Leakage/limitations | Split by simulation seed/run and keep every camera/derivative from one run together. One layout family, procedural motion and rendered appearance create a material sim-to-real gap. The current RGB tier is ~2.24 TiB, so cost/storage selection must be deliberate. |
| Intended use | Synthetic augmentation, scenario/negative construction and temporal gap analysis; not real-camera final test or safety evidence. |
| Status | `QUALIFIED_FOR_DECISION` for a bounded scenario/revision subset after later acquisition/cost approval. |

### DS-03 — Open Images V7

| Field | Record |
|---|---|
| Publisher/version/source | Google LLC; V7 (2022); [official description/licence](https://storage.googleapis.com/openimages/web/factsfigures_v7.html), [downloads/formats](https://storage.googleapis.com/openimages/web/download_v7.html) |
| Media rights | Images are listed as CC BY 2.0, but Google expressly makes no representation or warranty about each image's licence and directs users to verify every image. |
| Annotation/metadata rights | Google licenses annotations under CC BY 4.0. Human-verified and machine-generated labels must remain distinguishable. |
| Code | Dataset download/conversion code is a separate dependency and is not qualified here. |
| Bundled weights | None qualified. |
| Commercial/adaptation/redistribution | Potentially possible only for a manifest of individually verified media with preserved creator attribution and change history. Annotation permission does not cure media uncertainty. |
| Coverage/quality | Very broad web imagery: 16M boxes across 600 boxable classes on about 1.9M images plus other label types. It can provide generic people/vehicle/item diversity and hard negatives, but no warehouse representativeness follows from class membership. |
| Leakage/limitations | URL/source duplicates and derivative images require perceptual/source grouping. Machine labels have known false positives. Public validation/test data is not an untouched product test once inspected. |
| Intended use | Conditional generic pretraining/validation source discovery only; exact warehouse-relevant class and per-image rights inventory required first. |
| Status | `LEGAL_REVIEW_REQUIRED`; no blanket Open Images acquisition or use. |

### DS-04 — Mendeley Dataset of Personal Protective Equipment, version 6

| Field | Record |
|---|---|
| Publisher/version/source | Mei-Ling Huang and Ying Cheng; Mendeley Data v6, DOI `10.17632/zkzghjvpn2.6`; [canonical record](https://data.mendeley.com/datasets/zkzghjvpn2/6) |
| Media rights | Dataset page displays CC BY 4.0 for the release, but states that media came from GitHub, Kaggle, Roboflow and real-life photographs without an item-level upstream source/rights manifest. |
| Annotation/metadata rights | YOLO labels and dataset metadata are presented under the dataset-level CC BY record; provenance uncertainty remains attached to derived annotations. |
| Code | None qualified. |
| Bundled weights | None qualified. |
| Commercial/adaptation/redistribution | CC BY permits commercial adaptation if the licensor had authority. Mixed upstream sources prevent an engineering conclusion that the release can license every image. |
| Coverage/quality | 2,286 640×640 images for helmet and reflective-vest/undershirt detection; construction/industrial focus, not a documented fixed warehouse-camera set. |
| Leakage/limitations | Upstream overlap with Roboflow/Kaggle/GitHub sources and augmented copies is likely and cannot be grouped without a source manifest. No wearer-association, visibility or complete missing-item semantics are documented. |
| Intended use | Possible PPE discovery source after provenance reconstruction; not training/test input now. |
| Status | `LEGAL_REVIEW_REQUIRED`; outside the commercial shortlist. |

### DS-05 — SH17 PPE dataset and bundled weights

| Field | Record |
|---|---|
| Publisher/version/source | Hafiz Mughees Ahmad and Afshin Rahimi; 2024; [official repository](https://github.com/ahmadmughees/SH17dataset) |
| Media rights | Images are obtained from Pexels URLs and remain subject to Pexels restrictions, including identifiable-person and endorsement/use constraints described by the publisher. |
| Annotation/metadata rights | Dataset is expressly CC BY-NC-SA 4.0; commercial use is prohibited and adaptations carry ShareAlike. |
| Code | No repository-wide software licence file was located; snippets/dependencies do not create dataset permission. |
| Bundled weights | YOLOv8/v9/v10 weights are provided, were trained with Ultralytics, and have no separate commercial trained-output grant; they inherit both data and framework uncertainty. |
| Coverage/quality | 8,099 images/75,994 instances; 17 PPE/body-part classes including person, helmet, vest, gloves, shoes and small face/ear items. Diverse stock-style industrial/construction imagery rather than fixed warehouse CCTV. |
| Leakage/limitations | URL-derived stock media may overlap other PPE collections and lacks site/sequence groups. Small-object counts do not prove person-item association quality. |
| Intended use | Research context only. |
| Status | `EXCLUDED` from proprietary training, validation, testing and weights. Written commercial permission plus upstream-media and Ultralytics review would be a new decision path. |

### DS-06 — Video Dataset for Safe and Unsafe Behaviours

| Field | Record |
|---|---|
| Publisher/version/source | Oğuzhan Önal and Emre Dandıl; Mendeley Data v1, DOI `10.17632/xjmtb22pff.1`; [canonical dataset](https://data.mendeley.com/datasets/xjmtb22pff/1), [original article](https://pmc.ncbi.nlm.nih.gov/articles/PMC11367630/) |
| Media rights | Real security-camera footage from one Turkish production facility; article says company/employee permissions were obtained for use in academic studies. The article/dataset is published under CC BY-NC, not a commercial grant. |
| Annotation/metadata rights | Eight safe/unsafe clip-level behavior classes follow the same non-commercial release boundary. No box/track ground truth is described. |
| Code | Not required/qualified. |
| Bundled weights | None qualified. |
| Coverage/quality | 691 1080p/24fps clips from two fixed IP cameras: walkway use, authorized intervention, panel-cover state, carrying and forklift overload. Useful semantic inspiration but narrow site and staged/selected class boundary. |
| Leakage/limitations | All clips originate from one facility and two cameras; split by original continuous recording/day/camera. Behavior names encode broad judgements that do not match the objective P3 rule contracts. |
| Intended use | Research/context only. |
| Status | `EXCLUDED` for commercial use due non-commercial terms and academic-use permission scope. |

### DS-07 — Ultralytics Construction-PPE

| Field | Record |
|---|---|
| Publisher/version/source | Ultralytics, dataset version 1.0.0; [official documentation](https://docs.ultralytics.com/datasets/detect/construction-ppe) |
| Media rights | Official page applies AGPL-3.0 at dataset level but does not publish an item-level capture/source/participant provenance manifest. |
| Annotation/metadata rights | 11-class YOLO annotations are under the stated AGPL-3.0 dataset licence. |
| Code | Download configuration is part of the separately reviewed Ultralytics AGPL/commercial stack. |
| Bundled weights | None qualified by this dataset record; example YOLO weights belong to P3-004's model analysis. |
| Commercial/adaptation/redistribution | The page calls the dataset commercially usable with attribution, while AGPL obligations remain incompatible with the intended closed proprietary path absent legal/commercial resolution. |
| Coverage/quality | 1,416 construction images/11,521 reviewed boxes; helmet, gloves, vest, boots, goggles, person and several “no item” labels. “No vest” is absent. Construction is not warehouse camera evidence. |
| Leakage/limitations | Small source; missing-item classes can encode annotation policy rather than visible association/absence semantics. No source grouping or independent rights provenance is published. |
| Intended use | None in the current proprietary shortlist. |
| Status | `EXCLUDED`; reconsider only inside an approved Ultralytics commercial/legal path with media provenance. |

### DS-08 — Addverb Technologies Warehouse dataset on Roboflow Universe

| Field | Record |
|---|---|
| Publisher/version/source | Addverb Technologies uploader; one version, published 2023; [canonical Universe page](https://universe.roboflow.com/addverb-technologies/warehouse-ijyxt) |
| Media rights | Page displays CC BY 4.0 but publishes no description, capture source, owner chain, people consent or item-level attribution. Roboflow is the hosting publisher, not evidence that every upstream copyright belongs to the uploader. |
| Annotation/metadata rights | Object-detection annotations are displayed under the selected CC BY 4.0 licence; exact format/version/export terms require later authorized access. |
| Code | Hosted inference examples are unrelated and not required. |
| Bundled weights | Page lists no models. |
| Commercial/adaptation/redistribution | Potentially attractive if written provenance and licensor authority are established; current public metadata is insufficient. |
| Coverage/quality | 8,301 images; seven highly relevant classes: forklift, person, pallet, cart, ladder, AMR and pallet jack. No dataset description or quality method is published. |
| Leakage/limitations | Unknown source/scene/camera/sequence/augmentation structure makes leakage control and representativeness impossible to assess. Potential overlap with other community datasets is unknown. |
| Intended use | Highest-priority later rights/provenance inquiry; no current data use. |
| Status | `LEGAL_REVIEW_REQUIRED`; outside shortlist until written source/rights/quality evidence exists. |

### DS-09 — 6D-ViCuT manual-packing dataset

| Field | Record |
|---|---|
| Publisher/version/source | Universidad del Valle/Universidad de Los Andes authors; Dryad 2025 release, DOI `10.5061/dryad.jq2bvq8dv`; [dataset](https://datadryad.org/dataset/doi:10.5061/dryad.jq2bvq8dv), [Dryad reuse policy](https://datadryad.org/help/guides/reuse) |
| Media rights | Dryad publishes datasets under CC0 and requires submitters to represent sufficient rights. Real recordings include an operator; CC0 does not clear that person's privacy/publicity rights. |
| Annotation/metadata rights | Same CC0 repository boundary; synchronized RGB-D, pose, point-cloud, MoCap and box/session metadata. |
| Code | Included conversion scripts must be separately inventoried if used. |
| Bundled weights | None qualified. |
| Commercial/adaptation/redistribution | Copyright permission is strong; participant consent scope and biometric/pose-data handling need privacy/legal review before commercial processing. |
| Coverage/quality | 28 sessions, 1–5 minutes each, 6–18 cuboid boxes, one reconstructed packing zone, fixed Kinect plus head-mounted RGB-D and MoCap; controlled occlusion, texture, size and operator-speed factors. |
| Leakage/limitations | Split by full session and box/source identity. Task is 6D cuboid tracking/packing, not warehouse CCTV forklift/person/PPE detection. Head-mounted data differs from product viewpoint. |
| Intended use | Tracking/occlusion/packing gap analysis only after privacy/legal clearance. |
| Status | `LEGAL_REVIEW_REQUIRED`. |

### DS-10 — TRUDI transportation-unit dataset

| Field | Record |
|---|---|
| Publisher/version/source | University of Hamburg/InteGreatDrones authors; 2025; [official repository](https://github.com/egulsoylu/trudi) |
| Media rights | Dataset is expressly CC BY-SA 4.0. |
| Annotation/metadata rights | Detection/instance-segmentation/text annotations are included in the dataset-level ShareAlike statement. |
| Code | TITUS code/configuration and OpenMMLab dependencies require a separate software inventory. |
| Bundled weights | Optional linked weights are not qualified and are unnecessary for the dataset decision. |
| Commercial/adaptation/redistribution | CC BY-SA permits commercial use with attribution and ShareAlike. Whether model outputs/weights or private annotation derivatives trigger ShareAlike in the intended workflow requires legal review. |
| Coverage/quality | 733 densely annotated inland-port images/35,034 instances from UAV, smartphone, action-camera and DSLR views; containers, tank containers and trailers plus text/logo labels. |
| Leakage/limitations | Group by capture event/date/transport unit and viewpoint. Port, aerial and handheld scenes are a weak proxy for fixed loading-dock cameras. Small image count and identity/text emphasis exceed current product need. |
| Intended use | Trailer/container gap analysis after legal review; not primary warehouse training/final test. |
| Status | `LEGAL_REVIEW_REQUIRED`. |

### DS-11 — TalTech synthetic warehouse equipment videos

| Field | Record |
|---|---|
| Publisher/version/source | TalTech Data Repository, v1/DOI `10.48726/e9wxe-qpv69`; [canonical record](https://data.taltech.ee/records/e9wxe-qpv69) |
| Media rights | Record is public/open but its Rights/License field is blank. Downloadability is not a licence. |
| Annotation/metadata rights | The viewed video record provides synchronized synthetic videos and checksums, but no licence or box/track annotation grant. Related camera/model records must be evaluated independently. |
| Code | Related project repository does not license the data by implication. |
| Bundled weights | A linked model collection exists but is not qualified. |
| Coverage/quality | Five synchronized views of a forklift moving/depositing/picking pallets; highly relevant to tracking and pallet state but one synthetic scenario. |
| Leakage/limitations | Every synchronized view is one group; no camera may cross splits. One scripted scene cannot establish diversity or negative performance. |
| Intended use | Discovery context only. |
| Status | `EXCLUDED` until an explicit rights record is published or written permission is reviewed. |

### DS-12 — MOTChallenge/MOT17

| Field | Record |
|---|---|
| Publisher/version/source | MOTChallenge; [official site and licence](https://motchallenge.net/) |
| Media/annotation/metadata rights | Datasets are CC BY-NC-SA 3.0; component sequences also require source-paper attribution. |
| Code/weights | Evaluation code and tracker outputs are separate; none is needed or qualified here. |
| Coverage/quality | Strong person tracking benchmark with crowded, moving/static, indoor/outdoor sequences and track IDs, but no warehouse vehicles or warehouse-camera task. |
| Leakage/limitations | Non-commercial/ShareAlike and scene mismatch dominate; its test server is also a public benchmark, not our untouched product test. |
| Intended use/status | Research-method context only; `EXCLUDED`. Re-identification remains prohibited regardless of dataset. |

### DS-13 — COCO and Objects365 generic detection data

| Field | Record |
|---|---|
| Publisher/version/source | COCO Consortium/[official site](https://cocodataset.org/); Megvii Objects365/[official dataset site](https://www.objects365.org/) |
| Media rights | COCO images and Objects365 images originate from third-party web sources and require image-level/source-term analysis. No current canonical Objects365 licence grant was located in this review. |
| Annotation/metadata rights | COCO's separately published API code is BSD-like; that software licence is not a media/annotation licence. The reviewed official Objects365-facing material did not establish a complete canonical annotation/media grant. |
| Code | [COCO API licence](https://github.com/cocodataset/cocoapi/blob/master/license.txt) covers the API code only. Ultralytics dataset YAML files inherit Ultralytics' separate AGPL boundary. |
| Bundled weights | COCO/Objects365-pretrained weights are model artifacts; P3-004 requires exact artifact/training-data provenance and does not clear them through dataset names. |
| Coverage/quality | Large generic box vocabularies useful for people/vehicles/items; not fixed-camera warehouse evidence and not a direct source for most scene/rule labels. |
| Leakage/limitations | Widely reused web images and pretrained weights create hidden overlap risk. Exact source IDs and perceptual hashes are mandatory if a later legal review permits a subset. |
| Intended use/status | Existing-base provenance/legal analysis only; `EXCLUDED` from new Phase 4 acquisition unless a later exact subset obtains complete primary rights evidence. |

### DS-14 — Other reviewed but excluded sources

| Source | Components/status | Reason for exclusion |
|---|---|---|
| Amazon Bin Image Dataset | Media/JSON metadata under CC BY-NC-SA 3.0; no weights | `EXCLUDED`: non-commercial/ShareAlike and robot-bin close-up viewpoint; no person/forklift/rule labels. [Official AWS Registry record](https://registry.opendata.aws/amazon-bin-imagery/) |
| Community dock datasets on Roboflow | Platform-selected licences/annotations; upstream media ownership unknown | `EXCLUDED` pending provenance: small uploader datasets with no authoritative capture/rights/quality record cannot support dock-state claims. |
| Helmet port dataset on Zenodo | Page narrative says CC BY 4.0 but Rights field is blank; compiled from Roboflow and unspecified partial datasets | `EXCLUDED`: contradictory/incomplete rights record and derivative/augmentation leakage. [Zenodo record](https://zenodo.org/records/17698258) |
| LiDAR warehouse datasets | Point clouds and 3D boxes; repository terms vary | `EXCLUDED` from RGB fixed-camera plan because modality/task mismatch; their labels do not establish RGB detector rights or performance. |

## 6. Rights and provenance obligations for any later acquisition

Every approved source must enter Phase 4 through an immutable manifest, never
through an unrecorded trainer download. The manifest must contain:

- dataset record ID, canonical publisher, exact version/revision/DOI, retrieval
  date, original archive names, sizes and cryptographic digests;
- accepted terms reference and approver, or confirmation that no click-through
  terms were required; never credentials or private terms in Git;
- separate media, annotation, metadata, code and weight licences and notices;
- source/capture/creator IDs and required attribution/change records at the
  lowest available level;
- allowed internal training, evaluation, model-output use, redistribution and
  deletion/withdrawal treatment;
- personal-data, worker-consent, geography, sensitive-location, trademark and
  publicity review disposition;
- original class ontology, annotation task/format, documented quality process,
  source splits and known caveats;
- lineage for every conversion, relabel, crop, augmentation or synthetic
  derivative; and
- group IDs for source, facility/layout, camera, sequence/run, object/identity,
  simulation seed and perceptual-near-duplicate family.

Canonical storage should preserve pixel coordinates, boxes/masks/keypoints,
track/event identities, visibility/uncertainty and rights lineage in one
versioned COCO-like manifest. Tested converters may emit YOLO text or another
trainer format. A convenient download format must not bind the company to one
model framework.

## 7. Coverage gaps and later acquisition paths

### 7.1 Gaps after the qualified shortlist

| Gap | Why public candidates do not close it | Later safe path |
|---|---|---|
| Real fixed-camera people/forklifts with tracks | LOCO is walking-camera and has no person tracks; synthetic video cannot prove real behavior | commission/licence multi-camera warehouse sequences with track IDs and participant/workplace releases |
| PPE per-person association and visibility | public PPE sources are non-commercial or provenance-unclear and mostly construction/stock imagery | rights-warranted PPE capture/label package with `present`, `missing`, `not visible`, wearer association and hard negatives |
| Dock door/trailer/guard combinations | TRUDI is port/mobile and public dock sets lack provenance | staged or commercially licensed fixed-dock data containing every observable state combination |
| Egress/path obstruction and false-clear negatives | open-world “clear” cannot be learned from positive object lists alone | scenario-designed negative/uncertain labels and coverage masks; narrow the product claim if data remains insufficient |
| Calibrated proximity/speed/stop | boxes do not provide physical truth | controlled sequences with measured ground truth, calibration targets and reference error |
| Pose/manual lift and visible overhang | no qualified warehouse-specific pose/load-geometry source | separately scoped expert annotation and segmentation/pose capture; keep presets on `HOLD` until available |
| Untouched final test | public sources are known, narrow and likely reused in base weights | commission or license a segregated release held by a data custodian; do not expose it to training/tuning staff |
| Difficult normal/negative operations | safety collections over-sample incidents | require long nominal-operation samples, empty scenes, occlusion and look-alike equipment in every procurement |

### 7.2 External data/labelling service requirements

The founder is not expected to record and label the corpus personally. A later
quote/RFP can combine a rights-cleared capture/licensing provider with an
external annotation service. It must require:

- a written chain of title and authority to license commercial ML training,
  evaluation, derived annotations and proprietary trained outputs;
- facility and participant releases, privacy/geography controls, retention and
  deletion terms, breach handling and subcontractor disclosure;
- no provider reuse of company/customer media or labels to train unrelated
  models without explicit approval;
- objective ontology instructions, dual-pass review/adjudication, annotator
  agreement/error sampling and an accepted gold-set audit;
- source/sequence/camera/duplicate IDs and delivery of original, corrected and
  adjudicated labels without collapsing uncertainty;
- a segregated untouched-test service or blind evaluation option;
- export in the canonical manifest plus COCO/YOLO conversion, with no hosted
  platform lock-in; and
- quotes separated into licence/media, capture, annotation, quality review,
  secure transfer/storage and ongoing refresh. Every category remains
  `QUOTE_REQUIRED`; no budget is approved here.

Customer footage is not the default solution. If a future pilot offers footage,
that requires a separate customer agreement, privacy/security review and
purpose limitation; it cannot retroactively fill Phase 4's independent test.

## 8. P3-007 approved D3-003 disposition

Phase 4 planning will start with Addverb Warehouse, LOCO v1, and SH17. Before
any training run, Phase 4 must:

1. bind exact source versions and digests;
2. record immutable source manifests and preserve source/sequence groups;
3. normalize class names and annotation formats into one canonical ontology;
4. detect and quarantine augmented, derivative, and near-duplicate samples;
5. audit label consistency and document excluded or uncertain annotations; and
6. keep all three sources out of the untouched real fixed-camera final test.

NVIDIA synthetic warehouse data is an optional later augmentation or
gap-analysis source only when a named uncovered scenario justifies it. Dock
state, physical-distance/speed, pose, overhang, and an independent real
fixed-camera final test still require additional evidence; the initial three
sources must not be stretched to support claims they cannot measure.

The technical selection does not itself acquire, combine, transform, train on,
or spend money on any dataset.

## 9. P3-005 acceptance check

- Search was constrained by the P3-003 model-task matrix rather than dataset
  popularity.
- Every recommended candidate separates media, annotations, metadata, code and
  weights.
- Current primary publisher/licence sources are linked with access date.
- Non-commercial, no-licence, conflicting and unclear-provenance sources are
  excluded or blocked for legal review.
- Warehouse relevance, viewpoint, ontology, quality, negative coverage,
  privacy and duplicate/leakage limits are explicit.
- Training, validation, gap-analysis and final-test uses remain distinct.
- Later paid data and external labelling are defined as rights/quality
  requirements and quote categories, not purchases or vendor commitments.
- No dataset content, account, accepted term, personal data, private quote,
  credential, model artifact or external state entered the project.
