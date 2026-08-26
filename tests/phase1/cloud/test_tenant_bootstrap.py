from __future__ import annotations

from datetime import UTC, datetime, timedelta
from threading import Barrier, Lock, Thread

import pytest
import sqlalchemy as sa

from warehouse_vpc.cloud.administration import AdministrationService
from warehouse_vpc.cloud.api import create_human_api
from warehouse_vpc.cloud.auth import AuthenticatedHumanSession, CognitoAuthConfig
from warehouse_vpc.cloud.authorization import (
    AuthorizationDeniedError,
    AuthorizationPolicy,
    HumanAction,
)
from warehouse_vpc.cloud.database import CloudDatabaseConfig, create_cloud_engine
from warehouse_vpc.cloud.migrations import upgrade_database
from warehouse_vpc.cloud.repositories import CloudRepositoryStore, RepositoryConflictError
from warehouse_vpc.cloud.schema import metadata
from warehouse_vpc.cloud.tenant_bootstrap import (
    CognitoTenantBootstrapDirectory,
    ProvisionedBootstrapIdentity,
    TenantBootstrapConflictError,
    TenantBootstrapError,
    TenantBootstrapResult,
    TenantBootstrapService,
    TenantBootstrapStatus,
    TenantBootstrapUnavailableError,
    create_tenant_bootstrap_lambda_handler,
)
from warehouse_vpc.contracts.scope import OrganizationScope

OPERATION = "op_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
ISSUER = "https://cognito-idp.us-east-1.amazonaws.com/us-east-1_test"
SUBJECT = "11111111-1111-4111-8111-111111111111"
NOW = datetime(2026, 8, 20, 12, 0, tzinfo=UTC)


class _Directory:
    issuer = ISSUER

    def __init__(self) -> None:
        self._lock = Lock()
        self.ensure_calls = 0
        self.delivery_calls = 0
        self.fail_delivery = False

    def ensure_identity(self, *, operation_id: str, email: str) -> ProvisionedBootstrapIdentity:
        assert operation_id == OPERATION
        assert email == "admin@example.test"
        with self._lock:
            self.ensure_calls += 1
        return ProvisionedBootstrapIdentity(subject=SUBJECT, username=operation_id)

    def send_invitation(self, *, email: str) -> None:
        assert email == "admin@example.test"
        with self._lock:
            self.delivery_calls += 1
            if self.fail_delivery:
                raise TenantBootstrapUnavailableError("delivery unavailable")


class _CognitoClient:
    def __init__(self) -> None:
        self.users: list[dict[str, object]] = []
        self.calls: list[dict[str, object]] = []

    def list_users(self, **arguments: object) -> dict[str, object]:
        self.calls.append(arguments)
        return {"Users": list(self.users)}

    def admin_create_user(self, **arguments: object) -> dict[str, object]:
        self.calls.append(arguments)
        if arguments.get("MessageAction") == "RESEND":
            return {"User": self.users[0]}
        user = {
            "Username": "cognito-generated-username",
            "Enabled": True,
            "Attributes": [
                {"Name": "sub", "Value": SUBJECT},
                {"Name": "custom:tenant_bootstrap_id", "Value": OPERATION},
            ],
        }
        self.users.append(user)
        return {"User": user}


def test_cognito_directory_recovers_only_the_immutable_bootstrap_marked_identity() -> None:
    client = _CognitoClient()
    directory = CognitoTenantBootstrapDirectory(
        CognitoAuthConfig(region="us-east-1", user_pool_id="us-east-1_test", client_id="client"),
        client,
    )
    identity = directory.ensure_identity(operation_id=OPERATION, email="admin@example.test")
    assert identity == ProvisionedBootstrapIdentity(SUBJECT, "cognito-generated-username")
    assert client.calls[1]["Username"] == "admin@example.test"
    assert client.calls[1]["MessageAction"] == "SUPPRESS"
    assert directory.ensure_identity(operation_id=OPERATION, email="admin@example.test") == identity
    assert len([call for call in client.calls if "MessageAction" in call]) == 1
    directory.send_invitation(email="admin@example.test")
    assert client.calls[-1]["Username"] == "admin@example.test"
    assert client.calls[-1]["MessageAction"] == "RESEND"
    assert client.calls[-1]["DesiredDeliveryMediums"] == ["EMAIL"]
    assert client.calls[-1]["UserAttributes"] == [
        {"Name": "email", "Value": "admin@example.test"}
    ]

    client.users[0]["Attributes"] = [{"Name": "sub", "Value": SUBJECT}]
    with pytest.raises(TenantBootstrapConflictError):
        directory.ensure_identity(operation_id=OPERATION, email="admin@example.test")


