"""Development-only bounded walkway/recent vehicle-motion composition."""

from __future__ import annotations

import datetime
import math
import zoneinfo
from dataclasses import dataclass
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from shapely.geometry import Polygon

from warehouse_vpc.common.types import TrackedDetection
from warehouse_vpc.spatial import GroundPlaneCalibration, TrackMotionEstimator
from warehouse_vpc.vpd.schedule import is_schedule_active
from warehouse_vpc.zones.geometry import contains
from warehouse_vpc.zones.model import LocationProfile, OccupancyRule

Identifier = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class WalkwayTrafficConfig(BaseModel):
    """Observe a person outside a walkway with qualifying recent vehicle motion."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    rule_id: Identifier
    person_label: Identifier
    vehicle_label: Identifier
    observation_zone_id: Identifier
    walkway_zone_id: Identifier
    traffic_zone_id: Identifier
    schedule_id: Identifier
    minimum_vehicle_speed_m_s: float = Field(gt=0, allow_inf_nan=False)
    minimum_duration_s: float = Field(ge=0, allow_inf_nan=False)
    max_gap_s: float = Field(gt=0, allow_inf_nan=False)


@dataclass(frozen=True)
class WalkwayTrafficCandidate:
    """A visible person and recent estimated vehicle motion, not a finding."""

    rule_id: str
    person_track_id: int
    qualifying_vehicle_track_ids: tuple[int, ...]
    vehicle_speed_estimates_m_s: tuple[tuple[int, float], ...]
    motion_estimation_window_s: float
    observation_zone_id: str
    walkway_zone_id: str
    traffic_zone_id: str
    started_at_s: float
    triggered_at_s: float


@dataclass
class _Presence:
    started_at_s: float
    last_seen_s: float
    fired: bool = False


class WalkwayTrafficEvaluator:
    """Require recent estimated vehicle motion and bounded outside membership.

    Missing detections do not prove safety or clearance. A person gap may be
    bridged only up to max_gap_s while a vehicle's recent speed estimate
    remains above the threshold. The speed is a recent-window regression,
    not instantaneous velocity; a vehicle that has stopped can still qualify.
    an event fires only on a frame where the person is actually observed.
    Reset when the camera, tracker or calibration changes.
    """

    def __init__(
        self, config: WalkwayTrafficConfig, profile: LocationProfile,
        calibration: GroundPlaneCalibration,
    ) -> None:
        self._config = config
        self._calibration = calibration
        try:
            self._observation = profile.zone(config.observation_zone_id)
            self._walkway = profile.zone(config.walkway_zone_id)
            self._traffic = profile.zone(config.traffic_zone_id)
            self._schedule = profile.schedule(config.schedule_id)
        except KeyError as exc:
            raise ValueError("walkway rule references missing profile content") from exc
        if config.person_label == config.vehicle_label:
            raise ValueError("person and vehicle labels must be distinct")
        if (self._observation.occupancy_rule != self._walkway.occupancy_rule or
                self._walkway.occupancy_rule not in (OccupancyRule.CENTER, OccupancyRule.BOTTOM_CENTER)):
            raise ValueError("observation and walkway zones require the same point occupancy rule")
        outer, inner = Polygon(self._observation.polygon), Polygon(self._walkway.polygon)
        if not outer.covers(inner) or outer.difference(inner).area <= 0:
            raise ValueError("walkway must be within, and smaller than, the observation zone")
        try:
            self._tz = zoneinfo.ZoneInfo(self._schedule.timezone)
        except zoneinfo.ZoneInfoNotFoundError as exc:
            raise ValueError("invalid schedule timezone") from exc
        self._motion = TrackMotionEstimator(window_s=config.max_gap_s * 2, max_gap_s=config.max_gap_s)
        self.reset()

    def reset(self) -> None:
        self._motion.reset()
        self._people: dict[int, _Presence] = {}
        self._last_timestamp: float | None = None

    def evaluate(
        self, detections: list[TrackedDetection], timestamp_s: float, wall_time: datetime.datetime,
    ) -> list[WalkwayTrafficCandidate]:
        if not math.isfinite(timestamp_s) or timestamp_s < 0 or (
            self._last_timestamp is not None and timestamp_s <= self._last_timestamp
        ):
            raise ValueError("frame timestamps must be nonnegative and strictly increasing")
        if any(det.timestamp_s != timestamp_s for det in detections):
            raise ValueError("detection timestamps must match frame time")
        ids = [det.track_id for det in detections if det.track_id >= 0]
        if len(ids) != len(set(ids)):
            raise ValueError("tracked IDs must be unique per frame")
        # Validate all vehicle boxes before mutating motion history.
        vehicles = [(det, self._calibration.project_box(det.box)) for det in detections
                    if det.track_id >= 0 and det.label == self._config.vehicle_label]
        self._motion.forget_stale(timestamp_s)
        for det in detections:
            if det.track_id >= 0 and det.label != self._config.vehicle_label:
                self._motion.forget(det.track_id)
        moving: list[tuple[int, float]] = []
        for det, point in vehicles:
            if point is None:
                self._motion.forget(det.track_id)
                continue
            motion = self._motion.update(det.track_id, timestamp_s, point)
            if motion is not None and motion.speed_m_s >= self._config.minimum_vehicle_speed_m_s and contains(self._traffic, det.box):
                moving.append((det.track_id, motion.speed_m_s))
        self._last_timestamp = timestamp_s
        local = wall_time if wall_time.tzinfo is not None else wall_time.replace(tzinfo=datetime.UTC)
        if not moving or not is_schedule_active(self._schedule, local.astimezone(self._tz)):
            self._people.clear()
            return []

        present = {det.track_id for det in detections if det.track_id >= 0
                   and det.label == self._config.person_label and contains(self._observation, det.box)
                   and not contains(self._walkway, det.box)}
        # A visible person elsewhere explicitly ends their prior occurrence.
        for det in detections:
            if det.track_id >= 0 and det.track_id not in present:
                self._people.pop(det.track_id, None)
        for tid, state in tuple(self._people.items()):
            if timestamp_s - state.last_seen_s > self._config.max_gap_s:
                del self._people[tid]
        events = []
        for tid in sorted(present):
            state = self._people.setdefault(tid, _Presence(timestamp_s, timestamp_s))
            state.last_seen_s = timestamp_s
            if not state.fired and timestamp_s - state.started_at_s >= self._config.minimum_duration_s:
                events.append(WalkwayTrafficCandidate(
                    rule_id=self._config.rule_id, person_track_id=tid,
                    qualifying_vehicle_track_ids=tuple(sorted(track_id for track_id, _ in moving)),
                    vehicle_speed_estimates_m_s=tuple(sorted(moving)),
                    motion_estimation_window_s=self._motion.window_s,
                    observation_zone_id=self._config.observation_zone_id,
                    walkway_zone_id=self._config.walkway_zone_id,
                    traffic_zone_id=self._config.traffic_zone_id,
                    started_at_s=state.started_at_s, triggered_at_s=timestamp_s,
                ))
                state.fired = True
        return events
