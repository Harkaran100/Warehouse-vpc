# Phase 4 Canonical Annotation Normalization

**Parent plan:**
[`../build/PHASE_04_WAREHOUSE_MODEL_DEVELOPMENT.md`](../build/PHASE_04_WAREHOUSE_MODEL_DEVELOPMENT.md)

**Execution ticket:** `P4-005`

**Model-result contract:**
[`PHASE_04_MODEL_RESULT_CONTRACT.md`](PHASE_04_MODEL_RESULT_CONTRACT.md)

**Manifest contract:**
[`PHASE_04_MODEL_MANIFESTS.md`](PHASE_04_MODEL_MANIFESTS.md)

**Version:** 1.2

**Date:** 2026-09-11

**Status:** Implemented reference. See [`../STATUS.md`](../STATUS.md) for live
Phase 4 progress.

**Current-source note:** Historical SH17 references describe P4-005's original
scope boundary. D4-015 later replaced SH17 with Construction-PPE; P4-010A owns
the new source-specific adapter.

## 1. Purpose

P4-005 creates the small translation boundary needed before multiple annotation
sources can train one model. It preserves each source record and converts its
label and geometry into the approved warehouse ontology. YOLO text is a derived
view, not the authoritative annotation record.

This ticket does not guess the unpublished layout of Addverb, LOCO or SH17.
Their exact source adapters remain deferred until P4-009 admits and inspects the
approved archive versions. The implementation uses synthetic records only.

## 2. Canonical source record

One `SourceAnnotationSample` declares:

- a bounded source sample ID and media digest, never a path or URL;
- exact image width and height;
- whether annotation coverage is complete, partial or unknown; and
- zero or more source annotations with an exact source annotation ID.

Each source annotation retains its original label when known, original box and
coordinate convention, visibility state, bounded crowd/difficult/occluded/
truncated flags and the names of source fields the v1 ontology cannot represent.
Visible annotations require geometry. Unknown labels cannot invent label text.
The four accepted source box conventions are pixel `xyxy`, pixel top-left
`xywh`, normalized `xyxy`, and normalized YOLO center `xywh`.

Every converted sample retains the entire validated source record, the exact
source-asset manifest reference, the exact P4-003 ontology-conversion manifest
reference and the ontology/schema version. A globally complete sample also
retains the exact set of concrete canonical classes covered by that conversion;
partial or unknown coverage cannot claim a complete class. Its RFC 8785
canonical JSON has a stable SHA-256 digest and a strict versioned read path.
Canonical serialization recursively revalidates nested records, including
objects altered through unchecked in-memory copy APIs. Reconstructing the
declared source record is therefore exact unless the adapter explicitly named
an unsupported source field whose value was never admitted to v1.

## 3. Mapping and loss accounting

Conversion uses the P4-003 `OntologyConversionManifestBody`. Source labels are
matched exactly; the converter does not trim, fold case or guess aliases.

Each annotation records one outcome:

- `IDENTITY` when the source and canonical class names are equal;
- `RENAMED` when one source class maps to a differently named canonical class;
- `MERGED` when multiple source classes map to one canonical class;
- `UNMAPPED` when the mapping is unresolved or absent;
- `DROPPED` only under an explicit manifest reason; or
- `AMBIGUOUS`/`UNKNOWN` when the source itself cannot resolve the label.

Merged, unmapped, dropped, ambiguous and unknown outcomes carry matching issue
records. Every unsupported source field has its own loss record. Abstract
ontology classes cannot become training targets. Original labels and boxes
remain in the canonical record even when no canonical class can be claimed.

## 4. Coordinate safety

All source numbers must be finite, non-negative and free of negative zero.
Normalized components remain in `[0, 1]`, source boxes must have positive area,
and the converted pixel box must remain inside the declared image. Invalid
geometry fails the sample instead of clipping, rounding or silently dropping a
box. P4-010A established one bounded representation tolerance: independently
six-decimal-rounded YOLO center and size values may reconstruct at most
`5.000001e-7` outside a normalized frame edge. The original source values are
preserved, and only pixel conversion snaps that edge drift to the frame. Larger
overflow still fails. At the maximum supported 32,768-pixel dimension the
tolerance is less than 0.017 pixel.

## 5. Deterministic YOLO view

`export_yolo_sample` accepts an explicit ordered class list and derives standard
normalized YOLO rows. Rows are deterministically ordered and numeric values use
the repository's canonical number representation. The view reports which
canonical metadata YOLO cannot retain.

The exporter refuses to write a label file for the complete sample when any
source fact could become a false negative or unsupported training instruction:

- annotation coverage is partial or unknown;
- the requested trainer class set is not wholly covered by the source's
  explicit complete canonical class set;
- a label is unmapped, dropped, ambiguous or unknown;
- an object is not observable or its visibility is unknown;
- the source has an unsupported field;
- crowd/difficult semantics cannot be represented safely; or
- a canonical class is absent from the explicit YOLO class order.

A genuinely empty source sample produces an empty YOLO label only when the
adapter explicitly declares complete annotation coverage. Partially visible
individual boxes may remain positive annotations, while their lost visibility
and occlusion/truncation metadata is reported.