def _store(database_url: str) -> CloudRepositoryStore:
    config = CloudDatabaseConfig(database_url=database_url)
    upgrade_database(config)
    return CloudRepositoryStore(config)


def _session(user_id: str) -> AuthenticatedHumanSession:
    return AuthenticatedHumanSession(
        user_id=user_id,
        issued_at=NOW - timedelta(minutes=1),
        expires_at=NOW + timedelta(minutes=14),
        authenticated_at=NOW - timedelta(hours=1),
    )


def _rows(database_url: str, table_name: str) -> list[sa.RowMapping]:
    engine = create_cloud_engine(CloudDatabaseConfig(database_url=database_url))
    try:
        with engine.connect() as connection:
            return list(connection.execute(sa.select(metadata.tables[table_name])).mappings())
    finally:
        engine.dispose()


def test_bootstrap_converges_to_one_audited_tenant_and_ordinary_facility_flow(
    isolated_cloud_database_url: str,
) -> None:
    directory = _Directory()
    with _store(isolated_cloud_database_url) as store:
        service = TenantBootstrapService(store, directory)
        result = service.provision(
            operation_id=OPERATION,
            organization_display_name="  North Warehouse ",
            initial_administrator_email="Admin@Example.Test",
        )

        assert result == type(result)(OPERATION, TenantBootstrapStatus.INVITATION_DELIVERED)
        assert not hasattr(result, "organization_id")
        assert directory.ensure_calls == 1
        assert directory.delivery_calls == 1
        organizations = _rows(isolated_cloud_database_url, "organizations")
        users = _rows(isolated_cloud_database_url, "users")
        memberships = _rows(isolated_cloud_database_url, "organization_memberships")
        roles = _rows(isolated_cloud_database_url, "organization_role_assignments")
        audits = _rows(isolated_cloud_database_url, "audit_records")
        assert len(organizations) == len(memberships) == len(roles) == len(audits) == 1
        assert len(users) == 2
        organization_id = str(organizations[0]["organization_id"])
        initial_user = next(user for user in users if user["identity_provider_issuer"] == ISSUER)
        audit_actor = next(
            user for user in users if user["identity_provider_issuer"] == "urn:warehouse-vpc:internal"
        )
        user_id = str(initial_user["user_id"])
        assert organizations[0]["display_name"] == "North Warehouse"
        assert users[0]["identity_provider_subject"] == SUBJECT
        assert memberships[0]["organization_id"] == organization_id
        assert roles[0]["role"] == "ORGANIZATION_ADMINISTRATOR"
        assert audits[0]["action"] == HumanAction.TENANT_BOOTSTRAP.value
        assert audits[0]["actor_user_id"] == audit_actor["user_id"]
        assert audits[0]["payload"] == {"operation_id": OPERATION, "user_id": user_id}

        facility = AdministrationService(store).create_facility(
            session=_session(user_id),
            organization_id=organization_id,
            display_name="Dock 1",
            time_zone="America/Toronto",
        )
        assert facility.organization_id == organization_id


