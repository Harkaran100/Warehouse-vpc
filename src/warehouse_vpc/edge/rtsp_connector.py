"""In-process, video-only RTSP connector for the Phase 2 MPS host.

The protected source boundary supplies only a credential-bearing URI whose
host has already been replaced by an admitted numeric private address.  This
module passes that value directly to OpenCV's in-process FFmpeg backend while
forcing RTSP-over-TCP and video-only demuxing.  It never starts a subprocess,
persists the URI, or exposes it through a public property or representation.
"""

from __future__ import annotations

import math
import os
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Protocol, runtime_checkable
from urllib.parse import urlsplit

import cv2
import numpy as np
import psutil

from warehouse_vpc.common.types import Frame
from warehouse_vpc.contracts.live import DesiredLiveState, FrameSpace, LiveShadowConfigurationBundle
from warehouse_vpc.edge.live_execution import (
    LiveExecutionError,
    LiveFrameStream,
    LiveSourceAuthenticationFailed,
    LiveSourceFrame,
    LiveSourceUnavailable,
)
from warehouse_vpc.edge.live_source import (
    CapturedSetupSnapshot,
    DecodedSourceFrame,
    IpAddress,
    OpenedLiveSource,
    PinnedRtspTarget,
    ProtectedLiveSource,
    RtspTransport,
    SourceAuthenticationError,
    SourceDecoderError,
    SourceMediaDescription,
    SourceRedirectError,
    SourceUnavailableError,
    SourceVideoCodec,
    _InMemoryRtspConnection,
)
from warehouse_vpc.edge.live_state import LiveEdgeState, LiveEdgeStateError

DEFAULT_CONNECTOR_READ_TIMEOUT_SECONDS = 2.0
_CAPTURE_OPTIONS_ENV = "OPENCV_FFMPEG_CAPTURE_OPTIONS"
_FFMPEG_LOGLEVEL_ENV = "OPENCV_FFMPEG_LOGLEVEL"
_FFMPEG_QUIET_LOGLEVEL = "-8"
_OPEN_LOCK = threading.RLock()


class _VideoCapture(Protocol):
    def isOpened(self) -> bool: ...

    def getBackendName(self) -> str: ...

    def get(self, property_id: int) -> float: ...

    def read(self) -> tuple[bool, np.ndarray | None]: ...

    def release(self) -> None: ...


class _CaptureFactory(Protocol):
    def open(
        self,
        connection: _InMemoryRtspConnection,
        *,
        open_timeout_seconds: float,
        read_timeout_seconds: float,
    ) -> _VideoCapture: ...


type _ConnectionIdentity = tuple[int, str, int, str, int]


class _PeerInspector(Protocol):
    def snapshot(self) -> frozenset[_ConnectionIdentity]: ...


class _OpenCvCaptureFactory:
    """Open one FFmpeg capture while holding the process-global option lock."""

    def open(
        self,
        connection: _InMemoryRtspConnection,
        *,
        open_timeout_seconds: float,
        read_timeout_seconds: float,
    ) -> _VideoCapture:
        options = "rtsp_transport;tcp|allowed_media_types;video|rtsp_flags;filter_src"
        params = (
            cv2.CAP_PROP_OPEN_TIMEOUT_MSEC,
            _milliseconds(open_timeout_seconds),
            cv2.CAP_PROP_READ_TIMEOUT_MSEC,
            _milliseconds(read_timeout_seconds),
        )
        capture = cv2.VideoCapture()
        try:
            with _OPEN_LOCK, _temporary_environment(
                {
                    _CAPTURE_OPTIONS_ENV: options,
                    _FFMPEG_LOGLEVEL_ENV: _FFMPEG_QUIET_LOGLEVEL,
                }
            ):
                opened = capture.open(connection.value, cv2.CAP_FFMPEG, params)
            if not opened or not capture.isOpened() or capture.getBackendName() != "FFMPEG":
                raise SourceUnavailableError("source FFmpeg capture is unavailable")
            return capture
        except SourceUnavailableError:
            _release(capture)
            raise
        except Exception:  # noqa: BLE001 - backend detail and credentials must be redacted.
            _release(capture)
            raise SourceUnavailableError("source FFmpeg capture is unavailable") from None


