"""Authenticated outbound setup-operation polling for the Phase 2 edge.

The human API owns only creation/read/cancellation of deferred work.  This
module is the sole cloud bridge that lets a paired installation ask for its own
next operation and submit its safe terminal receipt.  It contains no inbound
edge listener, source address, credential material, frame bytes, or media API.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

from warehouse_vpc.cloud.agent_auth import AgentRequestAuthenticator
from warehouse_vpc.cloud.setup_operations import (
    CameraSetupOperationError,
    CameraSetupOperationService,
)
from warehouse_vpc.contracts.catalogue import ContractDefinition, ContractDirection
from warehouse_vpc.contracts.envelope import ContractEnvelope, OperationReference
from warehouse_vpc.contracts.identity import IdentityKind, new_identity, require_identity
from warehouse_vpc.contracts.live import (
    LIVE_SHADOW_SCHEMA_VERSION,
    SetupOperationPollRequest,
    SetupOperationPollResponse,
    SetupOperationResultDelivery,
)
from warehouse_vpc.contracts.scope import AgentInstallationScope, FacilityScope
from warehouse_vpc.contracts.timestamps import require_utc_datetime
from warehouse_vpc.contracts.trust import TRUST_CONTRACT_CATALOGUE, validate_envelope_policy


class SetupOperationPollingError(RuntimeError):
    """A safe setup-polling failure without source, secret, or store detail."""


class SetupOperationPollingService:
    """Select one authenticated installation's work and accept one exact receipt."""

    def __init__(
        self,
        setup_operations: CameraSetupOperationService,
        authenticator: AgentRequestAuthenticator,
        *,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._operations = setup_operations
        self._authenticator = authenticator
        self._now = now or (lambda: datetime.now(UTC))

    def poll(
        self,
        *,
        certificate_principal: str,
        request: ContractEnvelope[SetupOperationPollRequest],
        mqtt_topic: str | None = None,
    ) -> ContractEnvelope[SetupOperationPollResponse]:
        self._validate(request, SetupOperationPollRequest, "live-shadow.setup-poll")
        decision = self._authenticator.authenticate(
            certificate_principal=certificate_principal,
            envelope=request,
            mqtt_topic=mqtt_topic,
        )
        operation = self._operations.poll_next(scope=decision.scope)
        definition = _definition("live-shadow.setup-operation")
        return ContractEnvelope[SetupOperationPollResponse].create(
            contract_name=definition.contract_name,
            schema_version=LIVE_SHADOW_SCHEMA_VERSION,
            operation=OperationReference(
                kind=definition.operation_kind,
                identity=new_identity(IdentityKind.OPERATION),
            ),
            scope=decision.scope,
            payload=SetupOperationPollResponse(
                request_message_id=request.message_id,
                operation=None if operation is None else operation.request,
            ),
            produced_at=require_utc_datetime(self._now()),
        )

    def record_result(
        self,
        *,
        certificate_principal: str,
        request: ContractEnvelope[SetupOperationResultDelivery],
        mqtt_topic: str | None = None,
    ) -> None:
        self._validate(request, SetupOperationResultDelivery, "live-shadow.setup-result")
        if not isinstance(request.scope, AgentInstallationScope):
            raise SetupOperationPollingError("setup result is invalid")
        if require_identity(request.operation.identity, IdentityKind.OPERATION) != request.payload.result.operation_id:
            raise SetupOperationPollingError("setup result is invalid")
        decision = self._authenticator.authenticate(
            certificate_principal=certificate_principal,
            envelope=request,
            mqtt_topic=mqtt_topic,
        )
        if not isinstance(decision.scope, AgentInstallationScope):  # defensive for the auth seam
            raise SetupOperationPollingError("setup result is invalid")
        if request.scope != decision.scope:
            raise SetupOperationPollingError("setup result is invalid")
        result_scope = request.payload.result.scope
        if (
            result_scope.organization_id != decision.scope.organization_id
            or result_scope.facility_id != decision.scope.facility_id
            or result_scope.site_agent_id != decision.scope.site_agent_id
            or result_scope.agent_installation_id != decision.scope.agent_installation_id
        ):
            raise SetupOperationPollingError("setup result is invalid")
        try:
            self._operations.record_result(
                scope=FacilityScope(
                    organization_id=decision.scope.organization_id,
                    facility_id=decision.scope.facility_id,
                ),
                agent_installation_id=decision.scope.agent_installation_id,
                result=request.payload.result,
            )
        except CameraSetupOperationError as exc:
            raise SetupOperationPollingError("setup result is unavailable") from exc

    @staticmethod
    def _validate[PayloadT: SetupOperationPollRequest | SetupOperationResultDelivery](
        request: ContractEnvelope[PayloadT], payload_type: type[PayloadT], name: str
    ) -> None:
        if not isinstance(request.payload, payload_type):
            raise TypeError("setup polling requires its typed request")
        definition = _definition(name)
        try:
            validate_envelope_policy(
                request,
                definition,
                expected_direction=ContractDirection.EDGE_TO_CLOUD,
                expected_payload_type=payload_type,
            )
        except (TypeError, ValueError) as exc:
            raise SetupOperationPollingError("setup request is invalid") from exc


def _definition(name: str) -> ContractDefinition:
    definition = TRUST_CONTRACT_CATALOGUE.definition(name)
    if definition is None:
        raise SetupOperationPollingError("setup contract is unavailable")
    return definition


__all__ = ["SetupOperationPollingError", "SetupOperationPollingService"]
