"""Human administration read and facility-creation boundary for P1-036."""

from __future__ import annotations

from dataclasses import dataclass

from warehouse_vpc.cloud.access import ProtectedActionExecutor
from warehouse_vpc.cloud.audit import AuditPayload, AuditTarget
from warehouse_vpc.cloud.auth import AuthenticatedHumanSession
from warehouse_vpc.cloud.authorization import (
    AuthorizationDeniedError,
    AuthorizationPolicy,
    HumanAction,
)
from warehouse_vpc.cloud.repositories import (
    ActiveHumanMembershipRecord,
    CloudRepositoryStore,
    FacilityRecord,
)
from warehouse_vpc.contracts.identity import IdentityKind, new_identity, require_identity
from warehouse_vpc.contracts.scope import FacilityScope, OrganizationScope


class AdministrationInputError(ValueError):
    """A bounded public administration input failure."""


@dataclass(frozen=True, slots=True)
class AdministrationOrganizationContext:
    organization_id: str
    display_name: str
    is_organization_administrator: bool
    assigned_facility_ids: tuple[str, ...]


class AdministrationService:
    """Server-derived administration scope and audited facility lifecycle.

    The browser can select only coordinates returned by ``context``.  Each
    subsequent read and write still authorizes against fresh PostgreSQL state;
    no scope or role claim in a Cognito token is treated as tenant authority.
    """

    def __init__(self, store: CloudRepositoryStore) -> None:
        self._store = store
        self._executor = ProtectedActionExecutor(store)
        self._policy = AuthorizationPolicy()

    def context(
        self,
        *,
        session: AuthenticatedHumanSession,
    ) -> tuple[AdministrationOrganizationContext, ...]:
        return tuple(
            self._context_record(record)
            for record in self._store.list_active_human_memberships(session.user_id)
        )

    def list_facilities(
        self,
        *,
        session: AuthenticatedHumanSession,
        organization_id: str,
        limit: int = 100,
    ) -> tuple[FacilityRecord, ...]:
        organization = self._organization_context(session, organization_id)
        organization_scope = OrganizationScope(organization_id=organization.organization_id)
        if organization.is_organization_administrator:
            with self._store.transaction(organization_scope) as transaction:
                self._policy.require(transaction, session, HumanAction.ORGANIZATION_READ)
                return transaction.facilities.list(limit=limit)

        facilities: list[FacilityRecord] = []
        for facility_id in organization.assigned_facility_ids[:limit]:
            scope = FacilityScope(
                organization_id=organization.organization_id,
                facility_id=facility_id,
            )
            with self._store.transaction(scope) as transaction:
                self._policy.require(transaction, session, HumanAction.FACILITY_READ)
                facilities.append(transaction.facilities.get())
        return tuple(facilities)

    def get_facility(
        self,
        *,
        session: AuthenticatedHumanSession,
        organization_id: str,
        facility_id: str,
    ) -> FacilityRecord:
        scope = FacilityScope(organization_id=organization_id, facility_id=facility_id)
        with self._store.transaction(scope) as transaction:
            self._policy.require(transaction, session, HumanAction.FACILITY_READ)
            return transaction.facilities.get()

    def create_facility(
        self,
        *,
        session: AuthenticatedHumanSession,
        organization_id: str,
        display_name: str,
        time_zone: str,
    ) -> FacilityRecord:
        organization_scope = OrganizationScope(organization_id=organization_id)
        facility_id = new_identity(IdentityKind.FACILITY)
        target = AuditTarget("facility", facility_id)
        try:
            return self._executor.execute(
                session=session,
                scope=organization_scope,
                action=HumanAction.FACILITY_CREATE,
                target=target,
                # The immutable target already records the facility identity.
                # Retain no free-form display input in audit telemetry.
                payload=AuditPayload.create({"facility_id": facility_id}),
                mutation=lambda transaction: transaction.facilities.create(
                    display_name,
                    time_zone,
                    facility_id=facility_id,
                ),
            )
        except (TypeError, ValueError) as error:
            raise AdministrationInputError("The administration request is invalid.") from error

    @staticmethod
    def _context_record(
        record: ActiveHumanMembershipRecord,
    ) -> AdministrationOrganizationContext:
        return AdministrationOrganizationContext(
            organization_id=record.organization_id,
            display_name=record.organization_display_name,
            is_organization_administrator=record.is_organization_administrator,
            assigned_facility_ids=record.facility_ids,
        )

    def _organization_context(
        self,
        session: AuthenticatedHumanSession,
        organization_id: str,
    ) -> AdministrationOrganizationContext:
        validated_organization_id = require_identity(organization_id, IdentityKind.ORGANIZATION)
        for organization in self.context(session=session):
            if organization.organization_id == validated_organization_id:
                return organization
        # This has exactly the same externally visible result as authorization
        # denial and never reveals whether another tenant exists.
        raise AuthorizationDeniedError("The operation is not permitted.")


__all__ = [
    "AdministrationInputError",
    "AdministrationOrganizationContext",
    "AdministrationService",
]
