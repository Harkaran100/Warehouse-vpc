from __future__ import annotations

import io
import json

import pytest

from warehouse_vpc.contracts.identity import IdentityKind, new_identity
from warehouse_vpc.observability import (
    Canary,
    CanaryClass,
    CapturingMetricsExporter,
    CloudJsonLogSink,
    Correlation,
    InvalidMetricDefinition,
    MetricName,
    MetricPoint,
    StructuredLogger,
)
from warehouse_vpc.observability.metrics import (
    ACTIONABLE_ALARM_CONTRACTS,
    METRIC_DEFINITIONS,
    METRIC_NAMESPACE,
)
from warehouse_vpc.observability.redaction import REDACTED


def test_cloud_logs_are_one_secret_safe_json_record_per_line() -> None:
    stream = io.StringIO()
    sink = CloudJsonLogSink(stream)
    assert not hasattr(sink, "write")
    logger = StructuredLogger(sink, component="cloud.api")
    correlation = Correlation.start(operation_id=new_identity(IdentityKind.OPERATION))
    canary = Canary.generate("RUN12345", CanaryClass.SESSION).value

    emitted = logger.emit(
        "request.failed",
        level="ERROR",
        correlation=correlation,
        fields={"error_code": "INTERNAL_ERROR", "secret": canary},
    )
    parsed = json.loads(stream.getvalue())
    assert parsed["event"] == "request.failed"
    assert parsed["correlation_id"] == correlation.correlation_id
    assert parsed["operation_id"] == correlation.operation_id
    assert parsed["secret"] == REDACTED
    assert stream.getvalue() == emitted.decode() + "\n"
    assert canary not in stream.getvalue()

    direct = sink.emit({"action": "credential.replace", "secret": canary})
    assert canary.encode() not in direct
    assert json.loads(direct)["secret"] == REDACTED


@pytest.mark.parametrize(
    "forbidden",
    [
        "customer_id",
        "camera_id",
        "request_id",
        "event_id",
        "evidence_id",
        "outbox_item_id",
    ],
)
def test_high_cardinality_metric_dimensions_are_rejected(forbidden: str) -> None:
    with pytest.raises(InvalidMetricDefinition, match="high-cardinality"):
        MetricPoint.create(
            MetricName.API_ERROR_COUNT,
            1,
            dimensions={
                "environment": "test",
                "service": "api",
                forbidden: "opaque-id",
            },
        )


def test_unknown_identifier_dimensions_and_secret_values_are_rejected() -> None:
    with pytest.raises(InvalidMetricDefinition, match="high-cardinality"):
        MetricPoint.create(
            MetricName.API_ERROR_COUNT,
            1,
            dimensions={"environment": "test", "service": "api", "new_id": "value"},
        )
    with pytest.raises(InvalidMetricDefinition, match="finite-catalogue"):
        canary = Canary.generate("RUN12345", CanaryClass.SESSION).value
        MetricPoint.create(
            MetricName.API_ERROR_COUNT,
            1,
            dimensions={
                "environment": "test",
                "service": canary,
            },
        )


def test_every_essential_metric_has_a_valid_low_cardinality_emf_boundary() -> None:
    exporter = CapturingMetricsExporter()
    assert set(METRIC_DEFINITIONS) == set(MetricName)
    for name in MetricName:
        service = next(iter(METRIC_DEFINITIONS[name].values_for("service")))
        point = MetricPoint.create(
            name,
            1,
            dimensions={"environment": "test", "service": service},
        )
        exporter.emit(point)
        payload = json.loads(point.cloudwatch_emf(timestamp_ms=1_700_000_000_000))
        metric = payload["_aws"]["CloudWatchMetrics"][0]
        assert metric["Namespace"] == METRIC_NAMESPACE
        assert metric["Dimensions"] == [["environment", "service"]]
        assert metric["Metrics"] == [
            {"Name": name.value, "Unit": METRIC_DEFINITIONS[name].unit.value}
        ]
        assert payload[name.value] == 1
    assert len(exporter.points) == len(MetricName)


def test_metric_dimensions_use_finite_per_metric_catalogues() -> None:
    with pytest.raises(InvalidMetricDefinition, match="finite-catalogue"):
        MetricPoint.create(
            MetricName.API_ERROR_COUNT,
            1,
            dimensions={"environment": "production", "service": "api"},
        )
    with pytest.raises(InvalidMetricDefinition, match="finite-catalogue"):
        MetricPoint.create(
            MetricName.API_ERROR_COUNT,
            1,
            dimensions={"environment": "test", "service": "sync"},
        )
    with pytest.raises(InvalidMetricDefinition, match="finite-catalogue"):
        MetricPoint.create(
            MetricName.API_ERROR_COUNT,
            1,
            dimensions={
                "environment": "test",
                "service": "api",
                "operation_kind": "attacker-controlled",
            },
        )


