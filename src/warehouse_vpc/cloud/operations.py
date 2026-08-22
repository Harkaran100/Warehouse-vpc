"""P1-038 human operations projections over established Phase 1 services."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import sqlalchemy as sa

from warehouse_vpc.cloud.access import ProtectedActionExecutor
from warehouse_vpc.cloud.audit import AuditCursor, AuditPayload, AuditRecord, AuditTarget
from warehouse_vpc.cloud.auth import AuthenticatedHumanSession
from warehouse_vpc.cloud.authorization import AuthorizationPolicy, HumanAction
from warehouse_vpc.cloud.configuration import (
    ConfigurationAcknowledgementService,
    ConfigurationPublicationService,
    PublishedConfigurationBundle,
)
from warehouse_vpc.cloud.repositories import CloudRepositoryStore, CloudRepositoryTransaction
from warehouse_vpc.cloud.schema import (
    configuration_acknowledgements,
    configuration_bundles,
    configuration_current_selections,
)
from warehouse_vpc.cloud.trust_lifecycle import (
    AgentTrustLifecycleService,
    CertificateLifecycleProvider,
    RevocationResult,
)
from warehouse_vpc.contracts.configuration import (
    ConfigurationBundle,
    ConfigurationCompatibility,
    ConfigurationDraft,
)
from warehouse_vpc.contracts.identity import CameraId, CredentialId, IdentityKind, require_identity
from warehouse_vpc.contracts.scope import AgentInstallationScope, FacilityScope


class OperationsInputError(ValueError):
    """A bounded invalid P1-038 human operations request."""


@dataclass(frozen=True, slots=True)
class ConfigurationBundleOperationsView:
    configuration_bundle_id: str
    configuration_version: int
    content_digest: str
    camera_ids: tuple[str, ...]
    credential_ids: tuple[str, ...]
    published_at: datetime
    is_selected: bool
    is_rollback_eligible: bool


@dataclass(frozen=True, slots=True)
class ConfigurationOperationsView:
    agent_installation_id: str
    site_agent_id: str
    selected_bundle_id: str | None
    delivery_status: str | None
    application_status: str | None
    acknowledgement_received_at: datetime | None
    stale_acknowledgement_count: int
    latest_stale_acknowledgement_received_at: datetime | None
    bundles: tuple[ConfigurationBundleOperationsView, ...]


class OperationsAdministrationService:
    """Compose existing P1 services without recreating their domain logic."""

    def __init__(
        self,
        store: CloudRepositoryStore,
        publication: ConfigurationPublicationService,
        acknowledgements: ConfigurationAcknowledgementService,
        trust: AgentTrustLifecycleService,
        certificate_issuer: CertificateLifecycleProvider,
    ) -> None:
        self._store = store
        self._publication = publication
        self._acknowledgements = acknowledgements
        self._trust = trust
        self._certificate_issuer = certificate_issuer
        self._executor = ProtectedActionExecutor(store)
        self._policy = AuthorizationPolicy()

    def publish_configuration(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: FacilityScope,
        agent_installation_id: str,
        camera_ids: tuple[CameraId, ...],
        credential_ids: tuple[CredentialId, ...],
    ) -> PublishedConfigurationBundle:
        installation_scope = self._installation_scope(
            session=session,
            scope=scope,
            agent_installation_id=agent_installation_id,
            action=HumanAction.CONFIGURATION_PUBLISH,
        )
        try:
            draft = ConfigurationDraft(
                scope=installation_scope,
                compatibility=ConfigurationCompatibility(
                    minimum_schema_version=1,
                    maximum_schema_version=1,
                    required_capabilities=("configuration.non-live",),
                ),
                camera_ids=camera_ids,
                credential_ids=credential_ids,
                mode="NON_LIVE",
            )
        except (TypeError, ValueError) as error:
            raise OperationsInputError("The configuration request is invalid.") from error
        return self._publication.publish(session=session, scope=scope, draft=draft)

    def configuration_view(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: FacilityScope,
        agent_installation_id: str,
    ) -> ConfigurationOperationsView:
        installation_id = require_identity(agent_installation_id, IdentityKind.AGENT_INSTALLATION)

        def read(transaction: CloudRepositoryTransaction) -> ConfigurationOperationsView:
            self._policy.require(transaction, session, HumanAction.CONFIGURATION_READ)
            installation = transaction.agent_installations.get(installation_id)
            selected = transaction._execute(
                sa.select(configuration_current_selections.c.selected_configuration_bundle_id)
                .where(
                    configuration_current_selections.c.organization_id == scope.organization_id,
                    configuration_current_selections.c.facility_id == scope.facility_id,
                    configuration_current_selections.c.agent_installation_id == installation_id,
                )
            ).scalar_one_or_none()
            selected_id = None if selected is None else str(selected)
            rows = transaction._execute(
                sa.select(configuration_bundles)
                .where(
                    configuration_bundles.c.organization_id == scope.organization_id,
                    configuration_bundles.c.facility_id == scope.facility_id,
                    configuration_bundles.c.agent_installation_id == installation_id,
                )
                .order_by(configuration_bundles.c.configuration_version.desc())
                .limit(200)
            ).mappings().all()
            applied_ids = {
                str(value)
                for value in transaction._execute(
                    sa.select(configuration_acknowledgements.c.configuration_bundle_id)
                    .where(
                        configuration_acknowledgements.c.organization_id == scope.organization_id,
                        configuration_acknowledgements.c.facility_id == scope.facility_id,
                        configuration_acknowledgements.c.agent_installation_id == installation_id,
                        configuration_acknowledgements.c.result == "APPLIED",
                    )
                ).scalars()
            }
            selected_version = next(
                (int(row["configuration_version"]) for row in rows if str(row["configuration_bundle_id"]) == selected_id),
                None,
            )
            bundles = tuple(
                ConfigurationBundleOperationsView(
                    configuration_bundle_id=str(row["configuration_bundle_id"]),
                    configuration_version=int(row["configuration_version"]),
                    content_digest=str(row["content_digest"]),
                    camera_ids=tuple(str(value) for value in row["bundle_document"]["draft"]["camera_ids"]),
                    credential_ids=tuple(str(value) for value in row["bundle_document"]["draft"]["credential_ids"]),
                    published_at=row["published_at"],
                    is_selected=str(row["configuration_bundle_id"]) == selected_id,
                    is_rollback_eligible=(
                        selected_version is not None
                        and int(row["configuration_version"]) < selected_version
                        and str(row["configuration_bundle_id"]) in applied_ids
                    ),
                )
                for row in rows
            )
            status = self._acknowledgements.status_in_transaction(
                transaction,
                AgentInstallationScope(
                    organization_id=scope.organization_id,
                    facility_id=scope.facility_id,
                    site_agent_id=installation.site_agent_id,
                    agent_installation_id=installation_id,
                )
            )
            return ConfigurationOperationsView(
                agent_installation_id=installation_id,
                site_agent_id=installation.site_agent_id,
                selected_bundle_id=selected_id,
                delivery_status=None if status is None else status.delivery_status,
                application_status=None if status is None else status.application_status,
                acknowledgement_received_at=(
                    None if status is None else status.acknowledgement_received_at
                ),
                stale_acknowledgement_count=(
                    0 if status is None else status.stale_acknowledgement_count
                ),
                latest_stale_acknowledgement_received_at=(
                    None if status is None else status.latest_stale_acknowledgement_received_at
                ),
                bundles=bundles,
            )

        return self._executor.execute(
            session=session,
            scope=scope,
            action=HumanAction.CONFIGURATION_READ,
            target=AuditTarget("agent-installation", installation_id),
            payload=AuditPayload.create({"agent_installation_id": installation_id}),
            mutation=read,
        )

    def rollback_configuration(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: FacilityScope,
        agent_installation_id: str,
        target_configuration_bundle_id: str,
    ) -> ConfigurationBundle:
        return self._acknowledgements.rollback(
            session=session,
            scope=scope,
            agent_installation_id=agent_installation_id,
            target_configuration_bundle_id=target_configuration_bundle_id,
        )

    def list_audit(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: FacilityScope,
        limit: int,
        before: AuditCursor | None,
    ) -> tuple[AuditRecord, ...]:
        return self._executor.execute(
            session=session,
            scope=scope,
            action=HumanAction.AUDIT_READ,
            target=AuditTarget("facility", scope.facility_id),
            payload=AuditPayload.create({"facility_id": scope.facility_id}),
            mutation=lambda transaction: transaction.audits.list(limit=limit, before=before),
        )

    def revoke_agent(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: FacilityScope,
        agent_installation_id: str,
    ) -> RevocationResult:
        return self._trust.revoke(
            session=session,
            scope=scope,
            agent_installation_id=agent_installation_id,
            issuer=self._certificate_issuer,
        )

    def _installation_scope(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: FacilityScope,
        agent_installation_id: str,
        action: HumanAction,
    ) -> AgentInstallationScope:
        installation_id = require_identity(agent_installation_id, IdentityKind.AGENT_INSTALLATION)
        with self._store.transaction(scope) as transaction:
            self._policy.require(transaction, session, action)
            installation = transaction.agent_installations.get(installation_id)
        return AgentInstallationScope(
            organization_id=scope.organization_id,
            facility_id=scope.facility_id,
            site_agent_id=installation.site_agent_id,
            agent_installation_id=installation_id,
        )


__all__ = [
    "ConfigurationBundleOperationsView",
    "ConfigurationOperationsView",
    "OperationsAdministrationService",
    "OperationsInputError",
]
