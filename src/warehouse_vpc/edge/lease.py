"""Exclusive process ownership for one protected edge installation."""

from __future__ import annotations

import fcntl
import os
import stat
from pathlib import Path
from typing import Self


class EdgeLeaseError(RuntimeError):
    """A local process-ownership operation could not be completed safely."""


class EdgeLeaseUnavailableError(EdgeLeaseError):
    """Another process currently owns the edge installation."""


class EdgeLease:
    """An advisory OS lock held for the lifetime of one active edge process.

    The file descriptor, rather than the lock-file pathname, owns the lock. It
    is automatically released if the process exits, including after a crash.
    The pathname stays in place so it cannot be replaced to bypass ownership.
    """

    def __init__(self, lock_path: Path) -> None:
        self._path = Path(lock_path)
        self._fd: int | None = None

    @property
    def path(self) -> Path:
        return self._path

    @property
    def is_held(self) -> bool:
        return self._fd is not None

    def acquire(self) -> None:
        if self._fd is not None:
            raise EdgeLeaseError("edge installation lease is already held by this instance")
        flags = os.O_RDWR | os.O_CREAT
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        try:
            fd = os.open(self._path, flags, 0o600)
        except OSError as exc:
            raise EdgeLeaseError("could not open the protected edge lock") from exc
        try:
            metadata = os.fstat(fd)
            if not stat.S_ISREG(metadata.st_mode):
                raise EdgeLeaseError("protected edge lock is not a regular file")
            path_metadata = os.lstat(self._path)
            if stat.S_ISLNK(path_metadata.st_mode) or (
                metadata.st_dev != path_metadata.st_dev or metadata.st_ino != path_metadata.st_ino
            ):
                raise EdgeLeaseError("protected edge lock changed while opening")
            os.fchmod(fd, 0o600)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise EdgeLeaseUnavailableError(
                    "another edge supervisor already owns this installation"
                ) from exc
        except BaseException:
            os.close(fd)
            raise
        self._fd = fd

    def release(self) -> None:
        fd = self._fd
        if fd is None:
            return
        self._fd = None
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)

    def __enter__(self) -> Self:
        self.acquire()
        return self

    def __exit__(self, *_: object) -> None:
        self.release()
