"""P2-028 exact AWS IoT request/reply channel tests."""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import Future
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any, cast

import pytest
from awscrt import mqtt  # type: ignore[import-untyped]

from warehouse_vpc.contracts.agent_transport import (
    AgentTransportRequest,
    AgentTransportResponse,
)
from warehouse_vpc.contracts.canonical import canonical_bytes, parse_json_strict
from warehouse_vpc.contracts.catalogue import (
    AdvertisedContractSupport,
    AgentCapabilityAdvertisement,
)
from warehouse_vpc.contracts.envelope import ContractEnvelope, OperationReference
from warehouse_vpc.contracts.errors import ErrorCode, SafeContractError
from warehouse_vpc.contracts.live import SetupOperationPollRequest
from warehouse_vpc.contracts.scope import AgentInstallationScope
from warehouse_vpc.edge import aws_iot_transport
from warehouse_vpc.edge.aws_iot_transport import (
    AwsIotRequestReplyChannel,
    AwsIotTransportError,
    AwsIotTransportRejected,
    MqttEdgeOutboxTransport,
    MqttSetupSnapshotTransport,
)

_INSTALLATION = "inst_" + "a" * 32
_SCOPE = AgentInstallationScope(
    organization_id="org_" + "b" * 32,
    facility_id="fac_" + "c" * 32,
    site_agent_id="agent_" + "d" * 32,
    agent_installation_id=_INSTALLATION,
)


def _completed(value: dict[str, Any]) -> Future[dict[str, Any]]:
    future: Future[dict[str, Any]] = Future()
    future.set_result(value)
    return future


def _failed(error: Exception) -> Future[dict[str, Any]]:
    future: Future[dict[str, Any]] = Future()
    future.set_exception(error)
    return future


def _request() -> ContractEnvelope[SetupOperationPollRequest]:
    advertisement = AgentCapabilityAdvertisement(
        agent_software_version="0.2.0",
        supported_contracts=(
            AdvertisedContractSupport(
                contract_name="live-shadow.setup-poll", schema_versions=(1,)
            ),
        ),
    )
    return ContractEnvelope[SetupOperationPollRequest].create(
        contract_name="live-shadow.setup-poll",
        schema_version=1,
        operation=OperationReference(
            kind="live_shadow_setup_poll", identity="op_" + "e" * 32
        ),
        scope=_SCOPE,
        payload=SetupOperationPollRequest(
            correlation_id="corr_" + "f" * 32,
            advertisement=advertisement,
        ),
        produced_at=datetime(2026, 8, 26, tzinfo=UTC),
        message_id="msg_" + "1" * 32,
    )


class _Connection:
    def __init__(
        self,
        responder: Callable[[AgentTransportRequest, Callable[..., None]], None]
        | None = None,
    ) -> None:
        self.responder = responder
        self.callback: Callable[..., None] | None = None
        self.published_topic: str | None = None
        self.published_frame: AgentTransportRequest | None = None
        self.disconnected = False
        self.resubscribe_count = 0

    def connect(self) -> Future[dict[str, Any]]:
        return _completed({})

    def subscribe(
        self, topic: str, qos: mqtt.QoS, callback: Any = None
    ) -> tuple[Future[dict[str, Any]], int]:
        assert topic == f"warehouse-vpc/v1/{_INSTALLATION}/responses"
        assert qos == mqtt.QoS.AT_LEAST_ONCE
        self.callback = cast(Callable[..., None], callback)
        return _completed({"qos": mqtt.QoS.AT_LEAST_ONCE}), 1

    def publish(
        self, topic: str, payload: bytes, qos: mqtt.QoS, retain: bool = False
    ) -> tuple[Future[dict[str, Any]], int]:
        assert qos == mqtt.QoS.AT_LEAST_ONCE
        assert not retain
        self.published_topic = topic
        self.published_frame = AgentTransportRequest.model_validate(
            parse_json_strict(payload)
        )
        assert self.callback is not None
        if self.responder is not None:
            self.responder(self.published_frame, self.callback)
        return _completed({}), 2

    def resubscribe_existing_topics(
        self,
    ) -> tuple[Future[dict[str, Any]], int]:
        self.resubscribe_count += 1
        return (
            _completed(
                {
                    "topics": [
                        (
                            f"warehouse-vpc/v1/{_INSTALLATION}/responses",
                            mqtt.QoS.AT_LEAST_ONCE,
                        )
                    ]
                }
            ),
            3,
        )

    def disconnect(self) -> Future[dict[str, Any]]:
        self.disconnected = True
        return _completed({})


