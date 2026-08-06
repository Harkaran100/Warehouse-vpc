"""L1-05 smoke test: verify YOLO11s runs on MPS and detects objects.

Runs the base YOLO11s detector against the sample clip, samples the first
100 frames, and reports the device used and what was detected. This proves
the Layer 1 environment works end-to-end before any real pipeline is built.
"""

import os
import sys
from collections import Counter
from pathlib import Path

import torch
from ultralytics import YOLO

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_CLIP = ROOT / "data/clips/sample.mp4"
WEIGHTS_PATH = ROOT / "data/models/yolo11s.pt"
WEIGHTS_NAME = "yolo11s.pt"
MAX_FRAMES = 100


def _ensure_weights() -> None:
    """Download weights into data/models/ if not already present."""
    if not os.path.exists(WEIGHTS_PATH):
        print(f"Weights not found at {WEIGHTS_PATH}, downloading...")
        os.makedirs(os.path.dirname(WEIGHTS_PATH), exist_ok=True)
        YOLO(WEIGHTS_NAME)  # downloads to cwd as yolo11s.pt
        os.rename(WEIGHTS_NAME, WEIGHTS_PATH)


def main() -> int:
    if not torch.backends.mps.is_available():
        print("ERROR: MPS is unavailable; Layer 1 GPU verification failed.")
        return 1

    device = "mps"
    print(f"Torch {torch.__version__} | device: {device}")

    _ensure_weights()
    model = YOLO(WEIGHTS_PATH)
    results = model.predict(
        source=SAMPLE_CLIP,
        device=device,
        stream=True,
        verbose=False,
    )

    frames = 0
    class_counts: Counter[str] = Counter()
    for r in results:
        frames += 1
        for c in r.boxes.cls:
            class_counts[model.names[int(c)]] += 1
        if frames >= MAX_FRAMES:
            break

    print(f"Processed {frames} frames")
    print(f"Person detections: {class_counts.get('person', 0)}")
    if class_counts:
        top = ", ".join(f"{name}={n}" for name, n in class_counts.most_common(5))
        print(f"Top classes: {top}")
    else:
        print("No detections found.")

    return 0


if __name__ == "__main__":
    sys.exit(main())
