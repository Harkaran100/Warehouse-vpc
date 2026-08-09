"""Small same-filesystem durability and atomic-publication primitives."""
from __future__ import annotations

import os
import uuid
from pathlib import Path


def durable_write_text(path: Path, text: str) -> None:
    """Write and fsync a file whose parent is not yet publicly visible."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        handle.write(text)
        handle.flush()
        os.fsync(handle.fileno())


def atomic_write_text(path: Path, text: str) -> None:
    """Durably replace one text file without exposing partial contents."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.parent / f".{path.name}.{uuid.uuid4().hex}.tmp"
    try:
        durable_write_text(temporary, text)
        os.replace(temporary, path)
        fsync_directory(path.parent)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def fsync_file(path: Path) -> None:
    """Flush an already-written file's bytes to durable storage."""
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def fsync_directory(path: Path) -> None:
    """Flush directory entry changes where the platform supports it."""
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def publish_file(temporary: Path, final: Path) -> None:
    """Fsync and atomically publish a completed file on the same filesystem."""
    if temporary.parent != final.parent:
        raise ValueError("temporary and final files must share a directory")
    fsync_file(temporary)
    os.replace(temporary, final)
    fsync_directory(final.parent)


def publish_directory(staging: Path, final: Path, root: Path) -> None:
    """Atomically publish a completely staged event directory."""
    if staging.parent != root or final.parent != root:
        raise ValueError("staging and final directories must be children of root")
    if final.exists():
        raise FileExistsError(f"final event directory already exists: '{final}'")
    fsync_directory(staging)
    os.rename(staging, final)
    fsync_directory(root)


def durable_unlink(path: Path) -> None:
    """Remove an internal journal/marker and persist the directory change."""
    try:
        path.unlink()
    except FileNotFoundError:
        return
    fsync_directory(path.parent)
