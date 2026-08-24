"""Persist bounded camera-operation and coverage-gap projections."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "p2_008_001"
down_revision = "p2_007_001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "camera_operation_current",
        sa.Column("camera_id", sa.String(36), primary_key=True),
        sa.Column("organization_id", sa.String(36), nullable=False),
        sa.Column("facility_id", sa.String(36), nullable=False),
        sa.Column("site_agent_id", sa.String(38), nullable=False),
        sa.Column("agent_installation_id", sa.String(37), nullable=False),
        sa.Column("configuration_bundle_id", sa.String(36), nullable=False),
        sa.Column("configuration_content_digest", sa.String(64), nullable=False),
        sa.Column("location_profile_id", sa.String(128), nullable=False),
        sa.Column("location_profile_version", sa.Integer(), nullable=False),
        sa.Column("location_profile_content_digest", sa.String(64), nullable=False),
        sa.Column("requested_state", sa.String(16), nullable=False),
        sa.Column("acknowledged_state", sa.String(16), nullable=True),
        sa.Column("observed_state", sa.String(40), nullable=False),
        sa.Column("stream_session_id", sa.String(39), nullable=True),
        sa.Column("error_code", sa.String(64), nullable=True),
        sa.Column("last_report_operation_id", sa.String(35), nullable=False),
        sa.Column("last_report_digest", sa.String(64), nullable=False),
        sa.Column("last_material_digest", sa.String(64), nullable=False),
        sa.Column("last_observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_transition_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("schema_version", sa.SmallInteger(), nullable=False, server_default="1"),
        sa.CheckConstraint("camera_id ~ '^cam_[0-9a-f]{32}$'", name="camera_id"),
        sa.CheckConstraint("agent_installation_id ~ '^inst_[0-9a-f]{32}$'", name="installation_id"),
        sa.CheckConstraint("configuration_bundle_id ~ '^cfg_[0-9a-f]{32}$'", name="bundle_id"),
        sa.CheckConstraint("last_report_operation_id ~ '^op_[0-9a-f]{32}$'", name="report_id"),
        sa.CheckConstraint("configuration_content_digest ~ '^[0-9a-f]{64}$'", name="config_digest"),
        sa.CheckConstraint("location_profile_content_digest ~ '^[0-9a-f]{64}$'", name="profile_digest"),
        sa.CheckConstraint("last_report_digest ~ '^[0-9a-f]{64}$'", name="report_digest"),
        sa.CheckConstraint("last_material_digest ~ '^[0-9a-f]{64}$'", name="material_digest"),
        sa.CheckConstraint("requested_state IN ('SHADOW', 'PAUSED')", name="requested"),
        sa.CheckConstraint("acknowledged_state IS NULL OR acknowledged_state IN ('SHADOW', 'PAUSED')", name="acknowledged"),
        sa.CheckConstraint(
            "observed_state IN ('READY', 'TESTING', 'SETUP_READY', 'SHADOW_STARTING', "
            "'MONITORING', 'PAUSED', 'BLOCKED_CONFIGURATION', 'AGENT_OFFLINE', "
            "'SOURCE_AUTHENTICATION_FAILED', 'SOURCE_DECODE_FAILED', 'SOURCE_UNAVAILABLE')",
            name="observed",
        ),
        sa.CheckConstraint("stream_session_id IS NULL OR stream_session_id ~ '^stream_[0-9a-f]{32}$'", name="stream_id"),
        sa.CheckConstraint("error_code IS NULL OR length(btrim(error_code)) BETWEEN 1 AND 64", name="error_code"),
        sa.CheckConstraint("last_received_at >= last_observed_at", name="received_after_observed"),
        sa.ForeignKeyConstraint(
            ["agent_installation_id", "organization_id", "facility_id", "site_agent_id"],
            ["agent_installations.agent_installation_id", "agent_installations.organization_id", "agent_installations.facility_id", "agent_installations.site_agent_id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["camera_id", "organization_id", "facility_id"],
            ["cameras.camera_id", "cameras.organization_id", "cameras.facility_id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["configuration_bundle_id", "organization_id", "facility_id", "site_agent_id", "agent_installation_id"],
            ["live_shadow_configuration_bundles.configuration_bundle_id", "live_shadow_configuration_bundles.organization_id", "live_shadow_configuration_bundles.facility_id", "live_shadow_configuration_bundles.site_agent_id", "live_shadow_configuration_bundles.agent_installation_id"],
            ondelete="RESTRICT",
        ),
    )
    op.create_table(
        "camera_operation_transitions",
        sa.Column("transition_id", sa.String(35), primary_key=True),
        sa.Column("organization_id", sa.String(36), nullable=False),
        sa.Column("facility_id", sa.String(36), nullable=False),
        sa.Column("site_agent_id", sa.String(38), nullable=False),
        sa.Column("agent_installation_id", sa.String(37), nullable=False),
        sa.Column("camera_id", sa.String(36), nullable=False),
        sa.Column("report_operation_id", sa.String(35), nullable=False),
        sa.Column("previous_observed_state", sa.String(40), nullable=True),
        sa.Column("observed_state", sa.String(40), nullable=False),
        sa.Column("error_code", sa.String(64), nullable=True),
        sa.Column("stream_session_id", sa.String(39), nullable=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("schema_version", sa.SmallInteger(), nullable=False, server_default="1"),
        sa.CheckConstraint("transition_id ~ '^op_[0-9a-f]{32}$'", name="transition_id"),
        sa.CheckConstraint("report_operation_id ~ '^op_[0-9a-f]{32}$'", name="report_id"),
        sa.CheckConstraint("camera_id ~ '^cam_[0-9a-f]{32}$'", name="camera_id"),
        sa.CheckConstraint(
            "observed_state IN ('READY', 'TESTING', 'SETUP_READY', 'SHADOW_STARTING', "
            "'MONITORING', 'PAUSED', 'BLOCKED_CONFIGURATION', 'AGENT_OFFLINE', "
            "'SOURCE_AUTHENTICATION_FAILED', 'SOURCE_DECODE_FAILED', 'SOURCE_UNAVAILABLE')",
            name="observed",
        ),
        sa.CheckConstraint(
            "previous_observed_state IS NULL OR previous_observed_state IN "
            "('READY', 'TESTING', 'SETUP_READY', 'SHADOW_STARTING', 'MONITORING', "
            "'PAUSED', 'BLOCKED_CONFIGURATION', 'AGENT_OFFLINE', "
            "'SOURCE_AUTHENTICATION_FAILED', 'SOURCE_DECODE_FAILED', 'SOURCE_UNAVAILABLE')",
            name="previous",
        ),
        sa.CheckConstraint("error_code IS NULL OR length(btrim(error_code)) BETWEEN 1 AND 64", name="error_code"),
        sa.CheckConstraint("stream_session_id IS NULL OR stream_session_id ~ '^stream_[0-9a-f]{32}$'", name="stream_id"),
        sa.ForeignKeyConstraint(
            ["agent_installation_id", "organization_id", "facility_id", "site_agent_id"],
            ["agent_installations.agent_installation_id", "agent_installations.organization_id", "agent_installations.facility_id", "agent_installations.site_agent_id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["camera_id", "organization_id", "facility_id"],
            ["cameras.camera_id", "cameras.organization_id", "cameras.facility_id"],
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("camera_id", "report_operation_id", name="uq_camera_operation_transition_report"),
    )
    op.create_table(
        "camera_coverage_gaps",
        sa.Column("gap_operation_id", sa.String(35), primary_key=True),
        sa.Column("organization_id", sa.String(36), nullable=False),
        sa.Column("facility_id", sa.String(36), nullable=False),
        sa.Column("site_agent_id", sa.String(38), nullable=False),
        sa.Column("agent_installation_id", sa.String(37), nullable=False),
        sa.Column("camera_id", sa.String(36), nullable=False),
        sa.Column("prior_stream_session_id", sa.String(39), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reason", sa.String(40), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("schema_version", sa.SmallInteger(), nullable=False, server_default="1"),
        sa.CheckConstraint("gap_operation_id ~ '^op_[0-9a-f]{32}$'", name="gap_id"),
        sa.CheckConstraint("camera_id ~ '^cam_[0-9a-f]{32}$'", name="camera_id"),
        sa.CheckConstraint("prior_stream_session_id IS NULL OR prior_stream_session_id ~ '^stream_[0-9a-f]{32}$'", name="stream_id"),
        sa.CheckConstraint(
            "reason IN ('AGENT_OFFLINE', 'PAUSED', 'BLOCKED_CONFIGURATION', "
            "'SOURCE_AUTHENTICATION_FAILED', 'SOURCE_DECODE_FAILED', "
            "'SOURCE_UNAVAILABLE', 'RESOLUTION_CHANGED', 'RECOVERY_RESTART')",
            name="reason",
        ),
        sa.CheckConstraint("ended_at IS NULL OR ended_at >= started_at", name="time_order"),
        sa.ForeignKeyConstraint(
            ["agent_installation_id", "organization_id", "facility_id", "site_agent_id"],
            ["agent_installations.agent_installation_id", "agent_installations.organization_id", "agent_installations.facility_id", "agent_installations.site_agent_id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["camera_id", "organization_id", "facility_id"],
            ["cameras.camera_id", "cameras.organization_id", "cameras.facility_id"],
            ondelete="RESTRICT",
        ),
    )
    op.create_index(
        "uq_camera_coverage_gaps_open_camera",
        "camera_coverage_gaps",
        ["camera_id"],
        unique=True,
        postgresql_where=sa.text("ended_at IS NULL"),
    )
    op.create_index(
        "ix_camera_coverage_gaps_camera_started_at",
        "camera_coverage_gaps",
        ["camera_id", sa.text("started_at DESC")],
    )


def downgrade() -> None:
    raise RuntimeError("cloud schema downgrades are prohibited; repair forward")
