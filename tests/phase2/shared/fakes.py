"""Deterministic, in-memory Phase 2 test inputs with no source transport."""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol


@dataclass(frozen=True, slots=True)
class SyntheticFrame:
    """A bounded synthetic frame payload, never encoded camera media."""

    sequence: int
    observed_at: datetime
    width: int
    height: int
    pixels: bytes


class Clock(Protocol):
    def now(self) -> datetime: ...


class FrameSource(Protocol):
    def next_frame(self) -> SyntheticFrame | None: ...


@dataclass(slots=True)
class FakeClock:
    """A manually advanced UTC clock for repeatable session tests."""

    current: datetime

    def __post_init__(self) -> None:
        if self.current.tzinfo is None:
            raise ValueError("fake clock requires a timezone-aware instant")

    def now(self) -> datetime:
        return self.current

    def advance(self, duration: timedelta) -> datetime:
        self.current += duration
        return self.current


class SyntheticFrameSource:
    """A finite in-memory source with no socket, URI, or credential field."""

    def __init__(self, frames: Iterable[SyntheticFrame]) -> None:
        self._frames = deque(frames)

    def next_frame(self) -> SyntheticFrame | None:
        return self._frames.popleft() if self._frames else None


def synthetic_frame(
    *,
    sequence: int,
    observed_at: datetime,
    width: int = 4,
    height: int = 3,
) -> SyntheticFrame:
    """Build a tiny deterministic byte pattern without image decoding or I/O."""

    if sequence < 0 or width <= 0 or height <= 0:
        raise ValueError("synthetic frame dimensions must be positive and sequence non-negative")
    if observed_at.tzinfo is None:
        raise ValueError("synthetic frames require a timezone-aware instant")
    pixels = bytes((sequence + index) % 256 for index in range(width * height * 3))
    return SyntheticFrame(sequence, observed_at, width, height, pixels)


def source_canary(run_id: str, kind: str) -> str:
    """Return a non-routable marker that a test may scan for leakage."""

    normalized_kind = kind.upper()
    if normalized_kind not in {"RTSP_URI", "RTSP_USER", "RTSP_PASSWORD"}:
        raise ValueError("unsupported Phase 2 source canary kind")
    return f"WVPC_P2_CANARY_{run_id}_{normalized_kind}_SYNTHETIC"


def fixed_clock() -> FakeClock:
    """Return a canonical initial clock for scaffold tests."""

    return FakeClock(datetime(2026, 8, 23, tzinfo=UTC))
