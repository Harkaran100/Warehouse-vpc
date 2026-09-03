"""Fail-closed secret scanning through the pinned official Gitleaks container."""

from __future__ import annotations

import argparse
import json
import os
import stat
import subprocess
import sys
import tempfile
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

GITLEAKS_IMAGE = (
    "zricethezav/gitleaks:v8.29.1@"
    "sha256:aa036a2f4bdfe3cc3c55fa4326308efabb4a6be498c883c864fd1d0d5585438a"
)
GITLEAKS_CONFIG = Path(__file__).resolve().parents[1] / ".gitleaks.toml"
MAX_FILE_BYTES = 64 * 1024 * 1024
MAX_TOTAL_BYTES = 256 * 1024 * 1024
MAX_FILES = 20_000
MODELING_WORKSPACE = Path("data/modeling")
MODELING_WORKSPACE_DIRECTORIES = frozenset(
    {"incoming", "quarantine", "admitted", "derived", "splits", "runs", "releases"}
)


@dataclass(frozen=True, slots=True)
class RequiredOutput:
    directory: Path
    marker: Path | None = None
    glob: str | None = None


GENERATED_GROUPS: dict[str, tuple[RequiredOutput, ...]] = {
    "web": (
        RequiredOutput(Path("web/.next"), marker=Path("BUILD_ID")),
        RequiredOutput(Path("web/out"), marker=Path("index.html")),
    ),
    "infra": (RequiredOutput(Path("infra/cdk.out"), marker=Path("manifest.json")),),
    "reports": (RequiredOutput(Path("build/reports"), glob="*.xml"),),
}


@dataclass(frozen=True, slots=True)
class GitleaksScanReport:
    scope_count: int
    file_count: int
    byte_count: int
    finding_count: int


GitleaksRunner = Callable[[Path], int]


def _missing_gitleaks_report_error(result: subprocess.CompletedProcess[bytes]) -> RuntimeError:
    """Classify a scanner failure without exposing its output or matched material."""

    output = (result.stderr or b"").lower()
    if b"failed to load config" in output or b"unable to load config" in output:
        return RuntimeError("pinned Gitleaks configuration was invalid")
    if b"failed to write report" in output or b"report path is not writable" in output:
        return RuntimeError("pinned Gitleaks could not write its report")
    return RuntimeError(
        f"pinned Gitleaks exited without producing a report (exit status {result.returncode})"
    )


def _git(root: Path, *arguments: str) -> bytes:
    result = subprocess.run(
        ["git", *arguments], cwd=root, check=False, capture_output=True, timeout=120
    )
    if result.returncode != 0:
        raise RuntimeError("git failed while collecting secret-scan inputs")
    return result.stdout


def validate_modeling_workspace_boundary(root: Path) -> None:
    """Verify Phase 4's protected workspace without scanning private contents."""

    project_marker = root / "src/warehouse_vpc/modeling"
    if not project_marker.is_dir():
        return
    data = root / "data"
    if data.is_symlink() or data.exists():
        value = data.lstat()
        if (
            data.is_symlink()
            or not stat.S_ISDIR(value.st_mode)
            or value.st_uid != os.geteuid()
            or stat.S_IMODE(value.st_mode) & 0o022
        ):
            raise ValueError("protected modeling workspace parent is unsafe")
    workspace = root / MODELING_WORKSPACE
    if workspace.is_symlink() or workspace.exists():
        value = workspace.lstat()
        if (
            workspace.is_symlink()
            or not stat.S_ISDIR(value.st_mode)
            or value.st_uid != os.geteuid()
            or stat.S_IMODE(value.st_mode) != 0o700
        ):
            raise ValueError("protected modeling workspace boundary is unsafe")
        observed: set[str] = set()
        try:
            with os.scandir(workspace) as entries:
                for entry in entries:
                    if entry.name not in MODELING_WORKSPACE_DIRECTORIES:
                        raise ValueError("protected modeling workspace layout is unsafe")
                    observed.add(entry.name)
            if observed != MODELING_WORKSPACE_DIRECTORIES:
                raise ValueError("protected modeling workspace layout is incomplete")
            for name in MODELING_WORKSPACE_DIRECTORIES:
                directory = workspace / name
                child = directory.lstat()
                if (
                    directory.is_symlink()
                    or not stat.S_ISDIR(child.st_mode)
                    or child.st_uid != os.geteuid()
                    or stat.S_IMODE(child.st_mode) != 0o700
                ):
                    raise ValueError("protected modeling workspace child is unsafe")
        except OSError as error:
            raise ValueError("protected modeling workspace layout is unsafe") from error
    probes = (
        MODELING_WORKSPACE / ".security-boundary-check",
        *(
            MODELING_WORKSPACE / name / ".security-boundary-check"
            for name in MODELING_WORKSPACE_DIRECTORIES
        ),
    )
    for probe in probes:
        _git(root, "check-ignore", "--no-index", "--", probe.as_posix())
    if _git(root, "ls-files", "-z", "--", MODELING_WORKSPACE.as_posix()):
        raise ValueError("protected modeling workspace contains tracked content")
    if _git(
        root,
        "ls-files",
        "-z",
        "--others",
        "--exclude-standard",
        "--",
        MODELING_WORKSPACE.as_posix(),
    ):
        raise ValueError("protected modeling workspace contains unignored content")