class _ProcessPeerInspector:
    """Observe this process's real TCP peers without retaining local addresses."""

    def snapshot(self) -> frozenset[_ConnectionIdentity]:
        try:
            connections = psutil.Process().net_connections(kind="tcp")
        except (psutil.Error, OSError) as exc:
            raise SourceUnavailableError("source peer verification is unavailable") from exc
        identities: set[_ConnectionIdentity] = set()
        for connection in connections:
            if not connection.raddr:
                continue
            identities.add(
                (
                    int(connection.fd),
                    str(connection.laddr.ip),
                    int(connection.laddr.port),
                    str(connection.raddr.ip),
                    int(connection.raddr.port),
                )
            )
        return frozenset(identities)


@dataclass(slots=True)
class OpenCvRtspConnector:
    """Create an admitted numeric-address RTSP/TCP, video-only session."""

    monotonic: Callable[[], float] = time.monotonic
    wall_clock: Callable[[], datetime] = lambda: datetime.now(UTC)
    _capture_factory: _CaptureFactory = field(default_factory=_OpenCvCaptureFactory, repr=False)
    _peer_inspector: _PeerInspector = field(default_factory=_ProcessPeerInspector, repr=False)

    def open(
        self,
        *,
        target: PinnedRtspTarget,
        connection: _InMemoryRtspConnection,
        transport: RtspTransport,
        open_timeout_seconds: float,
        read_timeout_seconds: float,
    ) -> OpenedLiveSource:
        if transport is not RtspTransport.TCP:
            raise SourceUnavailableError("source transport is unavailable")
        if any(
            isinstance(value, bool) or not math.isfinite(value) or value <= 0
            for value in (open_timeout_seconds, read_timeout_seconds)
        ):
            raise ValueError("source timeouts must be finite and positive")
        _require_pinned_connection(connection, target)

        capture: _VideoCapture | None = None
        started = self.monotonic()
        with _OPEN_LOCK:
            before = self._peer_inspector.snapshot()
            try:
                capture = self._capture_factory.open(
                    connection,
                    open_timeout_seconds=open_timeout_seconds,
                    read_timeout_seconds=read_timeout_seconds,
                )
                after = self._peer_inspector.snapshot()
                peer = _verified_peer(before, after, target)
                if self.monotonic() - started > open_timeout_seconds:
                    raise SourceUnavailableError("source open timed out")
                media = SourceMediaDescription(
                    codec=_capture_codec(capture),
                    # FFmpeg's allowed_media_types=video intentionally removes
                    # non-video streams before OpenCV can enumerate them.
                    advertised_audio_track_count=None,
                    subscribed_audio_track_count=0,
                )
                return _OpenCvOpenedSource(
                    capture=capture,
                    peer_address=peer,
                    media=media,
                    read_timeout_seconds=read_timeout_seconds,
                    monotonic=self.monotonic,
                    wall_clock=self.wall_clock,
                )
            except (SourceUnavailableError, SourceRedirectError, ValueError):
                if capture is not None:
                    _release(capture)
                raise
            except Exception:  # noqa: BLE001 - backend detail and credentials must be redacted.
                if capture is not None:
                    _release(capture)
                raise SourceUnavailableError("source connector is unavailable") from None


