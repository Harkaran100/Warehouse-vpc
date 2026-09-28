"""Immutable CUDA resume archive admission for P4-016."""

from __future__ import annotations

import hashlib
import hmac
import os
import stat
from dataclasses import dataclass
from pathlib import Path

from warehouse_vpc.modeling.training_checkpoint import (
    CheckpointComponentKind,
    CheckpointStateComponentV1,
    TrainingCheckpointArtifact,
    TrainingCheckpointBundleV1,
    freeze_training_checkpoint_bundle,
    load_training_checkpoint_bundle,
)

CUDA_RESUME_BUNDLE_NAME = "resume-bundle.json"
CUDA_RESUME_COMPONENT_DIRECTORY = "components"
CUDA_RESUME_COMPONENT_MAX_BYTES = 2 * 1024 * 1024 * 1024


class CudaResumeArchiveError(ValueError):
    """A CUDA resume archive is incomplete, mutable, or identity-invalid."""


@dataclass(frozen=True, slots=True)
class VerifiedCudaResumeArchive:
    root: Path
    bundle: TrainingCheckpointBundleV1
    component_paths: dict[tuple[CheckpointComponentKind, int | None], Path]


def _component_key(component: CheckpointStateComponentV1) -> tuple[CheckpointComponentKind, int | None]:
    return component.kind, component.replica_index


def _component_name(component: CheckpointStateComponentV1) -> str:
    suffix = "" if component.replica_index is None else f"-{component.replica_index:02d}"
    return f"{component.kind.value.lower().replace('_', '-')}{suffix}.bin"


def _write_exact(path: Path, payload: bytes) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        written = 0
        while written < len(payload):
            count = os.write(descriptor, payload[written:])
            if count <= 0:
                raise OSError("short resume archive write")
            written += count
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def write_cuda_resume_archive(
    *,
    root: Path,
    bundle: TrainingCheckpointBundleV1,
    component_payloads: dict[tuple[CheckpointComponentKind, int | None], bytes],
) -> VerifiedCudaResumeArchive:
    """Persist one exact component inventory without overwriting an existing path."""

    if root.exists() or root.is_symlink():
        raise CudaResumeArchiveError("CUDA resume archive destination already exists")
    frozen = freeze_training_checkpoint_bundle(bundle)
    expected = {_component_key(component): component for component in bundle.components}
    if set(component_payloads) != set(expected):
        raise CudaResumeArchiveError("CUDA resume component set is incomplete")
    for key, payload in component_payloads.items():
        if type(payload) is not bytes or not payload or len(payload) > CUDA_RESUME_COMPONENT_MAX_BYTES:
            raise CudaResumeArchiveError("CUDA resume component payload is invalid")
        component = expected[key]
        if (
            len(payload) != component.blob.byte_size
            or not hmac.compare_digest(hashlib.sha256(payload).hexdigest(), component.blob.sha256)
        ):
            raise CudaResumeArchiveError("CUDA resume component identity changed")

    try:
        root.mkdir(mode=0o700, parents=False)
        components_root = root / CUDA_RESUME_COMPONENT_DIRECTORY
        components_root.mkdir(mode=0o700)
        _write_exact(root / CUDA_RESUME_BUNDLE_NAME, frozen.payload)
        for component in bundle.components:
            _write_exact(
                components_root / _component_name(component),
                component_payloads[_component_key(component)],
            )
        descriptor = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
    except OSError as error:
        raise CudaResumeArchiveError("CUDA resume archive could not be persisted") from error
    return load_cuda_resume_archive(root=root)


def _read_regular_file(path: Path, *, maximum_bytes: int) -> bytes:
    try:
        metadata = path.stat(follow_symlinks=False)
    except OSError as error:
        raise CudaResumeArchiveError("CUDA resume archive file is unavailable") from error
    if (
        path.is_symlink()
        or not stat.S_ISREG(metadata.st_mode)
        or metadata.st_nlink != 1
        or metadata.st_size < 1
        or metadata.st_size > maximum_bytes
    ):
        raise CudaResumeArchiveError("CUDA resume archive file is not exact")
    try:
        return path.read_bytes()
    except OSError as error:
        raise CudaResumeArchiveError("CUDA resume archive file is unreadable") from error


def load_cuda_resume_archive(*, root: Path) -> VerifiedCudaResumeArchive:
    """Admit only a closed, canonical resume bundle and its exact component bytes."""

    try:
        metadata = root.stat(follow_symlinks=False)
    except OSError as error:
        raise CudaResumeArchiveError("CUDA resume archive root is unavailable") from error
    if root.is_symlink() or not stat.S_ISDIR(metadata.st_mode):
        raise CudaResumeArchiveError("CUDA resume archive root is not exact")
    bundle_payload = _read_regular_file(root / CUDA_RESUME_BUNDLE_NAME, maximum_bytes=1024 * 1024)
    try:
        bundle = load_training_checkpoint_bundle(
            TrainingCheckpointArtifact(
                payload=bundle_payload,
                identity=freeze_training_checkpoint_bundle(
                    TrainingCheckpointBundleV1.from_json(bundle_payload)
                ).identity,
            )
        )
    except (TypeError, ValueError) as error:
        raise CudaResumeArchiveError("CUDA resume bundle is invalid") from error
    components_root = root / CUDA_RESUME_COMPONENT_DIRECTORY
    try:
        components_metadata = components_root.stat(follow_symlinks=False)
    except OSError as error:
        raise CudaResumeArchiveError("CUDA resume component directory is unavailable") from error
    if components_root.is_symlink() or not stat.S_ISDIR(components_metadata.st_mode):
        raise CudaResumeArchiveError("CUDA resume component directory is not exact")

    expected_names = {_component_name(component) for component in bundle.components}
    try:
        observed_names = {path.name for path in components_root.iterdir()}
        root_names = {path.name for path in root.iterdir()}
    except OSError as error:
        raise CudaResumeArchiveError("CUDA resume archive inventory is unreadable") from error
    if observed_names != expected_names or root_names != {
        CUDA_RESUME_BUNDLE_NAME,
        CUDA_RESUME_COMPONENT_DIRECTORY,
    }:
        raise CudaResumeArchiveError("CUDA resume archive contains an unexpected entry")

    component_paths: dict[tuple[CheckpointComponentKind, int | None], Path] = {}
    for component in bundle.components:
        path = components_root / _component_name(component)
        payload = _read_regular_file(path, maximum_bytes=CUDA_RESUME_COMPONENT_MAX_BYTES)
        if (
            len(payload) != component.blob.byte_size
            or not hmac.compare_digest(hashlib.sha256(payload).hexdigest(), component.blob.sha256)
        ):
            raise CudaResumeArchiveError("CUDA resume component identity changed")
        component_paths[_component_key(component)] = path
    return VerifiedCudaResumeArchive(root=root, bundle=bundle, component_paths=component_paths)


__all__ = [
    "CUDA_RESUME_BUNDLE_NAME",
    "CUDA_RESUME_COMPONENT_DIRECTORY",
    "CudaResumeArchiveError",
    "VerifiedCudaResumeArchive",
    "load_cuda_resume_archive",
    "write_cuda_resume_archive",
]
