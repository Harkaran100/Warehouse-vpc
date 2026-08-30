from __future__ import annotations

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import cast

import pytest
import sqlalchemy as sa
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy.engine import Connection, Engine, make_url
from sqlalchemy.exc import IntegrityError, OperationalError

from warehouse_vpc.cloud.database import (
    APPLICATION_NAME,
    CloudDatabaseConfig,
    CloudDatabaseUnavailable,
    acquire_connection,
    create_cloud_engine,
)
from warehouse_vpc.cloud.migrations import CloudMigrationError, upgrade_database
from warehouse_vpc.cloud.schema import FOUNDATION_TABLE_NAMES, metadata

ORG_A = "org_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
ORG_B = "org_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
FAC_A = "fac_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
FAC_B = "fac_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
USER_A = "usr_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
AGENT_A = "agent_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
INST_A = "inst_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
CAM_A = "cam_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"


@contextmanager
def _database_connection(database_url: str) -> Iterator[Connection]:
    config = CloudDatabaseConfig(database_url=database_url)
    engine = create_cloud_engine(config)
    try:
        with engine.connect() as connection:
            yield connection
    finally:
        engine.dispose()


def _seed_tenants(connection: Connection) -> None:
    connection.execute(
        sa.insert(metadata.tables["organizations"]),
        [
            {"organization_id": ORG_A, "display_name": "Tenant A"},
            {"organization_id": ORG_B, "display_name": "Tenant B"},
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
                "facility_id": FAC_B,
                "organization_id": ORG_B,
                "display_name": "Facility B",
                "time_zone": "America/New_York",
            },
        ],
    )


def _seed_complete_scope(connection: Connection) -> None:
    _seed_tenants(connection)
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
        sa.insert(metadata.tables["cameras"]).values(
            camera_id=CAM_A,
            organization_id=ORG_A,
            facility_id=FAC_A,
            display_name="Camera A",
            time_zone="America/Toronto",
        )
    )


def test_fresh_migration_creates_only_ratified_foundation_tables(
    isolated_cloud_database_url: str,
) -> None:
    upgrade_database(CloudDatabaseConfig(database_url=isolated_cloud_database_url))

    with _database_connection(isolated_cloud_database_url) as connection:
        tables = set(sa.inspect(connection).get_table_names())
        revision = connection.scalar(sa.text("SELECT version_num FROM alembic_version"))

    assert tables == set(FOUNDATION_TABLE_NAMES) | {"alembic_version"}
    assert revision == "p2_028_001"
    assert not tables & {"events", "evidence", "health", "bundles", "acknowledgements"}


def test_p1_039_releases_expired_manifest_metadata_without_removing_receipts(
    isolated_cloud_database_url: str,
) -> None:
    upgrade_database(CloudDatabaseConfig(database_url=isolated_cloud_database_url))

    with _database_connection(isolated_cloud_database_url) as connection:
        foreign_keys = sa.inspect(connection).get_foreign_keys("evidence_delivery_receipts")

    assert all(
        foreign_key["referred_table"] != "evidence_manifests" for foreign_key in foreign_keys
    )


def test_every_supported_forward_revision_upgrades_cleanly(
    isolated_cloud_database_url: str,
) -> None:
    expected_by_revision = {
        "p1_007_001": {
            "organizations",
            "users",
            "facilities",
            "organization_memberships",
            "organization_role_assignments",
            "facility_role_assignments",
        },
        "p1_007_002": {"site_agents", "agent_installations", "cameras"},
        "p1_007_003": {"audit_records", "idempotency_receipts"},
        "p1_010_001": {"user_invitations"},
        "p1_011_001": {"retention_policies", "evidence_manifests"},
        "p1_019_001": {"pairing_challenges"},
        "p1_021_001": {"agent_request_receipts", "agent_request_denials"},
        "p1_022_001": {"agent_device_certificates", "agent_trust_operations"},
        "p1_023_001": {"configuration_bundles"},
        "p1_025_001": {
            "configuration_acknowledgements",
            "configuration_current_selections",
        },
        "p1_026_001": {"camera_credentials"},
        "p1_027_001": {"credential_delivery_receipts"},
        "p1_028_001": set(),
        "p1_029_001": set(),
        "p1_030_001": {"event_lifecycle_events", "event_lifecycle_receipts"},
        "p1_031_001": {"evidence_delivery_receipts"},
        "p1_034_001": {"agent_health_current", "agent_health_transitions"},
        "p1_036a_001": {"tenant_bootstrap_operations"},
        "p1_039_001": set(),
        "p2_005_001": {"camera_setup_operations"},
        "p2_006_001": {"camera_location_profiles"},
        "p2_007_001": {
            "live_shadow_configuration_bundles",
            "live_shadow_configuration_confirmations",
            "live_shadow_configuration_current_selections",
        },
        "p2_008_001": {
            "camera_operation_current",
            "camera_operation_transitions",
            "camera_coverage_gaps",
        },
        "p2_016_001": set(),
        "p2_017_001": {"live_event_evidence_provenance"},
        "p2_018_001": {"live_event_reviews"},
        "p2_025_001": set(),
        "p2_028_001": set(),
    }
    accumulated = {"alembic_version"}
    for revision, added_tables in expected_by_revision.items():
        upgrade_database(
            CloudDatabaseConfig(database_url=isolated_cloud_database_url),
            revision=revision,
        )
        accumulated |= added_tables
        with _database_connection(isolated_cloud_database_url) as connection:
            assert set(sa.inspect(connection).get_table_names()) == accumulated
            assert connection.scalar(sa.text("SELECT version_num FROM alembic_version")) == revision


