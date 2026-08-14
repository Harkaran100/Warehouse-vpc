"""Essential finite-cardinality platform metrics behind an exporter boundary."""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType
from typing import Final, NamedTuple, Protocol

from warehouse_vpc.contracts.errors import ErrorCode

METRIC_NAMESPACE: Final = "WarehouseVPC/Platform"
_FORBIDDEN_DIMENSIONS = frozenset(
    {
        "customer",
        "customer_id",
        "organization_id",
        "facility_id",
        "site_agent_id",
        "agent_installation_id",
        "camera_id",
        "request_id",
        "correlation_id",
        "event_id",
        "evidence_id",
        "outbox_item_id",
    }
)
_ENVIRONMENTS = frozenset({"development", "test", "pilot"})
_CONSTRUCTION_TOKEN = object()


class MetricName(StrEnum):
    API_ERROR_COUNT = "ApiErrorCount"
    API_LATENCY_MS = "ApiLatencyMs"
    PAIRING_SYSTEM_FAILURE_COUNT = "PairingSystemFailureCount"
    AUTHENTICATION_SYSTEM_FAILURE_COUNT = "AuthenticationSystemFailureCount"
    OUTBOX_RETRY_COUNT = "OutboxRetryCount"
    OUTBOX_QUARANTINE_COUNT = "OutboxQuarantineCount"
    EVIDENCE_VERIFICATION_FAILURE_COUNT = "EvidenceVerificationFailureCount"
    CONFIGURATION_REJECTION_COUNT = "ConfigurationRejectionCount"


class MetricUnit(StrEnum):
    COUNT = "Count"
    MILLISECONDS = "Milliseconds"


class MetricDefinition(NamedTuple):
    """Tuple-backed definition resistant to low-level field reassignment."""

    name: MetricName
    unit: MetricUnit
    dimension_values: tuple[tuple[str, frozenset[str]], ...]

    @property
    def allowed_dimensions(self) -> frozenset[str]:
        return frozenset(name for name, _values in self.dimension_values)

    def values_for(self, name: str) -> frozenset[str]:
        for dimension_name, values in self.dimension_values:
            if dimension_name == name:
                return values
        raise KeyError(name)


def _definition(
    name: MetricName,
    unit: MetricUnit,
    *,
    service: str,
    optional: Mapping[str, frozenset[str]] | None = None,
) -> MetricDefinition:
    dimensions = {
        "environment": _ENVIRONMENTS,
        "service": frozenset({service}),
        **(optional or {}),
    }
    return MetricDefinition(name, unit, tuple(sorted(dimensions.items())))


_API_OPERATIONS = frozenset({"agent_api", "human_api"})
_SYSTEM_FAILURES = frozenset(
    {"authorization", "conflict", "dependency", "integrity", "timeout", "unavailable", "unknown"}
)
_OUTBOX_OPERATIONS = frozenset({"acknowledgement", "event_metadata", "evidence_upload"})

