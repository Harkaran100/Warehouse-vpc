"""Executable, fail-closed CUDA smoke boundary for P4-016."""

from __future__ import annotations

import hashlib
import hmac
import os
import shutil
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any, Literal, cast

import yaml
from pydantic import Field, Strict, field_validator, model_validator

from warehouse_vpc.contracts.canonical import JsonValue, canonical_bytes, parse_json_strict
from warehouse_vpc.contracts.model import ContractModel
from warehouse_vpc.modeling.contracts import CanonicalClass
from warehouse_vpc.modeling.cuda_package import CudaPackageMembershipV1
from warehouse_vpc.modeling.cuda_training import (
    CudaPartialLabelDetectionTrainer,
    CudaTrainingError,
    P4016CudaActionV1,
    VerifiedCudaDataPackage,
)
from warehouse_vpc.modeling.manifests import BlobIdentity, CanonicalRecordIdentity
from warehouse_vpc.modeling.partial_label import (
    P4_014B_CLASS_ORDER,
    PartialLabelSampleSupervisionV1,
)
from warehouse_vpc.modeling.training_checkpoint import (
    ResumeEquivalenceObservationV1,
    ResumeQualificationOutcome,
)

P4_016_CUDA_SMOKE_SAMPLES_PER_PARTITION = 64
P4_016_CUDA_RUN_REPORT_MAX_BYTES = 64 * 1024

type PositiveInt = Annotated[int, Strict(), Field(ge=1, le=(2**53) - 1)]


class CudaRunPurpose(StrEnum):
    CUDA_SMOKE = "CUDA_SMOKE"


class CudaRunOutcome(StrEnum):
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"


class CudaRunFailureCode(StrEnum):
    ADMISSION_FAILED = "ADMISSION_FAILED"
    TRAINER_FAILED = "TRAINER_FAILED"
    ARTIFACT_INVALID = "ARTIFACT_INVALID"


