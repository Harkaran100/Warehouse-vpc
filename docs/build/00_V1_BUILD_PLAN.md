# v1 Prototype Build Plan

**Product:** Warehouse Visual Procedure Compiler
**Version:** 0.1
**Date:** 2026-07-31
**Status:** Engineering execution plan (v1 prototype)
**Governs:** `docs/build/LAYER_*.md`

## 1. Purpose

This document is the master execution plan for the v1 prototype. It defines what must be built, in what order, and what "done" means — without re-deciding product scope, which is fixed by [`01_PRODUCT_FOUNDATION.md`](../01_PRODUCT_FOUNDATION.md) and [`02_PRODUCT_SPEC.md`](../02_PRODUCT_SPEC.md).

Each build layer has its own detail document under `docs/build/`. This plan is the index and the contract between layers; a layer document may not introduce scope this plan does not authorize.

## 2. v1 objective (one sentence)

Prove one launch template end-to-end on a single camera — from video in, through detection and rule evaluation, to a shadow-mode event with evidence and a human review label — running entirely on a local machine.

## 3. Scope

### 3.1 In scope

- A single camera or recorded clip as input.
- Base **YOLO11s** only — no fine-tuning or additional specialized models.
- One proven template: **W-SAF-004** (person in forklift travel aisle during scheduled hours).
- Shadow mode only — no live alerts, no external actions.
- Local execution only — file system and SQLite for storage.

### 3.2 Out of scope for v1

Cloud deployment; web dashboard; multi-camera; fine-tuned or additional models; OTA updates; authentication; PostgreSQL; custom-request (prompt-to-rule) compilation. These are deferred to later milestones and MUST NOT be pulled into v1 without updating this plan.

## 4. Guiding engineering principles

1. **One vertical slice first.** Prove the whole pipeline on one template before widening to more templates or operators.
2. **Model behind an interface.** The detector is swappable from day one; no layer above inference depends on YOLO specifics.
3. **Config is data, not code.** Zones, schedules, thresholds, and templates live in versioned config files — never hardcoded.
4. **Shadow by default.** v1 produces candidate events for review only; no code path may send a live alert.
5. **Deterministic core.** The VPD execution engine is pure and testable: given detections + config over time, it produces the same events every run.
6. **Evidence or it didn't happen.** Every event carries the clip, the overlay, the rule text, and timestamps.
7. **Traceable to the spec.** Each layer cites the `FR-`/`NFR-` identifiers it implements.

## 5. Build layers

| Layer | Name | Output artifact | Depends on | Primary spec refs |
|---|---|---|---|---|
| 1 | Development environment | Working repo, env, and a YOLO smoke test | — | NFR-032, NFR-034 |
| 2 | Video ingestion | Frame stream from file/RTSP with health signal | 1 | FR-002, FR-003, NFR-012 |
| 3 | Inference engine | Detections (boxes, classes, scores, ts) behind an interface | 2 | FR-040, NFR-035 |
| 4 | Zone configuration | Per-camera zones + inside-zone evaluation | 3 | FR-005, FR-008 |
| 5 | VPD execution engine | Stateful rule evaluator → candidate event | 4 | FR-040–FR-046, §8.4 |
| 6 | Evidence capture | Saved clip + overlay + event record | 5 | FR-074–FR-077 |
| 7 | Shadow mode + review | Review tool + stored labels (reference library seed) | 6 | FR-048–FR-053, FR-068 |
| 8 | Reporting | Event log + precision on reviewed set | 7 | FR-088, FR-090, NFR-006 |
| 9 | Site agent skeleton | Persistent process running the loop | 2–8 | NFR-040, NFR-048 |

## 6. Critical path and sequencing

Layers 1 → 6 are strictly sequential — each consumes the previous layer's artifact. Layers 7 and 8 depend on real events existing (Layer 6). Layer 9 wraps the finished loop and can be started once Layers 2–5 are stable.

```text
1 → 2 → 3 → 4 → 5 → 6 → 7 → 8
                    └────────→ 9 (wraps 2–8)
```

## 7. First template to prove end-to-end

