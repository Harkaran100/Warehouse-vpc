"""P2-010 protected source admission tests using only synthetic adapters."""

from __future__ import annotations

import ipaddress
from collections import deque
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import Literal

import pytest

from tests.phase2.shared.fakes import FakeClock, fixed_clock, source_canary
from warehouse_vpc.contracts.canonical import canonical_bytes
from warehouse_vpc.contracts.live import (
    CredentialReference,
    FrameSpace,
    SetupOperationTerminalState,
    SourceCodec,
    SourceTestRequest,
)
from warehouse_vpc.contracts.scope import CameraScope
from warehouse_vpc.edge.live_source import (
    CapturedSetupSnapshot,
    DecodedSourceFrame,
    PinnedRtspTarget,
    PrivateNetworkPolicy,
    ProtectedLiveSource,
    RtspTransport,
    SourceAuthenticationError,
    SourceDecoderError,
    SourceMediaDescription,
    SourceUnavailableError,
    SourceVideoCodec,
)
from warehouse_vpc.edge.local_secrets import LocalSecretPurpose, LocalSecretRef
from warehouse_vpc.edge.store import EdgeOperationalStore

_INSTALLATION_ID = "inst_" + "a" * 32
_ORGANIZATION_ID = "org_" + "a" * 32
_FACILITY_ID = "fac_" + "a" * 32
_SITE_AGENT_ID = "agent_" + "a" * 32
_CAMERA_ID = "cam_" + "a" * 32
_CREDENTIAL_ID = "cred_" + "a" * 32
_OPERATION_ID = "op_" + "a" * 32
_PRIVATE_ADDRESS = ipaddress.ip_address("192.168.20.25")


@dataclass(slots=True)
class _Secrets:
    values: dict[str, bytes] = field(default_factory=dict)

    def read(self, reference: LocalSecretRef) -> bytes | None:
        return self.values.get(reference.account)

    def replace(self, reference: LocalSecretRef, value: bytes) -> None:
        self.values[reference.account] = value

    def remove(self, reference: LocalSecretRef) -> bool:
        return self.values.pop(reference.account, None) is not None


@dataclass(slots=True)
class _Resolver:
    answers: deque[tuple[ipaddress.IPv4Address | ipaddress.IPv6Address, ...]]
    calls: list[tuple[str, int]] = field(default_factory=list)

    def resolve(
        self, host: str, port: int
    ) -> tuple[ipaddress.IPv4Address | ipaddress.IPv6Address, ...]:
        self.calls.append((host, port))
        if not self.answers:
            raise SourceUnavailableError("no synthetic answer")
        answer = self.answers[0]
        if len(self.answers) > 1:
            self.answers.popleft()
        return answer


@dataclass(slots=True)
class _OpenedSource:
    peer_address: ipaddress.IPv4Address | ipaddress.IPv6Address
    media: SourceMediaDescription
    frames: deque[DecodedSourceFrame]
    read_error: Exception | None = None
    close_error: Exception | None = None
    read_count: int = 0
    close_count: int = 0

    def read_frame(self, *, timeout_seconds: float) -> DecodedSourceFrame:
        assert timeout_seconds > 0
        self.read_count += 1
        if self.read_error is not None:
            raise self.read_error
        if not self.frames:
            raise SourceDecoderError("synthetic decoder is exhausted")
        return self.frames.popleft()

    def read_snapshot_jpeg(self, *, timeout_seconds: float) -> CapturedSetupSnapshot:
        assert timeout_seconds > 0
        self.read_count += 1
        if self.read_error is not None:
            raise self.read_error
        return CapturedSetupSnapshot(
            content=b"synthetic-jpeg",
            frame_space=FrameSpace(width=1280, height=720),
        )

    def close(self) -> None:
        self.close_count += 1
        if self.close_error is not None:
            raise self.close_error


@dataclass(slots=True)
class _Connector:
    opened: _OpenedSource | None = None
    open_error: Exception | None = None
    targets: list[PinnedRtspTarget] = field(default_factory=list)
    transports: list[RtspTransport] = field(default_factory=list)
    connection_representations: list[str] = field(default_factory=list)

    def open(
        self,
        *,
        target: PinnedRtspTarget,
        connection: object,
        transport: RtspTransport,
        open_timeout_seconds: float,
        read_timeout_seconds: float,
    ) -> _OpenedSource:
        assert open_timeout_seconds > 0 and read_timeout_seconds > 0
        self.targets.append(target)
        self.transports.append(transport)
        self.connection_representations.append(repr(connection))
        if self.open_error is not None:
            raise self.open_error
        assert self.opened is not None
        return self.opened


