# Phase 4 Warehouse Model Result Contract

**Parent plan:**
[`../build/PHASE_04_WAREHOUSE_MODEL_DEVELOPMENT.md`](../build/PHASE_04_WAREHOUSE_MODEL_DEVELOPMENT.md)

**Execution ticket:** `P4-002`

**Version:** 1.0

**Date:** 2026-09-02

**Status:** Implemented reference. See [`../STATUS.md`](../STATUS.md) for live
Phase 4 progress.

## 1. Purpose

P4-002 defines the stable, framework-neutral boundary between a model/tracker
adapter and later warehouse procedure logic. One result describes observable
outputs for one exact frame and one exact inference artifact. It does not claim
that a configured warehouse rule occurred.

The executable contract is
[`../../src/warehouse_vpc/modeling/contracts.py`](../../src/warehouse_vpc/modeling/contracts.py).
P4-003 defines the complete immutable artifact, run and release manifests; the
P4-002 artifact reference is the minimum exact subject required in every model
result.

This ticket uses only local schemas, a synthetic fixture and tests. It does not
download or load weights or data, run inference, train a model, access a camera,
deploy infrastructure or make a model-performance claim.

## 2. Non-negotiable boundary

The contract may report boxes, labels, observable visibility, bounded
uncertainty, PPE association candidates, process-local tracks and image-plane
motion. It never reports these later Phase 5 conclusions as model classes or
attributes:

- zone membership or route compliance;
- dwell, queue, congestion or stationary-duration state;
- person/vehicle proximity exposure;
- missing PPE;
- blocked egress or legal route clearance;
- identity, authorization, intent, blame or compliance.

Phase 5 may derive a configured fact only from an exact result version plus its
own immutable geometry, timing, association, exception and visibility inputs.
An Ultralytics or other framework result object must stop at its adapter and
must never enter this contract, the VPD, evidence or review layers.

## 3. Identity and frame space

Every `WarehouseModelResultV1` includes:

- schema version `1`;
- the artifact ID and SHA-256 digest actually responsible for the result;
- pipeline ID/version and ontology ID/version;
- the source asset SHA-256 digest, sequence ID, frame index and timestamp;
- the exact pixel width and height used by every box and motion point; and
- all six task-result declarations, including unavailable tasks.

The result does not carry a filesystem path, URL, credential, image payload or
customer identifier. P4-003 binds the artifact digest and pipeline identity
to a complete admitted manifest before any candidate can become a release.

## 4. Canonical ontology v1

The ontology ID is `warehouse-observation`, version `1`. It is closed: an
adapter cannot invent a canonical class. Abstract grouping classes are marked
below and cannot be emitted as object observations.

| Canonical class | Parent | Emittable | Primary task |
|---|---|---:|---|
| `person` | none | yes | T4-01 |
| `powered-vehicle` | none | yes | T4-02 |
| `forklift` | `powered-vehicle` | yes | T4-02 |
| `powered-pallet-truck` | `powered-vehicle` | yes | T4-02 |
| `mobile-industrial-robot` | `powered-vehicle` | yes | T4-02 |
| `load-unit` | none | yes | T4-03 |
| `pallet` | `load-unit` | yes | T4-03 |
| `small-load-carrier` | `load-unit` | yes | T4-03 |
| `ppe-item` | none | no; abstract | T4-04 |
| `hard-hat` | `ppe-item` | yes | T4-04 |
| `high-visibility-garment` | `ppe-item` | yes | T4-04 |
| `eye-protection` | `ppe-item` | yes | T4-04 |
| `hearing-protection` | `ppe-item` | yes | T4-04 |
| `protective-gloves` | `ppe-item` | yes | T4-04 |
| `safety-footwear` | `ppe-item` | yes | T4-04 |
| `obstruction-object` | none | no; abstract | T4-05 |
| `cart` | `obstruction-object` | yes | T4-05 |
| `ladder` | `obstruction-object` | yes | T4-05 |

