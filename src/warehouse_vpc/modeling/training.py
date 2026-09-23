"""Reproducible, framework-neutral training orchestration for Phase 4."""

from __future__ import annotations

import hashlib
import hmac
import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from itertools import pairwise
from typing import Annotated, Literal, Protocol, cast

from pydantic import (
    Field,
    Strict,
    StrictBool,
    StrictFloat,
    StrictInt,
    StringConstraints,
    field_validator,
    model_validator,
)

from warehouse_vpc.contracts.canonical import (
    ContractCanonicalizationError,
    JsonValue,
    canonical_bytes,
    parse_json_strict,
)
from warehouse_vpc.contracts.envelope import Sha256Digest
from warehouse_vpc.contracts.model import ContractModel
from warehouse_vpc.contracts.timestamps import UtcDateTime
from warehouse_vpc.modeling.contracts import CanonicalClass, WarehouseModelTask
from warehouse_vpc.modeling.manifests import (
    BlobIdentity,
    CanonicalRecordIdentity,
    DatasetManifestBody,
    DatasetPartition,
    ExecutionEnvironment,
    ManifestCollectionV1,
    ManifestDocumentV1,
    ManifestKind,
    ManifestReference,
    ModelArtifactManifestBody,
    ModelArtifactStage,
    OntologyConversionManifestBody,
    PipelineIdentity,
    ProducedArtifact,
    RepositoryState,
    RunOutcome,
    RunRecord,
    SeedSet,
    SplitManifestBody,
    TrainingCheckpointLineageV1,
    TrainingRunManifestBody,
)
from warehouse_vpc.modeling.training_checkpoint import (
    CheckpointAccelerator,
    CheckpointBundleReferenceV1,
    TrainingCheckpointArtifact,
    TrainingCheckpointBundleIndexV1,
    TrainingCheckpointBundleV1,
    freeze_training_checkpoint_bundle_index,
    load_training_checkpoint_bundle,
)

TRAINING_HARNESS_SCHEMA_VERSION = 1
MAX_TRAINING_PLAN_RUNS = 32
MAX_TRAINING_ATTEMPTS_PER_RUN = 12
MAX_TRAINING_PARAMETERS = 128
MAX_TRAINING_CHECKPOINTS = 255
MAX_TRAINING_ARTIFACT_BYTES = 8 * 1024 * 1024
MAX_TRAINING_LEDGER_BYTES = 32 * 1024 * 1024
MAX_TRAINING_LEDGER_ATTEMPTS = MAX_TRAINING_PLAN_RUNS * MAX_TRAINING_ATTEMPTS_PER_RUN
_P4_014_APPROVED_GATE_PACKET_SHA256 = (
    "5961711f49f468dacbc718cfec60dfe0f59d7355cfce0295899d5802e7eaa30d"
)
_P4_014_APPROVED_GATE_PACKET_BYTES = 18_698
_P4_014B_PARTIAL_LABEL_POLICY_SHA256 = (
    "0f6514cb9ac02829d9d0e74975f8c4ab23dffdcb22fcc7816aa1269a2c7af8d2"
)

# These are deliberately conservative upper bounds for the bounded manifest
# fields repeated in each ledger record. The attempt allowance covers maximal
# four-byte UTF-8 environment/lock metadata and one resume reference. Each
# checkpoint allowance covers both its measurement and duplicated P4-003 output
# plus JSON overhead; the measured schema maximum is below 4 KiB. Plan admission
# reserves twice those ceilings for every declared slot, including the final
# failure record, before any trainer can run.
_MAX_LEDGER_BASE_BYTES = 1_024
_MAX_LEDGER_ATTEMPT_BYTES = 64 * 1_024
_MAX_LEDGER_CHECKPOINT_BYTES = 8 * 1_024

type TrainingToken = Annotated[
    str,
    StringConstraints(
        strict=True,
        min_length=1,
        max_length=128,
        pattern=r"^[a-z][a-z0-9]*(?:[._-][a-z0-9]+)*$",
    ),
]
type ArtifactToken = Annotated[
    str,
    StringConstraints(
        strict=True,
        min_length=1,
        max_length=96,
        pattern=r"^[a-z][a-z0-9]*(?:[._-][a-z0-9]+)*$",
    ),
]
type ParameterText = Annotated[
    str,
    StringConstraints(
        strict=True,
        min_length=1,
        max_length=128,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._:+-]*$",
    ),
]
type PositiveCount = Annotated[int, Strict(), Field(ge=1, le=(2**53) - 1)]
type NonNegativeCount = Annotated[int, Strict(), Field(ge=0, le=(2**53) - 1)]
type FiniteMetric = Annotated[float, Strict(), Field(allow_inf_nan=False)]
type BasisPointValue = Annotated[int, Strict(), Field(ge=0, le=10_000)]
type SignedBasisPointValue = Annotated[int, Strict(), Field(ge=-10_000, le=10_000)]
type ParameterValue = StrictBool | StrictInt | StrictFloat | ParameterText
type TrainerFailureToken = Annotated[
    str,
    StringConstraints(
        strict=True,
        min_length=9,
        max_length=128,
        pattern=r"^trainer-[a-z0-9]+(?:[._-][a-z0-9]+)*$",
    ),
]


class TrainingHarnessError(ValueError):
    """A training request cannot be executed or represented safely."""


class NetworkAccessDenied(PermissionError):
    """The network-denied trainer interface rejected an access attempt."""


class UnsupportedTrainingHarnessVersion(ValueError):
    """The caller cannot consume the supplied training artifact version."""


class TrainingPurpose(StrEnum):
    SYNTHETIC_SMOKE = "SYNTHETIC_SMOKE"
    ADMITTED_MODEL_SMOKE = "ADMITTED_MODEL_SMOKE"
    CANDIDATE_TRAINING = "CANDIDATE_TRAINING"


class NetworkIsolationMode(StrEnum):
    IN_PROCESS_TEST_GUARD = "IN_PROCESS_TEST_GUARD"
    OPERATING_SYSTEM_DENY_ALL = "OPERATING_SYSTEM_DENY_ALL"


class CheckpointMetricDirection(StrEnum):
    MAXIMIZE = "MAXIMIZE"
    MINIMIZE = "MINIMIZE"


class CheckpointTieBreaker(StrEnum):
    EARLIEST_STEP = "EARLIEST_STEP"
    LATEST_STEP = "LATEST_STEP"


class DevelopmentGateMetric(StrEnum):
    PRECISION = "precision"
    RECALL = "recall"
    CALIBRATION_ECE = "calibration-ece"


class DevelopmentCalibrationBinV1(ContractModel):
    bin_index: Annotated[int, Strict(), Field(ge=0, le=9)]
    sample_count: PositiveCount
    confidence_sum_basis_points: NonNegativeCount
    correct_count: NonNegativeCount

    @model_validator(mode="after")
    def _validate_bin(self) -> DevelopmentCalibrationBinV1:
        if self.correct_count > self.sample_count:
            raise ValueError("calibration correct count exceeds its samples")
        if self.confidence_sum_basis_points > self.sample_count * 10_000:
            raise ValueError("calibration confidence sum exceeds its samples")
        lower_sum = self.sample_count * self.bin_index * 1_000
        upper_sum = self.sample_count * min(10_000, (self.bin_index + 1) * 1_000)
        if self.confidence_sum_basis_points < lower_sum or (
            self.bin_index < 9 and self.confidence_sum_basis_points >= upper_sum
        ):
            raise ValueError("calibration confidence sum is outside its declared bin")
        return self


class DevelopmentTaskGateThresholdV1(ContractModel):
    task_id: WarehouseModelTask
    classes: tuple[CanonicalClass, ...] = Field(min_length=1, max_length=8)
    minimum_precision_basis_points: BasisPointValue
    minimum_recall_basis_points: BasisPointValue
    maximum_calibration_ece_basis_points: BasisPointValue


def development_task_gate_thresholds() -> tuple[DevelopmentTaskGateThresholdV1, ...]:
    """Return the immutable primary thresholds from the approved P4-014 packet."""

    return (
        DevelopmentTaskGateThresholdV1(
            task_id=WarehouseModelTask.PEOPLE,
            classes=(CanonicalClass.PERSON,),
            minimum_precision_basis_points=9_000,
            minimum_recall_basis_points=9_000,
            maximum_calibration_ece_basis_points=1_000,
        ),
        DevelopmentTaskGateThresholdV1(
            task_id=WarehouseModelTask.POWERED_VEHICLES,
            classes=(
                CanonicalClass.FORKLIFT,
                CanonicalClass.MOBILE_INDUSTRIAL_ROBOT,
            ),
            minimum_precision_basis_points=9_000,
            minimum_recall_basis_points=9_000,
            maximum_calibration_ece_basis_points=1_000,
        ),
        DevelopmentTaskGateThresholdV1(
            task_id=WarehouseModelTask.PALLETS_AND_LOAD_UNITS,
            classes=(
                CanonicalClass.PALLET,
                CanonicalClass.SMALL_LOAD_CARRIER,
            ),
            minimum_precision_basis_points=8_500,
            minimum_recall_basis_points=9_000,
            maximum_calibration_ece_basis_points=1_000,
        ),
        DevelopmentTaskGateThresholdV1(
            task_id=WarehouseModelTask.VISIBLE_PPE,
            classes=(
                CanonicalClass.EYE_PROTECTION,
                CanonicalClass.HARD_HAT,
                CanonicalClass.HIGH_VISIBILITY_GARMENT,
                CanonicalClass.PROTECTIVE_GLOVES,
                CanonicalClass.SAFETY_FOOTWEAR,
            ),
            minimum_precision_basis_points=9_000,
            minimum_recall_basis_points=8_500,
            maximum_calibration_ece_basis_points=1_000,
        ),
        DevelopmentTaskGateThresholdV1(
            task_id=WarehouseModelTask.CLASS_BOUNDED_OBSTRUCTIONS,
            classes=(CanonicalClass.CART, CanonicalClass.LADDER),
            minimum_precision_basis_points=8_000,
            minimum_recall_basis_points=9_000,
            maximum_calibration_ece_basis_points=1_000,
        ),
    )


class RetryMode(StrEnum):
    INITIAL = "INITIAL"
    RESTART = "RESTART"
    RESUME = "RESUME"


class TrainingPlanOutcome(StrEnum):
    INCOMPLETE = "INCOMPLETE"
    COMPLETE_SUCCEEDED = "COMPLETE_SUCCEEDED"
    COMPLETE_WITH_FAILURE = "COMPLETE_WITH_FAILURE"


class ResourceObservationStatus(StrEnum):
    COMPLETE = "COMPLETE"
    PARTIAL = "PARTIAL"
    UNAVAILABLE = "UNAVAILABLE"


class HarnessFailureCode(StrEnum):
    ARTIFACT_CAPACITY_EXCEEDED = "artifact-capacity-exceeded"
    CHECKPOINT_POLICY_MISMATCH = "checkpoint-policy-mismatch"
    CONFIGURATION_IDENTITY_MISMATCH = "configuration-identity-mismatch"
    EXECUTION_IDENTITY_MISMATCH = "execution-identity-mismatch"
    EXECUTION_TIME_MISMATCH = "execution-time-mismatch"
    INPUT_IDENTITY_MISMATCH = "input-identity-mismatch"
    INVALID_TRAINER_BOUNDARY = "invalid-trainer-boundary"
    INVALID_TRAINER_RECEIPT = "invalid-trainer-receipt"
    NETWORK_ACCESS_DENIED = "network-access-denied"
    REQUEST_IDENTITY_MISMATCH = "request-identity-mismatch"
    RESOURCE_BOUND_EXCEEDED = "resource-bound-exceeded"
    TRAINER_BOUNDARY_MISMATCH = "trainer-boundary-mismatch"
    TRAINER_EXCEPTION = "trainer-exception"
    UNAPPROVED_TRAINER_FAILURE_CODE = "unapproved-trainer-failure-code"
    UNPLANNED_PARAMETERS = "unplanned-parameters"


_HARNESS_FAILURE_CODES = frozenset(item.value for item in HarnessFailureCode)


class _TrainingSchemaV1(ContractModel):
    schema_version: Literal[1] = 1

    @field_validator("schema_version", mode="before")
    @classmethod
    def _validate_exact_schema_version(cls, value: object) -> object:
        if type(value) is not int or value != TRAINING_HARNESS_SCHEMA_VERSION:
            raise ValueError("training artifact schema version must be the integer 1")
        return value


class TrainingParameterV1(ContractModel):
    name: TrainingToken
    value: ParameterValue


class TrainingRunBoundsV1(ContractModel):
    max_epochs: Annotated[int, Strict(), Field(ge=1, le=10_000)]
    max_wall_time_seconds: Annotated[int, Strict(), Field(ge=1, le=31_536_000)]
    max_training_samples: PositiveCount
    max_validation_samples: PositiveCount
    max_checkpoints: Annotated[int, Strict(), Field(ge=1, le=MAX_TRAINING_CHECKPOINTS)]


class CheckpointSelectionRuleV1(ContractModel):
    metric_id: TrainingToken
    direction: CheckpointMetricDirection
    partition: Literal[DatasetPartition.VALIDATION] = DatasetPartition.VALIDATION
    tie_breaker: CheckpointTieBreaker


