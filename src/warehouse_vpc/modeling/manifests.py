"""Immutable, content-addressed manifests for Phase 4 model development."""

from __future__ import annotations

import hmac
from collections.abc import Callable, Mapping
from enum import StrEnum
from types import MappingProxyType
from typing import Annotated, Literal, cast

from pydantic import (
    Field,
    Strict,
    StrictBool,
    StringConstraints,
    TypeAdapter,
    field_validator,
    model_validator,
)

from warehouse_vpc.contracts.canonical import JsonValue, canonical_bytes, canonical_sha256
from warehouse_vpc.contracts.envelope import Sha256Digest
from warehouse_vpc.contracts.model import ContractModel
from warehouse_vpc.contracts.timestamps import UtcDateTime
from warehouse_vpc.modeling.contracts import (
    APPROVED_PRESET_MODEL_TASKS,
    TASK_CLASS_BOUNDARIES,
    ArtifactReference,
    CanonicalClass,
    TrackerResetReason,
    WarehouseModelTask,
)

MODEL_MANIFEST_SCHEMA_VERSION = 1
MAX_MODEL_MANIFEST_COLLECTION_BYTES = 8 * 1024 * 1024

type ManifestToken = Annotated[
    str,
    StringConstraints(
        strict=True,
        min_length=1,
        max_length=128,
        pattern=r"^[a-z][a-z0-9]*(?:[._-][a-z0-9]+)*$",
    ),
]
type ModelContractToken = Annotated[
    str,
    StringConstraints(
        strict=True,
        min_length=1,
        max_length=96,
        pattern=r"^[a-z][a-z0-9]*(?:[._-][a-z0-9]+)*$",
    ),
]
type PresetId = Annotated[
    str,
    StringConstraints(strict=True, pattern=r"^P-[0-9]{2}$"),
]
type BoundedText = Annotated[
    str,
    StringConstraints(
        strict=True,
        min_length=1,
        max_length=256,
        pattern=r"^[^\x00-\x1f\x7f]+$",
    ),
]
type PositiveInt = Annotated[int, Strict(), Field(ge=1, le=(2**53) - 1)]
type ImageDimension = Annotated[int, Strict(), Field(ge=1, le=32_768)]
type NonNegativeInt = Annotated[int, Strict(), Field(ge=0, le=(2**53) - 1)]
type ByteValue = Annotated[int, Strict(), Field(ge=0, le=255)]
type UnitFloat = Annotated[float, Strict(), Field(ge=0.0, le=1.0, allow_inf_nan=False)]
type PositiveFloat = Annotated[float, Strict(), Field(gt=0.0, allow_inf_nan=False)]
type GitCommitDigest = Annotated[
    str,
    StringConstraints(strict=True, pattern=r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$"),
]


class ManifestKind(StrEnum):
    SOURCE_ASSET = "source-asset"
    ONTOLOGY_CONVERSION = "ontology-conversion"
    DATASET = "dataset"
    SPLIT = "split"
    TRAINING_RUN = "training-run"
    EVALUATION_RUN = "evaluation-run"
    TRACKER = "tracker"
    EXPORT_RUN = "export-run"
    MODEL_ARTIFACT = "model-artifact"
    MODEL_PACKAGE_RELEASE = "model-package-release"


class AssetPurpose(StrEnum):
    TRAINING = "TRAINING"
    VALIDATION = "VALIDATION"
    DEVELOPMENT_TEST = "DEVELOPMENT_TEST"
    BLIND_FINAL_TEST = "BLIND_FINAL_TEST"
    GAP_ANALYSIS = "GAP_ANALYSIS"
    BASE_MODEL = "BASE_MODEL"


class SourceAssetRole(StrEnum):
    MEDIA = "MEDIA"
    ANNOTATIONS = "ANNOTATIONS"
    ARCHIVE = "ARCHIVE"
    BASE_MODEL = "BASE_MODEL"
    SUPPORTING_METADATA = "SUPPORTING_METADATA"


class MappingDisposition(StrEnum):
    CANONICAL = "CANONICAL"
    UNMAPPED = "UNMAPPED"
    DROPPED = "DROPPED"


class DatasetPartition(StrEnum):
    TRAIN = "TRAIN"
    VALIDATION = "VALIDATION"
    DEVELOPMENT_TEST = "DEVELOPMENT_TEST"
    BLIND_FINAL_TEST = "BLIND_FINAL_TEST"
    GAP_ANALYSIS = "GAP_ANALYSIS"


PARTITION_PURPOSES: Mapping[DatasetPartition, AssetPurpose] = MappingProxyType(
    {
        DatasetPartition.TRAIN: AssetPurpose.TRAINING,
        DatasetPartition.VALIDATION: AssetPurpose.VALIDATION,
        DatasetPartition.DEVELOPMENT_TEST: AssetPurpose.DEVELOPMENT_TEST,
        DatasetPartition.BLIND_FINAL_TEST: AssetPurpose.BLIND_FINAL_TEST,
        DatasetPartition.GAP_ANALYSIS: AssetPurpose.GAP_ANALYSIS,
    }
)


class ModelArtifactStage(StrEnum):
    BASE = "BASE"
    CHECKPOINT = "CHECKPOINT"
    TRAINED = "TRAINED"
    EXPORTED = "EXPORTED"


class RunOutcome(StrEnum):
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    ABORTED = "ABORTED"


class ReleaseState(StrEnum):
    CANDIDATE = "CANDIDATE"
    PROMOTED = "PROMOTED"


class ReleaseComponentRole(StrEnum):
    PRIMARY_DETECTOR = "PRIMARY_DETECTOR"
    PPE_SPECIALIST = "PPE_SPECIALIST"
    AUXILIARY_DETECTOR = "AUXILIARY_DETECTOR"


class ColorSpace(StrEnum):
    RGB = "RGB"
    BGR = "BGR"


class ResizeMode(StrEnum):
    LETTERBOX = "LETTERBOX"
    STRETCH = "STRETCH"


class InterpolationMode(StrEnum):
    NEAREST = "NEAREST"
    BILINEAR = "BILINEAR"
    BICUBIC = "BICUBIC"


def _canonicalize_enums[EnumT: StrEnum](
    values: tuple[EnumT, ...], *, label: str
) -> tuple[EnumT, ...]:
    if len(set(values)) != len(values):
        raise ValueError(f"{label} must not contain duplicates")
    return tuple(sorted(values, key=lambda item: item.value))


def _canonicalize_models[ModelT: ContractModel](
    values: tuple[ModelT, ...], *, key: Callable[[ModelT], str], label: str
) -> tuple[ModelT, ...]:
    sorted_values = tuple(sorted(values, key=key))
    keys = [key(item) for item in sorted_values]
    if len(set(keys)) != len(keys):
        raise ValueError(f"{label} must not contain duplicate identities")
    return sorted_values


def _require_reference_kind(
    reference: ManifestReference,
    expected: ManifestKind | frozenset[ManifestKind],
    *,
    label: str,
) -> None:
    allowed = frozenset({expected}) if isinstance(expected, ManifestKind) else expected
    if reference.manifest_kind not in allowed:
        rendered = ", ".join(sorted(item.value for item in allowed))
        raise ValueError(f"{label} must reference manifest kind: {rendered}")


class BlobIdentity(ContractModel):
    """Exact bytes without a filename-as-identity escape hatch."""

    sha256: Sha256Digest
    byte_size: PositiveInt
    media_type: BoundedText


class CanonicalRecordIdentity(ContractModel):
    """Digest and size of a retained canonical JSON configuration or report."""

    sha256: Sha256Digest
    byte_size: PositiveInt


class ManifestReference(ContractModel):
    manifest_kind: ManifestKind
    schema_version: Literal[1] = 1
    manifest_digest: Sha256Digest


class RepositoryState(ContractModel):
    repository_id: ManifestToken
    commit_sha: GitCommitDigest
    dirty: StrictBool
    dirty_diff_sha256: Sha256Digest | None = None

    @model_validator(mode="after")
    def _validate_dirty_state(self) -> RepositoryState:
        if self.dirty != (self.dirty_diff_sha256 is not None):
            raise ValueError("dirty repository state requires exactly one dirty diff digest")
        return self


class DependencyLockIdentity(ContractModel):
    lock_id: ManifestToken
    blob: BlobIdentity


class ExecutionEnvironment(ContractModel):
    python_version: BoundedText
    platform_os: ManifestToken
    platform_architecture: ManifestToken
    accelerator: ManifestToken
    framework_id: ManifestToken
    framework_version: BoundedText
    dependency_locks: tuple[DependencyLockIdentity, ...] = Field(min_length=1, max_length=8)

    @field_validator("dependency_locks")
    @classmethod
    def _sort_locks(
        cls, values: tuple[DependencyLockIdentity, ...]
    ) -> tuple[DependencyLockIdentity, ...]:
        return _canonicalize_models(values, key=lambda item: item.lock_id, label="dependency locks")


class PreprocessingSpec(ContractModel):
    width: ImageDimension
    height: ImageDimension
    color_space: ColorSpace
    resize_mode: ResizeMode
    interpolation: InterpolationMode
    auto_orient: StrictBool
    pixel_scale: PositiveFloat
    channel_mean: tuple[UnitFloat, UnitFloat, UnitFloat]
    channel_std: tuple[PositiveFloat, PositiveFloat, PositiveFloat]
    pad_value: tuple[ByteValue, ByteValue, ByteValue]


class SeedSet(ContractModel):
    python: NonNegativeInt
    numpy: NonNegativeInt
    framework: NonNegativeInt
    data_order: NonNegativeInt


class SourceAssetManifestBody(ContractModel):
    manifest_kind: Literal[ManifestKind.SOURCE_ASSET] = ManifestKind.SOURCE_ASSET
    source_asset_id: ManifestToken
    source_name: BoundedText
    source_version: BoundedText
    source_locator_digest: Sha256Digest
    role: SourceAssetRole
    blob: BlobIdentity
    purposes: tuple[AssetPurpose, ...] = Field(min_length=1, max_length=6)
    approval_reference: ManifestToken

    @field_validator("purposes")
    @classmethod
    def _sort_purposes(cls, values: tuple[AssetPurpose, ...]) -> tuple[AssetPurpose, ...]:
        return _canonicalize_enums(values, label="asset purposes")


class SourceClassMapping(ContractModel):
    source_label: BoundedText
    disposition: MappingDisposition
    canonical_class_id: CanonicalClass | None = None
    reason_code: ManifestToken | None = None

    @model_validator(mode="after")
    def _validate_mapping(self) -> SourceClassMapping:
        if self.disposition is MappingDisposition.CANONICAL:
            if self.canonical_class_id is None or self.reason_code is not None:
                raise ValueError("canonical source mapping requires only a canonical class")
        elif self.canonical_class_id is not None or self.reason_code is None:
            raise ValueError("unmapped or dropped source mapping requires only a reason code")
        return self


class OntologyConversionManifestBody(ContractModel):
    manifest_kind: Literal[ManifestKind.ONTOLOGY_CONVERSION] = ManifestKind.ONTOLOGY_CONVERSION
    conversion_id: ManifestToken
    conversion_version: PositiveInt
    ontology_id: Literal["warehouse-observation"] = "warehouse-observation"
    ontology_version: Literal[1] = 1
    result_schema_version: Literal[1] = 1
    source_namespace: ManifestToken
    source_version: BoundedText
    ontology_contract_sha256: Sha256Digest
    converter_source_sha256: Sha256Digest
    class_mappings: tuple[SourceClassMapping, ...] = Field(min_length=1, max_length=512)

    @field_validator("class_mappings")
    @classmethod
    def _sort_mappings(
        cls, values: tuple[SourceClassMapping, ...]
    ) -> tuple[SourceClassMapping, ...]:
        return _canonicalize_models(
            values, key=lambda item: item.source_label, label="source class mappings"
        )


class DatasetManifestBody(ContractModel):
    manifest_kind: Literal[ManifestKind.DATASET] = ManifestKind.DATASET
    dataset_id: ManifestToken
    dataset_version: PositiveInt
    source_assets: tuple[ManifestReference, ...] = Field(min_length=1, max_length=128)
    conversion: ManifestReference
    canonical_annotations: BlobIdentity
    grouping_record: CanonicalRecordIdentity
    sample_count: PositiveInt
    annotation_count: NonNegativeInt
    purposes: tuple[AssetPurpose, ...] = Field(min_length=1, max_length=5)

    @field_validator("source_assets")
    @classmethod
    def _sort_sources(cls, values: tuple[ManifestReference, ...]) -> tuple[ManifestReference, ...]:
        for value in values:
            _require_reference_kind(value, ManifestKind.SOURCE_ASSET, label="source_assets")
        return _canonicalize_models(
            values,
            key=lambda item: item.manifest_digest,
            label="dataset source assets",
        )

    @field_validator("conversion")
    @classmethod
    def _validate_conversion(cls, value: ManifestReference) -> ManifestReference:
        _require_reference_kind(value, ManifestKind.ONTOLOGY_CONVERSION, label="dataset conversion")
        return value

    @field_validator("purposes")
    @classmethod
    def _sort_purposes(cls, values: tuple[AssetPurpose, ...]) -> tuple[AssetPurpose, ...]:
        return _canonicalize_enums(values, label="dataset purposes")


class SplitPartitionRecord(ContractModel):
    partition: DatasetPartition
    membership: CanonicalRecordIdentity
    sample_count: PositiveInt
    group_count: PositiveInt
    sealed: Literal[True] = True

    @model_validator(mode="after")
    def _validate_counts(self) -> SplitPartitionRecord:
        if self.group_count > self.sample_count:
            raise ValueError("split partition group count cannot exceed sample count")
        return self


class SplitManifestBody(ContractModel):
    manifest_kind: Literal[ManifestKind.SPLIT] = ManifestKind.SPLIT
    split_id: ManifestToken
    split_version: PositiveInt
    dataset: ManifestReference
    policy: CanonicalRecordIdentity
    duplicate_report: CanonicalRecordIdentity
    assignment_seed: NonNegativeInt
    partitions: tuple[SplitPartitionRecord, ...] = Field(min_length=2, max_length=5)

    @field_validator("dataset")
    @classmethod
    def _validate_dataset(cls, value: ManifestReference) -> ManifestReference:
        _require_reference_kind(value, ManifestKind.DATASET, label="split dataset")
        return value

    @field_validator("partitions")
    @classmethod
    def _sort_partitions(
        cls, values: tuple[SplitPartitionRecord, ...]
    ) -> tuple[SplitPartitionRecord, ...]:
        return _canonicalize_models(
            values, key=lambda item: item.partition.value, label="split partitions"
        )


class ArtifactClassBinding(ContractModel):
    output_index: NonNegativeInt
    canonical_class_id: CanonicalClass


class ArtifactTaskCapability(ContractModel):
    task_id: WarehouseModelTask
    class_ids: tuple[CanonicalClass, ...] = Field(min_length=1, max_length=32)

    @field_validator("class_ids")
    @classmethod
    def _sort_classes(cls, values: tuple[CanonicalClass, ...]) -> tuple[CanonicalClass, ...]:
        return _canonicalize_enums(values, label="artifact task classes")

    @model_validator(mode="after")
    def _validate_boundary(self) -> ArtifactTaskCapability:
        if any(class_id not in TASK_CLASS_BOUNDARIES[self.task_id] for class_id in self.class_ids):
            raise ValueError("artifact task capability exceeds its ontology boundary")
        return self


class PipelineIdentity(ContractModel):
    pipeline_id: ModelContractToken
    pipeline_version: PositiveInt
    ontology_id: Literal["warehouse-observation"] = "warehouse-observation"
    ontology_version: Literal[1] = 1
    result_schema_version: Literal[1] = 1
    ontology_contract_sha256: Sha256Digest
    preprocessing: PreprocessingSpec
    class_bindings: tuple[ArtifactClassBinding, ...] = Field(min_length=1, max_length=256)
    task_capabilities: tuple[ArtifactTaskCapability, ...] = Field(min_length=1, max_length=6)

    @field_validator("class_bindings")
    @classmethod
    def _sort_bindings(
        cls, values: tuple[ArtifactClassBinding, ...]
    ) -> tuple[ArtifactClassBinding, ...]:
        ordered = _canonicalize_models(
            values,
            key=lambda item: f"{item.output_index:020d}",
            label="artifact class bindings",
        )
        classes = [item.canonical_class_id for item in ordered]
        if len(set(classes)) != len(classes):
            raise ValueError("artifact class bindings must not repeat a canonical class")
        return ordered

    @field_validator("task_capabilities")
    @classmethod
    def _sort_capabilities(
        cls, values: tuple[ArtifactTaskCapability, ...]
    ) -> tuple[ArtifactTaskCapability, ...]:
        return _canonicalize_models(
            values, key=lambda item: item.task_id.value, label="artifact task capabilities"
        )

    @model_validator(mode="after")
    def _validate_class_support(self) -> PipelineIdentity:
        indices = [item.output_index for item in self.class_bindings]
        if indices != list(range(len(indices))):
            raise ValueError("artifact class bindings must be zero-based and contiguous")
        bound = {item.canonical_class_id for item in self.class_bindings}
        detection_supported = {
            class_id
            for capability in self.task_capabilities
            if capability.task_id is not WarehouseModelTask.PROCESS_LOCAL_TRACKING
            for class_id in capability.class_ids
        }
        if bound != detection_supported:
            raise ValueError("artifact class bindings must equal its non-tracking task support")
        tracking = next(
            (
                item
                for item in self.task_capabilities
                if item.task_id is WarehouseModelTask.PROCESS_LOCAL_TRACKING
            ),
            None,
        )
        if tracking is not None and not set(tracking.class_ids).issubset(bound):
            raise ValueError("artifact tracking support must be a subset of bound classes")
        return self


class ProducedArtifact(ContractModel):
    artifact_id: ModelContractToken
    stage: ModelArtifactStage
    blob: BlobIdentity
    artifact_format: ManifestToken
    checkpoint_step: NonNegativeInt | None = None

    @model_validator(mode="after")
    def _validate_checkpoint(self) -> ProducedArtifact:
        if (self.stage is ModelArtifactStage.CHECKPOINT) != (self.checkpoint_step is not None):
            raise ValueError("only checkpoint output requires checkpoint_step")
        if self.stage not in {
            ModelArtifactStage.CHECKPOINT,
            ModelArtifactStage.TRAINED,
            ModelArtifactStage.EXPORTED,
        }:
            raise ValueError("a produced artifact cannot have BASE stage")
        return self


class RunRecord(ContractModel):
    run_id: ManifestToken
    attempt: PositiveInt
    outcome: RunOutcome
    started_at: UtcDateTime
    completed_at: UtcDateTime
    repository: RepositoryState
    environment: ExecutionEnvironment
    configuration: CanonicalRecordIdentity
    failure_code: ManifestToken | None = None

    @model_validator(mode="after")
    def _validate_outcome(self) -> RunRecord:
        if self.completed_at < self.started_at:
            raise ValueError("run completion must not precede its start")
        if (self.outcome is RunOutcome.SUCCEEDED) == (self.failure_code is not None):
            raise ValueError("only failed or aborted runs require a failure code")
        return self


class TrainingCheckpointLineageV1(ContractModel):
    lineage_ledger: CanonicalRecordIdentity
    source_attempt: PositiveInt
    checkpoint_artifact_id: ModelContractToken


class TrainingRunManifestBody(ContractModel):
    manifest_kind: Literal[ManifestKind.TRAINING_RUN] = ManifestKind.TRAINING_RUN
    run: RunRecord
    base_artifact: ManifestReference
    datasets: tuple[ManifestReference, ...] = Field(min_length=1, max_length=32)
    splits: tuple[ManifestReference, ...] = Field(min_length=1, max_length=32)
    conversions: tuple[ManifestReference, ...] = Field(min_length=1, max_length=32)
    consumed_partitions: tuple[DatasetPartition, ...] = Field(min_length=1, max_length=2)
    pipeline: PipelineIdentity
    seeds: SeedSet
    outputs: tuple[ProducedArtifact, ...] = Field(default=(), max_length=256)
    selected_artifact_id: ModelContractToken | None = None
    selected_checkpoint_lineage: TrainingCheckpointLineageV1 | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
    )
    checkpoint_bundle_index: CanonicalRecordIdentity | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
    )

    @field_validator("base_artifact")
    @classmethod
    def _validate_base(cls, value: ManifestReference) -> ManifestReference:
        _require_reference_kind(value, ManifestKind.MODEL_ARTIFACT, label="training base")
        return value

    @field_validator("datasets")
    @classmethod
    def _sort_datasets(cls, values: tuple[ManifestReference, ...]) -> tuple[ManifestReference, ...]:
        for value in values:
            _require_reference_kind(value, ManifestKind.DATASET, label="training dataset")
        return _canonicalize_models(
            values, key=lambda item: item.manifest_digest, label="training datasets"
        )

    @field_validator("splits")
    @classmethod
    def _sort_splits(cls, values: tuple[ManifestReference, ...]) -> tuple[ManifestReference, ...]:
        for value in values:
            _require_reference_kind(value, ManifestKind.SPLIT, label="training split")
        return _canonicalize_models(
            values, key=lambda item: item.manifest_digest, label="training splits"
        )

    @field_validator("conversions")
    @classmethod
    def _sort_conversions(
        cls, values: tuple[ManifestReference, ...]
    ) -> tuple[ManifestReference, ...]:
        for value in values:
            _require_reference_kind(
                value, ManifestKind.ONTOLOGY_CONVERSION, label="training conversion"
            )
        return _canonicalize_models(
            values, key=lambda item: item.manifest_digest, label="training conversions"
        )

    @field_validator("consumed_partitions")
    @classmethod
    def _sort_consumed_partitions(
        cls, values: tuple[DatasetPartition, ...]
    ) -> tuple[DatasetPartition, ...]:
        allowed = {DatasetPartition.TRAIN, DatasetPartition.VALIDATION}
        if DatasetPartition.TRAIN not in values or any(item not in allowed for item in values):
            raise ValueError("training must consume TRAIN and may consume only VALIDATION")
        return _canonicalize_enums(values, label="training consumed partitions")

    @field_validator("outputs")
    @classmethod
    def _sort_outputs(cls, values: tuple[ProducedArtifact, ...]) -> tuple[ProducedArtifact, ...]:
        if any(item.stage is ModelArtifactStage.EXPORTED for item in values):
            raise ValueError("training outputs cannot have EXPORTED stage")
        return _canonicalize_models(
            values, key=lambda item: item.artifact_id, label="training outputs"
        )

    @model_validator(mode="after")
    def _validate_outputs(self) -> TrainingRunManifestBody:
        output_ids = {item.artifact_id for item in self.outputs}
        if self.run.outcome is RunOutcome.SUCCEEDED:
            if not self.outputs or self.selected_artifact_id not in output_ids:
                raise ValueError("successful training requires a selected produced artifact")
            selected = next(
                item for item in self.outputs if item.artifact_id == self.selected_artifact_id
            )
            if selected.stage is not ModelArtifactStage.TRAINED:
                raise ValueError("successful training must select a TRAINED artifact")
        elif self.selected_artifact_id is not None:
            raise ValueError("unsuccessful training cannot select an artifact")
        if (
            self.selected_checkpoint_lineage is not None
            and self.run.outcome is not RunOutcome.SUCCEEDED
        ):
            raise ValueError("only successful training can bind checkpoint lineage")
        if (
            self.selected_checkpoint_lineage is not None
            and self.selected_checkpoint_lineage.source_attempt >= self.run.attempt
        ):
            raise ValueError("training checkpoint lineage must name an earlier attempt")
        if self.checkpoint_bundle_index is not None and not any(
            item.stage is ModelArtifactStage.CHECKPOINT for item in self.outputs
        ):
            raise ValueError("checkpoint bundle index requires checkpoint outputs")
        return self


