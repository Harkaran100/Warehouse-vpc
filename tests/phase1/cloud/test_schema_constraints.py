from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa
from sqlalchemy.engine import Connection
from sqlalchemy.exc import DBAPIError

from warehouse_vpc.cloud.database import CloudDatabaseConfig, create_cloud_engine
from warehouse_vpc.cloud.migrations import upgrade_database
from warehouse_vpc.cloud.schema import metadata

ORG_A = "org_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
ORG_B = "org_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
FAC_A = "fac_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
FAC_B = "fac_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
USER_A = "usr_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
USER_B = "usr_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
AGENT_A = "agent_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
AGENT_B = "agent_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
INST_A = "inst_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
INST_B = "inst_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
CAM_A = "cam_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
CAM_B = "cam_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"


@contextmanager
def _database_connection(database_url: str) -> Iterator[Connection]:
    config = CloudDatabaseConfig(database_url=database_url)
    engine = create_cloud_engine(config)
    try:
        with engine.connect() as connection:
            yield connection
    finally:
        engine.dispose()


def _seed_complete_two_tenant_domain(connection: Connection) -> None:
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
                "user_id": USER_A,
                "identity_provider_issuer": "https://identity.example.test/pool-a",
                "identity_provider_subject": "subject-a",
            },
            {
                "user_id": USER_B,
                "identity_provider_issuer": "https://identity.example.test/pool-b",
                "identity_provider_subject": "subject-b",
            },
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
    connection.execute(
        sa.insert(metadata.tables["organization_memberships"]),
        [
            {"organization_id": ORG_A, "user_id": USER_A},
            {"organization_id": ORG_B, "user_id": USER_B},
        ],
    )
    connection.execute(
        sa.insert(metadata.tables["organization_role_assignments"]),
        [{"organization_id": ORG_A, "user_id": USER_A}],
    )
    connection.execute(
        sa.insert(metadata.tables["facility_role_assignments"]),
        [{"organization_id": ORG_A, "facility_id": FAC_A, "user_id": USER_A}],
    )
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
                "site_agent_id": AGENT_B,
                "organization_id": ORG_B,
                "facility_id": FAC_B,
                "display_name": "Agent B",
            },
        ],
    )
    connection.execute(
        sa.insert(metadata.tables["agent_installations"]),
        [
            {
                "agent_installation_id": INST_A,
                "organization_id": ORG_A,
                "facility_id": FAC_A,
                "site_agent_id": AGENT_A,
                "pairing_state": "PAIRED",
            },
            {
                "agent_installation_id": INST_B,
                "organization_id": ORG_B,
                "facility_id": FAC_B,
                "site_agent_id": AGENT_B,
                "pairing_state": "PAIRED",
            },
        ],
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
                "frame_width": 768,
                "frame_height": 432,
            },
            {
                "camera_id": CAM_B,
                "organization_id": ORG_B,
                "facility_id": FAC_B,
                "display_name": "Camera B",
                "time_zone": "America/New_York",
                "frame_width": None,
                "frame_height": None,
            },
        ],
    )


def _assert_rejected(
    connection: Connection,
    statement: sa.Executable,
    *,
    label: str = "database statement",
    message: str | None = None,
) -> None:
    try:
        with connection.begin():
            connection.execute(statement)
    except DBAPIError as error:
        if message is not None and re.search(message, str(error)) is None:
            pytest.fail(f"{label} failed for an unexpected reason")
        return
    pytest.fail(f"{label} was unexpectedly accepted")