class DevelopmentGateObservationV1(ContractModel):
    task_id: WarehouseModelTask
    class_id: CanonicalClass
    metric_id: DevelopmentGateMetric
    eligible_count: PositiveCount
    true_positive_count: NonNegativeCount | None = None
    calibration_bins: tuple[DevelopmentCalibrationBinV1, ...] = Field(
        default=(),
        max_length=10,
    )

    @field_validator("calibration_bins")
    @classmethod
    def _sort_calibration_bins(
        cls,
        values: tuple[DevelopmentCalibrationBinV1, ...],
    ) -> tuple[DevelopmentCalibrationBinV1, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.bin_index))
        if len({item.bin_index for item in ordered}) != len(ordered):
            raise ValueError("calibration bin indices must be unique")
        return ordered

    @model_validator(mode="after")
    def _validate_evidence_shape(self) -> DevelopmentGateObservationV1:
        if self.metric_id is DevelopmentGateMetric.CALIBRATION_ECE:
            if self.true_positive_count is not None or not self.calibration_bins:
                raise ValueError("calibration evidence requires bins and no true-positive count")
            if sum(item.sample_count for item in self.calibration_bins) != self.eligible_count:
                raise ValueError("calibration bins do not cover the eligible population")
        elif (
            self.true_positive_count is None
            or self.true_positive_count > self.eligible_count
            or self.calibration_bins
        ):
            raise ValueError(
                "precision and recall require bounded true-positive counts without bins"
            )
        return self

    @property
    def observed_basis_points(self) -> int:
        if self.metric_id is DevelopmentGateMetric.CALIBRATION_ECE:
            numerator = sum(
                abs(item.confidence_sum_basis_points - item.correct_count * 10_000)
                for item in self.calibration_bins
            )
        else:
            assert self.true_positive_count is not None
            numerator = self.true_positive_count * 10_000
        return min(
            10_000,
            (numerator + self.eligible_count // 2) // self.eligible_count,
        )


class DevelopmentGateMarginCellV1(ContractModel):
    task_id: WarehouseModelTask
    class_id: CanonicalClass
    metric_id: DevelopmentGateMetric
    direction: CheckpointMetricDirection
    threshold_basis_points: BasisPointValue
    observed_basis_points: BasisPointValue
    eligible_count: PositiveCount
    margin_basis_points: SignedBasisPointValue

    @model_validator(mode="after")
    def _validate_margin(self) -> DevelopmentGateMarginCellV1:
        expected_direction = (
            CheckpointMetricDirection.MINIMIZE
            if self.metric_id is DevelopmentGateMetric.CALIBRATION_ECE
            else CheckpointMetricDirection.MAXIMIZE
        )
        if self.direction is not expected_direction:
            raise ValueError("development gate metric direction is invalid")
        expected_margin = (
            self.threshold_basis_points - self.observed_basis_points
            if self.direction is CheckpointMetricDirection.MINIMIZE
            else self.observed_basis_points - self.threshold_basis_points
        )
        if self.margin_basis_points != expected_margin:
            raise ValueError("development gate margin is not derived from its values")
        return self


class DevelopmentValidationGateMarginV1(_TrainingSchemaV1):
    claim_boundary: Literal["development-checkpoint-selection-only"] = (
        "development-checkpoint-selection-only"
    )
    metric_id: Literal["validation.minimum-gate-margin"] = "validation.minimum-gate-margin"
    gate_packet: CanonicalRecordIdentity
    partial_label_policy_sha256: Sha256Digest
    validation_membership: CanonicalRecordIdentity
    checkpoint: BlobIdentity
    checkpoint_step: PositiveCount
    predictions: CanonicalRecordIdentity
    operating_iou_threshold_basis_points: Literal[5_000] = 5_000
    development_confidence_threshold_basis_points: Literal[5_000] = 5_000
    calibration_bin_count: Literal[10] = 10
    observations: tuple[DevelopmentGateObservationV1, ...] = Field(
        min_length=36,
        max_length=36,
    )
    cells: tuple[DevelopmentGateMarginCellV1, ...] = Field(
        min_length=36,
        max_length=36,
    )
    minimum_gate_margin_basis_points: SignedBasisPointValue
    development_only: Literal[True] = True
    validation_metrics_qualified: Literal[False] = False
    confidence_bounds_applied: Literal[False] = False
    release_gate_coverage_complete: Literal[False] = False
    performance_claim_authorized: Literal[False] = False

    @field_validator(
        "operating_iou_threshold_basis_points",
        "development_confidence_threshold_basis_points",
        "calibration_bin_count",
        "checkpoint_step",
        "minimum_gate_margin_basis_points",
        mode="before",
    )
    @classmethod
    def _require_exact_integers(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("development gate-margin integers must be exact")
        return value

    @field_validator("cells")
    @classmethod
    def _sort_cells(
        cls,
        values: tuple[DevelopmentGateMarginCellV1, ...],
    ) -> tuple[DevelopmentGateMarginCellV1, ...]:
        ordered = tuple(
            sorted(
                values,
                key=lambda item: (
                    item.task_id.value,
                    item.class_id.value,
                    item.metric_id.value,
                ),
            )
        )
        keys = {(item.task_id, item.class_id, item.metric_id) for item in ordered}
        if len(keys) != len(ordered):
            raise ValueError("development gate-margin cells must be unique")
        return ordered

    @field_validator("observations")
    @classmethod
    def _sort_observations(
        cls,
        values: tuple[DevelopmentGateObservationV1, ...],
    ) -> tuple[DevelopmentGateObservationV1, ...]:
        ordered = tuple(
            sorted(
                values,
                key=lambda item: (
                    item.task_id.value,
                    item.class_id.value,
                    item.metric_id.value,
                ),
            )
        )
        keys = {(item.task_id, item.class_id, item.metric_id) for item in ordered}
        if len(keys) != len(ordered):
            raise ValueError("development gate observations must be unique")
        return ordered

    @model_validator(mode="after")
    def _validate_boundary(self) -> DevelopmentValidationGateMarginV1:
        if (
            self.gate_packet.sha256 != _P4_014_APPROVED_GATE_PACKET_SHA256
            or self.gate_packet.byte_size != _P4_014_APPROVED_GATE_PACKET_BYTES
        ):
            raise ValueError("development margin does not bind the approved gate packet")
        if not hmac.compare_digest(
            self.partial_label_policy_sha256,
            _P4_014B_PARTIAL_LABEL_POLICY_SHA256,
        ):
            raise ValueError("development margin partial-label policy is stale")
        expected: dict[
            tuple[WarehouseModelTask, CanonicalClass, DevelopmentGateMetric],
            tuple[CheckpointMetricDirection, int],
        ] = {}
        for profile in development_task_gate_thresholds():
            for class_id in profile.classes:
                expected[(profile.task_id, class_id, DevelopmentGateMetric.PRECISION)] = (
                    CheckpointMetricDirection.MAXIMIZE,
                    profile.minimum_precision_basis_points,
                )
                expected[(profile.task_id, class_id, DevelopmentGateMetric.RECALL)] = (
                    CheckpointMetricDirection.MAXIMIZE,
                    profile.minimum_recall_basis_points,
                )
                expected[(profile.task_id, class_id, DevelopmentGateMetric.CALIBRATION_ECE)] = (
                    CheckpointMetricDirection.MINIMIZE,
                    profile.maximum_calibration_ece_basis_points,
                )
        actual = {
            (item.task_id, item.class_id, item.metric_id): (
                item.direction,
                item.threshold_basis_points,
            )
            for item in self.cells
        }
        if actual != expected:
            raise ValueError("development margin cells do not match the frozen primary gates")
        observations = {
            (item.task_id, item.class_id, item.metric_id): item for item in self.observations
        }
        if set(observations) != set(expected):
            raise ValueError(
                "development margin observations do not cover the frozen primary gates"
            )
        if any(
            cell.eligible_count != observations[key].eligible_count
            or cell.observed_basis_points != observations[key].observed_basis_points
            for cell in self.cells
            for key in ((cell.task_id, cell.class_id, cell.metric_id),)
        ):
            raise ValueError(
                "development margin cells do not derive from their detailed observations"
            )
        if self.minimum_gate_margin_basis_points != min(
            item.margin_basis_points for item in self.cells
        ):
            raise ValueError("development minimum gate margin is inconsistent")
        return self

    @property
    def checkpoint_metric_value(self) -> float:
        return self.minimum_gate_margin_basis_points / 10_000.0

    def canonical_bytes(self) -> bytes:
        return canonical_bytes(
            cast(JsonValue, self.model_dump(mode="json")),
            max_bytes=MAX_TRAINING_ARTIFACT_BYTES,
        )

    @classmethod
    def from_json(cls, raw: bytes | str) -> DevelopmentValidationGateMarginV1:
        value = parse_json_strict(raw, max_bytes=MAX_TRAINING_ARTIFACT_BYTES)
        schema_version = value.get("schema_version") if isinstance(value, dict) else None
        if type(schema_version) is not int or schema_version != TRAINING_HARNESS_SCHEMA_VERSION:
            raise UnsupportedTrainingHarnessVersion(
                "development gate-margin schema version is unsupported"
            )
        return cls.model_validate(value)


class PlannedTrainingRunV1(ContractModel):
    run_id: TrainingToken
    seeds: SeedSet


class TrainerBoundaryV1(ContractModel):
    trainer_id: TrainingToken
    trainer_version: ParameterText
    network_isolation: NetworkIsolationMode
    automatic_downloads: Literal[False] = False
    telemetry: Literal[False] = False


class CheckpointContinuationPolicyV1(ContractModel):
    """Frozen execution facts required to produce resumable checkpoints."""

    container_image: CanonicalRecordIdentity
    accelerator: CheckpointAccelerator
    accelerator_device_count: Annotated[int, Strict(), Field(ge=0, le=16)]
    ema_enabled: StrictBool
    gradient_scaler_enabled: StrictBool
    early_stopping_metric_id: TrainingToken
    early_stopping_direction: CheckpointMetricDirection
    early_stopping_patience_epochs: PositiveCount
    checkpoint_boundary: Literal["EPOCH"] = "EPOCH"

    @model_validator(mode="after")
    def _validate_accelerator_shape(self) -> CheckpointContinuationPolicyV1:
        if self.accelerator is CheckpointAccelerator.CPU:
            if self.accelerator_device_count != 0:
                raise ValueError("CPU continuation cannot declare accelerator devices")
        elif self.accelerator is CheckpointAccelerator.MPS:
            if self.accelerator_device_count != 1:
                raise ValueError("MPS continuation requires exactly one accelerator device")
        elif self.accelerator_device_count < 1:
            raise ValueError("CUDA continuation requires at least one accelerator device")
        return self


class TrainingPlanV1(_TrainingSchemaV1):
    plan_id: TrainingToken
    plan_version: PositiveCount
    purpose: TrainingPurpose
    authorization_reference: TrainingToken
    repository: RepositoryState
    environment: ExecutionEnvironment
    trainer: TrainerBoundaryV1
    base_artifact: ManifestReference
    datasets: tuple[ManifestReference, ...] = Field(min_length=1, max_length=32)
    splits: tuple[ManifestReference, ...] = Field(min_length=1, max_length=32)
    conversions: tuple[ManifestReference, ...] = Field(min_length=1, max_length=32)
    consumed_partitions: tuple[
        Literal[DatasetPartition.TRAIN, DatasetPartition.VALIDATION], ...
    ] = Field(min_length=1, max_length=2)
    pipeline: PipelineIdentity
    augmentation_policy: CanonicalRecordIdentity
    partial_label_policy_sha256: Sha256Digest | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
    )
    training_membership: CanonicalRecordIdentity | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
    )
    validation_membership: CanonicalRecordIdentity | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
    )
    checkpoint_continuation: CheckpointContinuationPolicyV1 | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
    )
    parameters: tuple[TrainingParameterV1, ...] = Field(max_length=MAX_TRAINING_PARAMETERS)
    bounds: TrainingRunBoundsV1
    checkpoint_selection: CheckpointSelectionRuleV1
    runs: tuple[PlannedTrainingRunV1, ...] = Field(min_length=1, max_length=MAX_TRAINING_PLAN_RUNS)
    maximum_attempts_per_run: Annotated[
        int,
        Strict(),
        Field(ge=1, le=MAX_TRAINING_ATTEMPTS_PER_RUN),
    ]
    trainer_failure_codes: tuple[TrainerFailureToken, ...] = Field(max_length=32)
    resumable_failure_codes: tuple[TrainerFailureToken, ...] = Field(max_length=32)

    @field_validator("base_artifact")
    @classmethod
    def _validate_base_artifact(cls, value: ManifestReference) -> ManifestReference:
        if value.manifest_kind is not ManifestKind.MODEL_ARTIFACT:
            raise ValueError("training plan base must reference a model artifact manifest")
        return value

    @field_validator("datasets")
    @classmethod
    def _sort_datasets(cls, values: tuple[ManifestReference, ...]) -> tuple[ManifestReference, ...]:
        return _canonical_manifest_references(values, ManifestKind.DATASET, "datasets")

    @field_validator("splits")
    @classmethod
    def _sort_splits(cls, values: tuple[ManifestReference, ...]) -> tuple[ManifestReference, ...]:
        return _canonical_manifest_references(values, ManifestKind.SPLIT, "splits")

    @field_validator("conversions")
    @classmethod
    def _sort_conversions(
        cls, values: tuple[ManifestReference, ...]
    ) -> tuple[ManifestReference, ...]:
        return _canonical_manifest_references(
            values, ManifestKind.ONTOLOGY_CONVERSION, "conversions"
        )

    @field_validator("consumed_partitions")
    @classmethod
    def _sort_partitions(
        cls,
        values: tuple[Literal[DatasetPartition.TRAIN, DatasetPartition.VALIDATION], ...],
    ) -> tuple[Literal[DatasetPartition.TRAIN, DatasetPartition.VALIDATION], ...]:
        if len(set(values)) != len(values):
            raise ValueError("training plan partitions must not contain duplicates")
        if set(values) != {DatasetPartition.TRAIN, DatasetPartition.VALIDATION}:
            raise ValueError("training plan must consume TRAIN and VALIDATION")
        return tuple(sorted(values, key=lambda item: item.value))

    @field_validator("parameters")
    @classmethod
    def _sort_parameters(
        cls, values: tuple[TrainingParameterV1, ...]
    ) -> tuple[TrainingParameterV1, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.name))
        if len({item.name for item in ordered}) != len(ordered):
            raise ValueError("training parameters must not contain duplicate names")
        return ordered

    @field_validator("runs")
    @classmethod
    def _sort_runs(
        cls, values: tuple[PlannedTrainingRunV1, ...]
    ) -> tuple[PlannedTrainingRunV1, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.run_id))
        if len({item.run_id for item in ordered}) != len(ordered):
            raise ValueError("planned training run identities must be unique")
        return ordered

    @field_validator("trainer_failure_codes", "resumable_failure_codes")
    @classmethod
    def _sort_failure_codes(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        if len(set(values)) != len(values):
            raise ValueError("resumable failure codes must not contain duplicates")
        return tuple(sorted(values))

    @model_validator(mode="after")
    def _validate_plan_boundary(self) -> TrainingPlanV1:
        if self.repository.dirty:
            raise ValueError("training plan repository state must be clean and immutable")
        if len(self.datasets) != len(self.splits) or len(self.datasets) != len(self.conversions):
            raise ValueError("every planned dataset requires exactly one split and conversion")
        if self.purpose is TrainingPurpose.SYNTHETIC_SMOKE:
            if self.trainer.network_isolation is not NetworkIsolationMode.IN_PROCESS_TEST_GUARD:
                raise ValueError("synthetic smoke requires the in-process test network guard")
            if (
                self.bounds.max_epochs > 2
                or self.bounds.max_training_samples > 64
                or self.bounds.max_validation_samples > 64
                or self.bounds.max_wall_time_seconds > 600
            ):
                raise ValueError("synthetic smoke exceeds its bounded fixture limits")
        elif self.trainer.network_isolation is not NetworkIsolationMode.OPERATING_SYSTEM_DENY_ALL:
            raise ValueError("real trainer plans require operating-system network denial")
        if self.purpose is TrainingPurpose.ADMITTED_MODEL_SMOKE and (
            self.environment.platform_os != "darwin"
            or self.environment.platform_architecture != "arm64"
            or self.environment.accelerator != "mps"
            or self.bounds.max_epochs > 1
            or self.bounds.max_training_samples > 64
            or self.bounds.max_validation_samples > 64
            or self.bounds.max_wall_time_seconds > 600
        ):
            raise ValueError("admitted-model smoke must use the bounded Mac/MPS profile")
        if self.purpose is TrainingPurpose.CANDIDATE_TRAINING:
            seed_identities = {
                canonical_bytes(cast(JsonValue, item.seeds.model_dump(mode="json")))
                for item in self.runs
            }
            if len(self.runs) < 3 or len(seed_identities) != len(self.runs):
                raise ValueError("candidate training requires at least three distinct seed sets")
        if not set(self.resumable_failure_codes).issubset(self.trainer_failure_codes):
            raise ValueError("resumable failure codes must be approved trainer failure codes")
        if self.checkpoint_continuation is not None and (
            self.checkpoint_continuation.accelerator.value.lower()
            != self.environment.accelerator.lower()
        ):
            raise ValueError(
                "checkpoint continuation accelerator must match the execution environment"
            )
        if self.checkpoint_continuation is not None and (
            self.training_membership is None or self.validation_membership is None
        ):
            raise ValueError(
                "checkpoint continuation requires exact training and validation membership"
            )
        uses_development_gate_margin = (
            self.checkpoint_selection.metric_id == "validation.minimum-gate-margin"
        )
        if uses_development_gate_margin:
            if (
                self.checkpoint_selection.direction is not CheckpointMetricDirection.MAXIMIZE
                or self.checkpoint_selection.tie_breaker is not CheckpointTieBreaker.EARLIEST_STEP
            ):
                raise ValueError("development gate margin requires MAXIMIZE and EARLIEST_STEP")
            if (
                self.training_membership is None
                or self.validation_membership is None
                or self.partial_label_policy_sha256 is None
                or not hmac.compare_digest(
                    self.partial_label_policy_sha256,
                    _P4_014B_PARTIAL_LABEL_POLICY_SHA256,
                )
            ):
                raise ValueError(
                    "development gate margin requires exact membership and policy bindings"
                )
        elif self.partial_label_policy_sha256 is not None or (
            self.checkpoint_continuation is None
            and (self.training_membership is not None or self.validation_membership is not None)
        ):
            raise ValueError("development metric bindings require the development gate-margin rule")
        _validate_plan_manifest_capacity(self)
        if _maximum_training_ledger_bytes(self) > MAX_TRAINING_LEDGER_BYTES:
            raise ValueError("training plan can exceed the immutable ledger size limit")
        return self

    def canonical_bytes(self) -> bytes:
        return canonical_bytes(
            cast(JsonValue, self.model_dump(mode="json")),
            max_bytes=MAX_TRAINING_ARTIFACT_BYTES,
        )

    @classmethod
    def from_json(cls, raw: bytes | str) -> TrainingPlanV1:
        value = parse_json_strict(raw, max_bytes=MAX_TRAINING_ARTIFACT_BYTES)
        schema_version = value.get("schema_version") if isinstance(value, dict) else None
        if (
            isinstance(schema_version, bool)
            or not isinstance(schema_version, int)
            or schema_version != TRAINING_HARNESS_SCHEMA_VERSION
        ):
            raise UnsupportedTrainingHarnessVersion("training plan schema version is unsupported")
        return cls.model_validate(value)


class ResumeCheckpointV1(ContractModel):
    source_run_id: TrainingToken
    source_attempt: PositiveCount
    artifact_id: ArtifactToken
    checkpoint_step: NonNegativeCount
    blob: BlobIdentity
    artifact_format: TrainingToken
    bundle: CanonicalRecordIdentity | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
    )