def test_p2_028_replaces_exact_p2_008_live_operation_checks(
    isolated_cloud_database_url: str,
) -> None:
    config = CloudDatabaseConfig(database_url=isolated_cloud_database_url)
    expected_names = {
        "camera_operation_current": {"ck_camera_operation_current_observed"},
        "camera_operation_transitions": {
            "ck_camera_operation_transitions_observed",
            "ck_camera_operation_transitions_previous",
        },
        "camera_coverage_gaps": {"ck_camera_coverage_gaps_reason"},
    }

    upgrade_database(config, revision="p2_025_001")
    with _database_connection(isolated_cloud_database_url) as connection, connection.begin():
        inspector = sa.inspect(connection)
        for table, names in expected_names.items():
            actual_names = {
                constraint["name"] for constraint in inspector.get_check_constraints(table)
            }
            assert names <= actual_names
        _seed_complete_scope(connection)
        connection.execute(
            sa.insert(metadata.tables["event_lifecycle_events"]).values(
                event_id="evt_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
                organization_id=ORG_A,
                facility_id=FAC_A,
                site_agent_id=AGENT_A,
                agent_installation_id=INST_A,
                camera_id=CAM_A,
                processing_run_id="run_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
                source_asset_id=f"asset_{'a' * 64}",
                lifecycle_status="OPEN",
                transition_version=1,
                status_at=datetime(2026, 8, 29, tzinfo=UTC),
                occurred_at=datetime(2026, 8, 29, tzinfo=UTC),
                evidence_status="FAILED",
            )
        )

    upgrade_database(config, revision="p2_028_001")
    with _database_connection(isolated_cloud_database_url) as connection:
        inspector = sa.inspect(connection)
        assert connection.scalar(sa.text("SELECT version_num FROM alembic_version")) == (
            "p2_028_001"
        )
        checks_by_table: dict[str, dict[str, str]] = {}
        for table, names in expected_names.items():
            checks: dict[str, str] = {}
            for constraint in inspector.get_check_constraints(table):
                constraint_name = constraint["name"]
                assert constraint_name is not None
                checks[constraint_name] = constraint["sqltext"]
            checks_by_table[table] = checks
            assert names <= checks_by_table[table].keys()
        assert "INFERENCE_UNAVAILABLE" in checks_by_table["camera_operation_current"][
            "ck_camera_operation_current_observed"
        ]
        assert "INFERENCE_UNAVAILABLE" in checks_by_table["camera_operation_transitions"][
            "ck_camera_operation_transitions_previous"
        ]
        assert "INFERENCE_UNAVAILABLE" in checks_by_table["camera_coverage_gaps"][
            "ck_camera_coverage_gaps_reason"
        ]
        assert connection.scalar(
            sa.select(metadata.tables["event_lifecycle_events"].c.evidence_failure_code).where(
                metadata.tables["event_lifecycle_events"].c.event_id
                == "evt_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
            )
        ) is None


