# Layer 3 — Inference Engine

**Parent plan:** [`00_V1_BUILD_PLAN.md`](00_V1_BUILD_PLAN.md)
**Version:** 0.2
**Date:** 2026-08-06
**Status:** Implemented; Phase 0 verified
**Spec refs:** FR-040 (evaluate supported entities), NFR-035 (replacing a model component must not require rewriting definitions), NFR-036 (declare primitives, no hidden ones)

> **Phase 0 documentation note:** Embedded code blocks preserve the original
> construction sequence and may be abridged. The current implementation in
> `src/warehouse_vpc/inference/`, `src/warehouse_vpc/common/config.py`, and the
> real-MPS scripts/tests is authoritative.

## 1. Purpose

Take the `Frame` stream from Layer 2 and turn each frame into structured **detections** — labelled boxes with confidence scores and the source timestamp — behind a `Detector` interface that hides YOLO entirely. When this layer is done, every layer above receives the same detection objects whether the detector is YOLO11s today, a fine-tuned model later, or a different framework entirely.

## 2. Outcome / artifact

- A `Detection` type: class label, confidence, bounding box, source frame index and timestamp.
- A `Detector` interface with a single `detect(frame) -> list[Detection]` contract.
- A `YoloDetector` implementation wrapping YOLO11s on the MPS backend.
- Detector configuration (weights path, device, confidence floor, class filter) in config, not code.
- A CLI script that runs ingestion → inference over the sample clip and reports detections per class.

**Verified contract (2026-08-06):** detector configuration rejects unknown
fields and confidence floors outside the finite inclusive range 0.0–1.0. Direct
`YoloDetector` and `YoloTracker` construction applies the same confidence
validation. Class filters must be non-empty, non-blank, unique, and supported by
the loaded model. `Detector.class_names` reports the labels the configured
detector can actually emit after filtering, which lets VPD startup reject a
disabled required entity. The sample pipeline ran 91 frames on MPS with 235
retained detections, all within the configured class filter and confidence
floor.

**Tracker lifecycle contract (2026-08-07):** model weights and tracker state
have different lifetimes. A `YoloTracker` may retain its loaded model across
many jobs, but `reset()` clears ByteTrack's temporal state at every observation-
session boundary. Each recorded upload is an independent session and therefore
resets before its first frame. A future RTSP camera keeps tracker state for the
entire uninterrupted stream so IDs remain useful from frame to frame, then
resets after a disconnect/reconnect, camera replacement, resolution/session
change, or any other boundary where continuity can no longer be trusted. The
VPD evaluator is reset at the same boundary. Track IDs are local hints within
one session, never durable event or person identities.

## 3. Prerequisites

- Layer 1 complete (environment, YOLO11s weights in `data/models/yolo11s.pt`).
- Layer 2 complete (`FrameSource` delivering `Frame` objects).
- MPS confirmed available (verified in Layer 1).

## 4. Design notes (read before building)

- **Why hide YOLO behind an interface.** The spec (NFR-035) requires that swapping a model component must not force rewrites of the rule engine or definitions. If Layer 5 imported YOLO directly, every model change would ripple upward. A `Detector` interface makes the model a replaceable part: the base model, a warehouse fine-tune, or a PPE-capable model all plug in behind the same contract.
- **Why our own `Detection` type instead of YOLO's result object.** YOLO returns a framework-specific `Results` object with dozens of fields tied to Ultralytics. If that leaked upward, the whole system would be coupled to one vendor. We translate YOLO output into a small, stable `Detection` dataclass at this boundary — the last place YOLO is ever mentioned.
- **Why detection ≠ rule evaluation.** This layer answers only "what objects are visible in this frame, and where?" It does **not** decide whether a rule fired. A person detected in a frame is not yet "person in aisle" — that judgement is Layer 5's job, using zones (Layer 4) and time. Keeping detection dumb keeps it fast, reusable across all templates, and testable.
- **Why a confidence floor here.** A very low-confidence box (e.g. 0.15) is noise that would waste work downstream. Filtering at the detector with a configurable floor keeps the detection stream clean, while leaving the *real* accept/review/abstain confidence policy (spec §8.7) to later layers that have full context.
- **Why keep the timestamp on every detection.** Events need accurate timing (Layer 2 gives frames true video time). Carrying `frame_index` and `timestamp_s` through each detection means an event fired three layers up can still cite the exact moment in the source video.