@dataclass(slots=True)
class _Monotonic:
    readings: deque[float]

    def __call__(self) -> float:
        assert self.readings
        return self.readings.popleft()


def _paired_store(path: Path, *, credential_version: int = 7) -> EdgeOperationalStore:
    store = EdgeOperationalStore(path)
    with store.transaction() as transaction:
        transaction.execute(
            """INSERT INTO agent_installations(
                   agent_installation_id, organization_id, facility_id, site_agent_id,
                   pairing_state, schema_version, created_at, updated_at
               ) VALUES (?, ?, ?, ?, 'PAIRED', 1, ?, ?)""",
            (
                _INSTALLATION_ID,
                _ORGANIZATION_ID,
                _FACILITY_ID,
                _SITE_AGENT_ID,
                "2026-08-24T00:00:00Z",
                "2026-08-24T00:00:00Z",
            ),
        )
        transaction.execute(
            """INSERT INTO cameras(
                   camera_id, agent_installation_id, organization_id, facility_id,
                   schema_version, created_at
               ) VALUES (?, ?, ?, ?, 1, ?)""",
            (
                _CAMERA_ID,
                _INSTALLATION_ID,
                _ORGANIZATION_ID,
                _FACILITY_ID,
                "2026-08-24T00:00:00Z",
            ),
        )
        transaction.execute(
            """INSERT INTO credential_metadata(
                   credential_id, credential_version, agent_installation_id, organization_id,
                   facility_id, camera_id, status, received_at, revoked_at, updated_at,
                   schema_version
               ) VALUES (?, ?, ?, ?, ?, ?, 'RECEIVED', ?, NULL, ?, 1)""",
            (
                _CREDENTIAL_ID,
                credential_version,
                _INSTALLATION_ID,
                _ORGANIZATION_ID,
                _FACILITY_ID,
                _CAMERA_ID,
                "2026-08-24T00:00:00Z",
                "2026-08-24T00:00:00Z",
            ),
        )
    return store


def _request(clock: FakeClock, *, credential_version: int = 7) -> SourceTestRequest:
    return SourceTestRequest(
        operation_id=_OPERATION_ID,
        scope=CameraScope(
            organization_id=_ORGANIZATION_ID,
            facility_id=_FACILITY_ID,
            site_agent_id=_SITE_AGENT_ID,
            agent_installation_id=_INSTALLATION_ID,
            camera_id=_CAMERA_ID,
        ),
        credential=CredentialReference(
            credential_id=_CREDENTIAL_ID, credential_version=credential_version
        ),
        requested_at=clock.now() - timedelta(seconds=1),
        expires_at=clock.now() + timedelta(minutes=10),
    )


def _frames(clock: FakeClock, *, count: int = 12) -> deque[DecodedSourceFrame]:
    return deque(
        DecodedSourceFrame(
            frame_space=FrameSpace(width=1280, height=720),
            observed_at=clock.now() + timedelta(milliseconds=33 * sequence),
        )
        for sequence in range(count)
    )


def _secret(run_id: str) -> bytes:
    user = source_canary(run_id, "RTSP_USER")
    password = source_canary(run_id, "RTSP_PASSWORD")
    endpoint = "rtsp" + "://" + user + ":" + password + "@camera.test:8554/live"
    return canonical_bytes({"rtsp_uri": endpoint})


def _service(
    store: EdgeOperationalStore,
    clock: FakeClock,
    resolver: _Resolver,
    connector: _Connector,
    *,
    secrets: _Secrets | None = None,
    monotonic: _Monotonic | None = None,
    policy: PrivateNetworkPolicy | None = None,
) -> ProtectedLiveSource:
    local_secrets = secrets or _Secrets()
    reference = LocalSecretRef(_INSTALLATION_ID, purpose=LocalSecretPurpose.RTSP_CREDENTIAL)
    if local_secrets.read(reference) is None:
        local_secrets.replace(reference, _secret("p2010"))
    return ProtectedLiveSource(
        store,
        local_secrets,
        resolver,
        connector,
        policy=policy,
        now=clock.now,
        monotonic=monotonic or _Monotonic(deque([0.0] * 100)),
    )


