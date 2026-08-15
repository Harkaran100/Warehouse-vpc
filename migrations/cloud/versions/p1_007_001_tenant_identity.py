"""Create tenant, user, membership, and role foundations.

Revision ID: p1_007_001
Revises: None
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "p1_007_001"
down_revision = None
branch_labels = None
depends_on = None


def _record_columns(*, mutable: bool = True) -> list[sa.Column[object]]:
    columns: list[sa.Column[object]] = [
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        )
    ]
    if mutable:
        columns.append(
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.text("CURRENT_TIMESTAMP"),
            )
        )
    columns.append(
        sa.Column("schema_version", sa.SmallInteger(), nullable=False, server_default="1")
    )
    return columns


def _immutable_trigger(table: str, *columns: str) -> None:
    arguments = ", ".join(f"'{column}'" for column in columns)
    op.execute(
        f"""CREATE TRIGGER trg_{table}_immutable
        BEFORE UPDATE ON {table}
        FOR EACH ROW EXECUTE FUNCTION warehouse_vpc_reject_immutable_columns({arguments})"""
    )


def upgrade() -> None:
    op.execute(
        """CREATE FUNCTION warehouse_vpc_reject_immutable_columns()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            column_name text;
        BEGIN
            FOREACH column_name IN ARRAY TG_ARGV LOOP
                IF to_jsonb(NEW) -> column_name IS DISTINCT FROM to_jsonb(OLD) -> column_name THEN
                    RAISE EXCEPTION 'immutable column % on % cannot change', column_name, TG_TABLE_NAME
                        USING ERRCODE = 'integrity_constraint_violation';
                END IF;
            END LOOP;
            RETURN NEW;
        END;
        $$"""
    )

    op.create_table(
        "organizations",
        sa.Column("organization_id", sa.String(36), primary_key=True),
        sa.Column("display_name", sa.String(200), nullable=False),
        *_record_columns(),
        sa.CheckConstraint(
            "organization_id ~ '^org_[0-9a-f]{32}$'",
            name="organization_id",
        ),
        sa.CheckConstraint(
            "length(btrim(display_name)) BETWEEN 1 AND 200",
            name="display_name",
        ),
        sa.CheckConstraint("schema_version > 0", name="schema_version"),
        sa.CheckConstraint(
            "updated_at >= created_at",
            name="timestamp_order",
        ),
    )
    _immutable_trigger("organizations", "organization_id", "created_at")

    op.create_table(
        "users",
        sa.Column("user_id", sa.String(36), primary_key=True),
        sa.Column("identity_provider_issuer", sa.String(512), nullable=False),
        sa.Column("identity_provider_subject", sa.String(255), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="ACTIVE"),
        *_record_columns(),
        sa.CheckConstraint("user_id ~ '^usr_[0-9a-f]{32}$'", name="user_id"),
        sa.CheckConstraint(
            "length(btrim(identity_provider_issuer)) BETWEEN 1 AND 512",
            name="identity_provider_issuer",
        ),
        sa.CheckConstraint(
            "length(btrim(identity_provider_subject)) BETWEEN 1 AND 255",
            name="identity_provider_subject",
        ),
        sa.CheckConstraint("status IN ('ACTIVE', 'DISABLED')", name="status"),
        sa.CheckConstraint("schema_version > 0", name="schema_version"),
        sa.CheckConstraint("updated_at >= created_at", name="timestamp_order"),
        sa.UniqueConstraint(
            "identity_provider_issuer",
            "identity_provider_subject",
            name="uq_users_identity_provider",
        ),
    )
    _immutable_trigger(
        "users",
        "user_id",
        "identity_provider_issuer",
        "identity_provider_subject",
        "created_at",
    )

    op.create_table(
        "facilities",
        sa.Column("facility_id", sa.String(36), primary_key=True),
        sa.Column("organization_id", sa.String(36), nullable=False),
        sa.Column("display_name", sa.String(200), nullable=False),
        sa.Column("time_zone", sa.String(255), nullable=False),
        *_record_columns(),
        sa.CheckConstraint(
            "facility_id ~ '^fac_[0-9a-f]{32}$'",
            name="facility_id",
        ),
        sa.CheckConstraint(
            "length(btrim(display_name)) BETWEEN 1 AND 200",
            name="display_name",
        ),
        sa.CheckConstraint(
            "length(btrim(time_zone)) BETWEEN 1 AND 255",
            name="time_zone",
        ),
        sa.CheckConstraint("schema_version > 0", name="schema_version"),
        sa.CheckConstraint("updated_at >= created_at", name="timestamp_order"),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.organization_id"],
            name="fk_facilities_organization_id_organizations",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint(
            "organization_id",
            "facility_id",
            name="uq_facilities_organization_id_facility_id",
        ),
    )
    _immutable_trigger("facilities", "facility_id", "organization_id", "created_at")

    op.create_table(
        "organization_memberships",
        sa.Column("organization_id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), primary_key=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="ACTIVE"),
        *_record_columns(),
        sa.CheckConstraint(
            "status IN ('ACTIVE', 'REVOKED')",
            name="status",
        ),
        sa.CheckConstraint(
            "schema_version > 0",
            name="schema_version",
        ),
        sa.CheckConstraint(
            "updated_at >= created_at",
            name="timestamp_order",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.organization_id"],
            name="fk_organization_memberships_organization_id_organizations",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.user_id"],
            name="fk_organization_memberships_user_id_users",
            ondelete="RESTRICT",
        ),
    )
    _immutable_trigger(
        "organization_memberships",
        "organization_id",
        "user_id",
        "created_at",
    )

    op.create_table(
        "organization_role_assignments",
        sa.Column("organization_id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), primary_key=True),
        sa.Column(
            "role",
            sa.String(32),
            primary_key=True,
            server_default="ORGANIZATION_ADMINISTRATOR",
        ),
        *_record_columns(mutable=False),
        sa.CheckConstraint(
            "role = 'ORGANIZATION_ADMINISTRATOR'",
            name="role",
        ),
        sa.CheckConstraint(
            "schema_version > 0",
            name="schema_version",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "user_id"],
            [
                "organization_memberships.organization_id",
                "organization_memberships.user_id",
            ],
            name="fk_org_roles_membership",
            ondelete="RESTRICT",
        ),
    )
    _immutable_trigger(
        "organization_role_assignments",
        "organization_id",
        "user_id",
        "role",
        "created_at",
    )

    op.create_table(
        "facility_role_assignments",
        sa.Column("organization_id", sa.String(36), primary_key=True),
        sa.Column("facility_id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), primary_key=True),
        sa.Column(
            "role",
            sa.String(32),
            primary_key=True,
            server_default="SITE_ADMINISTRATOR",
        ),
        *_record_columns(mutable=False),
        sa.CheckConstraint(
            "role = 'SITE_ADMINISTRATOR'",
            name="role",
        ),
        sa.CheckConstraint(
            "schema_version > 0",
            name="schema_version",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "facility_id"],
            ["facilities.organization_id", "facilities.facility_id"],
            name="fk_facility_roles_facility",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "user_id"],
            [
                "organization_memberships.organization_id",
                "organization_memberships.user_id",
            ],
            name="fk_facility_roles_membership",
            ondelete="RESTRICT",
        ),
    )
    _immutable_trigger(
        "facility_role_assignments",
        "organization_id",
        "facility_id",
        "user_id",
        "role",
        "created_at",
    )


def downgrade() -> None:
    raise RuntimeError("cloud schema downgrades are prohibited; repair forward")
