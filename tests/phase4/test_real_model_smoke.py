from __future__ import annotations

import ast
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from warehouse_vpc.modeling.real_smoke import (
    P4_009_DATASET_SHA256,
    P4_009_DATASET_SOURCE_MANIFEST_SHA256,
    P4_009_MODEL_SHA256,
    P4_009_MODEL_SOURCE_MANIFEST_SHA256,
    MacMpsRuntimeSmokeReportV1,
    RuntimeSmokeFailureCode,
    RuntimeSmokeOutcome,
    build_sandboxed_runtime_smoke_command,
    execute_network_denied_runtime_smoke,
    persist_runtime_smoke_report,
    run_sandboxed_runtime_smoke,
    runtime_smoke_runner_digest,
)
from warehouse_vpc.modeling.training import NetworkIsolationMode


def _success() -> MacMpsRuntimeSmokeReportV1:
    return MacMpsRuntimeSmokeReportV1(
        outcome=RuntimeSmokeOutcome.SUCCEEDED,
        runner_bundle_sha256="b" * 64,
        source_media_sha256="a" * 64,
        platform_os="darwin",
        platform_architecture="arm64",
        accelerator="mps",
        torch_version="2.13.0",
        ultralytics_version="8.4.114",
        input_width=640,
        input_height=640,
        detections_observed=2,
        wall_time_milliseconds=20,
        process_resident_bytes=1024,
        mps_driver_allocated_bytes=2048,
    )


def test_runtime_smoke_report_is_strict_safe_and_round_trips() -> None:
    report = _success()

    assert MacMpsRuntimeSmokeReportV1.from_json(report.canonical_bytes()) == report
    assert report.model_sha256 == P4_009_MODEL_SHA256
    assert report.model_source_manifest_sha256 == P4_009_MODEL_SOURCE_MANIFEST_SHA256
    assert report.dataset_sha256 == P4_009_DATASET_SHA256
    assert report.dataset_source_manifest_sha256 == P4_009_DATASET_SOURCE_MANIFEST_SHA256
    assert report.network_isolation is NetworkIsolationMode.OPERATING_SYSTEM_DENY_ALL
    assert report.network_profile_sha256 == (
        "80de7c41c4cac0234db39d259c29450b17c4e5768f24bc7dd9f9f8c75d2c12a3"
    )
    assert len(report.content_digest) == 64

    with pytest.raises(ValidationError, match="complete observations"):
        MacMpsRuntimeSmokeReportV1(outcome=RuntimeSmokeOutcome.SUCCEEDED)
    with pytest.raises(ValidationError, match="only one safe failure code"):
        MacMpsRuntimeSmokeReportV1(
            outcome=RuntimeSmokeOutcome.FAILED,
            failure_code=RuntimeSmokeFailureCode.MODEL_LOAD_FAILED,
            source_media_sha256="b" * 64,
        )


def test_runtime_smoke_cannot_execute_without_wrapper_marker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("WAREHOUSE_VPC_P4_009_NETWORK_SANDBOX", raising=False)

    report = execute_network_denied_runtime_smoke(
        repository_root=tmp_path,
        storage_volume=tmp_path,
    )

    assert report.outcome is RuntimeSmokeOutcome.FAILED
    assert report.failure_code is RuntimeSmokeFailureCode.SANDBOX_EXECUTION_FAILED


def test_sandbox_command_is_shell_free_fixed_and_denies_all_network(tmp_path: Path) -> None:
    python = tmp_path / "python"
    entry = tmp_path / "smoke.py"
    repository = tmp_path / "repository"
    volume = tmp_path / "volume"
    command = build_sandboxed_runtime_smoke_command(
        python_executable=python,
        entry_point=entry,
        repository_root=repository,
        storage_volume=volume,
    )

    assert command[:3] == (
        "/usr/bin/sandbox-exec",
        "-p",
        "(version 1)(allow default)(deny network*)",
    )
    assert "--inside-network-sandbox" in command
    assert command[0] == "/usr/bin/sandbox-exec"
    assert "/bin/sh" not in command


def test_sandbox_command_preserves_virtual_environment_interpreter_path(
    tmp_path: Path,
) -> None:
    system_python = tmp_path / "system-python"
    system_python.write_bytes(b"python")
    virtual_environment = tmp_path / "venv/bin"
    virtual_environment.mkdir(parents=True)
    virtual_python = virtual_environment / "python"
    virtual_python.symlink_to(system_python)

    command = build_sandboxed_runtime_smoke_command(
        python_executable=virtual_python,
        entry_point=tmp_path / "smoke.py",
        repository_root=tmp_path / "repository",
        storage_volume=tmp_path / "volume",
    )

    assert command[3] == str(virtual_python)
    assert command[3] != str(virtual_python.resolve())


def test_parent_accepts_only_one_clean_canonical_child_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    report = _success()
    persisted: list[MacMpsRuntimeSmokeReportV1] = []

    def persist(value: MacMpsRuntimeSmokeReportV1, **_kwargs: object) -> Path:
        persisted.append(value)
        return tmp_path / "report.json"

    monkeypatch.setattr(
        "warehouse_vpc.modeling.real_smoke.subprocess.run",
        lambda *_args, **_kwargs: subprocess.CompletedProcess(
            args=[], returncode=0, stdout=report.canonical_bytes(), stderr=b""
        ),
    )
    monkeypatch.setattr(
        "warehouse_vpc.modeling.real_smoke.persist_runtime_smoke_report",
        persist,
    )
    monkeypatch.setattr(
        "warehouse_vpc.modeling.real_smoke.runtime_smoke_runner_digest",
        lambda _root: "b" * 64,
    )

    actual = run_sandboxed_runtime_smoke(
        python_executable=tmp_path / "python",
        entry_point=tmp_path / "smoke.py",
        repository_root=tmp_path / "repository",
        storage_volume=tmp_path / "volume",
    )

    assert actual == report
    assert persisted == [report]