METRIC_DEFINITIONS: Mapping[MetricName, MetricDefinition] = MappingProxyType(
    {
        MetricName.API_ERROR_COUNT: _definition(
            MetricName.API_ERROR_COUNT,
            MetricUnit.COUNT,
            service="api",
            optional={
                "operation_kind": _API_OPERATIONS,
                "error_code": frozenset(code.value for code in ErrorCode),
            },
        ),
        MetricName.API_LATENCY_MS: _definition(
            MetricName.API_LATENCY_MS,
            MetricUnit.MILLISECONDS,
            service="api",
            optional={
                "operation_kind": _API_OPERATIONS,
                "outcome": frozenset({"client_error", "success", "system_error"}),
            },
        ),
        MetricName.PAIRING_SYSTEM_FAILURE_COUNT: _definition(
            MetricName.PAIRING_SYSTEM_FAILURE_COUNT,
            MetricUnit.COUNT,
            service="pairing",
            optional={"failure_class": _SYSTEM_FAILURES},
        ),
        MetricName.AUTHENTICATION_SYSTEM_FAILURE_COUNT: _definition(
            MetricName.AUTHENTICATION_SYSTEM_FAILURE_COUNT,
            MetricUnit.COUNT,
            service="authentication",
            optional={"failure_class": _SYSTEM_FAILURES},
        ),
        MetricName.OUTBOX_RETRY_COUNT: _definition(
            MetricName.OUTBOX_RETRY_COUNT,
            MetricUnit.COUNT,
            service="sync",
            optional={
                "operation_kind": _OUTBOX_OPERATIONS,
                "failure_class": _SYSTEM_FAILURES,
            },
        ),
        MetricName.OUTBOX_QUARANTINE_COUNT: _definition(
            MetricName.OUTBOX_QUARANTINE_COUNT,
            MetricUnit.COUNT,
            service="sync",
            optional={
                "operation_kind": _OUTBOX_OPERATIONS,
                "failure_class": _SYSTEM_FAILURES,
            },
        ),
        MetricName.EVIDENCE_VERIFICATION_FAILURE_COUNT: _definition(
            MetricName.EVIDENCE_VERIFICATION_FAILURE_COUNT,
            MetricUnit.COUNT,
            service="evidence",
            optional={
                "failure_class": frozenset({"checksum", "media_type", "size", "storage", "unknown"})
            },
        ),
        MetricName.CONFIGURATION_REJECTION_COUNT: _definition(
            MetricName.CONFIGURATION_REJECTION_COUNT,
            MetricUnit.COUNT,
            service="configuration",
            optional={
                "failure_class": frozenset(
                    {"capability", "integrity", "schema", "scope", "unknown"}
                )
            },
        ),
    }
)

ACTIONABLE_ALARM_CONTRACTS: Mapping[MetricName, tuple[str, float]] = MappingProxyType(
    {
        MetricName.API_ERROR_COUNT: ("api", 5),
        MetricName.OUTBOX_QUARANTINE_COUNT: ("sync", 1),
        MetricName.EVIDENCE_VERIFICATION_FAILURE_COUNT: ("evidence", 1),
    }
)


class InvalidMetricDefinition(ValueError):
    """A custom metric would leak identity or create unbounded cardinality."""


def _validated_metric_values(
    name: MetricName,
    value: float,
    dimensions: Mapping[str, str],
) -> tuple[MetricDefinition, float, tuple[tuple[str, str], ...]]:
    if not isinstance(name, MetricName):
        raise InvalidMetricDefinition("metric name is not catalogued")
    definition = METRIC_DEFINITIONS[name]
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise InvalidMetricDefinition("metric value must be a number")
    normalized_value = float(value)
    if not math.isfinite(normalized_value) or normalized_value < 0:
        raise InvalidMetricDefinition("metric value must be finite and non-negative")
    supplied = set(dimensions)
    forbidden = {key for key in supplied if key in _FORBIDDEN_DIMENSIONS or key.endswith("_id")}
    if forbidden:
        raise InvalidMetricDefinition(
            f"high-cardinality metric dimensions are prohibited: {sorted(forbidden)}"
        )
    unknown = supplied - definition.allowed_dimensions
    if unknown:
        raise InvalidMetricDefinition(
            f"metric dimensions are not allowlisted for {name.value}: {sorted(unknown)}"
        )
    if not {"environment", "service"}.issubset(supplied):
        raise InvalidMetricDefinition("environment and service dimensions are required")
    normalized_dimensions: list[tuple[str, str]] = []
    for key, item in dimensions.items():
        if not isinstance(item, str) or item not in definition.values_for(key):
            raise InvalidMetricDefinition(
                f"metric dimension {key!r} has no finite-catalogue value for {name.value}"
            )
        normalized_dimensions.append((key, item))
    return definition, normalized_value, tuple(sorted(normalized_dimensions))


