from __future__ import annotations

import dataclasses
import unicodedata
from typing import cast

import pytest
import sqlalchemy as sa
from pydantic import ValidationError
from sqlalchemy.engine import Connection
from sqlalchemy.exc import OperationalError

import warehouse_vpc.cloud.repositories as repository_module
from warehouse_vpc.cloud.database import CloudDatabaseConfig, create_cloud_engine
from warehouse_vpc.cloud.migrations import upgrade_database
from warehouse_vpc.cloud.repositories import (
    CameraStatus,
    CloudRepositoryStore,
    CloudRepositoryTransaction,
    RepositoryConflictError,
    RepositoryNotFoundError,
    RepositoryPersistenceError,
    RepositoryScopeError,
)
from warehouse_vpc.cloud.schema import agent_installations
from warehouse_vpc.contracts.identity import IdentityKind, new_identity, require_identity
from warehouse_vpc.contracts.scope import FacilityScope, OrganizationScope

ORG_A = "org_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
ORG_B = "org_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"


def _organization_scope(organization_id: str = ORG_A) -> OrganizationScope:
    return OrganizationScope(organization_id=organization_id)


def _facility_scope(organization_id: str, facility_id: str) -> FacilityScope:
    return FacilityScope(organization_id=organization_id, facility_id=facility_id)


def _migrated_store(database_url: str) -> CloudRepositoryStore:
    config = CloudDatabaseConfig(database_url=database_url)
    upgrade_database(config)
    return CloudRepositoryStore(config)


def _create_organization_and_facility(
    store: CloudRepositoryStore,
    organization_id: str,
    *,
    organization_name: str,
    facility_name: str,
) -> FacilityScope:
    organization_scope = _organization_scope(organization_id)
    with store.transaction(organization_scope) as transaction:
        transaction.organizations.create(organization_name)
        facility = transaction.facilities.create(facility_name, "America/Toronto")
    return _facility_scope(organization_id, facility.facility_id)


def test_repository_value_validation_is_strict_and_secret_safe() -> None:
    assert repository_module._normalize_display_name("  Cafe\N{COMBINING ACUTE ACCENT}  ") == (
        unicodedata.normalize("NFC", "Cafe\N{COMBINING ACUTE ACCENT}")
    )
    for value in (
        "",
        "   ",
        "x" * 201,
        "warehouse\x00name",
        "warehouse\nname",
        "warehouse\n",
        "\N{LINE SEPARATOR}warehouse",
        "warehouse\N{PARAGRAPH SEPARATOR}",
    ):
        with pytest.raises(ValueError, match="display name"):
            repository_module._normalize_display_name(value)
    with pytest.raises(TypeError, match="display name"):
        repository_module._normalize_display_name(42)  # type: ignore[arg-type]

    for valid_time_zone in ("UTC", "America/Toronto", "Etc/GMT+5"):
        assert repository_module._validate_time_zone(valid_time_zone) == valid_time_zone
    for invalid_time_zone in ("", " America/Toronto", "Not/AZone", "../UTC", "x" * 256):
        with pytest.raises(ValueError, match="time zone") as error:
            repository_module._validate_time_zone(invalid_time_zone)
        if invalid_time_zone:
            assert invalid_time_zone not in str(error.value)
    with pytest.raises(TypeError, match="time zone"):
        repository_module._validate_time_zone(42)  # type: ignore[arg-type]

    assert repository_module._validate_dimensions(None, None) == (None, None)
    assert repository_module._validate_dimensions(768, 432) == (768, 432)
    for dimensions in ((None, 1), (1, None), (0, 1), (1, 16_385), (True, 1), (1.5, 2)):
        with pytest.raises(ValueError, match="frame"):
            repository_module._validate_dimensions(*dimensions)

    for invalid_limit in (True, 0, 201, 1.5):
        with pytest.raises(ValueError, match="limit"):
            repository_module._validate_limit(invalid_limit)  # type: ignore[arg-type]


def test_repository_scope_is_revalidated_and_limited_to_ratified_types() -> None:
    corrupted = OrganizationScope.model_construct(organization_id="not-an-organization-id")
    with pytest.raises(RepositoryScopeError, match="scope is invalid"):
        repository_module._validate_scope(corrupted)
    with pytest.raises(RepositoryScopeError, match="scope is required"):
        repository_module._validate_scope(object())  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        FacilityScope(organization_id=ORG_A, facility_id="not-a-facility-id")


