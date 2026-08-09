# Layer 2 — Video Ingestion

**Parent plan:** [`00_V1_BUILD_PLAN.md`](00_V1_BUILD_PLAN.md)
**Version:** 0.2
**Date:** 2026-08-06
**Status:** Implemented; Phase 0 verified
**Spec refs:** FR-002 (register a fixed camera or recorded source), FR-003 (test reachable/decodable), NFR-012 (disconnection visible within 5 minutes)

> **Phase 0 documentation note:** Embedded code blocks preserve the original
> construction sequence and may be abridged. The current implementation in
> `src/warehouse_vpc/ingestion/`, `src/warehouse_vpc/common/config.py`, and
> `tests/test_ingestion.py` is authoritative.

## 1. Purpose

Turn a raw video source — a recorded file now, an RTSP camera later — into a clean, steady stream of timestamped frames that the rest of the system can consume, and emit a health signal that says whether the source is alive. When this layer is done, every layer above it receives frames without knowing or caring whether they came from a file or a live camera.

## 2. Outcome / artifact

- A `FrameSource` interface that hides the difference between file and RTSP input.
- A file source that decodes the sample clip frame by frame.
- Frame-rate normalization to a configured target FPS (so downstream cost is predictable).
- A health signal (`CONNECTED`, `DEGRADED`, `DISCONNECTED`, `ENDED`, `FAILED`) with
  reconnection for live sources and premature-decode detection for recorded sources.
- A CLI script that reads the sample clip and prints frame count, timing, and health.

**Verified contract (2026-08-06):** v1 activates recorded-file input only.
`target_fps`, reconnect values, and unknown config fields are validated before
processing. Frames whose long edge exceeds 1280 pixels are downscaled; smaller
frames remain unchanged. A missing, undecodable, corrupt, or materially
truncated upload reports `FAILED`; normal EOF reports `ENDED`. The experimental
RTSP adapter remains deferred and its exceptions never include the RTSP URL or
embedded credentials.

**Effective-rate correction (2026-08-09):** Recorded-file sampling still uses
the same whole-frame integer stride. After opening a file, `effective_fps`
reports the cadence that stride actually emits (`native_fps / stride`), which
may differ slightly from the requested target. Downstream evidence code uses
that measured rate rather than assuming the requested value was exact. Missing,
zero, non-finite, or otherwise invalid native-FPS metadata now fails the upload
descriptively instead of emitting frames whose timestamps are all zero. Future
RTSP cadence remains timestamp-driven and is outside this upload-only contract.

## 3. Prerequisites

- Layer 1 complete (environment, repo structure, passing smoke test).
- `data/clips/sample.mp4` present and decodable (already verified with `ffprobe`).
- `opencv-python` installed (done in Layer 1).

## 4. Design notes (read before building)

- **Why decouple ingestion from inference.** The smoke test let YOLO read the file directly (`model.predict(source=...)`). That is convenient but wrong for a real system: it ties frame reading to the model, gives no control over frame rate, and has no health signal. Layer 2 takes ownership of reading so inference (Layer 3) only ever receives frames.
- **Why normalize frame rate.** A 25–30 fps camera does not need every frame evaluated. Sampling near a target rate (e.g. 5 fps) cuts inference cost ~5× with no loss for slow warehouse events, and makes cost predictable per the spec's cost goals. Recorded files use a whole-frame stride, so the exact emitted cadence is exposed separately as `effective_fps`. The target is **config, not code**.
- **Why a health signal.** NFR-012 requires camera disconnection to be visible. Ingestion is the only layer that talks to the source, so it is the only place that can detect a dead stream. It must distinguish "stream ended normally" (file finished) from "stream dropped" (camera lost).
- **Why one interface for file and RTSP.** Development uses recorded clips for deterministic, repeatable runs; production uses RTSP. Hiding both behind one `FrameSource` means no layer above changes when we switch.

## 5. Steps

### L2-01 — Define the frame and health types

**Goal:** Establish the shared data types every layer above ingestion will consume, so frames and health status have one canonical shape.

