"""Add immutable published configuration bundles for P1-023."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "p1_023_001"
down_revision = "p1_022_001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "configuration_bundles",
        sa.Column("configuration_bundle_id", sa.String(36), primary_key=True),
        sa.Column("organization_id", sa.String(36), nullable=False),
        sa.Column("facility_id", sa.String(36), nullable=False),
        sa.Column("site_agent_id", sa.String(38), nullable=False),
        sa.Column("agent_installation_id", sa.String(37), nullable=False),
        sa.Column("configuration_version", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(16), nullable=False, server_default="PUBLISHED"),
        sa.Column("content_digest", sa.String(64), nullable=False),
        sa.Column("bundle_digest", sa.String(64), nullable=False),
        sa.Column("bundle_document", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("published_by_user_id", sa.String(36), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("schema_version", sa.SmallInteger(), nullable=False, server_default="1"),
        sa.CheckConstraint("configuration_bundle_id ~ '^cfg_[0-9a-f]{32}$'", name="configuration_bundle_id"),
        sa.CheckConstraint("configuration_version > 0", name="configuration_version"),
        sa.CheckConstraint("state = 'PUBLISHED'", name="published_state"),
        sa.CheckConstraint("content_digest ~ '^[0-9a-f]{64}$'", name="content_digest"),
        sa.CheckConstraint("bundle_digest ~ '^[0-9a-f]{64}$'", name="bundle_digest"),
        sa.CheckConstraint("published_at >= created_at", name="published_after_creation"),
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
        sa.ForeignKeyConstraint(["published_by_user_id"], ["users.user_id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("agent_installation_id", "configuration_version", name="uq_configuration_bundles_installation_version"),
        sa.UniqueConstraint("agent_installation_id", "content_digest", name="uq_configuration_bundles_installation_content"),
    )
    op.execute(
        "CREATE TRIGGER trg_configuration_bundles_append_only "
        "BEFORE UPDATE OR DELETE ON configuration_bundles "
        "FOR EACH ROW EXECUTE FUNCTION warehouse_vpc_reject_row_change()"
    )


def downgrade() -> None:
    raise RuntimeError("cloud schema downgrades are prohibited; repair forward")
