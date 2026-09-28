"""Fail-closed P4-016 Linux/CUDA packaging and runtime-admission boundary."""

from __future__ import annotations

import argparse
import hashlib
import hmac
import importlib.metadata
import os
import platform
import stat
from copy import copy
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import Annotated, Any, Literal, cast

import torch
from pydantic import Field, Strict, StringConstraints, field_validator, model_validator
from torch import nn
from ultralytics.models.yolo.detect import DetectionTrainer

from warehouse_vpc.contracts.canonical import JsonValue, canonical_bytes, parse_json_strict
from warehouse_vpc.contracts.envelope import Sha256Digest
from warehouse_vpc.contracts.model import ContractModel
from warehouse_vpc.modeling.development_training import (
    P4_016_CANDIDATE_BYTES,
    P4_016_CANDIDATE_ROWS,
    P4_016_CANDIDATE_SHA256,
    P4_016_MODEL_BYTES,
    P4_016_MODEL_SHA256,
    _attach_batch_supervision,
    _materialize_partial_label_criterion,
    _PartialLabelDetectionValidator,
)
from warehouse_vpc.modeling.manifests import BlobIdentity, CanonicalRecordIdentity
from warehouse_vpc.modeling.partial_label import (
    PartialLabelSampleSupervisionV1,
    build_development_v1_supervision_policy,
    validate_partial_label_augmentation_arguments,
)

P4_016_CUDA_SCHEMA_VERSION = 1
P4_016_CUDA_PACKAGE_MAX_BYTES = 1024 * 1024
P4_016_CUDA_SHARD_MAX_BYTES = 1024 * 1024
P4_016_CUDA_SHARD_MAX_ENTRIES = 1024
P4_016_CUDA_PACKAGE_MAX_ENTRIES = 100_000
P4_016_CUDA_BASE_IMAGE = (
    "pytorch/pytorch@sha256:db80a41f8428644cebcb3d75b0b62df334ab6c0e75785951eb25f48bfbd42407"
)
P4_016_CUDA_UV_IMAGE = (
    "ghcr.io/astral-sh/uv@sha256:f6edac8c6d516a01a5387a8655c97481e0db46dd0a62ab62f41e5b2294376f6e"
)
P4_016_CUDA_SCANNER_IMAGE = (
    "aquasec/trivy@sha256:62b1e65e8869bc4b4c6aa4fa2b21595256c7c2f6018a9d9ad61caf87187c1969"
)
P4_016_CUDA_TRAINING_SEEDS = (4_016_001, 4_016_002, 4_016_003)

type GitCommitSha = Annotated[str, Field(pattern=r"^[0-9a-f]{40}$")]
type PositiveInt = Annotated[int, Strict(), Field(ge=1, le=(2**53) - 1)]
type RelativePackagePath = Annotated[
    str,
    StringConstraints(
        strict=True,
        min_length=1,
        max_length=512,
        pattern=r"^[a-z0-9][a-z0-9._/-]*$",
    ),
]


class CudaTrainingError(ValueError):
    """The CUDA package, action, trainer, or runtime is unsafe to use."""

    def __init__(
        self,
        message: str,
        *,
        event: str = "p4-016.cuda-admission-failed",
    ) -> None:
        super().__init__(message)
        self.event = event


class CudaPackageRole(StrEnum):
    DATA_CONFIG = "DATA_CONFIG"
    TRAINING_MEDIA = "TRAINING_MEDIA"
    TRAINING_LABEL = "TRAINING_LABEL"
    VALIDATION_MEDIA = "VALIDATION_MEDIA"
    VALIDATION_LABEL = "VALIDATION_LABEL"
    CANDIDATE_MANIFEST = "CANDIDATE_MANIFEST"
    MEMBERSHIP = "MEMBERSHIP"
    SUPERVISION = "SUPERVISION"
    SUPERVISION_POLICY = "SUPERVISION_POLICY"
    BASE_MODEL = "BASE_MODEL"


_EXACT_ROLE_PATHS = {
    CudaPackageRole.DATA_CONFIG: "dataset.yaml",
    CudaPackageRole.CANDIDATE_MANIFEST: "contracts/candidate-manifest.jsonl",
    CudaPackageRole.MEMBERSHIP: "contracts/membership.jsonl",
    CudaPackageRole.SUPERVISION: "contracts/supervision.jsonl",
    CudaPackageRole.SUPERVISION_POLICY: "contracts/supervision-policy.json",
    CudaPackageRole.BASE_MODEL: "weights/yolo26s-base.pt",
}
_PARTITION_ROLE_PREFIXES = {
    CudaPackageRole.TRAINING_MEDIA: ("images/train/", {".jpeg", ".jpg", ".png"}),
    CudaPackageRole.TRAINING_LABEL: ("labels/train/", {".txt"}),
    CudaPackageRole.VALIDATION_MEDIA: (
        "images/validation/",
        {".jpeg", ".jpg", ".png"},
    ),
    CudaPackageRole.VALIDATION_LABEL: ("labels/validation/", {".txt"}),
}
_EXPECTED_CONTROL_ROLES = frozenset(_EXACT_ROLE_PATHS)
_FORBIDDEN_PATH_COMPONENTS = frozenset(
    {
        "blind-final",
        "credentials",
        "incoming",
        "quarantine",
        "retired",
        "review-exports",
        "source-archives",
    }
)


