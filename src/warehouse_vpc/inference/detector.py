"""Detector interface shared by all detection models."""
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Sequence

from warehouse_vpc.common.types import Detection, Frame


class Detector(ABC):
    """Turns a single frame into zero or more detections."""

    @abstractmethod
    def load(self) -> None:
        """Load weights and prepare the model for inference."""

    @abstractmethod
    def detect(self, frame: Frame) -> Sequence[Detection]:
        """Run inference on one frame and return detections."""

    @property
    @abstractmethod
    def class_names(self) -> list[str]:
        """The labels this configured detector can emit after filtering."""
