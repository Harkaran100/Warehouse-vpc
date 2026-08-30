"""P2-013 local-only developer overlay tests with no desktop dependency."""

from __future__ import annotations

import threading
import time
from collections.abc import Sequence
from pathlib import Path

import numpy as np
from pytest import MonkeyPatch

from warehouse_vpc.common.types import BoundingBox, Frame, TrackedDetection
from warehouse_vpc.edge.live_overlay import (
    LiveOverlayHandoffResult,
    LocalDevelopmentOverlay,
    LocalDevelopmentOverlaySettings,
)
from warehouse_vpc.evidence.renderer import render_live_preview
from warehouse_vpc.zones.model import Zone


def _frame(index: int) -> Frame:
    return Frame(
        index=index,
        timestamp_s=float(index),
        image=np.full((24, 32, 3), index, dtype=np.uint8),
    )


def _detection(frame: Frame) -> TrackedDetection:
    return TrackedDetection(
        label="person",
        confidence=0.83,
        box=BoundingBox(2, 2, 20, 20),
        frame_index=frame.index,
        timestamp_s=frame.timestamp_s,
        track_id=7,
    )


def _zone() -> Zone:
    return Zone(
        zone_id="restricted-dock",
        name="Restricted dock",
        purpose="restricted",
        polygon=((1.0, 1.0), (30.0, 1.0), (30.0, 22.0), (1.0, 22.0)),
    )


class _Window:
    def __init__(self, *, block: bool = False, visible: bool = True) -> None:
        self.block = block
        self.visible = visible
        self.entered = threading.Event()
        self.release = threading.Event()
        self.presented = threading.Event()
        self.closed = threading.Event()
        self.frames: list[int] = []

    def present(self, image: np.ndarray) -> bool:
        self.frames.append(int(image[0, 0, 0]))
        self.entered.set()
        if self.block:
            assert self.release.wait(1.0)
        self.presented.set()
        return self.visible

    def close(self) -> None:
        self.closed.set()
        self.release.set()


def _identity_renderer(frame: Frame, _zones: Sequence[Zone], _detections: Sequence[TrackedDetection]) -> np.ndarray:
    return frame.image.copy()


def test_default_is_disabled_and_never_creates_a_window_or_files(tmp_path: Path) -> None:
    def forbidden_window() -> _Window:
        raise AssertionError("default-off overlay must not create a desktop window")

    overlay = LocalDevelopmentOverlay(window_factory=forbidden_window)
    frame = _frame(1)

    assert overlay.enabled is False
    assert overlay.offer(frame, [_detection(frame)]) is LiveOverlayHandoffResult.DISABLED
    overlay.close()
    assert list(tmp_path.iterdir()) == []


def test_explicit_host_local_setting_is_strict_and_renders_in_memory_only() -> None:
    assert LocalDevelopmentOverlaySettings.from_environment({}).enabled is False
    assert LocalDevelopmentOverlaySettings.from_environment(
        {"WAREHOUSE_VPC_ENABLE_LOCAL_DEVELOPMENT_OVERLAY": "1"}
    ).enabled is True

    default_overlay = LocalDevelopmentOverlay.from_environment(environ={})
    enabled_overlay = LocalDevelopmentOverlay.from_environment(
        environ={"WAREHOUSE_VPC_ENABLE_LOCAL_DEVELOPMENT_OVERLAY": "1"},
        window_factory=lambda: _Window(),
    )
    assert default_overlay.enabled is False
    assert enabled_overlay.enabled is True
    default_overlay.close()
    enabled_overlay.close()

    window = _Window()
    overlay = LocalDevelopmentOverlay(
        settings=LocalDevelopmentOverlaySettings(enabled=True),
        zones=(_zone(),),
        window_factory=lambda: window,
    )
    frame = _frame(1)

    assert overlay.offer(frame, [_detection(frame)]) is LiveOverlayHandoffResult.ACCEPTED
    assert window.presented.wait(1.0)
    overlay.close()
    assert window.closed.wait(1.0)


def test_invalid_overlay_environment_value_is_rejected_without_fallback() -> None:
    try:
        LocalDevelopmentOverlaySettings.from_environment(
            {"WAREHOUSE_VPC_ENABLE_LOCAL_DEVELOPMENT_OVERLAY": "true"}
        )
    except ValueError as error:
        assert "WAREHOUSE_VPC_ENABLE_LOCAL_DEVELOPMENT_OVERLAY" in str(error)
    else:  # pragma: no cover - explicit assertion for a fail-open regression.
        raise AssertionError("invalid local overlay setting was accepted")

    try:
        LocalDevelopmentOverlaySettings(enabled="1")  # type: ignore[arg-type]
    except TypeError:
        pass
    else:  # pragma: no cover - explicit assertion for a fail-open regression.
        raise AssertionError("non-boolean local overlay flag was accepted")


