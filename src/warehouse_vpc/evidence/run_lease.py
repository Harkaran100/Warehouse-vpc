"""Cross-process leases that prevent recovery of a still-active run."""
from __future__ import annotations

import fcntl
import os
from pathlib import Path

from warehouse_vpc.evidence.atomic_io import fsync_directory


class RunLease:
    """Hold an advisory lock for one processing run until capture closes."""

    def __init__(self, output_root: Path, processing_run_id: str) -> None:
        self._directory = output_root / ".runs"
        self._directory.mkdir(parents=True, exist_ok=True)
        self._path = self._directory / f"{processing_run_id}.lock"
        self._handle = self._path.open("a+", encoding="utf-8")
        try:
            fcntl.flock(self._handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            self._handle.close()
            raise RuntimeError(
                f"Processing run '{processing_run_id}' is already active"
            ) from exc
        self._handle.seek(0)
        self._handle.truncate()
        self._handle.write(f"pid={os.getpid()}\n")
        self._handle.flush()
        os.fsync(self._handle.fileno())
        fsync_directory(self._directory)
        self._closed = False

    @staticmethod
    def is_active(output_root: Path, processing_run_id: str) -> bool:
        path = output_root / ".runs" / f"{processing_run_id}.lock"
        if not path.exists():
            return False
        try:
            handle = path.open("r+", encoding="utf-8")
        except FileNotFoundError:
            return False
        try:
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return True
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
                return False
        finally:
            handle.close()

    def close(self) -> None:
        if self._closed:
            return
        self._path.unlink(missing_ok=True)
        fsync_directory(self._directory)
        fcntl.flock(self._handle.fileno(), fcntl.LOCK_UN)
        self._handle.close()
        self._closed = True
