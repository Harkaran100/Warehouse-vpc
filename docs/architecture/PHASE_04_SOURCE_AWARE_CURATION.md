# Phase 4 Source-Aware Curation Policy

**Parent plan:**
[`../build/PHASE_04_WAREHOUSE_MODEL_DEVELOPMENT.md`](../build/PHASE_04_WAREHOUSE_MODEL_DEVELOPMENT.md)

**Execution tickets:** `P4-012C`, `P4-012D`

**Version:** 1.1

**Date:** 2026-09-13

**Status:** Implemented reference. See [`../STATUS.md`](../STATUS.md) for live
Phase 4 progress.

## 1. Purpose

This policy separates five questions that the stopped P4-012B rubric combined:

1. what domain role a source may serve;
2. what each publisher label means in the warehouse ontology;
3. whether positive boxes may contribute to a candidate dataset;
4. whether missing labels may be treated as negative supervision; and
5. what remains excluded, ambiguous or unsupported.

The immutable policy is implemented in
`src/warehouse_vpc/modeling/curation.py`. Its canonical SHA-256 is
`d55f253778524934a3e4dece2dc5f039bd4c0fa0378518f8b56b2f897f666200`.
It binds the exact P4-010B characterization, P4-011A dependency evidence and
P4-012A protected review-plan identity. `yolo26s` is named only as the intended
model family; this policy does not claim that a weight file or training
manifest has been admitted.

P4-012C reads no media, repeats no manual review, creates no dataset split or
training manifest, and performs no training.

## 2. Batch 1 disposition

P4-012B completed one of the planned 22 batches. Comparison with the founder's
review showed that one judgment was attempting to answer domain relevance,
annotation completeness and training eligibility simultaneously. That method
is retired and the other 21 batches remain stopped.

The detailed Batch 1 ledger and founder comparison are not admitted by digest
in the current repository evidence. Individual judgments and counts therefore
are not replayable evidence. Only the founder-approved decision to retire the
combined rubric and stop the remaining batches is retained. That decision does
not certify a source, approve a negative example, rewrite a publisher label or
establish model performance.

## 3. Governing safety rule

All three admitted sources retain `UNKNOWN` annotation completeness, both at
source and per-class level. Therefore:

- a publisher box with an approved mapping may contribute as positive-only
  evidence;
- an absent box is never evidence that the object is absent;
- unreferenced media and labels without media are excluded;
- adapter-rejected records are quarantined;
- publisher partitions are context, not final warehouse splits; and
- a model-assisted process may flag a record and may propose exclusion only
  with a visible policy reason; it may not certify a record or add, remove or
  rewrite an annotation.

The existing standard YOLO exporter correctly rejects these unknown-coverage
samples. Direct ordinary YOLO training is prohibited because the pinned loss
applies classification loss to every anchor/class target and would treat
unlabelled targets as background. Candidate training remains blocked until a
later adapter suppresses **every zero-valued anchor/class classification
term** for an unknown-coverage sample, including the other classes at a
foreground anchor, while retaining only strictly positive assigned
mapped-positive classification targets and their box-regression terms. Any
identity-preserving transformation must propagate that mask exactly; mosaic,
mixup, copy-paste and other sample-composing augmentation remain prohibited
until exact composed-mask behavior is verified. P4-013/P4-014 must separately
qualify sufficient negative/background supervision. Masking alone cannot teach
a reliable background decision. P4-012D may create candidate and exclusion
manifests, but it may not bypass either requirement.

## 4. Source roles and class policy

`POSITIVE_ONLY` means an existing publisher box may be mapped to the named
canonical class. It does not grant negative supervision. `CONTEXT_ONLY` keeps a
publisher state label available for later analysis but does not make it a
detector output. `BLOCKING_GAP` forbids a guessed mapping. `EXCLUDED` records a
deliberate ontology decision.

### 4.1 Addverb Warehouse — primary warehouse source

| Publisher label | Use | Canonical target or reason |
|---|---|---|
| `AMR` | `POSITIVE_ONLY` | `mobile-industrial-robot` |
| `cart` | `POSITIVE_ONLY` | `cart` |
| `forklift` | `POSITIVE_ONLY` | `forklift` |
| `ladder` | `POSITIVE_ONLY` | `ladder` |
| `pallet` | `POSITIVE_ONLY` | `pallet` |
| `palletjack` | `BLOCKING_GAP` | The source label does not prove that the equipment is powered. |
| `person` | `POSITIVE_ONLY` | `person` |

### 4.2 LOCO — logistics-equipment reinforcement

| Publisher label | Use | Canonical target or reason |
|---|---|---|
| `forklift` | `POSITIVE_ONLY` | `forklift` |
| `pallet` | `POSITIVE_ONLY` | `pallet` |
| `pallet_truck` | `BLOCKING_GAP` | The source label does not prove that the equipment is powered. |
| `small_load_carrier` | `POSITIVE_ONLY` | `small-load-carrier` |
| `stillage` | `EXCLUDED` | Stillage is outside ontology v1. |

LOCO's 496 unreferenced images remain excluded from labeled training and from
negative-example claims. The source's five top-level groups remain split
barriers, not facility or camera identities.

