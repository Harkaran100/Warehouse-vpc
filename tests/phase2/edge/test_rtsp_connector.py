"""P2-028 in-process RTSP connector tests with no real network or footage."""

from __future__ import annotations

import ipaddress
import os
from collections import deque
from dataclasses import dataclass, field
from typing import cast
from urllib.parse import urlsplit

import cv2
import numpy as np
import pytest

from tests.phase2.edge.test_live_execution import _bundle
from warehouse_vpc.contracts.live import FrameSpace
from warehouse_vpc.edge.live_execution import (
    LiveSourceAuthenticationFailed,
    LiveSourceUnavailable,
)
from warehouse_vpc.edge.live_source import (
    PinnedRtspTarget,
    ProtectedLiveSource,
    RtspTransport,
    SourceAuthenticationError,
    SourceRedirectError,
    SourceUnavailableError,
    SourceVideoCodec,
    _InMemoryRtspConnection,
)
from warehouse_vpc.edge.live_state import LiveEdgeState
from warehouse_vpc.edge.rtsp_connector import (
    OpenCvRtspConnector,
    ProtectedContinuousRtspSource,
    _OpenCvCaptureFactory,
)

_TARGET_ADDRESS = ipaddress.ip_address("192.168.20.25")
_TARGET = PinnedRtspTarget(host="camera.test", port=8554, address=_TARGET_ADDRESS)
_SOURCE_CANARY = "_".join(("WVPC", "P2", "RTSP", "SECRET", "CANARY"))  # noqa: FLY002
_CONNECTION = _InMemoryRtspConnection(
    "rtsp" + f"://user:{_SOURCE_CANARY}@{_TARGET_ADDRESS}:8554/live"
)


def _fourcc(label: str) -> float:
    return float(sum(ord(character) << (8 * index) for index, character in enumerate(label)))


@dataclass(slots=True)
class _Capture:
    codec: str = "H264"
    frames: deque[np.ndarray | None] = field(
        default_factory=lambda: deque([np.zeros((720, 1280, 3), dtype=np.uint8)])
    )
    opened: bool = True
    release_count: int = 0

    def isOpened(self) -> bool:
        return self.opened

    def getBackendName(self) -> str:
        return "FFMPEG"

    def get(self, property_id: int) -> float:
        if property_id == cv2.CAP_PROP_FOURCC:
            return _fourcc(self.codec)
        return 0.0

    def read(self) -> tuple[bool, np.ndarray | None]:
        if not self.frames:
            return False, None
        frame = self.frames.popleft()
        return frame is not None, frame

    def release(self) -> None:
        self.release_count += 1
        self.opened = False


@dataclass(slots=True)
class _Factory:
    capture: _Capture
    opened_coordinates: list[tuple[str | None, str | None, bool, float, float]] = field(
        default_factory=list
    )

    def open(
        self,
        connection: _InMemoryRtspConnection,
        *,
        open_timeout_seconds: float,
        read_timeout_seconds: float,
    ) -> _Capture:
        parsed = urlsplit(connection.value)
        self.opened_coordinates.append(
            (
                parsed.hostname,
                parsed.username,
                parsed.password is not None,
                open_timeout_seconds,
                read_timeout_seconds,
            )
        )
        return self.capture


@dataclass(slots=True)
class _Inspector:
    snapshots: deque[frozenset[tuple[int, str, int, str, int]]]

    def snapshot(self) -> frozenset[tuple[int, str, int, str, int]]:
        return self.snapshots.popleft()


def _inspector_for(remote_host: str = str(_TARGET_ADDRESS), remote_port: int = 8554) -> _Inspector:
    return _Inspector(
        deque(
            [
                frozenset(),
                frozenset({(17, "192.168.20.10", 49152, remote_host, remote_port)}),
            ]
        )
    )


