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
from warehouse_vpc.cloud.schema import (
    agent_installations,
    camera_credentials,
    cameras,
    configuration_acknowledgements,
    configuration_bundles,
    configuration_current_selections,
)
from warehouse_vpc.contracts.canonical import canonical_sha256
from warehouse_vpc.contracts.catalogue import AgentCapabilityAdvertisement, UpgradeRequired
from warehouse_vpc.contracts.configuration import (
    CONFIGURATION_BUNDLE_SCHEMA_VERSION,
    CONFIGURATION_CONTRACT_CATALOGUE,
    ConfigurationAcknowledgement,
    ConfigurationAcknowledgementResponse,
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


class ConfigurationAcknowledgementError(RuntimeError):
    """The cloud cannot safely persist a configuration acknowledgement."""


@dataclass(frozen=True, slots=True)
class ConfigurationStatus:
    """Truthful current projection for one selected immutable configuration."""

    selected_bundle: ConfigurationBundle
    delivery_status: str
    application_status: str | None
    acknowledgement_received_at: datetime | None
    stale_acknowledgement_count: int
    latest_stale_acknowledgement_received_at: datetime | None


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
            self._select_published_bundle(transaction, bundle, published_at)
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
    def _select_published_bundle(
        transaction: CloudRepositoryTransaction,
        bundle: ConfigurationBundle,
        selected_at: datetime,
    ) -> None:
        """Make new immutable publication the selected desired state atomically."""

        current = transaction._execute(
            sa.select(configuration_current_selections.c.selected_configuration_bundle_id)
            .where(
                configuration_current_selections.c.agent_installation_id
                == bundle.scope.agent_installation_id
            )
            .with_for_update()
        ).one_or_none()
        values = {
            "organization_id": bundle.scope.organization_id,
            "facility_id": bundle.scope.facility_id,
            "site_agent_id": bundle.scope.site_agent_id,
            "selected_configuration_bundle_id": bundle.configuration_bundle_id,
            "previous_configuration_bundle_id": None if current is None else str(current[0]),
            "selected_at": selected_at,
            "selection_reason": "PUBLISH",
            "updated_at": selected_at,
        }
        if current is None:
            transaction._execute(
                sa.insert(configuration_current_selections).values(
                    agent_installation_id=bundle.scope.agent_installation_id,
                    **values,
                )
            )
            return
        transaction._execute(
            sa.update(configuration_current_selections)
            .where(
                configuration_current_selections.c.agent_installation_id
                == bundle.scope.agent_installation_id
            )
            .values(**values)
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
            count = transaction._execute(
                sa.select(sa.func.count())
                .select_from(camera_credentials)
                .where(
                    camera_credentials.c.organization_id == scope.organization_id,
                    camera_credentials.c.facility_id == scope.facility_id,
                    camera_credentials.c.credential_id.in_(draft.credential_ids),
                    camera_credentials.c.status == "ACTIVE",
                )
            ).scalar_one()
            if int(count) != len(draft.credential_ids):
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
                .join(
                    configuration_current_selections,
                    configuration_current_selections.c.selected_configuration_bundle_id
                    == configuration_bundles.c.configuration_bundle_id,
                )
                .where(
                    configuration_current_selections.c.organization_id == scope.organization_id,
                    configuration_current_selections.c.facility_id == scope.facility_id,
                    configuration_current_selections.c.site_agent_id == scope.site_agent_id,
                    configuration_current_selections.c.agent_installation_id
                    == scope.agent_installation_id,
                    configuration_bundles.c.organization_id == scope.organization_id,
                    configuration_bundles.c.facility_id == scope.facility_id,
                    configuration_bundles.c.site_agent_id == scope.site_agent_id,
                    configuration_bundles.c.agent_installation_id == scope.agent_installation_id,
                )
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


class ConfigurationAcknowledgementService:
    """Persist one authenticated edge outcome and return a replay-safe receipt."""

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

    def acknowledge(
        self,
        *,
        certificate_principal: str,
        request: ContractEnvelope[ConfigurationAcknowledgement],
        mqtt_topic: str | None = None,
    ) -> ContractEnvelope[ConfigurationAcknowledgementResponse]:
        if not isinstance(request.payload, ConfigurationAcknowledgement):
            raise TypeError("configuration acknowledgement requires its typed request")
        definition = TRUST_CONTRACT_CATALOGUE.definition("configuration.acknowledgement")
        if definition is None:
            raise ConfigurationAcknowledgementError("configuration acknowledgement is not registered")
        try:
            validate_envelope_policy(
                request,
                definition,
                expected_direction=definition.direction,
                expected_payload_type=ConfigurationAcknowledgement,
            )
        except (TypeError, ValueError) as exc:
            raise ConfigurationAcknowledgementError("configuration acknowledgement is invalid") from exc
        decision = self._authenticator.authenticate(
            certificate_principal=certificate_principal,
            envelope=request,
            mqtt_topic=mqtt_topic,
        )
        self._persist(decision.scope, request.payload, request.payload_digest)
        response_definition = TRUST_CONTRACT_CATALOGUE.definition(
            "configuration.acknowledgement_result"
        )
        if response_definition is None:
            raise ConfigurationAcknowledgementError("configuration acknowledgement result is not registered")
        return ContractEnvelope[ConfigurationAcknowledgementResponse].create(
            contract_name=response_definition.contract_name,
            schema_version=response_definition.current_version,
            operation=OperationReference(
                kind=response_definition.operation_kind,
                identity=new_identity(IdentityKind.OPERATION),
            ),
            scope=decision.scope,
            payload=ConfigurationAcknowledgementResponse(
                request_message_id=request.message_id,
                outbox_item_id=request.payload.outbox_item_id,
            ),
            produced_at=require_utc_datetime(self._now()),
        )

    def _persist(
        self,
        scope: AgentInstallationScope,
        acknowledgement: ConfigurationAcknowledgement,
        payload_digest: str,
    ) -> None:
        received_at = require_utc_datetime(self._now())
        with self._store.transaction(
            FacilityScope(organization_id=scope.organization_id, facility_id=scope.facility_id)
        ) as transaction:
            bundle = transaction._execute(
                sa.select(configuration_bundles.c.content_digest)
                .where(
                    configuration_bundles.c.configuration_bundle_id
                    == acknowledgement.configuration_bundle_id,
                    configuration_bundles.c.organization_id == scope.organization_id,
                    configuration_bundles.c.facility_id == scope.facility_id,
                    configuration_bundles.c.site_agent_id == scope.site_agent_id,
                    configuration_bundles.c.agent_installation_id == scope.agent_installation_id,
                )
                .with_for_update()
            ).one_or_none()
            if bundle is None or str(bundle[0]) != acknowledgement.content_digest:
                raise ConfigurationAcknowledgementError("configuration acknowledgement is unavailable")
            existing = transaction._execute(
                sa.select(configuration_acknowledgements)
                .where(configuration_acknowledgements.c.outbox_item_id == acknowledgement.outbox_item_id)
                .with_for_update()
            ).mappings().one_or_none()
            if existing is not None:
                if (
                    str(existing["agent_installation_id"]) != scope.agent_installation_id
                    or str(existing["payload_digest"]) != payload_digest
                ):
                    raise ConfigurationAcknowledgementError("configuration acknowledgement conflicts")
                return
            active = acknowledgement.active_configuration
            prior = acknowledgement.prior_active_configuration
            transaction._execute(
                sa.insert(configuration_acknowledgements).values(
                    outbox_item_id=acknowledgement.outbox_item_id,
                    organization_id=scope.organization_id,
                    facility_id=scope.facility_id,
                    site_agent_id=scope.site_agent_id,
                    agent_installation_id=scope.agent_installation_id,
                    configuration_bundle_id=acknowledgement.configuration_bundle_id,
                    content_digest=acknowledgement.content_digest,
                    result=acknowledgement.result,
                    active_configuration_bundle_id=None if active is None else active.configuration_bundle_id,
                    active_content_digest=None if active is None else active.content_digest,
                    prior_configuration_bundle_id=None if prior is None else prior.configuration_bundle_id,
                    prior_content_digest=None if prior is None else prior.content_digest,
                    error_code=None if acknowledgement.error is None else acknowledgement.error.code.value,
                    applied_at=acknowledgement.applied_at,
                    received_at=received_at,
                    payload_digest=payload_digest,
                )
            )

    def status(self, scope: AgentInstallationScope) -> ConfigurationStatus | None:
        with self._store.transaction(
            FacilityScope(organization_id=scope.organization_id, facility_id=scope.facility_id)
        ) as transaction:
            return self.status_in_transaction(transaction, scope)

    def status_in_transaction(
        self,
        transaction: CloudRepositoryTransaction,
        scope: AgentInstallationScope,
    ) -> ConfigurationStatus | None:
        """Read the existing status projection from an already-scoped transaction."""

        facility_scope = FacilityScope(
            organization_id=scope.organization_id,
            facility_id=scope.facility_id,
        )
        if transaction.scope != facility_scope:
            raise ConfigurationAcknowledgementError("configuration status scope is invalid")
        selected = transaction._execute(
            sa.select(configuration_bundles)
            .join(
                configuration_current_selections,
                configuration_current_selections.c.selected_configuration_bundle_id
                == configuration_bundles.c.configuration_bundle_id,
            )
            .where(
                configuration_current_selections.c.agent_installation_id
                == scope.agent_installation_id,
                configuration_current_selections.c.organization_id == scope.organization_id,
                configuration_current_selections.c.facility_id == scope.facility_id,
                configuration_current_selections.c.site_agent_id == scope.site_agent_id,
            )
        ).mappings().one_or_none()
        if selected is None:
            return None
        latest = transaction._execute(
            sa.select(configuration_acknowledgements)
            .where(
                configuration_acknowledgements.c.agent_installation_id
                == scope.agent_installation_id,
                configuration_acknowledgements.c.configuration_bundle_id
                == selected["configuration_bundle_id"],
            )
            .order_by(configuration_acknowledgements.c.received_at.desc())
            .limit(1)
        ).mappings().one_or_none()
        stale = transaction._execute(
            sa.select(
                sa.func.count(),
                sa.func.max(configuration_acknowledgements.c.received_at),
            ).where(
                configuration_acknowledgements.c.organization_id == scope.organization_id,
                configuration_acknowledgements.c.facility_id == scope.facility_id,
                configuration_acknowledgements.c.site_agent_id == scope.site_agent_id,
                configuration_acknowledgements.c.agent_installation_id
                == scope.agent_installation_id,
                configuration_acknowledgements.c.configuration_bundle_id
                != selected["configuration_bundle_id"],
            )
        ).one()
        bundle = ConfigurationBundle.model_validate(selected["bundle_document"])
        stale_count = int(stale[0])
        latest_stale_at = None if stale[1] is None else require_utc_datetime(stale[1])
        if latest is None:
            return ConfigurationStatus(
                selected_bundle=bundle,
                delivery_status="AVAILABLE_TO_AGENT",
                application_status=None,
                acknowledgement_received_at=None,
                stale_acknowledgement_count=stale_count,
                latest_stale_acknowledgement_received_at=latest_stale_at,
            )
        return ConfigurationStatus(
            selected_bundle=bundle,
            delivery_status="DELIVERED",
            application_status=str(latest["result"]),
            acknowledgement_received_at=require_utc_datetime(latest["received_at"]),
            stale_acknowledgement_count=stale_count,
            latest_stale_acknowledgement_received_at=latest_stale_at,
        )

    def rollback(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: FacilityScope,
        agent_installation_id: str,
        target_configuration_bundle_id: str,
    ) -> ConfigurationBundle:
        """Select an older compatible immutable bundle, with authorization and audit."""

        installation_id = require_identity(agent_installation_id, IdentityKind.AGENT_INSTALLATION)
        target_id = require_identity(target_configuration_bundle_id, IdentityKind.CONFIGURATION_BUNDLE)
        executor = ProtectedActionExecutor(self._store)

        def mutation(transaction: CloudRepositoryTransaction) -> ConfigurationBundle:
            current = transaction._execute(
                sa.select(configuration_current_selections)
                .where(
                    configuration_current_selections.c.agent_installation_id == installation_id,
                    configuration_current_selections.c.organization_id == scope.organization_id,
                    configuration_current_selections.c.facility_id == scope.facility_id,
                )
                .with_for_update()
            ).mappings().one_or_none()
            target = transaction._execute(
                sa.select(configuration_bundles)
                .where(
                    configuration_bundles.c.configuration_bundle_id == target_id,
                    configuration_bundles.c.agent_installation_id == installation_id,
                    configuration_bundles.c.organization_id == scope.organization_id,
                    configuration_bundles.c.facility_id == scope.facility_id,
                )
                .with_for_update()
            ).mappings().one_or_none()
            if current is None or target is None:
                raise ConfigurationAcknowledgementError("configuration rollback is unavailable")
            if str(current["selected_configuration_bundle_id"]) == target_id:
                return ConfigurationBundle.model_validate(target["bundle_document"])
            current_version = transaction._execute(
                sa.select(configuration_bundles.c.configuration_version).where(
                    configuration_bundles.c.configuration_bundle_id
                    == current["selected_configuration_bundle_id"]
                )
            ).scalar_one()
            if int(target["configuration_version"]) >= int(current_version):
                raise ConfigurationAcknowledgementError("configuration rollback target is invalid")
            previously_applied = transaction._execute(
                sa.select(configuration_acknowledgements.c.outbox_item_id).where(
                    configuration_acknowledgements.c.agent_installation_id == installation_id,
                    configuration_acknowledgements.c.configuration_bundle_id == target_id,
                    configuration_acknowledgements.c.content_digest == target["content_digest"],
                    configuration_acknowledgements.c.result == "APPLIED",
                )
            ).one_or_none()
            if previously_applied is None:
                raise ConfigurationAcknowledgementError("configuration rollback target is unavailable")
            selected_at = require_utc_datetime(self._now())
            transaction._execute(
                sa.update(configuration_current_selections)
                .where(configuration_current_selections.c.agent_installation_id == installation_id)
                .values(
                    selected_configuration_bundle_id=target_id,
                    previous_configuration_bundle_id=current["selected_configuration_bundle_id"],
                    selected_at=selected_at,
                    selection_reason="ROLLBACK",
                    updated_at=selected_at,
                )
            )
            return ConfigurationBundle.model_validate(target["bundle_document"])

        return executor.execute(
            session=session,
            scope=scope,
            action=HumanAction.CONFIGURATION_ROLLBACK,
            target=AuditTarget("agent-installation", installation_id),
            payload=AuditPayload.create({"agent_installation_id": installation_id}),
            mutation=mutation,
        )


__all__ = [
    "ConfigurationAcknowledgementError",
    "ConfigurationAcknowledgementService",
    "ConfigurationPollingError",
    "ConfigurationPollingService",
    "ConfigurationPublicationError",
    "ConfigurationPublicationService",
    "ConfigurationStatus",
    "PublishedConfigurationBundle",
]
