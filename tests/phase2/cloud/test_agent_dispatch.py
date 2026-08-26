"""P2-028 broker dispatch tests without AWS or database access."""

from __future__ import annotations

import base64
from datetime import UTC, datetime
from typing import Any, cast

from warehouse_vpc.cloud.agent_dispatch import AgentFeatureDispatcher
from warehouse_vpc.contracts.agent_transport import AgentTransportRequest
from warehouse_vpc.contracts.canonical import JsonValue, canonical_bytes
from warehouse_vpc.contracts.catalogue import (
    AdvertisedContractSupport,
    AgentCapabilityAdvertisement,
)
from warehouse_vpc.contracts.envelope import ContractEnvelope, OperationReference
from warehouse_vpc.contracts.live import (
    SetupOperationPollRequest,
    SetupOperationPollResponse,
)
from warehouse_vpc.contracts.scope import AgentInstallationScope

_INSTALLATION = "inst_" + "a" * 32
_SCOPE = AgentInstallationScope(
    organization_id="org_" + "b" * 32,
    facility_id="fac_" + "c" * 32,
    site_agent_id="agent_" + "d" * 32,
    agent_installation_id=_INSTALLATION,
)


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


class _SetupOperations:
    def __init__(self) -> None:
        self.call: dict[str, Any] | None = None

    def poll(self, **arguments: Any) -> ContractEnvelope[SetupOperationPollResponse]:
        self.call = arguments
        request = cast(
            ContractEnvelope[SetupOperationPollRequest], arguments["request"]
        )
        return ContractEnvelope[SetupOperationPollResponse].create(
            contract_name="live-shadow.setup-operation",
            schema_version=1,
            operation=OperationReference(
                kind="live_shadow_setup_operation", identity="op_" + "2" * 32
            ),
            scope=_SCOPE,
            payload=SetupOperationPollResponse(
                request_message_id=request.message_id,
                operation=None,
            ),
            produced_at=datetime(2026, 8, 26, tzinfo=UTC),
        )


def _dispatcher(setup: _SetupOperations) -> AgentFeatureDispatcher:
    unused = cast(Any, object())
    return AgentFeatureDispatcher(
        configurations=unused,
        configuration_acknowledgements=unused,
        setup_operations=cast(Any, setup),
        setup_snapshots=unused,
        live_configurations=unused,
        live_status=unused,
        events=unused,
        evidence=unused,
        health=unused,
    )


def _event(request: ContractEnvelope[SetupOperationPollRequest]) -> dict[str, Any]:
    frame = AgentTransportRequest(
        envelope=cast(dict[str, JsonValue], request.model_dump(mode="json"))
    )
    return {
        "request_base64": base64.b64encode(
            canonical_bytes(cast(JsonValue, frame.model_dump(mode="json")))
        ).decode("ascii"),
        "certificate_principal": "9" * 64,
        "mqtt_topic": f"warehouse-vpc/v1/{_INSTALLATION}/requests",
    }


def test_routes_typed_request_and_returns_exact_response_topic() -> None:
    request = _request()
    setup = _SetupOperations()

    result = _dispatcher(setup).handle(_event(request))

    assert result is not None
    assert result.response_topic == f"warehouse-vpc/v1/{_INSTALLATION}/responses"
    assert result.response.request_message_id == request.message_id
    assert result.response.status == "SUCCEEDED"
    assert result.response.envelope is not None
    assert setup.call is not None
    assert setup.call["certificate_principal"] == "9" * 64
    assert setup.call["mqtt_topic"] == f"warehouse-vpc/v1/{_INSTALLATION}/requests"


def test_drops_uncorrelatable_or_wrong_topic_input() -> None:
    dispatcher = _dispatcher(_SetupOperations())
    event = _event(_request())
    event["mqtt_topic"] = f"warehouse-vpc/v1/{_INSTALLATION}/responses"

    assert dispatcher.handle(event) is None
    assert dispatcher.handle({"mqtt_topic": "invalid"}) is None


def test_broker_identity_cannot_be_injected_through_the_device_payload() -> None:
    dispatcher = _dispatcher(_SetupOperations())
    event = _event(_request())
    frame = AgentTransportRequest(
        envelope=cast(dict[str, JsonValue], _request().model_dump(mode="json"))
    ).model_dump(mode="json")
    frame["certificate_principal"] = "8" * 64
    frame["mqtt_topic"] = f"warehouse-vpc/v1/{_INSTALLATION}/responses"
    event["request_base64"] = base64.b64encode(
        canonical_bytes(cast(JsonValue, frame))
    ).decode("ascii")

    assert dispatcher.handle(event) is None
    event["unexpected"] = True
    assert dispatcher.handle(event) is None
