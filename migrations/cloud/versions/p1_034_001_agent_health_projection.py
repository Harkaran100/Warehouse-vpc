"""Store P1-034 current agent health and meaningful transition history."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "p1_034_001"
down_revision = "p1_031_001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "agent_health_current",
        sa.Column("agent_installation_id", sa.String(37), primary_key=True),
        sa.Column("organization_id", sa.String(36), nullable=False),
        sa.Column("facility_id", sa.String(36), nullable=False),
        sa.Column("site_agent_id", sa.String(38), nullable=False),
        sa.Column("last_observation_id", sa.String(36), nullable=False),
        sa.Column("last_observation_sequence", sa.BigInteger(), nullable=False),
        sa.Column("last_payload_digest", sa.String(64), nullable=False),
        sa.Column("last_observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reported_snapshot", postgresql.JSONB(), nullable=False),
        sa.Column("configuration_status", sa.String(16), nullable=False),
        sa.Column("health_state", sa.String(16), nullable=False),
        sa.Column("shadow_version", sa.BigInteger(), nullable=True),
        sa.Column("shadow_synced_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.CheckConstraint(
            "agent_installation_id ~ '^inst_[0-9a-f]{32}$'", name="agent_installation_id"
        ),
        sa.CheckConstraint(
            "last_observation_id ~ '^msg_[0-9a-f]{32}$'", name="last_observation_id"
        ),
        sa.CheckConstraint("last_observation_sequence > 0", name="last_observation_sequence"),
        sa.CheckConstraint("last_payload_digest ~ '^[0-9a-f]{64}$'", name="last_payload_digest"),
        sa.CheckConstraint(
            "configuration_status IN ('NONE', 'APPLIED', 'REJECTED', 'UNAVAILABLE')",
            name="configuration_status",
        ),
        sa.CheckConstraint(
            "health_state IN ('HEALTHY', 'DEGRADED', 'STALE', 'OFFLINE', 'UNPAIRED', 'REVOKED')",
            name="health_state",
        ),
        sa.CheckConstraint("shadow_version IS NULL OR shadow_version > 0", name="shadow_version"),
        sa.CheckConstraint(
            "shadow_synced_at IS NULL OR shadow_synced_at >= last_received_at",
            name="shadow_sync_after_received",
        ),
        sa.CheckConstraint("schema_version > 0", name="schema_version"),
        sa.CheckConstraint("updated_at >= created_at", name="timestamp_order"),
        sa.ForeignKeyConstraint(
            ["agent_installation_id", "organization_id", "facility_id", "site_agent_id"],
            [
                "agent_installations.agent_installation_id",
                "agent_installations.organization_id",
                "agent_installations.facility_id",
                "agent_installations.site_agent_id",
            ],
            ondelete="RESTRICT",
        ),
    )
    op.create_table(
        "agent_health_transitions",
        sa.Column("transition_id", sa.String(35), primary_key=True),
        sa.Column("organization_id", sa.String(36), nullable=False),
        sa.Column("facility_id", sa.String(36), nullable=False),
        sa.Column("site_agent_id", sa.String(38), nullable=False),
        sa.Column("agent_installation_id", sa.String(37), nullable=False),
        sa.Column("transition_kind", sa.String(32), nullable=False),
        sa.Column("previous_state", sa.String(16), nullable=True),
        sa.Column("current_state", sa.String(16), nullable=True),
        sa.Column("observation_id", sa.String(36), nullable=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column("schema_version", sa.SmallInteger(), nullable=False, server_default="1"),
        sa.CheckConstraint("transition_id ~ '^op_[0-9a-f]{32}$'", name="transition_id"),
        sa.CheckConstraint(
            "transition_kind IN ('STATE', 'CONFIGURATION_REJECTED', 'CONFIGURATION_RECOVERED')",
            name="transition_kind",
        ),
        sa.CheckConstraint(
            "previous_state IS NULL OR previous_state IN ('HEALTHY', 'DEGRADED', 'STALE', 'OFFLINE', 'UNPAIRED', 'REVOKED')",
            name="previous_state",
        ),
        sa.CheckConstraint(
            "current_state IS NULL OR current_state IN ('HEALTHY', 'DEGRADED', 'STALE', 'OFFLINE', 'UNPAIRED', 'REVOKED')",
            name="current_state",
        ),
        sa.CheckConstraint(
            "observation_id IS NULL OR observation_id ~ '^msg_[0-9a-f]{32}$'", name="observation_id"
        ),
        sa.CheckConstraint(
            "((transition_kind = 'STATE' AND current_state IS NOT NULL) OR (transition_kind IN ('CONFIGURATION_REJECTED', 'CONFIGURATION_RECOVERED') AND current_state IS NULL))",
            name="transition_shape",
        ),
        sa.CheckConstraint("schema_version > 0", name="schema_version"),
        sa.ForeignKeyConstraint(
            ["agent_installation_id", "organization_id", "facility_id", "site_agent_id"],
            [
                "agent_installations.agent_installation_id",
                "agent_installations.organization_id",
                "agent_installations.facility_id",
                "agent_installations.site_agent_id",
            ],
            ondelete="RESTRICT",
        ),
    )
    op.execute(
        "CREATE TRIGGER trg_agent_health_transitions_append_only "
        "BEFORE UPDATE OR DELETE ON agent_health_transitions "
        "FOR EACH ROW EXECUTE FUNCTION warehouse_vpc_reject_row_change()"
    )
    op.execute(
        """CREATE TRIGGER trg_agent_health_current_immutable
        BEFORE UPDATE ON agent_health_current
        FOR EACH ROW EXECUTE FUNCTION warehouse_vpc_reject_immutable_columns(
            'agent_installation_id', 'organization_id', 'facility_id',
            'site_agent_id', 'created_at', 'schema_version'
        )"""
    )
    op.create_index(
        "ix_agent_health_transitions_installation_occurred_at",
        "agent_health_transitions",
        ["agent_installation_id", "occurred_at"],
    )


def downgrade() -> None:
    raise RuntimeError("cloud schema downgrades are prohibited; repair forward")
