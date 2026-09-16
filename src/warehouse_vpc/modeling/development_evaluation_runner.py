"""Verified, deny-network execution for the P4-014A evidence disposition."""

from __future__ import annotations

import fcntl
import hashlib
import hmac
import os
import stat
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from warehouse_vpc.modeling.development_evaluation import (
    MAX_P4_014A_ATTEMPT_BYTES,
    MAX_P4_014A_REPORT_BYTES,
    P4_013_REPORT_IDENTITY,
    P4_014_GATE_PACKET_IDENTITY,
    AttemptOutcome,
    P4014AActionProposalV1,
    P4014AAttemptRecordV1,
    P4014AAttemptReservationV1,
    P4014AQualificationReportV1,
    build_p4_014a_action_proposal,
    build_p4_014a_insufficiency_report,
)
from warehouse_vpc.modeling.development_evaluation_preflight import (
    RUNNER_FIXED_PATHS as _RUNNER_FIXED_PATHS,
)
from warehouse_vpc.modeling.development_evaluation_preflight import (
    DevelopmentEvaluationPreflightError,
    dependency_module_provenance_is_exact,
    verify_committed_runner_state,
)
from warehouse_vpc.modeling.development_evaluation_preflight import (
    development_evaluation_runner_digest as _preflight_runner_digest,
)
from warehouse_vpc.modeling.final_data_disposition import (
    ArtifactIdentityV1,
    P4013DispositionReportV1,
)
from warehouse_vpc.modeling.gate_packet import P4014GatePacketV1
from warehouse_vpc.modeling.intake import (
    ModelingWorkspace,
    open_modeling_workspace,
)
from warehouse_vpc.modeling.source_adapters import read_bounded_source_bytes

_P4_013_DIRECTORY = "p4-013-final-data-disposition"
_P4_014_DIRECTORY = "p4-014-gates"
_P4_014A_DIRECTORY = "p4-014a-development-evaluation"
_P4_014A_ATTEMPTS_DIRECTORY = "attempts"
_REQUIRED_MODULE_PATHS = {
    "warehouse_vpc": PurePosixPath("src/warehouse_vpc/__init__.py"),
    "warehouse_vpc.contracts": PurePosixPath("src/warehouse_vpc/contracts/__init__.py"),
    "warehouse_vpc.contracts.canonical": PurePosixPath("src/warehouse_vpc/contracts/canonical.py"),
    "warehouse_vpc.contracts.envelope": PurePosixPath("src/warehouse_vpc/contracts/envelope.py"),
    "warehouse_vpc.contracts.model": PurePosixPath("src/warehouse_vpc/contracts/model.py"),
    "warehouse_vpc.modeling": PurePosixPath("src/warehouse_vpc/modeling/__init__.py"),
    "warehouse_vpc.modeling.contracts": PurePosixPath("src/warehouse_vpc/modeling/contracts.py"),
    "warehouse_vpc.modeling.development_evaluation": PurePosixPath(
        "src/warehouse_vpc/modeling/development_evaluation.py"
    ),
    "warehouse_vpc.modeling.development_evaluation_runner": PurePosixPath(
        "src/warehouse_vpc/modeling/development_evaluation_runner.py"
    ),
    "warehouse_vpc.modeling.final_data_disposition": PurePosixPath(
        "src/warehouse_vpc/modeling/final_data_disposition.py"
    ),
    "warehouse_vpc.modeling.gate_packet": PurePosixPath(
        "src/warehouse_vpc/modeling/gate_packet.py"
    ),
    "warehouse_vpc.modeling.intake": PurePosixPath("src/warehouse_vpc/modeling/intake.py"),
    "warehouse_vpc.modeling.source_adapters": PurePosixPath(
        "src/warehouse_vpc/modeling/source_adapters.py"
    ),
}


class DevelopmentEvaluationRunnerError(ValueError):
    """P4-014A proposal, qualification, or persistence failed safely."""


@dataclass(frozen=True, slots=True)
class DevelopmentEvaluationPersistence:
    report_path: Path
    report_sha256: str
    report_byte_size: int
    attempt_path: Path
    attempt_sha256: str
    attempt_byte_size: int


@dataclass(slots=True)
class DevelopmentEvaluationAttemptLease:
    """One process-held lease for an exact bounded attempt."""

    path: Path
    attempt_number: int
    descriptor: int

    def close(self) -> None:
        if self.descriptor < 0:
            return
        descriptor = self.descriptor
        self.descriptor = -1
        try:
            fcntl.flock(descriptor, fcntl.LOCK_UN)
        finally:
            os.close(descriptor)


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