def test_every_tenant_scoped_relation_rejects_cross_tenant_coordinates(
    isolated_cloud_database_url: str,
) -> None:
    upgrade_database(CloudDatabaseConfig(database_url=isolated_cloud_database_url))
    with _database_connection(isolated_cloud_database_url) as connection, connection.begin():
        _seed_complete_two_tenant_domain(connection)

    invalid_scoped_inserts = [
        sa.insert(metadata.tables["organization_role_assignments"]).values(
            organization_id=ORG_B,
            user_id=USER_A,
        ),
        sa.insert(metadata.tables["facility_role_assignments"]).values(
            organization_id=ORG_A,
            facility_id=FAC_B,
            user_id=USER_A,
        ),
        sa.insert(metadata.tables["site_agents"]).values(
            site_agent_id="agent_cccccccccccccccccccccccccccccccc",
            organization_id=ORG_A,
            facility_id=FAC_B,
            display_name="Cross-tenant agent",
        ),
        sa.insert(metadata.tables["agent_installations"]).values(
            agent_installation_id="inst_cccccccccccccccccccccccccccccccc",
            organization_id=ORG_B,
            facility_id=FAC_B,
            site_agent_id=AGENT_A,
            pairing_state="PAIRED",
        ),
        sa.insert(metadata.tables["cameras"]).values(
            camera_id="cam_cccccccccccccccccccccccccccccccc",
            organization_id=ORG_A,
            facility_id=FAC_B,
            display_name="Cross-tenant camera",
            time_zone="America/Toronto",
        ),
        sa.insert(metadata.tables["audit_records"]).values(
            operation_id="op_cccccccccccccccccccccccccccccccc",
            organization_id=ORG_A,
            facility_id=FAC_B,
            actor_user_id=USER_A,
            action="camera.read",
            resource_type="camera",
            resource_id=CAM_A,
            result="DENIED",
            payload={"reason": "synthetic-test"},
            occurred_at=datetime.now(tz=UTC),
        ),
        sa.insert(metadata.tables["idempotency_receipts"]).values(
            outbox_item_id="outbox_cccccccccccccccccccccccccccccccc",
            scope_kind="camera",
            organization_id=ORG_A,
            facility_id=FAC_A,
            site_agent_id=AGENT_A,
            agent_installation_id=INST_A,
            camera_id=CAM_B,
            operation_kind="event.upload",
            operation_schema_version=1,
            payload_digest="c" * 64,
        ),
    ]
    with _database_connection(isolated_cloud_database_url) as connection:
        for statement in invalid_scoped_inserts:
            _assert_rejected(connection, statement)


def test_all_identity_and_ownership_triggers_reject_mutation(
    isolated_cloud_database_url: str,
) -> None:
    upgrade_database(CloudDatabaseConfig(database_url=isolated_cloud_database_url))
    with _database_connection(isolated_cloud_database_url) as connection, connection.begin():
        _seed_complete_two_tenant_domain(connection)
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

    immutable_updates = [
        sa.update(metadata.tables["organizations"])
        .where(metadata.tables["organizations"].c.organization_id == ORG_A)
        .values(organization_id="org_cccccccccccccccccccccccccccccccc"),
        sa.update(metadata.tables["users"])
        .where(metadata.tables["users"].c.user_id == USER_A)
        .values(identity_provider_subject="replacement-subject"),
        sa.update(metadata.tables["facilities"])
        .where(metadata.tables["facilities"].c.facility_id == FAC_A)
        .values(organization_id=ORG_B),
        sa.update(metadata.tables["organization_memberships"])
        .where(
            metadata.tables["organization_memberships"].c.organization_id == ORG_A,
            metadata.tables["organization_memberships"].c.user_id == USER_A,
        )
        .values(user_id=USER_B),
        sa.update(metadata.tables["organization_role_assignments"])
        .where(
            metadata.tables["organization_role_assignments"].c.organization_id == ORG_A,
            metadata.tables["organization_role_assignments"].c.user_id == USER_A,
        )
        .values(role="SITE_ADMINISTRATOR"),
        sa.update(metadata.tables["facility_role_assignments"])
        .where(
            metadata.tables["facility_role_assignments"].c.organization_id == ORG_A,
            metadata.tables["facility_role_assignments"].c.facility_id == FAC_A,
            metadata.tables["facility_role_assignments"].c.user_id == USER_A,
        )
        .values(user_id=USER_B),
        sa.update(metadata.tables["site_agents"])
        .where(metadata.tables["site_agents"].c.site_agent_id == AGENT_A)
        .values(facility_id=FAC_B),
        sa.update(metadata.tables["agent_installations"])
        .where(metadata.tables["agent_installations"].c.agent_installation_id == INST_A)
        .values(site_agent_id=AGENT_B, organization_id=ORG_B, facility_id=FAC_B),
        sa.update(metadata.tables["cameras"])
        .where(metadata.tables["cameras"].c.camera_id == CAM_A)
        .values(facility_id=FAC_B),
        sa.update(metadata.tables["idempotency_receipts"])
        .where(
            metadata.tables["idempotency_receipts"].c.outbox_item_id
            == "outbox_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
        )
        .values(payload_digest="b" * 64),
    ]
    with _database_connection(isolated_cloud_database_url) as connection:
        for statement in immutable_updates:
            _assert_rejected(connection, statement, message="immutable|bound installation")
        _assert_rejected(
            connection,
            sa.update(metadata.tables["audit_records"])
            .where(
                metadata.tables["audit_records"].c.operation_id
                == "op_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
            )
            .values(result="FAILED"),
            message="append-only",
        )
        _assert_rejected(
            connection,
            sa.delete(metadata.tables["audit_records"]).where(
                metadata.tables["audit_records"].c.operation_id
                == "op_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
            ),
            message="append-only",
        )


