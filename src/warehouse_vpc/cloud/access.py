"""Audited human-access administration and single-use invitation lifecycle."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import TypeVar, cast

import sqlalchemy as sa

from warehouse_vpc.cloud.audit import (
    AuditPayload,
    AuditResult,
    AuditTarget,
    role_audit_payload,
)
from warehouse_vpc.cloud.auth import AuthenticatedHumanSession
from warehouse_vpc.cloud.authorization import (
    AuthorizationDeniedError,
    AuthorizationRepository,
    HumanAction,
    HumanRole,
)
from warehouse_vpc.cloud.repositories import (
    CloudRepositoryStore,
    CloudRepositoryTransaction,
    RepositoryConflictError,
    RepositoryNotFoundError,
    RepositoryScope,
)
from warehouse_vpc.cloud.schema import (
    facility_role_assignments,
    organization_memberships,
    organization_role_assignments,
    organizations,
    user_invitations,
    users,
)
from warehouse_vpc.contracts.identity import IdentityKind, new_identity, require_identity
from warehouse_vpc.contracts.scope import FacilityScope, OrganizationScope

INVITATION_LIFETIME = timedelta(days=7)
MIN_INVITATION_LIFETIME = timedelta(minutes=5)
MAX_INVITATION_LIFETIME = timedelta(days=7)

T = TypeVar("T")


class InvitationStatus(StrEnum):
    PENDING = "PENDING"
    ACCEPTED = "ACCEPTED"
    REVOKED = "REVOKED"


class AccessAdministrationError(RuntimeError):
    """A safe access-lifecycle failure without identity or persistence detail."""


class InvitationAcceptanceError(AccessAdministrationError):
    """A missing, expired, used, revoked, or wrong-user invitation."""


@dataclass(frozen=True, slots=True)
class InvitationRecord:
    invitation_id: str
    organization_id: str
    facility_id: str | None
    invited_user_id: str
    created_by_user_id: str
    role: HumanRole
    status: InvitationStatus
    expires_at: datetime
    accepted_at: datetime | None
    revoked_at: datetime | None
    created_at: datetime
    updated_at: datetime
    schema_version: int


def _invitation_record(row: sa.RowMapping) -> InvitationRecord:
    return InvitationRecord(
        invitation_id=str(row["invitation_id"]),
        organization_id=str(row["organization_id"]),
        facility_id=str(row["facility_id"]) if row["facility_id"] is not None else None,
        invited_user_id=str(row["invited_user_id"]),
        created_by_user_id=str(row["created_by_user_id"]),
        role=HumanRole(row["role"]),
        status=InvitationStatus(row["status"]),
        expires_at=row["expires_at"],
        accepted_at=row["accepted_at"],
        revoked_at=row["revoked_at"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        schema_version=int(row["schema_version"]),
    )


def _validate_scope_role(scope: RepositoryScope, role: HumanRole) -> None:
    if type(role) is not HumanRole:
        raise TypeError("access role must be a HumanRole")
    if role is HumanRole.ORGANIZATION_ADMINISTRATOR and type(scope) is not OrganizationScope:
        raise ValueError("organization administrator authority requires organization scope")
    if role is HumanRole.SITE_ADMINISTRATOR and type(scope) is not FacilityScope:
        raise ValueError("site administrator authority requires facility scope")


def _invitation_facility_condition(
    scope: RepositoryScope,
) -> sa.ColumnElement[bool]:
    if isinstance(scope, FacilityScope):
        return user_invitations.c.facility_id == scope.facility_id
    return user_invitations.c.facility_id.is_(None)


def _lock_organization(transaction: CloudRepositoryTransaction) -> None:
    organization_id = transaction.scope.organization_id
    row = transaction._execute(
        sa.select(organizations.c.organization_id)
        .where(organizations.c.organization_id == organization_id)
        .with_for_update()
    ).one_or_none()
    if row is None:
        raise RepositoryNotFoundError("The requested repository resource was not found.")


def _active_membership_exists(
    transaction: CloudRepositoryTransaction,
    user_id: str,
) -> bool:
    status = transaction._execute(
        sa.select(organization_memberships.c.status).where(
            organization_memberships.c.organization_id == transaction.scope.organization_id,
            organization_memberships.c.user_id == user_id,
        )
    ).scalar_one_or_none()
    return status == "ACTIVE"


def _is_last_organization_administrator(
    transaction: CloudRepositoryTransaction,
    user_id: str,
) -> bool:
    assigned = transaction._execute(
        sa.select(sa.literal(True)).where(
            sa.exists(
                sa.select(organization_role_assignments.c.user_id).where(
                    organization_role_assignments.c.organization_id
                    == transaction.scope.organization_id,
                    organization_role_assignments.c.user_id == user_id,
                )
            )
        )
    ).scalar_one_or_none()
    if assigned is None:
        return False
    active_admin_count = transaction._execute(
        sa.select(sa.func.count())
        .select_from(
            organization_role_assignments.join(
                organization_memberships,
                sa.and_(
                    organization_memberships.c.organization_id
                    == organization_role_assignments.c.organization_id,
                    organization_memberships.c.user_id == organization_role_assignments.c.user_id,
                ),
            )
        )
        .where(
            organization_role_assignments.c.organization_id == transaction.scope.organization_id,
            organization_memberships.c.status == "ACTIVE",
        )
    ).scalar_one()
    return int(active_admin_count) <= 1


class ProtectedActionExecutor:
    """Commit one authorized mutation and its success audit as one transaction."""

    def __init__(self, store: CloudRepositoryStore) -> None:
        self._store = store

    def execute(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: RepositoryScope,
        action: HumanAction,
        target: AuditTarget,
        payload: AuditPayload | None,
        mutation: Callable[[CloudRepositoryTransaction], T],
    ) -> T:
        denied = False
        results: list[T] = []
        with self._store.transaction(scope) as transaction:
            decision = AuthorizationRepository(transaction).evaluate(session, action)
            if not decision.allowed:
                denied = True
                if decision.has_historical_membership and transaction.audits.contains_target(
                    target
                ):
                    transaction.audits.append(
                        actor_user_id=decision.user_id,
                        action=action,
                        target=target,
                        result=AuditResult.DENIED,
                        payload=payload,
                    )
            else:
                results.append(mutation(transaction))
                transaction.audits.append(
                    actor_user_id=decision.user_id,
                    action=action,
                    target=target,
                    result=AuditResult.SUCCEEDED,
                    payload=payload,
                )
        if denied:
            raise AuthorizationDeniedError("The operation is not permitted.")
        if len(results) != 1:
            raise RuntimeError("protected action completed without exactly one mutation result")
        return results[0]


class AccessAdministrationService:
    """Organization-admin access changes with fresh RBAC and mandatory audit."""

    def __init__(
        self,
        store: CloudRepositoryStore,
        *,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._store = store
        self._executor = ProtectedActionExecutor(store)
        self._now = now or (lambda: datetime.now(UTC))

    def create_invitation(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: RepositoryScope,
        invited_user_id: str,
        role: HumanRole,
        lifetime: timedelta = INVITATION_LIFETIME,
    ) -> InvitationRecord:
        _validate_scope_role(scope, role)
        if not MIN_INVITATION_LIFETIME <= lifetime <= MAX_INVITATION_LIFETIME:
            raise ValueError("invitation lifetime must be between 5 minutes and 7 days")
        target_user_id = require_identity(invited_user_id, IdentityKind.USER)
        invitation_id = new_identity(IdentityKind.INVITATION)
        created_at = self._aware_now()
        expires_at = created_at + lifetime
        target = AuditTarget("invitation", invitation_id)

        def create(transaction: CloudRepositoryTransaction) -> InvitationRecord:
            _lock_organization(transaction)
            user_status = transaction._execute(
                sa.select(users.c.status).where(users.c.user_id == target_user_id)
            ).scalar_one_or_none()
            if user_status != "ACTIVE" or _active_membership_exists(transaction, target_user_id):
                raise RepositoryConflictError(
                    "The repository operation conflicts with existing state."
                )
            pending = transaction._execute(
                sa.select(sa.literal(True)).where(
                    sa.exists(
                        sa.select(user_invitations.c.invitation_id).where(
                            user_invitations.c.organization_id == scope.organization_id,
                            user_invitations.c.invited_user_id == target_user_id,
                            user_invitations.c.role == role.value,
                            _invitation_facility_condition(scope),
                            user_invitations.c.status == InvitationStatus.PENDING.value,
                            user_invitations.c.expires_at > self._aware_now(),
                        )
                    )
                )
            ).scalar_one_or_none()
            if pending is not None:
                raise RepositoryConflictError(
                    "The repository operation conflicts with existing state."
                )
            statement = (
                sa.insert(user_invitations)
                .values(
                    invitation_id=invitation_id,
                    organization_id=scope.organization_id,
                    facility_id=scope.facility_id if type(scope) is FacilityScope else None,
                    invited_user_id=target_user_id,
                    created_by_user_id=session.user_id,
                    role=role.value,
                    expires_at=expires_at,
                    created_at=created_at,
                    updated_at=created_at,
                )
                .returning(user_invitations)
            )
            return _invitation_record(transaction._execute(statement).mappings().one())

        return self._executor.execute(
            session=session,
            scope=scope,
            action=HumanAction.MEMBERSHIP_INVITE,
            target=target,
            payload=role_audit_payload(target_user_id, role),
            mutation=create,
        )

    def accept_invitation(
        self,
        *,
        session: AuthenticatedHumanSession,
        organization_scope: OrganizationScope,
        invitation_id: str,
    ) -> InvitationRecord:
        validated_invitation_id = require_identity(invitation_id, IdentityKind.INVITATION)
        target = AuditTarget("invitation", validated_invitation_id)
        now = self._aware_now()
        denied = False
        accepted: InvitationRecord | None = None
        with self._store.transaction(organization_scope) as transaction:
            # Every access-administration transition locks in organization-first
            # order so acceptance cannot deadlock with revoke or role changes.
            _lock_organization(transaction)
            row = (
                transaction._execute(
                    sa.select(user_invitations, users.c.status.label("user_status"))
                    .join(users, users.c.user_id == user_invitations.c.invited_user_id)
                    .where(
                        user_invitations.c.organization_id == organization_scope.organization_id,
                        user_invitations.c.invitation_id == validated_invitation_id,
                    )
                    .with_for_update()
                )
                .mappings()
                .one_or_none()
            )
            if row is None or row["invited_user_id"] != session.user_id:
                denied = True
            elif (
                row["user_status"] != "ACTIVE"
                or row["status"] != InvitationStatus.PENDING.value
                or row["expires_at"] <= now
            ):
                denied = True
                transaction.audits.append(
                    actor_user_id=session.user_id,
                    action=HumanAction.MEMBERSHIP_ACCEPT_INVITATION,
                    target=target,
                    result=AuditResult.DENIED,
                    payload=role_audit_payload(session.user_id, HumanRole(row["role"])),
                    facility_id=row["facility_id"],
                )
            else:
                membership_status = transaction._execute(
                    sa.select(organization_memberships.c.status).where(
                        organization_memberships.c.organization_id
                        == organization_scope.organization_id,
                        organization_memberships.c.user_id == session.user_id,
                    )
                ).scalar_one_or_none()
                if membership_status == "REVOKED":
                    transaction._execute(
                        sa.delete(organization_role_assignments).where(
                            organization_role_assignments.c.organization_id
                            == organization_scope.organization_id,
                            organization_role_assignments.c.user_id == session.user_id,
                        )
                    )
                    transaction._execute(
                        sa.delete(facility_role_assignments).where(
                            facility_role_assignments.c.organization_id
                            == organization_scope.organization_id,
                            facility_role_assignments.c.user_id == session.user_id,
                        )
                    )
                membership_insert = sa.dialects.postgresql.insert(organization_memberships).values(
                    organization_id=organization_scope.organization_id,
                    user_id=session.user_id,
                    status="ACTIVE",
                )
                transaction._execute(
                    membership_insert.on_conflict_do_update(
                        index_elements=[
                            organization_memberships.c.organization_id,
                            organization_memberships.c.user_id,
                        ],
                        set_={
                            "status": "ACTIVE",
                            "updated_at": sa.func.clock_timestamp(),
                        },
                    )
                )
                role = HumanRole(row["role"])
                if role is HumanRole.ORGANIZATION_ADMINISTRATOR:
                    role_insert = sa.dialects.postgresql.insert(
                        organization_role_assignments
                    ).values(
                        organization_id=organization_scope.organization_id,
                        user_id=session.user_id,
                        role=role.value,
                    )
                    transaction._execute(
                        role_insert.on_conflict_do_nothing(
                            index_elements=[
                                organization_role_assignments.c.organization_id,
                                organization_role_assignments.c.user_id,
                                organization_role_assignments.c.role,
                            ]
                        )
                    )
                else:
                    role_insert = sa.dialects.postgresql.insert(facility_role_assignments).values(
                        organization_id=organization_scope.organization_id,
                        facility_id=row["facility_id"],
                        user_id=session.user_id,
                        role=role.value,
                    )
                    transaction._execute(
                        role_insert.on_conflict_do_nothing(
                            index_elements=[
                                facility_role_assignments.c.organization_id,
                                facility_role_assignments.c.facility_id,
                                facility_role_assignments.c.user_id,
                                facility_role_assignments.c.role,
                            ]
                        )
                    )
                accepted_row = (
                    transaction._execute(
                        sa.update(user_invitations)
                        .where(
                            user_invitations.c.invitation_id == validated_invitation_id,
                            user_invitations.c.status == InvitationStatus.PENDING.value,
                        )
                        .values(
                            status=InvitationStatus.ACCEPTED.value,
                            accepted_at=now,
                            updated_at=sa.func.clock_timestamp(),
                        )
                        .returning(user_invitations)
                    )
                    .mappings()
                    .one_or_none()
                )
                if accepted_row is None:
                    raise RepositoryConflictError(
                        "The repository operation conflicts with existing state."
                    )
                accepted = _invitation_record(accepted_row)
                transaction.audits.append(
                    actor_user_id=session.user_id,
                    action=HumanAction.MEMBERSHIP_ACCEPT_INVITATION,
                    target=target,
                    result=AuditResult.SUCCEEDED,
                    payload=role_audit_payload(session.user_id, role),
                    facility_id=row["facility_id"],
                )
        if denied:
            raise InvitationAcceptanceError("The invitation cannot be accepted.")
        if accepted is None:
            raise RuntimeError("accepted invitation transaction returned no record")
        return accepted

    def revoke_invitation(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: RepositoryScope,
        invitation_id: str,
    ) -> InvitationRecord:
        """Revoke one pending invitation in its exact organization/facility scope."""

        validated_invitation_id = require_identity(invitation_id, IdentityKind.INVITATION)
        target = AuditTarget("invitation", validated_invitation_id)
        revoked_at = self._aware_now()

        def revoke(transaction: CloudRepositoryTransaction) -> InvitationRecord:
            _lock_organization(transaction)
            row = (
                transaction._execute(
                    sa.update(user_invitations)
                    .where(
                        user_invitations.c.organization_id == scope.organization_id,
                        user_invitations.c.invitation_id == validated_invitation_id,
                        _invitation_facility_condition(scope),
                        user_invitations.c.status == InvitationStatus.PENDING.value,
                    )
                    .values(
                        status=InvitationStatus.REVOKED.value,
                        revoked_at=revoked_at,
                        updated_at=revoked_at,
                    )
                    .returning(user_invitations)
                )
                .mappings()
                .one_or_none()
            )
            if row is None:
                raise RepositoryNotFoundError("The requested repository resource was not found.")
            return _invitation_record(row)

        return self._executor.execute(
            session=session,
            scope=scope,
            action=HumanAction.MEMBERSHIP_REVOKE_INVITATION,
            target=target,
            payload=AuditPayload.create({"invitation_id": validated_invitation_id}),
            mutation=revoke,
        )

    def assign_role(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: RepositoryScope,
        user_id: str,
        role: HumanRole,
    ) -> None:
        _validate_scope_role(scope, role)
        target_user_id = require_identity(user_id, IdentityKind.USER)

        def assign(transaction: CloudRepositoryTransaction) -> None:
            _lock_organization(transaction)
            if not _active_membership_exists(transaction, target_user_id):
                raise RepositoryNotFoundError("The requested repository resource was not found.")
            if role is HumanRole.ORGANIZATION_ADMINISTRATOR:
                statement = sa.dialects.postgresql.insert(organization_role_assignments).values(
                    organization_id=scope.organization_id,
                    user_id=target_user_id,
                    role=role.value,
                )
                transaction._execute(statement.on_conflict_do_nothing())
            else:
                facility_scope = cast(FacilityScope, scope)
                statement = sa.dialects.postgresql.insert(facility_role_assignments).values(
                    organization_id=scope.organization_id,
                    facility_id=facility_scope.facility_id,
                    user_id=target_user_id,
                    role=role.value,
                )
                transaction._execute(statement.on_conflict_do_nothing())

        self._executor.execute(
            session=session,
            scope=scope,
            action=HumanAction.ROLE_ASSIGN,
            target=AuditTarget("user", target_user_id),
            payload=role_audit_payload(target_user_id, role),
            mutation=assign,
        )

    def revoke_role(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: RepositoryScope,
        user_id: str,
        role: HumanRole,
    ) -> None:
        _validate_scope_role(scope, role)
        target_user_id = require_identity(user_id, IdentityKind.USER)
        revoked_at = self._aware_now()

        def revoke(transaction: CloudRepositoryTransaction) -> None:
            _lock_organization(transaction)
            if role is HumanRole.ORGANIZATION_ADMINISTRATOR:
                if _is_last_organization_administrator(transaction, target_user_id):
                    raise AccessAdministrationError(
                        "The final organization administrator cannot be revoked."
                    )
                statement = sa.delete(organization_role_assignments).where(
                    organization_role_assignments.c.organization_id == scope.organization_id,
                    organization_role_assignments.c.user_id == target_user_id,
                )
            else:
                facility_scope = cast(FacilityScope, scope)
                statement = sa.delete(facility_role_assignments).where(
                    facility_role_assignments.c.organization_id == scope.organization_id,
                    facility_role_assignments.c.facility_id == facility_scope.facility_id,
                    facility_role_assignments.c.user_id == target_user_id,
                )
            if transaction._execute(statement).rowcount != 1:
                raise RepositoryNotFoundError("The requested repository resource was not found.")
            transaction._execute(
                sa.update(user_invitations)
                .where(
                    user_invitations.c.organization_id == scope.organization_id,
                    user_invitations.c.invited_user_id == target_user_id,
                    user_invitations.c.role == role.value,
                    _invitation_facility_condition(scope),
                    user_invitations.c.status == InvitationStatus.PENDING.value,
                )
                .values(
                    status=InvitationStatus.REVOKED.value,
                    revoked_at=revoked_at,
                    updated_at=revoked_at,
                )
            )

        self._executor.execute(
            session=session,
            scope=scope,
            action=HumanAction.ROLE_REVOKE,
            target=AuditTarget("user", target_user_id),
            payload=role_audit_payload(target_user_id, role),
            mutation=revoke,
        )

    def revoke_membership(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: OrganizationScope,
        user_id: str,
    ) -> None:
        target_user_id = require_identity(user_id, IdentityKind.USER)
        revoked_at = self._aware_now()

        def revoke(transaction: CloudRepositoryTransaction) -> None:
            _lock_organization(transaction)
            if _is_last_organization_administrator(transaction, target_user_id):
                raise AccessAdministrationError(
                    "The final organization administrator cannot be revoked."
                )
            updated = transaction._execute(
                sa.update(organization_memberships)
                .where(
                    organization_memberships.c.organization_id == scope.organization_id,
                    organization_memberships.c.user_id == target_user_id,
                    organization_memberships.c.status == "ACTIVE",
                )
                .values(status="REVOKED", updated_at=sa.func.clock_timestamp())
            )
            if updated.rowcount != 1:
                raise RepositoryNotFoundError("The requested repository resource was not found.")
            transaction._execute(
                sa.delete(organization_role_assignments).where(
                    organization_role_assignments.c.organization_id == scope.organization_id,
                    organization_role_assignments.c.user_id == target_user_id,
                )
            )
            transaction._execute(
                sa.delete(facility_role_assignments).where(
                    facility_role_assignments.c.organization_id == scope.organization_id,
                    facility_role_assignments.c.user_id == target_user_id,
                )
            )
            transaction._execute(
                sa.update(user_invitations)
                .where(
                    user_invitations.c.organization_id == scope.organization_id,
                    user_invitations.c.invited_user_id == target_user_id,
                    user_invitations.c.status == InvitationStatus.PENDING.value,
                )
                .values(
                    status=InvitationStatus.REVOKED.value,
                    revoked_at=revoked_at,
                    updated_at=revoked_at,
                )
            )

        self._executor.execute(
            session=session,
            scope=scope,
            action=HumanAction.MEMBERSHIP_REVOKE,
            target=AuditTarget("user", target_user_id),
            payload=AuditPayload.create({"user_id": target_user_id}),
            mutation=revoke,
        )

    def _aware_now(self) -> datetime:
        value = self._now()
        if value.tzinfo is None or value.utcoffset() is None:
            raise RuntimeError("access-administration clock must be timezone-aware")
        return value.astimezone(UTC)


__all__ = [
    "INVITATION_LIFETIME",
    "AccessAdministrationError",
    "AccessAdministrationService",
    "InvitationAcceptanceError",
    "InvitationRecord",
    "InvitationStatus",
    "ProtectedActionExecutor",
]
