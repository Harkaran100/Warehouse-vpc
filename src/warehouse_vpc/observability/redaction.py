"""Central bounded serializer with secret redaction as defense in depth."""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping, Sequence
from datetime import datetime
from types import MappingProxyType
from typing import Final

from warehouse_vpc.contracts.identity import IdentityKind, require_identity
from warehouse_vpc.observability.classification import (
    DataClassification,
    OutputChannel,
    UnsafeTelemetryField,
    require_field_policy,
)

REDACTED: Final = "[REDACTED]"
MAX_FIELDS: Final = 48
MAX_SEQUENCE_ITEMS: Final = 48
MAX_DEPTH: Final = 5
MAX_STRING_LENGTH: Final = 512
MAX_SERIALIZED_BYTES: Final = 32 * 1024

type TelemetryScalar = str | int | float | bool | None
type TelemetryValue = TelemetryScalar | Mapping[str, TelemetryValue] | Sequence[TelemetryValue]

_CANARY = re.compile(r"WVPC_CANARY_[A-Z0-9_-]{8,}")
_BEARER = re.compile(r"(?i)\bbearer\s+[a-z0-9._~+/=-]{12,}")
_BASIC = re.compile(r"(?i)\bbasic\s+[a-z0-9+/=]{12,}")
_URL_USERINFO = re.compile(r"(?i)([a-z][a-z0-9+.-]*://)[^/@\s]+@")
_PRIVATE_KEY = re.compile(
    r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----.*?"
    r"-----END (?:RSA |EC |OPENSSH )?PRIVATE KEY-----",
    re.DOTALL,
)
_TOKEN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:+-]{0,159}$")
_FIELD_PATH = re.compile(r"^[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*|\[[0-9]{1,4}\])*$")
_IDENTITY_FIELDS: Mapping[str, IdentityKind] = MappingProxyType(
    {
        "correlation_id": IdentityKind.CORRELATION,
        "operation_id": IdentityKind.OPERATION,
        "organization_id": IdentityKind.ORGANIZATION,
        "facility_id": IdentityKind.FACILITY,
        "user_id": IdentityKind.USER,
        "invitation_id": IdentityKind.INVITATION,
        "site_agent_id": IdentityKind.SITE_AGENT,
        "agent_installation_id": IdentityKind.AGENT_INSTALLATION,
        "camera_id": IdentityKind.CAMERA,
        "event_id": IdentityKind.EVENT,
        "evidence_id": IdentityKind.EVIDENCE,
        "outbox_item_id": IdentityKind.OUTBOX_ITEM,
    }
)
_SAFE_ERROR_MESSAGES = frozenset(
    {
        "The request is invalid.",
        "The request exceeds the allowed size.",
        "The contract version is not supported.",
        "The requested capability is not supported.",
        "Authentication is required.",
        "The operation is not permitted.",
        "The requested resource was not found.",
        "The operation conflicts with the current state.",
        "The operation failed an integrity check.",
        "The request was rejected by replay protection.",
        "The request is outside the accepted time window.",
        "The service is temporarily rate limited.",
        "The service is temporarily unavailable.",
        "The operation could not be completed.",
    }
)
_CONTAINER_FIELDS = frozenset({"entries", "issues", "dimensions"})
_INTEGER_FIELDS = frozenset({"schema_version", "attempt", "count", "byte_count"})
_NUMBER_FIELDS = frozenset({"duration_ms", "value"})


class UnsafeTelemetryValue(ValueError):
    """A telemetry value is unbounded, malformed, or unsupported."""


def redact_text(value: str) -> str:
    """Remove recognizable credential material without preserving a derivative."""

    redacted = _PRIVATE_KEY.sub(REDACTED, value)
    redacted = _URL_USERINFO.sub(r"\1[REDACTED]@", redacted)
    redacted = _BEARER.sub(REDACTED, redacted)
    redacted = _BASIC.sub(REDACTED, redacted)
    redacted = _CANARY.sub(REDACTED, redacted)
    if len(redacted) > MAX_STRING_LENGTH:
        raise UnsafeTelemetryValue("telemetry string exceeds the bounded length")
    return redacted


