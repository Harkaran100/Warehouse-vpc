# Phase 4 Exact-Data Characterization

**Status:** Current-source evidence reference. Live progress and authority are
recorded only in [`../STATUS.md`](../STATUS.md).

## 1. Purpose and boundary

P4-010B measures objective, machine-verifiable facts from the current exact
Addverb, LOCO and Construction-PPE inputs. It does not decide canonical label
mappings, infer camera or time relationships, judge warehouse relevance,
qualify negative examples, or claim model-task coverage. The former
Addverb/LOCO/SH17 result and its artifacts remain immutable historical evidence.

The authoritative annotation representations in this pass are:

- Addverb Warehouse: publisher YOLO detection labels;
- LOCO: publisher COCO detection JSON bound separately to the admitted media
  archive; and
- Construction-PPE: publisher YOLO detection labels validated by the strict
  P4-010A adapter. Its ten label-only files are counted separately and cannot
  become media-backed training records.

All annotation coverage remains `UNKNOWN`. An unannotated region, an empty
record, or media absent from an annotation document is not automatically a
negative example.

## 2. Reproducibility record

The complete scan ran twice with network access denied. Both runs produced the
same immutable identities:

| Artifact or policy | SHA-256 / size |
|---|---|
| Safe aggregate report | `16df78c8cadf9bd5502375c632f342ae50fc8e39f278b161969cb819a262a107` / 8,989 bytes |
| Protected path-free per-record and label-only detail | `ad802e610f0d91ef8cdb530ad8e7077771862cc45d7dc256d4017a78d9186620` / 21,156,011 bytes |
| Runner bundle | `b83791bf932a3e5c099da6ccf56ecee829ca21fb4b4e0489510b43fdecacb3e3` |
| Counting policy | `f28932cb35bdbc9792bb4806777628e00b4e999e8209d4cc88bf11fb68851da9` |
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
| Construction-PPE | 1,416 | 1,416 | 11,521 | 1,416 accepted; 0 rejected | 0 |

LOCO's additional 496 admitted images are absent from its exact annotation
document. They remain explicitly `unreferenced`; they are neither labeled
training samples nor proven negatives.

Construction-PPE also has ten training-partition label files without matching
media. Their 93 annotations are retained in a separate
`UNREFERENCED_LABEL_NO_MEDIA` denominator; they are not included in the 1,416
annotation records or 11,521 usable boxes and cannot be interpreted as empty or
negative training samples.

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

### Construction-PPE media-backed records

| Label | Count |
|---|---:|
| `helmet` | 1,734 |
| `gloves` | 1,445 |
| `vest` | 1,618 |
| `boots` | 1,597 |
| `goggles` | 518 |
| `none` | 797 |
| `Person` | 2,245 |
| `no_helmet` | 485 |
| `no_goggle` | 411 |
| `no_gloves` | 556 |
| `no_boots` | 115 |

The ten isolated label-only files separately contain 93 rows: `Person` 20,
`helmet` 16, `gloves` 16, `vest` 14, `boots` 16, `goggles` 8 and `none` 3.
They contain no `no_*` labels. These are source facts, not semantic approval.

## 5. Dimensions and exact duplicates

| Source | Image dimensions | Valid boxes | Exact media duplicates | Exact annotation-payload duplicates |
|---|---|---:|---|---|
| Addverb Warehouse | one size, 640×640 | 50,636 | 285 groups / 285 redundant images, all within publisher train | 3,170 groups / 17,455 redundant label files; 304 groups cross publisher partitions |
| LOCO | five sizes; width 640–1,920, height 480–1,080 | 151,428 | none among all 5,593 images | none among 5,097 canonical per-image records |
| Construction-PPE | 93 sizes; width 408–1,024, height 263–1,024 | 11,521 | none among 1,416 images | 10 duplicate groups / 10 redundant label payloads when the ten isolated label-only files are included; all 10 cross the publisher record dispositions |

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

Construction-PPE's publisher split contains 1,132 train, 143 validation and
141 test media-backed records. All 1,416 publisher filename stems are unique,
so that opaque key provides no repeated or cross-partition group. P4-010B does
not infer camera, scene, sequence or time identity from those filenames.

All 1,416 media-backed labels pass the strict source adapter. The scanner
separately records ten training-partition label files with no matching media;
their 93 rows cannot become samples. Across media-backed and isolated label
files, ten identical annotation-payload groups each span the two record
dispositions. This is an objective payload fact, not evidence that an orphan
label belongs to any specific image. The adapter also records 340
frame-edge-touching boxes, including the 113 bounded quantized-edge cases
described by P4-010A, without treating either count as semantic approval.

