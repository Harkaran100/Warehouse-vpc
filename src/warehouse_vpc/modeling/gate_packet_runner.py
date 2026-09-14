"""Safe local persistence for the P4-014 gate proposal."""

from __future__ import annotations

import hashlib
import hmac
import os
import stat
import tempfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from warehouse_vpc.modeling.final_data_disposition import P4013DispositionReportV1
from warehouse_vpc.modeling.gate_packet import P4014GatePacketV1, build_proposed_p4_014_gate_packet
from warehouse_vpc.modeling.intake import ModelingWorkspace, open_modeling_workspace
from warehouse_vpc.modeling.source_adapters import read_bounded_source_bytes

_P4_013_REPORT_SHA256 = "7a6c3a9495a34dacfc14e9db6fd87a01908235733f8915d00bde2fc98012e599"
_P4_013_REPORT_BYTES = 6_523
_P4_013_DIRECTORY = "p4-013-final-data-disposition"
_P4_014_DIRECTORY = "p4-014-gates"
_RUNNER_SOURCE_PATHS = tuple(
    PurePosixPath(value)
    for value in (
        "pyproject.toml",
        "uv.lock",
        "scripts/phase4_propose_gates.py",
        "src/warehouse_vpc/__init__.py",
        "src/warehouse_vpc/contracts/__init__.py",
        "src/warehouse_vpc/contracts/canonical.py",
        "src/warehouse_vpc/contracts/envelope.py",
        "src/warehouse_vpc/contracts/model.py",
        "src/warehouse_vpc/modeling/__init__.py",
        "src/warehouse_vpc/modeling/annotations.py",
        "src/warehouse_vpc/modeling/contracts.py",
        "src/warehouse_vpc/modeling/evaluation.py",
        "src/warehouse_vpc/modeling/final_data_disposition.py",
        "src/warehouse_vpc/modeling/gate_packet.py",
        "src/warehouse_vpc/modeling/gate_packet_runner.py",
        "src/warehouse_vpc/modeling/intake.py",
        "src/warehouse_vpc/modeling/manifests.py",
        "src/warehouse_vpc/modeling/source_adapters.py",
        "src/warehouse_vpc/modeling/training.py",
    )
)


class GatePacketRunnerError(ValueError):
    """P4-014 proposal construction or persistence failed safely."""


@dataclass(frozen=True, slots=True)
class GatePacketPersistence:
    path: Path
    sha256: str
    byte_size: int


def _signature(value: os.stat_result) -> tuple[int, int, int, int, int, int, int]:
    return (
        value.st_dev,
        value.st_ino,
        value.st_mode,
        value.st_size,
        value.st_mtime_ns,
        value.st_ctime_ns,
        value.st_nlink,
    )


def _stable_owned_bytes(path: Path, *, expected_size: int, label: str) -> bytes:
    if expected_size < 1:
        raise GatePacketRunnerError(f"{label} size boundary is invalid")
    flags = os.O_RDONLY | os.O_NONBLOCK
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        descriptor = os.open(path, flags)
    except OSError as error:
        raise GatePacketRunnerError(f"{label} is unavailable") from error
    try:
        before = os.fstat(descriptor)
        if (
            not stat.S_ISREG(before.st_mode)
            or stat.S_IMODE(before.st_mode) != 0o600
            or before.st_uid != os.geteuid()
            or before.st_nlink != 1
            or before.st_size != expected_size
        ):
            raise GatePacketRunnerError(f"{label} is unsafe")
        chunks: list[bytes] = []
        total = 0
        while total < expected_size:
            chunk = os.read(descriptor, min(1024 * 1024, expected_size - total))
            if not chunk:
                break
            total += len(chunk)
            chunks.append(chunk)
        if os.read(descriptor, 1):
            raise GatePacketRunnerError(f"{label} exceeds its size boundary")
        after = os.fstat(descriptor)
    except OSError as error:
        raise GatePacketRunnerError(f"{label} could not be read safely") from error
    finally:
        os.close(descriptor)
    try:
        current = path.stat(follow_symlinks=False)
    except OSError as error:
        raise GatePacketRunnerError(f"{label} is unavailable after read") from error
    payload = b"".join(chunks)
    if (
        len(payload) != expected_size
        or len({_signature(before), _signature(after), _signature(current)}) != 1
    ):
        raise GatePacketRunnerError(f"{label} changed while it was read")
    return payload


