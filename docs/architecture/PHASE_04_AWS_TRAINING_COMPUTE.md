# Phase 4 Temporary AWS Training Compute Proposal

**Parent plan:**
[`../build/PHASE_04_WAREHOUSE_MODEL_DEVELOPMENT.md`](../build/PHASE_04_WAREHOUSE_MODEL_DEVELOPMENT.md)

**Execution backlog:**
[`../build/PHASE_04_EXECUTION_TICKETS.md`](../build/PHASE_04_EXECUTION_TICKETS.md)

**Frozen experiment matrix:**
[`PHASE_04_GATE_PACKET.md`](PHASE_04_GATE_PACKET.md)

**Ticket:** P4-016 temporary-compute preparation

**Date:** 2026-09-23

**Status:** Local Checkpoints 2A–2D and the first on-demand smoke entrypoint /
submission boundary are complete; a fresh image and exact packets are required,
and both `G4-TRAIN` and `G4-COMPUTE` remain open

## 1. Outcome and authority

This proposal defines the smallest temporary AWS execution boundary needed to
run the frozen, but not execution-authorized, P4-016 development experiment on
one Linux/NVIDIA GPU. It does not authorize an AWS resource, container push,
data upload, training job, spend, model selection, promotion, deployment, or
production claim.

The frozen data, ontology, partial-label policy, model size, batch size, seeds,
epoch limits, checkpoint-selection rule and evaluation restrictions remain
unchanged. Temporary compute may change only the explicitly approved execution
environment. `G4-COMPUTE` separately governs temporary infrastructure, data
staging and spend; `G4-TRAIN` governs the training execution. An exact,
generated action packet must satisfy both gates before a training job may be
submitted. No mutating AWS call may precede the narrower authority explicitly
granted by the applicable packet.

The existing `P4016SmokeActionV1` remains the Mac/Darwin/arm64/MPS action. It
must not be widened into an implicit multi-platform action. Local preparation
adds a separate Linux/x86_64/CUDA action and receipt boundary while sharing the
platform-neutral manifest, curation, supervision, training-ledger and artifact
contracts.

## 2. Current facts and preserved invariants

| Boundary | Current or required fact |
|---|---|
| Existing local smoke | Mac/Darwin/arm64/MPS, 64 train plus 64 validation samples, one epoch, two attempts and ten minutes per attempt |
| Candidate experiment | YOLO26s, seeds `4016001`, `4016002`, `4016003`, at most 80 epochs per seed and early-stop patience 15 |
| Training shape | 640×640, batch size four, checkpoint every epoch and no in-memory dataset cache |
| Workers | Frozen candidate maximum two; the Mac smoke safely uses zero effective workers, while CUDA may use two only after qualification |
| Partial labels | Exact P4-014B source-aware policy; sample-composing augmentation remains prohibited |
| Attempts | At most twelve resumable two-hour attempts per seed |
| Candidate authority | Development-only under D4-023; no release, deployment or warehouse-performance claim |
| Blind final | Inaccessible to preparation, smoke, candidate training and diagnostic evaluation |
| Concurrency | Exactly one SageMaker training instance and one candidate attempt at a time |

Changing any preserved value creates a new experiment proposal rather than a
compute-only implementation detail.

## 3. Proposed execution profiles

| Profile | Purpose | Compute | Payment mode | Data extent |
|---|---|---|---|---|
| Existing Mac smoke | Preserve the proven local integration path | Darwin/arm64/MPS | none | exact 64/64 subset |
| AWS CUDA smoke | Prove the packaged Linux/CUDA path and checkpoint output | one `ml.g5.2xlarge` | on-demand | exact 64/64 subset |
| AWS resume qualification | Prove a terminated process resumes complete state | one `ml.g5.2xlarge` | on-demand unless the exact packet says Spot | disposable smoke subset only |
| AWS candidate attempt | Run one frozen seed and one bounded attempt | one `ml.g5.2xlarge` | Managed Spot by default | frozen train/validation partitions |
| AWS candidate fallback | Continue one exact seed when Spot availability is operationally unsuitable | one `ml.g5.2xlarge` | on-demand | same exact partitions and checkpoint lineage |