**Actions:**
- Create `src/warehouse_vpc/common/types.py`:
  ```python
  """Shared data types passed between layers."""
  from __future__ import annotations

  from dataclasses import dataclass
  from enum import Enum

  import numpy as np


  @dataclass(frozen=True)
  class Frame:
      """A single decoded video frame with capture metadata."""
      index: int              # sequential index as read from the source
      timestamp_s: float      # seconds from stream start
      image: np.ndarray       # BGR pixel array (H, W, 3) as delivered by OpenCV

      @property
      def height(self) -> int:
          return self.image.shape[0]

      @property
      def width(self) -> int:
          return self.image.shape[1]


  class HealthStatus(str, Enum):
      CONNECTED = "CONNECTED"        # frames arriving normally
      DEGRADED = "DEGRADED"          # frames arriving late / intermittently
      DISCONNECTED = "DISCONNECTED"  # source dropped (live) — distinct from EOF
      ENDED = "ENDED"                # recorded source finished normally
      FAILED = "FAILED"              # recorded source ended early or could not decode
  ```

**Acceptance:** `uv run python -c "from warehouse_vpc.common.types import Frame, HealthStatus; print('ok')"` prints `ok`.

> Frames use OpenCV's native BGR `np.ndarray` so no conversion cost is paid until a layer actually needs RGB. Keeping this type tiny and frozen makes it safe to pass everywhere.

### L2-02 — Define the FrameSource interface

**Goal:** One abstraction that both file and RTSP sources implement, so callers never branch on source type.

**Actions:**
- Create `src/warehouse_vpc/ingestion/source.py`:
  ```python
  """FrameSource interface shared by all video inputs."""
  from __future__ import annotations

  from abc import ABC, abstractmethod
  from collections.abc import Iterator

  from warehouse_vpc.common.types import Frame, HealthStatus


  class FrameSource(ABC):
      """A source of timestamped frames (recorded file or live camera)."""

      @abstractmethod
      def open(self) -> None:
          """Acquire the underlying stream; raise if unreachable/undecodable."""

      @abstractmethod
      def frames(self) -> Iterator[Frame]:
          """Yield frames until the source ends or is closed."""

      @abstractmethod
      def health(self) -> HealthStatus:
          """Return the current health of the source."""

      @abstractmethod
      def close(self) -> None:
          """Release the underlying stream and any resources."""

      def __enter__(self) -> "FrameSource":
          self.open()
          return self

      def __exit__(self, *exc: object) -> None:
          self.close()
  ```

**Acceptance:** `uv run python -c "from warehouse_vpc.ingestion.source import FrameSource; print('ok')"` prints `ok`.

> The context-manager (`with`) support guarantees streams are always released, even on error — important for RTSP where a leaked connection ties up a camera channel.

### L2-03 — Implement the file frame source with FPS normalization

**Goal:** Read the sample clip frame by frame, sampling down to a configured target FPS, emitting `Frame` objects with correct timestamps.

**Actions:**
- Create `src/warehouse_vpc/ingestion/file_source.py`:
  ```python
  """Recorded-file frame source using OpenCV."""
  from __future__ import annotations

  from collections.abc import Iterator

  import cv2

  from warehouse_vpc.common.types import Frame, HealthStatus


  class FileFrameSource(FrameSource):
      """Reads frames from a recorded video file, sampled to target_fps."""

      def __init__(self, path: str, target_fps: float | None = None) -> None:
          self._path = path
          self._target_fps = target_fps
          self._cap: cv2.VideoCapture | None = None
          self._native_fps: float = 0.0
          self._status = HealthStatus.DISCONNECTED

      def open(self) -> None:
          cap = cv2.VideoCapture(self._path)
          if not cap.isOpened():
              cap.release()
              self._status = HealthStatus.FAILED
              raise RuntimeError(f"Cannot open or decode source: {self._path}")
          self._cap = cap
          self._native_fps = cap.get(cv2.CAP_PROP_FPS) or 0.0
          self._status = HealthStatus.CONNECTED

      def frames(self) -> Iterator[Frame]:
          assert self._cap is not None, "open() must be called before frames()"
          # How many native frames to skip between emitted frames.
          stride = 1
          if self._target_fps and self._native_fps > self._target_fps:
              stride = max(1, round(self._native_fps / self._target_fps))

          native_index = 0
          emitted = 0
          while True:
              ok, image = self._cap.read()
              if not ok:
                  self._status = HealthStatus.ENDED
                  return
              if native_index % stride == 0:
                  ts = native_index / self._native_fps if self._native_fps else 0.0
                  yield Frame(index=emitted, timestamp_s=ts, image=image)
                  emitted += 1
              native_index += 1

      def health(self) -> HealthStatus:
          return self._status

      def close(self) -> None:
          if self._cap is not None:
              self._cap.release()
              self._cap = None
  ```
