"""Opt-in, process-local development overlay for already-inferred live frames.

The overlay is deliberately outside every product and evidence data path.  It
has no source, credential, network, persistence, logging, cloud, or browser
interface.  Its one bounded worker may discard a preview at any time.
"""

from __future__ import annotations

import math
import os
import threading
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

import cv2
import numpy as np

from warehouse_vpc.common.types import Frame, TrackedDetection
from warehouse_vpc.evidence.renderer import render_live_preview
from warehouse_vpc.zones.model import Zone

_ENABLE_ENVIRONMENT_KEY = "WAREHOUSE_VPC_ENABLE_LOCAL_DEVELOPMENT_OVERLAY"
_WINDOW_TITLE = "Warehouse VPC — Local Development Overlay"


class LiveOverlayHandoffResult(StrEnum):
    """Local best-effort outcomes; none imply a pipeline or evidence result."""

    DISABLED = "DISABLED"
    ACCEPTED = "ACCEPTED"
    REPLACED = "REPLACED"
    DROPPED = "DROPPED"
    CLOSED = "CLOSED"


@dataclass(frozen=True, slots=True)
class LocalDevelopmentOverlaySettings:
    """One explicit host-local setting, disabled unless exactly enabled."""

    enabled: bool = False
    queue_capacity: int = 1

    def __post_init__(self) -> None:
        if not isinstance(self.enabled, bool):
            raise TypeError("local development overlay enabled flag must be boolean")
        if not 1 <= self.queue_capacity <= 4:
            raise ValueError("local development overlay queue capacity must be from 1 to 4")

    @classmethod
    def from_environment(
        cls,
        environ: Mapping[str, str] | None = None,
    ) -> LocalDevelopmentOverlaySettings:
        """Read only the explicit, host-local opt-in; no cloud setting exists."""

        source = os.environ if environ is None else environ
        raw = source.get(_ENABLE_ENVIRONMENT_KEY, "0")
        if raw == "0":
            return cls()
        if raw == "1":
            return cls(enabled=True)
        raise ValueError(f"{_ENABLE_ENVIRONMENT_KEY} must be exactly '0' or '1'")


DEFAULT_LOCAL_DEVELOPMENT_OVERLAY_SETTINGS = LocalDevelopmentOverlaySettings()


class LocalOverlayWindow(Protocol):
    """A desktop-only presenter, intentionally without a network surface."""

    def present(self, image: np.ndarray) -> bool: ...

    def close(self) -> None: ...


class LiveOverlay(Protocol):
    """P2-011's post-inference-only, non-authoritative handoff seam."""

    def offer(
        self,
        frame: Frame,
        detections: Sequence[TrackedDetection],
    ) -> LiveOverlayHandoffResult: ...

    def close(self) -> None: ...


class OpenCvLocalOverlayWindow:
    """The only concrete presenter: one local OpenCV desktop window."""

    def __init__(self, title: str = _WINDOW_TITLE) -> None:
        self._title = title
        self._closed = False
        cv2.namedWindow(self._title, cv2.WINDOW_NORMAL)

    def present(self, image: np.ndarray) -> bool:
        if self._closed:
            return False
        cv2.imshow(self._title, image)
        cv2.waitKey(1)
        return cv2.getWindowProperty(self._title, cv2.WND_PROP_VISIBLE) >= 1

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            cv2.destroyWindow(self._title)


@dataclass(frozen=True, slots=True)
class _PreviewWork:
    """Ephemeral work retained only in the bounded process-local queue."""

    frame: Frame
    detections: tuple[TrackedDetection, ...]


PreviewRenderer = Callable[[Frame, Sequence[Zone], Sequence[TrackedDetection]], np.ndarray]
WindowFactory = Callable[[], LocalOverlayWindow]


