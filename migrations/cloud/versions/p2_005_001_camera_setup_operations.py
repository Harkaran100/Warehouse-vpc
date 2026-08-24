"""Persist bounded, secret-free source-test and setup-snapshot operations."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "p2_005_001"
down_revision = "p1_039_001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "camera_setup_operations",
        sa.Column("operation_id", sa.String(35), primary_key=True),
        sa.Column("request_kind", sa.String(32), nullable=False),
        sa.Column("organization_id", sa.String(36), nullable=False),
        sa.Column("facility_id", sa.String(36), nullable=False),
        sa.Column("site_agent_id", sa.String(38), nullable=False),
        sa.Column("agent_installation_id", sa.String(37), nullable=False),
        sa.Column("camera_id", sa.String(36), nullable=False),
        sa.Column("credential_id", sa.String(37), nullable=False),
        sa.Column("credential_version", sa.Integer(), nullable=False),
        sa.Column("successful_source_test_operation_id", sa.String(35), nullable=True),
        sa.Column("request_digest", sa.String(64), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="PENDING"),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("result_digest", sa.String(64), nullable=True),
        sa.Column("request_document", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("result_document", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("requested_by_user_id", sa.String(36), nullable=False),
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
        sa.CheckConstraint("operation_id ~ '^op_[0-9a-f]{32}$'", name="operation_id"),
        sa.CheckConstraint(
            "request_kind IN ('source_test', 'setup_snapshot')", name="request_kind"
        ),
        sa.CheckConstraint("camera_id ~ '^cam_[0-9a-f]{32}$'", name="camera_id"),
        sa.CheckConstraint("credential_id ~ '^cred_[0-9a-f]{32}$'", name="credential_id"),
        sa.CheckConstraint(
            "successful_source_test_operation_id IS NULL OR successful_source_test_operation_id ~ '^op_[0-9a-f]{32}$'",
            name="source_test_operation_id",
        ),
        sa.CheckConstraint("credential_version > 0", name="credential_version"),
        sa.CheckConstraint("request_digest ~ '^[0-9a-f]{64}$'", name="request_digest"),
        sa.CheckConstraint(
            "result_digest IS NULL OR result_digest ~ '^[0-9a-f]{64}$'", name="result_digest"
        ),
        sa.CheckConstraint(
            "status IN ('PENDING', 'CANCELLED', 'SUCCEEDED', 'FAILED', 'CAMERA_BUSY', 'EXPIRED')",
            name="status",
        ),
        sa.CheckConstraint("expires_at > requested_at", name="expiry_order"),
        sa.CheckConstraint(
            "((request_kind = 'source_test' AND successful_source_test_operation_id IS NULL) OR (request_kind = 'setup_snapshot' AND successful_source_test_operation_id IS NOT NULL))",
            name="source_test_reference",
        ),
        sa.CheckConstraint(
            "((status = 'PENDING' AND completed_at IS NULL AND result_digest IS NULL AND result_document IS NULL) OR (status IN ('CANCELLED', 'EXPIRED') AND completed_at IS NOT NULL AND result_digest IS NULL AND result_document IS NULL) OR (status IN ('SUCCEEDED', 'FAILED', 'CAMERA_BUSY') AND completed_at IS NOT NULL AND result_digest IS NOT NULL AND result_document IS NOT NULL))",
            name="terminal_receipt",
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
        sa.ForeignKeyConstraint(
            ["camera_id", "organization_id", "facility_id"],
            ["cameras.camera_id", "cameras.organization_id", "cameras.facility_id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["credential_id", "organization_id", "facility_id"],
            [
                "camera_credentials.credential_id",
                "camera_credentials.organization_id",
                "camera_credentials.facility_id",
            ],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(["requested_by_user_id"], ["users.user_id"], ondelete="RESTRICT"),
    )
    op.create_index(
        "uq_camera_setup_operations_pending_camera",
        "camera_setup_operations",
        ["organization_id", "facility_id", "camera_id"],
        unique=True,
        postgresql_where=sa.text("status = 'PENDING'"),
    )
    op.create_index(
        "ix_camera_setup_operations_installation_pending",
        "camera_setup_operations",
        ["agent_installation_id", "status", "requested_at"],
    )


def downgrade() -> None:
    raise RuntimeError("cloud schema downgrades are prohibited; repair forward")