def test_migration_head_matches_canonical_sqlalchemy_metadata(
    isolated_cloud_database_url: str,
) -> None:
    upgrade_database(CloudDatabaseConfig(database_url=isolated_cloud_database_url))

    with _database_connection(isolated_cloud_database_url) as connection:
        context = MigrationContext.configure(
            connection,
            opts={"compare_type": True, "compare_server_default": True},
        )
        differences = compare_metadata(context, metadata)

    assert differences == []


def test_p1_021_preserves_confirmed_pairings_created_before_certificate_binding(
    isolated_cloud_database_url: str,
) -> None:
    config = CloudDatabaseConfig(database_url=isolated_cloud_database_url)
    upgrade_database(config, revision="p1_019_001")
    with _database_connection(isolated_cloud_database_url) as connection, connection.begin():
        _seed_complete_scope(connection)
        connection.execute(
            sa.insert(metadata.tables["users"]).values(
                user_id=USER_A,
                identity_provider_issuer="https://identity.example.test",
                identity_provider_subject="legacy-admin",
            )
        )
        connection.execute(
            sa.insert(metadata.tables["pairing_challenges"]).values(
                challenge_digest="a" * 64,
                organization_id=ORG_A,
                facility_id=FAC_A,
                site_agent_id=AGENT_A,
                created_by_user_id=USER_A,
                status="CONFIRMED",
                expires_at=datetime(2027, 8, 18, tzinfo=UTC),
                agent_installation_id=INST_A,
                certificate_signing_request="legacy-csr",
                confirmation_expires_at=datetime(2026, 8, 17, tzinfo=UTC),
                device_certificate="legacy-certificate",
                control_endpoint="edge.iot.example.test",
            )
        )
    upgrade_database(config)
    with _database_connection(isolated_cloud_database_url) as connection:
        row = connection.execute(
            sa.select(
                metadata.tables["pairing_challenges"].c.certificate_principal,
                metadata.tables["pairing_challenges"].c.certificate_arn,
                metadata.tables["pairing_challenges"].c.transport_state,
            )
        ).one()
    assert row == (None, None, None)


def test_concurrent_migration_attempts_are_serialized(
    isolated_cloud_database_url: str,
) -> None:
    config = CloudDatabaseConfig(database_url=isolated_cloud_database_url)
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: upgrade_database(config), range(2)))

    assert results == [None, None]
    with _database_connection(isolated_cloud_database_url) as connection:
        assert connection.scalar(sa.text("SELECT version_num FROM alembic_version")) == (
            "p2_028_001"
        )