class _FailingConnection:
    def execute(self, _statement: sa.Executable) -> None:
        raise OperationalError(
            "SELECT synthetic_secret",
            {"password": "synthetic_secret"},
            RuntimeError("synthetic_secret"),
        )


def test_statement_failures_are_sanitized_immediately_and_poison_the_transaction() -> None:
    transaction = CloudRepositoryTransaction(
        cast(Connection, _FailingConnection()),
        _organization_scope(),
    )
    with pytest.raises(RepositoryPersistenceError) as error:
        transaction.organizations.get()
    assert str(error.value) == "The repository operation could not be completed."
    assert "synthetic_secret" not in str(error.value)
    assert error.value.__cause__ is None
    assert error.value.__context__ is None
    with pytest.raises(RepositoryPersistenceError, match="cannot continue"):
        transaction.organizations.get()


def test_crud_uses_generated_ids_normalized_values_and_bounded_keyset_lists(
    isolated_cloud_database_url: str,
) -> None:
    with _migrated_store(isolated_cloud_database_url) as store:
        organization_scope = _organization_scope()
        with store.transaction(organization_scope) as transaction:
            organization = transaction.organizations.create("  Acme Warehouse  ")
            first_facility = transaction.facilities.create("  Toronto Site  ", "America/Toronto")
            second_facility = transaction.facilities.create("Montreal Site", "America/Montreal")
            facilities = transaction.facilities.list(limit=1)
            remaining = transaction.facilities.list(
                limit=2,
                after_facility_id=facilities[0].facility_id,
            )

        assert organization.display_name == "Acme Warehouse"
        assert first_facility.organization_id == ORG_A
        require_identity(first_facility.facility_id, IdentityKind.FACILITY)
        assert {row.facility_id for row in facilities + remaining} == {
            first_facility.facility_id,
            second_facility.facility_id,
        }

        facility_scope = _facility_scope(ORG_A, first_facility.facility_id)
        with store.transaction(facility_scope) as transaction:
            facility = transaction.facilities.get()
            updated_facility = transaction.facilities.update(
                display_name="Toronto Distribution Centre",
                time_zone="America/Toronto",
            )
            first_camera = transaction.cameras.create(
                " Loading Dock ",
                "America/Toronto",
                frame_width=1920,
                frame_height=1080,
            )
            second_camera = transaction.cameras.create("Aisle 4", "America/Toronto")
            agent = transaction.site_agents.create(" Edge Host ")

        assert facility.facility_id == updated_facility.facility_id
        assert updated_facility.display_name == "Toronto Distribution Centre"
        assert first_camera.display_name == "Loading Dock"
        assert first_camera.frame_width == 1920
        assert first_camera.frame_height == 1080
        require_identity(first_camera.camera_id, IdentityKind.CAMERA)
        require_identity(agent.site_agent_id, IdentityKind.SITE_AGENT)

        with store.transaction(facility_scope) as transaction:
            camera_page = transaction.cameras.list(limit=1)
            camera_tail = transaction.cameras.list(
                limit=2,
                after_camera_id=camera_page[0].camera_id,
            )
            updated_camera = transaction.cameras.update(
                first_camera.camera_id,
                display_name="Dock North",
                time_zone="America/Toronto",
                frame_width=None,
                frame_height=None,
            )
            paused_camera = transaction.cameras.set_status(
                first_camera.camera_id,
                CameraStatus.PAUSED,
            )
            renamed_agent = transaction.site_agents.rename(agent.site_agent_id, "Primary Edge")
            fetched_agent = transaction.site_agents.get(agent.site_agent_id)

        assert {row.camera_id for row in camera_page + camera_tail} == {
            first_camera.camera_id,
            second_camera.camera_id,
        }
        assert updated_camera.frame_width is None
        assert updated_camera.frame_height is None
        assert paused_camera.status is CameraStatus.PAUSED
        assert renamed_agent == fetched_agent
        assert renamed_agent.display_name == "Primary Edge"
        with pytest.raises(dataclasses.FrozenInstanceError):
            paused_camera.display_name = "mutated"  # type: ignore[misc]


