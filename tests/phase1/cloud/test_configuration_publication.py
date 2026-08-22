from __future__ import annotations

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa

from warehouse_vpc.cloud.auth import AuthenticatedHumanSession
from warehouse_vpc.cloud.authorization import AuthorizationDeniedError
from warehouse_vpc.cloud.configuration import (
    ConfigurationAcknowledgementService,
    ConfigurationPublicationError,
    ConfigurationPublicationService,
)
from warehouse_vpc.cloud.database import CloudDatabaseConfig, create_cloud_engine
from warehouse_vpc.cloud.migrations import upgrade_database
from warehouse_vpc.cloud.operations import OperationsAdministrationService
from warehouse_vpc.cloud.repositories import CloudRepositoryStore
from warehouse_vpc.cloud.schema import camera_credentials, configuration_bundles, metadata
from warehouse_vpc.contracts.configuration import ConfigurationCompatibility, ConfigurationDraft
from warehouse_vpc.contracts.scope import AgentInstallationScope, FacilityScope

ORG_A = "org_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
ORG_B = "org_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
FAC_A = "fac_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
FAC_B = "fac_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
ADMIN_A = "usr_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
OUTSIDER = "usr_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
AGENT_A = "agent_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
INST_A = "inst_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
CAM_A = "cam_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
CAM_B = "cam_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
NOW = datetime(2027, 8, 18, 12, 0, tzinfo=UTC)


def _session(user_id: str = ADMIN_A) -> AuthenticatedHumanSession:
    return AuthenticatedHumanSession(
        user_id=user_id,
        issued_at=NOW - timedelta(minutes=1),
        expires_at=NOW + timedelta(minutes=14),
        authenticated_at=NOW - timedelta(hours=1),
    )


def _scope() -> FacilityScope:
    return FacilityScope(organization_id=ORG_A, facility_id=FAC_A)


def _draft(
    *,
    camera_ids: tuple[str, ...] = (CAM_A,),
    credential_ids: tuple[str, ...] = (),
    minimum_schema_version: int = 1,
    maximum_schema_version: int = 1,
) -> ConfigurationDraft:
    return ConfigurationDraft(
        scope=AgentInstallationScope(
            organization_id=ORG_A,
            facility_id=FAC_A,
            site_agent_id=AGENT_A,
            agent_installation_id=INST_A,
        ),
        compatibility=ConfigurationCompatibility(
            minimum_schema_version=minimum_schema_version,
            maximum_schema_version=maximum_schema_version,
        ),
        camera_ids=camera_ids,
        credential_ids=credential_ids,
    )


