"""Add immutable synchronization provenance to evidence manifests."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "p1_029_001"
down_revision = "p1_028_001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("evidence_manifests", sa.Column("event_id", sa.String(36), nullable=True))
    op.add_column(
        "evidence_manifests", sa.Column("agent_installation_id", sa.String(37), nullable=True)
    )
    op.add_column(
        "evidence_manifests", sa.Column("processing_run_id", sa.String(36), nullable=True)
    )
    op.add_column(
        "evidence_manifests", sa.Column("configuration_bundle_id", sa.String(36), nullable=True)
    )
    op.add_column(
        "evidence_manifests",
        sa.Column("configuration_content_digest", sa.String(64), nullable=True),
    )
    op.add_column("evidence_manifests", sa.Column("source_asset_id", sa.String(70), nullable=True))
    op.add_column(
        "evidence_manifests", sa.Column("stream_session_id", sa.String(39), nullable=True)
    )
    op.add_column(
        "evidence_manifests", sa.Column("artifact_version", sa.SmallInteger(), nullable=True)
    )
    op.add_column("evidence_manifests", sa.Column("capture_status", sa.String(16), nullable=True))
    op.add_column(
        "evidence_manifests", sa.Column("capture_end_reason", sa.String(64), nullable=True)
    )
    op.add_column(
        "evidence_manifests",
        sa.Column("media_started_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "evidence_manifests", sa.Column("media_ended_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.create_check_constraint(
        "synchronization_traceability",
        "evidence_manifests",
        "(event_id IS NULL AND agent_installation_id IS NULL AND processing_run_id IS NULL "
        "AND configuration_bundle_id IS NULL AND configuration_content_digest IS NULL "
        "AND source_asset_id IS NULL "
        "AND stream_session_id IS NULL AND artifact_version IS NULL "
        "AND capture_status IS NULL AND capture_end_reason IS NULL "
        "AND media_started_at IS NULL AND media_ended_at IS NULL) OR "
        "(event_id ~ '^evt_[0-9a-f]{32}$' "
        "AND agent_installation_id ~ '^inst_[0-9a-f]{32}$' "
        "AND processing_run_id ~ '^run_[0-9a-f]{32}$' "
        "AND artifact_version > 0 "
        "AND capture_status IN ('COMPLETE', 'TRUNCATED') "
        "AND ((source_asset_id ~ '^asset_[0-9a-f]{64}$' AND stream_session_id IS NULL) "
        "OR (source_asset_id IS NULL AND stream_session_id ~ '^stream_[0-9a-f]{32}$')) "
        "AND ((configuration_bundle_id IS NULL AND configuration_content_digest IS NULL) "
        "OR (configuration_bundle_id ~ '^cfg_[0-9a-f]{32}$' "
        "AND configuration_content_digest ~ '^[0-9a-f]{64}$')) "
        "AND (media_started_at IS NULL OR (media_ended_at IS NOT NULL "
        "AND media_ended_at >= media_started_at)))",
    )
    op.create_foreign_key(
        "fk_evidence_manifests_agent_installation_id_agent_installations",
        "evidence_manifests",
        "agent_installations",
        ["agent_installation_id"],
        ["agent_installation_id"],
        ondelete="RESTRICT",
    )
    op.execute("DROP TRIGGER trg_evidence_manifests_immutable ON evidence_manifests")
    op.execute(
        """CREATE TRIGGER trg_evidence_manifests_immutable
        BEFORE UPDATE ON evidence_manifests
        FOR EACH ROW EXECUTE FUNCTION warehouse_vpc_reject_immutable_columns(
            'evidence_id', 'organization_id', 'facility_id', 'camera_id', 'event_id',
            'agent_installation_id', 'processing_run_id', 'configuration_bundle_id',
            'configuration_content_digest', 'source_asset_id', 'stream_session_id',
            'artifact_version', 'capture_status',
            'capture_end_reason', 'media_started_at', 'media_ended_at', 'object_kind',
            'object_key', 'media_type', 'expected_byte_size', 'expected_sha256',
            'object_retain_until', 'metadata_retain_until', 'created_at', 'schema_version'
        )"""
    )
    op.create_index(
        "ix_evidence_manifests_event_id",
        "evidence_manifests",
        ["organization_id", "facility_id", "event_id"],
    )


def downgrade() -> None:
    raise RuntimeError("cloud schema downgrades are prohibited; repair forward")
