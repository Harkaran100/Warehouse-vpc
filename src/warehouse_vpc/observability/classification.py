"""Fail-closed field classification for every Phase 1 output channel."""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType
from typing import NamedTuple


class OutputChannel(StrEnum):
    CLOUD_LOG = "cloud_log"
    EDGE_LOG = "edge_log"
    SAFE_ERROR = "safe_error"
    METRIC = "metric"
    AUDIT = "audit"
    DIAGNOSTIC = "diagnostic"
    EXPORT = "export"
    TEST_SNAPSHOT = "test_snapshot"


IMPLEMENTED_OUTPUT_CHANNELS = frozenset(OutputChannel)


class DataClassification(StrEnum):
    PUBLIC = "public"
    OPERATIONAL_SENSITIVE = "operational_sensitive"
    CUSTOMER_SENSITIVE = "customer_sensitive"
    SECRET = "secret"  # noqa: S105 - classification label, not credential material
    PROHIBITED = "prohibited"


class FieldPolicy(NamedTuple):
    """Tuple-backed policy which cannot be reassigned through object.__setattr__."""

    classification: DataClassification
    channels: frozenset[OutputChannel]


_ALL = IMPLEMENTED_OUTPUT_CHANNELS
_LOGS = frozenset({OutputChannel.CLOUD_LOG, OutputChannel.EDGE_LOG})
_NON_METRIC = _ALL - {OutputChannel.METRIC}


def _policy(
    classification: DataClassification,
    channels: frozenset[OutputChannel] = _NON_METRIC,
) -> FieldPolicy:
    return FieldPolicy(classification=classification, channels=channels)


# This is intentionally one explicit registry. Adding a field is a security review
# event; unknown names and fields outside their channel fail serialization.
FIELD_POLICIES: Mapping[str, FieldPolicy] = MappingProxyType(
    {
        # Structured log vocabulary.
        "timestamp": _policy(DataClassification.OPERATIONAL_SENSITIVE, _LOGS),
        "level": _policy(DataClassification.PUBLIC, _LOGS),
        "event": _policy(DataClassification.PUBLIC, _LOGS),
        "component": _policy(DataClassification.PUBLIC),
        "service": _policy(DataClassification.PUBLIC),
        "environment": _policy(DataClassification.PUBLIC),
        "outcome": _policy(DataClassification.PUBLIC),
        "duration_ms": _policy(DataClassification.OPERATIONAL_SENSITIVE),
        "attempt": _policy(DataClassification.OPERATIONAL_SENSITIVE),
        "count": _policy(DataClassification.OPERATIONAL_SENSITIVE),
        "byte_count": _policy(DataClassification.OPERATIONAL_SENSITIVE),
        "exception_type": _policy(DataClassification.OPERATIONAL_SENSITIVE, _LOGS),
        # Correlation and durable identities are useful context, but never metric dimensions.
        "correlation_id": _policy(DataClassification.OPERATIONAL_SENSITIVE, _NON_METRIC),
        "operation_id": _policy(DataClassification.OPERATIONAL_SENSITIVE, _NON_METRIC),
        "organization_id": _policy(DataClassification.CUSTOMER_SENSITIVE, _NON_METRIC),
        "facility_id": _policy(DataClassification.CUSTOMER_SENSITIVE, _NON_METRIC),
        "user_id": _policy(DataClassification.CUSTOMER_SENSITIVE, _NON_METRIC),
        "invitation_id": _policy(DataClassification.CUSTOMER_SENSITIVE, _NON_METRIC),
        "site_agent_id": _policy(DataClassification.CUSTOMER_SENSITIVE, _NON_METRIC),
        "agent_installation_id": _policy(DataClassification.CUSTOMER_SENSITIVE, _NON_METRIC),
        "camera_id": _policy(DataClassification.CUSTOMER_SENSITIVE, _NON_METRIC),
        "procedure_id": _policy(DataClassification.OPERATIONAL_SENSITIVE, _NON_METRIC),
        "event_id": _policy(DataClassification.CUSTOMER_SENSITIVE, _NON_METRIC),
        "evidence_id": _policy(DataClassification.CUSTOMER_SENSITIVE, _NON_METRIC),
        "outbox_item_id": _policy(DataClassification.CUSTOMER_SENSITIVE, _NON_METRIC),
        # Safe errors and audit records.
        "code": _policy(DataClassification.PUBLIC, _NON_METRIC),
        "message": _policy(DataClassification.PUBLIC, frozenset({OutputChannel.SAFE_ERROR})),
        "retry_disposition": _policy(
            DataClassification.PUBLIC, frozenset({OutputChannel.SAFE_ERROR})
        ),
        "issues": _policy(DataClassification.PUBLIC, frozenset({OutputChannel.SAFE_ERROR})),
        "path": _policy(DataClassification.PUBLIC, frozenset({OutputChannel.SAFE_ERROR})),
        "action": _policy(DataClassification.OPERATIONAL_SENSITIVE, _NON_METRIC),
        "actor_type": _policy(DataClassification.OPERATIONAL_SENSITIVE, _NON_METRIC),
        "resource_type": _policy(DataClassification.OPERATIONAL_SENSITIVE, _NON_METRIC),
        "result": _policy(DataClassification.PUBLIC, _NON_METRIC),
        "role": _policy(DataClassification.OPERATIONAL_SENSITIVE, _NON_METRIC),
        # Bounded diagnostics and exports.
        "schema_version": _policy(DataClassification.PUBLIC, _NON_METRIC),
        "generated_at": _policy(DataClassification.OPERATIONAL_SENSITIVE, _NON_METRIC),
        "software_version": _policy(DataClassification.OPERATIONAL_SENSITIVE, _NON_METRIC),
        "config_version": _policy(DataClassification.OPERATIONAL_SENSITIVE, _NON_METRIC),
        "runtime_state": _policy(DataClassification.OPERATIONAL_SENSITIVE, _NON_METRIC),
        "entries": _policy(DataClassification.OPERATIONAL_SENSITIVE, _NON_METRIC),
        # Metric emission is deliberately absent: only MetricPoint may emit metrics.
        "operation_kind": _policy(DataClassification.PUBLIC),
        "failure_class": _policy(DataClassification.PUBLIC),
        "error_code": _policy(DataClassification.PUBLIC),
        # Recognized secret fields are always replaced as defense in depth.
        "secret": _policy(DataClassification.SECRET),
        "password": _policy(DataClassification.SECRET),
        "token": _policy(DataClassification.SECRET),
        "credential": _policy(DataClassification.SECRET),
        "credential_value": _policy(DataClassification.SECRET),
        "private_key": _policy(DataClassification.SECRET),
        "rtsp_url": _policy(DataClassification.SECRET),
        "presigned_url": _policy(DataClassification.SECRET),
        # These data classes have no valid telemetry representation.
        "frame": _policy(DataClassification.PROHIBITED, frozenset()),
        "clip": _policy(DataClassification.PROHIBITED, frozenset()),
        "raw_customer_input": _policy(DataClassification.PROHIBITED, frozenset()),
        "stack_locals": _policy(DataClassification.PROHIBITED, frozenset()),
    }
)


class UnsafeTelemetryField(ValueError):
    """A field has no explicitly approved representation on this channel."""


def require_field_policy(name: str, channel: OutputChannel) -> FieldPolicy:
    policy = FIELD_POLICIES.get(name)
    if policy is None:
        raise UnsafeTelemetryField(f"telemetry field is not classified: {name!r}")
    if channel not in policy.channels:
        raise UnsafeTelemetryField(f"telemetry field {name!r} is prohibited on {channel.value}")
    return policy