def test_exact_retry_and_concurrent_calls_create_one_tenant_and_one_delivery(
    isolated_cloud_database_url: str,
) -> None:
    directory = _Directory()
    with _store(isolated_cloud_database_url) as store:
        service = TenantBootstrapService(store, directory)
        barrier = Barrier(2)
        results: list[object] = []
        failures: list[BaseException] = []

        def provision() -> None:
            try:
                barrier.wait()
                results.append(
                    service.provision(
                        operation_id=OPERATION,
                        organization_display_name="North Warehouse",
                        initial_administrator_email="admin@example.test",
                    )
                )
            except RuntimeError as error:  # pragma: no cover - asserted below
                failures.append(error)

        threads = [Thread(target=provision), Thread(target=provision)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert failures == []
        assert len(results) == 2
        assert all(
            result == TenantBootstrapResult(OPERATION, TenantBootstrapStatus.INVITATION_DELIVERED)
            for result in results
        )
        assert len(_rows(isolated_cloud_database_url, "organizations")) == 1
        assert len(_rows(isolated_cloud_database_url, "organization_role_assignments")) == 1
        assert directory.delivery_calls == 1

        assert service.provision(
            operation_id=OPERATION,
            organization_display_name="North Warehouse",
            initial_administrator_email="admin@example.test",
        ).status is TenantBootstrapStatus.INVITATION_DELIVERED
        assert directory.delivery_calls == 1
        with pytest.raises(TenantBootstrapConflictError):
            service.provision(
                operation_id=OPERATION,
                organization_display_name="Other Warehouse",
                initial_administrator_email="admin@example.test",
            )


def test_database_failure_rolls_back_tenant_then_a_retry_recovers_provider_identity(
    isolated_cloud_database_url: str,
) -> None:
    directory = _Directory()
    with _store(isolated_cloud_database_url) as store:
        engine = create_cloud_engine(CloudDatabaseConfig(database_url=isolated_cloud_database_url))
        try:
            with engine.begin() as connection:
                connection.execute(
                    sa.insert(metadata.tables["users"]).values(
                        user_id="usr_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
                        identity_provider_issuer=ISSUER,
                        identity_provider_subject=SUBJECT,
                    )
                )
        finally:
            engine.dispose()
        service = TenantBootstrapService(store, directory)
        with pytest.raises(RepositoryConflictError):
            service.provision(
                operation_id=OPERATION,
                organization_display_name="North Warehouse",
                initial_administrator_email="admin@example.test",
            )
        assert _rows(isolated_cloud_database_url, "organizations") == []
        assert _rows(isolated_cloud_database_url, "audit_records") == []

        engine = create_cloud_engine(CloudDatabaseConfig(database_url=isolated_cloud_database_url))
        try:
            with engine.begin() as connection:
                connection.execute(sa.delete(metadata.tables["users"]))
        finally:
            engine.dispose()
        assert service.provision(
            operation_id=OPERATION,
            organization_display_name="North Warehouse",
            initial_administrator_email="admin@example.test",
        ).status is TenantBootstrapStatus.INVITATION_DELIVERED
        assert directory.ensure_calls == 1


def test_delivery_retry_never_creates_another_tenant_or_grant(
    isolated_cloud_database_url: str,
) -> None:
    directory = _Directory()
    directory.fail_delivery = True
    with _store(isolated_cloud_database_url) as store:
        service = TenantBootstrapService(store, directory)
        with pytest.raises(TenantBootstrapUnavailableError):
            service.provision(
                operation_id=OPERATION,
                organization_display_name="North Warehouse",
                initial_administrator_email="admin@example.test",
            )
        assert len(_rows(isolated_cloud_database_url, "organizations")) == 1
        assert len(_rows(isolated_cloud_database_url, "organization_role_assignments")) == 1
        directory.fail_delivery = False
        assert service.provision(
            operation_id=OPERATION,
            organization_display_name="North Warehouse",
            initial_administrator_email="admin@example.test",
        ).status is TenantBootstrapStatus.INVITATION_DELIVERED
        assert len(_rows(isolated_cloud_database_url, "organizations")) == 1


def test_human_api_has_no_bootstrap_route_and_no_human_role_can_authorize_it(
    isolated_cloud_database_url: str,
) -> None:
    directory = _Directory()
    with _store(isolated_cloud_database_url) as store:
        service = TenantBootstrapService(store, directory)
        result = service.provision(
            operation_id=OPERATION,
            organization_display_name="North Warehouse",
            initial_administrator_email="admin@example.test",
        )
        operation = _rows(isolated_cloud_database_url, "tenant_bootstrap_operations")[0]
        user_id = str(operation["user_id"])
        organization_id = str(operation["organization_id"])
        with (
            store.transaction(OrganizationScope(organization_id=organization_id)) as transaction,
            pytest.raises(AuthorizationDeniedError),
        ):
            AuthorizationPolicy().require(
                transaction,
                _session(user_id),
                HumanAction.TENANT_BOOTSTRAP,
            )
        assert "/api/v1/bootstrap" not in create_human_api(_UnusedAuthenticator()).openapi()["paths"]
        assert result.status is TenantBootstrapStatus.INVITATION_DELIVERED


def test_internal_handler_returns_only_operation_completion_state(
    isolated_cloud_database_url: str,
) -> None:
    directory = _Directory()
    with _store(isolated_cloud_database_url) as store:
        handler = create_tenant_bootstrap_lambda_handler(TenantBootstrapService(store, directory))
        response = handler(
            {
                "operation_id": OPERATION,
                "organization_display_name": "North Warehouse",
                "initial_administrator_email": "admin@example.test",
            },
            object(),
        )
        assert response == {"operation_id": OPERATION, "status": "INVITATION_DELIVERED"}
        assert "email" not in response
        with pytest.raises(TenantBootstrapError):
            handler({"operation_id": OPERATION}, object())


class _UnusedAuthenticator:
    def authenticate(self, access_token: str) -> AuthenticatedHumanSession:
        del access_token
        raise AssertionError("no human request may invoke tenant bootstrap")
