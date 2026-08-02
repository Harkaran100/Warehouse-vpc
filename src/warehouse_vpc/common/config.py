"""Typed configuration models loaded from JSON under config/."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel


class IngestionConfig(BaseModel):
    source_type: Literal["file", "rtsp"]
    location: str             # file path or RTSP url
    target_fps: float | None = 5.0
    reconnect_attempts: int = 5
    reconnect_delay_s: float = 2.0


def load_ingestion_config(path: str | Path) -> IngestionConfig:
    data = json.loads(Path(path).read_text())
    return IngestionConfig(**data)


class DetectorConfig(BaseModel):
    weights_path: str = "data/models/yolo11s.pt"
    device: Literal["mps", "cpu", "cuda"] = "mps"
    confidence_floor: float = 0.25         # drop detections below this
    class_filter: list[str] | None = None  # keep only these labels; None = all


def load_detector_config(path: str | Path) -> DetectorConfig:
    data = json.loads(Path(path).read_text())
    return DetectorConfig(**data)
