from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa

import warehouse_vpc.cloud.audit as audit_module
from warehouse_vpc.cloud.access import (
    AccessAdministrationError,
    AccessAdministrationService,
    InvitationAcceptanceError,
    InvitationStatus,
    ProtectedActionExecutor,
)
from warehouse_vpc.cloud.audit import AuditCursor, AuditPayload, AuditResult, AuditTarget
from warehouse_vpc.cloud.auth import AuthenticatedHumanSession
from warehouse_vpc.cloud.authorization import (
    ROLE_ACTIONS,
    AuthorizationDeniedError,
    AuthorizationPolicy,
    HumanAction,
    HumanRole,
)
from warehouse_vpc.cloud.database import CloudDatabaseConfig, create_cloud_engine
from warehouse_vpc.cloud.migrations import upgrade_database
from warehouse_vpc.cloud.repositories import (
    CameraStatus,
    CloudRepositoryStore,
    RepositoryConflictError,
    RepositoryNotFoundError,
)
from warehouse_vpc.cloud.schema import metadata
from warehouse_vpc.contracts.scope import FacilityScope, OrganizationScope
from warehouse_vpc.observability import REDACTED, Canary, CanaryClass

ORG_A = "org_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
ORG_B = "org_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
FAC_A = "fac_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
FAC_A2 = "fac_cccccccccccccccccccccccccccccccc"
FAC_B = "fac_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
ADMIN_A = "usr_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
SITE_A = "usr_cccccccccccccccccccccccccccccccc"
INVITED_A = "usr_dddddddddddddddddddddddddddddddd"
INVITED_A2 = "usr_eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee"
ADMIN_B = "usr_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
CAM_A = "cam_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
CAM_B = "cam_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
NOW = datetime(2026, 8, 15, 18, 0, tzinfo=UTC)


def _session(user_id: str) -> AuthenticatedHumanSession:
    return AuthenticatedHumanSession(
        user_id=user_id,
        issued_at=NOW - timedelta(minutes=1),
        expires_at=NOW + timedelta(minutes=14),
        authenticated_at=NOW - timedelta(hours=1),
    )


def _organization_scope(organization_id: str = ORG_A) -> OrganizationScope:
    return OrganizationScope(organization_id=organization_id)


def _facility_scope(
    organization_id: str = ORG_A,
    facility_id: str = FAC_A,
) -> FacilityScope:
    return FacilityScope(organization_id=organization_id, facility_id=facility_id)


def _seed(database_url: str) -> CloudRepositoryStore:
    config = CloudDatabaseConfig(database_url=database_url)
    upgrade_database(config)
    engine = create_cloud_engine(config)
    try:
        with engine.begin() as connection:
            connection.execute(
                sa.insert(metadata.tables["organizations"]),
                [
                    {"organization_id": ORG_A, "display_name": "Tenant A"},
                    {"organization_id": ORG_B, "display_name": "Tenant B"},
                ],
            )
            connection.execute(
                sa.insert(metadata.tables["users"]),
                [
                    {
                        "user_id": user_id,
                        "identity_provider_issuer": "https://identity.example.test/pool",
                        "identity_provider_subject": f"subject-{index}",
                    }
                    for index, user_id in enumerate(
                        (ADMIN_A, SITE_A, INVITED_A, INVITED_A2, ADMIN_B), start=1
                    )
                ],
            )
            connection.execute(
                sa.insert(metadata.tables["facilities"]),
                [
                    {
                        "facility_id": FAC_A,
                        "organization_id": ORG_A,
                        "display_name": "Facility A",
                        "time_zone": "America/Toronto",
                    },
                    {
                        "facility_id": FAC_A2,
                        "organization_id": ORG_A,
                        "display_name": "Facility A2",
                        "time_zone": "America/Toronto",
                    },
                    {
                        "facility_id": FAC_B,
                        "organization_id": ORG_B,
                        "display_name": "Facility B",
                        "time_zone": "America/New_York",
                    },
                ],
            )
            connection.execute(
                sa.insert(metadata.tables["organization_memberships"]),
                [
                    {"organization_id": ORG_A, "user_id": ADMIN_A},
                    {"organization_id": ORG_A, "user_id": SITE_A},
                    {"organization_id": ORG_B, "user_id": ADMIN_B},
                ],
            )
            connection.execute(
                sa.insert(metadata.tables["organization_role_assignments"]),
                [
                    {"organization_id": ORG_A, "user_id": ADMIN_A},
                    {"organization_id": ORG_B, "user_id": ADMIN_B},
                ],
            )
            connection.execute(
                sa.insert(metadata.tables["facility_role_assignments"]).values(
                    organization_id=ORG_A,
                    facility_id=FAC_A,
                    user_id=SITE_A,
                )
            )
            connection.execute(
                sa.insert(metadata.tables["cameras"]),
                [
                    {
                        "camera_id": CAM_A,
                        "organization_id": ORG_A,
                        "facility_id": FAC_A,
                        "display_name": "Camera A",
                        "time_zone": "America/Toronto",
                    },
                    {
                        "camera_id": CAM_B,
                        "organization_id": ORG_B,
                        "facility_id": FAC_B,
                        "display_name": "Camera B",
                        "time_zone": "America/New_York",
                    },
                ],
            )
    finally:
        engine.dispose()
    return CloudRepositoryStore(config)