def test_scope_capabilities_reject_operations_at_the_wrong_level(
    isolated_cloud_database_url: str,
) -> None:
    with _migrated_store(isolated_cloud_database_url) as store:
        organization_scope = _organization_scope()
        with store.transaction(organization_scope) as transaction:
            transaction.organizations.create("Tenant A")
            facility = transaction.facilities.create("Facility A", "UTC")
            with pytest.raises(RepositoryScopeError, match="facility repository scope"):
                transaction.cameras.list()
            with pytest.raises(RepositoryScopeError, match="facility repository scope"):
                transaction.site_agents.create("Agent")

        facility_scope = _facility_scope(ORG_A, facility.facility_id)
        with store.transaction(facility_scope) as transaction:
            assert transaction.organizations.get().organization_id == ORG_A
            with pytest.raises(RepositoryScopeError, match="organization repository scope"):
                transaction.organizations.rename("Forbidden organization rename")
            with pytest.raises(RepositoryScopeError, match="organization repository scope"):
                transaction.facilities.create("Another", "UTC")
            with pytest.raises(RepositoryScopeError, match="organization repository scope"):
                transaction.facilities.list()


def test_missing_and_cross_tenant_access_are_indistinguishable_and_do_not_mutate(
    isolated_cloud_database_url: str,
) -> None:
    with _migrated_store(isolated_cloud_database_url) as store:
        scope_a = _create_organization_and_facility(
            store,
            ORG_A,
            organization_name="Tenant A",
            facility_name="Facility A",
        )
        scope_b = _create_organization_and_facility(
            store,
            ORG_B,
            organization_name="Tenant B",
            facility_name="Facility B",
        )
        with store.transaction(scope_a) as transaction:
            camera_a = transaction.cameras.create("Camera A", "UTC")
            agent_a = transaction.site_agents.create("Agent A")

        forged_scope = _facility_scope(ORG_B, scope_a.facility_id)
        missing_scope = _facility_scope(ORG_B, new_identity(IdentityKind.FACILITY))
        scope_errors: list[str] = []
        for invalid_scope in (forged_scope, missing_scope):
            with pytest.raises(RepositoryNotFoundError) as error, store.transaction(invalid_scope):
                pass
            scope_errors.append(str(error.value))
        assert len(set(scope_errors)) == 1
        assert scope_a.facility_id not in scope_errors[0]

        missing_camera_id = new_identity(IdentityKind.CAMERA)
        errors: list[str] = []
        with store.transaction(scope_b) as transaction:
            for camera_id in (camera_a.camera_id, missing_camera_id):
                with pytest.raises(RepositoryNotFoundError) as error:
                    transaction.cameras.get(camera_id)
                errors.append(str(error.value))
            with pytest.raises(RepositoryNotFoundError) as error:
                transaction.cameras.update(
                    camera_a.camera_id,
                    display_name="Cross-tenant mutation",
                    time_zone="UTC",
                    frame_width=None,
                    frame_height=None,
                )
            errors.append(str(error.value))
            with pytest.raises(RepositoryNotFoundError) as error:
                transaction.site_agents.get(agent_a.site_agent_id)
            errors.append(str(error.value))
            assert transaction.cameras.list() == ()
            assert transaction.site_agents.list() == ()

        assert len(set(errors)) == 1
        assert camera_a.camera_id not in errors[0]
        assert scope_a.facility_id not in errors[0]
        with store.transaction(scope_a) as transaction:
            assert transaction.cameras.get(camera_a.camera_id).display_name == "Camera A"
            assert transaction.site_agents.get(agent_a.site_agent_id).display_name == "Agent A"
        with store.transaction(scope_b) as transaction:
            assert transaction.cameras.list() == ()


def test_cross_tenant_scope_fails_before_writes_without_disclosing_database_details(
    isolated_cloud_database_url: str,
) -> None:
    with _migrated_store(isolated_cloud_database_url) as store:
        scope_a = _create_organization_and_facility(
            store,
            ORG_A,
            organization_name="Tenant A",
            facility_name="Facility A",
        )
        _create_organization_and_facility(
            store,
            ORG_B,
            organization_name="Tenant B",
            facility_name="Facility B",
        )
        forged_scope = _facility_scope(ORG_B, scope_a.facility_id)
        with (
            pytest.raises(RepositoryNotFoundError) as error,
            store.transaction(forged_scope) as transaction,
        ):
            transaction.cameras.create("Cross-tenant camera", "UTC")

        public_error = str(error.value)
        assert "foreign key" not in public_error.lower()
        assert "cameras" not in public_error.lower()
        assert ORG_B not in public_error
        assert scope_a.facility_id not in public_error
        with store.transaction(scope_a) as transaction:
            assert transaction.cameras.list() == ()


class _RollbackSignal(RuntimeError):
    pass


