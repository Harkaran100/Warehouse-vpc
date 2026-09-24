"""Materialize the exact relative P4-016 CUDA package on protected storage."""

from __future__ import annotations

import hashlib
import hmac
import os
import shutil
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal, cast

import yaml
from pydantic import Field, Strict, StringConstraints, field_validator, model_validator

from warehouse_vpc.contracts.canonical import JsonValue, canonical_bytes
from warehouse_vpc.contracts.envelope import Sha256Digest
from warehouse_vpc.contracts.model import ContractModel
from warehouse_vpc.modeling.cuda_training import (
    P4_016_CUDA_SHARD_MAX_ENTRIES,
    CudaPackageEntryV1,
    CudaPackageRole,
    CudaPackageShardReferenceV1,
    CudaPackageShardV1,
    P4016CudaPackageManifestV1,
    VerifiedCudaDataPackage,
    verify_cuda_data_package,
)
from warehouse_vpc.modeling.curation_manifests import CurationRecordV1
from warehouse_vpc.modeling.development_training import (
    P4_016_CANDIDATE_BYTES,
    P4_016_CANDIDATE_SHA256,
    P4_016_MODEL_BYTES,
    P4_016_MODEL_SHA256,
    _mapped_annotations,
    _source_records,
    _SourceRecord,
    load_current_training_candidates,
    split_current_training_candidates,
)
from warehouse_vpc.modeling.intake import ModelingWorkspace, verify_admitted_input
from warehouse_vpc.modeling.manifests import BlobIdentity, CanonicalRecordIdentity
from warehouse_vpc.modeling.partial_label import (
    P4_014B_CLASS_ORDER,
    build_development_v1_sample_supervision,
    build_development_v1_supervision_policy,
)

P4_016_CUDA_PACKAGE_SCHEMA_VERSION = 1
P4_016_CUDA_RUNTIME_ROOT = "/opt/ml/input/data/training"
P4_016_CUDA_MAX_MEDIA_BYTES = 128 * 1024 * 1024

type RecordId = Annotated[
    str,
    StringConstraints(strict=True, min_length=1, max_length=128, pattern=r"^[a-z0-9][a-z0-9._-]*$"),
]
type PositiveInt = Annotated[int, Strict(), Field(ge=1, le=(2**53) - 1)]


class CudaPackagePreparationError(ValueError):
    """The exact full-data CUDA package cannot be produced safely."""


