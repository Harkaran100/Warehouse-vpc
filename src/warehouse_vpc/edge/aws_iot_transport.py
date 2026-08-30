"""Protected mTLS AWS IoT request/reply and bounded S3 upload adapters."""

from __future__ import annotations

import base64
import hashlib
import re
import threading
import time
import weakref
from concurrent.futures import Future
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Protocol, cast

import httpx
from awscrt import io, mqtt  # type: ignore[import-untyped]

from warehouse_vpc.contracts.agent_transport import (
    AgentTransportRequest,
    AgentTransportResponse,
    AgentUploadGrant,
)
from warehouse_vpc.contracts.canonical import JsonValue, canonical_bytes, parse_json_strict
from warehouse_vpc.contracts.configuration import (
    ConfigurationAcknowledgement,
    ConfigurationAcknowledgementResponse,
    ConfigurationPollRequest,
    ConfigurationPollResponse,
)
from warehouse_vpc.contracts.envelope import ContractEnvelope
from warehouse_vpc.contracts.errors import RetryDisposition, SafeContractError
from warehouse_vpc.contracts.health import HeartbeatObservation
from warehouse_vpc.contracts.identity import IdentityKind, require_identity
from warehouse_vpc.contracts.live import (
    LiveCameraStatusDelivery,
    LiveShadowConfigurationPollRequest,
    LiveShadowConfigurationPollResponse,
    SetupOperationPollRequest,
    SetupOperationPollResponse,
    SetupOperationResultDelivery,
    SetupSnapshotManifest,
    SetupSnapshotManifestAcknowledgement,
    SetupSnapshotUploadAcknowledgement,
    SetupSnapshotUploadCompletion,
)
from warehouse_vpc.contracts.model import ContractModel
from warehouse_vpc.contracts.synchronization import (
    EventLifecycle,
    EventLifecycleAcknowledgement,
    EvidenceManifest,
    EvidenceManifestAcknowledgement,
    EvidenceUploadCompletion,
    EvidenceUploadCompletionAcknowledgement,
)
from warehouse_vpc.edge.aws_tls import create_client_mtls_context
from warehouse_vpc.edge.outbox_sync import (
    EdgeOutboxSyncError,
    EvidenceManifestAuthorization,
    EvidenceUploadGrant,
)
from warehouse_vpc.edge.setup_snapshot import SetupSnapshotAuthorization

_ENDPOINT = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$")
_VERSION_ID = re.compile(r"^[^\x00-\x1f\x7f]{1,1024}$")
_MAX_REQUEST_BYTES = 120 * 1024
_MAX_RESPONSE_BYTES = 120 * 1024


class AwsIotTransportError(RuntimeError):
    """The paired broker boundary failed without exposing provider detail."""


class AwsIotTransportRejected(AwsIotTransportError):
    """The cloud returned one allowlisted safe contract error."""

    def __init__(self, error: SafeContractError) -> None:
        self.error = error
        self.failure_code = error.code.value
        self.retryable = error.retry_disposition is RetryDisposition.RETRYABLE
        super().__init__(error.code.value)


class _MqttConnection(Protocol):
    def connect(self) -> Future[dict[str, Any]]: ...

    def subscribe(
        self, topic: str, qos: mqtt.QoS, callback: Any = None
    ) -> tuple[Future[dict[str, Any]], int]: ...

    def publish(
        self, topic: str, payload: bytes, qos: mqtt.QoS, retain: bool = False
    ) -> tuple[Future[dict[str, Any]], int]: ...

    def resubscribe_existing_topics(
        self,
    ) -> tuple[Future[dict[str, Any]], int]: ...

    def disconnect(self) -> Future[dict[str, Any]]: ...


