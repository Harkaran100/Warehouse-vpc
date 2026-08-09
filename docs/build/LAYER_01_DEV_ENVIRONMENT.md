# Layer 1 — Development Environment

**Parent plan:** [`00_V1_BUILD_PLAN.md`](00_V1_BUILD_PLAN.md)
**Version:** 0.2
**Date:** 2026-08-06
**Status:** Implemented; Phase 0 verified
**Spec refs:** NFR-032 (shared format), NFR-034 (independent versioning)

> **Phase 0 documentation note:** Embedded code blocks preserve the original
> construction sequence and may be abridged. The current implementation under
> `src/`, `scripts/`, `tests/`, `pyproject.toml`, and `uv.lock` is authoritative
> for exact code and dependency versions.

## 1. Purpose

Stand up a reproducible local development environment and the repository skeleton, and prove that YOLO11s runs on this machine's Apple Silicon GPU (MPS). When this layer is done, any contributor can clone the repo, create the environment, and run a detector on a test clip in minutes.

## 2. Outcome / artifact

- A version-controlled repository with the target folder structure.
- A pinned, reproducible Python environment.
- At least one test clip in `data/clips/`.
- A passing smoke test that runs YOLO11s on MPS and prints detections.

**Verified 2026-08-06:** Python 3.12.13 and Torch 2.13.0 ran the smoke test on
MPS over 100 frames with 101 person detections. MPS absence fails the smoke test
explicitly; there is no silent v1 CPU fallback.

## 3. Prerequisites

- macOS on Apple Silicon (M-series).
- Admin rights to install developer tooling.
- Roughly 5 GB free disk (model weights, dependencies, sample clips).

## 4. Steps

### L1-01 — Install system-level tooling

**Goal:** Have the language runtime, package manager, version control, and media tooling available on the machine.

