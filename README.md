# Warehouse Visual Procedure Compiler

A computer vision system that monitors warehouse operations through existing fixed cameras. It detects objects, evaluates them against configurable zone rules, and produces evidence-backed shadow-mode events for human review — turning a written SOP into something the camera can continuously verify.

> v1 runs on Apple Silicon (MPS backend). See [`docs/build/LAYER_01_DEV_ENVIRONMENT.md`](docs/build/LAYER_01_DEV_ENVIRONMENT.md) for setup.

**Status:** The recorded-video v1, Phase 0, Phase 1 platform foundation, and the
qualified Phase 2 functional live slice are complete. Phase 2 tickets
P2-001–P2-028 are implemented and verified through the controlled AWS and
authorized iPhone/MPS workflow. P2-029's fixed-camera qualification remains
unpassed and unwaived; ED2-003 reassigns its representative exercise to the
Phase 8 pre-pilot gate. The approved high-level roadmap now separates warehouse
capability rights, model development, the ten-rule product, portability,
operations readiness, temporary-hardware qualification, permanent procurement,
and the controlled pilot. Phase 3 tickets P3-001–P3-008 are complete: the
founder approved the exact ten presets, YOLO Small starting path,
Addverb/LOCO/SH17 technical data stack, offline evaluation protocol, and
local-first/no-spend planning boundary on 2026-08-31 and approved the P3-008
closeout on 2026-09-01. The detailed Phase 4 model-development plan and ticket
backlog were founder-approved on 2026-09-02. P4-001 entry controls and P4-002's
framework-neutral warehouse model-result contract are complete and
founder-approved. P4-003's immutable manifest and runtime-admission contracts
and P4-004's safe local model-input boundary are complete and pushed through
`9939d76`. P4-005's canonical annotation boundary is complete locally as
`8fe3e2a`; P4-006's connected-group, duplicate-quarantine and deterministic
split-isolation boundary is complete locally as `b9db620`. P4-007's offline
model evaluation/report harness is complete locally with a clean independent
review and is committed locally as `81cc63b` on 2026-09-05.
P4-008's synthetic reproducible training/smoke harness is complete locally;
final independent rereview is clean after remediation. Stage/commit remains
unapproved. Later P4-009+
input acquisition, real training,
spend, hardware/capacity claims, and an external pilot
are not authorized. This remains a shadow-only
development result, not a pilot, production, capacity, or model-accuracy claim. See the
[`Phase 2 execution ledger`](docs/build/PHASE_02_EXECUTION_TICKETS.md) and
[`Phase 2 closeout report`](docs/audits/PHASE_02_CLOSEOUT_REPORT.md), plus the
[`Phase 3 plan`](docs/build/PHASE_03_CAPABILITY_RIGHTS_DEFINITION.md)
and [`Phase 3 execution tickets`](docs/build/PHASE_03_EXECUTION_TICKETS.md).

---

## Project structure

```
src/warehouse_vpc/
├── cloud/        # Phase 1 cloud application boundary
├── contracts/    # Phase 1 shared edge/cloud contract boundary
├── edge/         # Phase 1 edge-supervisor boundary
├── common/       # shared types and config models
├── ingestion/    # Layer 2 — video frame source (file + RTSP)
├── inference/    # Layer 3 — detection engine behind an interface
├── modeling/     # Phase 4 model-result, artifact, run and release contracts
├── zones/        # Layer 4 — named polygonal zones + membership tests
├── vpd/          # Layer 5 — VPD rule execution engine
├── evidence/     # Layer 6 — clip + overlay capture
├── review/       # Layer 7 — shadow mode review tool
├── reporting/    # Layer 8 — event log + metrics
└── agent/        # Layer 9 — persistent site agent process

config/
├── cameras/      # per-camera zone and schedule config (JSON)
├── inference/    # detector config
└── templates/    # VPD template definitions

data/             # gitignored — clips, model weights, events, SQLite db
scripts/          # dev and diagnostic scripts
tests/            # unit and integration tests
docs/             # product and build documentation (see below)
web/              # Phase 1 Next.js static administration shell
infra/            # Phase 1 AWS CDK infrastructure boundary
.github/          # continuous-integration workflows
```

---

## Setup

```sh
make bootstrap
```

`make bootstrap` installs the locked Python and Node dependencies. On macOS it
also applies the required `chflags nohidden` repair because Python 3.12 skips an
editable install whose `.pth` path carries the hidden flag.