@pytest.fixture()
def store(isolated_cloud_database_url: str) -> Iterator[CloudRepositoryStore]:
    database = CloudDatabaseConfig(database_url=isolated_cloud_database_url)
    upgrade_database(database)
    engine = create_cloud_engine(database)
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
                        "user_id": ADMIN_A,
                        "identity_provider_issuer": "https://identity.example.test/pool",
                        "identity_provider_subject": "admin-a",
                    },
                    {
                        "user_id": OUTSIDER,
                        "identity_provider_issuer": "https://identity.example.test/pool",
                        "identity_provider_subject": "outsider",
                    },
                ],
            )
            connection.execute(
                sa.insert(metadata.tables["facilities"]),
                [
                    {
                        "organization_id": ORG_A,
                        "facility_id": FAC_A,
                        "display_name": "Facility A",
                        "time_zone": "America/Toronto",
                    },
                    {
                        "organization_id": ORG_B,
                        "facility_id": FAC_B,
                        "display_name": "Facility B",
                        "time_zone": "America/New_York",
                    },
                ],
            )
            connection.execute(
                sa.insert(metadata.tables["organization_memberships"]).values(
                    organization_id=ORG_A,
                    user_id=ADMIN_A,
                )
            )
            connection.execute(
                sa.insert(metadata.tables["organization_role_assignments"]).values(
                    organization_id=ORG_A,
                    user_id=ADMIN_A,
                )
            )
            connection.execute(
                sa.insert(metadata.tables["site_agents"]).values(
                    site_agent_id=AGENT_A,
                    organization_id=ORG_A,
                    facility_id=FAC_A,
                    display_name="Agent A",
                )
            )
            connection.execute(
                sa.insert(metadata.tables["agent_installations"]).values(
                    agent_installation_id=INST_A,
                    organization_id=ORG_A,
                    facility_id=FAC_A,
                    site_agent_id=AGENT_A,
                    pairing_state="PAIRED",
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
        yield CloudRepositoryStore(database)
    finally:
        engine.dispose()


def _service(store: CloudRepositoryStore) -> ConfigurationPublicationService:
    return ConfigurationPublicationService(store, now=lambda: NOW)


class _UnusedAuthenticator:
    def authenticate(self, **kwargs: object) -> object:
        del kwargs
        raise AssertionError("configuration status does not authenticate an edge request")


def test_publish_is_authorized_immutable_and_exact_duplicate_is_defined(
    store: CloudRepositoryStore,
    isolated_cloud_database_url: str,
) -> None:
    service = _service(store)
    first = service.publish(session=_session(), scope=_scope(), draft=_draft())
    retried = service.publish(session=_session(), scope=_scope(), draft=_draft())

    assert first.bundle.configuration_version == 1
    assert first.duplicate is False
    assert retried.bundle == first.bundle
    assert retried.duplicate is True
    with store.transaction(_scope()) as transaction:
        rows = transaction._execute(sa.select(configuration_bundles)).mappings().all()
        audit = transaction.audits.list()
    assert len(rows) == 1
    assert rows[0]["state"] == "PUBLISHED"
    assert [record.action for record in audit] == ["configuration.publish", "configuration.publish"]

    engine = create_cloud_engine(CloudDatabaseConfig(database_url=isolated_cloud_database_url))
    try:
        with engine.begin() as connection, pytest.raises(sa.exc.DBAPIError):
            connection.execute(
                sa.update(configuration_bundles)
                .where(configuration_bundles.c.configuration_bundle_id == first.bundle.configuration_bundle_id)
                .values(configuration_version=99)
            )
    finally:
        engine.dispose()


def test_versions_are_monotonic_per_installation(store: CloudRepositoryStore) -> None:
    service = _service(store)
    first = service.publish(session=_session(), scope=_scope(), draft=_draft(camera_ids=()))
    second = service.publish(session=_session(), scope=_scope(), draft=_draft(camera_ids=(CAM_A,)))

    assert (first.bundle.configuration_version, second.bundle.configuration_version) == (1, 2)


def test_operations_composes_existing_publication_and_scoped_audit_without_new_state(
    store: CloudRepositoryStore,
) -> None:
    operations = OperationsAdministrationService(
        store,
        _service(store),
        ConfigurationAcknowledgementService(store, _UnusedAuthenticator()),  # type: ignore[arg-type]
        object(),  # type: ignore[arg-type]
        object(),  # type: ignore[arg-type]
    )
    published = operations.publish_configuration(
        session=_session(),
        scope=_scope(),
        agent_installation_id=INST_A,
        camera_ids=(CAM_A,),
        credential_ids=(),
    )
    assert published.bundle.configuration_version == 1
    view = operations.configuration_view(
        session=_session(), scope=_scope(), agent_installation_id=INST_A
    )
    assert view.selected_bundle_id == published.bundle.configuration_bundle_id
    assert view.delivery_status == "AVAILABLE_TO_AGENT"
    assert [item.configuration_bundle_id for item in view.bundles] == [
        published.bundle.configuration_bundle_id
    ]
    audit = operations.list_audit(session=_session(), scope=_scope(), limit=10, before=None)
    assert {item.action for item in audit} >= {
        "configuration.publish",
        "configuration.read",
    }
    following_audit = operations.list_audit(session=_session(), scope=_scope(), limit=10, before=None)
    assert "audit.read" in {item.action for item in following_audit}


def test_active_same_facility_credential_reference_can_publish(store: CloudRepositoryStore) -> None:
    credential_id = "cred_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    with store.transaction(_scope()) as transaction:
        transaction._execute(
            sa.insert(camera_credentials).values(
                credential_id=credential_id,
                organization_id=ORG_A,
                facility_id=FAC_A,
                camera_id=CAM_A,
                credential_version=1,
                status="ACTIVE",
                secret_reference="arn:aws:secretsmanager:us-east-1:123456789012:secret:synthetic",  # noqa: S106 - opaque synthetic reference
                secret_version_reference="synthetic-version",  # noqa: S106 - opaque synthetic reference
                username_hint="synthetic",
                rotated_at=NOW,
                rotated_by_user_id=ADMIN_A,
            )
        )
    published = _service(store).publish(
        session=_session(), scope=_scope(), draft=_draft(credential_ids=(credential_id,))
    )
    assert published.bundle.draft.credential_ids == (credential_id,)


def test_concurrent_distinct_publications_serialize_to_distinct_versions(
    store: CloudRepositoryStore,
) -> None:
    service = _service(store)
    drafts = (_draft(camera_ids=()), _draft(camera_ids=(CAM_A,)))

    with ThreadPoolExecutor(max_workers=2) as executor:
        published = tuple(
            executor.map(
                lambda draft: service.publish(session=_session(), scope=_scope(), draft=draft),
                drafts,
            )
        )

    assert {item.bundle.configuration_version for item in published} == {1, 2}
    assert len({item.bundle.configuration_bundle_id for item in published}) == 2


@pytest.mark.parametrize(
    "draft",
    [
        _draft(camera_ids=(CAM_B,)),
        _draft(credential_ids=("cred_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",)),
        _draft(minimum_schema_version=2, maximum_schema_version=2),
    ],
)
def test_unresolved_or_incompatible_bundle_cannot_publish(
    store: CloudRepositoryStore,
    draft: ConfigurationDraft,
) -> None:
    with pytest.raises(ConfigurationPublicationError):
        _service(store).publish(session=_session(), scope=_scope(), draft=draft)


def test_wrong_scope_unpaired_and_unauthorized_requests_fail_closed(
    store: CloudRepositoryStore,
    isolated_cloud_database_url: str,
) -> None:
    service = _service(store)
    with pytest.raises(ConfigurationPublicationError):
        service.publish(
            session=_session(),
            scope=FacilityScope(organization_id=ORG_B, facility_id=FAC_B),
            draft=_draft(),
        )
    with pytest.raises(AuthorizationDeniedError):
        service.publish(session=_session(OUTSIDER), scope=_scope(), draft=_draft())

    engine = create_cloud_engine(CloudDatabaseConfig(database_url=isolated_cloud_database_url))
    try:
        with engine.begin() as connection:
            connection.execute(
                sa.update(metadata.tables["agent_installations"])
                .where(metadata.tables["agent_installations"].c.agent_installation_id == INST_A)
                .values(pairing_state="REVOKED")
            )
    finally:
        engine.dispose()
    with pytest.raises(ConfigurationPublicationError):
        service.publish(session=_session(), scope=_scope(), draft=_draft())
