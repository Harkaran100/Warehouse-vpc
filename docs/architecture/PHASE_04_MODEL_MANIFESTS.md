# Phase 4 Model Artifact, Run and Release Manifests

**Parent plan:**
[`../build/PHASE_04_WAREHOUSE_MODEL_DEVELOPMENT.md`](../build/PHASE_04_WAREHOUSE_MODEL_DEVELOPMENT.md)

**Execution ticket:** `P4-003`

**Related result contract:**
[`PHASE_04_MODEL_RESULT_CONTRACT.md`](PHASE_04_MODEL_RESULT_CONTRACT.md)

**Version:** 1.0

**Date:** 2026-09-02

**Status:** Implemented reference. See [`../STATUS.md`](../STATUS.md) for live
Phase 4 progress.

## 1. Purpose

P4-003 defines how Phase 4 identifies the exact inputs, transformations, runs,
artifacts and release components behind a model result. It prevents a filename,
path, model-family label or successful process exit from being treated as model
provenance.

The executable schema is
[`../../src/warehouse_vpc/modeling/manifests.py`](../../src/warehouse_vpc/modeling/manifests.py).
It is framework-neutral and uses synthetic tests only. This ticket does not
acquire or load model weights or datasets, run training or inference, deploy,
use a camera, or make a performance claim.

## 2. Identity model

Every manifest body is immutable, rejects unknown fields and is wrapped in a
version-1 document. The document digest is SHA-256 over RFC 8785 canonical JSON
for the body. References carry all three of:

- the expected manifest kind;
- the schema version; and
- the exact manifest digest.

Blob identity is an exact SHA-256 digest, byte count and media type. There is no
filename or filesystem-path identity field. Canonical JSON records such as run
configuration, grouping, split policy and reports also carry an exact digest
and byte count.

Semantically unordered collections are sorted before hashing and duplicate
identities are rejected. The same logical ID/version cannot appear twice with
different content in one validated graph.

## 3. Closed manifest graph

`ManifestCollectionV1` validates one closed graph. A referenced document must
be present with the declared kind and digest; incomplete graphs fail closed.

```text
source assets ─→ ontology conversions ─→ canonical datasets ─→ sealed splits
      │                                             │               │
      └─→ unqualified base artifact ────────────────┴──────┬────────┘
                                                           ↓
                                                    training attempt
                                                           ↓
                                                  selected trained artifact
                                                     ┌─────┴─────┐
                                                     ↓           ↓
                                                evaluation     export
                                                                   ↓
                                                       exported artifact
                                                                   ↓
                                      tracker + evaluations + export ─→ release
```

The graph enforces these boundaries:

- a generic base artifact binds exact source bytes but carries no warehouse
  pipeline or ontology qualification;
- a training attempt may consume multiple datasets, conversions and sealed
  splits, but requires exactly one split per selected dataset and matching
  admitted purposes; it must name `TRAIN` and may name `VALIDATION`, but cannot
  consume development, gap-analysis or blind-final partitions;
- conversion manifests and the declared pipeline bind the same exact ontology
  contract digest;
- a successful training run selects a `TRAINED` output, while checkpoints and
  failed/aborted attempts remain visible without becoming releases;
- a trained artifact must match its selected producer output byte-for-byte and
  preserve the run's class map, preprocessing and conversions;
- an export must start after successful training, use the selected trained
  artifact, retain its pipeline/conversion identity and record an equivalence
  report before qualifying;
- a release uses only exact exported artifacts backed by successful, clean
  training, evaluation and export lineage, and `PROMOTED` requires a
  blind-final evaluation;
- the tracker and every release component bind one ontology contract, the
  tracker supports every declared tracked class, and the component task union
  supports every named approved preset; and
- later release versions identify an earlier promoted release of the same
  release family as the exact rollback target.

## 4. Recorded run facts

Training, evaluation and export attempts record:

- a stable run ID and positive attempt number that is unique within that run;
- `SUCCEEDED`, `FAILED` or `ABORTED` outcome and a bounded failure code when
  unsuccessful;
- UTC start and completion times;
- repository ID, exact commit, clean/dirty state and dirty-diff digest;
- platform, architecture, accelerator, framework and exact dependency-lock
  identities; and
- exact canonical run-configuration identity.

Training additionally records all selected datasets, conversions and splits,
the base artifact, deterministic seeds, preprocessing, output class map,
checkpoints, every produced artifact and the selected trained artifact. Failed
attempts may retain partial diagnostic outputs but cannot select a release
artifact. Evaluation and export attempts may likewise retain partial outputs,
while only complete successful clean runs qualify a release.

## 5. Pipeline and release contract

`PipelineIdentity` binds:

- pipeline ID/version;
- result schema and warehouse ontology ID/version;
- exact ontology-contract digest;
- image dimensions, color order, resizing, interpolation, orientation, scaling,
  normalization and padding;
- zero-based contiguous model-output-index to canonical-class mappings; and
- the exact task/class capabilities advertised by the artifact.

`ModelPackageReleaseManifestBody` binds one or more role-specific exported
components, the tracker, qualifying evaluations and exports, approved preset
IDs, clean repository state, approval reference and exact rollback release.
The schema permits candidate records, but runtime admission accepts only a
`PROMOTED` release.

## 6. Runtime artifact admission seam

Before a future adapter loads an inference artifact, it must hash the actual
bytes and submit that observation to `admit_runtime_artifact`. Admission fails
unless:

1. the release and artifact documents exist in the validated graph;
2. the release is `PROMOTED`;
3. the artifact is the exact component assigned to the requested role;
4. actual digest and byte count equal the artifact manifest;
5. the result contract declares the same artifact ID and digest; and
6. pipeline, ontology and result-schema identities exactly match.

Admission returns a bounded immutable receipt; mismatch returns no fallback
artifact. A file with the expected name but different bytes is rejected.

P4-003 defines and synthetically tests this fail-closed seam. It does not wire
the seam into the legacy YOLO loader or claim C3-002 fully closed. P4-015 must
exercise it with an admitted baseline, and P4-022 must bind the promoted real
release before C3-002 can close.

## 7. Verification boundary

Synthetic tests cover canonical round-trip and a golden digest, reordered graph
determinism, multi-dataset lineage, missing references, body mutation, semantic
identity collision, purpose/split mismatches, incompatible class and ontology
contracts, producer-byte mismatch, attempted-run honesty, clean-release rules,
unsupported preset claims, exact rollback behavior and runtime byte/pipeline
admission.

Passing those tests proves schema and graph behavior only. It does not prove an
external input is authentic, a model is accurate, a run is reproducible on a
real artifact, an export is equivalent, a preset works or a package is ready
for deployment.
