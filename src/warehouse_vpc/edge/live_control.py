"""P2-015 outbound live-shadow configuration application and recovery gate.

This service composes the separate P2-007 desired-state ledger, P2-009 local
durability, and P2-011 execution adapter without changing Phase 1's NON_LIVE
configuration path.  It never accepts a browser command, source URI, or
credential value.  A caller may construct/run an adapter only from the exact
locally acknowledged bundle returned by :meth:`monitoring_bundle`.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal, Protocol

from warehouse_vpc.contracts.catalogue import (
    AdvertisedContractSupport,
    AgentCapabilityAdvertisement,
    ContractDefinition,
)
from warehouse_vpc.contracts.envelope import ContractEnvelope, OperationReference
from warehouse_vpc.contracts.identity import IdentityKind, new_identity
from warehouse_vpc.contracts.live import (
    LIVE_SHADOW_SCHEMA_VERSION,
    DesiredLiveState,
    LiveShadowConfigurationBundle,
    LiveShadowConfigurationPollRequest,
    LiveShadowConfigurationPollResponse,
)
from warehouse_vpc.contracts.scope import AgentInstallationScope, CameraScope
from warehouse_vpc.contracts.timestamps import require_utc_datetime
from warehouse_vpc.contracts.trust import TRUST_CONTRACT_CATALOGUE, validate_envelope_policy
from warehouse_vpc.edge.configuration import _paired_scope
from warehouse_vpc.edge.installation import EdgeInstallation, _bootstrap_record
from warehouse_vpc.edge.live_execution import MpsAdmission
from warehouse_vpc.edge.live_state import LiveBlockCode, LiveEdgeState, LiveRecoveryResult
from warehouse_vpc.edge.supervisor import EdgeSupervisor, ExecutionAdapter


class LiveControlError(RuntimeError):
    """A safe live-control failure with no source or credential detail."""


class LiveControlPollingUnavailable(LiveControlError):
    """The paired edge may retry its outbound configuration poll."""


class LiveConfigurationTransport(Protocol):
    def poll(
        self, request: ContractEnvelope[LiveShadowConfigurationPollRequest]
    ) -> ContractEnvelope[LiveShadowConfigurationPollResponse]: ...


class LiveCredentialCurrentness(Protocol):
    """Narrow protected-source credential check without opening a source."""

    def credential_is_current_for(self, bundle: LiveShadowConfigurationBundle) -> bool: ...


class LiveCredentialSynchronizer(Protocol):
    """Receive only the credential revision named by authenticated desired state."""

    def synchronize_live(self, bundle: LiveShadowConfigurationBundle) -> bool: ...


class LiveStorageReadiness(Protocol):
    """Storage/durability admission kept separate from source execution."""

    def require_live_reserve(self) -> None: ...


class LiveShadowAdapterFactory(Protocol):
    """Construct the P2-011 adapter only from an acknowledged exact bundle."""

    def build(self, bundle: LiveShadowConfigurationBundle) -> ExecutionAdapter[object]: ...


@dataclass(frozen=True, slots=True)
class LiveControlApplicationResult:
    disposition: Literal["NO_CHANGE", "ACKNOWLEDGED", "BLOCKED"]
    configuration_bundle_id: str | None = None
    block_code: LiveBlockCode | None = None

    def __post_init__(self) -> None:
        if self.disposition == "NO_CHANGE":
            if self.configuration_bundle_id is not None or self.block_code is not None:
                raise ValueError("an unchanged live poll cannot carry configuration details")
        elif self.configuration_bundle_id is None:
            raise ValueError("a live application result requires its configuration identity")
        elif (self.disposition == "BLOCKED") != (self.block_code is not None):
            raise ValueError("only a blocked live application carries a block code")


class LiveShadowControlService:
    """Poll, validate, durably acknowledge, and expose safe monitoring admission."""

    def __init__(
        self,
        installation: EdgeInstallation,
        state: LiveEdgeState,
        transport: LiveConfigurationTransport,
        credential_currentness: LiveCredentialCurrentness,
        mps_admission: MpsAdmission,
        storage_readiness: LiveStorageReadiness,
        *,
        credential_synchronizer: LiveCredentialSynchronizer | None = None,
        now: Callable[[], datetime] | None = None,
        advertisement: AgentCapabilityAdvertisement | None = None,
    ) -> None:
        self._installation = installation
        self._state = state
        self._transport = transport
        self._credential_currentness = credential_currentness
        self._mps_admission = mps_admission
        self._storage_readiness = storage_readiness
        self._credential_synchronizer = credential_synchronizer
        self._now = now or (lambda: datetime.now(UTC))
        self._advertisement = advertisement or _advertisement()

    def poll_and_apply(self) -> LiveControlApplicationResult:
        """Apply one cloud-selected bundle only after all local gates pass."""

        with self._installation.new_lease():
            record = _bootstrap_record(self._installation.paths)
            self._installation.record = record
            installation_scope = _paired_scope(record)
            response = self._poll(installation_scope)
            bundle = response.payload.bundle
            if bundle is None:
                return LiveControlApplicationResult("NO_CHANGE")
            self._validate_bundle_scope(installation_scope, bundle)
            self._state.require_configuration_candidate(bundle)
            if (
                bundle.desired_state is DesiredLiveState.SHADOW
                and self._credential_synchronizer is not None
            ):
                try:
                    synchronized = self._credential_synchronizer.synchronize_live(bundle)
                except Exception:  # noqa: BLE001 - credential detail stays protected.
                    raise LiveControlPollingUnavailable(
                        "live credential synchronization is unavailable"
                    ) from None
                if not synchronized:
                    raise LiveControlPollingUnavailable(
                        "live credential synchronization is unavailable"
                    )
            self._state.stage_configuration(bundle)
            block = (
                None
                if bundle.desired_state is DesiredLiveState.PAUSED
                else self._application_block(bundle)
            )
            if block is not None:
                self._state.acknowledge_configuration(
                    bundle.semantic_configuration.scope,
                    bundle.configuration_bundle_id,
                    blocked=True,
                    safe_block_code=block,
                )
                return LiveControlApplicationResult(
                    "BLOCKED", bundle.configuration_bundle_id, block
                )
            self._state.acknowledge_configuration(
                bundle.semantic_configuration.scope, bundle.configuration_bundle_id
            )
            return LiveControlApplicationResult("ACKNOWLEDGED", bundle.configuration_bundle_id)

    def monitoring_bundle(self, scope: CameraScope) -> LiveShadowConfigurationBundle | None:
        """Revalidate the exact acknowledged SHADOW bundle before adapter startup.

        This is also the restart/reconnect gate: an explicit pause, stale
        credential, changed capability, failed host admission, or low reserve
        returns ``None`` and blocks the durable state rather than reopening a
        source.
        """

        bundle = self._state.configuration_bundle(scope)
        snapshot = self._state.snapshot(scope)
        if (
            bundle is None
            or snapshot is None
            or snapshot.configuration_bundle_id != bundle.configuration_bundle_id
            or snapshot.requested_state is not DesiredLiveState.SHADOW
            or snapshot.acknowledged_state is not DesiredLiveState.SHADOW
        ):
            return None
        block = self._application_block(bundle)
        if block is not None:
            self._state.acknowledge_configuration(
                scope,
                bundle.configuration_bundle_id,
                blocked=True,
                safe_block_code=block,
            )
            return None
        return bundle

    def recover_after_restart(self, scope: CameraScope) -> tuple[LiveRecoveryResult, LiveShadowConfigurationBundle | None]:
        """Close interrupted state, then admit automatic SHADOW recovery only if safe."""

        recovery = self._state.recover_after_restart()
        return recovery, self.monitoring_bundle(scope)

    def prepare_supervisor(
        self,
        scope: CameraScope,
        factory: LiveShadowAdapterFactory,
    ) -> EdgeSupervisor[object] | None:
        """Create, but do not secretly run, one supervisor-hosted safe adapter."""

        bundle = self.monitoring_bundle(scope)
        if bundle is None:
            return None
        try:
            adapter = factory.build(bundle)
        except Exception as exc:
            # A factory cannot bypass durable safe state; leave a visible
            # bounded block rather than leaking local constructor detail.
            self._state.acknowledge_configuration(
                scope,
                bundle.configuration_bundle_id,
                blocked=True,
                safe_block_code=LiveBlockCode.CONFIGURATION_INVALID,
            )
            raise LiveControlError("live adapter preparation is unavailable") from exc
        return EdgeSupervisor(adapter)

    def _poll(
        self, scope: AgentInstallationScope
    ) -> ContractEnvelope[LiveShadowConfigurationPollResponse]:
        active = _active_identity(self._state, scope)
        request = ContractEnvelope[LiveShadowConfigurationPollRequest].create(
            contract_name="live-shadow.configuration-poll",
            schema_version=LIVE_SHADOW_SCHEMA_VERSION,
            operation=OperationReference(
                kind="live_shadow_configuration_poll",
                identity=new_identity(IdentityKind.OPERATION),
            ),
            scope=scope,
            payload=LiveShadowConfigurationPollRequest(
                correlation_id=new_identity(IdentityKind.CORRELATION),
                advertisement=self._advertisement,
                active_configuration_bundle_id=None if active is None else active[0],
                active_configuration_content_digest=None if active is None else active[1],
            ),
            produced_at=require_utc_datetime(self._now()),
        )
        try:
            response = self._transport.poll(request)
        except Exception as exc:
            raise LiveControlPollingUnavailable("live configuration polling is unavailable") from exc
        if not isinstance(response, ContractEnvelope) or not isinstance(
            response.payload, LiveShadowConfigurationPollResponse
        ):
            raise LiveControlError("live configuration response is invalid")
        definition = _definition("live-shadow.configuration")
        try:
            response.canonical_bytes()
            validate_envelope_policy(
                response,
                definition,
                expected_direction=definition.direction,
                expected_payload_type=LiveShadowConfigurationPollResponse,
            )
        except (TypeError, ValueError) as exc:
            raise LiveControlError("live configuration response is invalid") from exc
        if response.payload.request_message_id != request.message_id:
            raise LiveControlError("live configuration response is invalid")
        bundle = response.payload.bundle
        if bundle is None:
            if response.scope != scope:
                raise LiveControlError("live configuration response is invalid")
        elif response.scope != bundle.semantic_configuration.scope:
            raise LiveControlError("live configuration response is invalid")
        return response

    def _application_block(self, bundle: LiveShadowConfigurationBundle) -> LiveBlockCode | None:
        support = self._advertisement.support_for("live-shadow.configuration")
        if support is None or not any(
            bundle.compatibility.minimum_schema_version <= version <= bundle.compatibility.maximum_schema_version
            for version in support.schema_versions
        ) or not set(bundle.compatibility.required_capabilities).issubset(self._advertisement.capabilities):
            return LiveBlockCode.CAPABILITY_UNSUPPORTED
        try:
            if not self._credential_currentness.credential_is_current_for(bundle):
                return LiveBlockCode.CREDENTIAL_UNAVAILABLE
        except Exception:  # noqa: BLE001 - protected stores do not expose error detail.
            return LiveBlockCode.CREDENTIAL_UNAVAILABLE
        try:
            self._storage_readiness.require_live_reserve()
        except Exception:  # noqa: BLE001 - only the stable block reaches state.
            return LiveBlockCode.DISK_RESERVE_LOW
        try:
            self._mps_admission.require_mps()
        except Exception:  # noqa: BLE001 - host detail must not cross the boundary.
            return LiveBlockCode.HOST_ADMISSION_FAILED
        return None

    @staticmethod
    def _validate_bundle_scope(
        scope: AgentInstallationScope, bundle: LiveShadowConfigurationBundle
    ) -> None:
        camera_scope = bundle.semantic_configuration.scope
        if (
            camera_scope.organization_id != scope.organization_id
            or camera_scope.facility_id != scope.facility_id
            or camera_scope.site_agent_id != scope.site_agent_id
            or camera_scope.agent_installation_id != scope.agent_installation_id
        ):
            raise LiveControlError("live configuration scope is invalid")


def _active_identity(
    state: LiveEdgeState, scope: AgentInstallationScope
) -> tuple[str, str] | None:
    return state.active_configuration_identity(scope)


def _advertisement() -> AgentCapabilityAdvertisement:
    return AgentCapabilityAdvertisement(
        agent_software_version="0.2.0",
        supported_contracts=(
            AdvertisedContractSupport(
                contract_name="live-shadow.configuration", schema_versions=(1,)
            ),
            AdvertisedContractSupport(
                contract_name="live-shadow.configuration-poll", schema_versions=(1,)
            ),
        ),
        capabilities=("live-shadow.h264-no-audio", "live-shadow.mps", "live-shadow.rtsp-tcp"),
    )


def _definition(name: str) -> ContractDefinition:
    definition = TRUST_CONTRACT_CATALOGUE.definition(name)
    if definition is None:
        raise LiveControlError("live configuration contract is unavailable")
    return definition


__all__ = [
    "LiveConfigurationTransport",
    "LiveControlApplicationResult",
    "LiveControlError",
    "LiveControlPollingUnavailable",
    "LiveCredentialCurrentness",
    "LiveCredentialSynchronizer",
    "LiveShadowAdapterFactory",
    "LiveShadowControlService",
    "LiveStorageReadiness",
]
