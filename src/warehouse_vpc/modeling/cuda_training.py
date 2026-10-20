"""Fail-closed P4-016 Linux/CUDA packaging and runtime-admission boundary."""

from __future__ import annotations

import argparse
import hashlib
import hmac
import importlib.metadata
import math
import os
import platform
import random
import stat
import time
import traceback
import warnings
from copy import copy
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import Annotated, Any, Literal, cast, no_type_check

import numpy as np
import torch
from pydantic import Field, Strict, StringConstraints, field_validator, model_validator
from torch import distributed as dist
from torch import nn
from torch.utils.data import DataLoader
from ultralytics.data.build import seed_worker
from ultralytics.data.dataset import YOLODataset
from ultralytics.models.yolo.detect import DetectionTrainer
from ultralytics.utils import LOGGER, RANK, colorstr
from ultralytics.utils.torch_utils import autocast, unset_deterministic, unwrap_model
from ultralytics.utils.tqdm import TQDM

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
P4_016_CUDA_LOADER_SEED = 6_148_914_691_236_517_205
P4_016_CUDA_SAMPLER_SEED = 6_148_914_691_236_517_206
_CUDA_RESUME_SAFE_FAILURE_EVENTS = frozenset(
    {
        "p4-016.cuda-resume-child-trainer-construction-failed",
        "p4-016.cuda-resume-child-training-loop-failed",
        "p4-016.cuda-resume-qualification-failed",
    }
)
_CUDA_DIAGNOSTIC_MAX_CHAIN = 8
_CUDA_DIAGNOSTIC_MAX_FRAMES = 16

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


def _emit_cuda_diagnostic(error: BaseException, *, event: str) -> None:
    """Emit bounded development diagnostics without exception data or absolute paths."""

    chain: list[dict[str, JsonValue]] = []
    frames: list[dict[str, JsonValue]] = []
    current: BaseException | None = error
    seen: set[int] = set()
    while (
        current is not None
        and len(chain) < _CUDA_DIAGNOSTIC_MAX_CHAIN
        and id(current) not in seen
    ):
        seen.add(id(current))
        exception_type = type(current)
        module = exception_type.__module__
        item: dict[str, JsonValue] = {
            "exception": exception_type.__qualname__,
            "module": module,
        }
        # Warehouse exceptions use fixed developer-authored messages. External
        # exceptions can contain paths, payload fragments, or provider details,
        # so their messages remain redacted while their type and frames survive.
        if module.startswith("warehouse_vpc."):
            message = str(current)
            if message and len(message) <= 256 and message.isprintable():
                item["message"] = message
        chain.append(item)
        remaining = _CUDA_DIAGNOSTIC_MAX_FRAMES - len(frames)
        if remaining > 0 and current.__traceback__ is not None:
            for frame in traceback.extract_tb(current.__traceback__, limit=remaining):
                frames.append(
                    {
                        "exception_index": len(chain) - 1,
                        "file": Path(frame.filename).name,
                        "function": frame.name,
                        "line": frame.lineno,
                    }
                )
        current = current.__cause__ or current.__context__
    print(
        canonical_bytes(
            cast(
                JsonValue,
                {
                    "event": "p4-016.cuda-development-diagnostic",
                    "exceptions": chain,
                    "failure_event": event,
                    "frames": frames,
                },
            )
        ).decode("utf-8"),
        flush=True,
    )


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


class P4016CudaResumePredecessorV1(ContractModel):
    """One exact prior action allowed to bridge a completed candidate checkpoint."""

    schema_version: Literal[1] = 1
    predecessor_id: Literal["p4-016-cuda-resume-predecessor-v1"] = (
        "p4-016-cuda-resume-predecessor-v1"
    )
    action: CanonicalRecordIdentity
    container_build: CanonicalRecordIdentity
    source_attempt: Annotated[int, Strict(), Field(ge=1, le=11)]
    target_attempts: Annotated[
        tuple[Annotated[int, Strict(), Field(ge=2, le=12)], ...],
        Field(min_length=1, max_length=3),
    ]
    completed_epochs: Annotated[int, Strict(), Field(ge=1, le=79)]

    @model_validator(mode="after")
    def _bind_attempts(self) -> P4016CudaResumePredecessorV1:
        if self.target_attempts != tuple(sorted(set(self.target_attempts))) or any(
            target <= self.source_attempt for target in self.target_attempts
        ):
            raise ValueError(
                "CUDA resume predecessor targets must be unique ordered successors"
            )
        return self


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
    resume_predecessor: P4016CudaResumePredecessorV1 | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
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
    maximum_wall_time_seconds_per_attempt: Literal[43_200] = 43_200
    runtime_extension_authorization: Literal[
        "p4-016-candidate-runtime-extension-2026-10-19"
    ] = "p4-016-candidate-runtime-extension-2026-10-19"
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
    overrides: dict[str, Any], *, expected_epochs: Literal[1, 2, 80] = 80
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
        expected_epochs: Literal[1, 2, 80] = 80,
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