class AwsIotRequestReplyChannel:
    """One serialized, correlated channel for an exact paired installation."""

    def __init__(
        self,
        *,
        installation_id: str,
        connection: _MqttConnection,
        response_timeout_seconds: float = 30.0,
    ) -> None:
        self._installation_id = require_identity(installation_id, IdentityKind.AGENT_INSTALLATION)
        if (
            isinstance(response_timeout_seconds, bool)
            or response_timeout_seconds <= 0
            or response_timeout_seconds > 120
        ):
            raise ValueError("AWS IoT response timeout is invalid")
        self._connection = connection
        self._timeout = response_timeout_seconds
        self._request_topic = f"warehouse-vpc/v1/{installation_id}/requests"
        self._response_topic = f"warehouse-vpc/v1/{installation_id}/responses"
        self._condition = threading.Condition()
        self._request_lock = threading.Lock()
        self._responses: dict[str, AgentTransportResponse] = {}
        self._invalid_response_generation = 0
        self._interruption_generation = 0
        self._awaiting_message_id: str | None = None
        self._connected = False
        self._subscription_ready = False

    @classmethod
    def from_mtls_credentials(
        cls,
        *,
        endpoint: str,
        installation_id: str,
        client_id: str,
        device_certificate: bytes,
        device_private_key: bytes,
        response_timeout_seconds: float = 30.0,
    ) -> AwsIotRequestReplyChannel:
        if _ENDPOINT.fullmatch(endpoint) is None or ".." in endpoint:
            raise ValueError("AWS IoT endpoint is invalid")
        client_identity = require_identity(client_id, IdentityKind.AGENT_INSTALLATION)
        tls_context = create_client_mtls_context(
            device_certificate=device_certificate,
            device_private_key=device_private_key,
        )
        event_loop = io.EventLoopGroup(1)
        resolver = io.DefaultHostResolver(event_loop)
        bootstrap = io.ClientBootstrap(event_loop, resolver)
        client = mqtt.Client(bootstrap=bootstrap, tls_ctx=tls_context)
        channel_ref: weakref.ReferenceType[AwsIotRequestReplyChannel] | None = None

        def on_connection_interrupted(**_: Any) -> None:
            channel = None if channel_ref is None else channel_ref()
            if channel is not None:
                channel._on_connection_interrupted()

        def on_connection_resumed(
            connection: _MqttConnection,
            return_code: mqtt.ConnectReturnCode,
            session_present: bool,
            **_: Any,
        ) -> None:
            channel = None if channel_ref is None else channel_ref()
            if channel is not None:
                channel._on_connection_resumed(
                    connection=connection,
                    return_code=return_code,
                    session_present=session_present,
                )

        connection = mqtt.Connection(
            client=client,
            host_name=endpoint,
            port=8883,
            client_id=client_identity,
            clean_session=True,
            on_connection_interrupted=on_connection_interrupted,
            on_connection_resumed=on_connection_resumed,
            keep_alive_secs=60,
            ping_timeout_ms=5_000,
            protocol_operation_timeout_ms=30_000,
            reconnect_min_timeout_secs=1,
            reconnect_max_timeout_secs=30,
        )
        channel = cls(
            installation_id=installation_id,
            connection=cast(_MqttConnection, connection),
            response_timeout_seconds=response_timeout_seconds,
        )
        channel_ref = weakref.ref(channel)
        return channel

    def connect(self) -> None:
        if self._connected:
            return
        try:
            self._connection.connect().result(timeout=self._timeout)
            future, _ = self._connection.subscribe(
                self._response_topic,
                mqtt.QoS.AT_LEAST_ONCE,
                callback=self._on_message,
            )
            result = future.result(timeout=self._timeout)
            if result.get("qos") != mqtt.QoS.AT_LEAST_ONCE:
                raise AwsIotTransportError("AWS IoT response subscription was not admitted")
        except AwsIotTransportError:
            self._disconnect_after_failed_connect()
            raise
        except Exception:  # noqa: BLE001 - CRT failures have provider-specific types.
            self._disconnect_after_failed_connect()
            raise AwsIotTransportError("AWS IoT connection is unavailable") from None
        with self._condition:
            self._connected = True
            self._subscription_ready = True
            self._condition.notify_all()

    def _on_connection_interrupted(self) -> None:
        """Fail current work promptly while the broker connection is absent."""

        with self._condition:
            if not self._connected:
                return
            self._subscription_ready = False
            self._interruption_generation += 1
            self._condition.notify_all()

    def _on_connection_resumed(
        self,
        *,
        connection: _MqttConnection,
        return_code: mqtt.ConnectReturnCode,
        session_present: bool,
    ) -> None:
        """Restore the exact response subscription after a clean-session reconnect."""

        if return_code != mqtt.ConnectReturnCode.ACCEPTED:
            return
        with self._condition:
            if not self._connected:
                return
            interruption_generation = self._interruption_generation
        if session_present:
            self._mark_subscription_ready(interruption_generation)
            return
        try:
            future, _ = connection.resubscribe_existing_topics()
            future.add_done_callback(
                lambda completed: self._on_resubscribe_complete(
                    completed,
                    interruption_generation,
                )
            )
        except Exception:  # noqa: BLE001 - a later reconnect/restart remains safe.
            return

    def _on_resubscribe_complete(
        self,
        future: Future[dict[str, Any]],
        interruption_generation: int,
    ) -> None:
        try:
            result = future.result()
            topics = result.get("topics")
            if not isinstance(topics, list) or not any(
                isinstance(item, tuple)
                and len(item) == 2
                and item[0] == self._response_topic
                and item[1] == mqtt.QoS.AT_LEAST_ONCE
                for item in topics
            ):
                return
        except Exception:  # noqa: BLE001 - keep the channel unavailable and fail closed.
            return
        self._mark_subscription_ready(interruption_generation)

    def _mark_subscription_ready(self, interruption_generation: int) -> None:
        with self._condition:
            if (
                not self._connected
                or interruption_generation != self._interruption_generation
            ):
                return
            self._subscription_ready = True
            self._condition.notify_all()

    def _disconnect_after_failed_connect(self) -> None:
        try:
            self._connection.disconnect().result(timeout=self._timeout)
        except Exception:  # noqa: BLE001, S110 - preserve the admission failure.
            pass

    def close(self) -> None:
        with self._condition:
            if not self._connected:
                return
            self._connected = False
            self._subscription_ready = False
            self._interruption_generation += 1
            self._condition.notify_all()
        try:
            self._connection.disconnect().result(timeout=self._timeout)
        except Exception:  # noqa: BLE001 - CRT failures have provider-specific types.
            raise AwsIotTransportError("AWS IoT disconnect did not complete") from None
        finally:
            with self._condition:
                self._connected = False
                self._subscription_ready = False

    def exchange[
        RequestT: ContractModel,
        ResponseT: ContractModel,
    ](
        self,
        request: ContractEnvelope[RequestT],
        response_type: type[ResponseT] | None,
        *,
        action: Literal["EXECUTE", "RECONCILE_EVIDENCE"] = "EXECUTE",
    ) -> ContractEnvelope[ResponseT] | None:
        if not self._connected:
            raise AwsIotTransportError("AWS IoT channel is not connected")
        frame = AgentTransportRequest(
            action=action,
            envelope=cast(dict[str, JsonValue], request.model_dump(mode="json")),
        )
        wire = canonical_bytes(cast(JsonValue, frame.model_dump(mode="json")))
        if len(wire) > _MAX_REQUEST_BYTES:
            raise AwsIotTransportError("AWS IoT request is too large")
        with self._request_lock:
            with self._condition:
                if not self._connected or not self._subscription_ready:
                    raise AwsIotTransportError("AWS IoT response subscription is unavailable")
                invalid_before = self._invalid_response_generation
                interruption_before = self._interruption_generation
                self._responses.pop(request.message_id, None)
                self._awaiting_message_id = request.message_id
            try:
                published, _ = self._connection.publish(
                    self._request_topic,
                    wire,
                    mqtt.QoS.AT_LEAST_ONCE,
                    retain=False,
                )
                published.result(timeout=self._timeout)
            except Exception:  # noqa: BLE001 - CRT failures have provider-specific types.
                with self._condition:
                    self._awaiting_message_id = None
                raise AwsIotTransportError("AWS IoT request publication is unavailable") from None
            try:
                response = self._await_response(
                    request.message_id,
                    invalid_before,
                    interruption_before,
                )
            finally:
                with self._condition:
                    self._awaiting_message_id = None
        if response.status == "FAILED":
            assert response.error is not None
            raise AwsIotTransportRejected(response.error)
        if response_type is None:
            if (
                response.envelope is not None
                or response.upload_grant is not None
                or response.object_version_id is not None
            ):
                raise AwsIotTransportError("AWS IoT response is invalid")
            return None
        if (
            response.envelope is None
            or response.upload_grant is not None
            or response.object_version_id is not None
        ):
            raise AwsIotTransportError("AWS IoT response is invalid")
        try:
            return ContractEnvelope[response_type].model_validate(response.envelope)  # type: ignore[valid-type]
        except (TypeError, ValueError):
            raise AwsIotTransportError("AWS IoT response is invalid") from None

    def raw_exchange[RequestT: ContractModel](
        self,
        request: ContractEnvelope[RequestT],
        *,
        action: Literal["EXECUTE", "RECONCILE_EVIDENCE"] = "EXECUTE",
    ) -> AgentTransportResponse:
        """Exchange when the transport carries a grant or reconciliation fact."""

        if not self._connected:
            raise AwsIotTransportError("AWS IoT channel is not connected")
        frame = AgentTransportRequest(
            action=action,
            envelope=cast(dict[str, JsonValue], request.model_dump(mode="json")),
        )
        wire = canonical_bytes(cast(JsonValue, frame.model_dump(mode="json")))
        if len(wire) > _MAX_REQUEST_BYTES:
            raise AwsIotTransportError("AWS IoT request is too large")
        with self._request_lock:
            with self._condition:
                if not self._connected or not self._subscription_ready:
                    raise AwsIotTransportError("AWS IoT response subscription is unavailable")
                invalid_before = self._invalid_response_generation
                interruption_before = self._interruption_generation
                self._responses.pop(request.message_id, None)
                self._awaiting_message_id = request.message_id
            try:
                published, _ = self._connection.publish(
                    self._request_topic, wire, mqtt.QoS.AT_LEAST_ONCE, retain=False
                )
                published.result(timeout=self._timeout)
            except Exception:  # noqa: BLE001 - CRT failures have provider-specific types.
                with self._condition:
                    self._awaiting_message_id = None
                raise AwsIotTransportError("AWS IoT request publication is unavailable") from None
            try:
                response = self._await_response(
                    request.message_id,
                    invalid_before,
                    interruption_before,
                )
            finally:
                with self._condition:
                    self._awaiting_message_id = None
        if response.status == "FAILED":
            assert response.error is not None
            raise AwsIotTransportRejected(response.error)
        return response

    def _on_message(self, *, topic: str, payload: bytes, **_: Any) -> None:
        with self._condition:
            if self._awaiting_message_id is None:
                return
            try:
                if topic != self._response_topic or len(payload) > _MAX_RESPONSE_BYTES:
                    raise ValueError("response topic is invalid")
                document = parse_json_strict(payload)
                response = AgentTransportResponse.model_validate(document)
                if response.request_message_id != self._awaiting_message_id:
                    return
                prior = self._responses.get(response.request_message_id)
                if prior is not None and prior != response:
                    raise ValueError("response correlation conflicts")
                self._responses[response.request_message_id] = response
            except (TypeError, ValueError):
                self._invalid_response_generation += 1
            self._condition.notify_all()

    def _await_response(
        self,
        message_id: str,
        invalid_before: int,
        interruption_before: int,
    ) -> AgentTransportResponse:
        deadline = time.monotonic() + self._timeout
        with self._condition:
            while message_id not in self._responses:
                if self._invalid_response_generation != invalid_before:
                    raise AwsIotTransportError("AWS IoT response is invalid")
                if self._interruption_generation != interruption_before:
                    raise AwsIotTransportError("AWS IoT connection was interrupted")
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise AwsIotTransportError("AWS IoT response timed out")
                self._condition.wait(remaining)
            return self._responses.pop(message_id)