## 5. Steps

### L3-01 — Define the Detection type

**Goal:** Establish the stable, framework-neutral shape every detection takes, so no layer above ever touches a YOLO object.

**Actions:**
- Add to `src/warehouse_vpc/common/types.py` (append below the existing types):
  ```python
  @dataclass(frozen=True)
  class BoundingBox:
      """Axis-aligned box in pixel coordinates (top-left origin)."""
      x1: float
      y1: float
      x2: float
      y2: float

      @property
      def width(self) -> float:
          return self.x2 - self.x1

      @property
      def height(self) -> float:
          return self.y2 - self.y1

      @property
      def center(self) -> tuple[float, float]:
          return ((self.x1 + self.x2) / 2.0, (self.y1 + self.y2) / 2.0)

      @property
      def area(self) -> float:
          return max(0.0, self.width) * max(0.0, self.height)


  @dataclass(frozen=True)
  class Detection:
      """One detected object in one frame, framework-neutral."""
      label: str              # class name, e.g. "person"
      confidence: float       # 0.0–1.0
      box: BoundingBox        # pixel-space location
      frame_index: int        # index of the source Frame
      timestamp_s: float      # true time in the source video
  ```

**Acceptance:** `uv run python -c "from warehouse_vpc.common.types import Detection, BoundingBox; print('ok')"` prints `ok`.

> `BoundingBox` carries `center` and `area` because Layer 4 (zones) and Layer 5 (rules like proximity) will need them repeatedly; computing them once here keeps callers clean.

### L3-02 — Define the Detector interface

**Goal:** One abstraction every detector implements, so callers depend on the contract, never on YOLO.

**Actions:**
- Create `src/warehouse_vpc/inference/detector.py`:
  ```python
  """Detector interface shared by all detection models."""
  from __future__ import annotations

  from abc import ABC, abstractmethod

  from warehouse_vpc.common.types import Detection, Frame


  class Detector(ABC):
      """Turns a single frame into zero or more detections."""

      @abstractmethod
      def load(self) -> None:
          """Load weights and prepare the model for inference."""

      @abstractmethod
      def detect(self, frame: Frame) -> list[Detection]:
          """Run inference on one frame and return detections."""

      @property
      @abstractmethod
      def class_names(self) -> list[str]:
          """The labels this configured detector can emit after filtering."""
  ```

**Acceptance:** `uv run python -c "from warehouse_vpc.inference.detector import Detector; print('ok')"` prints `ok`.

> `load()` is separate from `__init__` so constructing a detector is cheap and side-effect-free; the expensive weight load happens explicitly, which matters when the site agent (Layer 9) manages model lifecycle and hot-swaps.

### L3-03 — Add detector configuration

**Goal:** Keep weights path, device, confidence floor, and optional class filter in config, not hardcoded.

**Actions:**
- Add to `src/warehouse_vpc/common/config.py`:
  ```python
  class DetectorConfig(BaseModel):
      model_config = ConfigDict(extra="forbid")

      weights_path: str = Field(default="data/models/yolo11s.pt", min_length=1)
      device: Literal["mps", "cpu", "cuda"] = "mps"
      confidence_floor: float = Field(
          default=0.25, ge=0.0, le=1.0, allow_inf_nan=False
      )
      class_filter: list[str] | None = None  # keep only these labels; None = all


  def load_detector_config(path: str | Path) -> DetectorConfig:
      data = json.loads(Path(path).read_text())
      return DetectorConfig(**data)
  ```
