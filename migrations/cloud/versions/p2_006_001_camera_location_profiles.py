"""Persist immutable scoped camera location-profile revisions."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "p2_006_001"
down_revision = "p2_005_001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "camera_location_profiles",
        sa.Column("location_profile_id", sa.String(128), primary_key=True),
        sa.Column("version", sa.Integer(), primary_key=True),
        sa.Column("organization_id", sa.String(36), nullable=False),
        sa.Column("facility_id", sa.String(36), nullable=False),
        sa.Column("camera_id", sa.String(36), nullable=False),
        sa.Column("source_test_operation_id", sa.String(35), nullable=False),
        sa.Column("setup_snapshot_operation_id", sa.String(35), nullable=False),
        sa.Column("setup_snapshot_evidence_id", sa.String(36), nullable=False),
        sa.Column("frame_width", sa.Integer(), nullable=False),
        sa.Column("frame_height", sa.Integer(), nullable=False),
        sa.Column("content_digest", sa.String(64), nullable=False),
        sa.Column("profile_document", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_by_user_id", sa.String(36), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column("schema_version", sa.SmallInteger(), nullable=False, server_default="1"),
        sa.CheckConstraint(
            "length(btrim(location_profile_id)) BETWEEN 1 AND 128", name="location_profile_id"
        ),
        sa.CheckConstraint("version > 0", name="version"),
        sa.CheckConstraint("camera_id ~ '^cam_[0-9a-f]{32}$'", name="camera_id"),
        sa.CheckConstraint(
            "source_test_operation_id ~ '^op_[0-9a-f]{32}$'", name="source_test_operation_id"
        ),
        sa.CheckConstraint(
            "setup_snapshot_operation_id ~ '^op_[0-9a-f]{32}$'", name="setup_snapshot_operation_id"
        ),
        sa.CheckConstraint(
            "setup_snapshot_evidence_id ~ '^evd_[0-9a-f]{32}$'", name="setup_snapshot_evidence_id"
        ),
        sa.CheckConstraint("frame_width BETWEEN 1 AND 8192", name="frame_width"),
        sa.CheckConstraint("frame_height BETWEEN 1 AND 8192", name="frame_height"),
        sa.CheckConstraint("content_digest ~ '^[0-9a-f]{64}$'", name="content_digest"),
        sa.CheckConstraint("schema_version > 0", name="schema_version"),
        sa.ForeignKeyConstraint(
            ["organization_id", "facility_id"],
            ["facilities.organization_id", "facilities.facility_id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["camera_id", "organization_id", "facility_id"],
            ["cameras.camera_id", "cameras.organization_id", "cameras.facility_id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["setup_snapshot_evidence_id", "organization_id", "facility_id"],
            [
                "evidence_manifests.evidence_id",
                "evidence_manifests.organization_id",
                "evidence_manifests.facility_id",
            ],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["source_test_operation_id"],
            ["camera_setup_operations.operation_id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["setup_snapshot_operation_id"],
            ["camera_setup_operations.operation_id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.user_id"], ondelete="RESTRICT"),
        sa.UniqueConstraint(
            "organization_id",
            "facility_id",
            "camera_id",
            "version",
            name="uq_camera_location_profiles_camera_version",
        ),
        sa.UniqueConstraint(
            "organization_id",
            "facility_id",
            "camera_id",
            "content_digest",
            name="uq_camera_location_profiles_camera_content",
        ),
    )
    op.create_index(
        "ix_camera_location_profiles_camera_version",
        "camera_location_profiles",
        ["organization_id", "facility_id", "camera_id", sa.text("version DESC")],
    )


def downgrade() -> None:
    raise RuntimeError("cloud schema downgrades are prohibited; repair forward")