T4-05 contains only additional named obstruction candidates. Vehicles and load
units can also visibly occupy an egress polygon, but their boxes remain T4-02
and T4-03 outputs rather than being duplicated as T4-05 observations. Phase 5
may compose the supported T4-02, T4-03 and T4-05 classes for P-08.

The names align with the planned warehouse source coverage recorded in Phase 3
without admitting or mapping any source in this ticket. `mobile-industrial-robot`
is intentionally observable wording: an image alone need not prove that a robot
is autonomous. A source label that says only `pallet truck` must not become
`powered-pallet-truck` unless later source-specific conversion evidence
establishes that it is powered. A source `stillage` label maps to the broader
`load-unit` class while its original label remains available for traceability;
none of the approved rules requires a separate stillage conclusion.

### 4.1 Label resolution

Each object label has one of three non-interchangeable states:

| State | Meaning |
|---|---|
| `CANONICAL` | The adapter has an approved v1 canonical class mapping. The original bounded source label may also be retained. |
| `UNMAPPED` | A source label exists but no approved canonical mapping exists. The raw bounded label is retained, and no task/class conclusion is claimed. |
| `UNKNOWN` | The adapter cannot provide either a canonical class or a source label. No class conclusion is claimed. |

Unknown and unmapped observations remain uncertain. They do not count as a
supported-class detection and can never support an open-world clearance claim.

### 4.2 Optional-attribute rule

Ontology v1 deliberately has no free-form attribute dictionary. The approved
ten presets require class/subtype, visibility, PPE association and motion inputs
already represented by typed fields. No approved task requires another
canonical attribute. Adding a model state, mask, keypoint, pose, load state or
other attribute requires a reviewed ontology/result-schema version rather than
an adapter-specific key/value escape hatch.

## 5. Task-result contract

Every result declares T4-01 through T4-06 exactly once. `supported_class_ids`
states the bounded classes the exact artifact/pipeline supports for that task;
it is not a prediction.

| Status | Meaning |
|---|---|
| `PRODUCED` | At least one typed output for the task is present. |
| `NO_OBSERVATION` | The supported task emitted no typed output for this frame; this is not proof that the scene lacks the object or condition. |
| `UNCERTAIN` | A bounded reason prevents an unqualified result; typed uncertain outputs may still be present. |
| `NOT_OBSERVABLE` | The task cannot be evaluated from this frame for a bounded visibility/quality reason. |
| `UNSUPPORTED` | The exact artifact/pipeline does not support the task; it must declare `UNSUPPORTED_TASK` and no supported classes. |

Reasons are closed and sorted. They cover low confidence, occlusion,
truncation, scale, blur, lighting, out-of-frame/unsupported views, unknown or
unmapped labels, unsupported tasks, tracking loss/reset and source gaps.
`NOT_OBSERVABLE`, `UNCERTAIN`, `UNSUPPORTED` and `NO_OBSERVATION` are never
collapsed into an empty list.

## 6. Geometry, visibility and PPE association

Object outputs use axis-aligned pixel boxes inside the declared frame. Each box
has separate class confidence, visibility and uncertainty. A box cannot claim
that its object is `NOT_OBSERVABLE`; that status belongs at the task or person
region when no supported box can honestly be supplied.

PPE remains a composition input, not a `compliant-person` or `missing-ppe`
class. T4-04 provides:

- a concrete visible PPE-item observation;
- a body-region visibility assessment for the candidate person;
- a person/item association candidate with its own score and uncertainty; and
- an enforced body-region match: head/hard-hat, eyes/eye protection,
  ears/hearing protection, torso/high-visibility garment, hands/gloves and
  feet/safety footwear.

An association must reference an existing canonical person, concrete PPE item
and matching person-region assessment. Later logic may only evaluate absence
when its required body region is observably valid; hidden/not-observable is not
absence.

## 7. Process-local tracking and motion

T4-06 returns process-local integer track assignments for trackable canonical
objects. The result declares a positive tracker generation and may declare why
a new generation began: startup, stream boundary, source gap, configuration
change or runtime recovery.

A track ID has meaning only within its source sequence, running process and
tracker generation. It is not a person/object identity, global ID,
re-identification feature or durable cross-camera reference.

