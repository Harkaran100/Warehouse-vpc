"""YOLO11s detector implementation (Ultralytics), MPS-capable."""
from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any, cast

from ultralytics import YOLO  # type: ignore[attr-defined]
from ultralytics.engine.results import Results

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
        if not math.isfinite(confidence_floor) or not 0.0 <= confidence_floor <= 1.0:
            raise ValueError(
                "confidence_floor must be a finite number between 0.0 and 1.0, "
                f"got {confidence_floor}"
            )
        self._weights_path = weights_path
        self._device = device
        self._confidence_floor = confidence_floor
        self._class_filter = set(class_filter) if class_filter is not None else None
        self._model: YOLO | None = None

    def load(self) -> None:
        model = YOLO(self._weights_path)
        model_labels = set(model.names.values())
        if self._class_filter is not None:
            unknown = sorted(self._class_filter - model_labels)
            if unknown:
                raise ValueError(
                    "class_filter contains labels unsupported by the loaded "
                    f"model: {unknown}. Available labels: {sorted(model_labels)}"
                )
        self._model = model

    @property
    def class_names(self) -> list[str]:
        """Labels this configured detector can emit after class filtering."""
        if self._model is None:
            raise RuntimeError("load() must be called first")
        model_labels = list(self._model.names.values())
        if self._class_filter is None:
            return model_labels
        return [label for label in model_labels if label in self._class_filter]

    def detect(self, frame: Frame) -> list[Detection]:
        if self._model is None:
            raise RuntimeError("load() must be called first")
        results = cast(
            list[Results],
            self._model.predict(
                source=frame.image,
                device=self._device,
                conf=self._confidence_floor,
                verbose=False,
            ),
        )
        detections: list[Detection] = []
        for r in results:
            names = r.names
            if r.boxes is None:
                continue
            boxes = cast(Sequence[Any], r.boxes)
            for box in boxes:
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