@dataclass(frozen=True, slots=True)
class MqttConfigurationTransport:
    channel: AwsIotRequestReplyChannel

    def poll(
        self, request: ContractEnvelope[ConfigurationPollRequest]
    ) -> ContractEnvelope[ConfigurationPollResponse]:
        response = self.channel.exchange(request, ConfigurationPollResponse)
        assert response is not None
        return response


@dataclass(frozen=True, slots=True)
class MqttConfigurationAcknowledgementTransport:
    channel: AwsIotRequestReplyChannel

    def acknowledge(
        self, request: ContractEnvelope[ConfigurationAcknowledgement]
    ) -> ContractEnvelope[ConfigurationAcknowledgementResponse]:
        response = self.channel.exchange(request, ConfigurationAcknowledgementResponse)
        assert response is not None
        return response


@dataclass(frozen=True, slots=True)
class MqttSetupOperationTransport:
    channel: AwsIotRequestReplyChannel

    def poll(
        self, request: ContractEnvelope[SetupOperationPollRequest]
    ) -> ContractEnvelope[SetupOperationPollResponse]:
        response = self.channel.exchange(request, SetupOperationPollResponse)
        assert response is not None
        return response

    def report_result(self, request: ContractEnvelope[SetupOperationResultDelivery]) -> None:
        self.channel.exchange(request, None)