## 7. What P4-010B proves—and does not prove

P4-010B proves complete, deterministic objective accounting for these exact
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

P4-011A's current dependency analysis is recorded below. P4-012A used only that
current evidence to predeclare its replacement visual/semantic audit.

## 8. P4-011A evidence boundary

P4-011A analyzes dependencies without converting resemblance into invented
provenance. Its frozen policy uses four distinct dispositions:

- identical media bytes are `PROVEN` and automatically connected;
- byte-different files with identical complete decoded BGR pixels are
  `CONSERVATIVE` mechanical equivalents and automatically connected;
- the Addverb publisher export prefix and LOCO top-level publisher path are
  `SOURCE_PROVIDED` conservative split barriers;
- LOCO parent paths and Construction-PPE filename stems remain
  `SOURCE_PROVIDED` context only; and
- bounded perceptual matches are `AMBIGUOUS` P4-012A review candidates only.

LOCO's single corpus-wide dataset ID remains explicitly ignored. Construction-
PPE's 1,416 filename stems are all unique; they create no automatic dependency
edge and do not imply camera, scene, sequence or time identity. Partition-
crossing counts are scoped within one publisher source, so unlike partition
names from different datasets cannot be conflated.

The mirror-aware candidate descriptor retains both original and horizontal-
mirror orientations, using fixed 64-bit DCT and difference hashes plus a 16×16
integer grayscale check. A complete `t+1` multi-index finds every pair whose
closest orientation pairing is within combined Hamming radius 10; that pairing
must also have thumbnail mean absolute error no greater than 24. These are
candidate-retrieval limits, not identity or quality thresholds. Perceptual
pairs never create automatic dependency edges.

## 9. P4-011A reproducibility record

Two unchanged complete runs processed Addverb, Construction-PPE and LOCO
sequentially with network access denied. Both produced the same immutable
identities and counts:

| Artifact or policy | SHA-256 / size |
|---|---|
| Safe aggregate report | `cdf6d315a4760091e5aade9f7f8072f78e7b2dd91406238af81c320e7a7dca30` / 3,268 bytes |
| Protected path-free descriptor, candidate and component detail | `8e36c734fc7dcb17900bf7e29c76b6dc33446b398e8fd54c7264f2e2de9dd7b9` / 178,432,857 bytes |
| Runner bundle | `9f514cd7f435345e9964950c31d60f6e81064cac43d38d09953aa4d7a8b6335b` |
| Dependency policy | `c6228b588c0a1df27c785a4297a0ff85beee5ef3f2ee2605b47fd4588337a671` |
| P4-010B safe-report input | `16df78c8cadf9bd5502375c632f342ae50fc8e39f278b161969cb819a262a107` |
| P4-010B protected-detail input | `ad802e610f0d91ef8cdb530ad8e7077771862cc45d7dc256d4017a78d9186620` |

The content-addressed files are owner-only on the external modeling volume.
Each pass reread all 28,401 images, validated each against the exact P4-010B
media identity, reverified all admitted inputs before and after analysis, bound
its source/runtime/lock bytes and reopened the persisted artifacts. The ten
Construction-PPE label-only records were accounted for at the input boundary
but correctly excluded because they contain no media to compare.

## 10. Current dependency components

Automatic evidence produces 6,278 connected components. Of those, 3,589
contain more than one image, the largest contains 1,231 images, 305 cross an
existing publisher partition and none crosses a source dataset.

| Evidence | Result | Disposition and limitation |
|---|---:|---|
| Exact media bytes | 285 duplicate groups; 570 members; maximum 2 | Proven, auto-connected |
| Exact decoded pixels | the same 285 groups; no additional byte-different matches | Conservative, auto-connected |
| Addverb export prefix | 4,857 groups; 3,584 repeated; maximum 12; 305 cross publisher partitions | Source-provided split barrier; not a camera/sequence claim |
| LOCO top-level path | 5 groups; all repeated; maximum 1,231 | Source-provided split barrier; not a facility/camera claim |
| LOCO parent path | 37 groups; maximum 1,140 | Context only; already contained by top-level groups |
| LOCO dataset ID | 1 group across 5,097 referenced records | Ignored because it is a corpus-wide container |
| Construction-PPE filename stem | 1,416 unique groups; no repeats or partition crossings | Context only; not camera, scene, sequence or time evidence |