Run all repository quality gates, or one Phase 1 test boundary, with:

```sh
make check
make test-cloud
make test-edge
make test-contracts
make test-web
make test-infra
make openapi-check
make security-scan
```

`make security-scan` audits the locked Python and Node dependency graphs and
scans committed plus candidate repository content for secrets. It reports an
unavailable advisory service as a failure and never applies automatic fixes.

Use the Phase 1 development-host runtime only on the approved Apple Silicon
macOS/MPS machine:

```sh
make edge-runtime-capabilities
make edge-runtime-install
make edge-runtime-start
make edge-runtime-status
make edge-runtime-diagnostics
make edge-runtime-stop
make edge-runtime-uninstall
```

The commands run an unpaired, no-network/no-video supervisor. They require the
tracked detector configuration to remain `mps` and fail explicitly rather than
fall back to CPU. See
[`PHASE_01_DEVELOPMENT_HOST_RUNTIME.md`](docs/architecture/PHASE_01_DEVELOPMENT_HOST_RUNTIME.md)
for the lifecycle, safe removal/re-enrollment boundary, and deferred Linux/CUDA
qualification checklist.

Verify the environment is working:

```sh
.venv/bin/python scripts/smoke_test.py
```

Start and verify an isolated Phase 1 PostgreSQL/AWS-service test run with one
command after bootstrap:

```sh
make phase1-env
```

The command prints the generated run ID, private connection-settings path, and
exact verify/cleanup commands. See
[`docs/build/P1_006_ISOLATED_ENVIRONMENT.md`](docs/build/P1_006_ISOLATED_ENVIRONMENT.md)
for boundaries and recovery guidance.

Phase 2 has a separate synthetic-only scaffold and local service lifecycle:

```sh
make test-phase2
make phase2-env
```

It uses no real AWS account or camera. See
[`docs/build/P2_003_ISOLATED_VERIFICATION.md`](docs/build/P2_003_ISOLATED_VERIFICATION.md)
for the exact test taxonomy, run-scoped verification, and cleanup commands.

---

## Running the pipeline

Each layer can be exercised individually, and Layer 9 runs the recorded-video pipeline end to end:

```sh
# Video ingestion (Layer 2)
python scripts/ingest_test.py

# Inference engine (Layer 3)
python scripts/inference_test.py

# Full recorded-video pipeline (Layers 2–9)
python scripts/agent.py \
  --clips data/clips/sample.mp4 \
  --camera-id sample \
  --wall-start 2026-08-03T09:00:00-04:00 \
  --db data/warehouse.db
```

---

## Documentation

All product and engineering documentation lives in [`docs/`](docs/):

