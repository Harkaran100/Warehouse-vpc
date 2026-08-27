"""P2-028 AWS IoT temporary-credential and signed HTTPS transport tests."""

from __future__ import annotations

import json
from concurrent.futures import Future
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from warehouse_vpc.edge import aws_mtls_transport
from warehouse_vpc.edge.aws_mtls_transport import (
    CrtIotCredentialProvider,
    IotTemporaryCredentials,
    SigV4AgentCredentialJsonClient,
    aws_iot_certificate_principal,
)

NOW = datetime(2026, 8, 27, tzinfo=UTC)
PRINCIPAL = "a" * 64
TEMPORARY_ACCESS_KEY = "ASIA" + "1234567890123456"


def _completed(value: object = None) -> Future[object]:
    future: Future[object] = Future()
    future.set_result(value)
    return future


class _TlsConnectionOptions:
    def __init__(self) -> None:
        self.server_name: str | None = None
        self.alpn: list[str] | None = None

    def set_server_name(self, value: str) -> None:
        self.server_name = value

    def set_alpn_list(self, value: list[str]) -> None:
        self.alpn = value


class _TlsContext:
    def __init__(self, _options: object) -> None:
        self.connection_options = _TlsConnectionOptions()

    def new_connection_options(self) -> _TlsConnectionOptions:
        return self.connection_options


class _Stream:
    def __init__(self, on_response: Any, on_body: Any, body: bytes) -> None:
        self._on_response = on_response
        self._on_body = on_body
        self._body = body
        self.completion_future = _completed()

    def activate(self) -> None:
        self._on_response(status_code=200)
        self._on_body(chunk=self._body)


class _Connection:
    def __init__(self, body: bytes) -> None:
        self.body = body
        self.request_value: object | None = None
        self.request_count = 0
        self.closed = False

    def request(self, request: object, *, on_response: Any, on_body: Any) -> _Stream:
        self.request_value = request
        self.request_count += 1
        return _Stream(on_response, on_body, self.body)

    def close(self) -> Future[object]:
        self.closed = True
        return _completed()


def _provider_response(*, expiration: datetime = NOW + timedelta(minutes=15)) -> bytes:
    return json.dumps(
        {
            "credentials": {
                "accessKeyId": TEMPORARY_ACCESS_KEY,
                "secretAccessKey": "s" * 40,
                "sessionToken": "t" * 64,
                "expiration": expiration.isoformat().replace("+00:00", "Z"),
            }
        }
    ).encode()


def _install_crt_fakes(
    monkeypatch: pytest.MonkeyPatch,
    connection: _Connection,
    captured: dict[str, object],
) -> None:
    def create_context(**arguments: object) -> _TlsContext:
        captured.update(arguments)
        return _TlsContext(object())

    class HttpConnection:
        @staticmethod
        def new(**arguments: object) -> Future[object]:
            captured["connection"] = arguments
            return _completed(connection)

    class SocketOptions:
        connect_timeout_ms = 0

    monkeypatch.setattr(
        aws_mtls_transport, "create_client_mtls_context", create_context
    )
    monkeypatch.setattr(
        aws_mtls_transport,
        "io",
        SimpleNamespace(
            EventLoopGroup=lambda _count: object(),
            DefaultHostResolver=lambda _loop: object(),
            ClientBootstrap=lambda _loop, _resolver: object(),
            SocketOptions=SocketOptions,
            InputStream=lambda value: value,
        ),
    )
    monkeypatch.setattr(
        aws_mtls_transport,
        "http",
        SimpleNamespace(
            HttpClientConnection=HttpConnection,
            HttpRequest=lambda **arguments: arguments,
            HttpHeaders=lambda values: values,
        ),
    )


def test_iot_provider_uses_protected_key_and_caches_short_lived_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}
    connection = _Connection(_provider_response())
    _install_crt_fakes(monkeypatch, connection, captured)

    provider = CrtIotCredentialProvider(
        "https:" + "//synthetic.credentials.iot.us-east-1.amazonaws.com",
        role_alias="warehouse-vpc-development-agent-credential",
        device_certificate=b"certificate-memory",
        device_private_key=b"private-key-memory",
        region="us-east-1",
        now=lambda: NOW,
    )
    first = provider.credentials()
    second = provider.credentials()

    assert first is second
    assert captured["device_certificate"] == b"certificate-memory"
    assert captured["device_private_key"] == b"private-key-memory"
    assert connection.request_count == 1
    assert connection.closed
    request = connection.request_value
    assert isinstance(request, dict)
    assert request["method"] == "GET"
    assert request["path"] == (
        "/role-aliases/warehouse-vpc-development-agent-credential/credentials"
    )
    assert "s" * 40 not in repr(first)
    assert "t" * 64 not in repr(first)


def test_iot_provider_rejects_expired_or_overlong_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}
    connection = _Connection(
        _provider_response(expiration=NOW + timedelta(hours=1))
    )
    _install_crt_fakes(monkeypatch, connection, captured)
    provider = CrtIotCredentialProvider(
        "https:" + "//synthetic.credentials.iot.us-east-1.amazonaws.com",
        role_alias="warehouse-vpc-development-agent-credential",
        device_certificate=b"certificate-memory",
        device_private_key=b"private-key-memory",
        region="us-east-1",
        now=lambda: NOW,
    )

    with pytest.raises(RuntimeError, match="response is invalid"):
        provider.credentials()


def test_sigv4_client_binds_request_path_to_certificate_id() -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["request"] = request
        captured["body"] = request.read()
        return httpx.Response(200, content=b'{"ok":true}')

    class Provider:
        def credentials(self) -> IotTemporaryCredentials:
            return IotTemporaryCredentials(
                access_key_id=TEMPORARY_ACCESS_KEY,
                secret_access_key="s" * 40,
                session_token="t" * 64,
                expiration=NOW + timedelta(minutes=15),
            )

    client = SigV4AgentCredentialJsonClient(
        "https:" + "//agent.warehouseproof.com",
        certificate_principal=PRINCIPAL,
        credential_provider=Provider(),
        region="us-east-1",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    status, body = client.post("credential-delivery", b'{"safe":true}')

    assert status == 200
    assert body == b'{"ok":true}'
    request = captured["request"]
    assert isinstance(request, httpx.Request)
    assert request.url.path == (
        f"/api/v1/agent/certificates/{PRINCIPAL}/credential-delivery"
    )
    assert captured["body"] == b'{"safe":true}'
    assert request.headers["authorization"].startswith("AWS4-HMAC-SHA256 ")
    assert request.headers["x-amz-security-token"] == "t" * 64

    with pytest.raises(ValueError, match="operation is not allowed"):
        client.post("human-route", b"{}")  # type: ignore[arg-type]


def test_certificate_principal_is_the_der_sha256_identity() -> None:
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "installation")])
    certificate = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(1)
        .not_valid_before(NOW - timedelta(minutes=1))
        .not_valid_after(NOW + timedelta(days=1))
        .sign(key, hashes.SHA256())
    )
    pem = certificate.public_bytes(serialization.Encoding.PEM)

    assert aws_iot_certificate_principal(pem) == certificate.fingerprint(
        hashes.SHA256()
    ).hex()
