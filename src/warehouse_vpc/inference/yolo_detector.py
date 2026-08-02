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
        if self._model is None:
            raise RuntimeError("load() must be called first")
        return list(self._model.names.values())

    def detect(self, frame: Frame) -> list[Detection]:
        if self._model is None:
            raise RuntimeError("load() must be called first")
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
                if self._class_filter and label not in self._class_filter:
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