class _CudaIsolatedYOLODataset(YOLODataset):
    """Keep Ultralytics' derived label cache outside immutable SageMaker input."""

    def __init__(self, *args: Any, warehouse_cache_root: Path, **kwargs: Any) -> None:
        self._warehouse_cache_root = warehouse_cache_root
        self._warehouse_epoch: int | None = None
        if self._warehouse_cache_root.exists() or self._warehouse_cache_root.is_symlink():
            if self._warehouse_cache_root.is_symlink() or not self._warehouse_cache_root.is_dir():
                raise CudaTrainingError("CUDA dataset cache root is unsafe")
        else:
            self._warehouse_cache_root.mkdir(mode=0o700)
        super().__init__(*args, **kwargs)

    def set_warehouse_epoch(self, epoch: int) -> None:
        if type(epoch) is not int or epoch < 0:
            raise CudaTrainingError("CUDA dataset epoch is invalid")
        self._warehouse_epoch = epoch

    def __getitem__(self, index: int) -> dict[str, Any]:
        """Make every stochastic transform a pure function of epoch and sample index."""

        if self._warehouse_epoch is None:
            return super().__getitem__(index)
        seed = (4_016_001 + self._warehouse_epoch * 1_000_003 + index) % (2**32)
        python_state = random.getstate()
        numpy_state = np.random.get_state()
        torch_state = torch.get_rng_state()
        try:
            random.seed(seed)
            np.random.seed(seed)
            torch.manual_seed(seed)
            return super().__getitem__(index)
        finally:
            random.setstate(python_state)
            np.random.set_state(numpy_state)
            torch.set_rng_state(torch_state)

    def _load_or_scan_cache(
        self, cache_path: Path, cache_hash: str
    ) -> tuple[dict[str, Any], bool]:
        if cache_path.name not in {"train.cache", "validation.cache"}:
            raise CudaTrainingError("CUDA dataset cache identity changed")
        isolated = self._warehouse_cache_root / cache_path.name
        return super()._load_or_scan_cache(isolated, cache_hash)


