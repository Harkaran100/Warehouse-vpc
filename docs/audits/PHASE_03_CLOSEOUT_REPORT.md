# Phase 3 Warehouse Capability and Rights Definition Closeout Review

**Report version:** 1.0
**Review date:** 2026-09-01
**Status:** Founder-approved; Phase 3 closed 2026-09-01
**Entry baseline:** `431e1f7d97116c6adb6e4c07bbf56c84611e5f37`
**Audited Phase 3 head:** `b983a46135acb3dceae5c565ab48bb371ead816b`

**Later source-selection note:** This report accurately records the Phase 3
decision at closeout. Phase 4 decision D4-015 later retired SH17 and replaced
it with exact admitted Construction-PPE; the old source choice is not current.

## 1. Disposition

P3-001 through P3-007 have traceable, documentation-only outputs, and the
independent P3-008 review found no code, dependency, infrastructure, model,
dataset-media, training, deployment, spend, secret, or personal-data change in
the audited interval. The exact-ten portfolio, reusable architecture, privacy
boundary, human-review boundary, leakage controls, and evidence/claim
separation are suitable to retain.

The first review pass identified two decision-scope conflicts in the selected
model and dataset records. On 2026-09-01 the founder resolved both: repository
documents select technical paths and retain engineering provenance controls.
YOLO Small remains selected, Medium remains conditional, and Addverb Warehouse,
LOCO v1, and SH17 remain the initial technical data stack.

The approved correction does not authorize acquisition, training, spend,
implementation, or deployment. Those actions remain owned by their later
phases. The checks in §4 passed, the founder approved this closeout on
2026-09-01, and Phase 3 is closed.

## 2. Audited evidence interval

| Ticket | Commit | Primary evidence |
|---|---|---|
| P3-001 | `0562842` | Research controls, current-capability inventory, decision IDs and authority boundary |
| P3-002 | `86e3ea4` | Warehouse preset evidence, scoring and dispositions |
| P3-003 | `e06a683` | Reusable capability, model-task, configuration, evidence and multi-rule mapping |
| P3-004 | `ac877db` | Model/training-stack assessment |
| P3-005 | `85adb51` | Dataset media, annotation, metadata, code, weight, provenance and leakage inventory |
| P3-006 | `2a33fbd` | Offline model and recorded-rule evaluation protocol |
| P3-007 | `b983a46` | Founder-approved portfolio and planning decisions |

The interval changes 12 Markdown files with 3,195 insertions and 89 deletions.
It contains no runtime, test, package, lockfile, infrastructure, generated
artifact, media, weight or dataset-content change.

## 3. Independent review results

### 3.1 Clean areas

- The portfolio counts reconcile to 13 `ADVANCE`, 9 `HOLD`, 1 `REFRAME` and 3
  `REJECT`; the approved exact ten are distinct, observable and not filler.
- The approved presets reuse an industry-neutral procedure/evidence/trust spine.
  Warehouse vocabulary and model packages remain separable product layers.
- No additional material template-specific implementation fork was found.
- Evaluation separates model-task evidence, recorded-rule evidence and later
  real-site evidence; it includes source grouping, duplicate controls, blind
  final-test handling, denominators, insufficiency rules and claim limits.
- Identity, facial recognition, intent, hidden state, automatic external action,
  compliance, capacity and production-performance claims remain prohibited.
- Phase 0–2 history, including the deferred P2-029 fixed-camera qualification,
  remains intact.
- No external mutation, purchase, account action, download, training,
  deployment, camera use or spend occurred during P3-001–P3-007 or this review.
- No unresolved input-rights question is silently cleared: the selected
  technical paths still must pass the general admission gate before
  acquisition, training, evaluation or release.

### 3.2 Founder-resolved review findings

#### F3-008-01 — Model decision mixed technical and business gates

**Disposition:** Resolved by founder direction on 2026-09-01

D3-002 now records the technical selection directly: YOLO Small is the starting
family and Medium is considered only if Small fails frozen quality gates. Phase
4 must still bind the exact generation, source artifact, digest, tracker,
preprocessing, runtime and export configuration. Those are engineering
reproducibility and supply-chain controls, not a reopened model choice.

#### F3-008-02 — Dataset decision conflicted with technical-use statuses

**Disposition:** Resolved by founder direction on 2026-09-01

D3-003 now treats Addverb Warehouse, LOCO v1, and SH17 consistently as the
initial technical data stack. Exact versions/digests, source grouping,
duplicate quarantine, ontology normalization, label audits, privacy handling,
and exclusion from the untouched real fixed-camera final test remain mandatory.
Unknown Addverb capture/grouping facts and SH17's stock-image/domain limits are
recorded as evaluation limitations rather than silently ignored.

