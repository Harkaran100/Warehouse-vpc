# Warehouse Visual Procedure Compiler

A computer vision system that monitors warehouse operations through existing fixed cameras. It detects objects, evaluates them against configurable zone rules, and produces evidence-backed shadow-mode events for human review — turning a written SOP into something the camera can continuously verify.

> v1 runs on Apple Silicon (MPS backend). See [`docs/build/LAYER_01_DEV_ENVIRONMENT.md`](docs/build/LAYER_01_DEV_ENVIRONMENT.md) for setup.

The recorded-video baseline, platform foundation, and qualified one-camera live
slice are complete. Warehouse model development is active and remains an
offline development effort. See [current status](docs/STATUS.md) for the sole
live progress and authorization record.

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

Use these stable entry points:

| Document | Purpose |
|---|---|
| [Documentation index](docs/INDEX.md) | Active, reference, and historical document map |
| [Current status](docs/STATUS.md) | Live phase progress and authority |
| [Product foundation](docs/01_PRODUCT_FOUNDATION.md) | Product purpose and boundaries |
| [Product specification](docs/02_PRODUCT_SPEC.md) | Requirements and procedure semantics |
| [Roadmap](docs/ROADMAP.md) | Phase sequence, outcomes, and gates |
