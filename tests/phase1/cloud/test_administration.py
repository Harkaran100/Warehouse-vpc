from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient

from warehouse_vpc.cloud.administration import (
    AdministrationInputError,
    AdministrationOrganizationContext,
    AdministrationService,
)
from warehouse_vpc.cloud.api import create_human_api
from warehouse_vpc.cloud.auth import AuthenticatedHumanSession
from warehouse_vpc.cloud.authorization import AuthorizationDeniedError, HumanAction
from warehouse_vpc.cloud.database import CloudDatabaseConfig, create_cloud_engine
from warehouse_vpc.cloud.migrations import upgrade_database
from warehouse_vpc.cloud.repositories import CloudRepositoryStore
from warehouse_vpc.cloud.schema import metadata

ORG_A = "org_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
ORG_B = "org_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
FAC_A = "fac_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
FAC_A2 = "fac_cccccccccccccccccccccccccccccccc"
FAC_B = "fac_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
ADMIN_A = "usr_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
SITE_A = "usr_cccccccccccccccccccccccccccccccc"
ADMIN_B = "usr_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
TOKEN = "synthetic.administration.token"  # noqa: S105 - deliberate test value
NOW = datetime(2026, 8, 20, 12, 0, tzinfo=UTC)


class _Authenticator:
    def __init__(self, session: AuthenticatedHumanSession) -> None:
        self._session = session

    def authenticate(self, access_token: str) -> AuthenticatedHumanSession:
        assert access_token == TOKEN
        return self._session


def _session(user_id: str) -> AuthenticatedHumanSession:
    return AuthenticatedHumanSession(
        user_id=user_id,
        issued_at=NOW - timedelta(minutes=1),
        expires_at=NOW + timedelta(minutes=14),
        authenticated_at=NOW - timedelta(hours=1),
    )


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
                    for index, user_id in enumerate((ADMIN_A, SITE_A, ADMIN_B), start=1)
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
    finally:
        engine.dispose()
    return CloudRepositoryStore(config)


def _audit_actions(database_url: str) -> list[sa.RowMapping]:
    engine = create_cloud_engine(CloudDatabaseConfig(database_url=database_url))
    try:
        with engine.connect() as connection:
            return list(connection.execute(sa.select(metadata.tables["audit_records"])).mappings())
    finally:
        engine.dispose()


def test_context_and_facility_reads_are_derived_from_current_roles(
    isolated_cloud_database_url: str,
) -> None:
    with _seed(isolated_cloud_database_url) as store:
        service = AdministrationService(store)

        admin_context = service.context(session=_session(ADMIN_A))
        assert admin_context[0].organization_id == ORG_A
        assert admin_context[0].is_organization_administrator is True
        assert admin_context[0].assigned_facility_ids == ()
        assert [facility.facility_id for facility in service.list_facilities(
            session=_session(ADMIN_A), organization_id=ORG_A
        )] == [FAC_A, FAC_A2]

        site_context = service.context(session=_session(SITE_A))
        assert site_context == (
            AdministrationOrganizationContext(
                organization_id=ORG_A,
                display_name="Tenant A",
                is_organization_administrator=False,
                assigned_facility_ids=(FAC_A,),
            ),
        )
        assert [facility.facility_id for facility in service.list_facilities(
            session=_session(SITE_A), organization_id=ORG_A
        )] == [FAC_A]
        with pytest.raises(AuthorizationDeniedError):
            service.get_facility(
                session=_session(SITE_A), organization_id=ORG_A, facility_id=FAC_A2
            )
        with pytest.raises(AuthorizationDeniedError):
            service.list_facilities(session=_session(SITE_A), organization_id=ORG_B)


def test_facility_creation_is_authorized_and_audited_in_one_transaction(
    isolated_cloud_database_url: str,
) -> None:
    with _seed(isolated_cloud_database_url) as store:
        service = AdministrationService(store)
        created = service.create_facility(
            session=_session(ADMIN_A),
            organization_id=ORG_A,
            display_name="New Facility",
            time_zone="America/Toronto",
        )
        assert created.organization_id == ORG_A
        assert created.display_name == "New Facility"
        audit_rows = _audit_actions(isolated_cloud_database_url)
        assert len(audit_rows) == 1
        assert audit_rows[0]["action"] == HumanAction.FACILITY_CREATE.value
        assert audit_rows[0]["resource_id"] == created.facility_id
        assert audit_rows[0]["result"] == "SUCCEEDED"
        assert audit_rows[0]["payload"] == {"facility_id": created.facility_id}

        with pytest.raises(AuthorizationDeniedError):
            service.create_facility(
                session=_session(SITE_A),
                organization_id=ORG_A,
                display_name="Not Allowed",
                time_zone="America/Toronto",
            )
        assert len(_audit_actions(isolated_cloud_database_url)) == 1

        with pytest.raises(AdministrationInputError):
            service.create_facility(
                session=_session(ADMIN_A),
                organization_id=ORG_A,
                display_name="Rejected Facility",
                time_zone="not/a-real-timezone",
            )
        assert len(_audit_actions(isolated_cloud_database_url)) == 1


def test_revoked_membership_is_removed_from_discovery_before_any_browser_scope_can_render(
    isolated_cloud_database_url: str,
) -> None:
    with _seed(isolated_cloud_database_url) as store:
        engine = create_cloud_engine(CloudDatabaseConfig(database_url=isolated_cloud_database_url))
        try:
            with engine.begin() as connection:
                connection.execute(
                    sa.update(metadata.tables["organization_memberships"])
                    .where(
                        metadata.tables["organization_memberships"].c.organization_id == ORG_A,
                        metadata.tables["organization_memberships"].c.user_id == SITE_A,
                    )
                    .values(status="REVOKED")
                )
        finally:
            engine.dispose()
        assert AdministrationService(store).context(session=_session(SITE_A)) == ()


def test_api_uses_safe_validation_and_never_accepts_browser_tenant_authority(
    isolated_cloud_database_url: str,
) -> None:
    with _seed(isolated_cloud_database_url) as store:
        client = TestClient(
            create_human_api(
                _Authenticator(_session(ADMIN_A)),
                administration_service=AdministrationService(store),
            )
        )
        headers = {"Authorization": f"Bearer {TOKEN}"}
        context = client.get("/api/v1/administration/context", headers=headers)
        assert context.status_code == 200
        assert context.json()["organizations"][0]["organization_id"] == ORG_A

        invalid = client.post(
            f"/api/v1/organizations/{ORG_A}/facilities",
            headers=headers,
            json={"display_name": "Facility", "time_zone": "not/a-real-timezone"},
        )
        assert invalid.status_code == 422
        assert invalid.json()["code"] == "INVALID_REQUEST"
        assert "timezone" not in invalid.text
