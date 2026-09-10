# Phase 4 Exact-Data Characterization

**Status:** `HISTORICAL_SUPERSEDED`; this report remains exact for the former
Addverb/LOCO/SH17 input set, but SH17 was deleted and replaced by admitted
Construction-PPE on 2026-09-10. P4-010A/P4-010B and P4-011A must publish the
current replacement evidence before training or later gates.

## 1. Purpose and boundary

This document intentionally retains the old measured facts and artifact
digests as an audit trail. They must not be read as current Construction-PPE
facts or current Phase 4 training readiness.

P4-010 measures objective, machine-verifiable facts from the exact inputs
admitted by P4-009. It does not decide canonical label mappings, infer camera or
time relationships, judge warehouse relevance, qualify negative examples, or
claim model-task coverage.

The authoritative annotation representations in this pass are:

- Addverb Warehouse: publisher YOLO detection labels;
- LOCO: publisher COCO detection JSON bound separately to the admitted media
  archive; and
- SH17: publisher Pascal VOC XML. Its parallel YOLO files are checked only for
  file and row-count consistency and are not double-counted as annotations.

All annotation coverage remains `UNKNOWN`. An unannotated region, an empty
record, or media absent from an annotation document is not automatically a
negative example.

## 2. Reproducibility record

The complete scan ran twice with network access denied. Both runs produced the
same immutable identities:

| Artifact or policy | SHA-256 / size |
|---|---|
| Safe aggregate report | `a79196c41ad32bbe8dae1c3197257ebfa5fbfbb52d411196ca4fcd63a25a5d2c` / 8,862 bytes |
| Protected path-free per-record detail | `6bf26d8211225ef0ce3654b68ee2e8a1eb7e2fdd714fe50d872c340868214417` / 26,396,623 bytes |
| Runner bundle | `06a3f03403a603c43f1ab7a3c2e2e76a4cb444ee26b39aa157ed5e342c3dbd6c` |
| Counting policy | `47da8e241bf2e99b516433da7fa30f93cadeaa2e023620e3625a84303ec8f2c7` |
| Deny-network profile | `80de7c41c4cac0234db39d259c29450b17c4e5768f24bc7dd9f9f8c75d2c12a3` |

The report and protected detail are content-addressed, owner-only files outside
Git. The scanner reverified every admitted source and extracted inventory both
before and after measurement. A failed or interrupted scan cannot emit partial
totals as `COMPLETE`.

The runner bundle binds the canonical isolated entry point, all repository
modeling and contract sources loaded by the run, `pyproject.toml`, `uv.lock`,
the interpreter binary/platform identity, and the installed versions of
Pydantic, Pydantic Core, PyYAML and RFC 8785. The parent and deny-network child
load project modules directly from source without consulting bytecode caches,
record the digest of the bytes actually compiled, and verify that every loaded
project module still matches its canonical runner-bound repository file.

## 3. Exact source totals

| Source | Media | Annotation records | Declared annotations | Strict adapter result | Empty records |
|---|---:|---:|---:|---:|---:|
| Addverb Warehouse | 21,392 | 21,392 | 50,636 | 21,392 accepted; 0 rejected | 0 |
| LOCO | 5,593 | 5,097 | 151,428 | 5,097 accepted; 0 rejected | 0 |
| SH17 | 8,099 | 8,099 | 75,994 | 8,097 accepted; 2 rejected | 0 |

LOCO's additional 496 admitted images are absent from its exact annotation
document. They remain explicitly `unreferenced`; they are neither labeled
training samples nor proven negatives.

SH17 has two source annotations whose boxes extend beyond their declared image
boundaries. The scanner preserves both literal labels and the valid annotations
in those records, records exactly two invalid boxes, and does not clip or
normalize them. Any later conversion or training disposition remains a separate
decision.

## 4. Literal label totals

These names are publisher literals, not approved canonical mappings.

### Addverb Warehouse

| Label | Count |
|---|---:|
| `AMR` | 5,194 |
| `cart` | 443 |
| `forklift` | 10,555 |
| `ladder` | 2,217 |
| `pallet` | 12,722 |
| `palletjack` | 9,513 |
| `person` | 9,992 |

### LOCO

| Label | Count |
|---|---:|
| `forklift` | 598 |
| `pallet` | 120,445 |
| `pallet_truck` | 2,827 |
| `small_load_carrier` | 22,151 |
| `stillage` | 5,407 |

### SH17

| Label | Count |
|---|---:|
| `ear` | 7,730 |
| `ear-mufs` | 318 |
| `face` | 8,950 |
| `face-guard` | 134 |
| `face-mask-medical` | 670 |
| `foot` | 759 |
| `glasses` | 1,945 |
| `gloves` | 2,790 |
| `hands` | 15,850 |
| `head` | 11,985 |
| `helmet` | 927 |
| `medical-suit` | 157 |
| `person` | 13,802 |
| `safety-suit` | 240 |
| `safety-vest` | 530 |
| `shoes` | 4,560 |
| `tools` | 4,647 |

