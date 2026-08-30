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

tenant_bootstrap_operations = sa.Table(
    "tenant_bootstrap_operations",
    metadata,
    sa.Column("operation_id", sa.String(35), primary_key=True),
    sa.Column("request_digest", sa.String(64), nullable=False),
    sa.Column("organization_id", sa.String(36), nullable=False, unique=True),
    sa.Column("user_id", sa.String(36), nullable=False, unique=True),
    sa.Column("organization_display_name", sa.String(200), nullable=False),
    sa.Column("identity_provider_issuer", sa.String(512), nullable=False),
    sa.Column("identity_provider_subject", sa.String(255), nullable=True),
    sa.Column("identity_provider_username", sa.String(128), nullable=True),
    sa.Column("status", sa.String(32), nullable=False, server_default="RESERVED"),
    *_record_columns(),
    sa.CheckConstraint(_opaque_id("operation_id", "op"), name="operation_id"),
    sa.CheckConstraint("request_digest ~ '^[0-9a-f]{64}$'", name="request_digest"),
    sa.CheckConstraint(_opaque_id("organization_id", "org"), name="organization_id"),
    sa.CheckConstraint(_opaque_id("user_id", "usr"), name="user_id"),
    sa.CheckConstraint(
        "length(btrim(organization_display_name)) BETWEEN 1 AND 200",
        name="organization_display_name",
    ),
    sa.CheckConstraint(
        "length(btrim(identity_provider_issuer)) BETWEEN 1 AND 512",
        name="identity_provider_issuer",
    ),
    sa.CheckConstraint(
        "((status = 'RESERVED' AND identity_provider_subject IS NULL "
        "AND identity_provider_username IS NULL) OR "
        "(status IN ('IDENTITY_PROVISIONED', 'DATABASE_COMMITTED', "
        "'INVITATION_DELIVERED') AND identity_provider_subject IS NOT NULL "
        "AND identity_provider_username IS NOT NULL))",
        name="identity_state",
    ),
    sa.CheckConstraint(
        "status IN ('RESERVED', 'IDENTITY_PROVISIONED', 'DATABASE_COMMITTED', "
        "'INVITATION_DELIVERED')",
        name="status",
    ),
    sa.CheckConstraint("schema_version > 0", name="schema_version"),
    sa.CheckConstraint("updated_at >= created_at", name="timestamp_order"),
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

# P1-022 keeps certificate history separate from the pairing challenge that
# first created an installation.  A challenge is an enrollment record; this
# table is the authoritative authorization binding during rotation/revocation.
agent_device_certificates = sa.Table(
    "agent_device_certificates",
    metadata,
    sa.Column("certificate_principal", sa.String(64), primary_key=True),
    sa.Column("certificate_arn", sa.String(512), nullable=False, unique=True),
    sa.Column("certificate_sha256", sa.String(64), nullable=True),
    sa.Column("agent_installation_id", sa.String(37), nullable=False),
    sa.Column("status", sa.String(16), nullable=False),
    sa.Column("activated_at", sa.DateTime(timezone=True), nullable=True),
    sa.Column("retired_at", sa.DateTime(timezone=True), nullable=True),
    *_record_columns(),
    sa.CheckConstraint("certificate_principal ~ '^[0-9a-f]{64}$'", name="certificate_principal"),
    sa.CheckConstraint(
        "certificate_sha256 IS NULL OR certificate_sha256 ~ '^[0-9a-f]{64}$'",
        name="certificate_sha256",
    ),
    sa.CheckConstraint(
        "status IN ('ACTIVE', 'CUTOVER', 'EXPIRED', 'RETIRING', 'RETIRED', 'REVOKING', 'REVOKED')",
        name="status",
    ),
    sa.CheckConstraint("schema_version > 0", name="schema_version"),
    sa.ForeignKeyConstraint(
        ["agent_installation_id"],
        ["agent_installations.agent_installation_id"],
        ondelete="RESTRICT",
    ),
    sa.UniqueConstraint(
        "certificate_sha256", name="uq_agent_device_certificates_certificate_sha256"
    ),
)

agent_trust_operations = sa.Table(
    "agent_trust_operations",
    metadata,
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
    *_record_columns(),
    sa.CheckConstraint("operation_id ~ '^op_[0-9a-f]{32}$'", name="operation_id"),
    sa.CheckConstraint("operation_kind IN ('ROTATION', 'REVOCATION')", name="operation_kind"),
    sa.CheckConstraint(
        "status IN ('ISSUING', 'ISSUED', 'CUTOVER', 'EXPIRED', 'RETIRING', 'COMPLETED', 'REVOKING', 'REVOKED')",
        name="status",
    ),
    sa.CheckConstraint("schema_version > 0", name="schema_version"),
    sa.ForeignKeyConstraint(
        ["agent_installation_id"],
        ["agent_installations.agent_installation_id"],
        ondelete="RESTRICT",
    ),
    sa.ForeignKeyConstraint(
        ["old_certificate_principal"],
        ["agent_device_certificates.certificate_principal"],
        ondelete="RESTRICT",
    ),
    sa.ForeignKeyConstraint(
        ["new_certificate_principal"],
        ["agent_device_certificates.certificate_principal"],
        ondelete="RESTRICT",
    ),
)

# P1-023 records only published bundles.  A draft is a validated request object
# rather than a mutable database row: publication atomically assigns the next
# version and writes one append-only document.  P1-024 and P1-025 add edge
# delivery/application acknowledgements without changing this history.
configuration_bundles = sa.Table(
    "configuration_bundles",
    metadata,
    sa.Column("configuration_bundle_id", sa.String(36), primary_key=True),
    sa.Column("organization_id", sa.String(36), nullable=False),
    sa.Column("facility_id", sa.String(36), nullable=False),
    sa.Column("site_agent_id", sa.String(38), nullable=False),
    sa.Column("agent_installation_id", sa.String(37), nullable=False),
    sa.Column("configuration_version", sa.Integer(), nullable=False),
    sa.Column("state", sa.String(16), nullable=False, server_default="PUBLISHED"),
    sa.Column("content_digest", sa.String(64), nullable=False),
    sa.Column("bundle_digest", sa.String(64), nullable=False),
    sa.Column("bundle_document", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column("published_by_user_id", sa.String(36), nullable=False),
    sa.Column("published_at", sa.DateTime(timezone=True), nullable=False),
    *_record_columns(mutable=False),
    sa.CheckConstraint(
        _opaque_id("configuration_bundle_id", "cfg_"),
        name="configuration_bundle_id",
    ),
    sa.CheckConstraint("configuration_version > 0", name="configuration_version"),
    sa.CheckConstraint("state = 'PUBLISHED'", name="published_state"),
    sa.CheckConstraint("content_digest ~ '^[0-9a-f]{64}$'", name="content_digest"),
    sa.CheckConstraint("bundle_digest ~ '^[0-9a-f]{64}$'", name="bundle_digest"),
    sa.CheckConstraint("published_at >= created_at", name="published_after_creation"),
    sa.CheckConstraint("schema_version > 0", name="schema_version"),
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
    sa.ForeignKeyConstraint(["published_by_user_id"], ["users.user_id"], ondelete="RESTRICT"),
    sa.UniqueConstraint(
        "agent_installation_id",
        "configuration_version",
        name="uq_configuration_bundles_installation_version",
    ),
    sa.UniqueConstraint(
        "agent_installation_id",
        "content_digest",
        name="uq_configuration_bundles_installation_content",
    ),
    sa.UniqueConstraint(
        "configuration_bundle_id",
        "organization_id",
        "facility_id",
        "site_agent_id",
        "agent_installation_id",
        name="uq_configuration_bundles_scope",
    ),
)

# P1-025 keeps immutable bundle content separate from the mutable desired-state
# selection and from append-only edge acknowledgements.  Selecting an older
# bundle for rollback never rewrites a configuration document or its history.
configuration_current_selections = sa.Table(
    "configuration_current_selections",
    metadata,
    sa.Column("agent_installation_id", sa.String(37), primary_key=True),
    sa.Column("organization_id", sa.String(36), nullable=False),
    sa.Column("facility_id", sa.String(36), nullable=False),
    sa.Column("site_agent_id", sa.String(38), nullable=False),
    sa.Column("selected_configuration_bundle_id", sa.String(36), nullable=False),
    sa.Column("previous_configuration_bundle_id", sa.String(36), nullable=True),
    sa.Column("selected_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("selection_reason", sa.String(16), nullable=False),
    *_record_columns(),
    sa.CheckConstraint(_opaque_id("agent_installation_id", "inst_"), name="agent_installation_id"),
    sa.CheckConstraint(_opaque_id("organization_id", "org_"), name="organization_id"),
    sa.CheckConstraint(_opaque_id("facility_id", "fac_"), name="facility_id"),
    sa.CheckConstraint(_opaque_id("site_agent_id", "agent_"), name="site_agent_id"),
    sa.CheckConstraint(
        _opaque_id("selected_configuration_bundle_id", "cfg_"), name="selected_bundle_id"
    ),
    sa.CheckConstraint(
        _opaque_id("previous_configuration_bundle_id", "cfg_"), name="previous_bundle_id"
    ),
    sa.CheckConstraint(
        "selection_reason IN ('PUBLISH', 'ROLLBACK', 'MIGRATED')", name="selection_reason"
    ),
    sa.CheckConstraint(
        "previous_configuration_bundle_id IS NULL OR previous_configuration_bundle_id <> selected_configuration_bundle_id",
        name="selection_changes_bundle",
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
        [
            "selected_configuration_bundle_id",
            "organization_id",
            "facility_id",
            "site_agent_id",
            "agent_installation_id",
        ],
        [
            "configuration_bundles.configuration_bundle_id",
            "configuration_bundles.organization_id",
            "configuration_bundles.facility_id",
            "configuration_bundles.site_agent_id",
            "configuration_bundles.agent_installation_id",
        ],
        ondelete="RESTRICT",
    ),
    sa.ForeignKeyConstraint(
        [
            "previous_configuration_bundle_id",
            "organization_id",
            "facility_id",
            "site_agent_id",
            "agent_installation_id",
        ],
        [
            "configuration_bundles.configuration_bundle_id",
            "configuration_bundles.organization_id",
            "configuration_bundles.facility_id",
            "configuration_bundles.site_agent_id",
            "configuration_bundles.agent_installation_id",
        ],
        ondelete="RESTRICT",
    ),
)

configuration_acknowledgements = sa.Table(
    "configuration_acknowledgements",
    metadata,
    sa.Column("outbox_item_id", sa.String(39), primary_key=True),
    sa.Column("organization_id", sa.String(36), nullable=False),
    sa.Column("facility_id", sa.String(36), nullable=False),
    sa.Column("site_agent_id", sa.String(38), nullable=False),
    sa.Column("agent_installation_id", sa.String(37), nullable=False),
    sa.Column("configuration_bundle_id", sa.String(36), nullable=False),
    sa.Column("content_digest", sa.String(64), nullable=False),
    sa.Column("result", sa.String(16), nullable=False),
    sa.Column("active_configuration_bundle_id", sa.String(36), nullable=True),
    sa.Column("active_content_digest", sa.String(64), nullable=True),
    sa.Column("prior_configuration_bundle_id", sa.String(36), nullable=True),
    sa.Column("prior_content_digest", sa.String(64), nullable=True),
    sa.Column("error_code", sa.String(32), nullable=True),
    sa.Column("applied_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("payload_digest", sa.String(64), nullable=False),
    *_record_columns(mutable=False),
    sa.CheckConstraint(_opaque_id("outbox_item_id", "outbox_"), name="outbox_item_id"),
    sa.CheckConstraint(
        _opaque_id("configuration_bundle_id", "cfg_"), name="configuration_bundle_id"
    ),
    sa.CheckConstraint(
        _opaque_id("active_configuration_bundle_id", "cfg_"), name="active_bundle_id"
    ),
    sa.CheckConstraint(
        _opaque_id("prior_configuration_bundle_id", "cfg_"), name="prior_configuration_bundle_id"
    ),
    sa.CheckConstraint("content_digest ~ '^[0-9a-f]{64}$'", name="content_digest"),
    sa.CheckConstraint(
        "active_content_digest IS NULL OR active_content_digest ~ '^[0-9a-f]{64}$'",
        name="active_content_digest",
    ),
    sa.CheckConstraint(
        "prior_content_digest IS NULL OR prior_content_digest ~ '^[0-9a-f]{64}$'",
        name="prior_content_digest",
    ),
    sa.CheckConstraint("payload_digest ~ '^[0-9a-f]{64}$'", name="payload_digest"),
    sa.CheckConstraint("result IN ('APPLIED', 'REJECTED')", name="result"),
    sa.CheckConstraint(
        "((result = 'APPLIED' AND error_code IS NULL AND active_configuration_bundle_id = configuration_bundle_id AND active_content_digest = content_digest) OR "
        "(result = 'REJECTED' AND error_code IS NOT NULL))",
        name="acknowledgement_result_fields",
    ),
    sa.CheckConstraint("applied_at <= received_at", name="ack_time_order"),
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
        [
            "configuration_bundle_id",
            "organization_id",
            "facility_id",
            "site_agent_id",
            "agent_installation_id",
        ],
        [
            "configuration_bundles.configuration_bundle_id",
            "configuration_bundles.organization_id",
            "configuration_bundles.facility_id",
            "configuration_bundles.site_agent_id",
            "configuration_bundles.agent_installation_id",
        ],
        ondelete="RESTRICT",
    ),
    sa.Index(
        "ix_configuration_acknowledgements_installation_received_at",
        "agent_installation_id",
        "received_at",
    ),
)

# P1-030 keeps the current cloud projection separate from its immutable
# outbox receipts.  The latter are both the idempotency boundary and the
# lifecycle history; the former is the compact state later evidence/review
# paths will join without reconstructing every transition.
event_lifecycle_events = sa.Table(
    "event_lifecycle_events",
    metadata,
    sa.Column("event_id", sa.String(36), primary_key=True),
    sa.Column("organization_id", sa.String(36), nullable=False),
    sa.Column("facility_id", sa.String(36), nullable=False),
    sa.Column("site_agent_id", sa.String(38), nullable=False),
    sa.Column("agent_installation_id", sa.String(37), nullable=False),
    sa.Column("camera_id", sa.String(36), nullable=False),
    sa.Column("processing_run_id", sa.String(36), nullable=False),
    sa.Column("configuration_bundle_id", sa.String(36), nullable=True),
    sa.Column("configuration_content_digest", sa.String(64), nullable=True),
    sa.Column("source_asset_id", sa.String(70), nullable=True),
    sa.Column("stream_session_id", sa.String(39), nullable=True),
    sa.Column("lifecycle_status", sa.String(24), nullable=False),
    sa.Column("transition_version", sa.Integer(), nullable=False),
    sa.Column("status_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("evidence_status", sa.String(24), nullable=False, server_default="AWAITING_EVIDENCE"),
    sa.Column("evidence_failure_code", sa.String(32), nullable=True),
    *_record_columns(),
    sa.CheckConstraint(_opaque_id("event_id", "evt_"), name="event_id"),
    sa.CheckConstraint(_opaque_id("camera_id", "cam_"), name="camera_id"),
    sa.CheckConstraint(_opaque_id("processing_run_id", "run_"), name="processing_run_id"),
    sa.CheckConstraint(
        "configuration_bundle_id IS NULL OR configuration_bundle_id ~ '^cfg_[0-9a-f]{32}$'",
        name="configuration_bundle_id",
    ),
    sa.CheckConstraint(
        "configuration_content_digest IS NULL OR configuration_content_digest ~ '^[0-9a-f]{64}$'",
        name="configuration_content_digest",
    ),
    sa.CheckConstraint(
        "((configuration_bundle_id IS NULL AND configuration_content_digest IS NULL) OR "
        "(configuration_bundle_id IS NOT NULL AND configuration_content_digest IS NOT NULL))",
        name="configuration_identity",
    ),
    sa.CheckConstraint(
        "((source_asset_id ~ '^asset_[0-9a-f]{64}$' AND stream_session_id IS NULL) OR "
        "(source_asset_id IS NULL AND stream_session_id ~ '^stream_[0-9a-f]{32}$'))",
        name="source_identity",
    ),
    sa.CheckConstraint(
        "lifecycle_status IN ('OPEN', 'RESOLVED', 'OBSERVATION_LOST')",
        name="lifecycle_status",
    ),
    sa.CheckConstraint("transition_version > 0", name="transition_version"),
    sa.CheckConstraint(
        "evidence_status IN ('AWAITING_EVIDENCE', 'VERIFIED', 'FAILED')",
        name="evidence_status",
    ),
    sa.CheckConstraint(
        "(evidence_status = 'FAILED' AND (evidence_failure_code IS NULL OR "
        "evidence_failure_code IN "
        "('GAP_BOUNDARY', 'DISK_RESERVE_LOW', "
        "'INSUFFICIENT_FRAMES', 'ENCODER_FAILED', 'ARTIFACT_INVALID', "
        "'RECOVERY_FAILED'))) OR "
        "(evidence_status <> 'FAILED' AND evidence_failure_code IS NULL)",
        name="evidence_failure_code",
    ),
    sa.CheckConstraint("schema_version > 0", name="schema_version"),
    sa.CheckConstraint("updated_at >= created_at", name="timestamp_order"),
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
    sa.ForeignKeyConstraint(
        [
            "configuration_bundle_id",
            "organization_id",
            "facility_id",
            "site_agent_id",
            "agent_installation_id",
        ],
        [
            "configuration_bundles.configuration_bundle_id",
            "configuration_bundles.organization_id",
            "configuration_bundles.facility_id",
            "configuration_bundles.site_agent_id",
            "configuration_bundles.agent_installation_id",
        ],
        ondelete="RESTRICT",
    ),
    sa.UniqueConstraint(
        "event_id",
        "organization_id",
        "facility_id",
        "site_agent_id",
        "agent_installation_id",
        "camera_id",
        name="uq_event_lifecycle_events_scope",
    ),
)

# P2-017 keeps the additional live semantics in an immutable companion record.
# The established Phase 1 event/evidence tables remain the exact-sync and
# retention boundary; this table gives later review work a lossless live join.
live_event_evidence_provenance = sa.Table(
    "live_event_evidence_provenance",
    metadata,
    sa.Column("event_id", sa.String(36), primary_key=True),
    sa.Column("evidence_id", sa.String(36), nullable=False, unique=True),
    sa.Column("organization_id", sa.String(36), nullable=False),
    sa.Column("facility_id", sa.String(36), nullable=False),
    sa.Column("site_agent_id", sa.String(38), nullable=False),
    sa.Column("agent_installation_id", sa.String(37), nullable=False),
    sa.Column("camera_id", sa.String(36), nullable=False),
    sa.Column("processing_run_id", sa.String(36), nullable=False),
    sa.Column("stream_session_id", sa.String(39), nullable=False),
    sa.Column("configuration_bundle_id", sa.String(36), nullable=False),
    sa.Column("configuration_content_digest", sa.String(64), nullable=False),
    sa.Column("semantic_digest", sa.String(64), nullable=False),
    sa.Column("confirmation_operation_id", sa.String(35), nullable=False),
    sa.Column("occurrence_id", sa.String(36), nullable=False, unique=True),
    sa.Column("procedure_id", sa.String(128), nullable=False),
    sa.Column("procedure_version", sa.Integer(), nullable=False),
    sa.Column("procedure_hash", sa.String(64), nullable=False),
    sa.Column("location_profile_id", sa.String(128), nullable=False),
    sa.Column("location_profile_version", sa.Integer(), nullable=False),
    sa.Column("location_profile_hash", sa.String(64), nullable=False),
    sa.Column("model_id", sa.String(128), nullable=False),
    sa.Column("model_version", sa.String(128), nullable=False),
    sa.Column("pipeline_id", sa.String(128), nullable=False),
    sa.Column("pipeline_version", sa.String(128), nullable=False),
    sa.Column("template_id", sa.String(128), nullable=False),
    sa.Column("zone_id", sa.String(128), nullable=False),
    sa.Column("entity_category", sa.String(128), nullable=False),
    sa.Column("rule_text", sa.String(2000), nullable=False),
    sa.Column("severity", sa.String(64), nullable=False),
    *_record_columns(mutable=False),
    sa.CheckConstraint(_opaque_id("event_id", "evt_"), name="event_id"),
    sa.CheckConstraint(_opaque_id("evidence_id", "evd_"), name="evidence_id"),
    sa.CheckConstraint(_opaque_id("camera_id", "cam_"), name="camera_id"),
    sa.CheckConstraint(_opaque_id("processing_run_id", "run_"), name="run_id"),
    sa.CheckConstraint(_opaque_id("stream_session_id", "stream_"), name="stream_id"),
    sa.CheckConstraint(_opaque_id("configuration_bundle_id", "cfg_"), name="bundle_id"),
    sa.CheckConstraint(_opaque_id("confirmation_operation_id", "op_"), name="confirmation_id"),
    sa.CheckConstraint(_opaque_id("occurrence_id", "occ_"), name="occurrence_id"),
    sa.CheckConstraint("procedure_version > 0", name="procedure_version"),
    sa.CheckConstraint("location_profile_version > 0", name="profile_version"),
    sa.CheckConstraint("configuration_content_digest ~ '^[0-9a-f]{64}$'", name="config_digest"),
    sa.CheckConstraint("semantic_digest ~ '^[0-9a-f]{64}$'", name="semantic_digest"),
    sa.CheckConstraint("procedure_hash ~ '^[0-9a-f]{64}$'", name="procedure_hash"),
    sa.CheckConstraint("location_profile_hash ~ '^[0-9a-f]{64}$'", name="profile_hash"),
    sa.ForeignKeyConstraint(["event_id"], ["event_lifecycle_events.event_id"], ondelete="RESTRICT"),
    sa.ForeignKeyConstraint(
        ["agent_installation_id", "organization_id", "facility_id", "site_agent_id"],
        ["agent_installations.agent_installation_id", "agent_installations.organization_id",
         "agent_installations.facility_id", "agent_installations.site_agent_id"], ondelete="RESTRICT",
    ),
    sa.ForeignKeyConstraint(
        ["camera_id", "organization_id", "facility_id"],
        ["cameras.camera_id", "cameras.organization_id", "cameras.facility_id"], ondelete="RESTRICT",
    ),
)
sa.Index(
    "ix_live_event_evidence_provenance_scope_occurred",
    live_event_evidence_provenance.c.organization_id,
    live_event_evidence_provenance.c.facility_id,
    live_event_evidence_provenance.c.camera_id,
    live_event_evidence_provenance.c.created_at,
)

# P2-018 adds a human judgement without changing any event, evidence, or live
# configuration record.  The facts needed to explain a review stay in the
# immutable provenance row; this table records exactly one append-only result.
live_event_reviews = sa.Table(
    "live_event_reviews",
    metadata,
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
    *_record_columns(mutable=False),
    sa.CheckConstraint(_opaque_id("review_operation_id", "op_"), name="review_id"),
    sa.CheckConstraint(_opaque_id("event_id", "evt_"), name="event_id"),
    sa.CheckConstraint(_opaque_id("evidence_id", "evd_"), name="evidence_id"),
    sa.CheckConstraint(_opaque_id("camera_id", "cam_"), name="camera_id"),
    sa.CheckConstraint(_opaque_id("configuration_bundle_id", "cfg_"), name="bundle_id"),
    sa.CheckConstraint(_opaque_id("stream_session_id", "stream_"), name="stream_id"),
    sa.CheckConstraint(_opaque_id("reviewer_user_id", "usr_"), name="reviewer_id"),
    sa.CheckConstraint("primary_label IN ('CORRECT', 'INCORRECT')", name="primary_label"),
    sa.CheckConstraint(
        "(primary_label = 'CORRECT' AND incorrect_cause IS NULL) OR "
        "(primary_label = 'INCORRECT' AND incorrect_cause IN "
        "('WRONG_BOUNDARY', 'VALID_EXCEPTION', 'NOT_OBSERVABLE', 'MODEL_ERROR'))",
        name="two_step_label",
    ),
    sa.CheckConstraint(
        "note IS NULL OR (length(btrim(note)) BETWEEN 1 AND 2000 "
        "AND note !~ '[[:cntrl:]]' AND note !~ '<' AND note !~ '>')",
        name="plain_note",
    ),
    sa.CheckConstraint("reviewed_at >= created_at", name="reviewed_order"),
    sa.CheckConstraint("schema_version > 0", name="schema_version"),
    sa.ForeignKeyConstraint(["event_id"], ["event_lifecycle_events.event_id"], ondelete="RESTRICT"),
    sa.ForeignKeyConstraint(["evidence_id"], ["evidence_manifests.evidence_id"], ondelete="RESTRICT"),
    sa.ForeignKeyConstraint(["reviewer_user_id"], ["users.user_id"], ondelete="RESTRICT"),
    sa.ForeignKeyConstraint(
        ["camera_id", "organization_id", "facility_id"],
        ["cameras.camera_id", "cameras.organization_id", "cameras.facility_id"],
        ondelete="RESTRICT",
    ),
)
sa.Index(
    "ix_live_event_reviews_scope_camera_procedure",
    live_event_reviews.c.organization_id,
    live_event_reviews.c.facility_id,
    live_event_reviews.c.camera_id,
    live_event_reviews.c.procedure_id,
    live_event_reviews.c.reviewed_at,
)

event_lifecycle_receipts = sa.Table(
    "event_lifecycle_receipts",
    metadata,
    sa.Column("outbox_item_id", sa.String(39), primary_key=True),
    sa.Column("organization_id", sa.String(36), nullable=False),
    sa.Column("facility_id", sa.String(36), nullable=False),
    sa.Column("site_agent_id", sa.String(38), nullable=False),
    sa.Column("agent_installation_id", sa.String(37), nullable=False),
    sa.Column("camera_id", sa.String(36), nullable=False),
    sa.Column("event_id", sa.String(36), nullable=False),
    sa.Column("transition_version", sa.Integer(), nullable=False),
    sa.Column("lifecycle_status", sa.String(24), nullable=False),
    sa.Column("payload_digest", sa.String(64), nullable=False),
    sa.Column("evidence_status", sa.String(24), nullable=False, server_default="AWAITING_EVIDENCE"),
    sa.Column("evidence_failure_code", sa.String(32), nullable=True),
    sa.Column("acknowledgement_status", sa.String(16), nullable=False, server_default="ACCEPTED"),
    sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=False),
    *_record_columns(mutable=False),
    sa.CheckConstraint(_opaque_id("outbox_item_id", "outbox_"), name="outbox_item_id"),
    sa.CheckConstraint(_opaque_id("event_id", "evt_"), name="event_id"),
    sa.CheckConstraint(_opaque_id("camera_id", "cam_"), name="camera_id"),
    sa.CheckConstraint("transition_version > 0", name="transition_version"),
    sa.CheckConstraint(
        "lifecycle_status IN ('OPEN', 'RESOLVED', 'OBSERVATION_LOST')",
        name="lifecycle_status",
    ),
    sa.CheckConstraint("payload_digest ~ '^[0-9a-f]{64}$'", name="payload_digest"),
    sa.CheckConstraint(
        "evidence_status IN ('AWAITING_EVIDENCE', 'VERIFIED', 'FAILED')",
        name="evidence_status",
    ),
    sa.CheckConstraint(
        "(evidence_status = 'FAILED' AND (evidence_failure_code IS NULL OR "
        "evidence_failure_code IN "
        "('GAP_BOUNDARY', 'DISK_RESERVE_LOW', "
        "'INSUFFICIENT_FRAMES', 'ENCODER_FAILED', 'ARTIFACT_INVALID', "
        "'RECOVERY_FAILED'))) OR "
        "(evidence_status <> 'FAILED' AND evidence_failure_code IS NULL)",
        name="evidence_failure_code",
    ),
    sa.CheckConstraint("acknowledgement_status = 'ACCEPTED'", name="acknowledgement_status"),
    sa.CheckConstraint("schema_version > 0", name="schema_version"),
    sa.ForeignKeyConstraint(
        ["outbox_item_id"], ["idempotency_receipts.outbox_item_id"], ondelete="RESTRICT"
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
    sa.ForeignKeyConstraint(
        [
            "event_id",
            "organization_id",
            "facility_id",
            "site_agent_id",
            "agent_installation_id",
            "camera_id",
        ],
        [
            "event_lifecycle_events.event_id",
            "event_lifecycle_events.organization_id",
            "event_lifecycle_events.facility_id",
            "event_lifecycle_events.site_agent_id",
            "event_lifecycle_events.agent_installation_id",
            "event_lifecycle_events.camera_id",
        ],
        ondelete="RESTRICT",
    ),
    sa.UniqueConstraint(
        "event_id", "transition_version", name="uq_event_lifecycle_receipts_transition"
    ),
)

pairing_challenges = sa.Table(
    "pairing_challenges",
    metadata,
    sa.Column("challenge_digest", sa.String(64), primary_key=True),
    sa.Column("organization_id", sa.String(36), nullable=False),
    sa.Column("facility_id", sa.String(36), nullable=False),
    sa.Column("site_agent_id", sa.String(38), nullable=False),
    sa.Column("created_by_user_id", sa.String(36), nullable=False),
    sa.Column("status", sa.String(16), nullable=False, server_default="ACTIVE"),
    sa.Column("failed_attempts", sa.SmallInteger(), nullable=False, server_default="0"),
    sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("agent_installation_id", sa.String(37), nullable=True),
    sa.Column("certificate_signing_request", sa.Text(), nullable=True),
    sa.Column("confirmation_expires_at", sa.DateTime(timezone=True), nullable=True),
    sa.Column("device_certificate", sa.Text(), nullable=True),
    sa.Column("control_endpoint", sa.String(253), nullable=True),
    sa.Column("certificate_principal", sa.String(64), nullable=True),
    sa.Column("certificate_arn", sa.String(512), nullable=True),
    sa.Column("transport_state", sa.String(24), nullable=True),
    *_record_columns(),
    sa.CheckConstraint("challenge_digest ~ '^[0-9a-f]{64}$'", name="challenge_digest"),
    sa.CheckConstraint(
        "status IN ('ACTIVE', 'PENDING', 'LOCKED', 'EXPIRED', 'CONFIRMED')", name="status"
    ),
    sa.CheckConstraint(
        "((status = 'ACTIVE' AND failed_attempts BETWEEN 0 AND 4) OR "
        "(status = 'LOCKED' AND failed_attempts = 5) OR "
        "(status IN ('PENDING', 'EXPIRED', 'CONFIRMED') "
        "AND failed_attempts BETWEEN 0 AND 5))",
        name="failed_attempts_matches_status",
    ),
    sa.CheckConstraint("expires_at > created_at", name="expiry_after_creation"),
    sa.CheckConstraint(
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
        name="state_fields",
    ),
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
    sa.ForeignKeyConstraint(["created_by_user_id"], ["users.user_id"], ondelete="RESTRICT"),
    sa.ForeignKeyConstraint(
        ["agent_installation_id"],
        ["agent_installations.agent_installation_id"],
        ondelete="RESTRICT",
    ),
    sa.UniqueConstraint(
        "certificate_principal",
        name="uq_pairing_challenges_certificate_principal",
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

# P1-026 stores only safe credential metadata here.  The RTSP URI (including
# any username/password) lives exclusively in the external SecretStore.
camera_credentials = sa.Table(
    "camera_credentials",
    metadata,
    sa.Column("credential_id", sa.String(37), primary_key=True),
    sa.Column("organization_id", sa.String(36), nullable=False),
    sa.Column("facility_id", sa.String(36), nullable=False),
    sa.Column("camera_id", sa.String(36), nullable=False),
    sa.Column("credential_version", sa.Integer(), nullable=False),
    sa.Column("status", sa.String(16), nullable=False, server_default="ACTIVE"),
    sa.Column("secret_reference", sa.String(2048), nullable=False),
    sa.Column("secret_version_reference", sa.String(256), nullable=False),
    sa.Column("username_hint", sa.String(64), nullable=False),
    sa.Column("rotated_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("rotated_by_user_id", sa.String(36), nullable=False),
    *_record_columns(),
    sa.CheckConstraint(_opaque_id("credential_id", "cred_"), name="credential_id"),
    sa.CheckConstraint("credential_version > 0", name="credential_version"),
    sa.CheckConstraint("status IN ('ACTIVE', 'REVOKED')", name="status"),
    sa.CheckConstraint(
        "length(btrim(secret_reference)) BETWEEN 1 AND 2048", name="secret_reference"
    ),
    sa.CheckConstraint(
        "length(btrim(secret_version_reference)) BETWEEN 1 AND 256", name="secret_version_reference"
    ),
    sa.CheckConstraint("length(btrim(username_hint)) BETWEEN 1 AND 64", name="username_hint"),
    sa.CheckConstraint("updated_at >= created_at", name="timestamp_order"),
    sa.ForeignKeyConstraint(
        ["camera_id", "organization_id", "facility_id"],
        ["cameras.camera_id", "cameras.organization_id", "cameras.facility_id"],
        ondelete="RESTRICT",
    ),
    sa.ForeignKeyConstraint(["rotated_by_user_id"], ["users.user_id"], ondelete="RESTRICT"),
    sa.UniqueConstraint(
        "credential_id", "organization_id", "facility_id", name="uq_camera_credentials_scope"
    ),
    sa.Index(
        "uq_camera_credentials_active_camera_scope",
        "camera_id",
        "organization_id",
        "facility_id",
        unique=True,
        postgresql_where=sa.text("status = 'ACTIVE'"),
    ),
)

# P2-005 records two deliberately finite setup requests.  The JSON documents
# are the public, secret-free live contracts from ``contracts.live``; neither
# a source address nor any credential/provider reference is permitted here.
camera_setup_operations = sa.Table(
    "camera_setup_operations",
    metadata,
    sa.Column("operation_id", sa.String(35), primary_key=True),
    sa.Column("request_kind", sa.String(32), nullable=False),
    sa.Column("organization_id", sa.String(36), nullable=False),
    sa.Column("facility_id", sa.String(36), nullable=False),
    sa.Column("site_agent_id", sa.String(38), nullable=False),
    sa.Column("agent_installation_id", sa.String(37), nullable=False),
    sa.Column("camera_id", sa.String(36), nullable=False),
    sa.Column("credential_id", sa.String(37), nullable=False),
    sa.Column("credential_version", sa.Integer(), nullable=False),
    sa.Column("successful_source_test_operation_id", sa.String(35), nullable=True),
    sa.Column("request_digest", sa.String(64), nullable=False),
    sa.Column("status", sa.String(24), nullable=False, server_default="PENDING"),
    sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
    sa.Column("result_digest", sa.String(64), nullable=True),
    sa.Column("request_document", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column("result_document", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column("requested_by_user_id", sa.String(36), nullable=False),
    *_record_columns(),
    sa.CheckConstraint(_opaque_id("operation_id", "op"), name="operation_id"),
    sa.CheckConstraint("request_kind IN ('source_test', 'setup_snapshot')", name="request_kind"),
    sa.CheckConstraint(_opaque_id("camera_id", "cam_"), name="camera_id"),
    sa.CheckConstraint(_opaque_id("credential_id", "cred"), name="credential_id"),
    sa.CheckConstraint(
        "successful_source_test_operation_id IS NULL OR "
        "successful_source_test_operation_id ~ '^op_[0-9a-f]{32}$'",
        name="source_test_operation_id",
    ),
    sa.CheckConstraint("credential_version > 0", name="credential_version"),
    sa.CheckConstraint("request_digest ~ '^[0-9a-f]{64}$'", name="request_digest"),
    sa.CheckConstraint(
        "result_digest IS NULL OR result_digest ~ '^[0-9a-f]{64}$'", name="result_digest"
    ),
    sa.CheckConstraint(
        "status IN ('PENDING', 'CANCELLED', 'SUCCEEDED', 'FAILED', 'CAMERA_BUSY', 'EXPIRED')",
        name="status",
    ),
    sa.CheckConstraint("expires_at > requested_at", name="expiry_order"),
    sa.CheckConstraint(
        "((request_kind = 'source_test' AND successful_source_test_operation_id IS NULL) OR "
        "(request_kind = 'setup_snapshot' AND successful_source_test_operation_id IS NOT NULL))",
        name="source_test_reference",
    ),
    sa.CheckConstraint(
        "((status = 'PENDING' AND completed_at IS NULL AND result_digest IS NULL "
        "AND result_document IS NULL) OR "
        "(status IN ('CANCELLED', 'EXPIRED') AND completed_at IS NOT NULL "
        "AND result_digest IS NULL AND result_document IS NULL) OR "
        "(status IN ('SUCCEEDED', 'FAILED', 'CAMERA_BUSY') AND completed_at IS NOT NULL "
        "AND result_digest IS NOT NULL AND result_document IS NOT NULL))",
        name="terminal_receipt",
    ),
    sa.CheckConstraint("schema_version > 0", name="schema_version"),
    sa.CheckConstraint("updated_at >= created_at", name="timestamp_order"),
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
    sa.ForeignKeyConstraint(
        ["credential_id", "organization_id", "facility_id"],
        [
            "camera_credentials.credential_id",
            "camera_credentials.organization_id",
            "camera_credentials.facility_id",
        ],
        ondelete="RESTRICT",
    ),
    sa.ForeignKeyConstraint(["requested_by_user_id"], ["users.user_id"], ondelete="RESTRICT"),
    sa.UniqueConstraint(
        "operation_id", "camera_id", name="uq_camera_setup_operations_operation_camera"
    ),
)
sa.Index(
    "uq_camera_setup_operations_pending_camera",
    camera_setup_operations.c.organization_id,
    camera_setup_operations.c.facility_id,
    camera_setup_operations.c.camera_id,
    unique=True,
    postgresql_where=sa.text("status = 'PENDING'"),
)

# P2-006 retains immutable camera location-profile revisions.  The document
# is safe semantic geometry only; source/snapshot provenance is represented by
# opaque operation/evidence identities and exact frame dimensions.
camera_location_profiles = sa.Table(
    "camera_location_profiles",
    metadata,
    sa.Column("location_profile_id", sa.String(128), primary_key=True),
    sa.Column("version", sa.Integer(), primary_key=True),
    sa.Column("organization_id", sa.String(36), nullable=False),
    sa.Column("facility_id", sa.String(36), nullable=False),
    sa.Column("camera_id", sa.String(36), nullable=False),
    sa.Column("source_test_operation_id", sa.String(35), nullable=False),
    sa.Column("setup_snapshot_operation_id", sa.String(35), nullable=False),
    sa.Column("setup_snapshot_evidence_id", sa.String(36), nullable=False),
    sa.Column("frame_width", sa.Integer(), nullable=False),
    sa.Column("frame_height", sa.Integer(), nullable=False),
    sa.Column("content_digest", sa.String(64), nullable=False),
    sa.Column("profile_document", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column("created_by_user_id", sa.String(36), nullable=False),
    *_record_columns(mutable=False),
    sa.CheckConstraint(
        "length(btrim(location_profile_id)) BETWEEN 1 AND 128",
        name="location_profile_id",
    ),
    sa.CheckConstraint("version > 0", name="version"),
    sa.CheckConstraint(_opaque_id("camera_id", "cam_"), name="camera_id"),
    sa.CheckConstraint(
        "source_test_operation_id ~ '^op_[0-9a-f]{32}$'", name="source_test_operation_id"
    ),
    sa.CheckConstraint(
        "setup_snapshot_operation_id ~ '^op_[0-9a-f]{32}$'",
        name="setup_snapshot_operation_id",
    ),
    sa.CheckConstraint(
        _opaque_id("setup_snapshot_evidence_id", "evd"), name="setup_snapshot_evidence_id"
    ),
    sa.CheckConstraint("frame_width BETWEEN 1 AND 8192", name="frame_width"),
    sa.CheckConstraint("frame_height BETWEEN 1 AND 8192", name="frame_height"),
    sa.CheckConstraint("content_digest ~ '^[0-9a-f]{64}$'", name="content_digest"),
    sa.CheckConstraint("schema_version > 0", name="schema_version"),
    sa.ForeignKeyConstraint(
        ["organization_id", "facility_id"],
        ["facilities.organization_id", "facilities.facility_id"],
        ondelete="RESTRICT",
    ),
    sa.ForeignKeyConstraint(
        ["camera_id", "organization_id", "facility_id"],
        ["cameras.camera_id", "cameras.organization_id", "cameras.facility_id"],
        ondelete="RESTRICT",
    ),
    sa.ForeignKeyConstraint(
        ["setup_snapshot_evidence_id", "organization_id", "facility_id"],
        [
            "evidence_manifests.evidence_id",
            "evidence_manifests.organization_id",
            "evidence_manifests.facility_id",
        ],
        ondelete="RESTRICT",
    ),
    sa.ForeignKeyConstraint(
        ["source_test_operation_id"],
        ["camera_setup_operations.operation_id"],
        ondelete="RESTRICT",
    ),
    sa.ForeignKeyConstraint(
        ["setup_snapshot_operation_id"],
        ["camera_setup_operations.operation_id"],
        ondelete="RESTRICT",
    ),
    sa.ForeignKeyConstraint(["created_by_user_id"], ["users.user_id"], ondelete="RESTRICT"),
    sa.UniqueConstraint(
        "organization_id",
        "facility_id",
        "camera_id",
        "version",
        name="uq_camera_location_profiles_camera_version",
    ),
    sa.UniqueConstraint(
        "organization_id",
        "facility_id",
        "camera_id",
        "content_digest",
        name="uq_camera_location_profiles_camera_content",
    ),
)
sa.Index(
    "ix_camera_location_profiles_camera_version",
    camera_location_profiles.c.organization_id,
    camera_location_profiles.c.facility_id,
    camera_location_profiles.c.camera_id,
    camera_location_profiles.c.version.desc(),
)

# P2-007 deliberately keeps live-shadow configuration separate from P1's
# NON_LIVE bundle/polling representation. Both histories are immutable and
# selected atomically, but one cannot be reinterpreted as the other.
live_shadow_configuration_confirmations = sa.Table(
    "live_shadow_configuration_confirmations",
    metadata,
    sa.Column("confirmation_operation_id", sa.String(35), primary_key=True),
    sa.Column("organization_id", sa.String(36), nullable=False),
    sa.Column("facility_id", sa.String(36), nullable=False),
    sa.Column("site_agent_id", sa.String(38), nullable=False),
    sa.Column("agent_installation_id", sa.String(37), nullable=False),
    sa.Column("camera_id", sa.String(36), nullable=False),
    sa.Column("semantic_digest", sa.String(64), nullable=False),
    sa.Column("semantic_document", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column("preview_text", sa.String(2000), nullable=False),
    sa.Column("confirmed_by_user_id", sa.String(36), nullable=False),
    sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=False),
    *_record_columns(mutable=False),
    sa.CheckConstraint(_opaque_id("confirmation_operation_id", "op_"), name="operation_id"),
    sa.CheckConstraint(_opaque_id("camera_id", "cam_"), name="camera_id"),
    sa.CheckConstraint("semantic_digest ~ '^[0-9a-f]{64}$'", name="semantic_digest"),
    sa.CheckConstraint("length(btrim(preview_text)) BETWEEN 1 AND 2000", name="preview_text"),
    sa.CheckConstraint("confirmed_at >= created_at", name="confirmed_at"),
    sa.CheckConstraint("schema_version > 0", name="schema_version"),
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
    sa.ForeignKeyConstraint(["confirmed_by_user_id"], ["users.user_id"], ondelete="RESTRICT"),
    sa.UniqueConstraint(
        "agent_installation_id",
        "camera_id",
        "semantic_digest",
        name="uq_live_shadow_confirmation_semantic",
    ),
)

live_shadow_configuration_bundles = sa.Table(
    "live_shadow_configuration_bundles",
    metadata,
    sa.Column("configuration_bundle_id", sa.String(36), primary_key=True),
    sa.Column("request_operation_id", sa.String(35), nullable=False),
    sa.Column("request_kind", sa.String(16), nullable=False),
    sa.Column("request_digest", sa.String(64), nullable=False),
    sa.Column("organization_id", sa.String(36), nullable=False),
    sa.Column("facility_id", sa.String(36), nullable=False),
    sa.Column("site_agent_id", sa.String(38), nullable=False),
    sa.Column("agent_installation_id", sa.String(37), nullable=False),
    sa.Column("camera_id", sa.String(36), nullable=False),
    sa.Column("configuration_version", sa.Integer(), nullable=False),
    sa.Column("desired_state", sa.String(16), nullable=False),
    sa.Column("semantic_digest", sa.String(64), nullable=False),
    sa.Column("confirmation_operation_id", sa.String(35), nullable=False),
    sa.Column("content_digest", sa.String(64), nullable=False),
    sa.Column("bundle_digest", sa.String(64), nullable=False),
    sa.Column("bundle_document", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column("published_by_user_id", sa.String(36), nullable=False),
    sa.Column("published_at", sa.DateTime(timezone=True), nullable=False),
    *_record_columns(mutable=False),
    sa.CheckConstraint(_opaque_id("configuration_bundle_id", "cfg_"), name="bundle_id"),
    sa.CheckConstraint(_opaque_id("request_operation_id", "op_"), name="request_operation_id"),
    sa.CheckConstraint(_opaque_id("camera_id", "cam_"), name="camera_id"),
    sa.CheckConstraint("request_kind IN ('PUBLISH', 'START', 'PAUSE')", name="request_kind"),
    sa.CheckConstraint("desired_state IN ('SHADOW', 'PAUSED')", name="desired_state"),
    sa.CheckConstraint("configuration_version > 0", name="configuration_version"),
    sa.CheckConstraint("request_digest ~ '^[0-9a-f]{64}$'", name="request_digest"),
    sa.CheckConstraint("semantic_digest ~ '^[0-9a-f]{64}$'", name="semantic_digest"),
    sa.CheckConstraint("content_digest ~ '^[0-9a-f]{64}$'", name="content_digest"),
    sa.CheckConstraint("bundle_digest ~ '^[0-9a-f]{64}$'", name="bundle_digest"),
    sa.CheckConstraint("published_at >= created_at", name="published_after_creation"),
    sa.CheckConstraint("schema_version > 0", name="schema_version"),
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
    sa.ForeignKeyConstraint(
        ["confirmation_operation_id"],
        ["live_shadow_configuration_confirmations.confirmation_operation_id"],
        ondelete="RESTRICT",
    ),
    sa.ForeignKeyConstraint(["published_by_user_id"], ["users.user_id"], ondelete="RESTRICT"),
    sa.UniqueConstraint(
        "agent_installation_id",
        "configuration_version",
        name="uq_live_shadow_bundle_installation_version",
    ),
    sa.UniqueConstraint(
        "agent_installation_id",
        "request_operation_id",
        name="uq_live_shadow_bundle_installation_operation",
    ),
    sa.UniqueConstraint(
        "configuration_bundle_id",
        "organization_id",
        "facility_id",
        "site_agent_id",
        "agent_installation_id",
        name="uq_live_shadow_bundle_scope",
    ),
)

live_shadow_configuration_current_selections = sa.Table(
    "live_shadow_configuration_current_selections",
    metadata,
    sa.Column("agent_installation_id", sa.String(37), primary_key=True),
    sa.Column("organization_id", sa.String(36), nullable=False),
    sa.Column("facility_id", sa.String(36), nullable=False),
    sa.Column("site_agent_id", sa.String(38), nullable=False),
    sa.Column("selected_configuration_bundle_id", sa.String(36), nullable=False),
    sa.Column("previous_configuration_bundle_id", sa.String(36), nullable=True),
    sa.Column("selected_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("selection_reason", sa.String(16), nullable=False),
    *_record_columns(),
    sa.CheckConstraint(_opaque_id("agent_installation_id", "inst_"), name="installation_id"),
    sa.CheckConstraint(_opaque_id("selected_configuration_bundle_id", "cfg_"), name="selected_id"),
    sa.CheckConstraint(_opaque_id("previous_configuration_bundle_id", "cfg_"), name="previous_id"),
    sa.CheckConstraint("selection_reason IN ('PUBLISH', 'START', 'PAUSE')", name="reason"),
    sa.CheckConstraint(
        "previous_configuration_bundle_id IS NULL OR previous_configuration_bundle_id <> selected_configuration_bundle_id",
        name="changes",
    ),
    sa.CheckConstraint("updated_at >= created_at", name="timestamp_order"),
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
        [
            "selected_configuration_bundle_id",
            "organization_id",
            "facility_id",
            "site_agent_id",
            "agent_installation_id",
        ],
        [
            "live_shadow_configuration_bundles.configuration_bundle_id",
            "live_shadow_configuration_bundles.organization_id",
            "live_shadow_configuration_bundles.facility_id",
            "live_shadow_configuration_bundles.site_agent_id",
            "live_shadow_configuration_bundles.agent_installation_id",
        ],
        ondelete="RESTRICT",
    ),
    sa.ForeignKeyConstraint(
        [
            "previous_configuration_bundle_id",
            "organization_id",
            "facility_id",
            "site_agent_id",
            "agent_installation_id",
        ],
        [
            "live_shadow_configuration_bundles.configuration_bundle_id",
            "live_shadow_configuration_bundles.organization_id",
            "live_shadow_configuration_bundles.facility_id",
            "live_shadow_configuration_bundles.site_agent_id",
            "live_shadow_configuration_bundles.agent_installation_id",
        ],
        ondelete="RESTRICT",
    ),
)

# P2-008 projects bounded camera-operation facts separately from P1 platform
# health.  The current row advances monotonically; transitions and coverage
# gaps retain only material changes and explicit unobserved intervals.
camera_operation_current = sa.Table(
    "camera_operation_current",
    metadata,
    sa.Column("camera_id", sa.String(36), primary_key=True),
    sa.Column("organization_id", sa.String(36), nullable=False),
    sa.Column("facility_id", sa.String(36), nullable=False),
    sa.Column("site_agent_id", sa.String(38), nullable=False),
    sa.Column("agent_installation_id", sa.String(37), nullable=False),
    sa.Column("configuration_bundle_id", sa.String(36), nullable=False),
    sa.Column("configuration_content_digest", sa.String(64), nullable=False),
    sa.Column("location_profile_id", sa.String(128), nullable=False),
    sa.Column("location_profile_version", sa.Integer(), nullable=False),
    sa.Column("location_profile_content_digest", sa.String(64), nullable=False),
    sa.Column("requested_state", sa.String(16), nullable=False),
    sa.Column("acknowledged_state", sa.String(16), nullable=True),
    sa.Column("observed_state", sa.String(40), nullable=False),
    sa.Column("stream_session_id", sa.String(39), nullable=True),
    sa.Column("error_code", sa.String(64), nullable=True),
    sa.Column("clock_safety", sa.String(16), nullable=False),
    sa.Column("last_report_operation_id", sa.String(35), nullable=False),
    sa.Column("last_report_digest", sa.String(64), nullable=False),
    sa.Column("last_material_digest", sa.String(64), nullable=False),
    sa.Column("last_observed_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("last_received_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("last_transition_at", sa.DateTime(timezone=True), nullable=False),
    *_record_columns(),
    sa.CheckConstraint(_opaque_id("camera_id", "cam_"), name="camera_id"),
    sa.CheckConstraint(_opaque_id("agent_installation_id", "inst_"), name="installation_id"),
    sa.CheckConstraint(_opaque_id("configuration_bundle_id", "cfg_"), name="bundle_id"),
    sa.CheckConstraint(_opaque_id("last_report_operation_id", "op_"), name="report_id"),
    sa.CheckConstraint("configuration_content_digest ~ '^[0-9a-f]{64}$'", name="config_digest"),
    sa.CheckConstraint("location_profile_content_digest ~ '^[0-9a-f]{64}$'", name="profile_digest"),
    sa.CheckConstraint("last_report_digest ~ '^[0-9a-f]{64}$'", name="report_digest"),
    sa.CheckConstraint("last_material_digest ~ '^[0-9a-f]{64}$'", name="material_digest"),
    sa.CheckConstraint("requested_state IN ('SHADOW', 'PAUSED')", name="requested"),
    sa.CheckConstraint(
        "acknowledged_state IS NULL OR acknowledged_state IN ('SHADOW', 'PAUSED')",
        name="acknowledged",
    ),
    sa.CheckConstraint(
        "observed_state IN ('READY', 'TESTING', 'SETUP_READY', 'SHADOW_STARTING', "
        "'MONITORING', 'PAUSED', 'BLOCKED_CONFIGURATION', 'AGENT_OFFLINE', "
        "'SOURCE_AUTHENTICATION_FAILED', 'SOURCE_DECODE_FAILED', 'SOURCE_UNAVAILABLE', "
        "'INFERENCE_UNAVAILABLE', 'EVIDENCE_UNAVAILABLE', 'RUNTIME_UNAVAILABLE')",
        name="observed",
    ),
    sa.CheckConstraint(
        "stream_session_id IS NULL OR stream_session_id ~ '^stream_[0-9a-f]{32}$'", name="stream_id"
    ),
    sa.CheckConstraint(
        "error_code IS NULL OR length(btrim(error_code)) BETWEEN 1 AND 64", name="error_code"
    ),
    # P2-016 created this check through Alembic's naming convention. Preserve
    # its emitted identifier so metadata parity compares the deployed schema,
    # rather than proposing a destructive rename on every migration check.
    sa.CheckConstraint(
        "clock_safety IN ('TRUSTED', 'UNTRUSTED')",
        name=sa.schema.conv("ck_camera_operation_current_ck_camera_operation_current_48b3"),
    ),
    sa.CheckConstraint("last_received_at >= last_observed_at", name="received_after_observed"),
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
    sa.ForeignKeyConstraint(
        [
            "configuration_bundle_id",
            "organization_id",
            "facility_id",
            "site_agent_id",
            "agent_installation_id",
        ],
        [
            "live_shadow_configuration_bundles.configuration_bundle_id",
            "live_shadow_configuration_bundles.organization_id",
            "live_shadow_configuration_bundles.facility_id",
            "live_shadow_configuration_bundles.site_agent_id",
            "live_shadow_configuration_bundles.agent_installation_id",
        ],
        ondelete="RESTRICT",
    ),
)

camera_operation_transitions = sa.Table(
    "camera_operation_transitions",
    metadata,
    sa.Column("transition_id", sa.String(35), primary_key=True),
    sa.Column("organization_id", sa.String(36), nullable=False),
    sa.Column("facility_id", sa.String(36), nullable=False),
    sa.Column("site_agent_id", sa.String(38), nullable=False),
    sa.Column("agent_installation_id", sa.String(37), nullable=False),
    sa.Column("camera_id", sa.String(36), nullable=False),
    sa.Column("report_operation_id", sa.String(35), nullable=False),
    sa.Column("previous_observed_state", sa.String(40), nullable=True),
    sa.Column("observed_state", sa.String(40), nullable=False),
    sa.Column("error_code", sa.String(64), nullable=True),
    sa.Column("stream_session_id", sa.String(39), nullable=True),
    sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
    *_record_columns(mutable=False),
    sa.CheckConstraint(_opaque_id("transition_id", "op_"), name="transition_id"),
    sa.CheckConstraint(_opaque_id("report_operation_id", "op_"), name="report_id"),
    sa.CheckConstraint(_opaque_id("camera_id", "cam_"), name="camera_id"),
    sa.CheckConstraint(
        "observed_state IN ('READY', 'TESTING', 'SETUP_READY', 'SHADOW_STARTING', "
        "'MONITORING', 'PAUSED', 'BLOCKED_CONFIGURATION', 'AGENT_OFFLINE', "
        "'SOURCE_AUTHENTICATION_FAILED', 'SOURCE_DECODE_FAILED', 'SOURCE_UNAVAILABLE', "
        "'INFERENCE_UNAVAILABLE', 'EVIDENCE_UNAVAILABLE', 'RUNTIME_UNAVAILABLE')",
        name="observed",
    ),
    sa.CheckConstraint(
        "previous_observed_state IS NULL OR previous_observed_state IN "
        "('READY', 'TESTING', 'SETUP_READY', 'SHADOW_STARTING', 'MONITORING', "
        "'PAUSED', 'BLOCKED_CONFIGURATION', 'AGENT_OFFLINE', "
        "'SOURCE_AUTHENTICATION_FAILED', 'SOURCE_DECODE_FAILED', 'SOURCE_UNAVAILABLE', "
        "'INFERENCE_UNAVAILABLE', 'EVIDENCE_UNAVAILABLE', 'RUNTIME_UNAVAILABLE')",
        name="previous",
    ),
    sa.CheckConstraint(
        "error_code IS NULL OR length(btrim(error_code)) BETWEEN 1 AND 64", name="error_code"
    ),
    sa.CheckConstraint(
        "stream_session_id IS NULL OR stream_session_id ~ '^stream_[0-9a-f]{32}$'", name="stream_id"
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
        "camera_id", "report_operation_id", name="uq_camera_operation_transition_report"
    ),
)

camera_coverage_gaps = sa.Table(
    "camera_coverage_gaps",
    metadata,
    sa.Column("gap_operation_id", sa.String(35), primary_key=True),
    sa.Column("organization_id", sa.String(36), nullable=False),
    sa.Column("facility_id", sa.String(36), nullable=False),
    sa.Column("site_agent_id", sa.String(38), nullable=False),
    sa.Column("agent_installation_id", sa.String(37), nullable=False),
    sa.Column("camera_id", sa.String(36), nullable=False),
    sa.Column("prior_stream_session_id", sa.String(39), nullable=True),
    sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
    sa.Column("reason", sa.String(40), nullable=False),
    *_record_columns(),
    sa.CheckConstraint(_opaque_id("gap_operation_id", "op_"), name="gap_id"),
    sa.CheckConstraint(_opaque_id("camera_id", "cam_"), name="camera_id"),
    sa.CheckConstraint(
        "prior_stream_session_id IS NULL OR prior_stream_session_id ~ '^stream_[0-9a-f]{32}$'",
        name="stream_id",
    ),
    sa.CheckConstraint(
        "reason IN ('AGENT_OFFLINE', 'PAUSED', 'BLOCKED_CONFIGURATION', "
        "'SOURCE_AUTHENTICATION_FAILED', 'SOURCE_DECODE_FAILED', "
        "'SOURCE_UNAVAILABLE', 'INFERENCE_UNAVAILABLE', 'EVIDENCE_UNAVAILABLE', "
        "'RUNTIME_UNAVAILABLE', "
        "'RESOLUTION_CHANGED', 'RECOVERY_RESTART')",
        name="reason",
    ),
    sa.CheckConstraint("ended_at IS NULL OR ended_at >= started_at", name="time_order"),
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
)
sa.Index(
    "uq_camera_coverage_gaps_open_camera",
    camera_coverage_gaps.c.camera_id,
    unique=True,
    postgresql_where=camera_coverage_gaps.c.ended_at.is_(None),
)
sa.Index(
    "ix_camera_coverage_gaps_camera_started_at",
    camera_coverage_gaps.c.camera_id,
    camera_coverage_gaps.c.started_at.desc(),
)
sa.Index(
    "ix_camera_setup_operations_installation_pending",
    camera_setup_operations.c.agent_installation_id,
    camera_setup_operations.c.status,
    camera_setup_operations.c.requested_at,
)

# P1-027 binds a stable agent operation to one exact secret version.  The
# receipt contains provider references only; plaintext remains in Secrets
# Manager and the encrypted trust response.
credential_delivery_receipts = sa.Table(
    "credential_delivery_receipts",
    metadata,
    sa.Column("operation_identity", sa.String(39), primary_key=True),
    sa.Column("agent_installation_id", sa.String(37), nullable=False),
    sa.Column("organization_id", sa.String(36), nullable=False),
    sa.Column("facility_id", sa.String(36), nullable=False),
    sa.Column("credential_id", sa.String(37), nullable=False),
    sa.Column("credential_version", sa.Integer(), nullable=False),
    sa.Column("camera_id", sa.String(36), nullable=False),
    sa.Column("secret_reference", sa.String(2048), nullable=False),
    sa.Column("secret_version_reference", sa.String(256), nullable=False),
    *_record_columns(mutable=False),
    sa.CheckConstraint(_opaque_id("operation_identity", "op_"), name="operation_identity"),
    sa.CheckConstraint(_opaque_id("credential_id", "cred_"), name="credential_id"),
    sa.CheckConstraint(_opaque_id("camera_id", "cam_"), name="camera_id"),
    sa.CheckConstraint("credential_version > 0", name="credential_version"),
    sa.CheckConstraint(
        "length(btrim(secret_reference)) BETWEEN 1 AND 2048", name="secret_reference"
    ),
    sa.CheckConstraint(
        "length(btrim(secret_version_reference)) BETWEEN 1 AND 256", name="secret_version_reference"
    ),
    sa.ForeignKeyConstraint(
        ["agent_installation_id"],
        ["agent_installations.agent_installation_id"],
        ondelete="RESTRICT",
    ),
    sa.ForeignKeyConstraint(
        ["credential_id", "organization_id", "facility_id"],
        [
            "camera_credentials.credential_id",
            "camera_credentials.organization_id",
            "camera_credentials.facility_id",
        ],
        ondelete="RESTRICT",
    ),
    sa.ForeignKeyConstraint(
        ["camera_id", "organization_id", "facility_id"],
        ["cameras.camera_id", "cameras.organization_id", "cameras.facility_id"],
        ondelete="RESTRICT",
    ),
)

retention_policies = sa.Table(
    "retention_policies",
    metadata,
    sa.Column("organization_id", sa.String(36), primary_key=True),
    sa.Column("policy_mode", sa.String(24), nullable=False, server_default="FIXED_PHASE_1"),
    sa.Column("event_clip_days", sa.SmallInteger(), nullable=False, server_default="30"),
    sa.Column("setup_snapshot_days", sa.SmallInteger(), nullable=False, server_default="30"),
    sa.Column("evidence_metadata_months", sa.SmallInteger(), nullable=False, server_default="12"),
    *_record_columns(mutable=False),
    sa.CheckConstraint("policy_mode = 'FIXED_PHASE_1'", name="policy_mode"),
    sa.CheckConstraint("event_clip_days = 30", name="event_clip_days"),
    sa.CheckConstraint("setup_snapshot_days = 30", name="setup_snapshot_days"),
    sa.CheckConstraint("evidence_metadata_months = 12", name="evidence_metadata_months"),
    sa.CheckConstraint("schema_version > 0", name="schema_version"),
    sa.ForeignKeyConstraint(
        ["organization_id"],
        ["organizations.organization_id"],
        ondelete="RESTRICT",
    ),
)

evidence_manifests = sa.Table(
    "evidence_manifests",
    metadata,
    sa.Column("evidence_id", sa.String(36), primary_key=True),
    sa.Column("organization_id", sa.String(36), nullable=False),
    sa.Column("facility_id", sa.String(36), nullable=False),
    sa.Column("camera_id", sa.String(36), nullable=False),
    # P2 setup snapshots are bound to the exact finite operation that
    # authorized capture. Event clips and legacy/internal manifests leave this
    # coordinate null.
    sa.Column("setup_operation_id", sa.String(35), nullable=True),
    # P1-029 provenance is nullable only for pre-synchronization manifests
    # created by the P1-011 internal service.  The P1-029 wire contract
    # requires the complete traceability set before an agent can use it.
    sa.Column("event_id", sa.String(36), nullable=True),
    sa.Column("agent_installation_id", sa.String(37), nullable=True),
    sa.Column("processing_run_id", sa.String(36), nullable=True),
    sa.Column("configuration_bundle_id", sa.String(36), nullable=True),
    sa.Column("configuration_content_digest", sa.String(64), nullable=True),
    sa.Column("source_asset_id", sa.String(70), nullable=True),
    sa.Column("stream_session_id", sa.String(39), nullable=True),
    sa.Column("artifact_version", sa.SmallInteger(), nullable=True),
    sa.Column("capture_status", sa.String(16), nullable=True),
    sa.Column("capture_end_reason", sa.String(64), nullable=True),
    sa.Column("media_started_at", sa.DateTime(timezone=True), nullable=True),
    sa.Column("media_ended_at", sa.DateTime(timezone=True), nullable=True),
    sa.Column("object_kind", sa.String(32), nullable=False),
    sa.Column("object_key", sa.String(255), nullable=False),
    sa.Column("media_type", sa.String(64), nullable=False),
    sa.Column("expected_byte_size", sa.BigInteger(), nullable=False),
    sa.Column("expected_sha256", sa.String(64), nullable=False),
    sa.Column("verification_state", sa.String(16), nullable=False, server_default="PENDING"),
    sa.Column("object_version_id", sa.String(1024), nullable=True),
    sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
    sa.Column("verification_failed_at", sa.DateTime(timezone=True), nullable=True),
    sa.Column("verification_failure_code", sa.String(64), nullable=True),
    sa.Column("object_retain_until", sa.DateTime(timezone=True), nullable=False),
    sa.Column("metadata_retain_until", sa.DateTime(timezone=True), nullable=False),
    sa.Column("deletion_state", sa.String(24), nullable=False, server_default="RETAINED"),
    sa.Column("deletion_requested_at", sa.DateTime(timezone=True), nullable=True),
    sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    sa.Column("last_deletion_failure_code", sa.String(64), nullable=True),
    *_record_columns(),
    sa.CheckConstraint(_opaque_id("evidence_id", "evd_"), name="evidence_id"),
    sa.CheckConstraint(
        "(event_id IS NULL AND agent_installation_id IS NULL AND processing_run_id IS NULL "
        "AND configuration_bundle_id IS NULL AND configuration_content_digest IS NULL "
        "AND source_asset_id IS NULL "
        "AND stream_session_id IS NULL AND artifact_version IS NULL "
        "AND capture_status IS NULL AND capture_end_reason IS NULL "
        "AND media_started_at IS NULL AND media_ended_at IS NULL) OR "
        "(event_id ~ '^evt_[0-9a-f]{32}$' "
        "AND agent_installation_id ~ '^inst_[0-9a-f]{32}$' "
        "AND processing_run_id ~ '^run_[0-9a-f]{32}$' "
        "AND artifact_version > 0 "
        "AND capture_status IN ('COMPLETE', 'TRUNCATED') "
        "AND ((source_asset_id ~ '^asset_[0-9a-f]{64}$' AND stream_session_id IS NULL) "
        "OR (source_asset_id IS NULL AND stream_session_id ~ '^stream_[0-9a-f]{32}$')) "
        "AND ((configuration_bundle_id IS NULL AND configuration_content_digest IS NULL) "
        "OR (configuration_bundle_id ~ '^cfg_[0-9a-f]{32}$' "
        "AND configuration_content_digest ~ '^[0-9a-f]{64}$')) "
        "AND (media_started_at IS NULL OR (media_ended_at IS NOT NULL "
        "AND media_ended_at >= media_started_at)))",
        name="synchronization_traceability",
    ),
    sa.CheckConstraint(
        "object_kind IN ('EVENT_CLIP', 'SETUP_SNAPSHOT')",
        name="object_kind",
    ),
    sa.CheckConstraint(
        "setup_operation_id IS NULL OR (object_kind = 'SETUP_SNAPSHOT' "
        "AND setup_operation_id ~ '^op_[0-9a-f]{32}$')",
        name="setup_operation_binding",
    ),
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
        "AND verified_at IS NULL AND verification_failed_at IS NULL "
        "AND verification_failure_code IS NULL) OR "
        "(verification_state = 'VERIFIED' AND object_version_id IS NOT NULL "
        "AND verified_at IS NOT NULL AND verification_failed_at IS NULL "
        "AND verification_failure_code IS NULL) OR "
        "(verification_state = 'FAILED' AND object_version_id IS NULL "
        "AND verified_at IS NULL AND verification_failed_at IS NOT NULL "
        "AND verification_failure_code IS NOT NULL))",
        name="verification_state",
    ),
    sa.CheckConstraint(
        "verification_failure_code IS NULL OR verification_failure_code ~ '^[A-Z][A-Z0-9_]{0,63}$'",
        name="verification_failure_code",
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
        "verified_at IS NULL OR verified_at >= created_at",
        name="verified_order",
    ),
    sa.CheckConstraint(
        "verification_failed_at IS NULL OR verification_failed_at >= created_at",
        name="verification_failed_order",
    ),
    sa.CheckConstraint(
        "deletion_requested_at IS NULL OR deletion_requested_at >= created_at",
        name="deletion_requested_order",
    ),
    sa.CheckConstraint(
        "deleted_at IS NULL OR deleted_at >= deletion_requested_at",
        name="deleted_order",
    ),
    sa.CheckConstraint("schema_version > 0", name="schema_version"),
    sa.CheckConstraint("updated_at >= created_at", name="timestamp_order"),
    sa.ForeignKeyConstraint(
        ["organization_id"],
        ["retention_policies.organization_id"],
        ondelete="RESTRICT",
    ),
    sa.ForeignKeyConstraint(
        ["organization_id", "facility_id"],
        ["facilities.organization_id", "facilities.facility_id"],
        ondelete="RESTRICT",
    ),
    sa.ForeignKeyConstraint(
        ["camera_id", "organization_id", "facility_id"],
        ["cameras.camera_id", "cameras.organization_id", "cameras.facility_id"],
        ondelete="RESTRICT",
    ),
    sa.ForeignKeyConstraint(
        ["agent_installation_id"],
        ["agent_installations.agent_installation_id"],
        ondelete="RESTRICT",
    ),
    sa.ForeignKeyConstraint(
        ["setup_operation_id", "camera_id"],
        ["camera_setup_operations.operation_id", "camera_setup_operations.camera_id"],
        ondelete="RESTRICT",
    ),
    sa.UniqueConstraint("object_key"),
    sa.UniqueConstraint(
        "setup_operation_id", name="uq_evidence_manifests_setup_operation"
    ),
    sa.UniqueConstraint("evidence_id", "organization_id", "facility_id"),
)

evidence_delivery_receipts = sa.Table(
    "evidence_delivery_receipts",
    metadata,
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
    *_record_columns(mutable=False),
    sa.CheckConstraint(_opaque_id("outbox_item_id", "outbox_"), name="outbox_item_id"),
    sa.CheckConstraint(_opaque_id("event_id", "evt_"), name="event_id"),
    sa.CheckConstraint(_opaque_id("evidence_id", "evd_"), name="evidence_id"),
    sa.CheckConstraint(_opaque_id("camera_id", "cam_"), name="camera_id"),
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
    sa.ForeignKeyConstraint(
        ["outbox_item_id"], ["idempotency_receipts.outbox_item_id"], ondelete="RESTRICT"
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
    sa.ForeignKeyConstraint(
        [
            "event_id",
            "organization_id",
            "facility_id",
            "site_agent_id",
            "agent_installation_id",
            "camera_id",
        ],
        [
            "event_lifecycle_events.event_id",
            "event_lifecycle_events.organization_id",
            "event_lifecycle_events.facility_id",
            "event_lifecycle_events.site_agent_id",
            "event_lifecycle_events.agent_installation_id",
            "event_lifecycle_events.camera_id",
        ],
        ondelete="RESTRICT",
    ),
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

agent_request_receipts = sa.Table(
    "agent_request_receipts",
    metadata,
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
    *_record_columns(mutable=False),
    sa.CheckConstraint(_opaque_id("message_id", "msg_"), name="message_id"),
    sa.CheckConstraint(
        "operation_identity ~ '^((op|outbox)_[0-9a-f]{32})$'",
        name="operation_identity",
    ),
    sa.CheckConstraint(
        "contract_name ~ '^[a-z][a-z0-9]*([._-][a-z0-9]+)*$'",
        name="contract_name",
    ),
    sa.CheckConstraint("contract_schema_version > 0", name="contract_schema_version"),
    sa.CheckConstraint(
        "operation_kind ~ '^[a-z][a-z0-9]*([._-][a-z0-9]+)*$'",
        name="operation_kind",
    ),
    sa.CheckConstraint("payload_digest ~ '^[0-9a-f]{64}$'", name="payload_digest"),
    sa.CheckConstraint("envelope_digest ~ '^[0-9a-f]{64}$'", name="envelope_digest"),
    sa.CheckConstraint("schema_version > 0", name="schema_version"),
    sa.ForeignKeyConstraint(
        ["agent_installation_id"],
        ["agent_installations.agent_installation_id"],
        ondelete="RESTRICT",
    ),
    sa.UniqueConstraint("operation_identity", name="uq_agent_request_receipts_operation_identity"),
)

# P1-034 keeps the customer-visible current projection separate from the AWS
# IoT Shadow cache.  The Shadow is the latest device-reported document; this
# compact relational row makes an authorized, server-time-derived answer
# available without turning routine heartbeats into relational history.
agent_health_current = sa.Table(
    "agent_health_current",
    metadata,
    sa.Column("agent_installation_id", sa.String(37), primary_key=True),
    sa.Column("organization_id", sa.String(36), nullable=False),
    sa.Column("facility_id", sa.String(36), nullable=False),
    sa.Column("site_agent_id", sa.String(38), nullable=False),
    sa.Column("last_observation_id", sa.String(36), nullable=False),
    sa.Column("last_observation_sequence", sa.BigInteger(), nullable=False),
    sa.Column("last_payload_digest", sa.String(64), nullable=False),
    sa.Column("last_observed_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("last_received_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("reported_snapshot", postgresql.JSONB(), nullable=False),
    sa.Column("configuration_status", sa.String(16), nullable=False),
    sa.Column("health_state", sa.String(16), nullable=False),
    sa.Column("shadow_version", sa.BigInteger(), nullable=True),
    sa.Column("shadow_synced_at", sa.DateTime(timezone=True), nullable=True),
    *_record_columns(),
    sa.CheckConstraint(_opaque_id("agent_installation_id", "inst_"), name="agent_installation_id"),
    sa.CheckConstraint(_opaque_id("last_observation_id", "msg_"), name="last_observation_id"),
    sa.CheckConstraint("last_observation_sequence > 0", name="last_observation_sequence"),
    sa.CheckConstraint("last_payload_digest ~ '^[0-9a-f]{64}$'", name="last_payload_digest"),
    sa.CheckConstraint(
        "configuration_status IN ('NONE', 'APPLIED', 'REJECTED', 'UNAVAILABLE')",
        name="configuration_status",
    ),
    sa.CheckConstraint(
        "health_state IN ('HEALTHY', 'DEGRADED', 'STALE', 'OFFLINE', 'UNPAIRED', 'REVOKED')",
        name="health_state",
    ),
    sa.CheckConstraint("shadow_version IS NULL OR shadow_version > 0", name="shadow_version"),
    sa.CheckConstraint(
        "shadow_synced_at IS NULL OR shadow_synced_at >= last_received_at",
        name="shadow_sync_after_received",
    ),
    sa.CheckConstraint("schema_version > 0", name="schema_version"),
    sa.CheckConstraint("updated_at >= created_at", name="timestamp_order"),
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
)

agent_health_transitions = sa.Table(
    "agent_health_transitions",
    metadata,
    sa.Column("transition_id", sa.String(35), primary_key=True),
    sa.Column("organization_id", sa.String(36), nullable=False),
    sa.Column("facility_id", sa.String(36), nullable=False),
    sa.Column("site_agent_id", sa.String(38), nullable=False),
    sa.Column("agent_installation_id", sa.String(37), nullable=False),
    sa.Column("transition_kind", sa.String(32), nullable=False),
    sa.Column("previous_state", sa.String(16), nullable=True),
    sa.Column("current_state", sa.String(16), nullable=True),
    sa.Column("observation_id", sa.String(36), nullable=True),
    sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
    *_record_columns(mutable=False),
    sa.CheckConstraint(_opaque_id("transition_id", "op_"), name="transition_id"),
    sa.CheckConstraint(
        "transition_kind IN ('STATE', 'CONFIGURATION_REJECTED', 'CONFIGURATION_RECOVERED')",
        name="transition_kind",
    ),
    sa.CheckConstraint(
        "previous_state IS NULL OR previous_state IN ('HEALTHY', 'DEGRADED', 'STALE', 'OFFLINE', 'UNPAIRED', 'REVOKED')",
        name="previous_state",
    ),
    sa.CheckConstraint(
        "current_state IS NULL OR current_state IN ('HEALTHY', 'DEGRADED', 'STALE', 'OFFLINE', 'UNPAIRED', 'REVOKED')",
        name="current_state",
    ),
    sa.CheckConstraint(
        "observation_id IS NULL OR observation_id ~ '^msg_[0-9a-f]{32}$'",
        name="observation_id",
    ),
    sa.CheckConstraint(
        "((transition_kind = 'STATE' AND current_state IS NOT NULL) OR "
        "(transition_kind IN ('CONFIGURATION_REJECTED', 'CONFIGURATION_RECOVERED') "
        "AND current_state IS NULL))",
        name="transition_shape",
    ),
    sa.CheckConstraint("schema_version > 0", name="schema_version"),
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
)

agent_request_denials = sa.Table(
    "agent_request_denials",
    metadata,
    sa.Column("denial_id", sa.String(35), primary_key=True),
    sa.Column("certificate_principal", sa.String(64), nullable=False),
    sa.Column("agent_installation_id", sa.String(37), nullable=True),
    sa.Column("error_code", sa.String(32), nullable=False),
    sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
    *_record_columns(mutable=False),
    sa.CheckConstraint(_opaque_id("denial_id", "op_"), name="denial_id"),
    sa.CheckConstraint("certificate_principal ~ '^[0-9a-f]{64}$'", name="certificate_principal"),
    sa.CheckConstraint(
        "error_code IN ('INVALID_REQUEST', 'UNAUTHORIZED', 'FORBIDDEN', "
        "'REPLAY_DETECTED', 'REQUEST_EXPIRED')",
        name="error_code",
    ),
    sa.CheckConstraint("schema_version > 0", name="schema_version"),
    sa.ForeignKeyConstraint(
        ["agent_installation_id"],
        ["agent_installations.agent_installation_id"],
        ondelete="RESTRICT",
    ),
)

FOUNDATION_TABLE_NAMES = frozenset(metadata.tables)

sa.Index(
    "ix_audit_records_organization_id_occurred_at",
    audit_records.c.organization_id,
    audit_records.c.occurred_at,
)
sa.Index(
    "ix_agent_request_denials_certificate_principal_occurred_at",
    agent_request_denials.c.certificate_principal,
    agent_request_denials.c.occurred_at,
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
sa.Index(
    "ix_evidence_manifests_scope_retain_until",
    evidence_manifests.c.organization_id,
    evidence_manifests.c.facility_id,
    evidence_manifests.c.object_retain_until,
)
sa.Index(
    "ix_evidence_manifests_deletion_retain_until",
    evidence_manifests.c.deletion_state,
    evidence_manifests.c.object_retain_until,
)
sa.Index(
    "ix_evidence_manifests_event_id",
    evidence_manifests.c.organization_id,
    evidence_manifests.c.facility_id,
    evidence_manifests.c.event_id,
)
sa.Index(
    "ix_event_lifecycle_events_scope_occurred_at",
    event_lifecycle_events.c.organization_id,
    event_lifecycle_events.c.facility_id,
    event_lifecycle_events.c.occurred_at,
)
sa.Index(
    "ix_pairing_challenges_facility_status_expiry",
    pairing_challenges.c.organization_id,
    pairing_challenges.c.facility_id,
    pairing_challenges.c.status,
    pairing_challenges.c.expires_at,
)
sa.Index(
    "ix_agent_device_certificates_installation_status",
    agent_device_certificates.c.agent_installation_id,
    agent_device_certificates.c.status,
)
sa.Index(
    "ix_agent_trust_operations_installation_status",
    agent_trust_operations.c.agent_installation_id,
    agent_trust_operations.c.status,
)
sa.Index(
    "ix_agent_health_transitions_installation_occurred_at",
    agent_health_transitions.c.agent_installation_id,
    agent_health_transitions.c.occurred_at,
)
__all__ = [
    "FOUNDATION_TABLE_NAMES",
    "agent_device_certificates",
    "agent_health_current",
    "agent_health_transitions",
    "agent_installations",
    "agent_request_denials",
    "agent_request_receipts",
    "agent_trust_operations",
    "audit_records",
    "camera_coverage_gaps",
    "camera_credentials",
    "camera_location_profiles",
    "camera_operation_current",
    "camera_operation_transitions",
    "camera_setup_operations",
    "cameras",
    "configuration_acknowledgements",
    "configuration_bundles",
    "configuration_current_selections",
    "credential_delivery_receipts",
    "event_lifecycle_events",
    "event_lifecycle_receipts",
    "evidence_delivery_receipts",
    "evidence_manifests",
    "facilities",
    "facility_role_assignments",
    "idempotency_receipts",
    "live_event_evidence_provenance",
    "live_event_reviews",
    "live_shadow_configuration_bundles",
    "live_shadow_configuration_confirmations",
    "live_shadow_configuration_current_selections",
    "metadata",
    "organization_memberships",
    "organization_role_assignments",
    "organizations",
    "pairing_challenges",
    "retention_policies",
    "site_agents",
    "user_invitations",
    "users",
]
