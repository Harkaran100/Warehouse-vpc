"""Generate development-only spatial observations from one recorded video."""
from __future__ import annotations

import argparse
import json
from collections.abc import Callable, Iterable
from dataclasses import asdict
from pathlib import Path
from typing import Protocol

from warehouse_vpc.common.types import Frame, TrackedDetection
from warehouse_vpc.proximity_events import DevelopmentProximityEvent, ProximityEventEvaluator
from warehouse_vpc.spatial import GroundPlaneCalibration
from warehouse_vpc.spatial_monitor import ProximityObservation, SpatialMonitor


class Tracker(Protocol):
    def reset(self) -> None: ...
    def detect(self, frame: Frame) -> list[TrackedDetection]: ...


def run_frames(
    frames: Iterable[Frame], tracker: Tracker, monitor: SpatialMonitor,
    output: Path, *, width: int, height: int, metadata: dict[str, object],
    event_evaluator: ProximityEventEvaluator | None = None,
    on_frame: Callable[[Frame, list[TrackedDetection], list[ProximityObservation],
                        list[DevelopmentProximityEvent]], None] | None = None,
) -> tuple[int, int]:
    """Process one session into new JSONL; existing output is never overwritten."""
    count = observations_count = 0
    tracker.reset()
    monitor.reset()
    if event_evaluator is not None:
        event_evaluator.reset()
    try:
        with output.open("x", encoding="utf-8") as stream:
            stream.write(json.dumps({"type": "metadata", **metadata}, allow_nan=False) + "\n")
            for frame in frames:
                if (frame.width, frame.height) != (width, height):
                    raise ValueError(
                        f"frame size {frame.width}x{frame.height} does not match "
                        f"calibration {width}x{height}"
                    )
                detections = tracker.detect(frame)
                observations = monitor.observe(detections, frame.timestamp_s)
                events = (event_evaluator.evaluate(observations, frame.timestamp_s)
                          if event_evaluator is not None else [])
                record = {
                    "type": "frame", "frame_index": frame.index,
                    "timestamp_s": frame.timestamp_s,
                    "observations": [asdict(item) for item in observations],
                }
                if event_evaluator is not None:
                    record["development_proximity_events"] = [
                        asdict(event)
                        for event in events
                    ]
                stream.write(json.dumps(record, allow_nan=False) + "\n")
                if on_frame is not None:
                    on_frame(frame, detections, observations, events)
                count += 1
                observations_count += len(observations)
    finally:
        tracker.reset()
        monitor.reset()
        if event_evaluator is not None:
            event_evaluator.reset()
    return count, observations_count


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--video", type=Path, required=True)
    parser.add_argument("--weights", type=Path, required=True)
    parser.add_argument("--calibration", type=Path, required=True, help="measured calibration JSON")
    parser.add_argument("--output", type=Path, required=True, help="new JSONL file")
    parser.add_argument("--annotated-video", type=Path, help="optional new annotated MP4")
    parser.add_argument("--device", default="mps")
    parser.add_argument("--confidence", type=float, default=0.35)
    parser.add_argument("--worker-label", default="person")
    parser.add_argument("--vehicle-label", default="forklift")
    parser.add_argument("--base-radius-m", type=float, default=1.0)
    parser.add_argument("--lookahead-s", type=float, default=1.0)
    parser.add_argument("--max-extension-m", type=float, default=3.0)
    parser.add_argument("--max-gap-s", type=float, default=0.5)
    trigger = parser.add_mutually_exclusive_group()
    trigger.add_argument("--event-threshold-m", type=float, default=None,
                         help="enable development proximity events at this distance")
    trigger.add_argument("--event-dynamic-zone", action="store_true",
                         help="enable development events for dynamic-zone membership")
    parser.add_argument("--event-duration-s", type=float, default=0.5)
    parser.add_argument("--event-max-gap-s", type=float, default=0.5)
    args = parser.parse_args()
    if args.annotated_video is not None and args.annotated_video.resolve() == args.output.resolve():
        raise ValueError("annotated video and JSONL output must be different files")

    with args.calibration.open(encoding="utf-8") as stream:
        config = json.load(stream)
    width, height = config["frame_width"], config["frame_height"]
    if type(width) is not int or type(height) is not int or min(width, height) <= 0:
        raise ValueError("calibration frame_width and frame_height must be positive integers")
    calibration = GroundPlaneCalibration(
        tuple(tuple(p) for p in config["image_points"]),
        tuple(tuple(p) for p in config["world_points_m"]),
    )
    monitor = SpatialMonitor(
        calibration, worker_label=args.worker_label, vehicle_label=args.vehicle_label,
        base_radius_m=args.base_radius_m, lookahead_s=args.lookahead_s,
        max_extension_m=args.max_extension_m, max_gap_s=args.max_gap_s,
    )
    events = None
    if args.event_threshold_m is not None or args.event_dynamic_zone:
        events = ProximityEventEvaluator(
            threshold_m=args.event_threshold_m, min_duration_s=args.event_duration_s,
            max_gap_s=args.event_max_gap_s,
            trigger="dynamic_zone" if args.event_dynamic_zone else "distance",
        )
    # Keep model imports out of the testable, dependency-light processing function.
    from warehouse_vpc.inference.yolo_tracker import YoloTracker
    from warehouse_vpc.ingestion import FileFrameSource

    tracker = YoloTracker(
        str(args.weights), device=args.device, confidence_floor=args.confidence,
        class_filter=[args.worker_label, args.vehicle_label],
    )
    tracker.load()
    metadata = {
        "schema_version": 1, "video": str(args.video), "weights": str(args.weights),
        "calibration": config, "worker_label": args.worker_label,
        "vehicle_label": args.vehicle_label, "base_radius_m": args.base_radius_m,
        "lookahead_s": args.lookahead_s, "max_extension_m": args.max_extension_m,
        "max_gap_s": args.max_gap_s, "device": args.device, "confidence": args.confidence,
        "purpose": "development observations; not operational safety alerts",
    }
    if events is not None:
        metadata["development_proximity_event_config"] = {
            "trigger": events.trigger,
            "threshold_m": args.event_threshold_m, "duration_s": args.event_duration_s,
            "max_gap_s": args.event_max_gap_s,
        }
    source = FileFrameSource(str(args.video))
    with source:
        writer = None
        if args.annotated_video is not None:
            from warehouse_vpc.spatial_video_overlay import AnnotatedVideoWriter

            writer = AnnotatedVideoWriter(
                args.annotated_video, width=width, height=height, fps=source.effective_fps,
            )
        try:
            def write_frame(
                frame: Frame, detections: list[TrackedDetection],
                observations: list[ProximityObservation],
                frame_events: list[DevelopmentProximityEvent],
            ) -> None:
                from warehouse_vpc.spatial_video_overlay import annotate_frame

                if writer is not None:
                    writer.write(annotate_frame(frame, detections, observations, frame_events, monitor))

            frames, observations = run_frames(
                source.frames(), tracker, monitor, args.output,
                width=width, height=height, metadata=metadata, event_evaluator=events,
                on_frame=write_frame if writer is not None else None,
            )
        finally:
            if writer is not None:
                writer.close()
    print(f"Processed {frames} frames and wrote {observations} observations to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
