"""Explicitly requested, bounded, sanitized local diagnostic packages."""

from __future__ import annotations

import os
import tempfile
import zipfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Final

from warehouse_vpc.observability.classification import OutputChannel
from warehouse_vpc.observability.local_paths import (
    UnsafeLocalObservabilityPath,
    approved_private_destination,
)
from warehouse_vpc.observability.redaction import TelemetryValue, serialize_fields

DIAGNOSTIC_MAX_BYTES: Final = 5 * 1024 * 1024
DIAGNOSTIC_MAX_ENTRIES: Final = 32


class DiagnosticPackageError(ValueError):
    pass


def create_diagnostic_package(
    destination: Path,
    entries: Sequence[Mapping[str, TelemetryValue]],
    *,
    approved_root: Path,
    explicitly_requested: bool,
    max_bytes: int = DIAGNOSTIC_MAX_BYTES,
) -> Path:
    """Create one local JSON-only archive; this function has no upload behavior."""

    if not explicitly_requested:
        raise DiagnosticPackageError("diagnostics require an explicit local request")
    if max_bytes < 1:
        raise DiagnosticPackageError("diagnostic bound must be positive")
    if not entries or len(entries) > DIAGNOSTIC_MAX_ENTRIES:
        raise DiagnosticPackageError("diagnostic entry count is outside the allowed bound")
    encoded = [serialize_fields(OutputChannel.DIAGNOSTIC, item) for item in entries]
    uncompressed_size = sum(len(item) for item in encoded)
    if uncompressed_size > max_bytes:
        raise DiagnosticPackageError("diagnostic content exceeds the configured bound")

    try:
        destination = approved_private_destination(approved_root, destination)
    except UnsafeLocalObservabilityPath as error:
        raise DiagnosticPackageError(str(error)) from error
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{destination.name}.",
        suffix=".tmp",
        dir=destination.parent,
    )
    temporary = Path(temporary_name)
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "w+b") as stream:
            descriptor = -1
            with zipfile.ZipFile(
                stream,
                "w",
                compression=zipfile.ZIP_DEFLATED,
                compresslevel=6,
            ) as archive:
                for index, content in enumerate(encoded):
                    archive.writestr(f"diagnostic-{index:03d}.json", content)
            stream.flush()
            os.fsync(stream.fileno())
            if stream.tell() > max_bytes:
                raise DiagnosticPackageError("diagnostic archive exceeds the configured bound")
        os.replace(temporary, destination)
        return destination
    except BaseException:
        if descriptor >= 0:
            os.close(descriptor)
        temporary.unlink(missing_ok=True)
        raise
