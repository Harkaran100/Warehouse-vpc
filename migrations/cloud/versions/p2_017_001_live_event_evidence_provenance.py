"""Persist immutable Phase 2 live event/evidence provenance."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "p2_017_001"
down_revision = "p2_016_001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "live_event_evidence_provenance",
        sa.Column("event_id", sa.String(36), primary_key=True),
        sa.Column("evidence_id", sa.String(36), nullable=False, unique=True),
        sa.Column("organization_id", sa.String(36), nullable=False),
        sa.Column("facility_id", sa.String(36), nullable=False),
        sa.Column("site_agent_id", sa.String(38), nullable=False),
        sa.Column("agent_installation_id", sa.String(37), nullable=False),
        sa.Column("camera_id", sa.String(36), nullable=False),
        sa.Column("processing_run_id", sa.String(36), nullable=False),
        sa.Column("stream_session_id", sa.String(39), nullable=False),
        sa.Column("configuration_bundle_id", sa.String(36), nullable=False),
        sa.Column("configuration_content_digest", sa.String(64), nullable=False),
        sa.Column("semantic_digest", sa.String(64), nullable=False),
        sa.Column("confirmation_operation_id", sa.String(35), nullable=False),
        sa.Column("occurrence_id", sa.String(36), nullable=False, unique=True),
        sa.Column("procedure_id", sa.String(128), nullable=False),
        sa.Column("procedure_version", sa.Integer(), nullable=False),
        sa.Column("procedure_hash", sa.String(64), nullable=False),
        sa.Column("location_profile_id", sa.String(128), nullable=False),
        sa.Column("location_profile_version", sa.Integer(), nullable=False),
        sa.Column("location_profile_hash", sa.String(64), nullable=False),
        sa.Column("model_id", sa.String(128), nullable=False),
        sa.Column("model_version", sa.String(128), nullable=False),
        sa.Column("pipeline_id", sa.String(128), nullable=False),
        sa.Column("pipeline_version", sa.String(128), nullable=False),
        sa.Column("template_id", sa.String(128), nullable=False),
        sa.Column("zone_id", sa.String(128), nullable=False),
        sa.Column("entity_category", sa.String(128), nullable=False),
        sa.Column("rule_text", sa.String(2000), nullable=False),
        sa.Column("severity", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("schema_version", sa.SmallInteger(), nullable=False, server_default="1"),
        sa.CheckConstraint("event_id ~ '^evt_[0-9a-f]{32}$'", name="event_id"),
        sa.CheckConstraint("evidence_id ~ '^evd_[0-9a-f]{32}$'", name="evidence_id"),
        sa.CheckConstraint("camera_id ~ '^cam_[0-9a-f]{32}$'", name="camera_id"),
        sa.CheckConstraint("processing_run_id ~ '^run_[0-9a-f]{32}$'", name="run_id"),
        sa.CheckConstraint("stream_session_id ~ '^stream_[0-9a-f]{32}$'", name="stream_id"),
        sa.CheckConstraint("configuration_bundle_id ~ '^cfg_[0-9a-f]{32}$'", name="bundle_id"),
        sa.CheckConstraint("confirmation_operation_id ~ '^op_[0-9a-f]{32}$'", name="confirmation_id"),
        sa.CheckConstraint("occurrence_id ~ '^occ_[0-9a-f]{32}$'", name="occurrence_id"),
        sa.CheckConstraint("procedure_version > 0", name="procedure_version"),
        sa.CheckConstraint("location_profile_version > 0", name="profile_version"),
        sa.CheckConstraint("configuration_content_digest ~ '^[0-9a-f]{64}$'", name="config_digest"),
        sa.CheckConstraint("semantic_digest ~ '^[0-9a-f]{64}$'", name="semantic_digest"),
        sa.CheckConstraint("procedure_hash ~ '^[0-9a-f]{64}$'", name="procedure_hash"),
        sa.CheckConstraint("location_profile_hash ~ '^[0-9a-f]{64}$'", name="profile_hash"),
        sa.ForeignKeyConstraint(["event_id"], ["event_lifecycle_events.event_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["agent_installation_id", "organization_id", "facility_id", "site_agent_id"],
            ["agent_installations.agent_installation_id", "agent_installations.organization_id", "agent_installations.facility_id", "agent_installations.site_agent_id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["camera_id", "organization_id", "facility_id"],
            ["cameras.camera_id", "cameras.organization_id", "cameras.facility_id"], ondelete="RESTRICT",
        ),
    )
    op.execute(
        "CREATE TRIGGER trg_live_event_evidence_provenance_append_only "
        "BEFORE UPDATE OR DELETE ON live_event_evidence_provenance "
        "FOR EACH ROW EXECUTE FUNCTION warehouse_vpc_reject_row_change()"
    )
    op.create_index(
        "ix_live_event_evidence_provenance_scope_occurred",
        "live_event_evidence_provenance",
        ["organization_id", "facility_id", "camera_id", "created_at"],
    )


def downgrade() -> None:
    raise RuntimeError("cloud schema downgrades are prohibited; repair forward")
