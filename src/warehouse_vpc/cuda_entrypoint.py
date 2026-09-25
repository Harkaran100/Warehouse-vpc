"""Prepare a private writable runtime before importing CUDA dependencies."""

from __future__ import annotations

import os
import stat
import sys
from collections.abc import MutableMapping
from enum import StrEnum
from pathlib import Path

CUDA_OUTPUT_DATA_DIRECTORY = Path("/opt/ml/output/data")
CUDA_SCRATCH_ROOT = Path("/tmp")
CUDA_RUNTIME_DIRECTORY_NAME = "warehouse-vpc-runtime"
_RUNTIME_ENVIRONMENT_PATHS = {
    "HOME": "home",
    "MPLCONFIGDIR": "matplotlib",
    "TMPDIR": "tmp",
    "TORCH_HOME": "torch",
    "XDG_CACHE_HOME": "xdg-cache",
    "XDG_CONFIG_HOME": "xdg-config",
    "YOLO_CONFIG_DIR": "yolo",
}


class CudaRuntimeBootstrapFailureCode(StrEnum):
    """Safe, non-sensitive reasons that can be emitted before training starts."""

    OUTPUT_DIRECTORY_CHANGED = "OUTPUT_DIRECTORY_CHANGED"
    OUTPUT_DIRECTORY_UNSAFE = "OUTPUT_DIRECTORY_UNSAFE"
    SCRATCH_DIRECTORY_UNSAFE = "SCRATCH_DIRECTORY_UNSAFE"
    RUNTIME_DIRECTORY_CREATE_FAILED = "RUNTIME_DIRECTORY_CREATE_FAILED"
    RUNTIME_DIRECTORY_UNSAFE = "RUNTIME_DIRECTORY_UNSAFE"
    RUNTIME_DIRECTORY_OWNER_MISMATCH = "RUNTIME_DIRECTORY_OWNER_MISMATCH"
    RUNTIME_DIRECTORY_NOT_PRIVATE = "RUNTIME_DIRECTORY_NOT_PRIVATE"
    ENVIRONMENT_CHANGED = "ENVIRONMENT_CHANGED"
    EXEC_FAILED = "EXEC_FAILED"


class CudaRuntimeBootstrapError(RuntimeError):
    """The CUDA process could not establish its bounded writable runtime."""

    def __init__(self, code: CudaRuntimeBootstrapFailureCode) -> None:
        super().__init__(code.value)
        self.code = code


def _require_directory(
    path: Path, *, failure_code: CudaRuntimeBootstrapFailureCode
) -> os.stat_result:
    try:
        metadata = path.lstat()
    except OSError as error:
        raise CudaRuntimeBootstrapError(failure_code) from error
    if (
        stat.S_ISLNK(metadata.st_mode)
        or not stat.S_ISDIR(metadata.st_mode)
        or not os.access(path, os.W_OK | os.X_OK)
    ):
        raise CudaRuntimeBootstrapError(failure_code)
    return metadata


def _require_private_directory(path: Path, *, owner: int) -> None:
    metadata = _require_directory(
        path,
        failure_code=CudaRuntimeBootstrapFailureCode.RUNTIME_DIRECTORY_UNSAFE,
    )
    if metadata.st_uid != owner:
        raise CudaRuntimeBootstrapError(
            CudaRuntimeBootstrapFailureCode.RUNTIME_DIRECTORY_OWNER_MISMATCH
        )
    if stat.S_IMODE(metadata.st_mode) & 0o077:
        raise CudaRuntimeBootstrapError(
            CudaRuntimeBootstrapFailureCode.RUNTIME_DIRECTORY_NOT_PRIVATE
        )


def _create_private_directory(path: Path, *, owner: int) -> None:
    try:
        path.mkdir(mode=0o700)
    except FileExistsError:
        pass
    except OSError as error:
        raise CudaRuntimeBootstrapError(
            CudaRuntimeBootstrapFailureCode.RUNTIME_DIRECTORY_CREATE_FAILED
        ) from error
    _require_private_directory(path, owner=owner)


def prepare_cuda_runtime_environment(
    *,
    output_data_directory: Path = CUDA_OUTPUT_DATA_DIRECTORY,
    scratch_root: Path = CUDA_SCRATCH_ROOT,
    environ: MutableMapping[str, str] | None = None,
) -> Path:
    """Create private ephemeral cache/config paths outside retained outputs."""

    environment = os.environ if environ is None else environ
    configured_output = environment.get("SM_OUTPUT_DIR")
    expected_output = os.fspath(output_data_directory)
    if configured_output is not None and configured_output != expected_output:
        raise CudaRuntimeBootstrapError(
            CudaRuntimeBootstrapFailureCode.OUTPUT_DIRECTORY_CHANGED
        )
    _require_directory(
        output_data_directory,
        failure_code=CudaRuntimeBootstrapFailureCode.OUTPUT_DIRECTORY_UNSAFE,
    )
    _require_directory(
        scratch_root,
        failure_code=CudaRuntimeBootstrapFailureCode.SCRATCH_DIRECTORY_UNSAFE,
    )

    owner = os.geteuid()
    runtime_root = scratch_root / CUDA_RUNTIME_DIRECTORY_NAME
    _create_private_directory(runtime_root, owner=owner)
    for variable, relative_path in _RUNTIME_ENVIRONMENT_PATHS.items():
        target = runtime_root / relative_path
        expected = os.fspath(target)
        configured = environment.get(variable)
        if configured is not None and configured != expected:
            raise CudaRuntimeBootstrapError(
                CudaRuntimeBootstrapFailureCode.ENVIRONMENT_CHANGED
            )
        _create_private_directory(target, owner=owner)
        environment[variable] = expected
    return runtime_root


def main() -> int:
    try:
        prepare_cuda_runtime_environment()
        os.execv(
            sys.executable,
            (
                sys.executable,
                "-m",
                "warehouse_vpc.modeling.cuda_training",
                *sys.argv[1:],
            ),
        )
    except CudaRuntimeBootstrapError as error:
        print(
            '{"code":"'
            + error.code.value
            + '","event":"p4-016.cuda-runtime-bootstrap-failed"}',
            flush=True,
        )
        return 1
    except OSError:
        print(
            '{"code":"EXEC_FAILED",'
            '"event":"p4-016.cuda-runtime-bootstrap-failed"}',
            flush=True,
        )
        return 1
    return 1


__all__ = [
    "CUDA_OUTPUT_DATA_DIRECTORY",
    "CUDA_RUNTIME_DIRECTORY_NAME",
    "CUDA_SCRATCH_ROOT",
    "CudaRuntimeBootstrapError",
    "CudaRuntimeBootstrapFailureCode",
    "prepare_cuda_runtime_environment",
]


if __name__ == "__main__":
    raise SystemExit(main())