class EvaluationRunManifestBody(ContractModel):
    manifest_kind: Literal[ManifestKind.EVALUATION_RUN] = ManifestKind.EVALUATION_RUN
    run: RunRecord
    model_artifact: ManifestReference
    dataset: ManifestReference
    split: ManifestReference
    conversion: ManifestReference
    partitions: tuple[DatasetPartition, ...] = Field(min_length=1, max_length=5)
    predictions: BlobIdentity | None = None
    report: BlobIdentity | None = None

    @field_validator("model_artifact")
    @classmethod
    def _validate_artifact(cls, value: ManifestReference) -> ManifestReference:
        _require_reference_kind(value, ManifestKind.MODEL_ARTIFACT, label="evaluation model")
        return value

    @field_validator("dataset")
    @classmethod
    def _validate_dataset(cls, value: ManifestReference) -> ManifestReference:
        _require_reference_kind(value, ManifestKind.DATASET, label="evaluation dataset")
        return value

    @field_validator("split")
    @classmethod
    def _validate_split(cls, value: ManifestReference) -> ManifestReference:
        _require_reference_kind(value, ManifestKind.SPLIT, label="evaluation split")
        return value

    @field_validator("conversion")
    @classmethod
    def _validate_conversion(cls, value: ManifestReference) -> ManifestReference:
        _require_reference_kind(
            value, ManifestKind.ONTOLOGY_CONVERSION, label="evaluation conversion"
        )
        return value

    @field_validator("partitions")
    @classmethod
    def _sort_partitions(cls, values: tuple[DatasetPartition, ...]) -> tuple[DatasetPartition, ...]:
        return _canonicalize_enums(values, label="evaluation partitions")

    @model_validator(mode="after")
    def _validate_outputs(self) -> EvaluationRunManifestBody:
        present = self.predictions is not None and self.report is not None
        if self.run.outcome is RunOutcome.SUCCEEDED and not present:
            raise ValueError("successful evaluation requires predictions and report")
        return self