### 4.3 Construction-PPE — out-of-domain PPE transfer source

| Publisher label | Use | Canonical target or reason |
|---|---|---|
| `Person` | `POSITIVE_ONLY` | `person` |
| `helmet` | `POSITIVE_ONLY` | `hard-hat` |
| `gloves` | `POSITIVE_ONLY` | `protective-gloves` |
| `vest` | `POSITIVE_ONLY` | `high-visibility-garment` |
| `boots` | `POSITIVE_ONLY` | `safety-footwear` |
| `goggles` | `POSITIVE_ONLY` | `eye-protection` |
| `none` | `CONTEXT_ONLY` | Generic state label; not an observable object class. |
| `no_helmet` | `CONTEXT_ONLY` | Missing-equipment state; not visible PPE. |
| `no_goggle` | `CONTEXT_ONLY` | Missing-equipment state; not visible PPE. |
| `no_gloves` | `CONTEXT_ONLY` | Missing-equipment state; not visible PPE. |
| `no_boots` | `CONTEXT_ONLY` | Missing-equipment state; not visible PPE. |

Construction imagery cannot establish warehouse-domain performance. Its ten
label-only records and 93 annotations remain excluded because they have no
source media.

## 5. Canonical target status

Positive-only source support exists for person, forklift, mobile industrial
robot, pallet, small load carrier, hard hat, high-visibility garment, eye
protection, protective gloves, safety footwear, cart and ladder. Generic
powered-vehicle and load-unit observations are parent-level outcomes derived
only from supported subclasses. `ppe-item` and `obstruction-object` remain
abstract parents and never receive training boxes.

Two concrete target gaps remain explicit:

- `powered-pallet-truck`: the current source names do not distinguish powered
  from manual pallet-moving equipment; and
- `hearing-protection`: no current source supplies that label.

These gaps cannot be repaired through renaming. P4-013 may disposition a new
source if the downstream product gate requires them.

## 6. P4-012D implementation result

P4-012D applies this precedence and assigns every admitted record to exactly one
visible outcome:

1. adapter rejection wins and produces `quarantined`;
2. an unreferenced media/label state produces `excluded`;
3. any unknown label or blocking mapping wins over a co-occurring positive and
   produces `gap`;
4. an accepted record containing only contextual or excluded labels produces
   `excluded`; and
5. only a remaining accepted record with at least one mapped positive produces
   a positive-only `candidate`.

Candidate records retain source identity, class rules, `UNKNOWN` completeness,
dependency component, duplicate/similarity relationships and transformation
lineage. Chunking or restart boundaries may not change the final artifact.

The bounded, network-denied run processed all 28,411 admitted records. It
produced 17,870 positive-only candidates and 10,541 dispositions: 562 explicit
exclusions and 9,979 blocking gaps. The source totals were:

- Addverb Warehouse: 12,915 candidates and 8,477 gaps;
- Construction-PPE: 1,412 candidates and 14 exclusions; and
- LOCO: 3,543 candidates, 548 exclusions and 1,502 gaps.

The exact runner bundle identity is
`21ab4b5613ef39149528c0949429cc8d39daa0ce83b58f5e4d6d422a840c8fa7`.
The content-addressed protected artifact identities are:

- Addverb shard:
  `ef9e5272463db6da702f8b9554cbf7d86ff861db3849dd28c3ddcb3e9ef656cb`;
- Construction-PPE shard:
  `337ed32e64b324c4b8140149f185c3ce782ac473832ba7c1291a18106e3ff1c5`;
- LOCO shard:
  `72a1cb79f3ae3f51671e37d10eac854ec88a80f99d7499904166b952cc7871f9`;
- candidate manifest:
  `78f3f61149c26863a69792ec4a1b419db1925eef6e13cf04e7d928b9c07e9154`;
- disposition manifest:
  `edb84da365dc04b161bd37d64a4587205bdef186b7efd6a938c423305fe62866`;
- unresolved-similarity relationships:
  `47704fa7b3e4e10ab6db36df55810256588248ae9373a3a2859b619531ee35cc`;
  and
- aggregate report:
  `8d176cae6f149e1e6e8e85ca50786e03e07f3fcb6d5b3f97acd3cef2b2268d34`.

An unchanged replay preserved the exact hashes, file identities and
modification times. All detailed membership, relationships and manifests stay
in the protected external workspace and outside Git. The aggregate report sets
`training_authorized` to `false`.

## 7. Non-claims

This policy does not establish annotation correctness, complete background
labels, valid negative examples, training readiness, a final dataset split,
warehouse PPE performance, model accuracy, tracking evidence or release
fitness. It changes no raw media or publisher annotation.

## 8. Verification

Focused tests bind the canonical policy digest; exhaust all 23 current literal
source classes and all 18 canonical classes; enforce source roles, deterministic
mixed-label precedence and positive-only mappings; expose both concrete target
gaps; enforce the exact anchor/class target loss and model-assistance boundaries;
forbid standard YOLO export and unqualified negative supervision; and reject
unknown sources, type-coerced wire values, abstract box targets, canonical
tampering and unchecked nested mutation.
