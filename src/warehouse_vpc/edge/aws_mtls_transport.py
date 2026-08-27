"""AWS IoT-authenticated HTTPS transport for camera credentials.

The installation certificate authenticates only to AWS IoT Core. AWS IoT's
credential provider exchanges that certificate for a fifteen-minute,
certificate-scoped IAM session. The session signs the dedicated API Gateway
request with SigV4; MQTT never carries an RTSP secret.
"""

from __future__ import annotations

import io as python_io
import json
import re
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, Protocol
from urllib.parse import quote, urlsplit

import httpx
from awscrt import http, io  # type: ignore[import-untyped]
from botocore.auth import SigV4Auth  # type: ignore[import-untyped]
from botocore.awsrequest import AWSRequest  # type: ignore[import-untyped]
from botocore.credentials import Credentials  # type: ignore[import-untyped]
from cryptography import x509
from cryptography.hazmat.primitives import hashes

from warehouse_vpc.contracts.credentials import (
    CredentialDeliveryRequest,
    CredentialDeliveryResponse,
    CredentialLifecycleRequest,
    CredentialLifecycleResponse,
)
from warehouse_vpc.contracts.envelope import ContractEnvelope
from warehouse_vpc.contracts.errors import SafeContractError
from warehouse_vpc.edge.aws_tls import create_client_mtls_context

_DELIVERY_OPERATION: Literal["credential-delivery"] = "credential-delivery"
_LIFECYCLE_OPERATION: Literal["credential-lifecycle"] = "credential-lifecycle"
_ALLOWED_OPERATIONS = {_DELIVERY_OPERATION, _LIFECYCLE_OPERATION}
_MAX_RESPONSE_BYTES = 120 * 1024
_MAX_CREDENTIAL_RESPONSE_BYTES = 32 * 1024
_CERTIFICATE_PRINCIPAL = re.compile(r"^[0-9a-f]{64}$")
_ROLE_ALIAS = re.compile(r"^[A-Za-z0-9=,@-]{1,128}$")
_ACCESS_KEY = re.compile(r"^[A-Z0-9]{16,128}$")


class AwsIotCredentialTransportError(RuntimeError):
    """The credential boundary failed without exposing provider detail."""


def aws_iot_certificate_principal(device_certificate: bytes) -> str:
    """Derive the AWS IoT certificate ID from the protected public certificate."""

    try:
        certificate = x509.load_pem_x509_certificate(device_certificate)
    except (TypeError, ValueError) as exc:
        raise AwsIotCredentialTransportError(
            "protected device certificate is invalid"
        ) from exc
    return certificate.fingerprint(hashes.SHA256()).hex()


@dataclass(frozen=True, slots=True)
class IotTemporaryCredentials:
    """Memory-only AWS credentials; secret values are excluded from repr."""

    access_key_id: str
    secret_access_key: str = field(repr=False)
    session_token: str = field(repr=False)
    expiration: datetime

    def botocore_credentials(self) -> Credentials:
        return Credentials(
            access_key=self.access_key_id,
            secret_key=self.secret_access_key,
            token=self.session_token,
        )


class TemporaryCredentialProvider(Protocol):
    def credentials(self) -> IotTemporaryCredentials: ...


class AgentCredentialJsonClient(Protocol):
    def post(
        self,
        operation: Literal["credential-delivery", "credential-lifecycle"],
        body: bytes,
    ) -> tuple[int, bytes]: ...


