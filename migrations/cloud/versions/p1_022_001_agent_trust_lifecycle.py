"""Add durable certificate lifecycle records for P1-022."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "p1_022_001"
down_revision = "p1_021_001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "agent_device_certificates",
        sa.Column("certificate_principal", sa.String(64), primary_key=True),
        sa.Column("certificate_arn", sa.String(512), nullable=False, unique=True),
        sa.Column("agent_installation_id", sa.String(37), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("activated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("retired_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("schema_version", sa.SmallInteger(), nullable=False, server_default="1"),
        sa.CheckConstraint("certificate_principal ~ '^[0-9a-f]{64}$'", name="certificate_principal"),
        sa.CheckConstraint("status IN ('ACTIVE', 'CUTOVER', 'EXPIRED', 'RETIRING', 'RETIRED', 'REVOKING', 'REVOKED')", name="status"),
        sa.CheckConstraint("schema_version > 0", name="schema_version"),
        sa.ForeignKeyConstraint(["agent_installation_id"], ["agent_installations.agent_installation_id"], ondelete="RESTRICT"),
    )
    op.create_table(
        "agent_trust_operations",
        sa.Column("operation_id", sa.String(35), primary_key=True),
        sa.Column("agent_installation_id", sa.String(37), nullable=False),
        sa.Column("operation_kind", sa.String(16), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("certificate_signing_request", sa.Text(), nullable=True),
        sa.Column("old_certificate_principal", sa.String(64), nullable=True),
        sa.Column("new_certificate_principal", sa.String(64), nullable=True),
        sa.Column("new_certificate_arn", sa.String(512), nullable=True),
        sa.Column("new_device_certificate", sa.Text(), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("schema_version", sa.SmallInteger(), nullable=False, server_default="1"),
        sa.CheckConstraint("operation_id ~ '^op_[0-9a-f]{32}$'", name="operation_id"),
        sa.CheckConstraint("operation_kind IN ('ROTATION', 'REVOCATION')", name="operation_kind"),
        sa.CheckConstraint("status IN ('ISSUING', 'ISSUED', 'CUTOVER', 'EXPIRED', 'RETIRING', 'COMPLETED', 'REVOKING', 'REVOKED')", name="status"),
        sa.CheckConstraint("schema_version > 0", name="schema_version"),
        sa.ForeignKeyConstraint(["agent_installation_id"], ["agent_installations.agent_installation_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["old_certificate_principal"], ["agent_device_certificates.certificate_principal"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["new_certificate_principal"], ["agent_device_certificates.certificate_principal"], ondelete="RESTRICT"),
    )
    op.execute(
        "INSERT INTO agent_device_certificates("
        "certificate_principal, certificate_arn, agent_installation_id, status, activated_at) "
        "SELECT certificate_principal, certificate_arn, agent_installation_id, 'ACTIVE', updated_at "
        "FROM pairing_challenges WHERE status = 'CONFIRMED' "
        "AND certificate_principal IS NOT NULL AND certificate_arn IS NOT NULL"
    )
    op.create_index("ix_agent_device_certificates_installation_status", "agent_device_certificates", ["agent_installation_id", "status"])
    op.create_index("ix_agent_trust_operations_installation_status", "agent_trust_operations", ["agent_installation_id", "status"])


def downgrade() -> None:
    raise RuntimeError("cloud schema downgrades are prohibited; repair forward")
