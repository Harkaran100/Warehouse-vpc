"""Reproducible synthetic benchmark; not a substitute for measured footage."""

import datetime
import json
import math

import numpy as np

from scripts.combined_analysis import run_frames
from scripts.evaluate_spatial import evaluate_files
from tests.test_combined_analysis import _components
from warehouse_vpc.common.types import BoundingBox, Frame, TrackedDetection
from warehouse_vpc.proximity_events import ProximityEventEvaluator
from warehouse_vpc.spatial import GroundPlaneCalibration
from warehouse_vpc.spatial_monitor import SpatialMonitor


def test_spatial_benchmark_with_noise_and_occlusion(tmp_path) -> None:
    calibration = GroundPlaneCalibration(
        ((0, 0), (800, 0), (500, 375), (0, 375)),
        ((0, 0), (8, 0), (8, 6), (0, 6)),
    )
    workers = {2: (4.0, 2.0), 4: (6.0, 5.0)}
    velocities = {1: (1.0, 0.0), 3: (0.0, 2.0)}

    def vehicle_position(track_id: int, t: float) -> tuple[float, float]:
        return (2 + t, 2) if track_id == 1 else (6, 1 + 2 * t)

    def image_box(position: tuple[float, float], track_id: int, frame: int) -> BoundingBox:
        x, y = position
        # Independent camera projection plus deterministic bounded 0.5-pixel jitter.
        px = 100 * x / (1 + .1 * y) + .5 * math.sin(1.7 * frame + track_id)
        py = 100 * y / (1 + .1 * y) + .5 * math.cos(1.3 * frame + track_id)
        return BoundingBox(px - 4, py - 20, px + 4, py)

    class Tracker:
        def reset(self) -> None:
            pass

        def detect(self, frame: Frame) -> list[TrackedDetection]:
            t, index = frame.timestamp_s, frame.index
            positions = {**workers, **{track_id: vehicle_position(track_id, t)
                                       for track_id in velocities}}
            # ID 3 disappears for 0.6s, beyond the motion max-gap, then returns.
            if 6 <= index <= 11:
                positions.pop(3)
            return [TrackedDetection(
                "person" if track_id in workers else "forklift", .9,
                image_box(position, track_id, index), index, t, track_id,
            ) for track_id, position in positions.items()]

    image = np.zeros((720, 1280, 3), dtype=np.uint8)
    frames = [Frame(index, index / 10, image) for index in range(15)]
    output = tmp_path / "predictions.jsonl"
    def run(path, base_radius_m):
        count, _, _ = _components()
        run_frames(
            frames, Tracker(), count,
            SpatialMonitor(calibration, base_radius_m=base_radius_m, max_gap_s=.5),
            ProximityEventEvaluator(trigger="dynamic_zone", min_duration_s=0, max_gap_s=.5),
            output=path, width=1280, height=720,
            wall_start=datetime.datetime(2026, 8, 3, 13, tzinfo=datetime.UTC), metadata={},
        )

    run(output, 1.0)
    reference = tmp_path / "references.jsonl"
    rows = []
    for frame in frames:
        for vehicle_id, (vx, vy) in velocities.items():
            x, y = vehicle_position(vehicle_id, frame.timestamp_s)
            speed = math.hypot(vx, vy)
            dx, dy = vx / speed, vy / speed
            # Analytic ellipse: base radius 1m; forward extension speed * 1s.
            for worker_id, (wx, wy) in workers.items():
                forward = (wx - x) * dx + (wy - y) * dy
                lateral = -(wx - x) * dy + (wy - y) * dx
                inside = ((forward - speed / 2) / (1 + speed / 2)) ** 2 + lateral ** 2 <= 1
                rows.append({
                    "frame_index": frame.index, "worker_track_id": worker_id,
                    "vehicle_track_id": vehicle_id, "distance_m": math.hypot(wx - x, wy - y),
                    "vehicle_speed_m_s": speed, "vehicle_direction": [dx, dy],
                    "inside_dynamic_zone": inside,
                })
    reference.write_text("".join(json.dumps(row) + "\n" for row in rows))
    report = evaluate_files(reference, output)
    print("synthetic spatial benchmark:", json.dumps(report, sort_keys=True))
    # Twelve missing pairs during occlusion; six observed pairs lack motion.
    assert (report["reference_pairs"], report["matched_pairs"], report["missing_pairs"]) == (60, 48, 12)
    assert report["unmatched_predictions"] == 0
    assert report["distance_mae_m"] < .02
    assert report["speed_mae_m_s"] < .1
    assert report["direction_mean_error_deg"] < 5
    assert report["direction_missing"] == 6 and report["speed_missing"] == 6
    assert report["zone_unscored"] == 6
    assert report["zone_false_positive"] + report["zone_false_negative"] <= 3

    # Compare the existing adjustable base radius to the original 1m reference
    # boundary; this is a candidate bias, not a guaranteed uncertainty bound.
    expanded_output = tmp_path / "expanded.jsonl"
    run(expanded_output, 1.02)
    expanded = evaluate_files(reference, expanded_output)
    print("2cm expansion against 1m reference:", json.dumps(expanded, sort_keys=True))
    assert report["zone_false_negative"] == 1
    assert expanded["zone_false_negative"] == 0
    assert expanded["zone_false_positive"] == 0
