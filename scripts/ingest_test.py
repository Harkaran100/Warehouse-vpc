"""L2-06: read the sample clip through the ingestion layer and report."""
import sys
import time
from pathlib import Path

from warehouse_vpc.common.config import load_ingestion_config
from warehouse_vpc.ingestion import FileFrameSource

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config/cameras/sample.json"


def main() -> int:
    cfg = load_ingestion_config(CONFIG)
    print(f"Source: {cfg.location} | target_fps: {cfg.target_fps}")

    source = FileFrameSource(cfg.location, target_fps=cfg.target_fps)
    count = 0
    first_ts = None
    last_ts = 0.0
    start = time.monotonic()

    with source:
        for frame in source.frames():
            if first_ts is None:
                first_ts = frame.timestamp_s
                print(f"First frame: {frame.width}x{frame.height}")
            last_ts = frame.timestamp_s
            count += 1

    wall = time.monotonic() - start
    print(f"Emitted {count} frames | health: {source.health().value}")
    print(f"Video time covered: {last_ts:.2f}s | wall time: {wall:.2f}s")
    if count == 0:
        print("ERROR: no frames emitted.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
