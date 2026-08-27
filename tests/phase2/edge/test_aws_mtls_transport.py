"""P2-028 protected device-certificate HTTPS transport tests."""

from __future__ import annotations

from concurrent.futures import Future
from types import SimpleNamespace
from typing import Any

import pytest

from warehouse_vpc.edge import aws_mtls_transport
from warehouse_vpc.edge.aws_mtls_transport import CrtMutualTlsJsonClient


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
    def __init__(self, on_response: Any, on_body: Any) -> None:
        self._on_response = on_response
        self._on_body = on_body
        self.completion_future = _completed()

    def activate(self) -> None:
        self._on_response(status_code=200)
        self._on_body(chunk=b'{"ok":true}')


class _Connection:
    def __init__(self) -> None:
        self.request_value: object | None = None
        self.closed = False

    def request(self, request: object, *, on_response: Any, on_body: Any) -> _Stream:
        self.request_value = request
        return _Stream(on_response, on_body)

    def close(self) -> Future[object]:
        self.closed = True
        return _completed()


def test_crt_client_passes_key_material_to_platform_tls_factory(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}
    connection = _Connection()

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
        aws_mtls_transport,
        "create_client_mtls_context",
        create_context,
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

    client = CrtMutualTlsJsonClient(
        "https:" + "//agent.warehouseproof.com",
        device_certificate=b"certificate-memory",
        device_private_key=b"private-key-memory",
    )
    status, body = client.post("/api/v1/agent/credential-delivery", b"{}")

    assert captured["device_certificate"] == b"certificate-memory"
    assert captured["device_private_key"] == b"private-key-memory"
    assert status == 200
    assert body == b'{"ok":true}'
    assert connection.closed


def test_crt_client_rejects_unapproved_path_before_network(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        aws_mtls_transport,
        "create_client_mtls_context",
        lambda **_: _TlsContext(object()),
    )
    monkeypatch.setattr(
        aws_mtls_transport,
        "io",
        SimpleNamespace(
            EventLoopGroup=lambda _count: object(),
            DefaultHostResolver=lambda _loop: object(),
            ClientBootstrap=lambda _loop, _resolver: object(),
        ),
    )
    client = CrtMutualTlsJsonClient(
        "https:" + "//agent.warehouseproof.com",
        device_certificate=b"certificate-memory",
        device_private_key=b"private-key-memory",
    )

    with pytest.raises(ValueError, match="path is not allowed"):
        client.post("/api/v1/human", b"{}")
