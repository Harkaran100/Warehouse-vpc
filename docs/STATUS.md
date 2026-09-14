# Current Project Status

**As of:** 2026-09-14

This is the only document that tracks live phase progress, current ticket
state, and presently granted execution authority. The roadmap owns phase
outcomes, phase plans own scope and gates, architecture documents own stable
contracts, and Git owns commit history.

## Phase status

| Phase | State | Current meaning |
|---|---|---|
| 0 — recorded-video baseline | Complete | The original local pipeline and closeout evidence are retained. |
| 1 — platform foundation | Complete | Edge/cloud contracts, identity, administration, evidence, recovery, and security foundations are implemented. |
| 2 — one-camera live slice | Qualified complete | The authorized iPhone/Mac/AWS exercise proved the bounded live workflow. The fixed-camera duration exercise remains unpassed and is carried to the Phase 8 pre-pilot gate. |
| 3 — warehouse capability definition | Complete | Ten initial presets, their capability needs, the starting model/data direction, and the offline evaluation protocol are approved. |
| 4 — warehouse model development | Active | P4-014 and its exact numeric-gate packet are complete and founder-approved through `G4-GATES`. The current data still does not qualify as complete evaluation, hard-negative, temporal-tracking, or blind-final evidence; training and model promotion have not begun. |
| 5–13 | Planned | Detailed implementation remains gated by the roadmap and the preceding phase exits. |

## Phase 4 completed boundary

- P4-001–P4-008 established the model contracts, safe input boundary,
  annotation normalization, split isolation, evaluation harness, and training
  harness using synthetic evidence where appropriate.
- P4-009 admitted the exact YOLO26s base artifact and initial data inputs and
  completed a bounded, network-denied Mac/MPS smoke test.
- P4-009A retired SH17 from the current source set and admitted
  Construction-PPE. The current data sources are Addverb Warehouse, LOCO, and
  Construction-PPE.
- P4-010A, P4-010B, and P4-011A validated the replacement adapter, measured the
  current corpus, and computed dependency/similarity evidence.
- P4-012A created the replacement semantic-audit plan and is committed locally
  as `d841bb8`.
- P4-012C replaced the stopped manual-review method with a canonical
  source/class policy. All current annotation completeness stays `UNKNOWN`;
  positive-only candidates are permitted, but ordinary YOLO training remains
  blocked until exact anchor/target loss masking and sufficient separately
  qualified negative supervision are both implemented and verified.
- P4-012D applied that policy to all 28,411 admitted records and produced
  content-addressed, path-free protected manifests: 17,870 positive-only
  candidates and 10,541 visible dispositions. Exact unchanged replay produced
  identical artifact identities. The artifacts remain outside Git and
  `training_authorized` is `false`.
- P4-013 independently replayed the exact protected evidence and recorded
  `INSUFFICIENT_EVIDENCE`: zero qualified blind-final records, temporal
  sequences, or hard-negative records. The current protected aggregate is
  6,523 bytes at SHA-256
  `7a6c3a9495a34dacfc14e9db6fd87a01908235733f8915d00bde2fc98012e599`,
  bound to runner SHA-256
  `6e0c4de971c00a7454d86eab03b0f82e83eba4000e12ef5746ebab6b37df4644`.
  It authorizes no acquisition, blind access, tracker qualification, or
  training.

The legacy application runtime still points to `yolo11s.pt`. YOLO26s is the
separately admitted Phase 4 training base; it does not replace the runtime model
until a later candidate passes the required evaluation and promotion gates.

## Current Phase 4 transition

P4-012B began under its approved 22-batch manual-review plan. Batch 1 was
completed and exposed a calibration problem: domain suitability, annotation
completeness, and training eligibility were being collapsed into one subjective
outcome. The remaining 21 batches are stopped. The detailed Batch 1 ledger is
not digest-bound in current repository evidence, so its individual judgments
are not replayable. Only the approved method-retirement decision is retained;
it does not certify the corpus or authorize training.

The approved remaining sequence is:

1. **P4-014:** the non-authorizing numeric-gate and bounded-experiment proposal
   is complete and founder-approved through `G4-GATES`. Its protected
   18,698-byte packet has SHA-256
   `5961711f49f468dacbc718cfec60dfe0f59d7355cfce0295899d5802e7eaa30d`.
2. **P4-014A/P4-014B:** after exact `G4-FINAL-DATA` approval, qualify a
   target-complete development-evaluation boundary with hard negatives and
   prove partial-label loss masking before training.
3. **P4-014C/P4-014D:** under separate exact `G4-FINAL-DATA` approvals,
   qualify temporal tracking evidence and establish an independently held,
   one-access blind-final boundary before their later consumers.
4. **P4-015–P4-017:** evaluate the unchanged base, train the unified YOLO26s
   baseline only after its prerequisites and `G4-TRAIN`, qualify the exact
   model-result adapter (including PPE/person association and visibility), and
   evaluate the candidate.
5. Use a separate person-crop PPE specialist only if measured PPE or
   association results show that the unified model cannot meet the approved
   gates.

## Current authority and non-claims

- Local documentation, code, tests, and protected-data work must still follow
  the applicable ticket and named gate.
- The exact admitted inputs may remain in the protected external workspace.
- No new external input, paid compute, training run, cloud deployment, camera
  use, hardware purchase, customer data use, model promotion, or production
  claim is authorized by this status document.
- Phase 4 results are offline development evidence. They are not warehouse
  accuracy, capacity, compliance, pilot, or production evidence.

## Maintenance rule

Update this file when live progress or authority changes. Do not copy its
ticket-by-ticket narrative into the README, index, roadmap, phase plan, or
architecture references.
