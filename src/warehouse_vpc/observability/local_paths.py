"""Contain local observability files beneath an explicitly approved private root."""

from __future__ import annotations

import os
import stat
from pathlib import Path


class UnsafeLocalObservabilityPath(ValueError):
    pass


def _absolute_lexical(path: Path, *, label: str) -> Path:
    if ".." in path.parts:
        raise UnsafeLocalObservabilityPath(f"{label} must not contain parent traversal")
    return path.absolute()


def _validate_existing_components(path: Path, *, final_may_be_file: bool = False) -> None:
    current = Path(path.anchor)
    parts = path.parts[1:] if path.anchor else path.parts
    for index, part in enumerate(parts):
        current /= part
        try:
            metadata = os.lstat(current)
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(metadata.st_mode):
            raise UnsafeLocalObservabilityPath(
                "approved observability path contains a symbolic link"
            )
        is_final = index == len(parts) - 1
        if not stat.S_ISDIR(metadata.st_mode) and not (
            final_may_be_file and is_final and stat.S_ISREG(metadata.st_mode)
        ):
            raise UnsafeLocalObservabilityPath(
                "approved observability path contains a non-directory component"
            )


def _approved_root(approved_root: Path) -> Path:
    root = _absolute_lexical(approved_root, label="approved observability root")
    _validate_existing_components(root)
    if not root.is_dir():
        raise UnsafeLocalObservabilityPath("approved observability root must already exist")
    if stat.S_IMODE(os.lstat(root).st_mode) & 0o022:
        raise UnsafeLocalObservabilityPath(
            "approved observability root must not be group/world writable"
        )
    return root


def _validate_private_components(root: Path, target: Path) -> None:
    current = root
    for part in target.relative_to(root).parts:
        current /= part
        try:
            metadata = os.lstat(current)
        except FileNotFoundError:
            continue
        if stat.S_ISDIR(metadata.st_mode) and stat.S_IMODE(metadata.st_mode) & 0o022:
            raise UnsafeLocalObservabilityPath(
                "approved observability path contains a group/world writable directory"
            )


def approved_private_directory(approved_root: Path, directory: Path) -> Path:
    root = _approved_root(approved_root)
    target = _absolute_lexical(directory, label="observability directory")
    try:
        target.relative_to(root)
    except ValueError as error:
        raise UnsafeLocalObservabilityPath(
            "observability directory escaped the approved root"
        ) from error

    # Inspect the complete existing path before any creation. This ensures an
    # ancestor symlink fails without creating directories through its target.
    _validate_existing_components(target)
    _validate_private_components(root, target)
    target.mkdir(mode=0o700, parents=True, exist_ok=True)
    _validate_existing_components(target)
    _validate_private_components(root, target)
    os.chmod(target, 0o700)
    return target


def approved_private_destination(approved_root: Path, destination: Path) -> Path:
    root = _approved_root(approved_root)
    target = _absolute_lexical(destination, label="observability destination")
    if not target.name or target.name in {".", ".."}:
        raise UnsafeLocalObservabilityPath("observability destination requires a filename")
    try:
        target.relative_to(root)
    except ValueError as error:
        raise UnsafeLocalObservabilityPath(
            "observability destination escaped the approved root"
        ) from error

    _validate_existing_components(target, final_may_be_file=True)
    parent = approved_private_directory(root, target.parent)
    _validate_existing_components(target, final_may_be_file=True)
    return parent / target.name