def _validate_relative_package_path(value: str) -> PurePosixPath:
    if "\\" in value or value.startswith("/") or "//" in value:
        raise ValueError("CUDA package path must be canonical and relative")
    path = PurePosixPath(value)
    if (
        path.as_posix() != value
        or path.is_absolute()
        or any(part in {"", ".", ".."} or part.startswith(".") for part in path.parts)
        or any(part in _FORBIDDEN_PATH_COMPONENTS for part in path.parts)
    ):
        raise ValueError("CUDA package path is outside the approved relative boundary")
    return path


class CudaPackageEntryV1(ContractModel):
    relative_path: RelativePackagePath
    role: CudaPackageRole
    blob: BlobIdentity

    @model_validator(mode="after")
    def _bind_role_to_path(self) -> CudaPackageEntryV1:
        path = _validate_relative_package_path(self.relative_path)
        exact = _EXACT_ROLE_PATHS.get(self.role)
        if exact is not None:
            if self.relative_path != exact:
                raise ValueError("CUDA package control role has the wrong path")
            return self
        prefix, suffixes = _PARTITION_ROLE_PREFIXES[self.role]
        if not self.relative_path.startswith(prefix) or path.suffix not in suffixes:
            raise ValueError("CUDA package partition role has the wrong path")
        if len(path.parts) != 3 or not path.stem:
            raise ValueError("CUDA package sample path is malformed")
        return self


class CudaPackageShardV1(ContractModel):
    """One bounded canonical page of the relative package inventory."""

    schema_version: Literal[1] = 1
    shard_id: str = Field(pattern=r"^shard-[0-9]{5}$")
    entries: tuple[CudaPackageEntryV1, ...] = Field(
        min_length=1,
        max_length=P4_016_CUDA_SHARD_MAX_ENTRIES,
    )

    @field_validator("entries")
    @classmethod
    def _sort_entries(
        cls, values: tuple[CudaPackageEntryV1, ...]
    ) -> tuple[CudaPackageEntryV1, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.relative_path))
        if len({item.relative_path for item in ordered}) != len(ordered):
            raise ValueError("CUDA package shard paths must be unique")
        return ordered

    def canonical_bytes(self) -> bytes:
        return canonical_bytes(
            cast(JsonValue, self.model_dump(mode="json")),
            max_bytes=P4_016_CUDA_SHARD_MAX_BYTES,
        )

    @classmethod
    def from_json(cls, raw: bytes | str) -> CudaPackageShardV1:
        value = parse_json_strict(raw, max_bytes=P4_016_CUDA_SHARD_MAX_BYTES)
        try:
            result = cls.model_validate(value)
        except (TypeError, ValueError) as error:
            raise CudaTrainingError("CUDA package shard is invalid") from error
        raw_bytes = raw.encode("utf-8") if isinstance(raw, str) else raw
        if not hmac.compare_digest(raw_bytes, result.canonical_bytes()):
            raise CudaTrainingError("CUDA package shard is not canonical")
        return result


class CudaPackageShardReferenceV1(ContractModel):
    shard_id: str = Field(pattern=r"^shard-[0-9]{5}$")
    relative_path: RelativePackagePath
    artifact: CanonicalRecordIdentity

    @model_validator(mode="after")
    def _bind_shard_path(self) -> CudaPackageShardReferenceV1:
        expected = f"inventory/{self.shard_id}.json"
        if self.relative_path != expected:
            raise ValueError("CUDA package shard path does not match its identity")
        return self


