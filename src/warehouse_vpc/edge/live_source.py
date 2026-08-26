"""Protected, bounded Phase 2 RTSP source admission.

This module is deliberately a small edge-only seam. It never persists or
returns a source URI, credential, decoded pixels, or a connection handle. The
only byte-bearing result is one explicitly requested, bounded setup JPEG passed
directly to the evidence uploader in process memory. A source implementation
receives the in-memory connection value through the injected connector, while
this boundary owns admission, pinning, media constraints, bounded setup
sampling, and safe receipts.
"""

from __future__ import annotations

import ipaddress
import math
import socket
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from itertools import pairwise
from typing import Literal, Protocol
from urllib.parse import urlsplit, urlunsplit

from warehouse_vpc.contracts.canonical import parse_json_strict
from warehouse_vpc.contracts.live import (
    FrameSpace,
    LiveShadowConfigurationBundle,
    SafeDiagnostic,
    SetupOperationTerminalState,
    SetupSnapshotRequest,
    SourceCodec,
    SourceTestFacts,
    SourceTestRequest,
    SourceTestResult,
)
from warehouse_vpc.contracts.scope import CameraScope
from warehouse_vpc.contracts.timestamps import require_utc_datetime
from warehouse_vpc.edge.local_secrets import LocalSecretPurpose, LocalSecretRef, LocalSecretStore
from warehouse_vpc.edge.store import EdgeOperationalStore

type IpAddress = ipaddress.IPv4Address | ipaddress.IPv6Address

DEFAULT_RTSP_PORT = 554
DEFAULT_ALLOWED_RTSP_PORTS = frozenset((554, 8554))
DEFAULT_OPEN_TIMEOUT_SECONDS = 5.0
DEFAULT_DECODE_TIMEOUT_SECONDS = 2.0
DEFAULT_SAMPLE_FRAME_LIMIT = 12
DEFAULT_SOURCE_TEST_FRESHNESS = timedelta(minutes=5)


class LiveSourceError(RuntimeError):
    """A source adapter failure whose text must never be returned to callers."""


class SourceAuthenticationError(LiveSourceError):
    """The admitted source rejected the protected credential."""


class SourceDecoderError(LiveSourceError):
    """The admitted source could not provide compliant decoded frames."""


class SourceUnavailableError(LiveSourceError):
    """The admitted source could not be opened or remained unavailable."""


class SourceRedirectError(SourceUnavailableError):
    """The adapter observed a redirect or a peer other than the pinned target."""


class RtspTransport(StrEnum):
    """The only accepted transport for the Phase 2 compatibility envelope."""

    TCP = "tcp"


class SourceVideoCodec(StrEnum):
    """Raw adapter codec facts before the H.264 compatibility check."""

    H264 = "H264"
    H265 = "H265"
    MJPEG = "MJPEG"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True, slots=True)
class PrivateNetworkPolicy:
    """The intentionally narrow first-slice private-LAN admission policy.

    Only RFC1918 IPv4 and IPv6 ULA addresses are eligible.  Camera endpoints
    may use a DNS name, but every resolution must produce exactly the same set
    of eligible addresses and the connector must report the selected pinned
    peer.  Ports are allowlisted rather than accepting a generic local fetch.
    """

    allowed_ports: frozenset[int] = DEFAULT_ALLOWED_RTSP_PORTS

    def __post_init__(self) -> None:
        if not self.allowed_ports or any(
            isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65_535
            for port in self.allowed_ports
        ):
            raise ValueError("private network policy requires valid allowed ports")

    def permits(self, address: IpAddress) -> bool:
        return any(address in network for network in _PRIVATE_NETWORKS)


_PRIVATE_NETWORKS = (
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("fc00::/7"),
)


class AddressResolver(Protocol):
    """Resolve a camera host without exposing a general networking interface."""

    def resolve(self, host: str, port: int) -> Sequence[IpAddress]: ...