def _relative_path(raw: bytes) -> Path:
    try:
        decoded = raw.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ValueError("repository contains a non-UTF-8 path") from error
    pure = PurePosixPath(decoded)
    if pure.is_absolute() or not pure.parts or ".." in pure.parts:
        raise ValueError("repository contains an unsafe path")
    return Path(*pure.parts)


def _bounded_write(destination: Path, content: bytes, state: list[int]) -> None:
    if len(content) > MAX_FILE_BYTES:
        raise ValueError("secret-scan input exceeds the per-file bound")
    state[0] += 1
    state[1] += len(content)
    if state[0] > MAX_FILES:
        raise ValueError("secret-scan input exceeds the file-count bound")
    if state[1] > MAX_TOTAL_BYTES:
        raise ValueError("secret-scan input exceeds the total-byte bound")
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(content)


def _git_paths(root: Path, *arguments: str) -> list[Path]:
    return [_relative_path(item) for item in _git(root, *arguments).split(b"\0") if item]


def _materialize_repository(root: Path, destination: Path) -> tuple[int, int, int]:
    if not (root / ".git").exists():
        raise RuntimeError("repository secret scan requires a Git worktree")
    state = [0, 0]
    scopes = 0

    for scope, paths, object_prefix in (
        (
            "head",
            _git_paths(root, "ls-tree", "-r", "-z", "--name-only", "HEAD"),
            "HEAD:",
        ),
        (
            "index",
            _git_paths(root, "ls-files", "-z", "--cached"),
            ":",
        ),
    ):
        scopes += 1
        for relative in paths:
            content = _git(root, "show", f"{object_prefix}{relative.as_posix()}")
            _bounded_write(destination / scope / relative, content, state)

    worktree_paths = _git_paths(
        root, "ls-files", "-z", "--cached", "--others", "--exclude-standard"
    )
    scopes += 1
    for relative in worktree_paths:
        source = root / relative
        if source.is_symlink():
            raise ValueError("repository candidate input contains a symbolic link")
        if source.is_file():
            _bounded_write(destination / "worktree" / relative, source.read_bytes(), state)
    return scopes, state[0], state[1]


def _required_outputs(groups: Sequence[str]) -> Iterable[RequiredOutput]:
    for group in groups:
        try:
            yield from GENERATED_GROUPS[group]
        except KeyError as error:
            raise ValueError(f"unknown generated-output group: {group}") from error


