"""Add reference-only cloud camera credential metadata for P1-026."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "p1_026_001"
down_revision = "p1_025_001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "camera_credentials",
        sa.Column("credential_id", sa.String(37), primary_key=True),
        sa.Column("organization_id", sa.String(36), nullable=False),
        sa.Column("facility_id", sa.String(36), nullable=False),
        sa.Column("camera_id", sa.String(36), nullable=False),
        sa.Column("credential_version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="ACTIVE"),
        sa.Column("secret_reference", sa.String(2048), nullable=False),
        sa.Column("secret_version_reference", sa.String(256), nullable=False),
        sa.Column("username_hint", sa.String(64), nullable=False),
        sa.Column("rotated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("rotated_by_user_id", sa.String(36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("schema_version", sa.SmallInteger(), nullable=False, server_default="1"),
        sa.CheckConstraint("credential_id ~ '^cred_[0-9a-f]{32}$'", name="credential_id"),
        sa.CheckConstraint("credential_version > 0", name="credential_version"),
        sa.CheckConstraint("status = 'ACTIVE'", name="status"),
        sa.CheckConstraint("length(btrim(secret_reference)) BETWEEN 1 AND 2048", name="secret_reference"),
        sa.CheckConstraint("length(btrim(secret_version_reference)) BETWEEN 1 AND 256", name="secret_version_reference"),
        sa.CheckConstraint("length(btrim(username_hint)) BETWEEN 1 AND 64", name="username_hint"),
        sa.CheckConstraint("updated_at >= created_at", name="timestamp_order"),
        sa.ForeignKeyConstraint(
            ["camera_id", "organization_id", "facility_id"],
            ["cameras.camera_id", "cameras.organization_id", "cameras.facility_id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(["rotated_by_user_id"], ["users.user_id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("camera_id", "organization_id", "facility_id", name="uq_camera_credentials_camera_scope"),
        sa.UniqueConstraint("credential_id", "organization_id", "facility_id", name="uq_camera_credentials_scope"),
    )


def downgrade() -> None:
    raise RuntimeError("cloud schema downgrades are prohibited; repair forward")
