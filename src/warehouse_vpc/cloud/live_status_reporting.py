"""Authenticated P2 delivery of bounded live-camera operation facts."""

from __future__ import annotations

from warehouse_vpc.cloud.agent_auth import AgentRequestAuthenticator
from warehouse_vpc.cloud.camera_operations import (
    CameraOperationError,
    CameraOperationProjectionService,
)
from warehouse_vpc.contracts.catalogue import ContractDefinition, ContractDirection
from warehouse_vpc.contracts.envelope import ContractEnvelope
from warehouse_vpc.contracts.identity import IdentityKind, require_identity
from warehouse_vpc.contracts.live import LiveCameraStatusDelivery
from warehouse_vpc.contracts.scope import CameraScope
from warehouse_vpc.contracts.trust import TRUST_CONTRACT_CATALOGUE, validate_envelope_policy


class LiveStatusReportingError(RuntimeError):
    """A non-disclosing live-status ingress failure."""


class LiveStatusReportingService:
    """Route an authenticated camera fact into P2-008's only projection boundary."""

    def __init__(
        self,
        operations: CameraOperationProjectionService,
        authenticator: AgentRequestAuthenticator,
    ) -> None:
        self._operations = operations
        self._authenticator = authenticator

    def report(
        self,
        *,
        certificate_principal: str,
        request: ContractEnvelope[LiveCameraStatusDelivery],
        mqtt_topic: str | None = None,
    ) -> None:
        if not isinstance(request.payload, LiveCameraStatusDelivery):
            raise TypeError("live status reporting requires its typed request")
        if not isinstance(request.scope, CameraScope):
            raise LiveStatusReportingError("live status report is invalid")
        definition = _definition("live-shadow.status")
        try:
            validate_envelope_policy(
                request,
                definition,
                expected_direction=ContractDirection.EDGE_TO_CLOUD,
                expected_payload_type=LiveCameraStatusDelivery,
            )
            require_identity(request.operation.identity, IdentityKind.OPERATION)
        except (TypeError, ValueError) as exc:
            raise LiveStatusReportingError("live status report is invalid") from exc
        if request.payload.observation.scope != request.scope or (
            request.payload.coverage_gap is not None
            and request.payload.coverage_gap.scope != request.scope
        ):
            raise LiveStatusReportingError("live status report is invalid")
        decision = self._authenticator.authenticate(
            certificate_principal=certificate_principal,
            envelope=request,
            mqtt_topic=mqtt_topic,
            # P2-008's report/gap IDs are the feature-owned idempotency
            # boundary. Retaining a generic receipt per cadence would create
            # prohibited telemetry history.
            record_replay_receipt=False,
        )
        scope = decision.scope
        if (
            request.scope.organization_id != scope.organization_id
            or request.scope.facility_id != scope.facility_id
            or request.scope.site_agent_id != scope.site_agent_id
            or request.scope.agent_installation_id != scope.agent_installation_id
        ):
            raise LiveStatusReportingError("live status report is invalid")
        try:
            self._operations.record_observation(
                trusted_scope=scope,
                report_operation_id=request.operation.identity,
                observation=request.payload.observation,
                clock_safety=request.payload.clock_safety,
            )
            if request.payload.coverage_gap is not None:
                assert request.payload.coverage_gap_operation_id is not None
                self._operations.record_coverage_gap(
                    trusted_scope=scope,
                    gap_operation_id=request.payload.coverage_gap_operation_id,
                    gap=request.payload.coverage_gap,
                )
        except CameraOperationError as exc:
            raise LiveStatusReportingError("live status report is unavailable") from exc


def _definition(name: str) -> ContractDefinition:
    definition = TRUST_CONTRACT_CATALOGUE.definition(name)
    if definition is None:
        raise LiveStatusReportingError("live status contract is unavailable")
    return definition


__all__ = ["LiveStatusReportingError", "LiveStatusReportingService"]
