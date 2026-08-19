"""Authorize and verify bounded agent evidence-object delivery."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "p1_031_001"
down_revision = "p1_030_001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "evidence_manifests",
        sa.Column("verification_failed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "evidence_manifests", sa.Column("verification_failure_code", sa.String(64), nullable=True)
    )
    op.drop_constraint("ck_evidence_manifests_verification_state", "evidence_manifests")
    op.create_check_constraint(
        "verification_state",
        "evidence_manifests",
        "((verification_state = 'PENDING' AND object_version_id IS NULL "
        "AND verified_at IS NULL AND verification_failed_at IS NULL "
        "AND verification_failure_code IS NULL) OR "
        "(verification_state = 'VERIFIED' AND object_version_id IS NOT NULL "
        "AND verified_at IS NOT NULL AND verification_failed_at IS NULL "
        "AND verification_failure_code IS NULL) OR "
        "(verification_state = 'FAILED' AND object_version_id IS NULL "
        "AND verified_at IS NULL AND verification_failed_at IS NOT NULL "
        "AND verification_failure_code IS NOT NULL))",
    )
    op.create_check_constraint(
        "verification_failure_code",
        "evidence_manifests",
        "verification_failure_code IS NULL OR "
        "verification_failure_code ~ '^[A-Z][A-Z0-9_]{0,63}$'",
    )
    op.create_check_constraint(
        "verification_failed_order",
        "evidence_manifests",
        "verification_failed_at IS NULL OR verification_failed_at >= created_at",
    )
    op.create_table(
        "evidence_delivery_receipts",
        sa.Column("outbox_item_id", sa.String(39), primary_key=True),
        sa.Column("organization_id", sa.String(36), nullable=False),
        sa.Column("facility_id", sa.String(36), nullable=False),
        sa.Column("site_agent_id", sa.String(38), nullable=False),
        sa.Column("agent_installation_id", sa.String(37), nullable=False),
        sa.Column("camera_id", sa.String(36), nullable=False),
        sa.Column("event_id", sa.String(36), nullable=False),
        sa.Column("evidence_id", sa.String(36), nullable=False),
        sa.Column("operation_kind", sa.String(32), nullable=False),
        sa.Column("payload_digest", sa.String(64), nullable=False),
        sa.Column("verification_state", sa.String(16), nullable=False),
        sa.Column("object_version_id", sa.String(1024), nullable=True),
        sa.Column("failure_code", sa.String(64), nullable=True),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("schema_version", sa.SmallInteger(), nullable=False, server_default="1"),
        sa.CheckConstraint("outbox_item_id ~ '^outbox_[0-9a-f]{32}$'", name="outbox_item_id"),
        sa.CheckConstraint("event_id ~ '^evt_[0-9a-f]{32}$'", name="event_id"),
        sa.CheckConstraint("evidence_id ~ '^evd_[0-9a-f]{32}$'", name="evidence_id"),
        sa.CheckConstraint("camera_id ~ '^cam_[0-9a-f]{32}$'", name="camera_id"),
        sa.CheckConstraint(
            "operation_kind IN ('EVIDENCE_MANIFEST', 'EVIDENCE_UPLOAD_COMPLETION')",
            name="operation_kind",
        ),
        sa.CheckConstraint("payload_digest ~ '^[0-9a-f]{64}$'", name="payload_digest"),
        sa.CheckConstraint(
            "((operation_kind = 'EVIDENCE_MANIFEST' AND verification_state = 'PENDING' "
            "AND object_version_id IS NULL AND failure_code IS NULL) OR "
            "(operation_kind = 'EVIDENCE_UPLOAD_COMPLETION' AND verification_state = 'VERIFIED' "
            "AND object_version_id IS NOT NULL AND failure_code IS NULL) OR "
            "(operation_kind = 'EVIDENCE_UPLOAD_COMPLETION' AND verification_state = 'FAILED' "
            "AND object_version_id IS NULL AND failure_code IS NOT NULL))",
            name="receipt_state",
        ),
        sa.CheckConstraint(
            "object_version_id IS NULL OR (length(object_version_id) BETWEEN 1 AND 1024 "
            "AND object_version_id !~ '[[:cntrl:]]')",
            name="object_version_id",
        ),
        sa.CheckConstraint(
            "failure_code IS NULL OR failure_code ~ '^[A-Z][A-Z0-9_]{0,63}$'",
            name="failure_code",
        ),
        sa.CheckConstraint("schema_version > 0", name="schema_version"),
        sa.ForeignKeyConstraint(["outbox_item_id"], ["idempotency_receipts.outbox_item_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["agent_installation_id", "organization_id", "facility_id", "site_agent_id"],
            ["agent_installations.agent_installation_id", "agent_installations.organization_id", "agent_installations.facility_id", "agent_installations.site_agent_id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["camera_id", "organization_id", "facility_id"],
            ["cameras.camera_id", "cameras.organization_id", "cameras.facility_id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["event_id", "organization_id", "facility_id", "site_agent_id", "agent_installation_id", "camera_id"],
            ["event_lifecycle_events.event_id", "event_lifecycle_events.organization_id", "event_lifecycle_events.facility_id", "event_lifecycle_events.site_agent_id", "event_lifecycle_events.agent_installation_id", "event_lifecycle_events.camera_id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["evidence_id", "organization_id", "facility_id"],
            ["evidence_manifests.evidence_id", "evidence_manifests.organization_id", "evidence_manifests.facility_id"],
            ondelete="RESTRICT",
        ),
    )
    op.execute(
        "CREATE TRIGGER trg_evidence_delivery_receipts_append_only "
        "BEFORE UPDATE OR DELETE ON evidence_delivery_receipts "
        "FOR EACH ROW EXECUTE FUNCTION warehouse_vpc_reject_row_change()"
    )
    op.drop_constraint("ck_event_lifecycle_events_evidence_status", "event_lifecycle_events")
    op.create_check_constraint(
        "evidence_status",
        "event_lifecycle_events",
        "evidence_status IN ('AWAITING_EVIDENCE', 'VERIFIED', 'FAILED')",
    )
    op.drop_constraint("ck_event_lifecycle_receipts_evidence_status", "event_lifecycle_receipts")
    op.create_check_constraint(
        "evidence_status",
        "event_lifecycle_receipts",
        "evidence_status IN ('AWAITING_EVIDENCE', 'VERIFIED', 'FAILED')",
    )
    op.execute("DROP TRIGGER trg_event_lifecycle_events_forward ON event_lifecycle_events")
    op.execute(
        """CREATE OR REPLACE FUNCTION warehouse_vpc_require_forward_event_transition()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF NEW.transition_version <= OLD.transition_version AND NOT
               (NEW.transition_version = OLD.transition_version AND
                NEW.lifecycle_status = OLD.lifecycle_status AND
                NEW.evidence_status IS DISTINCT FROM OLD.evidence_status) THEN
                RAISE EXCEPTION 'event lifecycle transition must move forward'
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            IF NOT (
                NEW.evidence_status = OLD.evidence_status OR
                (OLD.evidence_status = 'AWAITING_EVIDENCE' AND
                 NEW.evidence_status IN ('VERIFIED', 'FAILED')) OR
                (OLD.evidence_status = 'FAILED' AND NEW.evidence_status = 'VERIFIED')
            ) THEN
                RAISE EXCEPTION 'event evidence state transition is invalid'
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            RETURN NEW;
        END;
        $$"""
    )
    op.execute(
        """CREATE TRIGGER trg_event_lifecycle_events_forward
        BEFORE UPDATE ON event_lifecycle_events
        FOR EACH ROW EXECUTE FUNCTION warehouse_vpc_require_forward_event_transition()"""
    )
    op.execute(
        """CREATE OR REPLACE FUNCTION warehouse_vpc_guard_evidence_manifest_transition()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF OLD.verification_state = 'VERIFIED' AND (
                NEW.verification_state IS DISTINCT FROM OLD.verification_state OR
                NEW.object_version_id IS DISTINCT FROM OLD.object_version_id OR
                NEW.verified_at IS DISTINCT FROM OLD.verified_at OR
                NEW.verification_failed_at IS DISTINCT FROM OLD.verification_failed_at OR
                NEW.verification_failure_code IS DISTINCT FROM OLD.verification_failure_code
            ) THEN
                RAISE EXCEPTION 'verified evidence identity cannot change'
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            IF OLD.verification_state = 'FAILED' AND (
                NEW.verification_state IS DISTINCT FROM OLD.verification_state OR
                NEW.object_version_id IS DISTINCT FROM OLD.object_version_id OR
                NEW.verified_at IS DISTINCT FROM OLD.verified_at OR
                NEW.verification_failed_at IS DISTINCT FROM OLD.verification_failed_at OR
                NEW.verification_failure_code IS DISTINCT FROM OLD.verification_failure_code
            ) THEN
                RAISE EXCEPTION 'failed evidence verification cannot change'
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            IF OLD.verification_state = 'PENDING'
               AND NEW.verification_state NOT IN ('PENDING', 'VERIFIED', 'FAILED') THEN
                RAISE EXCEPTION 'invalid evidence verification transition'
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            IF NEW.deletion_state = OLD.deletion_state THEN
                IF NEW.deletion_requested_at IS DISTINCT FROM OLD.deletion_requested_at OR
                   NEW.deleted_at IS DISTINCT FROM OLD.deleted_at OR
                   NEW.last_deletion_failure_code IS DISTINCT FROM OLD.last_deletion_failure_code
                THEN
                    RAISE EXCEPTION 'deletion fields require a lifecycle transition'
                        USING ERRCODE = 'integrity_constraint_violation';
                END IF;
            ELSIF NOT (
                (OLD.deletion_state = 'RETAINED' AND NEW.deletion_state = 'DUE') OR
                (OLD.deletion_state = 'DUE' AND NEW.deletion_state = 'DELETING') OR
                (OLD.deletion_state = 'DELETING' AND NEW.deletion_state IN ('DELETED', 'FAILED')) OR
                (OLD.deletion_state = 'FAILED' AND NEW.deletion_state = 'DELETING')
            ) THEN
                RAISE EXCEPTION 'invalid evidence deletion transition'
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            IF OLD.deletion_state = 'RETAINED' AND NEW.deletion_state = 'DUE'
               AND NEW.object_retain_until > clock_timestamp() THEN
                RAISE EXCEPTION 'evidence cannot become due before retention expires'
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            RETURN NEW;
        END;
        $$"""
    )


def downgrade() -> None:
    raise RuntimeError("cloud schema downgrades are prohibited; repair forward")
