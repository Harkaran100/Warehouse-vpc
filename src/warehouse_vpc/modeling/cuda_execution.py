"""Executable, fail-closed CUDA smoke boundary for P4-016."""

from __future__ import annotations

import hashlib
import hmac
import os
import shutil
import stat
import subprocess
import sys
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
from warehouse_vpc.modeling.cuda_resume import (
    CudaResumeArchiveError,
    CudaTrainerStateSnapshot,
    VerifiedCudaResumeArchive,
    load_cuda_resume_archive,
    write_cuda_resume_archive,
)
from warehouse_vpc.modeling.cuda_training import (
    CudaPartialLabelDetectionTrainer,
    CudaResumablePartialLabelDetectionTrainer,
    CudaTrainingError,
    P4016CudaActionV1,
    VerifiedCudaDataPackage,
)
from warehouse_vpc.modeling.manifests import BlobIdentity, CanonicalRecordIdentity, SeedSet
from warehouse_vpc.modeling.partial_label import (
    P4_014B_CLASS_ORDER,
    PartialLabelSampleSupervisionV1,
)
from warehouse_vpc.modeling.training_checkpoint import (
    CheckpointAccelerator,
    CheckpointComponentKind,
    CheckpointSelectionMetricV1,
    ResumeEquivalenceObservationV1,
    ResumeQualificationOutcome,
    TrainingCheckpointBundleV1,
    checkpoint_component_aggregate_blob,
)

P4_016_CUDA_SMOKE_SAMPLES_PER_PARTITION = 64
P4_016_CUDA_RUN_REPORT_MAX_BYTES = 64 * 1024

type PositiveInt = Annotated[int, Strict(), Field(ge=1, le=(2**53) - 1)]


_CUDA_RESUME_CHILD_EVENTS = frozenset(
    {
        "p4-016.cuda-admission-failed",
        "p4-016.cuda-resume-child-action-admitted",
        "p4-016.cuda-resume-child-cuda-admitted",
        "p4-016.cuda-resume-child-manifest-admitted",
        "p4-016.cuda-resume-child-package-verified",
        "p4-016.cuda-resume-child-records-loaded",
        "p4-016.cuda-resume-child-runtime-admitted",
        "p4-016.cuda-resume-child-started",
        "p4-016.cuda-resume-child-training-completed",
        "p4-016.cuda-resume-child-training-started",
        "p4-016.cuda-resume-child-trainer-constructed",
        "p4-016.cuda-resume-child-trainer-construction-failed",
        "p4-016.cuda-resume-child-training-loop-failed",
        "p4-016.cuda-resume-child-workspace-materialized",
        "p4-016.cuda-resume-qualification-failed",
    }
)


class CudaRunPurpose(StrEnum):
    CUDA_SMOKE = "CUDA_SMOKE"
    CUDA_RESUME_QUALIFICATION = "CUDA_RESUME_QUALIFICATION"
    CANDIDATE_ATTEMPT = "CANDIDATE_ATTEMPT"


class CudaResumeQualificationStage(StrEnum):
    CONTROL = "CONTROL"
    INTERRUPTION = "INTERRUPTION"
    RESUME = "RESUME"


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
    supported_purposes: tuple[
        Literal["CUDA_SMOKE", "CUDA_RESUME_QUALIFICATION", "CANDIDATE_ATTEMPT"], ...
    ] = ("CUDA_SMOKE", "CUDA_RESUME_QUALIFICATION", "CANDIDATE_ATTEMPT")
    smoke_training_samples: Literal[64] = 64
    smoke_validation_samples: Literal[64] = 64
    smoke_epochs: Literal[1] = 1
    terminal_report_required: Literal[True] = True
    candidate_training_supported: Literal[True] = True
    resume_qualification_supported: Literal[True] = True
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