class SystemAddressResolver:
    """System resolver used only by a real edge connector, never by unit tests."""

    def resolve(self, host: str, port: int) -> Sequence[IpAddress]:
        try:
            values = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except socket.gaierror as exc:
            raise SourceUnavailableError("source host is unavailable") from exc
        addresses: list[IpAddress] = []
        for family, _type, _protocol, _canonname, sockaddr in values:
            if family not in {socket.AF_INET, socket.AF_INET6}:
                continue
            try:
                address = ipaddress.ip_address(str(sockaddr[0]))
            except ValueError:
                continue
            if address not in addresses:
                addresses.append(address)
        return tuple(addresses)


@dataclass(frozen=True, slots=True)
class PinnedRtspTarget:
    """A non-secret, process-local target selected before connection."""

    host: str = field(repr=False)
    port: int
    address: IpAddress = field(repr=False)


@dataclass(frozen=True, slots=True)
class _InMemoryRtspConnection:
    """A credential-bearing URI intentionally hidden from repr and public APIs."""

    value: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class SourceMediaDescription:
    """Adapter-observed media facts required before a source test may succeed.

    An RTSP source may advertise audio for compatibility, but the connector
    must select video only.  The subscribed count is therefore authoritative
    for admission and must remain zero; advertised audio is never projected in
    the safe result.
    """

    codec: SourceVideoCodec
    advertised_audio_track_count: int | None
    subscribed_audio_track_count: int

    def __post_init__(self) -> None:
        counts = tuple(
            count
            for count in (self.advertised_audio_track_count, self.subscribed_audio_track_count)
            if count is not None
        )
        if any(
            isinstance(count, bool) or not isinstance(count, int) or count < 0
            for count in counts
        ):
            raise ValueError("audio track counts must be non-negative integers")


@dataclass(frozen=True, slots=True)
class DecodedSourceFrame:
    """Minimal decoded-frame facts; image data does not cross this setup seam."""

    frame_space: FrameSpace
    observed_at: datetime

    def __post_init__(self) -> None:
        require_utc_datetime(self.observed_at)


@dataclass(frozen=True, slots=True)
class CapturedSetupSnapshot:
    """One in-memory JPEG bound to the decoded frame space it came from."""

    content: bytes = field(repr=False)
    frame_space: FrameSpace

    def __post_init__(self) -> None:
        if not isinstance(self.content, bytes) or not 1 <= len(self.content) <= 20_971_520:
            raise ValueError("setup snapshot content is invalid")


class OpenedLiveSource(Protocol):
    """One admitted source open; it must provide its actual connected peer."""

    @property
    def peer_address(self) -> IpAddress: ...

    @property
    def media(self) -> SourceMediaDescription: ...

    def read_frame(self, *, timeout_seconds: float) -> DecodedSourceFrame: ...

    def read_snapshot_jpeg(self, *, timeout_seconds: float) -> CapturedSetupSnapshot: ...

    def close(self) -> None: ...


class LiveSourceConnector(Protocol):
    """Trusted adapter contract; it has no discovery, redirect, or proxy surface."""

    def open(
        self,
        *,
        target: PinnedRtspTarget,
        connection: _InMemoryRtspConnection,
        transport: RtspTransport,
        open_timeout_seconds: float,
        read_timeout_seconds: float,
    ) -> OpenedLiveSource: ...


