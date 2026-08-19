"""Allow revoked credential history and one current credential per camera."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "p1_028_001"
down_revision = "p1_027_001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint(
        op.f("ck_camera_credentials_status"), "camera_credentials", type_="check"
    )
    op.create_check_constraint(
        "status", "camera_credentials", "status IN ('ACTIVE', 'REVOKED')"
    )
    op.drop_constraint(
        "uq_camera_credentials_camera_scope", "camera_credentials", type_="unique"
    )
    op.create_index(
        "uq_camera_credentials_active_camera_scope",
        "camera_credentials",
        ["camera_id", "organization_id", "facility_id"],
        unique=True,
        postgresql_where=sa.text("status = 'ACTIVE'"),
    )


def downgrade() -> None:
    raise RuntimeError("cloud schema downgrades are prohibited; repair forward")
