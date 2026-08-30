"""P2-028 broker dispatch tests without AWS or database access."""

from __future__ import annotations

import base64
from datetime import UTC, datetime
from typing import Any, cast

from warehouse_vpc.cloud.agent_dispatch import AgentFeatureDispatcher
from warehouse_vpc.cloud.evidence_delivery import EvidenceDeliveryError
from warehouse_vpc.contracts.agent_transport import AgentTransportRequest
from warehouse_vpc.contracts.canonical import JsonValue, canonical_bytes
from warehouse_vpc.contracts.catalogue import (
    AdvertisedContractSupport,
    AgentCapabilityAdvertisement,
)
from warehouse_vpc.contracts.envelope import ContractEnvelope, OperationReference
from warehouse_vpc.contracts.errors import ErrorCode, RetryDisposition
from warehouse_vpc.contracts.live import (
    FrameSpace,
    SetupOperationPollRequest,
    SetupOperationPollResponse,
    SetupSnapshotManifest,
)
from warehouse_vpc.contracts.scope import AgentInstallationScope
from warehouse_vpc.contracts.synchronization import EvidenceUploadCompletion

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


class _SetupSnapshots:
    def __init__(self) -> None:
        self.call: dict[str, Any] | None = None

    def reconcile(self, **arguments: Any) -> str:
        self.call = arguments
        return "synthetic-version-1"


class _Evidence:
    def __init__(self, error: EvidenceDeliveryError) -> None:
        self.error = error

    def complete_upload(self, **_arguments: Any) -> None:
        raise self.error


def _dispatcher(
    setup: _SetupOperations,
    snapshots: _SetupSnapshots | None = None,
    evidence: _Evidence | None = None,
) -> AgentFeatureDispatcher:
    unused = cast(Any, object())
    return AgentFeatureDispatcher(
        configurations=unused,
        configuration_acknowledgements=unused,
        setup_operations=cast(Any, setup),
        setup_snapshots=cast(Any, snapshots or unused),
        live_configurations=unused,
        live_status=unused,
        events=unused,
        evidence=cast(Any, evidence or unused),
        health=unused,
    )


def _event(
    request: ContractEnvelope[Any],
    *,
    action: str = "EXECUTE",
) -> dict[str, Any]:
    frame = AgentTransportRequest(
        action=cast(Any, action),
        envelope=cast(dict[str, JsonValue], request.model_dump(mode="json"))
    )
    return {
        "request_base64": base64.b64encode(
            canonical_bytes(cast(JsonValue, frame.model_dump(mode="json")))
        ).decode("ascii"),
        "certificate_principal": "9" * 64,
        "mqtt_topic": f"warehouse-vpc/v1/{_INSTALLATION}/requests",
    }


def _snapshot_request() -> ContractEnvelope[SetupSnapshotManifest]:
    advertisement = AgentCapabilityAdvertisement(
        agent_software_version="0.2.0",
        supported_contracts=(
            AdvertisedContractSupport(
                contract_name="live-shadow.setup-snapshot-manifest",
                schema_versions=(1,),
            ),
        ),
    )
    return ContractEnvelope[SetupSnapshotManifest].create(
        contract_name="live-shadow.setup-snapshot-manifest",
        schema_version=1,
        operation=OperationReference(
            kind="live_shadow_setup_snapshot_manifest",
            identity="op_" + "3" * 32,
        ),
        scope=_SCOPE,
        payload=SetupSnapshotManifest(
            setup_operation_id="op_" + "4" * 32,
            camera_id="cam_" + "5" * 32,
            frame_space=FrameSpace(width=1280, height=720),
            byte_size=16,
            sha256="6" * 64,
            correlation_id="corr_" + "7" * 32,
            advertisement=advertisement,
        ),
        produced_at=datetime(2026, 8, 26, tzinfo=UTC),
        message_id="msg_" + "8" * 32,
    )


def _completion_request() -> ContractEnvelope[EvidenceUploadCompletion]:
    advertisement = AgentCapabilityAdvertisement(
        agent_software_version="0.2.0",
        supported_contracts=(
            AdvertisedContractSupport(
                contract_name="evidence.upload_completion", schema_versions=(1,)
            ),
        ),
    )
    return ContractEnvelope[EvidenceUploadCompletion].create(
        contract_name="evidence.upload_completion",
        schema_version=1,
        operation=OperationReference(
            kind="evidence_upload_completion", identity="outbox_" + "2" * 32
        ),
        scope=_SCOPE,
        payload=EvidenceUploadCompletion(
            correlation_id="corr_" + "3" * 32,
            advertisement=advertisement,
            outbox_item_id="outbox_" + "2" * 32,
            evidence_id="evd_" + "4" * 32,
            object_version_id="version-1",
        ),
        produced_at=datetime(2026, 8, 26, tzinfo=UTC),
        message_id="msg_" + "5" * 32,
    )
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


def test_routes_setup_snapshot_reconciliation_without_issuing_a_grant() -> None:
    setup = _SetupOperations()
    snapshots = _SetupSnapshots()
    request = _snapshot_request()

    result = _dispatcher(setup, snapshots).handle(
        _event(request, action="RECONCILE_EVIDENCE")
    )

    assert result is not None
    assert result.response.status == "SUCCEEDED"
    assert result.response.object_version_id == "synthetic-version-1"
    assert result.response.envelope is None
    assert result.response.upload_grant is None
    assert snapshots.call is not None
    assert snapshots.call["request"] == request


def test_maps_typed_evidence_failures_without_exposing_exception_text() -> None:
    request = _completion_request()
    cases = (
        (
            EvidenceDeliveryError(
                "private verification detail",
                failure_code="CHECKSUM_MISMATCH",
                safe_code=ErrorCode.INTEGRITY_CONFLICT,
            ),
            ErrorCode.INTEGRITY_CONFLICT,
            RetryDisposition.PERMANENT,
        ),
        (
            EvidenceDeliveryError(
                "private storage detail",
                retryable=True,
                safe_code=ErrorCode.SERVICE_UNAVAILABLE,
            ),
            ErrorCode.SERVICE_UNAVAILABLE,
            RetryDisposition.RETRYABLE,
        ),
    )

    for error, expected_code, expected_disposition in cases:
        result = _dispatcher(
            _SetupOperations(), evidence=_Evidence(error)
        ).handle(_event(request))

        assert result is not None
        assert result.response.status == "FAILED"
        assert result.response.error is not None
        assert result.response.error.code is expected_code
        assert result.response.error.retry_disposition is expected_disposition
        assert str(error) not in result.response.error.message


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