def _validate_required_output(root: Path, required: RequiredOutput) -> list[Path]:
    directory = root / required.directory
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError(f"required generated output is missing: {required.directory}")
    files = sorted(path for path in directory.rglob("*") if path.is_file())
    if not files:
        raise ValueError(f"required generated output is empty: {required.directory}")
    if required.marker is not None:
        marker = directory / required.marker
        if marker.is_symlink() or not marker.is_file() or marker.stat().st_size == 0:
            raise ValueError(
                f"required generated marker is missing or empty: "
                f"{required.directory / required.marker}"
            )
    if required.glob is not None:
        matches = [path for path in directory.glob(required.glob) if path.is_file()]
        if not matches or any(path.stat().st_size == 0 for path in matches):
            raise ValueError(
                f"required generated files are missing or empty: "
                f"{required.directory / required.glob}"
            )
    return files


def _materialize_generated(
    root: Path, destination: Path, groups: Sequence[str]
) -> tuple[int, int, int]:
    state = [0, 0]
    scope_count = 0
    for required in _required_outputs(groups):
        files = _validate_required_output(root, required)
        scope_count += 1
        directory = root / required.directory
        for source in files:
            relative = source.relative_to(root)
            if source.is_symlink() or any(
                parent.is_symlink() for parent in source.parents if parent != root
            ):
                raise ValueError(f"generated output contains a symbolic link: {required.directory}")
            _bounded_write(destination / relative, source.read_bytes(), state)
        if directory.is_symlink():
            raise ValueError(f"generated output contains a symbolic link: {required.directory}")
    return scope_count, state[0], state[1]


