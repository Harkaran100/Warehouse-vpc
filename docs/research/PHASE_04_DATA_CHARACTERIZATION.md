# Phase 4 Exact-Data Characterization

**Status:** P4-010 implemented and verified locally on 2026-09-08; founder
acceptance and commit remain pending

## 1. Purpose and boundary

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

P4-011 next analyzes dependency and similarity evidence. P4-012 later performs
the predeclared visual/semantic audit and publishes the gap matrix.
