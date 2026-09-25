"""Prepare SageMaker-owned paths and a private runtime before CUDA imports."""

from __future__ import annotations

import ctypes
import os
import stat
import sys
from collections.abc import MutableMapping
from enum import StrEnum
from pathlib import Path

CUDA_OUTPUT_DATA_DIRECTORY = Path("/opt/ml/output/data")
CUDA_MODEL_DIRECTORY = Path("/opt/ml/model")
CUDA_CHECKPOINT_DIRECTORY = Path("/opt/ml/checkpoints")
CUDA_SCRATCH_ROOT = Path("/tmp")
CUDA_RUNTIME_DIRECTORY_NAME = "warehouse-vpc-runtime"
CUDA_RUNTIME_UID = 65532
CUDA_RUNTIME_GID = 65532
CUDA_MANAGED_WRITE_DIRECTORIES = (
    CUDA_MODEL_DIRECTORY,
    CUDA_OUTPUT_DATA_DIRECTORY,
    CUDA_CHECKPOINT_DIRECTORY,
)
_RUNTIME_ENVIRONMENT_PATHS = {
    "HOME": "home",
    "MPLCONFIGDIR": "matplotlib",
    "TMPDIR": "tmp",
    "TORCH_HOME": "torch",
    "XDG_CACHE_HOME": "xdg-cache",
    "XDG_CONFIG_HOME": "xdg-config",
    "YOLO_CONFIG_DIR": "yolo",
}
_PR_SET_NO_NEW_PRIVS = 38


class CudaRuntimeBootstrapFailureCode(StrEnum):
    """Safe, non-sensitive reasons that can be emitted before training starts."""

    OUTPUT_DIRECTORY_CHANGED = "OUTPUT_DIRECTORY_CHANGED"
    OUTPUT_DIRECTORY_UNSAFE = "OUTPUT_DIRECTORY_UNSAFE"
    BOOTSTRAP_USER_UNSAFE = "BOOTSTRAP_USER_UNSAFE"
    MANAGED_DIRECTORY_UNSAFE = "MANAGED_DIRECTORY_UNSAFE"
    MANAGED_DIRECTORY_PREPARE_FAILED = "MANAGED_DIRECTORY_PREPARE_FAILED"
    PRIVILEGE_DROP_FAILED = "PRIVILEGE_DROP_FAILED"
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
    path: Path,
    *,
    failure_code: CudaRuntimeBootstrapFailureCode,
    writable: bool = True,
) -> os.stat_result:
    try:
        metadata = path.lstat()
    except OSError as error:
        raise CudaRuntimeBootstrapError(failure_code) from error
    if (
        stat.S_ISLNK(metadata.st_mode)
        or not stat.S_ISDIR(metadata.st_mode)
        or not os.access(path, os.X_OK | (os.W_OK if writable else 0))
    ):
        raise CudaRuntimeBootstrapError(failure_code)
    return metadata