def run_gitleaks(scan_root: Path) -> int:
    """Return only a finding count; never expose scanner output or matched material."""

    if GITLEAKS_CONFIG.is_symlink() or not GITLEAKS_CONFIG.is_file():
        raise RuntimeError("reviewed Gitleaks configuration was unavailable")
    build_root = GITLEAKS_CONFIG.parent / "build"
    report_parent = build_root / "tmp"
    for directory in (build_root, report_parent):
        if directory.is_symlink() or (directory.exists() and not directory.is_dir()):
            raise RuntimeError("pinned Gitleaks report directory is unsafe")
        directory.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix="warehouse-vpc-gitleaks-report-", dir=report_parent
    ) as raw_report_root:
        report_root = Path(raw_report_root)
        report_path = report_root / "findings.json"
        command = [
            "docker",
            "run",
            "--rm",
            "--pull=missing",
            "--network=none",
            "--read-only",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            "--user=0:0",
            "--volume",
            f"{scan_root.resolve()}:/scan:ro",
            "--volume",
            f"{GITLEAKS_CONFIG.resolve()}:/config/gitleaks.toml:ro",
            "--volume",
            f"{report_root.resolve()}:/report:rw",
            GITLEAKS_IMAGE,
            "dir",
            "--config=/config/gitleaks.toml",
            "--redact=100",
            "--report-format=json",
            "--report-path=/report/findings.json",
            "--no-banner",
            "--no-color",
            f"--max-target-megabytes={MAX_FILE_BYTES // (1024 * 1024)}",
            "/scan",
        ]
        try:
            result = subprocess.run(
                command,
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                timeout=300,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise RuntimeError("pinned Gitleaks container was unavailable") from error
        if result.returncode not in {0, 1}:
            raise RuntimeError("pinned Gitleaks container failed")
        try:
            raw_report = report_path.read_bytes()
        except FileNotFoundError:
            raw_report = b""
        if not raw_report:
            raise _missing_gitleaks_report_error(result)
        try:
            report = json.loads(raw_report)
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise RuntimeError("pinned Gitleaks report was invalid") from error
        if not isinstance(report, list):
            raise RuntimeError("pinned Gitleaks report was invalid")  # noqa: TRY004
        if any(
            not isinstance(finding, dict)
            or not isinstance(finding.get("RuleID"), str)
            or not finding["RuleID"]
            or not isinstance(finding.get("File"), str)
            or not finding["File"]
            or isinstance(finding.get("StartLine"), bool)
            or not isinstance(finding.get("StartLine"), int)
            or finding["StartLine"] < 1
            for finding in report
        ):
            raise RuntimeError("pinned Gitleaks report was invalid")
        if result.returncode == 0:
            if report:
                raise RuntimeError("pinned Gitleaks result was inconsistent")
            return 0
        if not report:
            raise RuntimeError("pinned Gitleaks result was inconsistent")
        return len(report)


def scan_repository(
    root: Path, *, gitleaks_runner: GitleaksRunner = run_gitleaks
) -> GitleaksScanReport:
    validate_modeling_workspace_boundary(root)
    with tempfile.TemporaryDirectory(prefix="warehouse-vpc-repository-scan-") as raw_scan:
        scan_root = Path(raw_scan)
        scopes, files, byte_count = _materialize_repository(root, scan_root)
        findings = gitleaks_runner(scan_root)
    return GitleaksScanReport(scopes, files, byte_count, findings)


def scan_generated_artifacts(
    root: Path,
    *,
    groups: Sequence[str] = tuple(GENERATED_GROUPS),
    gitleaks_runner: GitleaksRunner = run_gitleaks,
) -> GitleaksScanReport:
    if not groups:
        raise ValueError("at least one generated-output group is required")
    validate_modeling_workspace_boundary(root)
    with tempfile.TemporaryDirectory(prefix="warehouse-vpc-generated-scan-") as raw_scan:
        scan_root = Path(raw_scan)
        scopes, files, byte_count = _materialize_generated(root, scan_root, groups)
        findings = gitleaks_runner(scan_root)
    return GitleaksScanReport(scopes, files, byte_count, findings)


def gitleaks_self_test(*, gitleaks_runner: GitleaksRunner = run_gitleaks) -> int:
    """Prove the pinned engine detects two controlled syntax variants."""

    with tempfile.TemporaryDirectory(prefix="warehouse-vpc-gitleaks-self-test-") as raw_scan:
        root = Path(raw_scan)
        aws_access_name = "aws" + "Access" + "Key" + "Id"
        aws_access_value = "AK" + "IA" + "QWERTYUIOPASDFGH"
        aws_name = "aws" + "Secret" + "Access" + "Key"
        aws_value = "aB3/" * 10
        password_name = "pass" + "word[pilot]"
        password_value = "Aq9~zK2!" + "Lm7#Np4$" + "Qr6^Ts8&"
        fixtures = {
            "aws": (f'{aws_access_name} = "{aws_access_value}"\n{aws_name} = "{aws_value}"\n'),
            "password": f'"{password_name}": "{password_value}"\n',
        }
        findings = 0
        for name, fixture in fixtures.items():
            fixture_root = root / name
            fixture_root.mkdir()
            (fixture_root / "controlled.txt").write_text(fixture)
            fixture_findings = gitleaks_runner(fixture_root)
            if fixture_findings < 1:
                raise RuntimeError(
                    f"pinned Gitleaks failed its controlled {name} detection self-test"
                )
            findings += fixture_findings
    return findings


def _selected_groups(requested: Sequence[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(requested)) if requested else tuple(GENERATED_GROUPS)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--generated", action="store_true")
    parser.add_argument(
        "--generated-group", action="append", choices=tuple(GENERATED_GROUPS), default=[]
    )
    parser.add_argument("--self-test", action="store_true")
    arguments = parser.parse_args()
    try:
        root = arguments.root.resolve()
        if arguments.self_test:
            findings = gitleaks_self_test()
            print(f"Gitleaks controlled self-test passed: {findings} detections withheld")
            return 0
        if arguments.generated_group and not arguments.generated:
            raise ValueError("--generated-group requires --generated")
        report = (
            scan_generated_artifacts(root, groups=_selected_groups(arguments.generated_group))
            if arguments.generated
            else scan_repository(root)
        )
    except (OSError, RuntimeError, ValueError) as error:
        print(f"repository secret scan unavailable: {error}", file=sys.stderr)
        return 2
    if report.finding_count:
        print(
            f"Gitleaks detected {report.finding_count} potential secrets; details withheld",
            file=sys.stderr,
        )
        return 1
    print(
        f"Gitleaks scan passed: {report.scope_count} scopes, "
        f"{report.file_count} files, {report.byte_count} bytes"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