def test_failed_migration_rolls_back_partial_ddl(
    isolated_cloud_database_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def interrupted_upgrade(config: Config, revision: str) -> None:
        assert revision == "p1_026_001"
        connection = cast(Connection, config.attributes["connection"])
        connection.exec_driver_sql("CREATE TABLE migration_partial_state (id integer)")
        raise RuntimeError("synthetic interrupted migration")

    monkeypatch.setattr("warehouse_vpc.cloud.migrations.command.upgrade", interrupted_upgrade)

    with pytest.raises(CloudMigrationError, match="migration failed"):
        upgrade_database(CloudDatabaseConfig(database_url=isolated_cloud_database_url))

    with _database_connection(isolated_cloud_database_url) as connection:
        assert "migration_partial_state" not in sa.inspect(connection).get_table_names()
        assert "alembic_version" not in sa.inspect(connection).get_table_names()


def test_unknown_revision_and_downgrade_fail_without_schema_damage(
    isolated_cloud_database_url: str,
) -> None:
    config = CloudDatabaseConfig(database_url=isolated_cloud_database_url)
    upgrade_database(config)

    with pytest.raises(CloudMigrationError, match="forward"):
        upgrade_database(config, revision="future_revision")
    with pytest.raises(CloudMigrationError, match="forward"):
        upgrade_database(config, revision="p1_007_002")

    with _database_connection(isolated_cloud_database_url) as connection:
        assert connection.scalar(sa.text("SELECT version_num FROM alembic_version")) == (
            "p2_028_001"
        )
        assert set(FOUNDATION_TABLE_NAMES) <= set(sa.inspect(connection).get_table_names())


def test_database_with_unknown_future_revision_is_refused_without_modification(
    isolated_cloud_database_url: str,
) -> None:
    with _database_connection(isolated_cloud_database_url) as connection, connection.begin():
        connection.execute(
            sa.text("CREATE TABLE alembic_version (version_num varchar(32) PRIMARY KEY)")
        )
        connection.execute(
            sa.text("INSERT INTO alembic_version (version_num) VALUES ('p9_future_001')")
        )

    with pytest.raises(CloudMigrationError, match="forward"):
        upgrade_database(CloudDatabaseConfig(database_url=isolated_cloud_database_url))

    with _database_connection(isolated_cloud_database_url) as connection:
        assert sa.inspect(connection).get_table_names() == ["alembic_version"]
        assert connection.scalar(sa.text("SELECT version_num FROM alembic_version")) == (
            "p9_future_001"
        )


def test_cross_tenant_ownership_fails_atomically(isolated_cloud_database_url: str) -> None:
    upgrade_database(CloudDatabaseConfig(database_url=isolated_cloud_database_url))

    with _database_connection(isolated_cloud_database_url) as connection:
        transaction = connection.begin()
        _seed_tenants(connection)
        transaction.commit()

        with pytest.raises(IntegrityError), connection.begin():
            connection.execute(
                sa.insert(metadata.tables["site_agents"]),
                [
                    {
                        "site_agent_id": AGENT_A,
                        "organization_id": ORG_A,
                        "facility_id": FAC_A,
                        "display_name": "Valid but rolled back",
                    },
                    {
                        "site_agent_id": "agent_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
                        "organization_id": ORG_A,
                        "facility_id": FAC_B,
                        "display_name": "Cross tenant",
                    },
                ],
            )

        count = connection.scalar(
            sa.select(sa.func.count()).select_from(metadata.tables["site_agents"])
        )
        assert count == 0


def test_installation_can_bind_once_but_cannot_be_reassigned(
    isolated_cloud_database_url: str,
) -> None:
    upgrade_database(CloudDatabaseConfig(database_url=isolated_cloud_database_url))

    with _database_connection(isolated_cloud_database_url) as connection, connection.begin():
        _seed_tenants(connection)
        connection.execute(
            sa.insert(metadata.tables["site_agents"]),
            [
                {
                    "site_agent_id": AGENT_A,
                    "organization_id": ORG_A,
                    "facility_id": FAC_A,
                    "display_name": "Agent A",
                },
                {
                    "site_agent_id": "agent_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
                    "organization_id": ORG_B,
                    "facility_id": FAC_B,
                    "display_name": "Agent B",
                },
            ],
        )
        connection.execute(
            sa.insert(metadata.tables["agent_installations"]).values(
                agent_installation_id=INST_A,
                pairing_state="UNPAIRED",
            )
        )
        connection.execute(
            sa.update(metadata.tables["agent_installations"])
            .where(metadata.tables["agent_installations"].c.agent_installation_id == INST_A)
            .values(
                organization_id=ORG_A,
                facility_id=FAC_A,
                site_agent_id=AGENT_A,
                pairing_state="PAIRED",
                updated_at=sa.func.now(),
            )
        )

    with (
        _database_connection(isolated_cloud_database_url) as connection,
        pytest.raises(IntegrityError, match="bound installation scope cannot change"),
        connection.begin(),
    ):
        connection.execute(
            sa.update(metadata.tables["agent_installations"])
            .where(metadata.tables["agent_installations"].c.agent_installation_id == INST_A)
            .values(
                organization_id=ORG_B,
                facility_id=FAC_B,
                site_agent_id="agent_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
                updated_at=sa.func.now(),
            )
        )


def test_scope_contracts_ids_and_append_only_records_are_database_enforced(
    isolated_cloud_database_url: str,
) -> None:
    upgrade_database(CloudDatabaseConfig(database_url=isolated_cloud_database_url))

    with _database_connection(isolated_cloud_database_url) as connection, connection.begin():
        _seed_complete_scope(connection)
        connection.execute(
            sa.insert(metadata.tables["users"]).values(
                user_id=USER_A,
                identity_provider_issuer="https://cognito-idp.us-east-1.amazonaws.com/test",
                identity_provider_subject="synthetic-subject",
            )
        )
        connection.execute(
            sa.insert(metadata.tables["idempotency_receipts"]).values(
                outbox_item_id="outbox_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
                scope_kind="camera",
                organization_id=ORG_A,
                facility_id=FAC_A,
                site_agent_id=AGENT_A,
                agent_installation_id=INST_A,
                camera_id=CAM_A,
                operation_kind="event.upload",
                operation_schema_version=1,
                payload_digest="a" * 64,
            )
        )
        connection.execute(
            sa.insert(metadata.tables["audit_records"]).values(
                operation_id="op_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
                organization_id=ORG_A,
                facility_id=FAC_A,
                actor_user_id=USER_A,
                action="camera.create",
                resource_type="camera",
                resource_id=CAM_A,
                result="SUCCEEDED",
                payload={"source": "synthetic-test"},
                occurred_at=datetime.now(tz=UTC),
            )
        )

    with _database_connection(isolated_cloud_database_url) as connection:
        with pytest.raises(IntegrityError), connection.begin():
            connection.execute(
                sa.update(metadata.tables["idempotency_receipts"])
                .where(
                    metadata.tables["idempotency_receipts"].c.outbox_item_id
                    == "outbox_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
                )
                .values(payload_digest="b" * 64)
            )
        with pytest.raises(IntegrityError), connection.begin():
            connection.execute(
                sa.delete(metadata.tables["audit_records"]).where(
                    metadata.tables["audit_records"].c.operation_id
                    == "op_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
                )
            )
        with pytest.raises(IntegrityError), connection.begin():
            connection.execute(
                sa.insert(metadata.tables["idempotency_receipts"]).values(
                    outbox_item_id="outbox_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
                    scope_kind="CAMERA",
                    organization_id=ORG_A,
                    facility_id=FAC_A,
                    site_agent_id=AGENT_A,
                    agent_installation_id=INST_A,
                    camera_id=CAM_A,
                    operation_kind="event.upload",
                    operation_schema_version=1,
                    payload_digest="b" * 64,
                )
            )
        with pytest.raises(IntegrityError), connection.begin():
            connection.execute(
                sa.insert(metadata.tables["organizations"]).values(
                    organization_id="org_not-an-opaque-id",
                    display_name="Invalid identity",
                )
            )


class _ColdResumeEngine:
    def __init__(self, engine: Engine, failures: int) -> None:
        self.engine = engine
        self.failures = failures
        self.calls = 0

    def connect(self) -> Connection:
        self.calls += 1
        if self.failures:
            self.failures -= 1
            raise OperationalError("connect", {}, OSError("synthetic Aurora resume"))
        return self.engine.connect()


def test_cold_resume_retry_reaches_postgresql_and_timeout_is_safe(
    isolated_cloud_database_url: str,
) -> None:
    config = CloudDatabaseConfig(
        database_url=isolated_cloud_database_url,
        cold_resume_attempts=3,
        cold_resume_backoff_seconds=(0.0, 0.0),
    )
    engine = create_cloud_engine(config)
    proxy = _ColdResumeEngine(engine, failures=2)
    try:
        with acquire_connection(cast(Engine, proxy), config, sleep=lambda _: None) as connection:
            assert connection.scalar(sa.text("SELECT 1")) == 1
        assert proxy.calls == 3
    finally:
        engine.dispose()

    unavailable_url = make_url(isolated_cloud_database_url).set(port=1)
    unavailable_config = CloudDatabaseConfig(
        database_url=unavailable_url.render_as_string(hide_password=False),
        connect_timeout_seconds=1,
        cold_resume_attempts=2,
        cold_resume_backoff_seconds=(0.0,),
    )
    unavailable_engine = create_cloud_engine(unavailable_config)
    try:
        with pytest.raises(CloudDatabaseUnavailable, match="temporarily unavailable"):
            acquire_connection(unavailable_engine, unavailable_config, sleep=lambda _: None)
    finally:
        unavailable_engine.dispose()


def test_connection_lifetime_leaves_no_idle_application_session(
    isolated_cloud_database_url: str,
) -> None:
    upgrade_database(CloudDatabaseConfig(database_url=isolated_cloud_database_url))
    config = CloudDatabaseConfig(database_url=isolated_cloud_database_url)
    engine = create_cloud_engine(config)
    try:
        with engine.connect() as connection:
            assert connection.scalar(sa.text("SELECT current_setting('application_name')")) == (
                APPLICATION_NAME
            )
    finally:
        engine.dispose()

    with _database_connection(isolated_cloud_database_url) as connection:
        idle_count = connection.scalar(
            sa.text(
                "SELECT count(*) FROM pg_stat_activity "
                "WHERE application_name = 'warehouse_vpc_cloud' "
                "AND state = 'idle' AND pid <> pg_backend_pid()"
            )
        )
    assert idle_count == 0