@dataclass(frozen=True, slots=True)
class MqttLiveConfigurationTransport:
    channel: AwsIotRequestReplyChannel

    def poll(
        self, request: ContractEnvelope[LiveShadowConfigurationPollRequest]
    ) -> ContractEnvelope[LiveShadowConfigurationPollResponse]:
        response = self.channel.exchange(request, LiveShadowConfigurationPollResponse)
        assert response is not None
        return response


@dataclass(frozen=True, slots=True)
class MqttLiveStatusTransport:
    channel: AwsIotRequestReplyChannel

    def report(self, request: ContractEnvelope[LiveCameraStatusDelivery]) -> None:
        self.channel.exchange(request, None)


@dataclass(slots=True)
class MqttSetupSnapshotTransport:
    channel: AwsIotRequestReplyChannel
    http_client: httpx.Client = field(
        default_factory=lambda: httpx.Client(
            timeout=60.0,
            follow_redirects=False,
            trust_env=False,
        ),
        repr=False,
    )

    def authorize(
        self, request: ContractEnvelope[SetupSnapshotManifest]
    ) -> SetupSnapshotAuthorization:
        response = self.channel.raw_exchange(request)
        if (
            response.envelope is None
            or response.upload_grant is None
            or response.object_version_id is not None
        ):
            raise AwsIotTransportError("setup snapshot authorization is invalid")
        try:
            acknowledgement = ContractEnvelope[
                SetupSnapshotManifestAcknowledgement
            ].model_validate(response.envelope)
        except (TypeError, ValueError):
            raise AwsIotTransportError(
                "setup snapshot authorization is invalid"
            ) from None
        return SetupSnapshotAuthorization(acknowledgement, response.upload_grant)

    def upload(self, grant: EvidenceUploadGrant, content: bytes) -> str:
        if not isinstance(grant, AgentUploadGrant) or grant.operation != "PUT":
            raise AwsIotTransportError("setup snapshot grant is invalid")
        expected_checksum = base64.b64encode(hashlib.sha256(content).digest()).decode(
            "ascii"
        )
        if (
            grant.required_headers.get("Content-Length") != str(len(content))
            or grant.required_headers.get("Content-Type") != "image/jpeg"
            or grant.required_headers.get("x-amz-checksum-sha256")
            != expected_checksum
        ):
            raise AwsIotTransportError("setup snapshot grant is invalid")
        try:
            response = self.http_client.put(
                grant.url_string,
                headers=grant.required_headers,
                content=content,
            )
        except httpx.HTTPError:
            raise AwsIotTransportError("setup snapshot upload is unavailable") from None
        if response.status_code < 200 or response.status_code >= 300:
            raise AwsIotTransportError("setup snapshot upload is unavailable")
        raw_version_id = response.headers.get("x-amz-version-id", "")
        version_id = raw_version_id if isinstance(raw_version_id, str) else ""
        if _VERSION_ID.fullmatch(version_id) is None:
            raise AwsIotTransportError("setup snapshot upload is ambiguous")
        return version_id

    def reconcile(self, request: ContractEnvelope[SetupSnapshotManifest]) -> str | None:
        response = self.channel.raw_exchange(
            request,
            action="RECONCILE_EVIDENCE",
        )
        if response.envelope is not None or response.upload_grant is not None:
            raise AwsIotTransportError("setup snapshot reconciliation is invalid")
        return response.object_version_id

    def complete(
        self, request: ContractEnvelope[SetupSnapshotUploadCompletion]
    ) -> ContractEnvelope[SetupSnapshotUploadAcknowledgement]:
        response = self.channel.exchange(request, SetupSnapshotUploadAcknowledgement)
        assert response is not None
        return response