class TrainingAttemptRequestV1(_TrainingSchemaV1):
    plan: CanonicalRecordIdentity
    run_id: TrainingToken
    attempt: PositiveCount
    seeds: SeedSet
    requested_at: UtcDateTime
    retry_mode: RetryMode
    resume_from: ResumeCheckpointV1 | None = None

    @model_validator(mode="after")
    def _validate_retry_shape(self) -> TrainingAttemptRequestV1:
        if self.attempt == 1:
            if self.retry_mode is not RetryMode.INITIAL or self.resume_from is not None:
                raise ValueError("the first attempt must be INITIAL without a checkpoint")
        elif self.retry_mode is RetryMode.INITIAL:
            raise ValueError("a later attempt cannot use INITIAL retry mode")
        if (self.retry_mode is RetryMode.RESUME) != (self.resume_from is not None):
            raise ValueError("RESUME mode requires exactly one resume checkpoint")
        return self

    def canonical_bytes(self) -> bytes:
        return canonical_bytes(
            cast(JsonValue, self.model_dump(mode="json")),
            max_bytes=MAX_TRAINING_ARTIFACT_BYTES,
        )


class CheckpointMeasurementV1(ContractModel):
    artifact_id: ArtifactToken
    checkpoint_step: PositiveCount
    blob: BlobIdentity
    artifact_format: TrainingToken
    partition: Literal[DatasetPartition.VALIDATION] = DatasetPartition.VALIDATION
    metric_id: TrainingToken
    metric_value: FiniteMetric
    metric_evidence: CanonicalRecordIdentity | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
    )
    resume_bundle: CanonicalRecordIdentity | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
    )

    @field_validator("metric_value")
    @classmethod
    def _reject_negative_zero(cls, value: float) -> float:
        if value == 0.0 and math.copysign(1.0, value) < 0.0:
            raise ValueError("checkpoint metric cannot use non-canonical negative zero")
        return value

    @model_validator(mode="after")
    def _require_metric_evidence(self) -> CheckpointMeasurementV1:
        requires_evidence = self.metric_id == "validation.minimum-gate-margin"
        if requires_evidence != (self.metric_evidence is not None):
            raise ValueError(
                "development gate-margin checkpoints require exactly one evidence identity"
            )
        return self

    @property
    def produced_artifact(self) -> ProducedArtifact:
        return ProducedArtifact(
            artifact_id=self.artifact_id,
            stage=ModelArtifactStage.CHECKPOINT,
            blob=self.blob,
            artifact_format=self.artifact_format,
            checkpoint_step=self.checkpoint_step,
        )


class TrainingResourceObservationV1(ContractModel):
    status: ResourceObservationStatus
    wall_time_milliseconds: NonNegativeCount
    peak_resident_bytes: NonNegativeCount
    peak_accelerator_bytes: NonNegativeCount | None = None
    epochs_completed: NonNegativeCount
    training_samples_processed: NonNegativeCount
    validation_samples_processed: NonNegativeCount
    checkpoints_produced: NonNegativeCount

    @model_validator(mode="after")
    def _validate_availability(self) -> TrainingResourceObservationV1:
        values = (
            self.wall_time_milliseconds,
            self.peak_resident_bytes,
            self.epochs_completed,
            self.training_samples_processed,
            self.validation_samples_processed,
            self.checkpoints_produced,
        )
        if self.status is ResourceObservationStatus.UNAVAILABLE and (
            any(values) or self.peak_accelerator_bytes is not None
        ):
            raise ValueError("unavailable resource observation cannot report measurements")
        return self


class TrainerReceiptV1(_TrainingSchemaV1):
    request: CanonicalRecordIdentity
    outcome: RunOutcome
    started_at: UtcDateTime
    completed_at: UtcDateTime
    repository: RepositoryState
    environment: ExecutionEnvironment
    configuration: CanonicalRecordIdentity
    observed_inputs: tuple[ManifestReference, ...] = Field(min_length=4, max_length=97)
    observed_parameters: tuple[TrainingParameterV1, ...] = Field(max_length=MAX_TRAINING_PARAMETERS)
    checkpoints: tuple[CheckpointMeasurementV1, ...] = Field(max_length=MAX_TRAINING_CHECKPOINTS)
    resources: TrainingResourceObservationV1
    failure_code: TrainerFailureToken | None = None
    network_attempt_count: NonNegativeCount = 0
    automatic_download_attempted: StrictBool = False

    @field_validator("observed_inputs")
    @classmethod
    def _sort_inputs(cls, values: tuple[ManifestReference, ...]) -> tuple[ManifestReference, ...]:
        return tuple(
            sorted(values, key=lambda item: (item.manifest_kind.value, item.manifest_digest))
        )

    @field_validator("observed_parameters")
    @classmethod
    def _sort_observed_parameters(
        cls, values: tuple[TrainingParameterV1, ...]
    ) -> tuple[TrainingParameterV1, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.name))
        if len({item.name for item in ordered}) != len(ordered):
            raise ValueError("observed parameters must not contain duplicate names")
        return ordered

    @field_validator("checkpoints")
    @classmethod
    def _sort_checkpoints(
        cls, values: tuple[CheckpointMeasurementV1, ...]
    ) -> tuple[CheckpointMeasurementV1, ...]:
        ordered = tuple(sorted(values, key=lambda item: (item.checkpoint_step, item.artifact_id)))
        if len({item.artifact_id for item in ordered}) != len(ordered):
            raise ValueError("trainer checkpoints must have unique artifact identities")
        if len({item.checkpoint_step for item in ordered}) != len(ordered):
            raise ValueError("trainer checkpoints must have unique steps")
        return ordered

    @model_validator(mode="after")
    def _validate_receipt(self) -> TrainerReceiptV1:
        if self.completed_at < self.started_at:
            raise ValueError("trainer receipt completion cannot precede its start")
        if (self.outcome is RunOutcome.SUCCEEDED) == (self.failure_code is not None):
            raise ValueError("only failed or aborted trainer receipts require a failure code")
        if self.outcome is RunOutcome.SUCCEEDED and not self.checkpoints:
            raise ValueError("successful training must produce a validation-scored checkpoint")
        if self.outcome is RunOutcome.SUCCEEDED and (
            self.resources.status is not ResourceObservationStatus.COMPLETE
            or self.resources.wall_time_milliseconds == 0
            or self.resources.epochs_completed == 0
            or self.resources.training_samples_processed == 0
            or self.resources.validation_samples_processed == 0
        ):
            raise ValueError("successful training must record completed bounded work")
        if self.resources.checkpoints_produced != len(self.checkpoints):
            raise ValueError("resource checkpoint count disagrees with retained checkpoints")
        return self

    def canonical_bytes(self) -> bytes:
        return canonical_bytes(
            cast(JsonValue, self.model_dump(mode="json")),
            max_bytes=MAX_TRAINING_ARTIFACT_BYTES,
        )

    @classmethod
    def from_json(cls, raw: bytes | str) -> TrainerReceiptV1:
        value = parse_json_strict(raw, max_bytes=MAX_TRAINING_ARTIFACT_BYTES)
        schema_version = value.get("schema_version") if isinstance(value, dict) else None
        if type(schema_version) is not int or schema_version != TRAINING_HARNESS_SCHEMA_VERSION:
            raise UnsupportedTrainingHarnessVersion("trainer receipt schema version is unsupported")
        return cls.model_validate(value)


class TrainingAttemptRecordV1(_TrainingSchemaV1):
    plan: CanonicalRecordIdentity
    request: TrainingAttemptRequestV1
    request_identity: CanonicalRecordIdentity
    run: RunRecord
    resources: TrainingResourceObservationV1
    checkpoints: tuple[CheckpointMeasurementV1, ...] = Field(max_length=MAX_TRAINING_CHECKPOINTS)
    outputs: tuple[ProducedArtifact, ...] = Field(max_length=MAX_TRAINING_CHECKPOINTS + 1)
    selected_checkpoint_id: ArtifactToken | None = None
    selected_artifact_id: ArtifactToken | None = None
    selected_checkpoint_source_attempt: PositiveCount | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
    )

    @field_validator("checkpoints")
    @classmethod
    def _sort_record_checkpoints(
        cls, values: tuple[CheckpointMeasurementV1, ...]
    ) -> tuple[CheckpointMeasurementV1, ...]:
        ordered = tuple(sorted(values, key=lambda item: (item.checkpoint_step, item.artifact_id)))
        if len({item.artifact_id for item in ordered}) != len(ordered):
            raise ValueError("attempt checkpoints must have unique artifact identities")
        if len({item.checkpoint_step for item in ordered}) != len(ordered):
            raise ValueError("attempt checkpoints must have unique steps")
        return ordered

    @field_validator("outputs")
    @classmethod
    def _sort_outputs(cls, values: tuple[ProducedArtifact, ...]) -> tuple[ProducedArtifact, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.artifact_id))
        if len({item.artifact_id for item in ordered}) != len(ordered):
            raise ValueError("training attempt outputs must have unique artifact identities")
        return ordered

    @model_validator(mode="after")
    def _validate_record(self) -> TrainingAttemptRecordV1:
        if self.plan != self.request.plan:
            raise ValueError("attempt request and record plan identities disagree")
        if self.request_identity.sha256 != hashlib.sha256(
            self.request.canonical_bytes()
        ).hexdigest() or self.request_identity.byte_size != len(self.request.canonical_bytes()):
            raise ValueError("attempt request identity does not match its canonical bytes")
        if self.run.run_id != self.request.run_id or self.run.attempt != self.request.attempt:
            raise ValueError("run record does not match the attempt request identity")
        if self.run.started_at < self.request.requested_at:
            raise ValueError("training cannot start before its immutable request")
        if self.run.configuration != self.request_identity:
            raise ValueError("run configuration must bind the exact attempt request")
        checkpoint_outputs = {
            item.artifact_id: item
            for item in self.outputs
            if item.stage is ModelArtifactStage.CHECKPOINT
        }
        if set(checkpoint_outputs) != {item.artifact_id for item in self.checkpoints}:
            raise ValueError("retained checkpoint measurements and outputs disagree")
        for checkpoint in self.checkpoints:
            if checkpoint_outputs[checkpoint.artifact_id] != checkpoint.produced_artifact:
                raise ValueError("checkpoint measurement does not match its output bytes")
        trained_outputs = tuple(
            item for item in self.outputs if item.stage is ModelArtifactStage.TRAINED
        )
        if any(
            item.stage not in {ModelArtifactStage.CHECKPOINT, ModelArtifactStage.TRAINED}
            for item in self.outputs
        ):
            raise ValueError("training attempt contains an incompatible output stage")
        if self.resources.checkpoints_produced < len(self.checkpoints):
            raise ValueError("attempt retains more checkpoints than the trainer produced")
        if self.run.outcome is RunOutcome.SUCCEEDED:
            if (
                self.selected_checkpoint_id is None
                or self.selected_artifact_id is None
                or len(trained_outputs) != 1
                or trained_outputs[0].artifact_id != self.selected_artifact_id
            ):
                raise ValueError("successful attempt requires one selected checkpoint and artifact")
            if self.selected_checkpoint_source_attempt is None:
                if self.selected_checkpoint_id not in checkpoint_outputs:
                    raise ValueError("current-attempt selection must name a retained checkpoint")
                selected_checkpoint = checkpoint_outputs[self.selected_checkpoint_id]
                if (
                    trained_outputs[0].blob != selected_checkpoint.blob
                    or trained_outputs[0].artifact_format != selected_checkpoint.artifact_format
                ):
                    raise ValueError("selected trained artifact must preserve checkpoint bytes")
            elif self.selected_checkpoint_source_attempt >= self.run.attempt:
                raise ValueError("prior-attempt selection must name an earlier lineage checkpoint")
        elif (
            self.selected_checkpoint_id is not None
            or self.selected_artifact_id is not None
            or self.selected_checkpoint_source_attempt is not None
            or trained_outputs
        ):
            raise ValueError("unsuccessful attempt cannot select or produce a trained artifact")
        return self


class TrainingRunLedgerV1(_TrainingSchemaV1):
    plan: CanonicalRecordIdentity
    attempts: tuple[TrainingAttemptRecordV1, ...] = Field(max_length=MAX_TRAINING_LEDGER_ATTEMPTS)

    @field_validator("attempts")
    @classmethod
    def _sort_attempts(
        cls, values: tuple[TrainingAttemptRecordV1, ...]
    ) -> tuple[TrainingAttemptRecordV1, ...]:
        ordered = tuple(sorted(values, key=lambda item: (item.run.run_id, item.run.attempt)))
        keys = {(item.run.run_id, item.run.attempt) for item in ordered}
        if len(keys) != len(ordered):
            raise ValueError("training ledger attempt identities must be unique")
        return ordered

    @model_validator(mode="after")
    def _validate_ledger(self) -> TrainingRunLedgerV1:
        if any(item.plan != self.plan for item in self.attempts):
            raise ValueError("every ledger attempt must bind the same plan")
        by_run: dict[str, list[TrainingAttemptRecordV1]] = {}
        for record in self.attempts:
            by_run.setdefault(record.run.run_id, []).append(record)
        for records in by_run.values():
            if [item.run.attempt for item in records] != list(range(1, len(records) + 1)):
                raise ValueError("training ledger attempts must be contiguous from attempt one")
            for previous, current in pairwise(records):
                if previous.run.outcome is RunOutcome.SUCCEEDED:
                    raise ValueError("a successful planned run cannot have a later attempt")
                if current.request.requested_at < previous.run.completed_at:
                    raise ValueError(
                        "a retry cannot be requested before its prior attempt completes"
                    )
                if current.request.retry_mode is RetryMode.RESUME:
                    resume = current.request.resume_from
                    assert resume is not None
                    match = next(
                        (
                            item
                            for item in previous.checkpoints
                            if item.artifact_id == resume.artifact_id
                        ),
                        None,
                    )
                    if (
                        resume.source_run_id != previous.run.run_id
                        or resume.source_attempt != previous.run.attempt
                        or match is None
                        or match.checkpoint_step != resume.checkpoint_step
                        or match.blob != resume.blob
                        or match.artifact_format != resume.artifact_format
                        or match.resume_bundle != resume.bundle
                    ):
                        raise ValueError(
                            "resume request must bind a checkpoint from the prior attempt"
                        )
            for record in records:
                source_attempt = record.selected_checkpoint_source_attempt
                if source_attempt is None:
                    continue
                source = records[source_attempt - 1]
                selected = next(
                    (
                        item
                        for item in source.checkpoints
                        if item.artifact_id == record.selected_checkpoint_id
                    ),
                    None,
                )
                trained = next(
                    (
                        item
                        for item in record.outputs
                        if item.artifact_id == record.selected_artifact_id
                        and item.stage is ModelArtifactStage.TRAINED
                    ),
                    None,
                )
                if (
                    selected is None
                    or trained is None
                    or trained.blob != selected.blob
                    or trained.artifact_format != selected.artifact_format
                ):
                    raise ValueError(
                        "prior-attempt selection must preserve exact lineage checkpoint bytes"
                    )
        return self

    def canonical_bytes(self) -> bytes:
        return canonical_bytes(
            cast(JsonValue, self.model_dump(mode="json")),
            max_bytes=MAX_TRAINING_LEDGER_BYTES,
        )


