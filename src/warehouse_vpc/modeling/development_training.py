"""Bounded P4-016 current-data training preparation and partial-label trainer seam."""

from __future__ import annotations

import hashlib
import hmac
import importlib.metadata
import os
import platform
import shutil
import stat
import sys
import time
from collections import Counter, defaultdict
from copy import copy
from dataclasses import dataclass
from enum import StrEnum
from fractions import Fraction
from pathlib import Path, PurePosixPath
from typing import Annotated, Any, Literal, cast

import psutil
import torch
import yaml
from pydantic import Field, field_validator, model_validator
from torch import nn
from ultralytics.models import yolo
from ultralytics.models.yolo.detect import DetectionTrainer
from ultralytics.utils import DEFAULT_CFG

from warehouse_vpc.contracts.canonical import JsonValue, canonical_bytes, parse_json_strict
from warehouse_vpc.contracts.envelope import Sha256Digest
from warehouse_vpc.contracts.model import ContractModel
from warehouse_vpc.modeling.annotations import SourceAnnotation
from warehouse_vpc.modeling.characterization import (
    ADDVERB_CLASS_NAMES,
    ADDVERB_SHA256,
    LOCO_ANNOTATION_SHA256,
    LOCO_MEDIA_SHA256,
)
from warehouse_vpc.modeling.construction_ppe import CONSTRUCTION_PPE_SHA256
from warehouse_vpc.modeling.contracts import CanonicalClass
from warehouse_vpc.modeling.curation import (
    SourceClassUse,
    build_current_source_aware_curation_policy,
)
from warehouse_vpc.modeling.curation_manifests import CurationOutcome, CurationRecordV1
from warehouse_vpc.modeling.intake import ModelingWorkspace, verify_admitted_input
from warehouse_vpc.modeling.partial_label import (
    P4_014B_CLASS_ORDER,
    PARTIAL_LABEL_SAMPLE_IDS_KEY,
    PartialLabelBatchSupervisionV1,
    PartialLabelSampleSupervisionV1,
    attach_partial_label_supervision,
    build_development_v1_sample_supervision,
    build_development_v1_supervision_policy,
    install_partial_label_trainer_adapter,
    validate_partial_label_augmentation_arguments,
)
from warehouse_vpc.modeling.source_adapters import (
    CONSTRUCTION_PPE_CLASS_NAMES,
    MAX_SOURCE_ANNOTATION_BYTES,
    _coco_annotations,
    _coco_categories,
    _coco_images,
    _coco_source_annotation,
    _parse_dataset_json,
    _parse_yolo_labels,
    _read_bounded,
    source_media_identity,
    source_sample_identity,
)

P4_016_CANDIDATE_SHA256 = "78f3f61149c26863a69792ec4a1b419db1925eef6e13cf04e7d928b9c07e9154"
P4_016_CANDIDATE_BYTES = 29_824_220
P4_016_CANDIDATE_ROWS = 17_870
P4_016_GATE_PACKET_SHA256 = "5961711f49f468dacbc718cfec60dfe0f59d7355cfce0295899d5802e7eaa30d"
P4_016_BASELINE_REPORT_SHA256 = "dc27473d5cfb038f84c3eeeecf9a457e03dc3409f87cd662bc146fa3127552e8"
P4_016_MODEL_SHA256 = "646f8bc3fe0a656803d95c294f7852321748cb29d13466a1af8862e2db384a1b"
P4_016_MODEL_BYTES = 20_422_725
P4_016_SPLIT_SEED = 4_016_000
P4_016_SMOKE_SAMPLES_PER_PARTITION = 64
P4_016_MAX_CANDIDATE_LINE_BYTES = 256 * 1024
P4_016_MAX_ACTION_BYTES = 128 * 1024
P4_016_MAX_REPORT_BYTES = 128 * 1024
P4_016_MAX_DERIVED_MEDIA_BYTES = 128 * 1024 * 1024

type GitCommitSha = Annotated[str, Field(pattern=r"^[0-9a-f]{40}$")]


class DevelopmentTrainingError(ValueError):
    """P4-016 preparation or trainer integration is not safe to continue."""


@dataclass(frozen=True, slots=True)
class DevelopmentSplit:
    train: tuple[CurationRecordV1, ...]
    validation: tuple[CurationRecordV1, ...]


@dataclass(frozen=True, slots=True)
class _SourceRecord:
    media_path: Path
    width: int
    height: int
    annotations: tuple[SourceAnnotation, ...]
    annotation_sha256: str


@dataclass(frozen=True, slots=True)
class _CocoAnnotationSample:
    source_sample_id: str
    relative_path: PurePosixPath
    width: int
    height: int
    annotations: tuple[SourceAnnotation, ...]


@dataclass(frozen=True, slots=True)
class PreparedSmokeDataset:
    root: Path
    data_yaml: Path
    base_model: Path
    membership: Path
    membership_sha256: str
    supervision: dict[str, PartialLabelSampleSupervisionV1]
    train_count: int
    validation_count: int


