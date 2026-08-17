"""Bind AWS IoT principals and retain authenticated agent replay receipts.

Revision ID: p1_021_001
Revises: p1_019_001
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "p1_021_001"
down_revision = "p1_019_001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "pairing_challenges",
        sa.Column("certificate_principal", sa.String(64), nullable=True),
    )
    op.add_column(
        "pairing_challenges",
        sa.Column("certificate_arn", sa.String(512), nullable=True),
    )
    op.add_column(
        "pairing_challenges",
        sa.Column("transport_state", sa.String(24), nullable=True),
    )
    op.execute(
        "UPDATE pairing_challenges SET transport_state = 'READY_TO_ISSUE' "
        "WHERE status = 'PENDING'"
    )
    op.drop_constraint("ck_pairing_challenges_state_fields", "pairing_challenges")
    op.create_check_constraint(
        "state_fields",
        "pairing_challenges",
        "((status IN ('ACTIVE', 'LOCKED', 'EXPIRED') AND agent_installation_id IS NULL "
        "AND certificate_signing_request IS NULL AND confirmation_expires_at IS NULL "
        "AND device_certificate IS NULL AND control_endpoint IS NULL "
        "AND certificate_principal IS NULL AND certificate_arn IS NULL AND transport_state IS NULL) OR "
        "(status = 'PENDING' AND agent_installation_id IS NOT NULL "
        "AND certificate_signing_request IS NOT NULL AND confirmation_expires_at IS NOT NULL "
        "AND ((transport_state IN ('READY_TO_ISSUE', 'ISSUING') "
        "AND device_certificate IS NULL AND control_endpoint IS NULL "
        "AND certificate_principal IS NULL AND certificate_arn IS NULL) OR "
        "(transport_state = 'ISSUED' AND device_certificate IS NOT NULL "
        "AND control_endpoint IS NOT NULL AND certificate_principal ~ '^[0-9a-f]{64}$' "
        "AND certificate_arn IS NOT NULL))) OR "
        "(status = 'CONFIRMED' AND agent_installation_id IS NOT NULL "
        "AND certificate_signing_request IS NOT NULL AND confirmation_expires_at IS NOT NULL "
        "AND device_certificate IS NOT NULL AND control_endpoint IS NOT NULL "
        "AND ((certificate_principal IS NULL AND certificate_arn IS NULL AND transport_state IS NULL) "
        "OR (certificate_principal ~ '^[0-9a-f]{64}$' AND certificate_arn IS NOT NULL "
        "AND transport_state = 'ISSUED'))))",
    )
    op.create_unique_constraint(
        "uq_pairing_challenges_certificate_principal",
        "pairing_challenges",
        ["certificate_principal"],
    )

    op.create_table(
        "agent_request_receipts",
        sa.Column("message_id", sa.String(36), primary_key=True),
        sa.Column("operation_identity", sa.String(39), nullable=False),
        sa.Column("agent_installation_id", sa.String(37), nullable=False),
        sa.Column("contract_name", sa.String(96), nullable=False),
        sa.Column("contract_schema_version", sa.Integer(), nullable=False),
        sa.Column("operation_kind", sa.String(64), nullable=False),
        sa.Column("payload_digest", sa.String(64), nullable=False),
        sa.Column("envelope_digest", sa.String(64), nullable=False),
        sa.Column("produced_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("schema_version", sa.SmallInteger(), nullable=False, server_default="1"),
        sa.CheckConstraint("message_id ~ '^msg_[0-9a-f]{32}$'", name="message_id"),
        sa.CheckConstraint("operation_identity ~ '^((op|outbox)_[0-9a-f]{32})$'", name="operation_identity"),
        sa.CheckConstraint("contract_name ~ '^[a-z][a-z0-9]*([._-][a-z0-9]+)*$'", name="contract_name"),
        sa.CheckConstraint("contract_schema_version > 0", name="contract_schema_version"),
        sa.CheckConstraint("operation_kind ~ '^[a-z][a-z0-9]*([._-][a-z0-9]+)*$'", name="operation_kind"),
        sa.CheckConstraint("payload_digest ~ '^[0-9a-f]{64}$'", name="payload_digest"),
        sa.CheckConstraint("envelope_digest ~ '^[0-9a-f]{64}$'", name="envelope_digest"),
        sa.CheckConstraint("schema_version > 0", name="schema_version"),
        sa.ForeignKeyConstraint(["agent_installation_id"], ["agent_installations.agent_installation_id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("operation_identity", name="uq_agent_request_receipts_operation_identity"),
    )
    op.create_table(
        "agent_request_denials",
        sa.Column("denial_id", sa.String(35), primary_key=True),
        sa.Column("certificate_principal", sa.String(64), nullable=False),
        sa.Column("agent_installation_id", sa.String(37), nullable=True),
        sa.Column("error_code", sa.String(32), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("schema_version", sa.SmallInteger(), nullable=False, server_default="1"),
        sa.CheckConstraint("denial_id ~ '^op_[0-9a-f]{32}$'", name="denial_id"),
        sa.CheckConstraint("certificate_principal ~ '^[0-9a-f]{64}$'", name="certificate_principal"),
        sa.CheckConstraint("error_code IN ('INVALID_REQUEST', 'UNAUTHORIZED', 'FORBIDDEN', 'REPLAY_DETECTED', 'REQUEST_EXPIRED')", name="error_code"),
        sa.CheckConstraint("schema_version > 0", name="schema_version"),
        sa.ForeignKeyConstraint(["agent_installation_id"], ["agent_installations.agent_installation_id"], ondelete="RESTRICT"),
    )
    op.create_index(
        "ix_agent_request_denials_certificate_principal_occurred_at",
        "agent_request_denials",
        ["certificate_principal", "occurred_at"],
    )
    op.execute(
        "CREATE TRIGGER trg_agent_request_receipts_append_only "
        "BEFORE UPDATE OR DELETE ON agent_request_receipts "
        "FOR EACH ROW EXECUTE FUNCTION warehouse_vpc_reject_row_change()"
    )
    op.execute(
        "CREATE TRIGGER trg_agent_request_denials_append_only "
        "BEFORE UPDATE OR DELETE ON agent_request_denials "
        "FOR EACH ROW EXECUTE FUNCTION warehouse_vpc_reject_row_change()"
    )


def downgrade() -> None:
    raise RuntimeError("cloud schema downgrades are prohibited; repair forward")
