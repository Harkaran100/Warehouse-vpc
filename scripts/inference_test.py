"""L3-05: run ingestion -> inference over the sample clip and report."""
import sys
import time
from collections import Counter
from pathlib import Path

from warehouse_vpc.common.config import (
    load_detector_config,
    load_ingestion_config,
)
from warehouse_vpc.inference import YoloDetector
from warehouse_vpc.ingestion import FileFrameSource

ROOT = Path(__file__).resolve().parents[1]
CAMERA_CONFIG = ROOT / "config/cameras/sample.json"
DETECTOR_CONFIG = ROOT / "config/detector.json"


def main() -> int:
    cam = load_ingestion_config(CAMERA_CONFIG)
    det_cfg = load_detector_config(DETECTOR_CONFIG)
    print(f"Source: {cam.location} @ {cam.target_fps} fps")
    print(f"Detector: {det_cfg.weights_path} on {det_cfg.device} "
          f"(floor {det_cfg.confidence_floor}, filter {det_cfg.class_filter})")

    detector = YoloDetector(
        weights_path=det_cfg.weights_path,
        device=det_cfg.device,
        confidence_floor=det_cfg.confidence_floor,
        class_filter=det_cfg.class_filter,
    )
    detector.load()

    source = FileFrameSource(cam.location, target_fps=cam.target_fps)
    frames = 0
    total = 0
    per_class: Counter[str] = Counter()
    min_conf = 1.0
    start = time.monotonic()

    with source:
        for frame in source.frames():
            dets = detector.detect(frame)
            frames += 1
            total += len(dets)
            for d in dets:
                per_class[d.label] += 1
                min_conf = min(min_conf, d.confidence)

    wall = time.monotonic() - start
    print(f"Frames: {frames} | detections: {total} | "
          f"{frames / wall:.1f} fps inference")
    if per_class:
        top = ", ".join(f"{k}={v}" for k, v in per_class.most_common())
        print(f"Per-class: {top}")
        print(f"Lowest confidence kept: {min_conf:.3f} "
              f"(floor {det_cfg.confidence_floor})")
    else:
        print("No detections.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
