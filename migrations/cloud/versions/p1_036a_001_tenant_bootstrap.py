"""Add durable controlled first-tenant onboarding operations for P1-036a.

Revision ID: p1_036a_001
Revises: p1_034_001
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "p1_036a_001"
down_revision = "p1_034_001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tenant_bootstrap_operations",
        sa.Column("operation_id", sa.String(35), primary_key=True),
        sa.Column("request_digest", sa.String(64), nullable=False),
        sa.Column("organization_id", sa.String(36), nullable=False, unique=True),
        sa.Column("user_id", sa.String(36), nullable=False, unique=True),
        sa.Column("organization_display_name", sa.String(200), nullable=False),
        sa.Column("identity_provider_issuer", sa.String(512), nullable=False),
        sa.Column("identity_provider_subject", sa.String(255), nullable=True),
        sa.Column("identity_provider_username", sa.String(128), nullable=True),
        sa.Column("status", sa.String(32), nullable=False, server_default="RESERVED"),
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
        sa.CheckConstraint("request_digest ~ '^[0-9a-f]{64}$'", name="request_digest"),
        sa.CheckConstraint("organization_id ~ '^org_[0-9a-f]{32}$'", name="organization_id"),
        sa.CheckConstraint("user_id ~ '^usr_[0-9a-f]{32}$'", name="user_id"),
        sa.CheckConstraint(
            "length(btrim(organization_display_name)) BETWEEN 1 AND 200",
            name="organization_display_name",
        ),
        sa.CheckConstraint(
            "length(btrim(identity_provider_issuer)) BETWEEN 1 AND 512",
            name="identity_provider_issuer",
        ),
        sa.CheckConstraint(
            "((status = 'RESERVED' AND identity_provider_subject IS NULL "
            "AND identity_provider_username IS NULL) OR "
            "(status IN ('IDENTITY_PROVISIONED', 'DATABASE_COMMITTED', "
            "'INVITATION_DELIVERED') AND identity_provider_subject IS NOT NULL "
            "AND identity_provider_username IS NOT NULL))",
            name="identity_state",
        ),
        sa.CheckConstraint(
            "status IN ('RESERVED', 'IDENTITY_PROVISIONED', 'DATABASE_COMMITTED', "
            "'INVITATION_DELIVERED')",
            name="status",
        ),
        sa.CheckConstraint("schema_version > 0", name="schema_version"),
        sa.CheckConstraint("updated_at >= created_at", name="timestamp_order"),
    )


def downgrade() -> None:
    raise RuntimeError("cloud schema downgrades are prohibited; repair forward")
