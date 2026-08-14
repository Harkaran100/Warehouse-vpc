"""Shared Phase 1 secret-safe observability boundary."""

from warehouse_vpc.observability.canary import (
    Canary,
    CanaryClass,
    CanaryScanError,
    CanaryScanReport,
    scan_output_channels,
)
from warehouse_vpc.observability.classification import (
    DataClassification,
    OutputChannel,
    UnsafeTelemetryField,
)
from warehouse_vpc.observability.correlation import (
    Correlation,
    bind_correlation,
    current_correlation,
)
from warehouse_vpc.observability.diagnostics import create_diagnostic_package
from warehouse_vpc.observability.errors import safe_error, serialize_safe_error
from warehouse_vpc.observability.logging import (
    CloudJsonLogSink,
    EdgeJsonLogSink,
    StructuredLogger,
)
from warehouse_vpc.observability.metrics import (
    CapturingMetricsExporter,
    InvalidMetricDefinition,
    MetricName,
    MetricPoint,
)
from warehouse_vpc.observability.redaction import (
    REDACTED,
    UnsafeTelemetryValue,
    sanitize_fields,
    serialize_fields,
)

__all__ = [
    "REDACTED",
    "Canary",
    "CanaryClass",
    "CanaryScanError",
    "CanaryScanReport",
    "CapturingMetricsExporter",
    "CloudJsonLogSink",
    "Correlation",
    "DataClassification",
    "EdgeJsonLogSink",
    "InvalidMetricDefinition",
    "MetricName",
    "MetricPoint",
    "OutputChannel",
    "StructuredLogger",
    "UnsafeTelemetryField",
    "UnsafeTelemetryValue",
    "bind_correlation",
    "create_diagnostic_package",
    "current_correlation",
    "safe_error",
    "sanitize_fields",
    "scan_output_channels",
    "serialize_fields",
    "serialize_safe_error",
]
