# Current Project Status

**As of:** 2026-09-27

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
| 4 — warehouse model development | Active | P4-016's bounded CUDA/SageMaker implementation has completed local pre-merge review. Its final landed commit still requires fresh commit-bound artifacts and both cloud gates. Training and model promotion have not begun. |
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
- P4-016 has a bounded Mac/MPS smoke implementation. Temporary-compute
  Checkpoints 2A–2D are locally implemented and independently reviewed; the
  separate first-job closure now also implements the real one-epoch CUDA smoke
  command and an immutable-staging-aware, one-job SageMaker submission
  boundary:
  they harden framework-neutral receipt admission, retry lineage, the
  development-only gate-margin evidence, and complete checkpoint/resume state
  while adding a separate fail-closed Linux/x86_64/CUDA action, relative data-
  package boundary, pinned non-root container, and clean High/Critical image
  scan without starting training. The smoke command deterministically selects
  64 training and 64 validation samples while covering every available source
  and class, executes the exact partial-label trainer, synchronizes and hashes
  its checkpoint, and emits a canonical development-only terminal report. The
  request boundary supports only that on-demand smoke and rejects resume and
  candidate jobs. A separate, non-authorizing
  [temporary AWS compute proposal](architecture/PHASE_04_AWS_TRAINING_COMPUTE.md)
  now defines the CUDA/SageMaker preparation path. The previously qualified
  image and pending packet bind the earlier source commit and are intentionally
  stale after this implementation change; they must be rebuilt and reissued.
  No AWS resource, upload, paid job or training execution is authorized;
  `G4-COMPUTE` and `G4-TRAIN` remain separate open gates.
- The 2026-09-27 pre-merge review moved active development from the macOS
  File Provider-managed Desktop clone to a clean local clone; that relocation
  changed no tracked path or repository content. On intermediate commit
  `9dae80d`, all 708 Phase 4 Python tests, all 33 infrastructure tests, Python
  and TypeScript lint, Linux/macOS strict typing, and Python/npm dependency
  audits passed. The exact Linux/amd64 image
  `sha256:d2679d29973accd559bcdc8fb33777a2c59763babb4161c6eefa915d9b8abddf`
  passed its offline build/runtime probes and High/Critical scan. Its protected
  package was separately read back as 35,746 entries and 35 shards; the
  35-shard, 35,783-object upload manifest covered 1,306,228,723 bytes at
  SHA-256 `1732cb4377d08f0faa595bbd86e2a42eea2dabdfb0b3406c3407895f950748a0`.
  A subsequent direct-CLI review fix and this status update intentionally make
  those artifacts intermediate verification evidence, not executable cloud
  authority. The exact landed commit must be rebuilt, re-probed, re-scanned
  and re-packaged before a current compute packet can be reviewed.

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
4. **P4-016:** land the reviewed CUDA/SageMaker boundary, rebuild the exact
   commit-bound image and package, obtain `G4-COMPUTE`, pass the no-training
   managed-runtime preflight, obtain the separate `G4-TRAIN`, and only then
   run the unified YOLO26s development V1 smoke. Every result remains
   explicitly unqualified.
5. **P4-016A/P4-017:** adapt and measure the development candidate so we can
   learn what the current data supports. A separate PPE specialist remains
   conditional on measured unified-model failure.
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