class CudaResumablePartialLabelDetectionTrainer(CudaPartialLabelDetectionTrainer):
    """CUDA trainer with epoch-bounded worker lifetime and restorable data order."""

    _warehouse_last_optimizer_step: int
    _warehouse_selected_checkpoint: BlobIdentity | None

    @property
    def warehouse_samples_consumed(self) -> int:
        """Return the exact training-sample trace position for callback admission."""

        return len(self._warehouse_sample_order)

    def _prepare_epoch_data_order(self, epoch: int) -> None:
        """Bind sampling and worker augmentation seeds to the absolute epoch."""

        loader_generator = getattr(self.train_loader, "generator", None)
        sampler_generator = getattr(self.train_loader.sampler, "generator", None)
        if (
            not isinstance(loader_generator, torch.Generator)
            or not isinstance(sampler_generator, torch.Generator)
            or loader_generator is sampler_generator
        ):
            raise CudaTrainingError("resumable CUDA epoch generators changed")
        set_epoch = getattr(self.train_loader.dataset, "set_warehouse_epoch", None)
        if not callable(set_epoch):
            raise CudaTrainingError("resumable CUDA dataset epoch control changed")
        set_epoch(epoch)
        loader_generator.manual_seed(P4_016_CUDA_LOADER_SEED + 2 * epoch)
        sampler_generator.manual_seed(P4_016_CUDA_SAMPLER_SEED + 2 * epoch)

    def __init__(
        self,
        *args: Any,
        sample_id_by_media_path: dict[str, str],
        resume_archive: object | None = None,
        trace_prefix: tuple[tuple[str, ...], tuple[dict[str, float], ...]] = ((), ()),
        **kwargs: Any,
    ) -> None:
        if not sample_id_by_media_path or len(sample_id_by_media_path) != len(
            set(sample_id_by_media_path.values())
        ):
            raise CudaTrainingError("resumable CUDA sample identity mapping is invalid")
        self._warehouse_sample_id_by_media_path = dict(sample_id_by_media_path)
        self._warehouse_resume_archive = resume_archive
        self._warehouse_sample_order = list(trace_prefix[0])
        self._warehouse_metric_trace = [dict(item) for item in trace_prefix[1]]
        self._warehouse_last_optimizer_step = -1
        self._warehouse_selected_checkpoint = None
        super().__init__(*args, **kwargs)

    def _setup_train(self) -> None:
        super()._setup_train()  # type: ignore[no-untyped-call]
        if self._warehouse_resume_archive is not None:
            from warehouse_vpc.modeling.cuda_resume import (
                VerifiedCudaResumeArchive,
                restore_cuda_trainer_state,
            )

            if not isinstance(self._warehouse_resume_archive, VerifiedCudaResumeArchive):
                raise CudaTrainingError("resumable CUDA archive type changed")
            completed_epochs = self._warehouse_resume_archive.bundle.progress.completed_epochs
            if completed_epochs < 1 or completed_epochs >= self.epochs:
                raise CudaTrainingError("resumable CUDA archive horizon changed")
            self.start_epoch = completed_epochs
            restored = restore_cuda_trainer_state(
                trainer=self,
                archive=self._warehouse_resume_archive,
            )
            if self._warehouse_sample_order and tuple(self._warehouse_sample_order) != (
                restored.sample_order
            ):
                raise CudaTrainingError("resumable CUDA sample trace prefix changed")
            if self._warehouse_metric_trace and tuple(self._warehouse_metric_trace) != (
                restored.metric_trace
            ):
                raise CudaTrainingError("resumable CUDA metric trace prefix changed")
            self._warehouse_sample_order = list(restored.sample_order)
            self._warehouse_metric_trace = [dict(item) for item in restored.metric_trace]
            self._warehouse_last_optimizer_step = restored.last_optimizer_step
            self._warehouse_selected_checkpoint = restored.selected_checkpoint

    @no_type_check
    def _do_train(self) -> None:
        """Perform the full training loop including setup, epoch iteration, validation, and final evaluation."""
        if self.world_size > 1:
            self._setup_ddp()
        self._setup_train()

        nb = len(self.train_loader)  # number of batches
        nw = self._get_warmup_iterations(nb)
        last_opt_step = self._warehouse_last_optimizer_step
        self.epoch_time = None
        self.epoch_time_start = time.time()
        self.train_time_start = time.time()
        self.run_callbacks("on_train_start")
        LOGGER.info(
            f"Image sizes {self.args.imgsz} train, {self.args.imgsz} val\n"
            f"Using {self.train_loader.num_workers * (self.world_size or 1)} dataloader workers\n"
            f"Logging results to {colorstr('bold', self.save_dir)}\n"
            f"Starting training for " + (f"{self.args.time} hours..." if self.args.time else f"{self.epochs} epochs...")
        )
        if self.args.close_mosaic:
            base_idx = (self.epochs - self.args.close_mosaic) * nb
            self.plot_idx.extend([base_idx, base_idx + 1, base_idx + 2])
        epoch = self.start_epoch
        if self.start_epoch == 0:
            self.optimizer.zero_grad()
        self._oom_retries = 0  # OOM auto-reduce counter for first epoch
        while True:
            self.epoch = epoch
            self.run_callbacks("on_train_epoch_start")
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")  # suppress 'Detected lr_scheduler.step() before optimizer.step()'
                self.scheduler.step()

            self._model_train()
            self._prepare_epoch_data_order(epoch)
            if RANK != -1:
                self.train_loader.sampler.set_epoch(epoch)
            pbar = enumerate(self.train_loader)
            # Update dataloader attributes (optional)
            if epoch == (self.epochs - self.args.close_mosaic):
                self._close_dataloader_mosaic()
                self.train_loader.reset()

            if RANK in {-1, 0}:
                if self.loss_names:
                    LOGGER.info(self.progress_string())
                pbar = TQDM(enumerate(self.train_loader), total=nb)
            self.tloss = None
            for i, batch in pbar:
                self.run_callbacks("on_train_batch_start")
                # Warmup
                ni = i + nb * epoch
                if ni < nw:
                    xi = [0, nw]  # x interp
                    self.accumulate = max(1, int(np.interp(ni, xi, [1, self.args.nbs / self.batch_size]).round()))
                    for x in self.optimizer.param_groups:
                        # Bias lr falls from 0.1 to lr0, all other lrs rise from 0.0 to lr0
                        x["lr"] = float(
                            np.interp(
                                ni,
                                xi,
                                [
                                    self.args.warmup_bias_lr if x.get("param_group") == "bias" else 0.0,
                                    x["initial_lr"] * self.lf(epoch),
                                ],
                            )
                        )
                        if "momentum" in x:
                            x["momentum"] = float(np.interp(ni, xi, [self.args.warmup_momentum, self.args.momentum]))

                # Forward
                try:
                    with autocast(self.amp, device=self.device.type):
                        batch = self.preprocess_batch(batch)
                        if self.args.compile:
                            # Decouple inference and loss calculations for improved compile performance
                            preds = self.model(batch["img"])
                            loss, self.loss_items = unwrap_model(self.model).loss(batch, preds)
                        else:
                            loss, self.loss_items = self.model(batch)
                        self.loss = loss.sum()
                        if RANK != -1:
                            self.loss *= self.world_size
                        if not self.loss_names:  # derive loss names from the criterion's loss dict on first batch
                            self.loss_names = tuple(self.loss_items)
                            if RANK in {-1, 0}:
                                LOGGER.info(self.progress_string())
                                self.metrics.update(dict.fromkeys(self.label_loss_items(prefix="val"), 0.0))
                        self.tloss = (
                            self.loss_items
                            if self.tloss is None
                            else {k: (self.tloss[k] * i + v) / (i + 1) for k, v in self.loss_items.items()}
                        )

                    # Backward
                    self.scaler.scale(self.loss).backward()
                except RuntimeError as e:
                    is_oom = "out of memory" in str(e).lower()  # torch.cuda.OutOfMemoryError requires torch>=1.13
                    if not is_oom and not any(
                        s in str(e)
                        for s in (
                            "CUBLAS_STATUS_ALLOC_FAILED",
                            "CUDNN_STATUS_INTERNAL_ERROR",
                            "unable to find an engine",
                        )
                    ):
                        raise
                    if epoch > self.start_epoch or self._oom_retries >= 3 or RANK != -1:
                        raise  # only auto-reduce during first epoch on single GPU, max 3 retries
                    self._oom_retries += 1
                    old_batch = self.batch_size
                    self.args.batch = self.batch_size = max(self.batch_size // 2, 1)
                    error = f"{self.device.type.upper()} out of memory" if is_oom else "CUDA backend memory error"
                    LOGGER.warning(
                        f"{error} with batch={old_batch}. "
                        f"Reducing to batch={self.batch_size} and retrying ({self._oom_retries}/3)."
                    )
                    batch = loss = preds = None
                    self.loss = self.loss_items = self.tloss = None
                    self._clear_memory()
                    self._build_train_pipeline()  # rebuild dataloaders, optimizer, scheduler
                    self.scheduler.last_epoch = self.start_epoch - 1
                    nb = len(self.train_loader)
                    nw = self._get_warmup_iterations(nb)
                    last_opt_step = -1
                    self._warehouse_last_optimizer_step = -1
                    self.optimizer.zero_grad()
                    break  # restart epoch loop with reduced batch size
                if ni - last_opt_step >= self.accumulate:
                    self.optimizer_step()
                    last_opt_step = ni
                    self._warehouse_last_optimizer_step = ni

                    # Timed stopping
                    if self.args.time:
                        self.stop = (time.time() - self.train_time_start) > (self.args.time * 3600)
                        if RANK != -1:  # if DDP training
                            broadcast_list = [self.stop if RANK == 0 else None]
                            dist.broadcast_object_list(broadcast_list, 0)  # broadcast 'stop' to all ranks
                            self.stop = broadcast_list[0]
                        if self.stop:  # training time exceeded
                            break

                # Log
                if RANK in {-1, 0}:
                    loss_length = len(self.tloss)
                    pbar.set_description(
                        ("%11s" * 2 + "%11.4g" * (2 + loss_length))
                        % (
                            f"{epoch + 1}/{self.epochs}",
                            f"{self._get_memory():.3g}G",  # (GB) GPU memory util
                            *self.tloss.values(),  # losses
                            batch.get("cls", batch["img"]).shape[0],  # no. of instances
                            batch["img"].shape[-1],  # imgsz, i.e 640
                        )
                    )
                    self.run_callbacks("on_batch_end")
                    if self.args.plots and ni in self.plot_idx:
                        self.plot_training_samples(batch, ni)

                self.run_callbacks("on_train_batch_end")
                if self.stop:
                    break  # allow external stop (e.g. platform cancellation) between batches
            else:
                # for/else: this block runs only when the for loop completes without break (no OOM retry)
                self._oom_retries = 0  # reset OOM counter after successful first epoch

            if self._oom_retries and not self.stop:
                continue  # OOM recovery broke the for loop, restart with reduced batch size

            if hasattr(unwrap_model(self.model).criterion, "update"):
                unwrap_model(self.model).criterion.update()

            self.lr = {f"lr/pg{ir}": x["lr"] for ir, x in enumerate(self.optimizer.param_groups)}  # for loggers

            self.run_callbacks("on_train_epoch_end")
            if RANK in {-1, 0}:
                self.ema.update_attr(self.model, include=["yaml", "nc", "args", "names", "stride", "class_weights"])

            # Validation
            final_epoch = epoch + 1 >= self.epochs
            if self.args.val or final_epoch or self.stopper.possible_stop or self.stop:
                self._clear_memory(None if self.device.type == "mps" else 0.5)  # prevent VRAM spike
                self.metrics, self.fitness = self.validate()

            # NaN recovery
            if self._handle_nan_recovery(epoch):
                continue

            self.nan_recovery_attempts = 0
            if RANK in {-1, 0}:
                self.save_metrics(metrics={**self.label_loss_items(self.tloss), **self.metrics, **self.lr})
                self.stop |= self.stopper(epoch + 1, self.fitness) or final_epoch
                if self.args.time:
                    self.stop |= (time.time() - self.train_time_start) > (self.args.time * 3600)

                # Save model
                if (self.args.save or final_epoch) and self.save_model():
                    self.run_callbacks("on_model_save")

            # Scheduler
            t = time.time()
            self.epoch_time = t - self.epoch_time_start
            self.epoch_time_start = t
            if self.args.time:
                mean_epoch_time = (t - self.train_time_start) / (epoch - self.start_epoch + 1)
                self.epochs = self.args.epochs = math.ceil(self.args.time * 3600 / mean_epoch_time)
                nw = self._get_warmup_iterations(nb)
                self._setup_scheduler()
                self.scheduler.last_epoch = self.epoch  # do not move
                self.stop |= epoch >= self.epochs  # stop if exceeded epochs
            self.run_callbacks("on_fit_epoch_end")
            # clear if memory utilization > 50%; always clear on MPS due to leak https://github.com/ultralytics/ultralytics/issues/22621
            self._clear_memory(None if self.device.type == "mps" else 0.5)

            # Early Stopping
            if RANK != -1:  # if DDP training
                broadcast_list = [self.stop if RANK == 0 else None]
                dist.broadcast_object_list(broadcast_list, 0)  # broadcast 'stop' to all ranks
                self.stop = broadcast_list[0]
            if self.stop:
                break  # must break all DDP ranks
            epoch += 1

        seconds = time.time() - self.train_time_start
        LOGGER.info(f"\n{epoch - self.start_epoch + 1} epochs completed in {seconds / 3600:.3f} hours.")
        # Do final val with best.pt
        self.final_eval()
        if RANK in {-1, 0}:
            if self.args.plots:
                self.plot_metrics()
            self.run_callbacks("on_train_end")
        self._clear_memory()
        for loader in (self.train_loader, self.test_loader):
            if hasattr(loader, "close"):
                loader.close()  # shut down persistent dataloader workers so none survive to interpreter exit
        unset_deterministic()
        self.run_callbacks("teardown")

    def preprocess_batch(self, batch: dict[str, Any]) -> dict[str, Any]:
        image_paths = batch.get("im_file")
        if not isinstance(image_paths, (list, tuple)) or not all(
            isinstance(value, str) for value in image_paths
        ):
            raise CudaTrainingError("resumable CUDA batch sample identities are unavailable")
        try:
            self._warehouse_sample_order.extend(
                self._warehouse_sample_id_by_media_path[value] for value in image_paths
            )
        except KeyError as error:
            raise CudaTrainingError("resumable CUDA batch escaped admitted membership") from error
        return super().preprocess_batch(batch)

    def capture_resume_snapshot(self) -> object:
        """Capture the just-saved full checkpoint before final stripping."""

        from warehouse_vpc.modeling.cuda_resume import (
            CudaTrainerStateSnapshot,
            capture_cuda_trainer_state,
        )

        completed_epochs = self.epoch + 1
        current_metrics = cast(dict[str, Any], self.metrics)
        fitness = cast(float, self.fitness)
        metrics = {
            key: float(value)
            for key, value in sorted({**current_metrics, "fitness": fitness}.items())
        }
        if len(self._warehouse_metric_trace) == completed_epochs - 1:
            self._warehouse_metric_trace.append(metrics)
        elif len(self._warehouse_metric_trace) != completed_epochs:
            raise CudaTrainingError("resumable CUDA metric trace position changed")
        snapshot = capture_cuda_trainer_state(
            trainer=self,
            completed_epochs=completed_epochs,
            global_step=completed_epochs * len(self.train_loader),
            samples_consumed=len(self._warehouse_sample_order),
            last_optimizer_step=self._warehouse_last_optimizer_step,
            sample_order=tuple(self._warehouse_sample_order),
            metric_trace=tuple(self._warehouse_metric_trace),
            selected_checkpoint=Path(self.last),
        )
        if self._warehouse_selected_checkpoint is None or self.best_fitness == self.fitness:
            self._warehouse_selected_checkpoint = snapshot.observation.ema_state
        return CudaTrainerStateSnapshot(
            components=snapshot.components,
            component_payloads=snapshot.component_payloads,
            observation=snapshot.observation.model_copy(
                update={"selected_checkpoint": self._warehouse_selected_checkpoint}
            ),
        )

    def get_dataloader(
        self,
        dataset_path: str,
        batch_size: int = 16,
        rank: int = -1,
        mode: str = "train",
    ) -> DataLoader[Any]:
        if rank != -1 or mode not in {"train", "val"}:
            raise CudaTrainingError("resumable CUDA dataloader scope changed")
        dataset = self.build_dataset(dataset_path, mode, batch_size)
        shuffle = mode == "train"
        if getattr(dataset, "rect", False) and shuffle:
            raise CudaTrainingError("resumable CUDA training dataset became rectangular")
        workers = self.args.workers if mode == "train" else self.args.workers * 2
        batches = (len(dataset) + batch_size - 1) // batch_size
        workers = min(os.cpu_count() or 1, workers, 0 if batches <= 1 else batches)
        loader_generator = torch.Generator()
        loader_generator.manual_seed(P4_016_CUDA_LOADER_SEED)
        loader = DataLoader(
            dataset=dataset,
            batch_size=min(batch_size, len(dataset)),
            shuffle=shuffle,
            num_workers=workers,
            prefetch_factor=4 if workers > 0 else None,
            pin_memory=self.device.type == "cuda" and torch.cuda.is_available(),
            collate_fn=getattr(dataset, "collate_fn", None),
            worker_init_fn=seed_worker,
            generator=loader_generator,
            drop_last=bool(self.args.compile and mode == "train"),
            persistent_workers=False,
        )
        sampler_generator = getattr(loader.sampler, "generator", None)
        if shuffle:
            sampler_generator = torch.Generator()
            sampler_generator.manual_seed(P4_016_CUDA_SAMPLER_SEED)
            cast(Any, loader.sampler).generator = sampler_generator
        if loader.generator is not loader_generator or (
            shuffle
            and (
                not isinstance(sampler_generator, torch.Generator)
                or sampler_generator is loader_generator
            )
        ):
            raise CudaTrainingError("resumable CUDA data-order generator changed")
        return loader

    def build_dataset(
        self, img_path: str, mode: str = "train", batch: int | None = None
    ) -> _CudaIsolatedYOLODataset:
        if mode not in {"train", "val"} or self.args.task != "detect":
            raise CudaTrainingError("resumable CUDA dataset scope changed")
        model = cast(Any, unwrap_model(cast(nn.Module, self.model)))
        stride = max(int(model.stride.max()), 32)
        return _CudaIsolatedYOLODataset(
            img_path=img_path,
            imgsz=self.args.imgsz,
            batch_size=batch,
            augment=mode == "train",
            hyp=self.args,
            rect=self.args.rect or mode == "val",
            cache=self.args.cache or None,
            single_cls=self.args.single_cls or False,
            stride=stride,
            pad=0.0 if mode == "train" else 0.5,
            prefix=cast(Any, colorstr)(f"{mode}: "),
            task=self.args.task,
            classes=self.args.classes,
            data=self.data,
            fraction=self.args.fraction if mode == "train" else 1.0,
            warehouse_cache_root=self.save_dir / "dataset-cache",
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
    resume_predecessor_action: P4016CudaActionV1 | None = None,
    resume_predecessor_container_build: P4016CudaContainerBuildV1 | None = None,
    resume_predecessor_attempt: int | None = None,
    resume_predecessor_target_attempts: tuple[int, ...] | None = None,
    resume_predecessor_completed_epochs: int | None = None,
) -> P4016CudaActionV1:
    package_bytes = package_manifest.canonical_bytes()
    build_bytes = container_build.canonical_bytes()
    action = P4016CudaActionV1(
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
    predecessor_values = (
        resume_predecessor_action,
        resume_predecessor_container_build,
        resume_predecessor_attempt,
        resume_predecessor_target_attempts,
        resume_predecessor_completed_epochs,
    )
    if all(value is None for value in predecessor_values):
        return action
    if any(value is None for value in predecessor_values):
        raise CudaTrainingError("CUDA resume predecessor authority is incomplete")
    assert resume_predecessor_action is not None
    assert resume_predecessor_container_build is not None
    assert resume_predecessor_attempt is not None
    assert resume_predecessor_target_attempts is not None
    assert resume_predecessor_completed_epochs is not None
    predecessor_build_bytes = resume_predecessor_container_build.canonical_bytes()
    predecessor_build_identity = CanonicalRecordIdentity(
        sha256=hashlib.sha256(predecessor_build_bytes).hexdigest(),
        byte_size=len(predecessor_build_bytes),
    )
    if resume_predecessor_action.container_build != predecessor_build_identity:
        raise CudaTrainingError("CUDA resume predecessor container identity changed")
    excluded = {"repository_commit", "container_build", "resume_predecessor"}
    if resume_predecessor_action.model_dump(
        mode="python", exclude=excluded, exclude_none=True
    ) != action.model_dump(mode="python", exclude=excluded, exclude_none=True):
        raise CudaTrainingError("CUDA resume predecessor training semantics changed")
    predecessor_action_bytes = resume_predecessor_action.canonical_bytes()
    values = action.model_dump(mode="python")
    values["resume_predecessor"] = P4016CudaResumePredecessorV1(
        action=CanonicalRecordIdentity(
            sha256=hashlib.sha256(predecessor_action_bytes).hexdigest(),
            byte_size=len(predecessor_action_bytes),
        ),
        container_build=predecessor_build_identity,
        source_attempt=resume_predecessor_attempt,
        target_attempts=resume_predecessor_target_attempts,
        completed_epochs=resume_predecessor_completed_epochs,
    )
    return P4016CudaActionV1.model_validate(values)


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
    run.add_argument(
        "--purpose",
        choices=("CUDA_SMOKE", "CUDA_RESUME_QUALIFICATION", "CANDIDATE_ATTEMPT"),
        required=True,
    )
    run.add_argument("--seed", type=int, required=True)
    run.add_argument("--attempt", type=int, required=True)
    resume_stage = subcommands.add_parser(
        "resume-qualification-stage",
        help="run one isolated CUDA resume-qualification child stage",
    )
    resume_stage.add_argument("--action", type=Path, required=True)
    resume_stage.add_argument("--package-manifest", type=Path, required=True)
    resume_stage.add_argument("--package-root", type=Path, required=True)
    resume_stage.add_argument("--workspace-root", type=Path, required=True)
    resume_stage.add_argument(
        "--stage", choices=("CONTROL", "INTERRUPTION", "RESUME"), required=True
    )
    resume_stage.add_argument("--seed", type=int, required=True)
    resume_stage.add_argument("--attempt", type=int, required=True)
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
        elif arguments.command == "resume-qualification-stage":
            from warehouse_vpc.modeling.cuda_execution import (
                CudaResumeQualificationStage,
                execute_cuda_resume_qualification_stage,
            )

            print('{"event":"p4-016.cuda-resume-child-started"}', flush=True)
            _require_sagemaker_runtime_contract()
            print('{"event":"p4-016.cuda-resume-child-runtime-admitted"}', flush=True)
            action = P4016CudaActionV1.from_json(arguments.action.read_bytes())
            print('{"event":"p4-016.cuda-resume-child-action-admitted"}', flush=True)
            manifest = P4016CudaPackageManifestV1.from_json(arguments.package_manifest.read_bytes())
            print('{"event":"p4-016.cuda-resume-child-manifest-admitted"}', flush=True)
            package = verify_cuda_data_package(root=arguments.package_root, manifest=manifest)
            print('{"event":"p4-016.cuda-resume-child-package-verified"}', flush=True)
            admit_cuda_runtime(action, observe_cuda_runtime())
            print('{"event":"p4-016.cuda-resume-child-cuda-admitted"}', flush=True)
            try:
                stage_report = execute_cuda_resume_qualification_stage(
                    action=action,
                    package=package,
                    seed=arguments.seed,
                    attempt=arguments.attempt,
                    stage=CudaResumeQualificationStage(arguments.stage),
                    workspace_root=arguments.workspace_root,
                )
            except Exception as error:
                # ``python -m`` gives this executable module ``__main__`` identity,
                # while the isolated execution module imports its canonical name.
                # Admit only fixed diagnostic events across that class boundary.
                event = getattr(error, "event", None)
                if event in _CUDA_RESUME_SAFE_FAILURE_EVENTS:
                    print('{"event":"' + event + '"}', flush=True)
                    return 1
                raise
            print(
                '{"event":"p4-016.cuda-resume-stage-succeeded","report_sha256":"'
                f"{stage_report.content_digest}" + '"}'
            )
        else:
            from warehouse_vpc.modeling.cuda_execution import (
                execute_cuda_candidate_training,
                execute_cuda_smoke_training,
                run_cuda_resume_qualification_processes,
            )

            _require_sagemaker_runtime_contract()
            action = P4016CudaActionV1.from_json(arguments.action.read_bytes())
            manifest = P4016CudaPackageManifestV1.from_json(arguments.package_manifest.read_bytes())
            package = verify_cuda_data_package(root=arguments.package_root, manifest=manifest)
            if arguments.purpose == "CUDA_SMOKE":
                admit_cuda_runtime(action, observe_cuda_runtime())
                smoke_report = execute_cuda_smoke_training(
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
                    f"{smoke_report.content_digest}" + '"}'
                )
            elif arguments.purpose == "CUDA_RESUME_QUALIFICATION":
                # Each qualification stage must own the only live CUDA context.
                # Initializing CUDA in this long-lived parent can prevent a fresh
                # managed-runtime child from admitting the same exclusive device.
                qualification_report = run_cuda_resume_qualification_processes(
                    action_path=arguments.action,
                    package_manifest_path=arguments.package_manifest,
                    package_root=arguments.package_root,
                    workspace_root=Path("/opt/ml/output/data/resume-qualification"),
                    seed=arguments.seed,
                    attempt=arguments.attempt,
                )
                if not qualification_report.managed_spot_eligibility_proven:
                    print(
                        '{"event":"p4-016.cuda-resume-qualification-not-equivalent",'
                        '"report_sha256":"'
                        + qualification_report.content_digest
                        + '"}'
                    )
                    return 1
                print(
                    '{"event":"p4-016.cuda-resume-qualification-succeeded",'
                    '"report_sha256":"' + qualification_report.content_digest + '"}'
                )
            else:
                admit_cuda_runtime(action, observe_cuda_runtime())
                candidate_report = execute_cuda_candidate_training(
                    action=action,
                    package=package,
                    seed=arguments.seed,
                    attempt=arguments.attempt,
                    model_directory=Path("/opt/ml/model"),
                    output_directory=Path("/opt/ml/output/data"),
                    checkpoint_directory=Path("/opt/ml/checkpoints"),
                )
                print(
                    '{"event":"p4-016.cuda-candidate-attempt-succeeded",'
                    '"report_sha256":"' + candidate_report.content_digest + '"}'
                )
    except CudaTrainingError as error:
        print('{"event":"' + error.event + '"}', flush=True)
        _emit_cuda_diagnostic(error, event=error.event)
        return 1
    except (OSError, ValueError) as error:
        event = "p4-016.cuda-admission-failed"
        print('{"event":"' + event + '"}', flush=True)
        _emit_cuda_diagnostic(error, event=event)
        return 1
    return 0


__all__ = [
    "CudaPackageEntryV1",
    "CudaPackageRole",
    "CudaPackageShardReferenceV1",
    "CudaPackageShardV1",
    "CudaPartialLabelDetectionTrainer",
    "CudaResumablePartialLabelDetectionTrainer",
    "CudaRuntimeObservationV1",
    "CudaTrainingError",
    "P4016CudaActionV1",
    "P4016CudaContainerBuildV1",
    "P4016CudaPackageManifestV1",
    "P4016CudaResumePredecessorV1",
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