class P4016SmokeActionV1(ContractModel):
    """Exact non-cloud action proposed for the first P4-016 execution checkpoint."""

    schema_version: Literal[1] = 1
    action_id: Literal["p4-016-development-v1-smoke"] = "p4-016-development-v1-smoke"
    decision_reference: Literal["d4-023"] = "d4-023"
    authorization_gate: Literal["G4-TRAIN"] = "G4-TRAIN"
    execution_authorized: Literal[False] = False
    development_only: Literal[True] = True
    promotion_authorized: Literal[False] = False
    deployment_authorized: Literal[False] = False
    candidate_selection_authorized: Literal[False] = False
    validation_metrics_qualified: Literal[False] = False
    paid_compute_authorized: Literal[False] = False
    network_access_allowed: Literal[False] = False
    automatic_downloads_allowed: Literal[False] = False
    telemetry_allowed: Literal[False] = False
    repository_commit: GitCommitSha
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
    base_model_bytes: Literal[20_422_725] = 20_422_725
    partial_label_policy_sha256: Sha256Digest
    membership_sha256: Sha256Digest
    split_seed: Literal[4_016_000] = 4_016_000
    training_seed: Literal[4_016_000] = 4_016_000
    training_samples: Literal[64] = 64
    validation_samples: Literal[64] = 64
    epochs: Literal[1] = 1
    attempts: Literal[2] = 2
    maximum_wall_time_seconds_per_attempt: Literal[600] = 600
    maximum_resident_bytes: Literal[12_884_901_888] = 12_884_901_888
    maximum_retained_artifact_bytes: Literal[53_687_091_200] = 53_687_091_200
    image_size: Literal[640] = 640
    batch_size: Literal[4] = 4
    maximum_workers: Literal[2] = 2
    effective_workers: Literal[0] = 0
    device: Literal["mps"] = "mps"
    platform_os: Literal["darwin"] = "darwin"
    platform_architecture: Literal["arm64"] = "arm64"
    python_version: Literal["3.12.13"] = "3.12.13"
    torch_version: Literal["2.13.0"] = "2.13.0"
    ultralytics_version: Literal["8.4.114"] = "8.4.114"
    cache: Literal[False] = False
    mosaic: Annotated[float, Field(ge=0.0, le=0.0)] = 0.0
    mixup: Annotated[float, Field(ge=0.0, le=0.0)] = 0.0
    cutmix: Annotated[float, Field(ge=0.0, le=0.0)] = 0.0
    copy_paste: Annotated[float, Field(ge=0.0, le=0.0)] = 0.0
    blind_final_accesses: Literal[0] = 0

    @field_validator(
        "split_seed",
        "training_seed",
        "training_samples",
        "validation_samples",
        "epochs",
        "attempts",
        "maximum_wall_time_seconds_per_attempt",
        "maximum_resident_bytes",
        "maximum_retained_artifact_bytes",
        "image_size",
        "batch_size",
        "maximum_workers",
        "effective_workers",
        "base_model_bytes",
        "blind_final_accesses",
        mode="before",
    )
    @classmethod
    def _require_exact_integers(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("P4-016 smoke integers must be exact")
        return value

    @field_validator("mosaic", "mixup", "cutmix", "copy_paste", mode="before")
    @classmethod
    def _require_exact_probabilities(cls, value: object) -> object:
        if type(value) not in {int, float} or value != 0:
            raise ValueError("P4-016 smoke probabilities must be exact numeric zeros")
        return value

    @model_validator(mode="after")
    def _bind_current_partial_label_policy(self) -> P4016SmokeActionV1:
        expected = build_development_v1_supervision_policy().content_digest
        if not hmac.compare_digest(self.partial_label_policy_sha256, expected):
            raise ValueError("P4-016 smoke partial-label policy is stale")
        return self

    def canonical_bytes(self) -> bytes:
        return canonical_bytes(
            cast(JsonValue, self.model_dump(mode="json")),
            max_bytes=P4_016_MAX_ACTION_BYTES,
        )

    @property
    def content_digest(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()

    @classmethod
    def from_json(cls, raw: bytes | str) -> P4016SmokeActionV1:
        value = parse_json_strict(raw, max_bytes=P4_016_MAX_ACTION_BYTES)
        if not isinstance(value, dict) or type(value.get("schema_version")) is not int:
            raise DevelopmentTrainingError("P4-016 smoke action version is invalid")
        action = cls.model_validate(value)
        supplied = raw.encode("utf-8") if isinstance(raw, str) else raw
        if not hmac.compare_digest(supplied, action.canonical_bytes()):
            raise DevelopmentTrainingError("P4-016 smoke action is not canonical")
        return action


class P4016SmokeOutcome(StrEnum):
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"


class P4016SmokeFailureCode(StrEnum):
    ACTION_INVALID = "action-invalid"
    DATASET_INVALID = "dataset-invalid"
    ENVIRONMENT_INVALID = "environment-invalid"
    MPS_UNAVAILABLE = "mps-unavailable"
    RESOURCE_BOUND_EXCEEDED = "resource-bound-exceeded"
    TRAINER_FAILED = "trainer-failed"
    WALL_TIME_EXCEEDED = "wall-time-exceeded"


class P4016SmokeReportV1(ContractModel):
    """Safe terminal record for one exact bounded smoke action."""

    schema_version: Literal[1] = 1
    report_id: Literal["p4-016-development-v1-smoke"] = "p4-016-development-v1-smoke"
    action_sha256: Sha256Digest
    outcome: P4016SmokeOutcome
    failure_code: P4016SmokeFailureCode | None = None
    attempt: Literal[1, 2]
    training_samples: Literal[64] = 64
    validation_samples: Literal[64] = 64
    epochs_completed: Literal[0, 1]
    checkpoint_sha256: Sha256Digest | None = None
    elapsed_milliseconds: int
    peak_resident_bytes: int
    network_access_allowed: Literal[False] = False
    development_only: Literal[True] = True
    performance_claim_authorized: Literal[False] = False
    promotion_authorized: Literal[False] = False

    @field_validator(
        "training_samples",
        "validation_samples",
        "attempt",
        "epochs_completed",
        "elapsed_milliseconds",
        "peak_resident_bytes",
        mode="before",
    )
    @classmethod
    def _require_exact_report_integers(cls, value: object) -> object:
        if type(value) is not int or value < 0:
            raise ValueError("P4-016 smoke report integers must be exact and non-negative")
        return value

    @model_validator(mode="after")
    def _require_terminal_consistency(self) -> P4016SmokeReportV1:
        if self.outcome is P4016SmokeOutcome.SUCCEEDED:
            if (
                self.failure_code is not None
                or self.epochs_completed != 1
                or self.checkpoint_sha256 is None
                or self.elapsed_milliseconds == 0
            ):
                raise ValueError("successful P4-016 smoke report is incomplete")
        elif (
            self.failure_code is None
            or self.epochs_completed != 0
            or self.checkpoint_sha256 is not None
        ):
            raise ValueError("failed P4-016 smoke report contains success claims")
        return self

    def canonical_bytes(self) -> bytes:
        return canonical_bytes(
            cast(JsonValue, self.model_dump(mode="json")),
            max_bytes=P4_016_MAX_REPORT_BYTES,
        )

    @property
    def content_digest(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()

    @classmethod
    def from_json(cls, raw: bytes | str) -> P4016SmokeReportV1:
        value = parse_json_strict(raw, max_bytes=P4_016_MAX_REPORT_BYTES)
        if not isinstance(value, dict) or type(value.get("schema_version")) is not int:
            raise DevelopmentTrainingError("P4-016 smoke report version is invalid")
        report = cls.model_validate(value)
        supplied = raw.encode("utf-8") if isinstance(raw, str) else raw
        if not hmac.compare_digest(supplied, report.canonical_bytes()):
            raise DevelopmentTrainingError("P4-016 smoke report is not canonical")
        return report


def admit_smoke_child_report(
    *, action: P4016SmokeActionV1, returncode: int, payload: bytes
) -> P4016SmokeReportV1:
    """Admit an exact child report while preserving honest terminal failures."""

    report = P4016SmokeReportV1.from_json(payload)
    expected_returncode = 0 if report.outcome is P4016SmokeOutcome.SUCCEEDED else 1
    if report.action_sha256 != action.content_digest or returncode != expected_returncode:
        raise DevelopmentTrainingError("P4-016 child report does not match its process result")
    return report


def persist_smoke_child_report(path: Path, report: P4016SmokeReportV1) -> None:
    """Write one canonical child result to an owner-only single-link file."""

    _write_private(path, report.canonical_bytes())


def load_smoke_child_report(
    *, path: Path, action: P4016SmokeActionV1, returncode: int
) -> P4016SmokeReportV1:
    """Load one exact private child-result file and bind it to process status."""

    try:
        state = path.stat(follow_symlinks=False)
    except OSError as error:
        raise DevelopmentTrainingError("P4-016 child report is unavailable") from error
    if (
        path.is_symlink()
        or not stat.S_ISREG(state.st_mode)
        or state.st_uid != os.geteuid()
        or stat.S_IMODE(state.st_mode) != 0o600
        or state.st_nlink != 1
        or state.st_size < 1
        or state.st_size > P4_016_MAX_REPORT_BYTES
    ):
        raise DevelopmentTrainingError("P4-016 child report state is invalid")
    initial = path.read_bytes()
    payload = _stable_exact_bytes(
        path,
        expected_size=state.st_size,
        expected_sha256=hashlib.sha256(initial).hexdigest(),
    )
    return admit_smoke_child_report(action=action, returncode=returncode, payload=payload)


def _sha256_file(path: Path, *, maximum_bytes: int) -> str:
    digest = hashlib.sha256()
    total = 0
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            total += len(chunk)
            if total > maximum_bytes:
                raise DevelopmentTrainingError("training artifact exceeds its byte boundary")
            digest.update(chunk)
    if total == 0:
        raise DevelopmentTrainingError("training artifact is empty")
    return digest.hexdigest()


def execute_smoke_training(
    *,
    action: P4016SmokeActionV1,
    prepared: PreparedSmokeDataset,
    output_root: Path,
    attempt: Literal[1, 2],
) -> P4016SmokeReportV1:
    """Run one approved action inside the caller's operating-system network sandbox."""

    started = time.monotonic_ns()
    try:
        action = P4016SmokeActionV1.model_validate(action.model_dump(mode="python"))
    except (AttributeError, TypeError, ValueError):
        return P4016SmokeReportV1(
            action_sha256=action.content_digest,
            outcome=P4016SmokeOutcome.FAILED,
            failure_code=P4016SmokeFailureCode.ACTION_INVALID,
            attempt=attempt,
            epochs_completed=0,
            elapsed_milliseconds=max(
                0,
                (time.monotonic_ns() - started) // 1_000_000,
            ),
            peak_resident_bytes=0,
        )
    process = psutil.Process()

    def resident_bytes() -> int:
        total = 0
        for observed in (process, *process.children(recursive=True)):
            try:
                total += observed.memory_info().rss
            except (psutil.AccessDenied, psutil.NoSuchProcess, psutil.ZombieProcess):
                continue
        return total

    peak_resident_bytes = resident_bytes()

    def report_failure(code: P4016SmokeFailureCode) -> P4016SmokeReportV1:
        return P4016SmokeReportV1(
            action_sha256=action.content_digest,
            outcome=P4016SmokeOutcome.FAILED,
            failure_code=code,
            attempt=attempt,
            epochs_completed=0,
            elapsed_milliseconds=max(0, (time.monotonic_ns() - started) // 1_000_000),
            peak_resident_bytes=peak_resident_bytes,
        )

    if action.execution_authorized or action.content_digest == "0" * 64:
        return report_failure(P4016SmokeFailureCode.ACTION_INVALID)
    if os.environ.get("WAREHOUSE_VPC_P4_016_NETWORK_SANDBOX") != "1":
        return report_failure(P4016SmokeFailureCode.ENVIRONMENT_INVALID)
    if (
        platform.system().lower() != action.platform_os
        or platform.machine().lower() != action.platform_architecture
        or platform.python_version() != action.python_version
        or torch.__version__ != action.torch_version
        or importlib.metadata.version("ultralytics") != action.ultralytics_version
        or sys.version_info[:3] != (3, 12, 13)
    ):
        return report_failure(P4016SmokeFailureCode.ENVIRONMENT_INVALID)
    if action.membership_sha256 != prepared.membership_sha256:
        return report_failure(P4016SmokeFailureCode.DATASET_INVALID)
    if not torch.backends.mps.is_available() or not torch.backends.mps.is_built():
        return report_failure(P4016SmokeFailureCode.MPS_UNAVAILABLE)
    if output_root.exists() or output_root.is_symlink():
        return report_failure(P4016SmokeFailureCode.ENVIRONMENT_INVALID)
    if not output_root.parent.exists() and not output_root.parent.is_symlink():
        output_root.parent.mkdir(mode=0o700)
    try:
        _require_private_directory(output_root.parent)
    except DevelopmentTrainingError:
        return report_failure(P4016SmokeFailureCode.ENVIRONMENT_INVALID)

    def observe_resources(_trainer: Any) -> None:
        nonlocal peak_resident_bytes
        peak_resident_bytes = max(peak_resident_bytes, resident_bytes())
        if peak_resident_bytes > action.maximum_resident_bytes:
            raise DevelopmentTrainingError("training process exceeded its resident-memory bound")

    try:
        validate_partial_label_augmentation_arguments(
            type(
                "SmokeAugmentation",
                (),
                {
                    "mosaic": action.mosaic,
                    "mixup": action.mixup,
                    "cutmix": action.cutmix,
                    "copy_paste": action.copy_paste,
                    "augmentations": None,
                },
            )()
        )
        trainer = PartialLabelDetectionTrainer(
            overrides={
                "model": str(prepared.base_model),
                "data": str(prepared.data_yaml),
                "epochs": action.epochs,
                "batch": action.batch_size,
                "imgsz": action.image_size,
                "device": action.device,
                "workers": action.effective_workers,
                "cache": action.cache,
                "mosaic": action.mosaic,
                "mixup": action.mixup,
                "cutmix": action.cutmix,
                "copy_paste": action.copy_paste,
                "augmentations": None,
                "seed": action.training_seed,
                "deterministic": True,
                "project": str(output_root.parent),
                "name": output_root.name,
                "exist_ok": False,
                "save": True,
                "save_period": 1,
                "val": True,
                "patience": 15,
                "pretrained": True,
                "resume": False,
                "amp": False,
                "plots": False,
                "profile": False,
                "verbose": False,
                "close_mosaic": 0,
                "multi_scale": 0.0,
                "fraction": 1.0,
            },
            supervision=prepared.supervision,
        )
        trainer.add_callback("on_train_batch_end", observe_resources)
        trainer.add_callback("on_val_batch_end", observe_resources)
        trainer.train()  # type: ignore[no-untyped-call]
        observe_resources(trainer)
        if trainer.batch_size != action.batch_size:
            return report_failure(P4016SmokeFailureCode.RESOURCE_BOUND_EXCEEDED)
        checkpoint = trainer.last
        if checkpoint.is_symlink() or not checkpoint.exists() or not checkpoint.is_file():
            return report_failure(P4016SmokeFailureCode.TRAINER_FAILED)
        retained_bytes = 0
        for artifact in output_root.rglob("*"):
            state = artifact.stat(follow_symlinks=False)
            if artifact.is_symlink() or not (
                stat.S_ISDIR(state.st_mode) or stat.S_ISREG(state.st_mode)
            ):
                return report_failure(P4016SmokeFailureCode.TRAINER_FAILED)
            if stat.S_ISREG(state.st_mode):
                retained_bytes += state.st_size
                if retained_bytes > action.maximum_retained_artifact_bytes:
                    return report_failure(P4016SmokeFailureCode.RESOURCE_BOUND_EXCEEDED)
        checkpoint_sha256 = _sha256_file(checkpoint, maximum_bytes=2 * 1024 * 1024 * 1024)
        return P4016SmokeReportV1(
            action_sha256=action.content_digest,
            outcome=P4016SmokeOutcome.SUCCEEDED,
            attempt=attempt,
            epochs_completed=1,
            checkpoint_sha256=checkpoint_sha256,
            elapsed_milliseconds=max(1, (time.monotonic_ns() - started) // 1_000_000),
            peak_resident_bytes=peak_resident_bytes,
        )
    except DevelopmentTrainingError as error:
        if "resident-memory" in str(error):
            return report_failure(P4016SmokeFailureCode.RESOURCE_BOUND_EXCEEDED)
        return report_failure(P4016SmokeFailureCode.TRAINER_FAILED)
    except TimeoutError:
        return report_failure(P4016SmokeFailureCode.WALL_TIME_EXCEEDED)
    except Exception:  # noqa: BLE001 - persist only a bounded safe failure code
        return report_failure(P4016SmokeFailureCode.TRAINER_FAILED)


def _stable_exact_bytes(path: Path, *, expected_size: int, expected_sha256: str) -> bytes:
    if path.is_symlink():
        raise DevelopmentTrainingError("protected input cannot be a symbolic link")
    try:
        with path.open("rb") as handle:
            before = os.fstat(handle.fileno())
            if (
                not stat.S_ISREG(before.st_mode)
                or before.st_size != expected_size
                or before.st_uid != os.geteuid()
                or stat.S_IMODE(before.st_mode) != 0o600
                or before.st_nlink != 1
            ):
                raise DevelopmentTrainingError("protected input state is not exact")
            payload = handle.read(expected_size + 1)
            after = os.fstat(handle.fileno())
        current = path.stat(follow_symlinks=False)
    except OSError as error:
        raise DevelopmentTrainingError("protected input is unavailable") from error
    signatures = {
        (
            item.st_dev,
            item.st_ino,
            item.st_mode,
            item.st_size,
            item.st_mtime_ns,
            item.st_ctime_ns,
            item.st_uid,
            item.st_nlink,
        )
        for item in (before, after, current)
    }
    if (
        len(payload) != expected_size
        or len(signatures) != 1
        or not hmac.compare_digest(hashlib.sha256(payload).hexdigest(), expected_sha256)
    ):
        raise DevelopmentTrainingError("protected input identity is not exact")
    return payload


def load_current_training_candidates(workspace: ModelingWorkspace) -> tuple[CurationRecordV1, ...]:
    """Load only the exact current P4-012D candidate manifest."""

    path = workspace.runs / "p4-012d-curation" / f"candidates-{P4_016_CANDIDATE_SHA256}.jsonl"
    raw = _stable_exact_bytes(
        path,
        expected_size=P4_016_CANDIDATE_BYTES,
        expected_sha256=P4_016_CANDIDATE_SHA256,
    )
    rows: list[CurationRecordV1] = []
    for line in raw.splitlines(keepends=True):
        if not line.endswith(b"\n") or len(line) > P4_016_MAX_CANDIDATE_LINE_BYTES:
            raise DevelopmentTrainingError("candidate manifest framing is invalid")
        value = parse_json_strict(line[:-1], max_bytes=P4_016_MAX_CANDIDATE_LINE_BYTES)
        try:
            row = CurationRecordV1.model_validate(value)
        except (TypeError, ValueError) as error:
            raise DevelopmentTrainingError("candidate manifest record is invalid") from error
        if (
            row.outcome is not CurationOutcome.CANDIDATE
            or row.dependency_component_id is None
            or line != row.canonical_bytes() + b"\n"
        ):
            raise DevelopmentTrainingError("candidate manifest contains an unsafe record")
        rows.append(row)
    if len(rows) != P4_016_CANDIDATE_ROWS or len({row.record_id for row in rows}) != len(rows):
        raise DevelopmentTrainingError("candidate manifest cardinality is invalid")
    return tuple(rows)


def _seeded_digest(*values: str | int) -> str:
    payload = b"\x00".join(str(value).encode("utf-8") for value in values)
    return hashlib.sha256(payload).hexdigest()


def split_current_training_candidates(
    rows: tuple[CurationRecordV1, ...],
) -> DevelopmentSplit:
    """Create the fixed 80/20 development split without separating dependency groups."""

    groups: dict[str, list[CurationRecordV1]] = defaultdict(list)
    for row in rows:
        if row.dependency_component_id is None:
            raise DevelopmentTrainingError("candidate has no dependency component")
        groups[row.dependency_component_id].append(row)
    if len(groups) < 2:
        raise DevelopmentTrainingError("development split requires independent components")
    ordered = sorted(
        groups.items(),
        key=lambda item: (-len(item[1]), _seeded_digest(P4_016_SPLIT_SEED, item[0])),
    )
    assigned: dict[str, list[CurationRecordV1]] = {"train": [], "validation": []}
    counts = {"train": 0, "validation": 0}
    targets = {"train": 8_000, "validation": 2_000}
    for index, (_component, members) in enumerate(ordered):
        if index < 2:
            partition = ("train", "validation")[index]
        else:
            partition = min(
                targets,
                key=lambda name: (
                    Fraction(counts[name], targets[name]),
                    _seeded_digest(P4_016_SPLIT_SEED, _component, name),
                ),
            )
        assigned[partition].extend(members)
        counts[partition] += len(members)
    train = tuple(sorted(assigned["train"], key=lambda row: row.record_id))
    validation = tuple(sorted(assigned["validation"], key=lambda row: row.record_id))
    if (
        not train
        or not validation
        or {row.record_id for row in train} & {row.record_id for row in validation}
        or {row.dependency_component_id for row in train}
        & {row.dependency_component_id for row in validation}
    ):
        raise DevelopmentTrainingError("development split is not dependency-isolated")
    return DevelopmentSplit(train=train, validation=validation)


def _smoke_subset(
    rows: tuple[CurationRecordV1, ...], *, partition: str
) -> tuple[CurationRecordV1, ...]:
    if len(rows) < P4_016_SMOKE_SAMPLES_PER_PARTITION:
        raise DevelopmentTrainingError("development split is too small for the smoke boundary")
    available_classes = {
        item.canonical_class_id for row in rows for item in row.mapped_positive_counts
    }
    available_sources = {row.source_id for row in rows}
    selected: list[CurationRecordV1] = []
    selected_ids: set[str] = set()
    classes: set[CanonicalClass] = set()
    sources: set[str] = set()
    ordered = sorted(
        rows,
        key=lambda row: _seeded_digest(P4_016_SPLIT_SEED, partition, row.record_id),
    )
    while (classes != available_classes or sources != available_sources) and len(selected) < 64:
        candidates = [row for row in ordered if row.record_id not in selected_ids]
        row = min(
            candidates,
            key=lambda item: (
                -len({value.canonical_class_id for value in item.mapped_positive_counts} - classes),
                -(item.source_id not in sources),
                _seeded_digest(P4_016_SPLIT_SEED, partition, item.record_id),
            ),
        )
        selected.append(row)
        selected_ids.add(row.record_id)
        classes.update(value.canonical_class_id for value in row.mapped_positive_counts)
        sources.add(row.source_id)
    for row in ordered:
        if len(selected) == P4_016_SMOKE_SAMPLES_PER_PARTITION:
            break
        if row.record_id not in selected_ids:
            selected.append(row)
            selected_ids.add(row.record_id)
    if (
        len(selected) != P4_016_SMOKE_SAMPLES_PER_PARTITION
        or classes != available_classes
        or sources != available_sources
    ):
        raise DevelopmentTrainingError("smoke subset does not cover its available boundary")
    return tuple(sorted(selected, key=lambda row: row.record_id))


def select_smoke_split(split: DevelopmentSplit) -> DevelopmentSplit:
    """Select deterministic source/class-covering 64/64 smoke partitions."""

    return DevelopmentSplit(
        train=_smoke_subset(split.train, partition="train"),
        validation=_smoke_subset(split.validation, partition="validation"),
    )


def _safe_file_index(
    directories: tuple[tuple[Path, Path, PurePosixPath], ...],
) -> dict[str, tuple[Path, Path]]:
    result: dict[str, tuple[Path, Path]] = {}
    for directory, label_directory, relative_prefix in directories:
        if (
            directory.is_symlink()
            or not directory.is_dir()
            or label_directory.is_symlink()
            or not label_directory.is_dir()
        ):
            raise DevelopmentTrainingError("source media directory is unsafe")
        for image in sorted(directory.iterdir(), key=lambda path: path.name.encode("utf-8")):
            if image.name.startswith("."):
                continue
            if (
                image.is_symlink()
                or not image.is_file()
                or image.suffix.lower() not in {".jpg", ".jpeg", ".png"}
            ):
                raise DevelopmentTrainingError("source media directory contains an unsafe entry")
            sample_id = source_sample_identity(relative_prefix / image.name)
            label = label_directory / f"{image.stem}.txt"
            if label.is_symlink() or not label.is_file() or sample_id in result:
                raise DevelopmentTrainingError("source media/label identity is invalid")
            result[sample_id] = (image, label)
    return result


def _canonical_annotation_sha256(annotations: tuple[SourceAnnotation, ...]) -> str:
    return hashlib.sha256(
        canonical_bytes(
            cast(JsonValue, [item.model_dump(mode="json") for item in annotations]),
            max_bytes=8 * 1024 * 1024,
        )
    ).hexdigest()


def _coco_annotation_index(annotation_path: Path) -> dict[str, _CocoAnnotationSample]:
    document = _parse_dataset_json(
        _read_bounded(
            annotation_path,
            maximum_bytes=MAX_SOURCE_ANNOTATION_BYTES,
            label="P4-016 COCO annotation",
        )
    )
    if not isinstance(document, dict) or set(document) != {
        "annotations",
        "categories",
        "images",
    }:
        raise DevelopmentTrainingError("P4-016 COCO annotation schema is invalid")
    categories = _coco_categories(document["categories"])
    images = _coco_images(document["images"])
    grouped = _coco_annotations(document["annotations"], images=images, categories=categories)
    result: dict[str, _CocoAnnotationSample] = {}
    for image_id, record in images.items():
        sample_id = source_sample_identity(record.relative_path)
        annotations = tuple(
            _coco_source_annotation(
                item,
                categories=categories,
                width=record.width,
                height=record.height,
            )
            for item in sorted(grouped.get(image_id, ()), key=lambda item: item["id"])
        )
        if sample_id in result:
            raise DevelopmentTrainingError("P4-016 COCO sample identities are duplicated")
        result[sample_id] = _CocoAnnotationSample(
            source_sample_id=sample_id,
            relative_path=record.relative_path,
            width=record.width,
            height=record.height,
            annotations=annotations,
        )
    return result


def _source_records(
    workspace: ModelingWorkspace, selected: tuple[CurationRecordV1, ...]
) -> dict[tuple[str, str], _SourceRecord]:
    selected_by_source = {
        (row.source_id, row.source_sample_id): row for row in selected
    }
    if len(selected_by_source) != len(selected):
        raise DevelopmentTrainingError("selected source samples are duplicated")
    required = set(selected_by_source)
    addverb = verify_admitted_input(workspace, ADDVERB_SHA256).directory / "payload"
    construction = verify_admitted_input(workspace, CONSTRUCTION_PPE_SHA256).directory / "payload"
    loco_media = verify_admitted_input(workspace, LOCO_MEDIA_SHA256).directory / "payload"
    loco_annotation = (
        verify_admitted_input(workspace, LOCO_ANNOTATION_SHA256).directory / "source.blob"
    )
    addverb_index = _safe_file_index(
        tuple(
            (
                addverb / partition / "images",
                addverb / partition / "labels",
                PurePosixPath(partition, "images"),
            )
            for partition in ("test", "train", "valid")
        )
    )
    construction_index = _safe_file_index(
        tuple(
            (
                construction / "images" / partition,
                construction / "labels" / partition,
                PurePosixPath("images", partition),
            )
            for partition in ("test", "train", "val")
        )
    )
    loco_index = _coco_annotation_index(loco_annotation)
    result: dict[tuple[str, str], _SourceRecord] = {}
    for source_id, sample_id in sorted(required):
        if source_id == "addverb-warehouse":
            pair = addverb_index.get(sample_id)
            if pair is None:
                raise DevelopmentTrainingError("Addverb smoke sample is unavailable")
            image, label = pair
            identity = source_media_identity(image)
            annotations = _parse_yolo_labels(
                label, ADDVERB_CLASS_NAMES, width=identity.width, height=identity.height
            )
            annotation_sha256 = hashlib.sha256(
                _read_bounded(label, maximum_bytes=256 * 1024, label="P4-016 YOLO label")
            ).hexdigest()
            record = _SourceRecord(
                media_path=image,
                width=identity.width,
                height=identity.height,
                annotations=annotations,
                annotation_sha256=annotation_sha256,
            )
        elif source_id == "construction-ppe":
            pair = construction_index.get(sample_id)
            if pair is None:
                raise DevelopmentTrainingError("Construction-PPE smoke sample is unavailable")
            image, label = pair
            identity = source_media_identity(image)
            annotations = _parse_yolo_labels(
                label,
                CONSTRUCTION_PPE_CLASS_NAMES,
                width=identity.width,
                height=identity.height,
            )
            record = _SourceRecord(
                media_path=image,
                width=identity.width,
                height=identity.height,
                annotations=annotations,
                annotation_sha256=hashlib.sha256(
                    _read_bounded(
                        label,
                        maximum_bytes=256 * 1024,
                        label="P4-016 YOLO label",
                    )
                ).hexdigest(),
            )
        elif source_id == "loco":
            indexed = loco_index.get(sample_id)
            if indexed is None:
                raise DevelopmentTrainingError("LOCO smoke sample is unavailable")
            image = loco_media.joinpath(*indexed.relative_path.parts)
            identity = source_media_identity(image)
            if (identity.width, identity.height) != (indexed.width, indexed.height):
                raise DevelopmentTrainingError("LOCO media dimensions changed")
            record = _SourceRecord(
                media_path=image,
                width=indexed.width,
                height=indexed.height,
                annotations=indexed.annotations,
                annotation_sha256=_canonical_annotation_sha256(indexed.annotations),
            )
        else:
            raise DevelopmentTrainingError("smoke sample source is unsupported")
        candidate = selected_by_source[(source_id, sample_id)]
        identity = source_media_identity(record.media_path)
        if (
            candidate.media_sha256 != identity.sha256
            or candidate.annotation_sha256 != record.annotation_sha256
        ):
            raise DevelopmentTrainingError("smoke sample differs from its curation record")
        result[(source_id, sample_id)] = record
    return result


def _mapped_annotations(
    candidate: CurationRecordV1, source: _SourceRecord
) -> tuple[tuple[int, float, float, float, float], ...]:
    policy = build_current_source_aware_curation_policy()
    source_policy = next(item for item in policy.sources if item.source_id == candidate.source_id)
    rules = {item.source_label: item for item in source_policy.class_rules}
    counts: Counter[CanonicalClass] = Counter()
    rows: list[tuple[int, float, float, float, float]] = []
    for annotation in source.annotations:
        if annotation.source_label is None:
            continue
        rule = rules.get(annotation.source_label)
        if rule is None or rule.use is not SourceClassUse.POSITIVE_BOX_ONLY:
            continue
        if annotation.box is None or rule.canonical_class_id is None:
            raise DevelopmentTrainingError("mapped positive annotation has no valid box")
        pixel = annotation.box.to_pixel_box(width=source.width, height=source.height)
        center_x = ((pixel.x1 + pixel.x2) / 2.0) / source.width
        center_y = ((pixel.y1 + pixel.y2) / 2.0) / source.height
        width = (pixel.x2 - pixel.x1) / source.width
        height = (pixel.y2 - pixel.y1) / source.height
        values = (center_x, center_y, width, height)
        if any(value <= 0.0 or value > 1.0 for value in values[2:]) or any(
            value < 0.0 or value > 1.0 for value in values[:2]
        ):
            raise DevelopmentTrainingError("mapped positive box cannot become YOLO geometry")
        class_index = P4_014B_CLASS_ORDER.index(rule.canonical_class_id)
        counts[rule.canonical_class_id] += 1
        rows.append((class_index, *values))
    expected = {item.canonical_class_id: item.count for item in candidate.mapped_positive_counts}
    if dict(counts) != expected or not rows:
        raise DevelopmentTrainingError("materialized labels do not match curation counts")
    return tuple(rows)


def _mkdir_private(path: Path) -> None:
    path.mkdir(mode=0o700, exist_ok=False)
    path.chmod(0o700)


def _write_private(path: Path, payload: bytes) -> None:
    if path.exists() or path.is_symlink():
        raise DevelopmentTrainingError("derived training file already exists")
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
    except Exception:
        path.unlink(missing_ok=True)
        raise


def _data_yaml_payload(root: Path) -> bytes:
    return yaml.safe_dump(
        {
            "path": str(root),
            "train": "images/train",
            "val": "images/validation",
            "names": {index: class_id.value for index, class_id in enumerate(P4_014B_CLASS_ORDER)},
        },
        sort_keys=True,
    ).encode("utf-8")


def _require_private_directory(path: Path) -> None:
    try:
        state = path.stat(follow_symlinks=False)
    except OSError as error:
        raise DevelopmentTrainingError("prepared smoke directory is unavailable") from error
    if (
        path.is_symlink()
        or not stat.S_ISDIR(state.st_mode)
        or state.st_uid != os.geteuid()
        or stat.S_IMODE(state.st_mode) != 0o700
    ):
        raise DevelopmentTrainingError("prepared smoke directory is not private")


def _require_private_file_state(path: Path, *, maximum_bytes: int, expected_sha256: str) -> bytes:
    try:
        state = path.stat(follow_symlinks=False)
    except OSError as error:
        raise DevelopmentTrainingError("prepared smoke file is unavailable") from error
    if state.st_size < 1 or state.st_size > maximum_bytes:
        raise DevelopmentTrainingError("prepared smoke file size is invalid")
    return _stable_exact_bytes(
        path,
        expected_size=state.st_size,
        expected_sha256=expected_sha256,
    )


def _require_exact_directory_entries(path: Path, expected_names: set[str]) -> None:
    try:
        actual_names = {item.name for item in path.iterdir()}
    except OSError as error:
        raise DevelopmentTrainingError("prepared smoke directory cannot be listed") from error
    if actual_names != expected_names:
        raise DevelopmentTrainingError("prepared smoke tree contains an unlisted artifact")


def remove_prepared_smoke_caches(root: Path) -> None:
    """Remove only Ultralytics' exact derived label caches before strict reopening."""

    for cache_path in (root / "labels" / "train.cache", root / "labels" / "validation.cache"):
        if not cache_path.exists() and not cache_path.is_symlink():
            continue
        try:
            state = cache_path.stat(follow_symlinks=False)
        except OSError as error:
            raise DevelopmentTrainingError("prepared smoke cache is unavailable") from error
        if (
            cache_path.is_symlink()
            or not stat.S_ISREG(state.st_mode)
            or state.st_uid != os.geteuid()
            or state.st_nlink != 1
            or state.st_size > 64 * 1024 * 1024
        ):
            raise DevelopmentTrainingError("prepared smoke cache is unsafe")
        try:
            cache_path.unlink()
        except OSError as error:
            raise DevelopmentTrainingError("prepared smoke cache cannot be removed") from error


def prepare_smoke_dataset(
    *, workspace: ModelingWorkspace, output_root: Path
) -> PreparedSmokeDataset:
    """Materialize the exact 64/64 smoke boundary on protected external storage."""

    candidates = load_current_training_candidates(workspace)
    selected = select_smoke_split(split_current_training_candidates(candidates))
    all_selected = selected.train + selected.validation
    sources = _source_records(workspace, all_selected)
    if output_root.exists() or output_root.is_symlink():
        raise DevelopmentTrainingError("smoke dataset destination already exists")
    _mkdir_private(output_root)
    try:
        _mkdir_private(output_root / "images")
        _mkdir_private(output_root / "labels")
        for partition in ("train", "validation"):
            _mkdir_private(output_root / "images" / partition)
            _mkdir_private(output_root / "labels" / partition)
        supervision: dict[str, PartialLabelSampleSupervisionV1] = {}
        membership_lines: list[bytes] = []
        for partition, rows in (("train", selected.train), ("validation", selected.validation)):
            for candidate in rows:
                source = sources[(candidate.source_id, candidate.source_sample_id)]
                suffix = source.media_path.suffix.lower()
                destination = output_root / "images" / partition / f"{candidate.record_id}{suffix}"
                shutil.copyfile(source.media_path, destination)
                destination.chmod(0o600)
                label_rows = _mapped_annotations(candidate, source)
                label_payload = "".join(
                    f"{class_index} {center_x:.12g} {center_y:.12g} {width:.12g} {height:.12g}\n"
                    for class_index, center_x, center_y, width, height in label_rows
                ).encode("ascii")
                _write_private(
                    output_root / "labels" / partition / f"{candidate.record_id}.txt",
                    label_payload,
                )
                item = build_development_v1_sample_supervision(
                    sample_id=candidate.record_id,
                    source_id=candidate.source_id,
                    mapped_positive_class_ids=tuple(
                        item.canonical_class_id for item in candidate.mapped_positive_counts
                    ),
                )
                supervision[candidate.record_id] = item
                membership_lines.append(
                    canonical_bytes(
                        cast(
                            JsonValue,
                            {
                                "dependency_component_id": candidate.dependency_component_id,
                                "label_sha256": hashlib.sha256(label_payload).hexdigest(),
                                "media_sha256": candidate.media_sha256,
                                "media_suffix": suffix,
                                "partition": partition,
                                "record_id": candidate.record_id,
                                "source_id": candidate.source_id,
                                "source_sample_id": candidate.source_sample_id,
                                "supervision": cast(JsonValue, item.model_dump(mode="json")),
                                "supervision_sha256": hashlib.sha256(
                                    canonical_bytes(
                                        cast(JsonValue, item.model_dump(mode="json")),
                                        max_bytes=64 * 1024,
                                    )
                                ).hexdigest(),
                            },
                        ),
                        max_bytes=64 * 1024,
                    )
                    + b"\n"
                )
        membership_payload = b"".join(sorted(membership_lines))
        membership = output_root / "membership.jsonl"
        _write_private(membership, membership_payload)
        yaml_payload = _data_yaml_payload(output_root)
        data_yaml = output_root / "data.yaml"
        _write_private(data_yaml, yaml_payload)
        admitted_model = verify_admitted_input(workspace, P4_016_MODEL_SHA256)
        base_model = output_root / "yolo26s-base.pt"
        shutil.copyfile(admitted_model.directory / "source.blob", base_model)
        base_model.chmod(0o600)
        if base_model.stat(
            follow_symlinks=False
        ).st_size != P4_016_MODEL_BYTES or not hmac.compare_digest(
            hashlib.sha256(base_model.read_bytes()).hexdigest(), P4_016_MODEL_SHA256
        ):
            raise DevelopmentTrainingError("materialized base model identity is invalid")
    except Exception:
        shutil.rmtree(output_root, ignore_errors=True)
        raise
    return PreparedSmokeDataset(
        root=output_root,
        data_yaml=data_yaml,
        base_model=base_model,
        membership=membership,
        membership_sha256=hashlib.sha256(membership_payload).hexdigest(),
        supervision=supervision,
        train_count=len(selected.train),
        validation_count=len(selected.validation),
    )


def load_prepared_smoke_dataset(
    *, root: Path, expected_membership_sha256: str
) -> PreparedSmokeDataset:
    """Reopen and verify a prepared smoke boundary before trainer execution."""

    membership = root / "membership.jsonl"
    for directory in (
        root,
        root / "images",
        root / "images" / "train",
        root / "images" / "validation",
        root / "labels",
        root / "labels" / "train",
        root / "labels" / "validation",
    ):
        _require_private_directory(directory)
    payload = _require_private_file_state(
        membership,
        maximum_bytes=2 * 1024 * 1024,
        expected_sha256=expected_membership_sha256,
    )
    supervision: dict[str, PartialLabelSampleSupervisionV1] = {}
    counts: Counter[str] = Counter()
    components: dict[str, set[str]] = defaultdict(set)
    expected_images: dict[str, set[str]] = defaultdict(set)
    expected_labels: dict[str, set[str]] = defaultdict(set)
    for line in payload.splitlines(keepends=True):
        if not line.endswith(b"\n") or len(line) > 64 * 1024:
            raise DevelopmentTrainingError("prepared smoke membership framing is invalid")
        value = parse_json_strict(line[:-1], max_bytes=64 * 1024)
        if not isinstance(value, dict) or set(value) != {
            "dependency_component_id",
            "label_sha256",
            "media_sha256",
            "media_suffix",
            "partition",
            "record_id",
            "source_id",
            "source_sample_id",
            "supervision",
            "supervision_sha256",
        }:
            raise DevelopmentTrainingError("prepared smoke membership schema is invalid")
        partition = value["partition"]
        record_id = value["record_id"]
        component = value["dependency_component_id"]
        suffix = value["media_suffix"]
        if (
            partition not in {"train", "validation"}
            or not isinstance(record_id, str)
            or not isinstance(component, str)
            or suffix not in {".jpg", ".jpeg", ".png"}
        ):
            raise DevelopmentTrainingError("prepared smoke membership identity is invalid")
        try:
            item = PartialLabelSampleSupervisionV1.model_validate(value["supervision"])
        except (TypeError, ValueError) as error:
            raise DevelopmentTrainingError("prepared smoke supervision is invalid") from error
        item_bytes = canonical_bytes(
            cast(JsonValue, item.model_dump(mode="json")), max_bytes=64 * 1024
        )
        if (
            item.sample_id != record_id
            or item.source_id != value["source_id"]
            or not isinstance(value["supervision_sha256"], str)
            or not hmac.compare_digest(
                hashlib.sha256(item_bytes).hexdigest(), value["supervision_sha256"]
            )
            or record_id in supervision
        ):
            raise DevelopmentTrainingError("prepared smoke supervision identity is invalid")
        label_sha256 = value["label_sha256"]
        media_sha256 = value["media_sha256"]
        if not isinstance(label_sha256, str) or not isinstance(media_sha256, str):
            raise DevelopmentTrainingError("prepared smoke artifact identity is invalid")
        label_name = f"{record_id}.txt"
        media_name = f"{record_id}{suffix}"
        labels = root / "labels" / partition / label_name
        image = root / "images" / partition / media_name
        _require_private_file_state(
            labels,
            maximum_bytes=256 * 1024,
            expected_sha256=label_sha256,
        )
        _require_private_file_state(
            image,
            maximum_bytes=P4_016_MAX_DERIVED_MEDIA_BYTES,
            expected_sha256=media_sha256,
        )
        media = source_media_identity(image)
        if not isinstance(value["media_sha256"], str) or not hmac.compare_digest(
            media.sha256, value["media_sha256"]
        ):
            raise DevelopmentTrainingError("prepared smoke media identity changed")
        supervision[record_id] = item
        counts[partition] += 1
        components[partition].add(component)
        expected_images[partition].add(media_name)
        expected_labels[partition].add(label_name)
    if (
        counts != Counter({"train": 64, "validation": 64})
        or components["train"] & components["validation"]
    ):
        raise DevelopmentTrainingError("prepared smoke partition boundary is invalid")
    data_yaml = root / "data.yaml"
    base_model = root / "yolo26s-base.pt"
    yaml_payload = _data_yaml_payload(root)
    if not hmac.compare_digest(
        _require_private_file_state(
            data_yaml,
            maximum_bytes=64 * 1024,
            expected_sha256=hashlib.sha256(yaml_payload).hexdigest(),
        ),
        yaml_payload,
    ):
        raise DevelopmentTrainingError("prepared smoke data configuration changed")
    _require_private_file_state(
        base_model,
        maximum_bytes=P4_016_MODEL_BYTES,
        expected_sha256=P4_016_MODEL_SHA256,
    )
    _require_exact_directory_entries(
        root,
        {"data.yaml", "images", "labels", "membership.jsonl", "yolo26s-base.pt"},
    )
    _require_exact_directory_entries(root / "images", {"train", "validation"})
    _require_exact_directory_entries(root / "labels", {"train", "validation"})
    for partition in ("train", "validation"):
        _require_exact_directory_entries(root / "images" / partition, expected_images[partition])
        _require_exact_directory_entries(root / "labels" / partition, expected_labels[partition])
    return PreparedSmokeDataset(
        root=root,
        data_yaml=data_yaml,
        base_model=base_model,
        membership=membership,
        membership_sha256=expected_membership_sha256,
        supervision=supervision,
        train_count=counts["train"],
        validation_count=counts["validation"],
    )


def _attach_batch_supervision(
    batch: dict[str, Any],
    supervision_by_id: dict[str, PartialLabelSampleSupervisionV1],
) -> dict[str, Any]:
    raw_paths = batch.get("im_file")
    if not isinstance(raw_paths, tuple | list) or not all(
        isinstance(path, str) for path in raw_paths
    ):
        raise DevelopmentTrainingError("trainer batch has no ordered source paths")
    sample_ids = tuple(Path(path).stem for path in raw_paths)
    try:
        samples = tuple(supervision_by_id[sample_id] for sample_id in sample_ids)
    except KeyError as error:
        raise DevelopmentTrainingError(
            "trainer batch sample is outside the smoke boundary"
        ) from error
    attached = dict(batch)
    attached[PARTIAL_LABEL_SAMPLE_IDS_KEY] = sample_ids
    policy = build_development_v1_supervision_policy()
    return attach_partial_label_supervision(
        attached,
        PartialLabelBatchSupervisionV1(
            development_policy_sha256=policy.content_digest,
            samples=samples,
        ),
        admitted_development_policy=policy,
    )


class _PartialLabelDetectionValidator(yolo.detect.DetectionValidator):
    def __init__(
        self, *args: Any, supervision: dict[str, PartialLabelSampleSupervisionV1], **kwargs: Any
    ) -> None:
        self._warehouse_supervision = supervision
        super().__init__(*args, **kwargs)

    def preprocess(self, batch: dict[str, Any]) -> dict[str, Any]:
        return _attach_batch_supervision(super().preprocess(batch), self._warehouse_supervision)


def _materialize_partial_label_criterion(model: nn.Module) -> None:
    """Build the masked criterion, then remove the non-serializable setup hook."""

    install_partial_label_trainer_adapter(model)
    adapted = cast(Any, model)
    criterion = adapted.init_criterion()
    adapted.criterion = criterion
    try:
        del adapted.init_criterion
        del adapted._warehouse_partial_label_adapter
    except AttributeError as error:
        raise DevelopmentTrainingError(
            "partial-label criterion adapter was not installed on the model instance"
        ) from error
    if (
        adapted.criterion is not criterion
        or "init_criterion" in vars(adapted)
        or "_warehouse_partial_label_adapter" in vars(adapted)
    ):
        raise DevelopmentTrainingError("partial-label criterion was not materialized safely")


class PartialLabelDetectionTrainer(DetectionTrainer):
    """Pinned Ultralytics trainer that injects exact per-sample loss authority."""

    def __init__(
        self,
        cfg: Any = DEFAULT_CFG,
        overrides: dict[str, Any] | None = None,
        _callbacks: dict[str, list[Any]] | None = None,
        *,
        supervision: dict[str, PartialLabelSampleSupervisionV1],
    ) -> None:
        self._warehouse_supervision = dict(supervision)
        if not self._warehouse_supervision:
            raise DevelopmentTrainingError("trainer supervision cannot be empty")
        if overrides is None or type(overrides.get("workers")) is not int:
            raise DevelopmentTrainingError("P4-016 effective worker count is not exact")
        if overrides["workers"] != 0:
            raise DevelopmentTrainingError("P4-016 Mac/MPS training requires zero workers")
        super().__init__(cfg, overrides, _callbacks)
        if self.args.workers != 0:
            raise DevelopmentTrainingError("P4-016 effective worker boundary changed")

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


def build_smoke_action(
    *, repository_commit: str, prepared: PreparedSmokeDataset
) -> P4016SmokeActionV1:
    """Build the exact non-authorizing proposal after data materialization."""

    return P4016SmokeActionV1(
        repository_commit=repository_commit,
        partial_label_policy_sha256=build_development_v1_supervision_policy().content_digest,
        membership_sha256=prepared.membership_sha256,
    )


__all__ = [
    "DevelopmentSplit",
    "DevelopmentTrainingError",
    "P4016SmokeActionV1",
    "P4016SmokeFailureCode",
    "P4016SmokeOutcome",
    "P4016SmokeReportV1",
    "PartialLabelDetectionTrainer",
    "PreparedSmokeDataset",
    "admit_smoke_child_report",
    "build_smoke_action",
    "execute_smoke_training",
    "load_current_training_candidates",
    "load_prepared_smoke_dataset",
    "load_smoke_child_report",
    "persist_smoke_child_report",
    "prepare_smoke_dataset",
    "remove_prepared_smoke_caches",
    "select_smoke_split",
    "split_current_training_candidates",
]