The smoke profile uses on-demand capacity to separate code, image and data
errors from Spot availability. Managed Spot is the default for candidate
attempts only after checkpoint restoration passes. Spot and on-demand use the
same A10G-class instance shape; a payment-mode change cannot change training
parameters or erase attempt history.

Executed training evidence still proves only the Mac smoke. Local preparation
now implements the CUDA action/package boundary, CUDA trainer seam, complete
resume-state contract, cross-attempt checkpoint selection and three-seed action
shape, but it has not materialized the full-data package or run that action.
The Mac smoke's resident-memory value is a sampled observation after
training/validation batches, not an operating-system hard limit. Later code and
reports must retain those distinctions.

## 4. Architecture boundary

```text
reviewed main commit + exact manifests + admitted model
                         |
                         v
             immutable linux/amd64 image
                         |
                         v
private S3 input -- SageMaker training job -- private S3 checkpoint/output
                         |
                         v
       canonical terminal receipt + existing training ledger
```

The host-side orchestrator may call AWS APIs. The training container may not.
SageMaker network isolation is mandatory, no AWS credentials are exposed inside
the container, and SageMaker performs the declared input, checkpoint and output
transfers outside the container boundary.

The initial design does not require SageMaker Studio, a notebook instance, a
model endpoint, a warm pool, a VPC, a NAT gateway, Kubernetes, distributed
training or more than one GPU. A later requirement must justify any of those
resources independently.

## 5. Required action and receipt identities

The authority chain remains outside Git as three canonical, owner-only,
immutable artifacts retained through verification and teardown:

1. **Compute/staging packet.** This binds its schema/action/ticket identity,
   `G4-COMPUTE` decision and expiry, repository commit and clean-tree assertion,
   AWS account and `us-east-1`, the intended S3/ECR/role/log resources and
   least-privilege controls, expected content-addressed upload manifest,
   maximum retained bytes, current quota/price/credit observations, cumulative
   budget ceiling, retention and teardown scope. Its digest is bound into every
   infrastructure, image-push and upload request it authorizes.
2. **Staging receipt.** This binds the compute/staging packet digest and records
   the actual resource identities, immutable ECR image digest, observed
   staged-byte/cost facts, and every staged object as either a write-once
   content-addressed key or bucket, key, S3 `VersionId` and SHA-256 together.
   It also records remaining teardown obligations.
3. **Training-job packet.** This binds the first two artifact digests, current
   `G4-COMPUTE` and `G4-TRAIN` decisions and expiries, SageMaker service and
   exact instance type/count, on-demand or Managed Spot mode, maximum runtime
   and wait, Linux/CUDA/PyTorch/Ultralytics/Python identities, exact base model,
   dataset/split/conversion/curation/membership identities and staged object
   versions, execution role and network isolation, `File`/fully replicated
   input, revalidated 50-GiB volume, disabled remote debug/side services/job
   retry, and exact seed/attempt/resume/epoch/batch/worker/image/augmentation/
   cache/early-stop/checkpoint values. Immediately before approval/submission,
   it also binds refreshed quota, unit price, applicable credit, observed
   attributable spend, the next attempt's full on-demand reservation and the
   remaining authorized amount. It fixes blind-final access at zero and
   promotion/deployment at false. Its digest is bound into the job request and
   terminal receipt.

Action admission must recompute and compare the current partial-label policy
identity. Merely accepting a syntactically valid declared digest is insufficient
because it could make otherwise valid execution provenance misleading.

