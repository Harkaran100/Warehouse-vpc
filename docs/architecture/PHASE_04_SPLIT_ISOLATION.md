# Phase 4 Dataset Grouping and Split Isolation

**Parent plan:**
[`../build/PHASE_04_WAREHOUSE_MODEL_DEVELOPMENT.md`](../build/PHASE_04_WAREHOUSE_MODEL_DEVELOPMENT.md)

**Execution ticket:** `P4-006`

**Version:** 1.0

**Date:** 2026-09-04

**Status:** Implemented and reviewed locally with synthetic records;
founder-approved for stage and commit 2026-09-04

**Current-source note:** Historical SH17 references describe P4-006's original
scope boundary. D4-015 later replaced SH17 with Construction-PPE; the same
source-neutral split controls remain required.

## 1. Purpose

P4-006 prevents closely related warehouse images from being placed in different
model-development partitions. A random image-by-image split can make an
evaluation look better than it is when adjacent frames, copied media, augmented
derivatives or repeated scenes appear on both sides of the split.

The implementation therefore creates one transitive connected group for every
related sample and assigns the complete group to exactly one requested
partition. Missing grouping authority is quarantined rather than guessed.

This is a local, framework-neutral data-integrity boundary. It does not acquire
or inspect an external dataset, train or evaluate a model, open blind-final
media, use a camera, call a network service or create cloud resources.

## 2. Trusted inputs and explicit authority

A grouping request binds:

- the exact canonical-annotation artifact digest, size and media type;
- one content-addressed source-asset manifest reference per sample;
- the sample's source-media digest and lineage status;
- hashed grouping keys selected from source, original-media, facility-layout,
  camera, sequence, capture-run, source-locator, staged-event, repeated-scene
  and simulation-run identities;
- pseudonymous participant or object/load keys only when the grouping policy
  explicitly permits those sensitive key categories;
- an exact near-duplicate detector identity, version, artifact digest and
  similarity threshold; and
- an explicit assertion that the supplied near-duplicate scan is complete.

Each source has an exact policy entry naming the grouping-key categories that
must exist. The API accepts digests, not raw participant names, URLs, camera
credentials or other identifying values. The caller must create
dataset-scoped, pseudonymous values before hashing sensitive or low-entropy
identities and must protect the resulting grouping artifacts as dataset
metadata.

P4-009 remains responsible for proving that a real admitted annotation artifact
and a real detector run exhaustively produced these records. P4-006 does not
turn a caller's synthetic completeness assertion into real-data evidence.

## 3. Connected-group construction

The engine revalidates every supplied model before use, sorts unordered inputs
canonically and joins samples through the transitive closure of these edges:

1. a shared hashed grouping key;
2. an identical source-media digest;
3. declared derivative-parent lineage; or
4. a near-duplicate observation at or above the policy threshold.

Transitivity is deliberate. If A shares a sequence with B and B is a derivative
of C, all three must remain together even when A and C do not share a direct
edge. Connected-group identities are hashes of canonically ordered member
identities and never depend on input iteration order.

## 4. Fail-closed quarantine

A sample is quarantined when its source has no exact requirement, a required
grouping key is missing, lineage is unknown, a derivative parent is missing,
derivative lineage is cyclic, a near-duplicate endpoint is missing, or a
sensitive grouping key lacks explicit policy permission.

If one member of a connected group is unsafe, the complete group is excluded
from split assignment. Safe-looking neighbors receive an explicit
`CONNECTED_TO_QUARANTINED_SAMPLE` reason so incomplete authority cannot leak
through a related sample. Quarantine is recorded in the immutable grouping
artifact; it is not silently converted into a random placement.

## 5. Immutable deterministic assignment

The split policy contains exact target basis points totaling 10,000, an integer
assignment seed and the exact grouping-policy artifact identity. Generation
also verifies that the dataset manifest binds the same grouping record,
canonical annotations, eligible sample count, source manifests and requested
purposes.

The assignment algorithm orders complete groups by size, uses the seed only as
a deterministic tie-breaker and places each group into one partition while
balancing current samples against target weights. Every requested partition
must receive at least one independent group; otherwise generation fails.

Changing this algorithm requires a new split-policy schema version. With the
same validated inputs, policy and seed, it produces the same canonical grouping,
duplicate, membership and split-manifest identities.

The supported partitions are:

- `TRAIN`;
- `VALIDATION`;
- `DEVELOPMENT_TEST`;
- `BLIND_FINAL_TEST`; and
- `GAP_ANALYSIS`.

## 6. Canonical evidence

P4-006 creates bounded, newline-terminated canonical JSON artifacts for:

- the grouping policy;
- all connected-group memberships and quarantine reasons;
- exact- and near-duplicate observations;
- the split policy; and
- each partition's membership.

Every artifact is immutable bytes with a verified SHA-256 digest and byte size.
The duplicate report binds the exact grouping record, canonical annotations and
policy. Each membership binds the exact dataset, grouping record, split policy,
partition, sample count and group count. The P4-003 split manifest retains
those membership identities, counts, duplicate-report identity and seed.

The membership reader rejects altered identities, non-canonical records,
wrong versions, inconsistent partitions, duplicate sample identities,
non-canonical row order and incorrect counts.

## 7. Blind-final custody boundary

A normal developer call cannot generate a split containing
`BLIND_FINAL_TEST`. A separate custodian role and sink are required. The sink
receives the blind membership and must confirm the exact sealed artifact
identity; blind identifiers are omitted from the returned developer-visible
memberships, and the public lookup method always denies blind membership.

The visible split manifest retains only the blind membership's digest, byte
size, sample count and group count. This module never receives or returns
labels, so blind labels and media must be held with the same custodian rather
than placed in the ordinary developer workspace.

This typed interface is not an authentication service. The later P4-013 and
P4-021 custody workflow must supply the real access-controlled identity,
storage and one-access audit boundary. A caller-controlled enum in a local
Python process is not evidence of production authorization.

When a real split includes blind-final data, the custodian must run the full
grouping and assignment operation and retain the complete canonical annotation
artifact. The ordinary development workspace receives only its allowed
partition derivatives and visible membership artifacts. Running this library
over blind labels inside the ordinary developer process would violate the
custody design even if the returned result omitted the blind membership.

## 8. Deferred work and non-claims

The following are intentionally outside P4-006:

- source-specific Addverb, LOCO or SH17 archive interpretation;
- a real perceptual-duplicate detector execution or completeness proof;
- validation that real annotation bytes contain exactly the declared samples;
- actual blind media, label storage, identity authorization or access logging;
- trainer-specific files, training, inference, evaluation or model selection;
- cloud persistence, deployment, camera use, customer data, spend or hardware;
  and
- any model-accuracy, warehouse-readiness, capacity or production claim.

P4-009 must bind admitted real layouts and detector outputs. P4-013 defines real
blind custody, and P4-021 performs the one controlled blind-final evaluation.

## 9. Verification

The focused synthetic suite covers transitive shared-key, derivative,
exact-duplicate and near-duplicate grouping; threshold behavior; all quarantine
classes and connected quarantine propagation; sensitive-key permission;
canonical order and repeatability; many-seed non-overlap properties; dataset
and policy binding; insufficient independent groups; blind-role denial and
custodian attestation; artifact tampering and non-canonical records; and the
absence of model-framework, network and source-specific adapter imports.

Repository-wide verification counts and the final review disposition are
recorded in the Phase 4 decision register after the complete gates finish.
