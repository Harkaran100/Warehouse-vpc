"""P1-023 immutable, authorized cloud configuration publication."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

import sqlalchemy as sa

from warehouse_vpc.cloud.access import ProtectedActionExecutor
from warehouse_vpc.cloud.agent_auth import AgentRequestAuthenticator
from warehouse_vpc.cloud.audit import AuditPayload, AuditTarget
from warehouse_vpc.cloud.auth import AuthenticatedHumanSession
from warehouse_vpc.cloud.authorization import HumanAction
from warehouse_vpc.cloud.repositories import CloudRepositoryStore, CloudRepositoryTransaction
from warehouse_vpc.cloud.schema import agent_installations, cameras, configuration_bundles
from warehouse_vpc.contracts.canonical import canonical_sha256
from warehouse_vpc.contracts.catalogue import AgentCapabilityAdvertisement, UpgradeRequired
from warehouse_vpc.contracts.configuration import (
    CONFIGURATION_BUNDLE_SCHEMA_VERSION,
    CONFIGURATION_CONTRACT_CATALOGUE,
    ConfigurationBundle,
    ConfigurationDelivery,
    ConfigurationDraft,
    ConfigurationNoChange,
    ConfigurationPollRequest,
    ConfigurationPollResponse,
    ConfigurationUpgradeRequired,
)
from warehouse_vpc.contracts.envelope import ContractEnvelope, OperationReference
from warehouse_vpc.contracts.errors import ErrorCode, FieldIssue, FieldIssueCode, SafeContractError
from warehouse_vpc.contracts.identity import IdentityKind, new_identity, require_identity
from warehouse_vpc.contracts.scope import AgentInstallationScope, FacilityScope
from warehouse_vpc.contracts.timestamps import require_utc_datetime
from warehouse_vpc.contracts.trust import TRUST_CONTRACT_CATALOGUE, validate_envelope_policy


class ConfigurationPublicationError(RuntimeError):
    """A bounded configuration-publication failure without tenant detail."""


class ConfigurationPollingError(RuntimeError):
    """The cloud cannot safely select a configuration bundle for an agent."""


@dataclass(frozen=True, slots=True)
class PublishedConfigurationBundle:
    bundle: ConfigurationBundle
    published_at: datetime
    duplicate: bool


def _record(row: sa.RowMapping, *, duplicate: bool) -> PublishedConfigurationBundle:
    bundle = ConfigurationBundle.model_validate(row["bundle_document"])
    if bundle.content_digest != row["content_digest"]:
        raise ConfigurationPublicationError("The configuration bundle could not be published.")
    if canonical_sha256(bundle.as_json()) != row["bundle_digest"]:
        raise ConfigurationPublicationError("The configuration bundle could not be published.")
    return PublishedConfigurationBundle(
        bundle=bundle,
        published_at=require_utc_datetime(row["published_at"]),
        duplicate=duplicate,
    )


class ConfigurationPublicationService:
    """Publish append-only, non-live desired state for one paired installation."""

    def __init__(
        self,
        store: CloudRepositoryStore,
        *,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._store = store
        self._executor = ProtectedActionExecutor(store)
        self._now = now or (lambda: datetime.now(UTC))

    def publish(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: FacilityScope,
        draft: ConfigurationDraft,
    ) -> PublishedConfigurationBundle:
        """Validate and atomically publish a draft, defining exact duplicates.

        An exact draft retried for the same installation returns the already
        published bundle/version.  The installation row is locked before
        version selection, so concurrent distinct publications receive strictly
        increasing versions and cannot race into duplicate history.
        """

        if type(draft) is not ConfigurationDraft:
            raise TypeError("draft must be a ConfigurationDraft")
        if (
            draft.scope.organization_id != scope.organization_id
            or draft.scope.facility_id != scope.facility_id
        ):
            raise ConfigurationPublicationError("The configuration bundle could not be published.")
        if not draft.compatibility.accepts_schema_version(CONFIGURATION_BUNDLE_SCHEMA_VERSION):
            raise ConfigurationPublicationError("The configuration bundle could not be published.")
        published_at = require_utc_datetime(self._now())
        installation_id = require_identity(
            draft.scope.agent_installation_id,
            IdentityKind.AGENT_INSTALLATION,
        )
        content_digest = draft.content_digest

        def mutation(transaction: CloudRepositoryTransaction) -> PublishedConfigurationBundle:
            self._validate_installation(transaction, scope, draft)
            self._validate_references(transaction, scope, draft)
            existing = transaction._execute(
                sa.select(configuration_bundles)
                .where(
                    configuration_bundles.c.agent_installation_id == installation_id,
                    configuration_bundles.c.content_digest == content_digest,
                )
                .with_for_update()
            ).mappings().one_or_none()
            if existing is not None:
                return _record(existing, duplicate=True)

            version = int(
                transaction._execute(
                    sa.select(
                        sa.func.coalesce(
                            sa.func.max(configuration_bundles.c.configuration_version),
                            0,
                        )
                    ).where(configuration_bundles.c.agent_installation_id == installation_id)
                ).scalar_one()
            ) + 1
            bundle = ConfigurationBundle(
                configuration_bundle_id=new_identity(IdentityKind.CONFIGURATION_BUNDLE),
                configuration_version=version,
                content_digest=content_digest,
                draft=draft,
            )
            document = bundle.as_json()
            bundle_digest = canonical_sha256(document)
            row = transaction._execute(
                sa.insert(configuration_bundles)
                .values(
                    configuration_bundle_id=bundle.configuration_bundle_id,
                    organization_id=scope.organization_id,
                    facility_id=scope.facility_id,
                    site_agent_id=draft.scope.site_agent_id,
                    agent_installation_id=installation_id,
                    configuration_version=version,
                    state="PUBLISHED",
                    content_digest=content_digest,
                    bundle_digest=bundle_digest,
                    bundle_document=document,
                    published_by_user_id=require_identity(session.user_id, IdentityKind.USER),
                    published_at=published_at,
                )
                .returning(configuration_bundles)
            ).mappings().one()
            return _record(row, duplicate=False)

        return self._executor.execute(
            session=session,
            scope=scope,
            action=HumanAction.CONFIGURATION_PUBLISH,
            target=AuditTarget("agent-installation", installation_id),
            payload=AuditPayload.create({"agent_installation_id": installation_id}),
            mutation=mutation,
        )

    @staticmethod
    def _validate_installation(
        transaction: CloudRepositoryTransaction,
        scope: FacilityScope,
        draft: ConfigurationDraft,
    ) -> None:
        row = transaction._execute(
            sa.select(agent_installations.c.agent_installation_id)
            .where(
                agent_installations.c.agent_installation_id == draft.scope.agent_installation_id,
                agent_installations.c.organization_id == scope.organization_id,
                agent_installations.c.facility_id == scope.facility_id,
                agent_installations.c.site_agent_id == draft.scope.site_agent_id,
                agent_installations.c.pairing_state == "PAIRED",
            )
            .with_for_update()
        ).one_or_none()
        if row is None:
            raise ConfigurationPublicationError("The configuration bundle could not be published.")

    @staticmethod
    def _validate_references(
        transaction: CloudRepositoryTransaction,
        scope: FacilityScope,
        draft: ConfigurationDraft,
    ) -> None:
        if draft.credential_ids:
            # P1-026 owns credential rows and protected delivery.  Treat a
            # pre-P1-026 reference as unresolved rather than allowing a bundle
            # that can never be applied.
            raise ConfigurationPublicationError("The configuration bundle could not be published.")
        if not draft.camera_ids:
            return
        count = transaction._execute(
            sa.select(sa.func.count())
            .select_from(cameras)
            .where(
                cameras.c.organization_id == scope.organization_id,
                cameras.c.facility_id == scope.facility_id,
                cameras.c.camera_id.in_(draft.camera_ids),
            )
        ).scalar_one()
        if int(count) != len(draft.camera_ids):
            raise ConfigurationPublicationError("The configuration bundle could not be published.")


class ConfigurationPollingService:
    """Select one current immutable bundle after mTLS-derived agent authentication.

    P1-024 deliberately records no delivery/application projection in the cloud.
    P1-025 owns that acknowledgement state.  A poll is therefore repeatable: a
    lost response can be requested again and resolves from immutable history.
    """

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
        request: ContractEnvelope[ConfigurationPollRequest],
        mqtt_topic: str | None = None,
    ) -> ContractEnvelope[ConfigurationPollResponse]:
        """Return ``NO_CHANGE``, one compatible immutable bundle, or upgrade required."""

        if not isinstance(request.payload, ConfigurationPollRequest):
            raise TypeError("configuration poll requires a typed configuration request")
        definition = TRUST_CONTRACT_CATALOGUE.definition("configuration.poll")
        if definition is None:
            raise ConfigurationPollingError("configuration polling contract is not registered")
        try:
            validate_envelope_policy(
                request,
                definition,
                expected_direction=definition.direction,
                expected_payload_type=ConfigurationPollRequest,
            )
        except (TypeError, ValueError) as exc:
            raise ConfigurationPollingError("configuration polling request is invalid") from exc
        decision = self._authenticator.authenticate(
            certificate_principal=certificate_principal,
            envelope=request,
            mqtt_topic=mqtt_topic,
        )
        bundle = self._newest_bundle(decision.scope)
        result = self._select_result(bundle, request.payload.advertisement, request.payload)
        response_definition = TRUST_CONTRACT_CATALOGUE.definition("configuration.poll_result")
        if response_definition is None:
            raise ConfigurationPollingError("configuration polling response contract is not registered")
        return ContractEnvelope[ConfigurationPollResponse].create(
            contract_name=response_definition.contract_name,
            schema_version=response_definition.current_version,
            operation=OperationReference(
                kind=response_definition.operation_kind,
                identity=new_identity(IdentityKind.OPERATION),
            ),
            scope=decision.scope,
            payload=ConfigurationPollResponse(
                request_message_id=request.message_id,
                result=result,
            ),
            produced_at=require_utc_datetime(self._now()),
        )

    def _newest_bundle(self, scope: AgentInstallationScope) -> ConfigurationBundle | None:
        with self._store.transaction(
            FacilityScope(
                organization_id=scope.organization_id,
                facility_id=scope.facility_id,
            )
        ) as transaction:
            row = transaction._execute(
                sa.select(configuration_bundles)
                .where(
                    configuration_bundles.c.organization_id == scope.organization_id,
                    configuration_bundles.c.facility_id == scope.facility_id,
                    configuration_bundles.c.site_agent_id == scope.site_agent_id,
                    configuration_bundles.c.agent_installation_id == scope.agent_installation_id,
                    configuration_bundles.c.state == "PUBLISHED",
                )
                .order_by(configuration_bundles.c.configuration_version.desc())
                .limit(1)
            ).mappings().one_or_none()
        if row is None:
            return None
        bundle = ConfigurationBundle.model_validate(row["bundle_document"])
        if (
            bundle.content_digest != row["content_digest"]
            or canonical_sha256(bundle.as_json()) != row["bundle_digest"]
        ):
            raise ConfigurationPollingError("published configuration integrity is invalid")
        return bundle

    @staticmethod
    def _select_result(
        bundle: ConfigurationBundle | None,
        advertisement: AgentCapabilityAdvertisement,
        request: ConfigurationPollRequest,
    ) -> ConfigurationNoChange | ConfigurationDelivery | ConfigurationUpgradeRequired:
        if bundle is None:
            return ConfigurationNoChange()
        active = request.active_configuration
        if (
            active is not None
            and active.configuration_bundle_id == bundle.configuration_bundle_id
            and active.content_digest == bundle.content_digest
        ):
            return ConfigurationNoChange()
        compatibility = _bundle_compatibility(bundle, advertisement, request.correlation_id)
        if compatibility is not None:
            return ConfigurationUpgradeRequired(compatibility=compatibility)
        return ConfigurationDelivery(
            bundle=bundle,
            bundle_digest=canonical_sha256(bundle.as_json()),
        )


def _bundle_compatibility(
    bundle: ConfigurationBundle,
    advertisement: AgentCapabilityAdvertisement,
    correlation_id: str,
) -> UpgradeRequired | None:
    """Evaluate this bundle's declared schema range and capabilities freshly."""

    definition = CONFIGURATION_CONTRACT_CATALOGUE.definition("configuration.bundle")
    if definition is None:
        raise ConfigurationPollingError("configuration bundle contract is not registered")
    support = advertisement.support_for(definition.contract_name)
    if support is None or not any(
        bundle.draft.compatibility.accepts_schema_version(version)
        for version in support.schema_versions
    ):
        return UpgradeRequired(
            contract_name=definition.contract_name,
            error=SafeContractError.create(
                ErrorCode.UNSUPPORTED_SCHEMA,
                correlation_id,
                issues=(FieldIssue(path="supported_contracts", code=FieldIssueCode.UNSUPPORTED),),
            ),
        )
    if not set(bundle.draft.compatibility.required_capabilities).issubset(
        advertisement.capabilities
    ):
        return UpgradeRequired(
            contract_name=definition.contract_name,
            error=SafeContractError.create(
                ErrorCode.UNSUPPORTED_CAPABILITY,
                correlation_id,
                issues=(FieldIssue(path="capabilities", code=FieldIssueCode.UNSUPPORTED),),
            ),
        )
    return None


__all__ = [
    "ConfigurationPollingError",
    "ConfigurationPollingService",
    "ConfigurationPublicationError",
    "ConfigurationPublicationService",
    "PublishedConfigurationBundle",
]
