# Phase 4 Final, Temporal, and Negative-Data Disposition

**Parent plan:**
[`../build/PHASE_04_WAREHOUSE_MODEL_DEVELOPMENT.md`](../build/PHASE_04_WAREHOUSE_MODEL_DEVELOPMENT.md)

**Ticket:** P4-013

**Date:** 2026-09-14

**Outcome:** `INSUFFICIENT_EVIDENCE`

## 1. Decision

The current admitted Addverb Warehouse, Construction-PPE, and LOCO inputs do
not supply a qualified untouched final test, fixed-camera tracking evidence, or
safe hard-negative supervision. P4-013 therefore authorizes no training, no
tracker qualification, no blind-final access, and no new acquisition.

This is an evidence boundary, not a failure of the admitted development data.
Those inputs may retain their already admitted training, validation,
development-test, or gap-analysis purposes. They cannot be relabelled to fill
the three missing roles.

## 2. Verified current facts

P4-013 replays the exact protected P4-010B, P4-011A, and P4-012D evidence. Its
aggregate result is content-addressed and owner-only on the modeling SSD; raw
media and protected membership remain outside Git.

| Boundary | Verified fact | Disposition |
|---|---|---|
| Record universe | 28,411 records: 28,401 media records and 10 annotation-only records | exact current P4-012D universe |
| Publisher test partitions | 553 records: Addverb 412, Construction-PPE 141, LOCO 0 | known development-source partitions, not blind final |
| Final eligibility | no admitted asset has `BLIND_FINAL_TEST` purpose | 0 eligible final records |
| Grouping independence | camera, timing, facility, physical-scene, and temporal-sequence identity remain unknown; known grouping is partial | final overlap remains unknown |
| Temporal evidence | filenames and publisher paths provide context only; persistent track IDs, timebase, session boundaries, occlusion truth, and motion-state truth are absent | 0 qualified sequences, frames, and tracks |
| Camera provenance | Addverb and Construction-PPE fixed-camera provenance is unknown; LOCO documents walking-camera capture | no qualified fixed-camera tracking source |
| Negative supervision | all 28,411 records have unknown annotation completeness and prohibited negative-supervision use | 0 qualified negative records |
| Current authority | all acquisition, blind access, tracker qualification, and training flags are false | `G4-FINAL-DATA` remains required |

Negative disqualifier counts are overlapping assertions, not a partition:
9,979 records have a blocking mapping gap, 4 no-positive records contain only
context-state labels, 52 no-positive records contain only excluded labels, 10
records have labels without media, 496 media records are unreferenced, and all
28,411 records have unknown target-annotation completeness.

## 3. Smallest sufficient later package

No reviewed existing admitted source satisfies all three gaps. The smallest
defensible next action is a separately approved, bounded evidence package with
three explicit roles. One source may fill more than one role only when each
role has separate membership, grouping, and access controls.

### 3.1 Hard-negative package

A record may teach target absence only when:

- every target class for that record has an explicit completeness statement;
- absence means a reviewer established that the target is not present, rather
  than merely observing that no box was supplied;
- difficult warehouse lookalikes and deployment-like empty scenes are present;
- camera, facility, scene, and sequence grouping is available to prevent
  adjacent or related material crossing splits; and
- uncertainty and not-observable cases remain distinct from confirmed absence.

Until these conditions are met, missing annotations cannot become background
or negative labels.

### 3.2 Temporal tracking package

A tracking qualification input must provide continuous, deployment-like
fixed-camera sequences with:

- original order and timing or a declared, verified timebase;
- stable object track IDs across visible frames;
- explicit camera, facility, scene, sequence, and session boundaries;
- annotated entry, exit, occlusion, reappearance, stopped, and moving cases;
- source interruptions and restart boundaries where relevant; and
- isolated groups that are not used to tune the tracker being evaluated.

Filename order, publisher directory structure, or adjacent-looking still
images alone are not temporal evidence. The quantitative minimums and tracker
metrics belong in P4-014 and require `G4-GATES` before evaluation.

### 3.3 Blind-final custody

The minimum custodial arrangement is an independent data boundary operated by
a person or account that does not participate in model development:

1. The custodian receives and records the exact final-test bytes and grouping
   metadata; developers receive only the schema and evaluation interface.
2. Final assets are never mounted in the development workspace and are never
   used for training, validation, threshold selection, debugging, or baseline
   iteration.
3. After the candidate and evaluation code are frozen, the custodian atomically
   reserves and consumes the one permitted access before reading final bytes.
   A reservation may be released only when the custodian proves that zero final
   bytes were read. Any data-bearing attempt consumes the set whether it
   succeeds, fails, or stops partway; that set cannot be replayed or retried.
4. Only the predeclared aggregate and slice results are released. Access,
   execution identity, and any later exception are append-only and auditable.
5. A failed or insufficient result does not turn the final set into a tuning
   set. Any further development uses development evidence, and a later final
   attempt requires a newly approved boundary.

This can be implemented later with a trusted independent reviewer or a
separate access-controlled account. It does not require buying production
camera or server infrastructure during P4-013.

## 4. Research basis and project interpretation

The following sources support the general evaluation controls:

- [Google Machine Learning Crash Course — datasets, generalization, and overfitting](https://developers.google.com/machine-learning/crash-course/overfitting/dividing-datasets)
  separates validation iteration from the final test and warns that repeated
  use wears out a test set.
- [scikit-learn — data leakage](https://scikit-learn.org/stable/common_pitfalls.html#data-leakage)
  states that test data must not influence model fitting or preprocessing.
- [scikit-learn — grouped cross-validation](https://scikit-learn.org/stable/modules/cross_validation.html#cross-validation-iterators-for-grouped-data)
  describes group-aware separation when related samples must stay together.
- [NIST AI Technology Evaluation](https://pages.nist.gov/ai-technology-evaluation/)
  uses sequestered nonpublic evaluation environments for submitted systems.
- [NIST AI RMF Measure guidance](https://airc.nist.gov/airmf-resources/airmf/5-sec-core/)
  calls for documented test sets and methods, deployment-like conditions, and
  independent review where appropriate.
- [Ultralytics object-detection dataset format](https://docs.ultralytics.com/datasets/detect/)
  says no label file is required when an image has no objects. Omission alone
  does not establish that condition, so this project requires stronger,
  explicit target-completeness evidence before treating an image as a hard
  negative.
- [TrackEval MOTChallenge guidance](https://github.com/JonathonLuiten/TrackEval/blob/master/docs/MOTChallenge-Official/Readme.md)
  and the [MOT17 benchmark](https://motchallenge.net/data/MOT17/) illustrate
  sequence/ground-truth tracking evaluation, but neither is claimed here as
  warehouse-specific final evidence.

The three package definitions above are Warehouse VPC project decisions based
on those principles and the exact current evidence. They are not claims that a
named external dataset has already been qualified.

## 5. Gate handoff

P4-014 may propose numeric gates and the experiment matrix using this explicit
insufficiency result. It may not silently fill any gap. Acquiring or admitting
an exact new hard-negative, temporal, or blind-final input requires founder
approval through `G4-FINAL-DATA`; training remains separately gated.
