"""Canonical SQLAlchemy Core metadata for the Phase 1 cloud foundation."""

from __future__ import annotations

from typing import Any

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_N_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

metadata = sa.MetaData(naming_convention=NAMING_CONVENTION)


def _opaque_id(column: str, prefix: str, hexadecimal_characters: int = 32) -> str:
    """Return a PostgreSQL constraint for one ratified opaque identity."""

    return f"{column} ~ '^{prefix}[0-9a-f]{{{hexadecimal_characters}}}$'"


def _record_columns(*, mutable: bool = True) -> tuple[sa.Column[Any], ...]:
    columns: list[sa.Column[Any]] = [
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
    ]
    if mutable:
        columns.append(
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.text("CURRENT_TIMESTAMP"),
            )
        )
    columns.append(
        sa.Column("schema_version", sa.SmallInteger(), nullable=False, server_default="1")
    )
    return tuple(columns)


organizations = sa.Table(
    "organizations",
    metadata,
    sa.Column("organization_id", sa.String(36), primary_key=True),
    sa.Column("display_name", sa.String(200), nullable=False),
    *_record_columns(),
    sa.CheckConstraint(_opaque_id("organization_id", "org_"), name="organization_id"),
    sa.CheckConstraint("length(btrim(display_name)) BETWEEN 1 AND 200", name="display_name"),
    sa.CheckConstraint("schema_version > 0", name="schema_version"),
    sa.CheckConstraint("updated_at >= created_at", name="timestamp_order"),
)

users = sa.Table(
    "users",
    metadata,
    sa.Column("user_id", sa.String(36), primary_key=True),
    sa.Column("identity_provider_issuer", sa.String(512), nullable=False),
    sa.Column("identity_provider_subject", sa.String(255), nullable=False),
    sa.Column("status", sa.String(16), nullable=False, server_default="ACTIVE"),
    *_record_columns(),
    sa.CheckConstraint(_opaque_id("user_id", "usr_"), name="user_id"),
    sa.CheckConstraint(
        "length(btrim(identity_provider_issuer)) BETWEEN 1 AND 512",
        name="identity_provider_issuer",
    ),
    sa.CheckConstraint(
        "length(btrim(identity_provider_subject)) BETWEEN 1 AND 255",
        name="identity_provider_subject",
    ),
    sa.CheckConstraint("status IN ('ACTIVE', 'DISABLED')", name="status"),
    sa.CheckConstraint("schema_version > 0", name="schema_version"),
    sa.CheckConstraint("updated_at >= created_at", name="timestamp_order"),
    sa.UniqueConstraint(
        "identity_provider_issuer",
        "identity_provider_subject",
        name="uq_users_identity_provider",
    ),
)

facilities = sa.Table(
    "facilities",
    metadata,
    sa.Column("facility_id", sa.String(36), primary_key=True),
    sa.Column("organization_id", sa.String(36), nullable=False),
    sa.Column("display_name", sa.String(200), nullable=False),
    sa.Column("time_zone", sa.String(255), nullable=False),
    *_record_columns(),
    sa.CheckConstraint(_opaque_id("facility_id", "fac_"), name="facility_id"),
    sa.CheckConstraint("length(btrim(display_name)) BETWEEN 1 AND 200", name="display_name"),
    sa.CheckConstraint("length(btrim(time_zone)) BETWEEN 1 AND 255", name="time_zone"),
    sa.CheckConstraint("schema_version > 0", name="schema_version"),
    sa.CheckConstraint("updated_at >= created_at", name="timestamp_order"),
    sa.ForeignKeyConstraint(
        ["organization_id"],
        ["organizations.organization_id"],
        ondelete="RESTRICT",
    ),
    sa.UniqueConstraint("organization_id", "facility_id"),
)

organization_memberships = sa.Table(
    "organization_memberships",
    metadata,
    sa.Column("organization_id", sa.String(36), primary_key=True),
    sa.Column("user_id", sa.String(36), primary_key=True),
    sa.Column("status", sa.String(16), nullable=False, server_default="ACTIVE"),
    *_record_columns(),
    sa.CheckConstraint("status IN ('ACTIVE', 'REVOKED')", name="status"),
    sa.CheckConstraint("schema_version > 0", name="schema_version"),
    sa.CheckConstraint("updated_at >= created_at", name="timestamp_order"),
    sa.ForeignKeyConstraint(
        ["organization_id"],
        ["organizations.organization_id"],
        ondelete="RESTRICT",
    ),
    sa.ForeignKeyConstraint(["user_id"], ["users.user_id"], ondelete="RESTRICT"),
)