class TrackerManifestBody(ContractModel):
    manifest_kind: Literal[ManifestKind.TRACKER] = ManifestKind.TRACKER
    tracker_id: ManifestToken
    tracker_version: PositiveInt
    algorithm: ManifestToken
    implementation_version: BoundedText
    repository: RepositoryState
    environment: ExecutionEnvironment
    configuration: CanonicalRecordIdentity
    reidentification_enabled: Literal[False] = False
    supported_classes: tuple[CanonicalClass, ...] = Field(min_length=1, max_length=32)
    reset_reasons: tuple[TrackerResetReason, ...] = Field(min_length=1, max_length=5)
    ontology_id: Literal["warehouse-observation"] = "warehouse-observation"
    ontology_version: Literal[1] = 1
    result_schema_version: Literal[1] = 1
    ontology_contract_sha256: Sha256Digest

    @field_validator("supported_classes")
    @classmethod
    def _sort_classes(cls, values: tuple[CanonicalClass, ...]) -> tuple[CanonicalClass, ...]:
        allowed = TASK_CLASS_BOUNDARIES[WarehouseModelTask.PROCESS_LOCAL_TRACKING]
        if any(item not in allowed for item in values):
            raise ValueError("tracker class exceeds the process-local tracking boundary")
        return _canonicalize_enums(values, label="tracker supported classes")

    @field_validator("reset_reasons")
    @classmethod
    def _sort_reasons(
        cls, values: tuple[TrackerResetReason, ...]
    ) -> tuple[TrackerResetReason, ...]:
        return _canonicalize_enums(values, label="tracker reset reasons")