def _repair_interrupted_hardlink_publish(path: Path) -> None:
    """Remove only an owned temp hardlink left by this module's publish sequence."""

    try:
        destination = path.stat(follow_symlinks=False)
    except FileNotFoundError:
        return
    except OSError as error:
        raise DevelopmentEvaluationRunnerError("persisted artifact is unavailable") from error
    if destination.st_nlink == 1:
        return
    try:
        parent = path.parent.stat(follow_symlinks=False)
        candidates = tuple(
            item
            for item in path.parent.iterdir()
            if item.name.startswith(".") and item.name.endswith(".tmp")
        )
    except OSError as error:
        raise DevelopmentEvaluationRunnerError(
            "persisted artifact recovery is unavailable"
        ) from error
    matching: list[Path] = []
    for candidate in candidates:
        try:
            value = candidate.stat(follow_symlinks=False)
        except OSError as error:
            raise DevelopmentEvaluationRunnerError(
                "persisted artifact recovery is unavailable"
            ) from error
        if value.st_dev == destination.st_dev and value.st_ino == destination.st_ino:
            matching.append(candidate)
    if (
        not stat.S_ISDIR(parent.st_mode)
        or parent.st_uid != os.geteuid()
        or stat.S_IMODE(parent.st_mode) != 0o700
        or not stat.S_ISREG(destination.st_mode)
        or destination.st_uid != os.geteuid()
        or stat.S_IMODE(destination.st_mode) != 0o600
        or destination.st_nlink != 2
        or len(matching) != 1
    ):
        raise DevelopmentEvaluationRunnerError("persisted artifact hardlink state is unsafe")
    try:
        matching[0].unlink()
        directory_descriptor = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory_descriptor)
        finally:
            os.close(directory_descriptor)
    except OSError as error:
        raise DevelopmentEvaluationRunnerError("persisted artifact recovery failed") from error


def _stable_owned_bytes(path: Path, *, expected_size: int, label: str) -> bytes:
    if expected_size < 1:
        raise DevelopmentEvaluationRunnerError(f"{label} size boundary is invalid")
    _repair_interrupted_hardlink_publish(path)
    flags = os.O_RDONLY | os.O_NONBLOCK
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        descriptor = os.open(path, flags)
    except OSError as error:
        raise DevelopmentEvaluationRunnerError(f"{label} is unavailable") from error
    try:
        before = os.fstat(descriptor)
        if (
            not stat.S_ISREG(before.st_mode)
            or stat.S_IMODE(before.st_mode) != 0o600
            or before.st_uid != os.geteuid()
            or before.st_nlink != 1
            or before.st_size != expected_size
        ):
            raise DevelopmentEvaluationRunnerError(f"{label} is unsafe")
        chunks: list[bytes] = []
        total = 0
        while total < expected_size:
            chunk = os.read(descriptor, min(1024 * 1024, expected_size - total))
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
        if os.read(descriptor, 1):
            raise DevelopmentEvaluationRunnerError(f"{label} exceeds its size boundary")
        after = os.fstat(descriptor)
    except OSError as error:
        raise DevelopmentEvaluationRunnerError(f"{label} could not be read safely") from error
    finally:
        os.close(descriptor)
    try:
        current = path.stat(follow_symlinks=False)
    except OSError as error:
        raise DevelopmentEvaluationRunnerError(f"{label} is unavailable after read") from error
    payload = b"".join(chunks)
    if (
        len(payload) != expected_size
        or len({_signature(before), _signature(after), _signature(current)}) != 1
    ):
        raise DevelopmentEvaluationRunnerError(f"{label} changed while it was read")
    return payload


def _runner_source_paths(repository_root: Path) -> tuple[PurePosixPath, ...]:
    source_root = repository_root / "src" / "warehouse_vpc"
    try:
        paths = tuple(
            PurePosixPath(path.relative_to(repository_root).as_posix())
            for path in sorted(source_root.rglob("*.py"))
        )
    except (OSError, ValueError) as error:
        raise DevelopmentEvaluationRunnerError("P4-014A source inventory is unavailable") from error
    if not paths:
        raise DevelopmentEvaluationRunnerError("P4-014A source inventory is empty")
    return tuple(dict.fromkeys((*_RUNNER_FIXED_PATHS, *paths)))


def _stable_runner_file(repository_root: Path, relative: PurePosixPath) -> bytes:
    path = repository_root.joinpath(*relative.parts)
    try:
        resolved = path.resolve(strict=True)
        before = path.stat(follow_symlinks=False)
    except OSError as error:
        raise DevelopmentEvaluationRunnerError("P4-014A runner source is unavailable") from error
    if (
        resolved != path
        or path.is_symlink()
        or not stat.S_ISREG(before.st_mode)
        or before.st_uid != os.geteuid()
        or before.st_mode & 0o022
        or before.st_nlink != 1
        or before.st_size > 4 * 1024 * 1024
    ):
        raise DevelopmentEvaluationRunnerError("P4-014A runner source is unsafe")
    payload = read_bounded_source_bytes(path, maximum_bytes=4 * 1024 * 1024)
    try:
        after = path.stat(follow_symlinks=False)
    except OSError as error:
        raise DevelopmentEvaluationRunnerError("P4-014A runner source changed") from error
    if len(payload) != before.st_size or _signature(before) != _signature(after):
        raise DevelopmentEvaluationRunnerError("P4-014A runner source changed while read")
    return payload


def development_evaluation_runner_digest(repository_root: Path) -> str:
    """Bind P4-014A to the exact repository runtime that defines and consumes it."""
    try:
        return _preflight_runner_digest(repository_root)
    except DevelopmentEvaluationPreflightError as error:
        raise DevelopmentEvaluationRunnerError(str(error)) from error


def _require_committed_runner_state(
    repository_root: Path, execution_repository_commit: str
) -> None:
    """Prove the claimed commit is HEAD and every runner-bound file is committed."""
    try:
        verify_committed_runner_state(repository_root, execution_repository_commit)
    except DevelopmentEvaluationPreflightError as error:
        raise DevelopmentEvaluationRunnerError(str(error)) from error