def test_identity_scope_and_field_boundary_checks_cover_every_foundation_group(
    isolated_cloud_database_url: str,
) -> None:
    upgrade_database(CloudDatabaseConfig(database_url=isolated_cloud_database_url))
    with _database_connection(isolated_cloud_database_url) as connection, connection.begin():
        _seed_complete_two_tenant_domain(connection)

    invalid_rows = [
        (
            "uppercase organization identity",
            sa.insert(metadata.tables["organizations"]).values(
                organization_id=f"org_{'A' * 32}",
                display_name="Invalid identity",
            ),
        ),
        (
            "blank organization display name",
            sa.insert(metadata.tables["organizations"]).values(
                organization_id="org_cccccccccccccccccccccccccccccccc",
                display_name="   ",
            ),
        ),
        (
            "nonpositive organization schema version",
            sa.insert(metadata.tables["organizations"]).values(
                organization_id="org_dddddddddddddddddddddddddddddddd",
                display_name="Invalid schema version",
                schema_version=0,
            ),
        ),
        (
            "organization timestamp inversion",
            sa.insert(metadata.tables["organizations"]).values(
                organization_id="org_eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee",
                display_name="Invalid timestamps",
                created_at=datetime(2026, 1, 2, tzinfo=UTC),
                updated_at=datetime(2026, 1, 1, tzinfo=UTC),
            ),
        ),
        (
            "invalid user state",
            sa.insert(metadata.tables["users"]).values(
                user_id="usr_cccccccccccccccccccccccccccccccc",
                identity_provider_issuer="https://identity.example.test/pool-c",
                identity_provider_subject="subject-c",
                status="UNKNOWN",
            ),
        ),
        (
            "duplicate identity-provider mapping",
            sa.insert(metadata.tables["users"]).values(
                user_id="usr_dddddddddddddddddddddddddddddddd",
                identity_provider_issuer="https://identity.example.test/pool-a",
                identity_provider_subject="subject-a",
            ),
        ),
        (
            "blank facility time zone",
            sa.insert(metadata.tables["facilities"]).values(
                facility_id="fac_cccccccccccccccccccccccccccccccc",
                organization_id=ORG_A,
                display_name="Facility C",
                time_zone="   ",
            ),
        ),
        (
            "invalid membership state",
            sa.insert(metadata.tables["organization_memberships"]).values(
                organization_id=ORG_A,
                user_id=USER_B,
                status="UNKNOWN",
            ),
        ),
        (
            "invalid organization role",
            sa.insert(metadata.tables["organization_role_assignments"]).values(
                organization_id=ORG_A,
                user_id=USER_A,
                role="SITE_ADMINISTRATOR",
            ),
        ),
        (
            "invalid facility role",
            sa.insert(metadata.tables["facility_role_assignments"]).values(
                organization_id=ORG_A,
                facility_id=FAC_A,
                user_id=USER_A,
                role="ORGANIZATION_ADMINISTRATOR",
            ),
        ),
        (
            "blank site-agent display name",
            sa.insert(metadata.tables["site_agents"]).values(
                site_agent_id="agent_cccccccccccccccccccccccccccccccc",
                organization_id=ORG_A,
                facility_id=FAC_A,
                display_name="   ",
            ),
        ),
        (
            "unpaired installation with tenant scope",
            sa.insert(metadata.tables["agent_installations"]).values(
                agent_installation_id="inst_cccccccccccccccccccccccccccccccc",
                organization_id=ORG_A,
                facility_id=FAC_A,
                site_agent_id=AGENT_A,
                pairing_state="UNPAIRED",
            ),
        ),
        (
            "paired installation without tenant scope",
            sa.insert(metadata.tables["agent_installations"]).values(
                agent_installation_id="inst_dddddddddddddddddddddddddddddddd",
                pairing_state="PAIRED",
            ),
        ),
        (
            "partial camera dimensions",
            sa.insert(metadata.tables["cameras"]).values(
                camera_id="cam_cccccccccccccccccccccccccccccccc",
                organization_id=ORG_A,
                facility_id=FAC_A,
                display_name="Camera C",
                time_zone="America/Toronto",
                frame_width=1920,
                frame_height=None,
            ),
        ),
        (
            "nonpositive camera dimensions",
            sa.insert(metadata.tables["cameras"]).values(
                camera_id="cam_dddddddddddddddddddddddddddddddd",
                organization_id=ORG_A,
                facility_id=FAC_A,
                display_name="Camera D",
                time_zone="America/Toronto",
                frame_width=0,
                frame_height=1080,
            ),
        ),
        (
            "oversized camera dimensions",
            sa.insert(metadata.tables["cameras"]).values(
                camera_id="cam_ffffffffffffffffffffffffffffffff",
                organization_id=ORG_A,
                facility_id=FAC_A,
                display_name="Camera F",
                time_zone="America/Toronto",
                frame_width=16385,
                frame_height=1080,
            ),
        ),
        (
            "invalid camera state",
            sa.insert(metadata.tables["cameras"]).values(
                camera_id="cam_11111111111111111111111111111111",
                organization_id=ORG_A,
                facility_id=FAC_A,
                display_name="Camera 1",
                time_zone="America/Toronto",
                status="UNKNOWN",
            ),
        ),
        (
            "opposite partial camera dimensions",
            sa.insert(metadata.tables["cameras"]).values(
                camera_id="cam_eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee",
                organization_id=ORG_A,
                facility_id=FAC_A,
                display_name="Camera E",
                time_zone="America/Toronto",
                frame_width=None,
                frame_height=1080,
            ),
        ),
        (
            "invalid audit action token",
            sa.insert(metadata.tables["audit_records"]).values(
                operation_id="op_cccccccccccccccccccccccccccccccc",
                organization_id=ORG_A,
                facility_id=FAC_A,
                actor_user_id=USER_A,
                action="Camera Create",
                resource_type="camera",
                resource_id=CAM_A,
                result="SUCCEEDED",
                payload={},
                occurred_at=datetime.now(tz=UTC),
            ),
        ),
        (
            "invalid audit resource identity",
            sa.insert(metadata.tables["audit_records"]).values(
                operation_id="op_dddddddddddddddddddddddddddddddd",
                organization_id=ORG_A,
                facility_id=FAC_A,
                actor_user_id=USER_A,
                action="camera.read",
                resource_type="camera",
                resource_id="Camera A",
                result="DENIED",
                payload={},
                occurred_at=datetime.now(tz=UTC),
            ),
        ),
        (
            "invalid audit result",
            sa.insert(metadata.tables["audit_records"]).values(
                operation_id="op_eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee",
                organization_id=ORG_A,
                facility_id=FAC_A,
                actor_user_id=USER_A,
                action="camera.read",
                resource_type="camera",
                resource_id=CAM_A,
                result="UNKNOWN",
                payload={},
                occurred_at=datetime.now(tz=UTC),
            ),
        ),
        (
            "incomplete camera idempotency scope",
            sa.insert(metadata.tables["idempotency_receipts"]).values(
                outbox_item_id="outbox_cccccccccccccccccccccccccccccccc",
                scope_kind="camera",
                organization_id=ORG_A,
                facility_id=FAC_A,
                site_agent_id=AGENT_A,
                agent_installation_id=INST_A,
                camera_id=None,
                operation_kind="event.upload",
                operation_schema_version=1,
                payload_digest="c" * 64,
            ),
        ),
        (
            "invalid idempotency operation token",
            sa.insert(metadata.tables["idempotency_receipts"]).values(
                outbox_item_id="outbox_dddddddddddddddddddddddddddddddd",
                scope_kind="camera",
                organization_id=ORG_A,
                facility_id=FAC_A,
                site_agent_id=AGENT_A,
                agent_installation_id=INST_A,
                camera_id=CAM_A,
                operation_kind="Event Upload",
                operation_schema_version=1,
                payload_digest="d" * 64,
            ),
        ),
        (
            "nonpositive idempotency operation schema",
            sa.insert(metadata.tables["idempotency_receipts"]).values(
                outbox_item_id="outbox_eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee",
                scope_kind="camera",
                organization_id=ORG_A,
                facility_id=FAC_A,
                site_agent_id=AGENT_A,
                agent_installation_id=INST_A,
                camera_id=CAM_A,
                operation_kind="event.upload",
                operation_schema_version=0,
                payload_digest="e" * 64,
            ),
        ),
        (
            "invalid idempotency payload digest",
            sa.insert(metadata.tables["idempotency_receipts"]).values(
                outbox_item_id="outbox_ffffffffffffffffffffffffffffffff",
                scope_kind="camera",
                organization_id=ORG_A,
                facility_id=FAC_A,
                site_agent_id=AGENT_A,
                agent_installation_id=INST_A,
                camera_id=CAM_A,
                operation_kind="event.upload",
                operation_schema_version=1,
                payload_digest="F" * 64,
            ),
        ),
    ]
    with _database_connection(isolated_cloud_database_url) as connection:
        for label, statement in invalid_rows:
            _assert_rejected(connection, statement, label=label)


