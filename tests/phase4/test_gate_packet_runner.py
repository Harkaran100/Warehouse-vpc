from __future__ import annotations

import os
from pathlib import Path

import pytest

from warehouse_vpc.modeling import gate_packet_runner
from warehouse_vpc.modeling.final_data_disposition import _current_p4_013_disposition_template
from warehouse_vpc.modeling.gate_packet import build_proposed_p4_014_gate_packet
from warehouse_vpc.modeling.intake import ModelingWorkspace
from warehouse_vpc.modeling.training import development_task_gate_thresholds

_P4_013_RUNNER = "6e0c4de971c00a7454d86eab03b0f82e83eba4000e12ef5746ebab6b37df4644"
_P4_014_RUNNER = "e" * 64
_REPOSITORY_ROOT = Path(__file__).resolve().parents[2]


def test_approved_packet_identity_remains_replayable_from_its_bound_runner() -> None:
    approved_runner = (
        "405c2eba689b20d450ad21b52aefb2ea5278b44b76b4d3277b1c79456629a8bb"
    )

    packet = build_proposed_p4_014_gate_packet(
        _current_p4_013_disposition_template(_P4_013_RUNNER),
        gate_packet_runner_sha256=approved_runner,
    )
    assert packet.content_digest == (
        "5961711f49f468dacbc718cfec60dfe0f59d7355cfce0295899d5802e7eaa30d"
    )
    assert len(packet.canonical_bytes()) == 18_698
    projected = tuple(
        (
            item.task_id,
            item.classes,
            item.minimum_precision_basis_points,
            item.minimum_recall_basis_points,
            item.maximum_calibration_ece_basis_points,
        )
        for item in packet.task_gates
    )
    development = tuple(
        (
            item.task_id,
            item.classes,
            item.minimum_precision_basis_points,
            item.minimum_recall_basis_points,
            item.maximum_calibration_ece_basis_points,
        )
        for item in development_task_gate_thresholds()
    )
    assert development == projected


def test_runner_bundle_covers_direct_code_and_locked_dependency_inputs() -> None:
    paths = {item.as_posix() for item in gate_packet_runner._RUNNER_SOURCE_PATHS}

    assert {
        "pyproject.toml",
        "uv.lock",
        "scripts/phase4_propose_gates.py",
        "src/warehouse_vpc/contracts/canonical.py",
        "src/warehouse_vpc/contracts/envelope.py",
        "src/warehouse_vpc/contracts/model.py",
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
    } <= paths


def _workspace(root: Path, *, storage_device_id: int | None = None) -> ModelingWorkspace:
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    root.chmod(0o700)
    paths = {
        name: root / name
        for name in ("incoming", "quarantine", "admitted", "derived", "splits", "runs", "releases")
    }
    for path in paths.values():
        path.mkdir(mode=0o700)
        path.chmod(0o700)
    return ModelingWorkspace(
        repository_root=root,
        root=root,
        incoming=paths["incoming"],
        quarantine=paths["quarantine"],
        admitted=paths["admitted"],
        derived=paths["derived"],
        splits=paths["splits"],
        runs=paths["runs"],
        releases=paths["releases"],
        storage_volume=root,
        storage_device_id=(root.stat().st_dev if storage_device_id is None else storage_device_id),
    )


def _write_disposition(workspace: ModelingWorkspace) -> Path:
    report = _current_p4_013_disposition_template(_P4_013_RUNNER)
    assert report.content_digest == gate_packet_runner._P4_013_REPORT_SHA256
    directory = workspace.runs / gate_packet_runner._P4_013_DIRECTORY
    directory.mkdir(mode=0o700)
    directory.chmod(0o700)
    path = directory / f"report-{report.content_digest}.json"
    path.write_bytes(report.canonical_bytes())
    path.chmod(0o600)
    return path