All 285 exact-byte groups remain within Addverb publisher-prefix groups. There
is no exact cross-source duplicate and no byte-different decoded-pixel match.
Future splits must assign whole current P4-011A components rather than reuse
per-image publisher assignments. LOCO's 496 unreferenced images participate so
they cannot evade leakage controls, but remain ineligible as labeled samples
or proven negatives.

## 11. Current ambiguous similarity handoff

The complete index performed 13,360,154 unique component-external comparisons;
its largest bucket contained 956 images, within the frozen 4,096-member bound.
It surfaced:

- 396,249 protected ambiguous image pairs;
- 51,061 unique dependency-component pairs;
- 288 connected candidate clusters involving 3,545 dependency components;
- a largest candidate cluster of 241 components;
- 65,012 within-source pairs crossing a publisher partition; and
- zero cross-source candidate pairs under this bounded descriptor.

Those counts do not mean 396,249 duplicates. P4-012A used them to predeclare a
bounded, cluster-aware review plan. P4-012D must preserve the ambiguous
relationships in candidate manifests rather than silently declaring them
independent or forcing exhaustive manual review.

## 12. Current explicit unknowns and non-claims

P4-011A does not establish camera identity, capture timing, facility identity,
physical-scene identity or temporal sequence. A no-match result does not prove
independence, and the bounded descriptor can miss crops, rotations, substantial
viewpoint changes or related scenes outside its declared radius.

This result does not decide semantic mappings, annotation correctness,
warehouse relevance, negative-example fitness, model-task coverage, split
ratios, training readiness, model accuracy or real-camera performance. Those
questions remain owned by P4-012C/P4-012D and later gated tickets.

## 12.1 P4-012A frozen semantic-audit plan

P4-012A displayed and judged no image. It converted only the exact current
P4-010B and P4-011A evidence into a bounded, deterministic review plan. Two
unchanged deny-network runs produced the same content-addressed artifacts:

| Artifact or policy | SHA-256 / size |
|---|---|
| Safe aggregate report | `45e9f88566430cda7261549db6d8713b13b140a8414d25dcd6da37bcfcee0375` / 1,951 bytes |
| Protected path-free audit plan | `d5a18cc35c3b6e9dede699cb7315b6d2301f53fd8d522dd6766e56318f1ae02b` / 1,047,921 bytes |
| Runner bundle | `5caf393bcf143f2e72c81b0855d5fb57d71c66d44e9433705ef462a43357a168` |
| Selection policy | `b3e6e0f4b39a2e90ffc45817225d02730bc0e3fb851be2a541e0b375850ca237` |
| Review rubric | `f4ca6273825cd75946c0fcde0b3dc4a72d598050db3e50c8a80c3e68251a6d0a` |

The plan selects 1,094 unique images from the 28,401-image eligible corpus:
784 Addverb, 232 Construction-PPE and 78 LOCO. Review is split into 22 safe
resume boundaries: 21 batches of 50 images and a final batch of 44. The plan
retains 438 candidate-pair reviews covering all 288 ambiguous similarity
clusters, ten exact-duplicate control pairs and a minimum of 110 blind
independent re-reviews.

Selection covers each source's literal labels, observed object-area and count
bands, publisher partitions, dependency-risk bands and known media-backed
anomalies. Construction-PPE contributes every one of its 11 literal source
classes plus the known frame-edge quantization anomaly. Its ten label-only
records and 93 annotations have no image to inspect, so the plan records them
as nonvisual insufficient evidence rather than silently dropping or promoting
them.

The plan originally allowed bounded expansion for material defects, mapping
disagreements, similarity uncertainty, and new anomaly subtypes. P4-012B Batch
1 showed that the judgment categories required recalibration before any such
expansion. No further batch or expansion is current work. The plan establishes
no label meaning, annotation correctness, warehouse fitness, valid negative,
split, training-readiness, or model-performance claim.

## 13. P4-012B calibration boundary

P4-012B completed only Batch 1 of the frozen manual-review plan. Comparison
with the founder review exposed that the rubric conflated three separate
questions: domain relevance, annotation completeness, and eligibility for a
specific training view. The remaining 21 batches are stopped.

The detailed Batch 1 ledger and founder comparison are not digest-bound in the
current repository evidence, so individual judgments are not replayable. Only
the founder-approved decision to retire the rubric and stop the other batches
is retained. It does not certify any source, class, mapping, negative example,
or training manifest. P4-012C defines the source-aware policy, and P4-012D must
apply it deterministically across the current admitted records. Historical
SH17-bound results remain available in Git history but are not current evidence.