def _sanitize_value(
    value: TelemetryValue,
    channel: OutputChannel,
    *,
    field_name: str,
    depth: int,
) -> TelemetryValue:
    if depth > MAX_DEPTH:
        raise UnsafeTelemetryValue("telemetry nesting exceeds the bounded depth")
    if field_name in _CONTAINER_FIELDS and not (
        isinstance(value, Mapping)
        or (isinstance(value, Sequence) and not isinstance(value, str | bytes | bytearray))
    ):
        raise UnsafeTelemetryValue(f"telemetry field {field_name!r} requires a container")
    if field_name in _INTEGER_FIELDS:
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise UnsafeTelemetryValue(
                f"telemetry field {field_name!r} requires a non-negative integer"
            )
        return value
    if field_name in _NUMBER_FIELDS:
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise UnsafeTelemetryValue(
                f"telemetry field {field_name!r} requires a non-negative number"
            )
        if not math.isfinite(value) or value < 0:
            raise UnsafeTelemetryValue(
                f"telemetry field {field_name!r} requires a finite non-negative number"
            )
        return value
    if value is None or isinstance(value, bool | int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise UnsafeTelemetryValue("telemetry numbers must be finite")
        return value
    if isinstance(value, str):
        redacted = redact_text(value)
        if redacted != value:
            raise UnsafeTelemetryValue(
                f"secret-like material is prohibited in non-secret field {field_name!r}"
            )
        identity_kind = _IDENTITY_FIELDS.get(field_name)
        if identity_kind is not None:
            try:
                return require_identity(value, identity_kind, field_name)
            except (TypeError, ValueError):
                raise UnsafeTelemetryValue(
                    f"telemetry field {field_name!r} requires its exact opaque identity"
                ) from None
        if field_name in {"timestamp", "generated_at"}:
            try:
                parsed = datetime.fromisoformat(value)
            except ValueError:
                raise UnsafeTelemetryValue(
                    f"telemetry field {field_name!r} requires an ISO-8601 timestamp"
                ) from None
            if parsed.utcoffset() is None:
                raise UnsafeTelemetryValue(
                    f"telemetry field {field_name!r} requires a timezone-aware timestamp"
                )
            return value
        if field_name == "message":
            if value not in _SAFE_ERROR_MESSAGES:
                raise UnsafeTelemetryValue("safe error message is not allowlisted")
            return value
        if field_name == "path":
            if _FIELD_PATH.fullmatch(value) is None:
                raise UnsafeTelemetryValue("safe error field path is not a schema path")
            return value
        if _TOKEN.fullmatch(value) is None:
            raise UnsafeTelemetryValue(
                f"telemetry field {field_name!r} requires a bounded semantic token"
            )
        return value
    if isinstance(value, Mapping):
        return sanitize_fields(channel, value, _depth=depth)
    if isinstance(value, Sequence) and not isinstance(value, bytes | bytearray):
        if len(value) > MAX_SEQUENCE_ITEMS:
            raise UnsafeTelemetryValue("telemetry sequence exceeds the bounded size")
        return [
            _sanitize_value(item, channel, field_name=field_name, depth=depth + 1) for item in value
        ]
    raise UnsafeTelemetryValue(f"unsupported telemetry value type: {type(value).__name__}")


def sanitize_fields(
    channel: OutputChannel,
    fields: Mapping[str, TelemetryValue],
    *,
    _depth: int = 0,
) -> dict[str, TelemetryValue]:
    """Validate every key against the central registry and return safe values."""

    if channel is OutputChannel.METRIC:
        raise UnsafeTelemetryField("metrics must be emitted through MetricPoint")
    if len(fields) > MAX_FIELDS:
        raise UnsafeTelemetryValue("telemetry object exceeds the bounded field count")
    sanitized: dict[str, TelemetryValue] = {}
    for name, value in fields.items():
        if not isinstance(name, str):
            raise UnsafeTelemetryValue("telemetry field names must be strings")
        policy = require_field_policy(name, channel)
        if policy.classification is DataClassification.SECRET:
            sanitized[name] = REDACTED
            continue
        sanitized[name] = _sanitize_value(
            value,
            channel,
            field_name=name,
            depth=_depth + 1,
        )
    return sanitized


def serialize_fields(channel: OutputChannel, fields: Mapping[str, TelemetryValue]) -> bytes:
    """Produce one deterministic compact JSON output after fail-closed validation."""

    sanitized = sanitize_fields(channel, fields)
    encoded = json.dumps(
        sanitized,
        ensure_ascii=True,
        allow_nan=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    if len(encoded) > MAX_SERIALIZED_BYTES:
        raise UnsafeTelemetryValue("serialized telemetry exceeds the bounded size")
    return encoded