class ExportRunManifestBody(ContractModel):
    manifest_kind: Literal[ManifestKind.EXPORT_RUN] = ManifestKind.EXPORT_RUN
    run: RunRecord
    input_artifact: ManifestReference
    target_runtime_id: ManifestToken
    target_runtime_version: BoundedText
    target_os: ManifestToken
    target_architecture: ManifestToken
    outputs: tuple[ProducedArtifact, ...] = Field(default=(), max_length=16)
    equivalence_report: BlobIdentity | None = None

    @field_validator("input_artifact")
    @classmethod
    def _validate_artifact(cls, value: ManifestReference) -> ManifestReference:
        _require_reference_kind(value, ManifestKind.MODEL_ARTIFACT, label="export input")
        return value

    @field_validator("outputs")
    @classmethod
    def _sort_outputs(cls, values: tuple[ProducedArtifact, ...]) -> tuple[ProducedArtifact, ...]:
        if any(item.stage is not ModelArtifactStage.EXPORTED for item in values):
            raise ValueError("export outputs must have EXPORTED stage")
        return _canonicalize_models(
            values, key=lambda item: item.artifact_id, label="export outputs"
        )

    @model_validator(mode="after")
    def _validate_outputs(self) -> ExportRunManifestBody:
        complete = bool(self.outputs) and self.equivalence_report is not None
        if self.run.outcome is RunOutcome.SUCCEEDED and not complete:
            raise ValueError("successful export requires output and equivalence report")
        return self


class ModelArtifactManifestBody(ContractModel):
    manifest_kind: Literal[ManifestKind.MODEL_ARTIFACT] = ManifestKind.MODEL_ARTIFACT
    artifact_id: ModelContractToken
    stage: ModelArtifactStage
    architecture: ManifestToken
    artifact_format: ManifestToken
    blob: BlobIdentity
    pipeline: PipelineIdentity | None = None
    conversions: tuple[ManifestReference, ...] = Field(default=(), max_length=32)
    source_asset: ManifestReference | None = None
    producer_run: ManifestReference | None = None

    @field_validator("conversions")
    @classmethod
    def _sort_conversions(
        cls, values: tuple[ManifestReference, ...]
    ) -> tuple[ManifestReference, ...]:
        for value in values:
            _require_reference_kind(
                value, ManifestKind.ONTOLOGY_CONVERSION, label="artifact conversion"
            )
        return _canonicalize_models(
            values, key=lambda item: item.manifest_digest, label="artifact conversions"
        )

    @model_validator(mode="after")
    def _validate_provenance(self) -> ModelArtifactManifestBody:
        if self.stage is ModelArtifactStage.BASE:
            if (
                self.source_asset is None
                or self.producer_run is not None
                or self.pipeline is not None
                or self.conversions
            ):
                raise ValueError(
                    "base artifact requires only a source asset and no qualified pipeline"
                )
            _require_reference_kind(
                self.source_asset, ManifestKind.SOURCE_ASSET, label="base artifact source"
            )
        else:
            if (
                self.source_asset is not None
                or self.producer_run is None
                or self.pipeline is None
                or not self.conversions
            ):
                raise ValueError("produced artifact requires a producer, conversions and pipeline")
            expected = (
                ManifestKind.EXPORT_RUN
                if self.stage is ModelArtifactStage.EXPORTED
                else ManifestKind.TRAINING_RUN
            )
            _require_reference_kind(self.producer_run, expected, label="artifact producer")
        return self