The terminal receipt must bind the training-job packet and chained staging
receipt digests and record the SageMaker job ARN/name, immutable image digest,
terminal status, safe failure code, start/end times, training and billable
seconds when AWS supplies them, final checkpoint lineage, immutable output
object identities/digests, resource observations and teardown state. It must
not contain credentials, signed URLs, raw annotations or media.

## 6. Trainer portability seam

Later implementation must preserve three distinct layers:

1. **Platform-neutral candidate definition:** exact inputs, supervision,
   parameters, attempts, checkpoints, outputs and ledger transitions.
2. **In-container trainer backend:** explicit MPS or CUDA device admission,
   Ultralytics integration, partial-label batch attachment, resource
   observation, checkpoint save/load and canonical terminal result.
3. **Provider orchestrator:** AWS request construction, job observation,
   receipt admission, cost accounting and teardown. Provider state cannot
   alter model semantics.

No `auto` device, CPU fallback, mutable image tag, mutable model alias or
runtime package download is permitted. The CUDA path must fail before training
if the exact GPU, image, dependency, input or checkpoint identity is absent.
The existing absolute-path 64/64 Mac smoke tree remains local-only; CUDA uses a
separate relative-path, digest-bound full-data package rather than rewriting the
Mac format.

### 6.1 Known contract gaps that Checkpoint 2 must close

The current generic harness is a useful base, but it cannot honestly encode the
frozen candidate definition without focused changes:

- its global maximum is eight attempts per run while the frozen candidate
  permits twelve;
- its conservative eight-MiB ledger capacity is not proven sufficient for the
  complete multi-attempt checkpoint history;
- a successful attempt can currently select only a checkpoint emitted by that
  attempt, which can hide a better validation checkpoint retained by an earlier
  resumed attempt;
- the concrete Ultralytics trainer is Mac-specific and forces zero workers;
- current stock checkpoint handling does not prove random/sampler and
  early-stopping state restoration;
- the declared `validation.minimum-gate-margin` checkpoint metric has no
  candidate-training implementation;
- the harness admits an in-process trainer receipt but has no pure boundary for
  admitting a canonical terminal receipt returned by a remote job;
- the current smoke report and action cannot represent three seeds, cumulative
  epochs, cloud job identity or Spot/on-demand state.

Later local implementation must not weaken validators. The smallest safe
capacity change is to introduce a dedicated 32-MiB training-ledger limit while
leaving the generic eight-MiB plan, request, receipt and artifact limit intact;
the frozen maximum requires approximately 24.75 MiB (25.95 MB) under the
existing conservative proof.
It must select the best eligible checkpoint across the complete same-run
lineage, record its source attempt, implement the deterministic development-only
margin measurement, and add a pure remote-receipt admission boundary. Explicit
candidate/cloud schemas must not change the accepted bytes of the Mac smoke
schemas.

That local work is intentionally split and requires separate approval before it
begins:

- **Checkpoint 2A — framework-neutral correctness:** expand only the bounded
  attempt/ledger capacities, admit remote receipts through the same pure
  validator, select checkpoints across an exact same-run lineage, bind the
  executed partial-label policy, and implement the development-only margin.
- **Checkpoint 2B — complete interruption state:** add the warehouse-owned
  checkpoint bundle and prove deterministic fixture equivalence between an
  uninterrupted run and a terminate/resume run.
- **Checkpoint 2C — CUDA packaging contract:** add the separate Linux/x86_64/
  CUDA action, relative full-data package contract and local container build/
  scan checks while preserving the accepted Mac smoke bytes.
- **Checkpoint 2D — non-mutating AWS boundary:** synthesize the least-privilege
  provider plan, upload manifest, exact compute/staging packet and training-job
  packet schema/template without creating a resource, pushing an image,
  uploading data or submitting a job.

Fixture and local-container tests can qualify contract behavior only. Actual
CUDA kernels, A10G admission, SageMaker checkpoint synchronization, network
isolation and Spot recovery remain unproven until separately authorized AWS
smoke and resume exercises pass.