| Document | Purpose |
|---|---|
| [`docs/01_PRODUCT_FOUNDATION.md`](docs/01_PRODUCT_FOUNDATION.md) | Product thesis, layers, operating principles, and boundaries |
| [`docs/02_PRODUCT_SPEC.md`](docs/02_PRODUCT_SPEC.md) | Functional requirements, procedure primitives, and templates |
| [`docs/build/00_V1_BUILD_PLAN.md`](docs/build/00_V1_BUILD_PLAN.md) | v1 master build plan — layer index, scope, definition of done |
| [`docs/build/LAYER_NN_*.md`](docs/build/) | Per-layer detail: steps, acceptance criteria, verification checklist |
| [`docs/ROADMAP.md`](docs/ROADMAP.md) | Post-v1 milestone sequence through to production |
| [`docs/build/PHASE_00_V1_CLOSEOUT.md`](docs/build/PHASE_00_V1_CLOSEOUT.md) | Detailed v1 audit and closeout plan |
| [`docs/build/PHASE_01_PLATFORM_FOUNDATION.md`](docs/build/PHASE_01_PLATFORM_FOUNDATION.md) | Detailed edge/cloud platform foundation plan |
| [`docs/build/PHASE_01_EXECUTION_TICKETS.md`](docs/build/PHASE_01_EXECUTION_TICKETS.md) | Commit-sized Phase 1 dependency and parallel-work backlog |
| [`docs/build/PHASE_02_LIVE_VERTICAL_SLICE.md`](docs/build/PHASE_02_LIVE_VERTICAL_SLICE.md) | Founder-approved one-camera live vertical-slice plan |
| [`docs/build/PHASE_02_EXECUTION_TICKETS.md`](docs/build/PHASE_02_EXECUTION_TICKETS.md) | Commit-sized Phase 2 dependency, verification, and controlled-camera backlog |
| [`docs/build/PHASE_03_CAPABILITY_RIGHTS_DEFINITION.md`](docs/build/PHASE_03_CAPABILITY_RIGHTS_DEFINITION.md) | Approved Phase 3 research, rights, decision, and claim-boundary plan |
| [`docs/build/PHASE_03_EXECUTION_TICKETS.md`](docs/build/PHASE_03_EXECUTION_TICKETS.md) | Completed Phase 3 P3-001–P3-008 execution and approval ledger |
| [`docs/build/PHASE_04_WAREHOUSE_MODEL_DEVELOPMENT.md`](docs/build/PHASE_04_WAREHOUSE_MODEL_DEVELOPMENT.md) | Founder-approved detailed Phase 4 model-development, evidence, safety, and authorization plan |
| [`docs/build/PHASE_04_EXECUTION_TICKETS.md`](docs/build/PHASE_04_EXECUTION_TICKETS.md) | Founder-approved dependency-ordered Phase 4 implementation, input, training, qualification, and closeout backlog |
| [`docs/architecture/PHASE_04_DECISION_REGISTER.md`](docs/architecture/PHASE_04_DECISION_REGISTER.md) | Phase 4 current inference inventory, stable decision owners, approval gates, inherited findings, and stop conditions |
| [`docs/architecture/PHASE_04_MODEL_RESULT_CONTRACT.md`](docs/architecture/PHASE_04_MODEL_RESULT_CONTRACT.md) | Versioned framework-neutral warehouse model tasks, ontology, uncertainty, association, tracking, and adapter boundary |
| [`docs/architecture/PHASE_01_THREAT_MODEL.md`](docs/architecture/PHASE_01_THREAT_MODEL.md) | Phase 1 assets, boundaries, threats, controls, and risk gates |
| [`docs/architecture/PHASE_01_SECURITY_VERIFICATION_MATRIX.md`](docs/architecture/PHASE_01_SECURITY_VERIFICATION_MATRIX.md) | Threat-to-ticket test ownership, canaries, isolation, scans, and gate evidence |
| [`docs/architecture/PHASE_02_THREAT_MODEL.md`](docs/architecture/PHASE_02_THREAT_MODEL.md) | One-camera live-workflow assets, boundaries, threats, controls, and risk gates |
| [`docs/architecture/PHASE_02_SECURITY_VERIFICATION_MATRIX.md`](docs/architecture/PHASE_02_SECURITY_VERIFICATION_MATRIX.md) | Phase 2 threat-to-ticket verification, negative guarantees, canaries, and safe evidence rules |
| [`docs/architecture/PHASE_02_AWS_INTEGRATION_CONTROLS.md`](docs/architecture/PHASE_02_AWS_INTEGRATION_CONTROLS.md) | Controlled AWS development-account access, cost, tagging, and later real-cloud verification rules |
| [`docs/build/P2_003_ISOLATED_VERIFICATION.md`](docs/build/P2_003_ISOLATED_VERIFICATION.md) | Synthetic-only Phase 2 test taxonomy, deterministic helpers, and isolated local service-run rules |
| [`docs/architecture/PHASE_01_AUTHORIZATION_AND_AUDIT.md`](docs/architecture/PHASE_01_AUTHORIZATION_AND_AUDIT.md) | Current-state RBAC, invitation lifecycle, and atomic append-only audit boundary |
| [`docs/architecture/PHASE_01_EVIDENCE_STORAGE_AND_RETENTION.md`](docs/architecture/PHASE_01_EVIDENCE_STORAGE_AND_RETENTION.md) | Private versioned evidence storage, exact upload verification, playback, and fixed-retention state |
| [`docs/architecture/PHASE_01_EDGE_SUPERVISOR.md`](docs/architecture/PHASE_01_EDGE_SUPERVISOR.md) | Edge service lifecycle, bounded shutdown, and recorded-video execution-adapter boundary |
| [`docs/architecture/PHASE_01_EDGE_RECOVERY.md`](docs/architecture/PHASE_01_EDGE_RECOVERY.md) | Edge restart recovery, disk reserve, retained-work, and bounded health-buffer policy |
