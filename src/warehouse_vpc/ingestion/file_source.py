"""Recorded-file frame source using OpenCV."""

from __future__ import annotations

import math
from collections.abc import Iterator

import cv2
import numpy as np

from warehouse_vpc.common.types import Frame, HealthStatus
from warehouse_vpc.ingestion.source import FrameSource

# Cap the long edge of every emitted frame at this pixel count.
# Keeps memory and inference cost predictable regardless of source resolution.
# Zones and evidence are always in this coordinate space.
_MAX_DIMENSION = 1280

# Container frame counts can differ slightly from the number OpenCV decodes.
# A larger shortfall indicates a truncated or corrupt upload, not normal EOF.
_FRAME_COUNT_TOLERANCE = 2


def _cap_resolution(image: np.ndarray) -> np.ndarray:
    """Downscale image so its long edge is at most _MAX_DIMENSION."""
    h, w = image.shape[:2]
    long_edge = max(h, w)
    if long_edge <= _MAX_DIMENSION:
        return image
    scale = _MAX_DIMENSION / long_edge
    return cv2.resize(
        image,
        (round(w * scale), round(h * scale)),
        interpolation=cv2.INTER_AREA,
    )


class FileFrameSource(FrameSource):
    """Reads frames from a recorded video file, sampled to target_fps."""

    def __init__(self, path: str, target_fps: float | None = None) -> None:
        if target_fps is not None and (not math.isfinite(target_fps) or target_fps <= 0.0):
            raise ValueError(
                f"target_fps must be a finite number greater than zero, got {target_fps}"
            )
        self._path = path
        self._target_fps = target_fps
        self._cap: cv2.VideoCapture | None = None
        self._native_fps: float = 0.0
        self._sampling_stride: int | None = None
        self._effective_fps: float | None = None
        self._expected_frames: int | None = None
        self._status = HealthStatus.DISCONNECTED

    def open(self) -> None:
        self._native_fps = 0.0
        self._sampling_stride = None
        self._effective_fps = None
        self._expected_frames = None
        cap = cv2.VideoCapture(self._path)
        if not cap.isOpened():
            cap.release()
            self._status = HealthStatus.FAILED
            raise RuntimeError(f"Cannot open or decode source: {self._path}")
        native_fps = cap.get(cv2.CAP_PROP_FPS) or 0.0
        if not math.isfinite(native_fps) or native_fps <= 0.0:
            cap.release()
            self._status = HealthStatus.FAILED
            raise RuntimeError(f"Cannot determine a valid frame rate for source: {self._path}")

        self._cap = cap
        self._native_fps = native_fps
        self._sampling_stride = 1
        if self._target_fps is not None and native_fps > self._target_fps:
            self._sampling_stride = max(1, round(native_fps / self._target_fps))
        self._effective_fps = native_fps / self._sampling_stride
        frame_count = cap.get(cv2.CAP_PROP_FRAME_COUNT)
        self._expected_frames = (
            round(frame_count) if math.isfinite(frame_count) and frame_count > 0 else None
        )
        self._status = HealthStatus.CONNECTED

    def frames(self) -> Iterator[Frame]:
        if self._cap is None or self._sampling_stride is None:
            raise RuntimeError("open() must be called before frames()")

        native_index = 0
        emitted = 0
        while True:
            ok, image = self._cap.read()
            if not ok:
                if native_index == 0:
                    self._status = HealthStatus.FAILED
                    raise RuntimeError(f"Cannot decode any frames from source: {self._path}")
                if (
                    self._expected_frames is not None
                    and native_index + _FRAME_COUNT_TOLERANCE < self._expected_frames
                ):
                    self._status = HealthStatus.FAILED
                    raise RuntimeError(
                        "Video decode ended prematurely for "
                        f"{self._path}: decoded {native_index} of "
                        f"{self._expected_frames} expected frames"
                    )
                self._status = HealthStatus.ENDED
                return
            if native_index % self._sampling_stride == 0:
                ts = native_index / self._native_fps
                yield Frame(index=emitted, timestamp_s=ts, image=_cap_resolution(image))
                emitted += 1
            native_index += 1

    @property
    def effective_fps(self) -> float:
        """Actual cadence emitted after applying the integer sampling stride."""
        if self._effective_fps is None:
            raise RuntimeError("open() must be called before reading effective_fps")
        return self._effective_fps

    def health(self) -> HealthStatus:
        return self._status

    def close(self) -> None:
        if self._cap is not None:
            self._cap.release()
            self._cap = None
