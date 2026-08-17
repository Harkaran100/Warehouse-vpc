"""P1-018 development-host runtime lifecycle and boundary coverage."""

from __future__ import annotations

import json
import os
import platform
import secrets
import stat
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from warehouse_vpc.edge import runtime


def _supported_report() -> runtime.RuntimeCapabilityReport:
    return runtime.RuntimeCapabilityReport(
        platform="Darwin",
        architecture="arm64",
        software_version="0.1.0",
        python_version="3.12.0",
        torch_version="2.0.0",
        mps_built=True,
        mps_available=True,
        mps_execution_verified=True,
        configured_device="mps",
        supported=True,
        reasons=(),
    )


def test_install_status_diagnostics_and_uninstall_stay_inside_private_runtime_root(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = tmp_path / "runtime"
    monkeypatch.setattr(runtime, "capability_report", lambda _config: _supported_report())

    paths = runtime.install_runtime(root)
    assert {entry.name for entry in root.iterdir()} == {
        "runtime.json",
        "state",
        "logs",
        "diagnostics",
        "run",
    }
    assert stat.S_IMODE(os.lstat(root).st_mode) == 0o700
    assert stat.S_IMODE(os.lstat(paths.marker_path).st_mode) == 0o600

    status = runtime.runtime_status(root)
    assert status["pairing_state"] == "UNPAIRED"
    assert status["running"] is False
    assert status["capability"] == _supported_report().__dict__

    package = runtime.create_runtime_diagnostics(root)
    assert package.parent == root / "diagnostics"
    with zipfile.ZipFile(package) as archive:
        entries = [json.loads(archive.read(name)) for name in archive.namelist()]
    assert all("/" not in json.dumps(entry) for entry in entries)
    assert {entry["runtime_state"] for entry in entries} == {"ready", "supported", "unpaired"}

    with pytest.raises(runtime.RuntimeErrorBoundary, match="explicit confirmation"):
        runtime.uninstall_runtime(root, confirmed=False)
    runtime.uninstall_runtime(root, confirmed=True)
    assert not root.exists()


def test_status_start_and_uninstall_never_create_or_adopt_an_unowned_root(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    missing = tmp_path / "missing"
    monkeypatch.setattr(runtime, "capability_report", lambda _config: _supported_report())

    with pytest.raises(runtime.RuntimeErrorBoundary, match="does not exist"):
        runtime.runtime_status(missing)
    assert not missing.exists()
    with pytest.raises(runtime.RuntimeErrorBoundary, match="does not exist"):
        runtime.start_runtime(missing)
    assert not missing.exists()
    with pytest.raises(runtime.RuntimeErrorBoundary, match="does not exist"):
        runtime.uninstall_runtime(missing, confirmed=True)
    assert not missing.exists()

    unowned = tmp_path / "unowned"
    unowned.mkdir(mode=0o700)
    sentinel = unowned / "keep"
    sentinel.write_text("do not delete", encoding="utf-8")
    with pytest.raises(runtime.RuntimeErrorBoundary, match="non-empty unowned"):
        runtime.install_runtime(unowned)
    assert sentinel.read_text(encoding="utf-8") == "do not delete"


def test_runtime_refuses_unexpected_content_or_symbolic_links_during_removal(tmp_path: Path) -> None:
    root = tmp_path / "runtime"
    runtime.install_runtime(root)
    unexpected = root / "unrelated"
    unexpected.write_text("keep", encoding="utf-8")
    with pytest.raises(runtime.RuntimeErrorBoundary, match="unexpected layout"):
        runtime.uninstall_runtime(root, confirmed=True)
    assert unexpected.read_text(encoding="utf-8") == "keep"

    unexpected.unlink()
    outside = tmp_path / "outside"
    outside.mkdir(mode=0o700)
    (root / "logs" / "link").symlink_to(outside, target_is_directory=True)
    with pytest.raises(runtime.RuntimeErrorBoundary, match="symbolic links"):
        runtime.uninstall_runtime(root, confirmed=True)
    assert outside.exists()


def test_mps_gate_reports_a_non_mps_detector_configuration_without_fallback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    detector_config = tmp_path / "detector.json"
    detector_config.write_text('{"device":"cpu"}', encoding="utf-8")
    import torch

    monkeypatch.setattr(platform, "system", lambda: "Darwin")
    monkeypatch.setattr(platform, "machine", lambda: "arm64")
    monkeypatch.setattr(torch.backends.mps, "is_built", lambda: True)
    monkeypatch.setattr(torch.backends.mps, "is_available", lambda: True)
    monkeypatch.setattr(torch, "empty", lambda *_args, **_kwargs: object())
    monkeypatch.setattr(torch.mps, "synchronize", lambda: None)

    report = runtime.capability_report(detector_config)

    assert report.mps_execution_verified
    assert report.configured_device == "cpu"
    assert not report.supported
    assert report.reasons == ("detector_device_not_mps",)
    with pytest.raises(runtime.RuntimeCapabilityError, match="MPS detector configuration"):
        runtime.require_supported_host(detector_config)


def test_runtime_pid_record_requires_matching_process_and_token(tmp_path: Path) -> None:
    paths = runtime.RuntimePaths.initialize(tmp_path / "runtime")
    record = runtime.RuntimePidRecord(pid=os.getpid(), token="1" * 32, started_at="2026-08-16T00:00:00Z")
    runtime._write_pid(paths, record)

    assert not runtime._process_matches(record)
    assert not runtime.stop_runtime(paths.root)
    assert not paths.pid_path.exists()


def test_background_runtime_passes_global_cli_arguments_before_serve(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = tmp_path / "runtime"
    runtime.install_runtime(root)
    commands: list[list[str]] = []

    class _FakeProcess:
        pid = 4321

        def poll(self) -> None:
            return None

    monkeypatch.setattr(runtime, "require_supported_host", lambda _config: _supported_report())
    def spawn(command: list[str], **_kwargs: object) -> _FakeProcess:
        commands.append(command)
        return _FakeProcess()

    monkeypatch.setattr(subprocess, "Popen", spawn)
    token = "2" * 32
    records = iter((None, runtime.RuntimePidRecord(4321, token, "2026-08-16T00:00:00Z")))
    monkeypatch.setattr(runtime, "_read_pid", lambda _paths: next(records))
    monkeypatch.setattr(secrets, "token_hex", lambda _bytes: token)

    started = runtime.start_runtime(root)

    assert started.token == token
    assert commands == [
        [
            sys.executable,
            "-m",
            "warehouse_vpc.edge.runtime",
            "--root",
            str(root.absolute()),
            "--detector-config",
            "config/detector.json",
            "serve",
            "--token",
            token,
        ]
    ]


def test_capability_report_keeps_invalid_detector_configuration_explicit(tmp_path: Path) -> None:
    invalid = tmp_path / "invalid.json"
    invalid.write_text("not json", encoding="utf-8")

    report = runtime.capability_report(invalid)

    assert report.configured_device is None
    assert "detector_config_invalid" in report.reasons
