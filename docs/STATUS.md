# Current Project Status

**As of:** 2026-10-23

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
| 4 — warehouse model development | Active | P4-016 trained all three planned YOLO26s Small seeds. P4-016A's result adapter is implemented, and P4-017 retained an `INSUFFICIENT_EVIDENCE` formal outcome while selecting Seed 3 only as the provisional development model. Release qualification, tracking, export, blind-final evaluation, promotion, and deployment remain open. |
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
- P4-014 froze the numeric gates and experiment matrix through the approved
  `G4-GATES` packet. P4-014A then executed its bounded current-data check and
  correctly returned `INSUFFICIENT_EVIDENCE`; it did not manufacture missing
  evaluation, negative, temporal, or blind-final evidence.
- P4-015 consumed only the exact P4-014 gate packet and P4-014A aggregate
  report. It performed zero model loads, predictions, or evaluation attempts
  and returned `NOT_COMPARABLE`. The owner-only 1,183-byte report has SHA-256
  `dc27473d5cfb038f84c3eeeecf9a457e03dc3409f87cd662bc146fa3127552e8`.
- P4-016 completed the authorized development training path on SageMaker for
  seeds `4016001`, `4016002`, and `4016003`. Every selected checkpoint was
  copied to protected USB storage and re-hashed. Their SHA-256 identities are,
  respectively,
  `a982ab1744bf5c6559291406dd46ff4f024cb72b396ee9c4912a394fee223258`,
  `24df2f78077fc066efd6a253b32b7ae701f96efa508550cb7d23703c432d158c`,
  and `85df01f6c69b86ed061a861ec6fc4be6670b2b966dd11870033ee6d2f29b6c3d`.
  Continuation fixes preserve the selected checkpoint across bounded jobs; no
  training job or cloud resource remains authorized by this completion record.
- P4-016A implemented the exact artifact-bound YOLO26s result adapter. It owns
  the frozen twelve-class mapping, task status and uncertainty, conservative
  PPE association/visibility, explicit unsupported tracking, and deterministic
  output. Adversarial tests and real-checkpoint integration passed. Strict
  release qualification remains blocked by P4-014A's missing complete
  development-evaluation evidence.
- P4-017 evaluated all three checkpoints over the same 3,574-image frozen
  validation membership, SHA-256
  `5a4698a33c99ab912c32f554b66204eebbfe4d3fe032644e5377bfeed4a0dafb`.
  Seed 3 led the development diagnostic with mAP50–95 `0.497427`, precision
  `0.760561`, and recall `0.702242`; Seed 2 was within `0.0011` mAP50–95 and
  had higher precision. Per-class analysis found zero matched
  small-load-carrier recall for every seed and weak pallet recall, so the
  formal outcome is `INSUFFICIENT_EVIDENCE`, not a candidate freeze or release
  pass. The 11,093-byte diagnostic report has SHA-256
  `4e7d90364d1553f3a56be68d911323b41ed04e04dfea129d8447a0a6458e2b15`.
- At the founder's direction, Seed 3 is recorded only as the provisional
  development model. Its 893-byte selection record has SHA-256
  `633e4a928d278524907dcca5e4e6359a8568294365125db469d92c098d850841`
  and binds repository commit `d63db6fc8b23e0448eeb31eadcd504ce18fa8a8a`.
  A fresh twelve-image visual smoke produced 89 adapter-valid detections and
  retained annotated evidence. Small-load-carrier output is explicitly marked
  unreliable; the selection authorizes no release, deployment, or production
  claim.

The legacy application runtime still points to `yolo11s.pt`. The selected
Seed 3 YOLO26s checkpoint is a protected provisional development artifact; it
does not replace the runtime model until the required evaluation and promotion
gates pass.

## Current Phase 4 transition

P4-012B began under its approved 22-batch manual-review plan. Batch 1 was
completed and exposed a calibration problem: domain suitability, annotation
completeness, and training eligibility were being collapsed into one subjective
outcome. The remaining 21 batches are stopped. The detailed Batch 1 ledger is
not digest-bound in current repository evidence, so its individual judgments
are not replayable. Only the approved method-retirement decision is retained;
it does not certify the corpus or authorize training.

The approved remaining sequence now has a development lane and a later release
qualification lane:

1. **P4-014:** the non-authorizing numeric-gate and bounded-experiment proposal
   is complete and founder-approved through `G4-GATES`. Its protected
   18,698-byte packet has SHA-256
   `5961711f49f468dacbc718cfec60dfe0f59d7355cfce0295899d5802e7eaa30d`.
2. **P4-014B:** the development-only, source-aware partial-label loss path is
   implemented and locally verified. It masks cross-source unknown classes and
   binds its assumption to the exact current P4-012C policy; it does not claim
   qualified negatives.
3. **P4-015:** the current-data baseline is dispositioned `NOT_COMPARABLE`;
   running inference would require missing complete evaluation evidence and
   would create misleading performance numbers.
4. **P4-016:** the authorized three-seed YOLO26s Small development run is
   complete, with all exact selected checkpoints retained in protected storage.
5. **P4-016A/P4-017:** the adapter and development comparison are complete.
   P4-017 records `INSUFFICIENT_EVIDENCE`; Seed 3 is the provisional model for
   continued development, with small-load-carrier output marked unreliable.
6. **Release qualification:** before promotion, complete the deferred
   P4-014A/P4-014C/P4-014D evidence, repeat the strict baseline/candidate
   evaluation, and satisfy the remaining P4-018–P4-023 gates.

## Current authority and non-claims

- Local documentation, code, tests, and protected-data work must still follow
  the applicable ticket and named gate.
- The exact admitted inputs may remain in the protected external workspace.
- No new external input, paid compute, training run, cloud deployment, camera
  use, hardware purchase, customer data use, model promotion, or production
  claim is authorized by this status document.
- The founder decision to use current data removes new-data acquisition from
  the immediate V1 path. It does not itself grant `G4-TRAIN`.
- Phase 4 results are offline development evidence. They are not warehouse
  accuracy, capacity, compliance, pilot, or production evidence.

## Maintenance rule

Update this file when live progress or authority changes. Do not copy its
ticket-by-ticket narrative into the README, index, roadmap, phase plan, or
architecture references.
