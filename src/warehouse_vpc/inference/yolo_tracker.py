"""Ultralytics YOLO tracker using ByteTrack.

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

import math
from collections.abc import Sequence
from typing import Any, cast

from ultralytics import YOLO  # type: ignore[attr-defined]

from warehouse_vpc.common.types import BoundingBox, Frame, TrackedDetection
from warehouse_vpc.inference.detector import Detector


class YoloTracker(Detector):
    """Wraps YOLO .track() to produce TrackedDetection objects with stable IDs.

    One instance may keep the expensive model weights loaded across observation
    sessions, but ByteTrack state is session-scoped. Keep that state between
    frames of one continuous camera stream. Call ``reset()`` before each
    independent upload and after a camera disconnect/reconnect, camera
    replacement, or any other stream-session boundary. The evaluator must also
    be recreated or reset at the same boundary.
    """

    def __init__(
        self,
        weights_path: str,
        device: str = "mps",
        confidence_floor: float = 0.35,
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
        """Load weights and prepare the model for tracking inference."""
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
        """Labels this configured tracker can emit after class filtering."""
        if self._model is None:
            raise RuntimeError("load() must be called first")
        model_labels = list(self._model.names.values())
        if self._class_filter is None:
            return model_labels
        return [label for label in model_labels if label in self._class_filter]

    def reset(self) -> None:
        """Clear temporal tracking state without reloading model weights.

        Independent uploads are separate observation sessions and must call
        this before their first frame. A continuous RTSP session must retain
        state between frames, but call this at a disconnect/reconnect, camera
        replacement, or other stream-session boundary.
        """
        if self._model is None:
            raise RuntimeError("load() must be called first")
        predictor = getattr(self._model, "predictor", None)
        trackers = getattr(predictor, "trackers", None)
        if trackers is None:
            return
        for tracker in trackers:
            tracker.reset()
        if hasattr(predictor, "_feats"):
            predictor_state = cast(Any, predictor)
            predictor_state._feats = None

    def detect(self, frame: Frame) -> list[TrackedDetection]:
        """Run tracking on one frame; return TrackedDetection objects.

        persist=True is what makes ByteTrack maintain state between calls.
        Without it, the tracker resets every frame and track_id values are
        meaningless — equivalent to no tracking at all.

        On the first frame (and after hard occlusion losses), r.boxes.id may
        be None.  In that case all detections on that frame receive track_id=-1
        and the evaluator will skip them — correct conservative behaviour.
        """
        if self._model is None:
            raise RuntimeError("load() must be called first")
        results = self._model.track(
            source=frame.image,
            device=self._device,
            conf=self._confidence_floor,
            persist=True,
            tracker="bytetrack.yaml",
            verbose=False,
        )
        detections: list[TrackedDetection] = []
        for r in results:
            names = r.names
            if r.boxes is None:
                continue
            boxes = cast(Sequence[Any], r.boxes)
            if r.boxes.id is None:
                # Tracker has not yet assigned IDs (first frame or reset).
                track_ids = [-1] * len(boxes)
            else:
                track_ids = [int(tid) for tid in r.boxes.id]
            for box, tid in zip(boxes, track_ids):
                label = names[int(box.cls)]
                if self._class_filter is not None and label not in self._class_filter:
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
