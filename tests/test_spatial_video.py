import json

import numpy as np
import pytest

from scripts.spatial_video import run_frames
from warehouse_vpc.common.types import BoundingBox, Frame, TrackedDetection
from warehouse_vpc.proximity_events import ProximityEventEvaluator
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
    assert run_frames(frames, tracker, spatial, output, width=100, height=100, metadata={}) == (2, 2)
    records = [json.loads(line) for line in output.read_text().splitlines()]
    assert records[0]["type"] == "metadata"
    assert records[1]["observations"][0]["vehicle_speed_m_s"] is None
    assert records[1]["observations"][0]["inside_dynamic_zone"] is None
    assert records[2]["observations"][0]["distance_m"] == pytest.approx(1.9)
    assert tracker.resets == 2
    # A second session starts at timestamp zero without retaining the first run's history.
    assert run_frames(frames, tracker, spatial, tmp_path / "second.jsonl", width=100,
                      height=100, metadata={}) == (2, 2)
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


def test_perspective_sequence_motion_zones_and_track_changes(tmp_path) -> None:
    # Independent synthetic camera: (x, y) metres projects to
    # (100*x/(1+0.1*y), 100*y/(1+0.1*y)) pixels. This makes the
    # ground-plane quadrilateral visibly narrower at the far end.
    calibration = GroundPlaneCalibration(
        ((0, 0), (800, 0), (500, 375), (0, 375)),
        ((0, 0), (8, 0), (8, 6), (0, 6)),
    )
    spatial = SpatialMonitor(calibration, base_radius_m=1, lookahead_s=1, max_gap_s=0.5)

    def box(x: float, y: float) -> BoundingBox:
        px, py = 100 * x / (1 + .1 * y), 100 * y / (1 + .1 * y)
        return BoundingBox(px - 4, py - 20, px + 4, py)

    class PerspectiveTracker:
        def reset(self) -> None:
            pass

        def detect(self, frame: Frame) -> list[TrackedDetection]:
            # New vehicle ID at frame 3; a gap exceeds max_gap before frame 5.
            index, t = frame.index, frame.timestamp_s
            if index == 4:
                return []
            vehicle_id = 1 if index < 3 else 3
            x = 1 + 2 * t if index < 4 else 5
            return [
                TrackedDetection("forklift", .9, box(x, 3), index, t, vehicle_id),
                TrackedDetection("person", .9, box(4, 3), index, t, 2),
            ]

    image = np.zeros((400, 800, 3), dtype=np.uint8)
    times = [0, .25, .5, .75, 1, 1.5, 1.75]
    frames = [Frame(i, t, image) for i, t in enumerate(times)]
    output = tmp_path / "perspective.jsonl"
    events = ProximityEventEvaluator(trigger="dynamic_zone", min_duration_s=0,
                                     max_gap_s=.5)
    run_frames(frames, PerspectiveTracker(), spatial, output, width=800, height=400,
               metadata={}, event_evaluator=events)
    records = [json.loads(line) for line in output.read_text().splitlines()][1:]
    assert records[0]["observations"][0]["vehicle_speed_m_s"] is None
    first = records[1]["observations"][0]
    assert first["distance_m"] == pytest.approx(2.5, abs=1e-5)
    assert first["vehicle_speed_m_s"] == pytest.approx(2, abs=1e-5)
    assert first["vehicle_direction"] == pytest.approx([1, 0], abs=1e-5)
    assert first["inside_dynamic_zone"] is True
    assert len(records[1]["development_proximity_events"]) == 1
    assert records[2]["development_proximity_events"] == []  # one event per occurrence
    assert records[3]["observations"][0]["inside_dynamic_zone"] is None  # new ID
    assert records[4]["observations"] == []
    assert records[5]["observations"][0]["inside_dynamic_zone"] is None  # expired history
    stationary = records[6]["observations"][0]
    assert stationary["distance_m"] == pytest.approx(1, abs=1e-5)
    assert stationary["vehicle_speed_m_s"] == pytest.approx(0, abs=1e-5)
    assert stationary["vehicle_direction"] is None