def _rows(database_url: str, table: str) -> list[sa.RowMapping]:
    config = CloudDatabaseConfig(database_url=database_url)
    engine = create_cloud_engine(config)
    try:
        with engine.connect() as connection:
            return list(connection.execute(sa.select(metadata.tables[table])).mappings())
    finally:
        engine.dispose()


def test_permission_catalogue_is_finite_immutable_and_least_privilege() -> None:
    assert ROLE_ACTIONS[HumanRole.ORGANIZATION_ADMINISTRATOR] == (
        frozenset(HumanAction)
        - {HumanAction.MEMBERSHIP_ACCEPT_INVITATION, HumanAction.TENANT_BOOTSTRAP}
    )
    assert HumanAction.CAMERA_READ in ROLE_ACTIONS[HumanRole.SITE_ADMINISTRATOR]
    assert HumanAction.TENANT_BOOTSTRAP not in ROLE_ACTIONS[HumanRole.SITE_ADMINISTRATOR]
    assert HumanAction.MEMBERSHIP_INVITE not in ROLE_ACTIONS[HumanRole.SITE_ADMINISTRATOR]
    assert HumanAction.RETENTION_UPDATE not in ROLE_ACTIONS[HumanRole.SITE_ADMINISTRATOR]
    with pytest.raises(TypeError):
        ROLE_ACTIONS[HumanRole.SITE_ADMINISTRATOR] = frozenset(HumanAction)  # type: ignore[index]