@dataclass(frozen=True, slots=True)
class MqttHeartbeatTransport:
    channel: AwsIotRequestReplyChannel

    def __call__(self, request: ContractEnvelope[HeartbeatObservation]) -> None:
        self.channel.exchange(request, None)


@dataclass(slots=True)
class MqttEdgeOutboxTransport:
    channel: AwsIotRequestReplyChannel
    http_client: httpx.Client = field(
        default_factory=lambda: httpx.Client(
            timeout=60.0,
            follow_redirects=False,
            trust_env=False,
        ),
        repr=False,
    )

    def submit_event(
        self, request: ContractEnvelope[EventLifecycle]
    ) -> ContractEnvelope[EventLifecycleAcknowledgement]:
        response = self.channel.exchange(request, EventLifecycleAcknowledgement)
        assert response is not None
        return response

    def authorize_evidence_manifest(
        self, request: ContractEnvelope[EvidenceManifest]
    ) -> EvidenceManifestAuthorization:
        response = self.channel.raw_exchange(request)
        if (
            response.envelope is None
            or response.upload_grant is None
            or response.object_version_id is not None
        ):
            raise EdgeOutboxSyncError("EVIDENCE_AUTHORIZATION_INVALID", retryable=True)
        try:
            acknowledgement = ContractEnvelope[EvidenceManifestAcknowledgement].model_validate(
                response.envelope
            )
        except (TypeError, ValueError):
            raise EdgeOutboxSyncError("EVIDENCE_AUTHORIZATION_INVALID", retryable=True) from None
        return EvidenceManifestAuthorization(acknowledgement, response.upload_grant)

    def reconcile_evidence_upload(self, request: ContractEnvelope[EvidenceManifest]) -> str | None:
        response = self.channel.raw_exchange(request, action="RECONCILE_EVIDENCE")
        if response.envelope is not None or response.upload_grant is not None:
            raise EdgeOutboxSyncError("EVIDENCE_RECONCILIATION_INVALID", retryable=True)
        return response.object_version_id

    def upload_evidence(self, grant: EvidenceUploadGrant, source: Path) -> str:
        if not isinstance(grant, AgentUploadGrant) or grant.operation != "PUT":
            raise EdgeOutboxSyncError("EVIDENCE_GRANT_INVALID", retryable=False)
        try:
            with source.open("rb") as content:
                response = self.http_client.put(
                    grant.url_string,
                    headers=grant.required_headers,
                    content=content,
                )
        except (OSError, httpx.HTTPError):
            raise EdgeOutboxSyncError("EVIDENCE_UPLOAD_UNAVAILABLE", retryable=True) from None
        if response.status_code < 200 or response.status_code >= 300:
            raise EdgeOutboxSyncError("EVIDENCE_UPLOAD_UNAVAILABLE", retryable=True)
        raw_version_id = response.headers.get("x-amz-version-id", "")
        version_id = raw_version_id if isinstance(raw_version_id, str) else ""
        if _VERSION_ID.fullmatch(version_id) is None:
            raise EdgeOutboxSyncError("EVIDENCE_UPLOAD_AMBIGUOUS", retryable=True)
        return version_id

    def complete_evidence_upload(
        self, request: ContractEnvelope[EvidenceUploadCompletion]
    ) -> ContractEnvelope[EvidenceUploadCompletionAcknowledgement]:
        response = self.channel.exchange(request, EvidenceUploadCompletionAcknowledgement)
        assert response is not None
        return response


__all__ = [
    "AwsIotRequestReplyChannel",
    "AwsIotTransportError",
    "AwsIotTransportRejected",
    "MqttConfigurationAcknowledgementTransport",
    "MqttConfigurationTransport",
    "MqttEdgeOutboxTransport",
    "MqttHeartbeatTransport",
    "MqttLiveConfigurationTransport",
    "MqttLiveStatusTransport",
    "MqttSetupOperationTransport",
    "MqttSetupSnapshotTransport",
]
