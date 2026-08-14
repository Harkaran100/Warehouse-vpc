from __future__ import annotations

import json
import os
import secrets
import zipfile
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from warehouse_vpc.observability import (
    Canary,
    CanaryClass,
    Correlation,
    EdgeJsonLogSink,
    StructuredLogger,
    create_diagnostic_package,
)
from warehouse_vpc.observability.diagnostics import DiagnosticPackageError
from warehouse_vpc.observability.logging import (
    EDGE_LOG_MAX_AGE,
    EDGE_LOG_MAX_TOTAL_BYTES,
)
from warehouse_vpc.observability.redaction import REDACTED, TelemetryValue


def _total_log_bytes(directory: Path) -> int:
    return sum(path.stat().st_size for path in directory.glob("edge-*.jsonl"))


def test_edge_policy_is_exactly_14_days_or_100_mb() -> None:
    assert EDGE_LOG_MAX_AGE == timedelta(days=14)
    assert EDGE_LOG_MAX_TOTAL_BYTES == 100 * 1024 * 1024


def test_edge_logs_prune_age_and_total_size_with_private_permissions(tmp_path: Path) -> None:
    now = datetime(2026, 8, 14, 12, tzinfo=UTC)
    directory = tmp_path / "logs"
    sink = EdgeJsonLogSink(
        directory,
        approved_root=tmp_path,
        max_age=timedelta(days=14),
        max_total_bytes=700,
        segment_bytes=350,
        now=lambda: now,
    )
    logger = StructuredLogger(sink, component="edge.supervisor")
    for index in range(10):
        logger.emit("outbox.retry", fields={"attempt": index, "outcome": "retryable"})
    assert _total_log_bytes(directory) <= 700
    assert len(list(directory.glob("edge-*.jsonl"))) >= 1
    assert directory.stat().st_mode & 0o077 == 0
    assert all(path.stat().st_mode & 0o077 == 0 for path in directory.glob("*.jsonl"))

    old = next(directory.glob("edge-*.jsonl"))
    old_timestamp = (now - timedelta(days=15)).timestamp()
    os.utime(old, (old_timestamp, old_timestamp))
    EdgeJsonLogSink(
        directory,
        approved_root=tmp_path,
        max_age=timedelta(days=14),
        max_total_bytes=700,
        segment_bytes=350,
        now=lambda: now,
    )
    assert not old.exists()


def test_edge_log_record_rejects_a_single_oversized_write(tmp_path: Path) -> None:
    sink = EdgeJsonLogSink(
        tmp_path / "logs",
        approved_root=tmp_path,
        max_total_bytes=100,
        segment_bytes=100,
    )
    with pytest.raises(ValueError, match="one edge log record"):
        sink.emit({"action": "x" * 100})


def test_edge_sink_has_no_raw_write_bypass_and_redacts_direct_emission(tmp_path: Path) -> None:
    sink = EdgeJsonLogSink(tmp_path / "logs", approved_root=tmp_path)
    assert not hasattr(sink, "write")
    canary = Canary.generate("RUN12345", CanaryClass.DEVICE).value
    emitted = sink.emit({"action": "credential.replace", "secret": canary})
    assert canary.encode() not in emitted
    assert json.loads(emitted)["secret"] == REDACTED


def test_edge_log_store_rejects_symlink_and_naive_clock(tmp_path: Path) -> None:
    target = tmp_path / "target"
    target.mkdir()
    link = tmp_path / "linked-logs"
    link.symlink_to(target, target_is_directory=True)
    with pytest.raises(ValueError, match="symbolic link"):
        EdgeJsonLogSink(link, approved_root=tmp_path)

    def naive_clock() -> datetime:
        return datetime(2026, 8, 14)  # noqa: DTZ001 - deliberate invalid clock fixture

    with pytest.raises(ValueError, match="timezone-aware"):
        EdgeJsonLogSink(tmp_path / "naive-clock", approved_root=tmp_path, now=naive_clock)


def test_diagnostics_require_request_and_exclude_secret_and_media(tmp_path: Path) -> None:
    canary = Canary.generate("RUN12345", CanaryClass.DEVICE).value
    destination = tmp_path / "support.zip"
    entries: list[Mapping[str, TelemetryValue]] = [
        {
            "schema_version": 1,
            "runtime_state": "degraded",
            "correlation_id": Correlation.start().correlation_id,
            "secret": canary,
        }
    ]
    with pytest.raises(DiagnosticPackageError, match="explicit"):
        create_diagnostic_package(
            destination,
            entries,
            approved_root=tmp_path,
            explicitly_requested=False,
        )

    result = create_diagnostic_package(
        destination,
        entries,
        approved_root=tmp_path,
        explicitly_requested=True,
    )
    assert result == destination
    assert destination.stat().st_mode & 0o077 == 0
    with zipfile.ZipFile(destination) as archive:
        assert archive.namelist() == ["diagnostic-000.json"]
        payload = json.loads(archive.read("diagnostic-000.json"))
    assert payload["secret"] == REDACTED
    assert canary.encode() not in destination.read_bytes()

    with pytest.raises(ValueError, match="prohibited"):
        create_diagnostic_package(
            tmp_path / "media.zip",
            [{"frame": "raw frame"}],
            approved_root=tmp_path,
            explicitly_requested=True,
        )


