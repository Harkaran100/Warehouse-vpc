"""Configuration boundary tests for Layers 2 and 3."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np
import pytest
from pydantic import ValidationError

from warehouse_vpc.common.config import DetectorConfig, IngestionConfig
from warehouse_vpc.common.types import Frame
from warehouse_vpc.inference import YoloDetector, YoloTracker
from warehouse_vpc.ingestion import FileFrameSource
from warehouse_vpc.ingestion.rtsp_source import RtspFrameSource


@pytest.mark.parametrize("target_fps", [0.0, -1.0, float("inf"), float("nan")])
def test_ingestion_config_rejects_invalid_target_fps(target_fps: float) -> None:
    with pytest.raises(ValidationError, match="target_fps"):
        IngestionConfig(
            source_type="file",
            location="upload.mp4",
            target_fps=target_fps,
        )


def test_ingestion_config_allows_no_target_fps() -> None:
    config = IngestionConfig(
        source_type="file",
        location="upload.mp4",
        target_fps=None,
    )
    assert config.target_fps is None


@pytest.mark.parametrize(
    ("field", "value"),
    [("reconnect_attempts", -1), ("reconnect_delay_s", -0.1)],
)
def test_ingestion_config_rejects_invalid_reconnect_values(
    field: str,
    value: float,
) -> None:
    with pytest.raises(ValidationError, match=field):
        IngestionConfig(
            source_type="rtsp",
            location="rtsp://camera/stream",
            **{field: value},
        )


@pytest.mark.parametrize("confidence", [-0.1, 1.1, float("inf"), float("nan")])
def test_detector_config_rejects_invalid_confidence(confidence: float) -> None:
    with pytest.raises(ValidationError, match="confidence_floor"):
        DetectorConfig(confidence_floor=confidence)


@pytest.mark.parametrize(
    "class_filter",
    [[], [""], ["   "], ["person", "person"]],
)
def test_detector_config_rejects_invalid_class_filter(
    class_filter: list[str],
) -> None:
    with pytest.raises(ValidationError, match="class_filter"):
        DetectorConfig(class_filter=class_filter)


def test_detector_config_normalizes_class_filter_labels() -> None:
    config = DetectorConfig(class_filter=[" person ", "truck"])
    assert config.class_filter == ["person", "truck"]


def test_configs_reject_unknown_fields() -> None:
    with pytest.raises(ValidationError, match="target_ffps"):
        IngestionConfig(
            source_type="file",
            location="upload.mp4",
            target_ffps=5.0,
        )
    with pytest.raises(ValidationError, match="confidence_flor"):
        DetectorConfig(confidence_flor=0.5)


@pytest.mark.parametrize("target_fps", [0.0, -1.0, float("inf"), float("nan")])
def test_frame_sources_reject_invalid_direct_target_fps(target_fps: float) -> None:
    with pytest.raises(ValueError, match="target_fps"):
        FileFrameSource("upload.mp4", target_fps=target_fps)
    with pytest.raises(ValueError, match="target_fps"):
        RtspFrameSource("rtsp://camera/stream", target_fps=target_fps)


@pytest.mark.parametrize("confidence", [-0.1, 1.1, float("inf"), float("nan")])
def test_yolo_detector_rejects_invalid_direct_confidence(confidence: float) -> None:
    with pytest.raises(ValueError, match="confidence_floor"):
        YoloDetector("weights.pt", confidence_floor=confidence)


@pytest.mark.parametrize("confidence", [-0.1, 1.1, float("inf"), float("nan")])
def test_yolo_tracker_rejects_invalid_direct_confidence(confidence: float) -> None:
    with pytest.raises(ValueError, match="confidence_floor"):
        YoloTracker("weights.pt", confidence_floor=confidence)


@pytest.mark.parametrize(
    ("module_path", "detector_type"),
    [
        ("warehouse_vpc.inference.yolo_detector.YOLO", YoloDetector),
        ("warehouse_vpc.inference.yolo_tracker.YOLO", YoloTracker),
    ],
)
def test_detector_class_names_are_effective_enabled_labels(
    module_path: str,
    detector_type: type[YoloDetector | YoloTracker],
) -> None:
    model = MagicMock()
    model.names = {0: "person", 1: "truck", 2: "car"}

    with patch(module_path, return_value=model):
        detector = detector_type("weights.pt", class_filter=["person", "car"])
        detector.load()

    assert detector.class_names == ["person", "car"]


@pytest.mark.parametrize(
    ("module_path", "detector_type"),
    [
        ("warehouse_vpc.inference.yolo_detector.YOLO", YoloDetector),
        ("warehouse_vpc.inference.yolo_tracker.YOLO", YoloTracker),
    ],
)
def test_detector_load_rejects_unsupported_class_filter(
    module_path: str,
    detector_type: type[YoloDetector | YoloTracker],
) -> None:
    model = MagicMock()
    model.names = {0: "person", 1: "truck"}

    with patch(module_path, return_value=model):
        detector = detector_type("weights.pt", class_filter=["forklift"])
        with pytest.raises(ValueError, match="unsupported"):
            detector.load()


def test_yolo_tracker_reset_clears_temporal_state_without_reloading() -> None:
    tracker_state = MagicMock()
    predictor = SimpleNamespace(trackers=[tracker_state], _feats=object())
    model = MagicMock()
    model.names = {0: "person"}
    model.predictor = predictor

    with patch("warehouse_vpc.inference.yolo_tracker.YOLO", return_value=model) as load:
        tracker = YoloTracker("weights.pt")
        tracker.load()
        tracker.reset()

    load.assert_called_once_with("weights.pt")
    tracker_state.reset.assert_called_once_with()
    assert predictor._feats is None


def test_yolo_tracker_reset_before_first_frame_keeps_loaded_model() -> None:
    model = MagicMock()
    model.names = {0: "person"}
    model.predictor = None

    with patch("warehouse_vpc.inference.yolo_tracker.YOLO", return_value=model) as load:
        tracker = YoloTracker("weights.pt")
        tracker.load()
        tracker.reset()

    load.assert_called_once_with("weights.pt")


def test_yolo_tracker_explicitly_selects_bytetrack() -> None:
    model = MagicMock()
    model.names = {0: "person"}
    model.track.return_value = []
    frame = Frame(index=0, timestamp_s=0.0, image=np.zeros((8, 8, 3), dtype=np.uint8))

    with patch("warehouse_vpc.inference.yolo_tracker.YOLO", return_value=model):
        tracker = YoloTracker("weights.pt", device="cpu")
        tracker.load()
        assert tracker.detect(frame) == []

    assert model.track.call_args.kwargs["tracker"] == "bytetrack.yaml"
    assert model.track.call_args.kwargs["persist"] is True