## 7. Checkpoint and interruption contract

Every retained checkpoint must include enough state to continue the same
attempt lineage:

- model and exponential-moving-average weights where used;
- optimizer and learning-rate scheduler;
- scaler, completed epoch and early-stopping best value/epoch/patience state;
- Python, NumPy, Torch CPU and every CUDA random-number-generator state;
- exact seed and data/sampler ordering state or a deterministic reconstruction;
- partial-label policy, class order and sample-membership identities;
- training parameter and container-image identities;
- validation metric needed by the frozen checkpoint-selection rule.

A local/container qualification must compare an uninterrupted control with a
terminate-and-resume path before Managed Spot is eligible. A missing or
incompatible state is a correctness failure, not permission to restart silently
or select a favorable result.

Because the pinned stock Ultralytics checkpoint does not contain every required
state, the warehouse-owned checkpoint bundle must add and validate the missing
state rather than describing `last.pt` alone as resumable evidence.

## 8. Minimal AWS resource set

| Resource | Required controls | Lifetime |
|---|---|---|
| General-purpose S3 bucket, optionally with a dedicated prefix | block public access, bucket-owner enforced, encryption at rest, TLS-only policy and versioning at the bucket; exact versioned action prefixes | retain through P4-017 verification, then approved teardown |
| Private ECR repository | immutable tags, digest-only consumption, scan-on-push, no unresolved critical finding, lifecycle for unreferenced images | retain exact image through reproducibility window |
| SageMaker execution role | least privilege to exact S3 prefixes, exact ECR image and required log actions; no administration permission | temporary; delete after retained jobs no longer need it |
| CloudWatch training logs | 30-day retention, no raw media/credentials, safe metrics only | expire under declared retention |
| SageMaker training job | one `ml.g5.2xlarge`, one instance, 50 GiB volume, network isolation, no remote debug, omitted `RetryStrategy`, stopping condition and tagged action identity | terminates at success, failure or bound |

The existing founder IAM user is an operator, not the training-job role.
`AdministratorAccess` must not be copied into the execution role.

## 9. Cost and runtime boundary

The proposed total Phase 4 temporary-compute ceiling is **USD 60**, including
compute, training storage, S3, ECR and CloudWatch attributable to this action.
This is a proposal, not spending authority. The exact approval packet must
re-read the applicable credit and on-demand unit price immediately before
approval.

AWS Budgets is an alerting control, not an immediate hard stop. Enforced limits
therefore include one instance, one job at a time, per-job stopping conditions,
bounded Spot wait, refusal to submit when the remaining authorized amount is
insufficient, and an owner-visible cumulative cost ledger. Before submission,
the controller reserves each attempt at the complete on-demand upper bound even
when Spot is requested; a later job is refused when observed upper-bound spend
plus the next complete reservation would exceed USD 60. SageMaker
`RetryStrategy` remains omitted. Managed Spot's intrinsic within-job
interruption/restart is permitted only within the declared maximum wait and
checkpoint contract; it is not authority to submit a new job. No on-demand
fallback may exceed the approved ceiling.

Proposed thresholds are:

- on-demand CUDA smoke: trainer limit 600 seconds and overall job runtime at
  most 1,200 seconds;
- candidate attempt: runtime at most 43,200 seconds under the explicit
  `p4-016-candidate-runtime-extension-2026-10-19` execution amendment; this
  operational extension does not change the frozen data, seeds, optimizer,
  epoch ceiling, early stopping, checkpoint interval or evaluation gates;
- Spot candidate attempt: maximum wait at most 86,400 seconds and greater than
  its runtime limit;
- one seed checkpoint after the first terminal attempt to recompute projected
  duration and spend before seeds two and three;
- stop before submission when conservative projected total exceeds USD 60 or
  would consume the protected credit reserve defined in the action packet.

## 10. Data staging boundary

