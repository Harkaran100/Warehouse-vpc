from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

import scripts.scan_repository_secrets as scanner
from scripts.scan_repository_secrets import (
    GITLEAKS_IMAGE,
    gitleaks_self_test,
    run_gitleaks,
    scan_generated_artifacts,
    scan_repository,
)


def _initialize_repository(root: Path) -> None:
    subprocess.run(["git", "init", "--quiet"], cwd=root, check=True)
    (root / "committed.txt").write_text("safe\n")
    subprocess.run(["git", "add", "committed.txt"], cwd=root, check=True)
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=synthetic",
            "-c",
            "user.email=synthetic@example.test",
            "commit",
            "--quiet",
            "-m",
            "synthetic baseline",
        ],
        cwd=root,
        check=True,
    )


def _write_generated(root: Path) -> None:
    next_output = root / "web/.next"
    next_output.mkdir(parents=True)
    (next_output / "BUILD_ID").write_text("controlled-build")
    (next_output / "bundle.js").write_text("safe")
    export = root / "web/out"
    export.mkdir(parents=True)
    (export / "index.html").write_text("<html></html>")
    cdk = root / "infra/cdk.out"
    cdk.mkdir(parents=True)
    (cdk / "manifest.json").write_text("{}")
    reports = root / "build/reports"
    reports.mkdir(parents=True)
    (reports / "pytest.xml").write_text("<testsuites/>")


def test_repository_scanner_materializes_head_index_and_worktree(tmp_path: Path) -> None:
    _initialize_repository(tmp_path)
    (tmp_path / "committed.txt").write_text("candidate-safe\n")
    (tmp_path / "untracked.txt").write_text("also-safe\n")

    observed: set[str] = set()

    def fake_gitleaks(scan_root: Path) -> int:
        observed.update(
            path.relative_to(scan_root).as_posix()
            for path in scan_root.rglob("*")
            if path.is_file()
        )
        return 0

    report = scan_repository(tmp_path, gitleaks_runner=fake_gitleaks)
    assert report.scope_count == 3
    assert observed == {
        "head/committed.txt",
        "index/committed.txt",
        "worktree/committed.txt",
        "worktree/untracked.txt",
    }


def test_repository_scanner_rejects_candidate_symlink(tmp_path: Path) -> None:
    _initialize_repository(tmp_path)
    target = tmp_path / "target.txt"
    target.write_text("safe")
    (tmp_path / "candidate-link").symlink_to(target)
    with pytest.raises(ValueError, match="symbolic link"):
        scan_repository(tmp_path, gitleaks_runner=lambda _root: 0)


@pytest.mark.parametrize(
    ("missing", "expected"),
    [
        (Path("web/.next"), "web/.next"),
        (Path("web/out"), "web/out"),
        (Path("infra/cdk.out"), "infra/cdk.out"),
        (Path("build/reports"), "build/reports"),
    ],
)
def test_each_required_generated_output_must_exist_independently(
    tmp_path: Path, missing: Path, expected: str
) -> None:
    _write_generated(tmp_path)
    directory = tmp_path / missing
    for path in sorted(directory.rglob("*"), reverse=True):
        if path.is_file():
            path.unlink()
        else:
            path.rmdir()
    directory.rmdir()
    with pytest.raises(ValueError, match=expected.replace(".", r"\.")):
        scan_generated_artifacts(tmp_path, gitleaks_runner=lambda _root: 0)


@pytest.mark.parametrize(
    "marker",
    [Path("web/.next/BUILD_ID"), Path("web/out/index.html"), Path("infra/cdk.out/manifest.json")],
)
def test_each_required_generated_marker_must_be_nonempty(tmp_path: Path, marker: Path) -> None:
    _write_generated(tmp_path)
    (tmp_path / marker).write_text("")
    with pytest.raises(ValueError, match="missing or empty"):
        scan_generated_artifacts(tmp_path, gitleaks_runner=lambda _root: 0)


def test_required_test_report_must_be_nonempty(tmp_path: Path) -> None:
    _write_generated(tmp_path)
    (tmp_path / "build/reports/pytest.xml").write_text("")
    with pytest.raises(ValueError, match="missing or empty"):
        scan_generated_artifacts(tmp_path, gitleaks_runner=lambda _root: 0)


def test_generated_scanner_supports_ci_groups_and_rejects_symlinks(tmp_path: Path) -> None:
    _write_generated(tmp_path)
    observed: list[str] = []

    def fake_gitleaks(scan_root: Path) -> int:
        observed.extend(
            path.relative_to(scan_root).as_posix()
            for path in scan_root.rglob("*")
            if path.is_file()
        )
        return 0

    report = scan_generated_artifacts(
        tmp_path, groups=("web", "infra"), gitleaks_runner=fake_gitleaks
    )
    assert report.scope_count == 3
    assert "build/reports/pytest.xml" not in observed

    target = tmp_path / "target.txt"
    target.write_text("safe")
    (tmp_path / "web/out/linked.txt").symlink_to(target)
    with pytest.raises(ValueError, match="symbolic link"):
        scan_generated_artifacts(tmp_path, groups=("web",), gitleaks_runner=lambda _root: 0)