organization_role_assignments = sa.Table(
    "organization_role_assignments",
    metadata,
    sa.Column("organization_id", sa.String(36), primary_key=True),
    sa.Column("user_id", sa.String(36), primary_key=True),
    sa.Column(
        "role",
        sa.String(32),
        primary_key=True,
        server_default="ORGANIZATION_ADMINISTRATOR",
    ),
    *_record_columns(mutable=False),
    sa.CheckConstraint("role = 'ORGANIZATION_ADMINISTRATOR'", name="role"),
    sa.CheckConstraint("schema_version > 0", name="schema_version"),
    sa.ForeignKeyConstraint(
        ["organization_id", "user_id"],
        [
            "organization_memberships.organization_id",
            "organization_memberships.user_id",
        ],
        name="fk_org_roles_membership",
        ondelete="RESTRICT",
    ),
)

facility_role_assignments = sa.Table(
    "facility_role_assignments",
    metadata,
    sa.Column("organization_id", sa.String(36), primary_key=True),
    sa.Column("facility_id", sa.String(36), primary_key=True),
    sa.Column("user_id", sa.String(36), primary_key=True),
    sa.Column(
        "role",
        sa.String(32),
        primary_key=True,
        server_default="SITE_ADMINISTRATOR",
    ),
    *_record_columns(mutable=False),
    sa.CheckConstraint("role = 'SITE_ADMINISTRATOR'", name="role"),
    sa.CheckConstraint("schema_version > 0", name="schema_version"),
    sa.ForeignKeyConstraint(
        ["organization_id", "facility_id"],
        ["facilities.organization_id", "facilities.facility_id"],
        name="fk_facility_roles_facility",
        ondelete="RESTRICT",
    ),
    sa.ForeignKeyConstraint(
        ["organization_id", "user_id"],
        [
            "organization_memberships.organization_id",
            "organization_memberships.user_id",
        ],
        name="fk_facility_roles_membership",
        ondelete="RESTRICT",
    ),
)

user_invitations = sa.Table(
    "user_invitations",
    metadata,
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
    *_record_columns(),
    sa.CheckConstraint(_opaque_id("invitation_id", "inv_"), name="invitation_id"),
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
    sa.CheckConstraint("revoked_at IS NULL OR revoked_at >= created_at", name="revoked_order"),
    sa.CheckConstraint("schema_version > 0", name="schema_version"),
    sa.CheckConstraint("updated_at >= created_at", name="timestamp_order"),
    sa.ForeignKeyConstraint(
        ["organization_id"],
        ["organizations.organization_id"],
        ondelete="RESTRICT",
    ),
    sa.ForeignKeyConstraint(
        ["organization_id", "facility_id"],
        ["facilities.organization_id", "facilities.facility_id"],
        ondelete="RESTRICT",
    ),
    sa.ForeignKeyConstraint(["invited_user_id"], ["users.user_id"], ondelete="RESTRICT"),
    sa.ForeignKeyConstraint(["created_by_user_id"], ["users.user_id"], ondelete="RESTRICT"),
)

site_agents = sa.Table(
    "site_agents",
    metadata,
    sa.Column("site_agent_id", sa.String(38), primary_key=True),
    sa.Column("organization_id", sa.String(36), nullable=False),
    sa.Column("facility_id", sa.String(36), nullable=False),
    sa.Column("display_name", sa.String(200), nullable=False),
    *_record_columns(),
    sa.CheckConstraint(_opaque_id("site_agent_id", "agent_"), name="site_agent_id"),
    sa.CheckConstraint("length(btrim(display_name)) BETWEEN 1 AND 200", name="display_name"),
    sa.CheckConstraint("schema_version > 0", name="schema_version"),
    sa.CheckConstraint("updated_at >= created_at", name="timestamp_order"),
    sa.ForeignKeyConstraint(
        ["organization_id", "facility_id"],
        ["facilities.organization_id", "facilities.facility_id"],
        ondelete="RESTRICT",
    ),
    sa.UniqueConstraint("site_agent_id", "organization_id", "facility_id"),
)

