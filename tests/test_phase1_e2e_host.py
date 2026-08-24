from __future__ import annotations

from pathlib import Path

import pytest

from scripts.phase1_e2e_host import (
    _child_environment,
    _editable_visibility_paths,
    _phase0_commands,
    _retain_runtime_diagnostic,
    _runtime_commands,
    _under_build,
)


def test_e2e_host_visibility_repair_targets_only_its_editable_package_chain(tmp_path: Path) -> None:
    executable = tmp_path / ".venv" / "bin" / "python"

    assert _editable_visibility_paths(executable, major=3, minor=12) == (
        tmp_path / ".venv",
        tmp_path / ".venv" / "lib",
        tmp_path / ".venv" / "lib" / "python3.12",
        tmp_path / ".venv" / "lib" / "python3.12" / "site-packages",
        tmp_path / ".venv" / "lib" / "python3.12" / "site-packages" / "_editable_impl_warehouse_vpc.pth",
    )


def test_e2e_host_child_environment_prepends_only_the_checkout_source(tmp_path: Path) -> None:
    assert _child_environment(tmp_path, {"PYTHONPATH": "/existing", "SAFE": "value"}) == {
        "PYTHONPATH": f"{tmp_path / 'src'}:/existing",
        "SAFE": "value",
    }


def test_e2e_host_plan_keeps_every_phase0_write_under_the_private_run_root(tmp_path: Path) -> None:
    repository = tmp_path
    (repository / "config").mkdir()
    run_root = repository / "build" / "phase1-e2e" / "run"
    commands = _phase0_commands(repository, run_root)

    assert [command.name for command in commands] == [
        "layer-1-smoke",
        "layer-2-ingestion",
        "layer-3-inference",
        "layer-4-zone",
        "layer-5-vpd",
        "layer-6-evidence",
        "layer-9-recorded-agent",
        "layer-7-review",
        "layer-8-report",
    ]
    flattened = " ".join(argument for command in commands for argument in command.arguments)
    assert str(run_root / "zone-overlay.jpg") in flattened
    assert str(run_root / "recorded-video.db") in flattened
    assert str(run_root / "recorded-events") in flattened
    assert commands[-2].input_text == "1\n\nn\n"


def test_e2e_host_retains_the_runtime_diagnostic_outside_the_uninstalled_root(tmp_path: Path) -> None:
    run_root = tmp_path / "build" / "phase1-e2e" / "run"
    runtime_root = run_root / "runtime"
    source = runtime_root / "diagnostics" / "p1-042.zip"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"safe diagnostic")

    retained = _retain_runtime_diagnostic(runtime_root=runtime_root, run_root=run_root)

    assert retained == run_root / "runtime-diagnostic.zip"
    assert retained.read_bytes() == b"safe diagnostic"


def test_e2e_host_fails_closed_when_runtime_diagnostics_are_missing(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="did not produce the expected archive"):
        _retain_runtime_diagnostic(
            runtime_root=tmp_path / "runtime",
            run_root=tmp_path / "run",
        )


def test_e2e_host_runtime_plan_is_unpaired_lifecycle_only(tmp_path: Path) -> None:
    repository = tmp_path
    (repository / "config").mkdir()
    runtime_root = repository / "build" / "phase1-e2e" / "run" / "runtime"

    commands = _runtime_commands(repository, runtime_root)

    assert [command.name for command in commands] == [
        "runtime-capabilities",
        "runtime-install",
        "runtime-start",
        "runtime-status",
        "runtime-diagnostics",
        "runtime-restart",
        "runtime-stop",
        "runtime-uninstall",
    ]
    assert all("pair" not in command.name for command in commands)
    assert commands[-1].arguments[-1] == "--confirm"


def test_e2e_artifact_root_rejects_paths_outside_build(tmp_path: Path) -> None:
    repository = tmp_path
    (repository / "build").mkdir()

    assert _under_build(repository / "build" / "phase1-e2e", repository) == (
        repository / "build" / "phase1-e2e"
    )
    with pytest.raises(ValueError, match="below the repository build directory"):
        _under_build(repository / "outside", repository)