def test_connector_pins_actual_tcp_peer_selects_video_only_and_supplies_both_frame_seams() -> None:
    capture = _Capture(
        frames=deque(
            [
                np.zeros((720, 1280, 3), dtype=np.uint8),
                np.ones((720, 1280, 3), dtype=np.uint8),
            ]
        )
    )
    factory = _Factory(capture)
    connector = OpenCvRtspConnector(
        _capture_factory=factory,
        _peer_inspector=_inspector_for(),
    )

    opened = connector.open(
        target=_TARGET,
        connection=_CONNECTION,
        transport=RtspTransport.TCP,
        open_timeout_seconds=5.0,
        read_timeout_seconds=2.0,
    )

    assert opened.peer_address == _TARGET_ADDRESS
    assert opened.media.codec is SourceVideoCodec.H264
    assert opened.media.advertised_audio_track_count is None
    assert opened.media.subscribed_audio_track_count == 0
    assert opened.read_frame(timeout_seconds=2.0).frame_space == FrameSpace(
        width=1280, height=720
    )
    live_packets = cast(object, opened).read_video_frames(timeout_seconds=2.0)  # type: ignore[attr-defined]
    assert len(live_packets) == 1
    assert live_packets[0].frame.image.shape == (720, 1280, 3)
    assert factory.opened_coordinates == [
        (str(_TARGET_ADDRESS), "user", True, 5.0, 2.0)
    ]
    assert _SOURCE_CANARY not in repr(connector)
    assert _SOURCE_CANARY not in repr(opened)
    opened.close()
    assert capture.release_count == 1


@pytest.mark.parametrize(
    ("remote_host", "remote_port"),
    (("192.168.20.26", 8554), (str(_TARGET_ADDRESS), 8555)),
)
def test_connector_rejects_redirected_or_substituted_actual_peer(
    remote_host: str, remote_port: int
) -> None:
    capture = _Capture()
    connector = OpenCvRtspConnector(
        _capture_factory=_Factory(capture),
        _peer_inspector=_inspector_for(remote_host, remote_port),
    )

    with pytest.raises(SourceRedirectError, match="peer did not match pin") as raised:
        connector.open(
            target=_TARGET,
            connection=_CONNECTION,
            transport=RtspTransport.TCP,
            open_timeout_seconds=5.0,
            read_timeout_seconds=2.0,
        )

    assert _SOURCE_CANARY not in str(raised.value)
    assert capture.release_count == 1


def test_connector_fails_closed_when_an_unrelated_connection_appears_during_open() -> None:
    capture = _Capture()
    inspector = _Inspector(
        deque(
            [
                frozenset(),
                frozenset(
                    {
                        (17, "192.168.20.10", 49152, str(_TARGET_ADDRESS), 8554),
                        (18, "192.168.20.10", 49153, "192.168.20.99", 443),
                    }
                ),
            ]
        )
    )
    connector = OpenCvRtspConnector(
        _capture_factory=_Factory(capture),
        _peer_inspector=inspector,
    )

    with pytest.raises(SourceRedirectError, match="peer did not match pin"):
        connector.open(
            target=_TARGET,
            connection=_CONNECTION,
            transport=RtspTransport.TCP,
            open_timeout_seconds=5.0,
            read_timeout_seconds=2.0,
        )

    assert capture.release_count == 1


def test_connector_rejects_unpinned_connection_before_capture_or_socket_inspection() -> None:
    capture = _Capture()
    factory = _Factory(capture)
    inspector = _inspector_for()
    connector = OpenCvRtspConnector(_capture_factory=factory, _peer_inspector=inspector)

    with pytest.raises(SourceUnavailableError, match="not pinned"):
        connector.open(
            target=_TARGET,
            connection=_InMemoryRtspConnection(
                "rtsp" + f"://user:{_SOURCE_CANARY}@192.168.20.26:8554/live"
            ),
            transport=RtspTransport.TCP,
            open_timeout_seconds=5.0,
            read_timeout_seconds=2.0,
        )

    assert factory.opened_coordinates == []
    assert len(inspector.snapshots) == 2
    assert capture.release_count == 0


def test_connector_reports_h265_without_decoding() -> None:
    capture = _Capture(codec="HEVC")
    connector = OpenCvRtspConnector(
        _capture_factory=_Factory(capture),
        _peer_inspector=_inspector_for(),
    )

    opened = connector.open(
        target=_TARGET,
        connection=_CONNECTION,
        transport=RtspTransport.TCP,
        open_timeout_seconds=5.0,
        read_timeout_seconds=2.0,
    )

    assert opened.media.codec is SourceVideoCodec.H265
    assert len(capture.frames) == 1
    opened.close()
    assert capture.release_count == 1


def test_connector_fails_closed_when_actual_peer_cannot_be_observed() -> None:
    capture = _Capture()
    connector = OpenCvRtspConnector(
        _capture_factory=_Factory(capture),
        _peer_inspector=_Inspector(deque([frozenset(), frozenset()])),
    )

    with pytest.raises(SourceUnavailableError, match="peer could not be verified"):
        connector.open(
            target=_TARGET,
            connection=_CONNECTION,
            transport=RtspTransport.TCP,
            open_timeout_seconds=5.0,
            read_timeout_seconds=2.0,
        )

    assert capture.release_count == 1