class CudaPackageMembershipV1(ContractModel):
    schema_version: Literal[1] = 1
    record_id: RecordId
    partition: Literal["train", "validation"]
    source_id: RecordId
    source_sample_id: RecordId
    dependency_component_id: RecordId
    media_relative_path: Annotated[
        str,
        StringConstraints(
            strict=True,
            pattern=r"^images/(train|validation)/[a-z0-9][a-z0-9._-]*\.(jpeg|jpg|png)$",
        ),
    ]
    label_relative_path: Annotated[
        str,
        StringConstraints(
            strict=True,
            pattern=r"^labels/(train|validation)/[a-z0-9][a-z0-9._-]*\.txt$",
        ),
    ]
    media_sha256: Sha256Digest
    label_sha256: Sha256Digest
    supervision_sha256: Sha256Digest

    @field_validator("schema_version", mode="before")
    @classmethod
    def _require_exact_version(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("CUDA package membership version must be exact")
        return value

    @model_validator(mode="after")
    def _bind_paths(self) -> CudaPackageMembershipV1:
        media_prefix = f"images/{self.partition}/{self.record_id}."
        if not self.media_relative_path.startswith(media_prefix):
            raise ValueError("CUDA membership media path changed partition or record")
        if self.label_relative_path != f"labels/{self.partition}/{self.record_id}.txt":
            raise ValueError("CUDA membership label path changed partition or record")
        return self


@dataclass(frozen=True, slots=True)
class PreparedCudaPackage:
    root: Path
    manifest: P4016CudaPackageManifestV1
    verified: VerifiedCudaDataPackage


def _blob(payload: bytes, *, media_type: str) -> BlobIdentity:
    return BlobIdentity(
        sha256=hashlib.sha256(payload).hexdigest(),
        byte_size=len(payload),
        media_type=media_type,
    )


def _write_exact(path: Path, payload: bytes) -> None:
    if path.exists() or path.is_symlink():
        raise CudaPackagePreparationError("CUDA package output already exists")
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
    except Exception:
        path.unlink(missing_ok=True)
        raise


def _mkdir_exact(path: Path) -> None:
    path.mkdir(mode=0o700, exist_ok=False)
    path.chmod(0o700)


def _media_type(suffix: str) -> str:
    return {".jpeg": "image/jpeg", ".jpg": "image/jpeg", ".png": "image/png"}[suffix]


def _file_signature(value: os.stat_result) -> tuple[int, int, int, int, int, int, int, int]:
    return (
        value.st_dev,
        value.st_ino,
        value.st_mode,
        value.st_size,
        value.st_mtime_ns,
        value.st_ctime_ns,
        value.st_uid,
        value.st_nlink,
    )


def cuda_dataset_yaml_bytes() -> bytes:
    """Return the path-independent SageMaker File-channel data configuration."""

    return yaml.safe_dump(
        {
            "path": P4_016_CUDA_RUNTIME_ROOT,
            "train": "images/train",
            "val": "images/validation",
            "names": {
                index: class_id.value for index, class_id in enumerate(P4_014B_CLASS_ORDER)
            },
        },
        sort_keys=True,
    ).encode("utf-8")


def _label_bytes(candidate: CurationRecordV1, source: _SourceRecord) -> bytes:
    label_rows = _mapped_annotations(candidate, source)
    return "".join(
        f"{class_index} {center_x:.12g} {center_y:.12g} {width:.12g} {height:.12g}\n"
        for class_index, center_x, center_y, width, height in label_rows
    ).encode("ascii")


def _copy_media(
    source: Path,
    destination: Path,
    *,
    expected_sha256: str,
    media_type: str | None = None,
) -> BlobIdentity:
    try:
        source_state = source.stat(follow_symlinks=False)
    except OSError as error:
        raise CudaPackagePreparationError("CUDA package source media is unavailable") from error
    if (
        source.is_symlink()
        or not stat.S_ISREG(source_state.st_mode)
        or source_state.st_uid != os.geteuid()
        or source_state.st_nlink != 1
        or source_state.st_size < 1
        or source_state.st_size > P4_016_CUDA_MAX_MEDIA_BYTES
    ):
        raise CudaPackagePreparationError("CUDA package source media is unsafe")
    digest = hashlib.sha256()
    descriptor = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    total = 0
    try:
        with source.open("rb") as reader, os.fdopen(descriptor, "wb") as writer:
            while chunk := reader.read(1024 * 1024):
                total += len(chunk)
                if total > source_state.st_size:
                    raise CudaPackagePreparationError("CUDA package source media grew")
                digest.update(chunk)
                writer.write(chunk)
            writer.flush()
            os.fsync(writer.fileno())
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    try:
        current_source_state = source.stat(follow_symlinks=False)
    except OSError as error:
        destination.unlink(missing_ok=True)
        raise CudaPackagePreparationError(
            "CUDA package source media changed during copy"
        ) from error
    if (
        _file_signature(source_state) != _file_signature(current_source_state)
        or total != source_state.st_size
        or not hmac.compare_digest(digest.hexdigest(), expected_sha256)
    ):
        destination.unlink(missing_ok=True)
        raise CudaPackagePreparationError("CUDA package source media identity changed")
    return BlobIdentity(
        sha256=expected_sha256,
        byte_size=total,
        media_type=media_type or _media_type(source.suffix.lower()),
    )


def _write_inventory(
    root: Path, entries: list[CudaPackageEntryV1]
) -> tuple[CudaPackageShardReferenceV1, ...]:
    entries.sort(key=lambda item: item.relative_path)
    if len({item.relative_path for item in entries}) != len(entries):
        raise CudaPackagePreparationError("CUDA package output paths are duplicated")
    references: list[CudaPackageShardReferenceV1] = []
    for offset in range(0, len(entries), P4_016_CUDA_SHARD_MAX_ENTRIES):
        shard = CudaPackageShardV1(
            shard_id=f"shard-{offset // P4_016_CUDA_SHARD_MAX_ENTRIES:05d}",
            entries=tuple(entries[offset : offset + P4_016_CUDA_SHARD_MAX_ENTRIES]),
        )
        payload = shard.canonical_bytes()
        relative = f"inventory/{shard.shard_id}.json"
        _write_exact(root / relative, payload)
        references.append(
            CudaPackageShardReferenceV1(
                shard_id=shard.shard_id,
                relative_path=relative,
                artifact=CanonicalRecordIdentity(
                    sha256=hashlib.sha256(payload).hexdigest(),
                    byte_size=len(payload),
                ),
            )
        )
    return tuple(references)


def prepare_cuda_data_package(
    *, workspace: ModelingWorkspace, output_root: Path
) -> PreparedCudaPackage:
    """Materialize and re-verify the exact frozen full-data CUDA input tree."""

    if output_root.exists() or output_root.is_symlink():
        raise CudaPackagePreparationError("CUDA package destination already exists")
    candidates = load_current_training_candidates(workspace)
    split = split_current_training_candidates(candidates)
    selected = split.train + split.validation
    sources = _source_records(workspace, selected)
    temporary = output_root.with_name(f".{output_root.name}.building")
    if temporary.exists() or temporary.is_symlink():
        raise CudaPackagePreparationError("stale CUDA package build directory exists")
    _mkdir_exact(temporary)
    entries: list[CudaPackageEntryV1] = []
    membership_lines: list[bytes] = []
    supervision_lines: list[bytes] = []
    try:
        for relative in (
            "contracts",
            "images",
            "images/train",
            "images/validation",
            "inventory",
            "labels",
            "labels/train",
            "labels/validation",
            "weights",
        ):
            _mkdir_exact(temporary / relative)
        for partition, rows, media_role, label_role in (
            (
                "train",
                split.train,
                CudaPackageRole.TRAINING_MEDIA,
                CudaPackageRole.TRAINING_LABEL,
            ),
            (
                "validation",
                split.validation,
                CudaPackageRole.VALIDATION_MEDIA,
                CudaPackageRole.VALIDATION_LABEL,
            ),
        ):
            for candidate in rows:
                source = sources[(candidate.source_id, candidate.source_sample_id)]
                suffix = source.media_path.suffix.lower()
                media_relative = f"images/{partition}/{candidate.record_id}{suffix}"
                label_relative = f"labels/{partition}/{candidate.record_id}.txt"
                if candidate.media_sha256 is None:
                    raise CudaPackagePreparationError(
                        "CUDA package candidate has no admitted media identity"
                    )
                media_blob = _copy_media(
                    source.media_path,
                    temporary / media_relative,
                    expected_sha256=candidate.media_sha256,
                )
                label_payload = _label_bytes(candidate, source)
                _write_exact(temporary / label_relative, label_payload)
                label_blob = _blob(label_payload, media_type="text/plain")
                supervision = build_development_v1_sample_supervision(
                    sample_id=candidate.record_id,
                    source_id=candidate.source_id,
                    mapped_positive_class_ids=tuple(
                        item.canonical_class_id for item in candidate.mapped_positive_counts
                    ),
                )
                supervision_payload = canonical_bytes(
                    cast(JsonValue, supervision.model_dump(mode="json")),
                    max_bytes=64 * 1024,
                )
                supervision_sha256 = hashlib.sha256(supervision_payload).hexdigest()
                supervision_lines.append(supervision_payload + b"\n")
                membership = CudaPackageMembershipV1(
                    record_id=candidate.record_id,
                    partition=partition,  # type: ignore[arg-type]
                    source_id=candidate.source_id,
                    source_sample_id=candidate.source_sample_id,
                    dependency_component_id=cast(str, candidate.dependency_component_id),
                    media_relative_path=media_relative,
                    label_relative_path=label_relative,
                    media_sha256=media_blob.sha256,
                    label_sha256=label_blob.sha256,
                    supervision_sha256=supervision_sha256,
                )
                membership_lines.append(
                    canonical_bytes(cast(JsonValue, membership.model_dump(mode="json"))) + b"\n"
                )
                entries.extend(
                    (
                        CudaPackageEntryV1(
                            relative_path=media_relative,
                            role=media_role,
                            blob=media_blob,
                        ),
                        CudaPackageEntryV1(
                            relative_path=label_relative,
                            role=label_role,
                            blob=label_blob,
                        ),
                    )
                )

        data_payload = cuda_dataset_yaml_bytes()
        _write_exact(temporary / "dataset.yaml", data_payload)
        entries.append(
            CudaPackageEntryV1(
                relative_path="dataset.yaml",
                role=CudaPackageRole.DATA_CONFIG,
                blob=_blob(data_payload, media_type="application/yaml"),
            )
        )
        candidate_source = (
            workspace.runs
            / "p4-012d-curation"
            / f"candidates-{P4_016_CANDIDATE_SHA256}.jsonl"
        )
        candidate_payload = candidate_source.read_bytes()
        if len(candidate_payload) != P4_016_CANDIDATE_BYTES or not hmac.compare_digest(
            hashlib.sha256(candidate_payload).hexdigest(), P4_016_CANDIDATE_SHA256
        ):
            raise CudaPackagePreparationError("candidate manifest identity changed")
        _write_exact(temporary / "contracts/candidate-manifest.jsonl", candidate_payload)
        entries.append(
            CudaPackageEntryV1(
                relative_path="contracts/candidate-manifest.jsonl",
                role=CudaPackageRole.CANDIDATE_MANIFEST,
                blob=BlobIdentity(
                    sha256=P4_016_CANDIDATE_SHA256,
                    byte_size=P4_016_CANDIDATE_BYTES,
                    media_type="application/x-ndjson",
                ),
            )
        )
        membership_payload = b"".join(sorted(membership_lines))
        supervision_payload = b"".join(sorted(supervision_lines))
        policy = build_development_v1_supervision_policy()
        controls = (
            (
                "contracts/membership.jsonl",
                CudaPackageRole.MEMBERSHIP,
                membership_payload,
                "application/x-ndjson",
            ),
            (
                "contracts/supervision.jsonl",
                CudaPackageRole.SUPERVISION,
                supervision_payload,
                "application/x-ndjson",
            ),
            (
                "contracts/supervision-policy.json",
                CudaPackageRole.SUPERVISION_POLICY,
                policy.canonical_bytes(),
                "application/json",
            ),
        )
        for relative, role, payload, media_type in controls:
            _write_exact(temporary / relative, payload)
            entries.append(
                CudaPackageEntryV1(
                    relative_path=relative,
                    role=role,
                    blob=_blob(payload, media_type=media_type),
                )
            )
        model = verify_admitted_input(workspace, P4_016_MODEL_SHA256).directory / "source.blob"
        model_blob = _copy_media(
            model,
            temporary / "weights/yolo26s-base.pt",
            expected_sha256=P4_016_MODEL_SHA256,
            media_type="application/vnd.pytorch",
        )
        if model_blob.byte_size != P4_016_MODEL_BYTES:
            raise CudaPackagePreparationError("CUDA base model size changed")
        entries.append(
            CudaPackageEntryV1(
                relative_path="weights/yolo26s-base.pt",
                role=CudaPackageRole.BASE_MODEL,
                blob=BlobIdentity(
                    sha256=model_blob.sha256,
                    byte_size=model_blob.byte_size,
                    media_type="application/vnd.pytorch",
                ),
            )
        )
        shard_references = _write_inventory(temporary, entries)
        manifest = P4016CudaPackageManifestV1(
            candidate_manifest=CanonicalRecordIdentity(
                sha256=P4_016_CANDIDATE_SHA256,
                byte_size=P4_016_CANDIDATE_BYTES,
            ),
            partial_label_policy_sha256=policy.content_digest,
            training_samples=len(split.train),
            validation_samples=len(split.validation),
            total_entries=len(entries),
            shards=shard_references,
        )
        os.replace(temporary, output_root)
        output_root.chmod(0o700)
        verified = verify_cuda_data_package(root=output_root, manifest=manifest)
    except Exception:
        shutil.rmtree(temporary, ignore_errors=True)
        if output_root.exists() and not output_root.is_symlink():
            shutil.rmtree(output_root, ignore_errors=True)
        raise
    return PreparedCudaPackage(root=output_root, manifest=manifest, verified=verified)


__all__ = [
    "CudaPackageMembershipV1",
    "CudaPackagePreparationError",
    "PreparedCudaPackage",
    "cuda_dataset_yaml_bytes",
    "prepare_cuda_data_package",
]
