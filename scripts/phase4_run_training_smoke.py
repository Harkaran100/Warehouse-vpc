#!/usr/bin/env python3
"""Execute one exact P4-016 smoke attempt through macOS deny-network sandboxing."""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import os
import signal
import stat
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Literal, cast

from warehouse_vpc.modeling.development_training import (
    DevelopmentTrainingError,
    P4016SmokeActionV1,
    P4016SmokeFailureCode,
    P4016SmokeOutcome,
    P4016SmokeReportV1,
    execute_smoke_training,
    load_prepared_smoke_dataset,
    load_smoke_child_report,
    persist_smoke_child_report,
    remove_prepared_smoke_caches,
)
from warehouse_vpc.modeling.intake import open_modeling_workspace
from warehouse_vpc.modeling.source_adapters import read_bounded_source_bytes

_SANDBOX_PROFILE = "(version 1)(allow default)(deny network*)"
_SANDBOX_MARKER = "WAREHOUSE_VPC_P4_016_NETWORK_SANDBOX"


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--inside-network-sandbox", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--repository-root", type=Path, required=True)
    parser.add_argument("--storage-volume", type=Path, required=True)
    parser.add_argument("--proposal", type=Path, required=True)
    parser.add_argument("--approved-action-sha256", required=True)
    parser.add_argument("--attempt", type=int, choices=(1, 2), default=1)
    parser.add_argument("--result-file", type=Path, help=argparse.SUPPRESS)
    return parser.parse_args()


def _load_action(path: Path, approved_sha256: str) -> P4016SmokeActionV1:
    state = path.stat(follow_symlinks=False)
    if (
        path.is_symlink()
        or not stat.S_ISREG(state.st_mode)
        or state.st_uid != os.geteuid()
        or stat.S_IMODE(state.st_mode) != 0o600
        or state.st_nlink != 1
        or state.st_size < 1
        or state.st_size > 128 * 1024
    ):
        raise ValueError("P4-016 proposal size is invalid")
    payload = read_bounded_source_bytes(path, maximum_bytes=128 * 1024)
    action = P4016SmokeActionV1.from_json(payload)
    if (
        action.content_digest != approved_sha256
        or hashlib.sha256(payload).hexdigest() != approved_sha256
    ):
        raise ValueError("P4-016 approval does not match the exact proposal")
    return action


def _git_output(repository_root: Path, *arguments: str) -> str:
    return subprocess.run(
        ("git", *arguments),
        cwd=repository_root,
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    ).stdout.strip()


def _failed(
    action: P4016SmokeActionV1,
    code: P4016SmokeFailureCode,
    attempt: int,
) -> P4016SmokeReportV1:
    return P4016SmokeReportV1(
        action_sha256=action.content_digest,
        outcome=P4016SmokeOutcome.FAILED,
        failure_code=code,
        attempt=cast(Literal[1, 2], attempt),
        epochs_completed=0,
        elapsed_milliseconds=0,
        peak_resident_bytes=0,
    )


def _timeout(_signum: int, _frame: object) -> None:
    raise TimeoutError


def _inside(arguments: argparse.Namespace) -> P4016SmokeReportV1:
    action = _load_action(arguments.proposal, arguments.approved_action_sha256)
    if os.environ.get(_SANDBOX_MARKER) != "1":
        return _failed(action, P4016SmokeFailureCode.ENVIRONMENT_INVALID, arguments.attempt)
    if arguments.result_file is None:
        return _failed(action, P4016SmokeFailureCode.ENVIRONMENT_INVALID, arguments.attempt)
    result_file = arguments.result_file
    runtime_root = arguments.proposal.resolve(strict=True).parent / "runtime-config"
    try:
        result_parent = result_file.parent.resolve(strict=True)
        parent_state = result_parent.stat(follow_symlinks=False)
    except OSError:
        return _failed(action, P4016SmokeFailureCode.ENVIRONMENT_INVALID, arguments.attempt)
    if (
        result_parent.parent != runtime_root
        or result_file.name != "result.json"
        or result_file.exists()
        or result_file.is_symlink()
        or result_parent.is_symlink()
        or not stat.S_ISDIR(parent_state.st_mode)
        or parent_state.st_uid != os.geteuid()
        or stat.S_IMODE(parent_state.st_mode) != 0o700
    ):
        return _failed(action, P4016SmokeFailureCode.ENVIRONMENT_INVALID, arguments.attempt)
    repository_root = arguments.repository_root.resolve(strict=True)
    storage_volume = arguments.storage_volume.resolve(strict=True)
    if _git_output(repository_root, "rev-parse", "HEAD") != action.repository_commit or _git_output(
        repository_root, "status", "--porcelain=v1", "--untracked-files=all"
    ):
        return _failed(action, P4016SmokeFailureCode.ENVIRONMENT_INVALID, arguments.attempt)
    try:
        workspace = open_modeling_workspace(repository_root, storage_volume=storage_volume)
        prepared_root = workspace.derived / f"p4-016-smoke-{action.repository_commit}"
        remove_prepared_smoke_caches(prepared_root)
        prepared = load_prepared_smoke_dataset(
            root=prepared_root,
            expected_membership_sha256=action.membership_sha256,
        )
    except DevelopmentTrainingError:
        return _failed(action, P4016SmokeFailureCode.DATASET_INVALID, arguments.attempt)
    except (OSError, ValueError):
        return _failed(action, P4016SmokeFailureCode.ENVIRONMENT_INVALID, arguments.attempt)
    output_root = (
        workspace.runs / "p4-016-training" / action.content_digest / f"attempt-{arguments.attempt}"
    )
    from ultralytics.utils import SETTINGS

    SETTINGS["sync"] = False
    signal.signal(signal.SIGALRM, _timeout)
    signal.alarm(action.maximum_wall_time_seconds_per_attempt)
    try:
        with (
            Path(os.devnull).open("w") as sink,
            contextlib.redirect_stdout(sink),
            contextlib.redirect_stderr(sink),
        ):
            return execute_smoke_training(
                action=action,
                prepared=prepared,
                output_root=output_root,
                attempt=arguments.attempt,
            )
    finally:
        signal.alarm(0)