def _open_directory_without_symlinks(path: Path) -> int:
    if not path.is_absolute():
        raise OSError("managed directory is not absolute")
    flags = os.O_RDONLY | os.O_DIRECTORY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    descriptor = os.open("/", flags)
    try:
        for component in path.parts[1:]:
            child = os.open(component, flags, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
    except OSError:
        os.close(descriptor)
        raise
    return descriptor


def prepare_sagemaker_managed_directories(
    *,
    directories: tuple[Path, ...] = CUDA_MANAGED_WRITE_DIRECTORIES,
    runtime_uid: int = CUDA_RUNTIME_UID,
    runtime_gid: int = CUDA_RUNTIME_GID,
) -> None:
    """Prepare only the exact SageMaker-managed writable mount roots.

    SageMaker mounts these paths after image construction, so Dockerfile
    ownership cannot be relied upon.  The entrypoint starts as container root,
    opens each exact directory without following a final symlink, makes that
    directory private and transfers ownership to the bounded runtime user.
    It never walks, creates, or changes the input channels.
    """

    if os.geteuid() != 0:
        raise CudaRuntimeBootstrapError(CudaRuntimeBootstrapFailureCode.BOOTSTRAP_USER_UNSAFE)
    for path in directories:
        descriptor: int | None = None
        try:
            descriptor = _open_directory_without_symlinks(path)
            metadata = os.fstat(descriptor)
            if not stat.S_ISDIR(metadata.st_mode):
                raise CudaRuntimeBootstrapError(
                    CudaRuntimeBootstrapFailureCode.MANAGED_DIRECTORY_UNSAFE
                )
            os.fchmod(descriptor, 0o700)
            os.fchown(descriptor, runtime_uid, runtime_gid)
            prepared = os.fstat(descriptor)
            if (
                prepared.st_uid != runtime_uid
                or prepared.st_gid != runtime_gid
                or stat.S_IMODE(prepared.st_mode) != 0o700
            ):
                raise CudaRuntimeBootstrapError(
                    CudaRuntimeBootstrapFailureCode.MANAGED_DIRECTORY_PREPARE_FAILED
                )
        except CudaRuntimeBootstrapError:
            raise
        except OSError as error:
            raise CudaRuntimeBootstrapError(
                CudaRuntimeBootstrapFailureCode.MANAGED_DIRECTORY_PREPARE_FAILED
            ) from error
        finally:
            if descriptor is not None:
                os.close(descriptor)


def prepare_cuda_runtime_root(
    *,
    scratch_root: Path = CUDA_SCRATCH_ROOT,
    runtime_uid: int = CUDA_RUNTIME_UID,
    runtime_gid: int = CUDA_RUNTIME_GID,
) -> Path:
    """Create only the private scratch root before dropping privileges.

    Managed runtimes may expose ``/tmp`` as root-owned and traversable without
    making it writable by the bounded runtime user.  Open the exact parent
    without following symlinks, create/open one fixed child relative to that
    descriptor, and transfer only that child to the runtime identity.
    """

    if os.geteuid() != 0:
        raise CudaRuntimeBootstrapError(CudaRuntimeBootstrapFailureCode.BOOTSTRAP_USER_UNSAFE)
    try:
        scratch_descriptor = _open_directory_without_symlinks(scratch_root)
    except OSError as error:
        raise CudaRuntimeBootstrapError(
            CudaRuntimeBootstrapFailureCode.SCRATCH_DIRECTORY_UNSAFE
        ) from error
    runtime_descriptor: int | None = None
    try:
        if not stat.S_ISDIR(os.fstat(scratch_descriptor).st_mode):
            raise CudaRuntimeBootstrapError(
                CudaRuntimeBootstrapFailureCode.SCRATCH_DIRECTORY_UNSAFE
            )
        try:
            os.mkdir(CUDA_RUNTIME_DIRECTORY_NAME, mode=0o700, dir_fd=scratch_descriptor)
        except FileExistsError:
            pass
        except OSError as error:
            raise CudaRuntimeBootstrapError(
                CudaRuntimeBootstrapFailureCode.RUNTIME_DIRECTORY_CREATE_FAILED
            ) from error
        flags = os.O_RDONLY | os.O_DIRECTORY
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        try:
            runtime_descriptor = os.open(
                CUDA_RUNTIME_DIRECTORY_NAME,
                flags,
                dir_fd=scratch_descriptor,
            )
            if not stat.S_ISDIR(os.fstat(runtime_descriptor).st_mode):
                raise CudaRuntimeBootstrapError(
                    CudaRuntimeBootstrapFailureCode.RUNTIME_DIRECTORY_UNSAFE
                )
            os.fchmod(runtime_descriptor, 0o700)
            os.fchown(runtime_descriptor, runtime_uid, runtime_gid)
            prepared = os.fstat(runtime_descriptor)
        except CudaRuntimeBootstrapError:
            raise
        except OSError as error:
            raise CudaRuntimeBootstrapError(
                CudaRuntimeBootstrapFailureCode.RUNTIME_DIRECTORY_UNSAFE
            ) from error
        if prepared.st_uid != runtime_uid or prepared.st_gid != runtime_gid:
            raise CudaRuntimeBootstrapError(
                CudaRuntimeBootstrapFailureCode.RUNTIME_DIRECTORY_OWNER_MISMATCH
            )
        if stat.S_IMODE(prepared.st_mode) != 0o700:
            raise CudaRuntimeBootstrapError(
                CudaRuntimeBootstrapFailureCode.RUNTIME_DIRECTORY_NOT_PRIVATE
            )
    finally:
        if runtime_descriptor is not None:
            os.close(runtime_descriptor)
        os.close(scratch_descriptor)
    return scratch_root / CUDA_RUNTIME_DIRECTORY_NAME


def drop_cuda_runtime_privileges(
    *, runtime_uid: int = CUDA_RUNTIME_UID, runtime_gid: int = CUDA_RUNTIME_GID
) -> None:
    """Irreversibly enter the bounded training identity before CUDA imports."""

    if os.geteuid() != 0:
        raise CudaRuntimeBootstrapError(CudaRuntimeBootstrapFailureCode.BOOTSTRAP_USER_UNSAFE)
    try:
        os.setgroups([])
        os.setgid(runtime_gid)
        os.setuid(runtime_uid)
        libc = ctypes.CDLL(None, use_errno=True)
        if libc.prctl(_PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0:
            raise OSError(ctypes.get_errno(), "prctl(PR_SET_NO_NEW_PRIVS) failed")
        os.umask(0o077)
    except OSError as error:
        raise CudaRuntimeBootstrapError(
            CudaRuntimeBootstrapFailureCode.PRIVILEGE_DROP_FAILED
        ) from error
    if os.getresuid() != (runtime_uid, runtime_uid, runtime_uid) or os.getresgid() != (
        runtime_gid,
        runtime_gid,
        runtime_gid,
    ):
        raise CudaRuntimeBootstrapError(CudaRuntimeBootstrapFailureCode.PRIVILEGE_DROP_FAILED)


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
        raise CudaRuntimeBootstrapError(CudaRuntimeBootstrapFailureCode.OUTPUT_DIRECTORY_CHANGED)
    _require_directory(
        output_data_directory,
        failure_code=CudaRuntimeBootstrapFailureCode.OUTPUT_DIRECTORY_UNSAFE,
    )
    _require_directory(
        scratch_root,
        failure_code=CudaRuntimeBootstrapFailureCode.SCRATCH_DIRECTORY_UNSAFE,
        writable=False,
    )

    owner = os.geteuid()
    runtime_root = scratch_root / CUDA_RUNTIME_DIRECTORY_NAME
    _create_private_directory(runtime_root, owner=owner)
    for variable, relative_path in _RUNTIME_ENVIRONMENT_PATHS.items():
        target = runtime_root / relative_path
        expected = os.fspath(target)
        configured = environment.get(variable)
        if configured is not None and configured != expected:
            raise CudaRuntimeBootstrapError(CudaRuntimeBootstrapFailureCode.ENVIRONMENT_CHANGED)
        _create_private_directory(target, owner=owner)
        environment[variable] = expected
    return runtime_root


def main() -> int:
    try:
        prepare_sagemaker_managed_directories()
        prepare_cuda_runtime_root()
        drop_cuda_runtime_privileges()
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
            '{"code":"' + error.code.value + '","event":"p4-016.cuda-runtime-bootstrap-failed"}',
            flush=True,
        )
        return 1
    except OSError:
        print(
            '{"code":"EXEC_FAILED","event":"p4-016.cuda-runtime-bootstrap-failed"}',
            flush=True,
        )
        return 1
    return 1


__all__ = [
    "CUDA_CHECKPOINT_DIRECTORY",
    "CUDA_MANAGED_WRITE_DIRECTORIES",
    "CUDA_MODEL_DIRECTORY",
    "CUDA_OUTPUT_DATA_DIRECTORY",
    "CUDA_RUNTIME_DIRECTORY_NAME",
    "CUDA_RUNTIME_GID",
    "CUDA_RUNTIME_UID",
    "CUDA_SCRATCH_ROOT",
    "CudaRuntimeBootstrapError",
    "CudaRuntimeBootstrapFailureCode",
    "drop_cuda_runtime_privileges",
    "prepare_cuda_runtime_environment",
    "prepare_cuda_runtime_root",
    "prepare_sagemaker_managed_directories",
]


if __name__ == "__main__":
    raise SystemExit(main())
