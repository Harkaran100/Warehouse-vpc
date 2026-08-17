"""Manual, MPS-required runtime for the Phase 1 development host.

This module packages the already-existing edge supervisor, protected local
installation, recovery assessment, and secret-safe observability boundaries.
It deliberately starts an unpaired *idle* supervisor: pairing, cloud control,
credential delivery, RTSP, and live inference each have later owning tickets.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import secrets
import signal
import stat
import subprocess
import sys
import time
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from threading import Event
from typing import Final

from pydantic import ValidationError

from warehouse_vpc.common.config import load_detector_config
from warehouse_vpc.edge.installation import (
    EdgeInstallation,
    EdgeInstallationError,
    InstallationPairingState,
)
from warehouse_vpc.edge.recovery import assess_edge_startup
from warehouse_vpc.edge.supervisor import (
    AdapterResult,
    AdapterStatus,
    EdgeSupervisor,
    ShutdownCause,
    ShutdownRequest,
    SupervisorControl,
)
from warehouse_vpc.observability import EdgeJsonLogSink, StructuredLogger, create_diagnostic_package

RUNTIME_SCHEMA_VERSION: Final = 1
_MARKER_NAME: Final = "runtime.json"
_PID_NAME: Final = "edge-runtime.pid"
_TOKEN_LENGTH: Final = 32
DEFAULT_DETECTOR_CONFIG: Final = Path("config/detector.json")


class RuntimeErrorBoundary(RuntimeError):
    """The local development runtime cannot safely complete an operation."""


class RuntimeCapabilityError(RuntimeErrorBoundary):
    """The current host does not meet the required macOS/MPS capability."""


@dataclass(frozen=True)
class RuntimeCapabilityReport:
    platform: str
    architecture: str
    software_version: str
    python_version: str
    torch_version: str
    mps_built: bool
    mps_available: bool
    mps_execution_verified: bool
    configured_device: str | None
    supported: bool
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class RuntimePaths:
    root: Path
    state_root: Path
    logs_root: Path
    diagnostics_root: Path
    run_root: Path
    marker_path: Path
    pid_path: Path

    @classmethod
    def from_root(cls, root: str | Path) -> RuntimePaths:
        candidate = Path(root)
        if ".." in candidate.parts:
            raise RuntimeErrorBoundary("runtime root must not contain parent traversal")
        absolute = candidate.absolute()
        return cls(
            root=absolute,
            state_root=absolute / "state",
            logs_root=absolute / "logs",
            diagnostics_root=absolute / "diagnostics",
            run_root=absolute / "run",
            marker_path=absolute / _MARKER_NAME,
            pid_path=absolute / "run" / _PID_NAME,
        )

    @classmethod
    def initialize(cls, root: str | Path) -> RuntimePaths:
        """Create or reopen a marker-owned runtime layout for explicit installation."""

        paths = cls.from_root(root)
        existed = paths.root.exists()
        if existed:
            _require_private_directory(paths.root)
            if not paths.marker_path.exists() and any(os.scandir(paths.root)):
                raise RuntimeErrorBoundary("runtime installation refuses a non-empty unowned root")
        _prepare_private_directory(paths.root, create=True)
        if paths.marker_path.exists():
            _validate_marker(paths)
        else:
            _write_marker(paths)
        for directory in (paths.state_root, paths.logs_root, paths.diagnostics_root, paths.run_root):
            _prepare_private_directory(directory, create=True)
        _validate_runtime_layout(paths)
        return paths

    @classmethod
    def open(cls, root: str | Path) -> RuntimePaths:
        """Open an already installed runtime without creating any path or marker."""

        paths = cls.from_root(root)
        _prepare_private_directory(paths.root, create=False)
        _validate_marker(paths)
        for directory in (paths.state_root, paths.logs_root, paths.diagnostics_root, paths.run_root):
            _prepare_private_directory(directory, create=False)
        _validate_runtime_layout(paths)
        return paths


@dataclass(frozen=True)
class RuntimePidRecord:
    pid: int
    token: str
    started_at: str

    def __post_init__(self) -> None:
        if isinstance(self.pid, bool) or self.pid < 1:
            raise ValueError("runtime pid must be a positive integer")
        if len(self.token) != _TOKEN_LENGTH or any(char not in "0123456789abcdef" for char in self.token):
            raise ValueError("runtime token is invalid")
        if not self.started_at.endswith("Z"):
            raise ValueError("runtime start time must be an ISO-8601 UTC timestamp")


class _IdleRuntimeAdapter:
    """An unpaired persistent supervisor workload with no network or video access."""

    def __init__(self) -> None:
        self._stop = Event()

    def execute(self, control: SupervisorControl) -> AdapterResult[None]:
        while not control.shutdown_requested:
            self._stop.wait(0.1)
        return AdapterResult(AdapterStatus.COMPLETED, None)

    def request_shutdown(self, request: ShutdownRequest) -> None:
        del request
        self._stop.set()


def capability_report(
    detector_config: str | Path = DEFAULT_DETECTOR_CONFIG,
) -> RuntimeCapabilityReport:
    """Return host capability facts without attempting CPU fallback."""

    import torch

    system = platform.system()
    machine = platform.machine().lower()
    mps_built = bool(torch.backends.mps.is_built())
    mps_available = bool(torch.backends.mps.is_available())
    mps_execution_verified = False
    reasons: list[str] = []
    if system != "Darwin":
        reasons.append("platform_not_macos")
    if machine != "arm64":
        reasons.append("architecture_not_arm64")
    if not mps_built:
        reasons.append("mps_not_built")
    if not mps_available:
        reasons.append("mps_unavailable")
    if mps_available:
        try:
            tensor = torch.empty(1, device="mps")
            torch.mps.synchronize()
            del tensor
            mps_execution_verified = True
        except (RuntimeError, TypeError):  # pragma: no cover - backend-specific failures vary by host
            reasons.append("mps_execution_unavailable")
    configured_device: str | None = None
    try:
        configured_device = load_detector_config(detector_config).device
    except (OSError, json.JSONDecodeError, ValidationError):
        reasons.append("detector_config_invalid")
    else:
        if configured_device != "mps":
            reasons.append("detector_device_not_mps")
    return RuntimeCapabilityReport(
        platform=system,
        architecture=machine,
        software_version=_software_version(),
        python_version=platform.python_version(),
        torch_version=str(torch.__version__),
        mps_built=mps_built,
        mps_available=mps_available,
        mps_execution_verified=mps_execution_verified,
        configured_device=configured_device,
        supported=not reasons,
        reasons=tuple(reasons),
    )


def require_supported_host(
    detector_config: str | Path = DEFAULT_DETECTOR_CONFIG,
) -> RuntimeCapabilityReport:
    report = capability_report(detector_config)
    if not report.supported:
        raise RuntimeCapabilityError(
            "this development runtime requires Apple Silicon macOS, a working MPS device, and MPS detector configuration"
        )
    return report


def install_runtime(root: str | Path) -> RuntimePaths:
    """Prepare the private runtime layout and bootstrap exactly one unpaired installation."""

    paths = RuntimePaths.initialize(root)
    try:
        EdgeInstallation.bootstrap(paths.state_root)
    except EdgeInstallationError as error:
        raise RuntimeErrorBoundary("protected edge installation could not be initialized") from error
    _runtime_logger(paths).emit(
        "runtime.installed",
        fields={"runtime_state": "unpaired", "software_version": _software_version()},
    )
    return paths


def runtime_status(
    root: str | Path,
    *,
    detector_config: str | Path = DEFAULT_DETECTOR_CONFIG,
) -> dict[str, object]:
    paths = RuntimePaths.open(root)
    installation = _inspect_installation(paths)
    recovery = assess_edge_startup(installation.paths.database_path)
    pid_record = _read_pid(paths)
    running = pid_record is not None and _process_matches(pid_record)
    if pid_record is not None and not running:
        _remove_pid_if_matches(paths, pid_record.token)
    return {
        "schema_version": RUNTIME_SCHEMA_VERSION,
        "installation_id": installation.record.installation_id,
        "pairing_state": installation.record.pairing_state.value,
        "running": running,
        "recovery_state": recovery.state.value,
        "recovery_codes": [code.value for code in recovery.codes],
        "capability": asdict(capability_report(detector_config)),
    }


def start_runtime(
    root: str | Path,
    *,
    detector_config: str | Path = DEFAULT_DETECTOR_CONFIG,
    wait_s: float = 30.0,
) -> RuntimePidRecord:
    """Start one manually launched background runtime after strict MPS admission."""

    if wait_s <= 0:
        raise ValueError("runtime start wait must be positive")
    require_supported_host(detector_config)
    paths = RuntimePaths.open(root)
    _installation(paths)
    existing = _read_pid(paths)
    if existing is not None and _process_matches(existing):
        raise RuntimeErrorBoundary("development runtime is already active")
    if existing is not None:
        _remove_pid_if_matches(paths, existing.token)
    token = secrets.token_hex(_TOKEN_LENGTH // 2)
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "warehouse_vpc.edge.runtime",
            "--root",
            str(paths.root),
            "--detector-config",
            str(detector_config),
            "serve",
            "--token",
            token,
        ],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )
    deadline = time.monotonic() + wait_s
    while time.monotonic() < deadline:
        record = _read_pid(paths)
        if record is not None and record.pid == process.pid and record.token == token:
            return record
        if process.poll() is not None:
            raise RuntimeErrorBoundary(_child_start_failure(process))
        time.sleep(0.05)
    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        raise RuntimeErrorBoundary(
            "development runtime did not publish state and did not stop after startup cleanup"
        ) from None
    raise RuntimeErrorBoundary("development runtime did not reach a running state")


def stop_runtime(root: str | Path, *, wait_s: float = 30.0) -> bool:
    """Request a cooperative stop only from a verified runtime PID record."""

    paths = RuntimePaths.open(root)
    record = _read_pid(paths)
    if record is None:
        return False
    if not _process_matches(record):
        _remove_pid_if_matches(paths, record.token)
        return False
    os.kill(record.pid, signal.SIGTERM)
    deadline = time.monotonic() + wait_s
    while time.monotonic() < deadline:
        if _read_pid(paths) is None:
            return True
        time.sleep(0.05)
    raise RuntimeErrorBoundary("development runtime did not stop before its deadline")


def restart_runtime(
    root: str | Path,
    *,
    detector_config: str | Path = DEFAULT_DETECTOR_CONFIG,
) -> RuntimePidRecord:
    stop_runtime(root)
    return start_runtime(root, detector_config=detector_config)


def create_runtime_diagnostics(
    root: str | Path,
    *,
    detector_config: str | Path = DEFAULT_DETECTOR_CONFIG,
    destination: str | Path | None = None,
) -> Path:
    paths = RuntimePaths.open(root)
    installation = _inspect_installation(paths)
    recovery = assess_edge_startup(installation.paths.database_path)
    capability = capability_report(detector_config)
    target = Path(destination) if destination is not None else paths.diagnostics_root / "support.zip"
    return create_diagnostic_package(
        target,
        [
            {
                "schema_version": RUNTIME_SCHEMA_VERSION,
                "software_version": capability.software_version,
                "runtime_state": recovery.state.value,
                "entries": [{"code": code.value} for code in recovery.codes] or [{"code": "ready"}],
            },
            {
                "schema_version": RUNTIME_SCHEMA_VERSION,
                "software_version": capability.software_version,
                "runtime_state": "supported" if capability.supported else "unsupported",
                "entries": [{"code": reason} for reason in capability.reasons]
                or [{"code": "mps_available"}],
            },
            {
                "schema_version": RUNTIME_SCHEMA_VERSION,
                "runtime_state": installation.record.pairing_state.value.lower(),
                "entries": [
                    {
                        "code": (
                            "unpaired_runtime"
                            if installation.record.pairing_state is InstallationPairingState.UNPAIRED
                            else "paired_runtime"
                        )
                    }
                ],
            },
        ],
        approved_root=paths.root,
        explicitly_requested=True,
    )


def uninstall_runtime(root: str | Path, *, confirmed: bool) -> None:
    """Remove only a stopped, marker-owned, unpaired runtime root."""

    if not confirmed:
        raise RuntimeErrorBoundary("runtime removal requires explicit confirmation")
    paths = RuntimePaths.open(root)
    if stop_runtime(paths.root):
        raise RuntimeErrorBoundary("runtime was active and has been stopped; rerun removal to confirm")
    installation = _inspect_installation(paths)
    if installation.record.pairing_state is not InstallationPairingState.UNPAIRED:
        raise RuntimeErrorBoundary("paired runtime removal requires P1-022 revocation")
    _validate_marker(paths)
    expected = {_MARKER_NAME, "state", "logs", "diagnostics", "run"}
    actual = {entry.name for entry in os.scandir(paths.root)}
    if actual - expected:
        raise RuntimeErrorBoundary("runtime removal refuses unknown top-level content")
    _remove_runtime_tree(paths.root)


def serve_runtime(
    root: str | Path,
    token: str,
    *,
    detector_config: str | Path = DEFAULT_DETECTOR_CONFIG,
) -> int:
    """Run the local unpaired supervisor until SIGINT/SIGTERM requests shutdown."""

    if len(token) != _TOKEN_LENGTH or any(char not in "0123456789abcdef" for char in token):
        raise RuntimeErrorBoundary("runtime control token is invalid")
    capability = require_supported_host(detector_config)
    paths = RuntimePaths.open(root)
    installation = _installation(paths)
    recovery = assess_edge_startup(installation.paths.database_path)
    if not recovery.may_start_execution:
        raise RuntimeErrorBoundary("runtime startup is blocked by protected local recovery state")
    _write_pid(paths, RuntimePidRecord(os.getpid(), token, _utc_now()))
    logger = _runtime_logger(paths)
    adapter = _IdleRuntimeAdapter()
    supervisor: EdgeSupervisor[None] = EdgeSupervisor(adapter, runtime_lease=installation.new_lease())
    previous_sigint = signal.getsignal(signal.SIGINT)
    previous_sigterm = signal.getsignal(signal.SIGTERM)

    def request_shutdown(signum: int, _frame: object) -> None:
        cause = ShutdownCause.SIGINT if signum == signal.SIGINT else ShutdownCause.SIGTERM
        supervisor.request_shutdown(cause, signal_number=signum)

    signal.signal(signal.SIGINT, request_shutdown)
    signal.signal(signal.SIGTERM, request_shutdown)
    logger.emit(
        "runtime.started",
        fields={"runtime_state": "running", "software_version": capability.software_version},
    )
    try:
        result = supervisor.run()
    finally:
        signal.signal(signal.SIGINT, previous_sigint)
        signal.signal(signal.SIGTERM, previous_sigterm)
        _remove_pid_if_matches(paths, token)
    logger.emit(
        "runtime.stopped" if result.succeeded else "runtime.failed",
        level="INFO" if result.succeeded else "ERROR",
        fields={
            "runtime_state": result.state.value,
            "software_version": capability.software_version,
        },
    )
    return 0 if result.succeeded else 2


def _installation(paths: RuntimePaths) -> EdgeInstallation:
    try:
        return EdgeInstallation.bootstrap(paths.state_root)
    except EdgeInstallationError as error:
        raise RuntimeErrorBoundary("protected edge installation could not be opened") from error


def _inspect_installation(paths: RuntimePaths) -> EdgeInstallation:
    try:
        return EdgeInstallation.inspect(paths.state_root)
    except EdgeInstallationError as error:
        raise RuntimeErrorBoundary("protected edge installation could not be inspected") from error


def _runtime_logger(paths: RuntimePaths) -> StructuredLogger:
    return StructuredLogger(
        EdgeJsonLogSink(paths.logs_root, approved_root=paths.root), component="edge.runtime"
    )


def _software_version() -> str:
    try:
        return version("warehouse-vpc")
    except PackageNotFoundError:  # pragma: no cover - installed package metadata is expected
        return "0.1.0"


def _utc_now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _prepare_private_directory(path: Path, *, create: bool) -> None:
    _validate_existing_components(path.parent)
    if not path.parent.exists() or not path.parent.is_dir():
        raise RuntimeErrorBoundary("runtime root parent must already exist")
    parent_mode = stat.S_IMODE(os.lstat(path.parent).st_mode)
    if parent_mode & 0o022:
        raise RuntimeErrorBoundary("runtime root parent must be private")
    if path.exists():
        _require_private_directory(path)
    elif create:
        try:
            path.mkdir(mode=0o700)
        except OSError as error:
            raise RuntimeErrorBoundary("runtime directory could not be created") from error
    else:
        raise RuntimeErrorBoundary("runtime directory does not exist")
    _require_private_directory(path)
    os.chmod(path, 0o700)


def _require_private_directory(path: Path) -> None:
    metadata = os.lstat(path)
    if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISDIR(metadata.st_mode):
        raise RuntimeErrorBoundary("runtime path must be a non-symlink directory")
    if stat.S_IMODE(metadata.st_mode) & 0o022:
        raise RuntimeErrorBoundary("runtime path must be private and non-symlink")


def _validate_existing_components(path: Path) -> None:
    current = Path(path.anchor)
    parts = path.parts[1:] if path.anchor else path.parts
    for part in parts:
        current /= part
        try:
            metadata = os.lstat(current)
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISDIR(metadata.st_mode):
            raise RuntimeErrorBoundary("runtime path contains a symlink or non-directory component")


def _write_marker(paths: RuntimePaths) -> None:
    if paths.marker_path.exists():
        _validate_marker(paths)
        return
    descriptor = os.open(paths.marker_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        os.write(descriptor, b'{"schema_version":1}\n')
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _validate_marker(paths: RuntimePaths) -> None:
    try:
        metadata = os.lstat(paths.marker_path)
        if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISREG(metadata.st_mode):
            raise RuntimeErrorBoundary("runtime marker is unsafe")
        raw = json.loads(paths.marker_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise RuntimeErrorBoundary("runtime marker is invalid") from error
    if raw != {"schema_version": RUNTIME_SCHEMA_VERSION}:
        raise RuntimeErrorBoundary("runtime marker is invalid")


def _validate_runtime_layout(paths: RuntimePaths) -> None:
    expected = {_MARKER_NAME, "state", "logs", "diagnostics", "run"}
    try:
        entries = {entry.name for entry in os.scandir(paths.root)}
    except OSError as error:
        raise RuntimeErrorBoundary("runtime root could not be inspected") from error
    if entries != expected:
        raise RuntimeErrorBoundary("runtime root contains an unexpected layout")


def _read_pid(paths: RuntimePaths) -> RuntimePidRecord | None:
    try:
        metadata = os.lstat(paths.pid_path)
    except FileNotFoundError:
        return None
    if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISREG(metadata.st_mode):
        raise RuntimeErrorBoundary("runtime PID record is unsafe")
    try:
        raw = json.loads(paths.pid_path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict) or set(raw) != {"pid", "token", "started_at"}:
            raise ValueError("invalid fields")
        return RuntimePidRecord(pid=raw["pid"], token=raw["token"], started_at=raw["started_at"])
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as error:
        raise RuntimeErrorBoundary("runtime PID record is invalid") from error


def _write_pid(paths: RuntimePaths, record: RuntimePidRecord) -> None:
    existing = _read_pid(paths)
    if existing is not None:
        if _process_matches(existing):
            raise RuntimeErrorBoundary("development runtime is already active")
        _remove_pid_if_matches(paths, existing.token)
    descriptor = os.open(paths.pid_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        os.write(descriptor, (json.dumps(asdict(record), sort_keys=True) + "\n").encode("utf-8"))
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _process_matches(record: RuntimePidRecord) -> bool:
    try:
        result = subprocess.run(
            ["ps", "-o", "command=", "-p", str(record.pid)],
            check=False,
            capture_output=True,
            text=True,
            timeout=2,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    command = result.stdout.strip()
    return result.returncode == 0 and "warehouse_vpc.edge.runtime" in command and record.token in command


def _child_start_failure(process: subprocess.Popen[bytes]) -> str:
    """Map child stderr to a stable local error without exposing raw output."""

    stderr = process.stderr
    output = stderr.read().decode("utf-8", errors="replace") if stderr is not None else ""
    if "RuntimeCapabilityError" in output or "requires Apple Silicon" in output:
        return "development runtime child failed its MPS capability gate"
    if "protected local recovery state" in output:
        return "development runtime child was blocked by protected local recovery state"
    if "another edge supervisor already owns" in output:
        return "development runtime child found an existing edge supervisor"
    return "development runtime child exited before publishing its running state"


def _remove_pid_if_matches(paths: RuntimePaths, token: str) -> None:
    record = _read_pid(paths)
    if record is None or record.token != token:
        return
    try:
        paths.pid_path.unlink()
    except FileNotFoundError:
        return


def _remove_runtime_tree(root: Path) -> None:
    metadata = os.lstat(root)
    if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISDIR(metadata.st_mode):
        raise RuntimeErrorBoundary("runtime root is unsafe")
    for entry in os.scandir(root):
        path = Path(entry.path)
        entry_metadata = os.lstat(path)
        if stat.S_ISLNK(entry_metadata.st_mode):
            raise RuntimeErrorBoundary("runtime removal refuses symbolic links")
        if stat.S_ISDIR(entry_metadata.st_mode):
            _remove_runtime_tree(path)
        elif stat.S_ISREG(entry_metadata.st_mode):
            path.unlink()
        else:
            raise RuntimeErrorBoundary("runtime removal found an unsupported file type")
    root.rmdir()


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, help="private development-runtime root")
    parser.add_argument(
        "--detector-config",
        default=str(DEFAULT_DETECTOR_CONFIG),
        help="detector configuration whose device must remain mps",
    )
    subcommands = parser.add_subparsers(dest="command", required=True)
    subcommands.add_parser("install")
    subcommands.add_parser("capabilities")
    subcommands.add_parser("status")
    subcommands.add_parser("start")
    subcommands.add_parser("stop")
    subcommands.add_parser("restart")
    diagnostics = subcommands.add_parser("diagnostics")
    diagnostics.add_argument("--output")
    uninstall = subcommands.add_parser("uninstall")
    uninstall.add_argument("--confirm", action="store_true")
    serve = subcommands.add_parser("serve", help=argparse.SUPPRESS)
    serve.add_argument("--token", required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "install":
            print(json.dumps({"root": str(install_runtime(args.root).root)}, sort_keys=True))
        elif args.command == "capabilities":
            print(json.dumps(asdict(capability_report(args.detector_config)), sort_keys=True))
        elif args.command == "status":
            print(
                json.dumps(
                    runtime_status(args.root, detector_config=args.detector_config), sort_keys=True
                )
            )
        elif args.command == "start":
            print(
                json.dumps(
                    asdict(start_runtime(args.root, detector_config=args.detector_config)), sort_keys=True
                )
            )
        elif args.command == "stop":
            print(json.dumps({"stopped": stop_runtime(args.root)}, sort_keys=True))
        elif args.command == "restart":
            print(
                json.dumps(
                    asdict(restart_runtime(args.root, detector_config=args.detector_config)),
                    sort_keys=True,
                )
            )
        elif args.command == "diagnostics":
            print(
                str(
                    create_runtime_diagnostics(
                        args.root,
                        detector_config=args.detector_config,
                        destination=args.output,
                    )
                )
            )
        elif args.command == "uninstall":
            uninstall_runtime(args.root, confirmed=args.confirm)
            print("removed")
        elif args.command == "serve":
            return serve_runtime(args.root, args.token, detector_config=args.detector_config)
        else:  # pragma: no cover - argparse keeps this exhaustive
            raise RuntimeErrorBoundary("unsupported runtime command")
    except (RuntimeErrorBoundary, RuntimeCapabilityError, ValueError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
