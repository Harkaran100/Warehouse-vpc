"""Add scoped evidence-object and fixed-retention foundations.

Revision ID: p1_011_001
Revises: p1_010_001
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "p1_011_001"
down_revision = "p1_010_001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "retention_policies",
        sa.Column("organization_id", sa.String(36), primary_key=True),
        sa.Column("policy_mode", sa.String(24), nullable=False, server_default="FIXED_PHASE_1"),
        sa.Column("event_clip_days", sa.SmallInteger(), nullable=False, server_default="30"),
        sa.Column("setup_snapshot_days", sa.SmallInteger(), nullable=False, server_default="30"),
        sa.Column(
            "evidence_metadata_months", sa.SmallInteger(), nullable=False, server_default="12"
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column("schema_version", sa.SmallInteger(), nullable=False, server_default="1"),
        sa.CheckConstraint("policy_mode = 'FIXED_PHASE_1'", name="policy_mode"),
        sa.CheckConstraint("event_clip_days = 30", name="event_clip_days"),
        sa.CheckConstraint("setup_snapshot_days = 30", name="setup_snapshot_days"),
        sa.CheckConstraint("evidence_metadata_months = 12", name="evidence_metadata_months"),
        sa.CheckConstraint("schema_version > 0", name="schema_version"),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.organization_id"],
            name="fk_retention_policies_organization_id_organizations",
            ondelete="RESTRICT",
        ),
    )
    op.execute(
        """CREATE TRIGGER trg_retention_policies_immutable
        BEFORE UPDATE ON retention_policies
        FOR EACH ROW EXECUTE FUNCTION warehouse_vpc_reject_immutable_columns(
            'organization_id', 'policy_mode', 'event_clip_days', 'setup_snapshot_days',
            'evidence_metadata_months', 'created_at', 'schema_version'
        )"""
    )

    op.create_table(
        "evidence_manifests",
        sa.Column("evidence_id", sa.String(36), primary_key=True),
        sa.Column("organization_id", sa.String(36), nullable=False),
        sa.Column("facility_id", sa.String(36), nullable=False),
        sa.Column("camera_id", sa.String(36), nullable=False),
        sa.Column("object_kind", sa.String(32), nullable=False),
        sa.Column("object_key", sa.String(255), nullable=False),
        sa.Column("media_type", sa.String(64), nullable=False),
        sa.Column("expected_byte_size", sa.BigInteger(), nullable=False),
        sa.Column("expected_sha256", sa.String(64), nullable=False),
        sa.Column("verification_state", sa.String(16), nullable=False, server_default="PENDING"),
        sa.Column("object_version_id", sa.String(1024), nullable=True),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("object_retain_until", sa.DateTime(timezone=True), nullable=False),
        sa.Column("metadata_retain_until", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deletion_state", sa.String(24), nullable=False, server_default="RETAINED"),
        sa.Column("deletion_requested_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_deletion_failure_code", sa.String(64), nullable=True),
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
        sa.CheckConstraint("evidence_id ~ '^evd_[0-9a-f]{32}$'", name="evidence_id"),
        sa.CheckConstraint("object_kind IN ('EVENT_CLIP', 'SETUP_SNAPSHOT')", name="object_kind"),
        sa.CheckConstraint(
            "object_key = 'evidence/v1/' || organization_id || '/' || facility_id || '/' || "
            "camera_id || '/' || evidence_id",
            name="object_key",
        ),
        sa.CheckConstraint(
            "((object_kind = 'EVENT_CLIP' AND media_type = 'video/mp4' "
            "AND expected_byte_size BETWEEN 1 AND 262144000) OR "
            "(object_kind = 'SETUP_SNAPSHOT' AND media_type IN ('image/jpeg', 'image/png') "
            "AND expected_byte_size BETWEEN 1 AND 20971520))",
            name="kind_media_size",
        ),
        sa.CheckConstraint("expected_sha256 ~ '^[0-9a-f]{64}$'", name="expected_sha256"),
        sa.CheckConstraint(
            "((verification_state = 'PENDING' AND object_version_id IS NULL "
            "AND verified_at IS NULL) OR "
            "(verification_state = 'VERIFIED' AND object_version_id IS NOT NULL "
            "AND verified_at IS NOT NULL))",
            name="verification_state",
        ),
        sa.CheckConstraint(
            "object_version_id IS NULL OR (length(object_version_id) BETWEEN 1 AND 1024 "
            "AND object_version_id !~ '[[:cntrl:]]')",
            name="object_version_id",
        ),
        sa.CheckConstraint(
            "object_retain_until = created_at + INTERVAL '30 days'",
            name="object_retention",
        ),
        sa.CheckConstraint(
            "metadata_retain_until = created_at + INTERVAL '12 months'",
            name="metadata_retention",
        ),
        sa.CheckConstraint(
            "deletion_state IN ('RETAINED', 'DUE', 'DELETING', 'DELETED', 'FAILED')",
            name="deletion_state",
        ),
        sa.CheckConstraint(
            "((deletion_state IN ('RETAINED', 'DUE') AND deletion_requested_at IS NULL "
            "AND deleted_at IS NULL AND last_deletion_failure_code IS NULL) OR "
            "(deletion_state = 'DELETING' AND deletion_requested_at IS NOT NULL "
            "AND deleted_at IS NULL AND last_deletion_failure_code IS NULL) OR "
            "(deletion_state = 'DELETED' AND deletion_requested_at IS NOT NULL "
            "AND deleted_at IS NOT NULL AND last_deletion_failure_code IS NULL) OR "
            "(deletion_state = 'FAILED' AND deletion_requested_at IS NOT NULL "
            "AND deleted_at IS NULL AND last_deletion_failure_code IS NOT NULL))",
            name="deletion_state_fields",
        ),
        sa.CheckConstraint(
            "last_deletion_failure_code IS NULL OR "
            "last_deletion_failure_code ~ '^[A-Z][A-Z0-9_]{0,63}$'",
            name="deletion_failure_code",
        ),
        sa.CheckConstraint(
            "verified_at IS NULL OR verified_at >= created_at", name="verified_order"
        ),
        sa.CheckConstraint(
            "deletion_requested_at IS NULL OR deletion_requested_at >= created_at",
            name="deletion_requested_order",
        ),
        sa.CheckConstraint(
            "deleted_at IS NULL OR deleted_at >= deletion_requested_at", name="deleted_order"
        ),
        sa.CheckConstraint("schema_version > 0", name="schema_version"),
        sa.CheckConstraint("updated_at >= created_at", name="timestamp_order"),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["retention_policies.organization_id"],
            name="fk_evidence_manifests_organization_id_retention_policies",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "facility_id"],
            ["facilities.organization_id", "facilities.facility_id"],
            name="fk_evidence_manifests_organization_id_facility_id_facilities",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["camera_id", "organization_id", "facility_id"],
            ["cameras.camera_id", "cameras.organization_id", "cameras.facility_id"],
            name="fk_evidence_manifests_camera_id_organization_id_facilit_d830",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("object_key", name="uq_evidence_manifests_object_key"),
        sa.UniqueConstraint(
            "evidence_id",
            "organization_id",
            "facility_id",
            name="uq_evidence_manifests_evidence_id_organization_id_facility_id",
        ),
    )
    op.execute(
        """CREATE TRIGGER trg_evidence_manifests_immutable
        BEFORE UPDATE ON evidence_manifests
        FOR EACH ROW EXECUTE FUNCTION warehouse_vpc_reject_immutable_columns(
            'evidence_id', 'organization_id', 'facility_id', 'camera_id', 'object_kind',
            'object_key', 'media_type', 'expected_byte_size', 'expected_sha256',
            'object_retain_until', 'metadata_retain_until', 'created_at', 'schema_version'
        )"""
    )
    op.execute(
        """CREATE FUNCTION warehouse_vpc_guard_evidence_manifest_transition()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF OLD.verification_state = 'VERIFIED' AND (
                NEW.verification_state IS DISTINCT FROM OLD.verification_state OR
                NEW.object_version_id IS DISTINCT FROM OLD.object_version_id OR
                NEW.verified_at IS DISTINCT FROM OLD.verified_at
            ) THEN
                RAISE EXCEPTION 'verified evidence identity cannot change'
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            IF OLD.verification_state = 'PENDING'
               AND NEW.verification_state NOT IN ('PENDING', 'VERIFIED') THEN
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
    op.execute(
        """CREATE TRIGGER trg_evidence_manifests_transition
        BEFORE UPDATE ON evidence_manifests
        FOR EACH ROW EXECUTE FUNCTION warehouse_vpc_guard_evidence_manifest_transition()"""
    )
    op.execute(
        """CREATE FUNCTION warehouse_vpc_guard_evidence_manifest_delete()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF OLD.metadata_retain_until > clock_timestamp()
               OR OLD.deletion_state <> 'DELETED' THEN
                RAISE EXCEPTION 'evidence metadata retention has not completed'
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            RETURN OLD;
        END;
        $$"""
    )
    op.execute(
        """CREATE TRIGGER trg_evidence_manifests_retained_delete
        BEFORE DELETE ON evidence_manifests
        FOR EACH ROW EXECUTE FUNCTION warehouse_vpc_guard_evidence_manifest_delete()"""
    )
    op.create_index(
        "ix_evidence_manifests_scope_retain_until",
        "evidence_manifests",
        ["organization_id", "facility_id", "object_retain_until"],
    )
    op.create_index(
        "ix_evidence_manifests_deletion_retain_until",
        "evidence_manifests",
        ["deletion_state", "object_retain_until"],
    )


def downgrade() -> None:
    raise RuntimeError("cloud schema downgrades are prohibited; repair forward")
