"""P2-014 authenticated setup-poll/result cloud bridge contract tests."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from warehouse_vpc.cloud.setup_operation_polling import (
    SetupOperationPollingError,
    SetupOperationPollingService,
)
from warehouse_vpc.cloud.setup_operations import CameraSetupOperation, CameraSetupOperationStatus
from warehouse_vpc.contracts.catalogue import (
    AdvertisedContractSupport,
    AgentCapabilityAdvertisement,
)
from warehouse_vpc.contracts.envelope import ContractEnvelope, OperationReference
from warehouse_vpc.contracts.identity import IdentityKind, new_identity
from warehouse_vpc.contracts.live import (
    LIVE_SHADOW_SCHEMA_VERSION,
    CredentialReference,
    FrameSpace,
    SetupOperationPollRequest,
    SetupOperationResultDelivery,
    SetupOperationTerminalState,
    SourceCodec,
    SourceTestFacts,
    SourceTestRequest,
    SourceTestResult,
)
from warehouse_vpc.contracts.scope import AgentInstallationScope, CameraScope

_NOW = datetime(2026, 8, 24, tzinfo=UTC)
_ORG = "org_" + "a" * 32
_FACILITY = "fac_" + "b" * 32
_AGENT = "agent_" + "c" * 32
_INSTALLATION = "inst_" + "d" * 32
_CAMERA = "cam_" + "e" * 32
_CREDENTIAL = "cred_" + "f" * 32


def _scope() -> CameraScope:
    return CameraScope(
        organization_id=_ORG,
        facility_id=_FACILITY,
        site_agent_id=_AGENT,
        agent_installation_id=_INSTALLATION,
        camera_id=_CAMERA,
    )


def _installation_scope() -> AgentInstallationScope:
    return AgentInstallationScope(
        organization_id=_ORG,
        facility_id=_FACILITY,
        site_agent_id=_AGENT,
        agent_installation_id=_INSTALLATION,
    )


def _advertisement() -> AgentCapabilityAdvertisement:
    return AgentCapabilityAdvertisement(
        agent_software_version="0.2.0",
        supported_contracts=(
            AdvertisedContractSupport(contract_name="live-shadow.setup-poll", schema_versions=(1,)),
            AdvertisedContractSupport(contract_name="live-shadow.setup-result", schema_versions=(1,)),
        ),
    )


def _operation() -> CameraSetupOperation:
    request = SourceTestRequest(
        operation_id=new_identity(IdentityKind.OPERATION),
        scope=_scope(),
        credential=CredentialReference(credential_id=_CREDENTIAL, credential_version=1),
        requested_at=_NOW,
        expires_at=_NOW + timedelta(minutes=10),
    )
    return CameraSetupOperation(
        request=request,
        status=CameraSetupOperationStatus.PENDING,
        requested_by_user_id="usr_" + "1" * 32,
        completed_at=None,
        result=None,
    )


@dataclass
class _Authenticator:
    scope: AgentInstallationScope = field(default_factory=_installation_scope)
    calls: int = 0

    def authenticate(self, **_kwargs: object) -> SimpleNamespace:
        self.calls += 1
        return SimpleNamespace(scope=self.scope)


@dataclass
class _Ledger:
    operation: CameraSetupOperation | None
    poll_scope: AgentInstallationScope | None = None
    received: tuple[object, str, object] | None = None

    def poll_next(self, *, scope: AgentInstallationScope) -> CameraSetupOperation | None:
        self.poll_scope = scope
        return self.operation

    def record_result(self, *, scope: object, agent_installation_id: str, result: object) -> None:
        self.received = (scope, agent_installation_id, result)


def _poll_request() -> ContractEnvelope[SetupOperationPollRequest]:
    return ContractEnvelope[SetupOperationPollRequest].create(
        contract_name="live-shadow.setup-poll",
        schema_version=LIVE_SHADOW_SCHEMA_VERSION,
        operation=OperationReference(
            kind="live_shadow_setup_poll", identity=new_identity(IdentityKind.OPERATION)
        ),
        scope=_installation_scope(),
        payload=SetupOperationPollRequest(
            correlation_id=new_identity(IdentityKind.CORRELATION), advertisement=_advertisement()
        ),
        produced_at=_NOW,
    )


def _result_delivery(result: SourceTestResult) -> ContractEnvelope[SetupOperationResultDelivery]:
    return ContractEnvelope[SetupOperationResultDelivery].create(
        contract_name="live-shadow.setup-result",
        schema_version=LIVE_SHADOW_SCHEMA_VERSION,
        operation=OperationReference(kind="live_shadow_setup_result", identity=result.operation_id),
        scope=_installation_scope(),
        payload=SetupOperationResultDelivery(
            correlation_id=new_identity(IdentityKind.CORRELATION),
            advertisement=_advertisement(),
            result=result,
        ),
        produced_at=_NOW,
    )


def _success(request: SourceTestRequest) -> SourceTestResult:
    return SourceTestResult(
        operation_id=request.operation_id,
        scope=request.scope,
        terminal_state=SetupOperationTerminalState.SUCCEEDED,
        observed_at=_NOW,
        fresh_until=_NOW + timedelta(minutes=5),
        facts=SourceTestFacts(
            frame_space=FrameSpace(width=1280, height=720),
            codec=SourceCodec.H264,
            sampled_frame_count=12,
            sampled_cadence_milliseconds=33,
        ),
    )


def test_poll_selects_only_authenticated_installation_work_and_has_no_camera_selector() -> None:
    operation = _operation()
    ledger = _Ledger(operation)
    service = SetupOperationPollingService(ledger, _Authenticator(), now=lambda: _NOW)  # type: ignore[arg-type]
    request = _poll_request()

    response = service.poll(certificate_principal="a" * 64, request=request)

    assert response.scope == _installation_scope()
    assert response.payload.request_message_id == request.message_id
    assert response.payload.operation == operation.request
    assert ledger.poll_scope == _installation_scope()
    assert "camera_id" not in request.payload.model_dump(mode="json")


def test_result_delivery_rejects_scope_substitution_before_the_ledger_is_called() -> None:
    operation = _operation()
    ledger = _Ledger(operation)
    service = SetupOperationPollingService(ledger, _Authenticator(), now=lambda: _NOW)  # type: ignore[arg-type]
    assert isinstance(operation.request, SourceTestRequest)
    request = _result_delivery(_success(operation.request))
    substituted = request.model_copy(
        update={"scope": request.scope.model_copy(update={"facility_id": "fac_" + "9" * 32})}
    )

    with pytest.raises(SetupOperationPollingError, match="setup result is invalid"):
        service.record_result(certificate_principal="a" * 64, request=substituted)

    assert ledger.received is None


def test_result_delivery_requires_the_envelope_operation_to_match_the_receipt() -> None:
    operation = _operation()
    ledger = _Ledger(operation)
    service = SetupOperationPollingService(ledger, _Authenticator(), now=lambda: _NOW)  # type: ignore[arg-type]
    assert isinstance(operation.request, SourceTestRequest)
    request = _result_delivery(_success(operation.request))
    mismatched = request.model_copy(
        update={
            "operation": OperationReference(
                kind="live_shadow_setup_result", identity=new_identity(IdentityKind.OPERATION)
            )
        }
    )

    with pytest.raises(SetupOperationPollingError, match="setup result is invalid"):
        service.record_result(certificate_principal="a" * 64, request=mismatched)

    assert ledger.received is None
