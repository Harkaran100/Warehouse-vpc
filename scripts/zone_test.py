"""L4-05: overlay zones + detections on one frame and report membership."""
import argparse
import sys
from pathlib import Path

import cv2

from warehouse_vpc.common.config import (
    load_detector_config,
    load_ingestion_config,
)
from warehouse_vpc.inference.yolo_detector import YoloDetector
from warehouse_vpc.ingestion.file_source import FileFrameSource
from warehouse_vpc.zones import contains, load_location_profile

ROOT = Path(__file__).resolve().parents[1]
CAMERA_CONFIG = ROOT / "config/cameras/sample.json"
DETECTOR_CONFIG = ROOT / "config/detector.json"
PROFILE_CONFIG = ROOT / "config/cameras/sample_profile.json"
OUT = ROOT / "data/events/zone_overlay.jpg"
TARGET_FRAME = 40  # sample a frame likely to contain activity


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        default=str(OUT),
        help="overlay destination (default: data/events/zone_overlay.jpg)",
    )
    args = parser.parse_args(argv)
    output = Path(args.output)
    cam = load_ingestion_config(CAMERA_CONFIG)
    if cam.source_type != "file":
        raise RuntimeError(
            f"zone_test only supports file sources, got: {cam.source_type}"
        )
    det_cfg = load_detector_config(DETECTOR_CONFIG)
    profile = load_location_profile(PROFILE_CONFIG)

    detector = YoloDetector(
        weights_path=det_cfg.weights_path,
        device=det_cfg.device,
        confidence_floor=det_cfg.confidence_floor,
        class_filter=det_cfg.class_filter,
    )
    detector.load()

    source = FileFrameSource(cam.location, target_fps=cam.target_fps)
    chosen = None
    dets = []
    with source:
        for frame in source.frames():
            if frame.index == TARGET_FRAME:
                chosen = frame
                dets = detector.detect(frame)
                break

    if chosen is None:
        print("Target frame not reached.")
        return 1

    h, w = chosen.image.shape[:2]
    if w != profile.frame_width or h != profile.frame_height:
        print(
            f"ERROR: Frame size {w}×{h} does not match zone profile "
            f"{profile.frame_width}×{profile.frame_height} — "
            f"redraw zones for this camera's actual output resolution",
            file=sys.stderr,
        )
        return 1

    img = chosen.image.copy()

    # Draw zones (orange).
    for z in profile.zones:
        pts = [(int(x), int(y)) for x, y in z.polygon]
        for i in range(len(pts)):
            cv2.line(img, pts[i], pts[(i + 1) % len(pts)], (0, 165, 255), 3)
        cv2.putText(img, z.name, pts[0], cv2.FONT_HERSHEY_SIMPLEX,
                    0.9, (0, 165, 255), 2)

    # Draw detections: red if inside any zone, green if outside.
    membership: dict[str, int] = {z.zone_id: 0 for z in profile.zones}
    for d in dets:
        inside_zones = [z for z in profile.zones if contains(z, d.box)]
        color = (0, 0, 255) if inside_zones else (0, 255, 0)
        cv2.rectangle(img,
                      (int(d.box.x1), int(d.box.y1)),
                      (int(d.box.x2), int(d.box.y2)),
                      color, 2)
        label = f"{d.label} {d.confidence:.2f}"
        cv2.putText(img, label, (int(d.box.x1), int(d.box.y1) - 6),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.55, color, 1)
        for z in inside_zones:
            membership[z.zone_id] += 1

    output.parent.mkdir(parents=True, exist_ok=True)
    if not cv2.imwrite(str(output), img):
        print(f"ERROR: failed to write {output}", file=sys.stderr)
        return 1
    print(f"Frame {TARGET_FRAME}: {len(dets)} detection(s)")
    for zid, n in membership.items():
        print(f"  zone '{zid}': {n} detection(s) inside")
    print(f"Overlay saved → {output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
