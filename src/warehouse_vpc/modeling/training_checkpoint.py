"""Complete, framework-neutral checkpoint state and resume qualification."""

from __future__ import annotations

import hashlib
import hmac
import math
from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated, Literal, cast

from pydantic import Field, Strict, field_validator, model_validator

from warehouse_vpc.contracts.canonical import JsonValue, canonical_bytes, parse_json_strict
from warehouse_vpc.contracts.envelope import Sha256Digest
from warehouse_vpc.contracts.model import ContractModel
from warehouse_vpc.modeling.contracts import CanonicalClass
from warehouse_vpc.modeling.manifests import (
    BlobIdentity,
    CanonicalRecordIdentity,
    SeedSet,
)

TRAINING_CHECKPOINT_SCHEMA_VERSION = 1
MAX_TRAINING_CHECKPOINT_BUNDLE_BYTES = 1024 * 1024

type PositiveCount = Annotated[int, Strict(), Field(ge=1, le=(2**53) - 1)]
type NonNegativeCount = Annotated[int, Strict(), Field(ge=0, le=(2**53) - 1)]
type FiniteMetric = Annotated[float, Strict(), Field(allow_inf_nan=False)]


class TrainingCheckpointError(ValueError):
    """Checkpoint state is malformed, incomplete, or incompatible."""


class UnsupportedTrainingCheckpointVersion(TrainingCheckpointError):
    """The checkpoint schema cannot be consumed by this implementation."""


class CheckpointAccelerator(StrEnum):
    CPU = "CPU"
    MPS = "MPS"
    CUDA = "CUDA"


class CheckpointComponentKind(StrEnum):
    MODEL_WEIGHTS = "MODEL_WEIGHTS"
    MODEL_GRADIENTS = "MODEL_GRADIENTS"
    EMA_WEIGHTS = "EMA_WEIGHTS"
    OPTIMIZER_STATE = "OPTIMIZER_STATE"
    LR_SCHEDULER_STATE = "LR_SCHEDULER_STATE"
    GRADIENT_SCALER_STATE = "GRADIENT_SCALER_STATE"
    PYTHON_RNG_STATE = "PYTHON_RNG_STATE"
    NUMPY_RNG_STATE = "NUMPY_RNG_STATE"
    TORCH_CPU_RNG_STATE = "TORCH_CPU_RNG_STATE"
    TORCH_MPS_RNG_STATE = "TORCH_MPS_RNG_STATE"
    TORCH_CUDA_RNG_STATE = "TORCH_CUDA_RNG_STATE"
    DATA_SAMPLER_STATE = "DATA_SAMPLER_STATE"
    DATALOADER_GENERATOR_STATE = "DATALOADER_GENERATOR_STATE"
    GRADIENT_ACCUMULATION_STATE = "GRADIENT_ACCUMULATION_STATE"
    TRAINER_STATE = "TRAINER_STATE"
    TRAINING_TRACE_STATE = "TRAINING_TRACE_STATE"


class ResumeQualificationOutcome(StrEnum):
    EQUIVALENT = "EQUIVALENT"
    NOT_EQUIVALENT = "NOT_EQUIVALENT"


class _CheckpointSchemaV1(ContractModel):
    schema_version: Literal[1] = 1

    @field_validator("schema_version", mode="before")
    @classmethod
    def _require_schema_one(cls, value: object) -> object:
        if type(value) is not int or value != TRAINING_CHECKPOINT_SCHEMA_VERSION:
            raise ValueError("training checkpoint schema version must be the integer 1")
        return value


class CheckpointStateComponentV1(ContractModel):
    kind: CheckpointComponentKind
    replica_index: NonNegativeCount | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
    )
    blob: BlobIdentity

    @model_validator(mode="after")
    def _validate_replica(self) -> CheckpointStateComponentV1:
        is_cuda_rng = self.kind is CheckpointComponentKind.TORCH_CUDA_RNG_STATE
        if is_cuda_rng != (self.replica_index is not None):
            raise ValueError("only CUDA RNG state may carry a replica index")
        return self


def _canonical_checkpoint_components(
    values: tuple[CheckpointStateComponentV1, ...],
) -> tuple[CheckpointStateComponentV1, ...]:
    ordered = tuple(
        sorted(
            values,
            key=lambda item: (
                item.kind.value,
                -1 if item.replica_index is None else item.replica_index,
            ),
        )
    )
    keys = {(item.kind, item.replica_index) for item in ordered}
    if len(keys) != len(ordered):
        raise ValueError("checkpoint component identities must be unique")
    return ordered