def _channel(connection: _Connection, *, timeout: float = 0.05) -> AwsIotRequestReplyChannel:
    channel = AwsIotRequestReplyChannel(
        installation_id=_INSTALLATION,
        connection=connection,
        response_timeout_seconds=timeout,
    )
    channel.connect()
    return channel


def test_correlates_exact_response_and_drops_stale_reply() -> None:
    request = _request()

    def respond(
        frame: AgentTransportRequest, callback: Callable[..., None]
    ) -> None:
        assert frame.action == "EXECUTE"
        stale = AgentTransportResponse(
            request_message_id="msg_" + "2" * 32,
            status="SUCCEEDED",
        )
        callback(
            topic=f"warehouse-vpc/v1/{_INSTALLATION}/responses",
            payload=canonical_bytes(stale.model_dump(mode="json")),
        )
        response = AgentTransportResponse(
            request_message_id=request.message_id,
            status="SUCCEEDED",
        )
        callback(
            topic=f"warehouse-vpc/v1/{_INSTALLATION}/responses",
            payload=canonical_bytes(response.model_dump(mode="json")),
        )

    connection = _Connection(respond)
    channel = _channel(connection)

    assert channel.exchange(request, None) is None
    assert connection.published_topic == f"warehouse-vpc/v1/{_INSTALLATION}/requests"
    channel.close()
    assert connection.disconnected


def test_malformed_current_response_fails_without_provider_detail() -> None:
    def respond(
        _frame: AgentTransportRequest, callback: Callable[..., None]
    ) -> None:
        callback(
            topic=f"warehouse-vpc/v1/{_INSTALLATION}/responses",
            payload=b"{}",
        )

    channel = _channel(_Connection(respond))

    with pytest.raises(AwsIotTransportError, match="response is invalid") as caught:
        channel.exchange(_request(), None)
    assert caught.value.__cause__ is None


def test_safe_cloud_rejection_is_preserved() -> None:
    request = _request()

    def respond(
        _frame: AgentTransportRequest, callback: Callable[..., None]
    ) -> None:
        response = AgentTransportResponse(
            request_message_id=request.message_id,
            status="FAILED",
            error=SafeContractError.create(
                ErrorCode.UNAUTHORIZED, request.payload.correlation_id
            ),
        )
        callback(
            topic=f"warehouse-vpc/v1/{_INSTALLATION}/responses",
            payload=canonical_bytes(response.model_dump(mode="json")),
        )

    channel = _channel(_Connection(respond))

    with pytest.raises(AwsIotTransportRejected) as caught:
        channel.exchange(request, None)
    assert caught.value.error.code is ErrorCode.UNAUTHORIZED
    assert caught.value.failure_code == "UNAUTHORIZED"
    assert caught.value.retryable is False


def test_retryable_cloud_rejection_preserves_dispatch_classification() -> None:
    error = SafeContractError.create(
        ErrorCode.SERVICE_UNAVAILABLE,
        "corr_" + "9" * 32,
    )

    rejected = AwsIotTransportRejected(error)

    assert rejected.failure_code == "SERVICE_UNAVAILABLE"
    assert rejected.retryable is True


def test_media_http_clients_ignore_ambient_proxy_and_ca_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:9")
    monkeypatch.setenv("SSL_CERT_FILE", "/synthetic/untrusted/ca.pem")
    channel = cast(AwsIotRequestReplyChannel, object())
    setup = MqttSetupSnapshotTransport(channel)
    outbox = MqttEdgeOutboxTransport(channel)
    try:
        assert setup.http_client._trust_env is False
        assert outbox.http_client._trust_env is False
    finally:
        setup.http_client.close()
        outbox.http_client.close()


def test_missing_response_times_out_safely() -> None:
    channel = _channel(_Connection(), timeout=0.01)

    with pytest.raises(AwsIotTransportError, match="timed out"):
        channel.exchange(_request(), None)


def test_failed_subscription_disconnects_the_partially_open_transport() -> None:
    class RejectedSubscription(_Connection):
        def subscribe(
            self, topic: str, qos: mqtt.QoS, callback: Any = None
        ) -> tuple[Future[dict[str, Any]], int]:
            super().subscribe(topic, qos, callback)
            return _completed({"qos": mqtt.QoS.AT_MOST_ONCE}), 1

    connection = RejectedSubscription()
    channel = AwsIotRequestReplyChannel(
        installation_id=_INSTALLATION,
        connection=connection,
        response_timeout_seconds=0.05,
    )

    with pytest.raises(AwsIotTransportError, match="not admitted"):
        channel.connect()
    assert connection.disconnected


