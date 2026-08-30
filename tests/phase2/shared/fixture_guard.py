"""Reject real-source material from every Phase 2 test fixture location."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

_AWS_ACCESS_KEY = re.compile(r"\bAKIA[0-9A-Z]{16}\b")
_PRIVATE_KEY = re.compile(r"-----BEGIN (?:RSA|EC|OPENSSH) PRIVATE KEY-----")
_LIVE_SCHEMES = ("rtsp" + "://", "rtsps" + "://")
_VIDEO_SUFFIXES = frozenset({".avi", ".mkv", ".mov", ".mp4", ".mpeg", ".webm"})
_NON_NETWORK_IDENTIFIERS = frozenset({"http://www.w3.org/2000/svg"})
_TEXT_SUFFIXES = frozenset(
    {".json", ".md", ".mjs", ".py", ".ts", ".tsx", ".yaml", ".yml"}
)


def phase2_fixture_files(repository: Path) -> list[Path]:
    """Return only tracked-like Phase 2 test files, never generated run state."""

    roots = (
        repository / "tests" / "phase2",
        repository / "web" / "tests",
        repository / "infra" / "tests",
        repository / "docs" / "architecture",
        repository / "docs" / "build",
    )
    files: list[Path] = []
    for root in roots:
        if not root.is_dir():
            continue
        for path in root.rglob("*"):
            if not path.is_file():
                continue
            relative = path.relative_to(root)
            is_phase2 = (
                root.name == "phase2"
                or relative.name.startswith("phase2-")
                or relative.name.startswith("PHASE_02")
            )
            if is_phase2 and (path.suffix.lower() in _TEXT_SUFFIXES or path.suffix.lower() in _VIDEO_SUFFIXES):
                files.append(path)
    return sorted(files)


def assert_phase2_fixture_safety(repository: Path) -> None:
    """Fail before a Phase 2 test can adopt a real source or private material."""

    violations: list[str] = []
    for path in phase2_fixture_files(repository):
        if path.suffix.lower() in _VIDEO_SUFFIXES:
            violations.append(f"video fixture is prohibited: {path.relative_to(repository)}")
            continue
        text = path.read_text(encoding="utf-8")
        if any(scheme in text.lower() for scheme in _LIVE_SCHEMES):
            violations.append(f"live source URI is prohibited: {path.relative_to(repository)}")
        if _AWS_ACCESS_KEY.search(text) or _PRIVATE_KEY.search(text):
            violations.append(f"credential material is prohibited: {path.relative_to(repository)}")
        if "docs" not in path.relative_to(repository).parts:
            for value in re.findall(r"https?://[^\s\"')]+", text):
                if (
                    value not in _NON_NETWORK_IDENTIFIERS
                    and not value.startswith("http://127.0.0.1:")
                ):
                    violations.append(
                        f"non-loopback endpoint is prohibited: {path.relative_to(repository)}"
                    )
                    break
    if violations:
        pytest.fail("; ".join(violations))