## 5. Dimensions and exact duplicates

| Source | Image dimensions | Valid boxes | Exact media duplicates | Exact annotation-payload duplicates |
|---|---|---:|---|---|
| Addverb Warehouse | one size, 640×640 | 50,636 | 285 groups / 285 redundant images, all within publisher train | 3,170 groups / 17,455 redundant label files; 304 groups cross publisher partitions |
| LOCO | five sizes; width 640–1,920, height 480–1,080 | 151,428 | none among all 5,593 images | none among 5,097 canonical per-image records |
| SH17 | 2,743 sizes; width 1,335–8,192, height 1,002–8,192 | 75,992 | none | none |

Box width, height and area ranges are retained as relative integer
parts-per-million under the frozen counting policy. The safe report also retains
frame-edge-touch counts without treating an edge touch as an error.

## 6. Publisher structure and objective anomalies

Addverb's publisher split contains 19,795 train, 1,185 validation and 412 test
records. Its names have one consistent export-prefix pattern: 4,857 distinct
prefixes, 3,584 repeated prefixes and 305 prefix groups crossing publisher
partitions. The pattern is objective evidence only; P4-010 does not claim that
members are derivatives, consecutive frames, or leakage.

LOCO provides no train/validation/test field. Its media occupies five literal
publisher subset folders:

| Publisher subset | Media | Referenced | Unreferenced |
|---|---:|---:|---:|
| `subset-1` | 1,140 | 1,075 | 65 |
| `subset-2` | 1,109 | 1,070 | 39 |
| `subset-3` | 1,107 | 873 | 234 |
| `subset-4` | 1,231 | 1,202 | 29 |
| `subset-5` | 1,006 | 877 | 129 |

Those paths expose five top-level and 37 parent groups. The COCO `dataset_id`
has only one value across all referenced records, so it does not distinguish
the subsets. None of these keys is called a camera, sequence, time interval or
evaluation split.

Every LOCO annotation contains polygon segmentation that the detection adapter
does not consume, and 48 also declare `isbbox=false`. Those unsupported fields
remain visible. They are not silently treated as accepted model inputs.

SH17's publisher split lists exactly partition all 8,099 records into 6,479
train and 1,620 validation records. Publisher metadata contains 922 opaque
photographer groups; 205 span the two publisher partitions. That identity is a
dependency signal only, not proof of shared camera, scene or timing.

SH17 also records:

- 139 publisher-metadata dimension disagreements with the actual/VOC image
  dimensions;
- 18 manifest-authorized JPEG filename normalizations;
- 28 VOC records declaring depth one and 8,071 declaring depth three;
- 8,099 parallel YOLO files whose row totals agree with VOC; and
- two strict VOC adapter rejections for out-of-frame geometry.

## 7. What P4-010 proves—and does not prove

P4-010 proves complete, deterministic objective accounting for these exact
admitted artifacts under the recorded adapters and counting policy. It exposes
invalid, unsupported, duplicated, unreferenced and cross-publisher-partition
facts without mutating the sources.

It does not prove:

- semantic equivalence between any publisher label and the canonical ontology;
- that a repeated name, photographer or path group is a true dependency;
- absence of perceptually similar or related images;
- annotation completeness, label correctness, warehouse relevance or valid
  negatives;
- PPE-to-person association quality, temporal/tracking coverage, model-task
  coverage or blind-final fitness; or
- any model accuracy, training readiness or production performance claim.

P4-011's completed dependency analysis is recorded below. P4-012 later performs
the predeclared visual/semantic audit and publishes the gap matrix.

## 8. P4-011 evidence boundary

P4-011 analyzes dependencies without converting resemblance into invented
provenance. Its frozen policy uses four distinct dispositions:

- identical media bytes are `PROVEN` and automatically connected;
- byte-different files with identical complete decoded BGR pixels are
  `CONSERVATIVE` mechanical equivalents and automatically connected;
- the Addverb publisher export prefix, LOCO top-level publisher path and SH17
  publisher contributor identity are `SOURCE_PROVIDED` conservative split
  barriers; and
- bounded perceptual matches are `AMBIGUOUS` P4-012 review candidates only.

LOCO's 37 parent-path groups are retained as source-provided context, but the
five top-level groups already provide the more conservative split boundary.
Its single dataset ID is explicitly ignored: using it as an edge would merge
all 5,097 referenced LOCO records without evidence of one capture dependency.
Annotation-payload equality, filename adjacency and visual similarity do not
create automatic edges.

The mirror-aware candidate descriptor retains both the original and horizontal-
mirror orientations, combining fixed 64-bit DCT and difference hashes with a
16×16 integer grayscale check. A complete `t+1` multi-index finds every pair
whose closest orientation pairing is within the declared combined Hamming
radius of 10; that same orientation pairing must also have integer thumbnail
mean absolute error no greater than 24. These are candidate-retrieval limits,
not identity or quality thresholds. The detector does not auto-connect a
perceptual pair at any score.

