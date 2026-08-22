"""Allow fixed-retention manifest cleanup after immutable delivery receipts exist."""

from __future__ import annotations

from alembic import op

revision = "p1_039_001"
down_revision = "p1_036a_001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Receipts are append-only audit/idempotency history.  They retain opaque
    # evidence identities but must not prevent the documented 12-month purge of
    # object metadata from the authoritative manifest.
    # P1-031 created this composite foreign key without an explicit name.
    # PostgreSQL consequently generates (and truncates) the physical name, so
    # resolve the one constraint by its reviewed source and target tables.
    # Failing closed on a missing or ambiguous constraint protects receipt
    # history from an accidental broad schema change.
    op.execute(
        """
        DO $$
        DECLARE
            receipt_manifest_fk text;
        BEGIN
            SELECT source.constraint_name
            INTO STRICT receipt_manifest_fk
            FROM information_schema.referential_constraints AS reference
            JOIN information_schema.table_constraints AS source
              ON source.constraint_catalog = reference.constraint_catalog
             AND source.constraint_schema = reference.constraint_schema
             AND source.constraint_name = reference.constraint_name
            JOIN information_schema.table_constraints AS target
              ON target.constraint_catalog = reference.unique_constraint_catalog
             AND target.constraint_schema = reference.unique_constraint_schema
             AND target.constraint_name = reference.unique_constraint_name
            WHERE source.table_schema = current_schema()
              AND source.table_name = 'evidence_delivery_receipts'
              AND target.table_schema = current_schema()
              AND target.table_name = 'evidence_manifests';

            EXECUTE format(
                'ALTER TABLE evidence_delivery_receipts DROP CONSTRAINT %I',
                receipt_manifest_fk
            );
        END $$;
        """
    )


def downgrade() -> None:
    raise RuntimeError("cloud schema downgrades are prohibited; repair forward")