class ProtectedLiveSource:
    """Run one bounded, authenticated source test through protected edge state."""

    def __init__(
        self,
        store: EdgeOperationalStore,
        secrets: LocalSecretStore,
        resolver: AddressResolver,
        connector: LiveSourceConnector,
        *,
        policy: PrivateNetworkPolicy | None = None,
        now: Callable[[], datetime] | None = None,
        monotonic: Callable[[], float] | None = None,
        open_timeout_seconds: float = DEFAULT_OPEN_TIMEOUT_SECONDS,
        decode_timeout_seconds: float = DEFAULT_DECODE_TIMEOUT_SECONDS,
        sample_frame_limit: int = DEFAULT_SAMPLE_FRAME_LIMIT,
        freshness: timedelta = DEFAULT_SOURCE_TEST_FRESHNESS,
    ) -> None:
        if open_timeout_seconds <= 0 or decode_timeout_seconds <= 0:
            raise ValueError("source timeouts must be positive")
        if not 3 <= sample_frame_limit <= 120:
            raise ValueError("source test sample limit must be from 3 to 120")
        if freshness < timedelta(0):
            raise ValueError("source test freshness must not be negative")
        self._store = store
        self._secrets = secrets
        self._resolver = resolver
        self._connector = connector
        self._policy = policy or PrivateNetworkPolicy()
        self._now = now or (lambda: datetime.now(UTC))
        self._monotonic = monotonic or _monotonic
        self._open_timeout_seconds = open_timeout_seconds
        self._decode_timeout_seconds = decode_timeout_seconds
        self._sample_frame_limit = sample_frame_limit
        self._freshness = freshness

    def test(self, request: SourceTestRequest) -> SourceTestResult:
        """Open only an admitted source, sample bounded metadata, then close it."""

        observed_at = require_utc_datetime(self._now())
        if observed_at > request.expires_at:
            return self._failure(request, observed_at, "OPERATION_EXPIRED", SetupOperationTerminalState.EXPIRED)
        if not self._has_current_credential(request):
            return self._failure(request, observed_at, "SOURCE_UNAVAILABLE")

        try:
            protected_payload = self._secrets.read(
                LocalSecretRef(request.scope.agent_installation_id, LocalSecretPurpose.RTSP_CREDENTIAL)
            )
            connection, target = self._admit(protected_payload)
            facts = self._sample(target, connection)
        except SourceAuthenticationError:
            return self._failure(request, observed_at, "SOURCE_AUTHENTICATION_FAILED")
        except SourceDecoderError:
            return self._failure(request, observed_at, "SOURCE_DECODE_FAILED")
        except (LiveSourceError, OSError, ValueError, TypeError):
            return self._failure(request, observed_at, "SOURCE_UNAVAILABLE")
        except Exception:  # noqa: BLE001 - no adapter exception text may cross this boundary.
            return self._failure(request, observed_at, "SOURCE_UNAVAILABLE")

        completed_at = require_utc_datetime(self._now())
        if completed_at > request.expires_at:
            return self._failure(
                request,
                completed_at,
                "OPERATION_EXPIRED",
                SetupOperationTerminalState.EXPIRED,
            )
        return SourceTestResult(
            operation_id=request.operation_id,
            scope=request.scope,
            terminal_state=SetupOperationTerminalState.SUCCEEDED,
            observed_at=completed_at,
            fresh_until=min(completed_at + self._freshness, request.expires_at),
            facts=facts,
        )

    def credential_is_current(self, request: SourceTestRequest | SetupSnapshotRequest) -> bool:
        """Check the exact local credential revision without opening a source."""

        return self._has_current_credential(request)

    def credential_is_current_for(self, bundle: LiveShadowConfigurationBundle) -> bool:
        """Check a live bundle's exact credential revision without opening a source."""

        semantic = bundle.semantic_configuration
        return self._has_current_credential_coordinates(
            scope=semantic.scope,
            credential_id=semantic.credential.credential_id,
            credential_version=semantic.credential.credential_version,
        )

    def open_current(
        self,
        bundle: LiveShadowConfigurationBundle,
        *,
        open_timeout_seconds: float,
        read_timeout_seconds: float,
    ) -> OpenedLiveSource:
        """Open the exact current bundle without exposing its protected URI.

        This is the continuous-source counterpart to :meth:`test`.  It keeps
        current-credential validation, private-address admission, numeric
        pinning, peer verification, and media enforcement inside this boundary.
        The returned handle has no URI or credential property.
        """

        if any(
            isinstance(value, bool) or not math.isfinite(value) or value <= 0
            for value in (open_timeout_seconds, read_timeout_seconds)
        ):
            raise ValueError("source timeouts must be finite and positive")
        if not self.credential_is_current_for(bundle):
            raise SourceAuthenticationError("source credential is not current")
        protected_payload = self._secrets.read(
            LocalSecretRef(
                bundle.semantic_configuration.scope.agent_installation_id,
                LocalSecretPurpose.RTSP_CREDENTIAL,
            )
        )
        if protected_payload is None:
            raise SourceAuthenticationError("source credential is unavailable")
        connection, target = self._admit(protected_payload)
        return self._open_checked(
            target,
            connection,
            open_timeout_seconds=open_timeout_seconds,
            read_timeout_seconds=read_timeout_seconds,
        )

    def capture_setup_snapshot(self, request: SetupSnapshotRequest) -> CapturedSetupSnapshot:
        """Capture one explicit bounded JPEG without exposing a source handle."""

        now = require_utc_datetime(self._now())
        if now > request.expires_at:
            raise SourceUnavailableError("setup snapshot operation expired")
        if not self._has_current_credential(request):
            raise SourceAuthenticationError("source credential is not current")
        protected_payload = self._secrets.read(
            LocalSecretRef(
                request.scope.agent_installation_id,
                LocalSecretPurpose.RTSP_CREDENTIAL,
            )
        )
        connection, target = self._admit(protected_payload)
        opened = self._open_checked(
            target,
            connection,
            open_timeout_seconds=self._open_timeout_seconds,
            read_timeout_seconds=self._decode_timeout_seconds,
        )
        succeeded = False
        try:
            snapshot = opened.read_snapshot_jpeg(
                timeout_seconds=self._decode_timeout_seconds
            )
            if not isinstance(snapshot, CapturedSetupSnapshot):
                raise SourceDecoderError("setup snapshot encoding is invalid")
            if not self._has_current_credential(request):
                raise SourceAuthenticationError("source credential changed")
            if require_utc_datetime(self._now()) > request.expires_at:
                raise SourceUnavailableError("setup snapshot operation expired")
            succeeded = True
            return snapshot
        finally:
            try:
                opened.close()
            except Exception as exc:
                if succeeded:
                    raise SourceUnavailableError(
                        "setup snapshot source close was unavailable"
                    ) from exc

    def _has_current_credential(self, request: SourceTestRequest | SetupSnapshotRequest) -> bool:
        return self._has_current_credential_coordinates(
            scope=request.scope,
            credential_id=request.credential.credential_id,
            credential_version=request.credential.credential_version,
        )

    def _has_current_credential_coordinates(
        self,
        *,
        scope: CameraScope,
        credential_id: str,
        credential_version: int,
    ) -> bool:
        with self._store.transaction() as transaction:
            row = transaction.execute(
                """SELECT 1
                   FROM agent_installations AS installation
                   JOIN cameras AS camera
                     ON camera.agent_installation_id = installation.agent_installation_id
                   JOIN credential_metadata AS credential
                     ON credential.agent_installation_id = installation.agent_installation_id
                   WHERE installation.agent_installation_id = ?
                     AND installation.organization_id = ?
                     AND installation.facility_id = ?
                     AND installation.site_agent_id = ?
                     AND installation.pairing_state = 'PAIRED'
                     AND camera.camera_id = ?
                     AND camera.organization_id = installation.organization_id
                     AND camera.facility_id = installation.facility_id
                     AND credential.credential_id = ?
                     AND credential.credential_version = ?
                     AND credential.camera_id = camera.camera_id
                     AND credential.organization_id = installation.organization_id
                     AND credential.facility_id = installation.facility_id
                     AND credential.status = 'RECEIVED'
                     AND credential.credential_version = (
                         SELECT MAX(current_credential.credential_version)
                         FROM credential_metadata AS current_credential
                         WHERE current_credential.credential_id = credential.credential_id
                           AND current_credential.camera_id = camera.camera_id
                           AND current_credential.agent_installation_id = installation.agent_installation_id
                           AND current_credential.organization_id = installation.organization_id
                           AND current_credential.facility_id = installation.facility_id
                           AND current_credential.status = 'RECEIVED'
                     )""",
                (
                    scope.agent_installation_id,
                    scope.organization_id,
                    scope.facility_id,
                    scope.site_agent_id,
                    scope.camera_id,
                    credential_id,
                    credential_version,
                ),
            ).fetchone()
        return row is not None

    def _admit(
        self, protected_payload: bytes | None
    ) -> tuple[_InMemoryRtspConnection, PinnedRtspTarget]:
        uri = _credential_uri(protected_payload)
        parsed = urlsplit(uri)
        if (
            parsed.scheme.casefold() != "rtsp"
            or not parsed.hostname
            or parsed.query
            or parsed.fragment
            or parsed.username in {None, ""}
            or parsed.password in {None, ""}
            or not parsed.path.startswith("/")
        ):
            raise SourceUnavailableError("source credential is not an approved RTSP value")
        try:
            port = parsed.port or DEFAULT_RTSP_PORT
        except ValueError as exc:
            raise SourceUnavailableError("source port is invalid") from exc
        if port not in self._policy.allowed_ports:
            raise SourceUnavailableError("source port is not allowed")
        host = parsed.hostname.casefold().rstrip(".")
        if not host or host == "localhost":
            raise SourceUnavailableError("source host is not allowed")
        addresses = _eligible_addresses(self._resolver.resolve(host, port), self._policy)
        if not addresses:
            raise SourceUnavailableError("source host is not private")
        # Re-resolve immediately before the connection is constructed.  A DNS
        # response that changes, adds a public address, or vanishes is rejected
        # before the connector can create a socket.
        if _address_set(self._resolver.resolve(host, port)) != _address_set(addresses):
            raise SourceUnavailableError("source resolution changed")
        target = PinnedRtspTarget(host=host, port=port, address=addresses[0])
        return _InMemoryRtspConnection(_pinned_uri(parsed, target)), target

    def _sample(
        self,
        target: PinnedRtspTarget,
        connection: _InMemoryRtspConnection,
    ) -> SourceTestFacts:
        opened = self._open_checked(
            target,
            connection,
            open_timeout_seconds=self._open_timeout_seconds,
            read_timeout_seconds=self._decode_timeout_seconds,
        )
        sample_succeeded = False
        try:
            frames: list[DecodedSourceFrame] = []
            for _ in range(self._sample_frame_limit):
                before = self._monotonic()
                frame = opened.read_frame(timeout_seconds=self._decode_timeout_seconds)
                if self._monotonic() - before > self._decode_timeout_seconds:
                    raise SourceUnavailableError("source decode timed out")
                if not isinstance(frame, DecodedSourceFrame):
                    raise SourceDecoderError("source decoder returned invalid frame facts")
                frames.append(frame)
            frame_space = frames[0].frame_space
            if any(frame.frame_space != frame_space for frame in frames):
                raise SourceDecoderError("source frame dimensions changed")
            cadence = _sampled_cadence_milliseconds(frames)
            facts = SourceTestFacts(
                frame_space=frame_space,
                codec=SourceCodec.H264,
                sampled_frame_count=len(frames),
                sampled_cadence_milliseconds=cadence,
            )
            sample_succeeded = True
            return facts
        finally:
            try:
                opened.close()
            except Exception as exc:
                # A close failure after an otherwise valid sample is not a
                # trustworthy setup success: the camera channel may remain
                # occupied. Preserve an earlier decoder/open diagnostic while
                # still treating a standalone cleanup failure as unavailable.
                if sample_succeeded:
                    raise SourceUnavailableError("source close was unavailable") from exc

    def _open_checked(
        self,
        target: PinnedRtspTarget,
        connection: _InMemoryRtspConnection,
        *,
        open_timeout_seconds: float,
        read_timeout_seconds: float,
    ) -> OpenedLiveSource:
        started = self._monotonic()
        opened = self._connector.open(
            target=target,
            connection=connection,
            transport=RtspTransport.TCP,
            open_timeout_seconds=open_timeout_seconds,
            read_timeout_seconds=read_timeout_seconds,
        )
        try:
            if self._monotonic() - started > open_timeout_seconds:
                raise SourceUnavailableError("source open timed out")
            if opened.peer_address != target.address:
                raise SourceRedirectError("source peer did not match pin")
            if (
                opened.media.codec is not SourceVideoCodec.H264
                or opened.media.subscribed_audio_track_count != 0
            ):
                raise SourceDecoderError("source media is not within the compatibility envelope")
            return opened
        except Exception:
            try:
                opened.close()
            except Exception:  # noqa: BLE001, S110 - preserve the admission failure.
                pass
            raise

    def _failure(
        self,
        request: SourceTestRequest,
        observed_at: datetime,
        code: Literal[
            "SOURCE_AUTHENTICATION_FAILED",
            "SOURCE_DECODE_FAILED",
            "SOURCE_UNAVAILABLE",
            "CAMERA_BUSY",
            "OPERATION_EXPIRED",
        ],
        terminal_state: SetupOperationTerminalState = SetupOperationTerminalState.FAILED,
    ) -> SourceTestResult:
        return SourceTestResult(
            operation_id=request.operation_id,
            scope=request.scope,
            terminal_state=terminal_state,
            observed_at=observed_at,
            fresh_until=observed_at,
            diagnostics=(SafeDiagnostic(code=code),),
        )


