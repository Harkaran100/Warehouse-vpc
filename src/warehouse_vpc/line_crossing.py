"""Development-only directional crossing of a finite image-plane line.

Input points must be consistently chosen for each tracked object (for example,
bounding-box bottom centres). This primitive does not emit operational alerts,
infer physical movement, or compensate for tracking errors or occlusion.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum

type Point = tuple[float, float]


class CrossingDirection(str, Enum):
    NEGATIVE_TO_POSITIVE = "NEGATIVE_TO_POSITIVE"
    POSITIVE_TO_NEGATIVE = "POSITIVE_TO_NEGATIVE"


@dataclass(frozen=True)
class LineCrossing:
    track_id: int
    timestamp_s: float
    direction: CrossingDirection
    point: Point


@dataclass
class _TrackState:
    last_timestamp: float
    stable_side: int
    last_point: Point
    intersections: tuple[Point, ...] = ()
    ambiguous: bool = False


class LineCrossingEvaluator:
    """Detect finite segment crossings along observed track segments.

    A configurable dead band around the line suppresses jitter. The last
    stable side persists while points are within that band. The observed path
    must cross the line exactly once before the opposite stable side is reached;
    ambiguous paths are ignored. A long
    gap clears it; the next observation only establishes a new baseline.
    Track IDs are scoped to a stream session and ``reset`` must be called at
    a stream boundary. Crossings are estimates between observations and do not
    establish what happened while a track was unobserved.
    """

    def __init__(
        self, start: Point, end: Point, *, dead_band: float = 1.0,
        max_gap_s: float = 1.0,
    ) -> None:
        if not all(math.isfinite(v) for v in (*start, *end, dead_band, max_gap_s)):
            raise ValueError("line configuration must be finite")
        length = math.hypot(end[0] - start[0], end[1] - start[1])
        if length == 0 or dead_band < 0 or max_gap_s <= 0:
            raise ValueError("line must be nonzero, dead band nonnegative, and gap positive")
        self._start, self._end = start, end
        self._length = length
        self._dead_band = dead_band
        self._max_gap_s = max_gap_s
        self._tracks: dict[int, _TrackState] = {}

    def reset(self) -> None:
        self._tracks.clear()

    def forget_stale(self, timestamp_s: float) -> None:
        if not math.isfinite(timestamp_s):
            raise ValueError("timestamp must be finite")
        self._tracks = {track_id: state for track_id, state in self._tracks.items()
                        if timestamp_s - state.last_timestamp <= self._max_gap_s}

    def _signed_distance(self, point: Point) -> float:
        dx, dy = self._end[0] - self._start[0], self._end[1] - self._start[1]
        return (dx * (point[1] - self._start[1]) - dy * (point[0] - self._start[0])) / self._length

    def update(self, track_id: int, timestamp_s: float, point: Point) -> LineCrossing | None:
        if isinstance(track_id, bool) or not isinstance(track_id, int) or track_id < 0:
            raise ValueError("track_id must be a nonnegative integer")
        if not all(math.isfinite(v) for v in (timestamp_s, *point)):
            raise ValueError("timestamp and point must be finite")
        previous = self._tracks.get(track_id)
        if previous is not None and timestamp_s <= previous.last_timestamp:
            raise ValueError("timestamps must increase for each track")
        if previous is not None and timestamp_s - previous.last_timestamp > self._max_gap_s:
            previous = None
        distance = self._signed_distance(point)
        side = 1 if distance > self._dead_band else -1 if distance < -self._dead_band else 0
        if previous is None:
            self._tracks[track_id] = _TrackState(timestamp_s, side, point)
            return None
        intersections = list(previous.intersections)
        ambiguous = previous.ambiguous
        old_distance = self._signed_distance(previous.last_point)
        if old_distance == 0 and distance == 0:
            # Movement along the line does not identify a unique crossing.
            ambiguous = ambiguous or previous.last_point != point
        elif old_distance * distance <= 0:
            fraction = -old_distance / (distance - old_distance)
            crossing = (previous.last_point[0] + fraction * (point[0] - previous.last_point[0]),
                        previous.last_point[1] + fraction * (point[1] - previous.last_point[1]))
            # A sampled point on the line belongs to both adjacent segments;
            # count it once. Repeated crossings at the same coordinates are
            # otherwise distinct and make the path ambiguous.
            shared_endpoint = old_distance == 0 and intersections and math.isclose(
                math.dist(intersections[-1], previous.last_point), 0, abs_tol=1e-9
            )
            if not shared_endpoint:
                if intersections:
                    ambiguous = True
                else:
                    intersections.append(crossing)
        if not side:
            self._tracks[track_id] = _TrackState(timestamp_s, previous.stable_side, point,
                                                 tuple(intersections), ambiguous)
            return None
        self._tracks[track_id] = _TrackState(timestamp_s, side, point)
        if (not previous.stable_side or side == previous.stable_side
                or ambiguous or len(intersections) != 1):
            return None
        crossing = intersections[0]
        dx, dy = self._end[0] - self._start[0], self._end[1] - self._start[1]
        along = ((crossing[0] - self._start[0]) * dx + (crossing[1] - self._start[1]) * dy) / self._length**2
        if not 0 <= along <= 1:
            return None
        direction = (CrossingDirection.NEGATIVE_TO_POSITIVE if side == 1
                     else CrossingDirection.POSITIVE_TO_NEGATIVE)
        return LineCrossing(track_id, timestamp_s, direction, crossing)
