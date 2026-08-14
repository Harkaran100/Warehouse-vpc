from __future__ import annotations

import io
from pathlib import Path

import pytest

from warehouse_vpc.contracts.errors import ErrorCode
from warehouse_vpc.observability import (
    Canary,
    CanaryClass,
    CanaryScanError,
    CloudJsonLogSink,
    Correlation,
    EdgeJsonLogSink,
    InvalidMetricDefinition,
    MetricName,
    MetricPoint,
    OutputChannel,
    StructuredLogger,
    create_diagnostic_package,
    safe_error,
    scan_output_channels,
    serialize_fields,
    serialize_safe_error,
)


def _sanitized_channel_inventory(
    canary: Canary, tmp_path: Path
) -> dict[OutputChannel, list[bytes]]:
    correlation = Correlation.start()
    cloud_stream = io.StringIO()
    cloud_log = StructuredLogger(CloudJsonLogSink(cloud_stream), component="cloud.api").emit(
        "request.failed", fields={"secret": canary.value}
    )
    edge_sink = EdgeJsonLogSink(tmp_path / "edge", approved_root=tmp_path)
    edge_log = StructuredLogger(edge_sink, component="edge.supervisor").emit(
        "operation.failed", fields={"secret": canary.value}
    )
    metric = MetricPoint.create(
        MetricName.API_ERROR_COUNT,
        1,
        dimensions={"environment": "test", "service": "api"},
    ).cloudwatch_emf(timestamp_ms=1)
    diagnostic = create_diagnostic_package(
        tmp_path / "diagnostic.zip",
        [{"runtime_state": "degraded", "secret": canary.value}],
        approved_root=tmp_path,
        explicitly_requested=True,
    ).read_bytes()
    return {
        OutputChannel.CLOUD_LOG: [cloud_log],
        OutputChannel.EDGE_LOG: [edge_log],
        OutputChannel.SAFE_ERROR: [
            serialize_safe_error(
                safe_error(ErrorCode.INTERNAL_ERROR, correlation, cause=RuntimeError(canary.value))
            )
        ],
        OutputChannel.METRIC: [metric],
        OutputChannel.AUDIT: [
            serialize_fields(
                OutputChannel.AUDIT,
                {"action": "credential.replace", "result": "denied", "secret": canary.value},
            )
        ],
        OutputChannel.DIAGNOSTIC: [diagnostic],
        OutputChannel.EXPORT: [
            serialize_fields(
                OutputChannel.EXPORT,
                {"schema_version": 1, "secret": canary.value},
            )
        ],
        OutputChannel.TEST_SNAPSHOT: [
            serialize_fields(
                OutputChannel.TEST_SNAPSHOT,
                {"action": "contract.fixture", "secret": canary.value},
            )
        ],
    }


@pytest.mark.parametrize("secret_class", list(CanaryClass))
def test_runtime_canary_traverses_every_implemented_output_channel(
    secret_class: CanaryClass, tmp_path: Path
) -> None:
    canary = Canary.generate("RUN12345", secret_class)
    outputs = _sanitized_channel_inventory(canary, tmp_path)
    report = scan_output_channels([canary], outputs)
    assert report.channel_count == len(OutputChannel)
    assert report.artifact_count == len(OutputChannel)
    assert report.byte_count > 0


def test_canary_scan_fails_closed_for_missing_leaking_or_empty_channel(
    tmp_path: Path,
) -> None:
    canary = Canary.generate("RUN12345", CanaryClass.PRESIGNED)
    outputs = _sanitized_channel_inventory(canary, tmp_path)
    outputs.pop(OutputChannel.AUDIT)
    with pytest.raises(CanaryScanError, match="not collected"):
        scan_output_channels([canary], outputs)

    outputs = _sanitized_channel_inventory(canary, tmp_path)
    outputs[OutputChannel.AUDIT] = [canary.value.encode()]
    with pytest.raises(CanaryScanError, match="audit"):
        scan_output_channels([canary], outputs)

    outputs = _sanitized_channel_inventory(canary, tmp_path)
    outputs[OutputChannel.AUDIT] = [b""]
    with pytest.raises(CanaryScanError, match="empty artifact.*audit"):
        scan_output_channels([canary], outputs)


def test_canary_required_channel_set_cannot_be_weakened(tmp_path: Path) -> None:
    canary = Canary.generate("RUN12345", CanaryClass.DEVICE)
    outputs = _sanitized_channel_inventory(canary, tmp_path)
    outputs.pop(OutputChannel.METRIC)
    with pytest.raises(CanaryScanError, match="metric"):
        scan_output_channels([canary], outputs)
    with pytest.raises(TypeError, match="required_channels"):
        scan_output_channels(  # type: ignore[call-arg]
            [canary],
            outputs,
            required_channels=frozenset(outputs),
        )


@pytest.mark.parametrize("secret_class", list(CanaryClass))
def test_metric_channel_actively_rejects_each_canary_class(secret_class: CanaryClass) -> None:
    canary = Canary.generate("RUN12345", secret_class)
    with pytest.raises(InvalidMetricDefinition, match="finite-catalogue"):
        MetricPoint.create(
            MetricName.API_ERROR_COUNT,
            1,
            dimensions={"environment": "test", "service": canary.value},
        )