class TrainingProgressStateV1(ContractModel):
    completed_epochs: NonNegativeCount
    active_epoch: PositiveCount
    next_batch_index: NonNegativeCount
    global_step: NonNegativeCount
    samples_consumed: NonNegativeCount

    @model_validator(mode="after")
    def _validate_epoch_position(self) -> TrainingProgressStateV1:
        if self.active_epoch != self.completed_epochs + 1:
            raise ValueError("active epoch must immediately follow completed epochs")
        if self.next_batch_index != 0:
            raise ValueError("checkpoint progress must be captured at an epoch boundary")
        if self.completed_epochs and (self.global_step == 0 or self.samples_consumed == 0):
            raise ValueError("completed progress requires steps and consumed samples")
        return self


class EarlyStoppingStateV1(ContractModel):
    metric_id: str = Field(
        min_length=1,
        max_length=128,
        pattern=r"^[a-z][a-z0-9]*(?:[._-][a-z0-9]+)*$",
    )
    direction: Literal["MINIMIZE", "MAXIMIZE"]
    best_metric: FiniteMetric
    best_epoch: NonNegativeCount
    patience_epochs: PositiveCount
    epochs_without_improvement: NonNegativeCount

    @field_validator("best_metric")
    @classmethod
    def _reject_negative_zero(cls, value: float) -> float:
        if value == 0.0 and math.copysign(1.0, value) < 0.0:
            raise ValueError("early-stopping metric cannot use negative zero")
        return value

    @model_validator(mode="after")
    def _validate_patience(self) -> EarlyStoppingStateV1:
        if self.epochs_without_improvement > self.patience_epochs:
            raise ValueError("early-stopping state exceeds its patience")
        return self


class CheckpointSelectionMetricV1(ContractModel):
    metric_id: str = Field(
        min_length=1,
        max_length=128,
        pattern=r"^[a-z][a-z0-9]*(?:[._-][a-z0-9]+)*$",
    )
    metric_value: FiniteMetric
    metric_evidence: CanonicalRecordIdentity | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
    )

    @field_validator("metric_value")
    @classmethod
    def _reject_negative_zero(cls, value: float) -> float:
        if value == 0.0 and math.copysign(1.0, value) < 0.0:
            raise ValueError("checkpoint metric cannot use negative zero")
        return value


class CheckpointBundleReferenceV1(ContractModel):
    checkpoint_artifact_id: str = Field(
        min_length=1,
        max_length=96,
        pattern=r"^[a-z][a-z0-9]*(?:[._-][a-z0-9]+)*$",
    )
    bundle: CanonicalRecordIdentity


class TrainingCheckpointBundleIndexV1(_CheckpointSchemaV1):
    checkpoints: tuple[CheckpointBundleReferenceV1, ...] = Field(
        min_length=1,
        max_length=255,
    )

    @field_validator("checkpoints")
    @classmethod
    def _sort_checkpoints(
        cls,
        values: tuple[CheckpointBundleReferenceV1, ...],
    ) -> tuple[CheckpointBundleReferenceV1, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.checkpoint_artifact_id))
        if len({item.checkpoint_artifact_id for item in ordered}) != len(ordered):
            raise ValueError("checkpoint bundle index artifact identities must be unique")
        return ordered

    def canonical_bytes(self) -> bytes:
        return canonical_bytes(
            cast(JsonValue, self.model_dump(mode="json")),
            max_bytes=MAX_TRAINING_CHECKPOINT_BUNDLE_BYTES,
        )

    @classmethod
    def from_json(cls, raw: bytes | str) -> TrainingCheckpointBundleIndexV1:
        value = parse_json_strict(raw, max_bytes=MAX_TRAINING_CHECKPOINT_BUNDLE_BYTES)
        schema_version = value.get("schema_version") if isinstance(value, dict) else None
        if type(schema_version) is not int or schema_version != 1:
            raise UnsupportedTrainingCheckpointVersion(
                "training checkpoint bundle-index version is unsupported"
            )
        return cls.model_validate(value)