def _opened(clock: FakeClock, **kwargs: object) -> _OpenedSource:
    defaults: dict[str, object] = {
        "peer_address": _PRIVATE_ADDRESS,
        "media": SourceMediaDescription(
            codec=SourceVideoCodec.H264,
            advertised_audio_track_count=0,
            subscribed_audio_track_count=0,
        ),
        "frames": _frames(clock),
    }
    defaults.update(kwargs)
    return _OpenedSource(**defaults)  # type: ignore[arg-type]


def test_source_test_admits_h264_with_advertised_audio_but_subscribes_to_video_only(
    tmp_path: Path,
) -> None:
    clock = fixed_clock()
    resolver = _Resolver(deque([(_PRIVATE_ADDRESS,), (_PRIVATE_ADDRESS,)]))
    connector = _Connector(
        opened=_opened(
            clock,
            media=SourceMediaDescription(
                codec=SourceVideoCodec.H264,
                advertised_audio_track_count=1,
                subscribed_audio_track_count=0,
            ),
        )
    )
    with _paired_store(tmp_path / "edge.db") as store:
        result = _service(store, clock, resolver, connector).test(_request(clock))

    assert result.terminal_state is SetupOperationTerminalState.SUCCEEDED
    assert result.facts is not None
    assert result.facts.frame_space == FrameSpace(width=1280, height=720)
    assert result.facts.codec is SourceCodec.H264
    assert result.facts.sampled_frame_count == 12
    assert result.facts.sampled_cadence_milliseconds == 33
    assert connector.targets == [PinnedRtspTarget(host="camera.test", port=8554, address=_PRIVATE_ADDRESS)]
    assert connector.transports == [RtspTransport.TCP]
    assert connector.opened is not None and connector.opened.read_count == 12
    assert connector.opened.close_count == 1
    assert resolver.calls == [("camera.test", 8554), ("camera.test", 8554)]
    assert "WVPC_P2_CANARY" not in repr(result)
    assert "WVPC_P2_CANARY" not in "".join(connector.connection_representations)


@pytest.mark.parametrize(
    ("secret", "answers"),
    (
        (canonical_bytes({"rtsp_uri": "https" + "://user:pass@camera.test/live"}), ((_PRIVATE_ADDRESS,),)),
        (canonical_bytes({"rtsp_uri": "rtsp" + "://user:pass@camera.test:1935/live"}), ((_PRIVATE_ADDRESS,),)),
        (canonical_bytes({"rtsp_uri": "rtsp" + "://user:pass@localhost/live"}), ((_PRIVATE_ADDRESS,),)),
        (canonical_bytes({"rtsp_uri": "rtsp" + "://user:pass@camera.test/live?redirect=1"}), ((_PRIVATE_ADDRESS,),)),
        (b"not-json", ((_PRIVATE_ADDRESS,),)),
        (_secret("public"), ((ipaddress.ip_address("8.8.8.8"),),)),
    ),
    ids=(
        "unsupported-scheme",
        "unsupported-port",
        "localhost-name",
        "query-component",
        "malformed-document",
        "public-address",
    ),
)
def test_source_admission_rejects_malformed_public_or_unapproved_endpoints_before_open(
    tmp_path: Path,
    secret: bytes,
    answers: tuple[tuple[ipaddress.IPv4Address | ipaddress.IPv6Address, ...], ...],
) -> None:
    clock = fixed_clock()
    connector = _Connector(opened=_opened(clock))
    secrets = _Secrets()
    secrets.replace(LocalSecretRef(_INSTALLATION_ID, LocalSecretPurpose.RTSP_CREDENTIAL), secret)
    with _paired_store(tmp_path / "edge.db") as store:
        result = _service(store, clock, _Resolver(deque(answers)), connector, secrets=secrets).test(
            _request(clock)
        )

    assert result.terminal_state is SetupOperationTerminalState.FAILED
    assert result.diagnostics[0].code == "SOURCE_UNAVAILABLE"
    assert connector.targets == []


def test_source_admission_rejects_dns_substitution_before_open(tmp_path: Path) -> None:
    clock = fixed_clock()
    connector = _Connector(opened=_opened(clock))
    resolver = _Resolver(
        deque([(_PRIVATE_ADDRESS,), (ipaddress.ip_address("192.168.20.26"),)])
    )
    with _paired_store(tmp_path / "edge.db") as store:
        result = _service(store, clock, resolver, connector).test(_request(clock))

    assert result.diagnostics[0].code == "SOURCE_UNAVAILABLE"
    assert connector.targets == []


