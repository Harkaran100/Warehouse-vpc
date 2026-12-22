"""Compare recorded spatial observations against supplied measurements.

Reference measurements are caller-provided; this module does not certify their
quality, infer missing labels, or measure performance outside the supplied set.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Self, TypeVar

from pydantic import BaseModel, ConfigDict, Field, model_validator


class SpatialReference(BaseModel):
    """Ground-truth pair measurements for one frame, in metres and seconds."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    frame_index: int = Field(ge=0, strict=True)
    worker_track_id: int = Field(ge=0, strict=True)
    vehicle_track_id: int = Field(ge=0, strict=True)
    distance_m: float = Field(ge=0, allow_inf_nan=False)
    vehicle_speed_m_s: float = Field(ge=0, allow_inf_nan=False)
    vehicle_direction: tuple[float, float] | None = None
    inside_dynamic_zone: bool | None = Field(default=None, strict=True)

    @model_validator(mode="after")
    def validate_values(self) -> Self:
        if self.worker_track_id == self.vehicle_track_id:
            raise ValueError("worker and vehicle tracks must differ")
        if self.vehicle_direction is not None:
            x, y = self.vehicle_direction
            if not math.isfinite(x) or not math.isfinite(y) or math.hypot(x, y) < 1e-9:
                raise ValueError("direction must be a finite nonzero vector")
            if self.vehicle_speed_m_s == 0:
                raise ValueError("stationary reference must not specify a direction")
        return self


class SpatialPrediction(BaseModel):
    """A recorded observation; motion and zone can be unobservable."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    frame_index: int = Field(ge=0, strict=True)
    worker_track_id: int = Field(ge=0, strict=True)
    vehicle_track_id: int = Field(ge=0, strict=True)
    distance_m: float = Field(ge=0, allow_inf_nan=False)
    vehicle_speed_m_s: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    vehicle_direction: tuple[float, float] | None = None
    inside_dynamic_zone: bool | None = Field(default=None, strict=True)

    @model_validator(mode="after")
    def validate_values(self) -> Self:
        if self.worker_track_id == self.vehicle_track_id:
            raise ValueError("worker and vehicle tracks must differ")
        if self.vehicle_direction is not None:
            x, y = self.vehicle_direction
            if (not math.isfinite(x) or not math.isfinite(y) or math.hypot(x, y) < 1e-9
                    or self.vehicle_speed_m_s is None or self.vehicle_speed_m_s == 0):
                raise ValueError("direction requires a finite nonzero vector and positive speed")
        return self


@dataclass(frozen=True)
class SpatialEvaluation:
    reference_pairs: int
    matched_pairs: int
    missing_pairs: int
    unmatched_predictions: int
    distance_mae_m: float | None
    speed_mae_m_s: float | None
    speed_missing: int
    direction_mean_error_deg: float | None
    direction_missing: int
    zone_true_positive: int
    zone_false_positive: int
    zone_true_negative: int
    zone_false_negative: int
    zone_unscored: int


_Record = TypeVar("_Record", SpatialReference, SpatialPrediction)


def evaluate_spatial(
    references: list[SpatialReference], predictions: list[SpatialPrediction],
) -> SpatialEvaluation:
    """Score matching frame/track pairs; missing predictions count as missing."""
    def index(values: list[_Record]) -> dict[tuple[int, int, int], _Record]:
        result: dict[tuple[int, int, int], _Record] = {}
        for item in values:
            key = (item.frame_index, item.worker_track_id, item.vehicle_track_id)
            if key in result:
                raise ValueError(f"duplicate spatial pair: {key}")
            result[key] = item
        return result

    truth = index(references)
    actual = index(list(predictions))
    distance_errors: list[float] = []
    speed_errors: list[float] = []
    direction_errors: list[float] = []
    speed_missing = direction_missing = tp = fp = tn = fn = zone_unscored = 0
    for key, reference in truth.items():
        prediction = actual.get(key)
        if prediction is None:
            continue
        distance_errors.append(abs(reference.distance_m - prediction.distance_m))
        if prediction.vehicle_speed_m_s is None:
            speed_missing += 1
        else:
            speed_errors.append(abs(reference.vehicle_speed_m_s - prediction.vehicle_speed_m_s))
        if reference.vehicle_direction is not None:
            if prediction.vehicle_direction is None:
                direction_missing += 1
            else:
                rx, ry = reference.vehicle_direction
                px, py = prediction.vehicle_direction
                cosine = (rx * px + ry * py) / (math.hypot(rx, ry) * math.hypot(px, py))
                direction_errors.append(math.degrees(math.acos(max(-1.0, min(1.0, cosine)))))
        expected, predicted = reference.inside_dynamic_zone, prediction.inside_dynamic_zone
        if expected is None or predicted is None:
            zone_unscored += 1
        elif expected and predicted:
            tp += 1
        elif not expected and predicted:
            fp += 1
        elif expected and not predicted:
            fn += 1
        else:
            tn += 1
    def mean(values: list[float]) -> float | None:
        return sum(values) / len(values) if values else None
    return SpatialEvaluation(
        reference_pairs=len(truth), matched_pairs=len(distance_errors),
        missing_pairs=len(truth) - len(distance_errors),
        unmatched_predictions=len(actual.keys() - truth.keys()),
        distance_mae_m=mean(distance_errors), speed_mae_m_s=mean(speed_errors), speed_missing=speed_missing,
        direction_mean_error_deg=mean(direction_errors), direction_missing=direction_missing,
        zone_true_positive=tp, zone_false_positive=fp, zone_true_negative=tn,
        zone_false_negative=fn, zone_unscored=zone_unscored,
    )