class TrainingCheckpointBundleV1(_CheckpointSchemaV1):
    claim_boundary: Literal["framework-neutral-resume-state-only"] = (
        "framework-neutral-resume-state-only"
    )
    plan: CanonicalRecordIdentity
    source_request: CanonicalRecordIdentity
    run_id: str = Field(
        min_length=1,
        max_length=128,
        pattern=r"^[a-z][a-z0-9]*(?:[._-][a-z0-9]+)*$",
    )
    source_attempt: PositiveCount
    checkpoint_artifact_id: str = Field(
        min_length=1,
        max_length=96,
        pattern=r"^[a-z][a-z0-9]*(?:[._-][a-z0-9]+)*$",
    )
    checkpoint_step: PositiveCount
    checkpoint_blob: BlobIdentity
    checkpoint_format: Literal["warehouse-checkpoint-set-v1"] = "warehouse-checkpoint-set-v1"
    seeds: SeedSet
    training_membership: CanonicalRecordIdentity
    validation_membership: CanonicalRecordIdentity
    partial_label_policy_sha256: Sha256Digest | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
    )
    class_order: tuple[CanonicalClass, ...] = Field(min_length=1, max_length=64)
    training_parameters: CanonicalRecordIdentity
    execution_environment: CanonicalRecordIdentity
    container_image: CanonicalRecordIdentity
    accelerator: CheckpointAccelerator
    ema_enabled: bool
    gradient_scaler_enabled: bool
    cuda_device_count: Annotated[int, Strict(), Field(ge=0, le=16)]
    progress: TrainingProgressStateV1
    early_stopping: EarlyStoppingStateV1
    selection_metric: CheckpointSelectionMetricV1
    components: tuple[CheckpointStateComponentV1, ...] = Field(
        min_length=8,
        max_length=27,
    )

    @field_validator(
        "ema_enabled",
        "gradient_scaler_enabled",
        mode="before",
    )
    @classmethod
    def _require_exact_boolean(cls, value: object) -> object:
        if type(value) is not bool:
            raise ValueError("checkpoint feature flags must be booleans")
        return value

    @field_validator("class_order")
    @classmethod
    def _validate_class_order(
        cls,
        values: tuple[CanonicalClass, ...],
    ) -> tuple[CanonicalClass, ...]:
        if len(set(values)) != len(values):
            raise ValueError("checkpoint class order must not contain duplicates")
        return values

    @field_validator("components")
    @classmethod
    def _sort_components(
        cls,
        values: tuple[CheckpointStateComponentV1, ...],
    ) -> tuple[CheckpointStateComponentV1, ...]:
        return _canonical_checkpoint_components(values)

    @model_validator(mode="after")
    def _validate_complete_state(self) -> TrainingCheckpointBundleV1:
        kinds = [item.kind for item in self.components]
        required = {
            CheckpointComponentKind.MODEL_WEIGHTS,
            CheckpointComponentKind.OPTIMIZER_STATE,
            CheckpointComponentKind.LR_SCHEDULER_STATE,
            CheckpointComponentKind.PYTHON_RNG_STATE,
            CheckpointComponentKind.NUMPY_RNG_STATE,
            CheckpointComponentKind.TORCH_CPU_RNG_STATE,
            CheckpointComponentKind.DATA_SAMPLER_STATE,
            CheckpointComponentKind.DATALOADER_GENERATOR_STATE,
        }
        singular = required | {
            CheckpointComponentKind.MODEL_GRADIENTS,
            CheckpointComponentKind.EMA_WEIGHTS,
            CheckpointComponentKind.GRADIENT_SCALER_STATE,
            CheckpointComponentKind.TORCH_MPS_RNG_STATE,
            CheckpointComponentKind.GRADIENT_ACCUMULATION_STATE,
            CheckpointComponentKind.TRAINER_STATE,
            CheckpointComponentKind.TRAINING_TRACE_STATE,
        }
        if any(kinds.count(kind) > 1 for kind in singular):
            raise ValueError("checkpoint singular components may appear only once")
        if not required.issubset(kinds):
            raise ValueError("checkpoint bundle is missing required continuation state")
        if self.ema_enabled != (CheckpointComponentKind.EMA_WEIGHTS in kinds):
            raise ValueError("checkpoint EMA flag and state disagree")
        if self.gradient_scaler_enabled != (CheckpointComponentKind.GRADIENT_SCALER_STATE in kinds):
            raise ValueError("checkpoint scaler flag and state disagree")
        cuda_indices = {
            item.replica_index
            for item in self.components
            if item.kind is CheckpointComponentKind.TORCH_CUDA_RNG_STATE
        }
        if self.accelerator is CheckpointAccelerator.CUDA:
            if self.cuda_device_count < 1 or cuda_indices != set(range(self.cuda_device_count)):
                raise ValueError("checkpoint must contain every CUDA RNG state")
            if CheckpointComponentKind.TORCH_MPS_RNG_STATE in kinds:
                raise ValueError("CUDA checkpoint cannot contain MPS RNG state")
        elif self.cuda_device_count != 0 or cuda_indices:
            raise ValueError("non-CUDA checkpoint cannot contain CUDA RNG state")
        elif self.accelerator is CheckpointAccelerator.MPS:
            if kinds.count(CheckpointComponentKind.TORCH_MPS_RNG_STATE) != 1:
                raise ValueError("MPS checkpoint requires its accelerator RNG state")
        elif CheckpointComponentKind.TORCH_MPS_RNG_STATE in kinds:
            raise ValueError("CPU checkpoint cannot contain MPS RNG state")
        if self.early_stopping.best_epoch > self.progress.completed_epochs:
            raise ValueError("best epoch cannot exceed completed checkpoint progress")
        if self.checkpoint_blob != checkpoint_component_aggregate_blob(self.components):
            raise ValueError("checkpoint blob must bind the exact canonical component inventory")
        return self

    def canonical_bytes(self) -> bytes:
        return canonical_bytes(
            cast(JsonValue, self.model_dump(mode="json")),
            max_bytes=MAX_TRAINING_CHECKPOINT_BUNDLE_BYTES,
        )

    @classmethod
    def from_json(cls, raw: bytes | str) -> TrainingCheckpointBundleV1:
        value = parse_json_strict(raw, max_bytes=MAX_TRAINING_CHECKPOINT_BUNDLE_BYTES)
        schema_version = value.get("schema_version") if isinstance(value, dict) else None
        if type(schema_version) is not int or schema_version != 1:
            raise UnsupportedTrainingCheckpointVersion(
                "training checkpoint bundle version is unsupported"
            )
        return cls.model_validate(value)


