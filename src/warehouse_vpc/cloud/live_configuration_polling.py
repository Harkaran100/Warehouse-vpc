"""Authenticated outbound delivery of one selected live-shadow configuration.

Phase 1's configuration polling path remains strictly ``NON_LIVE``.  This
module reads P2-007's separate immutable ledger only after the caller's mTLS
identity has established its installation scope.  It has no browser-to-edge
route, source material, or acknowledgement authority; P2-016 later reports
the bounded applied state.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

import sqlalchemy as sa

from warehouse_vpc.cloud.agent_auth import AgentRequestAuthenticator
from warehouse_vpc.cloud.repositories import CloudRepositoryStore
from warehouse_vpc.cloud.schema import (
    live_shadow_configuration_bundles,
    live_shadow_configuration_current_selections,
)
from warehouse_vpc.contracts.canonical import canonical_sha256
from warehouse_vpc.contracts.catalogue import ContractDefinition
from warehouse_vpc.contracts.envelope import ContractEnvelope, OperationReference
from warehouse_vpc.contracts.identity import IdentityKind, new_identity
from warehouse_vpc.contracts.live import (
    LIVE_SHADOW_SCHEMA_VERSION,
    LiveShadowConfigurationBundle,
    LiveShadowConfigurationPollRequest,
    LiveShadowConfigurationPollResponse,
)
from warehouse_vpc.contracts.scope import AgentInstallationScope, FacilityScope
from warehouse_vpc.contracts.timestamps import require_utc_datetime
from warehouse_vpc.contracts.trust import TRUST_CONTRACT_CATALOGUE, validate_envelope_policy


class LiveConfigurationPollingError(RuntimeError):
    """The selected live bundle cannot safely be delivered."""


class LiveConfigurationPollingService:
    """Return at most the authenticated installation's selected live bundle."""

    def __init__(
        self,
        store: CloudRepositoryStore,
        authenticator: AgentRequestAuthenticator,
        *,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._store = store
        self._authenticator = authenticator
        self._now = now or (lambda: datetime.now(UTC))

    def poll(
        self,
        *,
        certificate_principal: str,
        request: ContractEnvelope[LiveShadowConfigurationPollRequest],
        mqtt_topic: str | None = None,
    ) -> ContractEnvelope[LiveShadowConfigurationPollResponse]:
        if not isinstance(request.payload, LiveShadowConfigurationPollRequest):
            raise TypeError("live configuration poll requires its typed request")
        request_definition = _definition("live-shadow.configuration-poll")
        try:
            validate_envelope_policy(
                request,
                request_definition,
                expected_direction=request_definition.direction,
                expected_payload_type=LiveShadowConfigurationPollRequest,
            )
        except (TypeError, ValueError) as exc:
            raise LiveConfigurationPollingError("live configuration poll is invalid") from exc
        decision = self._authenticator.authenticate(
            certificate_principal=certificate_principal,
            envelope=request,
            mqtt_topic=mqtt_topic,
        )
        bundle = self._selected_bundle(decision.scope)
        active_matches = (
            bundle is not None
            and request.payload.active_configuration_bundle_id == bundle.configuration_bundle_id
            and request.payload.active_configuration_content_digest == bundle.content_digest
        )
        response_definition = _definition("live-shadow.configuration")
        return ContractEnvelope[LiveShadowConfigurationPollResponse].create(
            contract_name=response_definition.contract_name,
            schema_version=LIVE_SHADOW_SCHEMA_VERSION,
            operation=OperationReference(
                kind=response_definition.operation_kind,
                identity=new_identity(IdentityKind.OPERATION),
            ),
            scope=(
                decision.scope
                if bundle is None or active_matches
                else bundle.semantic_configuration.scope
            ),
            payload=LiveShadowConfigurationPollResponse(
                request_message_id=request.message_id,
                bundle=None if active_matches else bundle,
            ),
            produced_at=require_utc_datetime(self._now()),
        )

    def _selected_bundle(self, scope: AgentInstallationScope) -> LiveShadowConfigurationBundle | None:
        with self._store.transaction(
            FacilityScope(organization_id=scope.organization_id, facility_id=scope.facility_id)
        ) as transaction:
            row = transaction._execute(
                sa.select(live_shadow_configuration_bundles)
                .join(
                    live_shadow_configuration_current_selections,
                    live_shadow_configuration_current_selections.c.selected_configuration_bundle_id
                    == live_shadow_configuration_bundles.c.configuration_bundle_id,
                )
                .where(
                    live_shadow_configuration_current_selections.c.organization_id == scope.organization_id,
                    live_shadow_configuration_current_selections.c.facility_id == scope.facility_id,
                    live_shadow_configuration_current_selections.c.site_agent_id == scope.site_agent_id,
                    live_shadow_configuration_current_selections.c.agent_installation_id
                    == scope.agent_installation_id,
                    live_shadow_configuration_bundles.c.organization_id == scope.organization_id,
                    live_shadow_configuration_bundles.c.facility_id == scope.facility_id,
                    live_shadow_configuration_bundles.c.site_agent_id == scope.site_agent_id,
                    live_shadow_configuration_bundles.c.agent_installation_id == scope.agent_installation_id,
                )
            ).mappings().one_or_none()
        if row is None:
            return None
        try:
            bundle = LiveShadowConfigurationBundle.model_validate(row["bundle_document"])
        except ValueError as exc:
            raise LiveConfigurationPollingError("live configuration is unavailable") from exc
        if (
            bundle.content_digest != str(row["content_digest"])
            or bundle.semantic_digest != str(row["semantic_digest"])
            or canonical_sha256(bundle.model_dump(mode="json")) != str(row["bundle_digest"])
        ):
            raise LiveConfigurationPollingError("live configuration is unavailable")
        return bundle


def _definition(name: str) -> ContractDefinition:
    definition = TRUST_CONTRACT_CATALOGUE.definition(name)
    if definition is None:
        raise LiveConfigurationPollingError("live configuration contract is unavailable")
    return definition


__all__ = ["LiveConfigurationPollingError", "LiveConfigurationPollingService"]
