"""P1-035 authorized, bounded platform-health diagnostics for human API clients."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import sqlalchemy as sa

from warehouse_vpc.cloud.access import ProtectedActionExecutor
from warehouse_vpc.cloud.audit import AuditPayload, AuditTarget
from warehouse_vpc.cloud.auth import AuthenticatedHumanSession
from warehouse_vpc.cloud.authorization import HumanAction
from warehouse_vpc.cloud.health import AgentHealthService, AgentHealthSnapshot
from warehouse_vpc.cloud.repositories import (
    DEFAULT_LIST_LIMIT,
    MAX_LIST_LIMIT,
    CloudRepositoryStore,
    CloudRepositoryTransaction,
    RepositoryNotFoundError,
)
from warehouse_vpc.cloud.schema import (
    agent_installations,
    configuration_acknowledgements,
    configuration_bundles,
    configuration_current_selections,
)
from warehouse_vpc.contracts.health import (
    HeartbeatAccelerator,
    HeartbeatFacts,
    HeartbeatObservation,
)
from warehouse_vpc.contracts.identity import IdentityKind, require_identity
from warehouse_vpc.contracts.scope import FacilityScope


@dataclass(frozen=True, slots=True)
class ConfigurationDiagnostics:
    """Desired, acknowledged, and last reported configuration coordinates."""

    selected_bundle_id: str | None
    selected_version: int | None
    selected_content_digest: str | None
    selected_at: datetime | None
    selection_reason: str | None
    acknowledged_bundle_id: str | None
    acknowledged_content_digest: str | None
    acknowledgement_result: str | None
    acknowledgement_error_code: str | None
    acknowledged_at: datetime | None
    reported_bundle_id: str | None
    reported_content_digest: str | None
    reported_status: str | None


@dataclass(frozen=True, slots=True)
class OutboxDiagnostics:
    """Current bounded edge synchronization facts, not an outbox history."""

    pending_count: int | None
    oldest_age_seconds: int | None
    quarantine_count: int | None
    last_successful_sync_at: datetime | None
    last_successful_control_contact_at: datetime | None


@dataclass(frozen=True, slots=True)
class PlatformHealthDiagnostics:
    """One human-authorized current operational view of a paired installation."""

    scope: FacilityScope
    agent_installation_id: str
    site_agent_id: str
    pairing_state: str
    health: AgentHealthSnapshot
    configuration: ConfigurationDiagnostics
    outbox: OutboxDiagnostics
    disk_free_bytes: int | None
    disk_total_bytes: int | None
    process_state: str | None
    accelerator: HeartbeatAccelerator | None
    clock_offset_milliseconds: int | None
    issue_codes: tuple[str, ...]


class PlatformHealthService:
    """Read current platform health through current tenant authority and audit it.

    The service intentionally reads P1-034's compact current projection and
    heartbeat facts.  It never queries an edge SQLite database, expands routine
    heartbeat history, or turns edge facts into a camera-stream health claim.
    """

    def __init__(self, store: CloudRepositoryStore, health: AgentHealthService) -> None:
        self._executor = ProtectedActionExecutor(store)
        self._health = health

    def get(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: FacilityScope,
        agent_installation_id: str,
    ) -> PlatformHealthDiagnostics:
        installation_id = require_identity(agent_installation_id, IdentityKind.AGENT_INSTALLATION)
        return self._executor.execute(
            session=session,
            scope=scope,
            action=HumanAction.HEALTH_READ,
            target=AuditTarget("agent-installation", installation_id),
            payload=AuditPayload.create({"agent_installation_id": installation_id}),
            mutation=lambda transaction: self._read_one(transaction, scope, installation_id),
        )

    def list_for_facility(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: FacilityScope,
        limit: int = DEFAULT_LIST_LIMIT,
    ) -> tuple[PlatformHealthDiagnostics, ...]:
        if isinstance(limit, bool) or not 1 <= limit <= MAX_LIST_LIMIT:
            raise ValueError(f"health list limit must be between 1 and {MAX_LIST_LIMIT}")
        return self._executor.execute(
            session=session,
            scope=scope,
            action=HumanAction.HEALTH_READ,
            target=AuditTarget("facility", scope.facility_id),
            payload=AuditPayload.create({"facility_id": scope.facility_id}),
            mutation=lambda transaction: self._read_facility(transaction, scope, limit),
        )

    def _read_facility(
        self, transaction: CloudRepositoryTransaction, scope: FacilityScope, limit: int
    ) -> tuple[PlatformHealthDiagnostics, ...]:
        rows = transaction._execute(
            sa.select(agent_installations.c.agent_installation_id)
            .where(
                agent_installations.c.organization_id == scope.organization_id,
                agent_installations.c.facility_id == scope.facility_id,
            )
            .order_by(agent_installations.c.agent_installation_id)
            .limit(limit)
        ).all()
        return tuple(self._read_one(transaction, scope, str(row[0])) for row in rows)

    def _read_one(
        self,
        transaction: CloudRepositoryTransaction,
        scope: FacilityScope,
        installation_id: str,
    ) -> PlatformHealthDiagnostics:
        installation = transaction._execute(
            sa.select(
                agent_installations.c.agent_installation_id,
                agent_installations.c.site_agent_id,
                agent_installations.c.pairing_state,
            ).where(
                agent_installations.c.agent_installation_id == installation_id,
                agent_installations.c.organization_id == scope.organization_id,
                agent_installations.c.facility_id == scope.facility_id,
            )
        ).mappings().one_or_none()
        if installation is None:
            raise RepositoryNotFoundError("The requested repository resource was not found.")
        # The health service owns server-time state projection and transition
        # persistence.  It repeats the same complete scope condition, so this
        # feature cannot use a valid facility grant to read a sibling agent.
        health = self._health.current_health_in_transaction(
            transaction, scope=scope, agent_installation_id=installation_id
        )
        facts = (
            HeartbeatObservation.model_validate(health.reported_snapshot).facts
            if health.reported_snapshot is not None
            else None
        )
        return PlatformHealthDiagnostics(
            scope=scope,
            agent_installation_id=installation_id,
            site_agent_id=str(installation["site_agent_id"]),
            pairing_state=str(installation["pairing_state"]),
            health=health,
            configuration=self._configuration(transaction, scope, installation_id, facts),
            outbox=OutboxDiagnostics(
                pending_count=None if facts is None else facts.outbox_pending_count,
                oldest_age_seconds=None if facts is None else facts.outbox_oldest_age_seconds,
                quarantine_count=None if facts is None else facts.outbox_quarantine_count,
                last_successful_sync_at=None if facts is None else facts.last_successful_sync_at,
                last_successful_control_contact_at=(
                    None if facts is None else facts.last_successful_control_contact_at
                ),
            ),
            disk_free_bytes=None if facts is None else facts.disk_free_bytes,
            disk_total_bytes=None if facts is None else facts.disk_total_bytes,
            process_state=None if facts is None else facts.process_state,
            accelerator=None if facts is None else facts.accelerator,
            clock_offset_milliseconds=None if facts is None else facts.clock_offset_milliseconds,
            issue_codes=() if facts is None else facts.issue_codes,
        )

    @staticmethod
    def _configuration(
        transaction: CloudRepositoryTransaction,
        scope: FacilityScope,
        installation_id: str,
        facts: HeartbeatFacts | None,
    ) -> ConfigurationDiagnostics:
        selection = transaction._execute(
            sa.select(
                configuration_current_selections.c.selected_configuration_bundle_id,
                configuration_current_selections.c.selected_at,
                configuration_current_selections.c.selection_reason,
                configuration_bundles.c.configuration_version,
                configuration_bundles.c.content_digest,
            )
            .select_from(
                configuration_current_selections.outerjoin(
                    configuration_bundles,
                    configuration_current_selections.c.selected_configuration_bundle_id
                    == configuration_bundles.c.configuration_bundle_id,
                )
            )
            .where(
                configuration_current_selections.c.agent_installation_id == installation_id,
                configuration_current_selections.c.organization_id == scope.organization_id,
                configuration_current_selections.c.facility_id == scope.facility_id,
            )
        ).mappings().one_or_none()
        acknowledgement = transaction._execute(
            sa.select(
                configuration_acknowledgements.c.configuration_bundle_id,
                configuration_acknowledgements.c.content_digest,
                configuration_acknowledgements.c.result,
                configuration_acknowledgements.c.error_code,
                configuration_acknowledgements.c.applied_at,
            )
            .where(
                configuration_acknowledgements.c.agent_installation_id == installation_id,
                configuration_acknowledgements.c.organization_id == scope.organization_id,
                configuration_acknowledgements.c.facility_id == scope.facility_id,
            )
            .order_by(
                configuration_acknowledgements.c.received_at.desc(),
                configuration_acknowledgements.c.outbox_item_id.desc(),
            )
            .limit(1)
        ).mappings().one_or_none()
        return ConfigurationDiagnostics(
            selected_bundle_id=None if selection is None else str(selection["selected_configuration_bundle_id"]),
            selected_version=None if selection is None else int(selection["configuration_version"]),
            selected_content_digest=None if selection is None else str(selection["content_digest"]),
            selected_at=None if selection is None else selection["selected_at"],
            selection_reason=None if selection is None else str(selection["selection_reason"]),
            acknowledged_bundle_id=(
                None if acknowledgement is None else str(acknowledgement["configuration_bundle_id"])
            ),
            acknowledged_content_digest=(
                None if acknowledgement is None else str(acknowledgement["content_digest"])
            ),
            acknowledgement_result=None if acknowledgement is None else str(acknowledgement["result"]),
            acknowledgement_error_code=(
                None
                if acknowledgement is None or acknowledgement["error_code"] is None
                else str(acknowledgement["error_code"])
            ),
            acknowledged_at=None if acknowledgement is None else acknowledgement["applied_at"],
            reported_bundle_id=(None if facts is None else facts.active_configuration_bundle_id),
            reported_content_digest=(None if facts is None else facts.active_configuration_content_digest),
            reported_status=None if facts is None else facts.configuration_status,
        )


__all__ = [
    "ConfigurationDiagnostics",
    "OutboxDiagnostics",
    "PlatformHealthDiagnostics",
    "PlatformHealthService",
]