def _credential_uri(protected_payload: bytes | None) -> str:
    if not isinstance(protected_payload, bytes) or not protected_payload:
        raise SourceUnavailableError("source credential is unavailable")
    try:
        payload = parse_json_strict(protected_payload, max_bytes=64 * 1024)
    except Exception as exc:
        raise SourceUnavailableError("source credential is invalid") from exc
    if not isinstance(payload, dict) or tuple(payload) != ("rtsp_uri",):
        raise SourceUnavailableError("source credential is invalid")
    uri = payload["rtsp_uri"]
    if not isinstance(uri, str) or not 1 <= len(uri) <= 4_096:
        raise SourceUnavailableError("source credential is invalid")
    return uri


def _eligible_addresses(addresses: Sequence[IpAddress], policy: PrivateNetworkPolicy) -> tuple[IpAddress, ...]:
    unique = _address_set(addresses)
    if not unique or any(not policy.permits(address) for address in unique):
        return ()
    return tuple(sorted(unique, key=lambda address: (address.version, int(address))))


def _address_set(addresses: Sequence[IpAddress]) -> frozenset[IpAddress]:
    if any(not isinstance(address, (ipaddress.IPv4Address, ipaddress.IPv6Address)) for address in addresses):
        raise SourceUnavailableError("source resolver returned an invalid address")
    return frozenset(addresses)


