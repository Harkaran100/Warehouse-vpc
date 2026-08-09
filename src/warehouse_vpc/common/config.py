"""Typed configuration models loaded from JSON under config/."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class IngestionConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_type: Literal["file", "rtsp"]
    location: str = Field(min_length=1)  # file path or RTSP URL
    target_fps: float | None = Field(default=5.0, gt=0.0, allow_inf_nan=False)
    reconnect_attempts: int = Field(default=5, ge=0)
    reconnect_delay_s: float = Field(default=2.0, ge=0.0, allow_inf_nan=False)


def load_ingestion_config(path: str | Path) -> IngestionConfig:
    data = json.loads(Path(path).read_text())
    return IngestionConfig(**data)


class DetectorConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    weights_path: str = Field(default="data/models/yolo11s.pt", min_length=1)
    device: Literal["mps", "cpu", "cuda"] = "mps"
    confidence_floor: float = Field(default=0.25, ge=0.0, le=1.0, allow_inf_nan=False)
    class_filter: list[str] | None = None  # keep only these labels; None = all

    @field_validator("class_filter")
    @classmethod
    def _validate_class_filter(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        labels = [label.strip() for label in value]
        if not labels or any(not label for label in labels):
            raise ValueError("class_filter must contain at least one non-blank label")
        if len(labels) != len(set(labels)):
            raise ValueError("class_filter must not contain duplicate labels")
        return labels


def load_detector_config(path: str | Path) -> DetectorConfig:
    data = json.loads(Path(path).read_text())
    return DetectorConfig(**data)