@pytest.mark.parametrize(
    ("opened_kwargs", "expected"),
    (
        ({"peer_address": ipaddress.ip_address("192.168.20.26")}, "SOURCE_UNAVAILABLE"),
        (
            {
                "media": SourceMediaDescription(
                    codec=SourceVideoCodec.H265,
                    advertised_audio_track_count=0,
                    subscribed_audio_track_count=0,
                )
            },
            "SOURCE_DECODE_FAILED",
        ),
        ({"frames": deque()}, "SOURCE_DECODE_FAILED"),
    ),
)
def test_source_test_rejects_peer_substitution_and_decoder_failures(
    tmp_path: Path,
    opened_kwargs: dict[str, object],
    expected: Literal["SOURCE_UNAVAILABLE", "SOURCE_DECODE_FAILED"],
) -> None:
    clock = fixed_clock()
    opened = _opened(clock, **opened_kwargs)
    resolver = _Resolver(deque([(_PRIVATE_ADDRESS,), (_PRIVATE_ADDRESS,)]))
    with _paired_store(tmp_path / "edge.db") as store:
        result = _service(store, clock, resolver, _Connector(opened=opened)).test(_request(clock))

    assert result.terminal_state is SetupOperationTerminalState.FAILED
    assert result.diagnostics[0].code == expected
    assert opened.close_count == 1


def test_source_test_rejects_subscribed_audio_before_sampling_frames(tmp_path: Path) -> None:
    clock = fixed_clock()
    opened = _opened(
        clock,
        media=SourceMediaDescription(
            codec=SourceVideoCodec.H264,
            advertised_audio_track_count=1,
            subscribed_audio_track_count=1,
        ),
    )
    resolver = _Resolver(deque([(_PRIVATE_ADDRESS,), (_PRIVATE_ADDRESS,)]))
    with _paired_store(tmp_path / "edge.db") as store:
        result = _service(store, clock, resolver, _Connector(opened=opened)).test(
            _request(clock)
        )

    assert result.terminal_state is SetupOperationTerminalState.FAILED
    assert result.diagnostics[0].code == "SOURCE_DECODE_FAILED"
    assert opened.read_count == 0
    assert opened.close_count == 1


@pytest.mark.parametrize(
    ("error", "expected"),
    (
        (SourceAuthenticationError(source_canary("auth", "RTSP_PASSWORD")), "SOURCE_AUTHENTICATION_FAILED"),
        (SourceUnavailableError(source_canary("open", "RTSP_URI")), "SOURCE_UNAVAILABLE"),
        (RuntimeError(source_canary("unexpected", "RTSP_PASSWORD")), "SOURCE_UNAVAILABLE"),
    ),
)
def test_source_errors_are_redacted_and_do_not_escape_receipts(
    tmp_path: Path,
    error: Exception,
    expected: Literal["SOURCE_AUTHENTICATION_FAILED", "SOURCE_UNAVAILABLE"],
) -> None:
    clock = fixed_clock()
    resolver = _Resolver(deque([(_PRIVATE_ADDRESS,), (_PRIVATE_ADDRESS,)]))
    connector = _Connector(opened=_opened(clock), open_error=error)
    with _paired_store(tmp_path / "edge.db") as store:
        result = _service(store, clock, resolver, connector).test(_request(clock))
        database_bytes = store.path.read_bytes()

    rendered = result.model_dump_json() + repr(result) + "".join(connector.connection_representations)
    assert source_canary("auth", "RTSP_PASSWORD") not in rendered
    assert source_canary("open", "RTSP_URI") not in rendered
    assert source_canary("unexpected", "RTSP_PASSWORD") not in rendered
    assert source_canary("auth", "RTSP_PASSWORD").encode() not in database_bytes
    assert source_canary("open", "RTSP_URI").encode() not in database_bytes
    assert source_canary("unexpected", "RTSP_PASSWORD").encode() not in database_bytes
    assert result.diagnostics[0].code == expected


def test_source_test_honours_open_decode_timeout_and_cooperative_close(tmp_path: Path) -> None:
    clock = fixed_clock()
    opened = _opened(clock)
    resolver = _Resolver(deque([(_PRIVATE_ADDRESS,), (_PRIVATE_ADDRESS,)]))
    with _paired_store(tmp_path / "edge.db") as store:
        result = _service(
            store,
            clock,
            resolver,
            _Connector(opened=opened),
            monotonic=_Monotonic(deque([0.0, 5.1])),
        ).test(_request(clock))

    assert result.diagnostics[0].code == "SOURCE_UNAVAILABLE"
    assert opened.read_count == 0
    assert opened.close_count == 1