def _pinned_uri(parsed: object, target: PinnedRtspTarget) -> str:
    # urlsplit is intentionally kept local so the original credential-bearing
    # string is never stored on an object with a normal representation.
    from urllib.parse import SplitResult

    if not isinstance(parsed, SplitResult):
        raise TypeError("parsed source URI is invalid")
    raw_userinfo, _separator, _authority = parsed.netloc.rpartition("@")
    if not raw_userinfo:
        raise SourceUnavailableError("source credential is invalid")
    host = str(target.address)
    authority = f"[{host}]" if target.address.version == 6 else host
    return urlunsplit(("rtsp", f"{raw_userinfo}@{authority}:{target.port}", parsed.path, "", ""))


def _sampled_cadence_milliseconds(frames: Sequence[DecodedSourceFrame]) -> int:
    intervals: list[float] = []
    for previous, current in pairwise(frames):
        delta = (require_utc_datetime(current.observed_at) - require_utc_datetime(previous.observed_at)).total_seconds()
        if delta <= 0:
            raise SourceDecoderError("source frame cadence is invalid")
        intervals.append(delta)
    if not intervals:
        raise SourceDecoderError("source test requires multiple frames")
    return max(1, round((sum(intervals) / len(intervals)) * 1_000))


def _monotonic() -> float:
    from time import monotonic

    return monotonic()


__all__ = [
    "DEFAULT_ALLOWED_RTSP_PORTS",
    "DEFAULT_DECODE_TIMEOUT_SECONDS",
    "DEFAULT_OPEN_TIMEOUT_SECONDS",
    "DEFAULT_RTSP_PORT",
    "DEFAULT_SAMPLE_FRAME_LIMIT",
    "AddressResolver",
    "CapturedSetupSnapshot",
    "DecodedSourceFrame",
    "LiveSourceConnector",
    "LiveSourceError",
    "OpenedLiveSource",
    "PinnedRtspTarget",
    "PrivateNetworkPolicy",
    "ProtectedLiveSource",
    "RtspTransport",
    "SourceAuthenticationError",
    "SourceDecoderError",
    "SourceMediaDescription",
    "SourceRedirectError",
    "SourceUnavailableError",
    "SourceVideoCodec",
    "SystemAddressResolver",
]
