# Warehouse Visual Procedure Compiler

A computer vision system that monitors warehouse operations through existing fixed cameras. It detects objects, evaluates them against configurable zone rules, and produces evidence-backed shadow-mode events for human review — turning a written SOP into something the camera can continuously verify.

> v1 runs on Apple Silicon (MPS backend). See [`docs/build/LAYER_01_DEV_ENVIRONMENT.md`](docs/build/LAYER_01_DEV_ENVIRONMENT.md) for setup.

**Status:** v1 prototype in progress — Layers 1–4 drafted, building toward a single end-to-end template (W-SAF-004).

---

## Project structure

```
src/warehouse_vpc/
├── common/       # shared types and config models
├── ingestion/    # Layer 2 — video frame source (file + RTSP)
├── inference/    # Layer 3 — detection engine behind an interface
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
```

---

## Setup

```sh
uv sync
chflags nohidden .venv .venv/lib .venv/lib/python3.12 \
  .venv/lib/python3.12/site-packages \
  .venv/lib/python3.12/site-packages/_editable_impl_warehouse_vpc.pth
source .venv/bin/activate
```

The `chflags` step is required on macOS because Python 3.12 skips an editable
install whose `.pth` path carries the hidden flag. Repeat it after `uv sync` if
imports unexpectedly fail, and after recreating `.venv`.

Verify the environment is working:

```sh
python scripts/smoke_test.py
```

---

## Running the pipeline

The pipeline is not yet wired end-to-end. Each layer can be exercised individually with the venv activated:

```sh
# Video ingestion (Layer 2)
python scripts/ingest_test.py

# Inference engine (Layer 3)
python scripts/inference_test.py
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