def development_evaluation_module_provenance_is_exact(repository_root: Path) -> bool:
    """Prove loaded project modules came from the runner-bound source tree."""

    if not dependency_module_provenance_is_exact(repository_root):
        return False
    observed: dict[str, PurePosixPath] = {}
    allowed = set(_runner_source_paths(repository_root))
    for module_name in sorted(sys.modules):
        if not (
            module_name in {"warehouse_vpc", "warehouse_vpc.contracts", "warehouse_vpc.modeling"}
            or module_name.startswith(("warehouse_vpc.contracts.", "warehouse_vpc.modeling."))
        ):
            continue
        module = sys.modules[module_name]
        loader = getattr(module, "__loader__", None)
        module_file = getattr(module, "__file__", None)
        loaded_object_id = getattr(loader, "warehouse_vpc_source_object_id", None)
        if (
            getattr(loader, "warehouse_vpc_source_only", False) is not True
            or not isinstance(module_file, str)
            or not isinstance(loaded_object_id, str)
        ):
            return False
        try:
            path = Path(module_file).resolve(strict=True)
            relative = PurePosixPath(path.relative_to(repository_root).as_posix())
            if relative not in allowed:
                return False
            current = _stable_runner_file(repository_root, relative)
        except (OSError, ValueError):
            return False
        current_object_id = hashlib.sha1(
            b"blob " + str(len(current)).encode("ascii") + b"\0" + current,
            usedforsecurity=False,
        ).hexdigest()
        if not hmac.compare_digest(current_object_id, loaded_object_id):
            return False
        observed[module_name] = relative
    return all(observed.get(name) == relative for name, relative in _REQUIRED_MODULE_PATHS.items())


def _safe_directory(
    parent: Path,
    name: str,
    *,
    create: bool,
    storage_device_id: int | None,
    label: str,
) -> Path:
    root = parent / name
    if create:
        try:
            root.mkdir(mode=0o700, exist_ok=True)
        except OSError as error:
            raise DevelopmentEvaluationRunnerError(f"{label} directory is unavailable") from error
    try:
        resolved = root.resolve(strict=True)
        value = root.stat(follow_symlinks=False)
        parent_value = parent.stat(follow_symlinks=False)
    except OSError as error:
        raise DevelopmentEvaluationRunnerError(f"{label} directory is unavailable") from error
    if (
        resolved != root
        or root.is_symlink()
        or not stat.S_ISDIR(value.st_mode)
        or value.st_uid != os.geteuid()
        or stat.S_IMODE(value.st_mode) != 0o700
        or value.st_nlink < 2
        or value.st_dev != parent_value.st_dev
        or (storage_device_id is not None and value.st_dev != storage_device_id)
    ):
        raise DevelopmentEvaluationRunnerError(f"{label} directory is unsafe")
    return root


def _safe_run_directory(
    workspace: ModelingWorkspace, name: str, *, create: bool, label: str
) -> Path:
    return _safe_directory(
        workspace.runs,
        name,
        create=create,
        storage_device_id=workspace.storage_device_id,
        label=label,
    )


def _load_exact_input(
    workspace: ModelingWorkspace,
    *,
    directory: str,
    prefix: str,
    identity: ArtifactIdentityV1,
    label: str,
) -> bytes:
    root = _safe_run_directory(workspace, directory, create=False, label=label)
    path = root / f"{prefix}-{identity.sha256}.json"
    payload = _stable_owned_bytes(path, expected_size=identity.byte_size, label=label)
    if not hmac.compare_digest(hashlib.sha256(payload).hexdigest(), identity.sha256):
        raise DevelopmentEvaluationRunnerError(f"{label} identity is invalid")
    return payload


def build_current_p4_014a_action_proposal(
    *, repository_root: Path, execution_repository_commit: str
) -> P4014AActionProposalV1:
    """Build the exact non-authorizing proposal without reading protected evidence."""

    _require_committed_runner_state(repository_root, execution_repository_commit)
    runner_before = development_evaluation_runner_digest(repository_root)
    proposal = build_p4_014a_action_proposal(
        execution_repository_commit=execution_repository_commit,
        runner_bundle_sha256=runner_before,
    )
    if development_evaluation_runner_digest(repository_root) != runner_before:
        raise DevelopmentEvaluationRunnerError("P4-014A runner changed during proposal build")
    _require_committed_runner_state(repository_root, execution_repository_commit)
    return proposal


def _require_exact_execution_binding(
    *,
    repository_root: Path,
    approved_action_proposal_sha256: str,
    execution_repository_commit: str,
    runner_bundle_sha256: str,
) -> P4014AActionProposalV1:
    _require_committed_runner_state(repository_root, execution_repository_commit)
    current_runner = development_evaluation_runner_digest(repository_root)
    if not hmac.compare_digest(current_runner, runner_bundle_sha256):
        raise DevelopmentEvaluationRunnerError("P4-014A runner binding is stale")
    proposal = build_p4_014a_action_proposal(
        execution_repository_commit=execution_repository_commit,
        runner_bundle_sha256=current_runner,
    )
    if not hmac.compare_digest(proposal.content_digest, approved_action_proposal_sha256):
        raise DevelopmentEvaluationRunnerError("P4-014A proposal approval is absent or mismatched")
    return proposal


def _proposal_identity(proposal: P4014AActionProposalV1) -> ArtifactIdentityV1:
    payload = proposal.canonical_bytes()
    return ArtifactIdentityV1(sha256=proposal.content_digest, byte_size=len(payload))


