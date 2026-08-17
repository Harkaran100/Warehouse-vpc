"""Add short-lived, challenge-only cloud pairing state.

Revision ID: p1_019_001
Revises: p1_011_001
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "p1_019_001"
down_revision = "p1_011_001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "pairing_challenges",
        sa.Column("challenge_digest", sa.String(64), primary_key=True),
        sa.Column("organization_id", sa.String(36), nullable=False),
        sa.Column("facility_id", sa.String(36), nullable=False),
        sa.Column("site_agent_id", sa.String(38), nullable=False),
        sa.Column("created_by_user_id", sa.String(36), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="ACTIVE"),
        sa.Column("failed_attempts", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("agent_installation_id", sa.String(37), nullable=True),
        sa.Column("certificate_signing_request", sa.Text(), nullable=True),
        sa.Column("confirmation_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("device_certificate", sa.Text(), nullable=True),
        sa.Column("control_endpoint", sa.String(253), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("schema_version", sa.SmallInteger(), nullable=False, server_default="1"),
        sa.CheckConstraint("challenge_digest ~ '^[0-9a-f]{64}$'", name="challenge_digest"),
        sa.CheckConstraint("status IN ('ACTIVE', 'PENDING', 'LOCKED', 'EXPIRED', 'CONFIRMED')", name="status"),
        sa.CheckConstraint(
            "((status = 'ACTIVE' AND failed_attempts BETWEEN 0 AND 4) OR "
            "(status = 'LOCKED' AND failed_attempts = 5) OR "
            "(status IN ('PENDING', 'EXPIRED', 'CONFIRMED') "
            "AND failed_attempts BETWEEN 0 AND 5))",
            name="failed_attempts_matches_status",
        ),
        sa.CheckConstraint("expires_at > created_at", name="expiry_after_creation"),
        sa.CheckConstraint("((status IN ('ACTIVE', 'LOCKED', 'EXPIRED') AND agent_installation_id IS NULL AND certificate_signing_request IS NULL AND confirmation_expires_at IS NULL AND device_certificate IS NULL AND control_endpoint IS NULL) OR (status = 'PENDING' AND agent_installation_id IS NOT NULL AND certificate_signing_request IS NOT NULL AND confirmation_expires_at IS NOT NULL AND device_certificate IS NULL AND control_endpoint IS NULL) OR (status = 'CONFIRMED' AND agent_installation_id IS NOT NULL AND certificate_signing_request IS NOT NULL AND confirmation_expires_at IS NOT NULL AND device_certificate IS NOT NULL AND control_endpoint IS NOT NULL))", name="state_fields"),
        sa.ForeignKeyConstraint(["organization_id", "facility_id"], ["facilities.organization_id", "facilities.facility_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["site_agent_id", "organization_id", "facility_id"], ["site_agents.site_agent_id", "site_agents.organization_id", "site_agents.facility_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.user_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["agent_installation_id"], ["agent_installations.agent_installation_id"], ondelete="RESTRICT"),
    )
    op.create_index("ix_pairing_challenges_facility_status_expiry", "pairing_challenges", ["organization_id", "facility_id", "status", "expires_at"])


def downgrade() -> None:
    raise RuntimeError("cloud schema downgrades are prohibited; repair forward")
