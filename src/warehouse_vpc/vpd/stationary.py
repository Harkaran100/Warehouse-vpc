"""Development helper for stationary-duration observations on a ground plane.

Input positions must already be projected into metres by a valid calibration,
such as :class:`warehouse_vpc.spatial.GroundPlaneCalibration`. This module is
standalone and is not wired to the runtime or operational alerts.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, Field

from warehouse_vpc.spatial import Point2D, ground_distance_m


class StationaryConfig(BaseModel):
    """Thresholds for a displacement-from-anchor stationary approximation.

    A track remains within ``max_displacement_m`` of its initial position for
    ``minimum_duration_s``. Larger displacement starts a new interval at the
    current point. ``max_gap_s`` limits the time allowed between observations;
    observations inside this tolerance bridge unobserved time, so the result
    is an estimate rather than proof of continuous visibility.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    max_displacement_m: float = Field(ge=0, allow_inf_nan=False)
    minimum_duration_s: float = Field(ge=0, allow_inf_nan=False)
    max_gap_s: float = Field(gt=0, allow_inf_nan=False)


@dataclass(frozen=True)
class StationaryEvent:
    """One estimated stationary interval for an individual track."""

    track_id: int
    anchor_m: Point2D
    position_m: Point2D
    started_at_s: float
    triggered_at_s: float


@dataclass
class _StationaryState:
    anchor_m: Point2D
    started_at_s: float
    last_seen_s: float
    fired: bool = False


class StationaryEvaluator:
    """Track independent stationary intervals for one camera/tracker session.

    Pass one mapping per frame, from track IDs to calibrated ground points.
    Passing ``None`` for a track explicitly marks its projection unobservable
    and clears its interval immediately. Missing tracks expire after the gap
    limit. Call :meth:`reset` whenever the tracker or calibration changes.
    One event is emitted per qualifying interval, until movement or reset.
    """

    def __init__(self, config: StationaryConfig) -> None:
        self._config = config
        self.reset()

    def reset(self) -> None:
        """Discard every interval and the previous session timestamp."""
        self._tracks: dict[int, _StationaryState] = {}
        self._last_frame_s: float | None = None

    def evaluate(
        self, positions_m: Mapping[int, Point2D | None], timestamp_s: float,
    ) -> list[StationaryEvent]:
        """Process a frame in strictly increasing, nonnegative source time."""
        if not math.isfinite(timestamp_s) or timestamp_s < 0:
            raise ValueError("timestamp must be finite and nonnegative")
        if self._last_frame_s is not None and timestamp_s <= self._last_frame_s:
            raise ValueError("frame timestamps must increase")
        # Validate every input before changing any state.
        for track_id, point in positions_m.items():
            if not isinstance(track_id, int) or isinstance(track_id, bool) or track_id < 0:
                raise ValueError("track IDs must be nonnegative integers")
            if point is not None and (
                len(point) != 2 or not all(math.isfinite(value) for value in point)
            ):
                raise ValueError("ground positions must contain two finite coordinates")
        self._last_frame_s = timestamp_s

        for track_id, state in tuple(self._tracks.items()):
            if timestamp_s - state.last_seen_s > self._config.max_gap_s:
                del self._tracks[track_id]

        events: list[StationaryEvent] = []
        for track_id in sorted(positions_m):
            point = positions_m[track_id]
            if point is None:
                self._tracks.pop(track_id, None)
                continue
            state = self._tracks.get(track_id)
            if state is None or (
                ground_distance_m(state.anchor_m, point) > self._config.max_displacement_m
            ):
                state = _StationaryState(point, timestamp_s, timestamp_s)
                self._tracks[track_id] = state
            else:
                state.last_seen_s = timestamp_s
            if not state.fired and (
                timestamp_s - state.started_at_s >= self._config.minimum_duration_s
            ):
                events.append(StationaryEvent(
                    track_id=track_id,
                    anchor_m=state.anchor_m,
                    position_m=point,
                    started_at_s=state.started_at_s,
                    triggered_at_s=timestamp_s,
                ))
                state.fired = True
        return events