def test_caller_failure_rolls_back_all_scoped_writes_and_closes_transaction(
    isolated_cloud_database_url: str,
) -> None:
    with _migrated_store(isolated_cloud_database_url) as store:
        scope = _create_organization_and_facility(
            store,
            ORG_A,
            organization_name="Tenant A",
            facility_name="Facility A",
        )
        leaked_transaction = None
        with pytest.raises(_RollbackSignal), store.transaction(scope) as transaction:
            leaked_transaction = transaction
            transaction.cameras.create("Camera A", "UTC")
            transaction.site_agents.create("Agent A")
            raise _RollbackSignal("synthetic rollback")

        assert leaked_transaction is not None
        with pytest.raises(RepositoryPersistenceError, match="transaction is closed"):
            leaked_transaction.cameras.list()
        with store.transaction(scope) as transaction:
            assert transaction.cameras.list() == ()
            assert transaction.site_agents.list() == ()


def test_integrity_failure_is_sanitized_and_rolls_back_prior_writes(
    isolated_cloud_database_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with _migrated_store(isolated_cloud_database_url) as store:
        scope = _create_organization_and_facility(
            store,
            ORG_A,
            organization_name="Tenant A",
            facility_name="Facility A",
        )
        with store.transaction(scope) as transaction:
            existing = transaction.cameras.create("Existing camera", "UTC")

        original_new_identity = repository_module._new_identity

        def duplicate_camera_id(kind: IdentityKind) -> str:
            if kind is IdentityKind.CAMERA:
                return existing.camera_id
            return original_new_identity(kind)

        monkeypatch.setattr(repository_module, "_new_identity", duplicate_camera_id)
        with (
            pytest.raises(RepositoryConflictError) as error,
            store.transaction(scope) as transaction,
        ):
            transaction.site_agents.create("Must roll back")
            with pytest.raises(RepositoryConflictError) as immediate_error:
                transaction.cameras.create("Duplicate camera", "UTC")
            assert str(immediate_error.value) == (
                "The repository operation conflicts with existing state."
            )
            assert immediate_error.value.__cause__ is None
            assert immediate_error.value.__context__ is None
            with pytest.raises(RepositoryPersistenceError, match="cannot continue"):
                transaction.cameras.list()

        assert str(error.value) == "The repository operation conflicts with existing state."
        assert existing.camera_id not in str(error.value)
        with store.transaction(scope) as transaction:
            assert transaction.site_agents.list() == ()
            assert transaction.cameras.list() == (existing,)


def test_paired_installations_are_read_only_and_tenant_scoped(
    isolated_cloud_database_url: str,
) -> None:
    config = CloudDatabaseConfig(database_url=isolated_cloud_database_url)
    with _migrated_store(isolated_cloud_database_url) as store:
        scope_a = _create_organization_and_facility(
            store,
            ORG_A,
            organization_name="Tenant A",
            facility_name="Facility A",
        )
        scope_b = _create_organization_and_facility(
            store,
            ORG_B,
            organization_name="Tenant B",
            facility_name="Facility B",
        )
        with store.transaction(scope_a) as transaction:
            agent = transaction.site_agents.create("Agent A")

        installation_id = new_identity(IdentityKind.AGENT_INSTALLATION)
        engine = create_cloud_engine(config)
        try:
            with engine.begin() as connection:
                connection.execute(
                    sa.insert(agent_installations).values(
                        agent_installation_id=installation_id,
                        organization_id=ORG_A,
                        facility_id=scope_a.facility_id,
                        site_agent_id=agent.site_agent_id,
                        pairing_state="PAIRED",
                    )
                )
        finally:
            engine.dispose()

        with store.transaction(scope_a) as transaction:
            installation = transaction.agent_installations.get(installation_id)
            assert transaction.agent_installations.list_for_site_agent(agent.site_agent_id) == (
                installation,
            )
        assert installation.organization_id == ORG_A
        assert installation.facility_id == scope_a.facility_id
        assert installation.site_agent_id == agent.site_agent_id

        with store.transaction(scope_b) as transaction:
            with pytest.raises(RepositoryNotFoundError):
                transaction.agent_installations.get(installation_id)
            assert transaction.agent_installations.list_for_site_agent(agent.site_agent_id) == ()


def test_store_close_is_idempotent_and_prevents_future_transactions(
    isolated_cloud_database_url: str,
) -> None:
    store = _migrated_store(isolated_cloud_database_url)
    store.close()
    store.close()
    with (
        pytest.raises(RepositoryPersistenceError, match="store is closed"),
        store.transaction(_organization_scope()),
    ):
        pass
