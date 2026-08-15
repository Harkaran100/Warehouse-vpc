"""Create append-only audit and tenant-scoped idempotency primitives.

Revision ID: p1_007_003
Revises: p1_007_002
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "p1_007_003"
down_revision = "p1_007_002"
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
        """CREATE FUNCTION warehouse_vpc_reject_row_change()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            RAISE EXCEPTION 'append-only table % cannot be changed', TG_TABLE_NAME
                USING ERRCODE = 'integrity_constraint_violation';
        END;
        $$"""
    )

    op.create_table(
        "audit_records",
        sa.Column("operation_id", sa.String(35), primary_key=True),
        sa.Column("organization_id", sa.String(36), nullable=False),
        sa.Column("facility_id", sa.String(36), nullable=True),
        sa.Column("actor_user_id", sa.String(36), nullable=False),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("resource_type", sa.String(64), nullable=False),
        sa.Column("resource_id", sa.String(70), nullable=False),
        sa.Column("result", sa.String(24), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        *_record_columns(),
        sa.CheckConstraint(
            "operation_id ~ '^op_[0-9a-f]{32}$'",
            name="operation_id",
        ),
        sa.CheckConstraint(
            "action ~ '^[a-z][a-z0-9]*([._-][a-z0-9]+)*$'",
            name="action",
        ),
        sa.CheckConstraint(
            "resource_type ~ '^[a-z][a-z0-9]*([._-][a-z0-9]+)*$'",
            name="resource_type",
        ),
        sa.CheckConstraint(
            "resource_id ~ '^((org|fac|usr|cam|cred|cfg|run|stream|occ|evt|evd|msg|corr)_"
            "[0-9a-f]{32}|(agent|inst|outbox|op|nintent|nattempt|naction|dest)_[0-9a-f]{32}|"
            "asset_[0-9a-f]{64})$'",
            name="resource_id",
        ),
        sa.CheckConstraint(
            "result IN ('SUCCEEDED', 'DENIED', 'FAILED')",
            name="result",
        ),
        sa.CheckConstraint("schema_version > 0", name="schema_version"),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.organization_id"],
            name="fk_audit_records_organization_id_organizations",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["actor_user_id"],
            ["users.user_id"],
            name="fk_audit_records_actor_user_id_users",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "facility_id"],
            ["facilities.organization_id", "facilities.facility_id"],
            name="fk_audit_records_organization_id_facility_id_facilities",
            ondelete="RESTRICT",
        ),
    )
    op.execute(
        """CREATE TRIGGER trg_audit_records_append_only
        BEFORE UPDATE OR DELETE ON audit_records
        FOR EACH ROW EXECUTE FUNCTION warehouse_vpc_reject_row_change()"""
    )
    op.create_index(
        "ix_audit_records_organization_id_occurred_at",
        "audit_records",
        ["organization_id", "occurred_at"],
    )

    op.create_table(
        "idempotency_receipts",
        sa.Column("outbox_item_id", sa.String(39), primary_key=True),
        sa.Column("scope_kind", sa.String(24), nullable=False),
        sa.Column("organization_id", sa.String(36), nullable=False),
        sa.Column("facility_id", sa.String(36), nullable=False),
        sa.Column("site_agent_id", sa.String(38), nullable=True),
        sa.Column("agent_installation_id", sa.String(37), nullable=True),
        sa.Column("camera_id", sa.String(36), nullable=True),
        sa.Column("operation_kind", sa.String(64), nullable=False),
        sa.Column("operation_schema_version", sa.Integer(), nullable=False),
        sa.Column("payload_digest", sa.String(64), nullable=False),
        *_record_columns(),
        sa.CheckConstraint(
            "outbox_item_id ~ '^outbox_[0-9a-f]{32}$'",
            name="outbox_item_id",
        ),
        sa.CheckConstraint(
            "scope_kind IN ('facility', 'agent_installation', 'camera')",
            name="scope_kind",
        ),
        sa.CheckConstraint(
            "((scope_kind = 'facility' AND site_agent_id IS NULL "
            "AND agent_installation_id IS NULL AND camera_id IS NULL) OR "
            "(scope_kind = 'agent_installation' AND site_agent_id IS NOT NULL "
            "AND agent_installation_id IS NOT NULL AND camera_id IS NULL) OR "
            "(scope_kind = 'camera' AND site_agent_id IS NOT NULL "
            "AND agent_installation_id IS NOT NULL AND camera_id IS NOT NULL))",
            name="complete_scope",
        ),
        sa.CheckConstraint(
            "operation_kind ~ '^[a-z][a-z0-9]*([._-][a-z0-9]+)*$'",
            name="operation_kind",
        ),
        sa.CheckConstraint(
            "operation_schema_version > 0",
            name="operation_schema_version",
        ),
        sa.CheckConstraint(
            "payload_digest ~ '^[0-9a-f]{64}$'",
            name="payload_digest",
        ),
        sa.CheckConstraint(
            "schema_version > 0",
            name="schema_version",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "facility_id"],
            ["facilities.organization_id", "facilities.facility_id"],
            name="fk_idempotency_receipts_facility_scope",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["site_agent_id", "organization_id", "facility_id"],
            [
                "site_agents.site_agent_id",
                "site_agents.organization_id",
                "site_agents.facility_id",
            ],
            name="fk_idempotency_receipts_site_agent_scope",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["agent_installation_id", "organization_id", "facility_id", "site_agent_id"],
            [
                "agent_installations.agent_installation_id",
                "agent_installations.organization_id",
                "agent_installations.facility_id",
                "agent_installations.site_agent_id",
            ],
            name="fk_idempotency_receipts_installation_scope",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["camera_id", "organization_id", "facility_id"],
            ["cameras.camera_id", "cameras.organization_id", "cameras.facility_id"],
            name="fk_idempotency_receipts_camera_scope",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint(
            "organization_id",
            "facility_id",
            "outbox_item_id",
            name="uq_idempotency_receipts_tenant_key",
        ),
    )
    _immutable_trigger(
        "idempotency_receipts",
        "outbox_item_id",
        "scope_kind",
        "organization_id",
        "facility_id",
        "site_agent_id",
        "agent_installation_id",
        "camera_id",
        "operation_kind",
        "operation_schema_version",
        "payload_digest",
        "created_at",
    )
    op.create_index(
        "ix_idempotency_receipts_organization_id_created_at",
        "idempotency_receipts",
        ["organization_id", "created_at"],
    )


def downgrade() -> None:
    raise RuntimeError("cloud schema downgrades are prohibited; repair forward")