def test_generated_scanner_enforces_collection_bounds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_generated(tmp_path)
    monkeypatch.setattr(scanner, "MAX_FILES", 0)
    with pytest.raises(ValueError, match="file-count bound"):
        scan_generated_artifacts(tmp_path, gitleaks_runner=lambda _root: 0)


def test_controlled_self_test_uses_camel_case_aws_and_bracket_tilde_password() -> None:
    observed: list[bytes] = []

    def fake_gitleaks(scan_root: Path) -> int:
        observed.append(next(scan_root.iterdir()).read_bytes())
        return 1

    assert gitleaks_self_test(gitleaks_runner=fake_gitleaks) == 2
    combined = b"".join(observed)
    assert b"awsSecretAccessKey" in combined
    assert b"password[pilot]" in combined
    assert b"~" in combined


def test_official_gitleaks_command_is_immutable_hardened_and_redacted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "input.txt").write_text("safe")
    observed: list[str] = []

    def fake_run(command: list[str], **_kwargs: object) -> subprocess.CompletedProcess[bytes]:
        nonlocal observed
        observed = command
        _gitleaks_report_path(command).write_bytes(b"[]")
        return subprocess.CompletedProcess(command, 0, b"", b"")

    monkeypatch.setattr(subprocess, "run", fake_run)
    assert run_gitleaks(tmp_path) == 0
    assert GITLEAKS_IMAGE in observed
    assert "--network=none" in observed
    assert "--read-only" in observed
    assert "--cap-drop=ALL" in observed
    assert "--redact=100" in observed
    assert "--config=/config/gitleaks.toml" in observed
    assert "--report-path=/report/findings.json" in observed
    assert sum(value.endswith(":/report:rw") for value in observed) == 1


def _gitleaks_report_path(command: list[str]) -> Path:
    mount = next(value for value in command if value.endswith(":/report:rw"))
    return Path(mount.removesuffix(":/report:rw")) / "findings.json"


def _gitleaks_protocol_result(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    returncode: int,
    report: object | None,
    stderr: bytes = b"withheld",
) -> int:
    (tmp_path / "input.txt").write_text("safe")

    def fake_run(command: list[str], **_kwargs: object) -> subprocess.CompletedProcess[bytes]:
        if report is not None:
            _gitleaks_report_path(command).write_bytes(json.dumps(report).encode())
        return subprocess.CompletedProcess(command, returncode, b"withheld", stderr)

    monkeypatch.setattr(subprocess, "run", fake_run)
    return run_gitleaks(tmp_path)


_VALID_CONTROLLED_FINDING = {
    "RuleID": "controlled-rule",
    "File": "/scan/controlled.txt",
    "StartLine": 1,
    "Secret": "controlled-private-value",
}


@pytest.mark.parametrize(
    ("returncode", "report", "expected"),
    [
        (0, [], 0),
        (1, [_VALID_CONTROLLED_FINDING], 1),
    ],
)
def test_gitleaks_exit_and_report_protocol_accepts_only_consistent_pairs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    returncode: int,
    report: object,
    expected: int,
) -> None:
    assert (
        _gitleaks_protocol_result(
            tmp_path,
            monkeypatch,
            returncode=returncode,
            report=report,
        )
        == expected
    )


@pytest.mark.parametrize(
    ("returncode", "report"),
    [
        (0, [_VALID_CONTROLLED_FINDING]),
        (1, []),
        (2, []),
        (1, [{}]),
        (1, [{"RuleID": "controlled", "File": "/scan/file", "StartLine": 0}]),
    ],
)
def test_gitleaks_exit_and_report_protocol_rejects_every_mismatch(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    returncode: int,
    report: object,
) -> None:
    with pytest.raises(RuntimeError) as captured:
        _gitleaks_protocol_result(
            tmp_path,
            monkeypatch,
            returncode=returncode,
            report=report,
        )
    assert "controlled-private-value" not in str(captured.value)
    assert "/scan/controlled.txt" not in str(captured.value)


@pytest.mark.parametrize(
    ("returncode", "stderr", "expected"),
    [
        (0, b"withheld", "exited without producing a report \\(exit status 0\\)"),
        (1, b"ERR Failed to load config error=withheld", "configuration was invalid"),
        (1, b"ERR failed to write report error=withheld", "could not write its report"),
    ],
)
def test_gitleaks_exit_and_report_protocol_safely_classifies_a_missing_report(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    returncode: int,
    stderr: bytes,
    expected: str,
) -> None:
    with pytest.raises(RuntimeError, match=expected) as captured:
        _gitleaks_protocol_result(
            tmp_path,
            monkeypatch,
            returncode=returncode,
            report=None,
            stderr=stderr,
        )
    assert "withheld" not in str(captured.value)


def test_nonempty_finding_report_fails_cli_without_disclosing_details(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def finding_report(_root: Path) -> scanner.GitleaksScanReport:
        return scanner.GitleaksScanReport(3, 1, 1, 1)

    monkeypatch.setattr(scanner, "scan_repository", finding_report)
    monkeypatch.setattr(sys, "argv", ["scan_repository_secrets.py", "--root", str(tmp_path)])

    assert scanner.main() == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "1 potential secrets; details withheld" in captured.err
    assert "controlled-private-value" not in captured.err
