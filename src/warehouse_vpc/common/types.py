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