- Create `config/detector.json`:
  ```json
  {
    "weights_path": "data/models/yolo11s.pt",
    "device": "mps",
    "confidence_floor": 0.25,
    "class_filter": ["person", "truck", "car", "bus"]
  }
  ```

**Acceptance:** `uv run python -c "from warehouse_vpc.common.config import load_detector_config; print(load_detector_config('config/detector.json'))"` prints the parsed config.

> The `class_filter` lets v1 focus on the classes W-SAF-004 cares about (person, vehicles) and ignore the rest of COCO's 80 classes, cutting downstream noise without retraining.

### L3-04 — Implement the YOLO detector

**Goal:** Wrap YOLO11s behind the `Detector` interface, translating its output into `Detection` objects and applying the confidence floor and class filter.

**Actions:**
- Create `src/warehouse_vpc/inference/yolo_detector.py`:
  ```python
  """YOLO11s detector implementation (Ultralytics), MPS-capable."""
  from __future__ import annotations

  from ultralytics import YOLO

  from warehouse_vpc.common.types import BoundingBox, Detection, Frame
  from warehouse_vpc.inference.detector import Detector


  class YoloDetector(Detector):
      """Wraps an Ultralytics YOLO model as a framework-neutral Detector."""

      def __init__(
          self,
          weights_path: str,
          device: str = "mps",
          confidence_floor: float = 0.25,
          class_filter: list[str] | None = None,
      ) -> None:
          self._weights_path = weights_path
          self._device = device
          self._confidence_floor = confidence_floor
          self._class_filter = set(class_filter) if class_filter else None
          self._model: YOLO | None = None

      def load(self) -> None:
          self._model = YOLO(self._weights_path)

      @property
      def class_names(self) -> list[str]:
          assert self._model is not None, "load() must be called first"
          return list(self._model.names.values())

      def detect(self, frame: Frame) -> list[Detection]:
          assert self._model is not None, "load() must be called first"
          results = self._model.predict(
              source=frame.image,
              device=self._device,
              conf=self._confidence_floor,
              verbose=False,
          )
          detections: list[Detection] = []
          for r in results:
              names = r.names
              for box in r.boxes:
                  label = names[int(box.cls)]
                  if self._class_filter is not None and label not in self._class_filter:
                      continue
                  x1, y1, x2, y2 = (float(v) for v in box.xyxy[0])
                  detections.append(
                      Detection(
                          label=label,
                          confidence=float(box.conf),
                          box=BoundingBox(x1, y1, x2, y2),
                          frame_index=frame.index,
                          timestamp_s=frame.timestamp_s,
                      )
                  )
          return detections
  ```
- Update `src/warehouse_vpc/inference/__init__.py`:
  ```python
  from warehouse_vpc.inference.detector import Detector
  from warehouse_vpc.inference.yolo_detector import YoloDetector

  __all__ = ["Detector", "YoloDetector"]
  ```

**Acceptance:** `YoloDetector` imports; passing the confidence floor to YOLO's `conf=` means filtering happens inside the model for efficiency, and the class filter is applied on the way out.

> YOLO receives `frame.image` (a raw BGR array) directly — no file round-trip. This is the payoff of Layer 2: inference operates on in-memory frames, not paths.

### L3-05 — CLI verification script

**Goal:** Prove ingestion → inference works end-to-end on the sample clip and produces sensible per-class counts.