def test_parent_redacts_all_child_failure_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret = b"private/path/that/must/not/escape"
    persisted: list[MacMpsRuntimeSmokeReportV1] = []

    def persist(value: MacMpsRuntimeSmokeReportV1, **_kwargs: object) -> Path:
        persisted.append(value)
        return tmp_path / "report.json"

    monkeypatch.setattr(
        "warehouse_vpc.modeling.real_smoke.subprocess.run",
        lambda *_args, **_kwargs: subprocess.CompletedProcess(
            args=[], returncode=1, stdout=secret, stderr=secret
        ),
    )
    monkeypatch.setattr(
        "warehouse_vpc.modeling.real_smoke.persist_runtime_smoke_report",
        persist,
    )
    monkeypatch.setattr(
        "warehouse_vpc.modeling.real_smoke.runtime_smoke_runner_digest",
        lambda _root: "b" * 64,
    )

    report = run_sandboxed_runtime_smoke(
        python_executable=tmp_path / "python",
        entry_point=tmp_path / "smoke.py",
        repository_root=tmp_path / "repository",
        storage_volume=tmp_path / "volume",
    )

    assert report.failure_code is RuntimeSmokeFailureCode.SANDBOX_EXECUTION_FAILED
    assert secret not in report.canonical_bytes()
    assert persisted == [report]


def test_parent_rejects_success_from_different_runner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    report = _success().model_copy(update={"runner_bundle_sha256": "c" * 64})
    persisted: list[MacMpsRuntimeSmokeReportV1] = []

    def persist(value: MacMpsRuntimeSmokeReportV1, **_kwargs: object) -> Path:
        persisted.append(value)
        return tmp_path / "report.json"

    monkeypatch.setattr(
        "warehouse_vpc.modeling.real_smoke.subprocess.run",
        lambda *_args, **_kwargs: subprocess.CompletedProcess(
            args=[], returncode=0, stdout=report.canonical_bytes(), stderr=b""
        ),
    )
    monkeypatch.setattr(
        "warehouse_vpc.modeling.real_smoke.persist_runtime_smoke_report",
        persist,
    )
    monkeypatch.setattr(
        "warehouse_vpc.modeling.real_smoke.runtime_smoke_runner_digest",
        lambda _root: "b" * 64,
    )

    actual = run_sandboxed_runtime_smoke(
        python_executable=tmp_path / "python",
        entry_point=tmp_path / "smoke.py",
        repository_root=tmp_path / "repository",
        storage_volume=tmp_path / "volume",
    )

    assert actual.failure_code is RuntimeSmokeFailureCode.SANDBOX_EXECUTION_FAILED
    assert persisted == [actual]


def test_runner_digest_changes_with_execution_source(tmp_path: Path) -> None:
    relative_paths = (
        "scripts/phase4_mac_mps_smoke.py",
        "src/warehouse_vpc/modeling/annotations.py",
        "src/warehouse_vpc/modeling/intake.py",
        "src/warehouse_vpc/modeling/real_smoke.py",
        "src/warehouse_vpc/modeling/source_adapters.py",
    )
    for relative in relative_paths:
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(relative)

    before = runtime_smoke_runner_digest(tmp_path)
    (tmp_path / relative_paths[-1]).write_text("changed")

    assert runtime_smoke_runner_digest(tmp_path) != before


def test_report_persistence_is_owner_only_and_idempotent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runs = tmp_path / "runs"
    runs.mkdir(mode=0o700)
    monkeypatch.setattr(
        "warehouse_vpc.modeling.real_smoke.open_modeling_workspace",
        lambda *_args, **_kwargs: SimpleNamespace(runs=runs),
    )

    destination = persist_runtime_smoke_report(
        _success(), repository_root=tmp_path, storage_volume=tmp_path
    )
    repeated = persist_runtime_smoke_report(
        _success(), repository_root=tmp_path, storage_volume=tmp_path
    )

    assert repeated == destination
    assert destination.read_bytes() == _success().canonical_bytes()
    assert os.stat(destination).st_mode & 0o777 == 0o600
    assert not tuple(destination.parent.glob(".report-*.tmp"))


def test_real_smoke_has_no_top_level_framework_or_network_import() -> None:
    module = Path(__file__).parents[2] / "src/warehouse_vpc/modeling/real_smoke.py"
    tree = ast.parse(module.read_text(encoding="utf-8"))
    top_level_imports = {
        alias.name.split(".")[0]
        for node in tree.body
        if isinstance(node, ast.Import)
        for alias in node.names
    }
    top_level_imports.update(
        node.module.split(".")[0]
        for node in tree.body
        if isinstance(node, ast.ImportFrom) and node.module is not None
    )

    assert not top_level_imports.intersection(
        {"boto3", "httpx", "requests", "socket", "torch", "ultralytics", "urllib"}
    )
