"""Layer 2 file-ingestion health and decode-completeness tests."""

from __future__ import annotations

import cv2
import numpy as np
import pytest

from warehouse_vpc.common.types import HealthStatus
from warehouse_vpc.ingestion import FileFrameSource
from warehouse_vpc.ingestion import file_source as file_source_module
from warehouse_vpc.ingestion import rtsp_source as rtsp_source_module
from warehouse_vpc.ingestion.rtsp_source import RtspFrameSource


class _FakeCapture:
    def __init__(
        self,
        decoded_frames: int,
        expected_frames: int,
        *,
        opened: bool = True,
        native_fps: float = 10.0,
    ) -> None:
        self._remaining = decoded_frames
        self._expected = expected_frames
        self._opened = opened
        self._native_fps = native_fps
        self.released = False

    def isOpened(self) -> bool:
        return self._opened

    def get(self, property_id: int) -> float:
        if property_id == cv2.CAP_PROP_FPS:
            return self._native_fps
        if property_id == cv2.CAP_PROP_FRAME_COUNT:
            return float(self._expected)
        return 0.0

    def read(self) -> tuple[bool, np.ndarray | None]:
        if self._remaining == 0:
            return False, None
        self._remaining -= 1
        return True, np.zeros((2, 3, 3), dtype=np.uint8)

    def release(self) -> None:
        self.released = True


def _source(
    monkeypatch: pytest.MonkeyPatch,
    *,
    decoded_frames: int,
    expected_frames: int,
) -> tuple[FileFrameSource, _FakeCapture]:
    capture = _FakeCapture(decoded_frames, expected_frames)
    monkeypatch.setattr(file_source_module.cv2, "VideoCapture", lambda _path: capture)
    return FileFrameSource("upload.mp4"), capture


def test_complete_file_ends_normally(monkeypatch: pytest.MonkeyPatch) -> None:
    source, capture = _source(monkeypatch, decoded_frames=3, expected_frames=3)

    with source:
        frames = list(source.frames())

    assert len(frames) == 3
    assert source.health() == HealthStatus.ENDED
    assert capture.released


def test_small_container_frame_count_discrepancy_is_tolerated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source, _ = _source(monkeypatch, decoded_frames=100, expected_frames=102)

    with source:
        frames = list(source.frames())

    assert len(frames) == 100
    assert source.health() == HealthStatus.ENDED


def test_truncated_file_fails_with_decoded_and_expected_counts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source, _ = _source(monkeypatch, decoded_frames=4, expected_frames=10)

    with (
        source,
        pytest.raises(
            RuntimeError,
            match=r"decoded 4 of 10 expected frames",
        ),
    ):
        list(source.frames())

    assert source.health() == HealthStatus.FAILED


def test_source_with_no_decodable_frames_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    source, _ = _source(monkeypatch, decoded_frames=0, expected_frames=0)

    with source, pytest.raises(RuntimeError, match="Cannot decode any frames"):
        list(source.frames())

    assert source.health() == HealthStatus.FAILED


def test_file_open_failure_sets_failed_health_and_releases_capture(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capture = _FakeCapture(decoded_frames=0, expected_frames=0, opened=False)
    monkeypatch.setattr(file_source_module.cv2, "VideoCapture", lambda _path: capture)
    source = FileFrameSource("missing.mp4")

    with pytest.raises(RuntimeError, match="Cannot open or decode source"):
        source.open()

    assert source.health() == HealthStatus.FAILED
    assert capture.released


def test_effective_fps_reports_actual_integer_stride_sampling_rate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capture = _FakeCapture(decoded_frames=12, expected_frames=12, native_fps=12.0)
    monkeypatch.setattr(file_source_module.cv2, "VideoCapture", lambda _path: capture)
    source = FileFrameSource("upload.mp4", target_fps=5.0)

    with pytest.raises(RuntimeError, match=r"open\(\) must be called"):
        _ = source.effective_fps

    with source:
        frames = list(source.frames())
        assert source.effective_fps == pytest.approx(6.0)

    assert len(frames) == 6
    assert frames[-1].timestamp_s == pytest.approx(10 / 12)


def test_invalid_native_fps_fails_instead_of_emitting_zero_timestamps(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capture = _FakeCapture(decoded_frames=3, expected_frames=3, native_fps=0.0)
    monkeypatch.setattr(file_source_module.cv2, "VideoCapture", lambda _path: capture)
    source = FileFrameSource("upload.mp4", target_fps=5.0)

    with pytest.raises(RuntimeError, match="Cannot determine a valid frame rate"):
        source.open()

    assert source.health() == HealthStatus.FAILED
    assert capture.released


def test_resolution_cap_downscales_only_when_long_edge_exceeds_limit() -> None:
    large = np.zeros((2160, 3840, 3), dtype=np.uint8)
    small = np.zeros((432, 768, 3), dtype=np.uint8)

    capped = file_source_module._cap_resolution(large)
    unchanged = file_source_module._cap_resolution(small)

    assert capped.shape == (720, 1280, 3)
    assert unchanged is small
    assert unchanged.shape == (432, 768, 3)


def test_rtsp_open_error_does_not_expose_url_or_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capture = _FakeCapture(decoded_frames=0, expected_frames=0, opened=False)
    monkeypatch.setattr(
        rtsp_source_module.cv2,
        "VideoCapture",
        lambda *_args: capture,
    )
    source = RtspFrameSource("rtsp://warehouse-user:canary-secret@192.0.2.10/stream")

    with pytest.raises(RuntimeError) as error:
        source.open()

    message = str(error.value)
    assert message == "Cannot open RTSP source"
    assert "warehouse-user" not in message
    assert "canary-secret" not in message
    assert "192.0.2.10" not in message
    assert capture.released
