"""Development evaluator for a tracked-object count threshold in one zone.

This standalone evaluator consumes already tracked, timestamped detections. It
does not perform inference, persist evidence, or activate an operational alert.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import math
import zoneinfo
from dataclasses import dataclass
from typing import Annotated

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    StringConstraints,
    model_serializer,
    model_validator,
)

from warehouse_vpc.common.types import TrackedDetection
from warehouse_vpc.vpd.schedule import is_schedule_active
from warehouse_vpc.zones.geometry import contains
from warehouse_vpc.zones.model import LocationProfile

_Identifier = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class ZoneCountConfig(BaseModel):
    """Count unique tracked objects of one class in a profile zone.

    A continuous observed count >= ``minimum_count`` must last at least
    ``minimum_duration_s`` before emitting. Once emitted, an optional lower
    ``release_count`` keeps the occurrence active until the count falls below
    that value. Before emission, any count below ``minimum_count`` resets the
    timer. An inactive schedule or excessive observation gap always resets it.
    The gap bound prevents sparse observations from claiming uninterrupted
    presence. A zero duration permits an event on the first qualifying frame.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    rule_id: _Identifier
    version: int = Field(default=1, ge=1)
    category: _Identifier
    zone_id: _Identifier
    schedule_id: _Identifier
    minimum_count: int = Field(ge=1, strict=True)
    release_count: int | None = Field(default=None, ge=1, strict=True)
    minimum_duration_s: float = Field(ge=0, allow_inf_nan=False)
    max_observation_gap_s: float = Field(gt=0, allow_inf_nan=False)

    @model_validator(mode="after")
    def validate_release_count(self) -> ZoneCountConfig:
        if self.release_count is not None and self.release_count >= self.minimum_count:
            raise ValueError("release_count must be lower than minimum_count")
        return self

    @model_serializer(mode="wrap")
    def serialize(self, handler: SerializerFunctionWrapHandler) -> dict[str, object]:
        data = handler(self)
        if self.release_count is None:
            data.pop("release_count", None)
        return data

    @property
    def content_hash(self) -> str:
        canonical = json.dumps(
            self.model_dump(mode="json"), ensure_ascii=False,
            separators=(",", ":"), sort_keys=True,
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class ZoneCountEvent:
    """One count-threshold occurrence, emitted once per continuous interval."""

    rule_id: str
    rule_version: int
    rule_hash: str
    location_profile_id: str
    location_profile_version: int
    location_profile_hash: str
    zone_id: str
    category: str
    minimum_count: int
    observed_count: int
    track_ids: tuple[int, ...]
    started_at_s: float
    triggered_at_s: float


class ZoneCountEvaluator:
    """Maintain one count-rule state for one stream; not thread-safe.

    Each active track counts once even if duplicate detections are supplied.
    Anonymous detections (track ID -1) are ignored. Object identity may change
    within an occurrence: the rule concerns occupancy, not continuous presence
    of the same individuals. Reset on stream reconnection or tracker reset.
    """

    def __init__(
        self,
        config: ZoneCountConfig,
        profile: LocationProfile,
        enabled_labels: list[str] | None = None,
    ) -> None:
        try:
            self._zone = profile.zone(config.zone_id)
        except KeyError as exc:
            raise ValueError(f"Unknown count rule zone: {config.zone_id}") from exc
        try:
            self._schedule = profile.schedule(config.schedule_id)
        except KeyError as exc:
            raise ValueError(f"Unknown count rule schedule: {config.schedule_id}") from exc
        try:
            self._timezone = zoneinfo.ZoneInfo(self._schedule.timezone)
        except zoneinfo.ZoneInfoNotFoundError as exc:
            raise ValueError(f"Invalid schedule timezone: {self._schedule.timezone}") from exc
        if enabled_labels is not None and config.category not in enabled_labels:
            raise ValueError(f"Count category {config.category!r} is not an enabled label")
        self._config = config
        self._profile = profile
        self.reset()

    def reset(self) -> None:
        """Discard the current occurrence and the previous stream timestamp."""
        self._started_at_s: float | None = None
        self._last_frame_s: float | None = None
        self._fired = False

    def evaluate(
        self,
        detections: list[TrackedDetection],
        frame_timestamp_s: float,
        wall_time: datetime.datetime,
    ) -> list[ZoneCountEvent]:
        """Evaluate one frame in timestamp order and return zero or one event."""
        if not math.isfinite(frame_timestamp_s) or frame_timestamp_s < 0:
            raise ValueError("frame timestamp must be finite and nonnegative")
        if self._last_frame_s is not None and frame_timestamp_s < self._last_frame_s:
            raise ValueError("frame timestamps must not move backwards")
        if (
            self._last_frame_s is not None
            and frame_timestamp_s - self._last_frame_s > self._config.max_observation_gap_s
        ):
            self._started_at_s = None
            self._fired = False
        self._last_frame_s = frame_timestamp_s

        if wall_time.tzinfo is None:
            wall_time = wall_time.replace(tzinfo=datetime.UTC)
        local_time = wall_time.astimezone(self._timezone)
        track_ids = tuple(sorted({
            detection.track_id for detection in detections
            if detection.track_id != -1
            and detection.label == self._config.category
            and contains(self._zone, detection.box)
        }))
        threshold = (self._config.release_count or self._config.minimum_count) if self._fired else (
            self._config.minimum_count
        )
        if not is_schedule_active(self._schedule, local_time) or len(track_ids) < threshold:
            self._started_at_s = None
            self._fired = False
            return []
        if self._started_at_s is None:
            self._started_at_s = frame_timestamp_s
        if self._fired or (
            frame_timestamp_s - self._started_at_s < self._config.minimum_duration_s
        ):
            return []
        self._fired = True
        return [ZoneCountEvent(
            rule_id=self._config.rule_id,
            rule_version=self._config.version,
            rule_hash=self._config.content_hash,
            location_profile_id=self._profile.location_profile_id,
            location_profile_version=self._profile.version,
            location_profile_hash=self._profile.content_hash,
            zone_id=self._config.zone_id,
            category=self._config.category,
            minimum_count=self._config.minimum_count,
            observed_count=len(track_ids),
            track_ids=track_ids,
            started_at_s=self._started_at_s,
            triggered_at_s=frame_timestamp_s,
        )]
