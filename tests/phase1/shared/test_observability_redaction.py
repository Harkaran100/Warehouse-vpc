from __future__ import annotations

import io
import json

import pytest

from warehouse_vpc.contracts.errors import ErrorCode
from warehouse_vpc.contracts.identity import IdentityKind, new_identity
from warehouse_vpc.observability import (
    REDACTED,
    Canary,
    CanaryClass,
    CloudJsonLogSink,
    Correlation,
    OutputChannel,
    StructuredLogger,
    UnsafeTelemetryField,
    UnsafeTelemetryValue,
    bind_correlation,
    current_correlation,
    safe_error,
    serialize_fields,
    serialize_safe_error,
)
from warehouse_vpc.observability.classification import (
    FIELD_POLICIES,
    DataClassification,
)
from warehouse_vpc.observability.redaction import _IDENTITY_FIELDS


def test_fields_are_allowlisted_and_channel_scoped_fail_closed() -> None:
    with pytest.raises(UnsafeTelemetryField, match="not classified"):
        serialize_fields(OutputChannel.CLOUD_LOG, {"unreviewed_new_field": "value"})
    with pytest.raises(UnsafeTelemetryField, match="MetricPoint"):
        serialize_fields(OutputChannel.METRIC, {"camera_id": new_identity(IdentityKind.CAMERA)})
    with pytest.raises(UnsafeTelemetryField, match="prohibited"):
        serialize_fields(OutputChannel.DIAGNOSTIC, {"frame": "synthetic bytes"})


def test_generic_metric_serialization_and_registry_mutation_are_impossible() -> None:
    with pytest.raises(UnsafeTelemetryField, match="MetricPoint"):
        serialize_fields(
            OutputChannel.METRIC,
            {"environment": "test", "service": "api", "count": 1},
        )
    with pytest.raises(TypeError):
        FIELD_POLICIES["unreviewed"] = FIELD_POLICIES["service"]  # type: ignore[index]
    with pytest.raises(TypeError):
        _IDENTITY_FIELDS["unreviewed_id"] = IdentityKind.CAMERA  # type: ignore[index]
    with pytest.raises(AttributeError):
        FIELD_POLICIES["service"].channels.add(OutputChannel.METRIC)  # type: ignore[attr-defined]


def test_password_policy_resists_low_level_classification_reassignment() -> None:
    password_policy = FIELD_POLICIES["password"]
    with pytest.raises(AttributeError):
        object.__setattr__(
            password_policy,
            "classification",
            DataClassification.PUBLIC,
        )
    assert password_policy.classification is DataClassification.SECRET

    canary = Canary.generate("RUN12345", CanaryClass.SESSION).value
    document = serialize_fields(OutputChannel.TEST_SNAPSHOT, {"password": canary})
    assert canary.encode() not in document
    assert json.loads(document) == {"password": REDACTED}


def test_secret_fields_are_redacted_and_secret_text_in_other_fields_fails() -> None:
    canary = Canary.generate("RUN12345", CanaryClass.RTSP).value
    document = serialize_fields(
        OutputChannel.TEST_SNAPSHOT,
        {"secret": canary},
    )
    assert canary.encode() not in document
    assert document.count(REDACTED.encode()) == 1

    with pytest.raises(UnsafeTelemetryValue, match="secret-like material"):
        serialize_fields(
            OutputChannel.TEST_SNAPSHOT,
            {"action": f"Bearer {canary}"},
        )
    with pytest.raises(UnsafeTelemetryValue, match="secret-like material"):
        serialize_fields(
            OutputChannel.TEST_SNAPSHOT,
            {"action": f"rtsp://user:{canary}@camera.invalid/stream"},
        )


def test_nested_unknown_fields_and_unbounded_values_fail() -> None:
    with pytest.raises(UnsafeTelemetryField, match="not classified"):
        serialize_fields(OutputChannel.EXPORT, {"entries": [{"unknown": "value"}]})
    with pytest.raises(UnsafeTelemetryValue, match="finite"):
        serialize_fields(OutputChannel.EXPORT, {"duration_ms": float("inf")})
    with pytest.raises(UnsafeTelemetryValue, match="bounded length"):
        serialize_fields(OutputChannel.EXPORT, {"action": "x" * 513})
    with pytest.raises(UnsafeTelemetryValue, match="exact opaque identity"):
        serialize_fields(OutputChannel.AUDIT, {"camera_id": "not-an-opaque-id"})
    with pytest.raises(UnsafeTelemetryValue, match="message is not allowlisted"):
        serialize_fields(
            OutputChannel.SAFE_ERROR,
            {
                "code": "INTERNAL_ERROR",
                "message": "internal database detail",
                "correlation_id": Correlation.start().correlation_id,
                "retry_disposition": "RETRYABLE",
                "issues": [],
            },
        )


def test_safe_error_never_uses_internal_exception_content() -> None:
    canary = Canary.generate("RUN12345", CanaryClass.SESSION).value
    correlation = Correlation.start()
    error = safe_error(ErrorCode.INTERNAL_ERROR, correlation, cause=RuntimeError(canary))
    encoded = serialize_safe_error(error)
    payload = json.loads(encoded)

    assert canary.encode() not in encoded
    assert payload == {
        "code": "INTERNAL_ERROR",
        "correlation_id": correlation.correlation_id,
        "issues": [],
        "message": "The operation could not be completed.",
        "retry_disposition": "RETRYABLE",
    }


def test_correlation_survives_interrupted_operation_and_context_cleanup() -> None:
    operation_id = new_identity(IdentityKind.OPERATION)
    original = Correlation.start(operation_id=operation_id)
    stream = io.StringIO()
    logger = StructuredLogger(CloudJsonLogSink(stream), component="cloud.evidence")
    with bind_correlation(original):
        assert current_correlation() == original
        logger.emit("evidence.upload.interrupted", correlation=current_correlation())

    resumed = Correlation.resume(original.correlation_id, operation_id=operation_id)
    with bind_correlation(resumed):
        assert current_correlation().correlation_id == original.correlation_id
        assert current_correlation().operation_id == operation_id
        logger.emit("evidence.upload.resumed", correlation=current_correlation())

    records = [json.loads(line) for line in stream.getvalue().splitlines()]
    assert [record["event"] for record in records] == [
        "evidence.upload.interrupted",
        "evidence.upload.resumed",
    ]
    assert {record["correlation_id"] for record in records} == {original.correlation_id}
    assert {record["operation_id"] for record in records} == {operation_id}

    with pytest.raises(RuntimeError, match="no correlation"):
        current_correlation()