class TrainingSafeSummaryV1(_TrainingSchemaV1):
    claim_boundary: Literal["bounded-training-observation-only"] = (
        "bounded-training-observation-only"
    )
    run_id: TrainingToken
    attempt: PositiveCount
    outcome: RunOutcome
    failure_code: TrainingToken | None = None
    resource_observation_status: ResourceObservationStatus
    epochs_completed: NonNegativeCount
    wall_time_milliseconds: NonNegativeCount
    checkpoints_retained: NonNegativeCount
    selected_artifact_sha256: Sha256Digest | None = None
    replayed: StrictBool

    @model_validator(mode="after")
    def _validate_summary(self) -> TrainingSafeSummaryV1:
        if (self.outcome is RunOutcome.SUCCEEDED) != (self.selected_artifact_sha256 is not None):
            raise ValueError("only a successful training summary names a selected artifact")
        if (self.outcome is RunOutcome.SUCCEEDED) == (self.failure_code is not None):
            raise ValueError("only unsuccessful training summaries require a failure code")
        if self.outcome is RunOutcome.SUCCEEDED and (
            self.epochs_completed == 0 or self.checkpoints_retained == 0
        ):
            raise ValueError("successful training summary must retain completed work")
        return self


class TrainingPlanRunSummaryV1(ContractModel):
    run_id: TrainingToken
    planned_seeds: SeedSet
    attempts_recorded: NonNegativeCount
    terminal_outcome: RunOutcome | None = None
    selected_artifact_id: TrainingToken | None = None

    @model_validator(mode="after")
    def _validate_selection(self) -> TrainingPlanRunSummaryV1:
        if (self.terminal_outcome is RunOutcome.SUCCEEDED) != (
            self.selected_artifact_id is not None
        ):
            raise ValueError("only a successful planned run names a selected artifact")
        if self.terminal_outcome is not None and self.attempts_recorded == 0:
            raise ValueError("a terminal planned run requires at least one retained attempt")
        return self


class TrainingPlanReportV1(_TrainingSchemaV1):
    claim_boundary: Literal["training-plan-completeness-only"] = "training-plan-completeness-only"
    plan: CanonicalRecordIdentity
    ledger: CanonicalRecordIdentity
    outcome: TrainingPlanOutcome
    planned_run_count: PositiveCount
    attempted_run_count: NonNegativeCount
    successful_run_count: NonNegativeCount
    failed_or_aborted_run_count: NonNegativeCount
    runs: tuple[TrainingPlanRunSummaryV1, ...] = Field(
        min_length=1, max_length=MAX_TRAINING_PLAN_RUNS
    )

    @field_validator("runs")
    @classmethod
    def _sort_runs(
        cls, values: tuple[TrainingPlanRunSummaryV1, ...]
    ) -> tuple[TrainingPlanRunSummaryV1, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.run_id))
        if len({item.run_id for item in ordered}) != len(ordered):
            raise ValueError("plan report run identities must be unique")
        return ordered

    @model_validator(mode="after")
    def _validate_counts(self) -> TrainingPlanReportV1:
        if self.planned_run_count != len(self.runs):
            raise ValueError("plan report run count disagrees with its summaries")
        if self.attempted_run_count != sum(item.attempts_recorded for item in self.runs):
            raise ValueError("plan report attempt count disagrees with its summaries")
        if self.successful_run_count != sum(
            item.terminal_outcome is RunOutcome.SUCCEEDED for item in self.runs
        ):
            raise ValueError("plan report success count disagrees with its summaries")
        if self.failed_or_aborted_run_count != sum(
            item.terminal_outcome in {RunOutcome.FAILED, RunOutcome.ABORTED} for item in self.runs
        ):
            raise ValueError("plan report failure count disagrees with its summaries")
        complete = all(item.terminal_outcome is not None for item in self.runs)
        expected_outcome = (
            TrainingPlanOutcome.INCOMPLETE
            if not complete
            else (
                TrainingPlanOutcome.COMPLETE_SUCCEEDED
                if self.successful_run_count == self.planned_run_count
                else TrainingPlanOutcome.COMPLETE_WITH_FAILURE
            )
        )
        if self.outcome is not expected_outcome:
            raise ValueError("plan report outcome disagrees with run completeness")
        return self

    def canonical_bytes(self) -> bytes:
        return canonical_bytes(
            cast(JsonValue, self.model_dump(mode="json")),
            max_bytes=MAX_TRAINING_ARTIFACT_BYTES,
        )


class MacMpsSmokeDefinitionV1(_TrainingSchemaV1):
    command_id: Literal["phase4-mac-mps-real-trainer-smoke"] = "phase4-mac-mps-real-trainer-smoke"
    required_gate: Literal["g4-input"] = "g4-input"
    required_platform_os: Literal["darwin"] = "darwin"
    required_platform_architecture: Literal["arm64"] = "arm64"
    required_accelerator: Literal["mps"] = "mps"
    required_network_isolation: Literal[NetworkIsolationMode.OPERATING_SYSTEM_DENY_ALL] = (
        NetworkIsolationMode.OPERATING_SYSTEM_DENY_ALL
    )
    requires_admitted_base_artifact: Literal[True] = True
    requires_admitted_dataset_slice: Literal[True] = True
    maximum_epochs: Literal[1] = 1
    maximum_training_samples: Literal[64] = 64
    maximum_validation_samples: Literal[64] = 64
    maximum_wall_time_seconds: Literal[600] = 600
    invocation_template: tuple[ParameterText, ...] = (
        "warehouse-vpc-phase4",
        "train-smoke",
        "plan-manifest",
        "manifest-collection",
    )
    safe_summary_fields: tuple[TrainingToken, ...] = (
        "run-id",
        "attempt",
        "outcome",
        "failure-code",
        "resource-observation-status",
        "epochs-completed",
        "wall-time-milliseconds",
        "checkpoints-retained",
        "selected-artifact-sha256",
    )


@dataclass(frozen=True, slots=True)
class TrainingArtifact:
    payload: bytes
    identity: CanonicalRecordIdentity

    def __post_init__(self) -> None:
        if type(self.payload) is not bytes:
            raise ValueError("training artifact payload must be immutable bytes")
        try:
            safe_identity = CanonicalRecordIdentity.model_validate(
                self.identity.model_dump(mode="python")
            )
        except (AttributeError, TypeError, ValueError) as error:
            raise ValueError("training artifact identity is invalid") from error
        object.__setattr__(self, "identity", safe_identity)
        if not self.payload or len(self.payload) > MAX_TRAINING_ARTIFACT_BYTES:
            raise ValueError("training artifact has an invalid byte size")
        digest = hashlib.sha256(self.payload).hexdigest()
        if safe_identity.byte_size != len(self.payload) or not hmac.compare_digest(
            safe_identity.sha256, digest
        ):
            raise ValueError("training artifact identity does not match its bytes")


@dataclass(frozen=True, slots=True)
class TrainingLedgerArtifact:
    """Content-addressed ledger bytes with a separate bounded capacity."""

    payload: bytes
    identity: CanonicalRecordIdentity

    def __post_init__(self) -> None:
        if type(self.payload) is not bytes:
            raise ValueError("training ledger payload must be immutable bytes")
        try:
            safe_identity = CanonicalRecordIdentity.model_validate(
                self.identity.model_dump(mode="python")
            )
        except (AttributeError, TypeError, ValueError) as error:
            raise ValueError("training ledger identity is invalid") from error
        object.__setattr__(self, "identity", safe_identity)
        if not self.payload or len(self.payload) > MAX_TRAINING_LEDGER_BYTES:
            raise ValueError("training ledger has an invalid byte size")
        digest = hashlib.sha256(self.payload).hexdigest()
        if safe_identity.byte_size != len(self.payload) or not hmac.compare_digest(
            safe_identity.sha256, digest
        ):
            raise ValueError("training ledger identity does not match its bytes")


@dataclass(frozen=True, slots=True)
class TrainerReceiptBundle:
    """Framework-neutral receipt plus exact sidecars from one execution."""

    receipt: TrainerReceiptV1
    metric_evidence: tuple[TrainingArtifact, ...] = ()
    checkpoint_bundles: tuple[TrainingCheckpointArtifact, ...] = ()


@dataclass(frozen=True, slots=True)
class DevelopmentGateMarginResult:
    measurement: DevelopmentValidationGateMarginV1
    artifact: TrainingArtifact


def build_development_validation_gate_margin(
    *,
    validation_membership: CanonicalRecordIdentity,
    checkpoint: BlobIdentity,
    checkpoint_step: int,
    predictions: CanonicalRecordIdentity,
    observations: Sequence[DevelopmentGateObservationV1],
) -> DevelopmentGateMarginResult:
    """Build one unqualified, deterministic checkpoint-selection measurement."""

    safe_observations = tuple(
        DevelopmentGateObservationV1.model_validate(item.model_dump(mode="python"))
        for item in observations
    )
    indexed = {(item.task_id, item.class_id, item.metric_id): item for item in safe_observations}
    if len(indexed) != len(safe_observations):
        raise TrainingHarnessError("development gate observations must be unique")
    expected: dict[
        tuple[WarehouseModelTask, CanonicalClass, DevelopmentGateMetric],
        tuple[CheckpointMetricDirection, int],
    ] = {}
    for profile in development_task_gate_thresholds():
        for class_id in profile.classes:
            expected[(profile.task_id, class_id, DevelopmentGateMetric.PRECISION)] = (
                CheckpointMetricDirection.MAXIMIZE,
                profile.minimum_precision_basis_points,
            )
            expected[(profile.task_id, class_id, DevelopmentGateMetric.RECALL)] = (
                CheckpointMetricDirection.MAXIMIZE,
                profile.minimum_recall_basis_points,
            )
            expected[(profile.task_id, class_id, DevelopmentGateMetric.CALIBRATION_ECE)] = (
                CheckpointMetricDirection.MINIMIZE,
                profile.maximum_calibration_ece_basis_points,
            )
    if set(indexed) != set(expected):
        raise TrainingHarnessError(
            "development gate observations must cover every frozen primary cell"
        )
    cells = tuple(
        DevelopmentGateMarginCellV1(
            task_id=key[0],
            class_id=key[1],
            metric_id=key[2],
            direction=direction,
            threshold_basis_points=threshold,
            observed_basis_points=indexed[key].observed_basis_points,
            eligible_count=indexed[key].eligible_count,
            margin_basis_points=(
                threshold - indexed[key].observed_basis_points
                if direction is CheckpointMetricDirection.MINIMIZE
                else indexed[key].observed_basis_points - threshold
            ),
        )
        for key, (direction, threshold) in expected.items()
    )
    measurement = DevelopmentValidationGateMarginV1(
        gate_packet=CanonicalRecordIdentity(
            sha256=_P4_014_APPROVED_GATE_PACKET_SHA256,
            byte_size=_P4_014_APPROVED_GATE_PACKET_BYTES,
        ),
        partial_label_policy_sha256=_P4_014B_PARTIAL_LABEL_POLICY_SHA256,
        validation_membership=validation_membership,
        checkpoint=checkpoint,
        checkpoint_step=checkpoint_step,
        predictions=predictions,
        observations=safe_observations,
        cells=cells,
        minimum_gate_margin_basis_points=min(item.margin_basis_points for item in cells),
    )
    return DevelopmentGateMarginResult(
        measurement=measurement,
        artifact=_artifact(measurement.canonical_bytes()),
    )


def load_development_validation_gate_margin(
    artifact: TrainingArtifact,
) -> DevelopmentValidationGateMarginV1:
    """Load one exact canonical development-only margin sidecar."""

    try:
        safe_artifact = TrainingArtifact(
            payload=artifact.payload,
            identity=artifact.identity,
        )
        measurement = DevelopmentValidationGateMarginV1.from_json(safe_artifact.payload)
    except (AttributeError, TypeError, ValueError) as error:
        raise TrainingHarnessError("development gate-margin artifact is invalid") from error
    if measurement.canonical_bytes() != safe_artifact.payload:
        raise TrainingHarnessError("development gate-margin artifact is not canonical")
    return measurement


@dataclass(frozen=True, slots=True)
class TrainingExecutionResult:
    record: TrainingAttemptRecordV1
    manifest: ManifestDocumentV1
    ledger: TrainingRunLedgerV1
    ledger_artifact: TrainingLedgerArtifact
    checkpoint_lineage_artifact: TrainingLedgerArtifact | None
    checkpoint_bundle_index_artifact: TrainingCheckpointArtifact | None
    safe_summary: TrainingSafeSummaryV1
    replayed: bool


@dataclass(frozen=True, slots=True)
class TrainingPlanResult:
    report: TrainingPlanReportV1
    report_artifact: TrainingArtifact


class NetworkDenyGuard:
    """Capability passed to trainer adapters; every declared access fails closed."""

    __slots__ = ("_attempt_count",)

    def __init__(self) -> None:
        self._attempt_count = 0

    @property
    def attempt_count(self) -> int:
        return self._attempt_count

    def request(self, operation_code: TrainingToken) -> None:
        del operation_code
        self._attempt_count += 1
        raise NetworkAccessDenied("trainer network access is denied")


class TrainerBackend(Protocol):
    @property
    def boundary(self) -> TrainerBoundaryV1: ...

    def execute(
        self,
        plan: TrainingPlanV1,
        request: TrainingAttemptRequestV1,
        network: NetworkDenyGuard,
    ) -> TrainerReceiptV1 | TrainerReceiptBundle: ...


@dataclass(frozen=True, slots=True)
class _AttemptAdmission:
    plan: TrainingPlanV1
    ledger: TrainingRunLedgerV1
    request: TrainingAttemptRequestV1
    request_artifact: TrainingArtifact
    existing: TrainingAttemptRecordV1 | None


@dataclass(frozen=True, slots=True)
class _LineageCheckpoint:
    source_attempt: int
    source_request_identity: CanonicalRecordIdentity
    measurement: CheckpointMeasurementV1


def freeze_training_plan(
    plan: TrainingPlanV1,
    manifests: ManifestCollectionV1,
) -> TrainingArtifact:
    """Validate exact manifest links and freeze one executable training plan."""

    try:
        safe_plan = TrainingPlanV1.model_validate(plan.model_dump(mode="python"))
        safe_manifests = ManifestCollectionV1.model_validate(manifests.model_dump(mode="python"))
    except (AttributeError, TypeError, ValueError) as error:
        raise TrainingHarnessError("training plan input is invalid") from error
    _validate_plan_manifest_graph(safe_plan, safe_manifests)
    return _artifact(safe_plan.canonical_bytes())


def empty_training_ledger(plan: TrainingArtifact) -> TrainingRunLedgerV1:
    safe_plan = _parse_plan_artifact(plan)
    del safe_plan
    return TrainingRunLedgerV1(plan=plan.identity, attempts=())


def load_training_ledger(
    *,
    plan: TrainingArtifact,
    artifact: TrainingLedgerArtifact | TrainingArtifact,
    checkpoint_bundle_evidence: Sequence[TrainingCheckpointArtifact] = (),
) -> TrainingRunLedgerV1:
    """Strictly reload one ledger and every checkpoint bundle it references."""

    safe_plan = _parse_plan_artifact(plan)
    value = _parse_training_ledger_artifact(artifact)
    try:
        ledger = TrainingRunLedgerV1.model_validate(value)
    except (TypeError, ValueError) as error:
        raise TrainingHarnessError("training ledger artifact is invalid") from error
    if ledger.canonical_bytes() != artifact.payload:
        raise TrainingHarnessError("training ledger artifact is not canonical")
    return _validate_ledger_for_plan(
        safe_plan,
        plan.identity,
        ledger,
        checkpoint_bundle_evidence=checkpoint_bundle_evidence,
    )