class P4016CudaPackageManifestV1(ContractModel):
    """Bounded root manifest for a sharded, path-independent candidate input tree."""

    schema_version: Literal[1] = 1
    package_id: Literal["p4-016-candidate-data-v1"] = "p4-016-candidate-data-v1"
    claim_boundary: Literal["relative-candidate-inputs-only"] = "relative-candidate-inputs-only"
    candidate_manifest: CanonicalRecordIdentity
    partial_label_policy_sha256: Sha256Digest
    training_samples: PositiveInt
    validation_samples: PositiveInt
    total_entries: PositiveInt
    shards: tuple[CudaPackageShardReferenceV1, ...] = Field(min_length=1, max_length=128)
    blind_final_entries: Literal[0] = 0

    @field_validator(
        "training_samples",
        "validation_samples",
        "total_entries",
        "blind_final_entries",
        mode="before",
    )
    @classmethod
    def _require_exact_integers(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("CUDA package counts must be exact integers")
        return value

    @field_validator("shards")
    @classmethod
    def _sort_shards(
        cls, values: tuple[CudaPackageShardReferenceV1, ...]
    ) -> tuple[CudaPackageShardReferenceV1, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.shard_id))
        if len({item.shard_id for item in ordered}) != len(ordered):
            raise ValueError("CUDA package shard identities must be unique")
        return ordered

    @model_validator(mode="after")
    def _validate_candidate_boundary(self) -> P4016CudaPackageManifestV1:
        if self.candidate_manifest != CanonicalRecordIdentity(
            sha256=P4_016_CANDIDATE_SHA256,
            byte_size=P4_016_CANDIDATE_BYTES,
        ):
            raise ValueError("CUDA package candidate manifest is not the frozen input")
        current_policy = build_development_v1_supervision_policy().content_digest
        if not hmac.compare_digest(self.partial_label_policy_sha256, current_policy):
            raise ValueError("CUDA package partial-label policy is stale")
        if self.training_samples + self.validation_samples != P4_016_CANDIDATE_ROWS:
            raise ValueError("CUDA package sample counts do not cover the frozen candidates")
        expected_entries = (2 * P4_016_CANDIDATE_ROWS) + len(_EXPECTED_CONTROL_ROLES)
        if self.total_entries != expected_entries:
            raise ValueError("CUDA package entry count does not cover the frozen package")
        return self

    def canonical_bytes(self) -> bytes:
        return canonical_bytes(
            cast(JsonValue, self.model_dump(mode="json")),
            max_bytes=P4_016_CUDA_PACKAGE_MAX_BYTES,
        )

    @property
    def content_digest(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()

    @classmethod
    def from_json(cls, raw: bytes | str) -> P4016CudaPackageManifestV1:
        value = parse_json_strict(raw, max_bytes=P4_016_CUDA_PACKAGE_MAX_BYTES)
        try:
            result = cls.model_validate(value)
        except (TypeError, ValueError) as error:
            raise CudaTrainingError("CUDA package manifest is invalid") from error
        raw_bytes = raw.encode("utf-8") if isinstance(raw, str) else raw
        if not hmac.compare_digest(raw_bytes, result.canonical_bytes()):
            raise CudaTrainingError("CUDA package manifest is not canonical")
        return result


class P4016CudaContainerBuildV1(ContractModel):
    schema_version: Literal[1] = 1
    build_id: Literal["p4-016-linux-amd64-cuda-v1"] = "p4-016-linux-amd64-cuda-v1"
    target_os: Literal["linux"] = "linux"
    target_architecture: Literal["x86_64"] = "x86_64"
    base_image: Literal[
        "pytorch/pytorch@sha256:db80a41f8428644cebcb3d75b0b62df334ab6c0e75785951eb25f48bfbd42407"
    ] = "pytorch/pytorch@sha256:db80a41f8428644cebcb3d75b0b62df334ab6c0e75785951eb25f48bfbd42407"
    uv_image: Literal[
        "ghcr.io/astral-sh/uv@sha256:f6edac8c6d516a01a5387a8655c97481e0db46dd0a62ab62f41e5b2294376f6e"
    ] = "ghcr.io/astral-sh/uv@sha256:f6edac8c6d516a01a5387a8655c97481e0db46dd0a62ab62f41e5b2294376f6e"
    scanner_image: Literal[
        "aquasec/trivy@sha256:62b1e65e8869bc4b4c6aa4fa2b21595256c7c2f6018a9d9ad61caf87187c1969"
    ] = "aquasec/trivy@sha256:62b1e65e8869bc4b4c6aa4fa2b21595256c7c2f6018a9d9ad61caf87187c1969"
    dockerfile: BlobIdentity
    dependency_lock: BlobIdentity
    bootstrap_user: Literal["0:0"] = "0:0"
    runtime_user: Literal["65532:65532"] = "65532:65532"
    entrypoint: Literal["/opt/warehouse-vpc/.venv/bin/python -m warehouse_vpc.cuda_entrypoint"] = (
        "/opt/warehouse-vpc/.venv/bin/python -m warehouse_vpc.cuda_entrypoint"
    )
    runtime_network_allowed: Literal[False] = False
    automatic_downloads_allowed: Literal[False] = False
    aws_credentials_allowed: Literal[False] = False

    def canonical_bytes(self) -> bytes:
        return canonical_bytes(cast(JsonValue, self.model_dump(mode="json")))

    @property
    def content_digest(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()


class P4016CudaActionV1(ContractModel):
    """Separate non-authorizing action proposal for the frozen CUDA candidate run."""

    schema_version: Literal[1] = 1
    action_id: Literal["p4-016-development-v1-cuda"] = "p4-016-development-v1-cuda"
    decision_reference: Literal["d4-023"] = "d4-023"
    authorization_gates: tuple[Literal["G4-COMPUTE"], Literal["G4-TRAIN"]] = (
        "G4-COMPUTE",
        "G4-TRAIN",
    )
    execution_authorized: Literal[False] = False
    development_only: Literal[True] = True
    promotion_authorized: Literal[False] = False
    deployment_authorized: Literal[False] = False
    candidate_selection_authorized: Literal[False] = False
    paid_compute_authorized: Literal[False] = False
    data_upload_authorized: Literal[False] = False
    image_push_authorized: Literal[False] = False
    network_access_allowed: Literal[False] = False
    automatic_downloads_allowed: Literal[False] = False
    telemetry_allowed: Literal[False] = False
    repository_commit: GitCommitSha
    package_manifest: CanonicalRecordIdentity
    container_build: CanonicalRecordIdentity
    candidate_manifest_sha256: Literal[
        "78f3f61149c26863a69792ec4a1b419db1925eef6e13cf04e7d928b9c07e9154"
    ] = "78f3f61149c26863a69792ec4a1b419db1925eef6e13cf04e7d928b9c07e9154"
    gate_packet_sha256: Literal[
        "5961711f49f468dacbc718cfec60dfe0f59d7355cfce0295899d5802e7eaa30d"
    ] = "5961711f49f468dacbc718cfec60dfe0f59d7355cfce0295899d5802e7eaa30d"
    baseline_report_sha256: Literal[
        "dc27473d5cfb038f84c3eeeecf9a457e03dc3409f87cd662bc146fa3127552e8"
    ] = "dc27473d5cfb038f84c3eeeecf9a457e03dc3409f87cd662bc146fa3127552e8"
    base_model_sha256: Literal[
        "646f8bc3fe0a656803d95c294f7852321748cb29d13466a1af8862e2db384a1b"
    ] = "646f8bc3fe0a656803d95c294f7852321748cb29d13466a1af8862e2db384a1b"
    partial_label_policy_sha256: Sha256Digest
    split_seed: Literal[4_016_000] = 4_016_000
    training_seeds: tuple[PositiveInt, PositiveInt, PositiveInt] = P4_016_CUDA_TRAINING_SEEDS
    maximum_epochs_per_seed: Literal[80] = 80
    early_stopping_patience_epochs: Literal[15] = 15
    maximum_attempts_per_seed: Literal[12] = 12
    maximum_wall_time_seconds_per_attempt: Literal[7_200] = 7_200
    checkpoint_every_epochs: Literal[1] = 1
    image_size: Literal[640] = 640
    batch_size: Literal[4] = 4
    maximum_workers: Literal[2] = 2
    effective_workers: Literal[2] = 2
    device: Literal["cuda:0"] = "cuda:0"
    cuda_device_count: Literal[1] = 1
    accelerator_model: Literal["NVIDIA A10G"] = "NVIDIA A10G"
    platform_os: Literal["linux"] = "linux"
    platform_architecture: Literal["x86_64"] = "x86_64"
    python_version: Literal["3.12.3"] = "3.12.3"
    torch_version: Literal["2.13.0"] = "2.13.0"
    torch_cuda_version: Literal["13.0"] = "13.0"
    ultralytics_version: Literal["8.4.114"] = "8.4.114"
    cache: Literal[False] = False
    mosaic: Annotated[float, Field(ge=0.0, le=0.0)] = 0.0
    mixup: Annotated[float, Field(ge=0.0, le=0.0)] = 0.0
    cutmix: Annotated[float, Field(ge=0.0, le=0.0)] = 0.0
    copy_paste: Annotated[float, Field(ge=0.0, le=0.0)] = 0.0
    blind_final_accesses: Literal[0] = 0

    @field_validator(
        "split_seed",
        "maximum_epochs_per_seed",
        "early_stopping_patience_epochs",
        "maximum_attempts_per_seed",
        "maximum_wall_time_seconds_per_attempt",
        "checkpoint_every_epochs",
        "image_size",
        "batch_size",
        "maximum_workers",
        "effective_workers",
        "cuda_device_count",
        "blind_final_accesses",
        mode="before",
    )
    @classmethod
    def _require_exact_integers(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("CUDA action integers must be exact")
        return value

    @field_validator("training_seeds", mode="after")
    @classmethod
    def _bind_training_seeds(cls, value: tuple[int, int, int]) -> tuple[int, int, int]:
        if value != P4_016_CUDA_TRAINING_SEEDS:
            raise ValueError("CUDA action training seeds changed")
        return value

    @field_validator("mosaic", "mixup", "cutmix", "copy_paste", mode="before")
    @classmethod
    def _require_zero_probabilities(cls, value: object) -> object:
        if type(value) not in {int, float} or value != 0:
            raise ValueError("CUDA action augmentation probabilities must be numeric zero")
        return value

    @model_validator(mode="after")
    def _bind_current_partial_label_policy(self) -> P4016CudaActionV1:
        expected = build_development_v1_supervision_policy().content_digest
        if not hmac.compare_digest(self.partial_label_policy_sha256, expected):
            raise ValueError("CUDA action partial-label policy is stale")
        return self

    def canonical_bytes(self) -> bytes:
        return canonical_bytes(cast(JsonValue, self.model_dump(mode="json")))

    @property
    def content_digest(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()

    @classmethod
    def from_json(cls, raw: bytes | str) -> P4016CudaActionV1:
        value = parse_json_strict(raw, max_bytes=128 * 1024)
        try:
            result = cls.model_validate(value)
        except (TypeError, ValueError) as error:
            raise CudaTrainingError("CUDA action is invalid") from error
        raw_bytes = raw.encode("utf-8") if isinstance(raw, str) else raw
        if not hmac.compare_digest(raw_bytes, result.canonical_bytes()):
            raise CudaTrainingError("CUDA action is not canonical")
        return result


class CudaRuntimeObservationV1(ContractModel):
    platform_os: str
    platform_architecture: str
    python_version: str
    torch_version: str
    torch_cuda_version: str | None
    ultralytics_version: str
    cuda_available: bool
    cuda_device_count: int
    selected_device_index: int | None
    selected_device_name: str | None
    cpu_fallback_used: Literal[False] = False

    @field_validator("cuda_available", mode="before")
    @classmethod
    def _require_boolean(cls, value: object) -> object:
        if type(value) is not bool:
            raise ValueError("CUDA availability must be a boolean")
        return value

    @field_validator("cuda_device_count", "selected_device_index", mode="before")
    @classmethod
    def _require_integer_or_none(cls, value: object) -> object:
        if value is not None and type(value) is not int:
            raise ValueError("CUDA device observations must be exact integers")
        return value


def observe_cuda_runtime() -> CudaRuntimeObservationV1:
    """Collect safe runtime facts without selecting another device or downloading anything."""

    available = torch.cuda.is_available()
    count = torch.cuda.device_count() if available else 0
    selected = torch.cuda.current_device() if available and count else None
    name = torch.cuda.get_device_name(selected) if selected is not None else None
    return CudaRuntimeObservationV1(
        platform_os=platform.system().casefold(),
        platform_architecture=platform.machine().casefold(),
        python_version=platform.python_version(),
        torch_version=torch.__version__.split("+")[0],
        torch_cuda_version=torch.version.cuda,
        ultralytics_version=importlib.metadata.version("ultralytics"),
        cuda_available=available,
        cuda_device_count=count,
        selected_device_index=selected,
        selected_device_name=name,
    )


def admit_cuda_runtime(action: P4016CudaActionV1, observation: CudaRuntimeObservationV1) -> None:
    expected = (
        action.platform_os,
        action.platform_architecture,
        action.python_version,
        action.torch_version,
        action.torch_cuda_version,
        action.ultralytics_version,
        True,
        action.cuda_device_count,
        0,
        action.accelerator_model,
        False,
    )
    actual = (
        observation.platform_os,
        observation.platform_architecture,
        observation.python_version,
        observation.torch_version,
        observation.torch_cuda_version,
        observation.ultralytics_version,
        observation.cuda_available,
        observation.cuda_device_count,
        observation.selected_device_index,
        observation.selected_device_name,
        observation.cpu_fallback_used,
    )
    if actual != expected:
        raise CudaTrainingError("CUDA runtime does not match the frozen execution profile")


@dataclass(frozen=True, slots=True)
class VerifiedCudaDataPackage:
    root: Path
    manifest: P4016CudaPackageManifestV1
    shards: tuple[CudaPackageShardV1, ...]


def _hash_file(path: Path, *, expected_size: int) -> str:
    digest = hashlib.sha256()
    total = 0
    try:
        with path.open("rb") as handle:
            while chunk := handle.read(1024 * 1024):
                total += len(chunk)
                if total > expected_size:
                    raise CudaTrainingError("CUDA package file exceeds its declared size")
                digest.update(chunk)
    except OSError as error:
        raise CudaTrainingError("CUDA package file is unreadable") from error
    if total != expected_size:
        raise CudaTrainingError("CUDA package file size changed")
    return digest.hexdigest()


def validate_cuda_package_inventory(
    manifest: P4016CudaPackageManifestV1,
    shards: tuple[CudaPackageShardV1, ...],
) -> tuple[CudaPackageEntryV1, ...]:
    if tuple(item.shard_id for item in shards) != tuple(item.shard_id for item in manifest.shards):
        raise CudaTrainingError("CUDA package shard inventory changed")
    entries = tuple(entry for shard in shards for entry in shard.entries)
    if len(entries) != manifest.total_entries or len(entries) > P4_016_CUDA_PACKAGE_MAX_ENTRIES:
        raise CudaTrainingError("CUDA package aggregate entry count changed")
    if len({item.relative_path for item in entries}) != len(entries):
        raise CudaTrainingError("CUDA package aggregate paths are not unique")
    controls = [entry.role for entry in entries if entry.role in _EXPECTED_CONTROL_ROLES]
    if set(controls) != _EXPECTED_CONTROL_ROLES or len(controls) != len(_EXPECTED_CONTROL_ROLES):
        raise CudaTrainingError("CUDA package requires exactly one of every control artifact")
    entry_by_role = {entry.role: entry for entry in entries}
    if entry_by_role[CudaPackageRole.CANDIDATE_MANIFEST].blob != BlobIdentity(
        sha256=P4_016_CANDIDATE_SHA256,
        byte_size=P4_016_CANDIDATE_BYTES,
        media_type="application/x-ndjson",
    ):
        raise CudaTrainingError("CUDA package candidate bytes are not exact")
    if entry_by_role[CudaPackageRole.BASE_MODEL].blob != BlobIdentity(
        sha256=P4_016_MODEL_SHA256,
        byte_size=P4_016_MODEL_BYTES,
        media_type="application/vnd.pytorch",
    ):
        raise CudaTrainingError("CUDA package base model is not exact")
    partition_samples: dict[str, set[str]] = {}
    for partition, media_role, label_role, expected_count in (
        (
            "train",
            CudaPackageRole.TRAINING_MEDIA,
            CudaPackageRole.TRAINING_LABEL,
            manifest.training_samples,
        ),
        (
            "validation",
            CudaPackageRole.VALIDATION_MEDIA,
            CudaPackageRole.VALIDATION_LABEL,
            manifest.validation_samples,
        ),
    ):
        media = {
            PurePosixPath(item.relative_path).stem for item in entries if item.role is media_role
        }
        labels = {
            PurePosixPath(item.relative_path).stem for item in entries if item.role is label_role
        }
        if len(media) != expected_count or media != labels:
            raise CudaTrainingError(f"CUDA package {partition} sample pairs are incomplete")
        partition_samples[partition] = media
    if partition_samples["train"] & partition_samples["validation"]:
        raise CudaTrainingError("CUDA package partitions are not disjoint")
    return entries


def verify_cuda_data_package(
    *, root: Path, manifest: P4016CudaPackageManifestV1
) -> VerifiedCudaDataPackage:
    """Verify an exact relative tree without following links or trusting filenames."""

    try:
        package_root = root.resolve(strict=True)
        root_state = root.stat(follow_symlinks=False)
    except OSError as error:
        raise CudaTrainingError("CUDA package root is unavailable") from error
    if root != package_root or root.is_symlink() or not stat.S_ISDIR(root_state.st_mode):
        raise CudaTrainingError("CUDA package root is not an exact directory")
    expected_files: dict[str, BlobIdentity] = {}
    shards: list[CudaPackageShardV1] = []
    for reference in manifest.shards:
        shard_path = package_root.joinpath(*PurePosixPath(reference.relative_path).parts)
        try:
            shard_state = shard_path.stat(follow_symlinks=False)
        except OSError as error:
            raise CudaTrainingError("CUDA package shard is unavailable") from error
        if (
            shard_path.is_symlink()
            or not stat.S_ISREG(shard_state.st_mode)
            or shard_state.st_nlink != 1
            or shard_state.st_size != reference.artifact.byte_size
        ):
            raise CudaTrainingError("CUDA package shard is not an exact regular file")
        shard_payload = shard_path.read_bytes()
        if not hmac.compare_digest(
            hashlib.sha256(shard_payload).hexdigest(), reference.artifact.sha256
        ):
            raise CudaTrainingError("CUDA package shard identity changed")
        shard = CudaPackageShardV1.from_json(shard_payload)
        if shard.shard_id != reference.shard_id:
            raise CudaTrainingError("CUDA package shard identity and content disagree")
        shards.append(shard)
        expected_files[reference.relative_path] = BlobIdentity(
            sha256=reference.artifact.sha256,
            byte_size=reference.artifact.byte_size,
            media_type="application/json",
        )
    entries = validate_cuda_package_inventory(manifest, tuple(shards))
    for entry in entries:
        expected_files[entry.relative_path] = entry.blob
    observed: set[str] = set()
    for current, directories, files in os.walk(package_root, followlinks=False):
        current_path = Path(current)
        for name in directories:
            directory = current_path / name
            if directory.is_symlink():
                raise CudaTrainingError("CUDA package contains a linked directory")
        for name in files:
            path = current_path / name
            try:
                relative = path.relative_to(package_root).as_posix()
                state = path.stat(follow_symlinks=False)
            except (OSError, ValueError) as error:
                raise CudaTrainingError("CUDA package file is unavailable") from error
            if path.is_symlink() or not stat.S_ISREG(state.st_mode) or state.st_nlink != 1:
                raise CudaTrainingError("CUDA package entry is not an independent regular file")
            blob = expected_files.get(relative)
            if blob is None:
                raise CudaTrainingError("CUDA package contains an unlisted file")
            if state.st_size != blob.byte_size or not hmac.compare_digest(
                _hash_file(path, expected_size=blob.byte_size), blob.sha256
            ):
                raise CudaTrainingError("CUDA package file identity changed")
            observed.add(relative)
    if observed != set(expected_files):
        raise CudaTrainingError("CUDA package is missing a declared file")
    return VerifiedCudaDataPackage(root=package_root, manifest=manifest, shards=tuple(shards))


_CUDA_TRAINING_OVERRIDES: dict[str, object] = {
    "batch": 4,
    "cache": False,
    "copy_paste": 0.0,
    "cutmix": 0.0,
    "device": 0,
    "epochs": 80,
    "imgsz": 640,
    "mixup": 0.0,
    "mosaic": 0.0,
    "patience": 15,
    "save_period": 1,
    "workers": 2,
}


def validate_cuda_training_overrides(
    overrides: dict[str, Any], *, expected_epochs: Literal[1, 80] = 80
) -> None:
    for key, expected in _CUDA_TRAINING_OVERRIDES.items():
        if key == "epochs":
            expected = expected_epochs
        value = overrides.get(key)
        if type(value) is not type(expected) or value != expected:
            raise CudaTrainingError(f"CUDA trainer override {key} is not exact")


class CudaPartialLabelDetectionTrainer(DetectionTrainer):
    """CUDA-only trainer seam with the frozen partial-label and worker boundaries."""

    def __init__(
        self,
        *args: Any,
        supervision: dict[str, PartialLabelSampleSupervisionV1],
        expected_epochs: Literal[1, 80] = 80,
        **kwargs: Any,
    ) -> None:
        overrides = kwargs.get("overrides")
        if not isinstance(overrides, dict):
            raise CudaTrainingError("CUDA trainer overrides are required")
        validate_cuda_training_overrides(overrides, expected_epochs=expected_epochs)
        self._warehouse_supervision = dict(supervision)
        if not self._warehouse_supervision:
            raise CudaTrainingError("CUDA trainer supervision cannot be empty")
        super().__init__(*args, **kwargs)
        if (
            self.args.workers != 2
            or self.args.device != "0"
            or self.device.type != "cuda"
            or self.device.index != 0
        ):
            raise CudaTrainingError("CUDA trainer effective device or workers changed")

    def set_model_attributes(self) -> None:
        super().set_model_attributes()  # type: ignore[no-untyped-call]
        validate_partial_label_augmentation_arguments(self.args)
        _materialize_partial_label_criterion(cast(nn.Module, self.model))

    def preprocess_batch(self, batch: dict[str, Any]) -> dict[str, Any]:
        return _attach_batch_supervision(
            super().preprocess_batch(batch), self._warehouse_supervision
        )

    def get_validator(self) -> _PartialLabelDetectionValidator:
        cast(Any, self).loss_names = ("box_loss", "cls_loss", "dfl_loss")
        return _PartialLabelDetectionValidator(
            self.test_loader,
            save_dir=self.save_dir,
            args=copy(self.args),
            _callbacks=self.callbacks,
            supervision=self._warehouse_supervision,
        )


def build_cuda_container_contract(*, repository_root: Path) -> P4016CudaContainerBuildV1:
    dockerfile = repository_root / "containers" / "p4-016-cuda" / "Dockerfile"
    lockfile = repository_root / "uv.lock"
    entries: list[BlobIdentity] = []
    for path, media_type in (
        (dockerfile, "text/x-dockerfile"),
        (lockfile, "application/toml"),
    ):
        payload = path.read_bytes()
        entries.append(
            BlobIdentity(
                sha256=hashlib.sha256(payload).hexdigest(),
                byte_size=len(payload),
                media_type=media_type,
            )
        )
    return P4016CudaContainerBuildV1(dockerfile=entries[0], dependency_lock=entries[1])


def build_cuda_action(
    *,
    repository_commit: str,
    package_manifest: P4016CudaPackageManifestV1,
    container_build: P4016CudaContainerBuildV1,
) -> P4016CudaActionV1:
    package_bytes = package_manifest.canonical_bytes()
    build_bytes = container_build.canonical_bytes()
    return P4016CudaActionV1(
        repository_commit=repository_commit,
        package_manifest=CanonicalRecordIdentity(
            sha256=hashlib.sha256(package_bytes).hexdigest(),
            byte_size=len(package_bytes),
        ),
        container_build=CanonicalRecordIdentity(
            sha256=hashlib.sha256(build_bytes).hexdigest(),
            byte_size=len(build_bytes),
        ),
        partial_label_policy_sha256=package_manifest.partial_label_policy_sha256,
    )


def _build_probe() -> None:
    import cv2

    distributions = importlib.metadata.packages_distributions().get("cv2")
    if distributions != ["opencv-python-headless"] or not cv2.__version__:
        raise CudaTrainingError("CUDA container OpenCV runtime is not exact")
    observation = observe_cuda_runtime()
    expected_without_gpu = (
        "linux",
        "x86_64",
        "3.12.3",
        "2.13.0",
        "13.0",
        "8.4.114",
    )
    actual_without_gpu = (
        observation.platform_os,
        observation.platform_architecture,
        observation.python_version,
        observation.torch_version,
        observation.torch_cuda_version,
        observation.ultralytics_version,
    )
    if actual_without_gpu != expected_without_gpu:
        raise CudaTrainingError("CUDA container build identity is not exact")
    print('{"event":"p4-016.cuda-build-probe-passed"}')


def _require_sagemaker_runtime_contract() -> None:
    """Probe the provider boundary after the entrypoint drops privileges."""

    getresuid = getattr(os, "getresuid", None)
    getresgid = getattr(os, "getresgid", None)
    if (
        getresuid is None
        or getresgid is None
        or getresuid() != (65532, 65532, 65532)
        or getresgid() != (65532, 65532, 65532)
    ):
        raise CudaTrainingError("CUDA runtime identity is not bounded")
    try:
        status = Path("/proc/self/status").read_text(encoding="utf-8")
        values = {
            key: value.strip()
            for line in status.splitlines()
            if ":" in line
            for key, value in (line.split(":", 1),)
        }
        capabilities = tuple(values[key] for key in ("CapPrm", "CapEff", "CapAmb"))
        no_new_privileges = values["NoNewPrivs"]
    except (KeyError, OSError, ValueError) as error:
        raise CudaTrainingError("CUDA runtime capability state is unavailable") from error
    if any(int(value, 16) != 0 for value in capabilities) or no_new_privileges != "1":
        raise CudaTrainingError("CUDA runtime retained a privilege boundary")

    expected_environment = {
        "SM_MODEL_DIR": "/opt/ml/model",
        "SM_OUTPUT_DIR": "/opt/ml/output/data",
    }
    if any(os.environ.get(key) != value for key, value in expected_environment.items()):
        raise CudaTrainingError("SageMaker managed path environment changed")

    for path in (
        Path("/opt/ml/input/data/training"),
        Path("/opt/ml/input/data/control"),
    ):
        if path.is_symlink() or not path.is_dir() or not os.access(path, os.R_OK | os.X_OK):
            raise CudaTrainingError("SageMaker input channel is unavailable")

    for path in (
        Path("/opt/ml/model"),
        Path("/opt/ml/output/data"),
        Path("/opt/ml/checkpoints"),
    ):
        if path.is_symlink() or not path.is_dir():
            raise CudaTrainingError("SageMaker managed output path is unsafe")
        descriptor: int | None = None
        marker = ".warehouse-vpc-runtime-probe"
        try:
            directory = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                descriptor = os.open(
                    marker,
                    os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                    0o600,
                    dir_fd=directory,
                )
                if os.write(descriptor, b"p4-016\n") != 7:
                    raise CudaTrainingError("SageMaker managed output probe was incomplete")
                os.fsync(descriptor)
                os.close(descriptor)
                descriptor = None
                os.unlink(marker, dir_fd=directory)
            finally:
                os.close(directory)
        except (CudaTrainingError, OSError) as error:
            if descriptor is not None:
                os.close(descriptor)
            raise CudaTrainingError("SageMaker managed output path is not writable") from error


def _write_sagemaker_preflight_receipt() -> None:
    payload = b'{"event":"p4-016.sagemaker-preflight-passed"}\n'
    destination = Path("/opt/ml/output/data/p4-016-sagemaker-preflight.json")
    try:
        descriptor = os.open(
            destination,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
            0o600,
        )
        try:
            if os.write(descriptor, payload) != len(payload):
                raise CudaTrainingError("SageMaker preflight receipt was incomplete")
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
    except OSError as error:
        raise CudaTrainingError("SageMaker preflight receipt could not be retained") from error


def _main() -> int:
    parser = argparse.ArgumentParser(description="P4-016 CUDA package admission")
    subcommands = parser.add_subparsers(dest="command", required=True)
    subcommands.add_parser("build-probe", help="verify immutable build-time identities")
    subcommands.add_parser(
        "runtime-contract-probe",
        help="verify the local SageMaker mount and privilege contract",
    )
    admit = subcommands.add_parser("admit-runtime", help="admit exact GPU and package inputs")
    admit.add_argument("--action", type=Path, required=True)
    admit.add_argument("--package-manifest", type=Path, required=True)
    admit.add_argument("--package-root", type=Path, required=True)
    run = subcommands.add_parser(
        "run-training", help="run the currently admitted CUDA training purpose"
    )
    run.add_argument("--action", type=Path, required=True)
    run.add_argument("--package-manifest", type=Path, required=True)
    run.add_argument("--package-root", type=Path, required=True)
    run.add_argument("--purpose", choices=("CUDA_SMOKE",), required=True)
    run.add_argument("--seed", type=int, required=True)
    run.add_argument("--attempt", type=int, required=True)
    preflight = subcommands.add_parser(
        "sagemaker-preflight",
        help="verify exact provider, GPU and package compatibility without training",
    )
    preflight.add_argument("--action", type=Path, required=True)
    preflight.add_argument("--package-manifest", type=Path, required=True)
    preflight.add_argument("--package-root", type=Path, required=True)
    arguments = parser.parse_args()
    try:
        if arguments.command == "build-probe":
            _build_probe()
        elif arguments.command == "runtime-contract-probe":
            _build_probe()
            _require_sagemaker_runtime_contract()
            print('{"event":"p4-016.cuda-runtime-contract-passed"}')
        elif arguments.command == "admit-runtime":
            _require_sagemaker_runtime_contract()
            action = P4016CudaActionV1.from_json(arguments.action.read_bytes())
            manifest = P4016CudaPackageManifestV1.from_json(arguments.package_manifest.read_bytes())
            manifest_bytes = manifest.canonical_bytes()
            if action.package_manifest != CanonicalRecordIdentity(
                sha256=hashlib.sha256(manifest_bytes).hexdigest(),
                byte_size=len(manifest_bytes),
            ):
                raise CudaTrainingError("CUDA action and package manifest disagree")
            verify_cuda_data_package(root=arguments.package_root, manifest=manifest)
            admit_cuda_runtime(action, observe_cuda_runtime())
            print('{"event":"p4-016.cuda-runtime-admitted"}')
        elif arguments.command == "sagemaker-preflight":
            _build_probe()
            _require_sagemaker_runtime_contract()
            action = P4016CudaActionV1.from_json(arguments.action.read_bytes())
            manifest = P4016CudaPackageManifestV1.from_json(arguments.package_manifest.read_bytes())
            manifest_bytes = manifest.canonical_bytes()
            if action.package_manifest != CanonicalRecordIdentity(
                sha256=hashlib.sha256(manifest_bytes).hexdigest(),
                byte_size=len(manifest_bytes),
            ):
                raise CudaTrainingError("CUDA action and package manifest disagree")
            verify_cuda_data_package(root=arguments.package_root, manifest=manifest)
            admit_cuda_runtime(action, observe_cuda_runtime())
            _write_sagemaker_preflight_receipt()
            print('{"event":"p4-016.sagemaker-preflight-passed"}')
        else:
            from warehouse_vpc.modeling.cuda_execution import execute_cuda_smoke_training

            _require_sagemaker_runtime_contract()
            action = P4016CudaActionV1.from_json(arguments.action.read_bytes())
            manifest = P4016CudaPackageManifestV1.from_json(arguments.package_manifest.read_bytes())
            package = verify_cuda_data_package(root=arguments.package_root, manifest=manifest)
            admit_cuda_runtime(action, observe_cuda_runtime())
            report = execute_cuda_smoke_training(
                action=action,
                package=package,
                seed=arguments.seed,
                attempt=arguments.attempt,
                model_directory=Path("/opt/ml/model"),
                output_directory=Path("/opt/ml/output/data"),
                checkpoint_directory=Path("/opt/ml/checkpoints"),
            )
            print(
                '{"event":"p4-016.cuda-smoke-succeeded","report_sha256":"'
                f"{report.content_digest}" + '"}'
            )
    except CudaTrainingError as error:
        print('{"event":"' + error.event + '"}')
        return 1
    except (OSError, ValueError):
        print('{"event":"p4-016.cuda-admission-failed"}')
        return 1
    return 0


__all__ = [
    "CudaPackageEntryV1",
    "CudaPackageRole",
    "CudaPackageShardReferenceV1",
    "CudaPackageShardV1",
    "CudaPartialLabelDetectionTrainer",
    "CudaRuntimeObservationV1",
    "CudaTrainingError",
    "P4016CudaActionV1",
    "P4016CudaContainerBuildV1",
    "P4016CudaPackageManifestV1",
    "VerifiedCudaDataPackage",
    "admit_cuda_runtime",
    "build_cuda_action",
    "build_cuda_container_contract",
    "observe_cuda_runtime",
    "validate_cuda_package_inventory",
    "validate_cuda_training_overrides",
    "verify_cuda_data_package",
]


if __name__ == "__main__":
    raise SystemExit(_main())