def test_failed_initial_connection_still_requests_transport_cleanup() -> None:
    class FailedConnection(_Connection):
        def connect(self) -> Future[dict[str, Any]]:
            return _failed(RuntimeError("synthetic provider detail"))

    connection = FailedConnection()
    channel = AwsIotRequestReplyChannel(
        installation_id=_INSTALLATION,
        connection=connection,
        response_timeout_seconds=0.05,
    )

    with pytest.raises(AwsIotTransportError, match="connection is unavailable"):
        channel.connect()
    assert connection.disconnected


def test_clean_session_reconnect_restores_exact_response_subscription(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _request()

    def respond(
        _frame: AgentTransportRequest, callback: Callable[..., None]
    ) -> None:
        response = AgentTransportResponse(
            request_message_id=request.message_id,
            status="SUCCEEDED",
        )
        callback(
            topic=f"warehouse-vpc/v1/{_INSTALLATION}/responses",
            payload=canonical_bytes(response.model_dump(mode="json")),
        )

    connection = _Connection(respond)
    captured: dict[str, object] = {}
    monkeypatch.setattr(
        aws_iot_transport,
        "create_client_mtls_context",
        lambda **_arguments: object(),
    )
    monkeypatch.setattr(
        aws_iot_transport,
        "io",
        SimpleNamespace(
            EventLoopGroup=lambda _count: object(),
            DefaultHostResolver=lambda _loop: object(),
            ClientBootstrap=lambda _loop, _resolver: object(),
        ),
    )
    monkeypatch.setattr(mqtt, "Client", lambda **_arguments: object())

    def create_connection(**arguments: object) -> _Connection:
        captured.update(arguments)
        return connection

    monkeypatch.setattr(mqtt, "Connection", create_connection)
    channel = AwsIotRequestReplyChannel.from_mtls_credentials(
        endpoint="synthetic-ats.iot.us-east-1.amazonaws.com",
        installation_id=_INSTALLATION,
        client_id=_INSTALLATION,
        device_certificate=b"certificate-memory",
        device_private_key=b"private-key-memory",
        response_timeout_seconds=0.05,
    )
    channel.connect()

    assert captured["clean_session"] is True
    interrupted = cast(Callable[..., None], captured["on_connection_interrupted"])
    resumed = cast(Callable[..., None], captured["on_connection_resumed"])
    interrupted(connection=connection, error=RuntimeError("synthetic outage"))
    with pytest.raises(AwsIotTransportError, match="subscription is unavailable"):
        channel.exchange(request, None)

    resumed(
        connection=connection,
        return_code=mqtt.ConnectReturnCode.ACCEPTED,
        session_present=False,
    )

    assert connection.resubscribe_count == 1
    assert channel.exchange(request, None) is None


def test_failed_resubscribe_remains_fail_closed() -> None:
    class FailedResubscribe(_Connection):
        def resubscribe_existing_topics(
            self,
        ) -> tuple[Future[dict[str, Any]], int]:
            return _failed(RuntimeError("synthetic provider detail")), 3

    connection = FailedResubscribe()
    channel = _channel(connection)
    channel._on_connection_interrupted()
    channel._on_connection_resumed(
        connection=connection,
        return_code=mqtt.ConnectReturnCode.ACCEPTED,
        session_present=False,
    )

    with pytest.raises(AwsIotTransportError, match="subscription is unavailable"):
        channel.exchange(_request(), None)


def test_stale_resubscribe_completion_cannot_reopen_a_newer_interruption() -> None:
    pending: Future[dict[str, Any]] = Future()

    class DelayedResubscribe(_Connection):
        def resubscribe_existing_topics(
            self,
        ) -> tuple[Future[dict[str, Any]], int]:
            return pending, 3

    connection = DelayedResubscribe()
    channel = _channel(connection)
    channel._on_connection_interrupted()
    channel._on_connection_resumed(
        connection=connection,
        return_code=mqtt.ConnectReturnCode.ACCEPTED,
        session_present=False,
    )
    channel._on_connection_interrupted()
    pending.set_result(
        {
            "topics": [
                (
                    f"warehouse-vpc/v1/{_INSTALLATION}/responses",
                    mqtt.QoS.AT_LEAST_ONCE,
                )
            ]
        }
    )

    with pytest.raises(AwsIotTransportError, match="subscription is unavailable"):
        channel.exchange(_request(), None)


def test_oversized_current_response_is_rejected_before_parsing() -> None:
    def respond(
        _frame: AgentTransportRequest, callback: Callable[..., None]
    ) -> None:
        callback(
            topic=f"warehouse-vpc/v1/{_INSTALLATION}/responses",
            payload=b"x" * ((120 * 1024) + 1),
        )

    channel = _channel(_Connection(respond))

    with pytest.raises(AwsIotTransportError, match="response is invalid"):
        channel.exchange(_request(), None)