def plan_training_attempt(
    *,
    plan: TrainingArtifact,
    ledger: TrainingRunLedgerV1,
    run_id: str,
    requested_at: UtcDateTime,
    retry_mode: RetryMode = RetryMode.INITIAL,
    resume_checkpoint_id: str | None = None,
    checkpoint_bundle_evidence: Sequence[TrainingCheckpointArtifact] = (),
) -> TrainingAttemptRequestV1:
    """Plan one attempt only from a ledger with exact checkpoint-bundle evidence."""

    safe_plan = _parse_plan_artifact(plan)
    safe_ledger = _validate_ledger_for_plan(
        safe_plan,
        plan.identity,
        ledger,
        checkpoint_bundle_evidence=checkpoint_bundle_evidence,
    )
    planned = next((item for item in safe_plan.runs if item.run_id == run_id), None)
    if planned is None:
        raise TrainingHarnessError("run identity is not present in the frozen plan")
    prior = tuple(item for item in safe_ledger.attempts if item.run.run_id == run_id)
    attempt = len(prior) + 1
    if not prior:
        if attempt > safe_plan.maximum_attempts_per_run:
            raise TrainingHarnessError("planned run has exhausted its attempt limit")
        if retry_mode is not RetryMode.INITIAL or resume_checkpoint_id is not None:
            raise TrainingHarnessError("first attempt must use INITIAL without a checkpoint")
        resume = None
    else:
        previous = prior[-1]
        if previous.run.outcome is RunOutcome.SUCCEEDED:
            raise TrainingHarnessError("successful planned run cannot be attempted again")
        if attempt > safe_plan.maximum_attempts_per_run:
            raise TrainingHarnessError("planned run has exhausted its attempt limit")
        if retry_mode is RetryMode.INITIAL:
            raise TrainingHarnessError("later attempts must explicitly RESTART or RESUME")
        if requested_at < previous.run.completed_at:
            raise TrainingHarnessError("retry cannot be requested before prior completion")
        if retry_mode is RetryMode.RESUME:
            if safe_plan.checkpoint_continuation is None:
                raise TrainingHarnessError(
                    "checkpoint resume requires a frozen continuation policy"
                )
            if previous.run.failure_code not in safe_plan.resumable_failure_codes:
                raise TrainingHarnessError("prior failure is not approved for checkpoint resume")
            if resume_checkpoint_id is None:
                raise TrainingHarnessError("resume requires one prior checkpoint identity")
            checkpoint = next(
                (item for item in previous.checkpoints if item.artifact_id == resume_checkpoint_id),
                None,
            )
            if checkpoint is None:
                raise TrainingHarnessError("resume checkpoint is absent from the prior attempt")
            if checkpoint.resume_bundle is None:
                raise TrainingHarnessError("resume checkpoint lacks a complete checkpoint bundle")
            resume = ResumeCheckpointV1(
                source_run_id=previous.run.run_id,
                source_attempt=previous.run.attempt,
                artifact_id=checkpoint.artifact_id,
                checkpoint_step=checkpoint.checkpoint_step,
                blob=checkpoint.blob,
                artifact_format=checkpoint.artifact_format,
                bundle=checkpoint.resume_bundle,
            )
        else:
            if resume_checkpoint_id is not None:
                raise TrainingHarnessError("RESTART cannot carry a resume checkpoint")
            resume = None
    return TrainingAttemptRequestV1(
        plan=plan.identity,
        run_id=planned.run_id,
        attempt=attempt,
        seeds=planned.seeds,
        requested_at=requested_at,
        retry_mode=retry_mode,
        resume_from=resume,
    )


def execute_training_attempt(
    *,
    plan: TrainingArtifact,
    ledger: TrainingRunLedgerV1,
    request: TrainingAttemptRequestV1,
    trainer: TrainerBackend,
    checkpoint_bundle_evidence: Sequence[TrainingCheckpointArtifact] = (),
) -> TrainingExecutionResult:
    """Execute one closed request after proving prior checkpoint-bundle evidence."""

    admission = _prepare_attempt_admission(
        plan=plan,
        ledger=ledger,
        request=request,
        checkpoint_bundle_evidence=checkpoint_bundle_evidence,
    )
    if admission.existing is not None:
        return _execution_result(
            admission.plan,
            admission.ledger,
            admission.existing,
            replayed=True,
        )
    try:
        boundary = TrainerBoundaryV1.model_validate(trainer.boundary.model_dump(mode="python"))
    except Exception:  # noqa: BLE001 - adapter boundary failures must be recorded
        record = _failure_record(
            admission.plan,
            admission.request,
            admission.request_artifact.identity,
            "invalid-trainer-boundary",
        )
        return _admit_record(admission, record)
    if boundary != admission.plan.trainer:
        record = _failure_record(
            admission.plan,
            admission.request,
            admission.request_artifact.identity,
            "trainer-boundary-mismatch",
        )
        return _admit_record(admission, record)
    network = NetworkDenyGuard()
    try:
        trainer_result = trainer.execute(admission.plan, admission.request, network)
    except NetworkAccessDenied:
        record = _failure_record(
            admission.plan,
            admission.request,
            admission.request_artifact.identity,
            "network-access-denied",
        )
        return _admit_record(admission, record)
    except Exception:  # noqa: BLE001 - trainer failures must become immutable safe records
        record = _failure_record(
            admission.plan,
            admission.request,
            admission.request_artifact.identity,
            "trainer-exception",
        )
        return _admit_record(admission, record)
    receipt_value = (
        trainer_result.receipt
        if isinstance(trainer_result, TrainerReceiptBundle)
        else trainer_result
    )
    metric_evidence = (
        trainer_result.metric_evidence if isinstance(trainer_result, TrainerReceiptBundle) else ()
    )
    checkpoint_bundles = (
        trainer_result.checkpoint_bundles
        if isinstance(trainer_result, TrainerReceiptBundle)
        else ()
    )
    return _admit_receipt_value(
        admission=admission,
        receipt_value=receipt_value,
        guarded_network_attempts=network.attempt_count,
        metric_evidence=metric_evidence,
        checkpoint_bundles=checkpoint_bundles,
    )


def freeze_trainer_receipt(receipt: TrainerReceiptV1) -> TrainingArtifact:
    """Freeze framework-neutral trainer output for local or remote admission."""

    try:
        safe_receipt = TrainerReceiptV1.model_validate(receipt.model_dump(mode="python"))
    except (AttributeError, TypeError, ValueError) as error:
        raise TrainingHarnessError("trainer receipt is invalid") from error
    return _artifact(safe_receipt.canonical_bytes())


def load_trainer_receipt(artifact: TrainingArtifact) -> TrainerReceiptV1:
    """Load only exact canonical framework-neutral trainer receipt bytes."""

    try:
        safe_artifact = TrainingArtifact(
            payload=artifact.payload,
            identity=artifact.identity,
        )
        receipt = TrainerReceiptV1.from_json(safe_artifact.payload)
    except (AttributeError, TypeError, ValueError) as error:
        raise TrainingHarnessError("trainer receipt artifact is invalid") from error
    if receipt.canonical_bytes() != safe_artifact.payload:
        raise TrainingHarnessError("trainer receipt artifact is not canonical")
    return receipt


def admit_training_receipt(
    *,
    plan: TrainingArtifact,
    ledger: TrainingRunLedgerV1,
    request: TrainingAttemptRequestV1,
    trainer_boundary: TrainerBoundaryV1,
    receipt: TrainingArtifact,
    metric_evidence: Sequence[TrainingArtifact] = (),
    checkpoint_bundles: Sequence[TrainingCheckpointArtifact] = (),
    checkpoint_bundle_evidence: Sequence[TrainingCheckpointArtifact] = (),
) -> TrainingExecutionResult:
    """Admit one receipt after proving prior and newly produced bundle evidence."""

    admission = _prepare_attempt_admission(
        plan=plan,
        ledger=ledger,
        request=request,
        checkpoint_bundle_evidence=checkpoint_bundle_evidence,
    )
    if (
        admission.plan.trainer.network_isolation
        is not NetworkIsolationMode.OPERATING_SYSTEM_DENY_ALL
    ):
        record = _failure_record(
            admission.plan,
            admission.request,
            admission.request_artifact.identity,
            "invalid-trainer-boundary",
        )
        return _admit_record(admission, record)
    try:
        boundary = TrainerBoundaryV1.model_validate(trainer_boundary.model_dump(mode="python"))
    except (AttributeError, TypeError, ValueError):
        record = _failure_record(
            admission.plan,
            admission.request,
            admission.request_artifact.identity,
            "invalid-trainer-boundary",
        )
        return _admit_record(admission, record)
    if boundary != admission.plan.trainer:
        record = _failure_record(
            admission.plan,
            admission.request,
            admission.request_artifact.identity,
            "trainer-boundary-mismatch",
        )
        return _admit_record(admission, record)
    try:
        receipt_value = load_trainer_receipt(receipt)
    except TrainingHarnessError:
        record = _failure_record(
            admission.plan,
            admission.request,
            admission.request_artifact.identity,
            "invalid-trainer-receipt",
        )
        return _admit_record(admission, record)
    return _admit_receipt_value(
        admission=admission,
        receipt_value=receipt_value,
        guarded_network_attempts=0,
        metric_evidence=metric_evidence,
        checkpoint_bundles=checkpoint_bundles,
    )


def _prepare_attempt_admission(
    *,
    plan: TrainingArtifact,
    ledger: TrainingRunLedgerV1,
    request: TrainingAttemptRequestV1,
    checkpoint_bundle_evidence: Sequence[TrainingCheckpointArtifact],
) -> _AttemptAdmission:
    safe_plan = _parse_plan_artifact(plan)
    safe_ledger = _validate_ledger_for_plan(
        safe_plan,
        plan.identity,
        ledger,
        checkpoint_bundle_evidence=checkpoint_bundle_evidence,
    )
    try:
        safe_request = TrainingAttemptRequestV1.model_validate(request.model_dump(mode="python"))
    except (AttributeError, TypeError, ValueError) as error:
        raise TrainingHarnessError("training attempt request is invalid") from error
    if safe_request.plan != plan.identity:
        raise TrainingHarnessError("training request does not bind the supplied plan")
    planned = next(
        (item for item in safe_plan.runs if item.run_id == safe_request.run_id),
        None,
    )
    if planned is None or safe_request.seeds != planned.seeds:
        raise TrainingHarnessError("training request is not an exact planned run")
    existing = next(
        (
            item
            for item in safe_ledger.attempts
            if item.run.run_id == safe_request.run_id and item.run.attempt == safe_request.attempt
        ),
        None,
    )
    if existing is not None:
        if existing.request != safe_request:
            raise TrainingHarnessError(
                "attempt identity already exists with different request bytes"
            )
    else:
        expected = plan_training_attempt(
            plan=plan,
            ledger=safe_ledger,
            run_id=safe_request.run_id,
            requested_at=safe_request.requested_at,
            retry_mode=safe_request.retry_mode,
            resume_checkpoint_id=(
                safe_request.resume_from.artifact_id
                if safe_request.resume_from is not None
                else None
            ),
            checkpoint_bundle_evidence=checkpoint_bundle_evidence,
        )
        if expected != safe_request:
            raise TrainingHarnessError("training request does not match the next planned attempt")
    return _AttemptAdmission(
        plan=safe_plan,
        ledger=safe_ledger,
        request=safe_request,
        request_artifact=_artifact(safe_request.canonical_bytes()),
        existing=existing,
    )


def _admit_receipt_value(
    *,
    admission: _AttemptAdmission,
    receipt_value: TrainerReceiptV1,
    guarded_network_attempts: int,
    metric_evidence: Sequence[TrainingArtifact],
    checkpoint_bundles: Sequence[TrainingCheckpointArtifact],
) -> TrainingExecutionResult:
    try:
        receipt = TrainerReceiptV1.model_validate(receipt_value.model_dump(mode="python"))
        receipt.canonical_bytes()
        evidence = _development_metric_evidence_index(metric_evidence)
        bundle_evidence = _checkpoint_bundle_index(checkpoint_bundles)
        failures = _receipt_failure_codes(
            admission.plan,
            admission.request,
            admission.request_artifact.identity,
            receipt,
            guarded_network_attempts,
            evidence,
            bundle_evidence,
        )
    except Exception:  # noqa: BLE001 - malformed adapter receipts must be recorded
        record = _failure_record(
            admission.plan,
            admission.request,
            admission.request_artifact.identity,
            "invalid-trainer-receipt",
        )
        return _admit_record(admission, record)
    if failures:
        failure = (
            failures[0] if len(failures) == 1 else HarnessFailureCode.INVALID_TRAINER_RECEIPT.value
        )
        preserve_resource_evidence = (
            len(failures) == 1 and failure == HarnessFailureCode.RESOURCE_BOUND_EXCEEDED.value
        )
        record = _failure_record(
            admission.plan,
            admission.request,
            admission.request_artifact.identity,
            failure,
            started_at=receipt.started_at if preserve_resource_evidence else None,
            completed_at=receipt.completed_at if preserve_resource_evidence else None,
            resources=receipt.resources if preserve_resource_evidence else None,
        )
        return _admit_record(admission, record)
    try:
        prior = tuple(
            item
            for item in admission.ledger.attempts
            if item.run.run_id == admission.request.run_id
            and item.run.attempt < admission.request.attempt
        )
        record = _record_from_receipt(
            admission.plan,
            admission.request,
            admission.request_artifact.identity,
            receipt,
            prior_attempts=prior,
        )
    except Exception:  # noqa: BLE001 - receipt-to-record failures must remain visible
        record = _failure_record(
            admission.plan,
            admission.request,
            admission.request_artifact.identity,
            "invalid-trainer-receipt",
            started_at=receipt.started_at,
            completed_at=receipt.completed_at,
            resources=receipt.resources,
        )
    return _admit_record(admission, record)


def _admit_record(
    admission: _AttemptAdmission,
    record: TrainingAttemptRecordV1,
) -> TrainingExecutionResult:
    if admission.existing is not None:
        if admission.existing != record:
            raise TrainingHarnessError(
                "attempt identity already exists with different receipt bytes"
            )
        return _execution_result(
            admission.plan,
            admission.ledger,
            admission.existing,
            replayed=True,
        )
    return _append_execution_result(admission.plan, admission.ledger, record)


def summarize_training_plan(
    *,
    plan: TrainingArtifact,
    ledger: TrainingRunLedgerV1,
    checkpoint_bundle_evidence: Sequence[TrainingCheckpointArtifact] = (),
) -> TrainingPlanResult:
    """Report every predeclared run; omitted seeds can never look complete."""

    safe_plan = _parse_plan_artifact(plan)
    safe_ledger = _validate_ledger_for_plan(
        safe_plan,
        plan.identity,
        ledger,
        checkpoint_bundle_evidence=checkpoint_bundle_evidence,
    )
    summaries: list[TrainingPlanRunSummaryV1] = []
    for planned in safe_plan.runs:
        attempts = tuple(item for item in safe_ledger.attempts if item.run.run_id == planned.run_id)
        terminal: RunOutcome | None = None
        selected: str | None = None
        if attempts:
            latest = attempts[-1]
            if latest.run.outcome is RunOutcome.SUCCEEDED:
                terminal = latest.run.outcome
                selected = latest.selected_artifact_id
            elif len(attempts) == safe_plan.maximum_attempts_per_run:
                terminal = latest.run.outcome
        summaries.append(
            TrainingPlanRunSummaryV1(
                run_id=planned.run_id,
                planned_seeds=planned.seeds,
                attempts_recorded=len(attempts),
                terminal_outcome=terminal,
                selected_artifact_id=selected,
            )
        )
    complete = all(item.terminal_outcome is not None for item in summaries)
    successes = sum(item.terminal_outcome is RunOutcome.SUCCEEDED for item in summaries)
    outcome = (
        TrainingPlanOutcome.INCOMPLETE
        if not complete
        else (
            TrainingPlanOutcome.COMPLETE_SUCCEEDED
            if successes == len(summaries)
            else TrainingPlanOutcome.COMPLETE_WITH_FAILURE
        )
    )
    ledger_artifact = _ledger_artifact(safe_ledger.canonical_bytes())
    report = TrainingPlanReportV1(
        plan=plan.identity,
        ledger=ledger_artifact.identity,
        outcome=outcome,
        planned_run_count=len(summaries),
        attempted_run_count=len(safe_ledger.attempts),
        successful_run_count=successes,
        failed_or_aborted_run_count=sum(
            item.terminal_outcome in {RunOutcome.FAILED, RunOutcome.ABORTED} for item in summaries
        ),
        runs=tuple(summaries),
    )
    return TrainingPlanResult(report=report, report_artifact=_artifact(report.canonical_bytes()))