- Add the import to `src/warehouse_vpc/ingestion/__init__.py`:
  ```python
  from warehouse_vpc.ingestion.file_source import FileFrameSource
  from warehouse_vpc.ingestion.source import FrameSource

  __all__ = ["FrameSource", "FileFrameSource"]
  ```

**Acceptance:** Importing `FileFrameSource` succeeds and `stride` math reduces frame count (verified in L2-06).

> Timestamps are derived from the **native** frame position, not the emitted count, so a frame sampled from a 25 fps clip still reports its true time in the video. This keeps event timing accurate regardless of sampling.

### L2-04 — Implement the RTSP frame source (live input, deferred activation)

**Goal:** Provide a live-camera source behind the same interface, with reconnection and a real health signal, without requiring a live camera to develop against.

**Actions:**
- Create `src/warehouse_vpc/ingestion/rtsp_source.py`:
  ```python
  """RTSP camera frame source with basic reconnection."""
  from __future__ import annotations

  import time
  from collections.abc import Iterator

  import cv2

  from warehouse_vpc.common.types import Frame, HealthStatus


  class RtspFrameSource(FrameSource):
      """Reads frames from an RTSP camera, reconnecting on transient drops."""

      def __init__(
          self,
          url: str,
          target_fps: float | None = None,
          reconnect_attempts: int = 5,
          reconnect_delay_s: float = 2.0,
      ) -> None:
          self._url = url
          self._target_fps = target_fps
          self._reconnect_attempts = reconnect_attempts
          self._reconnect_delay_s = reconnect_delay_s
          self._cap: cv2.VideoCapture | None = None
          self._status = HealthStatus.DISCONNECTED

      def open(self) -> None:
          self._cap = self._connect()

      def _connect(self) -> cv2.VideoCapture:
          cap = cv2.VideoCapture(self._url, cv2.CAP_FFMPEG)
          if not cap.isOpened():
              cap.release()
              self._status = HealthStatus.DISCONNECTED
              # The URL may contain credentials and must never enter an error.
              raise RuntimeError("Cannot open RTSP source")
          self._status = HealthStatus.CONNECTED
          return cap

      def frames(self) -> Iterator[Frame]:
          assert self._cap is not None, "open() must be called before frames()"
          emitted = 0
          start = time.monotonic()
          min_interval = 1.0 / self._target_fps if self._target_fps else 0.0
          last_emit = 0.0

          while True:
              ok, image = self._cap.read()
              if not ok:
                  if not self._try_reconnect():
                      self._status = HealthStatus.DISCONNECTED
                      return
                  continue
              now = time.monotonic()
              if min_interval and (now - last_emit) < min_interval:
                  continue  # drop frame to hold target FPS
              last_emit = now
              self._status = HealthStatus.CONNECTED
              yield Frame(index=emitted, timestamp_s=now - start, image=image)
              emitted += 1

      def _try_reconnect(self) -> bool:
          self._status = HealthStatus.DEGRADED
          for _ in range(self._reconnect_attempts):
              time.sleep(self._reconnect_delay_s)
              if self._cap is not None:
                  self._cap.release()
              try:
                  self._cap = self._connect()
                  return True
              except RuntimeError:
                  continue
          return False

      def health(self) -> HealthStatus:
          return self._status

      def close(self) -> None:
          if self._cap is not None:
              self._cap.release()
              self._cap = None
  ```

**Acceptance:** `RtspFrameSource` imports and instantiates without a live camera (no connection is attempted until `open()`).

> RTSP normalizes by **wall-clock timing** (drop frames that arrive too soon) rather than a fixed stride, because live streams do not expose a reliable native frame count. The reconnection loop is what makes NFR-012's "disconnection visible" possible.

### L2-05 — Add ingestion configuration

**Goal:** Keep source paths, target FPS, and reconnection settings in config, not hardcoded.