def test_current_database_state_controls_org_site_stale_and_cross_tenant_authority(
    isolated_cloud_database_url: str,
) -> None:
    with _seed(isolated_cloud_database_url) as store:
        policy = AuthorizationPolicy()
        with store.transaction(_organization_scope()) as transaction:
            assert policy.require(
                transaction,
                _session(ADMIN_A),
                HumanAction.MEMBERSHIP_INVITE,
            ).roles == (HumanRole.ORGANIZATION_ADMINISTRATOR,)
            with pytest.raises(AuthorizationDeniedError):
                policy.require(transaction, _session(SITE_A), HumanAction.FACILITY_READ)

        with store.transaction(_facility_scope()) as transaction:
            site_authority = policy.require(
                transaction,
                _session(SITE_A),
                HumanAction.CAMERA_READ,
            )
            assert site_authority.roles == (HumanRole.SITE_ADMINISTRATOR,)
            with pytest.raises(AuthorizationDeniedError):
                policy.require(transaction, _session(SITE_A), HumanAction.MEMBERSHIP_INVITE)

        with (
            store.transaction(_facility_scope(facility_id=FAC_A2)) as transaction,
            pytest.raises(AuthorizationDeniedError),
        ):
            policy.require(transaction, _session(SITE_A), HumanAction.CAMERA_READ)
        with (
            store.transaction(_organization_scope(ORG_B)) as transaction,
            pytest.raises(AuthorizationDeniedError),
        ):
            policy.require(transaction, _session(ADMIN_A), HumanAction.AUDIT_READ)
        with (
            store.transaction(
                _organization_scope("org_ffffffffffffffffffffffffffffffff")
            ) as transaction,
            pytest.raises(AuthorizationDeniedError),
        ):
            policy.require(transaction, _session(ADMIN_A), HumanAction.AUDIT_READ)

        with store.transaction(_organization_scope()) as transaction:
            transaction._execute(
                sa.update(metadata.tables["organization_memberships"])
                .where(
                    metadata.tables["organization_memberships"].c.organization_id == ORG_A,
                    metadata.tables["organization_memberships"].c.user_id == SITE_A,
                )
                .values(status="REVOKED", updated_at=sa.func.clock_timestamp())
            )
        with (
            store.transaction(_facility_scope()) as transaction,
            pytest.raises(AuthorizationDeniedError),
        ):
            policy.require(transaction, _session(SITE_A), HumanAction.CAMERA_READ)

        with store.transaction(_organization_scope()) as transaction:
            transaction._execute(
                sa.update(metadata.tables["users"])
                .where(metadata.tables["users"].c.user_id == ADMIN_A)
                .values(status="DISABLED", updated_at=sa.func.clock_timestamp())
            )
        with (
            store.transaction(_organization_scope()) as transaction,
            pytest.raises(AuthorizationDeniedError),
        ):
            policy.require(transaction, _session(ADMIN_A), HumanAction.ORGANIZATION_UPDATE)