Preparation may build and verify an upload manifest while the external modeling
volume is connected. Before `G4-COMPUTE`, it may not create the bucket or upload
an object.

The upload manifest must include only exact candidate train/validation media,
labels, source-aware supervision, admitted base weights and the contracts needed
to execute them. It must record object keys, byte sizes and SHA-256 digests and
prove that blind-final, unrelated source archives, credentials, local paths,
review exports and historical retired inputs are absent.

Staged inputs, checkpoints and outputs must use write-once content-addressed
keys or retain the exact S3 `VersionId` alongside bucket, key and digest. A
mutable bucket/key reference alone is never execution or receipt identity.

## 11. Ordered execution and approval checkpoints

1. Review and land the local P4-016 smoke baseline.
2. Implement and review the separate Linux/CUDA contracts and trainer.
3. Bind declared partial-label policy identity to the policy actually executed
   and prove checkpoint/restart behavior with non-authoritative fixtures.
4. Build, scan and test the target container locally without pushing it.
5. Implement and synthesize the AWS stack and request adapter without applying
   either.
6. Revalidate the protected external inputs and produce the exact upload
   manifest without uploading.
7. Independently review the code, tests, image, infrastructure plan, price,
   credit, retention, teardown and exact compute/staging packet.
8. Stop for founder `G4-COMPUTE` approval of the exact infrastructure, staging,
   spending and teardown packet.
9. Only after that approval, provision and stage exactly what its narrower
   authority permits.
10. Admit the immutable staging receipt, generate the exact training-job packet
    with refreshed cost/quota facts, and independently review both.
11. Stop for the separate `G4-TRAIN` approval before submitting the on-demand
    smoke job; both gates must be current at submission.
12. After smoke and resume qualification pass, execute one Spot seed at a time
    with the declared seed-one cost checkpoint.

## 12. Stop conditions

Preparation or execution stops when:

- the baseline was dirty when a preparation checkpoint began, changes escape
  that checkpoint's approved files, or an image/action packet is built from an
  uncommitted or unapproved commit;
- an input, image, dependency, action, checkpoint or output digest is absent or
  changed;
- the protected volume is unavailable or its ownership/device boundary fails;
- the proposed action changes a frozen model/data/experiment parameter;
- CUDA admission fails or any path attempts CPU/MPS fallback in AWS;
- the container can reach a network or obtain AWS credentials;
- resume cannot prove complete compatible state;
- a report describes sampled Mac RSS observation as a hard memory cap;
- public access, a wildcard data permission or an administrative execution role
  appears in the synthesized infrastructure;
- remote debug, Debugger, Profiler, TensorBoard, a non-empty SageMaker
  `RetryStrategy` or a training volume above the reviewed size appears;
- more than one instance/job, an endpoint, Studio, notebook, warm pool, NAT or
  undeclared persistent resource appears;
- projected or observed cost crosses its action threshold;
- blind-final or unapproved data becomes reachable;
- a result is presented as release, deployment, safety effectiveness or
  warehouse performance evidence.

## 13. Checkpoint 1 completion boundary

Checkpoint 1 is complete when the existing P4-016 baseline is clean and tested,
this non-authorizing architecture has an independent review, the temporary
feature branch exists, and no AWS mutation, upload, paid compute, stage, commit
or push of Checkpoint 1 changes has occurred. The separately approved
Checkpoints 2A–2D may then close their explicit local boundaries without the
external modeling volume except where 2C/2D must inspect the full-data package
or construct its upload manifest.

## 14. Checkpoint 2A completion record

Checkpoint 2A is locally implemented and independently reviewed. The shared,
framework-neutral harness now:

- admits canonical local or remote trainer receipts through the same fail-closed
  validation path, with remote admission requiring operating-system network
  isolation;
- supports at most 12 attempts per planned run while keeping ordinary artifacts
  at eight MiB and using a dedicated 32-MiB bound only for the attempt ledger;