## 9. P4-011 reproducibility record

Two unchanged complete runs processed Addverb, LOCO and SH17 sequentially with
network access denied. Both produced the same immutable identities and counts:

| Artifact or policy | SHA-256 / size |
|---|---|
| Safe aggregate report | `71b0d69c91ae88524761f5378e214048b953a48e86fda58b5f2e0c514697f3fa` / 3,264 bytes |
| Protected path-free descriptor, candidate and component detail | `fb22ef4b094de98f9353574ea3377cb3e5795d45f9eabd00bd1c3b42ed8c3833` / 191,957,532 bytes |
| Runner bundle | `f4eec421c071024b19ca72ef12dd4ee9ac28944b770196b576d39f23388b7bae` |
| Dependency policy | `14ae0310105e13173c1f37d3a40219ac1233e3613005c8ce9090012d8e97df7d` |
| P4-010 safe-report input | `a79196c41ad32bbe8dae1c3197257ebfa5fbfbb52d411196ca4fcd63a25a5d2c` |
| P4-010 protected-detail input | `6bf26d8211225ef0ce3654b68ee2e8a1eb7e2fdd714fe50d872c340868214417` |

The safe report and protected detail are content-addressed owner-only files on
the external modeling volume. The runner rereads all 35,084 images, validates
each against P4-010's exact media identity, re-verifies every admitted input
before and after the scan, binds its source/runtime/lock bytes and reopens the
persisted artifacts. A failed, interrupted or hard-bound-exceeding run cannot
publish partial evidence as `COMPLETE`.

## 10. Dependency components

The automatic evidence produces 5,784 connected components. Of those, 3,928
contain more than one image, the largest contains 1,231 images, 510 cross an
existing publisher partition and none crosses a source dataset.

| Evidence | Result | Disposition and limitation |
|---|---:|---|
| Exact media bytes | 285 duplicate groups; 570 members; maximum 2 | Proven, auto-connected |
| Exact decoded pixels | the same 285 groups; no additional byte-different matches | Conservative, auto-connected |
| Addverb export prefix | 4,857 groups; 3,584 repeated; maximum 12; 305 cross publisher partitions | Source-provided split barrier; not a camera/sequence claim |
| LOCO top-level path | 5 groups; all repeated; maximum 1,231 | Source-provided split barrier; not a facility/camera claim |
| LOCO parent path | 37 groups; maximum 1,140 | Context only; already contained by top-level groups |
| LOCO dataset ID | 1 group across 5,097 referenced records | Ignored because it is a corpus-wide container, not dependency proof |
| SH17 contributor | 922 groups; 339 repeated; maximum 787; 205 cross publisher partitions | Source-provided split barrier; not a camera/scene claim |

All 285 exact byte groups are already contained by Addverb publisher-prefix
groups. There is no exact cross-source duplicate and no byte-different decoded-
pixel match. Existing publisher train/validation/test assignments therefore
contain at least 510 dependency components that cross their current boundaries;
future splits must assign whole P4-011 components rather than reuse those
per-image publisher assignments.

LOCO's 496 unreferenced images participate in dependency discovery so they
cannot evade leakage controls. They remain ineligible as labeled samples or
proven negatives until a later ticket explicitly qualifies them.

## 11. Ambiguous similarity handoff

The complete index performed 17,382,559 unique component-external comparisons;
its largest bucket contained 963 images, below the frozen 4,096-member bound.
It surfaced:

- 396,040 protected ambiguous image pairs;
- 50,852 unique dependency-component pairs;
- 233 connected candidate clusters involving 3,356 dependency components;
- a largest candidate cluster of 241 components;
- 64,965 pairs crossing a current publisher partition; and
- zero cross-source candidate pairs under this bounded descriptor.

Those counts do not mean 396,040 duplicates. The Addverb source analysis showed
that even exact perceptual-hash collisions can span different publisher groups,
so P4-011 deliberately does not merge them. P4-012 must predeclare a bounded,
cluster-aware visual audit that covers candidate strata and anomalies without
claiming it inspected every pair. If its review ceiling cannot support a
defensible conclusion, it must report `INSUFFICIENT_EVIDENCE` rather than hide
the excess candidate volume.

## 12. Explicit unknowns and non-claims

P4-011 does not establish camera identity, capture timing, facility identity,
physical-scene identity or temporal sequence. A no-match result does not prove
independence, and the bounded descriptor can miss crops, rotations, substantial
viewpoint changes or visually related scenes outside its declared radius.

This result does not decide semantic mappings, annotation correctness,
warehouse relevance, negative-example fitness, model-task coverage, split
ratios, training readiness, model accuracy or real-camera performance. Those
questions remain owned by P4-012 through later gated tickets.