def test_stable_owned_read_rejects_wrong_mode_hardlink_and_symlink(tmp_path: Path) -> None:
    source = tmp_path / "report.json"
    source.write_bytes(b"evidence")
    source.chmod(0o600)
    assert gate_packet_runner._stable_owned_bytes(
        source, expected_size=8, label="test"
    ) == b"evidence"

    source.chmod(0o640)
    with pytest.raises(gate_packet_runner.GatePacketRunnerError, match="unsafe"):
        gate_packet_runner._stable_owned_bytes(source, expected_size=8, label="test")
    source.chmod(0o600)
    alias = tmp_path / "alias.json"
    os.link(source, alias)
    with pytest.raises(gate_packet_runner.GatePacketRunnerError, match="unsafe"):
        gate_packet_runner._stable_owned_bytes(source, expected_size=8, label="test")
    source.unlink()
    alias.unlink()
    target = tmp_path / "target.json"
    target.write_bytes(b"evidence")
    target.chmod(0o600)
    source.symlink_to(target)
    with pytest.raises(gate_packet_runner.GatePacketRunnerError, match="unavailable"):
        gate_packet_runner._stable_owned_bytes(source, expected_size=8, label="test")


def test_build_and_persist_reopen_exact_current_packet(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = _workspace(tmp_path)
    _write_disposition(workspace)
    monkeypatch.setattr(gate_packet_runner, "open_modeling_workspace", lambda *_args, **_kw: workspace)
    monkeypatch.setattr(
        gate_packet_runner, "gate_packet_runner_digest", lambda _root: _P4_014_RUNNER
    )

    packet = gate_packet_runner.build_verified_proposed_p4_014_gate_packet(
        repository_root=tmp_path.resolve(strict=True), storage_volume=tmp_path.resolve(strict=True)
    )
    persisted = gate_packet_runner.persist_p4_014_gate_packet(
        packet,
        repository_root=tmp_path.resolve(strict=True),
        storage_volume=tmp_path.resolve(strict=True),
    )
    verified = gate_packet_runner.verify_p4_014_gate_packet_persistence(
        packet,
        repository_root=tmp_path.resolve(strict=True),
        storage_volume=tmp_path.resolve(strict=True),
    )

    assert persisted == verified
    assert persisted.sha256 == packet.content_digest
    assert persisted.byte_size == len(packet.canonical_bytes())
    assert persisted.path.stat().st_mode & 0o777 == 0o600
    assert persisted.path.read_bytes() == packet.canonical_bytes()


def test_build_rejects_tampered_or_permissive_disposition(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = _workspace(tmp_path)
    path = _write_disposition(workspace)
    monkeypatch.setattr(gate_packet_runner, "open_modeling_workspace", lambda *_args, **_kw: workspace)
    monkeypatch.setattr(
        gate_packet_runner, "gate_packet_runner_digest", lambda _root: _P4_014_RUNNER
    )

    payload = bytearray(path.read_bytes())
    payload[-2] = ord("0")
    path.write_bytes(payload)
    path.chmod(0o600)
    with pytest.raises(gate_packet_runner.GatePacketRunnerError):
        gate_packet_runner.build_verified_proposed_p4_014_gate_packet(
            repository_root=tmp_path.resolve(strict=True),
            storage_volume=tmp_path.resolve(strict=True),
        )

    path.write_bytes(_current_p4_013_disposition_template(_P4_013_RUNNER).canonical_bytes())
    path.chmod(0o644)
    with pytest.raises(gate_packet_runner.GatePacketRunnerError, match="unsafe"):
        gate_packet_runner.build_verified_proposed_p4_014_gate_packet(
            repository_root=tmp_path.resolve(strict=True),
            storage_volume=tmp_path.resolve(strict=True),
        )


def test_safe_run_directory_rejects_redirect_and_device_mismatch(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir(mode=0o700)
    run = workspace.runs / gate_packet_runner._P4_013_DIRECTORY
    run.symlink_to(outside, target_is_directory=True)
    with pytest.raises(gate_packet_runner.GatePacketRunnerError, match="unsafe"):
        gate_packet_runner._safe_run_directory(
            workspace,
            gate_packet_runner._P4_013_DIRECTORY,
            create=False,
            label="test",
        )

    mismatched = _workspace(
        tmp_path / "other", storage_device_id=tmp_path.stat().st_dev + 1
    )
    directory = mismatched.runs / gate_packet_runner._P4_013_DIRECTORY
    directory.mkdir(mode=0o700)
    directory.chmod(0o700)
    with pytest.raises(gate_packet_runner.GatePacketRunnerError, match="unsafe"):
        gate_packet_runner._safe_run_directory(
            mismatched,
            gate_packet_runner._P4_013_DIRECTORY,
            create=False,
            label="test",
        )