def load_training_plan_report(
    *,
    plan: TrainingArtifact,
    ledger_artifact: TrainingLedgerArtifact | TrainingArtifact,
    report_artifact: TrainingArtifact,
    checkpoint_bundle_evidence: Sequence[TrainingCheckpointArtifact] = (),
) -> TrainingPlanReportV1:
    """Reload a report only when exact plan-and-ledger replay reproduces its bytes."""

    ledger = load_training_ledger(
        plan=plan,
        artifact=ledger_artifact,
        checkpoint_bundle_evidence=checkpoint_bundle_evidence,
    )
    value = _parse_training_json_artifact(report_artifact, label="training plan report")
    try:
        report = TrainingPlanReportV1.model_validate(value)
    except (TypeError, ValueError) as error:
        raise TrainingHarnessError("training plan report artifact is invalid") from error
    if report.canonical_bytes() != report_artifact.payload:
        raise TrainingHarnessError("training plan report artifact is not canonical")
    expected = summarize_training_plan(
        plan=plan,
        ledger=ledger,
        checkpoint_bundle_evidence=checkpoint_bundle_evidence,
    )
    if report != expected.report or report_artifact != expected.report_artifact:
        raise TrainingHarnessError("training plan report does not replay from its exact ledger")
    return report


def build_training_run_manifest(
    *,
    plan: TrainingArtifact,
    record: TrainingAttemptRecordV1,
    ledger: TrainingRunLedgerV1 | None = None,
    checkpoint_bundle_evidence: Sequence[TrainingCheckpointArtifact] = (),
) -> ManifestDocumentV1:
    """Bind one attempt to the existing P4-003 training-run manifest."""

    safe_plan = _parse_plan_artifact(plan)
    try:
        safe_record = TrainingAttemptRecordV1.model_validate(record.model_dump(mode="python"))
    except (AttributeError, TypeError, ValueError) as error:
        raise TrainingHarnessError("training manifest record is invalid") from error
    prior_attempts: tuple[TrainingAttemptRecordV1, ...] = ()
    if ledger is not None:
        safe_ledger = _validate_ledger_for_plan(
            safe_plan,
            plan.identity,
            ledger,
            checkpoint_bundle_evidence=checkpoint_bundle_evidence,
        )
        matching = next(
            (
                item
                for item in safe_ledger.attempts
                if item.run.run_id == safe_record.run.run_id
                and item.run.attempt == safe_record.run.attempt
            ),
            None,
        )
        if matching != safe_record:
            raise TrainingHarnessError("training manifest record is absent from its ledger")
        prior_attempts = tuple(
            item
            for item in safe_ledger.attempts
            if item.run.run_id == safe_record.run.run_id
            and item.run.attempt < safe_record.run.attempt
        )
    elif (
        safe_record.selected_checkpoint_source_attempt is not None
        or safe_record.request.retry_mode is RetryMode.RESUME
    ):
        raise TrainingHarnessError(
            "prior-attempt checkpoint provenance requires the exact training ledger"
        )
    _validate_record_for_plan(
        safe_plan,
        plan.identity,
        safe_record,
        prior_attempts=prior_attempts,
    )
    if ledger is None:
        _validate_checkpoint_bundle_evidence(
            safe_plan,
            (safe_record,),
            checkpoint_bundle_evidence,
        )
    checkpoint_lineage_artifact = (
        None if ledger is None else _checkpoint_lineage_ledger_artifact(safe_ledger, safe_record)
    )
    return _training_manifest_for_record(
        safe_plan,
        safe_record,
        lineage_ledger_identity=(
            checkpoint_lineage_artifact.identity
            if checkpoint_lineage_artifact is not None
            else None
        ),
        checkpoint_bundle_index_identity=(
            bundle_index.identity
            if (bundle_index := _checkpoint_bundle_index_artifact(safe_record)) is not None
            else None
        ),
    )


def mac_mps_smoke_definition() -> MacMpsSmokeDefinitionV1:
    """Return the gated P4-009 real-trainer smoke contract without executing it."""

    return MacMpsSmokeDefinitionV1()


def _canonical_manifest_references(
    values: tuple[ManifestReference, ...],
    expected_kind: ManifestKind,
    label: str,
) -> tuple[ManifestReference, ...]:
    if any(item.manifest_kind is not expected_kind for item in values):
        raise ValueError(f"training plan {label} have an incompatible manifest kind")
    ordered = tuple(sorted(values, key=lambda item: item.manifest_digest))
    if len({item.manifest_digest for item in ordered}) != len(ordered):
        raise ValueError(f"training plan {label} must not contain duplicates")
    return ordered


def _artifact(payload: bytes) -> TrainingArtifact:
    return TrainingArtifact(
        payload=payload,
        identity=CanonicalRecordIdentity(
            sha256=hashlib.sha256(payload).hexdigest(),
            byte_size=len(payload),
        ),
    )


def _canonical_record_identity(payload: bytes) -> CanonicalRecordIdentity:
    return CanonicalRecordIdentity(
        sha256=hashlib.sha256(payload).hexdigest(),
        byte_size=len(payload),
    )


def _ledger_artifact(payload: bytes) -> TrainingLedgerArtifact:
    return TrainingLedgerArtifact(
        payload=payload,
        identity=CanonicalRecordIdentity(
            sha256=hashlib.sha256(payload).hexdigest(),
            byte_size=len(payload),
        ),
    )


def _parse_training_json_artifact(artifact: TrainingArtifact, *, label: str) -> JsonValue:
    try:
        safe_artifact = TrainingArtifact(payload=artifact.payload, identity=artifact.identity)
        value = parse_json_strict(safe_artifact.payload, max_bytes=MAX_TRAINING_ARTIFACT_BYTES)
    except (AttributeError, TypeError, ValueError) as error:
        raise TrainingHarnessError(f"{label} artifact is invalid") from error
    schema_version = value.get("schema_version") if isinstance(value, dict) else None
    if type(schema_version) is not int or schema_version != TRAINING_HARNESS_SCHEMA_VERSION:
        raise UnsupportedTrainingHarnessVersion(f"{label} schema version is unsupported")
    return value


def _parse_training_ledger_artifact(
    artifact: TrainingLedgerArtifact | TrainingArtifact,
) -> JsonValue:
    try:
        safe_artifact = TrainingLedgerArtifact(
            payload=artifact.payload,
            identity=artifact.identity,
        )
        value = parse_json_strict(
            safe_artifact.payload,
            max_bytes=MAX_TRAINING_LEDGER_BYTES,
        )
    except (AttributeError, TypeError, ValueError) as error:
        raise TrainingHarnessError("training ledger artifact is invalid") from error
    schema_version = value.get("schema_version") if isinstance(value, dict) else None
    if type(schema_version) is not int or schema_version != TRAINING_HARNESS_SCHEMA_VERSION:
        raise UnsupportedTrainingHarnessVersion("training ledger schema version is unsupported")
    return value


def _development_metric_evidence_index(
    artifacts: Sequence[TrainingArtifact],
) -> dict[tuple[str, int], DevelopmentValidationGateMarginV1]:
    if len(artifacts) > MAX_TRAINING_CHECKPOINTS:
        raise TrainingHarnessError("too many development gate-margin artifacts")
    indexed: dict[tuple[str, int], DevelopmentValidationGateMarginV1] = {}
    for artifact in artifacts:
        safe_artifact = TrainingArtifact(
            payload=artifact.payload,
            identity=artifact.identity,
        )
        key = (safe_artifact.identity.sha256, safe_artifact.identity.byte_size)
        if key in indexed:
            raise TrainingHarnessError("development gate-margin evidence identities must be unique")
        indexed[key] = load_development_validation_gate_margin(safe_artifact)
    return indexed


def _checkpoint_bundle_index(
    artifacts: Sequence[TrainingCheckpointArtifact],
    *,
    maximum_artifacts: int = MAX_TRAINING_CHECKPOINTS,
) -> dict[tuple[str, int], TrainingCheckpointBundleV1]:
    if len(artifacts) > maximum_artifacts:
        raise TrainingHarnessError("too many training checkpoint bundle artifacts")
    indexed: dict[tuple[str, int], TrainingCheckpointBundleV1] = {}
    for artifact in artifacts:
        safe_artifact = TrainingCheckpointArtifact(
            payload=artifact.payload,
            identity=artifact.identity,
        )
        key = (safe_artifact.identity.sha256, safe_artifact.identity.byte_size)
        if key in indexed:
            raise TrainingHarnessError("training checkpoint bundle identities must be unique")
        indexed[key] = load_training_checkpoint_bundle(safe_artifact)
    return indexed


def _parse_plan_artifact(artifact: TrainingArtifact) -> TrainingPlanV1:
    try:
        safe_artifact = TrainingArtifact(payload=artifact.payload, identity=artifact.identity)
        plan = TrainingPlanV1.from_json(safe_artifact.payload)
    except (AttributeError, TypeError, ValueError) as error:
        raise TrainingHarnessError("frozen training plan artifact is invalid") from error
    if plan.canonical_bytes() != safe_artifact.payload:
        raise TrainingHarnessError("training plan artifact is not canonical")
    return plan


def _maximum_training_ledger_bytes(plan: TrainingPlanV1) -> int:
    attempt_slots = len(plan.runs) * plan.maximum_attempts_per_run
    return _MAX_LEDGER_BASE_BYTES + attempt_slots * (
        _MAX_LEDGER_ATTEMPT_BYTES + plan.bounds.max_checkpoints * _MAX_LEDGER_CHECKPOINT_BYTES
    )


def _validate_plan_manifest_capacity(plan: TrainingPlanV1) -> None:
    """Prove a maximal retained-output manifest fits before trainer execution."""

    checkpoint_count = min(plan.bounds.max_checkpoints, plan.bounds.max_epochs)
    maximal_media_type = "\U0010ffff" * 256
    checkpoint_steps = range(
        plan.bounds.max_epochs - checkpoint_count + 1,
        plan.bounds.max_epochs + 1,
    )
    checkpoints = tuple(
        ProducedArtifact(
            artifact_id=f"c{step:05d}" + "a" * 90,
            stage=ModelArtifactStage.CHECKPOINT,
            blob=BlobIdentity(
                sha256=hashlib.sha256(f"checkpoint-{step}".encode()).hexdigest(),
                byte_size=(2**53) - 1,
                media_type=maximal_media_type,
            ),
            artifact_format="f" * 128,
            checkpoint_step=step,
        )
        for step in checkpoint_steps
    )
    selected_id = "t" + "a" * 95
    selected_checkpoint = checkpoints[-1]
    outputs = (
        *checkpoints,
        ProducedArtifact(
            artifact_id=selected_id,
            stage=ModelArtifactStage.TRAINED,
            blob=selected_checkpoint.blob,
            artifact_format=selected_checkpoint.artifact_format,
        ),
    )
    planned = max(
        plan.runs,
        key=lambda item: (
            len(item.run_id.encode())
            + len(canonical_bytes(cast(JsonValue, item.seeds.model_dump(mode="json"))))
        ),
    )
    maximal_request_identity = CanonicalRecordIdentity(
        sha256="f" * 64,
        byte_size=(2**53) - 1,
    )
    instant = datetime(9999, 12, 31, 23, 59, 59, 999999, tzinfo=UTC)
    run = RunRecord(
        run_id=planned.run_id,
        attempt=plan.maximum_attempts_per_run,
        outcome=RunOutcome.SUCCEEDED,
        started_at=instant,
        completed_at=instant,
        repository=plan.repository,
        environment=plan.environment,
        configuration=maximal_request_identity,
    )
    lineage = (
        TrainingCheckpointLineageV1(
            lineage_ledger=maximal_request_identity,
            source_attempt=plan.maximum_attempts_per_run - 1,
            checkpoint_artifact_id=selected_checkpoint.artifact_id,
        )
        if plan.maximum_attempts_per_run > 1
        else None
    )
    try:
        document = ManifestDocumentV1.create(
            TrainingRunManifestBody(
                run=run,
                base_artifact=plan.base_artifact,
                datasets=plan.datasets,
                splits=plan.splits,
                conversions=plan.conversions,
                consumed_partitions=tuple(
                    DatasetPartition(item.value) for item in plan.consumed_partitions
                ),
                pipeline=plan.pipeline,
                seeds=planned.seeds,
                outputs=outputs,
                selected_artifact_id=selected_id,
                selected_checkpoint_lineage=lineage,
                checkpoint_bundle_index=maximal_request_identity,
            )
        )
        document.canonical_bytes()
    except ValueError as error:
        raise ValueError("training plan can exceed the P4-003 run manifest size limit") from error


def _validate_plan_manifest_graph(plan: TrainingPlanV1, manifests: ManifestCollectionV1) -> None:
    try:
        base = manifests.resolve(plan.base_artifact).body
    except KeyError as error:
        raise TrainingHarnessError("training plan base artifact is absent") from error
    if not isinstance(base, ModelArtifactManifestBody) or base.stage is not ModelArtifactStage.BASE:
        raise TrainingHarnessError("training plan base must resolve to a BASE artifact")
    dataset_references = set(plan.datasets)
    conversion_references = set(plan.conversions)
    split_datasets: set[ManifestReference] = set()
    dataset_conversions: set[ManifestReference] = set()
    for reference in plan.datasets:
        try:
            dataset = manifests.resolve(reference).body
        except KeyError as error:
            raise TrainingHarnessError("training plan dataset is absent") from error
        if not isinstance(dataset, DatasetManifestBody):
            raise TrainingHarnessError("training plan dataset reference is invalid")
        dataset_conversions.add(dataset.conversion)
    for reference in plan.splits:
        try:
            split = manifests.resolve(reference).body
        except KeyError as error:
            raise TrainingHarnessError("training plan split is absent") from error
        if not isinstance(split, SplitManifestBody) or split.dataset not in dataset_references:
            raise TrainingHarnessError("training plan split does not belong to a selected dataset")
        available = {item.partition for item in split.partitions}
        if not set(plan.consumed_partitions).issubset(available):
            raise TrainingHarnessError("training plan requests a partition absent from its split")
        split_datasets.add(split.dataset)
    if split_datasets != dataset_references or len(plan.splits) != len(plan.datasets):
        raise TrainingHarnessError("every training dataset requires exactly one selected split")
    if dataset_conversions != conversion_references:
        raise TrainingHarnessError("training conversions must exactly match selected datasets")
    for reference in plan.conversions:
        try:
            conversion = manifests.resolve(reference).body
        except KeyError as error:
            raise TrainingHarnessError("training plan conversion is absent") from error
        if not isinstance(conversion, OntologyConversionManifestBody):
            raise TrainingHarnessError("training plan conversion reference is invalid")
        if conversion.ontology_contract_sha256 != plan.pipeline.ontology_contract_sha256:
            raise TrainingHarnessError("training plan pipeline and conversion ontology disagree")


def _validate_ledger_for_plan(
    plan: TrainingPlanV1,
    plan_identity: CanonicalRecordIdentity,
    ledger: TrainingRunLedgerV1,
    *,
    checkpoint_bundle_evidence: Sequence[TrainingCheckpointArtifact] = (),
) -> TrainingRunLedgerV1:
    try:
        safe_ledger = TrainingRunLedgerV1.model_validate(ledger.model_dump(mode="python"))
    except (AttributeError, TypeError, ValueError) as error:
        raise TrainingHarnessError("training ledger is invalid") from error
    if safe_ledger.plan != plan_identity:
        raise TrainingHarnessError("training ledger does not bind the supplied plan")
    try:
        safe_ledger.canonical_bytes()
    except ValueError as error:
        raise TrainingHarnessError("training ledger exceeds its immutable size limit") from error
    prior_by_run: dict[str, list[TrainingAttemptRecordV1]] = {}
    for record in safe_ledger.attempts:
        prior_attempts = tuple(prior_by_run.get(record.run.run_id, ()))
        _validate_record_for_plan(
            plan,
            plan_identity,
            record,
            prior_attempts=prior_attempts,
        )
        if record.request.retry_mode is RetryMode.RESUME:
            prior = next(
                (
                    item
                    for item in safe_ledger.attempts
                    if item.run.run_id == record.run.run_id
                    and item.run.attempt == record.run.attempt - 1
                ),
                None,
            )
            if prior is None or prior.run.failure_code not in plan.resumable_failure_codes:
                raise TrainingHarnessError("ledger resumes from an unapproved failure")
        prior_by_run.setdefault(record.run.run_id, []).append(record)
    _validate_checkpoint_bundle_evidence(
        plan,
        safe_ledger.attempts,
        checkpoint_bundle_evidence,
    )
    return safe_ledger


