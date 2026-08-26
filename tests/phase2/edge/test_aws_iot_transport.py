"""P2-028 exact AWS IoT request/reply channel tests."""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import Future
from datetime import UTC, datetime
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
from warehouse_vpc.edge.aws_iot_transport import (
    AwsIotRequestReplyChannel,
    AwsIotTransportError,
    AwsIotTransportRejected,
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