def _stable_runner_file(repository_root: Path, relative: PurePosixPath) -> bytes:
    path = repository_root.joinpath(*relative.parts)
    try:
        resolved = path.resolve(strict=True)
        before = path.stat(follow_symlinks=False)
    except OSError as error:
        raise GatePacketRunnerError("P4-014 runner source is unavailable") from error
    if (
        resolved != path
        or path.is_symlink()
        or not stat.S_ISREG(before.st_mode)
        or before.st_uid != os.geteuid()
        or before.st_mode & 0o022
        or before.st_nlink != 1
        or before.st_size > 4 * 1024 * 1024
    ):
        raise GatePacketRunnerError("P4-014 runner source is unsafe")
    payload = read_bounded_source_bytes(path, maximum_bytes=4 * 1024 * 1024)
    try:
        after = path.stat(follow_symlinks=False)
    except OSError as error:
        raise GatePacketRunnerError("P4-014 runner source changed") from error
    if len(payload) != before.st_size or _signature(before) != _signature(after):
        raise GatePacketRunnerError("P4-014 runner source changed while read")
    return payload


def gate_packet_runner_digest(repository_root: Path) -> str:
    """Bind a proposal to the exact local contracts that define and consume it."""

    if not repository_root.is_absolute() or repository_root.is_symlink():
        raise GatePacketRunnerError("P4-014 repository root is invalid")
    try:
        root = repository_root.resolve(strict=True)
    except OSError as error:
        raise GatePacketRunnerError("P4-014 repository root is unavailable") from error
    if root != repository_root or not root.is_dir():
        raise GatePacketRunnerError("P4-014 repository root is not canonical")
    digest = hashlib.sha256()
    digest.update(b"p4-014-gate-packet-runner-v1\x00")
    for relative in _RUNNER_SOURCE_PATHS:
        payload = _stable_runner_file(root, relative)
        encoded = relative.as_posix().encode("utf-8")
        digest.update(len(encoded).to_bytes(4, "big"))
        digest.update(encoded)
        digest.update(len(payload).to_bytes(8, "big"))
        digest.update(payload)
    return digest.hexdigest()


def _safe_run_directory(
    workspace: ModelingWorkspace, name: str, *, create: bool, label: str
) -> Path:
    root = workspace.runs / name
    if create:
        try:
            root.mkdir(mode=0o700, exist_ok=True)
        except OSError as error:
            raise GatePacketRunnerError(f"{label} directory is unavailable") from error
    try:
        resolved = root.resolve(strict=True)
        value = root.stat(follow_symlinks=False)
        runs_value = workspace.runs.stat(follow_symlinks=False)
    except OSError as error:
        raise GatePacketRunnerError(f"{label} directory is unavailable") from error
    if (
        resolved != root
        or root.is_symlink()
        or not stat.S_ISDIR(value.st_mode)
        or value.st_uid != os.geteuid()
        or stat.S_IMODE(value.st_mode) != 0o700
        or value.st_nlink < 2
        or value.st_dev != runs_value.st_dev
        or (workspace.storage_device_id is not None and value.st_dev != workspace.storage_device_id)
    ):
        raise GatePacketRunnerError(f"{label} directory is unsafe")
    return root


def _load_current_p4_013(workspace: ModelingWorkspace) -> P4013DispositionReportV1:
    root = _safe_run_directory(
        workspace, _P4_013_DIRECTORY, create=False, label="P4-013 disposition"
    )
    path = root / f"report-{_P4_013_REPORT_SHA256}.json"
    payload = _stable_owned_bytes(
        path, expected_size=_P4_013_REPORT_BYTES, label="P4-013 disposition"
    )
    if not hmac.compare_digest(hashlib.sha256(payload).hexdigest(), _P4_013_REPORT_SHA256):
        raise GatePacketRunnerError("P4-013 disposition identity is invalid")
    try:
        return P4013DispositionReportV1.from_json(payload)
    except ValueError as error:
        raise GatePacketRunnerError("P4-013 disposition is invalid") from error


