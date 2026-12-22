"""Offline, development-only proximity events from spatial observations.

This evaluator has no alerting or operational side effects. It assumes track
IDs remain associated with the same entities during one observation session.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

from warehouse_vpc.spatial_monitor import ProximityObservation


@dataclass(frozen=True)
class DevelopmentProximityEvent:
    worker_track_id: int
    vehicle_track_id: int
    start_timestamp_s: float
    timestamp_s: float
    elapsed_s: float
    minimum_distance_m: float
    threshold_m: float | None
    trigger: Literal["distance", "dynamic_zone"] = "distance"


@dataclass
class _Occurrence:
    start_s: float
    last_seen_s: float
    minimum_distance_m: float
    emitted: bool = False


class ProximityEventEvaluator:
    """Emit once per pair occurrence for distance or dynamic-zone membership.

    Call once per frame, including frames without observations, in timestamp
    order. A confirmed negative observation immediately ends an
    occurrence. Missing observations may bridge at most max_gap_s between
    consecutive positive samples; the elapsed interval includes these gaps.
    An event can fire only on a positive sample, never on a missing frame.
    max_gap_s must exceed the interval between consecutive processed frames.
    Reset both the tracker and this evaluator at each session boundary.
    """

    def __init__(
        self, *, min_duration_s: float, max_gap_s: float, threshold_m: float | None = None,
        trigger: Literal["distance", "dynamic_zone"] = "distance",
    ) -> None:
        if trigger not in ("distance", "dynamic_zone"):
            raise ValueError("trigger must be distance or dynamic_zone")
        if trigger == "distance" and threshold_m is None:
            raise ValueError("distance trigger requires a threshold")
        if trigger == "dynamic_zone" and threshold_m is not None:
            raise ValueError("dynamic_zone trigger must not specify a distance threshold")
        values = (min_duration_s, max_gap_s) if threshold_m is None else (
            min_duration_s, max_gap_s, threshold_m,
        )
        if not all(math.isfinite(v) for v in values):
            raise ValueError("event parameters must be finite")
        if (threshold_m is not None and threshold_m <= 0) or min_duration_s < 0 or max_gap_s <= 0:
            raise ValueError("threshold and gap must be positive; duration must be non-negative")
        self.threshold_m = threshold_m
        self.trigger = trigger
        self.min_duration_s = min_duration_s
        self.max_gap_s = max_gap_s
        self._last_timestamp: float | None = None
        self._occurrences: dict[tuple[int, int], _Occurrence] = {}

    def reset(self) -> None:
        self._last_timestamp = None
        self._occurrences.clear()

    def evaluate(
        self, observations: list[ProximityObservation], timestamp_s: float,
    ) -> list[DevelopmentProximityEvent]:
        if not math.isfinite(timestamp_s) or (
            self._last_timestamp is not None and timestamp_s <= self._last_timestamp
        ):
            raise ValueError("frame timestamps must be finite and strictly increasing")
        pairs: set[tuple[int, int]] = set()
        for observation in observations:
            pair = (observation.worker_track_id, observation.vehicle_track_id)
            if (observation.timestamp_s != timestamp_s or min(pair) < 0
                    or pair[0] == pair[1] or not math.isfinite(observation.distance_m)
                    or observation.distance_m < 0
                    or (observation.inside_dynamic_zone is not None
                        and not isinstance(observation.inside_dynamic_zone, bool))):
                raise ValueError("invalid proximity observation")
            if pair in pairs:
                raise ValueError("duplicate worker/vehicle pair in one frame")
            pairs.add(pair)

        # Expire before processing a new observation so a long unobserved gap
        # cannot join separate occurrences, even when no empty frames arrived.
        for pair, state in list(self._occurrences.items()):
            gap = timestamp_s - state.last_seen_s
            if gap > self.max_gap_s and not math.isclose(
                gap, self.max_gap_s, rel_tol=0, abs_tol=1e-9
            ):
                del self._occurrences[pair]
        events = []
        for observation in observations:
            pair = (observation.worker_track_id, observation.vehicle_track_id)
            # Unknown velocity means the dynamic zone cannot be assessed; it
            # is neither a positive nor a confirmed negative observation.
            if self.trigger == "dynamic_zone" and observation.inside_dynamic_zone is None:
                continue
            positive = observation.inside_dynamic_zone if self.trigger == "dynamic_zone" else (
                self.threshold_m is not None and observation.distance_m <= self.threshold_m
            )
            if not positive:
                self._occurrences.pop(pair, None)
                continue
            state = self._occurrences.get(pair)
            if state is None:
                state = _Occurrence(timestamp_s, timestamp_s, observation.distance_m)
                self._occurrences[pair] = state
            else:
                state.last_seen_s = timestamp_s
                state.minimum_distance_m = min(state.minimum_distance_m, observation.distance_m)
            elapsed = timestamp_s - state.start_s
            if not state.emitted and (
                elapsed >= self.min_duration_s
                or math.isclose(elapsed, self.min_duration_s, rel_tol=0, abs_tol=1e-9)
            ):
                events.append(DevelopmentProximityEvent(
                    worker_track_id=pair[0], vehicle_track_id=pair[1],
                    start_timestamp_s=state.start_s, timestamp_s=timestamp_s,
                    elapsed_s=elapsed, minimum_distance_m=state.minimum_distance_m,
                    threshold_m=self.threshold_m, trigger=self.trigger,
                ))
                state.emitted = True
        self._last_timestamp = timestamp_s
        return events