class LocalDevelopmentOverlay:
    """Bounded background visualizer whose failure cannot slow live execution."""

    def __init__(
        self,
        *,
        settings: LocalDevelopmentOverlaySettings = DEFAULT_LOCAL_DEVELOPMENT_OVERLAY_SETTINGS,
        zones: Sequence[Zone] = (),
        window_factory: WindowFactory = OpenCvLocalOverlayWindow,
        renderer: PreviewRenderer = render_live_preview,
        worker_join_timeout_seconds: float = 0.25,
        present_on_calling_thread: bool = False,
    ) -> None:
        if not math.isfinite(worker_join_timeout_seconds) or worker_join_timeout_seconds <= 0:
            raise ValueError("local overlay close timeout must be finite and positive")
        if not isinstance(present_on_calling_thread, bool):
            raise TypeError("local overlay presentation mode must be boolean")
        self._settings = settings
        self._zones = tuple(zones)
        self._window_factory = window_factory
        self._renderer = renderer
        self._worker_join_timeout_seconds = worker_join_timeout_seconds
        self._present_on_calling_thread = present_on_calling_thread
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._queue: deque[_PreviewWork] = deque()
        self._worker: threading.Thread | None = None
        self._window: LocalOverlayWindow | None = None
        self._closed = False
        self._failed = False

    @classmethod
    def from_environment(
        cls,
        *,
        zones: Sequence[Zone] = (),
        environ: Mapping[str, str] | None = None,
        window_factory: WindowFactory = OpenCvLocalOverlayWindow,
        renderer: PreviewRenderer = render_live_preview,
        present_on_calling_thread: bool = False,
    ) -> LocalDevelopmentOverlay:
        """Construct this optional adapter from its sole host-local setting."""

        return cls(
            settings=LocalDevelopmentOverlaySettings.from_environment(environ),
            zones=zones,
            window_factory=window_factory,
            renderer=renderer,
            present_on_calling_thread=present_on_calling_thread,
        )

    @property
    def enabled(self) -> bool:
        """Whether the explicit local setting admits preview work."""

        return self._settings.enabled

    @property
    def requires_presenter_pump(self) -> bool:
        """Whether the composition root must present queued work on this thread."""

        return self._settings.enabled and self._present_on_calling_thread

    def offer(
        self,
        frame: Frame,
        detections: Sequence[TrackedDetection],
    ) -> LiveOverlayHandoffResult:
        """Offer one post-inference frame without waiting for desktop work."""

        if not self._settings.enabled:
            return LiveOverlayHandoffResult.DISABLED
        if not self._lock.acquire(timeout=0.05):
            return LiveOverlayHandoffResult.DROPPED
        try:
            if self._closed or self._failed:
                return LiveOverlayHandoffResult.CLOSED
            if not self._present_on_calling_thread and self._worker is None:
                worker = threading.Thread(
                    target=self._run,
                    name="warehouse-vpc-local-overlay",
                    daemon=True,
                )
                try:
                    worker.start()
                except RuntimeError:
                    self._failed = True
                    return LiveOverlayHandoffResult.CLOSED
                self._worker = worker
            result = LiveOverlayHandoffResult.ACCEPTED
            if len(self._queue) == self._settings.queue_capacity:
                self._queue.popleft()
                result = LiveOverlayHandoffResult.REPLACED
            self._queue.append(_PreviewWork(frame, tuple(detections)))
            self._wake.set()
            return result
        finally:
            self._lock.release()

    def present_latest(self) -> LiveOverlayHandoffResult:
        """Present the newest queued preview from a caller-owned desktop thread."""

        if not self._settings.enabled:
            return LiveOverlayHandoffResult.DISABLED
        if not self._present_on_calling_thread:
            return LiveOverlayHandoffResult.DROPPED
        if threading.current_thread() is not threading.main_thread():
            return LiveOverlayHandoffResult.DROPPED
        with self._lock:
            if self._closed or self._failed:
                should_close = self._window is not None
                work = None
            elif not self._queue:
                return LiveOverlayHandoffResult.DROPPED
            else:
                should_close = False
                work = self._queue.pop()
                self._queue.clear()
        if should_close:
            self.close_presenter()
            return LiveOverlayHandoffResult.CLOSED
        if work is None:
            return LiveOverlayHandoffResult.CLOSED
        try:
            window = self._window_or_create()
            if window is None:
                return LiveOverlayHandoffResult.CLOSED
            image = self._renderer(work.frame, self._zones, work.detections)
            if window.present(image):
                return LiveOverlayHandoffResult.ACCEPTED
        except Exception:  # noqa: BLE001, S110 - desktop failures are local/drop-only.
            pass
        self._mark_failed()
        self.close_presenter()
        return LiveOverlayHandoffResult.CLOSED

    def close(self) -> None:
        """Drop queued work and close the local window without delaying shutdown."""

        if not self._lock.acquire(timeout=self._worker_join_timeout_seconds):
            return
        try:
            if self._closed:
                return
            self._closed = True
            self._queue.clear()
            window = self._window
            worker = self._worker
            self._wake.set()
        finally:
            self._lock.release()
        if self._present_on_calling_thread:
            return
        if window is not None:
            _close_quietly(window)
        if worker is not None and worker is not threading.current_thread():
            worker.join(self._worker_join_timeout_seconds)

    def close_presenter(self) -> None:
        """Close a caller-pumped desktop presenter from its owning thread."""

        with self._lock:
            self._closed = True
            self._queue.clear()
            window = self._window
            self._window = None
        if window is not None:
            _close_quietly(window)

    def _run(self) -> None:
        while True:
            self._wake.wait()
            self._wake.clear()
            while True:
                work = self._take_next_work()
                if work is None:
                    if self._is_closed():
                        return
                    break
                try:
                    window = self._window_or_create()
                    if window is None:
                        return
                    image = self._renderer(work.frame, self._zones, work.detections)
                    if not window.present(image):
                        self._mark_failed()
                        _close_quietly(window)
                        return
                except Exception:  # noqa: BLE001 - desktop failures are intentionally silent/drop-only.
                    self._mark_failed()
                    self._close_window()
                    return

    def _take_next_work(self) -> _PreviewWork | None:
        with self._lock:
            if self._queue:
                return self._queue.popleft()
            return None

    def _is_closed(self) -> bool:
        with self._lock:
            return self._closed

    def _window_or_create(self) -> LocalOverlayWindow | None:
        with self._lock:
            if self._closed or self._failed:
                return None
            if self._window is None:
                self._window = self._window_factory()
            return self._window

    def _mark_failed(self) -> None:
        with self._lock:
            self._failed = True
            self._queue.clear()

    def _close_window(self) -> None:
        with self._lock:
            window = self._window
        if window is not None:
            _close_quietly(window)


def _close_quietly(window: LocalOverlayWindow) -> None:
    try:
        window.close()
    except Exception:  # noqa: BLE001 - best effort only during local preview teardown.
        return


__all__ = [
    "DEFAULT_LOCAL_DEVELOPMENT_OVERLAY_SETTINGS",
    "LiveOverlay",
    "LiveOverlayHandoffResult",
    "LocalDevelopmentOverlay",
    "LocalDevelopmentOverlaySettings",
    "LocalOverlayWindow",
    "OpenCvLocalOverlayWindow",
]