- selects the deterministic best eligible checkpoint across resumable attempts
  and binds a stable same-run lineage-ledger artifact into the run manifest;
- binds the exact validation membership and approved partial-label policy to the
  development-only checkpoint-selection metric;
- recomputes all 36 frozen gate cells from canonical count/bin observations,
  enforces the ten-bin calibration scheme, and preserves the existing P4-014
  packet and Mac smoke canonical bytes.

That completion boundary authorized no AWS resource, upload, image push, paid
compute, training job, candidate claim, promotion or deployment; Checkpoints
2B–2D and both `G4-COMPUTE` and `G4-TRAIN` were still open at that point.

## 15. Checkpoint 2B completion record

Checkpoint 2B is locally implemented and independently reviewed. The
framework-neutral continuation boundary now:

- defines a canonical warehouse-owned checkpoint bundle whose logical
  checkpoint identity covers the exact component inventory: model, optional
  EMA, optimizer, scheduler, optional scaler, Python/NumPy/Torch CPU and
  accelerator RNG state, sampler and loader-generator state;
- permits epoch-boundary continuation only and binds exact epoch/global-step/
  sample progress, class order, seeds, train/validation memberships, partial-
  label policy, parameters, execution environment, container, accelerator,
  device count, feature flags, early-stopping policy/state and selection
  metric;
- requires every retained checkpoint under a continuation-enabled plan to
  carry an admitted bundle, rejects a nominally resumable failure with no
  complete checkpoint, and prevents a bare historical checkpoint from entering
  new-policy lineage selection;
- preserves parsing of historical schema-v1 resume records while requiring an
  admitted bundle for every newly planned resume;
- requires every continuation-enabled ledger consumer to receive the exact
  canonical bundle artifacts referenced by that ledger, verifies each bundle
  against its source request, checkpoint and frozen continuation policy, and
  rejects missing, invented, mismatched, duplicate or surplus evidence before
  either RESUME or RESTART lineage can be planned;
- proves with a deterministic serialized fixture that an uninterrupted path and
  an actual bundle-load/resume path reach the same terminal state, sample
  order, metric trace and selected checkpoint, with distinct epoch and global-
  step accounting. The comparison artifact binds the fixture runner, restored
  bundle, serialized prior trace, interruption boundary and target horizon.

The bundle binds component identities; it does not assert that remote component
objects exist. Local CUDA packaging must prove loadability in Checkpoint 2C,
and Checkpoint 2D/AWS staging must bind every remote object version and digest
before a resume job can be authorized. Therefore this completion record is not
Managed Spot qualification and authorizes no AWS resource, upload, image push,
paid compute, training job, candidate claim, promotion or deployment.
Checkpoint 2D and both `G4-COMPUTE` and `G4-TRAIN` remain open.

## 16. Checkpoint 2C completion record

Checkpoint 2C is locally implemented and reviewed. The separate CUDA boundary
now:

- defines a non-authorizing Linux/x86_64/CUDA action for exactly one NVIDIA
  A10G, three frozen seeds, the bounded attempt/epoch/worker settings and no
  CPU/MPS fallback;
- defines a path-independent, sharded package inventory that binds the exact
  frozen candidate manifest, base model, supervision policy, train/validation
  membership and every media/label pair while rejecting links, hidden or
  protected scopes, missing bytes, mutations and surplus files;
- provides a CUDA-only partial-label trainer seam that reuses the admitted
  supervision behavior without changing the accepted Mac smoke schemas or
  bytes;
- builds from digest-pinned PyTorch and `uv` images, installs the repository
  lock, runs as `65532:65532`, has no exposed port or runtime download path,
  and defaults to the non-authorizing build probe;
- qualifies the final local Linux/amd64 image as
  `sha256:487cbe4f4a24276bc0a2cba8f1de27eae121b76c330937f5c95ef985696f5739`
  under a read-only, network-denied, capability-dropped probe; and