@dataclass(slots=True)
class _OpenCvOpenedSource:
    capture: _VideoCapture = field(repr=False)
    peer_address: IpAddress = field(repr=False)
    media: SourceMediaDescription
    read_timeout_seconds: float
    monotonic: Callable[[], float] = field(repr=False)
    wall_clock: Callable[[], datetime] = field(repr=False)
    _closed: bool = field(default=False, init=False, repr=False)
    _frame_index: int = field(default=0, init=False, repr=False)
    _stream_started_at: float = field(init=False, repr=False)
    _stream_started_wall: datetime = field(init=False, repr=False)
    _read_lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)

    def __post_init__(self) -> None:
        self._stream_started_at = self.monotonic()
        self._stream_started_wall = self.wall_clock()

    def read_frame(self, *, timeout_seconds: float) -> DecodedSourceFrame:
        _index, _timestamp, image, _received_at = self._decode(timeout_seconds)
        return DecodedSourceFrame(
            frame_space=FrameSpace(width=int(image.shape[1]), height=int(image.shape[0])),
            observed_at=self._stream_started_wall
            + timedelta(seconds=_received_at - self._stream_started_at),
        )

    def read_video_frames(self, *, timeout_seconds: float) -> Sequence[LiveSourceFrame]:
        index, timestamp, image, received_at = self._decode(timeout_seconds)
        return (
            LiveSourceFrame(
                frame=Frame(index=index, timestamp_s=timestamp, image=image),
                received_at_monotonic=received_at,
            ),
        )

    def read_snapshot_jpeg(self, *, timeout_seconds: float) -> CapturedSetupSnapshot:
        _index, _timestamp, image, _received_at = self._decode(timeout_seconds)
        try:
            ok, encoded = cv2.imencode(
                ".jpg", image, (cv2.IMWRITE_JPEG_QUALITY, 90)
            )
        except Exception:  # noqa: BLE001 - OpenCV exposes backend-specific exceptions.
            raise SourceDecoderError("setup snapshot encoding failed") from None
        if not ok or not isinstance(encoded, np.ndarray):
            raise SourceDecoderError("setup snapshot encoding failed")
        content = encoded.tobytes()
        if not 1 <= len(content) <= 20_971_520:
            raise SourceDecoderError("setup snapshot encoding is invalid")
        return CapturedSetupSnapshot(
            content=content,
            frame_space=FrameSpace(width=int(image.shape[1]), height=int(image.shape[0])),
        )

    def _decode(self, timeout_seconds: float) -> tuple[int, float, np.ndarray, float]:
        if (
            isinstance(timeout_seconds, bool)
            or not math.isfinite(timeout_seconds)
            or timeout_seconds <= 0
        ):
            raise ValueError("source read timeout must be finite and positive")
        with self._read_lock:
            if self._closed:
                raise SourceUnavailableError("source session is closed")
            started = self.monotonic()
            try:
                ok, image = self.capture.read()
            except Exception:  # noqa: BLE001 - backend detail may include the source.
                raise SourceUnavailableError("source frame is unavailable") from None
            received_at = self.monotonic()
            if received_at - started > timeout_seconds:
                raise SourceUnavailableError("source frame timed out")
            if not ok:
                raise SourceUnavailableError("source frame is unavailable")
            if (
                not isinstance(image, np.ndarray)
                or image.dtype != np.uint8
                or image.ndim != 3
                or image.shape[2] != 3
                or image.shape[0] <= 0
                or image.shape[1] <= 0
            ):
                raise SourceDecoderError("source decoder returned an invalid video frame")
            index = self._frame_index
            self._frame_index += 1
            return index, received_at - self._stream_started_at, image, received_at

    def close(self) -> None:
        with self._read_lock:
            if self._closed:
                return
            self._closed = True
            self.capture.release()


@runtime_checkable
class _ContinuousOpenedSource(Protocol):
    def read_video_frames(self, *, timeout_seconds: float) -> Sequence[LiveSourceFrame]: ...

    def close(self) -> None: ...


@dataclass(slots=True)
class ProtectedContinuousRtspSource:
    """Adapt the exact acknowledged protected bundle to P2-011's frame seam."""

    protected_source: ProtectedLiveSource
    state: LiveEdgeState
    bundle: LiveShadowConfigurationBundle
    read_timeout_seconds: float = DEFAULT_CONNECTOR_READ_TIMEOUT_SECONDS

    def __post_init__(self) -> None:
        if (
            isinstance(self.read_timeout_seconds, bool)
            or not math.isfinite(self.read_timeout_seconds)
            or self.read_timeout_seconds <= 0
        ):
            raise ValueError("continuous source read timeout must be finite and positive")

    def open(self, *, timeout_seconds: float) -> LiveFrameStream:
        try:
            scope = self.bundle.semantic_configuration.scope
            snapshot = self.state.snapshot(scope)
            current = self.state.configuration_bundle(scope)
            if (
                snapshot is None
                or current is None
                or snapshot.configuration_bundle_id != self.bundle.configuration_bundle_id
                or current != self.bundle
                or snapshot.requested_state is not DesiredLiveState.SHADOW
                or snapshot.acknowledged_state is not DesiredLiveState.SHADOW
            ):
                raise SourceUnavailableError("live source configuration is unavailable")
            opened = self.protected_source.open_current(
                self.bundle,
                open_timeout_seconds=timeout_seconds,
                read_timeout_seconds=self.read_timeout_seconds,
            )
        except SourceAuthenticationError:
            raise LiveSourceAuthenticationFailed("live source authentication failed") from None
        except (SourceUnavailableError, SourceRedirectError, OSError):
            raise LiveSourceUnavailable("live source is unavailable") from None
        except (SourceDecoderError, LiveEdgeStateError, ValueError, TypeError):
            raise LiveExecutionError("live source admission failed") from None
        except Exception:  # noqa: BLE001 - connector detail may include the source.
            raise LiveExecutionError("live source admission failed") from None

        if not isinstance(opened, _ContinuousOpenedSource):
            _close_opened(opened)
            raise LiveExecutionError("live source connector cannot supply continuous frames")
        return _ProtectedLiveFrameStream(opened)