### 3.3 Corrected documentation defects

The following independent-review findings did not change the founder's product
direction and were corrected during P3-008:

- Describe Phase 4's output as an exact, versioned **model-artifact set/model
  package release**, not necessarily one monolithic model, because the approved
  ten require several conceptual model tasks.
- Prohibit template-specific evaluator implementations while still requiring
  isolated evaluator state for every configured rule.
- Reconcile omitted preset references in the summary rows for `I-05`, `I-06`,
  `M-WH-02` and `M-WH-04`.
- Make P-06 require observed vehicle motion or motion within a bounded recent-
  activity window; a schedule may gate the rule but cannot alone prove active
  traffic.
- Describe P-05 as calibrated physical-distance **or** explicitly image-defined
  interaction geometry, with uncertainty boundaries.
- Clarify that the reusable `I-08` contract/renderer is core while warehouse
  wording, questions, defaults and guidance belong to the warehouse package.
- Correct stale wording that says exact presets or numeric recommendations are
  still unknown; the exact ten and evaluation formulas are approved, while
  numeric tolerances remain intentionally deferred.
- Update the cited RF-DETR stable release record.

## 4. Verification evidence

The full repository gate, `make check`, passed. It included:

- Ruff, ESLint, Linux and Darwin mypy, TypeScript and OpenAPI drift checks;
- 860 passing Python, Node, browser and infrastructure tests, with 132 expected
  cloud-integration skips and no failures;
- two successful production web builds and a successful CDK synthesis;
- Python and npm dependency audits with no known vulnerabilities in the
  checked dependencies;
- immutable/read-only CI security validation; and
- repository, generated-artifact and controlled-canary secret scans.

The separately run focused Phase 0–2 regression selection also passed:

```text
357 passed, 5 skipped, 3 deselected, 1 deprecation warning
```

The skips/deselections are expected integration/selection boundaries; the
warning is an existing Starlette deprecation notice. The repository secret
scanner self-test passed with two withheld canary detections. The final
repository scan passed across all 3 configured scopes, and the generated-
artifact scan passed across all 4 configured scopes.

Seventy-two referenced external links were checked. Sixty-eight responded
directly. Addverb and two U.S. Bureau of Labor Statistics pages rejected the
automated client but remained accessible through browser verification. The
MOTChallenge reference timed out and is non-material because it is retained
only as excluded method context. Material model and dataset findings were
rechecked against publisher, repository or vendor sources.

## 5. Residual limits that remain valid

Phase 3 remains a research and decision phase. Even after closeout it will not
prove warehouse accuracy, fixed-camera suitability, multi-camera capacity,
production reliability, customer fit, compliance or safety effectiveness. It
will not authorize data/model acquisition, accepting vendor terms, paid
compute, training, implementation, deployment, hardware procurement or an
external pilot.

Numeric model and rule tolerances remain Phase 4/5 freeze decisions made after
the exact data and error costs are characterized and before blind final-test
access. The representative fixed-camera qualification remains assigned to the
Phase 8 pre-pilot gate.

## 6. Approved P3-007 clarification

The founder approved the following narrow disposition on 2026-09-01:

1. Retain the exact ten presets, YOLO Small technical selection, evaluation
   protocol, local-first/no-spend boundary and reusable architecture.
2. Keep exact model generation, artifact/digest binding, tracker selection,
   preprocessing, runtime, export equivalence and release evidence as Phase 4
   engineering controls.
3. Retain Addverb Warehouse, LOCO v1, and SH17 as the initial technical data
   stack, subject to exact-version/digest intake, source grouping, privacy,
   leakage, quality and representativeness controls.
4. Permit detailed Phase 4 **planning** after P3-008 founder closeout.
   That closeout was approved on 2026-09-01. Acquisition, training, spend,
   implementation and deployment remain separately gated.

This clarification changes no runtime behavior, preset selection, model choice,
data-stack choice or committed spend. It makes the research documents apply the
founder's technical decisions consistently.

## 7. Approval and next action

- P3-008 execution authority: **Granted by the founder on 2026-09-01**.
- Independent review: **Complete; two decision-level conflicts found**.
- Approved corrections: **Applied and verified**.
- P3-008 closeout: **Founder-approved 2026-09-01**.
- Phase 3 status: **Closed**.
- Phase 4 detailed-planning authority: **Effective**.
- Push authority: **Not granted**.

This closeout commit records the founder's approval. It does not grant any
additional external-action, acquisition, training, spend, implementation,
deployment, camera, hardware, or push authority.
