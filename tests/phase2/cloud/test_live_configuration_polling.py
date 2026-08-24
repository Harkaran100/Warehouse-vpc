"""P2-015 authenticated polling of the separate P2 live configuration ledger."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from types import SimpleNamespace

from tests.phase2.cloud.test_live_shadow_configurations import (
    PUBLISH_OPERATION,
    _profile,
    _semantic,
)
from tests.phase2.cloud.test_location_profiles import AGENT, FAC, INSTALLATION, ORG, USER
from warehouse_vpc.cloud.auth import AuthenticatedHumanSession
from warehouse_vpc.cloud.live_configuration_polling import LiveConfigurationPollingService
from warehouse_vpc.cloud.live_configurations import LiveShadowConfigurationService
from warehouse_vpc.cloud.repositories import CloudRepositoryStore
from warehouse_vpc.contracts.catalogue import (
    AdvertisedContractSupport,
    AgentCapabilityAdvertisement,
)
from warehouse_vpc.contracts.envelope import ContractEnvelope, OperationReference
from warehouse_vpc.contracts.identity import IdentityKind, new_identity
from warehouse_vpc.contracts.live import (
    LIVE_SHADOW_SCHEMA_VERSION,
    LiveShadowConfigurationPollRequest,
)
from warehouse_vpc.contracts.scope import AgentInstallationScope, FacilityScope

pytest_plugins = ("tests.phase2.cloud.test_location_profiles",)


@dataclass
class _AgentAuthenticator:
    scope: AgentInstallationScope

    def authenticate(self, **_kwargs: object) -> SimpleNamespace:
        return SimpleNamespace(scope=self.scope)


def _installation_scope() -> AgentInstallationScope:
    return AgentInstallationScope(
        organization_id=ORG,
        facility_id=FAC,
        site_agent_id=AGENT,
        agent_installation_id=INSTALLATION,
    )


def _scope() -> FacilityScope:
    return FacilityScope(organization_id=ORG, facility_id=FAC)


def _session() -> AuthenticatedHumanSession:
    now = datetime(2026, 8, 23, 12, 0, tzinfo=UTC)
    return AuthenticatedHumanSession(
        user_id=USER,
        issued_at=now,
        expires_at=now.replace(hour=13),
        authenticated_at=now,
    )


def _request(
    scope: AgentInstallationScope, *, active_id: str | None = None, active_digest: str | None = None
) -> ContractEnvelope[LiveShadowConfigurationPollRequest]:
    return ContractEnvelope[LiveShadowConfigurationPollRequest].create(
        contract_name="live-shadow.configuration-poll",
        schema_version=LIVE_SHADOW_SCHEMA_VERSION,
        operation=OperationReference(
            kind="live_shadow_configuration_poll", identity=new_identity(IdentityKind.OPERATION)
        ),
        scope=scope,
        payload=LiveShadowConfigurationPollRequest(
            correlation_id=new_identity(IdentityKind.CORRELATION),
            advertisement=AgentCapabilityAdvertisement(
                agent_software_version="0.2.0",
                supported_contracts=(
                    AdvertisedContractSupport(
                        contract_name="live-shadow.configuration", schema_versions=(1,)
                    ),
                ),
                capabilities=(
                    "live-shadow.h264-no-audio",
                    "live-shadow.mps",
                    "live-shadow.rtsp-tcp",
                ),
            ),
            active_configuration_bundle_id=active_id,
            active_configuration_content_digest=active_digest,
        ),
        produced_at=datetime(2026, 8, 24, tzinfo=UTC),
    )


def test_poll_delivers_only_the_authenticated_installation_selected_bundle_then_converges(
    store: CloudRepositoryStore,
) -> None:
    clock = [datetime(2026, 8, 23, 12, 0, tzinfo=UTC)]
    profile = _profile(store, clock)
    configurations = LiveShadowConfigurationService(store, now=lambda: clock[0])
    confirmation = configurations.confirm(
        session=_session(), scope=_scope(), semantic_configuration=_semantic(profile)
    )
    published = configurations.publish(
        session=_session(),
        scope=_scope(),
        agent_installation_id=INSTALLATION,
        request_operation_id=PUBLISH_OPERATION,
        confirmation_operation_id=confirmation.confirmation.confirmation_operation_id,
    ).bundle
    scope = _installation_scope()
    service = LiveConfigurationPollingService(store, _AgentAuthenticator(scope), now=lambda: clock[0])  # type: ignore[arg-type]

    first = _request(scope)
    delivered = service.poll(certificate_principal="a" * 64, request=first)

    assert delivered.scope == published.semantic_configuration.scope
    assert delivered.payload.request_message_id == first.message_id
    assert delivered.payload.bundle == published

    second = _request(
        scope,
        active_id=published.configuration_bundle_id,
        active_digest=published.content_digest,
    )
    unchanged = service.poll(certificate_principal="a" * 64, request=second)
    assert unchanged.scope == scope
    assert unchanged.payload.bundle is None