def test_all_three_idempotency_scope_shapes_are_accepted_and_immutable(
    isolated_cloud_database_url: str,
) -> None:
    upgrade_database(CloudDatabaseConfig(database_url=isolated_cloud_database_url))
    with _database_connection(isolated_cloud_database_url) as connection, connection.begin():
        _seed_complete_two_tenant_domain(connection)
        connection.execute(
            sa.insert(metadata.tables["idempotency_receipts"]),
            [
                {
                    "outbox_item_id": "outbox_cccccccccccccccccccccccccccccccc",
                    "scope_kind": "facility",
                    "organization_id": ORG_A,
                    "facility_id": FAC_A,
                    "site_agent_id": None,
                    "agent_installation_id": None,
                    "camera_id": None,
                    "operation_kind": "configuration.publish",
                    "operation_schema_version": 1,
                    "payload_digest": "c" * 64,
                },
                {
                    "outbox_item_id": "outbox_dddddddddddddddddddddddddddddddd",
                    "scope_kind": "agent_installation",
                    "organization_id": ORG_A,
                    "facility_id": FAC_A,
                    "site_agent_id": AGENT_A,
                    "agent_installation_id": INST_A,
                    "camera_id": None,
                    "operation_kind": "health.transition",
                    "operation_schema_version": 1,
                    "payload_digest": "d" * 64,
                },
                {
                    "outbox_item_id": "outbox_eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee",
                    "scope_kind": "camera",
                    "organization_id": ORG_A,
                    "facility_id": FAC_A,
                    "site_agent_id": AGENT_A,
                    "agent_installation_id": INST_A,
                    "camera_id": CAM_A,
                    "operation_kind": "event.upload",
                    "operation_schema_version": 1,
                    "payload_digest": "e" * 64,
                },
            ],
        )

    with _database_connection(isolated_cloud_database_url) as connection:
        rows = [
            (row.scope_kind, row.camera_id)
            for row in connection.execute(
                sa.select(
                    metadata.tables["idempotency_receipts"].c.scope_kind,
                    metadata.tables["idempotency_receipts"].c.camera_id,
                ).order_by(metadata.tables["idempotency_receipts"].c.scope_kind)
            )
        ]
        assert rows == [
            ("agent_installation", None),
            ("camera", CAM_A),
            ("facility", None),
        ]
        connection.rollback()
        _assert_rejected(
            connection,
            sa.insert(metadata.tables["idempotency_receipts"]).values(
                outbox_item_id="outbox_eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee",
                scope_kind="camera",
                organization_id=ORG_A,
                facility_id=FAC_A,
                site_agent_id=AGENT_A,
                agent_installation_id=INST_A,
                camera_id=CAM_A,
                operation_kind="event.upload",
                operation_schema_version=1,
                payload_digest="f" * 64,
            ),
            label="duplicate idempotency operation identity",
        )


