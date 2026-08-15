"""Add server-owned invitation state for the RBAC foundation.

Revision ID: p1_010_001
Revises: p1_007_003
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "p1_010_001"
down_revision = "p1_007_003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "user_invitations",
        sa.Column("invitation_id", sa.String(36), primary_key=True),
        sa.Column("organization_id", sa.String(36), nullable=False),
        sa.Column("facility_id", sa.String(36), nullable=True),
        sa.Column("invited_user_id", sa.String(36), nullable=False),
        sa.Column("created_by_user_id", sa.String(36), nullable=False),
        sa.Column("role", sa.String(32), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="PENDING"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.CheckConstraint(
            "invitation_id ~ '^inv_[0-9a-f]{32}$'",
            name="invitation_id",
        ),
        sa.CheckConstraint(
            "((role = 'ORGANIZATION_ADMINISTRATOR' AND facility_id IS NULL) OR "
            "(role = 'SITE_ADMINISTRATOR' AND facility_id IS NOT NULL))",
            name="role_scope",
        ),
        sa.CheckConstraint(
            "status IN ('PENDING', 'ACCEPTED', 'REVOKED')",
            name="status",
        ),
        sa.CheckConstraint(
            "((status = 'PENDING' AND accepted_at IS NULL AND revoked_at IS NULL) OR "
            "(status = 'ACCEPTED' AND accepted_at IS NOT NULL AND revoked_at IS NULL) OR "
            "(status = 'REVOKED' AND accepted_at IS NULL AND revoked_at IS NOT NULL))",
            name="status_timestamps",
        ),
        sa.CheckConstraint("expires_at > created_at", name="expiry_after_creation"),
        sa.CheckConstraint(
            "accepted_at IS NULL OR (accepted_at >= created_at AND accepted_at < expires_at)",
            name="accepted_before_expiry",
        ),
        sa.CheckConstraint(
            "revoked_at IS NULL OR revoked_at >= created_at",
            name="revoked_order",
        ),
        sa.CheckConstraint("schema_version > 0", name="schema_version"),
        sa.CheckConstraint("updated_at >= created_at", name="timestamp_order"),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.organization_id"],
            name="fk_user_invitations_organization_id_organizations",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "facility_id"],
            ["facilities.organization_id", "facilities.facility_id"],
            name="fk_user_invitations_organization_id_facility_id_facilities",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["invited_user_id"],
            ["users.user_id"],
            name="fk_user_invitations_invited_user_id_users",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.user_id"],
            name="fk_user_invitations_created_by_user_id_users",
            ondelete="RESTRICT",
        ),
    )
    op.execute(
        """CREATE TRIGGER trg_user_invitations_immutable
        BEFORE UPDATE ON user_invitations
        FOR EACH ROW EXECUTE FUNCTION warehouse_vpc_reject_immutable_columns(
            'invitation_id', 'organization_id', 'facility_id', 'invited_user_id',
            'created_by_user_id', 'role', 'expires_at', 'created_at'
        )"""
    )
    op.create_index(
        "ix_user_invitations_invited_user_id_status_expires_at",
        "user_invitations",
        ["invited_user_id", "status", "expires_at"],
    )

    op.drop_constraint(op.f("ck_audit_records_resource_id"), "audit_records", type_="check")
    op.create_check_constraint(
        op.f("ck_audit_records_resource_id"),
        "audit_records",
        "resource_id ~ '^((org|fac|usr|inv|cam|cred|cfg|run|stream|occ|evt|evd|msg|corr)_"
        "[0-9a-f]{32}|(agent|inst|outbox|op|nintent|nattempt|naction|dest)_[0-9a-f]{32}|"
        "asset_[0-9a-f]{64})$'",
    )


def downgrade() -> None:
    raise RuntimeError("cloud schema downgrades are prohibited; repair forward")