def _persist_report(
    report: P4016SmokeReportV1, *, repository_root: Path, storage_volume: Path
) -> Path:
    workspace = open_modeling_workspace(repository_root, storage_volume=storage_volume)
    root = workspace.runs / "p4-016-training" / "reports"
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    root.chmod(0o700)
    state = root.stat(follow_symlinks=False)
    if (
        root.is_symlink()
        or not stat.S_ISDIR(state.st_mode)
        or state.st_uid != os.geteuid()
        or stat.S_IMODE(state.st_mode) != 0o700
    ):
        raise ValueError("P4-016 report directory is unsafe")
    payload = report.canonical_bytes()
    destination = root / f"report-{report.content_digest}.json"
    if destination.exists():
        destination_state = destination.stat(follow_symlinks=False)
        if (
            destination.is_symlink()
            or not stat.S_ISREG(destination_state.st_mode)
            or destination_state.st_uid != os.geteuid()
            or stat.S_IMODE(destination_state.st_mode) != 0o600
            or destination_state.st_nlink != 1
            or destination_state.st_size != len(payload)
            or destination.read_bytes() != payload
        ):
            raise ValueError("P4-016 report identity conflicts")
        return destination
    descriptor, temporary_name = tempfile.mkstemp(prefix=".report-", dir=root)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            os.fchmod(handle.fileno(), 0o600)
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.link(temporary, destination, follow_symlinks=False)
        temporary.unlink()
    finally:
        temporary.unlink(missing_ok=True)
    return destination


def _outer(arguments: argparse.Namespace) -> P4016SmokeReportV1:
    repository_root = arguments.repository_root.resolve(strict=True)
    storage_volume = arguments.storage_volume.resolve(strict=True)
    proposal = arguments.proposal.resolve(strict=True)
    action = _load_action(proposal, arguments.approved_action_sha256)
    command: tuple[str, ...] = (
        "/usr/bin/sandbox-exec",
        "-p",
        _SANDBOX_PROFILE,
        os.fspath(Path(sys.executable)),
        os.fspath(Path(__file__).resolve(strict=True)),
        "--inside-network-sandbox",
        "--repository-root",
        os.fspath(repository_root),
        "--storage-volume",
        os.fspath(storage_volume),
        "--proposal",
        os.fspath(proposal),
        "--approved-action-sha256",
        arguments.approved_action_sha256,
        "--attempt",
        str(arguments.attempt),
    )
    configuration_root = proposal.parent / "runtime-config"
    configuration_root.mkdir(mode=0o700, exist_ok=True)
    configuration_root.chmod(0o700)
    configuration_state = configuration_root.stat(follow_symlinks=False)
    if (
        configuration_root.is_symlink()
        or not stat.S_ISDIR(configuration_state.st_mode)
        or configuration_state.st_uid != os.geteuid()
        or stat.S_IMODE(configuration_state.st_mode) != 0o700
    ):
        raise ValueError("P4-016 runtime configuration directory is unsafe")
    result_directory = Path(tempfile.mkdtemp(prefix=".child-result-", dir=configuration_root))
    result_directory.chmod(0o700)
    result_file = result_directory / "result.json"
    command = (*command, "--result-file", os.fspath(result_file))
    environment = dict(os.environ)
    environment.update(
        {
            _SANDBOX_MARKER: "1",
            "MPLCONFIGDIR": str(configuration_root / "matplotlib"),
            "YOLO_CONFIG_DIR": str(configuration_root / "ultralytics"),
            "WANDB_DISABLED": "true",
        }
    )
    try:
        completed = subprocess.run(
            command,
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=action.maximum_wall_time_seconds_per_attempt + 30,
            env=environment,
        )
        if not result_file.is_file() or result_file.is_symlink():
            report = _failed(action, P4016SmokeFailureCode.TRAINER_FAILED, arguments.attempt)
        else:
            try:
                report = load_smoke_child_report(
                    path=result_file,
                    action=action,
                    returncode=completed.returncode,
                )
            except DevelopmentTrainingError:
                report = _failed(action, P4016SmokeFailureCode.ACTION_INVALID, arguments.attempt)
    except subprocess.TimeoutExpired:
        report = _failed(action, P4016SmokeFailureCode.WALL_TIME_EXCEEDED, arguments.attempt)
    except (OSError, TypeError, ValueError):
        report = _failed(action, P4016SmokeFailureCode.ENVIRONMENT_INVALID, arguments.attempt)
    finally:
        result_file.unlink(missing_ok=True)
        try:
            result_directory.rmdir()
        except OSError:
            pass
    _persist_report(report, repository_root=repository_root, storage_volume=storage_volume)
    return report


def main() -> int:
    arguments = _arguments()
    if arguments.inside_network_sandbox:
        report = _inside(arguments)
        if arguments.result_file is not None:
            persist_smoke_child_report(arguments.result_file, report)
    else:
        report = _outer(arguments)
        sys.stdout.buffer.write(report.canonical_bytes())
        sys.stdout.buffer.write(b"\n")
    return 0 if report.outcome is P4016SmokeOutcome.SUCCEEDED else 1


if __name__ == "__main__":
    raise SystemExit(main())