def test_metric_points_cannot_bypass_creation_or_mutate_dimensions() -> None:
    definition = METRIC_DEFINITIONS[MetricName.API_ERROR_COUNT]
    with pytest.raises(TypeError, match="MetricPoint.create"):
        MetricPoint(
            definition,
            1,
            (("environment", "test"), ("service", "api")),
        )
    point = MetricPoint.create(
        MetricName.API_ERROR_COUNT,
        1,
        dimensions={"environment": "test", "service": "api"},
    )
    with pytest.raises(TypeError):
        point.dimensions["service"] = "sync"  # type: ignore[index]
    with pytest.raises(TypeError):
        METRIC_DEFINITIONS[MetricName.API_ERROR_COUNT] = definition  # type: ignore[index]
    with pytest.raises(AttributeError):
        definition.values_for("environment").add("attacker")  # type: ignore[attr-defined]


def test_metric_definition_fields_resist_low_level_reassignment() -> None:
    definition = METRIC_DEFINITIONS[MetricName.API_ERROR_COUNT]
    original_dimensions = definition.dimension_values
    with pytest.raises(AttributeError):
        object.__setattr__(
            definition,
            "dimension_values",
            (("camera_id", frozenset({"sensitive"})),),
        )
    assert definition.dimension_values == original_dimensions

    point = MetricPoint.create(
        MetricName.API_ERROR_COUNT,
        1,
        dimensions={"environment": "test", "service": "api"},
    )
    assert point.definition is definition
    with pytest.raises(InvalidMetricDefinition, match="high-cardinality"):
        MetricPoint.create(
            MetricName.API_ERROR_COUNT,
            1,
            dimensions={
                "environment": "test",
                "service": "api",
                "camera_id": "sensitive",
            },
        )


def test_metric_export_boundaries_revalidate_corrupted_internal_state() -> None:
    point = MetricPoint.create(
        MetricName.API_ERROR_COUNT,
        1,
        dimensions={"environment": "test", "service": "api"},
    )
    object.__setattr__(
        point,
        "_MetricPoint__dimensions",
        (("environment", "test"), ("camera_id", "sensitive")),
    )
    with pytest.raises(InvalidMetricDefinition, match="high-cardinality"):
        point.cloudwatch_emf(timestamp_ms=1)
    with pytest.raises(InvalidMetricDefinition, match="high-cardinality"):
        CapturingMetricsExporter().emit(point)

    point = MetricPoint.create(
        MetricName.API_ERROR_COUNT,
        1,
        dimensions={"environment": "test", "service": "api"},
    )
    object.__setattr__(point, "_MetricPoint__definition", object())
    with pytest.raises(InvalidMetricDefinition, match="immutable catalogue"):
        point.cloudwatch_emf(timestamp_ms=1)


def test_actionable_alarm_contracts_are_emittable_with_exact_dimensions() -> None:
    assert ACTIONABLE_ALARM_CONTRACTS
    for name, (service, threshold) in ACTIONABLE_ALARM_CONTRACTS.items():
        point = MetricPoint.create(
            name,
            threshold,
            dimensions={"environment": "test", "service": service},
        )
        payload = json.loads(point.cloudwatch_emf(timestamp_ms=1))
        assert payload["environment"] == "test"
        assert payload["service"] == service
        assert payload[name.value] == threshold


def test_actionable_alarm_series_is_always_emitted_with_optional_detail() -> None:
    name = MetricName.API_ERROR_COUNT
    service, threshold = ACTIONABLE_ALARM_CONTRACTS[name]
    base = MetricPoint.create(
        name,
        threshold,
        dimensions={"environment": "test", "service": service},
    )
    detailed = MetricPoint.create(
        name,
        threshold,
        dimensions={
            "environment": "test",
            "service": service,
            "operation_kind": "agent_api",
            "error_code": "INTERNAL_ERROR",
        },
    )
    base_dimensions = json.loads(base.cloudwatch_emf(timestamp_ms=1))["_aws"]["CloudWatchMetrics"][
        0
    ]["Dimensions"]
    detailed_dimensions = json.loads(detailed.cloudwatch_emf(timestamp_ms=1))["_aws"][
        "CloudWatchMetrics"
    ][0]["Dimensions"]
    assert base_dimensions == [["environment", "service"]]
    assert detailed_dimensions == [
        ["environment", "service"],
        ["environment", "error_code", "operation_kind", "service"],
    ]