agent_installations = sa.Table(
    "agent_installations",
    metadata,
    sa.Column("agent_installation_id", sa.String(37), primary_key=True),
    sa.Column("organization_id", sa.String(36), nullable=True),
    sa.Column("facility_id", sa.String(36), nullable=True),
    sa.Column("site_agent_id", sa.String(38), nullable=True),
    sa.Column("pairing_state", sa.String(24), nullable=False, server_default="UNPAIRED"),
    *_record_columns(),
    sa.CheckConstraint(
        _opaque_id("agent_installation_id", "inst_"),
        name="agent_installation_id",
    ),
    sa.CheckConstraint(
        "pairing_state IN ('UNPAIRED', 'PAIRING_PENDING', 'PAIRED', "
        "'EXPIRED', 'REVOKED', 'ROTATION_REQUIRED')",
        name="pairing_state",
    ),
    sa.CheckConstraint(
        "((pairing_state IN ('UNPAIRED', 'PAIRING_PENDING') "
        "AND organization_id IS NULL AND facility_id IS NULL AND site_agent_id IS NULL) "
        "OR (pairing_state IN ('PAIRED', 'EXPIRED', 'REVOKED', 'ROTATION_REQUIRED') "
        "AND organization_id IS NOT NULL AND facility_id IS NOT NULL "
        "AND site_agent_id IS NOT NULL))",
        name="scope_matches_pairing_state",
    ),
    sa.CheckConstraint("schema_version > 0", name="schema_version"),
    sa.CheckConstraint("updated_at >= created_at", name="timestamp_order"),
    sa.ForeignKeyConstraint(
        ["site_agent_id", "organization_id", "facility_id"],
        ["site_agents.site_agent_id", "site_agents.organization_id", "site_agents.facility_id"],
        ondelete="RESTRICT",
    ),
    sa.UniqueConstraint(
        "agent_installation_id",
        "organization_id",
        "facility_id",
        "site_agent_id",
        name="uq_agent_installations_complete_scope",
    ),
)

cameras = sa.Table(
    "cameras",
    metadata,
    sa.Column("camera_id", sa.String(36), primary_key=True),
    sa.Column("organization_id", sa.String(36), nullable=False),
    sa.Column("facility_id", sa.String(36), nullable=False),
    sa.Column("display_name", sa.String(200), nullable=False),
    sa.Column("time_zone", sa.String(255), nullable=False),
    sa.Column("frame_width", sa.Integer(), nullable=True),
    sa.Column("frame_height", sa.Integer(), nullable=True),
    sa.Column("status", sa.String(16), nullable=False, server_default="REGISTERED"),
    *_record_columns(),
    sa.CheckConstraint(_opaque_id("camera_id", "cam_"), name="camera_id"),
    sa.CheckConstraint("length(btrim(display_name)) BETWEEN 1 AND 200", name="display_name"),
    sa.CheckConstraint("length(btrim(time_zone)) BETWEEN 1 AND 255", name="time_zone"),
    sa.CheckConstraint(
        "((frame_width IS NULL AND frame_height IS NULL) OR "
        "(frame_width IS NOT NULL AND frame_height IS NOT NULL "
        "AND frame_width BETWEEN 1 AND 16384 AND frame_height BETWEEN 1 AND 16384))",
        name="frame_dimensions",
    ),
    sa.CheckConstraint("status IN ('REGISTERED', 'PAUSED', 'RETIRED')", name="status"),
    sa.CheckConstraint("schema_version > 0", name="schema_version"),
    sa.CheckConstraint("updated_at >= created_at", name="timestamp_order"),
    sa.ForeignKeyConstraint(
        ["organization_id", "facility_id"],
        ["facilities.organization_id", "facilities.facility_id"],
        ondelete="RESTRICT",
    ),
    sa.UniqueConstraint("camera_id", "organization_id", "facility_id"),
)

audit_records = sa.Table(
    "audit_records",
    metadata,
    sa.Column("operation_id", sa.String(35), primary_key=True),
    sa.Column("organization_id", sa.String(36), nullable=False),
    sa.Column("facility_id", sa.String(36), nullable=True),
    sa.Column("actor_user_id", sa.String(36), nullable=False),
    sa.Column("action", sa.String(64), nullable=False),
    sa.Column("resource_type", sa.String(64), nullable=False),
    sa.Column("resource_id", sa.String(70), nullable=False),
    sa.Column("result", sa.String(24), nullable=False),
    sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
    *_record_columns(mutable=False),
    sa.CheckConstraint(_opaque_id("operation_id", "op_"), name="operation_id"),
    sa.CheckConstraint(
        "action ~ '^[a-z][a-z0-9]*([._-][a-z0-9]+)*$'",
        name="action",
    ),
    sa.CheckConstraint(
        "resource_type ~ '^[a-z][a-z0-9]*([._-][a-z0-9]+)*$'",
        name="resource_type",
    ),
    sa.CheckConstraint(
        "resource_id ~ '^((org|fac|usr|inv|cam|cred|cfg|run|stream|occ|evt|evd|msg|corr)_"
        "[0-9a-f]{32}|(agent|inst|outbox|op|nintent|nattempt|naction|dest)_[0-9a-f]{32}|"
        "asset_[0-9a-f]{64})$'",
        name="resource_id",
    ),
    sa.CheckConstraint("result IN ('SUCCEEDED', 'DENIED', 'FAILED')", name="result"),
    sa.CheckConstraint("schema_version > 0", name="schema_version"),
    sa.ForeignKeyConstraint(
        ["organization_id"],
        ["organizations.organization_id"],
        ondelete="RESTRICT",
    ),
    sa.ForeignKeyConstraint(["actor_user_id"], ["users.user_id"], ondelete="RESTRICT"),
    sa.ForeignKeyConstraint(
        ["organization_id", "facility_id"],
        ["facilities.organization_id", "facilities.facility_id"],
        ondelete="RESTRICT",
    ),
)

