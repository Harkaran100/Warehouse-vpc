"""Run the supported-host portion of the P1-042 Phase 1 foundation gate.

This runner deliberately uses the existing unpaired MPS runtime and Phase 0
recorded-video public scripts. It never opens RTSP, accepts a camera credential,
or sends continuous video. Every generated file stays under an ignored private
directory below ``build/phase1-e2e``.
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from shutil import copyfile

from warehouse_vpc.review.store import ReviewStore


@dataclass(frozen=True, slots=True)
class Command:
    name: str
    arguments: tuple[str, ...]
    input_text: str | None = None


def _repository_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _under_build(path: Path, repository: Path) -> Path:
    resolved = path.resolve()
    build = (repository / "build").resolve()
    if not resolved.is_relative_to(build):
        raise ValueError("artifact root must be below the repository build directory")
    return resolved


def _runtime_commands(repository: Path, runtime_root: Path) -> tuple[Command, ...]:
    module = ("-m", "warehouse_vpc.edge.runtime")
    common = (*module, "--root", str(runtime_root), "--detector-config", str(repository / "config/detector.json"))
    return (
        Command("runtime-capabilities", (*common, "capabilities")),
        Command("runtime-install", (*common, "install")),
        Command("runtime-start", (*common, "start")),
        Command("runtime-status", (*common, "status")),
        Command(
            "runtime-diagnostics",
            (*common, "diagnostics", "--output", str(runtime_root / "diagnostics" / "p1-042.zip")),
        ),
        Command("runtime-restart", (*common, "restart")),
        Command("runtime-stop", (*common, "stop")),
        Command("runtime-uninstall", (*common, "uninstall", "--confirm")),
    )


def _phase0_commands(repository: Path, run_root: Path) -> tuple[Command, ...]:
    scripts = repository / "scripts"
    database = run_root / "recorded-video.db"
    events = run_root / "recorded-events"
    evidence_database = run_root / "evidence.db"
    return (
        Command("layer-1-smoke", (str(scripts / "smoke_test.py"),)),
        Command("layer-2-ingestion", (str(scripts / "ingest_test.py"),)),
        Command("layer-3-inference", (str(scripts / "inference_test.py"),)),
        Command("layer-4-zone", (str(scripts / "zone_test.py"), "--output", str(run_root / "zone-overlay.jpg"))),
        Command("layer-5-vpd", (str(scripts / "vpd_test.py"),)),
        Command(
            "layer-6-evidence",
            (str(scripts / "evidence_test.py"), "--db", str(evidence_database), "--output-dir", str(run_root / "evidence")),
        ),
        Command(
            "layer-9-recorded-agent",
            (
                str(scripts / "agent.py"),
                "--clips",
                str(repository / "data/clips/sample.mp4"),
                "--camera-id",
                "sample",
                "--wall-start",
                "2026-08-03T09:00:00-04:00",
                "--db",
                str(database),
                "--events-dir",
                str(events),
                "--edge-state-dir",
                str(run_root / "edge-state"),
            ),
        ),
        Command(
            "layer-7-review",
            (str(scripts / "review.py"), "--db", str(database), "--reviewer", "p1-042"),
            "1\n\nn\n",
        ),
        Command("layer-8-report", (str(scripts / "report.py"), "--db", str(database))),
    )


def _editable_visibility_paths(executable: Path, *, major: int, minor: int) -> tuple[Path, ...]:
    """Return the exact editable-package path chain that macOS may hide."""

    environment = executable.absolute().parent.parent
    library = environment / "lib"
    python_library = library / f"python{major}.{minor}"
    site_packages = python_library / "site-packages"
    editable_path = site_packages / "_editable_impl_warehouse_vpc.pth"
    return environment, library, python_library, site_packages, editable_path


def _repair_python_visibility() -> None:
    """Keep the editable package visible to every macOS child Python process."""

    if sys.platform != "darwin":
        return
    subprocess.run(
        [
            "chflags",
            "nohidden",
            *(str(path) for path in _editable_visibility_paths(
                Path(sys.executable), major=sys.version_info.major, minor=sys.version_info.minor
            )),
        ],
        check=True,
    )


def _child_environment(repository: Path, inherited: Mapping[str, str]) -> dict[str, str]:
    """Make this source checkout importable to its own local Python children."""

    environment = dict(inherited)
    source = str(repository / "src")
    existing = environment.get("PYTHONPATH")
    environment["PYTHONPATH"] = source if not existing else f"{source}{os.pathsep}{existing}"
    return environment


def _run(command: Command, *, repository: Path) -> None:
    print(f"P1-042: {command.name}", flush=True)
    _repair_python_visibility()
    subprocess.run(
        [sys.executable, *command.arguments],
        cwd=repository,
        input=command.input_text,
        text=True,
        check=True,
        env=_child_environment(repository, os.environ),
    )


def _validate_recorded_video_result(database: Path) -> None:
    with sqlite3.connect(database) as connection:
        integrity = connection.execute("PRAGMA integrity_check").fetchone()
    if integrity != ("ok",):
        raise RuntimeError("recorded-video database integrity check failed")
    store = ReviewStore(database)
    try:
        summary = store.summary()
    finally:
        store.close()
    if summary["total"] < 1 or summary["reviewed"] < 1 or summary["correct"] < 1:
        raise RuntimeError("recorded-video review/report path did not retain one reviewed event")


def _retain_runtime_diagnostic(*, runtime_root: Path, run_root: Path) -> Path:
    source = runtime_root / "diagnostics" / "p1-042.zip"
    destination = run_root / "runtime-diagnostic.zip"
    if not source.is_file():
        raise RuntimeError("runtime diagnostics did not produce the expected archive")
    copyfile(source, destination)
    return destination


def run(*, artifact_root: Path) -> Path:
    repository = _repository_root()
    root = _under_build(artifact_root, repository)
    root.mkdir(parents=True, exist_ok=True)
    os.chmod(root, 0o700)
    run_root = Path(tempfile.mkdtemp(prefix="p1-042-", dir=root))
    runtime_root = run_root / "runtime"
    completed: list[str] = []
    try:
        for command in _runtime_commands(repository, runtime_root):
            _run(command, repository=repository)
            completed.append(command.name)
            if command.name == "runtime-diagnostics":
                _retain_runtime_diagnostic(runtime_root=runtime_root, run_root=run_root)
        for command in _phase0_commands(repository, run_root):
            _run(command, repository=repository)
            completed.append(command.name)
        _validate_recorded_video_result(run_root / "recorded-video.db")
        summary = {
            "schema_version": 1,
            "gate": "P1-042",
            "continuous_video_transfer": False,
            "host": {"platform": sys.platform, "python": sys.version.split()[0]},
            "completed": completed,
            "recorded_video_database": "recorded-video.db",
            "runtime_diagnostic": "runtime-diagnostic.zip",
        }
        (run_root / "summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
        print(f"P1-042 supported-host evidence: {run_root}")
        return run_root
    finally:
        if runtime_root.exists():
            for command in (
                Command(
                    "runtime-cleanup-stop",
                    ("-m", "warehouse_vpc.edge.runtime", "--root", str(runtime_root), "stop"),
                ),
                Command(
                    "runtime-cleanup-uninstall",
                    ("-m", "warehouse_vpc.edge.runtime", "--root", str(runtime_root), "uninstall", "--confirm"),
                ),
            ):
                try:
                    _run(command, repository=repository)
                except subprocess.CalledProcessError:
                    pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--artifact-root",
        default="build/phase1-e2e",
        help="ignored evidence parent below build/ (default: build/phase1-e2e)",
    )
    args = parser.parse_args(argv)
    try:
        run(artifact_root=Path(args.artifact_root))
    except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as error:
        print(f"P1-042 failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
