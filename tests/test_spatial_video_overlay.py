import cv2
import numpy as np
import pytest

from tests.test_spatial_video import FakeTracker, monitor
from warehouse_vpc.common.types import Frame
from warehouse_vpc.proximity_events import DevelopmentProximityEvent
from warehouse_vpc.spatial_monitor import ProximityObservation
from warehouse_vpc.spatial_video_overlay import AnnotatedVideoWriter, annotate_frame, zone_outline


def test_zone_outline_projection_and_out_of_region() -> None:
    frame = Frame(1, 0.1, np.zeros((100, 100, 3), dtype=np.uint8))
    vehicle = FakeTracker().detect(frame)[0]
    obs = ProximityObservation(2, 1, 0.1, 1.9, 1.0, (1.0, 0.0), True)
    outline = zone_outline(monitor(), vehicle, obs)
    assert outline is not None
    assert outline.shape == (64, 1, 2)
    assert tuple(outline[0, 0]) == pytest.approx((41, 50))
    # A longer zone extends beyond the measured floor and is not drawn.
    outside = ProximityObservation(2, 1, 0.1, 1.9, 20, (-1.0, 0.0), True)
    assert zone_outline(monitor(), vehicle, outside) is None


def test_annotations_only_include_available_estimates(monkeypatch) -> None:
    frame = Frame(1, 0.1, np.zeros((100, 100, 3), dtype=np.uint8))
    detections = FakeTracker().detect(frame)
    captured = []
    original = cv2.putText

    def capture(image, text, *args, **kwargs):
        captured.append(text)
        return original(image, text, *args, **kwargs)

    monkeypatch.setattr(cv2, "putText", capture)
    rendered = annotate_frame(frame, detections, [], [], monitor())
    assert rendered.any() and not frame.image.any()
    assert any("DEVELOPMENT ONLY" in text for text in captured)
    assert not any("m/s" in text for text in captured)
    captured.clear()
    obs = ProximityObservation(2, 1, 0.1, 1.9, 1.0, (1.0, 0.0), True)
    event = DevelopmentProximityEvent(2, 1, 0, 0.1, 0.1, 1.9, 2)
    annotate_frame(frame, detections, [obs], [event], monitor())
    assert any("1.90m" in text and "IN ZONE" in text for text in captured)
    assert any("CANDIDATE" in text for text in captured)
    captured.clear()
    unknown = ProximityObservation(2, 1, 0.1, 1.9, None, None, None)
    assert zone_outline(monitor(), detections[0], unknown) is None
    annotate_frame(frame, detections, [unknown], [], monitor())
    assert any("speed unknown" in text and "ZONE UNKNOWN" in text for text in captured)


def test_writer_no_overwrite_and_emits_playable_video(tmp_path) -> None:
    output = tmp_path / "annotated.mp4"
    writer = AnnotatedVideoWriter(output, width=100, height=100, fps=10)
    writer.write(np.zeros((100, 100, 3), dtype=np.uint8))
    writer.close()
    size = output.stat().st_size
    with pytest.raises(FileExistsError):
        AnnotatedVideoWriter(output, width=100, height=100, fps=10)
    assert output.stat().st_size == size
    reader = cv2.VideoCapture(str(output))
    try:
        ok, frame = reader.read()
        assert ok and frame.shape[:2] == (100, 100)
    finally:
        reader.release()