idempotency_receipts = sa.Table(
    "idempotency_receipts",
    metadata,
    sa.Column("outbox_item_id", sa.String(39), primary_key=True),
    sa.Column("scope_kind", sa.String(24), nullable=False),
    sa.Column("organization_id", sa.String(36), nullable=False),
    sa.Column("facility_id", sa.String(36), nullable=False),
    sa.Column("site_agent_id", sa.String(38), nullable=True),
    sa.Column("agent_installation_id", sa.String(37), nullable=True),
    sa.Column("camera_id", sa.String(36), nullable=True),
    sa.Column("operation_kind", sa.String(64), nullable=False),
    sa.Column("operation_schema_version", sa.Integer(), nullable=False),
    sa.Column("payload_digest", sa.String(64), nullable=False),
    *_record_columns(mutable=False),
    sa.CheckConstraint(_opaque_id("outbox_item_id", "outbox_"), name="outbox_item_id"),
    sa.CheckConstraint(
        "scope_kind IN ('facility', 'agent_installation', 'camera')",
        name="scope_kind",
    ),
    sa.CheckConstraint(
        "((scope_kind = 'facility' AND site_agent_id IS NULL "
        "AND agent_installation_id IS NULL AND camera_id IS NULL) OR "
        "(scope_kind = 'agent_installation' AND site_agent_id IS NOT NULL "
        "AND agent_installation_id IS NOT NULL AND camera_id IS NULL) OR "
        "(scope_kind = 'camera' AND site_agent_id IS NOT NULL "
        "AND agent_installation_id IS NOT NULL AND camera_id IS NOT NULL))",
        name="complete_scope",
    ),
    sa.CheckConstraint(
        "operation_kind ~ '^[a-z][a-z0-9]*([._-][a-z0-9]+)*$'",
        name="operation_kind",
    ),
    sa.CheckConstraint("operation_schema_version > 0", name="operation_schema_version"),
    sa.CheckConstraint("payload_digest ~ '^[0-9a-f]{64}$'", name="payload_digest"),
    sa.CheckConstraint("schema_version > 0", name="schema_version"),
    sa.ForeignKeyConstraint(
        ["organization_id", "facility_id"],
        ["facilities.organization_id", "facilities.facility_id"],
        ondelete="RESTRICT",
    ),
    sa.ForeignKeyConstraint(
        ["site_agent_id", "organization_id", "facility_id"],
        ["site_agents.site_agent_id", "site_agents.organization_id", "site_agents.facility_id"],
        ondelete="RESTRICT",
    ),
    sa.ForeignKeyConstraint(
        ["agent_installation_id", "organization_id", "facility_id", "site_agent_id"],
        [
            "agent_installations.agent_installation_id",
            "agent_installations.organization_id",
            "agent_installations.facility_id",
            "agent_installations.site_agent_id",
        ],
        ondelete="RESTRICT",
    ),
    sa.ForeignKeyConstraint(
        ["camera_id", "organization_id", "facility_id"],
        ["cameras.camera_id", "cameras.organization_id", "cameras.facility_id"],
        ondelete="RESTRICT",
    ),
    sa.UniqueConstraint(
        "organization_id",
        "facility_id",
        "outbox_item_id",
        name="uq_idempotency_receipts_tenant_key",
    ),
)

FOUNDATION_TABLE_NAMES = frozenset(metadata.tables)

sa.Index(
    "ix_audit_records_organization_id_occurred_at",
    audit_records.c.organization_id,
    audit_records.c.occurred_at,
)
sa.Index(
    "ix_idempotency_receipts_organization_id_created_at",
    idempotency_receipts.c.organization_id,
    idempotency_receipts.c.created_at,
)
sa.Index(
    "ix_user_invitations_invited_user_id_status_expires_at",
    user_invitations.c.invited_user_id,
    user_invitations.c.status,
    user_invitations.c.expires_at,
)

__all__ = [
    "FOUNDATION_TABLE_NAMES",
    "agent_installations",
    "audit_records",
    "cameras",
    "facilities",
    "facility_role_assignments",
    "idempotency_receipts",
    "metadata",
    "organization_memberships",
    "organization_role_assignments",
    "organizations",
    "site_agents",
    "user_invitations",
    "users",
]
