"""Shared data types passed between layers."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import cast

import numpy as np


@dataclass(frozen=True)
class Frame:
    """A single decoded video frame with capture metadata."""
    index: int              # sequential index as read from the source
    timestamp_s: float      # seconds from stream start
    image: np.ndarray       # BGR pixel array (H, W, 3) as delivered by OpenCV

    @property
    def height(self) -> int:
        return cast(int, self.image.shape[0])

    @property
    def width(self) -> int:
        return cast(int, self.image.shape[1])


class HealthStatus(str, Enum):
    CONNECTED = "CONNECTED"        # frames arriving normally
    DEGRADED = "DEGRADED"          # frames arriving late / intermittently
    DISCONNECTED = "DISCONNECTED"  # source dropped (live) — distinct from EOF
    ENDED = "ENDED"                # recorded source finished normally
    FAILED = "FAILED"              # recorded source ended early or could not decode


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


@dataclass(frozen=True)
class TrackedDetection(Detection):
    """A Detection with a persistent track_id assigned by ByteTrack.

    Inherits Detection so it satisfies any interface expecting a Detection.
    A TrackedDetection IS-A Detection with one additional field.

    track_id is stable across frames for the lifetime of a single tracker
    instance.  It is NOT globally unique across runs — ByteTrack resets its
    counter each time the tracker is restarted.  Callers must not persist
    track_ids across separate pipeline runs or camera reconnections.

    track_id == -1 means the tracker could not assign a persistent ID for
    this detection (typically the first frame, or after a hard tracking loss
    due to prolonged occlusion).  The evaluator skips -1 tracks entirely —
    this is conservative but correct: no spurious accumulation from untracked
    boxes.
    """
    track_id: int            # ByteTrack persistent ID; -1 if tracking lost
