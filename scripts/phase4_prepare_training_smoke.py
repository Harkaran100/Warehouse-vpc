#!/usr/bin/env python3
"""Prepare the exact, non-authorizing P4-016 local training smoke proposal."""

from __future__ import annotations

import argparse
import os
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

from warehouse_vpc.modeling.development_training import (
    build_smoke_action,
    prepare_smoke_dataset,
)
from warehouse_vpc.modeling.intake import open_modeling_workspace


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repository-root", type=Path, required=True)
    parser.add_argument("--storage-volume", type=Path, required=True)
    return parser.parse_args()


def _git_output(repository_root: Path, *arguments: str) -> str:
    completed = subprocess.run(
        ("git", *arguments),
        cwd=repository_root,
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )
    return completed.stdout.strip()


def _require_private_directory(path: Path) -> None:
    try:
        state = path.stat(follow_symlinks=False)
    except OSError as error:
        raise SystemExit("P4-016 proposal directory is unavailable.") from error
    if (
        path.is_symlink()
        or not stat.S_ISDIR(state.st_mode)
        or state.st_uid != os.geteuid()
        or stat.S_IMODE(state.st_mode) != 0o700
    ):
        raise SystemExit("P4-016 proposal directory is unsafe.")


def main() -> int:
    arguments = _arguments()
    repository_root = arguments.repository_root.resolve(strict=True)
    storage_volume = arguments.storage_volume.resolve(strict=True)
    if _git_output(repository_root, "status", "--porcelain=v1", "--untracked-files=all"):
        raise SystemExit("P4-016 preparation requires a clean exact repository commit.")
    commit = _git_output(repository_root, "rev-parse", "HEAD")
    if len(commit) != 40:
        raise SystemExit("P4-016 repository identity is invalid.")
    workspace = open_modeling_workspace(repository_root, storage_volume=storage_volume)
    output_root = workspace.derived / f"p4-016-smoke-{commit}"
    prepared = prepare_smoke_dataset(workspace=workspace, output_root=output_root)
    action = build_smoke_action(repository_commit=commit, prepared=prepared)
    run_root = workspace.runs / "p4-016-training"
    run_root.mkdir(mode=0o700, exist_ok=True)
    run_root.chmod(0o700)
    _require_private_directory(run_root)
    destination = run_root / f"proposal-{action.content_digest}.json"
    descriptor, temporary_name = tempfile.mkstemp(prefix=".proposal-", dir=run_root)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            os.fchmod(handle.fileno(), 0o600)
            handle.write(action.canonical_bytes())
            handle.flush()
            os.fsync(handle.fileno())
        os.link(temporary, destination, follow_symlinks=False)
        temporary.unlink()
    except FileExistsError as error:
        raise SystemExit("P4-016 exact proposal already exists.") from error
    finally:
        temporary.unlink(missing_ok=True)
    sys.stdout.buffer.write(action.canonical_bytes())
    sys.stdout.buffer.write(b"\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