class CrtIotCredentialProvider:
    """Exchange one AWS IoT device certificate for a short-lived IAM session."""

    def __init__(
        self,
        endpoint: str,
        *,
        role_alias: str,
        device_certificate: bytes,
        device_private_key: bytes,
        region: str,
        timeout_seconds: float = 30.0,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        parsed = _https_origin(endpoint, label="AWS IoT credential provider")
        expected_suffix = f".credentials.iot.{region}.amazonaws.com"
        if not parsed.hostname.endswith(expected_suffix):
            raise ValueError("AWS IoT credential provider endpoint is invalid")
        if _ROLE_ALIAS.fullmatch(role_alias) is None:
            raise ValueError("AWS IoT credential role alias is invalid")
        if (
            isinstance(timeout_seconds, bool)
            or timeout_seconds <= 0
            or timeout_seconds > 120
        ):
            raise ValueError("AWS IoT credential timeout is invalid")
        self._tls_context = create_client_mtls_context(
            device_certificate=device_certificate,
            device_private_key=device_private_key,
        )
        event_loop = io.EventLoopGroup(1)
        resolver = io.DefaultHostResolver(event_loop)
        self._bootstrap = io.ClientBootstrap(event_loop, resolver)
        self._host = parsed.hostname
        self._path = f"/role-aliases/{quote(role_alias, safe='=,@-')}/credentials"
        self._timeout = timeout_seconds
        self._now = now or (lambda: datetime.now(UTC))
        self._cached: IotTemporaryCredentials | None = None
        self._lock = threading.Lock()

    def credentials(self) -> IotTemporaryCredentials:
        with self._lock:
            now = self._now()
            if (
                self._cached is not None
                and self._cached.expiration - now > timedelta(minutes=1)
            ):
                return self._cached
            status, body = self._request()
            if status != 200:
                raise AwsIotCredentialTransportError(
                    "AWS IoT device authorization is unavailable"
                )
            self._cached = _parse_temporary_credentials(body, now=now)
            return self._cached

    def _request(self) -> tuple[int, bytes]:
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
            raise AwsIotCredentialTransportError(
                "AWS IoT device authorization is unavailable"
            ) from None

        status: list[int] = []
        response_body = bytearray()

        def on_response(*, status_code: int, **_: Any) -> None:
            status.append(status_code)

        def on_body(*, chunk: Any, **_: Any) -> None:
            response_body.extend(bytes(chunk))
            if len(response_body) > _MAX_CREDENTIAL_RESPONSE_BYTES:
                raise AwsIotCredentialTransportError(
                    "AWS IoT authorization response is too large"
                )

        request = http.HttpRequest(
            method="GET",
            path=self._path,
            headers=http.HttpHeaders(
                [
                    ("Host", self._host),
                    ("Accept", "application/json"),
                    ("Content-Length", "0"),
                ]
            ),
            body_stream=io.InputStream(python_io.BytesIO(b"")),
        )
        try:
            stream = connection.request(
                request, on_response=on_response, on_body=on_body
            )
            stream.activate()
            stream.completion_future.result(timeout=self._timeout)
        except Exception:  # noqa: BLE001 - CRT failures have provider-specific types.
            raise AwsIotCredentialTransportError(
                "AWS IoT device authorization is unavailable"
            ) from None
        finally:
            try:
                connection.close().result(timeout=self._timeout)
            except Exception:  # noqa: BLE001, S110 - preserve the request outcome.
                pass
        if len(status) != 1 or not 100 <= status[0] <= 599:
            raise AwsIotCredentialTransportError(
                "AWS IoT authorization response is invalid"
            )
        return status[0], bytes(response_body)


class SigV4AgentCredentialJsonClient:
    """Sign only the certificate-bound credential routes with temporary IAM."""

    def __init__(
        self,
        endpoint: str,
        *,
        certificate_principal: str,
        credential_provider: TemporaryCredentialProvider,
        region: str,
        timeout_seconds: float = 30.0,
        client: httpx.Client | None = None,
    ) -> None:
        parsed = _https_origin(endpoint, label="agent credential endpoint")
        if _CERTIFICATE_PRINCIPAL.fullmatch(certificate_principal) is None:
            raise ValueError("AWS IoT certificate principal is invalid")
        if (
            isinstance(timeout_seconds, bool)
            or timeout_seconds <= 0
            or timeout_seconds > 120
        ):
            raise ValueError("agent credential timeout is invalid")
        self._endpoint = endpoint.rstrip("/")
        self._host = parsed.hostname
        self._certificate_principal = certificate_principal
        self._credential_provider = credential_provider
        self._region = region
        self._client = client or httpx.Client(
            timeout=timeout_seconds,
            follow_redirects=False,
            trust_env=False,
        )

    def post(
        self,
        operation: Literal["credential-delivery", "credential-lifecycle"],
        body: bytes,
    ) -> tuple[int, bytes]:
        if operation not in _ALLOWED_OPERATIONS:
            raise ValueError("agent credential operation is not allowed")
        if not isinstance(body, bytes) or not body or len(body) > 120 * 1024:
            raise ValueError("agent credential request is invalid")
        path = (
            f"/api/v1/agent/certificates/{self._certificate_principal}/{operation}"
        )
        url = f"{self._endpoint}{path}"
        temporary = self._credential_provider.credentials()
        request = AWSRequest(
            method="POST",
            url=url,
            data=body,
            headers={
                "Host": self._host,
                "Accept": "application/json",
                "Content-Type": "application/json",
            },
        )
        SigV4Auth(
            temporary.botocore_credentials(), "execute-api", self._region
        ).add_auth(request)
        headers = {str(key): str(value) for key, value in request.headers.items()}
        try:
            response = self._client.post(url, content=body, headers=headers)
        except httpx.HTTPError:
            raise AwsIotCredentialTransportError(
                "agent credential request is unavailable"
            ) from None
        if len(response.content) > _MAX_RESPONSE_BYTES:
            raise AwsIotCredentialTransportError(
                "agent credential response is too large"
            )
        return response.status_code, response.content


@dataclass(frozen=True, slots=True)
class AwsIotCredentialTransport:
    client: AgentCredentialJsonClient

    def deliver(
        self, request: ContractEnvelope[CredentialDeliveryRequest]
    ) -> CredentialDeliveryResponse:
        status, body = self.client.post(
            _DELIVERY_OPERATION, request.canonical_bytes()
        )
        self._require_success(status, body)
        try:
            return CredentialDeliveryResponse.model_validate_json(body)
        except (TypeError, ValueError):
            raise AwsIotCredentialTransportError(
                "agent credential response is invalid"
            ) from None

    def reconcile(
        self, request: ContractEnvelope[CredentialLifecycleRequest]
    ) -> CredentialLifecycleResponse:
        status, body = self.client.post(
            _LIFECYCLE_OPERATION, request.canonical_bytes()
        )
        self._require_success(status, body)
        try:
            return CredentialLifecycleResponse.model_validate_json(body)
        except (TypeError, ValueError):
            raise AwsIotCredentialTransportError(
                "agent credential response is invalid"
            ) from None

    @staticmethod
    def _require_success(status: int, body: bytes) -> None:
        if 200 <= status < 300:
            return
        try:
            safe = SafeContractError.model_validate_json(body)
        except (TypeError, ValueError):
            raise AwsIotCredentialTransportError(
                "agent credential endpoint is unavailable"
            ) from None
        raise AwsIotCredentialTransportError(safe.code.value)


def _https_origin(value: str, *, label: str) -> Any:
    parsed = urlsplit(value)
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
        raise ValueError(f"{label} must be an HTTPS origin")
    return parsed


def _parse_temporary_credentials(
    body: bytes, *, now: datetime
) -> IotTemporaryCredentials:
    try:
        payload = json.loads(body)
        if not isinstance(payload, Mapping) or set(payload) != {"credentials"}:
            raise ValueError("unexpected credential response")
        values = payload["credentials"]
        if not isinstance(values, Mapping) or set(values) != {
            "accessKeyId",
            "secretAccessKey",
            "sessionToken",
            "expiration",
        }:
            raise ValueError("unexpected credential response")
        access_key = values["accessKeyId"]
        secret_key = values["secretAccessKey"]
        token = values["sessionToken"]
        expiration_value = values["expiration"]
        if not all(isinstance(item, str) for item in (access_key, secret_key, token)):
            raise ValueError("invalid credential response")
        if not isinstance(expiration_value, str):
            raise TypeError("invalid credential response")
        expiration = datetime.fromisoformat(expiration_value)
    except (KeyError, TypeError, ValueError) as exc:
        raise AwsIotCredentialTransportError(
            "AWS IoT authorization response is invalid"
        ) from exc
    if (
        expiration.tzinfo is None
        or _ACCESS_KEY.fullmatch(access_key) is None
        or not 16 <= len(secret_key) <= 256
        or not 16 <= len(token) <= 8192
        or expiration <= now + timedelta(seconds=30)
        or expiration > now + timedelta(minutes=20)
    ):
        raise AwsIotCredentialTransportError(
            "AWS IoT authorization response is invalid"
        )
    return IotTemporaryCredentials(
        access_key_id=access_key,
        secret_access_key=secret_key,
        session_token=token,
        expiration=expiration,
    )


__all__ = [
    "AgentCredentialJsonClient",
    "AwsIotCredentialTransport",
    "AwsIotCredentialTransportError",
    "CrtIotCredentialProvider",
    "IotTemporaryCredentials",
    "SigV4AgentCredentialJsonClient",
    "TemporaryCredentialProvider",
    "aws_iot_certificate_principal",
]