- scans that image with digest-pinned Trivy 0.74.0 and the then-current
  vulnerability database, with zero High or Critical findings. The inherited
  unused Linux development headers and duplicate vulnerable base-image Pillow
  installation were removed; the runtime retains the exact locked Pillow
  12.3.0 package.

This local ARM-hosted build and identity probe does not execute a CUDA kernel,
prove A10G availability, materialize or upload the protected full-data package,
push the image, create AWS resources, spend cloud funds or run training.
Checkpoint 2D must still produce the non-mutating provider plan and exact
staging/compute packets. Actual CUDA, network-isolation and resume behavior
remain gated by separately approved AWS smoke and interruption exercises.

## 17. Checkpoint 2D implementation record

Checkpoint 2D's non-mutating implementation is locally complete and reviewed.
It now:

- synthesizes a dedicated, bootstrapless, account- and `us-east-1`-bound stack
  that is absent from the ordinary application deployment and contains exactly
  one private versioned S3 bucket and TLS-only policy, one private immutable
  scan-on-push ECR repository, one retained 30-day log group, and one
  SageMaker-only execution role plus its digest-scoped policy;
- rejects any synthesized resource, parameter, retention control, trust
  relationship or IAM statement outside that exact reviewed shape and never
  places a SageMaker training job in CloudFormation;
- materializes the exact protected candidate train/validation package using
  relative paths, verifies bytes while copying, detects source mutation, and
  produces a canonical sharded upload inventory with no blind-final data,
  source archives, credentials, review exports or local absolute paths;
- binds the clean repository commit into the CUDA image as OCI provenance and
  requires the inspected local image, rather than a caller-supplied digest, to
  carry that exact commit before a pending compute packet can be assembled;
- defines canonical current-fact, compute/staging, immutable versioned staging-
  receipt and training-job contracts with exact quota, price, applicable-
  credit, observed-spend, retained-byte, cost-reservation, approval-expiry and
  protected-credit checks; and
- renders only an explicitly non-submittable `CreateTrainingJob` request
  template. The real container training entrypoint and a submittable request
  adapter remain named prerequisites, so this checkpoint cannot accidentally
  start paid training.

Read-only verification on 2026-09-23 confirmed that both the on-demand and
Managed Spot `ml.g5.2xlarge` quotas are one, current-month SageMaker cost is
zero (estimated), and no P4-016 stack, bucket, repository, role, log group or
training job exists. The locally synthesized six-resource plan passes exact
admission. Those observations created no AWS resource and granted no spending
authority.

The exact local completion artifacts bind repository commit
`556971086a65d5e7442bdd33279cfad1814d90b1` and are:

- Linux/amd64 image
  `sha256:c791afdc56ef20adfb7a9bd5fdb63117a628b12a5b9bb536b9b6859ff1be7284`,
  which passed the network-disabled/read-only probe and the High/Critical
  vulnerability scan;
- full protected package manifest
  `835d47f1c5cd2960c02829c4628ad41ebb6e3835c7aaa2661ed7f812a6ccab44`;
- 35-shard upload manifest
  `586d395c519b5e35c325cc9d09bdf280fd44e11f285948ff421b8108f5c4cf76`,
  covering exactly 35,783 objects and 1,306,228,723 bytes;
- non-deploying resource plan
  `3f3a0a7552b17d9b3826253d173e838205c36b62be55c84a232d90a79ad0c925`;
  and
- independently parsed pending `G4-COMPUTE` packet
  `6eec865d0ad37d8f4289e0880b75fdf63aae5b1086bdf2504fbe896a182eb288`.

That pending packet uses the current conservative applicable-credit estimate,
protects the final USD 5 of that credit and keeps infrastructure creation,
image push, data upload, paid compute and training authority false. Its current-
fact observation is intentionally short lived; any later approval requires a
fresh exact packet rather than mutating or relying on this stale one. No AWS
resource, image push, data upload, paid compute or training was created by
Checkpoint 2D.