**Actions:**
- Create `scripts/inference_test.py`:
  ```python
  """L3-05: run ingestion -> inference over the sample clip and report."""
  import sys
  import time
  from collections import Counter

  from warehouse_vpc.common.config import (
      load_detector_config,
      load_ingestion_config,
  )
  from warehouse_vpc.ingestion import FileFrameSource
  from warehouse_vpc.inference import YoloDetector

  CAMERA_CONFIG = "config/cameras/sample.json"
  DETECTOR_CONFIG = "config/detector.json"


  def main() -> int:
      cam = load_ingestion_config(CAMERA_CONFIG)
      det_cfg = load_detector_config(DETECTOR_CONFIG)
      print(f"Source: {cam.location} @ {cam.target_fps} fps")
      print(f"Detector: {det_cfg.weights_path} on {det_cfg.device} "
            f"(floor {det_cfg.confidence_floor}, filter {det_cfg.class_filter})")

      detector = YoloDetector(
          weights_path=det_cfg.weights_path,
          device=det_cfg.device,
          confidence_floor=det_cfg.confidence_floor,
          class_filter=det_cfg.class_filter,
      )
      detector.load()

      source = FileFrameSource(cam.location, target_fps=cam.target_fps)
      frames = 0
      total = 0
      per_class: Counter[str] = Counter()
      start = time.monotonic()

      with source:
          for frame in source.frames():
              dets = detector.detect(frame)
              frames += 1
              total += len(dets)
              for d in dets:
                  per_class[d.label] += 1

      wall = time.monotonic() - start
      print(f"Frames: {frames} | detections: {total} | "
            f"{frames / wall:.1f} fps inference")
      if per_class:
          top = ", ".join(f"{k}={v}" for k, v in per_class.most_common())
          print(f"Per-class: {top}")
      else:
          print("No detections.")
          return 1
      return 0


  if __name__ == "__main__":
      sys.exit(main())
  ```
- Run it:
  ```sh
  uv run python scripts/inference_test.py
  ```

**Acceptance:** The script reports ~91 frames, a non-zero `person` count, only classes from the filter appearing, and an inference-fps figure. Detections should be consistent with the Layer 1 smoke test (which found people, trucks, etc.).

## 6. Verification checklist

- [x] `Detection` and `BoundingBox` types import.
- [x] `Detector` interface imports.
- [x] Detector config loads and validates from `config/detector.json`.
- [x] `YoloDetector` loads weights and reports `class_names`.
- [x] Running over the clip yields a non-zero `person` count.
- [x] Only classes in `class_filter` appear in the output.
- [x] Confidence floor drops low-confidence boxes (no detection below the floor).
- [x] Each `Detection` carries the correct `frame_index` and `timestamp_s`.
- [x] Invalid or non-finite confidence floors and unknown config fields are rejected.

## 7. Definition of done

Layer 3 is done when the verification checklist passes and the CLI script runs ingestion → inference over the sample clip, producing framework-neutral `Detection` objects with accurate labels, confidences, boxes, and timestamps. No layer above this one references YOLO or Ultralytics. Zones (Layer 4) can now be tested against real detection boxes.

## 8. Environment setup note

After `uv sync`, two extra steps are required before `warehouse_vpc` is importable:

```sh
chflags nohidden .venv .venv/lib .venv/lib/python3.12 \
  .venv/lib/python3.12/site-packages \
  .venv/lib/python3.12/site-packages/_editable_impl_warehouse_vpc.pth
```

**Why this is needed.** uv 0.12.1 creates `.venv` with the macOS `UF_HIDDEN` flag set (to hide it from Finder). Python 3.12 explicitly skips `.pth` files that carry the hidden flag, so every file in `.venv/lib/python3.12/site-packages/` — including uv's own editable-install `.pth` — is silently ignored at import time. The two commands above write a fresh `.pth` pointing to `src/` and clear the hidden flag so Python picks it up.

These steps must be repeated any time `.venv` is deleted and recreated. If `warehouse_vpc` is ever not importable, re-run both commands — do not delete the venv.

## 9. Handoff to Layer 4

Layer 4 will define named polygonal zones on a camera view and test whether a `Detection`'s box falls inside a zone (using its `center` or an overlap rule). That is the bridge from "a person is at pixel (x, y)" to "a person is in the forklift aisle" — the input the rule engine needs.
