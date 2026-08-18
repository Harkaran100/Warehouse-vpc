"""Add configuration selection and durable acknowledgement projections."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "p1_025_001"
down_revision = "p1_023_001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_unique_constraint(
        "uq_configuration_bundles_scope",
        "configuration_bundles",
        [
            "configuration_bundle_id",
            "organization_id",
            "facility_id",
            "site_agent_id",
            "agent_installation_id",
        ],
    )
    op.create_table(
        "configuration_current_selections",
        sa.Column("agent_installation_id", sa.String(37), primary_key=True),
        sa.Column("organization_id", sa.String(36), nullable=False),
        sa.Column("facility_id", sa.String(36), nullable=False),
        sa.Column("site_agent_id", sa.String(38), nullable=False),
        sa.Column("selected_configuration_bundle_id", sa.String(36), nullable=False),
        sa.Column("previous_configuration_bundle_id", sa.String(36), nullable=True),
        sa.Column("selected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("selection_reason", sa.String(16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("schema_version", sa.SmallInteger(), nullable=False, server_default="1"),
        sa.CheckConstraint("agent_installation_id ~ '^inst_[0-9a-f]{32}$'", name="agent_installation_id"),
        sa.CheckConstraint("organization_id ~ '^org_[0-9a-f]{32}$'", name="organization_id"),
        sa.CheckConstraint("facility_id ~ '^fac_[0-9a-f]{32}$'", name="facility_id"),
        sa.CheckConstraint("site_agent_id ~ '^agent_[0-9a-f]{32}$'", name="site_agent_id"),
        sa.CheckConstraint("selected_configuration_bundle_id ~ '^cfg_[0-9a-f]{32}$'", name="selected_bundle_id"),
        sa.CheckConstraint("previous_configuration_bundle_id IS NULL OR previous_configuration_bundle_id ~ '^cfg_[0-9a-f]{32}$'", name="previous_bundle_id"),
        sa.CheckConstraint("selection_reason IN ('PUBLISH', 'ROLLBACK', 'MIGRATED')", name="selection_reason"),
        sa.CheckConstraint("previous_configuration_bundle_id IS NULL OR previous_configuration_bundle_id <> selected_configuration_bundle_id", name="selection_changes_bundle"),
        sa.ForeignKeyConstraint(
            ["agent_installation_id", "organization_id", "facility_id", "site_agent_id"],
            ["agent_installations.agent_installation_id", "agent_installations.organization_id", "agent_installations.facility_id", "agent_installations.site_agent_id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["selected_configuration_bundle_id", "organization_id", "facility_id", "site_agent_id", "agent_installation_id"],
            ["configuration_bundles.configuration_bundle_id", "configuration_bundles.organization_id", "configuration_bundles.facility_id", "configuration_bundles.site_agent_id", "configuration_bundles.agent_installation_id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["previous_configuration_bundle_id", "organization_id", "facility_id", "site_agent_id", "agent_installation_id"],
            ["configuration_bundles.configuration_bundle_id", "configuration_bundles.organization_id", "configuration_bundles.facility_id", "configuration_bundles.site_agent_id", "configuration_bundles.agent_installation_id"],
            ondelete="RESTRICT",
        ),
    )
    op.create_table(
        "configuration_acknowledgements",
        sa.Column("outbox_item_id", sa.String(39), primary_key=True),
        sa.Column("organization_id", sa.String(36), nullable=False),
        sa.Column("facility_id", sa.String(36), nullable=False),
        sa.Column("site_agent_id", sa.String(38), nullable=False),
        sa.Column("agent_installation_id", sa.String(37), nullable=False),
        sa.Column("configuration_bundle_id", sa.String(36), nullable=False),
        sa.Column("content_digest", sa.String(64), nullable=False),
        sa.Column("result", sa.String(16), nullable=False),
        sa.Column("active_configuration_bundle_id", sa.String(36), nullable=True),
        sa.Column("active_content_digest", sa.String(64), nullable=True),
        sa.Column("prior_configuration_bundle_id", sa.String(36), nullable=True),
        sa.Column("prior_content_digest", sa.String(64), nullable=True),
        sa.Column("error_code", sa.String(32), nullable=True),
        sa.Column("applied_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("payload_digest", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("schema_version", sa.SmallInteger(), nullable=False, server_default="1"),
        sa.CheckConstraint("outbox_item_id ~ '^outbox_[0-9a-f]{32}$'", name="outbox_item_id"),
        sa.CheckConstraint("configuration_bundle_id ~ '^cfg_[0-9a-f]{32}$'", name="configuration_bundle_id"),
        sa.CheckConstraint("active_configuration_bundle_id IS NULL OR active_configuration_bundle_id ~ '^cfg_[0-9a-f]{32}$'", name="active_bundle_id"),
        sa.CheckConstraint("prior_configuration_bundle_id IS NULL OR prior_configuration_bundle_id ~ '^cfg_[0-9a-f]{32}$'", name="prior_configuration_bundle_id"),
        sa.CheckConstraint("content_digest ~ '^[0-9a-f]{64}$'", name="content_digest"),
        sa.CheckConstraint("active_content_digest IS NULL OR active_content_digest ~ '^[0-9a-f]{64}$'", name="active_content_digest"),
        sa.CheckConstraint("prior_content_digest IS NULL OR prior_content_digest ~ '^[0-9a-f]{64}$'", name="prior_content_digest"),
        sa.CheckConstraint("payload_digest ~ '^[0-9a-f]{64}$'", name="payload_digest"),
        sa.CheckConstraint("result IN ('APPLIED', 'REJECTED')", name="result"),
        sa.CheckConstraint("((result = 'APPLIED' AND error_code IS NULL AND active_configuration_bundle_id = configuration_bundle_id AND active_content_digest = content_digest) OR (result = 'REJECTED' AND error_code IS NOT NULL))", name="acknowledgement_result_fields"),
        sa.CheckConstraint("applied_at <= received_at", name="ack_time_order"),
        sa.ForeignKeyConstraint(
            ["agent_installation_id", "organization_id", "facility_id", "site_agent_id"],
            ["agent_installations.agent_installation_id", "agent_installations.organization_id", "agent_installations.facility_id", "agent_installations.site_agent_id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["configuration_bundle_id", "organization_id", "facility_id", "site_agent_id", "agent_installation_id"],
            ["configuration_bundles.configuration_bundle_id", "configuration_bundles.organization_id", "configuration_bundles.facility_id", "configuration_bundles.site_agent_id", "configuration_bundles.agent_installation_id"],
            ondelete="RESTRICT",
        ),
    )
    op.execute(
        "INSERT INTO configuration_current_selections("
        "agent_installation_id, organization_id, facility_id, site_agent_id, "
        "selected_configuration_bundle_id, previous_configuration_bundle_id, selected_at, selection_reason) "
        "SELECT DISTINCT ON (agent_installation_id) agent_installation_id, organization_id, facility_id, site_agent_id, "
        "configuration_bundle_id, NULL, published_at, 'MIGRATED' "
        "FROM configuration_bundles ORDER BY agent_installation_id, configuration_version DESC"
    )
    op.execute(
        "CREATE TRIGGER trg_configuration_acknowledgements_append_only "
        "BEFORE UPDATE OR DELETE ON configuration_acknowledgements "
        "FOR EACH ROW EXECUTE FUNCTION warehouse_vpc_reject_row_change()"
    )
    op.create_index(
        "ix_configuration_acknowledgements_installation_received_at",
        "configuration_acknowledgements",
        ["agent_installation_id", "received_at"],
    )


def downgrade() -> None:
    raise RuntimeError("cloud schema downgrades are prohibited; repair forward")
