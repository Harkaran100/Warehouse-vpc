"""Prepare a private writable runtime before importing CUDA dependencies."""

from __future__ import annotations

import os
import stat
import sys
from collections.abc import MutableMapping
from pathlib import Path

CUDA_OUTPUT_ROOT = Path("/opt/ml/output")
CUDA_RUNTIME_DIRECTORY_NAME = ".warehouse-vpc-runtime"
_RUNTIME_ENVIRONMENT_PATHS = {
    "HOME": "home",
    "MPLCONFIGDIR": "matplotlib",
    "TMPDIR": "tmp",
    "TORCH_HOME": "torch",
    "XDG_CACHE_HOME": "xdg-cache",
    "XDG_CONFIG_HOME": "xdg-config",
    "YOLO_CONFIG_DIR": "yolo",
}


class CudaRuntimeBootstrapError(RuntimeError):
    """The CUDA process could not establish its bounded writable runtime."""


def _require_directory(path: Path, *, owner: int | None = None) -> None:
    try:
        metadata = path.lstat()
    except OSError as error:
        raise CudaRuntimeBootstrapError("CUDA runtime directory is unavailable") from error
    if (
        stat.S_ISLNK(metadata.st_mode)
        or not stat.S_ISDIR(metadata.st_mode)
        or (owner is not None and metadata.st_uid != owner)
        or not os.access(path, os.W_OK | os.X_OK)
    ):
        raise CudaRuntimeBootstrapError("CUDA runtime directory is unsafe")
    if owner is not None and stat.S_IMODE(metadata.st_mode) & 0o077:
        raise CudaRuntimeBootstrapError("CUDA runtime directory is not private")


def _create_private_directory(path: Path, *, owner: int) -> None:
    try:
        path.mkdir(mode=0o700)
    except FileExistsError:
        pass
    except OSError as error:
        raise CudaRuntimeBootstrapError("CUDA runtime directory could not be created") from error
    _require_directory(path, owner=owner)


def prepare_cuda_runtime_environment(
    *,
    output_root: Path = CUDA_OUTPUT_ROOT,
    environ: MutableMapping[str, str] | None = None,
) -> Path:
    """Create exact private cache/config paths on SageMaker's writable mount."""

    environment = os.environ if environ is None else environ
    configured_output = environment.get("SM_OUTPUT_DATA_DIR")
    expected_output = os.fspath(output_root / "data")
    if configured_output is not None and configured_output != expected_output:
        raise CudaRuntimeBootstrapError("SageMaker output directory changed")
    _require_directory(output_root)

    owner = os.geteuid()
    runtime_root = output_root / CUDA_RUNTIME_DIRECTORY_NAME
    _create_private_directory(runtime_root, owner=owner)
    for variable, relative_path in _RUNTIME_ENVIRONMENT_PATHS.items():
        target = runtime_root / relative_path
        expected = os.fspath(target)
        configured = environment.get(variable)
        if configured is not None and configured != expected:
            raise CudaRuntimeBootstrapError("CUDA runtime environment changed")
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
    except (CudaRuntimeBootstrapError, OSError):
        print('{"event":"p4-016.cuda-runtime-bootstrap-failed"}', flush=True)
        return 1
    return 1


__all__ = [
    "CUDA_OUTPUT_ROOT",
    "CUDA_RUNTIME_DIRECTORY_NAME",
    "CudaRuntimeBootstrapError",
    "prepare_cuda_runtime_environment",
]


if __name__ == "__main__":
    raise SystemExit(main())
