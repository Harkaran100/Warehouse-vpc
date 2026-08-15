"""Create site-agent, installation, and camera ownership foundations.

Revision ID: p1_007_002
Revises: p1_007_001
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "p1_007_002"
down_revision = "p1_007_001"
branch_labels = None
depends_on = None


def _record_columns() -> list[sa.Column[object]]:
    return [
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column("schema_version", sa.SmallInteger(), nullable=False, server_default="1"),
    ]


def _immutable_trigger(table: str, *columns: str) -> None:
    arguments = ", ".join(f"'{column}'" for column in columns)
    op.execute(
        f"""CREATE TRIGGER trg_{table}_immutable
        BEFORE UPDATE ON {table}
        FOR EACH ROW EXECUTE FUNCTION warehouse_vpc_reject_immutable_columns({arguments})"""
    )


def upgrade() -> None:
    op.execute(
        """CREATE FUNCTION warehouse_vpc_enforce_installation_binding()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF OLD.organization_id IS NOT NULL AND (
                NEW.organization_id IS DISTINCT FROM OLD.organization_id
                OR NEW.facility_id IS DISTINCT FROM OLD.facility_id
                OR NEW.site_agent_id IS DISTINCT FROM OLD.site_agent_id
            ) THEN
                RAISE EXCEPTION 'bound installation scope cannot change'
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            RETURN NEW;
        END;
        $$"""
    )

    op.create_table(
        "site_agents",
        sa.Column("site_agent_id", sa.String(38), primary_key=True),
        sa.Column("organization_id", sa.String(36), nullable=False),
        sa.Column("facility_id", sa.String(36), nullable=False),
        sa.Column("display_name", sa.String(200), nullable=False),
        *_record_columns(),
        sa.CheckConstraint(
            "site_agent_id ~ '^agent_[0-9a-f]{32}$'",
            name="site_agent_id",
        ),
        sa.CheckConstraint(
            "length(btrim(display_name)) BETWEEN 1 AND 200",
            name="display_name",
        ),
        sa.CheckConstraint("schema_version > 0", name="schema_version"),
        sa.CheckConstraint("updated_at >= created_at", name="timestamp_order"),
        sa.ForeignKeyConstraint(
            ["organization_id", "facility_id"],
            ["facilities.organization_id", "facilities.facility_id"],
            name="fk_site_agents_organization_id_facility_id_facilities",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint(
            "site_agent_id",
            "organization_id",
            "facility_id",
            name="uq_site_agents_site_agent_id_organization_id_facility_id",
        ),
    )
    _immutable_trigger(
        "site_agents",
        "site_agent_id",
        "organization_id",
        "facility_id",
        "created_at",
    )

    op.create_table(
        "agent_installations",
        sa.Column("agent_installation_id", sa.String(37), primary_key=True),
        sa.Column("organization_id", sa.String(36), nullable=True),
        sa.Column("facility_id", sa.String(36), nullable=True),
        sa.Column("site_agent_id", sa.String(38), nullable=True),
        sa.Column("pairing_state", sa.String(24), nullable=False, server_default="UNPAIRED"),
        *_record_columns(),
        sa.CheckConstraint(
            "agent_installation_id ~ '^inst_[0-9a-f]{32}$'",
            name="agent_installation_id",
        ),
        sa.CheckConstraint(
            "pairing_state IN ('UNPAIRED', 'PAIRING_PENDING', 'PAIRED', "
            "'EXPIRED', 'REVOKED', 'ROTATION_REQUIRED')",
            name="pairing_state",
        ),
        sa.CheckConstraint(
            "((pairing_state IN ('UNPAIRED', 'PAIRING_PENDING') "
            "AND organization_id IS NULL AND facility_id IS NULL AND site_agent_id IS NULL) "
            "OR (pairing_state IN ('PAIRED', 'EXPIRED', 'REVOKED', 'ROTATION_REQUIRED') "
            "AND organization_id IS NOT NULL AND facility_id IS NOT NULL "
            "AND site_agent_id IS NOT NULL))",
            name="scope_matches_pairing_state",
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
            ["site_agent_id", "organization_id", "facility_id"],
            [
                "site_agents.site_agent_id",
                "site_agents.organization_id",
                "site_agents.facility_id",
            ],
            name="fk_agent_installations_scope_site_agents",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint(
            "agent_installation_id",
            "organization_id",
            "facility_id",
            "site_agent_id",
            name="uq_agent_installations_complete_scope",
        ),
    )
    _immutable_trigger("agent_installations", "agent_installation_id", "created_at")
    op.execute(
        """CREATE TRIGGER trg_agent_installations_binding
        BEFORE UPDATE ON agent_installations
        FOR EACH ROW EXECUTE FUNCTION warehouse_vpc_enforce_installation_binding()"""
    )

    op.create_table(
        "cameras",
        sa.Column("camera_id", sa.String(36), primary_key=True),
        sa.Column("organization_id", sa.String(36), nullable=False),
        sa.Column("facility_id", sa.String(36), nullable=False),
        sa.Column("display_name", sa.String(200), nullable=False),
        sa.Column("time_zone", sa.String(255), nullable=False),
        sa.Column("frame_width", sa.Integer(), nullable=True),
        sa.Column("frame_height", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="REGISTERED"),
        *_record_columns(),
        sa.CheckConstraint(
            "camera_id ~ '^cam_[0-9a-f]{32}$'",
            name="camera_id",
        ),
        sa.CheckConstraint(
            "length(btrim(display_name)) BETWEEN 1 AND 200",
            name="display_name",
        ),
        sa.CheckConstraint(
            "length(btrim(time_zone)) BETWEEN 1 AND 255",
            name="time_zone",
        ),
        sa.CheckConstraint(
            "((frame_width IS NULL AND frame_height IS NULL) OR "
            "(frame_width IS NOT NULL AND frame_height IS NOT NULL "
            "AND frame_width BETWEEN 1 AND 16384 AND frame_height BETWEEN 1 AND 16384))",
            name="frame_dimensions",
        ),
        sa.CheckConstraint(
            "status IN ('REGISTERED', 'PAUSED', 'RETIRED')",
            name="status",
        ),
        sa.CheckConstraint("schema_version > 0", name="schema_version"),
        sa.CheckConstraint("updated_at >= created_at", name="timestamp_order"),
        sa.ForeignKeyConstraint(
            ["organization_id", "facility_id"],
            ["facilities.organization_id", "facilities.facility_id"],
            name="fk_cameras_organization_id_facility_id_facilities",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint(
            "camera_id",
            "organization_id",
            "facility_id",
            name="uq_cameras_camera_id_organization_id_facility_id",
        ),
    )
    _immutable_trigger("cameras", "camera_id", "organization_id", "facility_id", "created_at")


def downgrade() -> None:
    raise RuntimeError("cloud schema downgrades are prohibited; repair forward")
