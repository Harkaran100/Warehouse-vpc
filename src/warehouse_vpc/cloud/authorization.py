"""Current-state, tenant-scoped human authorization for the Phase 1 control plane."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import TYPE_CHECKING

import sqlalchemy as sa

from warehouse_vpc.cloud.schema import (
    facility_role_assignments,
    organization_memberships,
    organization_role_assignments,
    users,
)
from warehouse_vpc.contracts.identity import IdentityKind, require_identity
from warehouse_vpc.contracts.scope import FacilityScope

if TYPE_CHECKING:
    from warehouse_vpc.cloud.auth import AuthenticatedHumanSession
    from warehouse_vpc.cloud.repositories import CloudRepositoryTransaction, RepositoryScope


class HumanRole(StrEnum):
    ORGANIZATION_ADMINISTRATOR = "ORGANIZATION_ADMINISTRATOR"
    SITE_ADMINISTRATOR = "SITE_ADMINISTRATOR"


class HumanAction(StrEnum):
    """Finite Phase 1 human permission catalogue consumed by later feature tickets."""

    ORGANIZATION_READ = "organization.read"
    ORGANIZATION_UPDATE = "organization.update"
    FACILITY_CREATE = "facility.create"
    FACILITY_READ = "facility.read"
    FACILITY_UPDATE = "facility.update"
    MEMBERSHIP_INVITE = "membership.invite"
    MEMBERSHIP_ACCEPT_INVITATION = "membership.accept-invitation"
    MEMBERSHIP_REVOKE_INVITATION = "membership.revoke-invitation"
    MEMBERSHIP_REVOKE = "membership.revoke"
    ROLE_ASSIGN = "role.assign"
    ROLE_REVOKE = "role.revoke"
    CAMERA_CREATE = "camera.create"
    CAMERA_READ = "camera.read"
    CAMERA_UPDATE = "camera.update"
    CAMERA_SET_STATUS = "camera.set-status"
    SITE_AGENT_CREATE = "site-agent.create"
    SITE_AGENT_READ = "site-agent.read"
    SITE_AGENT_UPDATE = "site-agent.update"
    SITE_AGENT_REVOKE = "site-agent.revoke"
    PAIRING_CREATE = "pairing.create"
    PAIRING_CONFIRM = "pairing.confirm"
    PAIRING_REVOKE = "pairing.revoke"
    PAIRING_ROTATE = "pairing.rotate"
    CREDENTIAL_CREATE = "credential.create"
    CREDENTIAL_REPLACE = "credential.replace"
    CREDENTIAL_REVOKE = "credential.revoke"
    CONFIGURATION_READ = "configuration.read"
    CONFIGURATION_PUBLISH = "configuration.publish"
    CONFIGURATION_ROLLBACK = "configuration.rollback"
    EVIDENCE_READ = "evidence.read"
    HEALTH_READ = "health.read"
    AUDIT_READ = "audit.read"
    RETENTION_UPDATE = "retention.update"
    CAMERA_SETUP_SOURCE_TEST_REQUEST = "camera-setup.source-test.request"
    CAMERA_SETUP_SNAPSHOT_REQUEST = "camera-setup.snapshot.request"
    CAMERA_SETUP_OPERATION_READ = "camera-setup.operation.read"
    CAMERA_SETUP_OPERATION_CANCEL = "camera-setup.operation.cancel"
    LOCATION_PROFILE_CREATE = "location-profile.create"
    LOCATION_PROFILE_READ = "location-profile.read"
    LIVE_SHADOW_CONFIGURATION_PREVIEW = "live-shadow-configuration.preview"
    LIVE_SHADOW_CONFIGURATION_CONFIRM = "live-shadow-configuration.confirm"
    LIVE_SHADOW_CONFIGURATION_PUBLISH = "live-shadow-configuration.publish"
    LIVE_SHADOW_CONFIGURATION_START = "live-shadow-configuration.start"
    LIVE_SHADOW_CONFIGURATION_PAUSE = "live-shadow-configuration.pause"
    LIVE_SHADOW_CONFIGURATION_READ = "live-shadow-configuration.read"
    CAMERA_OPERATION_READ = "camera-operation.read"
    LIVE_EVENT_REVIEW_READ = "live-event-review.read"
    LIVE_EVENT_REVIEW_SUBMIT = "live-event-review.submit"
    LIVE_EVENT_REPORT_READ = "live-event-report.read"
    # This action is persisted for P1-036a audit history but is intentionally
    # absent from every browser-authorized role.  AWS IAM, not a human session,
    # authorizes the internal bootstrap invocation.
    TENANT_BOOTSTRAP = "tenant.bootstrap"


_SITE_ADMINISTRATOR_ACTIONS = frozenset(
    {
        HumanAction.FACILITY_READ,
        HumanAction.FACILITY_UPDATE,
        HumanAction.CAMERA_CREATE,
        HumanAction.CAMERA_READ,
        HumanAction.CAMERA_UPDATE,
        HumanAction.CAMERA_SET_STATUS,
        HumanAction.SITE_AGENT_CREATE,
        HumanAction.SITE_AGENT_READ,
        HumanAction.SITE_AGENT_UPDATE,
        HumanAction.SITE_AGENT_REVOKE,
        HumanAction.PAIRING_CREATE,
        HumanAction.PAIRING_CONFIRM,
        HumanAction.PAIRING_REVOKE,
        HumanAction.PAIRING_ROTATE,
        HumanAction.CREDENTIAL_CREATE,
        HumanAction.CREDENTIAL_REPLACE,
        HumanAction.CREDENTIAL_REVOKE,
        HumanAction.CONFIGURATION_READ,
        HumanAction.CONFIGURATION_PUBLISH,
        HumanAction.CONFIGURATION_ROLLBACK,
        HumanAction.EVIDENCE_READ,
        HumanAction.HEALTH_READ,
        HumanAction.AUDIT_READ,
        HumanAction.CAMERA_SETUP_SOURCE_TEST_REQUEST,
        HumanAction.CAMERA_SETUP_SNAPSHOT_REQUEST,
        HumanAction.CAMERA_SETUP_OPERATION_READ,
        HumanAction.CAMERA_SETUP_OPERATION_CANCEL,
        HumanAction.LOCATION_PROFILE_CREATE,
        HumanAction.LOCATION_PROFILE_READ,
        HumanAction.LIVE_SHADOW_CONFIGURATION_PREVIEW,
        HumanAction.LIVE_SHADOW_CONFIGURATION_CONFIRM,
        HumanAction.LIVE_SHADOW_CONFIGURATION_PUBLISH,
        HumanAction.LIVE_SHADOW_CONFIGURATION_START,
        HumanAction.LIVE_SHADOW_CONFIGURATION_PAUSE,
        HumanAction.LIVE_SHADOW_CONFIGURATION_READ,
        HumanAction.CAMERA_OPERATION_READ,
        HumanAction.LIVE_EVENT_REVIEW_READ,
        HumanAction.LIVE_EVENT_REVIEW_SUBMIT,
        HumanAction.LIVE_EVENT_REPORT_READ,
    }
)
_ORGANIZATION_SCOPE_ONLY_ACTIONS = frozenset(
    {
        HumanAction.ORGANIZATION_READ,
        HumanAction.ORGANIZATION_UPDATE,
        HumanAction.FACILITY_CREATE,
        HumanAction.MEMBERSHIP_REVOKE,
        HumanAction.RETENTION_UPDATE,
    }
)
_FACILITY_SCOPE_ONLY_ACTIONS = frozenset(
    {
        HumanAction.FACILITY_READ,
        HumanAction.FACILITY_UPDATE,
        HumanAction.CAMERA_CREATE,
        HumanAction.CAMERA_READ,
        HumanAction.CAMERA_UPDATE,
        HumanAction.CAMERA_SET_STATUS,
        HumanAction.SITE_AGENT_CREATE,
        HumanAction.SITE_AGENT_READ,
        HumanAction.SITE_AGENT_UPDATE,
        HumanAction.SITE_AGENT_REVOKE,
        HumanAction.PAIRING_CREATE,
        HumanAction.PAIRING_CONFIRM,
        HumanAction.PAIRING_REVOKE,
        HumanAction.PAIRING_ROTATE,
        HumanAction.CREDENTIAL_CREATE,
        HumanAction.CREDENTIAL_REPLACE,
        HumanAction.CREDENTIAL_REVOKE,
        HumanAction.CONFIGURATION_READ,
        HumanAction.CONFIGURATION_PUBLISH,
        HumanAction.CONFIGURATION_ROLLBACK,
        HumanAction.EVIDENCE_READ,
        HumanAction.HEALTH_READ,
        HumanAction.CAMERA_SETUP_SOURCE_TEST_REQUEST,
        HumanAction.CAMERA_SETUP_SNAPSHOT_REQUEST,
        HumanAction.CAMERA_SETUP_OPERATION_READ,
        HumanAction.CAMERA_SETUP_OPERATION_CANCEL,
        HumanAction.LOCATION_PROFILE_CREATE,
        HumanAction.LOCATION_PROFILE_READ,
        HumanAction.LIVE_SHADOW_CONFIGURATION_PREVIEW,
        HumanAction.LIVE_SHADOW_CONFIGURATION_CONFIRM,
        HumanAction.LIVE_SHADOW_CONFIGURATION_PUBLISH,
        HumanAction.LIVE_SHADOW_CONFIGURATION_START,
        HumanAction.LIVE_SHADOW_CONFIGURATION_PAUSE,
        HumanAction.LIVE_SHADOW_CONFIGURATION_READ,
        HumanAction.CAMERA_OPERATION_READ,
        HumanAction.LIVE_EVENT_REVIEW_READ,
        HumanAction.LIVE_EVENT_REVIEW_SUBMIT,
        HumanAction.LIVE_EVENT_REPORT_READ,
    }
)
_ORGANIZATION_ADMINISTRATOR_ACTIONS = frozenset(HumanAction) - {
    HumanAction.MEMBERSHIP_ACCEPT_INVITATION,
    HumanAction.TENANT_BOOTSTRAP,
}
ROLE_ACTIONS = MappingProxyType(
    {
        HumanRole.ORGANIZATION_ADMINISTRATOR: _ORGANIZATION_ADMINISTRATOR_ACTIONS,
        HumanRole.SITE_ADMINISTRATOR: _SITE_ADMINISTRATOR_ACTIONS,
    }
)


class AuthorizationDeniedError(RuntimeError):
    """The current database authority does not permit the requested operation."""


@dataclass(frozen=True, slots=True)
class AuthorizationDecision:
    user_id: str
    scope: RepositoryScope
    action: HumanAction
    roles: tuple[HumanRole, ...]
    allowed: bool
    has_historical_membership: bool


@dataclass(frozen=True, slots=True)
class AuthorizedHuman:
    user_id: str
    scope: RepositoryScope
    action: HumanAction
    roles: tuple[HumanRole, ...]


class AuthorizationRepository:
    """Resolve authority from current PostgreSQL state inside the caller's transaction."""

    __slots__ = ("_transaction",)

    def __init__(self, transaction: CloudRepositoryTransaction) -> None:
        self._transaction = transaction

    def evaluate(
        self,
        session: AuthenticatedHumanSession,
        action: HumanAction,
    ) -> AuthorizationDecision:
        if type(action) is not HumanAction:
            raise TypeError("authorization action must be a HumanAction")
        user_id = require_identity(session.user_id, IdentityKind.USER)
        scope = self._transaction.scope
        membership_join = users.outerjoin(
            organization_memberships,
            sa.and_(
                organization_memberships.c.user_id == users.c.user_id,
                organization_memberships.c.organization_id == scope.organization_id,
            ),
        )
        statement = (
            sa.select(
                users.c.status.label("user_status"),
                organization_memberships.c.status.label("membership_status"),
                sa.exists(
                    sa.select(organization_role_assignments.c.user_id).where(
                        organization_role_assignments.c.organization_id == scope.organization_id,
                        organization_role_assignments.c.user_id == user_id,
                        organization_role_assignments.c.role
                        == HumanRole.ORGANIZATION_ADMINISTRATOR.value,
                    )
                ).label("organization_administrator"),
            )
            .select_from(membership_join)
            .where(users.c.user_id == user_id)
        )
        if type(scope) is FacilityScope:
            statement = statement.add_columns(
                sa.exists(
                    sa.select(facility_role_assignments.c.user_id).where(
                        facility_role_assignments.c.organization_id == scope.organization_id,
                        facility_role_assignments.c.facility_id == scope.facility_id,
                        facility_role_assignments.c.user_id == user_id,
                        facility_role_assignments.c.role == HumanRole.SITE_ADMINISTRATOR.value,
                    )
                ).label("site_administrator")
            )
        row = self._transaction._execute(statement).mappings().one_or_none()
        historical_membership = row is not None and row["membership_status"] is not None
        roles: list[HumanRole] = []
        if (
            row is not None
            and row["user_status"] == "ACTIVE"
            and row["membership_status"] == "ACTIVE"
        ):
            if row["organization_administrator"]:
                roles.append(HumanRole.ORGANIZATION_ADMINISTRATOR)
            if type(scope) is FacilityScope and row["site_administrator"]:
                roles.append(HumanRole.SITE_ADMINISTRATOR)
        role_tuple = tuple(roles)
        scope_allowed = not (
            (type(scope) is FacilityScope and action in _ORGANIZATION_SCOPE_ONLY_ACTIONS)
            or (type(scope) is not FacilityScope and action in _FACILITY_SCOPE_ONLY_ACTIONS)
        )
        allowed = scope_allowed and any(action in ROLE_ACTIONS[role] for role in role_tuple)
        return AuthorizationDecision(
            user_id=user_id,
            scope=scope,
            action=action,
            roles=role_tuple,
            allowed=allowed,
            has_historical_membership=historical_membership,
        )


class AuthorizationPolicy:
    """Central fail-closed policy; callers never infer access from token claims."""

    def require(
        self,
        transaction: CloudRepositoryTransaction,
        session: AuthenticatedHumanSession,
        action: HumanAction,
    ) -> AuthorizedHuman:
        decision = AuthorizationRepository(transaction).evaluate(session, action)
        if not decision.allowed:
            raise AuthorizationDeniedError("The operation is not permitted.")
        return AuthorizedHuman(
            user_id=decision.user_id,
            scope=decision.scope,
            action=decision.action,
            roles=decision.roles,
        )


__all__ = [
    "ROLE_ACTIONS",
    "AuthorizationDecision",
    "AuthorizationDeniedError",
    "AuthorizationPolicy",
    "AuthorizationRepository",
    "AuthorizedHuman",
    "HumanAction",
    "HumanRole",
]
