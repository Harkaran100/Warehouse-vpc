"""Known-geometry integration check from tracked frames through scoring."""

import datetime
import json

import numpy as np
import pytest

from scripts.combined_analysis import run_frames
from scripts.evaluate_spatial import evaluate_files
from tests.test_combined_analysis import _components
from warehouse_vpc.common.types import BoundingBox, Frame, TrackedDetection
from warehouse_vpc.proximity_events import ProximityEventEvaluator
from warehouse_vpc.spatial import GroundPlaneCalibration
from warehouse_vpc.spatial_monitor import SpatialMonitor


def test_combined_perspective_run_is_scored_against_independent_references(tmp_path) -> None:
    # Analytic camera mapping: (x,y) -> (100*x/(1+0.1*y),100*y/(1+0.1*y)).
    # Both objects move on y=3m; the vehicle travels at exactly 2m/s.
    calibration = GroundPlaneCalibration(
        ((0, 0), (800, 0), (500, 375), (0, 375)),
        ((0, 0), (8, 0), (8, 6), (0, 6)),
    )

    def box(x: float, y: float) -> BoundingBox:
        px, py = 100 * x / (1 + .1 * y), 100 * y / (1 + .1 * y)
        return BoundingBox(px - 4, py - 20, px + 4, py)

    class Tracker:
        def reset(self) -> None:
            pass

        def detect(self, frame: Frame) -> list[TrackedDetection]:
            return [
                TrackedDetection("forklift", .9, box(1 + 2 * frame.timestamp_s, 3),
                                 frame.index, frame.timestamp_s, 1),
                TrackedDetection("person", .9, box(4, 3),
                                 frame.index, frame.timestamp_s, 2),
            ]

    image = np.zeros((720, 1280, 3), dtype=np.uint8)
    frames = [Frame(index, index * .25, image) for index in range(4)]
    count, _, _ = _components()
    output = tmp_path / "combined.jsonl"
    run_frames(
        frames, Tracker(), count, SpatialMonitor(calibration, max_gap_s=.5),
        ProximityEventEvaluator(trigger="dynamic_zone", min_duration_s=0, max_gap_s=.5),
        output=output, width=1280, height=720,
        wall_start=datetime.datetime(2026, 8, 3, 13, tzinfo=datetime.UTC), metadata={},
    )
    # Frame zero has distance but no velocity or zone estimate yet.
    # Frame one intentionally contains known discrepancies, to verify the scoring
    # arithmetic rather than merely verifying the zero-error case.
    reference_data = [
        (0, 3, 2, [1, 0], True),
        (1, 3.5, 1, [0, 1], False),
        (2, 2, 2, [1, 0], True),
        (3, 1.5, 2, [1, 0], True),
    ]
    reference = tmp_path / "reference.jsonl"
    reference.write_text("".join(json.dumps({
        "frame_index": index, "worker_track_id": 2, "vehicle_track_id": 1,
        "distance_m": distance, "vehicle_speed_m_s": speed,
        "vehicle_direction": direction, "inside_dynamic_zone": zone,
    }) + "\n" for index, distance, speed, direction, zone in reference_data))

    report = evaluate_files(reference, output)
    assert (report["reference_pairs"], report["matched_pairs"], report["missing_pairs"]) == (4, 4, 0)
    assert report["unmatched_predictions"] == 0
    assert report["distance_mae_m"] == pytest.approx(1 / 4, abs=1e-5)
    assert report["speed_mae_m_s"] == pytest.approx(1 / 3, abs=1e-5)
    assert report["direction_mean_error_deg"] == pytest.approx(30, abs=1e-5)
    assert report["speed_missing"] == 1 and report["zone_unscored"] == 1
    assert (report["zone_true_positive"], report["zone_false_positive"]) == (2, 1)
    assert report["zone_false_negative"] == 0
