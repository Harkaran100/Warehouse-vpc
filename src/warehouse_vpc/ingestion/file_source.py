"""Recorded-file frame source using OpenCV."""
from __future__ import annotations

from collections.abc import Iterator

import cv2
import numpy as np

from warehouse_vpc.common.types import Frame, HealthStatus
from warehouse_vpc.ingestion.source import FrameSource

# Cap the long edge of every emitted frame at this pixel count.
# Keeps memory and inference cost predictable regardless of source resolution.
# Zones and evidence are always in this coordinate space.
_MAX_DIMENSION = 1280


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
        self._path = path
        self._target_fps = target_fps
        self._cap: cv2.VideoCapture | None = None
        self._native_fps: float = 0.0
        self._status = HealthStatus.DISCONNECTED

    def open(self) -> None:
        cap = cv2.VideoCapture(self._path)
        if not cap.isOpened():
            raise RuntimeError(f"Cannot open or decode source: {self._path}")
        self._cap = cap
        self._native_fps = cap.get(cv2.CAP_PROP_FPS) or 0.0
        self._status = HealthStatus.CONNECTED

    def frames(self) -> Iterator[Frame]:
        if self._cap is None:
            raise RuntimeError("open() must be called before frames()")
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
                yield Frame(index=emitted, timestamp_s=ts, image=_cap_resolution(image))
                emitted += 1
            native_index += 1

    def health(self) -> HealthStatus:
        return self._status

    def close(self) -> None:
        if self._cap is not None:
            self._cap.release()
            self._cap = None