An optional motion sample states:

- earlier and current frame indices and timestamps;
- earlier and current image-space points; and
- whether those points are box center or box bottom-center.

Indices and timestamps must increase, the current sample must end at the result
frame, and its endpoint must equal the selected reference point of the current
box. The displacement is not physical speed, calibrated distance, world
direction, engine state or collision prediction.

## 8. Approved-preset input map

This mapping says which observable model tasks a later procedure needs. It does
not implement or prove the procedure.

| Preset | Required model tasks |
|---|---|
| P-01 restricted person | T4-01, T4-06 |
| P-03 vehicle queue | T4-02, T4-06 |
| P-04 personnel congestion | T4-01, T4-06 |
| P-05 person/vehicle proximity | T4-01, T4-02, T4-06 |
| P-06 route separation | T4-01, T4-02, T4-06 |
| P-07 restricted vehicle | T4-02, T4-06 |
| P-08 visible class-bounded egress obstruction | T4-02, T4-03, T4-05, T4-06 |
| P-10 required visible PPE | T4-01, T4-04, T4-06 |
| P-19 pallet/staging dwell | T4-03, T4-06 |
| P-22 stationary vehicle | T4-02, T4-06 |

## 9. Canonicalization and compatibility

The contract uses the existing RFC 8785 canonical JSON and SHA-256 helpers.
Semantically unordered task, class, reason, observation, region, association
and track collections are normalized; duplicate identities or set members are
rejected. Models are immutable and reject unknown fields.

`WarehouseModelResultV1.from_json` accepts only an explicit schema version `1`.
A missing or future version fails closed with
`UnsupportedWarehouseModelResultVersion`. The checked synthetic fixture has a
golden canonical digest, so changing serialized v1 meaning breaks a test. A
material contract change must introduce a new version and an explicit adapter;
it must not silently reinterpret retained v1 results.

## 10. P4-002 verification boundary

Focused synthetic tests cover:

- strict JSON round-trip and the v1 golden digest;
- deterministic canonicalization and duplicate/unknown-field rejection;
- missing/future schema versions and unsupported tasks;
- exact approved-preset/task mappings and class/subtype boundaries;
- canonical, unknown and unmapped label separation;
- visibility, uncertainty and not-observable semantics;
- frame-bounded boxes, motion endpoints and reference integrity;
- PPE person/item/body-region association integrity; and
- absence of Ultralytics or Torch dependencies in the contract module.

Passing these tests proves contract behavior only. It does not prove that any
model produces accurate warehouse observations, that any planned source covers
the ontology, or that any Phase 5 rule works.

## 11. Local verification and review record

Verification on 2026-09-02 produced:

| Check | Result |
|---|---|
| P4-002 focused contract tests | 16 passed |
| Full repository non-integration regression suite | 1,091 passed, 172 environment-gated skips, 3 integration tests deselected |
| Ruff over `src`, `tests` and `scripts` | passed |
| Mypy over 223 source files, Linux and macOS targets | passed on both targets |
| Candidate repository Gitleaks scan | passed; 3 scopes, 1,875 files |
| Git whitespace/diff hygiene | passed |

The post-implementation semantic review found and corrected two draft errors
before this record was finalized: P-08 initially omitted T4-06 even though its
duration semantics require process-local tracking, and the initial T4-05 class
set duplicated vehicle/load-unit classes instead of representing only the
additional bounded obstruction classes required by the parent plan. The final
mapping includes T4-06 for P-08, keeps vehicle/load observations in T4-02/T4-03,
and limits T4-05 to the additional named `cart` and `ladder` classes.

The final scope pass found no framework object leakage, free-form attribute
escape hatch, rule-result class, dependency/configuration/runtime change,
external input action, generated artifact, secret or Phase 0–3 regression.
P4-003 artifact/run/release manifests are complete and founder-approved in
`2387d15`. Every real-data/model action remains separately gated.

**Review disposition:** clean for P4-002 scope; founder-approved 2026-09-02.