def test_restrictive_foreign_keys_prevent_parent_deletion(
    isolated_cloud_database_url: str,
) -> None:
    upgrade_database(CloudDatabaseConfig(database_url=isolated_cloud_database_url))
    with _database_connection(isolated_cloud_database_url) as connection, connection.begin():
        _seed_complete_two_tenant_domain(connection)

    with _database_connection(isolated_cloud_database_url) as connection:
        _assert_rejected(
            connection,
            sa.delete(metadata.tables["organizations"]).where(
                metadata.tables["organizations"].c.organization_id == ORG_A
            ),
        )
        _assert_rejected(
            connection,
            sa.delete(metadata.tables["facilities"]).where(
                metadata.tables["facilities"].c.facility_id == FAC_A
            ),
        )
        _assert_rejected(
            connection,
            sa.delete(metadata.tables["site_agents"]).where(
                metadata.tables["site_agents"].c.site_agent_id == AGENT_A
            ),
        )


def test_invitation_scope_state_and_immutable_authority_are_database_enforced(
    isolated_cloud_database_url: str,
) -> None:
    upgrade_database(CloudDatabaseConfig(database_url=isolated_cloud_database_url))
    invitation_id = "inv_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    with _database_connection(isolated_cloud_database_url) as connection, connection.begin():
        _seed_complete_two_tenant_domain(connection)
        connection.execute(
            sa.insert(metadata.tables["user_invitations"]).values(
                invitation_id=invitation_id,
                organization_id=ORG_A,
                facility_id=FAC_A,
                invited_user_id=USER_A,
                created_by_user_id=USER_A,
                role="SITE_ADMINISTRATOR",
                expires_at=datetime.now(tz=UTC) + timedelta(days=1),
            )
        )

    invalid_inserts = [
        sa.insert(metadata.tables["user_invitations"]).values(
            invitation_id="inv_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
            organization_id=ORG_A,
            facility_id=FAC_B,
            invited_user_id=USER_A,
            created_by_user_id=USER_A,
            role="SITE_ADMINISTRATOR",
            expires_at=datetime.now(tz=UTC) + timedelta(days=1),
        ),
        sa.insert(metadata.tables["user_invitations"]).values(
            invitation_id="inv_cccccccccccccccccccccccccccccccc",
            organization_id=ORG_A,
            facility_id=FAC_A,
            invited_user_id=USER_A,
            created_by_user_id=USER_A,
            role="ORGANIZATION_ADMINISTRATOR",
            expires_at=datetime.now(tz=UTC) + timedelta(days=1),
        ),
        sa.insert(metadata.tables["user_invitations"]).values(
            invitation_id="inv_dddddddddddddddddddddddddddddddd",
            organization_id=ORG_A,
            invited_user_id=USER_A,
            created_by_user_id=USER_A,
            role="ORGANIZATION_ADMINISTRATOR",
            status="ACCEPTED",
            accepted_at=None,
            expires_at=datetime.now(tz=UTC) + timedelta(days=1),
        ),
    ]
    with _database_connection(isolated_cloud_database_url) as connection:
        for statement in invalid_inserts:
            _assert_rejected(connection, statement)
        _assert_rejected(
            connection,
            sa.update(metadata.tables["user_invitations"])
            .where(metadata.tables["user_invitations"].c.invitation_id == invitation_id)
            .values(invited_user_id=USER_B, updated_at=sa.func.clock_timestamp()),
            message="immutable",
        )