@dataclass(frozen=True, slots=True)
class TrainingCheckpointArtifact:
    payload: bytes
    identity: CanonicalRecordIdentity

    def __post_init__(self) -> None:
        if type(self.payload) is not bytes:
            raise ValueError("training checkpoint artifact payload must be immutable bytes")
        try:
            safe_identity = CanonicalRecordIdentity.model_validate(
                self.identity.model_dump(mode="python")
            )
        except (AttributeError, TypeError, ValueError) as error:
            raise ValueError("training checkpoint artifact identity is invalid") from error
        object.__setattr__(self, "identity", safe_identity)
        if not self.payload or len(self.payload) > MAX_TRAINING_CHECKPOINT_BUNDLE_BYTES:
            raise ValueError("training checkpoint artifact has an invalid byte size")
        digest = hashlib.sha256(self.payload).hexdigest()
        if safe_identity.byte_size != len(self.payload) or not hmac.compare_digest(
            safe_identity.sha256,
            digest,
        ):
            raise ValueError("training checkpoint artifact identity does not match its bytes")


class ResumeEquivalenceObservationV1(_CheckpointSchemaV1):
    progress: TrainingProgressStateV1
    early_stopping: EarlyStoppingStateV1
    model_state: BlobIdentity
    ema_state: BlobIdentity | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
    )
    optimizer_state: BlobIdentity
    scheduler_state: BlobIdentity
    scaler_state: BlobIdentity | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
    )
    rng_state: CanonicalRecordIdentity
    data_order_state: CanonicalRecordIdentity
    sample_order: CanonicalRecordIdentity
    metric_trace: CanonicalRecordIdentity
    selected_checkpoint: BlobIdentity

    def canonical_bytes(self) -> bytes:
        return canonical_bytes(
            cast(JsonValue, self.model_dump(mode="json")),
            max_bytes=MAX_TRAINING_CHECKPOINT_BUNDLE_BYTES,
        )