**Actions:**
- Create `src/warehouse_vpc/common/config.py`:
  ```python
  """Typed configuration models loaded from JSON under config/."""
  from __future__ import annotations

  import json
  from pathlib import Path

  from typing import Literal

  from pydantic import BaseModel, ConfigDict, Field


  class IngestionConfig(BaseModel):
      model_config = ConfigDict(extra="forbid")

      source_type: Literal["file", "rtsp"]
      location: str = Field(min_length=1)
      target_fps: float | None = Field(default=5.0, gt=0.0, allow_inf_nan=False)
      reconnect_attempts: int = Field(default=5, ge=0)
      reconnect_delay_s: float = Field(default=2.0, ge=0.0, allow_inf_nan=False)


  def load_ingestion_config(path: str | Path) -> IngestionConfig:
      data = json.loads(Path(path).read_text())
      return IngestionConfig(**data)
  ```
- Create an example config `config/cameras/sample.json`:
  ```json
  {
    "source_type": "file",
    "location": "data/clips/sample.mp4",
    "target_fps": 5.0
  }
  ```

**Acceptance:** `uv run python -c "from warehouse_vpc.common.config import load_ingestion_config; print(load_ingestion_config('config/cameras/sample.json'))"` prints the parsed config.

> Pydantic validates the config at load time, so a malformed camera file fails immediately with a clear error instead of surfacing as a mysterious crash mid-run.

### L2-06 — CLI verification script

**Goal:** Prove the file source reads, samples, timestamps, and reports health correctly against the real clip.

**Actions:**
- Create `scripts/ingest_test.py`:
  ```python
  """L2-06: read the sample clip through the ingestion layer and report."""
  import sys
  import time

  from warehouse_vpc.common.config import load_ingestion_config
  from warehouse_vpc.ingestion import FileFrameSource

  CONFIG = "config/cameras/sample.json"


  def main() -> int:
      cfg = load_ingestion_config(CONFIG)
      print(f"Source: {cfg.location} | target_fps: {cfg.target_fps}")

      source = FileFrameSource(cfg.location, target_fps=cfg.target_fps)
      count = 0
      first_ts = None
      last_ts = 0.0
      start = time.monotonic()

      with source:
          for frame in source.frames():
              if first_ts is None:
                  first_ts = frame.timestamp_s
                  print(f"First frame: {frame.width}x{frame.height}")
              last_ts = frame.timestamp_s
              count += 1

      wall = time.monotonic() - start
      print(f"Emitted {count} frames | health: {source.health().value}")
      print(f"Video time covered: {last_ts:.2f}s | wall time: {wall:.2f}s")
      if count == 0:
          print("ERROR: no frames emitted.")
          return 1
      return 0


  if __name__ == "__main__":
      sys.exit(main())
  ```
- Run it:
  ```sh
  uv run python scripts/ingest_test.py
  ```

**Acceptance:** The script prints the frame dimensions — at most 1280px on the long edge regardless of source resolution (a 4K source emits 1280×720 frames) — an emitted frame count **below** the native total (proving FPS normalization — an 18s clip at 5 fps yields ~90 frames, not ~450), a covered video time near 18s, and health `ENDED`.

## 6. Verification checklist

- [x] `Frame` and `HealthStatus` types import.
- [x] `FrameSource` interface imports and supports `with`.
- [x] `FileFrameSource` reads the sample clip and emits frames.
- [x] FPS normalization reduces the emitted count (e.g. ~90 vs ~450 at 5 fps).
- [x] Emitted frame dimensions are at most 1280px on the long edge (resolution cap).
- [x] Timestamps increase monotonically and cover ~18s.
- [x] `RtspFrameSource` imports and instantiates without a live camera.
- [x] Ingestion config loads and validates from `config/cameras/sample.json`.
- [x] Health reports `ENDED` after a file finishes (not `DISCONNECTED`).
- [x] A recorded source that decodes substantially fewer frames than its container declares
      raises a descriptive error and reports `FAILED` rather than `ENDED`.
- [x] Missing/unopenable recorded sources report `FAILED` and release the capture.
- [x] Invalid FPS/reconnect configuration and unknown fields fail validation.
- [x] RTSP connection errors exclude the URL and any embedded credentials.

## 7. Definition of done

Layer 2 is done when the verification checklist passes and the CLI script reads the sample clip through the `FrameSource` interface, emitting FPS-normalized, correctly timestamped frames with an accurate health signal. Inference (Layer 3) can now consume frames without touching video decoding.

## 8. Handoff to Layer 3

Layer 3 will take the `Frame` stream from any `FrameSource` and run YOLO11s on each frame behind a `Detector` interface, producing detections (boxes, class labels, scores, and the source timestamp) — without any layer above knowing it is YOLO.