**W-SAF-004 — person in forklift travel aisle.** Chosen because it needs only base YOLO11s (person class), one zone, one schedule, and the two simplest operators: `PRESENT(person, aisle_zone)` and `SCHEDULE_ACTIVE(forklift_hours)`. It exercises every layer with the least model and rule complexity.

## 8. Definition of done (v1)

The v1 prototype is complete when:

1. A recorded clip runs through the full pipeline unattended.
2. YOLO11s detections are produced on Apple Silicon via the MPS backend.
3. A person entering the configured aisle zone during the active schedule produces a **shadow** candidate event.
4. The event includes the triggering clip, a zone+box overlay frame, the rule text,
   start/end timestamps, and the exact immutable location-profile ID, version,
   hash, and JSON snapshot used to evaluate it.
5. A reviewer can label the event and the label is stored.
6. A summary reports event count and precision over the reviewed set.
7. No code path can emit a live alert.

## 9. Target repository structure

```text
warehouse-vpc/
├── docs/                       # product + build documentation
│   └── build/                  # this plan + per-layer detail docs
├── src/
│   └── warehouse_vpc/          # main Python package
│       ├── common/             # config, logging, shared types
│       ├── ingestion/          # Layer 2 — video ingestion
│       ├── inference/          # Layer 3 — detection engine + interface
│       ├── zones/              # Layer 4 — zone config + geometry
│       ├── vpd/                # Layer 5 — VPD execution engine
│       ├── evidence/           # Layer 6 — clip + overlay capture
│       ├── review/             # Layer 7 — shadow review tool
│       ├── reporting/          # Layer 8 — event log + metrics
│       └── agent/              # Layer 9 — site agent skeleton
├── config/
│   ├── cameras/                # versioned per-camera location-profile JSON
│   └── templates/              # VPD template definitions
├── data/                       # gitignored (see .gitignore)
│   ├── clips/                  # input test video
│   ├── models/                 # model weights
│   ├── events/                 # captured event evidence
│   └── warehouse.db            # SQLite
├── scripts/                    # dev + smoke-test scripts
├── tests/                      # unit + integration tests
├── pyproject.toml
├── .python-version
├── .gitignore
└── README.md
```

## 10. How the layer documents work

- Each layer has a file `docs/build/LAYER_NN_NAME.md`.
- Every layer doc contains: purpose, prerequisites, numbered steps (each with goal, actions, acceptance), the artifact it produces, a verification checklist, and a definition of done.
- Steps carry stable IDs (`L1-01`, `L1-02`, …) so commits, branches, and reviews can cite them.
- A layer is not "done" until its verification checklist passes and it hands a working artifact to the next layer.

## 11. Layer index

| Layer | Document | Status |
|---|---|---|
| 1 | [`LAYER_01_DEV_ENVIRONMENT.md`](LAYER_01_DEV_ENVIRONMENT.md) | Implemented; Phase 0 verified |
| 2 | [`LAYER_02_VIDEO_INGESTION.md`](LAYER_02_VIDEO_INGESTION.md) | Implemented; Phase 0 verified |
| 3 | [`LAYER_03_INFERENCE_ENGINE.md`](LAYER_03_INFERENCE_ENGINE.md) | Implemented; Phase 0 verified |
| 4 | [`LAYER_04_ZONE_CONFIGURATION.md`](LAYER_04_ZONE_CONFIGURATION.md) | Implemented; Phase 0 verified |
| 5 | [`LAYER_05_VPD_EXECUTION_ENGINE.md`](LAYER_05_VPD_EXECUTION_ENGINE.md) | Implemented; Phase 0 verified |
| 6 | [`LAYER_06_EVIDENCE_CAPTURE.md`](LAYER_06_EVIDENCE_CAPTURE.md) | Implemented; Phase 0 verified |
| 7 | [`LAYER_07_SHADOW_REVIEW.md`](LAYER_07_SHADOW_REVIEW.md) | Implemented; Phase 0 verified |
| 8 | [`LAYER_08_REPORTING.md`](LAYER_08_REPORTING.md) | Implemented; Phase 0 audit pending |
| 9 | [`LAYER_09_SITE_AGENT.md`](LAYER_09_SITE_AGENT.md) | Implemented; Phase 0 audit pending |