def build_verified_p4_014a_report(
    *,
    repository_root: Path,
    storage_volume: Path,
    approved_action_proposal_sha256: str,
    execution_repository_commit: str,
    attempt_number: int,
) -> P4014AQualificationReportV1:
    """Read only the two approved aggregates and derive the bounded disposition."""

    runner_before = development_evaluation_runner_digest(repository_root)
    proposal = _require_exact_execution_binding(
        repository_root=repository_root,
        approved_action_proposal_sha256=approved_action_proposal_sha256,
        execution_repository_commit=execution_repository_commit,
        runner_bundle_sha256=runner_before,
    )
    workspace = open_modeling_workspace(repository_root, storage_volume=storage_volume)
    disposition_payload = _load_exact_input(
        workspace,
        directory=_P4_013_DIRECTORY,
        prefix="report",
        identity=P4_013_REPORT_IDENTITY,
        label="P4-013 disposition",
    )
    gate_payload = _load_exact_input(
        workspace,
        directory=_P4_014_DIRECTORY,
        prefix="packet",
        identity=P4_014_GATE_PACKET_IDENTITY,
        label="P4-014 gate packet",
    )
    try:
        disposition = P4013DispositionReportV1.from_json(disposition_payload)
        gate_packet = P4014GatePacketV1.from_json(gate_payload)
        report = build_p4_014a_insufficiency_report(
            disposition,
            gate_packet,
            proposal,
            approved_action_proposal_sha256=approved_action_proposal_sha256,
            execution_repository_commit=execution_repository_commit,
            runner_bundle_sha256=runner_before,
            attempt_number=attempt_number,
        )
    except ValueError as error:
        raise DevelopmentEvaluationRunnerError("P4-014A aggregate evidence is invalid") from error
    if development_evaluation_runner_digest(repository_root) != runner_before:
        raise DevelopmentEvaluationRunnerError("P4-014A runner changed during qualification")
    _require_committed_runner_state(repository_root, execution_repository_commit)
    return report


def _persist_exact(root: Path, destination: Path, payload: bytes, *, label: str) -> Path:
    if not payload or destination.parent != root:
        raise DevelopmentEvaluationRunnerError(f"{label} destination is invalid")
    if destination.exists():
        current = _stable_owned_bytes(destination, expected_size=len(payload), label=label)
        if current != payload:
            raise DevelopmentEvaluationRunnerError(f"{label} identity conflicts")
        return destination
    descriptor, name = tempfile.mkstemp(prefix=f".{label}-", suffix=".tmp", dir=root)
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
            current = _stable_owned_bytes(destination, expected_size=len(payload), label=label)
            if current != payload:
                raise DevelopmentEvaluationRunnerError(f"{label} identity conflicts")
        temporary.unlink(missing_ok=True)
        directory_descriptor = os.open(root, os.O_RDONLY)
        try:
            os.fsync(directory_descriptor)
        finally:
            os.close(directory_descriptor)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise
    return destination


def _claim_exact(root: Path, destination: Path, payload: bytes, *, label: str) -> bool:
    """Persist exact bytes and report whether this process won the atomic claim."""

    if not payload or destination.parent != root:
        raise DevelopmentEvaluationRunnerError(f"{label} destination is invalid")
    descriptor, name = tempfile.mkstemp(prefix=f".{label}-", suffix=".tmp", dir=root)
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            os.fchmod(handle.fileno(), 0o600)
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.link(temporary, destination, follow_symlinks=False)
            created = True
        except FileExistsError:
            current = _stable_owned_bytes(destination, expected_size=len(payload), label=label)
            if current != payload:
                raise DevelopmentEvaluationRunnerError(f"{label} identity conflicts")
            created = False
        temporary.unlink(missing_ok=True)
        directory_descriptor = os.open(root, os.O_RDONLY)
        try:
            os.fsync(directory_descriptor)
        finally:
            os.close(directory_descriptor)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise
    return created


def _terminal_attempt_path(root: Path, attempt_number: int) -> Path:
    if attempt_number not in (1, 2):
        raise DevelopmentEvaluationRunnerError("P4-014A attempt number is invalid")
    return root / f"attempt-{attempt_number}.json"


def _attempt_report_path(root: Path, attempt_number: int, report_sha256: str) -> Path:
    if attempt_number not in (1, 2):
        raise DevelopmentEvaluationRunnerError("P4-014A attempt number is invalid")
    return root / f"report-attempt-{attempt_number}-{report_sha256}.json"


def _reservation_for_attempt(attempt: P4014AAttemptRecordV1) -> P4014AAttemptReservationV1:
    return P4014AAttemptReservationV1(
        attempt_number=attempt.attempt_number,
        approved_action_proposal_sha256=attempt.approved_action_proposal_sha256,
        execution_repository_commit=attempt.execution_repository_commit,
        runner_bundle_sha256=attempt.runner_bundle_sha256,
    )


def _verify_attempt_reservation(root: Path, reservation: P4014AAttemptReservationV1) -> None:
    path = root / f"reservation-{reservation.attempt_number}.json"
    expected = reservation.canonical_bytes()
    observed = _stable_owned_bytes(
        path,
        expected_size=len(expected),
        label="P4-014A attempt reservation",
    )
    if observed != expected or P4014AAttemptReservationV1.from_json(observed) != reservation:
        raise DevelopmentEvaluationRunnerError("P4-014A attempt reservation conflicts")