def test_source_test_fails_closed_when_cooperative_close_fails(tmp_path: Path) -> None:
    clock = fixed_clock()
    close_canary = source_canary("close", "RTSP_PASSWORD")
    opened = _opened(clock, close_error=RuntimeError(close_canary))
    resolver = _Resolver(deque([(_PRIVATE_ADDRESS,), (_PRIVATE_ADDRESS,)]))
    with _paired_store(tmp_path / "edge.db") as store:
        result = _service(store, clock, resolver, _Connector(opened=opened)).test(_request(clock))

    assert result.terminal_state is SetupOperationTerminalState.FAILED
    assert result.diagnostics[0].code == "SOURCE_UNAVAILABLE"
    assert close_canary not in result.model_dump_json()
    assert opened.close_count == 1


def test_source_test_requires_current_paired_credential_and_handles_expiry_without_open(
    tmp_path: Path,
) -> None:
    clock = fixed_clock()
    connector = _Connector(opened=_opened(clock))
    resolver = _Resolver(deque([(_PRIVATE_ADDRESS,), (_PRIVATE_ADDRESS,)]))
    with _paired_store(tmp_path / "edge.db", credential_version=6) as store:
        result = _service(store, clock, resolver, connector).test(_request(clock, credential_version=7))
        expired = _request(clock).model_copy(update={"expires_at": clock.now() - timedelta(seconds=1)})
        expired_result = _service(store, clock, resolver, connector).test(expired)

    assert result.diagnostics[0].code == "SOURCE_UNAVAILABLE"
    assert expired_result.terminal_state is SetupOperationTerminalState.EXPIRED
    assert expired_result.diagnostics[0].code == "OPERATION_EXPIRED"
    assert connector.targets == []


def test_source_test_rejects_a_superseded_received_credential_before_open(tmp_path: Path) -> None:
    clock = fixed_clock()
    connector = _Connector(opened=_opened(clock))
    resolver = _Resolver(deque([(_PRIVATE_ADDRESS,), (_PRIVATE_ADDRESS,)]))
    with _paired_store(tmp_path / "edge.db", credential_version=7) as store:
        with store.transaction() as transaction:
            transaction.execute(
                """INSERT INTO credential_metadata(
                       credential_id, credential_version, agent_installation_id, organization_id,
                       facility_id, camera_id, status, received_at, revoked_at, updated_at,
                       schema_version
                   ) VALUES (?, 8, ?, ?, ?, ?, 'RECEIVED', ?, NULL, ?, 1)""",
                (
                    _CREDENTIAL_ID,
                    _INSTALLATION_ID,
                    _ORGANIZATION_ID,
                    _FACILITY_ID,
                    _CAMERA_ID,
                    "2026-08-24T00:00:00Z",
                    "2026-08-24T00:00:00Z",
                ),
            )
        result = _service(store, clock, resolver, connector).test(_request(clock, credential_version=7))

    assert result.terminal_state is SetupOperationTerminalState.FAILED
    assert result.diagnostics[0].code == "SOURCE_UNAVAILABLE"
    assert connector.targets == []


def test_source_test_expiring_while_sampling_returns_expired_receipt(tmp_path: Path) -> None:
    clock = fixed_clock()
    secrets = _Secrets()
    secrets.replace(
        LocalSecretRef(_INSTALLATION_ID, LocalSecretPurpose.RTSP_CREDENTIAL), _secret("expiry")
    )
    resolver = _Resolver(deque([(_PRIVATE_ADDRESS,), (_PRIVATE_ADDRESS,)]))
    observed_times = iter((clock.now(), clock.now() + timedelta(minutes=11)))
    with _paired_store(tmp_path / "edge.db") as store:
        service = ProtectedLiveSource(
            store,
            secrets,
            resolver,
            _Connector(opened=_opened(clock)),
            now=lambda: next(observed_times),
            monotonic=_Monotonic(deque([0.0] * 100)),
        )
        result = service.test(_request(clock))

    assert result.terminal_state is SetupOperationTerminalState.EXPIRED
    assert result.diagnostics[0].code == "OPERATION_EXPIRED"
    assert result.fresh_until == result.observed_at