def test_slow_window_never_blocks_pipeline_and_replaces_old_preview_work() -> None:
    window = _Window(block=True)
    overlay = LocalDevelopmentOverlay(
        settings=LocalDevelopmentOverlaySettings(enabled=True),
        window_factory=lambda: window,
        renderer=_identity_renderer,
    )
    first, second, newest = _frame(1), _frame(2), _frame(3)

    assert overlay.offer(first, []) is LiveOverlayHandoffResult.ACCEPTED
    assert window.entered.wait(1.0)
    started = time.monotonic()
    assert overlay.offer(second, []) is LiveOverlayHandoffResult.ACCEPTED
    assert overlay.offer(newest, []) is LiveOverlayHandoffResult.REPLACED
    assert time.monotonic() - started < 0.2

    window.release.set()
    deadline = time.monotonic() + 1.0
    while len(window.frames) < 2 and time.monotonic() < deadline:
        time.sleep(0.005)
    overlay.close()
    assert window.frames == [1, 3]
    assert window.closed.is_set()


def test_caller_pumped_presenter_keeps_window_work_on_the_main_thread() -> None:
    window = _Window()
    overlay = LocalDevelopmentOverlay(
        settings=LocalDevelopmentOverlaySettings(enabled=True),
        window_factory=lambda: window,
        renderer=_identity_renderer,
        present_on_calling_thread=True,
    )

    assert overlay.requires_presenter_pump is True
    assert overlay.offer(_frame(1), []) is LiveOverlayHandoffResult.ACCEPTED
    assert overlay.offer(_frame(2), []) is LiveOverlayHandoffResult.REPLACED
    assert not window.entered.is_set()

    assert overlay.present_latest() is LiveOverlayHandoffResult.ACCEPTED
    assert window.frames == [2]
    overlay.close()
    assert not window.closed.is_set()
    assert overlay.present_latest() is LiveOverlayHandoffResult.CLOSED
    assert window.closed.is_set()


def test_closed_or_failed_window_drops_future_work_and_clean_close_is_idempotent() -> None:
    window = _Window(visible=False)
    overlay = LocalDevelopmentOverlay(
        settings=LocalDevelopmentOverlaySettings(enabled=True),
        window_factory=lambda: window,
        renderer=_identity_renderer,
    )
    frame = _frame(1)

    assert overlay.offer(frame, []) is LiveOverlayHandoffResult.ACCEPTED
    assert window.presented.wait(1.0)
    deadline = time.monotonic() + 1.0
    result = LiveOverlayHandoffResult.ACCEPTED
    while result is LiveOverlayHandoffResult.ACCEPTED and time.monotonic() < deadline:
        time.sleep(0.005)
        result = overlay.offer(_frame(2), [])
    assert result is LiveOverlayHandoffResult.CLOSED
    overlay.close()
    overlay.close()
    assert window.closed.is_set()


def test_renderer_failure_closes_created_window_and_drops_preview_work() -> None:
    window = _Window()

    def fail_renderer(
        _frame: Frame,
        _zones: Sequence[Zone],
        _detections: Sequence[TrackedDetection],
    ) -> np.ndarray:
        raise RuntimeError("synthetic renderer failure")

    overlay = LocalDevelopmentOverlay(
        settings=LocalDevelopmentOverlaySettings(enabled=True),
        window_factory=lambda: window,
        renderer=fail_renderer,
    )
    assert overlay.offer(_frame(1), []) is LiveOverlayHandoffResult.ACCEPTED
    assert window.closed.wait(1.0)
    assert overlay.offer(_frame(2), []) is LiveOverlayHandoffResult.CLOSED


def test_worker_start_failure_drops_preview_without_retaining_frame(monkeypatch: MonkeyPatch) -> None:
    def fail_start(_thread: threading.Thread) -> None:
        raise RuntimeError("synthetic worker start failure")

    monkeypatch.setattr(threading.Thread, "start", fail_start)
    overlay = LocalDevelopmentOverlay(settings=LocalDevelopmentOverlaySettings(enabled=True))

    assert overlay.offer(_frame(1), []) is LiveOverlayHandoffResult.CLOSED
    assert overlay.offer(_frame(2), []) is LiveOverlayHandoffResult.CLOSED


def test_live_preview_renderer_draws_zone_detection_label_and_confidence_without_mutating_frame() -> None:
    frame = _frame(0)
    original = frame.image.copy()

    preview = render_live_preview(frame, (_zone(),), (_detection(frame),))

    assert np.array_equal(frame.image, original)
    assert not np.array_equal(preview, original)
