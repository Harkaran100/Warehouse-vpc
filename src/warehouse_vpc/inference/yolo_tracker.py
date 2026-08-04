"""YOLO11s tracker using ByteTrack (Ultralytics built-in).

Replaces YoloDetector from Layer 5 onward.  Implements the same Detector
interface so all callers above are unchanged — swap YoloDetector for
YoloTracker in the CLI script and evaluator; nothing else needs updating.

Key difference from YoloDetector:
  - Calls .track(persist=True) instead of .predict()
  - Returns TrackedDetection objects with stable track_id values
  - persist=True keeps ByteTrack state alive between calls on this instance;
    destroying and recreating YoloTracker mid-stream resets all track IDs
"""
from __future__ import annotations

from ultralytics import YOLO

from warehouse_vpc.common.types import BoundingBox, Frame, TrackedDetection
from warehouse_vpc.inference.detector import Detector


class YoloTracker(Detector):
    """Wraps YOLO .track() to produce TrackedDetection objects with stable IDs.

    One instance must be used for the full lifetime of a single camera stream.
    Do not recreate between frames — ByteTrack state lives inside the YOLO
    model object and resets on recreation, invalidating all active track IDs.

    On camera reconnection (Layer 9), call reset() on the ProcedureEvaluator
    before resuming so stale per-track accumulators are cleared.
    """

    def __init__(
        self,
        weights_path: str,
        device: str = "mps",
        confidence_floor: float = 0.35,
        class_filter: list[str] | None = None,
    ) -> None:
        self._weights_path = weights_path
        self._device = device
        self._confidence_floor = confidence_floor
        self._class_filter = set(class_filter) if class_filter else None
        self._model: YOLO | None = None

    def load(self) -> None:
        """Load weights and prepare the model for tracking inference."""
        self._model = YOLO(self._weights_path)

    @property
    def class_names(self) -> list[str]:
        assert self._model is not None, "load() must be called first"
        return list(self._model.names.values())

    def detect(self, frame: Frame) -> list[TrackedDetection]:
        """Run tracking on one frame; return TrackedDetection objects.

        persist=True is what makes ByteTrack maintain state between calls.
        Without it, the tracker resets every frame and track_id values are
        meaningless — equivalent to no tracking at all.

        On the first frame (and after hard occlusion losses), r.boxes.id may
        be None.  In that case all detections on that frame receive track_id=-1
        and the evaluator will skip them — correct conservative behaviour.
        """
        assert self._model is not None, "load() must be called first"
        results = self._model.track(
            source=frame.image,
            device=self._device,
            conf=self._confidence_floor,
            persist=True,
            verbose=False,
        )
        detections: list[TrackedDetection] = []
        for r in results:
            names = r.names
            if r.boxes.id is None:
                # Tracker has not yet assigned IDs (first frame or reset).
                track_ids = [-1] * len(r.boxes)
            else:
                track_ids = [int(tid) for tid in r.boxes.id]
            for box, tid in zip(r.boxes, track_ids):
                label = names[int(box.cls)]
                if self._class_filter and label not in self._class_filter:
                    continue
                x1, y1, x2, y2 = (float(v) for v in box.xyxy[0])
                detections.append(
                    TrackedDetection(
                        label=label,
                        confidence=float(box.conf),
                        box=BoundingBox(x1, y1, x2, y2),
                        frame_index=frame.index,
                        timestamp_s=frame.timestamp_s,
                        track_id=tid,
                    )
                )
        return detections