def _validate_checkpoint_bundle_evidence(
    plan: TrainingPlanV1,
    records: Sequence[TrainingAttemptRecordV1],
    artifacts: Sequence[TrainingCheckpointArtifact],
) -> None:
    referenced_identities = tuple(
        checkpoint.resume_bundle
        for record in records
        for checkpoint in record.checkpoints
        if checkpoint.resume_bundle is not None
    )
    if len(artifacts) != len(referenced_identities):
        raise TrainingHarnessError(
            "training ledger checkpoint bundle evidence does not exactly match its references"
        )
    bundle_evidence = _checkpoint_bundle_index(
        artifacts,
        maximum_artifacts=len(referenced_identities),
    )
    referenced_bundles: set[tuple[str, int]] = set()
    if plan.checkpoint_continuation is not None:
        for record in records:
            for checkpoint in record.checkpoints:
                identity = checkpoint.resume_bundle
                if identity is None:
                    raise TrainingHarnessError("training record lacks a complete checkpoint bundle")
                key = (identity.sha256, identity.byte_size)
                bundle = bundle_evidence.get(key)
                if bundle is None or not _checkpoint_bundle_matches(
                    plan=plan,
                    request=record.request,
                    request_identity=record.request_identity,
                    checkpoint=checkpoint,
                    bundle=bundle,
                ):
                    raise TrainingHarnessError(
                        "training ledger checkpoint bundle evidence is absent or mismatched"
                    )
                referenced_bundles.add(key)
    if referenced_bundles != set(bundle_evidence):
        raise TrainingHarnessError(
            "training ledger checkpoint bundle evidence does not exactly match its references"
        )


def _validate_record_for_plan(
    plan: TrainingPlanV1,
    plan_identity: CanonicalRecordIdentity,
    record: TrainingAttemptRecordV1,
    *,
    prior_attempts: Sequence[TrainingAttemptRecordV1] = (),
) -> None:
    if record.plan != plan_identity or record.request.plan != plan_identity:
        raise TrainingHarnessError("training record does not bind the supplied plan")
    planned = next((item for item in plan.runs if item.run_id == record.run.run_id), None)
    if planned is None or planned.seeds != record.request.seeds:
        raise TrainingHarnessError("training record is not an exact run in the supplied plan")
    if record.run.attempt > plan.maximum_attempts_per_run:
        raise TrainingHarnessError("training record exceeds the plan attempt limit")
    if record.run.repository != plan.repository or record.run.environment != plan.environment:
        raise TrainingHarnessError("training record execution identity differs from the plan")
    if record.run.configuration != record.request_identity:
        raise TrainingHarnessError("training record does not bind its exact attempt request")
    if plan.checkpoint_continuation is None and any(
        checkpoint.resume_bundle is not None for checkpoint in record.checkpoints
    ):
        raise TrainingHarnessError(
            "training record cannot carry checkpoint bundles without a continuation policy"
        )
    if record.request.retry_mode is RetryMode.RESUME:
        if plan.checkpoint_continuation is None:
            raise TrainingHarnessError("training resume requires a frozen continuation policy")
        resume = record.request.resume_from
        assert resume is not None
        previous = next(
            (item for item in prior_attempts if item.run.attempt == record.run.attempt - 1),
            None,
        )
        matching_checkpoint = (
            None
            if previous is None
            else next(
                (item for item in previous.checkpoints if item.artifact_id == resume.artifact_id),
                None,
            )
        )
        if (
            previous is None
            or previous.run.run_id != resume.source_run_id
            or previous.run.attempt != resume.source_attempt
            or previous.run.failure_code not in plan.resumable_failure_codes
            or matching_checkpoint is None
            or matching_checkpoint.checkpoint_step != resume.checkpoint_step
            or matching_checkpoint.blob != resume.blob
            or matching_checkpoint.artifact_format != resume.artifact_format
            or matching_checkpoint.resume_bundle != resume.bundle
        ):
            raise TrainingHarnessError(
                "training resume does not bind the exact prior checkpoint bundle"
            )

    resources = record.resources
    resource_bound_exceeded = (
        resources.wall_time_milliseconds > plan.bounds.max_wall_time_seconds * 1_000
        or record.run.completed_at - record.run.started_at
        > timedelta(seconds=plan.bounds.max_wall_time_seconds)
        or resources.epochs_completed > plan.bounds.max_epochs
        or resources.training_samples_processed > plan.bounds.max_training_samples
        or resources.validation_samples_processed > plan.bounds.max_validation_samples
        or resources.checkpoints_produced > plan.bounds.max_checkpoints
        or len(record.checkpoints) > plan.bounds.max_checkpoints
    )
    if resource_bound_exceeded and not (
        record.run.outcome is not RunOutcome.SUCCEEDED
        and record.run.failure_code == HarnessFailureCode.RESOURCE_BOUND_EXCEEDED.value
        and not record.checkpoints
        and not record.outputs
    ):
        raise TrainingHarnessError("training record exceeds its frozen resource bounds")
    if (
        record.run.failure_code == HarnessFailureCode.RESOURCE_BOUND_EXCEEDED.value
        and not resource_bound_exceeded
    ):
        raise TrainingHarnessError(
            "training record claims a resource overrun without exceeded bounds"
        )
    for checkpoint in record.checkpoints:
        if (
            checkpoint.metric_id != plan.checkpoint_selection.metric_id
            or checkpoint.partition is not DatasetPartition.VALIDATION
            or checkpoint.checkpoint_step > plan.bounds.max_epochs
            or checkpoint.checkpoint_step > resources.epochs_completed
            or (
                record.request.resume_from is not None
                and checkpoint.checkpoint_step <= record.request.resume_from.checkpoint_step
            )
        ):
            raise TrainingHarnessError("training record violates its checkpoint policy")
    if plan.checkpoint_continuation is not None and any(
        checkpoint.resume_bundle is None for checkpoint in record.checkpoints
    ):
        raise TrainingHarnessError("training record lacks a complete checkpoint bundle")
    if (
        plan.checkpoint_continuation is not None
        and record.run.failure_code in plan.resumable_failure_codes
        and not record.checkpoints
    ):
        raise TrainingHarnessError(
            "resumable training record requires a complete checkpoint bundle"
        )

    if record.run.outcome is not RunOutcome.SUCCEEDED:
        if record.run.failure_code not in (
            _HARNESS_FAILURE_CODES | set(plan.trainer_failure_codes)
        ):
            raise TrainingHarnessError("training record contains an unapproved failure code")
        return
    if (
        resources.status is not ResourceObservationStatus.COMPLETE
        or resources.wall_time_milliseconds == 0
        or resources.epochs_completed == 0
        or resources.training_samples_processed == 0
        or resources.validation_samples_processed == 0
        or resources.checkpoints_produced != len(record.checkpoints)
    ):
        raise TrainingHarnessError("successful training record lacks complete bounded work")
    selected = _select_lineage_checkpoint(
        plan.checkpoint_selection,
        prior_attempts=prior_attempts,
        resumable_failure_codes=plan.resumable_failure_codes,
        require_resume_bundle=plan.checkpoint_continuation is not None,
        current_attempt=record.run.attempt,
        current_request_identity=record.request_identity,
        current_checkpoints=record.checkpoints,
    )
    source_attempt = (
        None if selected.source_attempt == record.run.attempt else selected.source_attempt
    )
    selected_artifact_id = _trained_artifact_id(
        record.request_identity,
        selected.measurement,
        source_attempt=source_attempt,
        source_request_identity=(
            None if source_attempt is None else selected.source_request_identity
        ),
    )
    expected_outputs = tuple(
        sorted(
            (
                *(item.produced_artifact for item in record.checkpoints),
                ProducedArtifact(
                    artifact_id=selected_artifact_id,
                    stage=ModelArtifactStage.TRAINED,
                    blob=selected.measurement.blob,
                    artifact_format=selected.measurement.artifact_format,
                ),
            ),
            key=lambda item: item.artifact_id,
        )
    )
    if (
        record.selected_checkpoint_id != selected.measurement.artifact_id
        or record.selected_artifact_id != selected_artifact_id
        or record.selected_checkpoint_source_attempt != source_attempt
        or record.outputs != expected_outputs
    ):
        raise TrainingHarnessError(
            "successful training record disagrees with deterministic checkpoint selection"
        )


def _training_manifest_for_record(
    plan: TrainingPlanV1,
    record: TrainingAttemptRecordV1,
    *,
    lineage_ledger_identity: CanonicalRecordIdentity | None = None,
    checkpoint_bundle_index_identity: CanonicalRecordIdentity | None = None,
) -> ManifestDocumentV1:
    lineage: TrainingCheckpointLineageV1 | None = None
    if record.selected_checkpoint_source_attempt is not None:
        if lineage_ledger_identity is None or record.selected_checkpoint_id is None:
            raise TrainingHarnessError(
                "prior checkpoint selection requires ledger-bound manifest provenance"
            )
        lineage = TrainingCheckpointLineageV1(
            lineage_ledger=lineage_ledger_identity,
            source_attempt=record.selected_checkpoint_source_attempt,
            checkpoint_artifact_id=record.selected_checkpoint_id,
        )
    return ManifestDocumentV1.create(
        TrainingRunManifestBody(
            run=record.run,
            base_artifact=plan.base_artifact,
            datasets=plan.datasets,
            splits=plan.splits,
            conversions=plan.conversions,
            consumed_partitions=tuple(
                DatasetPartition(item.value) for item in plan.consumed_partitions
            ),
            pipeline=plan.pipeline,
            seeds=record.request.seeds,
            outputs=record.outputs,
            selected_artifact_id=record.selected_artifact_id,
            selected_checkpoint_lineage=lineage,
            checkpoint_bundle_index=checkpoint_bundle_index_identity,
        )
    )


def _expected_inputs(plan: TrainingPlanV1) -> tuple[ManifestReference, ...]:
    return tuple(
        sorted(
            (plan.base_artifact, *plan.datasets, *plan.splits, *plan.conversions),
            key=lambda item: (item.manifest_kind.value, item.manifest_digest),
        )
    )


def _receipt_failure_codes(
    plan: TrainingPlanV1,
    request: TrainingAttemptRequestV1,
    request_identity: CanonicalRecordIdentity,
    receipt: TrainerReceiptV1,
    guarded_network_attempts: int,
    metric_evidence: dict[tuple[str, int], DevelopmentValidationGateMarginV1],
    checkpoint_bundles: dict[tuple[str, int], TrainingCheckpointBundleV1],
) -> tuple[str, ...]:
    failures: list[str] = []
    if receipt.request != request_identity:
        failures.append(HarnessFailureCode.REQUEST_IDENTITY_MISMATCH.value)
    if receipt.repository != plan.repository or receipt.environment != plan.environment:
        failures.append(HarnessFailureCode.EXECUTION_IDENTITY_MISMATCH.value)
    if receipt.configuration != request.plan:
        failures.append(HarnessFailureCode.CONFIGURATION_IDENTITY_MISMATCH.value)
    if receipt.started_at < request.requested_at:
        failures.append(HarnessFailureCode.EXECUTION_TIME_MISMATCH.value)
    if receipt.observed_inputs != _expected_inputs(plan):
        failures.append(HarnessFailureCode.INPUT_IDENTITY_MISMATCH.value)
    if receipt.observed_parameters != plan.parameters:
        failures.append(HarnessFailureCode.UNPLANNED_PARAMETERS.value)
    if (
        guarded_network_attempts > 0
        or receipt.network_attempt_count > 0
        or receipt.automatic_download_attempted
    ):
        failures.append(HarnessFailureCode.NETWORK_ACCESS_DENIED.value)
    resources = receipt.resources
    if (
        resources.wall_time_milliseconds > plan.bounds.max_wall_time_seconds * 1000
        or receipt.completed_at - receipt.started_at
        > timedelta(seconds=plan.bounds.max_wall_time_seconds)
        or resources.epochs_completed > plan.bounds.max_epochs
        or resources.training_samples_processed > plan.bounds.max_training_samples
        or resources.validation_samples_processed > plan.bounds.max_validation_samples
        or resources.checkpoints_produced > plan.bounds.max_checkpoints
    ):
        failures.append(HarnessFailureCode.RESOURCE_BOUND_EXCEEDED.value)
    checkpoint_policy_mismatch = False
    used_metric_evidence: set[tuple[str, int]] = set()
    used_checkpoint_bundles: set[tuple[str, int]] = set()
    requires_resumable_checkpoints = receipt.failure_code in plan.resumable_failure_codes
    requires_checkpoint_bundles = (
        plan.checkpoint_continuation is not None or requires_resumable_checkpoints
    )
    if requires_resumable_checkpoints and not receipt.checkpoints:
        checkpoint_policy_mismatch = True
    for checkpoint in receipt.checkpoints:
        if (
            checkpoint.metric_id != plan.checkpoint_selection.metric_id
            or checkpoint.partition is not DatasetPartition.VALIDATION
            or checkpoint.checkpoint_step > plan.bounds.max_epochs
            or checkpoint.checkpoint_step > resources.epochs_completed
        ):
            checkpoint_policy_mismatch = True
        if (
            request.resume_from is not None
            and checkpoint.checkpoint_step <= request.resume_from.checkpoint_step
        ):
            checkpoint_policy_mismatch = True
        if checkpoint.metric_id == "validation.minimum-gate-margin":
            evidence_identity = checkpoint.metric_evidence
            if evidence_identity is None:
                checkpoint_policy_mismatch = True
                continue
            evidence_key = (
                evidence_identity.sha256,
                evidence_identity.byte_size,
            )
            evidence = metric_evidence.get(evidence_key)
            used_metric_evidence.add(evidence_key)
            if (
                evidence is None
                or evidence.checkpoint != checkpoint.blob
                or evidence.checkpoint_step != checkpoint.checkpoint_step
                or evidence.checkpoint_metric_value != checkpoint.metric_value
                or evidence.validation_membership != plan.validation_membership
                or evidence.partial_label_policy_sha256 != plan.partial_label_policy_sha256
            ):
                checkpoint_policy_mismatch = True
        if checkpoint.resume_bundle is None:
            if requires_checkpoint_bundles:
                checkpoint_policy_mismatch = True
        else:
            bundle_key = (
                checkpoint.resume_bundle.sha256,
                checkpoint.resume_bundle.byte_size,
            )
            bundle = checkpoint_bundles.get(bundle_key)
            used_checkpoint_bundles.add(bundle_key)
            if (
                plan.checkpoint_continuation is None
                or bundle is None
                or not _checkpoint_bundle_matches(
                    plan=plan,
                    request=request,
                    request_identity=request_identity,
                    checkpoint=checkpoint,
                    bundle=bundle,
                )
            ):
                checkpoint_policy_mismatch = True
    if used_metric_evidence != set(metric_evidence):
        checkpoint_policy_mismatch = True
    if used_checkpoint_bundles != set(checkpoint_bundles):
        checkpoint_policy_mismatch = True
    if checkpoint_policy_mismatch:
        failures.append(HarnessFailureCode.CHECKPOINT_POLICY_MISMATCH.value)
    if receipt.failure_code is not None and receipt.failure_code not in plan.trainer_failure_codes:
        failures.append(HarnessFailureCode.UNAPPROVED_TRAINER_FAILURE_CODE.value)
    return tuple(failures)


