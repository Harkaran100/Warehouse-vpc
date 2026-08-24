"""Persist immutable confirmed live-shadow configuration history."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "p2_007_001"
down_revision = "p2_006_001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "live_shadow_configuration_confirmations",
        sa.Column("confirmation_operation_id", sa.String(35), primary_key=True),
        sa.Column("organization_id", sa.String(36), nullable=False),
        sa.Column("facility_id", sa.String(36), nullable=False),
        sa.Column("site_agent_id", sa.String(38), nullable=False),
        sa.Column("agent_installation_id", sa.String(37), nullable=False),
        sa.Column("camera_id", sa.String(36), nullable=False),
        sa.Column("semantic_digest", sa.String(64), nullable=False),
        sa.Column("semantic_document", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("preview_text", sa.String(2000), nullable=False),
        sa.Column("confirmed_by_user_id", sa.String(36), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column("schema_version", sa.SmallInteger(), nullable=False, server_default="1"),
        sa.CheckConstraint("confirmation_operation_id ~ '^op_[0-9a-f]{32}$'", name="operation_id"),
        sa.CheckConstraint("camera_id ~ '^cam_[0-9a-f]{32}$'", name="camera_id"),
        sa.CheckConstraint("semantic_digest ~ '^[0-9a-f]{64}$'", name="semantic_digest"),
        sa.CheckConstraint("length(btrim(preview_text)) BETWEEN 1 AND 2000", name="preview_text"),
        sa.CheckConstraint("confirmed_at >= created_at", name="confirmed_at"),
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
        sa.ForeignKeyConstraint(
            ["camera_id", "organization_id", "facility_id"],
            ["cameras.camera_id", "cameras.organization_id", "cameras.facility_id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(["confirmed_by_user_id"], ["users.user_id"], ondelete="RESTRICT"),
        sa.UniqueConstraint(
            "agent_installation_id",
            "camera_id",
            "semantic_digest",
            name="uq_live_shadow_confirmation_semantic",
        ),
    )
    op.create_table(
        "live_shadow_configuration_bundles",
        sa.Column("configuration_bundle_id", sa.String(36), primary_key=True),
        sa.Column("request_operation_id", sa.String(35), nullable=False),
        sa.Column("request_kind", sa.String(16), nullable=False),
        sa.Column("request_digest", sa.String(64), nullable=False),
        sa.Column("organization_id", sa.String(36), nullable=False),
        sa.Column("facility_id", sa.String(36), nullable=False),
        sa.Column("site_agent_id", sa.String(38), nullable=False),
        sa.Column("agent_installation_id", sa.String(37), nullable=False),
        sa.Column("camera_id", sa.String(36), nullable=False),
        sa.Column("configuration_version", sa.Integer(), nullable=False),
        sa.Column("desired_state", sa.String(16), nullable=False),
        sa.Column("semantic_digest", sa.String(64), nullable=False),
        sa.Column("confirmation_operation_id", sa.String(35), nullable=False),
        sa.Column("content_digest", sa.String(64), nullable=False),
        sa.Column("bundle_digest", sa.String(64), nullable=False),
        sa.Column("bundle_document", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("published_by_user_id", sa.String(36), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column("schema_version", sa.SmallInteger(), nullable=False, server_default="1"),
        sa.CheckConstraint("configuration_bundle_id ~ '^cfg_[0-9a-f]{32}$'", name="bundle_id"),
        sa.CheckConstraint(
            "request_operation_id ~ '^op_[0-9a-f]{32}$'", name="request_operation_id"
        ),
        sa.CheckConstraint("camera_id ~ '^cam_[0-9a-f]{32}$'", name="camera_id"),
        sa.CheckConstraint("request_kind IN ('PUBLISH', 'START', 'PAUSE')", name="request_kind"),
        sa.CheckConstraint("desired_state IN ('SHADOW', 'PAUSED')", name="desired_state"),
        sa.CheckConstraint("configuration_version > 0", name="configuration_version"),
        sa.CheckConstraint("request_digest ~ '^[0-9a-f]{64}$'", name="request_digest"),
        sa.CheckConstraint("semantic_digest ~ '^[0-9a-f]{64}$'", name="semantic_digest"),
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
        sa.ForeignKeyConstraint(
            ["camera_id", "organization_id", "facility_id"],
            ["cameras.camera_id", "cameras.organization_id", "cameras.facility_id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["confirmation_operation_id"],
            ["live_shadow_configuration_confirmations.confirmation_operation_id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(["published_by_user_id"], ["users.user_id"], ondelete="RESTRICT"),
        sa.UniqueConstraint(
            "agent_installation_id",
            "configuration_version",
            name="uq_live_shadow_bundle_installation_version",
        ),
        sa.UniqueConstraint(
            "agent_installation_id",
            "request_operation_id",
            name="uq_live_shadow_bundle_installation_operation",
        ),
        sa.UniqueConstraint(
            "configuration_bundle_id",
            "organization_id",
            "facility_id",
            "site_agent_id",
            "agent_installation_id",
            name="uq_live_shadow_bundle_scope",
        ),
    )
    op.create_table(
        "live_shadow_configuration_current_selections",
        sa.Column("agent_installation_id", sa.String(37), primary_key=True),
        sa.Column("organization_id", sa.String(36), nullable=False),
        sa.Column("facility_id", sa.String(36), nullable=False),
        sa.Column("site_agent_id", sa.String(38), nullable=False),
        sa.Column("selected_configuration_bundle_id", sa.String(36), nullable=False),
        sa.Column("previous_configuration_bundle_id", sa.String(36), nullable=True),
        sa.Column("selected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("selection_reason", sa.String(16), nullable=False),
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
        sa.CheckConstraint("agent_installation_id ~ '^inst_[0-9a-f]{32}$'", name="installation_id"),
        sa.CheckConstraint(
            "selected_configuration_bundle_id ~ '^cfg_[0-9a-f]{32}$'", name="selected_id"
        ),
        sa.CheckConstraint(
            "previous_configuration_bundle_id IS NULL OR previous_configuration_bundle_id ~ '^cfg_[0-9a-f]{32}$'",
            name="previous_id",
        ),
        sa.CheckConstraint("selection_reason IN ('PUBLISH', 'START', 'PAUSE')", name="reason"),
        sa.CheckConstraint(
            "previous_configuration_bundle_id IS NULL OR previous_configuration_bundle_id <> selected_configuration_bundle_id",
            name="changes",
        ),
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
        sa.ForeignKeyConstraint(
            [
                "selected_configuration_bundle_id",
                "organization_id",
                "facility_id",
                "site_agent_id",
                "agent_installation_id",
            ],
            [
                "live_shadow_configuration_bundles.configuration_bundle_id",
                "live_shadow_configuration_bundles.organization_id",
                "live_shadow_configuration_bundles.facility_id",
                "live_shadow_configuration_bundles.site_agent_id",
                "live_shadow_configuration_bundles.agent_installation_id",
            ],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            [
                "previous_configuration_bundle_id",
                "organization_id",
                "facility_id",
                "site_agent_id",
                "agent_installation_id",
            ],
            [
                "live_shadow_configuration_bundles.configuration_bundle_id",
                "live_shadow_configuration_bundles.organization_id",
                "live_shadow_configuration_bundles.facility_id",
                "live_shadow_configuration_bundles.site_agent_id",
                "live_shadow_configuration_bundles.agent_installation_id",
            ],
            ondelete="RESTRICT",
        ),
    )


def downgrade() -> None:
    raise RuntimeError("cloud schema downgrades are prohibited; repair forward")
