"""Protected device-certificate HTTPS transport for camera credentials."""

from __future__ import annotations

import io as python_io
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.parse import urlsplit

from awscrt import http, io  # type: ignore[import-untyped]

from warehouse_vpc.contracts.credentials import (
    CredentialDeliveryRequest,
    CredentialDeliveryResponse,
    CredentialLifecycleRequest,
    CredentialLifecycleResponse,
)
from warehouse_vpc.contracts.envelope import ContractEnvelope
from warehouse_vpc.contracts.errors import SafeContractError
from warehouse_vpc.edge.aws_tls import create_client_mtls_context

_DELIVERY_PATH = "/api/v1/agent/credential-delivery"
_LIFECYCLE_PATH = "/api/v1/agent/credential-lifecycle"
_MAX_RESPONSE_BYTES = 120 * 1024


class AwsMutualTlsTransportError(RuntimeError):
    """The credential HTTPS boundary failed without exposing provider detail."""


class MutualTlsJsonTransport(Protocol):
    def post(self, path: str, body: bytes) -> tuple[int, bytes]: ...


class CrtMutualTlsJsonClient:
    """Use the protected certificate/private key without a plaintext key file."""

    def __init__(
        self,
        endpoint: str,
        *,
        device_certificate: bytes,
        device_private_key: bytes,
        timeout_seconds: float = 30.0,
    ) -> None:
        parsed = urlsplit(endpoint)
        if (
            parsed.scheme != "https"
            or parsed.hostname is None
            or parsed.username is not None
            or parsed.password is not None
            or parsed.port not in (None, 443)
            or parsed.path not in ("", "/")
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("agent credential endpoint must be an HTTPS origin")
        if (
            isinstance(timeout_seconds, bool)
            or timeout_seconds <= 0
            or timeout_seconds > 120
        ):
            raise ValueError("agent credential timeout is invalid")
        self._tls_context = create_client_mtls_context(
            device_certificate=device_certificate,
            device_private_key=device_private_key,
        )
        event_loop = io.EventLoopGroup(1)
        resolver = io.DefaultHostResolver(event_loop)
        self._bootstrap = io.ClientBootstrap(event_loop, resolver)
        self._host = parsed.hostname
        self._timeout = timeout_seconds

    def post(self, path: str, body: bytes) -> tuple[int, bytes]:
        if path not in {_DELIVERY_PATH, _LIFECYCLE_PATH}:
            raise ValueError("agent credential path is not allowed")
        if not isinstance(body, bytes) or not body or len(body) > 120 * 1024:
            raise ValueError("agent credential request is invalid")
        tls_connection_options = self._tls_context.new_connection_options()
        tls_connection_options.set_server_name(self._host)
        tls_connection_options.set_alpn_list(["http/1.1"])
        socket_options = io.SocketOptions()
        socket_options.connect_timeout_ms = round(self._timeout * 1_000)
        try:
            connection = http.HttpClientConnection.new(
                host_name=self._host,
                port=443,
                bootstrap=self._bootstrap,
                socket_options=socket_options,
                tls_connection_options=tls_connection_options,
            ).result(timeout=self._timeout)
        except Exception:  # noqa: BLE001 - CRT failures have provider-specific types.
            raise AwsMutualTlsTransportError(
                "agent credential connection is unavailable"
            ) from None

        status: list[int] = []
        response_body = bytearray()

        def on_response(*, status_code: int, **_: Any) -> None:
            status.append(status_code)

        def on_body(*, chunk: Any, **_: Any) -> None:
            response_body.extend(bytes(chunk))
            if len(response_body) > _MAX_RESPONSE_BYTES:
                raise AwsMutualTlsTransportError(
                    "agent credential response is too large"
                )

        request = http.HttpRequest(
            method="POST",
            path=path,
            headers=http.HttpHeaders(
                [
                    ("Host", self._host),
                    ("Accept", "application/json"),
                    ("Content-Type", "application/json"),
                    ("Content-Length", str(len(body))),
                ]
            ),
            body_stream=io.InputStream(python_io.BytesIO(body)),
        )
        try:
            stream = connection.request(
                request, on_response=on_response, on_body=on_body
            )
            stream.activate()
            stream.completion_future.result(timeout=self._timeout)
        except Exception:  # noqa: BLE001 - CRT failures have provider-specific types.
            raise AwsMutualTlsTransportError(
                "agent credential request is unavailable"
            ) from None
        finally:
            try:
                connection.close().result(timeout=self._timeout)
            except Exception:  # noqa: BLE001, S110 - preserve the request outcome.
                pass
        if len(status) != 1 or not 100 <= status[0] <= 599:
            raise AwsMutualTlsTransportError("agent credential response is invalid")
        return status[0], bytes(response_body)


@dataclass(frozen=True, slots=True)
class CrtCredentialTransport:
    client: MutualTlsJsonTransport

    def deliver(
        self, request: ContractEnvelope[CredentialDeliveryRequest]
    ) -> CredentialDeliveryResponse:
        status, body = self.client.post(_DELIVERY_PATH, request.canonical_bytes())
        self._require_success(status, body)
        try:
            return CredentialDeliveryResponse.model_validate_json(body)
        except (TypeError, ValueError):
            raise AwsMutualTlsTransportError(
                "agent credential response is invalid"
            ) from None

    def reconcile(
        self, request: ContractEnvelope[CredentialLifecycleRequest]
    ) -> CredentialLifecycleResponse:
        status, body = self.client.post(_LIFECYCLE_PATH, request.canonical_bytes())
        self._require_success(status, body)
        try:
            return CredentialLifecycleResponse.model_validate_json(body)
        except (TypeError, ValueError):
            raise AwsMutualTlsTransportError(
                "agent credential response is invalid"
            ) from None

    @staticmethod
    def _require_success(status: int, body: bytes) -> None:
        if 200 <= status < 300:
            return
        try:
            safe = SafeContractError.model_validate_json(body)
        except (TypeError, ValueError):
            raise AwsMutualTlsTransportError(
                "agent credential endpoint is unavailable"
            ) from None
        raise AwsMutualTlsTransportError(safe.code.value)


__all__ = [
    "AwsMutualTlsTransportError",
    "CrtCredentialTransport",
    "CrtMutualTlsJsonClient",
    "MutualTlsJsonTransport",
]