def _load_terminal_attempt(root: Path, attempt_number: int) -> P4014AAttemptRecordV1 | None:
    path = _terminal_attempt_path(root, attempt_number)
    if not path.exists():
        return None
    try:
        size = path.stat(follow_symlinks=False).st_size
    except OSError as error:
        raise DevelopmentEvaluationRunnerError("P4-014A attempt record is unavailable") from error
    if not 0 < size <= MAX_P4_014A_ATTEMPT_BYTES:
        raise DevelopmentEvaluationRunnerError("P4-014A attempt record size is invalid")
    payload = _stable_owned_bytes(path, expected_size=size, label="P4-014A attempt record")
    try:
        attempt = P4014AAttemptRecordV1.from_json(payload)
    except ValueError as error:
        raise DevelopmentEvaluationRunnerError("P4-014A attempt record is invalid") from error
    if attempt.attempt_number != attempt_number or path.name != f"attempt-{attempt_number}.json":
        raise DevelopmentEvaluationRunnerError("P4-014A attempt record identity is invalid")
    return attempt


def _attempt_roots(workspace: ModelingWorkspace, *, create: bool) -> tuple[Path, Path]:
    root = _safe_run_directory(
        workspace, _P4_014A_DIRECTORY, create=create, label="P4-014A disposition"
    )
    attempts_root = _safe_directory(
        root,
        _P4_014A_ATTEMPTS_DIRECTORY,
        create=create,
        storage_device_id=workspace.storage_device_id,
        label="P4-014A attempts",
    )
    return root, attempts_root


def acquire_p4_014a_attempt_lease(
    *, repository_root: Path, storage_volume: Path, attempt_number: int
) -> DevelopmentEvaluationAttemptLease:
    """Acquire the process-held lease used to distinguish live and orphaned attempts."""

    if type(attempt_number) is not int or attempt_number not in (1, 2):
        raise DevelopmentEvaluationRunnerError("P4-014A attempt number is invalid")
    workspace = open_modeling_workspace(repository_root, storage_volume=storage_volume)
    _, attempts_root = _attempt_roots(workspace, create=True)
    path = attempts_root / f"attempt-{attempt_number}.lock"
    flags = os.O_RDWR
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        descriptor = os.open(path, flags | os.O_CREAT | os.O_EXCL, 0o600)
        created = True
    except FileExistsError:
        try:
            descriptor = os.open(path, flags)
            created = False
        except OSError as error:
            raise DevelopmentEvaluationRunnerError(
                "P4-014A attempt lease is unavailable"
            ) from error
    except OSError as error:
        raise DevelopmentEvaluationRunnerError("P4-014A attempt lease is unavailable") from error
    try:
        if created:
            os.fchmod(descriptor, 0o600)
        value = os.fstat(descriptor)
        current = path.stat(follow_symlinks=False)
        if (
            not stat.S_ISREG(value.st_mode)
            or stat.S_IMODE(value.st_mode) != 0o600
            or value.st_uid != os.geteuid()
            or value.st_nlink != 1
            or _signature(value) != _signature(current)
        ):
            raise DevelopmentEvaluationRunnerError("P4-014A attempt lease is unsafe")
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as error:
        os.close(descriptor)
        raise DevelopmentEvaluationRunnerError("P4-014A attempt is already in progress") from error
    except Exception:
        os.close(descriptor)
        if created:
            path.unlink(missing_ok=True)
        raise
    return DevelopmentEvaluationAttemptLease(
        path=path,
        attempt_number=attempt_number,
        descriptor=descriptor,
    )