def test_opencv_factory_sets_exact_ffmpeg_policy_and_restores_process_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    observations: list[tuple[str | None, str | None, str | None, tuple[int, ...]]] = []

    class _OpenCapture(_Capture):
        def open(self, uri: str, backend: int, params: tuple[int, ...]) -> bool:
            parsed = urlsplit(uri)
            observations.append(
                (
                    os.environ.get("OPENCV_FFMPEG_CAPTURE_OPTIONS"),
                    os.environ.get("OPENCV_FFMPEG_LOGLEVEL"),
                    parsed.hostname,
                    params,
                )
            )
            assert backend == cv2.CAP_FFMPEG
            return True

    capture = _OpenCapture()
    monkeypatch.setattr(cv2, "VideoCapture", lambda: capture)
    monkeypatch.setenv("OPENCV_FFMPEG_CAPTURE_OPTIONS", "prior;value")
    monkeypatch.delenv("OPENCV_FFMPEG_LOGLEVEL", raising=False)

    opened = _OpenCvCaptureFactory().open(
        _CONNECTION,
        open_timeout_seconds=5.0,
        read_timeout_seconds=2.0,
    )

    assert opened is capture
    assert observations == [
        (
            "rtsp_transport;tcp|allowed_media_types;video|rtsp_flags;filter_src",
            "-8",
            str(_TARGET_ADDRESS),
            (
                cv2.CAP_PROP_OPEN_TIMEOUT_MSEC,
                5000,
                cv2.CAP_PROP_READ_TIMEOUT_MSEC,
                2000,
            ),
        )
    ]
    assert os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] == "prior;value"
    assert "OPENCV_FFMPEG_LOGLEVEL" not in os.environ


@dataclass(slots=True)
class _ConfiguredState:
    bundle: object

    def configuration_bundle(self, scope: object) -> object:
        del scope
        return self.bundle

    def snapshot(self, scope: object) -> object:
        del scope
        bundle = _bundle()
        return type(
            "Snapshot",
            (),
            {
                "configuration_bundle_id": bundle.configuration_bundle_id,
                "requested_state": bundle.desired_state,
                "acknowledged_state": bundle.desired_state,
            },
        )()


@dataclass(slots=True)
class _ContinuousOpened:
    packets: object = field(default_factory=tuple)
    closed: bool = False

    def read_video_frames(self, *, timeout_seconds: float) -> object:
        assert timeout_seconds > 0
        return self.packets

    def close(self) -> None:
        self.closed = True


@dataclass(slots=True)
class _Protected:
    opened: _ContinuousOpened | None = None
    error: Exception | None = None

    def open_current(
        self,
        bundle: object,
        *,
        open_timeout_seconds: float,
        read_timeout_seconds: float,
    ) -> _ContinuousOpened:
        del bundle
        assert open_timeout_seconds > 0 and read_timeout_seconds > 0
        if self.error is not None:
            raise self.error
        assert self.opened is not None
        return self.opened


def test_continuous_source_reuses_exact_bundle_and_maps_safe_source_failures() -> None:
    bundle = _bundle()
    opened = _ContinuousOpened()
    source = ProtectedContinuousRtspSource(
        protected_source=cast(ProtectedLiveSource, _Protected(opened=opened)),
        state=cast(LiveEdgeState, _ConfiguredState(bundle)),
        bundle=bundle,
    )

    stream = source.open(timeout_seconds=5.0)
    assert stream.read_frames(timeout_seconds=2.0) == ()
    stream.close()
    assert opened.closed

    unavailable = ProtectedContinuousRtspSource(
        protected_source=cast(
            ProtectedLiveSource,
            _Protected(error=SourceUnavailableError(_SOURCE_CANARY)),
        ),
        state=cast(LiveEdgeState, _ConfiguredState(bundle)),
        bundle=bundle,
    )
    with pytest.raises(LiveSourceUnavailable) as unavailable_error:
        unavailable.open(timeout_seconds=5.0)
    assert _SOURCE_CANARY not in str(unavailable_error.value)

    authentication = ProtectedContinuousRtspSource(
        protected_source=cast(
            ProtectedLiveSource,
            _Protected(error=SourceAuthenticationError(_SOURCE_CANARY)),
        ),
        state=cast(LiveEdgeState, _ConfiguredState(bundle)),
        bundle=bundle,
    )
    with pytest.raises(LiveSourceAuthenticationFailed) as authentication_error:
        authentication.open(timeout_seconds=5.0)
    assert _SOURCE_CANARY not in str(authentication_error.value)
