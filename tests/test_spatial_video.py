import json

import numpy as np
import pytest

from scripts.spatial_video import run_frames
from warehouse_vpc.common.types import BoundingBox, Frame, TrackedDetection
from warehouse_vpc.spatial import GroundPlaneCalibration
from warehouse_vpc.spatial_monitor import SpatialMonitor


class FakeTracker:
    def __init__(self) -> None:
        self.resets = 0

    def reset(self) -> None:
        self.resets += 1

    def detect(self, frame: Frame) -> list[TrackedDetection]:
        return [
            TrackedDetection("forklift", 0.9, BoundingBox(19 + frame.index, 0, 21 + frame.index, 50),
                             frame.index, frame.timestamp_s, 1),
            TrackedDetection("person", 0.9, BoundingBox(39, 0, 41, 50),
                             frame.index, frame.timestamp_s, 2),
        ]


def monitor() -> SpatialMonitor:
    return SpatialMonitor(GroundPlaneCalibration(
        ((0, 0), (100, 0), (100, 100), (0, 100)),
        ((0, 0), (10, 0), (10, 10), (0, 10)),
    ))


def test_video_run_outputs_observations_and_resets(tmp_path) -> None:
    image = np.zeros((100, 100, 3), dtype=np.uint8)
    frames = [Frame(0, 0.0, image), Frame(1, 0.1, image)]
    tracker = FakeTracker()
    spatial = monitor()
    output = tmp_path / "observations.jsonl"
    assert run_frames(frames, tracker, spatial, output, width=100, height=100, metadata={}) == (2, 1)
    records = [json.loads(line) for line in output.read_text().splitlines()]
    assert records[0]["type"] == "metadata"
    assert records[1]["observations"] == []
    assert records[2]["observations"][0]["distance_m"] == pytest.approx(1.9)
    assert tracker.resets == 2
    # A second session starts at timestamp zero without retaining the first run's history.
    assert run_frames(frames, tracker, spatial, tmp_path / "second.jsonl", width=100,
                      height=100, metadata={}) == (2, 1)
    with pytest.raises(FileExistsError):
        run_frames(frames, tracker, spatial, output, width=100, height=100, metadata={})
    assert len(output.read_text().splitlines()) == 3


def test_video_run_rejects_calibration_size_mismatch(tmp_path) -> None:
    tracker = FakeTracker()
    frame = Frame(0, 0.0, np.zeros((90, 100, 3), dtype=np.uint8))
    with pytest.raises(ValueError, match="does not match"):
        run_frames([frame], tracker, monitor(), tmp_path / "partial.jsonl", width=100,
                   height=100, metadata={})
    assert tracker.resets == 2
