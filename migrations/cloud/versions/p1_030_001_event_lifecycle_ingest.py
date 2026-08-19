"""Add idempotent cloud event lifecycle ingestion state and receipts."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "p1_030_001"
down_revision = "p1_029_001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "event_lifecycle_events",
        sa.Column("event_id", sa.String(36), primary_key=True),
        sa.Column("organization_id", sa.String(36), nullable=False),
        sa.Column("facility_id", sa.String(36), nullable=False),
        sa.Column("site_agent_id", sa.String(38), nullable=False),
        sa.Column("agent_installation_id", sa.String(37), nullable=False),
        sa.Column("camera_id", sa.String(36), nullable=False),
        sa.Column("processing_run_id", sa.String(36), nullable=False),
        sa.Column("configuration_bundle_id", sa.String(36), nullable=True),
        sa.Column("configuration_content_digest", sa.String(64), nullable=True),
        sa.Column("source_asset_id", sa.String(70), nullable=True),
        sa.Column("stream_session_id", sa.String(39), nullable=True),
        sa.Column("lifecycle_status", sa.String(24), nullable=False),
        sa.Column("transition_version", sa.Integer(), nullable=False),
        sa.Column("status_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("evidence_status", sa.String(24), nullable=False, server_default="AWAITING_EVIDENCE"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("schema_version", sa.SmallInteger(), nullable=False, server_default="1"),
        sa.CheckConstraint("event_id ~ '^evt_[0-9a-f]{32}$'", name="event_id"),
        sa.CheckConstraint("camera_id ~ '^cam_[0-9a-f]{32}$'", name="camera_id"),
        sa.CheckConstraint("processing_run_id ~ '^run_[0-9a-f]{32}$'", name="processing_run_id"),
        sa.CheckConstraint("configuration_bundle_id IS NULL OR configuration_bundle_id ~ '^cfg_[0-9a-f]{32}$'", name="configuration_bundle_id"),
        sa.CheckConstraint("configuration_content_digest IS NULL OR configuration_content_digest ~ '^[0-9a-f]{64}$'", name="configuration_content_digest"),
        sa.CheckConstraint("((configuration_bundle_id IS NULL AND configuration_content_digest IS NULL) OR (configuration_bundle_id IS NOT NULL AND configuration_content_digest IS NOT NULL))", name="configuration_identity"),
        sa.CheckConstraint("((source_asset_id ~ '^asset_[0-9a-f]{64}$' AND stream_session_id IS NULL) OR (source_asset_id IS NULL AND stream_session_id ~ '^stream_[0-9a-f]{32}$'))", name="source_identity"),
        sa.CheckConstraint("lifecycle_status IN ('OPEN', 'RESOLVED', 'OBSERVATION_LOST')", name="lifecycle_status"),
        sa.CheckConstraint("transition_version > 0", name="transition_version"),
        sa.CheckConstraint("evidence_status = 'AWAITING_EVIDENCE'", name="evidence_status"),
        sa.CheckConstraint("schema_version > 0", name="schema_version"),
        sa.CheckConstraint("updated_at >= created_at", name="timestamp_order"),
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
            ["configuration_bundles.configuration_bundle_id", "configuration_bundles.organization_id", "configuration_bundles.facility_id", "configuration_bundles.site_agent_id", "configuration_bundles.agent_installation_id"],
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("event_id", "organization_id", "facility_id", "site_agent_id", "agent_installation_id", "camera_id", name="uq_event_lifecycle_events_scope"),
    )
    op.create_table(
        "event_lifecycle_receipts",
        sa.Column("outbox_item_id", sa.String(39), primary_key=True),
        sa.Column("organization_id", sa.String(36), nullable=False),
        sa.Column("facility_id", sa.String(36), nullable=False),
        sa.Column("site_agent_id", sa.String(38), nullable=False),
        sa.Column("agent_installation_id", sa.String(37), nullable=False),
        sa.Column("camera_id", sa.String(36), nullable=False),
        sa.Column("event_id", sa.String(36), nullable=False),
        sa.Column("transition_version", sa.Integer(), nullable=False),
        sa.Column("lifecycle_status", sa.String(24), nullable=False),
        sa.Column("payload_digest", sa.String(64), nullable=False),
        sa.Column("evidence_status", sa.String(24), nullable=False, server_default="AWAITING_EVIDENCE"),
        sa.Column("acknowledgement_status", sa.String(16), nullable=False, server_default="ACCEPTED"),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("schema_version", sa.SmallInteger(), nullable=False, server_default="1"),
        sa.CheckConstraint("outbox_item_id ~ '^outbox_[0-9a-f]{32}$'", name="outbox_item_id"),
        sa.CheckConstraint("event_id ~ '^evt_[0-9a-f]{32}$'", name="event_id"),
        sa.CheckConstraint("camera_id ~ '^cam_[0-9a-f]{32}$'", name="camera_id"),
        sa.CheckConstraint("transition_version > 0", name="transition_version"),
        sa.CheckConstraint("lifecycle_status IN ('OPEN', 'RESOLVED', 'OBSERVATION_LOST')", name="lifecycle_status"),
        sa.CheckConstraint("payload_digest ~ '^[0-9a-f]{64}$'", name="payload_digest"),
        sa.CheckConstraint("evidence_status = 'AWAITING_EVIDENCE'", name="evidence_status"),
        sa.CheckConstraint("acknowledgement_status = 'ACCEPTED'", name="acknowledgement_status"),
        sa.CheckConstraint("schema_version > 0", name="schema_version"),
        sa.ForeignKeyConstraint(["outbox_item_id"], ["idempotency_receipts.outbox_item_id"], ondelete="RESTRICT"),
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
            ["event_id", "organization_id", "facility_id", "site_agent_id", "agent_installation_id", "camera_id"],
            ["event_lifecycle_events.event_id", "event_lifecycle_events.organization_id", "event_lifecycle_events.facility_id", "event_lifecycle_events.site_agent_id", "event_lifecycle_events.agent_installation_id", "event_lifecycle_events.camera_id"],
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("event_id", "transition_version", name="uq_event_lifecycle_receipts_transition"),
    )
    op.execute(
        "CREATE TRIGGER trg_event_lifecycle_receipts_append_only "
        "BEFORE UPDATE OR DELETE ON event_lifecycle_receipts "
        "FOR EACH ROW EXECUTE FUNCTION warehouse_vpc_reject_row_change()"
    )
    op.execute(
        """CREATE TRIGGER trg_event_lifecycle_events_immutable
        BEFORE UPDATE ON event_lifecycle_events
        FOR EACH ROW EXECUTE FUNCTION warehouse_vpc_reject_immutable_columns(
            'event_id', 'organization_id', 'facility_id', 'site_agent_id',
            'agent_installation_id', 'camera_id', 'processing_run_id',
            'configuration_bundle_id', 'configuration_content_digest',
            'source_asset_id', 'stream_session_id', 'occurred_at', 'created_at',
            'schema_version'
        )"""
    )
    op.execute(
        """CREATE FUNCTION warehouse_vpc_require_forward_event_transition()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF NEW.transition_version <= OLD.transition_version THEN
                RAISE EXCEPTION 'event lifecycle transition must move forward'
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            RETURN NEW;
        END;
        $$"""
    )
    op.execute(
        """CREATE TRIGGER trg_event_lifecycle_events_forward
        BEFORE UPDATE ON event_lifecycle_events
        FOR EACH ROW EXECUTE FUNCTION warehouse_vpc_require_forward_event_transition()"""
    )
    op.create_index(
        "ix_event_lifecycle_events_scope_occurred_at",
        "event_lifecycle_events",
        ["organization_id", "facility_id", "occurred_at"],
    )


def downgrade() -> None:
    raise RuntimeError("cloud schema downgrades are prohibited; repair forward")