## 18. First-job local execution closure

The post-Checkpoint-2D first-job boundary is locally implemented and reviewed.
It closes only the prerequisites for the initial on-demand CUDA compatibility
smoke:

- `run-training` admits the exact action, package, Linux/x86_64 runtime and one
  NVIDIA A10G before trainer construction; CPU/MPS fallback and any purpose
  other than `CUDA_SMOKE` are rejected;
- the smoke selection deterministically chooses exactly 64 training and 64
  validation samples while covering every source and mapped positive class
  available in each partition, without copying or mutating protected package
  bytes;
- the current source-aware supervision record for every selected sample is
  loaded canonically and enforced by the partial-label trainer for exactly one
  epoch, batch four, 640-pixel input and two workers;
- the retained checkpoint is copied to the SageMaker checkpoint directory,
  source and synchronized hashes must agree, and a canonical terminal report
  remains explicitly development-only and non-promotable; and
- the final request adapter repeats gate, staging-receipt, object-version,
  package-control, image, source/container provenance, current-fact, cumulative
  budget and protected-credit admission. It yields one idempotently named
  on-demand smoke request but never calls AWS itself.

This closure deliberately does not authorize or implement candidate training
or interruption/resume qualification. Those purposes remain rejected until the
real A10G smoke succeeds and the next bounded execution step is reviewed.

The Checkpoint 2D image, CUDA action, upload manifest and pending compute packet
above bind repository commit
`556971086a65d5e7442bdd33279cfad1814d90b1`. They remain valid historical
evidence, but they cannot carry this later entrypoint code. Before any upload or
job, the new clean commit must be rebuilt, probed and scanned; its new image,
action, upload manifest, current AWS facts and approval packets must replace
those stale execution artifacts. The protected candidate package itself may be
reused only if its full digest verification still passes.

## 19. Managed-runtime compatibility boundary

The retained failed compatibility jobs demonstrated that an image-time owner
on `/opt/ml` is not evidence about the SageMaker runtime. SageMaker overlays
its input, model, output and checkpoint locations after the image is built.
The former local probe mounted `/opt/ml/output/data` already owned by
`65532:65532`; it therefore could not reproduce a provider-owned mount and did
not detect the `OUTPUT_DIRECTORY_UNSAFE` failure.

Before another training attempt, the exact image must pass two separate
boundaries:

1. The local provider-contract probe uses root-owned model, output and
   checkpoint mounts, read-only training/control inputs, a read-only container
   filesystem, no network and only the capabilities needed to prepare the
   exact mount roots and drop privileges. It proves the process reaches
   `65532:65532` across its real, effective and saved IDs, has no permitted,
   effective or ambient Linux capabilities, sets Linux `no_new_privs`, can
   read both input channels, can create and remove a private probe in all three
   writable locations, and rejects the former direct non-root startup.
2. A bounded real SageMaker preflight runs the same final digest with network
   isolation. It admits the exact A10G, dependency versions, action, package
   manifest and full staged package; probes the actual managed paths; writes
   one safe preflight receipt; and exits without constructing a trainer or
   running an epoch. Its separate canonical packet and submission retain and
   revalidate the exact staged receipt, image digest and packet before every
   materialization. No command is retained as mutable state: materialization
   hard-codes `sagemaker-preflight` for at most ten minutes and keeps training
   authorization false. Mutating a returned AWS request cannot alter the
   retained authority or a later request.

The bootstrap never walks or changes an input channel and never recursively
changes provider data. It opens each exact writable path component without
following symbolic links, changes only the three mount-root descriptors, then
drops supplementary groups, group ID and user ID before the CUDA module is
imported, then sets `no_new_privs` before executing it. A local pass alone is
not a managed-service claim, and a preflight
pass is not model training or evidence that the one-epoch smoke will succeed.
It closes the provider-startup boundary that the prior verifier omitted.
