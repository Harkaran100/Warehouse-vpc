"""Layer 2 file-ingestion health and decode-completeness tests."""
from __future__ import annotations

import cv2
import numpy as np
import pytest

from warehouse_vpc.common.types import HealthStatus
from warehouse_vpc.ingestion import FileFrameSource
from warehouse_vpc.ingestion import file_source as file_source_module


class _FakeCapture:
    def __init__(self, decoded_frames: int, expected_frames: int) -> None:
        self._remaining = decoded_frames
        self._expected = expected_frames
        self.released = False

    def isOpened(self) -> bool:
        return True

    def get(self, property_id: int) -> float:
        if property_id == cv2.CAP_PROP_FPS:
            return 10.0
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

    with source, pytest.raises(
        RuntimeError,
        match=r"decoded 4 of 10 expected frames",
    ):
        list(source.frames())

    assert source.health() == HealthStatus.FAILED


def test_source_with_no_decodable_frames_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    source, _ = _source(monkeypatch, decoded_frames=0, expected_frames=0)

    with source, pytest.raises(RuntimeError, match="Cannot decode any frames"):
        list(source.frames())

    assert source.health() == HealthStatus.FAILED