class ReleaseComponent(ContractModel):
    role: ReleaseComponentRole
    artifact_manifest: ManifestReference
    artifact_id: ModelContractToken
    artifact_sha256: Sha256Digest
    artifact_byte_size: PositiveInt
    pipeline: PipelineIdentity

    @field_validator("artifact_manifest")
    @classmethod
    def _validate_artifact(cls, value: ManifestReference) -> ManifestReference:
        _require_reference_kind(value, ManifestKind.MODEL_ARTIFACT, label="release component")
        return value


class ModelPackageReleaseManifestBody(ContractModel):
    manifest_kind: Literal[ManifestKind.MODEL_PACKAGE_RELEASE] = ManifestKind.MODEL_PACKAGE_RELEASE
    release_id: ManifestToken
    release_version: PositiveInt
    state: ReleaseState
    created_at: UtcDateTime
    approval_reference: ManifestToken
    repository: RepositoryState
    components: tuple[ReleaseComponent, ...] = Field(min_length=1, max_length=8)
    tracker: ManifestReference
    evaluations: tuple[ManifestReference, ...] = Field(min_length=1, max_length=32)
    exports: tuple[ManifestReference, ...] = Field(min_length=1, max_length=8)
    supported_presets: tuple[PresetId, ...] = Field(min_length=1, max_length=32)
    rollback_release: ManifestReference | None = None
    ontology_id: Literal["warehouse-observation"] = "warehouse-observation"
    ontology_version: Literal[1] = 1
    result_schema_version: Literal[1] = 1

    @field_validator("components")
    @classmethod
    def _sort_components(cls, values: tuple[ReleaseComponent, ...]) -> tuple[ReleaseComponent, ...]:
        return _canonicalize_models(
            values, key=lambda item: item.role.value, label="release components"
        )

    @field_validator("tracker")
    @classmethod
    def _validate_tracker(cls, value: ManifestReference) -> ManifestReference:
        _require_reference_kind(value, ManifestKind.TRACKER, label="release tracker")
        return value

    @field_validator("evaluations")
    @classmethod
    def _sort_evaluations(
        cls, values: tuple[ManifestReference, ...]
    ) -> tuple[ManifestReference, ...]:
        for value in values:
            _require_reference_kind(value, ManifestKind.EVALUATION_RUN, label="release evaluation")
        return _canonicalize_models(
            values, key=lambda item: item.manifest_digest, label="release evaluations"
        )

    @field_validator("exports")
    @classmethod
    def _sort_exports(cls, values: tuple[ManifestReference, ...]) -> tuple[ManifestReference, ...]:
        for value in values:
            _require_reference_kind(value, ManifestKind.EXPORT_RUN, label="release export")
        return _canonicalize_models(
            values, key=lambda item: item.manifest_digest, label="release exports"
        )

    @field_validator("supported_presets")
    @classmethod
    def _sort_presets(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        if len(set(values)) != len(values):
            raise ValueError("release supported presets must not contain duplicates")
        if any(item not in APPROVED_PRESET_MODEL_TASKS for item in values):
            raise ValueError("release contains an unknown approved preset")
        return tuple(sorted(values))

    @field_validator("rollback_release")
    @classmethod
    def _validate_rollback(cls, value: ManifestReference | None) -> ManifestReference | None:
        if value is not None:
            _require_reference_kind(
                value, ManifestKind.MODEL_PACKAGE_RELEASE, label="rollback release"
            )
        return value

    @model_validator(mode="after")
    def _validate_release(self) -> ModelPackageReleaseManifestBody:
        if not any(item.role is ReleaseComponentRole.PRIMARY_DETECTOR for item in self.components):
            raise ValueError("release requires a primary detector component")
        if self.repository.dirty:
            raise ValueError("model-package release cannot bind a dirty repository")
        if self.release_version == 1 and self.rollback_release is not None:
            raise ValueError("first release version cannot declare a rollback release")
        if self.release_version > 1 and self.rollback_release is None:
            raise ValueError("later release version requires an exact rollback release")
        return self


type ManifestBodyV1 = Annotated[
    SourceAssetManifestBody
    | OntologyConversionManifestBody
    | DatasetManifestBody
    | SplitManifestBody
    | TrainingRunManifestBody
    | EvaluationRunManifestBody
    | TrackerManifestBody
    | ExportRunManifestBody
    | ModelArtifactManifestBody
    | ModelPackageReleaseManifestBody,
    Field(discriminator="manifest_kind"),
]

_MANIFEST_BODY_ADAPTER: TypeAdapter[ManifestBodyV1] = TypeAdapter(ManifestBodyV1)


class UnsupportedModelManifestVersion(ValueError):
    """The caller cannot consume the supplied model manifest schema version."""


class ManifestDocumentV1(ContractModel):
    schema_version: Literal[1] = 1
    manifest_digest: Sha256Digest
    body: ManifestBodyV1

    @field_validator("body", mode="before")
    @classmethod
    def _revalidate_model_body(cls, value: object) -> object:
        if isinstance(value, ContractModel):
            return value.model_dump(mode="python")
        return value

    @model_validator(mode="after")
    def _validate_digest(self) -> ManifestDocumentV1:
        expected = canonical_sha256(cast(JsonValue, self.body.model_dump(mode="json")))
        if not hmac.compare_digest(self.manifest_digest, expected):
            raise ValueError("manifest_digest does not match the canonical manifest body")
        return self

    @classmethod
    def create(cls, body: ManifestBodyV1) -> ManifestDocumentV1:
        validated = _MANIFEST_BODY_ADAPTER.validate_python(body.model_dump(mode="python"))
        digest = canonical_sha256(cast(JsonValue, validated.model_dump(mode="json")))
        return cls(manifest_digest=digest, body=validated)

    @property
    def reference(self) -> ManifestReference:
        return ManifestReference(
            manifest_kind=self.body.manifest_kind,
            manifest_digest=self.manifest_digest,
        )

    def canonical_bytes(self) -> bytes:
        return canonical_bytes(cast(JsonValue, self.model_dump(mode="json")))

    @classmethod
    def from_json(cls, raw: bytes | str) -> ManifestDocumentV1:
        from warehouse_vpc.contracts.canonical import parse_json_strict

        value = parse_json_strict(raw)
        schema_version = value.get("schema_version") if isinstance(value, dict) else None
        if (
            isinstance(schema_version, bool)
            or not isinstance(schema_version, int)
            or schema_version != 1
        ):
            raise UnsupportedModelManifestVersion("model manifest schema version is unsupported")
        return cls.model_validate(value)


def _body_references(body: ManifestBodyV1) -> tuple[ManifestReference, ...]:
    if isinstance(body, SourceAssetManifestBody | OntologyConversionManifestBody):
        return ()
    if isinstance(body, DatasetManifestBody):
        return (*body.source_assets, body.conversion)
    if isinstance(body, SplitManifestBody):
        return (body.dataset,)
    if isinstance(body, TrainingRunManifestBody):
        return (body.base_artifact, *body.datasets, *body.splits, *body.conversions)
    if isinstance(body, EvaluationRunManifestBody):
        return (body.model_artifact, body.dataset, body.split, body.conversion)
    if isinstance(body, TrackerManifestBody):
        return ()
    if isinstance(body, ExportRunManifestBody):
        return (body.input_artifact,)
    if isinstance(body, ModelArtifactManifestBody):
        references = list(body.conversions)
        if body.source_asset is not None:
            references.append(body.source_asset)
        if body.producer_run is not None:
            references.append(body.producer_run)
        return tuple(references)
    references = [
        *(item.artifact_manifest for item in body.components),
        body.tracker,
        *body.evaluations,
        *body.exports,
    ]
    if body.rollback_release is not None:
        references.append(body.rollback_release)
    return tuple(references)


def _body_identity(body: ManifestBodyV1) -> tuple[str, str, str]:
    if isinstance(body, SourceAssetManifestBody):
        return (body.manifest_kind.value, body.source_asset_id, body.source_version)
    if isinstance(body, OntologyConversionManifestBody):
        return (body.manifest_kind.value, body.conversion_id, str(body.conversion_version))
    if isinstance(body, DatasetManifestBody):
        return (body.manifest_kind.value, body.dataset_id, str(body.dataset_version))
    if isinstance(body, SplitManifestBody):
        return (body.manifest_kind.value, body.split_id, str(body.split_version))
    if isinstance(body, TrainingRunManifestBody | EvaluationRunManifestBody):
        return (body.manifest_kind.value, body.run.run_id, str(body.run.attempt))
    if isinstance(body, TrackerManifestBody):
        return (body.manifest_kind.value, body.tracker_id, str(body.tracker_version))
    if isinstance(body, ExportRunManifestBody):
        return (body.manifest_kind.value, body.run.run_id, str(body.run.attempt))
    if isinstance(body, ModelArtifactManifestBody):
        return (body.manifest_kind.value, body.artifact_id, "1")
    return (body.manifest_kind.value, body.release_id, str(body.release_version))


class ManifestCollectionV1(ContractModel):
    """One closed, cross-validated manifest graph used for admission/release."""

    schema_version: Literal[1] = 1
    documents: tuple[ManifestDocumentV1, ...] = Field(min_length=1, max_length=512)

    @field_validator("documents", mode="before")
    @classmethod
    def _revalidate_documents(cls, value: object) -> object:
        if isinstance(value, tuple | list):
            return [
                item.model_dump(mode="python") if isinstance(item, ManifestDocumentV1) else item
                for item in value
            ]
        return value

    @field_validator("documents")
    @classmethod
    def _sort_documents(
        cls, values: tuple[ManifestDocumentV1, ...]
    ) -> tuple[ManifestDocumentV1, ...]:
        return _canonicalize_models(
            values,
            key=lambda item: f"{item.body.manifest_kind.value}\x00{item.manifest_digest}",
            label="manifest documents",
        )

    @model_validator(mode="after")
    def _validate_graph(self) -> ManifestCollectionV1:
        by_reference = {
            (item.body.manifest_kind, item.manifest_digest): item for item in self.documents
        }
        identities = [_body_identity(item.body) for item in self.documents]
        if len(set(identities)) != len(identities):
            raise ValueError("manifest graph contains a semantic identity collision")
        pipelines: dict[tuple[str, int], PipelineIdentity] = {}
        for document in self.documents:
            body = document.body
            candidates: tuple[PipelineIdentity, ...]
            if (
                isinstance(body, TrainingRunManifestBody | ModelArtifactManifestBody)
                and body.pipeline is not None
            ):
                candidates = (body.pipeline,)
            elif isinstance(body, ModelPackageReleaseManifestBody):
                candidates = tuple(item.pipeline for item in body.components)
            else:
                candidates = ()
            for pipeline in candidates:
                key = (pipeline.pipeline_id, pipeline.pipeline_version)
                previous = pipelines.setdefault(key, pipeline)
                if previous != pipeline:
                    raise ValueError("pipeline ID/version has conflicting immutable content")
        for document in self.documents:
            for reference in _body_references(document.body):
                if (reference.manifest_kind, reference.manifest_digest) not in by_reference:
                    raise ValueError("manifest graph contains a missing referenced component")
        for document in self.documents:
            self._validate_document_links(document, by_reference)
        return self

    @staticmethod
    def _resolve_from(
        reference: ManifestReference,
        documents: Mapping[tuple[ManifestKind, str], ManifestDocumentV1],
    ) -> ManifestDocumentV1:
        return documents[(reference.manifest_kind, reference.manifest_digest)]

    @classmethod
    def _validate_document_links(
        cls,
        document: ManifestDocumentV1,
        documents: Mapping[tuple[ManifestKind, str], ManifestDocumentV1],
    ) -> None:
        body = document.body
        if isinstance(body, DatasetManifestBody):
            cls._validate_dataset_links(body, documents)
        elif isinstance(body, SplitManifestBody):
            dataset = cls._resolve_from(body.dataset, documents).body
            assert isinstance(dataset, DatasetManifestBody)
            if sum(item.sample_count for item in body.partitions) != dataset.sample_count:
                raise ValueError("split partition counts must equal the dataset sample count")
            partition_purposes = {PARTITION_PURPOSES[item.partition] for item in body.partitions}
            if not partition_purposes.issubset(set(dataset.purposes)):
                raise ValueError("split partition is outside the dataset's admitted purposes")
        elif isinstance(body, TrainingRunManifestBody):
            cls._validate_training_links(body, documents)
        elif isinstance(body, EvaluationRunManifestBody):
            cls._validate_evaluation_links(body, documents)
        elif isinstance(body, ExportRunManifestBody):
            artifact = cls._resolve_from(body.input_artifact, documents).body
            assert isinstance(artifact, ModelArtifactManifestBody)
            if artifact.stage is not ModelArtifactStage.TRAINED:
                raise ValueError("export input must be a selected TRAINED artifact")
            assert artifact.producer_run is not None
            training = cls._resolve_from(artifact.producer_run, documents).body
            assert isinstance(training, TrainingRunManifestBody)
            if body.run.started_at < training.run.completed_at:
                raise ValueError("export cannot start before artifact training completed")
        elif isinstance(body, ModelArtifactManifestBody):
            cls._validate_artifact_links(body, documents)
        elif isinstance(body, ModelPackageReleaseManifestBody):
            cls._validate_release_links(document, body, documents)

    @classmethod
    def _validate_dataset_links(
        cls,
        body: DatasetManifestBody,
        documents: Mapping[tuple[ManifestKind, str], ManifestDocumentV1],
    ) -> None:
        purposes: set[AssetPurpose] = set()
        for reference in body.source_assets:
            source = cls._resolve_from(reference, documents).body
            assert isinstance(source, SourceAssetManifestBody)
            purposes.update(source.purposes)
        if not set(body.purposes).issubset(purposes):
            raise ValueError("dataset purpose is not supported by its source assets")
        conversion = cls._resolve_from(body.conversion, documents).body
        assert isinstance(conversion, OntologyConversionManifestBody)

    @classmethod
    def _validate_training_links(
        cls,
        body: TrainingRunManifestBody,
        documents: Mapping[tuple[ManifestKind, str], ManifestDocumentV1],
    ) -> None:
        base = cls._resolve_from(body.base_artifact, documents).body
        assert isinstance(base, ModelArtifactManifestBody)
        if base.stage is not ModelArtifactStage.BASE:
            raise ValueError("training base reference must resolve to a BASE artifact")
        dataset_references = set(body.datasets)
        conversion_references = set(body.conversions)
        dataset_conversions: set[ManifestReference] = set()
        split_datasets: set[ManifestReference] = set()
        for reference in body.datasets:
            dataset = cls._resolve_from(reference, documents).body
            assert isinstance(dataset, DatasetManifestBody)
            if dataset.conversion not in conversion_references:
                raise ValueError("training dataset conversion is absent from the run")
            dataset_conversions.add(dataset.conversion)
        for reference in body.splits:
            split = cls._resolve_from(reference, documents).body
            assert isinstance(split, SplitManifestBody)
            if split.dataset not in dataset_references:
                raise ValueError("training split does not belong to a selected dataset")
            available = {item.partition for item in split.partitions}
            if not set(body.consumed_partitions).issubset(available):
                raise ValueError("training requests a partition absent from its split")
            split_datasets.add(split.dataset)
        if split_datasets != dataset_references or len(body.splits) != len(body.datasets):
            raise ValueError("every training dataset requires exactly one selected split")
        if dataset_conversions != conversion_references:
            raise ValueError("training conversions must exactly match selected datasets")
        for reference in body.conversions:
            conversion = cls._resolve_from(reference, documents).body
            assert isinstance(conversion, OntologyConversionManifestBody)
            if conversion.ontology_contract_sha256 != body.pipeline.ontology_contract_sha256:
                raise ValueError("training conversion and pipeline ontology contracts disagree")

    @classmethod
    def _validate_evaluation_links(
        cls,
        body: EvaluationRunManifestBody,
        documents: Mapping[tuple[ManifestKind, str], ManifestDocumentV1],
    ) -> None:
        artifact = cls._resolve_from(body.model_artifact, documents).body
        dataset = cls._resolve_from(body.dataset, documents).body
        split = cls._resolve_from(body.split, documents).body
        assert isinstance(artifact, ModelArtifactManifestBody)
        assert isinstance(dataset, DatasetManifestBody)
        assert isinstance(split, SplitManifestBody)
        if split.dataset != body.dataset or dataset.conversion != body.conversion:
            raise ValueError("evaluation dataset, split and conversion references disagree")
        available = {item.partition for item in split.partitions}
        if not set(body.partitions).issubset(available):
            raise ValueError("evaluation requests a partition absent from its split")
        if body.conversion not in artifact.conversions:
            raise ValueError("evaluation artifact and dataset conversion disagree")
        assert artifact.producer_run is not None
        producer = cls._resolve_from(artifact.producer_run, documents).body
        if isinstance(producer, TrainingRunManifestBody) and (
            body.run.started_at < producer.run.completed_at
        ):
            raise ValueError("evaluation cannot start before artifact training completed")

    @classmethod
    def _validate_artifact_links(
        cls,
        body: ModelArtifactManifestBody,
        documents: Mapping[tuple[ManifestKind, str], ManifestDocumentV1],
    ) -> None:
        if body.stage is ModelArtifactStage.BASE:
            assert body.source_asset is not None
            source = cls._resolve_from(body.source_asset, documents).body
            assert isinstance(source, SourceAssetManifestBody)
            if (
                source.role is not SourceAssetRole.BASE_MODEL
                or AssetPurpose.BASE_MODEL not in source.purposes
                or source.blob != body.blob
            ):
                raise ValueError("base artifact bytes must match its base-model source asset")
            return
        assert body.producer_run is not None
        producer = cls._resolve_from(body.producer_run, documents).body
        if isinstance(producer, TrainingRunManifestBody | ExportRunManifestBody):
            match = next(
                (item for item in producer.outputs if item.artifact_id == body.artifact_id),
                None,
            )
            if (
                match is None
                or match.stage is not body.stage
                or match.blob != body.blob
                or match.artifact_format != body.artifact_format
            ):
                raise ValueError("artifact bytes do not match its producer run output")
        if isinstance(producer, TrainingRunManifestBody):
            if body.pipeline != producer.pipeline or body.conversions != producer.conversions:
                raise ValueError("trained artifact contract disagrees with its training run")
            base = cls._resolve_from(producer.base_artifact, documents).body
            assert isinstance(base, ModelArtifactManifestBody)
            if body.architecture != base.architecture:
                raise ValueError("trained artifact architecture disagrees with its base artifact")
            if body.stage is ModelArtifactStage.TRAINED and (
                producer.run.outcome is not RunOutcome.SUCCEEDED
                or producer.selected_artifact_id != body.artifact_id
            ):
                raise ValueError("trained artifact is not the successful selected run output")
        elif isinstance(producer, ExportRunManifestBody):
            input_artifact = cls._resolve_from(producer.input_artifact, documents).body
            assert isinstance(input_artifact, ModelArtifactManifestBody)
            if (
                body.pipeline != input_artifact.pipeline
                or body.conversions != input_artifact.conversions
                or body.architecture != input_artifact.architecture
            ):
                raise ValueError("exported artifact contract disagrees with its input artifact")
        else:
            raise TypeError("artifact producer has an incompatible manifest kind")

    @classmethod
    def _validate_release_links(
        cls,
        document: ManifestDocumentV1,
        body: ModelPackageReleaseManifestBody,
        documents: Mapping[tuple[ManifestKind, str], ManifestDocumentV1],
    ) -> None:
        tracker = cls._resolve_from(body.tracker, documents).body
        assert isinstance(tracker, TrackerManifestBody)
        if tracker.repository.dirty:
            raise ValueError("release tracker cannot come from a dirty repository")

        export_refs = set(body.exports)
        evaluated_artifacts: set[ManifestReference] = set()
        blind_final_artifacts: set[ManifestReference] = set()
        for reference in body.evaluations:
            evaluation = cls._resolve_from(reference, documents).body
            assert isinstance(evaluation, EvaluationRunManifestBody)
            evaluated_artifacts.add(evaluation.model_artifact)
            if DatasetPartition.BLIND_FINAL_TEST in evaluation.partitions:
                blind_final_artifacts.add(evaluation.model_artifact)
        for component in body.components:
            artifact = cls._resolve_from(component.artifact_manifest, documents).body
            assert isinstance(artifact, ModelArtifactManifestBody)
            if artifact.stage is not ModelArtifactStage.EXPORTED:
                raise ValueError("release components must be exported artifacts")
            if artifact.pipeline is None:
                raise ValueError("release component has no qualified pipeline")
            if (
                component.artifact_id != artifact.artifact_id
                or component.artifact_sha256 != artifact.blob.sha256
                or component.artifact_byte_size != artifact.blob.byte_size
                or component.pipeline != artifact.pipeline
            ):
                raise ValueError("release component disagrees with its artifact manifest")
            assert artifact.producer_run is not None
            if artifact.producer_run not in export_refs:
                raise ValueError("release component producer is absent from qualified exports")
            export = cls._resolve_from(artifact.producer_run, documents).body
            assert isinstance(export, ExportRunManifestBody)
            trained = cls._resolve_from(export.input_artifact, documents).body
            assert isinstance(trained, ModelArtifactManifestBody)
            if trained.stage is not ModelArtifactStage.TRAINED:
                raise ValueError("release export input must be a selected TRAINED artifact")
            assert trained.producer_run is not None
            training = cls._resolve_from(trained.producer_run, documents).body
            assert isinstance(training, TrainingRunManifestBody)
            if training.run.repository.dirty:
                raise ValueError("release cannot include a dirty training lineage")
            if export.input_artifact not in evaluated_artifacts:
                raise ValueError("release component input has no successful evaluation")
            if (
                body.state is ReleaseState.PROMOTED
                and export.input_artifact not in blind_final_artifacts
            ):
                raise ValueError("promoted release component has no blind-final evaluation")

        tracking_classes = {
            class_id
            for component in body.components
            for capability in component.pipeline.task_capabilities
            if capability.task_id is WarehouseModelTask.PROCESS_LOCAL_TRACKING
            for class_id in capability.class_ids
        }
        if not tracking_classes.issubset(set(tracker.supported_classes)):
            raise ValueError("release tracker does not support every declared tracked class")

        component_tasks = {
            capability.task_id
            for component in body.components
            for capability in component.pipeline.task_capabilities
        }
        for preset_id in body.supported_presets:
            if not set(APPROVED_PRESET_MODEL_TASKS[preset_id]).issubset(component_tasks):
                raise ValueError("release components do not support a declared preset")
        ontology_contracts = {
            component.pipeline.ontology_contract_sha256 for component in body.components
        }
        ontology_contracts.add(tracker.ontology_contract_sha256)
        if len(ontology_contracts) != 1:
            raise ValueError("release components and tracker disagree on the ontology contract")
        for reference in (*body.evaluations, *body.exports):
            run_body = cls._resolve_from(reference, documents).body
            assert isinstance(run_body, EvaluationRunManifestBody | ExportRunManifestBody)
            if run_body.run.outcome is not RunOutcome.SUCCEEDED:
                raise ValueError("release cannot reference an unsuccessful run")
            if run_body.run.repository.dirty:
                raise ValueError("release cannot reference a dirty run")
            if body.created_at < run_body.run.completed_at:
                raise ValueError("release cannot predate a qualifying run")

        if body.rollback_release is not None:
            if hmac.compare_digest(body.rollback_release.manifest_digest, document.manifest_digest):
                raise ValueError("release cannot roll back to itself")
            previous = cls._resolve_from(body.rollback_release, documents).body
            assert isinstance(previous, ModelPackageReleaseManifestBody)
            if (
                previous.release_id != body.release_id
                or previous.release_version >= body.release_version
            ):
                raise ValueError("rollback release must be an earlier version of the same release")
            if previous.state is not ReleaseState.PROMOTED:
                raise ValueError("rollback release must be a promoted release")
            if previous.created_at >= body.created_at:
                raise ValueError("rollback release must predate the new release")

    def resolve(self, reference: ManifestReference) -> ManifestDocumentV1:
        for document in self.documents:
            if document.body.manifest_kind is reference.manifest_kind and hmac.compare_digest(
                document.manifest_digest, reference.manifest_digest
            ):
                return document
        raise KeyError("manifest reference is not present in the validated collection")

    @property
    def content_digest(self) -> str:
        return canonical_sha256(
            cast(JsonValue, self.model_dump(mode="json")),
            max_bytes=MAX_MODEL_MANIFEST_COLLECTION_BYTES,
        )

    def canonical_bytes(self) -> bytes:
        return canonical_bytes(
            cast(JsonValue, self.model_dump(mode="json")),
            max_bytes=MAX_MODEL_MANIFEST_COLLECTION_BYTES,
        )


class RuntimeArtifactObservation(ContractModel):
    component_role: ReleaseComponentRole
    artifact_manifest: ManifestReference
    declared_result_artifact: ArtifactReference
    actual_artifact_sha256: Sha256Digest
    actual_artifact_byte_size: PositiveInt

    @field_validator("artifact_manifest")
    @classmethod
    def _validate_artifact_reference(cls, value: ManifestReference) -> ManifestReference:
        _require_reference_kind(
            value, ManifestKind.MODEL_ARTIFACT, label="runtime artifact observation"
        )
        return value


class RuntimeArtifactAdmission(ContractModel):
    release_manifest: ManifestReference
    component_role: ReleaseComponentRole
    artifact_manifest: ManifestReference
    artifact_id: ModelContractToken
    artifact_sha256: Sha256Digest
    pipeline_id: ModelContractToken
    pipeline_version: PositiveInt


class RuntimeArtifactAdmissionError(ValueError):
    """An exact runtime artifact cannot be admitted under a release manifest."""


def admit_runtime_artifact(
    collection: ManifestCollectionV1,
    release: ManifestReference,
    observation: RuntimeArtifactObservation,
) -> RuntimeArtifactAdmission:
    """Fail closed unless actual bytes and declared result match one release component."""

    if release.manifest_kind is not ManifestKind.MODEL_PACKAGE_RELEASE:
        raise RuntimeArtifactAdmissionError("runtime release manifest kind is incompatible")
    try:
        release_document = collection.resolve(release)
        artifact_document = collection.resolve(observation.artifact_manifest)
    except KeyError as exc:
        raise RuntimeArtifactAdmissionError("runtime manifest reference is unavailable") from exc
    release_body = release_document.body
    artifact_body = artifact_document.body
    if not isinstance(release_body, ModelPackageReleaseManifestBody) or not isinstance(
        artifact_body, ModelArtifactManifestBody
    ):
        raise RuntimeArtifactAdmissionError("runtime manifest kind is incompatible")
    if release_body.state is not ReleaseState.PROMOTED:
        raise RuntimeArtifactAdmissionError("runtime release is not promoted")
    component = next(
        (item for item in release_body.components if item.role is observation.component_role),
        None,
    )
    if component is None or component.artifact_manifest != observation.artifact_manifest:
        raise RuntimeArtifactAdmissionError("runtime artifact is absent from the release")
    if artifact_body.pipeline is None:
        raise RuntimeArtifactAdmissionError("runtime artifact has no qualified pipeline")
    pipeline = artifact_body.pipeline
    declared = observation.declared_result_artifact
    matches = (
        hmac.compare_digest(observation.actual_artifact_sha256, artifact_body.blob.sha256)
        and observation.actual_artifact_byte_size == artifact_body.blob.byte_size
        and hmac.compare_digest(declared.artifact_sha256, observation.actual_artifact_sha256)
        and declared.artifact_id == artifact_body.artifact_id
        and declared.pipeline_id == pipeline.pipeline_id
        and declared.pipeline_version == pipeline.pipeline_version
        and declared.ontology_id == pipeline.ontology_id
        and declared.ontology_version == pipeline.ontology_version
        and declared.result_schema_version == pipeline.result_schema_version
    )
    if not matches:
        raise RuntimeArtifactAdmissionError(
            "runtime artifact bytes or pipeline contract do not match the release"
        )
    return RuntimeArtifactAdmission(
        release_manifest=release,
        component_role=component.role,
        artifact_manifest=component.artifact_manifest,
        artifact_id=artifact_body.artifact_id,
        artifact_sha256=artifact_body.blob.sha256,
        pipeline_id=pipeline.pipeline_id,
        pipeline_version=pipeline.pipeline_version,
    )


__all__ = [
    "MAX_MODEL_MANIFEST_COLLECTION_BYTES",
    "MODEL_MANIFEST_SCHEMA_VERSION",
    "PARTITION_PURPOSES",
    "ArtifactClassBinding",
    "ArtifactTaskCapability",
    "AssetPurpose",
    "BlobIdentity",
    "CanonicalRecordIdentity",
    "ColorSpace",
    "DatasetManifestBody",
    "DatasetPartition",
    "DependencyLockIdentity",
    "EvaluationRunManifestBody",
    "ExecutionEnvironment",
    "ExportRunManifestBody",
    "InterpolationMode",
    "ManifestCollectionV1",
    "ManifestDocumentV1",
    "ManifestKind",
    "ManifestReference",
    "MappingDisposition",
    "ModelArtifactManifestBody",
    "ModelArtifactStage",
    "ModelPackageReleaseManifestBody",
    "OntologyConversionManifestBody",
    "PipelineIdentity",
    "PreprocessingSpec",
    "ProducedArtifact",
    "ReleaseComponent",
    "ReleaseComponentRole",
    "ReleaseState",
    "RepositoryState",
    "ResizeMode",
    "RunOutcome",
    "RunRecord",
    "RuntimeArtifactAdmission",
    "RuntimeArtifactAdmissionError",
    "RuntimeArtifactObservation",
    "SeedSet",
    "SourceAssetManifestBody",
    "SourceAssetRole",
    "SourceClassMapping",
    "SplitManifestBody",
    "SplitPartitionRecord",
    "TrackerManifestBody",
    "TrainingCheckpointLineageV1",
    "TrainingRunManifestBody",
    "UnsupportedModelManifestVersion",
    "admit_runtime_artifact",
]