def test_protected_mutation_and_audit_commit_atomically_and_audit_failure_rolls_back(
    isolated_cloud_database_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with _seed(isolated_cloud_database_url) as store:
        executor = ProtectedActionExecutor(store)
        executor.execute(
            session=_session(ADMIN_A),
            scope=_facility_scope(),
            action=HumanAction.CAMERA_SET_STATUS,
            target=AuditTarget("camera", CAM_A),
            payload=AuditPayload.create({"camera_id": CAM_A}),
            mutation=lambda transaction: transaction.cameras.set_status(CAM_A, CameraStatus.PAUSED),
        )
        with store.transaction(_facility_scope()) as transaction:
            first_audit = transaction.audits.list()[0]
            assert first_audit.result is AuditResult.SUCCEEDED
            assert first_audit.action is HumanAction.CAMERA_SET_STATUS
            assert transaction.cameras.get(CAM_A).status is CameraStatus.PAUSED

        monkeypatch.setattr(audit_module, "new_identity", lambda _kind: first_audit.operation_id)
        with pytest.raises(RepositoryConflictError):
            executor.execute(
                session=_session(ADMIN_A),
                scope=_facility_scope(),
                action=HumanAction.CAMERA_SET_STATUS,
                target=AuditTarget("camera", CAM_A),
                payload=AuditPayload.create({"camera_id": CAM_A}),
                mutation=lambda transaction: transaction.cameras.set_status(
                    CAM_A, CameraStatus.REGISTERED
                ),
            )
        with store.transaction(_facility_scope()) as transaction:
            assert transaction.cameras.get(CAM_A).status is CameraStatus.PAUSED
            assert len(transaction.audits.list()) == 1


def test_action_scope_shape_is_enforced_even_for_organization_administrators(
    isolated_cloud_database_url: str,
) -> None:
    with _seed(isolated_cloud_database_url) as store:
        policy = AuthorizationPolicy()
        with (
            store.transaction(_organization_scope()) as transaction,
            pytest.raises(AuthorizationDeniedError),
        ):
            policy.require(transaction, _session(ADMIN_A), HumanAction.CAMERA_READ)
        with (
            store.transaction(_facility_scope()) as transaction,
            pytest.raises(AuthorizationDeniedError),
        ):
            policy.require(transaction, _session(ADMIN_A), HumanAction.ORGANIZATION_UPDATE)


def test_audit_target_must_exist_in_exact_scope_and_rolls_back_mutation(
    isolated_cloud_database_url: str,
) -> None:
    with _seed(isolated_cloud_database_url) as store:
        executor = ProtectedActionExecutor(store)
        with pytest.raises(ValueError, match="audit target must belong"):
            executor.execute(
                session=_session(ADMIN_A),
                scope=_facility_scope(),
                action=HumanAction.CAMERA_SET_STATUS,
                target=AuditTarget("camera", CAM_B),
                payload=None,
                mutation=lambda transaction: transaction.cameras.set_status(
                    CAM_A, CameraStatus.PAUSED
                ),
            )
        with store.transaction(_facility_scope()) as transaction:
            assert transaction.cameras.get(CAM_A).status is CameraStatus.REGISTERED
            assert transaction.audits.list() == ()


def test_revoked_authority_denial_is_audited_without_mutating_and_cross_tenant_is_not(
    isolated_cloud_database_url: str,
) -> None:
    with _seed(isolated_cloud_database_url) as store:
        with store.transaction(_organization_scope()) as transaction:
            transaction._execute(
                sa.update(metadata.tables["organization_memberships"])
                .where(
                    metadata.tables["organization_memberships"].c.organization_id == ORG_A,
                    metadata.tables["organization_memberships"].c.user_id == SITE_A,
                )
                .values(status="REVOKED", updated_at=sa.func.clock_timestamp())
            )
        executor = ProtectedActionExecutor(store)
        with pytest.raises(AuthorizationDeniedError):
            executor.execute(
                session=_session(SITE_A),
                scope=_facility_scope(),
                action=HumanAction.CAMERA_SET_STATUS,
                target=AuditTarget("camera", CAM_A),
                payload=None,
                mutation=lambda transaction: transaction.cameras.set_status(
                    CAM_A, CameraStatus.PAUSED
                ),
            )
        with store.transaction(_facility_scope()) as transaction:
            assert transaction.cameras.get(CAM_A).status is CameraStatus.REGISTERED
            assert transaction.audits.list()[0].result is AuditResult.DENIED

        with pytest.raises(AuthorizationDeniedError):
            executor.execute(
                session=_session(ADMIN_B),
                scope=_organization_scope(),
                action=HumanAction.ORGANIZATION_UPDATE,
                target=AuditTarget("organization", ORG_A),
                payload=None,
                mutation=lambda transaction: transaction.organizations.rename("Forbidden"),
            )
        with store.transaction(_organization_scope()) as transaction:
            assert transaction.organizations.get().display_name == "Tenant A"
            assert len(transaction.audits.list()) == 1


def test_audit_reads_are_facility_isolated_and_use_bounded_stable_pagination(
    isolated_cloud_database_url: str,
) -> None:
    with _seed(isolated_cloud_database_url) as store:
        executor = ProtectedActionExecutor(store)
        executor.execute(
            session=_session(ADMIN_A),
            scope=_facility_scope(),
            action=HumanAction.CAMERA_SET_STATUS,
            target=AuditTarget("camera", CAM_A),
            payload=None,
            mutation=lambda transaction: transaction.cameras.set_status(CAM_A, CameraStatus.PAUSED),
        )
        executor.execute(
            session=_session(ADMIN_A),
            scope=_facility_scope(facility_id=FAC_A2),
            action=HumanAction.FACILITY_UPDATE,
            target=AuditTarget("facility", FAC_A2),
            payload=None,
            mutation=lambda transaction: transaction.facilities.update(
                display_name="Facility A2 Updated",
                time_zone="America/Toronto",
            ),
        )

        with store.transaction(_facility_scope()) as transaction:
            assert [record.target.resource_id for record in transaction.audits.list()] == [CAM_A]
        with store.transaction(_facility_scope(facility_id=FAC_A2)) as transaction:
            assert [record.target.resource_id for record in transaction.audits.list()] == [FAC_A2]
        with store.transaction(_organization_scope()) as transaction:
            first_page = transaction.audits.list(limit=1)
            second_page = transaction.audits.list(
                limit=1,
                before=AuditCursor(
                    occurred_at=first_page[0].occurred_at,
                    operation_id=first_page[0].operation_id,
                ),
            )
            assert len(first_page) == len(second_page) == 1
            assert first_page[0].operation_id != second_page[0].operation_id
            with pytest.raises(ValueError, match="limit"):
                transaction.audits.list(limit=201)


def test_audit_payload_is_bounded_allowlisted_and_never_retains_secret_material() -> None:
    canary = Canary.generate("RUN12345", CanaryClass.SESSION).value
    payload = AuditPayload.create(
        {
            "user_id": INVITED_A,
            "role": HumanRole.SITE_ADMINISTRATOR.value,
            "token": canary,
        }
    )
    assert canary.encode() not in payload.encoded
    assert payload.as_json()["token"] == REDACTED
    with pytest.raises(ValueError, match="canonical and secret-safe"):
        AuditPayload(encoded=(f'{{"token":"{canary}"}}').encode())
    with pytest.raises(ValueError, match="secret-like"):
        AuditPayload.create({"role": f"Bearer {canary}"})
    with pytest.raises(ValueError, match="allowlisted"):
        AuditTarget("unreviewed-resource", INVITED_A)


def test_pending_invitation_can_be_revoked_only_in_scope_and_never_accepted(
    isolated_cloud_database_url: str,
) -> None:
    with _seed(isolated_cloud_database_url) as store:
        service = AccessAdministrationService(store, now=lambda: NOW)
        invitation = service.create_invitation(
            session=_session(ADMIN_A),
            scope=_facility_scope(),
            invited_user_id=INVITED_A,
            role=HumanRole.SITE_ADMINISTRATOR,
        )

        with pytest.raises(AuthorizationDeniedError):
            service.revoke_invitation(
                session=_session(SITE_A),
                scope=_facility_scope(),
                invitation_id=invitation.invitation_id,
            )
        with pytest.raises(RepositoryNotFoundError):
            service.revoke_invitation(
                session=_session(ADMIN_A),
                scope=_facility_scope(facility_id=FAC_A2),
                invitation_id=invitation.invitation_id,
            )

        revoked = service.revoke_invitation(
            session=_session(ADMIN_A),
            scope=_facility_scope(),
            invitation_id=invitation.invitation_id,
        )
        assert revoked.status is InvitationStatus.REVOKED
        assert revoked.revoked_at == NOW
        with pytest.raises(InvitationAcceptanceError):
            service.accept_invitation(
                session=_session(INVITED_A),
                organization_scope=_organization_scope(),
                invitation_id=invitation.invitation_id,
            )
        with store.transaction(_facility_scope()) as transaction:
            actions = [record.action for record in transaction.audits.list()]
            assert HumanAction.MEMBERSHIP_REVOKE_INVITATION in actions
            assert HumanAction.MEMBERSHIP_ACCEPT_INVITATION in actions


def test_invitation_acceptance_is_server_scoped_single_use_and_grants_exact_role(
    isolated_cloud_database_url: str,
) -> None:
    with _seed(isolated_cloud_database_url) as store:
        service = AccessAdministrationService(store, now=lambda: NOW)
        invitation = service.create_invitation(
            session=_session(ADMIN_A),
            scope=_facility_scope(),
            invited_user_id=INVITED_A,
            role=HumanRole.SITE_ADMINISTRATOR,
        )
        assert invitation.status is InvitationStatus.PENDING
        assert invitation.expires_at == NOW + timedelta(days=7)

        with pytest.raises(InvitationAcceptanceError):
            service.accept_invitation(
                session=_session(INVITED_A),
                organization_scope=_organization_scope(ORG_B),
                invitation_id=invitation.invitation_id,
            )
        with pytest.raises(InvitationAcceptanceError):
            service.accept_invitation(
                session=_session(INVITED_A2),
                organization_scope=_organization_scope(),
                invitation_id=invitation.invitation_id,
            )
        assert (
            _rows(isolated_cloud_database_url, "organization_memberships")[-1]["user_id"]
            != INVITED_A
        )

        accepted = service.accept_invitation(
            session=_session(INVITED_A),
            organization_scope=_organization_scope(),
            invitation_id=invitation.invitation_id,
        )
        assert accepted.status is InvitationStatus.ACCEPTED
        with store.transaction(_facility_scope()) as transaction:
            authority = AuthorizationPolicy().require(
                transaction,
                _session(INVITED_A),
                HumanAction.CAMERA_READ,
            )
            assert authority.roles == (HumanRole.SITE_ADMINISTRATOR,)
            audit = transaction.audits.list()
            assert [record.result for record in audit].count(AuditResult.SUCCEEDED) == 2

        with pytest.raises(InvitationAcceptanceError):
            service.accept_invitation(
                session=_session(INVITED_A),
                organization_scope=_organization_scope(),
                invitation_id=invitation.invitation_id,
            )
        with store.transaction(_facility_scope()) as transaction:
            assert transaction.audits.list()[0].result is AuditResult.DENIED


def test_expired_and_concurrently_replayed_invitations_never_double_grant(
    isolated_cloud_database_url: str,
) -> None:
    with _seed(isolated_cloud_database_url) as store:
        creator = AccessAdministrationService(store, now=lambda: NOW)
        expired = creator.create_invitation(
            session=_session(ADMIN_A),
            scope=_facility_scope(),
            invited_user_id=INVITED_A,
            role=HumanRole.SITE_ADMINISTRATOR,
            lifetime=timedelta(minutes=5),
        )
        late = AccessAdministrationService(store, now=lambda: NOW + timedelta(minutes=6))
        with pytest.raises(InvitationAcceptanceError):
            late.accept_invitation(
                session=_session(INVITED_A),
                organization_scope=_organization_scope(),
                invitation_id=expired.invitation_id,
            )

        concurrent_invitation = creator.create_invitation(
            session=_session(ADMIN_A),
            scope=_facility_scope(),
            invited_user_id=INVITED_A2,
            role=HumanRole.SITE_ADMINISTRATOR,
        )

        def accept() -> str:
            try:
                creator.accept_invitation(
                    session=_session(INVITED_A2),
                    organization_scope=_organization_scope(),
                    invitation_id=concurrent_invitation.invitation_id,
                )
            except InvitationAcceptanceError:
                return "denied"
            return "accepted"

        with ThreadPoolExecutor(max_workers=2) as executor:
            outcomes = sorted(executor.map(lambda _index: accept(), range(2)))
        assert outcomes == ["accepted", "denied"]
        memberships = [
            row
            for row in _rows(isolated_cloud_database_url, "organization_memberships")
            if row["organization_id"] == ORG_A and row["user_id"] == INVITED_A2
        ]
        roles = [
            row
            for row in _rows(isolated_cloud_database_url, "facility_role_assignments")
            if row["organization_id"] == ORG_A and row["user_id"] == INVITED_A2
        ]
        assert len(memberships) == 1
        assert len(roles) == 1


def test_concurrent_acceptance_and_revocation_converge_without_deadlock(
    isolated_cloud_database_url: str,
) -> None:
    with _seed(isolated_cloud_database_url) as store:
        service = AccessAdministrationService(store, now=lambda: NOW)
        invitation = service.create_invitation(
            session=_session(ADMIN_A),
            scope=_facility_scope(),
            invited_user_id=INVITED_A,
            role=HumanRole.SITE_ADMINISTRATOR,
        )

        def accept() -> str:
            try:
                service.accept_invitation(
                    session=_session(INVITED_A),
                    organization_scope=_organization_scope(),
                    invitation_id=invitation.invitation_id,
                )
            except InvitationAcceptanceError:
                return "accept-denied"
            return "accepted"

        def revoke() -> str:
            try:
                service.revoke_invitation(
                    session=_session(ADMIN_A),
                    scope=_facility_scope(),
                    invitation_id=invitation.invitation_id,
                )
            except RepositoryNotFoundError:
                return "revoke-missing"
            return "revoked"

        with ThreadPoolExecutor(max_workers=2) as executor:
            accept_future = executor.submit(accept)
            revoke_future = executor.submit(revoke)
            outcomes = {accept_future.result(), revoke_future.result()}
        assert outcomes in (
            {"accepted", "revoke-missing"},
            {"accept-denied", "revoked"},
        )

        invitation_rows = [
            row
            for row in _rows(isolated_cloud_database_url, "user_invitations")
            if row["invitation_id"] == invitation.invitation_id
        ]
        assert len(invitation_rows) == 1
        assert invitation_rows[0]["status"] in {
            InvitationStatus.ACCEPTED.value,
            InvitationStatus.REVOKED.value,
        }


def test_role_and_membership_changes_are_audited_and_cannot_remove_final_org_admin(
    isolated_cloud_database_url: str,
) -> None:
    with _seed(isolated_cloud_database_url) as store:
        service = AccessAdministrationService(store, now=lambda: NOW)
        with pytest.raises(AccessAdministrationError, match="final organization administrator"):
            service.revoke_role(
                session=_session(ADMIN_A),
                scope=_organization_scope(),
                user_id=ADMIN_A,
                role=HumanRole.ORGANIZATION_ADMINISTRATOR,
            )
        service.assign_role(
            session=_session(ADMIN_A),
            scope=_organization_scope(),
            user_id=SITE_A,
            role=HumanRole.ORGANIZATION_ADMINISTRATOR,
        )
        service.revoke_role(
            session=_session(ADMIN_A),
            scope=_organization_scope(),
            user_id=SITE_A,
            role=HumanRole.ORGANIZATION_ADMINISTRATOR,
        )
        service.revoke_membership(
            session=_session(ADMIN_A),
            scope=_organization_scope(),
            user_id=SITE_A,
        )
        with store.transaction(_organization_scope()) as transaction:
            actions = {record.action for record in transaction.audits.list()}
            assert {
                HumanAction.ROLE_ASSIGN,
                HumanAction.ROLE_REVOKE,
                HumanAction.MEMBERSHIP_REVOKE,
            } <= actions
        assert not [
            row
            for row in _rows(isolated_cloud_database_url, "facility_role_assignments")
            if row["organization_id"] == ORG_A and row["user_id"] == SITE_A
        ]


def test_membership_revocation_cancels_pending_invitations_that_could_restore_access(
    isolated_cloud_database_url: str,
) -> None:
    with _seed(isolated_cloud_database_url) as store:
        service = AccessAdministrationService(store, now=lambda: NOW)
        accepted_invitation = service.create_invitation(
            session=_session(ADMIN_A),
            scope=_facility_scope(),
            invited_user_id=INVITED_A,
            role=HumanRole.SITE_ADMINISTRATOR,
        )
        pending_invitation = service.create_invitation(
            session=_session(ADMIN_A),
            scope=_organization_scope(),
            invited_user_id=INVITED_A,
            role=HumanRole.ORGANIZATION_ADMINISTRATOR,
        )
        service.accept_invitation(
            session=_session(INVITED_A),
            organization_scope=_organization_scope(),
            invitation_id=accepted_invitation.invitation_id,
        )

        service.revoke_membership(
            session=_session(ADMIN_A),
            scope=_organization_scope(),
            user_id=INVITED_A,
        )
        with pytest.raises(InvitationAcceptanceError):
            service.accept_invitation(
                session=_session(INVITED_A),
                organization_scope=_organization_scope(),
                invitation_id=pending_invitation.invitation_id,
            )

        invitation_rows = {
            row["invitation_id"]: row
            for row in _rows(isolated_cloud_database_url, "user_invitations")
        }
        assert invitation_rows[pending_invitation.invitation_id]["status"] == (
            InvitationStatus.REVOKED.value
        )
        with (
            store.transaction(_organization_scope()) as transaction,
            pytest.raises(AuthorizationDeniedError),
        ):
            AuthorizationPolicy().require(
                transaction,
                _session(INVITED_A),
                HumanAction.ORGANIZATION_READ,
            )
