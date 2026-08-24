"""Persist P2-016's bounded current clock-safety fact."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "p2_016_001"
down_revision = "p2_008_001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "camera_operation_current",
        sa.Column("clock_safety", sa.String(length=16), nullable=False, server_default="TRUSTED"),
    )
    op.create_check_constraint(
        "ck_camera_operation_current_clock_safety",
        "camera_operation_current",
        "clock_safety IN ('TRUSTED', 'UNTRUSTED')",
    )
    op.alter_column("camera_operation_current", "clock_safety", server_default=None)


def downgrade() -> None:
    op.drop_constraint("ck_camera_operation_current_clock_safety", "camera_operation_current")
    op.drop_column("camera_operation_current", "clock_safety")