## 6. Adapter boundary

`AnnotationSourceAdapter` exposes only validated metadata and an ordered stream
of `SourceAnnotationSample` records. Sample IDs must be unique and strictly
increasing, allowing deterministic streaming without loading an entire dataset
into memory. P4-005 supplies the interface but no source-specific parser.

P4-009 must inspect each admitted archive before implementing its adapter. An
adapter may map observed source fields into this interface; it may not assume
that a website description proves the downloaded archive's layout. Before a
real adapter declares complete coverage, P4-009 must verify that its conversion
manifest exhaustively represents the admitted source label schema.

## 7. Explicit non-goals

P4-005 does not:

- download, open or inspect a real model or dataset;
- implement Addverb, LOCO or SH17 parsing;
- create dataset splits or duplicate groups;
- write into the protected modeling workspace;
- invoke Ultralytics, Torch, training or inference;
- add a network, cloud, camera or UI path; or
- make a data-quality, model-quality or warehouse-readiness claim.

P4-006 owns grouping and split isolation. P4-008 owns controlled training-run
orchestration. P4-009 owns separately authorized real input admission and exact
source-adapter implementation.

## 8. Verification and review

The focused synthetic suite covers all four coordinate forms, strict geometry,
deterministic canonical JSON and a golden digest, exact source reconstruction,
identity/rename/merge mapping, missing/unmapped/dropped/ambiguous/unknown
labels, hidden annotations, unsupported fields and trainer semantics, complete
versus unknown empty samples, explicit class order, deterministic YOLO rows and
strict streaming adapter order.

The focused P4-005 suite passes **44** synthetic and adversarial tests. The
complete Phase 4 suite passes **129** tests. It covers the behaviors above plus
strict schema/ontology versions, canonical-record size, geometry replay,
tampered mapping effects, malformed/miscounted/out-of-order YOLO rows and a
valid serialized box touching the frame boundary.

A self-review first found that derived pixel geometry was not replayed during
record validation. The independent review then found four required integrity
gaps: YOLO text could be constructed with missing or malformed positive rows;
JSON version values were coercible; identity/rename effects could be altered;
and a maximum-size input could yield a record larger than its own serialization
limit. Revalidation was added for each. The stricter YOLO parser then exposed
one valid binary boundary-rounding regression, originally corrected with a
`1e-15` tolerance applying only when independently serialized center/size
values are recombined into edges. P4-010A later replaced that value with the
measured six-decimal publisher bound above. Individual normalized values,
positive dimensions, class indices, row counts, ordering and canonical numeric
text remain strict.

That independent re-review found no remaining Critical, High, Medium or Low
defect in its reviewed version. Its stress pass accepted one million randomized
valid integer/float boxes while continuing to reject meaningfully out-of-frame
labels. It also confirmed that no real source adapter, I/O, model/framework
load, training, network path or workspace mutation was added.

A later focused adversarial review found three additional required issues. A
globally complete PPE-only source could export an empty forklift label; valid
normalized source YOLO boxes could drift one final binary place past the right
or bottom edge; and unchecked Pydantic model copies could defer nested
validation. Explicit per-class completeness now blocks the disjoint-class
case, bounded edge snapping accepts only representation drift, and canonical
serialization recursively revalidates the complete record. Four focused
regressions cover these paths, and the resulting focused review found no known
remaining defect in P4-005 scope.

Resolving the referenced conversion manifest to independently replay source
class mappings remains a downstream consumption requirement, not a blocker or
reason to expand this ticket. P4-009 must additionally prove that a real
adapter's conversion manifest exhaustively represents the admitted source label
schema before declaring complete class coverage. Exact source adapters remain
deferred to P4-009.

The final repository pass also reports **1,207** Python tests passed with
**172** intentional environment-dependent skips and two pre-existing dependency
warnings. Ruff passed across `src`, `tests` and `scripts`; strict Mypy passed
**233** source files for both Linux and macOS targets. The existing web and
infrastructure suites passed **56** tests, and lint, type checking, OpenAPI
drift, build and local CDK synthesis checks passed. Python and Node dependency
audits reported no known vulnerability.

The candidate Gitleaks scan passed **3 scopes, 1,908 files and 21,350,195
bytes**; its controlled two-detection self-test passed. The generated-output
scan passed **4 scopes, 939 files and 101,017,561 bytes**, and the CI security
policy check passed. These are regression and repository-hygiene results, not
model-quality evidence.

P4-010A adds a strict adapter for the exact admitted Construction-PPE v1
layout. It accounts for all 2,844 files, produces only the 1,416 media-backed
samples, preserves all 11 publisher classes literally, retains coverage as
`UNKNOWN`, and isolates ten label-only files containing 93 annotations. Two
complete runs produced identical safe report digest
`79f525ae13334f5d260e527a1d919f2c9c0c0b8a1962f0c8dc2acc572d3bf9b1`.
This is source-format validation only. P4-010B has now reproduced the
replacement corpus facts without changing this conversion contract. From
P4-012B, only the approved decision to retire the combined rubric is retained;
its detailed Batch 1 judgments are not digest-bound or replayable evidence.
P4-012C and P4-012D own the current source-aware policy and candidate-manifest
work.
