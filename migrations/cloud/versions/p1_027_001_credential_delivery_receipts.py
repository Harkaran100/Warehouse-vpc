"""Pin one protected credential-delivery operation to one secret version."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from cryptography import x509
from cryptography.hazmat.primitives import hashes

revision = "p1_027_001"
down_revision = "p1_026_001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "agent_device_certificates",
        sa.Column("certificate_sha256", sa.String(64), nullable=True),
    )
    op.create_unique_constraint(
        "uq_agent_device_certificates_certificate_sha256",
        "agent_device_certificates",
        ["certificate_sha256"],
    )
    op.create_check_constraint(
        "certificate_sha256",
        "agent_device_certificates",
        "certificate_sha256 IS NULL OR certificate_sha256 ~ '^[0-9a-f]{64}$'",
    )
    _backfill_certificate_fingerprints()
    op.create_table(
        "credential_delivery_receipts",
        sa.Column("operation_identity", sa.String(39), primary_key=True),
        sa.Column("agent_installation_id", sa.String(37), nullable=False),
        sa.Column("organization_id", sa.String(36), nullable=False),
        sa.Column("facility_id", sa.String(36), nullable=False),
        sa.Column("credential_id", sa.String(37), nullable=False),
        sa.Column("credential_version", sa.Integer(), nullable=False),
        sa.Column("camera_id", sa.String(36), nullable=False),
        sa.Column("secret_reference", sa.String(2048), nullable=False),
        sa.Column("secret_version_reference", sa.String(256), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("schema_version", sa.SmallInteger(), nullable=False, server_default="1"),
        sa.CheckConstraint("operation_identity ~ '^op_[0-9a-f]{32}$'", name="operation_identity"),
        sa.CheckConstraint("credential_id ~ '^cred_[0-9a-f]{32}$'", name="credential_id"),
        sa.CheckConstraint("camera_id ~ '^cam_[0-9a-f]{32}$'", name="camera_id"),
        sa.CheckConstraint("credential_version > 0", name="credential_version"),
        sa.CheckConstraint("length(btrim(secret_reference)) BETWEEN 1 AND 2048", name="secret_reference"),
        sa.CheckConstraint("length(btrim(secret_version_reference)) BETWEEN 1 AND 256", name="secret_version_reference"),
        sa.ForeignKeyConstraint(["agent_installation_id"], ["agent_installations.agent_installation_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["credential_id", "organization_id", "facility_id"],
            ["camera_credentials.credential_id", "camera_credentials.organization_id", "camera_credentials.facility_id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["camera_id", "organization_id", "facility_id"],
            ["cameras.camera_id", "cameras.organization_id", "cameras.facility_id"],
            ondelete="RESTRICT",
        ),
    )


def _backfill_certificate_fingerprints() -> None:
    """Populate public fingerprints for certificates persisted before P1-027.

    Old malformed test fixtures intentionally remain unbound and fail closed at
    the HTTPS boundary; real P1-issued certificates are validated before their
    fingerprint is recorded.
    """

    bind = op.get_bind()
    rows = bind.execute(
        sa.text(
            """SELECT certificates.certificate_principal,
                      COALESCE(challenges.device_certificate, rotations.new_device_certificate)
                         AS certificate_pem
               FROM agent_device_certificates AS certificates
               LEFT JOIN pairing_challenges AS challenges
                 ON challenges.certificate_principal = certificates.certificate_principal
               LEFT JOIN agent_trust_operations AS rotations
                 ON rotations.new_certificate_principal = certificates.certificate_principal"""
        )
    ).mappings()
    for row in rows:
        certificate_pem = row["certificate_pem"]
        if not isinstance(certificate_pem, str):
            continue
        try:
            certificate = x509.load_pem_x509_certificate(certificate_pem.encode("ascii"))
        except (TypeError, ValueError):
            continue
        bind.execute(
            sa.text(
                """UPDATE agent_device_certificates
                   SET certificate_sha256 = :certificate_sha256
                   WHERE certificate_principal = :certificate_principal"""
            ),
            {
                "certificate_sha256": certificate.fingerprint(hashes.SHA256()).hex(),
                "certificate_principal": row["certificate_principal"],
            },
        )


def downgrade() -> None:
    raise RuntimeError("cloud schema downgrades are prohibited; repair forward")