def build_verified_proposed_p4_014_gate_packet(
    *, repository_root: Path, storage_volume: Path
) -> P4014GatePacketV1:
    """Build the proposal only after reopening the exact current aggregate evidence."""

    runner_before = gate_packet_runner_digest(repository_root)
    workspace = open_modeling_workspace(repository_root, storage_volume=storage_volume)
    disposition = _load_current_p4_013(workspace)
    try:
        packet = build_proposed_p4_014_gate_packet(
            disposition, gate_packet_runner_sha256=runner_before
        )
    except ValueError as error:
        raise GatePacketRunnerError("P4-014 proposal could not be built") from error
    if gate_packet_runner_digest(repository_root) != runner_before:
        raise GatePacketRunnerError("P4-014 runner changed during proposal construction")
    return packet


def _persist_exact(root: Path, destination: Path, payload: bytes) -> Path:
    if not payload or destination.parent != root:
        raise GatePacketRunnerError("P4-014 packet destination is invalid")
    if destination.exists():
        current = _stable_owned_bytes(
            destination, expected_size=len(payload), label="existing P4-014 packet"
        )
        if current != payload:
            raise GatePacketRunnerError("P4-014 packet identity conflicts with existing bytes")
        return destination
    descriptor, name = tempfile.mkstemp(prefix=".packet-", suffix=".tmp", dir=root)
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            os.fchmod(handle.fileno(), 0o600)
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.link(temporary, destination, follow_symlinks=False)
        except FileExistsError:
            current = _stable_owned_bytes(
                destination, expected_size=len(payload), label="existing P4-014 packet"
            )
            if current != payload:
                raise GatePacketRunnerError(
                    "P4-014 packet identity conflicts with existing bytes"
                )
        temporary.unlink()
        directory_descriptor = os.open(root, os.O_RDONLY)
        try:
            os.fsync(directory_descriptor)
        finally:
            os.close(directory_descriptor)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise
    return destination


def persist_p4_014_gate_packet(
    packet: P4014GatePacketV1,
    *,
    repository_root: Path,
    storage_volume: Path,
) -> GatePacketPersistence:
    """Persist one content-addressed, owner-only proposal artifact."""

    expected = build_verified_proposed_p4_014_gate_packet(
        repository_root=repository_root, storage_volume=storage_volume
    )
    if packet != expected:
        raise GatePacketRunnerError("P4-014 packet does not match the current proposal")
    workspace = open_modeling_workspace(repository_root, storage_volume=storage_volume)
    root = _safe_run_directory(workspace, _P4_014_DIRECTORY, create=True, label="P4-014 gates")
    payload = packet.canonical_bytes()
    destination = root / f"packet-{packet.content_digest}.json"
    path = _persist_exact(root, destination, payload)
    reopened = _stable_owned_bytes(
        path, expected_size=len(payload), label="persisted P4-014 packet"
    )
    if reopened != payload or P4014GatePacketV1.from_json(reopened) != packet:
        raise GatePacketRunnerError("persisted P4-014 packet is invalid")
    return GatePacketPersistence(path=path, sha256=packet.content_digest, byte_size=len(payload))


def verify_p4_014_gate_packet_persistence(
    packet: P4014GatePacketV1,
    *,
    repository_root: Path,
    storage_volume: Path,
) -> GatePacketPersistence:
    """Rebuild and reopen the exact proposal artifact."""

    expected = build_verified_proposed_p4_014_gate_packet(
        repository_root=repository_root, storage_volume=storage_volume
    )
    if packet != expected:
        raise GatePacketRunnerError("P4-014 persisted packet is stale")
    workspace = open_modeling_workspace(repository_root, storage_volume=storage_volume)
    root = _safe_run_directory(workspace, _P4_014_DIRECTORY, create=False, label="P4-014 gates")
    payload = packet.canonical_bytes()
    path = root / f"packet-{packet.content_digest}.json"
    reopened = _stable_owned_bytes(
        path, expected_size=len(payload), label="persisted P4-014 packet"
    )
    if reopened != payload or P4014GatePacketV1.from_json(reopened) != packet:
        raise GatePacketRunnerError("persisted P4-014 packet is invalid")
    return GatePacketPersistence(path=path, sha256=packet.content_digest, byte_size=len(payload))


__all__ = [
    "GatePacketPersistence",
    "GatePacketRunnerError",
    "build_verified_proposed_p4_014_gate_packet",
    "gate_packet_runner_digest",
    "persist_p4_014_gate_packet",
    "verify_p4_014_gate_packet_persistence",
]