class ResumeInterruptionEvidenceV1(_CheckpointSchemaV1):
    fixture_runner: CanonicalRecordIdentity
    restored_bundle: CanonicalRecordIdentity
    prior_trace: CanonicalRecordIdentity
    interruption_completed_epochs: PositiveCount
    target_completed_epochs: PositiveCount

    @model_validator(mode="after")
    def _validate_horizon(self) -> ResumeInterruptionEvidenceV1:
        if self.target_completed_epochs <= self.interruption_completed_epochs:
            raise ValueError("resume target must follow the interruption boundary")
        return self


class ResumeQualificationReportV1(_CheckpointSchemaV1):
    claim_boundary: Literal["deterministic-fixture-resume-equivalence-only"] = (
        "deterministic-fixture-resume-equivalence-only"
    )
    interruption_evidence: ResumeInterruptionEvidenceV1
    control: ResumeEquivalenceObservationV1
    interrupted_then_resumed: ResumeEquivalenceObservationV1
    outcome: ResumeQualificationOutcome
    mismatch_fields: tuple[str, ...] = Field(max_length=16)
    spot_training_authorized: Literal[False] = False
    candidate_performance_claim_authorized: Literal[False] = False

    @field_validator("mismatch_fields")
    @classmethod
    def _sort_mismatches(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        if len(set(values)) != len(values):
            raise ValueError("resume mismatch fields must be unique")
        return tuple(sorted(values))

    @model_validator(mode="after")
    def _validate_outcome(self) -> ResumeQualificationReportV1:
        if (
            self.control.progress.completed_epochs
            != self.interruption_evidence.target_completed_epochs
            or self.interrupted_then_resumed.progress.completed_epochs
            != self.interruption_evidence.target_completed_epochs
        ):
            raise ValueError("resume observations must reach the bound target horizon")
        expected_mismatches = _resume_observation_mismatches(
            self.control,
            self.interrupted_then_resumed,
        )
        expected_outcome = (
            ResumeQualificationOutcome.NOT_EQUIVALENT
            if expected_mismatches
            else ResumeQualificationOutcome.EQUIVALENT
        )
        if self.outcome is not expected_outcome or self.mismatch_fields != expected_mismatches:
            raise ValueError("resume qualification outcome and mismatches disagree")
        return self

    def canonical_bytes(self) -> bytes:
        return canonical_bytes(
            cast(JsonValue, self.model_dump(mode="json")),
            max_bytes=MAX_TRAINING_CHECKPOINT_BUNDLE_BYTES,
        )


def freeze_training_checkpoint_bundle(
    bundle: TrainingCheckpointBundleV1,
) -> TrainingCheckpointArtifact:
    """Freeze one complete checkpoint manifest into exact canonical bytes."""

    safe = TrainingCheckpointBundleV1.model_validate(bundle.model_dump(mode="python"))
    payload = safe.canonical_bytes()
    return TrainingCheckpointArtifact(
        payload=payload,
        identity=CanonicalRecordIdentity(
            sha256=hashlib.sha256(payload).hexdigest(),
            byte_size=len(payload),
        ),
    )


def checkpoint_component_aggregate_blob(
    components: tuple[CheckpointStateComponentV1, ...],
) -> BlobIdentity:
    """Return the canonical aggregate identity for a loadable component set."""

    safe_components = _canonical_checkpoint_components(
        tuple(
            CheckpointStateComponentV1.model_validate(item.model_dump(mode="python"))
            for item in components
        )
    )
    payload = canonical_bytes(
        cast(
            JsonValue,
            {
                "components": [item.model_dump(mode="json") for item in safe_components],
                "schema_version": 1,
            },
        ),
        max_bytes=MAX_TRAINING_CHECKPOINT_BUNDLE_BYTES,
    )
    return BlobIdentity(
        sha256=hashlib.sha256(payload).hexdigest(),
        byte_size=len(payload),
        media_type="application/vnd.warehouse-vpc.checkpoint-inventory+json",
    )


def load_training_checkpoint_bundle(
    artifact: TrainingCheckpointArtifact,
) -> TrainingCheckpointBundleV1:
    """Load only exact canonical checkpoint-bundle bytes."""

    try:
        safe_artifact = TrainingCheckpointArtifact(
            payload=artifact.payload,
            identity=artifact.identity,
        )
        bundle = TrainingCheckpointBundleV1.from_json(safe_artifact.payload)
    except (AttributeError, TypeError, ValueError) as error:
        raise TrainingCheckpointError("training checkpoint artifact is invalid") from error
    if bundle.canonical_bytes() != safe_artifact.payload:
        raise TrainingCheckpointError("training checkpoint artifact is not canonical")
    return bundle


def freeze_training_checkpoint_bundle_index(
    index: TrainingCheckpointBundleIndexV1,
) -> TrainingCheckpointArtifact:
    """Freeze the exact checkpoint-to-bundle mapping bound by a run manifest."""

    safe = TrainingCheckpointBundleIndexV1.model_validate(index.model_dump(mode="python"))
    payload = safe.canonical_bytes()
    return TrainingCheckpointArtifact(payload=payload, identity=_identity(payload))


def load_training_checkpoint_bundle_index(
    artifact: TrainingCheckpointArtifact,
) -> TrainingCheckpointBundleIndexV1:
    """Reload only canonical checkpoint-to-bundle mapping bytes."""

    try:
        safe_artifact = TrainingCheckpointArtifact(
            payload=artifact.payload,
            identity=artifact.identity,
        )
        index = TrainingCheckpointBundleIndexV1.from_json(safe_artifact.payload)
    except (AttributeError, TypeError, ValueError) as error:
        raise TrainingCheckpointError(
            "training checkpoint bundle-index artifact is invalid"
        ) from error
    if index.canonical_bytes() != safe_artifact.payload:
        raise TrainingCheckpointError("training checkpoint bundle-index artifact is not canonical")
    return index


def build_resume_qualification_report(
    *,
    interruption_evidence: ResumeInterruptionEvidenceV1,
    control: ResumeEquivalenceObservationV1,
    interrupted_then_resumed: ResumeEquivalenceObservationV1,
) -> ResumeQualificationReportV1:
    """Compare exact terminal fixture state without making a training claim."""

    safe_control = ResumeEquivalenceObservationV1.model_validate(control.model_dump(mode="python"))
    safe_resumed = ResumeEquivalenceObservationV1.model_validate(
        interrupted_then_resumed.model_dump(mode="python")
    )
    safe_evidence = ResumeInterruptionEvidenceV1.model_validate(
        interruption_evidence.model_dump(mode="python")
    )
    mismatches = _resume_observation_mismatches(safe_control, safe_resumed)
    return ResumeQualificationReportV1(
        interruption_evidence=safe_evidence,
        control=safe_control,
        interrupted_then_resumed=safe_resumed,
        outcome=(
            ResumeQualificationOutcome.NOT_EQUIVALENT
            if mismatches
            else ResumeQualificationOutcome.EQUIVALENT
        ),
        mismatch_fields=mismatches,
    )


def _resume_observation_mismatches(
    control: ResumeEquivalenceObservationV1,
    resumed: ResumeEquivalenceObservationV1,
) -> tuple[str, ...]:
    fields = (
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
    return tuple(
        sorted(field for field in fields if getattr(control, field) != getattr(resumed, field))
    )


def _identity(payload: bytes) -> CanonicalRecordIdentity:
    return CanonicalRecordIdentity(
        sha256=hashlib.sha256(payload).hexdigest(),
        byte_size=len(payload),
    )


__all__ = [
    "MAX_TRAINING_CHECKPOINT_BUNDLE_BYTES",
    "TRAINING_CHECKPOINT_SCHEMA_VERSION",
    "CheckpointAccelerator",
    "CheckpointBundleReferenceV1",
    "CheckpointComponentKind",
    "CheckpointSelectionMetricV1",
    "CheckpointStateComponentV1",
    "EarlyStoppingStateV1",
    "ResumeEquivalenceObservationV1",
    "ResumeInterruptionEvidenceV1",
    "ResumeQualificationOutcome",
    "ResumeQualificationReportV1",
    "TrainingCheckpointArtifact",
    "TrainingCheckpointBundleIndexV1",
    "TrainingCheckpointBundleV1",
    "TrainingCheckpointError",
    "TrainingProgressStateV1",
    "UnsupportedTrainingCheckpointVersion",
    "build_resume_qualification_report",
    "checkpoint_component_aggregate_blob",
    "freeze_training_checkpoint_bundle",
    "freeze_training_checkpoint_bundle_index",
    "load_training_checkpoint_bundle",
    "load_training_checkpoint_bundle_index",
]
