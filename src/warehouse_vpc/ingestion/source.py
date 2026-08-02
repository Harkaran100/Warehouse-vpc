"""FrameSource interface shared by all video inputs."""
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterator
from typing import Self

from warehouse_vpc.common.types import Frame, HealthStatus


class FrameSource(ABC):
    """A source of timestamped frames (recorded file or live camera)."""

    @abstractmethod
    def open(self) -> None:
        """Acquire the underlying stream; raise if unreachable/undecodable."""

    @abstractmethod
    def frames(self) -> Iterator[Frame]:
        """Yield frames until the source ends or is closed."""

    @abstractmethod
    def health(self) -> HealthStatus:
        """Return the current health of the source."""

    @abstractmethod
    def close(self) -> None:
        """Release the underlying stream and any resources."""

    def __enter__(self) -> Self:
        self.open()
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