class P4016CudaCandidateRunReportV1(ContractModel):
    """Terminal evidence for one bounded full-data candidate attempt."""

    schema_version: Literal[1] = 1
    report_id: Literal["p4-016-cuda-candidate-run-v1"] = "p4-016-cuda-candidate-run-v1"
    action: CanonicalRecordIdentity
    package_manifest: CanonicalRecordIdentity
    entrypoint: CanonicalRecordIdentity
    purpose: Literal[CudaRunPurpose.CANDIDATE_ATTEMPT] = CudaRunPurpose.CANDIDATE_ATTEMPT
    seed: Annotated[int, Strict(), Field(ge=4_016_001, le=4_016_003)]
    attempt: Annotated[int, Strict(), Field(ge=1, le=12)]
    outcome: CudaRunOutcome
    failure_code: CudaRunFailureCode | None = None
    epochs_completed: Annotated[int, Strict(), Field(ge=0, le=80)]
    training_samples: PositiveInt
    validation_samples: PositiveInt
    checkpoint: BlobIdentity | None = None
    resume_bundle: CanonicalRecordIdentity | None = None
    development_only: Literal[True] = True
    candidate_selection_authorized: Literal[False] = False
    promotion_authorized: Literal[False] = False
    deployment_authorized: Literal[False] = False

    @field_validator(
        "seed", "attempt", "epochs_completed", "training_samples", "validation_samples",
        mode="before",
    )
    @classmethod
    def _require_exact_integers(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("CUDA candidate report integers must be exact")
        return value

    @model_validator(mode="after")
    def _bind_terminal_state(self) -> P4016CudaCandidateRunReportV1:
        succeeded = self.outcome is CudaRunOutcome.SUCCEEDED
        if succeeded != (self.failure_code is None):
            raise ValueError("CUDA candidate outcome and failure code disagree")
        retained = self.checkpoint is not None and self.resume_bundle is not None
        if succeeded != retained or succeeded != (self.epochs_completed > 0):
            raise ValueError("CUDA candidate outcome and continuation evidence disagree")
        return self

    def canonical_bytes(self) -> bytes:
        return canonical_bytes(
            cast(JsonValue, self.model_dump(mode="json")),
            max_bytes=P4_016_CUDA_RUN_REPORT_MAX_BYTES,
        )

    @property
    def content_digest(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()


class P4016CudaCandidateCheckpointPointerV1(ContractModel):
    """Atomic pointer to the last fully written candidate continuation slot."""

    schema_version: Literal[1] = 1
    pointer_id: Literal["p4-016-cuda-candidate-checkpoint-v1"] = (
        "p4-016-cuda-candidate-checkpoint-v1"
    )
    seed: Annotated[int, Strict(), Field(ge=4_016_001, le=4_016_003)]
    attempt: Annotated[int, Strict(), Field(ge=1, le=12)]
    completed_epochs: Annotated[int, Strict(), Field(ge=1, le=80)]
    active_slot: Literal["candidate-resume-a", "candidate-resume-b"]
    resume_bundle: CanonicalRecordIdentity
    selected_checkpoint: BlobIdentity

    @field_validator("seed", "attempt", "completed_epochs", mode="before")
    @classmethod
    def _require_exact_integers(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("CUDA candidate checkpoint integers must be exact")
        return value

    def canonical_bytes(self) -> bytes:
        return canonical_bytes(cast(JsonValue, self.model_dump(mode="json")))

    @classmethod
    def from_json(cls, raw: bytes | str) -> P4016CudaCandidateCheckpointPointerV1:
        value = parse_json_strict(raw, max_bytes=P4_016_CUDA_RUN_REPORT_MAX_BYTES)
        result = cls.model_validate(value)
        payload = raw.encode() if isinstance(raw, str) else raw
        if not hmac.compare_digest(payload, result.canonical_bytes()):
            raise CudaTrainingError("CUDA candidate checkpoint pointer is not canonical")
        return result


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


class P4016CudaResumeStageReportV1(ContractModel):
    """Canonical handoff emitted by exactly one qualification child process."""

    schema_version: Literal[1] = 1
    report_id: Literal["p4-016-cuda-resume-stage-v1"] = "p4-016-cuda-resume-stage-v1"
    action: CanonicalRecordIdentity
    package_manifest: CanonicalRecordIdentity
    entrypoint: CanonicalRecordIdentity
    seed: Annotated[int, Strict(), Field(ge=4_016_001, le=4_016_003)]
    attempt: Literal[1] = 1
    stage: CudaResumeQualificationStage
    completed_epochs: Annotated[int, Strict(), Field(ge=1, le=2)]
    observation: ResumeEquivalenceObservationV1
    checkpoint: BlobIdentity
    resume_bundle: CanonicalRecordIdentity | None = None
    training_authorized: Literal[False] = False
    promotion_authorized: Literal[False] = False
    deployment_authorized: Literal[False] = False

    @field_validator("seed", "attempt", "completed_epochs", mode="before")
    @classmethod
    def _require_exact_stage_integers(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("resume stage integers must be exact")
        return value

    @model_validator(mode="after")
    def _bind_stage_artifacts(self) -> P4016CudaResumeStageReportV1:
        expected_epochs = (
            1 if self.stage is CudaResumeQualificationStage.INTERRUPTION else 2
        )
        if (
            self.completed_epochs != expected_epochs
            or self.observation.progress.completed_epochs != expected_epochs
            or self.checkpoint != self.observation.selected_checkpoint
            or (self.resume_bundle is not None)
            != (self.stage is CudaResumeQualificationStage.INTERRUPTION)
        ):
            raise ValueError("CUDA resume stage artifacts disagree")
        return self

    def canonical_bytes(self) -> bytes:
        return canonical_bytes(
            cast(JsonValue, self.model_dump(mode="json")),
            max_bytes=P4_016_CUDA_RUN_REPORT_MAX_BYTES,
        )

    @property
    def content_digest(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()

    @classmethod
    def from_json(cls, raw: bytes | str) -> P4016CudaResumeStageReportV1:
        try:
            value = parse_json_strict(raw, max_bytes=P4_016_CUDA_RUN_REPORT_MAX_BYTES)
            report = cls.model_validate(value)
        except (TypeError, ValueError) as error:
            raise CudaTrainingError("CUDA resume stage report is invalid") from error
        payload = raw.encode() if isinstance(raw, str) else raw
        if not hmac.compare_digest(payload, report.canonical_bytes()):
            raise CudaTrainingError("CUDA resume stage report is not canonical")
        return report


class P4016CudaResumeChildFailureV1(ContractModel):
    """Safe retained diagnostics for one failed isolated qualification child."""

    schema_version: Literal[1] = 1
    report_id: Literal["p4-016-cuda-resume-child-failure-v1"] = (
        "p4-016-cuda-resume-child-failure-v1"
    )
    stage: CudaResumeQualificationStage
    return_code: Annotated[int, Strict(), Field(ge=-255, le=255)]
    child_events: tuple[str, ...] = Field(min_length=1, max_length=16)
    training_authorized: Literal[False] = False
    promotion_authorized: Literal[False] = False
    deployment_authorized: Literal[False] = False

    @field_validator("return_code", mode="before")
    @classmethod
    def _require_exact_return_code(cls, value: object) -> object:
        if type(value) is not int or value == 0:
            raise ValueError("resume child return code must be an exact nonzero integer")
        return value

    @field_validator("child_events")
    @classmethod
    def _require_safe_events(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        if any(value not in _CUDA_RESUME_CHILD_EVENTS for value in values):
            raise ValueError("resume child diagnostic event is unsafe")
        return values

    def canonical_bytes(self) -> bytes:
        return canonical_bytes(
            cast(JsonValue, self.model_dump(mode="json")),
            max_bytes=P4_016_CUDA_RUN_REPORT_MAX_BYTES,
        )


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


def _read_exact_report(path: Path) -> bytes:
    if path.is_symlink() or not path.is_file():
        raise CudaTrainingError("CUDA resume qualification child report is unavailable")
    try:
        before = path.stat(follow_symlinks=False)
        payload = path.read_bytes()
        after = path.stat(follow_symlinks=False)
    except OSError as error:
        raise CudaTrainingError(
            "CUDA resume qualification child report is unavailable"
        ) from error
    before_identity = (
        before.st_dev,
        before.st_ino,
        before.st_mode,
        before.st_size,
        before.st_mtime_ns,
    )
    after_identity = (
        after.st_dev,
        after.st_ino,
        after.st_mode,
        after.st_size,
        after.st_mtime_ns,
    )
    if before_identity != after_identity or before.st_size != len(payload):
        raise CudaTrainingError("CUDA resume qualification child report changed while read")
    return payload


def materialize_cuda_smoke_yaml(
    *, package: VerifiedCudaDataPackage, selected: tuple[CudaPackageMembershipV1, ...], root: Path
) -> Path:
    """Write a derivative list-based dataset without copying or changing package bytes."""

    return materialize_cuda_dataset_yaml(
        package=package,
        selected=selected,
        root=root,
        expected_training_samples=P4_016_CUDA_SMOKE_SAMPLES_PER_PARTITION,
        expected_validation_samples=P4_016_CUDA_SMOKE_SAMPLES_PER_PARTITION,
    )


def materialize_cuda_dataset_yaml(
    *,
    package: VerifiedCudaDataPackage,
    selected: tuple[CudaPackageMembershipV1, ...],
    root: Path,
    expected_training_samples: int,
    expected_validation_samples: int,
) -> Path:
    """Write one exact list-based dataset without copying immutable package bytes."""

    if root.exists() or root.is_symlink():
        raise CudaTrainingError("CUDA dataset work directory already exists")
    root.mkdir(mode=0o700, parents=False)
    for partition, expected_samples in (
        ("train", expected_training_samples),
        ("validation", expected_validation_samples),
    ):
        lines = tuple(
            str(package.root / item.media_relative_path)
            for item in selected
            if item.partition == partition
        )
        if len(lines) != expected_samples or len(set(lines)) != expected_samples:
            raise CudaTrainingError("CUDA dataset partition selection is incomplete")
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


def _resume_identity(value: JsonValue) -> CanonicalRecordIdentity:
    return _identity(canonical_bytes(value))


_RESUME_MEMBERSHIP_SHARD_SIZE = 64


def _resume_membership_identity(
    selected: tuple[CudaPackageMembershipV1, ...],
    *,
    partition: Literal["train", "validation"],
) -> CanonicalRecordIdentity:
    records = tuple(item for item in selected if item.partition == partition)
    shard_identities: list[JsonValue] = []
    for offset in range(0, len(records), _RESUME_MEMBERSHIP_SHARD_SIZE):
        payload = canonical_bytes(
            cast(
                JsonValue,
                [
                    item.model_dump(mode="json")
                    for item in records[
                        offset : offset + _RESUME_MEMBERSHIP_SHARD_SIZE
                    ]
                ],
            )
        )
        shard_identities.append(
            {
                "byte_size": len(payload),
                "sha256": hashlib.sha256(payload).hexdigest(),
            }
        )
    manifest: JsonValue = {
        "format": "p4-016-resume-membership-identity-v1",
        "partition": partition,
        "record_count": len(records),
        "shard_size": _RESUME_MEMBERSHIP_SHARD_SIZE,
        "shards": shard_identities,
    }
    return _resume_identity(manifest)


def _resume_bundle(
    *,
    action: P4016CudaActionV1,
    selected: tuple[CudaPackageMembershipV1, ...],
    seed: int,
    attempt: int,
    snapshot: Any,
    entrypoint_identity: CanonicalRecordIdentity,
    run_id: str = "p4-016-cuda-resume-qualification",
    checkpoint_artifact_id: str = "interruption-epoch-1",
    training_horizon_epochs: int = 2,
    purpose: CudaRunPurpose = CudaRunPurpose.CUDA_RESUME_QUALIFICATION,
) -> TrainingCheckpointBundleV1:
    parameters: JsonValue = {
        "batch_size": action.batch_size,
        "deterministic": True,
        "epochs": training_horizon_epochs,
        "image_size": action.image_size,
        "purpose": purpose.value,
        "workers": action.effective_workers,
    }
    environment: JsonValue = {
        "accelerator_model": action.accelerator_model,
        "cuda_device_count": action.cuda_device_count,
        "platform_architecture": action.platform_architecture,
        "platform_os": action.platform_os,
        "python_version": action.python_version,
        "torch_cuda_version": action.torch_cuda_version,
        "torch_version": action.torch_version,
        "ultralytics_version": action.ultralytics_version,
    }
    scaler_enabled = any(
        component.kind is CheckpointComponentKind.GRADIENT_SCALER_STATE
        for component in snapshot.components
    )
    return TrainingCheckpointBundleV1(
        plan=entrypoint_identity,
        source_request=_identity(action.canonical_bytes()),
        run_id=run_id,
        source_attempt=attempt,
        checkpoint_artifact_id=checkpoint_artifact_id,
        checkpoint_step=snapshot.observation.progress.completed_epochs,
        checkpoint_blob=checkpoint_component_aggregate_blob(snapshot.components),
        seeds=SeedSet(python=seed, numpy=seed, framework=seed, data_order=seed),
        training_membership=_resume_membership_identity(
            selected, partition="train"
        ),
        validation_membership=_resume_membership_identity(
            selected, partition="validation"
        ),
        partial_label_policy_sha256=action.partial_label_policy_sha256,
        class_order=P4_014B_CLASS_ORDER,
        training_parameters=_resume_identity(parameters),
        execution_environment=_resume_identity(environment),
        container_image=action.container_build,
        accelerator=CheckpointAccelerator.CUDA,
        ema_enabled=True,
        gradient_scaler_enabled=scaler_enabled,
        cuda_device_count=1,
        progress=snapshot.observation.progress,
        early_stopping=snapshot.observation.early_stopping,
        selection_metric=CheckpointSelectionMetricV1(
            metric_id="trainer-fitness",
            metric_value=snapshot.observation.early_stopping.best_metric,
        ),
        components=snapshot.components,
    )


_CANDIDATE_RESUME_SLOTS = ("candidate-resume-a", "candidate-resume-b")
_CANDIDATE_POINTER_NAME = "candidate-resume-current.json"
_CANDIDATE_SELECTED_CHECKPOINT_NAME = "candidate-selected-best.pt"


def _candidate_run_id(seed: int) -> str:
    return f"p4-016-candidate-s{seed}"


def _publish_candidate_selected_checkpoint(
    *,
    trainer: Any,
    checkpoint_directory: Path,
    snapshot: CudaTrainerStateSnapshot,
) -> BlobIdentity:
    """Atomically retain the framework checkpoint selected by early stopping."""

    destination = checkpoint_directory / _CANDIDATE_SELECTED_CHECKPOINT_NAME
    completed_epochs = snapshot.observation.progress.completed_epochs
    selected_epoch = snapshot.observation.early_stopping.best_epoch
    if selected_epoch == completed_epochs:
        source = Path(trainer.best)
        source_identity = _hash_checkpoint(source)
        payload = source.read_bytes()
        if len(payload) != source_identity.byte_size:
            raise CudaTrainingError("CUDA candidate selected checkpoint changed while read")
        temporary = checkpoint_directory / f"{_CANDIDATE_SELECTED_CHECKPOINT_NAME}.pending"
        if temporary.exists() or temporary.is_symlink():
            raise CudaTrainingError("CUDA candidate selected checkpoint staging path exists")
        _write_exact(temporary, payload)
        if _hash_checkpoint(temporary) != source_identity:
            raise CudaTrainingError("CUDA candidate selected checkpoint copy changed identity")
        os.replace(temporary, destination)
    if selected_epoch > completed_epochs or not destination.is_file() or destination.is_symlink():
        raise CudaTrainingError("CUDA candidate selected checkpoint is unavailable")
    return _hash_checkpoint(destination)


def _restore_candidate_selected_checkpoint(
    *, trainer: Any, checkpoint_directory: Path, expected: BlobIdentity
) -> None:
    """Restore the selected framework checkpoint into a fresh continuation run."""

    source = checkpoint_directory / _CANDIDATE_SELECTED_CHECKPOINT_NAME
    if _hash_checkpoint(source) != expected:
        raise CudaTrainingError("CUDA candidate selected checkpoint changed identity")
    destination = Path(trainer.best)
    if destination.exists() or destination.is_symlink():
        raise CudaTrainingError("CUDA candidate selected checkpoint restore target exists")
    payload = source.read_bytes()
    _write_exact(destination, payload)
    if _hash_checkpoint(destination) != expected:
        raise CudaTrainingError("CUDA candidate selected checkpoint restore changed identity")


def _retain_candidate_selected_checkpoint_in_model(
    *, trainer: Any, checkpoint_directory: Path, expected: BlobIdentity
) -> None:
    """Make the terminal SageMaker model archive contain the exact selected checkpoint."""

    source = checkpoint_directory / _CANDIDATE_SELECTED_CHECKPOINT_NAME
    if _hash_checkpoint(source) != expected:
        raise CudaTrainingError("CUDA candidate selected checkpoint changed identity")
    destination = Path(trainer.best)
    temporary = destination.with_name(f"{destination.name}.pending")
    if temporary.exists() or temporary.is_symlink():
        raise CudaTrainingError("CUDA candidate model checkpoint staging path exists")
    _write_exact(temporary, source.read_bytes())
    if _hash_checkpoint(temporary) != expected:
        raise CudaTrainingError("CUDA candidate model checkpoint copy changed identity")
    os.replace(temporary, destination)


def _admit_candidate_resume_archive(
    *,
    archive: VerifiedCudaResumeArchive,
    action: P4016CudaActionV1,
    selected: tuple[CudaPackageMembershipV1, ...],
    seed: int,
    attempt: int,
) -> None:
    bundle = archive.bundle
    training_membership = _resume_membership_identity(selected, partition="train")
    validation_membership = _resume_membership_identity(
        selected, partition="validation"
    )
    expected_seeds = SeedSet(python=seed, numpy=seed, framework=seed, data_order=seed)
    current_action_identity = _identity(action.canonical_bytes())
    current_action_resume = (
        bundle.source_request == current_action_identity
        and bundle.container_image == action.container_build
        and (
            bundle.source_attempt == attempt
            or (attempt > 1 and bundle.source_attempt == attempt - 1)
        )
    )
    predecessor = action.resume_predecessor
    predecessor_resume = (
        predecessor is not None
        and attempt in predecessor.target_attempts
        and bundle.source_attempt == predecessor.source_attempt
        and bundle.progress.completed_epochs == predecessor.completed_epochs
        and bundle.source_request == predecessor.action
        and bundle.container_image == predecessor.container_build
    )
    if (
        bundle.run_id != _candidate_run_id(seed)
        or not (current_action_resume or predecessor_resume)
        or bundle.plan != _identity(P4016CudaEntrypointContractV1().canonical_bytes())
        or bundle.seeds != expected_seeds
        or bundle.training_membership != training_membership
        or bundle.validation_membership != validation_membership
        or bundle.partial_label_policy_sha256 != action.partial_label_policy_sha256
        or bundle.progress.completed_epochs < 1
        or bundle.progress.completed_epochs >= action.maximum_epochs_per_seed
    ):
        raise CudaTrainingError("CUDA candidate resume archive changed identity")


def _load_candidate_resume_archive(
    *,
    checkpoint_directory: Path,
    action: P4016CudaActionV1,
    selected: tuple[CudaPackageMembershipV1, ...],
    seed: int,
    attempt: int,
) -> VerifiedCudaResumeArchive | None:
    admitted: dict[str, VerifiedCudaResumeArchive] = {}
    rejected: dict[str, Exception] = {}
    observed_checkpoint_state = False
    for slot in _CANDIDATE_RESUME_SLOTS:
        root = checkpoint_directory / slot
        if not root.exists() and not root.is_symlink():
            continue
        observed_checkpoint_state = True
        try:
            archive = load_cuda_resume_archive(root=root)
            _admit_candidate_resume_archive(
                archive=archive,
                action=action,
                selected=selected,
                seed=seed,
                attempt=attempt,
            )
        except (CudaResumeArchiveError, CudaTrainingError, OSError, ValueError) as error:
            rejected[slot] = error
            continue
        admitted[slot] = archive
    pointer_path = checkpoint_directory / _CANDIDATE_POINTER_NAME
    pointer: P4016CudaCandidateCheckpointPointerV1 | None = None
    if pointer_path.exists() or pointer_path.is_symlink():
        observed_checkpoint_state = True
        try:
            if pointer_path.is_symlink() or not pointer_path.is_file():
                raise CudaTrainingError("CUDA candidate checkpoint pointer is invalid")
            pointer = P4016CudaCandidateCheckpointPointerV1.from_json(
                pointer_path.read_bytes()
            )
        except (OSError, TypeError, ValueError) as error:
            raise CudaTrainingError(
                "CUDA candidate checkpoint pointer is invalid"
            ) from error
        pointed = admitted.get(pointer.active_slot)
        predecessor = action.resume_predecessor
        pointer_attempt_admitted = (
            pointer.attempt == attempt
            or (attempt > 1 and pointer.attempt == attempt - 1)
            or (
                predecessor is not None
                and attempt in predecessor.target_attempts
                and pointer.attempt == predecessor.source_attempt
            )
        )
        if (
            pointer.seed != seed
            or pointed is None
            or pointer.attempt != pointed.bundle.source_attempt
            or not pointer_attempt_admitted
            or pointer.completed_epochs != pointed.bundle.progress.completed_epochs
            or pointer.resume_bundle != _identity(pointed.bundle.canonical_bytes())
            or _hash_checkpoint(
                checkpoint_directory / _CANDIDATE_SELECTED_CHECKPOINT_NAME
            )
            != pointer.selected_checkpoint
        ):
            failure = CudaTrainingError("CUDA candidate checkpoint pointer changed identity")
            raise failure from rejected.get(pointer.active_slot)
        return pointed
    if observed_checkpoint_state:
        raise CudaTrainingError("CUDA candidate checkpoint has no valid pointer")
    return None


def _copy_verified_candidate_archive(
    *, staged: VerifiedCudaResumeArchive, root: Path
) -> VerifiedCudaResumeArchive:
    if root.exists() or root.is_symlink():
        raise CudaTrainingError("CUDA candidate checkpoint publication target exists")
    root.mkdir(mode=0o700)
    sources = (staged.root / "resume-bundle.json", *staged.component_paths.values())
    published_paths: dict[tuple[CheckpointComponentKind, int | None], Path] = {}
    source_keys = {path: key for key, path in staged.component_paths.items()}
    for source in sources:
        payload = source.read_bytes()
        destination = root / source.relative_to(staged.root)
        _write_exact(destination, payload)
        metadata = destination.stat(follow_symlinks=False)
        observed = destination.read_bytes()
        if (
            destination.is_symlink()
            or not stat.S_ISREG(metadata.st_mode)
            or metadata.st_nlink != 1
            or len(observed) != len(payload)
            or not hmac.compare_digest(
                hashlib.sha256(observed).digest(), hashlib.sha256(payload).digest()
            )
        ):
            raise CudaTrainingError("CUDA candidate checkpoint copy changed identity")
        key = source_keys.get(source)
        if key is not None:
            published_paths[key] = destination
    for directory in (root / "components", root):
        descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
    return VerifiedCudaResumeArchive(
        root=root,
        bundle=staged.bundle,
        component_paths=published_paths,
    )


def _write_candidate_resume_archive(
    *,
    checkpoint_directory: Path,
    action: P4016CudaActionV1,
    selected: tuple[CudaPackageMembershipV1, ...],
    seed: int,
    attempt: int,
    snapshot: CudaTrainerStateSnapshot,
) -> tuple[VerifiedCudaResumeArchive, CanonicalRecordIdentity]:
    completed_epochs = snapshot.observation.progress.completed_epochs
    slot = _CANDIDATE_RESUME_SLOTS[(completed_epochs - 1) % len(_CANDIDATE_RESUME_SLOTS)]
    root = checkpoint_directory / slot
    staging = checkpoint_directory.parent / f".{checkpoint_directory.name}-{slot}.pending"
    if root.is_symlink():
        raise CudaTrainingError("CUDA candidate checkpoint slot is linked")
    if root.exists():
        if not root.is_dir():
            raise CudaTrainingError("CUDA candidate checkpoint slot is invalid")
        shutil.rmtree(root)
    if staging.exists() or staging.is_symlink():
        raise CudaTrainingError("CUDA candidate checkpoint staging path already exists")
    bundle = _resume_bundle(
        action=action,
        selected=selected,
        seed=seed,
        attempt=attempt,
        snapshot=snapshot,
        entrypoint_identity=_identity(P4016CudaEntrypointContractV1().canonical_bytes()),
        run_id=_candidate_run_id(seed),
        checkpoint_artifact_id=f"candidate-epoch-{completed_epochs:04d}",
        training_horizon_epochs=action.maximum_epochs_per_seed,
        purpose=CudaRunPurpose.CANDIDATE_ATTEMPT,
    )
    staged_archive = write_cuda_resume_archive(
        root=staging,
        bundle=bundle,
        component_payloads=snapshot.component_payloads,
    )
    archive = _copy_verified_candidate_archive(staged=staged_archive, root=root)
    shutil.rmtree(staging)
    directory_descriptor = os.open(
        checkpoint_directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    )
    try:
        os.fsync(directory_descriptor)
    finally:
        os.close(directory_descriptor)
    bundle_identity = _identity(archive.bundle.canonical_bytes())
    pointer = P4016CudaCandidateCheckpointPointerV1(
        seed=seed,
        attempt=attempt,
        completed_epochs=completed_epochs,
        active_slot=cast(Literal["candidate-resume-a", "candidate-resume-b"], slot),
        resume_bundle=bundle_identity,
        selected_checkpoint=_hash_checkpoint(
            checkpoint_directory / _CANDIDATE_SELECTED_CHECKPOINT_NAME
        ),
    )
    temporary = checkpoint_directory / f"{_CANDIDATE_POINTER_NAME}.pending"
    destination = checkpoint_directory / _CANDIDATE_POINTER_NAME
    if temporary.exists() or temporary.is_symlink():
        temporary.unlink()
    _write_exact(temporary, pointer.canonical_bytes())
    os.replace(temporary, destination)
    return archive, bundle_identity


def execute_cuda_candidate_training(
    *,
    action: P4016CudaActionV1,
    package: VerifiedCudaDataPackage,
    seed: int,
    attempt: int,
    model_directory: Path,
    output_directory: Path,
    checkpoint_directory: Path,
    trainer_type: type[CudaResumablePartialLabelDetectionTrainer] = (
        CudaResumablePartialLabelDetectionTrainer
    ),
) -> P4016CudaCandidateRunReportV1:
    """Run one bounded full-data candidate attempt with Spot-safe epoch checkpoints."""

    action_identity = _identity(action.canonical_bytes())
    manifest_identity = _identity(package.manifest.canonical_bytes())
    entrypoint_identity = _identity(P4016CudaEntrypointContractV1().canonical_bytes())
    if (
        type(seed) is not int
        or seed not in action.training_seeds
        or type(attempt) is not int
        or attempt < 1
        or attempt > action.maximum_attempts_per_seed
        or action.package_manifest != manifest_identity
    ):
        raise CudaTrainingError("CUDA candidate seed or attempt is outside the frozen matrix")
    _prepare_writable_directory(model_directory, require_empty=True)
    _prepare_writable_directory(output_directory, require_empty=True)
    _prepare_writable_directory(checkpoint_directory, require_empty=False)

    records = load_cuda_execution_records(package)
    selected = tuple(sorted(records.membership, key=lambda item: item.record_id))
    data_yaml = materialize_cuda_dataset_yaml(
        package=package,
        selected=selected,
        root=output_directory / "candidate-input",
        expected_training_samples=package.manifest.training_samples,
        expected_validation_samples=package.manifest.validation_samples,
    )
    sample_ids = {
        str(package.root / item.media_relative_path): item.record_id
        for item in selected
        if item.partition == "train"
    }
    resume_archive = _load_candidate_resume_archive(
        checkpoint_directory=checkpoint_directory,
        action=action,
        selected=selected,
        seed=seed,
        attempt=attempt,
    )
    snapshots: list[CudaTrainerStateSnapshot] = []
    resume_identities: list[CanonicalRecordIdentity] = []
    try:
        trainer = trainer_type(
            overrides={
                "model": str(package.root / "weights" / "yolo26s-base.pt"),
                "data": str(data_yaml),
                "epochs": action.maximum_epochs_per_seed,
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
            supervision=records.supervision,
            expected_epochs=80,
            sample_id_by_media_path=sample_ids,
            resume_archive=resume_archive,
        )
    except Exception as error:
        raise CudaTrainingError(
            "CUDA candidate trainer initialization failed",
            event="p4-016.cuda-candidate-initialization-failed",
        ) from error
    if resume_archive is not None:
        try:
            _restore_candidate_selected_checkpoint(
                trainer=trainer,
                checkpoint_directory=checkpoint_directory,
                expected=_hash_checkpoint(
                    checkpoint_directory / _CANDIDATE_SELECTED_CHECKPOINT_NAME
                ),
            )
        except Exception as error:
            raise CudaTrainingError(
                "CUDA candidate selected checkpoint restoration failed",
                event="p4-016.cuda-candidate-checkpoint-persist-failed",
            ) from error

    def capture(current: Any) -> None:
        if current.epoch + 1 > action.maximum_epochs_per_seed:
            return
        if (
            snapshots
            and current.warehouse_samples_consumed
            == snapshots[-1].observation.progress.samples_consumed
        ):
            # Ultralytics invokes on_fit_epoch_end again from final_eval() after
            # incrementing trainer.epoch, including when early stopping ends
            # below the configured horizon. No training samples were consumed,
            # so the existing completed-epoch snapshot remains authoritative.
            return
        try:
            value = current.capture_resume_snapshot()
        except Exception as error:
            raise CudaTrainingError(
                "CUDA candidate snapshot capture failed",
                event="p4-016.cuda-candidate-snapshot-capture-failed",
            ) from error
        if not isinstance(value, CudaTrainerStateSnapshot):
            raise CudaTrainingError(
                "CUDA candidate snapshot type changed",
                event="p4-016.cuda-candidate-snapshot-capture-failed",
            )
        try:
            _publish_candidate_selected_checkpoint(
                trainer=current,
                checkpoint_directory=checkpoint_directory,
                snapshot=value,
            )
            _, bundle_identity = _write_candidate_resume_archive(
                checkpoint_directory=checkpoint_directory,
                action=action,
                selected=selected,
                seed=seed,
                attempt=attempt,
                snapshot=value,
            )
        except Exception as error:
            raise CudaTrainingError(
                "CUDA candidate snapshot persistence failed",
                event="p4-016.cuda-candidate-checkpoint-persist-failed",
            ) from error
        snapshots.append(value)
        resume_identities.append(bundle_identity)

    try:
        trainer.add_callback("on_fit_epoch_end", capture)
        trainer.train()  # type: ignore[no-untyped-call]
    except CudaTrainingError:
        raise
    except Exception as error:
        raise CudaTrainingError(
            "CUDA candidate trainer failed",
            event="p4-016.cuda-candidate-training-failed",
        ) from error
    if not snapshots or not resume_identities:
        raise CudaTrainingError(
            "CUDA candidate attempt retained no completed epoch",
            event="p4-016.cuda-candidate-checkpoint-callback-missing",
        )
    snapshot = snapshots[-1]
    selected_checkpoint = _hash_checkpoint(
        checkpoint_directory / _CANDIDATE_SELECTED_CHECKPOINT_NAME
    )
    try:
        _retain_candidate_selected_checkpoint_in_model(
            trainer=trainer,
            checkpoint_directory=checkpoint_directory,
            expected=selected_checkpoint,
        )
    except Exception as error:
        raise CudaTrainingError(
            "CUDA candidate selected checkpoint retention failed",
            event="p4-016.cuda-candidate-report-failed",
        ) from error
    try:
        report = P4016CudaCandidateRunReportV1(
            action=action_identity,
            package_manifest=manifest_identity,
            entrypoint=entrypoint_identity,
            seed=seed,
            attempt=attempt,
            outcome=CudaRunOutcome.SUCCEEDED,
            epochs_completed=snapshot.observation.progress.completed_epochs,
            training_samples=package.manifest.training_samples,
            validation_samples=package.manifest.validation_samples,
            checkpoint=selected_checkpoint,
            resume_bundle=resume_identities[-1],
        )
    except (TypeError, ValueError) as error:
        raise CudaTrainingError(
            "CUDA candidate terminal report failed",
            event="p4-016.cuda-candidate-report-failed",
        ) from error
    try:
        _write_exact(
            output_directory / "p4-016-candidate-report.json",
            report.canonical_bytes(),
        )
    except (OSError, TypeError, ValueError) as error:
        raise CudaTrainingError(
            "CUDA candidate terminal report could not be retained",
            event="p4-016.cuda-candidate-report-failed",
        ) from error
    return report


def _capture_training_epoch_snapshot(
    current: Any,
    *,
    target_epochs: int,
    snapshots: list[CudaTrainerStateSnapshot],
    stop_at_target: bool = False,
) -> None:
    """Capture real training epochs while ignoring Ultralytics' final-eval callback."""

    # Ultralytics emits on_fit_epoch_end once more from final_eval() after
    # temporarily incrementing trainer.epoch. That callback validates the
    # selected checkpoint but does not consume another training epoch.
    if current.epoch + 1 > target_epochs:
        return
    value = current.capture_resume_snapshot()
    if not isinstance(value, CudaTrainerStateSnapshot):
        raise CudaTrainingError("CUDA resume snapshot type changed")
    snapshots.append(value)
    if stop_at_target and current.epoch + 1 == target_epochs:
        current.stop = True


def execute_cuda_resume_qualification_stage(
    *,
    action: P4016CudaActionV1,
    package: VerifiedCudaDataPackage,
    seed: int,
    attempt: int,
    stage: CudaResumeQualificationStage,
    workspace_root: Path,
    trainer_type: type[CudaResumablePartialLabelDetectionTrainer] = (
        CudaResumablePartialLabelDetectionTrainer
    ),
) -> P4016CudaResumeStageReportV1:
    """Execute one isolated control, interruption, or resume child stage."""

    from warehouse_vpc.modeling.cuda_resume import (
        load_cuda_resume_archive,
        write_cuda_resume_archive,
    )

    action_identity = _identity(action.canonical_bytes())
    manifest_identity = _identity(package.manifest.canonical_bytes())
    entrypoint_identity = _identity(P4016CudaEntrypointContractV1().canonical_bytes())
    if (
        type(seed) is not int
        or seed not in action.training_seeds
        or type(attempt) is not int
        or attempt != 1
        or action.package_manifest != manifest_identity
        or workspace_root.is_symlink()
        or not workspace_root.is_dir()
    ):
        raise CudaTrainingError("CUDA resume qualification stage is outside its boundary")
    stage_root = workspace_root / stage.value.lower()
    if stage_root.exists() or stage_root.is_symlink():
        raise CudaTrainingError("CUDA resume qualification stage already exists")
    stage_root.mkdir(mode=0o700)

    records = load_cuda_execution_records(package)
    print('{"event":"p4-016.cuda-resume-child-records-loaded"}', flush=True)
    selected = select_cuda_smoke_membership(records, split_seed=action.split_seed)
    data_yaml = materialize_cuda_smoke_yaml(
        package=package,
        selected=selected,
        root=stage_root / "input",
    )
    print('{"event":"p4-016.cuda-resume-child-workspace-materialized"}', flush=True)
    supervision = {item.record_id: records.supervision[item.record_id] for item in selected}
    sample_ids = {
        str(package.root / item.media_relative_path): item.record_id
        for item in selected
        if item.partition == "train"
    }
    target_epochs = 1 if stage is CudaResumeQualificationStage.INTERRUPTION else 2
    training_horizon_epochs = 2
    resume_archive = (
        load_cuda_resume_archive(root=workspace_root / "interruption" / "resume-archive")
        if stage is CudaResumeQualificationStage.RESUME
        else None
    )
    model_root = stage_root / "model"
    _prepare_writable_directory(model_root, require_empty=True)
    snapshots: list[CudaTrainerStateSnapshot] = []
    try:
        trainer = trainer_type(
            overrides={
                "model": str(package.root / "weights" / "yolo26s-base.pt"),
                "data": str(data_yaml),
                # Every stage must use the same two-epoch optimization schedule.
                # The interruption stage stops after its first captured epoch;
                # configuring it as a one-epoch run would change warmup and LR.
                "epochs": training_horizon_epochs,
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
                "project": str(model_root),
                "name": "training",
                "exist_ok": False,
                "save": True,
                "save_period": 1,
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
            supervision=supervision,
            expected_epochs=training_horizon_epochs,
            sample_id_by_media_path=sample_ids,
            resume_archive=resume_archive,
        )
    except Exception as error:
        raise CudaTrainingError(
            "CUDA resume qualification trainer construction failed",
            event="p4-016.cuda-resume-child-trainer-construction-failed",
        ) from error
    print('{"event":"p4-016.cuda-resume-child-trainer-constructed"}', flush=True)

    try:
        def capture(current: Any) -> None:
            _capture_training_epoch_snapshot(
                current,
                target_epochs=target_epochs,
                snapshots=snapshots,
                stop_at_target=(stage is CudaResumeQualificationStage.INTERRUPTION),
            )

        trainer.add_callback("on_fit_epoch_end", capture)
        print('{"event":"p4-016.cuda-resume-child-training-started"}', flush=True)
        trainer.train()  # type: ignore[no-untyped-call]
        print('{"event":"p4-016.cuda-resume-child-training-completed"}', flush=True)
    except Exception as error:
        raise CudaTrainingError(
            "CUDA resume qualification trainer failed",
            event="p4-016.cuda-resume-child-training-loop-failed",
        ) from error
    if not snapshots or snapshots[-1].observation.progress.completed_epochs != target_epochs:
        raise CudaTrainingError("CUDA resume qualification did not reach its stage horizon")
    snapshot = snapshots[-1]
    resume_bundle_identity: CanonicalRecordIdentity | None = None
    if stage is CudaResumeQualificationStage.INTERRUPTION:
        bundle = _resume_bundle(
            action=action,
            selected=selected,
            seed=seed,
            attempt=attempt,
            snapshot=snapshot,
            entrypoint_identity=entrypoint_identity,
        )
        archive = write_cuda_resume_archive(
            root=stage_root / "resume-archive",
            bundle=bundle,
            component_payloads=snapshot.component_payloads,
        )
        resume_bundle_identity = _identity(archive.bundle.canonical_bytes())
    stage_report = P4016CudaResumeStageReportV1(
        action=action_identity,
        package_manifest=manifest_identity,
        entrypoint=entrypoint_identity,
        seed=seed,
        attempt=cast(Literal[1], attempt),
        stage=stage,
        completed_epochs=target_epochs,
        observation=snapshot.observation,
        checkpoint=snapshot.observation.selected_checkpoint,
        resume_bundle=resume_bundle_identity,
    )
    _write_exact(stage_root / "stage-report.json", stage_report.canonical_bytes())
    return stage_report


def run_cuda_resume_qualification_processes(
    *,
    action_path: Path,
    package_manifest_path: Path,
    package_root: Path,
    workspace_root: Path,
    seed: int,
    attempt: int = 1,
    interpreter: Path | None = None,
) -> P4016CudaResumeQualificationReportV1:
    """Run the qualification in three fresh interpreters and compare exact state."""

    if workspace_root.exists() or workspace_root.is_symlink():
        raise CudaTrainingError("CUDA resume qualification workspace already exists")
    workspace_root.mkdir(mode=0o700, parents=False)
    # Preserve the virtual-environment launcher path.  Resolving it follows the
    # venv's Python symlink to the base interpreter, which drops the locked
    # environment when the isolated SageMaker stage is started.
    executable = interpreter or Path(sys.executable)
    if not executable.is_absolute():
        raise CudaTrainingError("CUDA resume qualification interpreter is not absolute")
    reports: dict[CudaResumeQualificationStage, P4016CudaResumeStageReportV1] = {}
    for stage in CudaResumeQualificationStage:
        command = (
            str(executable),
            "-m",
            "warehouse_vpc.modeling.cuda_training",
            "resume-qualification-stage",
            "--action",
            str(action_path),
            "--package-manifest",
            str(package_manifest_path),
            "--package-root",
            str(package_root),
            "--workspace-root",
            str(workspace_root),
            "--stage",
            stage.value,
            "--seed",
            str(seed),
            "--attempt",
            str(attempt),
        )
        try:
            completed = subprocess.run(
                command,
                check=False,
                capture_output=True,
                timeout=7_200,
            )
        except (OSError, subprocess.SubprocessError) as error:
            raise CudaTrainingError("CUDA resume qualification child did not complete") from error
        if completed.returncode != 0:
            child_events: list[str] = []
            if len(completed.stdout) <= P4_016_CUDA_RUN_REPORT_MAX_BYTES:
                for line in completed.stdout.splitlines():
                    if len(line) > 512:
                        continue
                    try:
                        value = parse_json_strict(line, max_bytes=512)
                    except (TypeError, ValueError):
                        continue
                    if (
                        isinstance(value, dict)
                        and set(value) == {"event"}
                        and isinstance(value["event"], str)
                        and value["event"] in _CUDA_RESUME_CHILD_EVENTS
                    ):
                        child_events.append(value["event"])
            if not child_events:
                child_events.append("p4-016.cuda-admission-failed")
            failure = P4016CudaResumeChildFailureV1(
                stage=stage,
                return_code=completed.returncode,
                child_events=tuple(child_events),
            )
            _write_exact(workspace_root / "resume-child-failure.json", failure.canonical_bytes())
            for event in child_events:
                print(
                    canonical_bytes(
                        {
                            "child_event": event,
                            "event": "p4-016.cuda-resume-child-diagnostic",
                            "stage": stage.value,
                        }
                    ).decode("utf-8"),
                    flush=True,
                )
            raise CudaTrainingError(
                "CUDA resume qualification child failed",
                event="p4-016.cuda-resume-child-failed",
            )
        path = workspace_root / stage.value.lower() / "stage-report.json"
        child_report = P4016CudaResumeStageReportV1.from_json(_read_exact_report(path))
        if (
            child_report.stage is not stage
            or child_report.seed != seed
            or child_report.attempt != attempt
        ):
            raise CudaTrainingError("CUDA resume qualification child report changed identity")
        reports[stage] = child_report

    control = reports[CudaResumeQualificationStage.CONTROL]
    interrupted = reports[CudaResumeQualificationStage.INTERRUPTION]
    resumed = reports[CudaResumeQualificationStage.RESUME]
    shared = (control.action, control.package_manifest, control.entrypoint)
    if any(
        (report.action, report.package_manifest, report.entrypoint) != shared
        for report in reports.values()
    ) or interrupted.resume_bundle is None:
        raise CudaTrainingError("CUDA resume qualification child identities disagree")
    mismatches = tuple(
        sorted(
            field
            for field in _RESUME_OBSERVATION_FIELDS
            if getattr(control.observation, field) != getattr(resumed.observation, field)
        )
    )
    qualification_report = P4016CudaResumeQualificationReportV1(
        action=control.action,
        package_manifest=control.package_manifest,
        entrypoint=control.entrypoint,
        seed=seed,
        interruption_checkpoint=interrupted.checkpoint,
        interruption_resume_bundle=interrupted.resume_bundle,
        control=control.observation,
        interrupted_then_resumed=resumed.observation,
        outcome=(
            ResumeQualificationOutcome.NOT_EQUIVALENT
            if mismatches
            else ResumeQualificationOutcome.EQUIVALENT
        ),
        mismatch_fields=mismatches,
        managed_spot_eligibility_proven=not mismatches,
    )
    _write_exact(
        workspace_root / "qualification-report.json",
        qualification_report.canonical_bytes(),
    )
    return qualification_report


__all__ = [
    "CudaExecutionRecords",
    "CudaResumeQualificationStage",
    "CudaRunFailureCode",
    "CudaRunOutcome",
    "CudaRunPurpose",
    "P4016CudaCandidateCheckpointPointerV1",
    "P4016CudaCandidateRunReportV1",
    "P4016CudaEntrypointContractV1",
    "P4016CudaResumeChildFailureV1",
    "P4016CudaResumeQualificationReportV1",
    "P4016CudaResumeStageReportV1",
    "P4016CudaRunReportV1",
    "execute_cuda_candidate_training",
    "execute_cuda_resume_qualification_stage",
    "execute_cuda_smoke_training",
    "load_cuda_execution_records",
    "materialize_cuda_dataset_yaml",
    "materialize_cuda_smoke_yaml",
    "run_cuda_resume_qualification_processes",
    "select_cuda_smoke_membership",
]