class P4016CudaEntrypointContractV1(ContractModel):
    """Capabilities implemented by the current container command."""

    schema_version: Literal[1] = 1
    contract_id: Literal["p4-016-cuda-entrypoint-v1"] = "p4-016-cuda-entrypoint-v1"
    command: Literal["run-training"] = "run-training"
    supported_purposes: tuple[Literal["CUDA_SMOKE"], ...] = ("CUDA_SMOKE",)
    smoke_training_samples: Literal[64] = 64
    smoke_validation_samples: Literal[64] = 64
    smoke_epochs: Literal[1] = 1
    terminal_report_required: Literal[True] = True
    candidate_training_supported: Literal[False] = False
    resume_qualification_supported: Literal[False] = False
    promotion_authorized: Literal[False] = False
    deployment_authorized: Literal[False] = False

    def canonical_bytes(self) -> bytes:
        return canonical_bytes(cast(JsonValue, self.model_dump(mode="json")))

    @property
    def content_digest(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()


class P4016CudaRunReportV1(ContractModel):
    """Bounded terminal record emitted by the actual container process."""

    schema_version: Literal[1] = 1
    report_id: Literal["p4-016-cuda-run-v1"] = "p4-016-cuda-run-v1"
    action: CanonicalRecordIdentity
    package_manifest: CanonicalRecordIdentity
    entrypoint: CanonicalRecordIdentity
    purpose: Literal[CudaRunPurpose.CUDA_SMOKE] = CudaRunPurpose.CUDA_SMOKE
    seed: Annotated[int, Strict(), Field(ge=4_016_001, le=4_016_003)]
    attempt: Annotated[int, Strict(), Field(ge=1, le=2)]
    outcome: CudaRunOutcome
    failure_code: CudaRunFailureCode | None = None
    epochs_completed: Annotated[int, Strict(), Field(ge=0, le=1)]
    training_samples: Literal[64] = 64
    validation_samples: Literal[64] = 64
    checkpoint: BlobIdentity | None = None
    development_only: Literal[True] = True
    promotion_authorized: Literal[False] = False
    deployment_authorized: Literal[False] = False

    @field_validator("seed", "attempt", "epochs_completed", mode="before")
    @classmethod
    def _require_exact_integers(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("CUDA run report integers must be exact")
        return value

    @model_validator(mode="after")
    def _bind_terminal_state(self) -> P4016CudaRunReportV1:
        succeeded = self.outcome is CudaRunOutcome.SUCCEEDED
        if succeeded != (self.failure_code is None):
            raise ValueError("CUDA run outcome and failure code disagree")
        if succeeded != (self.checkpoint is not None) or self.epochs_completed != int(succeeded):
            raise ValueError("CUDA run outcome and retained checkpoint disagree")
        return self

    def canonical_bytes(self) -> bytes:
        return canonical_bytes(
            cast(JsonValue, self.model_dump(mode="json")),
            max_bytes=P4_016_CUDA_RUN_REPORT_MAX_BYTES,
        )

    @property
    def content_digest(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()


_RESUME_OBSERVATION_FIELDS = (
    "progress",
    "early_stopping",
    "model_state",
    "ema_state",
    "optimizer_state",
    "scheduler_state",
    "scaler_state",
    "rng_state",
    "data_order_state",
    "sample_order",
    "metric_trace",
    "selected_checkpoint",
)


class P4016CudaResumeQualificationReportV1(ContractModel):
    """Exact A10G control-versus-resume comparison without training authority."""

    schema_version: Literal[1] = 1
    report_id: Literal["p4-016-cuda-resume-qualification-v1"] = (
        "p4-016-cuda-resume-qualification-v1"
    )
    claim_boundary: Literal["a10g-ultralytics-smoke-resume-equivalence-only"] = (
        "a10g-ultralytics-smoke-resume-equivalence-only"
    )
    action: CanonicalRecordIdentity
    package_manifest: CanonicalRecordIdentity
    entrypoint: CanonicalRecordIdentity
    seed: Annotated[int, Strict(), Field(ge=4_016_001, le=4_016_003)]
    control_epochs: Literal[2] = 2
    interruption_completed_epochs: Literal[1] = 1
    target_completed_epochs: Literal[2] = 2
    training_samples: Literal[64] = 64
    validation_samples: Literal[64] = 64
    interruption_checkpoint: BlobIdentity
    interruption_resume_bundle: CanonicalRecordIdentity
    control: ResumeEquivalenceObservationV1
    interrupted_then_resumed: ResumeEquivalenceObservationV1
    outcome: ResumeQualificationOutcome
    mismatch_fields: tuple[str, ...] = Field(max_length=len(_RESUME_OBSERVATION_FIELDS))
    managed_spot_eligibility_proven: bool
    training_authorized: Literal[False] = False
    promotion_authorized: Literal[False] = False
    deployment_authorized: Literal[False] = False

    @field_validator("seed", mode="before")
    @classmethod
    def _require_exact_seed(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("resume qualification seed must be an exact integer")
        return value

    @field_validator("managed_spot_eligibility_proven", mode="before")
    @classmethod
    def _require_exact_eligibility(cls, value: object) -> object:
        if type(value) is not bool:
            raise ValueError("resume qualification eligibility must be a boolean")
        return value

    @field_validator("mismatch_fields")
    @classmethod
    def _canonicalize_mismatches(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        if any(value not in _RESUME_OBSERVATION_FIELDS for value in values):
            raise ValueError("resume qualification mismatch field is unsupported")
        ordered = tuple(sorted(values))
        if len(set(ordered)) != len(ordered):
            raise ValueError("resume qualification mismatch fields must be unique")
        return ordered

    @model_validator(mode="after")
    def _validate_equivalence(self) -> P4016CudaResumeQualificationReportV1:
        if (
            self.control.progress.completed_epochs != self.target_completed_epochs
            or self.interrupted_then_resumed.progress.completed_epochs
            != self.target_completed_epochs
        ):
            raise ValueError("CUDA resume observations must reach the exact target horizon")
        expected_mismatches = tuple(
            sorted(
                field
                for field in _RESUME_OBSERVATION_FIELDS
                if getattr(self.control, field) != getattr(self.interrupted_then_resumed, field)
            )
        )
        expected_outcome = (
            ResumeQualificationOutcome.NOT_EQUIVALENT
            if expected_mismatches
            else ResumeQualificationOutcome.EQUIVALENT
        )
        if self.mismatch_fields != expected_mismatches or self.outcome is not expected_outcome:
            raise ValueError("CUDA resume qualification outcome and mismatches disagree")
        if self.managed_spot_eligibility_proven != (not expected_mismatches):
            raise ValueError("CUDA resume qualification eligibility and evidence disagree")
        return self

    def canonical_bytes(self) -> bytes:
        return canonical_bytes(
            cast(JsonValue, self.model_dump(mode="json")),
            max_bytes=P4_016_CUDA_RUN_REPORT_MAX_BYTES,
        )

    @property
    def content_digest(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()


@dataclass(frozen=True, slots=True)
class CudaExecutionRecords:
    membership: tuple[CudaPackageMembershipV1, ...]
    supervision: dict[str, PartialLabelSampleSupervisionV1]


def _identity(payload: bytes) -> CanonicalRecordIdentity:
    return CanonicalRecordIdentity(
        sha256=hashlib.sha256(payload).hexdigest(), byte_size=len(payload)
    )


def _canonical_lines(path: Path, *, maximum_line_bytes: int = 64 * 1024) -> tuple[bytes, ...]:
    try:
        payload = path.read_bytes()
    except OSError as error:
        raise CudaTrainingError("CUDA execution control artifact is unreadable") from error
    if not payload or not payload.endswith(b"\n"):
        raise CudaTrainingError("CUDA execution control framing is invalid")
    lines = tuple(payload.splitlines(keepends=True))
    if any(not line.endswith(b"\n") or len(line) > maximum_line_bytes for line in lines):
        raise CudaTrainingError("CUDA execution control framing is invalid")
    return tuple(line[:-1] for line in lines)


def load_cuda_execution_records(package: VerifiedCudaDataPackage) -> CudaExecutionRecords:
    """Load exact membership and supervision records already bound by package admission."""

    membership: list[CudaPackageMembershipV1] = []
    for raw in _canonical_lines(package.root / "contracts" / "membership.jsonl"):
        try:
            value = parse_json_strict(raw, max_bytes=64 * 1024)
            member = CudaPackageMembershipV1.model_validate(value)
        except (TypeError, ValueError) as error:
            raise CudaTrainingError("CUDA package membership is invalid") from error
        if not hmac.compare_digest(
            raw, canonical_bytes(cast(JsonValue, member.model_dump(mode="json")))
        ):
            raise CudaTrainingError("CUDA package membership is not canonical")
        membership.append(member)

    supervision: dict[str, PartialLabelSampleSupervisionV1] = {}
    supervision_identities: dict[str, str] = {}
    for raw in _canonical_lines(package.root / "contracts" / "supervision.jsonl"):
        try:
            value = parse_json_strict(raw, max_bytes=64 * 1024)
            sample = PartialLabelSampleSupervisionV1.model_validate(value)
        except (TypeError, ValueError) as error:
            raise CudaTrainingError("CUDA package supervision is invalid") from error
        canonical = canonical_bytes(cast(JsonValue, sample.model_dump(mode="json")))
        if not hmac.compare_digest(raw, canonical) or sample.sample_id in supervision:
            raise CudaTrainingError("CUDA package supervision is not unique canonical data")
        supervision[sample.sample_id] = sample
        supervision_identities[sample.sample_id] = hashlib.sha256(canonical).hexdigest()

    expected_total = package.manifest.training_samples + package.manifest.validation_samples
    member_ids = {item.record_id for item in membership}
    if (
        len(membership) != expected_total
        or len(member_ids) != expected_total
        or member_ids != set(supervision)
    ):
        raise CudaTrainingError("CUDA execution records do not cover the admitted package")
    counts = {
        partition: sum(item.partition == partition for item in membership)
        for partition in ("train", "validation")
    }
    if counts != {
        "train": package.manifest.training_samples,
        "validation": package.manifest.validation_samples,
    }:
        raise CudaTrainingError("CUDA execution membership partitions changed")
    for item in membership:
        sample = supervision[item.record_id]
        if (
            sample.source_id != item.source_id
            or not hmac.compare_digest(
                item.supervision_sha256, supervision_identities[item.record_id]
            )
        ):
            raise CudaTrainingError("CUDA membership and supervision identities disagree")
    return CudaExecutionRecords(tuple(membership), supervision)


def _seeded_digest(*values: str | int) -> str:
    return hashlib.sha256(b"\x00".join(str(value).encode() for value in values)).hexdigest()


def select_cuda_smoke_membership(
    records: CudaExecutionRecords, *, split_seed: int
) -> tuple[CudaPackageMembershipV1, ...]:
    """Mirror the deterministic local 64/64 source-and-class coverage policy."""

    selected: list[CudaPackageMembershipV1] = []
    for partition in ("train", "validation"):
        rows = tuple(item for item in records.membership if item.partition == partition)
        if len(rows) < P4_016_CUDA_SMOKE_SAMPLES_PER_PARTITION:
            raise CudaTrainingError("CUDA package is too small for the smoke boundary")
        available_classes = {
            class_id
            for row in rows
            for class_id in records.supervision[row.record_id].mapped_positive_class_ids
        }
        available_sources = {row.source_id for row in rows}
        chosen: list[CudaPackageMembershipV1] = []
        chosen_ids: set[str] = set()
        classes: set[CanonicalClass] = set()
        sources: set[str] = set()
        ordered = sorted(
            rows,
            key=lambda row: _seeded_digest(split_seed, partition, row.record_id),
        )
        while (classes != available_classes or sources != available_sources) and len(chosen) < 64:
            candidates = [row for row in ordered if row.record_id not in chosen_ids]
            if not candidates:
                break
            row = min(
                candidates,
                key=lambda item: (
                    -len(
                        set(records.supervision[item.record_id].mapped_positive_class_ids)
                        - classes
                    ),
                    -(item.source_id not in sources),
                    _seeded_digest(split_seed, partition, item.record_id),
                ),
            )
            chosen.append(row)
            chosen_ids.add(row.record_id)
            classes.update(records.supervision[row.record_id].mapped_positive_class_ids)
            sources.add(row.source_id)
        for row in ordered:
            if len(chosen) == P4_016_CUDA_SMOKE_SAMPLES_PER_PARTITION:
                break
            if row.record_id not in chosen_ids:
                chosen.append(row)
                chosen_ids.add(row.record_id)
        if (
            len(chosen) != P4_016_CUDA_SMOKE_SAMPLES_PER_PARTITION
            or classes != available_classes
            or sources != available_sources
        ):
            raise CudaTrainingError("CUDA smoke subset does not cover its available boundary")
        selected.extend(sorted(chosen, key=lambda row: row.record_id))
    return tuple(selected)


def _write_exact(path: Path, payload: bytes) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as handle:
        handle.write(payload)
        handle.flush()
        os.fsync(handle.fileno())


def materialize_cuda_smoke_yaml(
    *, package: VerifiedCudaDataPackage, selected: tuple[CudaPackageMembershipV1, ...], root: Path
) -> Path:
    """Write a derivative list-based dataset without copying or changing package bytes."""

    if root.exists() or root.is_symlink():
        raise CudaTrainingError("CUDA smoke work directory already exists")
    root.mkdir(mode=0o700, parents=False)
    for partition in ("train", "validation"):
        lines = tuple(
            str(package.root / item.media_relative_path)
            for item in selected
            if item.partition == partition
        )
        if len(lines) != P4_016_CUDA_SMOKE_SAMPLES_PER_PARTITION:
            raise CudaTrainingError("CUDA smoke partition selection is incomplete")
        _write_exact(root / f"{partition}.txt", ("\n".join(lines) + "\n").encode())
    document = {
        "path": str(package.root),
        "train": str(root / "train.txt"),
        "val": str(root / "validation.txt"),
        "names": {index: value.value for index, value in enumerate(P4_014B_CLASS_ORDER)},
    }
    data_yaml = root / "dataset.yaml"
    _write_exact(data_yaml, yaml.safe_dump(document, sort_keys=True).encode())
    return data_yaml


def _hash_checkpoint(path: Path) -> BlobIdentity:
    if path.is_symlink() or not path.is_file():
        raise CudaTrainingError("CUDA trainer did not retain an exact checkpoint")
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            size += len(chunk)
            if size > 2 * 1024 * 1024 * 1024:
                raise CudaTrainingError("CUDA checkpoint exceeds the bounded artifact size")
            digest.update(chunk)
    return BlobIdentity(
        sha256=digest.hexdigest(),
        byte_size=size,
        media_type="application/vnd.pytorch",
    )


def _sync_checkpoint(trainer: Any, checkpoint_directory: Path) -> None:
    source = Path(trainer.last)
    if source.is_symlink() or not source.is_file():
        raise CudaTrainingError("CUDA trainer checkpoint is unavailable for synchronization")
    checkpoint_directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = checkpoint_directory / "last.pt.pending"
    destination = checkpoint_directory / "last.pt"
    if temporary.exists() or temporary.is_symlink():
        temporary.unlink()
    shutil.copyfile(source, temporary)
    temporary.chmod(0o600)
    os.replace(temporary, destination)
    if _hash_checkpoint(source) != _hash_checkpoint(destination):
        raise CudaTrainingError("CUDA synchronized checkpoint identity changed")


def _prepare_writable_directory(path: Path, *, require_empty: bool) -> None:
    if path.is_symlink() or (path.exists() and not path.is_dir()):
        raise CudaTrainingError("CUDA output path is not an exact directory")
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.is_symlink() or (require_empty and any(path.iterdir())):
        raise CudaTrainingError("CUDA output directory is not empty and exact")


def _write_failed_run_report(
    *,
    action: CanonicalRecordIdentity,
    package_manifest: CanonicalRecordIdentity,
    entrypoint: CanonicalRecordIdentity,
    seed: int,
    attempt: int,
    output_directory: Path,
) -> None:
    report = P4016CudaRunReportV1(
        action=action,
        package_manifest=package_manifest,
        entrypoint=entrypoint,
        seed=seed,
        attempt=attempt,
        outcome=CudaRunOutcome.FAILED,
        failure_code=CudaRunFailureCode.TRAINER_FAILED,
        epochs_completed=0,
    )
    _write_exact(output_directory / "p4-016-run-report.json", report.canonical_bytes())


def execute_cuda_smoke_training(
    *,
    action: P4016CudaActionV1,
    package: VerifiedCudaDataPackage,
    seed: int,
    attempt: int,
    model_directory: Path,
    output_directory: Path,
    checkpoint_directory: Path,
    trainer_type: type[CudaPartialLabelDetectionTrainer] = CudaPartialLabelDetectionTrainer,
) -> P4016CudaRunReportV1:
    """Run only the admitted one-epoch A10G compatibility smoke."""

    action_identity = _identity(action.canonical_bytes())
    manifest_identity = _identity(package.manifest.canonical_bytes())
    entrypoint = P4016CudaEntrypointContractV1()
    entrypoint_identity = _identity(entrypoint.canonical_bytes())
    if (
        type(seed) is not int
        or seed not in action.training_seeds
        or type(attempt) is not int
        or attempt not in {1, 2}
    ):
        raise CudaTrainingError("CUDA smoke seed or attempt is outside the frozen matrix")
    if action.package_manifest != manifest_identity:
        raise CudaTrainingError("CUDA smoke action and package disagree")
    _prepare_writable_directory(model_directory, require_empty=True)
    _prepare_writable_directory(output_directory, require_empty=True)
    _prepare_writable_directory(checkpoint_directory, require_empty=True)

    records = load_cuda_execution_records(package)
    selected = select_cuda_smoke_membership(records, split_seed=action.split_seed)
    work_root = output_directory / "smoke-input"
    data_yaml = materialize_cuda_smoke_yaml(
        package=package, selected=selected, root=work_root
    )
    selected_supervision = {
        item.record_id: records.supervision[item.record_id] for item in selected
    }
    try:
        trainer = trainer_type(
            overrides={
                "model": str(package.root / "weights" / "yolo26s-base.pt"),
                "data": str(data_yaml),
                "epochs": 1,
                "batch": action.batch_size,
                "imgsz": action.image_size,
                "device": 0,
                "workers": action.effective_workers,
                "cache": action.cache,
                "mosaic": action.mosaic,
                "mixup": action.mixup,
                "cutmix": action.cutmix,
                "copy_paste": action.copy_paste,
                "augmentations": None,
                "seed": seed,
                "deterministic": True,
                "project": str(model_directory),
                "name": "training",
                "exist_ok": False,
                "save": True,
                "save_period": action.checkpoint_every_epochs,
                "val": True,
                "patience": action.early_stopping_patience_epochs,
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
            supervision=selected_supervision,
            expected_epochs=1,
        )
        trainer.add_callback(
            "on_model_save", lambda current: _sync_checkpoint(current, checkpoint_directory)
        )
    except Exception as error:
        _write_failed_run_report(
            action=action_identity,
            package_manifest=manifest_identity,
            entrypoint=entrypoint_identity,
            seed=seed,
            attempt=attempt,
            output_directory=output_directory,
        )
        raise CudaTrainingError(
            "CUDA smoke trainer initialization failed",
            event="p4-016.cuda-trainer-initialization-failed",
        ) from error
    try:
        trainer.train()  # type: ignore[no-untyped-call]
        _sync_checkpoint(trainer, checkpoint_directory)
        checkpoint = _hash_checkpoint(Path(trainer.last))
    except Exception as error:
        _write_failed_run_report(
            action=action_identity,
            package_manifest=manifest_identity,
            entrypoint=entrypoint_identity,
            seed=seed,
            attempt=attempt,
            output_directory=output_directory,
        )
        raise CudaTrainingError(
            "CUDA smoke trainer failed",
            event="p4-016.cuda-trainer-failed",
        ) from error
    report = P4016CudaRunReportV1(
        action=action_identity,
        package_manifest=manifest_identity,
        entrypoint=entrypoint_identity,
        seed=seed,
        attempt=attempt,
        outcome=CudaRunOutcome.SUCCEEDED,
        epochs_completed=1,
        checkpoint=checkpoint,
    )
    _write_exact(output_directory / "p4-016-run-report.json", report.canonical_bytes())
    return report


__all__ = [
    "CudaExecutionRecords",
    "CudaRunFailureCode",
    "CudaRunOutcome",
    "CudaRunPurpose",
    "P4016CudaEntrypointContractV1",
    "P4016CudaResumeQualificationReportV1",
    "P4016CudaRunReportV1",
    "execute_cuda_smoke_training",
    "load_cuda_execution_records",
    "materialize_cuda_smoke_yaml",
    "select_cuda_smoke_membership",
]