@dataclass(slots=True)
class _ProtectedLiveFrameStream:
    opened: _ContinuousOpenedSource = field(repr=False)

    def read_frames(self, *, timeout_seconds: float) -> Sequence[LiveSourceFrame]:
        try:
            return self.opened.read_video_frames(timeout_seconds=timeout_seconds)
        except SourceAuthenticationError:
            raise LiveSourceAuthenticationFailed("live source authentication failed") from None
        except (SourceUnavailableError, SourceRedirectError, OSError):
            raise LiveSourceUnavailable("live source is unavailable") from None
        except (SourceDecoderError, ValueError, TypeError):
            raise LiveExecutionError("live source decode failed") from None
        except Exception:  # noqa: BLE001 - decoder detail may include the source.
            raise LiveExecutionError("live source decode failed") from None

    def close(self) -> None:
        self.opened.close()


def _require_pinned_connection(
    connection: _InMemoryRtspConnection,
    target: PinnedRtspTarget,
) -> None:
    try:
        parsed = urlsplit(connection.value)
        port = parsed.port
    except (TypeError, ValueError) as exc:
        raise SourceUnavailableError("source connection is invalid") from exc
    if (
        parsed.scheme.casefold() != "rtsp"
        or parsed.hostname != str(target.address)
        or port != target.port
        or parsed.query
        or parsed.fragment
        or parsed.username in {None, ""}
        or parsed.password in {None, ""}
    ):
        raise SourceUnavailableError("source connection is not pinned")


def _verified_peer(
    before: frozenset[_ConnectionIdentity],
    after: frozenset[_ConnectionIdentity],
    target: PinnedRtspTarget,
) -> IpAddress:
    new_connections = after - before
    if not new_connections:
        raise SourceUnavailableError("source peer could not be verified")
    expected = (str(target.address), target.port)
    peers = {(remote_host, remote_port) for _, _, _, remote_host, remote_port in new_connections}
    if peers != {expected}:
        raise SourceRedirectError("source peer did not match pin")
    return target.address


def _capture_codec(capture: _VideoCapture) -> SourceVideoCodec:
    raw = capture.get(cv2.CAP_PROP_FOURCC)
    if not math.isfinite(raw) or raw < 0:
        return SourceVideoCodec.UNKNOWN
    value = int(raw)
    label = "".join(chr((value >> (8 * index)) & 0xFF) for index in range(4)).upper()
    if label in {"H264", "AVC1", "X264"}:
        return SourceVideoCodec.H264
    if label in {"H265", "HEVC", "HVC1", "HEV1"}:
        return SourceVideoCodec.H265
    if label in {"MJPG", "JPEG"}:
        return SourceVideoCodec.MJPEG
    return SourceVideoCodec.UNKNOWN


def _milliseconds(seconds: float) -> int:
    return max(1, math.ceil(seconds * 1_000))


@contextmanager
def _temporary_environment(values: dict[str, str]) -> Iterator[None]:
    previous = {name: os.environ.get(name) for name in values}
    os.environ.update(values)
    try:
        yield
    finally:
        for name, original in previous.items():
            if original is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = original


def _release(capture: _VideoCapture) -> None:
    try:
        capture.release()
    except Exception:  # noqa: BLE001, S110 - cleanup must preserve the source failure.
        pass


def _close_opened(opened: OpenedLiveSource) -> None:
    try:
        opened.close()
    except Exception:  # noqa: BLE001, S110 - cleanup must preserve the adapter failure.
        pass


__all__ = [
    "DEFAULT_CONNECTOR_READ_TIMEOUT_SECONDS",
    "OpenCvRtspConnector",
    "ProtectedContinuousRtspSource",
]
