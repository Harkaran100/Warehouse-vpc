"""Persist bounded edge-declared live evidence failures."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "p2_028_001"
down_revision = "p2_025_001"
branch_labels = None
depends_on = None

_FAILURE_CHECK = (
    "(evidence_status = 'FAILED' AND (evidence_failure_code IS NULL OR "
    "evidence_failure_code IN "
    "('GAP_BOUNDARY', 'DISK_RESERVE_LOW', "
    "'INSUFFICIENT_FRAMES', 'ENCODER_FAILED', 'ARTIFACT_INVALID', "
    "'RECOVERY_FAILED'))) OR "
    "(evidence_status <> 'FAILED' AND evidence_failure_code IS NULL)"
)

_OBSERVED_CHECK = (
    "observed_state IN ('READY', 'TESTING', 'SETUP_READY', 'SHADOW_STARTING', "
    "'MONITORING', 'PAUSED', 'BLOCKED_CONFIGURATION', 'AGENT_OFFLINE', "
    "'SOURCE_AUTHENTICATION_FAILED', 'SOURCE_DECODE_FAILED', 'SOURCE_UNAVAILABLE', "
    "'INFERENCE_UNAVAILABLE', 'EVIDENCE_UNAVAILABLE', 'RUNTIME_UNAVAILABLE')"
)
_PREVIOUS_CHECK = (
    "previous_observed_state IS NULL OR previous_observed_state IN "
    "('READY', 'TESTING', 'SETUP_READY', 'SHADOW_STARTING', 'MONITORING', "
    "'PAUSED', 'BLOCKED_CONFIGURATION', 'AGENT_OFFLINE', "
    "'SOURCE_AUTHENTICATION_FAILED', 'SOURCE_DECODE_FAILED', 'SOURCE_UNAVAILABLE', "
    "'INFERENCE_UNAVAILABLE', 'EVIDENCE_UNAVAILABLE', 'RUNTIME_UNAVAILABLE')"
)
_GAP_REASON_CHECK = (
    "reason IN ('AGENT_OFFLINE', 'PAUSED', 'BLOCKED_CONFIGURATION', "
    "'SOURCE_AUTHENTICATION_FAILED', 'SOURCE_DECODE_FAILED', 'SOURCE_UNAVAILABLE', "
    "'INFERENCE_UNAVAILABLE', 'EVIDENCE_UNAVAILABLE', 'RUNTIME_UNAVAILABLE', "
    "'RESOLUTION_CHANGED', "
    "'RECOVERY_RESTART')"
)


def upgrade() -> None:
    for table in ("event_lifecycle_events", "event_lifecycle_receipts"):
        op.add_column(
            table,
            sa.Column("evidence_failure_code", sa.String(32), nullable=True),
        )
        op.create_check_constraint("evidence_failure_code", table, _FAILURE_CHECK)
    constraints = (
        ("camera_operation_current", "observed", _OBSERVED_CHECK),
        ("camera_operation_transitions", "observed", _OBSERVED_CHECK),
        ("camera_operation_transitions", "previous", _PREVIOUS_CHECK),
        ("camera_coverage_gaps", "reason", _GAP_REASON_CHECK),
    )
    for table, name, condition in constraints:
        # P2-008 created these checks through the active naming convention.
        # Mark the emitted identifier as already converted; otherwise Alembic
        # applies the convention a second time and PostgreSQL truncates the
        # resulting double-prefixed name, which cannot match the deployed DDL.
        op.drop_constraint(op.f(f"ck_{table}_{name}"), table, type_="check")
        op.create_check_constraint(name, table, condition)


def downgrade() -> None:
    raise RuntimeError("cloud schema downgrades are prohibited; repair forward")
