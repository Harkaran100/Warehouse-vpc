"""Secret-safe structured JSON logging for cloud stdout and local edge files."""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import IO, Final, Protocol

from warehouse_vpc.observability.classification import OutputChannel
from warehouse_vpc.observability.correlation import Correlation
from warehouse_vpc.observability.local_paths import approved_private_directory
from warehouse_vpc.observability.redaction import TelemetryValue, serialize_fields

EDGE_LOG_MAX_AGE: Final = timedelta(days=14)
EDGE_LOG_MAX_TOTAL_BYTES: Final = 100 * 1024 * 1024
EDGE_LOG_SEGMENT_BYTES: Final = 5 * 1024 * 1024
_TOKEN = re.compile(r"^[a-z][a-z0-9_.-]{0,95}$")
_LEVELS = frozenset({"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"})


class JsonLogSink(Protocol):
    channel: OutputChannel

    def emit(self, fields: Mapping[str, TelemetryValue]) -> bytes: ...


class CloudJsonLogSink:
    """Write JSON lines to a stream captured by Lambda/CloudWatch Logs."""

    channel = OutputChannel.CLOUD_LOG

    def __init__(self, stream: IO[str]) -> None:
        self._stream = stream

    def emit(self, fields: Mapping[str, TelemetryValue]) -> bytes:
        record = serialize_fields(self.channel, fields)
        self._stream.write(record.decode("utf-8") + "\n")
        self._stream.flush()
        return record


class EdgeJsonLogSink:
    """Rotate local logs by both age and total installation bytes."""

    channel = OutputChannel.EDGE_LOG

    def __init__(
        self,
        directory: Path,
        *,
        approved_root: Path,
        max_age: timedelta = EDGE_LOG_MAX_AGE,
        max_total_bytes: int = EDGE_LOG_MAX_TOTAL_BYTES,
        segment_bytes: int = EDGE_LOG_SEGMENT_BYTES,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        if max_age <= timedelta(0):
            raise ValueError("edge log max_age must be positive")
        if max_total_bytes < 1 or segment_bytes < 1 or segment_bytes > max_total_bytes:
            raise ValueError("edge log byte limits must be positive and segment <= total")
        self._directory = approved_private_directory(approved_root, directory)
        self._max_age = max_age
        self._max_total_bytes = max_total_bytes
        self._segment_bytes = segment_bytes
        self._now = now or (lambda: datetime.now(UTC))
        self._active: Path | None = None
        self._prune(0)

    def emit(self, fields: Mapping[str, TelemetryValue]) -> bytes:
        record = serialize_fields(self.channel, fields)
        self._append(record)
        return record

    def _append(self, record: bytes) -> None:
        line = record + b"\n"
        if len(line) > self._max_total_bytes or len(line) > self._segment_bytes:
            raise ValueError("one edge log record exceeds the configured bound")
        self._prune(len(line))
        if self._active is None or self._size(self._active) + len(line) > self._segment_bytes:
            self._active = self._new_segment()
            self._prune(len(line))
        with self._active.open("ab") as stream:
            stream.write(line)
            stream.flush()
        os.chmod(self._active, 0o600)

    def _new_segment(self) -> Path:
        stamp = self._now_utc().strftime("%Y%m%dT%H%M%S%fZ")
        candidate = self._directory / f"edge-{stamp}.jsonl"
        counter = 0
        while candidate.exists():
            counter += 1
            candidate = self._directory / f"edge-{stamp}-{counter}.jsonl"
        candidate.touch(mode=0o600, exist_ok=False)
        return candidate

    def _segments(self) -> list[Path]:
        return sorted(
            (path for path in self._directory.glob("edge-*.jsonl") if path.is_file()),
            key=lambda path: (path.stat().st_mtime, path.name),
        )

    @staticmethod
    def _size(path: Path) -> int:
        try:
            return path.stat().st_size
        except FileNotFoundError:
            return 0

    def _prune(self, incoming_bytes: int) -> None:
        cutoff = self._now_utc().timestamp() - self._max_age.total_seconds()
        segments = self._segments()
        for path in segments:
            if path.stat().st_mtime < cutoff:
                path.unlink()
                if path == self._active:
                    self._active = None
        segments = self._segments()
        total = sum(self._size(path) for path in segments)
        for path in segments:
            if total + incoming_bytes <= self._max_total_bytes:
                break
            size = self._size(path)
            path.unlink()
            total -= size
            if path == self._active:
                self._active = None

    def _now_utc(self) -> datetime:
        value = self._now()
        if value.utcoffset() is None:
            raise ValueError("edge log clock must return a timezone-aware datetime")
        return value.astimezone(UTC)


class StructuredLogger:
    """Emit only allowlisted JSON events; arbitrary messages are unsupported."""

    def __init__(self, sink: JsonLogSink, *, component: str) -> None:
        if _TOKEN.fullmatch(component) is None:
            raise ValueError("log component must be a bounded lowercase token")
        self._sink = sink
        self._component = component

    def emit(
        self,
        event: str,
        *,
        level: str = "INFO",
        correlation: Correlation | None = None,
        fields: Mapping[str, TelemetryValue] | None = None,
        at: datetime | None = None,
    ) -> bytes:
        if _TOKEN.fullmatch(event) is None:
            raise ValueError("log event must be a bounded lowercase token")
        normalized_level = level.upper()
        if normalized_level not in _LEVELS:
            raise ValueError("log level is not allowlisted")
        timestamp = (at or datetime.now(UTC)).astimezone(UTC).isoformat().replace("+00:00", "Z")
        record: dict[str, TelemetryValue] = {
            "timestamp": timestamp,
            "level": normalized_level,
            "event": event,
            "component": self._component,
        }
        if correlation is not None:
            record["correlation_id"] = correlation.correlation_id
            if correlation.operation_id is not None:
                record["operation_id"] = correlation.operation_id
        if fields:
            overlap = record.keys() & fields.keys()
            if overlap:
                raise ValueError(
                    f"caller fields cannot replace log envelope fields: {sorted(overlap)}"
                )
            record.update(fields)
        return self._sink.emit(record)