**Actions:**
- Install [Homebrew](https://brew.sh) if not already present.
- Install tooling:
  ```sh
  brew install git ffmpeg
  brew install uv          # fast Python package + environment manager
  ```
- Install Python 3.12 through `uv` (stable with the PyTorch MPS backend):
  ```sh
  uv python install 3.12
  ```

**Acceptance:** `git --version`, `ffmpeg -version`, and `uv --version` all succeed; `uv python list` shows 3.12.

> `ffmpeg` is required for decoding H.264 and for writing evidence clips in Layer 6. `uv` is chosen for speed and lockfile reproducibility; `venv` + `pip` is an acceptable fallback if `uv` is unavailable.

### L1-02 — Initialize the repository

**Goal:** Put the workspace under version control with a clean ignore policy.

**Actions:**
- From the workspace root, initialize git (if not already):
  ```sh
  git init
  ```
- Create `.python-version` pinning the interpreter:
  ```text
  3.12
  ```
- Create `.gitignore`:
  ```gitignore
  # Python
  __pycache__/
  *.py[cod]
  .venv/
  .pytest_cache/
  .ruff_cache/

  # Data + artifacts (never commit large or sensitive media)
  data/models/
  data/events/
  data/clips/
  data/*.db
  *.pt

  # OS / editor
  .DS_Store
  .vscode/
  ```

**Acceptance:** `git status` runs; `data/` artifacts and model weights are ignored.

> Camera footage and model weights must never enter version control — this protects customer data (NFR-025, NFR-027) and keeps the repository small.

### L1-03 — Create the repository structure

**Goal:** Establish the folder layout every later layer depends on, so no layer has to invent placement.

**Actions:**
- Create the directory tree and package markers:
  ```sh
  mkdir -p src/warehouse_vpc/{common,ingestion,inference,zones,vpd,evidence,review,reporting,agent}
  mkdir -p config/{cameras,templates}
  mkdir -p data/{clips,models,events}
  mkdir -p scripts tests

  # Make the Python package importable
  find src/warehouse_vpc -type d -exec touch {}/__init__.py \;
  touch tests/__init__.py
  ```
- Add a placeholder so empty data folders are tracked in git while their contents stay ignored:
  ```sh
  touch data/clips/.gitkeep data/models/.gitkeep data/events/.gitkeep
  ```

**Acceptance:** The tree matches Section 9 of the build plan; every package directory contains `__init__.py`.

### L1-04 — Create the Python environment and install dependencies

**Goal:** A reproducible, pinned environment containing the detector and its runtime.

**Actions:**
- Create `pyproject.toml`:
  ```toml
  [project]
  name = "warehouse-vpc"
  version = "0.1.0"
  description = "Warehouse Visual Procedure Compiler — v1 prototype"
  requires-python = ">=3.12"
  dependencies = [
      "ultralytics>=8.3.0",   # YOLO11
      "torch>=2.3.0",         # MPS backend for Apple Silicon
      "torchvision>=0.18.0",
      "opencv-python>=4.10.0",
      "numpy>=1.26.0",
      "shapely>=2.0.0",       # zone geometry (Layer 4)
      "pydantic>=2.7.0",      # config + typed models
  ]

  [dependency-groups]
  dev = [
      "pytest>=8.0.0",
      "ruff>=0.5.0",
  ]

  [tool.ruff]
  line-length = 100
  ```
- Create and sync the environment:
  ```sh
  uv venv --python 3.12
  uv sync
  chflags nohidden .venv .venv/lib .venv/lib/python3.12 \
    .venv/lib/python3.12/site-packages \
    .venv/lib/python3.12/site-packages/_editable_impl_warehouse_vpc.pth
  source .venv/bin/activate
  ```
  Replace `/absolute/path/to/warehouse-vpc` with the real path (`pwd` will print it).

  > **macOS hidden-flag note.** uv marks `.venv` with the macOS `UF_HIDDEN` flag. Python 3.12 silently skips any `.pth` file that carries this flag, so `warehouse_vpc` would not be importable without the two extra steps above. These steps must be repeated after any `.venv` deletion.

**Acceptance:** `python -c "import torch, ultralytics, cv2, shapely, pydantic; print('ok')"` (with venv activated) prints `ok`.

> `shapely` and `pydantic` are installed now because Layers 4 and 5 need them; installing the full v1 dependency set once keeps the lockfile stable.

### L1-05 — Add sample media and run the YOLO smoke test

**Goal:** Prove the detector runs on this machine's GPU against real footage.

**Actions:**
- Place at least one short warehouse clip (or any clip containing people) in `data/clips/` as `sample.mp4`. A recorded clip is preferred for v1 (deterministic, reproducible runs).
- Create `scripts/smoke_test.py`:
  ```python
  """L1-05 smoke test: verify YOLO11s runs on MPS and detects objects."""
  import sys
  import torch
  from ultralytics import YOLO

  def main() -> int:
      if not torch.backends.mps.is_available():
          print("ERROR: MPS is unavailable; Layer 1 GPU verification failed.")
          return 1
      device = "mps"
      print(f"Torch {torch.__version__} | device: {device}")

      # Downloads yolo11s.pt on first run; store weights under data/models.
      model = YOLO("yolo11s.pt")
      results = model.predict(
          source="data/clips/sample.mp4",
          device=device,
          stream=True,
          verbose=False,
      )

      frames = 0
      people = 0
      for r in results:
          frames += 1
          people += sum(1 for c in r.boxes.cls if model.names[int(c)] == "person")
          if frames >= 100:  # sample the first 100 frames
              break

      print(f"Processed {frames} frames | person detections: {people}")
      return 0

  if __name__ == "__main__":
      sys.exit(main())
  ```
- Run it:
  ```sh
  .venv/bin/python scripts/smoke_test.py
  ```
- Move the downloaded `yolo11s.pt` into `data/models/` (kept out of git by `.gitignore`).

**Acceptance:** The script prints `device: mps`, processes frames without error, and reports a non-zero person count on a clip that contains people.

## 5. Verification checklist

- [x] `git`, `ffmpeg`, `uv`, and Python 3.12 are installed.
- [x] Repository is initialized with `.gitignore` and `.python-version`.
- [x] Folder tree matches the build plan; packages import.
- [x] `uv sync` produces a working, pinned environment.
- [x] At least one clip exists in `data/clips/`.
- [x] Smoke test runs on **MPS** and reports detections.

## 6. Definition of done

Layer 1 is done when the verification checklist passes and a fresh clone can reach a passing smoke test using only the steps in this document. The environment and repo skeleton are now ready for **Layer 2 — Video ingestion**.

## 7. Handoff to Layer 2

Layer 2 will replace the smoke test's direct `model.predict(source=...)` convenience with a dedicated ingestion component that reads frames from a file or RTSP source, normalizes frame rate, and emits a health signal — decoupling video reading from inference.
