"""Bind setup snapshots and enforce Phase 2 append-only ledgers."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "p2_025_001"
down_revision = "p2_018_001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "evidence_manifests",
        sa.Column("setup_operation_id", sa.String(35), nullable=True),
    )
    op.create_check_constraint(
        "ck_evidence_manifests_setup_operation_binding",
        "evidence_manifests",
        "setup_operation_id IS NULL OR (object_kind = 'SETUP_SNAPSHOT' "
        "AND setup_operation_id ~ '^op_[0-9a-f]{32}$')",
    )
    op.create_unique_constraint(
        "uq_camera_setup_operations_operation_camera",
        "camera_setup_operations",
        ["operation_id", "camera_id"],
    )
    op.create_foreign_key(
        "fk_evidence_manifests_setup_operation",
        "evidence_manifests",
        "camera_setup_operations",
        ["setup_operation_id", "camera_id"],
        ["operation_id", "camera_id"],
        ondelete="RESTRICT",
    )
    op.create_unique_constraint(
        "uq_evidence_manifests_setup_operation",
        "evidence_manifests",
        ["setup_operation_id"],
    )
    op.execute("DROP TRIGGER trg_evidence_manifests_immutable ON evidence_manifests")
    op.execute(
        """CREATE TRIGGER trg_evidence_manifests_immutable
        BEFORE UPDATE ON evidence_manifests
        FOR EACH ROW EXECUTE FUNCTION warehouse_vpc_reject_immutable_columns(
            'evidence_id', 'organization_id', 'facility_id', 'camera_id', 'setup_operation_id',
            'event_id', 'agent_installation_id', 'processing_run_id', 'configuration_bundle_id',
            'configuration_content_digest', 'source_asset_id', 'stream_session_id',
            'artifact_version', 'capture_status', 'capture_end_reason', 'media_started_at',
            'media_ended_at', 'object_kind', 'object_key', 'media_type', 'expected_byte_size',
            'expected_sha256', 'object_retain_until', 'metadata_retain_until', 'created_at',
            'schema_version'
        )"""
    )

    for table in (
        "camera_location_profiles",
        "live_shadow_configuration_confirmations",
        "live_shadow_configuration_bundles",
    ):
        op.execute(
            f"CREATE TRIGGER trg_{table}_append_only "
            f"BEFORE UPDATE OR DELETE ON {table} FOR EACH ROW "
            "EXECUTE FUNCTION warehouse_vpc_reject_row_change()"
        )


def downgrade() -> None:
    raise RuntimeError("cloud schema downgrades are prohibited; repair forward")
