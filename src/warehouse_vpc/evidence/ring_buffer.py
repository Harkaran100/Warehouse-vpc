"""Frame ring buffer with JPEG-compressed internal storage.

Public interface speaks in (Frame, list[TrackedDetection]) pairs.
Internally, each frame image is JPEG-encoded at a configurable quality
level. Detections are stored as-is alongside the compressed image.
Callers have no knowledge of the internal storage format.

Storing detections alongside frames eliminates the need to re-run
inference when assembling annotated evidence clips — zero extra GPU cost.

Memory comparison at 1280×720, 50-frame buffer:
  Raw numpy  : 50 × 2.76 MB  ≈ 138 MB
  JPEG q=85  : 50 × ~150 KB  ≈   7 MB  (~18× reduction)
  + detections: ~500 bytes per frame — negligible
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass

import cv2
import numpy as np

from warehouse_vpc.common.types import Frame, TrackedDetection


@dataclass
class _StoredFrame:
    """Internal storage unit.  Never exposed outside FrameRingBuffer."""
    jpeg_bytes: bytes
    detections: list[TrackedDetection]
    index: int
    timestamp_s: float


class FrameRingBuffer:
    """Fixed-size ring buffer for Frame objects with JPEG internal storage.

    Usage:
        buf = FrameRingBuffer(max_frames=50)
        buf.push(frame)                             # call on every frame
        pre_roll = buf.frames_since(entry_ts - 5.0) # retrieve pre-roll

    Thread safety: NOT thread-safe.  Use one instance per pipeline thread.
    """

    def __init__(self, max_frames: int, jpeg_quality: int = 85) -> None:
        """Initialise the buffer.

        Args:
            max_frames:   Maximum number of frames to retain.  When the
                          buffer is full, the oldest frame is evicted
                          automatically on the next push().
            jpeg_quality: JPEG encode quality 1–100.  85 gives ~18× memory
                          reduction vs raw numpy with visually lossless output.
        """
        if max_frames < 1:
            raise ValueError(f"max_frames must be >= 1, got {max_frames}")
        if not (1 <= jpeg_quality <= 100):
            raise ValueError(f"jpeg_quality must be 1–100, got {jpeg_quality}")
        self._deque: deque[_StoredFrame] = deque(maxlen=max_frames)
        self._max_frames = max_frames
        self._encode_params = [cv2.IMWRITE_JPEG_QUALITY, jpeg_quality]

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def push(self, frame: Frame, detections: list[TrackedDetection]) -> None:
        """Add a frame and its detections to the buffer.

        The frame image is JPEG-encoded internally.  Detections are stored
        as-is alongside the compressed image.  If the buffer is full, the
        oldest entry is evicted automatically.
        """
        ok, buf = cv2.imencode(".jpg", frame.image, self._encode_params)
        if not ok:
            raise RuntimeError(
                f"JPEG encode failed for frame index={frame.index}"
            )
        self._deque.append(
            _StoredFrame(
                jpeg_bytes=buf.tobytes(),
                detections=list(detections),
                index=frame.index,
                timestamp_s=frame.timestamp_s,
            )
        )

    def frames_since(
        self, timestamp_s: float
    ) -> list[tuple[Frame, list[TrackedDetection]]]:
        """Return all (Frame, detections) pairs with timestamp_s >= the given value.

        Frames are decoded from JPEG back to numpy arrays before being
        returned.  Returns an empty list if no frames qualify.

        Used to retrieve the pre-roll segment:
            buf.frames_since(max(0.0, entry_timestamp_s - pre_roll_s))
        """
        result: list[tuple[Frame, list[TrackedDetection]]] = []
        for sf in self._deque:
            if sf.timestamp_s >= timestamp_s:
                result.append((self._decode(sf), sf.detections))
        return result

    def snapshot(self) -> list[tuple[Frame, list[TrackedDetection]]]:
        """Return all (Frame, detections) pairs currently held, oldest first.

        Decodes all stored frames from JPEG.  Intended for diagnostics
        and testing — avoid calling on the hot path.
        """
        return [(self._decode(sf), sf.detections) for sf in self._deque]

    @property
    def size(self) -> int:
        """Number of frames currently held in the buffer."""
        return len(self._deque)

    @property
    def capacity(self) -> int:
        """Maximum number of frames the buffer can hold."""
        return self._max_frames

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _decode(self, sf: _StoredFrame) -> Frame:
        """Decode a stored JPEG frame back to a Frame with numpy image."""
        buf = np.frombuffer(sf.jpeg_bytes, dtype=np.uint8)
        image = cv2.imdecode(buf, cv2.IMREAD_COLOR)
        if image is None:
            raise RuntimeError(
                f"JPEG decode failed for stored frame index={sf.index}"
            )
        return Frame(index=sf.index, timestamp_s=sf.timestamp_s, image=image)