class MetricPoint:
    """Privately constructed immutable metric point; exporters always revalidate it."""

    __slots__ = ("__definition", "__dimensions", "__value")
    __definition: MetricDefinition
    __dimensions: tuple[tuple[str, str], ...]
    __value: float

    def __init__(
        self,
        definition: MetricDefinition,
        value: float,
        dimensions: tuple[tuple[str, str], ...],
        *,
        _token: object | None = None,
    ) -> None:
        if _token is not _CONSTRUCTION_TOKEN:
            raise TypeError("MetricPoint must be created through MetricPoint.create")
        object.__setattr__(self, "_MetricPoint__definition", definition)
        object.__setattr__(self, "_MetricPoint__value", value)
        object.__setattr__(self, "_MetricPoint__dimensions", dimensions)

    def __setattr__(self, name: str, value: object) -> None:
        del name, value
        raise AttributeError("MetricPoint is immutable")

    @classmethod
    def create(
        cls,
        name: MetricName,
        value: float,
        *,
        dimensions: Mapping[str, str],
    ) -> MetricPoint:
        definition, normalized_value, normalized_dimensions = _validated_metric_values(
            name, value, dimensions
        )
        return cls(
            definition,
            normalized_value,
            normalized_dimensions,
            _token=_CONSTRUCTION_TOKEN,
        )

    @property
    def definition(self) -> MetricDefinition:
        return self.__definition

    @property
    def value(self) -> float:
        return self.__value

    @property
    def dimensions(self) -> Mapping[str, str]:
        return MappingProxyType(dict(self.__dimensions))

    def _revalidated(self) -> tuple[MetricDefinition, float, tuple[tuple[str, str], ...]]:
        if (
            not isinstance(self.__definition, MetricDefinition)
            or METRIC_DEFINITIONS.get(self.__definition.name) is not self.__definition
        ):
            raise InvalidMetricDefinition("metric definition is not the immutable catalogue entry")
        try:
            dimensions = dict(self.__dimensions)
        except (TypeError, ValueError):
            raise InvalidMetricDefinition("metric dimensions are malformed") from None
        if len(dimensions) != len(self.__dimensions):
            raise InvalidMetricDefinition("metric dimensions contain duplicate keys")
        return _validated_metric_values(self.__definition.name, self.__value, dimensions)

    def cloudwatch_emf(self, *, timestamp_ms: int) -> bytes:
        definition, value, dimension_items = self._revalidated()
        if isinstance(timestamp_ms, bool) or not isinstance(timestamp_ms, int) or timestamp_ms < 0:
            raise InvalidMetricDefinition("metric timestamp must be a non-negative integer")
        dimensions = dict(dimension_items)
        dimension_names = sorted(dimensions)
        base_dimension_names = ["environment", "service"]
        dimension_sets = [base_dimension_names]
        if dimension_names != base_dimension_names:
            dimension_sets.append(dimension_names)
        payload: dict[str, object] = {
            "_aws": {
                "Timestamp": timestamp_ms,
                "CloudWatchMetrics": [
                    {
                        "Namespace": METRIC_NAMESPACE,
                        "Dimensions": dimension_sets,
                        "Metrics": [{"Name": definition.name.value, "Unit": definition.unit.value}],
                    }
                ],
            },
            **dimensions,
            definition.name.value: value,
        }
        return json.dumps(payload, allow_nan=False, separators=(",", ":"), sort_keys=True).encode()


class MetricsExporter(Protocol):
    """Future exporters consume validated points without changing callers."""

    def emit(self, point: MetricPoint) -> None: ...


class CapturingMetricsExporter:
    """In-memory adapter that rejects corrupted points at the exporter boundary."""

    def __init__(self) -> None:
        self.points: list[MetricPoint] = []

    def emit(self, point: MetricPoint) -> None:
        if not isinstance(point, MetricPoint):
            raise InvalidMetricDefinition("exporter requires a validated MetricPoint")
        point._revalidated()
        self.points.append(point)