def _require_active_attempt_lease(
    lease: DevelopmentEvaluationAttemptLease,
    *,
    attempts_root: Path,
    attempt_number: int,
) -> None:
    expected_path = attempts_root / f"attempt-{attempt_number}.lock"
    if (
        not isinstance(lease, DevelopmentEvaluationAttemptLease)
        or lease.descriptor < 0
        or lease.attempt_number != attempt_number
        or lease.path != expected_path
    ):
        raise DevelopmentEvaluationRunnerError("P4-014A attempt lease is invalid")
    try:
        value = os.fstat(lease.descriptor)
        current = expected_path.stat(follow_symlinks=False)
        fcntl.flock(lease.descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except (OSError, BlockingIOError) as error:
        raise DevelopmentEvaluationRunnerError("P4-014A attempt lease is not active") from error
    if (
        not stat.S_ISREG(value.st_mode)
        or stat.S_IMODE(value.st_mode) != 0o600
        or value.st_uid != os.geteuid()
        or value.st_nlink != 1
        or _signature(value) != _signature(current)
    ):
        raise DevelopmentEvaluationRunnerError("P4-014A attempt lease is unsafe")


def _validate_attempt_sequence(
    attempts_root: Path, reservation: P4014AAttemptReservationV1
) -> None:
    if reservation.attempt_number == 1:
        return
    prior = _load_terminal_attempt(attempts_root, 1)
    if (
        prior is None
        or prior.outcome is not AttemptOutcome.ABORTED
        or prior.approved_action_proposal_sha256 != reservation.approved_action_proposal_sha256
        or prior.execution_repository_commit != reservation.execution_repository_commit
        or prior.runner_bundle_sha256 != reservation.runner_bundle_sha256
    ):
        raise DevelopmentEvaluationRunnerError(
            "P4-014A attempt two requires an exact aborted attempt one"
        )
    _verify_attempt_reservation(attempts_root, _reservation_for_attempt(prior))


def _reopen_terminal_report(
    root: Path,
    attempt: P4014AAttemptRecordV1,
    reservation: P4014AAttemptReservationV1,
    proposal_identity: ArtifactIdentityV1,
) -> P4014AQualificationReportV1:
    if (
        attempt.outcome is not AttemptOutcome.DERIVED
        or attempt.report is None
        or attempt.approved_action_proposal_sha256 != reservation.approved_action_proposal_sha256
        or attempt.execution_repository_commit != reservation.execution_repository_commit
        or attempt.runner_bundle_sha256 != reservation.runner_bundle_sha256
    ):
        raise DevelopmentEvaluationRunnerError("P4-014A terminal attempt is not replayable")
    path = _attempt_report_path(root, attempt.attempt_number, attempt.report.sha256)
    payload = _stable_owned_bytes(
        path,
        expected_size=attempt.report.byte_size,
        label="persisted P4-014A report",
    )
    try:
        report = P4014AQualificationReportV1.from_json(payload)
    except ValueError as error:
        raise DevelopmentEvaluationRunnerError("persisted P4-014A report is invalid") from error
    if (
        report.content_digest != attempt.report.sha256
        or report.attempt_number != attempt.attempt_number
        or report.bindings.approved_action_proposal != proposal_identity
        or report.bindings.execution_repository_commit != reservation.execution_repository_commit
        or report.bindings.runner_bundle_sha256 != reservation.runner_bundle_sha256
    ):
        raise DevelopmentEvaluationRunnerError("persisted P4-014A report binding is invalid")
    return report


def _recover_report_without_terminal(
    root: Path,
    attempts_root: Path,
    reservation: P4014AAttemptReservationV1,
    proposal_identity: ArtifactIdentityV1,
) -> P4014AQualificationReportV1 | None:
    matches: list[P4014AQualificationReportV1] = []
    try:
        candidates = tuple(
            path
            for path in root.iterdir()
            if path.name.startswith(f"report-attempt-{reservation.attempt_number}-")
            and path.name.endswith(".json")
        )
    except OSError as error:
        raise DevelopmentEvaluationRunnerError("P4-014A report ledger is unavailable") from error
    for path in candidates:
        try:
            size = path.stat(follow_symlinks=False).st_size
        except OSError as error:
            raise DevelopmentEvaluationRunnerError("P4-014A report is unavailable") from error
        if not 0 < size <= MAX_P4_014A_REPORT_BYTES:
            raise DevelopmentEvaluationRunnerError("P4-014A report size is invalid")
        payload = _stable_owned_bytes(path, expected_size=size, label="P4-014A report")
        try:
            report = P4014AQualificationReportV1.from_json(payload)
        except ValueError as error:
            raise DevelopmentEvaluationRunnerError("P4-014A report ledger is invalid") from error
        if path != _attempt_report_path(root, reservation.attempt_number, report.content_digest):
            raise DevelopmentEvaluationRunnerError("P4-014A report identity is invalid")
        if (
            report.attempt_number == reservation.attempt_number
            and report.bindings.approved_action_proposal == proposal_identity
            and report.bindings.execution_repository_commit
            == reservation.execution_repository_commit
            and report.bindings.runner_bundle_sha256 == reservation.runner_bundle_sha256
        ):
            matches.append(report)
    if not matches:
        return None
    if len(matches) != 1:
        raise DevelopmentEvaluationRunnerError("P4-014A report ledger is ambiguous")
    report = matches[0]
    attempt = P4014AAttemptRecordV1(
        attempt_number=reservation.attempt_number,
        approved_action_proposal_sha256=reservation.approved_action_proposal_sha256,
        execution_repository_commit=reservation.execution_repository_commit,
        runner_bundle_sha256=reservation.runner_bundle_sha256,
        outcome=AttemptOutcome.DERIVED,
        report=ArtifactIdentityV1(
            sha256=report.content_digest,
            byte_size=len(report.canonical_bytes()),
        ),
    )
    destination = _terminal_attempt_path(attempts_root, attempt.attempt_number)
    _persist_exact(
        attempts_root,
        destination,
        attempt.canonical_bytes(),
        label="attempt",
    )
    return report


def claim_p4_014a_attempt(
    *,
    repository_root: Path,
    storage_volume: Path,
    approved_action_proposal_sha256: str,
    execution_repository_commit: str,
    runner_bundle_sha256: str,
    attempt_number: int,
    lease: DevelopmentEvaluationAttemptLease | None = None,
) -> P4014AQualificationReportV1 | None:
    """Atomically reserve a bounded attempt before any evidence is opened."""

    proposal = _require_exact_execution_binding(
        repository_root=repository_root,
        approved_action_proposal_sha256=approved_action_proposal_sha256,
        execution_repository_commit=execution_repository_commit,
        runner_bundle_sha256=runner_bundle_sha256,
    )
    proposal_identity = _proposal_identity(proposal)
    reservation = P4014AAttemptReservationV1(
        attempt_number=attempt_number,
        approved_action_proposal_sha256=approved_action_proposal_sha256,
        execution_repository_commit=execution_repository_commit,
        runner_bundle_sha256=runner_bundle_sha256,
    )
    workspace = open_modeling_workspace(repository_root, storage_volume=storage_volume)
    root, attempts_root = _attempt_roots(workspace, create=True)
    if lease is not None:
        _require_active_attempt_lease(
            lease,
            attempts_root=attempts_root,
            attempt_number=attempt_number,
        )
    _validate_attempt_sequence(attempts_root, reservation)
    existing = _load_terminal_attempt(attempts_root, attempt_number)
    if existing is not None:
        _verify_attempt_reservation(attempts_root, reservation)
        if existing.outcome is AttemptOutcome.DERIVED:
            return _reopen_terminal_report(root, existing, reservation, proposal_identity)
        raise DevelopmentEvaluationRunnerError("P4-014A attempt already ended without a report")
    reservation_path = attempts_root / f"reservation-{attempt_number}.json"
    if not _claim_exact(
        attempts_root,
        reservation_path,
        reservation.canonical_bytes(),
        label="attempt-reservation",
    ):
        _verify_attempt_reservation(attempts_root, reservation)
        recovered = _recover_report_without_terminal(
            root, attempts_root, reservation, proposal_identity
        )
        if recovered is not None:
            return recovered
        if lease is not None:
            aborted = P4014AAttemptRecordV1(
                attempt_number=attempt_number,
                approved_action_proposal_sha256=approved_action_proposal_sha256,
                execution_repository_commit=execution_repository_commit,
                runner_bundle_sha256=runner_bundle_sha256,
                outcome=AttemptOutcome.ABORTED,
                failure_code="orphaned-attempt",
            )
            destination = _terminal_attempt_path(attempts_root, attempt_number)
            _persist_exact(
                attempts_root,
                destination,
                aborted.canonical_bytes(),
                label="attempt",
            )
            raise DevelopmentEvaluationRunnerError(
                "P4-014A orphaned attempt was terminally aborted"
            )
        raise DevelopmentEvaluationRunnerError("P4-014A attempt is already in progress")
    return None


def verify_p4_014a_attempt_reservation(
    *,
    repository_root: Path,
    storage_volume: Path,
    approved_action_proposal_sha256: str,
    execution_repository_commit: str,
    runner_bundle_sha256: str,
    attempt_number: int,
) -> P4014AQualificationReportV1 | None:
    """Verify the outer process's reservation before opening aggregate evidence."""

    proposal = _require_exact_execution_binding(
        repository_root=repository_root,
        approved_action_proposal_sha256=approved_action_proposal_sha256,
        execution_repository_commit=execution_repository_commit,
        runner_bundle_sha256=runner_bundle_sha256,
    )
    proposal_identity = _proposal_identity(proposal)
    reservation = P4014AAttemptReservationV1(
        attempt_number=attempt_number,
        approved_action_proposal_sha256=approved_action_proposal_sha256,
        execution_repository_commit=execution_repository_commit,
        runner_bundle_sha256=runner_bundle_sha256,
    )
    workspace = open_modeling_workspace(repository_root, storage_volume=storage_volume)
    root, attempts_root = _attempt_roots(workspace, create=False)
    _verify_attempt_reservation(attempts_root, reservation)
    _validate_attempt_sequence(attempts_root, reservation)
    existing = _load_terminal_attempt(attempts_root, attempt_number)
    if existing is not None:
        if existing.outcome is AttemptOutcome.DERIVED:
            return _reopen_terminal_report(root, existing, reservation, proposal_identity)
        raise DevelopmentEvaluationRunnerError("P4-014A attempt already ended without a report")
    return _recover_report_without_terminal(root, attempts_root, reservation, proposal_identity)


def persist_p4_014a_attempt_and_report(
    report: P4014AQualificationReportV1,
    attempt: P4014AAttemptRecordV1,
    *,
    repository_root: Path,
    storage_volume: Path,
) -> DevelopmentEvaluationPersistence:
    """Persist the immutable report, then use the terminal attempt as commit point."""

    report_payload = report.canonical_bytes()
    expected_report = ArtifactIdentityV1(
        sha256=report.content_digest,
        byte_size=len(report_payload),
    )
    if (
        attempt.outcome is not AttemptOutcome.DERIVED
        or attempt.report != expected_report
        or attempt.attempt_number != report.attempt_number
        or attempt.approved_action_proposal_sha256
        != report.bindings.approved_action_proposal.sha256
        or attempt.execution_repository_commit != report.bindings.execution_repository_commit
        or attempt.runner_bundle_sha256 != report.bindings.runner_bundle_sha256
    ):
        raise DevelopmentEvaluationRunnerError("P4-014A attempt does not match its report")
    proposal = _require_exact_execution_binding(
        repository_root=repository_root,
        approved_action_proposal_sha256=attempt.approved_action_proposal_sha256,
        execution_repository_commit=attempt.execution_repository_commit,
        runner_bundle_sha256=attempt.runner_bundle_sha256,
    )
    if report.bindings.approved_action_proposal != _proposal_identity(proposal):
        raise DevelopmentEvaluationRunnerError("P4-014A proposal identity is invalid")
    workspace = open_modeling_workspace(repository_root, storage_volume=storage_volume)
    root, attempts_root = _attempt_roots(workspace, create=False)
    attempt_payload = attempt.canonical_bytes()
    attempt_path = _terminal_attempt_path(attempts_root, attempt.attempt_number)
    reservation = _reservation_for_attempt(attempt)
    _verify_attempt_reservation(attempts_root, reservation)
    _validate_attempt_sequence(attempts_root, reservation)
    report_path = _attempt_report_path(root, attempt.attempt_number, report.content_digest)
    _persist_exact(root, report_path, report_payload, label="report")
    _persist_exact(attempts_root, attempt_path, attempt_payload, label="attempt")
    reopened_attempt = _stable_owned_bytes(
        attempt_path, expected_size=len(attempt_payload), label="persisted P4-014A attempt"
    )
    reopened_report = _stable_owned_bytes(
        report_path, expected_size=len(report_payload), label="persisted P4-014A report"
    )
    if (
        reopened_attempt != attempt_payload
        or P4014AAttemptRecordV1.from_json(reopened_attempt) != attempt
        or reopened_report != report_payload
        or P4014AQualificationReportV1.from_json(reopened_report) != report
    ):
        raise DevelopmentEvaluationRunnerError("persisted P4-014A output is invalid")
    return DevelopmentEvaluationPersistence(
        report_path=report_path,
        report_sha256=report.content_digest,
        report_byte_size=len(report_payload),
        attempt_path=attempt_path,
        attempt_sha256=attempt.content_digest,
        attempt_byte_size=len(attempt_payload),
    )


def persist_p4_014a_aborted_attempt(
    attempt: P4014AAttemptRecordV1,
    *,
    repository_root: Path,
    storage_volume: Path,
) -> Path:
    """Persist one immutable safe failure without claiming an evidence result."""

    if (
        attempt.outcome is not AttemptOutcome.ABORTED
        or attempt.report is not None
        or attempt.failure_code is None
    ):
        raise DevelopmentEvaluationRunnerError("P4-014A aborted attempt is invalid")
    workspace = open_modeling_workspace(repository_root, storage_volume=storage_volume)
    _, attempts_root = _attempt_roots(workspace, create=False)
    payload = attempt.canonical_bytes()
    destination = _terminal_attempt_path(attempts_root, attempt.attempt_number)
    reservation = _reservation_for_attempt(attempt)
    _verify_attempt_reservation(attempts_root, reservation)
    _validate_attempt_sequence(attempts_root, reservation)
    _persist_exact(attempts_root, destination, payload, label="attempt")
    reopened = _stable_owned_bytes(
        destination, expected_size=len(payload), label="persisted P4-014A attempt"
    )
    if reopened != payload or P4014AAttemptRecordV1.from_json(reopened) != attempt:
        raise DevelopmentEvaluationRunnerError("persisted P4-014A attempt is invalid")
    return destination


def verify_p4_014a_persistence(
    report: P4014AQualificationReportV1,
    attempt: P4014AAttemptRecordV1,
    *,
    repository_root: Path,
    storage_volume: Path,
) -> DevelopmentEvaluationPersistence:
    """Reopen exact output without re-reading either upstream aggregate."""

    if (
        attempt.outcome is not AttemptOutcome.DERIVED
        or attempt.report is None
        or attempt.attempt_number != report.attempt_number
        or attempt.approved_action_proposal_sha256
        != report.bindings.approved_action_proposal.sha256
        or attempt.execution_repository_commit != report.bindings.execution_repository_commit
        or attempt.runner_bundle_sha256 != report.bindings.runner_bundle_sha256
    ):
        raise DevelopmentEvaluationRunnerError("P4-014A persisted binding is invalid")
    proposal = _require_exact_execution_binding(
        repository_root=repository_root,
        approved_action_proposal_sha256=attempt.approved_action_proposal_sha256,
        execution_repository_commit=attempt.execution_repository_commit,
        runner_bundle_sha256=attempt.runner_bundle_sha256,
    )
    if report.bindings.approved_action_proposal != _proposal_identity(proposal):
        raise DevelopmentEvaluationRunnerError("P4-014A proposal identity is invalid")
    workspace = open_modeling_workspace(repository_root, storage_volume=storage_volume)
    root, attempts_root = _attempt_roots(workspace, create=False)
    report_payload = report.canonical_bytes()
    attempt_payload = attempt.canonical_bytes()
    report_path = _attempt_report_path(root, attempt.attempt_number, report.content_digest)
    attempt_path = _terminal_attempt_path(attempts_root, attempt.attempt_number)
    reservation = _reservation_for_attempt(attempt)
    _verify_attempt_reservation(attempts_root, reservation)
    _validate_attempt_sequence(attempts_root, reservation)
    reopened_report = _stable_owned_bytes(
        report_path, expected_size=len(report_payload), label="persisted P4-014A report"
    )
    reopened_attempt = _stable_owned_bytes(
        attempt_path, expected_size=len(attempt_payload), label="persisted P4-014A attempt"
    )
    if (
        reopened_report != report_payload
        or P4014AQualificationReportV1.from_json(reopened_report) != report
        or reopened_attempt != attempt_payload
        or P4014AAttemptRecordV1.from_json(reopened_attempt) != attempt
    ):
        raise DevelopmentEvaluationRunnerError("persisted P4-014A output is invalid")
    return DevelopmentEvaluationPersistence(
        report_path=report_path,
        report_sha256=report.content_digest,
        report_byte_size=len(report_payload),
        attempt_path=attempt_path,
        attempt_sha256=attempt.content_digest,
        attempt_byte_size=len(attempt_payload),
    )


__all__ = [
    "DevelopmentEvaluationAttemptLease",
    "DevelopmentEvaluationPersistence",
    "DevelopmentEvaluationRunnerError",
    "acquire_p4_014a_attempt_lease",
    "build_current_p4_014a_action_proposal",
    "build_verified_p4_014a_report",
    "claim_p4_014a_attempt",
    "development_evaluation_module_provenance_is_exact",
    "development_evaluation_runner_digest",
    "persist_p4_014a_aborted_attempt",
    "persist_p4_014a_attempt_and_report",
    "verify_p4_014a_attempt_reservation",
    "verify_p4_014a_persistence",
]