def _checkpoint_bundle_matches(
    *,
    plan: TrainingPlanV1,
    request: TrainingAttemptRequestV1,
    request_identity: CanonicalRecordIdentity,
    checkpoint: CheckpointMeasurementV1,
    bundle: TrainingCheckpointBundleV1,
) -> bool:
    continuation = plan.checkpoint_continuation
    if continuation is None:
        return False
    class_order = tuple(
        item.canonical_class_id
        for item in sorted(
            plan.pipeline.class_bindings,
            key=lambda item: item.output_index,
        )
    )
    parameters = _canonical_record_identity(
        canonical_bytes(
            cast(
                JsonValue,
                [item.model_dump(mode="json") for item in plan.parameters],
            )
        )
    )
    environment = _canonical_record_identity(
        canonical_bytes(cast(JsonValue, plan.environment.model_dump(mode="json")))
    )
    return (
        bundle.plan == request.plan
        and bundle.source_request == request_identity
        and bundle.run_id == request.run_id
        and bundle.source_attempt == request.attempt
        and bundle.checkpoint_artifact_id == checkpoint.artifact_id
        and bundle.checkpoint_step == checkpoint.checkpoint_step
        and bundle.checkpoint_blob == checkpoint.blob
        and bundle.checkpoint_format == checkpoint.artifact_format
        and bundle.seeds == request.seeds
        and (
            plan.training_membership is None
            or bundle.training_membership == plan.training_membership
        )
        and (
            plan.validation_membership is None
            or bundle.validation_membership == plan.validation_membership
        )
        and bundle.partial_label_policy_sha256 == plan.partial_label_policy_sha256
        and bundle.class_order == class_order
        and bundle.training_parameters == parameters
        and bundle.execution_environment == environment
        and bundle.container_image == continuation.container_image
        and bundle.accelerator is continuation.accelerator
        and bundle.cuda_device_count
        == (
            continuation.accelerator_device_count
            if continuation.accelerator is CheckpointAccelerator.CUDA
            else 0
        )
        and bundle.ema_enabled is continuation.ema_enabled
        and bundle.gradient_scaler_enabled is continuation.gradient_scaler_enabled
        and bundle.early_stopping.metric_id == continuation.early_stopping_metric_id
        and bundle.early_stopping.direction == continuation.early_stopping_direction.value
        and bundle.early_stopping.patience_epochs == continuation.early_stopping_patience_epochs
        and bundle.progress.completed_epochs == checkpoint.checkpoint_step
        and bundle.selection_metric.metric_id == checkpoint.metric_id
        and bundle.selection_metric.metric_value == checkpoint.metric_value
        and bundle.selection_metric.metric_evidence == checkpoint.metric_evidence
    )


def _record_from_receipt(
    plan: TrainingPlanV1,
    request: TrainingAttemptRequestV1,
    request_identity: CanonicalRecordIdentity,
    receipt: TrainerReceiptV1,
    *,
    prior_attempts: Sequence[TrainingAttemptRecordV1] = (),
) -> TrainingAttemptRecordV1:
    checkpoints = receipt.checkpoints
    outputs = tuple(item.produced_artifact for item in checkpoints)
    selected_checkpoint_id: str | None = None
    selected_artifact_id: str | None = None
    selected_checkpoint_source_attempt: int | None = None
    run_outcome = receipt.outcome
    failure_code = receipt.failure_code
    if receipt.outcome is RunOutcome.SUCCEEDED:
        selected = _select_lineage_checkpoint(
            plan.checkpoint_selection,
            prior_attempts=prior_attempts,
            resumable_failure_codes=plan.resumable_failure_codes,
            require_resume_bundle=plan.checkpoint_continuation is not None,
            current_attempt=request.attempt,
            current_request_identity=request_identity,
            current_checkpoints=checkpoints,
        )
        selected_checkpoint_id = selected.measurement.artifact_id
        if selected.source_attempt != request.attempt:
            selected_checkpoint_source_attempt = selected.source_attempt
        selected_artifact_id = _trained_artifact_id(
            request_identity,
            selected.measurement,
            source_attempt=selected_checkpoint_source_attempt,
            source_request_identity=(
                None
                if selected_checkpoint_source_attempt is None
                else selected.source_request_identity
            ),
        )
        outputs = (
            *outputs,
            ProducedArtifact(
                artifact_id=selected_artifact_id,
                stage=ModelArtifactStage.TRAINED,
                blob=selected.measurement.blob,
                artifact_format=selected.measurement.artifact_format,
            ),
        )
    run = RunRecord(
        run_id=request.run_id,
        attempt=request.attempt,
        outcome=run_outcome,
        started_at=receipt.started_at,
        completed_at=receipt.completed_at,
        repository=receipt.repository,
        environment=receipt.environment,
        configuration=request_identity,
        failure_code=failure_code,
    )
    return TrainingAttemptRecordV1(
        plan=request.plan,
        request=request,
        request_identity=request_identity,
        run=run,
        resources=receipt.resources,
        checkpoints=checkpoints,
        outputs=outputs,
        selected_checkpoint_id=selected_checkpoint_id,
        selected_artifact_id=selected_artifact_id,
        selected_checkpoint_source_attempt=selected_checkpoint_source_attempt,
    )


def _select_checkpoint(
    rule: CheckpointSelectionRuleV1,
    checkpoints: Sequence[CheckpointMeasurementV1],
) -> CheckpointMeasurementV1:
    if not checkpoints:
        raise TrainingHarnessError("checkpoint selection requires retained validation evidence")

    return min(checkpoints, key=lambda item: _checkpoint_selection_key(rule, item))


def _checkpoint_selection_key(
    rule: CheckpointSelectionRuleV1,
    item: CheckpointMeasurementV1,
) -> tuple[float, int, str]:
    metric = (
        -item.metric_value
        if rule.direction is CheckpointMetricDirection.MAXIMIZE
        else item.metric_value
    )
    step = (
        item.checkpoint_step
        if rule.tie_breaker is CheckpointTieBreaker.EARLIEST_STEP
        else -item.checkpoint_step
    )
    return (metric, step, item.artifact_id)


def _select_lineage_checkpoint(
    rule: CheckpointSelectionRuleV1,
    *,
    prior_attempts: Sequence[TrainingAttemptRecordV1],
    resumable_failure_codes: Sequence[str],
    require_resume_bundle: bool,
    current_attempt: int,
    current_request_identity: CanonicalRecordIdentity,
    current_checkpoints: Sequence[CheckpointMeasurementV1],
) -> _LineageCheckpoint:
    lineage: list[_LineageCheckpoint] = []
    eligible_failure_codes = frozenset(resumable_failure_codes)
    for record in prior_attempts:
        if record.run.attempt >= current_attempt:
            raise TrainingHarnessError("checkpoint lineage may contain only earlier attempts")
        if record.run.failure_code not in eligible_failure_codes:
            continue
        for checkpoint in record.checkpoints:
            if require_resume_bundle and checkpoint.resume_bundle is None:
                raise TrainingHarnessError("checkpoint lineage lacks a complete checkpoint bundle")
            lineage.append(
                _LineageCheckpoint(
                    source_attempt=record.run.attempt,
                    source_request_identity=record.request_identity,
                    measurement=checkpoint,
                )
            )
    for checkpoint in current_checkpoints:
        lineage.append(
            _LineageCheckpoint(
                source_attempt=current_attempt,
                source_request_identity=current_request_identity,
                measurement=checkpoint,
            )
        )
    if not lineage:
        raise TrainingHarnessError("checkpoint selection requires retained validation evidence")
    return min(
        lineage,
        key=lambda item: (
            *_checkpoint_selection_key(rule, item.measurement),
            item.source_attempt,
        ),
    )


def _trained_artifact_id(
    request_identity: CanonicalRecordIdentity,
    checkpoint: CheckpointMeasurementV1,
    *,
    source_attempt: int | None = None,
    source_request_identity: CanonicalRecordIdentity | None = None,
) -> str:
    if source_attempt is None:
        material = f"{request_identity.sha256}:{checkpoint.artifact_id}:{checkpoint.blob.sha256}"
    else:
        if source_request_identity is None:
            raise TrainingHarnessError(
                "prior checkpoint selection requires source request provenance"
            )
        material = (
            f"{request_identity.sha256}:{source_attempt}:"
            f"{source_request_identity.sha256}:{checkpoint.artifact_id}:"
            f"{checkpoint.blob.sha256}"
        )
    return f"trained-{hashlib.sha256(material.encode()).hexdigest()[:32]}"


def _empty_resources() -> TrainingResourceObservationV1:
    return TrainingResourceObservationV1(
        status=ResourceObservationStatus.UNAVAILABLE,
        wall_time_milliseconds=0,
        peak_resident_bytes=0,
        epochs_completed=0,
        training_samples_processed=0,
        validation_samples_processed=0,
        checkpoints_produced=0,
    )


def _failure_record(
    plan: TrainingPlanV1,
    request: TrainingAttemptRequestV1,
    request_identity: CanonicalRecordIdentity,
    failure_code: str,
    *,
    started_at: UtcDateTime | None = None,
    completed_at: UtcDateTime | None = None,
    resources: TrainingResourceObservationV1 | None = None,
) -> TrainingAttemptRecordV1:
    started = (
        request.requested_at
        if started_at is None or started_at < request.requested_at
        else started_at
    )
    completed = started if completed_at is None or completed_at < started else completed_at
    return TrainingAttemptRecordV1(
        plan=request.plan,
        request=request,
        request_identity=request_identity,
        run=RunRecord(
            run_id=request.run_id,
            attempt=request.attempt,
            outcome=RunOutcome.FAILED,
            started_at=started,
            completed_at=completed,
            repository=plan.repository,
            environment=plan.environment,
            configuration=request_identity,
            failure_code=failure_code,
        ),
        resources=_empty_resources() if resources is None else resources,
        checkpoints=(),
        outputs=(),
    )


def _append_execution_result(
    plan: TrainingPlanV1,
    ledger: TrainingRunLedgerV1,
    record: TrainingAttemptRecordV1,
) -> TrainingExecutionResult:
    updated = TrainingRunLedgerV1(plan=ledger.plan, attempts=(*ledger.attempts, record))
    try:
        return _execution_result(plan, updated, record, replayed=False)
    except ContractCanonicalizationError:
        fallback = _failure_record(
            plan,
            record.request,
            record.request_identity,
            "artifact-capacity-exceeded",
            started_at=record.run.started_at,
            completed_at=record.run.completed_at,
            resources=record.resources,
        )
        fallback_ledger = TrainingRunLedgerV1(
            plan=ledger.plan,
            attempts=(*ledger.attempts, fallback),
        )
        return _execution_result(plan, fallback_ledger, fallback, replayed=False)


def _execution_result(
    plan: TrainingPlanV1,
    ledger: TrainingRunLedgerV1,
    record: TrainingAttemptRecordV1,
    *,
    replayed: bool,
) -> TrainingExecutionResult:
    prior_attempts = tuple(
        item
        for item in ledger.attempts
        if item.run.run_id == record.run.run_id and item.run.attempt < record.run.attempt
    )
    _validate_record_for_plan(
        plan,
        ledger.plan,
        record,
        prior_attempts=prior_attempts,
    )
    ledger_artifact = _ledger_artifact(ledger.canonical_bytes())
    checkpoint_lineage_artifact = _checkpoint_lineage_ledger_artifact(
        ledger,
        record,
    )
    checkpoint_bundle_index_artifact = _checkpoint_bundle_index_artifact(record)
    manifest = _training_manifest_for_record(
        plan,
        record,
        lineage_ledger_identity=(
            checkpoint_lineage_artifact.identity
            if checkpoint_lineage_artifact is not None
            else None
        ),
        checkpoint_bundle_index_identity=(
            checkpoint_bundle_index_artifact.identity
            if checkpoint_bundle_index_artifact is not None
            else None
        ),
    )
    selected = next(
        (item for item in record.outputs if item.artifact_id == record.selected_artifact_id),
        None,
    )
    summary = TrainingSafeSummaryV1(
        run_id=record.run.run_id,
        attempt=record.run.attempt,
        outcome=record.run.outcome,
        failure_code=record.run.failure_code,
        resource_observation_status=record.resources.status,
        epochs_completed=record.resources.epochs_completed,
        wall_time_milliseconds=record.resources.wall_time_milliseconds,
        checkpoints_retained=len(record.checkpoints),
        selected_artifact_sha256=selected.blob.sha256 if selected is not None else None,
        replayed=replayed,
    )
    return TrainingExecutionResult(
        record=record,
        manifest=manifest,
        ledger=ledger,
        ledger_artifact=ledger_artifact,
        checkpoint_lineage_artifact=checkpoint_lineage_artifact,
        checkpoint_bundle_index_artifact=checkpoint_bundle_index_artifact,
        safe_summary=summary,
        replayed=replayed,
    )


def _checkpoint_bundle_index_artifact(
    record: TrainingAttemptRecordV1,
) -> TrainingCheckpointArtifact | None:
    references = tuple(
        CheckpointBundleReferenceV1(
            checkpoint_artifact_id=item.artifact_id,
            bundle=item.resume_bundle,
        )
        for item in record.checkpoints
        if item.resume_bundle is not None
    )
    if not references:
        return None
    return freeze_training_checkpoint_bundle_index(
        TrainingCheckpointBundleIndexV1(checkpoints=references)
    )


def _checkpoint_lineage_ledger_artifact(
    ledger: TrainingRunLedgerV1,
    record: TrainingAttemptRecordV1,
) -> TrainingLedgerArtifact | None:
    """Freeze the stable same-run prefix that proves prior-checkpoint selection."""

    if record.selected_checkpoint_source_attempt is None:
        return None
    lineage_attempts = tuple(
        item
        for item in ledger.attempts
        if item.run.run_id == record.run.run_id and item.run.attempt <= record.run.attempt
    )
    if not lineage_attempts or lineage_attempts[-1] != record:
        raise TrainingHarnessError(
            "checkpoint lineage cannot be reconstructed from the training ledger"
        )
    lineage = TrainingRunLedgerV1(
        plan=ledger.plan,
        attempts=lineage_attempts,
    )
    return _ledger_artifact(lineage.canonical_bytes())


__all__ = [
    "MAX_TRAINING_ARTIFACT_BYTES",
    "MAX_TRAINING_ATTEMPTS_PER_RUN",
    "MAX_TRAINING_CHECKPOINTS",
    "MAX_TRAINING_LEDGER_ATTEMPTS",
    "MAX_TRAINING_LEDGER_BYTES",
    "MAX_TRAINING_PARAMETERS",
    "MAX_TRAINING_PLAN_RUNS",
    "TRAINING_HARNESS_SCHEMA_VERSION",
    "CheckpointContinuationPolicyV1",
    "CheckpointMeasurementV1",
    "CheckpointMetricDirection",
    "CheckpointSelectionRuleV1",
    "CheckpointTieBreaker",
    "DevelopmentCalibrationBinV1",
    "DevelopmentGateMarginCellV1",
    "DevelopmentGateMarginResult",
    "DevelopmentGateMetric",
    "DevelopmentGateObservationV1",
    "DevelopmentTaskGateThresholdV1",
    "DevelopmentValidationGateMarginV1",
    "MacMpsSmokeDefinitionV1",
    "NetworkAccessDenied",
    "NetworkDenyGuard",
    "NetworkIsolationMode",
    "PlannedTrainingRunV1",
    "ResourceObservationStatus",
    "ResumeCheckpointV1",
    "RetryMode",
    "TrainerBackend",
    "TrainerBoundaryV1",
    "TrainerReceiptBundle",
    "TrainerReceiptV1",
    "TrainingArtifact",
    "TrainingAttemptRecordV1",
    "TrainingAttemptRequestV1",
    "TrainingExecutionResult",
    "TrainingHarnessError",
    "TrainingLedgerArtifact",
    "TrainingParameterV1",
    "TrainingPlanOutcome",
    "TrainingPlanReportV1",
    "TrainingPlanResult",
    "TrainingPlanRunSummaryV1",
    "TrainingPlanV1",
    "TrainingPurpose",
    "TrainingResourceObservationV1",
    "TrainingRunBoundsV1",
    "TrainingRunLedgerV1",
    "TrainingSafeSummaryV1",
    "UnsupportedTrainingHarnessVersion",
    "admit_training_receipt",
    "build_development_validation_gate_margin",
    "build_training_run_manifest",
    "development_task_gate_thresholds",
    "empty_training_ledger",
    "execute_training_attempt",
    "freeze_trainer_receipt",
    "freeze_training_plan",
    "load_development_validation_gate_margin",
    "load_trainer_receipt",
    "load_training_ledger",
    "load_training_plan_report",
    "mac_mps_smoke_definition",
    "plan_training_attempt",
    "summarize_training_plan",
]
