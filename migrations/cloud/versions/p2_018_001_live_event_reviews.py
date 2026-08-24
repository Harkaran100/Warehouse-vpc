"""Persist append-only scoped Phase 2 event-review labels."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "p2_018_001"
down_revision = "p2_017_001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "live_event_reviews",
        sa.Column("review_operation_id", sa.String(35), primary_key=True),
        sa.Column("event_id", sa.String(36), nullable=False, unique=True),
        sa.Column("evidence_id", sa.String(36), nullable=False),
        sa.Column("organization_id", sa.String(36), nullable=False),
        sa.Column("facility_id", sa.String(36), nullable=False),
        sa.Column("camera_id", sa.String(36), nullable=False),
        sa.Column("configuration_bundle_id", sa.String(36), nullable=False),
        sa.Column("stream_session_id", sa.String(39), nullable=False),
        sa.Column("procedure_id", sa.String(128), nullable=False),
        sa.Column("reviewer_user_id", sa.String(36), nullable=False),
        sa.Column("primary_label", sa.String(16), nullable=False),
        sa.Column("incorrect_cause", sa.String(32), nullable=True),
        sa.Column("note", sa.String(2000), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("schema_version", sa.SmallInteger(), nullable=False, server_default="1"),
        sa.CheckConstraint("review_operation_id ~ '^op_[0-9a-f]{32}$'", name="review_id"),
        sa.CheckConstraint("event_id ~ '^evt_[0-9a-f]{32}$'", name="event_id"),
        sa.CheckConstraint("evidence_id ~ '^evd_[0-9a-f]{32}$'", name="evidence_id"),
        sa.CheckConstraint("camera_id ~ '^cam_[0-9a-f]{32}$'", name="camera_id"),
        sa.CheckConstraint("configuration_bundle_id ~ '^cfg_[0-9a-f]{32}$'", name="bundle_id"),
        sa.CheckConstraint("stream_session_id ~ '^stream_[0-9a-f]{32}$'", name="stream_id"),
        sa.CheckConstraint("reviewer_user_id ~ '^usr_[0-9a-f]{32}$'", name="reviewer_id"),
        sa.CheckConstraint("primary_label IN ('CORRECT', 'INCORRECT')", name="primary_label"),
        sa.CheckConstraint("(primary_label = 'CORRECT' AND incorrect_cause IS NULL) OR (primary_label = 'INCORRECT' AND incorrect_cause IN ('WRONG_BOUNDARY', 'VALID_EXCEPTION', 'NOT_OBSERVABLE', 'MODEL_ERROR'))", name="two_step_label"),
        sa.CheckConstraint("note IS NULL OR (length(btrim(note)) BETWEEN 1 AND 2000 AND note !~ '[[:cntrl:]]' AND note !~ '<' AND note !~ '>')", name="plain_note"),
        sa.CheckConstraint("reviewed_at >= created_at", name="reviewed_order"),
        sa.CheckConstraint("schema_version > 0", name="schema_version"),
        sa.ForeignKeyConstraint(["event_id"], ["event_lifecycle_events.event_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["evidence_id"], ["evidence_manifests.evidence_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["reviewer_user_id"], ["users.user_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["camera_id", "organization_id", "facility_id"], ["cameras.camera_id", "cameras.organization_id", "cameras.facility_id"], ondelete="RESTRICT"),
    )
    op.execute("CREATE TRIGGER trg_live_event_reviews_append_only BEFORE UPDATE OR DELETE ON live_event_reviews FOR EACH ROW EXECUTE FUNCTION warehouse_vpc_reject_row_change()")
    op.create_index("ix_live_event_reviews_scope_camera_procedure", "live_event_reviews", ["organization_id", "facility_id", "camera_id", "procedure_id", "reviewed_at"])


def downgrade() -> None:
    raise RuntimeError("cloud schema downgrades are prohibited; repair forward")