def test_diagnostic_package_enforces_uncompressed_and_archive_bound(tmp_path: Path) -> None:
    with pytest.raises(DiagnosticPackageError, match="content exceeds"):
        create_diagnostic_package(
            tmp_path / "too-large.zip",
            [{"action": "a" * 90}],
            approved_root=tmp_path,
            explicitly_requested=True,
            max_bytes=100,
        )

    with pytest.raises(DiagnosticPackageError, match="archive exceeds"):
        create_diagnostic_package(
            tmp_path / "archive-too-large.zip",
            [
                {"action": "diag." + secrets.token_hex(70)},
                {"action": "diag." + secrets.token_hex(70)},
            ],
            approved_root=tmp_path,
            explicitly_requested=True,
            max_bytes=340,
        )


def test_diagnostic_package_uses_exclusive_random_temp_and_rejects_symlinks(
    tmp_path: Path,
) -> None:
    destination = tmp_path / "support.zip"
    victim = tmp_path / "victim"
    victim.write_bytes(b"do-not-change")
    predictable = tmp_path / "support.zip.tmp"
    predictable.symlink_to(victim)

    create_diagnostic_package(
        destination,
        [{"runtime_state": "healthy"}],
        approved_root=tmp_path,
        explicitly_requested=True,
    )
    assert victim.read_bytes() == b"do-not-change"
    assert predictable.is_symlink()
    assert not list(tmp_path.glob(".support.zip.*.tmp"))

    destination.unlink()
    destination.symlink_to(victim)
    with pytest.raises(DiagnosticPackageError, match="symbolic link"):
        create_diagnostic_package(
            destination,
            [{"runtime_state": "healthy"}],
            approved_root=tmp_path,
            explicitly_requested=True,
        )
    assert victim.read_bytes() == b"do-not-change"


def test_diagnostic_package_rejects_symlink_parent(tmp_path: Path) -> None:
    actual = tmp_path / "actual"
    actual.mkdir(mode=0o700)
    linked = tmp_path / "linked"
    linked.symlink_to(actual, target_is_directory=True)
    with pytest.raises(DiagnosticPackageError, match="symbolic link"):
        create_diagnostic_package(
            linked / "support.zip",
            [{"runtime_state": "healthy"}],
            approved_root=tmp_path,
            explicitly_requested=True,
        )


def test_diagnostic_package_rejects_shared_destination_directory(tmp_path: Path) -> None:
    shared = tmp_path / "shared"
    shared.mkdir(mode=0o700)
    shared.chmod(0o777)
    with pytest.raises(DiagnosticPackageError, match="group/world writable"):
        create_diagnostic_package(
            shared / "support.zip",
            [{"runtime_state": "healthy"}],
            approved_root=tmp_path,
            explicitly_requested=True,
        )


def test_local_outputs_reject_nested_parent_symlink_without_external_mutation(
    tmp_path: Path,
) -> None:
    external = tmp_path.parent / f"external-{secrets.token_hex(8)}"
    external.mkdir(mode=0o700)
    linked_parent = tmp_path / "safe" / "linked"
    linked_parent.parent.mkdir(mode=0o700)
    linked_parent.symlink_to(external, target_is_directory=True)

    with pytest.raises(ValueError, match="symbolic link"):
        EdgeJsonLogSink(
            linked_parent / "new" / "logs",
            approved_root=tmp_path,
        )
    with pytest.raises(DiagnosticPackageError, match="symbolic link"):
        create_diagnostic_package(
            linked_parent / "new" / "support.zip",
            [{"runtime_state": "healthy"}],
            approved_root=tmp_path,
            explicitly_requested=True,
        )
    assert list(external.iterdir()) == []
    external.rmdir()


def test_local_outputs_reject_paths_outside_approved_root(tmp_path: Path) -> None:
    outside = tmp_path.parent / f"outside-{secrets.token_hex(8)}"
    with pytest.raises(ValueError, match="escaped the approved root"):
        EdgeJsonLogSink(outside / "logs", approved_root=tmp_path)
    with pytest.raises(DiagnosticPackageError, match="escaped the approved root"):
        create_diagnostic_package(
            outside / "support.zip",
            [{"runtime_state": "healthy"}],
            approved_root=tmp_path,
            explicitly_requested=True,
        )
    assert not outside.exists()
