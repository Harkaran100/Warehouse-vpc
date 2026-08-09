"""RTSP camera frame source with basic reconnection."""
from __future__ import annotations

import math
import time
from collections.abc import Iterator

import cv2

from warehouse_vpc.common.types import Frame, HealthStatus
from warehouse_vpc.ingestion.file_source import _cap_resolution
from warehouse_vpc.ingestion.source import FrameSource


class RtspFrameSource(FrameSource):
    """Reads frames from an RTSP camera, reconnecting on transient drops."""

    def __init__(
        self,
        url: str,
        target_fps: float | None = None,
        reconnect_attempts: int = 5,
        reconnect_delay_s: float = 2.0,
    ) -> None:
        if target_fps is not None and (
            not math.isfinite(target_fps) or target_fps <= 0.0
        ):
            raise ValueError(
                f"target_fps must be a finite number greater than zero, got {target_fps}"
            )
        if reconnect_attempts < 0:
            raise ValueError(
                "reconnect_attempts must be greater than or equal to zero, "
                f"got {reconnect_attempts}"
            )
        if not math.isfinite(reconnect_delay_s) or reconnect_delay_s < 0.0:
            raise ValueError(
                "reconnect_delay_s must be a finite number greater than or equal "
                f"to zero, got {reconnect_delay_s}"
            )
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
            # RTSP URLs commonly embed usernames and passwords. Never include
            # the URL in errors, logs, analytics, or support output.
            raise RuntimeError("Cannot open RTSP source")
        self._status = HealthStatus.CONNECTED
        return cap

    def frames(self) -> Iterator[Frame]:
        if self._cap is None:
            raise RuntimeError("open() must be called before frames()")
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
            yield Frame(index=emitted, timestamp_s=now - start, image=_cap_resolution(image))
            emitted += 1

    def _try_reconnect(self) -> bool:
        self._status = HealthStatus.DEGRADED
        for _ in range(self._reconnect_attempts):
            time.sleep(self._reconnect_delay_s)
            if self._cap is not None:
                self._cap.release()
                self._cap = None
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
