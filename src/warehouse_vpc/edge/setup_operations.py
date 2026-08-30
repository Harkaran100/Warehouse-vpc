"""P2-014 bounded outbound execution of deferred camera setup operations.

No browser or cloud caller can invoke this object directly.  A paired edge
installation polls outward, persists an exact local receipt before reporting it,
and retries a lost report from that receipt without reopening a camera source.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal, Protocol

from warehouse_vpc.contracts.canonical import canonical_sha256
from warehouse_vpc.contracts.catalogue import (
    AdvertisedContractSupport,
    AgentCapabilityAdvertisement,
    ContractDefinition,
    ContractDirection,
)
from warehouse_vpc.contracts.envelope import ContractEnvelope, OperationReference
from warehouse_vpc.contracts.identity import IdentityKind, new_identity
from warehouse_vpc.contracts.live import (
    LIVE_SHADOW_SCHEMA_VERSION,
    CameraObservedState,
    SafeDiagnostic,
    SetupOperationPollRequest,
    SetupOperationPollResponse,
    SetupOperationRequest,
    SetupOperationResult,
    SetupOperationResultDelivery,
    SetupOperationTerminalState,
    SetupSnapshotRequest,
    SetupSnapshotResult,
    SourceTestRequest,
    SourceTestResult,
    validate_setup_result_for_request,
)
from warehouse_vpc.contracts.scope import AgentInstallationScope
from warehouse_vpc.contracts.timestamps import require_utc_datetime
from warehouse_vpc.contracts.trust import TRUST_CONTRACT_CATALOGUE, validate_envelope_policy
from warehouse_vpc.edge.configuration import _paired_scope
from warehouse_vpc.edge.installation import EdgeInstallation, _bootstrap_record
from warehouse_vpc.edge.live_state import LiveEdgeState, LiveSetupOperationState
from warehouse_vpc.edge.setup_snapshot import SetupSnapshotDeliveryUnavailable


class SetupOperationExecutionError(RuntimeError):
    """A safe executor error that reveals no transport, source, or secret detail."""


class SetupOperationPollingUnavailable(SetupOperationExecutionError):
    """The caller may retry a poll or terminal-receipt report."""


class SetupOperationTransport(Protocol):
    """Authenticated outbound transport; neither method accepts a camera command."""

    def poll(
        self, request: ContractEnvelope[SetupOperationPollRequest]
    ) -> ContractEnvelope[SetupOperationPollResponse]: ...

    def report_result(self, request: ContractEnvelope[SetupOperationResultDelivery]) -> None: ...


class SetupSnapshotCapture(Protocol):
    """One-shot bounded capture plus existing verified-evidence delivery path.

    This deliberately returns only the final safe receipt.  Implementations may
    hold one decoded frame and use the pre-existing metadata/grant/verification
    path, but may not expose raw media, a source URI, or a preview interface.
    """

    def capture(
        self,
        request: SetupSnapshotRequest,
        state: LiveEdgeState,
    ) -> SetupSnapshotResult: ...


class SetupSourceTester(Protocol):
    """The narrow P2-010 source-test and credential-currentness seam."""

    def test(self, request: SourceTestRequest) -> SourceTestResult: ...

    def credential_is_current(self, request: SetupSnapshotRequest) -> bool: ...


class SetupCredentialSynchronizer(Protocol):
    """Receive only the credential revision named by authenticated setup work."""

    def synchronize_setup(self, operation: SetupOperationRequest) -> bool: ...


@dataclass(frozen=True, slots=True)
class SetupOperationExecutionResult:
    """Secret- and media-free local outcome for one poll attempt."""

    disposition: Literal["NO_OPERATION", "DELIVERED", "DELIVERY_DEFERRED"]
    operation_id: str | None = None
    terminal_state: SetupOperationTerminalState | None = None

    def __post_init__(self) -> None:
        if self.disposition == "NO_OPERATION":
            if self.operation_id is not None or self.terminal_state is not None:
                raise ValueError("an empty poll cannot carry operation details")
        elif self.operation_id is None or self.terminal_state is None:
            raise ValueError("an executed operation requires its safe identity and state")


class LiveSetupOperationExecutor:
    """Execute only cloud-selected work and report the durable local receipt."""

    def __init__(
        self,
        installation: EdgeInstallation,
        state: LiveEdgeState,
        source: SetupSourceTester,
        snapshot_capture: SetupSnapshotCapture,
        transport: SetupOperationTransport,
        *,
        credential_synchronizer: SetupCredentialSynchronizer | None = None,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._installation = installation
        self._state = state
        self._source = source
        self._snapshot_capture = snapshot_capture
        self._transport = transport
        self._credential_synchronizer = credential_synchronizer
        self._now = now or (lambda: datetime.now(UTC))

    def poll_once(self) -> SetupOperationExecutionResult:
        """Poll, durably execute at most one operation, then report its receipt."""

        with self._installation.new_lease():
            self._state.discard_expired_setup_snapshot_progress()
            record = _bootstrap_record(self._installation.paths)
            self._installation.record = record
            scope = _paired_scope(record)
            response = self._poll(scope)
            operation = response.payload.operation
            if operation is None:
                return SetupOperationExecutionResult("NO_OPERATION")
            self._validate_operation(scope, operation)
            if self._credential_synchronizer is not None:
                try:
                    synchronized = self._credential_synchronizer.synchronize_setup(
                        operation
                    )
                except Exception:  # noqa: BLE001 - credential detail stays protected.
                    raise SetupOperationPollingUnavailable(
                        "setup credential synchronization is unavailable"
                    ) from None
                if not synchronized:
                    raise SetupOperationPollingUnavailable(
                        "setup credential synchronization is unavailable"
                    )
            result = self._execute_or_reuse(operation)
            try:
                self._report(scope, result)
            except Exception as exc:
                if isinstance(exc, SetupOperationExecutionError):
                    raise
                return SetupOperationExecutionResult(
                    "DELIVERY_DEFERRED", result.operation_id, result.terminal_state
                )
            return SetupOperationExecutionResult("DELIVERED", result.operation_id, result.terminal_state)

    def _poll(
        self, scope: AgentInstallationScope
    ) -> ContractEnvelope[SetupOperationPollResponse]:
        request = ContractEnvelope[SetupOperationPollRequest].create(
            contract_name="live-shadow.setup-poll",
            schema_version=LIVE_SHADOW_SCHEMA_VERSION,
            operation=OperationReference(
                kind="live_shadow_setup_poll",
                identity=new_identity(IdentityKind.OPERATION),
            ),
            scope=scope,
            payload=SetupOperationPollRequest(
                correlation_id=new_identity(IdentityKind.CORRELATION),
                advertisement=_advertisement(),
            ),
            produced_at=require_utc_datetime(self._now()),
        )
        try:
            response = self._transport.poll(request)
        except Exception as exc:
            raise SetupOperationPollingUnavailable("setup operation polling is unavailable") from exc
        if not isinstance(response, ContractEnvelope) or not isinstance(
            response.payload, SetupOperationPollResponse
        ):
            raise SetupOperationExecutionError("setup operation response is invalid")
        definition = _definition("live-shadow.setup-operation")
        try:
            response.canonical_bytes()
            validate_envelope_policy(
                response,
                definition,
                expected_direction=ContractDirection.CLOUD_TO_EDGE,
                expected_payload_type=SetupOperationPollResponse,
            )
        except (TypeError, ValueError) as exc:
            raise SetupOperationExecutionError("setup operation response is invalid") from exc
        if response.scope != scope or response.payload.request_message_id != request.message_id:
            raise SetupOperationExecutionError("setup operation response is invalid")
        return response

    def _execute_or_reuse(self, operation: SetupOperationRequest) -> SetupOperationResult:
        request_document = operation.model_dump(mode="json")
        receipt_state = self._state.begin_setup_operation(
            scope=operation.scope,
            operation_id=operation.operation_id,
            operation_kind=operation.request_kind,
            request_digest=canonical_sha256(request_document),
            requested_at=operation.requested_at.isoformat().replace("+00:00", "Z"),
            expires_at=operation.expires_at.isoformat().replace("+00:00", "Z"),
        )
        existing = self._state.setup_operation_result(operation.operation_id)
        if existing is not None:
            try:
                validate_setup_result_for_request(operation, existing)
            except ValueError as exc:
                raise SetupOperationExecutionError("durable setup receipt is invalid") from exc
            return existing
        if receipt_state not in {LiveSetupOperationState.PENDING, LiveSetupOperationState.INTERRUPTED}:
            raise SetupOperationExecutionError("durable setup receipt is invalid")
        result = self._fresh_result(operation)
        self._state.complete_setup_operation(operation.operation_id, result=result)
        return result

    def _fresh_result(self, operation: SetupOperationRequest) -> SetupOperationResult:
        if self._is_monitoring(operation):
            return _busy_result(operation, self._now())
        if isinstance(operation, SourceTestRequest):
            return self._source.test(operation)
        if not self._source.credential_is_current(operation):
            return _unavailable_snapshot_result(operation, self._now())
        try:
            result = self._snapshot_capture.capture(operation, self._state)
            validate_setup_result_for_request(operation, result)
            if not self._source.credential_is_current(operation):
                return _unavailable_snapshot_result(operation, self._now())
            return result
        except SetupSnapshotDeliveryUnavailable:
            raise SetupOperationPollingUnavailable(
                "setup snapshot delivery is unavailable"
            ) from None
        except Exception:  # noqa: BLE001 - capture/delivery details must never enter the result.
            return _unavailable_snapshot_result(operation, self._now())

    def _is_monitoring(self, operation: SetupOperationRequest) -> bool:
        snapshot = self._state.snapshot(operation.scope)
        return snapshot is not None and (
            snapshot.observed_state == CameraObservedState.MONITORING.value
            or snapshot.processing_run_id is not None
            or snapshot.stream_session_id is not None
        )

    def _report(self, scope: AgentInstallationScope, result: SetupOperationResult) -> None:
        request = ContractEnvelope[SetupOperationResultDelivery].create(
            contract_name="live-shadow.setup-result",
            schema_version=LIVE_SHADOW_SCHEMA_VERSION,
            operation=OperationReference(
                kind="live_shadow_setup_result", identity=result.operation_id
            ),
            scope=scope,
            payload=SetupOperationResultDelivery(
                correlation_id=new_identity(IdentityKind.CORRELATION),
                advertisement=_advertisement(),
                result=result,
            ),
            produced_at=require_utc_datetime(self._now()),
        )
        if (
            result.scope.organization_id != scope.organization_id
            or result.scope.facility_id != scope.facility_id
            or result.scope.site_agent_id != scope.site_agent_id
            or result.scope.agent_installation_id != scope.agent_installation_id
        ):
            raise SetupOperationExecutionError("setup result scope is invalid")
        self._transport.report_result(request)

    @staticmethod
    def _validate_operation(scope: AgentInstallationScope, operation: SetupOperationRequest) -> None:
        if (
            operation.scope.organization_id != scope.organization_id
            or operation.scope.facility_id != scope.facility_id
            or operation.scope.site_agent_id != scope.site_agent_id
            or operation.scope.agent_installation_id != scope.agent_installation_id
        ):
            raise SetupOperationExecutionError("setup operation scope is invalid")


def _advertisement() -> AgentCapabilityAdvertisement:
    """Reuse the paired installation advertisement when composition is added.

    P2-014 has no capability negotiation: its contracts carry only bounded
    setup work. A minimal explicit advertisement keeps the authenticated
    envelope shape consistent with Phase 1 without adding a new control plane.
    """

    return AgentCapabilityAdvertisement(
        agent_software_version="0.2.0",
        supported_contracts=(
            AdvertisedContractSupport(
                contract_name="live-shadow.setup-operation", schema_versions=(1,)
            ),
            AdvertisedContractSupport(contract_name="live-shadow.setup-poll", schema_versions=(1,)),
            AdvertisedContractSupport(
                contract_name="live-shadow.setup-result", schema_versions=(1,)
            ),
        ),
    )


def _busy_result(operation: SetupOperationRequest, now: datetime) -> SetupOperationResult:
    timestamp = require_utc_datetime(now)
    diagnostic = (SafeDiagnostic(code="CAMERA_BUSY"),)
    if isinstance(operation, SourceTestRequest):
        return SourceTestResult(
            operation_id=operation.operation_id,
            scope=operation.scope,
            terminal_state=SetupOperationTerminalState.CAMERA_BUSY,
            observed_at=timestamp,
            fresh_until=timestamp,
            diagnostics=diagnostic,
        )
    return SetupSnapshotResult(
        operation_id=operation.operation_id,
        scope=operation.scope,
        terminal_state=SetupOperationTerminalState.CAMERA_BUSY,
        observed_at=timestamp,
        fresh_until=timestamp,
        diagnostics=diagnostic,
    )


def _unavailable_snapshot_result(request: SetupSnapshotRequest, now: datetime) -> SetupSnapshotResult:
    timestamp = require_utc_datetime(now)
    return SetupSnapshotResult(
        operation_id=request.operation_id,
        scope=request.scope,
        terminal_state=SetupOperationTerminalState.FAILED,
        observed_at=timestamp,
        fresh_until=timestamp,
        diagnostics=(SafeDiagnostic(code="SOURCE_UNAVAILABLE"),),
    )


def _definition(name: str) -> ContractDefinition:
    definition = TRUST_CONTRACT_CATALOGUE.definition(name)
    if definition is None:
        raise SetupOperationExecutionError("setup contract is unavailable")
    return definition


__all__ = [
    "LiveSetupOperationExecutor",
    "SetupCredentialSynchronizer",
    "SetupOperationExecutionError",
    "SetupOperationExecutionResult",
    "SetupOperationPollingUnavailable",
    "SetupOperationTransport",
    "SetupSnapshotCapture",
    "SetupSourceTester",
]
