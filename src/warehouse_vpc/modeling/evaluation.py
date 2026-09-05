"""Deterministic offline model evaluation over framework-neutral predictions."""

from __future__ import annotations

import hashlib
import hmac
import math
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from itertools import pairwise
from statistics import NormalDist
from typing import Annotated, Literal, cast

from pydantic import Field, Strict, StrictBool, StringConstraints, field_validator, model_validator

from warehouse_vpc.contracts.canonical import JsonValue, canonical_bytes, parse_json_strict
from warehouse_vpc.contracts.envelope import Sha256Digest
from warehouse_vpc.contracts.model import ContractModel
from warehouse_vpc.modeling.contracts import (
    PPE_CLASS_BODY_REGIONS,
    TASK_CLASS_BOUNDARIES,
    ArtifactReference,
    BodyRegion,
    CanonicalClass,
    FrameReference,
    LabelStatus,
    ObjectObservation,
    PixelBox,
    TaskResultStatus,
    UncertaintyStatus,
    VisibilityStatus,
    WarehouseModelResultV1,
    WarehouseModelTask,
)
from warehouse_vpc.modeling.manifests import (
    BlobIdentity,
    CanonicalRecordIdentity,
    DatasetPartition,
    EvaluationRunManifestBody,
    ManifestDocumentV1,
    ManifestKind,
    ManifestReference,
    RunOutcome,
    RunRecord,
)

EVALUATION_SCHEMA_VERSION = 1
EVALUATION_METRIC_SUITE_VERSION = 1
MAX_EVALUATION_SAMPLES = 250_000
MAX_EVALUATION_RESULTS = 250_000
MAX_EVALUATION_ATTEMPTS = 256
MAX_EVALUATION_ARTIFACT_BYTES = 512 * 1024 * 1024
_COCO_IOU_THRESHOLDS_BASIS_POINTS = tuple(range(5_000, 9_501, 500))
_DETECTION_TASKS = frozenset(WarehouseModelTask) - {WarehouseModelTask.PROCESS_LOCAL_TRACKING}
_ABSTRACT_CLASSES = frozenset({CanonicalClass.PPE_ITEM, CanonicalClass.OBSTRUCTION_OBJECT})

type EvaluationToken = Annotated[
    str,
    StringConstraints(
        strict=True,
        min_length=1,
        max_length=128,
        pattern=r"^[a-z][a-z0-9]*(?:[._-][a-z0-9]+)*$",
    ),
]
type SliceToken = Annotated[
    str,
    StringConstraints(
        strict=True,
        min_length=1,
        max_length=96,
        pattern=r"^[a-z][a-z0-9]*(?:[._-][a-z0-9]+)*$",
    ),
]
type PositiveCount = Annotated[int, Strict(), Field(ge=1, le=(2**53) - 1)]
type NonNegativeCount = Annotated[int, Strict(), Field(ge=0, le=(2**53) - 1)]
type BasisPoints = Annotated[int, Strict(), Field(ge=0, le=10_000)]
type PositiveBasisPoints = Annotated[int, Strict(), Field(ge=1, le=10_000)]
type UnitValue = Annotated[
    float,
    Strict(),
    Field(ge=0.0, le=1.0, allow_inf_nan=False),
]
type NonNegativeValue = Annotated[
    float,
    Strict(),
    Field(ge=0.0, allow_inf_nan=False),
]


class EvaluationError(ValueError):
    """The supplied evaluation boundary cannot produce an honest report."""


class BlindEvaluationAccessError(PermissionError):
    """Blind-final ground truth is unavailable to the developer interface."""


class UnsupportedEvaluationReportVersion(ValueError):
    """The caller cannot consume the supplied evaluation-report version."""


class EvaluationOutcome(StrEnum):
    PASS = "PASS"  # noqa: S105 - evaluation verdict, not a credential
    FAIL = "FAIL"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"


class EvaluationAccessRole(StrEnum):
    DEVELOPER = "DEVELOPER"
    BLIND_FINAL_CUSTODIAN = "BLIND_FINAL_CUSTODIAN"


class ExpectedObservability(StrEnum):
    OBSERVABLE = "OBSERVABLE"
    NOT_OBSERVABLE = "NOT_OBSERVABLE"


class IntegrityFindingKind(StrEnum):
    SPLIT_CONTAMINATION = "SPLIT_CONTAMINATION"
    DUPLICATE_LEAKAGE = "DUPLICATE_LEAKAGE"
    MANIFEST_MISMATCH = "MANIFEST_MISMATCH"
    GROUND_TRUTH_INVALID = "GROUND_TRUTH_INVALID"


class ExclusionReason(StrEnum):
    AMBIGUOUS_LABEL = "AMBIGUOUS_LABEL"
    HIDDEN_LABEL = "HIDDEN_LABEL"
    IGNORED_REGION = "IGNORED_REGION"
    INCOMPLETE_GROUND_TRUTH = "INCOMPLETE_GROUND_TRUTH"
    NOT_OBSERVABLE = "NOT_OBSERVABLE"
    OUTSIDE_APPROVED_TASK = "OUTSIDE_APPROVED_TASK"


class ScopeKind(StrEnum):
    ALL = "ALL"
    CLASS = "CLASS"
    SOURCE = "SOURCE"
    SLICE = "SLICE"


class MetricId(StrEnum):
    DIAGNOSTIC_INTERPOLATED_BOX_MAP_50_95 = "DIAGNOSTIC_INTERPOLATED_BOX_MAP_50_95"
    PRECISION = "PRECISION"
    RECALL = "RECALL"
    F1 = "F1"
    FALSE_POSITIVES_PER_FRAME = "FALSE_POSITIVES_PER_FRAME"
    DUPLICATE_PREDICTION_RATE = "DUPLICATE_PREDICTION_RATE"
    WRONG_CLASS_PREDICTION_RATE = "WRONG_CLASS_PREDICTION_RATE"
    LOCALIZATION_FAILURE_RATE = "LOCALIZATION_FAILURE_RATE"
    CALIBRATION_ECE = "CALIBRATION_ECE"
    DECISION_COVERAGE = "DECISION_COVERAGE"
    DECIDED_ERROR_RISK = "DECIDED_ERROR_RISK"
    ABSTENTION_RATE = "ABSTENTION_RATE"
    UNSAFE_DECISION_RATE = "UNSAFE_DECISION_RATE"
    PPE_ASSOCIATION_PRECISION = "PPE_ASSOCIATION_PRECISION"
    PPE_ASSOCIATION_RECALL = "PPE_ASSOCIATION_RECALL"
    PPE_VISIBILITY_ACCURACY = "PPE_VISIBILITY_ACCURACY"
    PPE_FALSE_VISIBLE_RATE = "PPE_FALSE_VISIBLE_RATE"
    PPE_FALSE_NOT_OBSERVABLE_RATE = "PPE_FALSE_NOT_OBSERVABLE_RATE"
    OBJECT_CANDIDATE_RESOLUTION_RATE = "OBJECT_CANDIDATE_RESOLUTION_RATE"
    OBJECT_CANDIDATE_ABSTENTION_RATE = "OBJECT_CANDIDATE_ABSTENTION_RATE"
    TRACK_ASSOCIATION_ACCURACY = "TRACK_ASSOCIATION_ACCURACY"
    TRACK_ID_SWITCH_RATE = "TRACK_ID_SWITCH_RATE"
    TRACK_FRAGMENTATIONS_PER_TRACK = "TRACK_FRAGMENTATIONS_PER_TRACK"


_HIGHER_IS_BETTER = frozenset(
    {
        MetricId.DIAGNOSTIC_INTERPOLATED_BOX_MAP_50_95,
        MetricId.PRECISION,
        MetricId.RECALL,
        MetricId.F1,
        MetricId.DECISION_COVERAGE,
        MetricId.PPE_ASSOCIATION_PRECISION,
        MetricId.PPE_ASSOCIATION_RECALL,
        MetricId.PPE_VISIBILITY_ACCURACY,
        MetricId.OBJECT_CANDIDATE_RESOLUTION_RATE,
        MetricId.TRACK_ASSOCIATION_ACCURACY,
    }
)


class ErrorKind(StrEnum):
    MISSED_OBJECT = "MISSED_OBJECT"
    FALSE_POSITIVE = "FALSE_POSITIVE"
    DUPLICATE_OBJECT = "DUPLICATE_OBJECT"
    WRONG_CLASS = "WRONG_CLASS"
    LOCALIZATION = "LOCALIZATION"
    PPE_ASSOCIATION_FALSE = "PPE_ASSOCIATION_FALSE"
    PPE_ASSOCIATION_MISSED = "PPE_ASSOCIATION_MISSED"
    PPE_VISIBILITY_FALSE = "PPE_VISIBILITY_FALSE"
    PPE_VISIBILITY_MISMATCH = "PPE_VISIBILITY_MISMATCH"
    PPE_VISIBILITY_MISSED = "PPE_VISIBILITY_MISSED"
    DECIDED_WHEN_NOT_OBSERVABLE = "DECIDED_WHEN_NOT_OBSERVABLE"
    TASK_DECISION_ERROR = "TASK_DECISION_ERROR"


class GateReason(StrEnum):
    THRESHOLD_MET = "THRESHOLD_MET"
    THRESHOLD_BREACHED = "THRESHOLD_BREACHED"
    MISSING_SCOPE = "MISSING_SCOPE"
    MISSING_METRIC = "MISSING_METRIC"
    INSUFFICIENT_GROUPS = "INSUFFICIENT_GROUPS"
    MISSING_DENOMINATOR = "MISSING_DENOMINATOR"
    MISSING_CONFIDENCE_BOUND = "MISSING_CONFIDENCE_BOUND"


class RegressionReason(StrEnum):
    WITHIN_TOLERANCE = "WITHIN_TOLERANCE"
    REGRESSION_EXCEEDED = "REGRESSION_EXCEEDED"
    BASELINE_UNAVAILABLE = "BASELINE_UNAVAILABLE"
    BOUNDARY_NOT_COMPARABLE = "BOUNDARY_NOT_COMPARABLE"
    METRIC_UNAVAILABLE = "METRIC_UNAVAILABLE"
    INSUFFICIENT_GROUPS = "INSUFFICIENT_GROUPS"
    MISSING_CONFIDENCE_BOUND = "MISSING_CONFIDENCE_BOUND"


class ConfidenceMethod(StrEnum):
    NONE = "NONE"
    WILSON_INDEPENDENT_TRIAL = "WILSON_INDEPENDENT_TRIAL"


def _class_task(class_id: CanonicalClass) -> WarehouseModelTask:
    matches = tuple(
        task
        for task, class_ids in TASK_CLASS_BOUNDARIES.items()
        if task in _DETECTION_TASKS and class_id in class_ids
    )
    if len(matches) != 1:
        raise ValueError("canonical evaluation class must belong to one detection task")
    return matches[0]


class EvaluationSubjectV1(ContractModel):
    schema_version: Literal[1] = 1
    model_artifact: ManifestReference
    artifact: ArtifactReference
    dataset: ManifestReference
    split: ManifestReference
    conversion: ManifestReference
    partition: DatasetPartition
    partition_membership: CanonicalRecordIdentity
    duplicate_report: CanonicalRecordIdentity

    @field_validator("schema_version", mode="before")
    @classmethod
    def _require_exact_schema_version(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("evaluation subject version must be an exact integer")
        return value

    @field_validator(
        "model_artifact",
        "artifact",
        "dataset",
        "split",
        "conversion",
        "partition_membership",
        "duplicate_report",
        mode="before",
    )
    @classmethod
    def _revalidate_nested(cls, value: object) -> object:
        if isinstance(value, ContractModel):
            return value.model_dump(mode="python")
        return value

    @model_validator(mode="after")
    def _validate_reference_kinds(self) -> EvaluationSubjectV1:
        expected = {
            "model_artifact": ManifestKind.MODEL_ARTIFACT,
            "dataset": ManifestKind.DATASET,
            "split": ManifestKind.SPLIT,
            "conversion": ManifestKind.ONTOLOGY_CONVERSION,
        }
        for field_name, kind in expected.items():
            reference = cast(ManifestReference, getattr(self, field_name))
            if reference.manifest_kind is not kind:
                raise ValueError(f"evaluation {field_name} has the wrong manifest kind")
        return self


class GroundTruthObject(ContractModel):
    target_id: EvaluationToken
    class_id: CanonicalClass
    box: PixelBox

    @field_validator("box", mode="before")
    @classmethod
    def _revalidate_box(cls, value: object) -> object:
        if isinstance(value, ContractModel):
            return value.model_dump(mode="python")
        return value

    @model_validator(mode="after")
    def _validate_class(self) -> GroundTruthObject:
        if self.class_id in _ABSTRACT_CLASSES:
            raise ValueError("ground truth cannot use an abstract canonical class")
        _class_task(self.class_id)
        return self


class GroundTruthPpeAssociation(ContractModel):
    association_id: EvaluationToken
    person_target_id: EvaluationToken
    item_target_id: EvaluationToken

    @model_validator(mode="after")
    def _validate_distinct_targets(self) -> GroundTruthPpeAssociation:
        if self.person_target_id == self.item_target_id:
            raise ValueError("PPE association targets must be distinct")
        return self


class GroundTruthPersonRegion(ContractModel):
    region_id: EvaluationToken
    person_target_id: EvaluationToken
    region: BodyRegion
    expected_visibility: VisibilityStatus

    @model_validator(mode="after")
    def _require_decidable_truth(self) -> GroundTruthPersonRegion:
        if self.expected_visibility is VisibilityStatus.UNKNOWN:
            raise ValueError("PPE region ground truth cannot be UNKNOWN")
        return self


class TaskObservability(ContractModel):
    task_id: WarehouseModelTask
    expected: ExpectedObservability


class TrackingEvaluationUnit(ContractModel):
    unit_id: EvaluationToken
    independent_group_sha256: Sha256Digest
    source_asset: ManifestReference
    sequence_id: EvaluationToken
    first_frame_index: NonNegativeCount
    last_frame_index: NonNegativeCount
    slice_ids: tuple[SliceToken, ...] = Field(default=(), max_length=32)
    eligible_links: NonNegativeCount
    correct_links: NonNegativeCount
    ground_truth_tracks: NonNegativeCount
    id_switches: NonNegativeCount
    fragmentations: NonNegativeCount
    missed_events_due_to_break: NonNegativeCount = 0
    false_events_due_to_identity: NonNegativeCount = 0
    boundary_count_errors: NonNegativeCount = 0
    reset_state_errors: NonNegativeCount = 0

    @field_validator("source_asset", mode="before")
    @classmethod
    def _revalidate_source(cls, value: object) -> object:
        if isinstance(value, ContractModel):
            return value.model_dump(mode="python")
        return value

    @field_validator("slice_ids")
    @classmethod
    def _sort_slices(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        ordered = tuple(sorted(values))
        if len(set(ordered)) != len(ordered):
            raise ValueError("tracking-unit slice identities must be unique")
        return ordered

    @model_validator(mode="after")
    def _validate_counts(self) -> TrackingEvaluationUnit:
        if self.source_asset.manifest_kind is not ManifestKind.SOURCE_ASSET:
            raise ValueError("tracking units require a source-asset reference")
        if self.last_frame_index <= self.first_frame_index:
            raise ValueError("tracking units require a positive frame span")
        if self.correct_links > self.eligible_links:
            raise ValueError("correct tracking links cannot exceed eligible links")
        if self.fragmentations > 0 and self.ground_truth_tracks == 0:
            raise ValueError("tracking fragmentation requires a ground-truth track")
        return self


class EvaluationSampleV1(ContractModel):
    sample_id: EvaluationToken
    independent_group_sha256: Sha256Digest
    source_asset: ManifestReference
    frame: FrameReference
    slice_ids: tuple[SliceToken, ...] = Field(default=(), max_length=32)
    task_observability: tuple[TaskObservability, ...] = Field(min_length=1, max_length=6)
    objects: tuple[GroundTruthObject, ...] = Field(default=(), max_length=1024)
    ppe_associations: tuple[GroundTruthPpeAssociation, ...] = Field(default=(), max_length=1024)
    person_regions: tuple[GroundTruthPersonRegion, ...] = Field(default=(), max_length=1024)

    @field_validator("source_asset", "frame", mode="before")
    @classmethod
    def _revalidate_nested(cls, value: object) -> object:
        if isinstance(value, ContractModel):
            return value.model_dump(mode="python")
        return value

    @field_validator(
        "task_observability", "objects", "ppe_associations", "person_regions", mode="before"
    )
    @classmethod
    def _revalidate_collections(cls, value: object) -> object:
        if isinstance(value, tuple | list):
            return tuple(
                item.model_dump(mode="python") if isinstance(item, ContractModel) else item
                for item in value
            )
        return value

    @field_validator("slice_ids")
    @classmethod
    def _sort_slices(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        ordered = tuple(sorted(values))
        if len(set(ordered)) != len(ordered):
            raise ValueError("evaluation slice identities must be unique")
        return ordered

    @field_validator("task_observability")
    @classmethod
    def _sort_tasks(cls, values: tuple[TaskObservability, ...]) -> tuple[TaskObservability, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.task_id.value))
        if len({item.task_id for item in ordered}) != len(ordered):
            raise ValueError("task observability must be unique per task")
        return ordered

    @field_validator("objects")
    @classmethod
    def _sort_objects(cls, values: tuple[GroundTruthObject, ...]) -> tuple[GroundTruthObject, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.target_id))
        if len({item.target_id for item in ordered}) != len(ordered):
            raise ValueError("ground-truth target identities must be unique")
        return ordered

    @field_validator("ppe_associations")
    @classmethod
    def _sort_associations(
        cls, values: tuple[GroundTruthPpeAssociation, ...]
    ) -> tuple[GroundTruthPpeAssociation, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.association_id))
        ids = {item.association_id for item in ordered}
        pairs = {(item.person_target_id, item.item_target_id) for item in ordered}
        if len(ids) != len(ordered) or len(pairs) != len(ordered):
            raise ValueError("ground-truth PPE associations must be unique")
        return ordered

    @field_validator("person_regions")
    @classmethod
    def _sort_regions(
        cls, values: tuple[GroundTruthPersonRegion, ...]
    ) -> tuple[GroundTruthPersonRegion, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.region_id))
        ids = {item.region_id for item in ordered}
        pairs = {(item.person_target_id, item.region) for item in ordered}
        if len(ids) != len(ordered) or len(pairs) != len(ordered):
            raise ValueError("ground-truth person regions must be unique")
        return ordered

    @model_validator(mode="after")
    def _validate_sample(self) -> EvaluationSampleV1:
        if self.source_asset.manifest_kind is not ManifestKind.SOURCE_ASSET:
            raise ValueError("evaluation samples require a source-asset reference")
        if any(
            item.box.x2 > self.frame.width or item.box.y2 > self.frame.height
            for item in self.objects
        ):
            raise ValueError("ground-truth box must remain inside the frame")
        by_id = {item.target_id: item for item in self.objects}
        regions: dict[tuple[str, BodyRegion], GroundTruthPersonRegion] = {}
        for region in self.person_regions:
            person = by_id.get(region.person_target_id)
            if person is None or person.class_id is not CanonicalClass.PERSON:
                raise ValueError("PPE region ground truth must reference a person target")
            regions[(region.person_target_id, region.region)] = region
        for association in self.ppe_associations:
            person = by_id.get(association.person_target_id)
            item = by_id.get(association.item_target_id)
            if person is None or person.class_id is not CanonicalClass.PERSON:
                raise ValueError("PPE ground truth must reference a person target")
            if item is None or _class_task(item.class_id) is not WarehouseModelTask.VISIBLE_PPE:
                raise ValueError("PPE ground truth must reference a concrete PPE target")
            expected_region = PPE_CLASS_BODY_REGIONS[item.class_id]
            region_truth = regions.get((association.person_target_id, expected_region))
            if region_truth is None or region_truth.expected_visibility not in {
                VisibilityStatus.VISIBLE,
                VisibilityStatus.PARTIALLY_VISIBLE,
            }:
                raise ValueError("PPE association truth requires an observable person region")
        return self


class EvaluationExclusion(ContractModel):
    sample_id: EvaluationToken
    independent_group_sha256: Sha256Digest
    source_asset: ManifestReference
    reason: ExclusionReason

    @field_validator("source_asset", mode="before")
    @classmethod
    def _revalidate_source(cls, value: object) -> object:
        if isinstance(value, ContractModel):
            return value.model_dump(mode="python")
        return value

    @model_validator(mode="after")
    def _validate_source(self) -> EvaluationExclusion:
        if self.source_asset.manifest_kind is not ManifestKind.SOURCE_ASSET:
            raise ValueError("evaluation exclusions require a source-asset reference")
        return self


class IntegrityFinding(ContractModel):
    finding: IntegrityFindingKind
    affected_sample_count: PositiveCount


class EvaluationCorpusV1(ContractModel):
    schema_version: Literal[1] = 1
    corpus_id: EvaluationToken
    corpus_version: PositiveCount
    subject: EvaluationSubjectV1
    samples: tuple[EvaluationSampleV1, ...] = Field(min_length=1, max_length=MAX_EVALUATION_SAMPLES)
    exclusions: tuple[EvaluationExclusion, ...] = Field(
        default=(), max_length=MAX_EVALUATION_SAMPLES
    )
    integrity_findings: tuple[IntegrityFinding, ...] = Field(default=(), max_length=4)
    tracking_units: tuple[TrackingEvaluationUnit, ...] = Field(
        default=(), max_length=MAX_EVALUATION_SAMPLES
    )

    @field_validator("schema_version", "corpus_version", mode="before")
    @classmethod
    def _require_exact_integer(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("evaluation corpus versions must be exact integers")
        return value

    @field_validator("subject", mode="before")
    @classmethod
    def _revalidate_subject(cls, value: object) -> object:
        if isinstance(value, ContractModel):
            return value.model_dump(mode="python")
        return value

    @field_validator("samples", "exclusions", "integrity_findings", "tracking_units", mode="before")
    @classmethod
    def _revalidate_collections(cls, value: object) -> object:
        if isinstance(value, tuple | list):
            return tuple(
                item.model_dump(mode="python") if isinstance(item, ContractModel) else item
                for item in value
            )
        return value

    @field_validator("samples")
    @classmethod
    def _sort_samples(
        cls, values: tuple[EvaluationSampleV1, ...]
    ) -> tuple[EvaluationSampleV1, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.sample_id))
        if len({item.sample_id for item in ordered}) != len(ordered):
            raise ValueError("evaluation sample identities must be unique")
        frames = {
            (
                item.frame.source_asset_sha256,
                item.frame.sequence_id,
                item.frame.frame_index,
                item.frame.timestamp_ms,
            )
            for item in ordered
        }
        if len(frames) != len(ordered):
            raise ValueError("evaluation frame identities must be unique")
        return ordered

    @field_validator("exclusions")
    @classmethod
    def _sort_exclusions(
        cls, values: tuple[EvaluationExclusion, ...]
    ) -> tuple[EvaluationExclusion, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.sample_id))
        if len({item.sample_id for item in ordered}) != len(ordered):
            raise ValueError("evaluation exclusion identities must be unique")
        return ordered

    @field_validator("integrity_findings")
    @classmethod
    def _sort_findings(cls, values: tuple[IntegrityFinding, ...]) -> tuple[IntegrityFinding, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.finding.value))
        if len({item.finding for item in ordered}) != len(ordered):
            raise ValueError("integrity findings must be unique")
        return ordered

    @field_validator("tracking_units")
    @classmethod
    def _sort_tracking_units(
        cls, values: tuple[TrackingEvaluationUnit, ...]
    ) -> tuple[TrackingEvaluationUnit, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.unit_id))
        if len({item.unit_id for item in ordered}) != len(ordered):
            raise ValueError("tracking evaluation unit identities must be unique")
        by_stream: dict[tuple[ManifestReference, str], list[TrackingEvaluationUnit]] = defaultdict(
            list
        )
        for item in ordered:
            by_stream[(item.source_asset, item.sequence_id)].append(item)
        for units in by_stream.values():
            by_interval = sorted(units, key=lambda item: (item.first_frame_index, item.unit_id))
            for previous, current in pairwise(by_interval):
                if current.first_frame_index <= previous.last_frame_index:
                    raise ValueError("tracking evaluation units must not overlap")
        return ordered

    @model_validator(mode="after")
    def _validate_population(self) -> EvaluationCorpusV1:
        included = {item.sample_id for item in self.samples}
        excluded = {item.sample_id for item in self.exclusions}
        if included.intersection(excluded):
            raise ValueError("an evaluation sample cannot also be excluded")
        for unit in self.tracking_units:
            interval_samples = tuple(
                sample
                for sample in self.samples
                if sample.source_asset == unit.source_asset
                and sample.frame.sequence_id == unit.sequence_id
                and unit.first_frame_index <= sample.frame.frame_index <= unit.last_frame_index
            )
            if not interval_samples:
                raise ValueError(
                    "tracking unit must link to an admitted corpus source, sequence and interval"
                )
            if any(
                sample.independent_group_sha256 != unit.independent_group_sha256
                for sample in interval_samples
            ):
                raise ValueError("tracking unit cannot span independent corpus groups")
            authorized_slices = {
                slice_id for sample in interval_samples for slice_id in sample.slice_ids
            }
            if set(unit.slice_ids) != authorized_slices:
                raise ValueError(
                    "tracking unit slices must exactly match their admitted corpus interval"
                )
        return self


class ClassOperatingPoint(ContractModel):
    class_id: CanonicalClass
    confidence_threshold_basis_points: BasisPoints

    @model_validator(mode="after")
    def _validate_class(self) -> ClassOperatingPoint:
        if self.class_id in _ABSTRACT_CLASSES:
            raise ValueError("an operating point cannot target an abstract class")
        _class_task(self.class_id)
        return self


class MeasurementPolicyV1(ContractModel):
    schema_version: Literal[1] = 1
    policy_id: EvaluationToken
    policy_version: PositiveCount
    metric_suite_id: Literal["warehouse-model-metrics"] = "warehouse-model-metrics"
    metric_suite_version: Literal[1] = 1
    evaluation_implementation_sha256: Sha256Digest
    evaluated_tasks: tuple[WarehouseModelTask, ...] = Field(min_length=1, max_length=6)
    class_operating_points: tuple[ClassOperatingPoint, ...] = Field(min_length=1, max_length=32)
    operating_iou_threshold_basis_points: PositiveBasisPoints
    ap_iou_thresholds_basis_points: tuple[PositiveBasisPoints, ...] = Field(
        default=_COCO_IOU_THRESHOLDS_BASIS_POINTS,
        min_length=10,
        max_length=10,
    )
    ppe_association_threshold_basis_points: BasisPoints
    calibration_bin_count: Annotated[int, Strict(), Field(ge=2, le=100)]
    confidence_level_basis_points: Annotated[int, Strict(), Field(ge=5_001, le=9_999)]
    minimum_exact_repeatability_attempts: PositiveCount

    @field_validator(
        "schema_version",
        "policy_version",
        "metric_suite_version",
        "operating_iou_threshold_basis_points",
        "ppe_association_threshold_basis_points",
        "calibration_bin_count",
        "confidence_level_basis_points",
        "minimum_exact_repeatability_attempts",
        mode="before",
    )
    @classmethod
    def _require_exact_integer(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("measurement policy numbers must be exact integers")
        return value

    @field_validator("evaluated_tasks")
    @classmethod
    def _sort_tasks(cls, values: tuple[WarehouseModelTask, ...]) -> tuple[WarehouseModelTask, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.value))
        if len(set(ordered)) != len(ordered):
            raise ValueError("evaluated tasks must be unique")
        return ordered

    @field_validator("class_operating_points", mode="before")
    @classmethod
    def _revalidate_points(cls, value: object) -> object:
        if isinstance(value, tuple | list):
            return tuple(
                item.model_dump(mode="python") if isinstance(item, ContractModel) else item
                for item in value
            )
        return value

    @field_validator("class_operating_points")
    @classmethod
    def _sort_points(
        cls, values: tuple[ClassOperatingPoint, ...]
    ) -> tuple[ClassOperatingPoint, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.class_id.value))
        if len({item.class_id for item in ordered}) != len(ordered):
            raise ValueError("class operating points must be unique")
        return ordered

    @field_validator("ap_iou_thresholds_basis_points")
    @classmethod
    def _validate_ap_thresholds(cls, values: tuple[int, ...]) -> tuple[int, ...]:
        if values != _COCO_IOU_THRESHOLDS_BASIS_POINTS:
            raise ValueError("AP 50:95 requires the exact 0.50:0.05:0.95 IoU thresholds")
        return values

    @model_validator(mode="after")
    def _validate_task_classes(self) -> MeasurementPolicyV1:
        tasks = set(self.evaluated_tasks)
        class_tasks = {_class_task(item.class_id) for item in self.class_operating_points}
        if not class_tasks.issubset(tasks):
            raise ValueError("class operating points must belong to evaluated tasks")
        missing_detection_tasks = (tasks & _DETECTION_TASKS) - class_tasks
        if missing_detection_tasks:
            raise ValueError("every evaluated detection task requires an operating point")
        if WarehouseModelTask.VISIBLE_PPE in tasks and WarehouseModelTask.PEOPLE not in tasks:
            raise ValueError("PPE association evaluation also requires the people task")
        return self


class MetricGateV1(ContractModel):
    gate_id: EvaluationToken
    scope_key: EvaluationToken
    metric_id: MetricId
    threshold: NonNegativeValue
    minimum_independent_groups: PositiveCount
    require_confidence_bound: StrictBool = False


class RegressionRequirementV1(ContractModel):
    regression_id: EvaluationToken
    scope_key: EvaluationToken
    metric_id: MetricId
    maximum_degradation: NonNegativeValue
    minimum_independent_groups: PositiveCount
    require_confidence_bound: StrictBool = False


class GatePolicyV1(ContractModel):
    schema_version: Literal[1] = 1
    policy_id: EvaluationToken
    policy_version: PositiveCount
    metric_gates: tuple[MetricGateV1, ...] = Field(default=(), max_length=256)
    regression_requirements: tuple[RegressionRequirementV1, ...] = Field(default=(), max_length=256)

    @field_validator("schema_version", "policy_version", mode="before")
    @classmethod
    def _require_exact_integer(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("gate policy versions must be exact integers")
        return value

    @field_validator("metric_gates", "regression_requirements", mode="before")
    @classmethod
    def _revalidate_collections(cls, value: object) -> object:
        if isinstance(value, tuple | list):
            return tuple(
                item.model_dump(mode="python") if isinstance(item, ContractModel) else item
                for item in value
            )
        return value

    @field_validator("metric_gates")
    @classmethod
    def _sort_gates(cls, values: tuple[MetricGateV1, ...]) -> tuple[MetricGateV1, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.gate_id))
        if len({item.gate_id for item in ordered}) != len(ordered):
            raise ValueError("metric gate identities must be unique")
        return ordered

    @field_validator("regression_requirements")
    @classmethod
    def _sort_regressions(
        cls, values: tuple[RegressionRequirementV1, ...]
    ) -> tuple[RegressionRequirementV1, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.regression_id))
        if len({item.regression_id for item in ordered}) != len(ordered):
            raise ValueError("regression requirement identities must be unique")
        return ordered

    @model_validator(mode="after")
    def _require_a_decision(self) -> GatePolicyV1:
        if not self.metric_gates and not self.regression_requirements:
            raise ValueError("an evaluation gate policy requires at least one decision")
        return self


class PredictedSampleResult(ContractModel):
    sample_id: EvaluationToken
    result: WarehouseModelResultV1

    @field_validator("result", mode="before")
    @classmethod
    def _revalidate_result(cls, value: object) -> object:
        if isinstance(value, ContractModel):
            return value.model_dump(mode="python")
        return value


class EvaluationAttemptV1(ContractModel):
    attempt_id: EvaluationToken
    outcome: RunOutcome
    run: RunRecord
    repeatability_group_id: EvaluationToken | None = None
    failure_code: EvaluationToken | None = None
    results: tuple[PredictedSampleResult, ...] = Field(
        default=(), max_length=MAX_EVALUATION_RESULTS
    )

    @field_validator("run", mode="before")
    @classmethod
    def _revalidate_run(cls, value: object) -> object:
        if isinstance(value, ContractModel):
            return value.model_dump(mode="python")
        return value

    @field_validator("results", mode="before")
    @classmethod
    def _revalidate_results(cls, value: object) -> object:
        if isinstance(value, tuple | list):
            return tuple(
                item.model_dump(mode="python") if isinstance(item, ContractModel) else item
                for item in value
            )
        return value

    @field_validator("results")
    @classmethod
    def _sort_results(
        cls, values: tuple[PredictedSampleResult, ...]
    ) -> tuple[PredictedSampleResult, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.sample_id))
        if len({item.sample_id for item in ordered}) != len(ordered):
            raise ValueError("an attempt cannot repeat a sample result")
        return ordered

    @model_validator(mode="after")
    def _validate_outcome(self) -> EvaluationAttemptV1:
        if self.outcome is not self.run.outcome or self.failure_code != self.run.failure_code:
            raise ValueError("evaluation attempt outcome must match its exact run record")
        if self.outcome is RunOutcome.SUCCEEDED:
            if self.failure_code is not None or not self.results:
                raise ValueError("a successful evaluation attempt requires results and no failure")
        elif self.failure_code is None:
            raise ValueError("a failed or aborted evaluation attempt requires a failure code")
        return self


class DetectionCountsV1(ContractModel):
    frame_count: PositiveCount
    independent_group_count: PositiveCount
    ground_truth_count: NonNegativeCount
    ground_truth_independent_group_count: NonNegativeCount
    resolved_prediction_count: NonNegativeCount
    resolved_prediction_independent_group_count: NonNegativeCount
    operating_prediction_count: NonNegativeCount
    operating_prediction_independent_group_count: NonNegativeCount
    true_positive_count: NonNegativeCount
    false_positive_count: NonNegativeCount
    false_negative_count: NonNegativeCount
    duplicate_prediction_count: NonNegativeCount
    wrong_class_prediction_count: NonNegativeCount
    localization_failure_count: NonNegativeCount
    generic_false_positive_count: NonNegativeCount
    unresolved_prediction_count: NonNegativeCount
    out_of_scope_prediction_count: NonNegativeCount
    not_observable_prediction_count: NonNegativeCount
    uncertain_prediction_count: NonNegativeCount
    uncertain_prediction_independent_group_count: NonNegativeCount
    object_candidate_independent_group_count: NonNegativeCount
    f1_independent_group_count: NonNegativeCount

    @model_validator(mode="after")
    def _validate_totals(self) -> DetectionCountsV1:
        if self.true_positive_count + self.false_positive_count != self.operating_prediction_count:
            raise ValueError("operating prediction counts do not balance")
        classified_false = (
            self.duplicate_prediction_count
            + self.wrong_class_prediction_count
            + self.localization_failure_count
            + self.generic_false_positive_count
        )
        if classified_false != self.false_positive_count:
            raise ValueError("false-positive error categories do not balance")
        if self.true_positive_count + self.false_negative_count != self.ground_truth_count:
            raise ValueError("ground-truth detection counts do not balance")
        group_bounds = (
            (self.ground_truth_independent_group_count, self.ground_truth_count),
            (
                self.resolved_prediction_independent_group_count,
                self.resolved_prediction_count,
            ),
            (
                self.operating_prediction_independent_group_count,
                self.operating_prediction_count,
            ),
            (
                self.uncertain_prediction_independent_group_count,
                self.uncertain_prediction_count,
            ),
        )
        if any(
            group_count > self.independent_group_count or group_count > item_count
            for group_count, item_count in group_bounds
        ):
            raise ValueError("detection metric groups exceed their eligible population")
        if self.operating_prediction_count > self.resolved_prediction_count:
            raise ValueError("operating predictions cannot exceed resolved predictions")
        object_candidate_count = self.resolved_prediction_count + self.uncertain_prediction_count
        if (
            self.object_candidate_independent_group_count > self.independent_group_count
            or self.object_candidate_independent_group_count > object_candidate_count
        ):
            raise ValueError("object-candidate groups exceed their eligible population")
        f1_denominator = (
            2 * self.true_positive_count + self.false_positive_count + self.false_negative_count
        )
        if (
            self.f1_independent_group_count > self.independent_group_count
            or self.f1_independent_group_count > f1_denominator
        ):
            raise ValueError("F1 groups exceed their eligible population")
        return self


class DecisionCountsV1(ContractModel):
    independent_group_count: PositiveCount
    case_count: NonNegativeCount
    case_independent_group_count: NonNegativeCount
    observable_case_count: NonNegativeCount
    not_observable_case_count: NonNegativeCount
    decided_count: NonNegativeCount
    decided_independent_group_count: NonNegativeCount
    abstained_count: NonNegativeCount
    decided_error_count: NonNegativeCount
    unsafe_decision_count: NonNegativeCount
    not_observable_independent_group_count: NonNegativeCount

    @model_validator(mode="after")
    def _validate_totals(self) -> DecisionCountsV1:
        if self.observable_case_count + self.not_observable_case_count != self.case_count:
            raise ValueError("task observability counts do not balance")
        if self.decided_count + self.abstained_count != self.case_count:
            raise ValueError("task decision counts do not balance")
        if self.decided_error_count > self.decided_count:
            raise ValueError("decision errors cannot exceed decisions")
        if self.unsafe_decision_count > self.not_observable_case_count:
            raise ValueError("unsafe decisions cannot exceed not-observable cases")
        if (
            self.case_independent_group_count > self.independent_group_count
            or self.case_independent_group_count > self.case_count
            or self.decided_independent_group_count > self.independent_group_count
            or self.decided_independent_group_count > self.decided_count
            or self.not_observable_independent_group_count > self.independent_group_count
            or self.not_observable_independent_group_count > self.not_observable_case_count
        ):
            raise ValueError("decision metric groups exceed their eligible population")
        return self


class AssociationCountsV1(ContractModel):
    independent_group_count: PositiveCount
    ground_truth_count: NonNegativeCount
    ground_truth_independent_group_count: NonNegativeCount
    prediction_count: NonNegativeCount
    prediction_independent_group_count: NonNegativeCount
    true_positive_count: NonNegativeCount
    false_positive_count: NonNegativeCount
    false_negative_count: NonNegativeCount
    abstained_prediction_count: NonNegativeCount

    @model_validator(mode="after")
    def _validate_totals(self) -> AssociationCountsV1:
        if self.true_positive_count + self.false_positive_count != self.prediction_count:
            raise ValueError("association prediction counts do not balance")
        if self.true_positive_count + self.false_negative_count != self.ground_truth_count:
            raise ValueError("association ground-truth counts do not balance")
        if (
            self.ground_truth_independent_group_count > self.independent_group_count
            or self.ground_truth_independent_group_count > self.ground_truth_count
            or self.prediction_independent_group_count > self.independent_group_count
            or self.prediction_independent_group_count > self.prediction_count
        ):
            raise ValueError("association metric groups exceed their eligible population")
        return self


class PpeVisibilityCountsV1(ContractModel):
    independent_group_count: PositiveCount
    ground_truth_count: NonNegativeCount
    ground_truth_independent_group_count: NonNegativeCount
    observable_ground_truth_count: NonNegativeCount
    observable_ground_truth_independent_group_count: NonNegativeCount
    not_observable_ground_truth_count: NonNegativeCount
    not_observable_ground_truth_independent_group_count: NonNegativeCount
    prediction_count: NonNegativeCount
    exact_match_count: NonNegativeCount
    mismatch_count: NonNegativeCount
    missed_count: NonNegativeCount
    false_prediction_count: NonNegativeCount
    false_visible_count: NonNegativeCount
    false_not_observable_count: NonNegativeCount

    @model_validator(mode="after")
    def _validate_totals(self) -> PpeVisibilityCountsV1:
        if (
            self.exact_match_count + self.mismatch_count + self.missed_count
            != self.ground_truth_count
        ):
            raise ValueError("PPE visibility ground-truth counts do not balance")
        if (
            self.exact_match_count + self.mismatch_count + self.false_prediction_count
            != self.prediction_count
        ):
            raise ValueError("PPE visibility prediction counts do not balance")
        if self.false_visible_count > self.mismatch_count:
            raise ValueError("false-visible count cannot exceed visibility mismatches")
        if self.false_not_observable_count > self.mismatch_count:
            raise ValueError("false-not-observable count cannot exceed visibility mismatches")
        if (
            self.observable_ground_truth_count + self.not_observable_ground_truth_count
            != self.ground_truth_count
        ):
            raise ValueError("PPE visibility populations do not balance")
        if self.false_visible_count > self.not_observable_ground_truth_count:
            raise ValueError("false-visible count exceeds hidden-region opportunities")
        if self.false_not_observable_count > self.observable_ground_truth_count:
            raise ValueError("false-not-observable count exceeds observable-region opportunities")
        if (
            self.ground_truth_independent_group_count > self.independent_group_count
            or self.ground_truth_independent_group_count > self.ground_truth_count
            or self.observable_ground_truth_independent_group_count > self.independent_group_count
            or self.observable_ground_truth_independent_group_count
            > self.observable_ground_truth_count
            or self.not_observable_ground_truth_independent_group_count
            > self.independent_group_count
            or self.not_observable_ground_truth_independent_group_count
            > self.not_observable_ground_truth_count
        ):
            raise ValueError("PPE visibility groups exceed their eligible population")
        return self


class TrackingCountsV1(ContractModel):
    independent_group_count: PositiveCount
    evaluation_unit_count: PositiveCount
    eligible_links: NonNegativeCount
    eligible_link_independent_group_count: NonNegativeCount
    correct_links: NonNegativeCount
    ground_truth_tracks: NonNegativeCount
    ground_truth_track_independent_group_count: NonNegativeCount
    id_switches: NonNegativeCount
    fragmentations: NonNegativeCount
    missed_events_due_to_break: NonNegativeCount
    false_events_due_to_identity: NonNegativeCount
    boundary_count_errors: NonNegativeCount
    reset_state_errors: NonNegativeCount

    @model_validator(mode="after")
    def _validate_totals(self) -> TrackingCountsV1:
        if self.correct_links > self.eligible_links:
            raise ValueError("correct tracking links cannot exceed eligible links")
        if self.fragmentations > 0 and self.ground_truth_tracks == 0:
            raise ValueError("tracking fragmentation requires a ground-truth track")
        if self.id_switches > self.eligible_links:
            raise ValueError("tracking ID switches cannot exceed eligible links")
        if (
            self.eligible_link_independent_group_count > self.independent_group_count
            or self.eligible_link_independent_group_count > self.eligible_links
            or self.ground_truth_track_independent_group_count > self.independent_group_count
            or self.ground_truth_track_independent_group_count > self.ground_truth_tracks
        ):
            raise ValueError("tracking metric groups exceed their eligible population")
        return self


class MetricValueV1(ContractModel):
    metric_id: MetricId
    value: NonNegativeValue | None
    numerator: NonNegativeCount | None = None
    denominator: NonNegativeCount
    independent_group_count: NonNegativeCount
    confidence_method: ConfidenceMethod = ConfidenceMethod.NONE
    confidence_level_basis_points: PositiveBasisPoints | None = None
    lower_confidence_bound: UnitValue | None = None
    upper_confidence_bound: UnitValue | None = None

    @model_validator(mode="after")
    def _validate_metric(self) -> MetricValueV1:
        has_interval = (
            self.lower_confidence_bound is not None or self.upper_confidence_bound is not None
        )
        if (self.value is None) != (self.denominator == 0):
            raise ValueError("metric value must exist exactly when its denominator exists")
        if self.independent_group_count > self.denominator:
            raise ValueError("metric independent groups cannot exceed its denominator")
        if self.numerator is not None and self.numerator > self.denominator:
            raise ValueError("metric numerator cannot exceed its denominator")
        if (
            self.numerator is not None
            and self.value is not None
            and not math.isclose(
                self.value,
                self.numerator / self.denominator,
                rel_tol=1e-12,
                abs_tol=1e-12,
            )
        ):
            raise ValueError("metric value does not match its counts")
        if self.metric_id not in {
            MetricId.FALSE_POSITIVES_PER_FRAME,
            MetricId.TRACK_FRAGMENTATIONS_PER_TRACK,
        } and (self.value is not None and self.value > 1.0):
            raise ValueError("bounded metric value cannot exceed one")
        if has_interval:
            if (
                self.confidence_method is not ConfidenceMethod.WILSON_INDEPENDENT_TRIAL
                or self.confidence_level_basis_points is None
                or self.lower_confidence_bound is None
                or self.upper_confidence_bound is None
                or self.value is None
                or self.numerator is None
                or self.denominator != self.independent_group_count
                or not self.lower_confidence_bound <= self.value <= self.upper_confidence_bound
            ):
                raise ValueError("metric confidence interval is incomplete or invalid")
            expected_lower, expected_upper = _wilson_bounds(
                self.numerator,
                self.denominator,
                self.confidence_level_basis_points,
            )
            if not math.isclose(
                self.lower_confidence_bound,
                expected_lower,
                rel_tol=1e-12,
                abs_tol=1e-12,
            ) or not math.isclose(
                self.upper_confidence_bound,
                expected_upper,
                rel_tol=1e-12,
                abs_tol=1e-12,
            ):
                raise ValueError("metric confidence interval does not match its counts")
        elif (
            self.confidence_method is not ConfidenceMethod.NONE
            or self.confidence_level_basis_points is not None
        ):
            raise ValueError("confidence metadata requires interval bounds")
        return self


class ScopeReportV1(ContractModel):
    scope_kind: ScopeKind
    scope_key: EvaluationToken
    class_id: CanonicalClass | None = None
    source_asset: ManifestReference | None = None
    slice_id: EvaluationToken | None = None
    detection: DetectionCountsV1
    decisions: DecisionCountsV1 | None = None
    associations: AssociationCountsV1 | None = None
    ppe_visibility: PpeVisibilityCountsV1 | None = None
    tracking: TrackingCountsV1 | None = None
    metrics: tuple[MetricValueV1, ...]

    @field_validator(
        "source_asset",
        "detection",
        "decisions",
        "associations",
        "ppe_visibility",
        "tracking",
        mode="before",
    )
    @classmethod
    def _revalidate_nested(cls, value: object) -> object:
        if isinstance(value, ContractModel):
            return value.model_dump(mode="python")
        return value

    @field_validator("metrics", mode="before")
    @classmethod
    def _revalidate_metrics(cls, value: object) -> object:
        if isinstance(value, tuple | list):
            return tuple(
                item.model_dump(mode="python") if isinstance(item, ContractModel) else item
                for item in value
            )
        return value

    @field_validator("metrics")
    @classmethod
    def _sort_metrics(cls, values: tuple[MetricValueV1, ...]) -> tuple[MetricValueV1, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.metric_id.value))
        if len({item.metric_id for item in ordered}) != len(ordered):
            raise ValueError("scope metrics must be unique")
        return ordered

    @model_validator(mode="after")
    def _validate_scope(self) -> ScopeReportV1:
        optional = (self.class_id, self.source_asset, self.slice_id)
        expected_count = 0 if self.scope_kind is ScopeKind.ALL else 1
        if sum(value is not None for value in optional) != expected_count:
            raise ValueError("evaluation scope identity is inconsistent")
        if self.scope_kind is ScopeKind.CLASS and self.class_id is None:
            raise ValueError("class scope requires class_id")
        if self.scope_kind is ScopeKind.SOURCE and self.source_asset is None:
            raise ValueError("source scope requires source_asset")
        if self.scope_kind is ScopeKind.SLICE and self.slice_id is None:
            raise ValueError("slice scope requires slice_id")
        if self.scope_kind is ScopeKind.CLASS and any(
            value is not None
            for value in (
                self.decisions,
                self.associations,
                self.ppe_visibility,
                self.tracking,
            )
        ):
            raise ValueError("class scope contains only class-specific model metrics")
        by_id = {item.metric_id: item for item in self.metrics}
        expected = {
            MetricId.DIAGNOSTIC_INTERPOLATED_BOX_MAP_50_95,
            MetricId.PRECISION,
            MetricId.RECALL,
            MetricId.F1,
            MetricId.FALSE_POSITIVES_PER_FRAME,
            MetricId.DUPLICATE_PREDICTION_RATE,
            MetricId.WRONG_CLASS_PREDICTION_RATE,
            MetricId.LOCALIZATION_FAILURE_RATE,
            MetricId.CALIBRATION_ECE,
            MetricId.OBJECT_CANDIDATE_RESOLUTION_RATE,
            MetricId.OBJECT_CANDIDATE_ABSTENTION_RATE,
        }
        if self.decisions is not None:
            expected.update(
                {
                    MetricId.DECISION_COVERAGE,
                    MetricId.DECIDED_ERROR_RISK,
                    MetricId.ABSTENTION_RATE,
                    MetricId.UNSAFE_DECISION_RATE,
                }
            )
        if self.associations is not None:
            expected.update(
                {
                    MetricId.PPE_ASSOCIATION_PRECISION,
                    MetricId.PPE_ASSOCIATION_RECALL,
                }
            )
        if self.ppe_visibility is not None:
            expected.update(
                {
                    MetricId.PPE_VISIBILITY_ACCURACY,
                    MetricId.PPE_FALSE_VISIBLE_RATE,
                    MetricId.PPE_FALSE_NOT_OBSERVABLE_RATE,
                }
            )
        if self.tracking is not None:
            expected.update(
                {
                    MetricId.TRACK_ASSOCIATION_ACCURACY,
                    MetricId.TRACK_ID_SWITCH_RATE,
                    MetricId.TRACK_FRAGMENTATIONS_PER_TRACK,
                }
            )
        if set(by_id) != expected:
            raise ValueError("scope metric set does not match its count evidence")

        def require_ratio(
            metric_id: MetricId,
            numerator: int,
            denominator: int,
            groups: int,
        ) -> None:
            metric = by_id[metric_id]
            expected_value = None if denominator == 0 else numerator / denominator
            if (
                metric.numerator != (None if denominator == 0 else numerator)
                or metric.denominator != denominator
                or metric.independent_group_count != groups
                or (expected_value is None and metric.value is not None)
                or (
                    expected_value is not None
                    and (
                        metric.value is None
                        or not math.isclose(
                            metric.value,
                            expected_value,
                            rel_tol=1e-12,
                            abs_tol=1e-12,
                        )
                    )
                )
            ):
                raise ValueError("scope metric does not match its count evidence")

        detection = self.detection
        require_ratio(
            MetricId.PRECISION,
            detection.true_positive_count,
            detection.operating_prediction_count,
            detection.operating_prediction_independent_group_count,
        )
        require_ratio(
            MetricId.RECALL,
            detection.true_positive_count,
            detection.ground_truth_count,
            detection.ground_truth_independent_group_count,
        )
        require_ratio(
            MetricId.DUPLICATE_PREDICTION_RATE,
            detection.duplicate_prediction_count,
            detection.operating_prediction_count,
            detection.operating_prediction_independent_group_count,
        )
        require_ratio(
            MetricId.WRONG_CLASS_PREDICTION_RATE,
            detection.wrong_class_prediction_count,
            detection.operating_prediction_count,
            detection.operating_prediction_independent_group_count,
        )
        require_ratio(
            MetricId.LOCALIZATION_FAILURE_RATE,
            detection.localization_failure_count,
            detection.operating_prediction_count,
            detection.operating_prediction_independent_group_count,
        )
        require_ratio(
            MetricId.OBJECT_CANDIDATE_RESOLUTION_RATE,
            detection.resolved_prediction_count,
            detection.resolved_prediction_count + detection.uncertain_prediction_count,
            detection.object_candidate_independent_group_count,
        )
        require_ratio(
            MetricId.OBJECT_CANDIDATE_ABSTENTION_RATE,
            detection.uncertain_prediction_count,
            detection.resolved_prediction_count + detection.uncertain_prediction_count,
            detection.object_candidate_independent_group_count,
        )
        f1_denominator = (
            2 * detection.true_positive_count
            + detection.false_positive_count
            + detection.false_negative_count
        )
        f1 = by_id[MetricId.F1]
        expected_f1 = (
            None if f1_denominator == 0 else 2 * detection.true_positive_count / f1_denominator
        )
        if (
            f1.denominator != f1_denominator
            or f1.independent_group_count != detection.f1_independent_group_count
            or f1.numerator is not None
            or (expected_f1 is None and f1.value is not None)
            or (
                expected_f1 is not None
                and (
                    f1.value is None
                    or not math.isclose(f1.value, expected_f1, rel_tol=1e-12, abs_tol=1e-12)
                )
            )
        ):
            raise ValueError("F1 metric does not match its count evidence")
        false_per_frame = by_id[MetricId.FALSE_POSITIVES_PER_FRAME]
        if (
            false_per_frame.denominator != detection.frame_count
            or false_per_frame.independent_group_count != detection.independent_group_count
            or false_per_frame.numerator is not None
            or false_per_frame.value is None
            or not math.isclose(
                false_per_frame.value,
                detection.false_positive_count / detection.frame_count,
                rel_tol=1e-12,
                abs_tol=1e-12,
            )
        ):
            raise ValueError("false-positive rate does not match its count evidence")
        if self.decisions is not None:
            decisions = self.decisions
            require_ratio(
                MetricId.DECISION_COVERAGE,
                decisions.decided_count,
                decisions.case_count,
                decisions.case_independent_group_count,
            )
            require_ratio(
                MetricId.DECIDED_ERROR_RISK,
                decisions.decided_error_count,
                decisions.decided_count,
                decisions.decided_independent_group_count,
            )
            require_ratio(
                MetricId.ABSTENTION_RATE,
                decisions.abstained_count,
                decisions.case_count,
                decisions.case_independent_group_count,
            )
            require_ratio(
                MetricId.UNSAFE_DECISION_RATE,
                decisions.unsafe_decision_count,
                decisions.not_observable_case_count,
                decisions.not_observable_independent_group_count,
            )
        if self.associations is not None:
            associations = self.associations
            require_ratio(
                MetricId.PPE_ASSOCIATION_PRECISION,
                associations.true_positive_count,
                associations.prediction_count,
                associations.prediction_independent_group_count,
            )
            require_ratio(
                MetricId.PPE_ASSOCIATION_RECALL,
                associations.true_positive_count,
                associations.ground_truth_count,
                associations.ground_truth_independent_group_count,
            )
        if self.ppe_visibility is not None:
            visibility = self.ppe_visibility
            require_ratio(
                MetricId.PPE_VISIBILITY_ACCURACY,
                visibility.exact_match_count,
                visibility.ground_truth_count,
                visibility.ground_truth_independent_group_count,
            )
            require_ratio(
                MetricId.PPE_FALSE_VISIBLE_RATE,
                visibility.false_visible_count,
                visibility.not_observable_ground_truth_count,
                visibility.not_observable_ground_truth_independent_group_count,
            )
            require_ratio(
                MetricId.PPE_FALSE_NOT_OBSERVABLE_RATE,
                visibility.false_not_observable_count,
                visibility.observable_ground_truth_count,
                visibility.observable_ground_truth_independent_group_count,
            )
        if self.tracking is not None:
            tracking = self.tracking
            require_ratio(
                MetricId.TRACK_ASSOCIATION_ACCURACY,
                tracking.correct_links,
                tracking.eligible_links,
                tracking.eligible_link_independent_group_count,
            )
            require_ratio(
                MetricId.TRACK_ID_SWITCH_RATE,
                tracking.id_switches,
                tracking.eligible_links,
                tracking.eligible_link_independent_group_count,
            )
            fragmentation_rate = by_id[MetricId.TRACK_FRAGMENTATIONS_PER_TRACK]
            expected_fragmentation_rate = (
                None
                if tracking.ground_truth_tracks == 0
                else tracking.fragmentations / tracking.ground_truth_tracks
            )
            if (
                fragmentation_rate.numerator is not None
                or fragmentation_rate.denominator != tracking.ground_truth_tracks
                or fragmentation_rate.independent_group_count
                != tracking.ground_truth_track_independent_group_count
                or fragmentation_rate.value != expected_fragmentation_rate
            ):
                raise ValueError(
                    "fragmentations-per-track metric does not match its count evidence"
                )
        return self


class ErrorCountV1(ContractModel):
    error_kind: ErrorKind
    count: PositiveCount


class EvaluationErrorRecordV1(ContractModel):
    sample_id: EvaluationToken
    error_kind: ErrorKind
    task_id: WarehouseModelTask
    class_id: CanonicalClass | None = None
    target_id: EvaluationToken | None = None
    prediction_id: EvaluationToken | None = None


class EvaluationErrorDetailHeaderV1(ContractModel):
    record_type: Literal["evaluation-error-header"] = "evaluation-error-header"
    schema_version: Literal[1] = 1
    corpus: BlobIdentity
    selected_predictions: BlobIdentity
    error_count: NonNegativeCount

    @field_validator("schema_version", mode="before")
    @classmethod
    def _require_exact_schema_version(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("evaluation error detail version must be an exact integer")
        return value


class ExclusionCountV1(ContractModel):
    reason: ExclusionReason
    count: PositiveCount


class AttemptSummaryV1(ContractModel):
    attempt_id: EvaluationToken
    outcome: RunOutcome
    run: RunRecord
    repeatability_group_id: EvaluationToken | None
    failure_code: EvaluationToken | None
    result_count: NonNegativeCount
    predictions: BlobIdentity | None
    selected: StrictBool

    @field_validator("run", "predictions", mode="before")
    @classmethod
    def _revalidate_nested(cls, value: object) -> object:
        if isinstance(value, ContractModel):
            return value.model_dump(mode="python")
        return value

    @model_validator(mode="after")
    def _validate_run(self) -> AttemptSummaryV1:
        if self.outcome is not self.run.outcome or self.failure_code != self.run.failure_code:
            raise ValueError("attempt summary outcome must match its exact run record")
        if (self.result_count > 0) != (self.predictions is not None):
            raise ValueError("attempt prediction identity must match its result count")
        return self


class RepeatabilityResultV1(ContractModel):
    group_id: EvaluationToken
    required_attempt_count: PositiveCount
    successful_attempt_count: NonNegativeCount
    distinct_prediction_digest_count: NonNegativeCount
    outcome: EvaluationOutcome

    @model_validator(mode="after")
    def _validate_outcome(self) -> RepeatabilityResultV1:
        if self.distinct_prediction_digest_count > self.successful_attempt_count:
            raise ValueError("repeatability digests cannot exceed successful attempts")
        expected = (
            EvaluationOutcome.INSUFFICIENT_EVIDENCE
            if self.successful_attempt_count < self.required_attempt_count
            else (
                EvaluationOutcome.FAIL
                if self.distinct_prediction_digest_count != 1
                else EvaluationOutcome.PASS
            )
        )
        if self.outcome is not expected:
            raise ValueError("repeatability outcome does not match its attempt evidence")
        return self


class GateResultV1(ContractModel):
    gate_id: EvaluationToken
    scope_key: EvaluationToken
    metric_id: MetricId
    threshold: NonNegativeValue
    minimum_independent_groups: PositiveCount
    require_confidence_bound: StrictBool
    observed_value: NonNegativeValue | None
    outcome: EvaluationOutcome
    reason: GateReason

    @model_validator(mode="after")
    def _validate_outcome(self) -> GateResultV1:
        insufficient_reasons = {
            GateReason.MISSING_SCOPE,
            GateReason.MISSING_METRIC,
            GateReason.INSUFFICIENT_GROUPS,
            GateReason.MISSING_DENOMINATOR,
            GateReason.MISSING_CONFIDENCE_BOUND,
        }
        if self.reason in insufficient_reasons:
            if (
                self.outcome is not EvaluationOutcome.INSUFFICIENT_EVIDENCE
                or self.observed_value is not None
            ):
                raise ValueError("insufficient gate result contradicts its evidence")
            return self
        if self.observed_value is None:
            raise ValueError("decided gate result requires an observed value")
        passed = (
            self.observed_value >= self.threshold
            if self.metric_id in _HIGHER_IS_BETTER
            else self.observed_value <= self.threshold
        )
        expected_outcome = EvaluationOutcome.PASS if passed else EvaluationOutcome.FAIL
        expected_reason = GateReason.THRESHOLD_MET if passed else GateReason.THRESHOLD_BREACHED
        if self.outcome is not expected_outcome or self.reason is not expected_reason:
            raise ValueError("gate outcome does not match its observed threshold")
        return self


class RegressionResultV1(ContractModel):
    regression_id: EvaluationToken
    scope_key: EvaluationToken
    metric_id: MetricId
    baseline_value: NonNegativeValue | None
    candidate_value: NonNegativeValue | None
    degradation: float | None
    maximum_degradation: NonNegativeValue
    minimum_independent_groups: PositiveCount
    require_confidence_bound: StrictBool
    outcome: EvaluationOutcome
    reason: RegressionReason

    @field_validator("degradation")
    @classmethod
    def _validate_degradation(cls, value: float | None) -> float | None:
        if value is not None and not math.isfinite(value):
            raise ValueError("regression degradation must be finite")
        return value

    @model_validator(mode="after")
    def _validate_outcome(self) -> RegressionResultV1:
        insufficient_reasons = {
            RegressionReason.BASELINE_UNAVAILABLE,
            RegressionReason.BOUNDARY_NOT_COMPARABLE,
            RegressionReason.METRIC_UNAVAILABLE,
            RegressionReason.INSUFFICIENT_GROUPS,
            RegressionReason.MISSING_CONFIDENCE_BOUND,
        }
        if self.reason in insufficient_reasons:
            if (
                self.outcome is not EvaluationOutcome.INSUFFICIENT_EVIDENCE
                or self.degradation is not None
            ):
                raise ValueError("insufficient regression result contradicts its evidence")
            return self
        if self.baseline_value is None or self.candidate_value is None or self.degradation is None:
            raise ValueError("decided regression result requires comparable values")
        expected_degradation = (
            self.baseline_value - self.candidate_value
            if self.metric_id in _HIGHER_IS_BETTER
            else self.candidate_value - self.baseline_value
        )
        passed = expected_degradation <= self.maximum_degradation
        expected_outcome = EvaluationOutcome.PASS if passed else EvaluationOutcome.FAIL
        expected_reason = (
            RegressionReason.WITHIN_TOLERANCE if passed else RegressionReason.REGRESSION_EXCEEDED
        )
        if (
            not math.isclose(
                self.degradation,
                expected_degradation,
                rel_tol=1e-12,
                abs_tol=1e-12,
            )
            or self.outcome is not expected_outcome
            or self.reason is not expected_reason
        ):
            raise ValueError("regression outcome does not match its observed values")
        return self


class EvaluationReportV1(ContractModel):
    schema_version: Literal[1] = 1
    report_id: EvaluationToken
    report_version: PositiveCount
    subject: EvaluationSubjectV1
    corpus: BlobIdentity
    measurement_policy: CanonicalRecordIdentity
    gate_policy: CanonicalRecordIdentity
    selected_attempt_id: EvaluationToken
    selected_predictions: BlobIdentity
    error_details: BlobIdentity
    attempts: tuple[AttemptSummaryV1, ...] = Field(min_length=1, max_length=256)
    scopes: tuple[ScopeReportV1, ...] = Field(min_length=1, max_length=512)
    error_counts: tuple[ErrorCountV1, ...] = Field(default=(), max_length=16)
    exclusion_counts: tuple[ExclusionCountV1, ...] = Field(default=(), max_length=6)
    excluded_sample_count: NonNegativeCount
    integrity_findings: tuple[IntegrityFinding, ...] = Field(default=(), max_length=4)
    repeatability: RepeatabilityResultV1
    gate_results: tuple[GateResultV1, ...] = Field(default=(), max_length=256)
    baseline_report: CanonicalRecordIdentity | None
    baseline_qualification: CanonicalRecordIdentity | None
    regression_results: tuple[RegressionResultV1, ...] = Field(default=(), max_length=256)
    outcome: EvaluationOutcome
    claim: Literal["offline-model-evaluation-only"] = "offline-model-evaluation-only"

    @field_validator("schema_version", "report_version", mode="before")
    @classmethod
    def _require_exact_integer(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("evaluation report versions must be exact integers")
        return value

    @field_validator(
        "subject",
        "corpus",
        "measurement_policy",
        "gate_policy",
        "selected_predictions",
        "error_details",
        "repeatability",
        "baseline_report",
        "baseline_qualification",
        mode="before",
    )
    @classmethod
    def _revalidate_nested(cls, value: object) -> object:
        if isinstance(value, ContractModel):
            return value.model_dump(mode="python")
        return value

    @field_validator(
        "attempts",
        "scopes",
        "error_counts",
        "exclusion_counts",
        "integrity_findings",
        "gate_results",
        "regression_results",
        mode="before",
    )
    @classmethod
    def _revalidate_collections(cls, value: object) -> object:
        if isinstance(value, tuple | list):
            return tuple(
                item.model_dump(mode="python") if isinstance(item, ContractModel) else item
                for item in value
            )
        return value

    @field_validator("attempts")
    @classmethod
    def _sort_attempts(cls, values: tuple[AttemptSummaryV1, ...]) -> tuple[AttemptSummaryV1, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.attempt_id))
        if len({item.attempt_id for item in ordered}) != len(ordered):
            raise ValueError("evaluation report attempts must be unique")
        run_attempts = {(item.run.run_id, item.run.attempt) for item in ordered}
        if len(run_attempts) != len(ordered):
            raise ValueError("evaluation report run-attempt identities must be unique")
        return ordered

    @field_validator("scopes")
    @classmethod
    def _sort_scopes(cls, values: tuple[ScopeReportV1, ...]) -> tuple[ScopeReportV1, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.scope_key))
        if len({item.scope_key for item in ordered}) != len(ordered):
            raise ValueError("evaluation report scopes must be unique")
        return ordered

    @field_validator("error_counts")
    @classmethod
    def _sort_error_counts(cls, values: tuple[ErrorCountV1, ...]) -> tuple[ErrorCountV1, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.error_kind.value))
        if len({item.error_kind for item in ordered}) != len(ordered):
            raise ValueError("evaluation error counts must be unique")
        return ordered

    @field_validator("exclusion_counts")
    @classmethod
    def _sort_exclusion_counts(
        cls, values: tuple[ExclusionCountV1, ...]
    ) -> tuple[ExclusionCountV1, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.reason.value))
        if len({item.reason for item in ordered}) != len(ordered):
            raise ValueError("evaluation exclusion counts must be unique")
        return ordered

    @field_validator("integrity_findings")
    @classmethod
    def _sort_integrity(cls, values: tuple[IntegrityFinding, ...]) -> tuple[IntegrityFinding, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.finding.value))
        if len({item.finding for item in ordered}) != len(ordered):
            raise ValueError("evaluation integrity findings must be unique")
        return ordered

    @field_validator("gate_results")
    @classmethod
    def _sort_gate_results(cls, values: tuple[GateResultV1, ...]) -> tuple[GateResultV1, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.gate_id))
        if len({item.gate_id for item in ordered}) != len(ordered):
            raise ValueError("evaluation gate results must be unique")
        return ordered

    @field_validator("regression_results")
    @classmethod
    def _sort_regression_results(
        cls, values: tuple[RegressionResultV1, ...]
    ) -> tuple[RegressionResultV1, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.regression_id))
        if len({item.regression_id for item in ordered}) != len(ordered):
            raise ValueError("evaluation regression results must be unique")
        return ordered

    @model_validator(mode="after")
    def _validate_report(self) -> EvaluationReportV1:
        selected = tuple(item for item in self.attempts if item.selected)
        if (
            len(selected) != 1
            or selected[0].attempt_id != self.selected_attempt_id
            or selected[0].predictions != self.selected_predictions
            or selected[0].outcome is not RunOutcome.SUCCEEDED
        ):
            raise ValueError("evaluation report requires one exact successful selected attempt")
        selected_summary = selected[0]
        if selected_summary.repeatability_group_id is None:
            expected_group_id = "unassigned-repeatability-group"
            successful_attempts: tuple[AttemptSummaryV1, ...] = (selected_summary,)
        else:
            expected_group_id = selected_summary.repeatability_group_id
            successful_attempts = tuple(
                item
                for item in self.attempts
                if item.repeatability_group_id == expected_group_id
                and item.outcome is RunOutcome.SUCCEEDED
            )
        prediction_digests = {
            item.predictions.sha256 for item in successful_attempts if item.predictions is not None
        }
        if (
            self.repeatability.group_id != expected_group_id
            or self.repeatability.successful_attempt_count != len(successful_attempts)
            or self.repeatability.distinct_prediction_digest_count != len(prediction_digests)
        ):
            raise ValueError("repeatability result does not match the retained attempts")
        if sum(item.count for item in self.exclusion_counts) != self.excluded_sample_count:
            raise ValueError("evaluation exclusion counts do not match the total")
        if (self.baseline_report is None) != (self.baseline_qualification is None):
            raise ValueError("baseline report and qualification must be recorded together")
        metric_index = _metric_index(self.scopes)
        scope_keys = {scope.scope_key for scope in self.scopes}
        for gate in self.gate_results:
            metric = metric_index.get((gate.scope_key, gate.metric_id))
            if gate.scope_key not in scope_keys:
                expected_outcome = EvaluationOutcome.INSUFFICIENT_EVIDENCE
                expected_reason = GateReason.MISSING_SCOPE
                expected_observed = None
            elif metric is None:
                expected_outcome = EvaluationOutcome.INSUFFICIENT_EVIDENCE
                expected_reason = GateReason.MISSING_METRIC
                expected_observed = None
            elif metric.independent_group_count < gate.minimum_independent_groups:
                expected_outcome = EvaluationOutcome.INSUFFICIENT_EVIDENCE
                expected_reason = GateReason.INSUFFICIENT_GROUPS
                expected_observed = None
            elif metric.value is None:
                expected_outcome = EvaluationOutcome.INSUFFICIENT_EVIDENCE
                expected_reason = GateReason.MISSING_DENOMINATOR
                expected_observed = None
            else:
                expected_observed = metric.value
                if gate.require_confidence_bound:
                    expected_observed = (
                        metric.lower_confidence_bound
                        if gate.metric_id in _HIGHER_IS_BETTER
                        else metric.upper_confidence_bound
                    )
                if expected_observed is None:
                    expected_outcome = EvaluationOutcome.INSUFFICIENT_EVIDENCE
                    expected_reason = GateReason.MISSING_CONFIDENCE_BOUND
                else:
                    passed = (
                        expected_observed >= gate.threshold
                        if gate.metric_id in _HIGHER_IS_BETTER
                        else expected_observed <= gate.threshold
                    )
                    expected_outcome = EvaluationOutcome.PASS if passed else EvaluationOutcome.FAIL
                    expected_reason = (
                        GateReason.THRESHOLD_MET if passed else GateReason.THRESHOLD_BREACHED
                    )
            if (
                gate.outcome is not expected_outcome
                or gate.reason is not expected_reason
                or gate.observed_value != expected_observed
            ):
                raise ValueError("gate result does not match the report metric and policy")
        for regression in self.regression_results:
            metric = metric_index.get((regression.scope_key, regression.metric_id))
            if metric is None or regression.candidate_value is None:
                continue
            expected_candidate = metric.value
            if (
                metric.independent_group_count >= regression.minimum_independent_groups
                and regression.require_confidence_bound
            ):
                expected_candidate = (
                    metric.lower_confidence_bound
                    if regression.metric_id in _HIGHER_IS_BETTER
                    else metric.upper_confidence_bound
                )
            if regression.candidate_value != expected_candidate:
                raise ValueError("regression candidate does not match the report metric")
        outcomes = [self.repeatability.outcome]
        outcomes.extend(item.outcome for item in self.gate_results)
        outcomes.extend(item.outcome for item in self.regression_results)
        expected = (
            EvaluationOutcome.FAIL
            if self.integrity_findings or EvaluationOutcome.FAIL in outcomes
            else (
                EvaluationOutcome.INSUFFICIENT_EVIDENCE
                if EvaluationOutcome.INSUFFICIENT_EVIDENCE in outcomes
                else EvaluationOutcome.PASS
            )
        )
        if self.outcome is not expected:
            raise ValueError("evaluation report outcome does not match its gate evidence")
        return self

    @property
    def content_digest(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()

    def canonical_bytes(self) -> bytes:
        safe = type(self).model_validate(self.model_dump(mode="python"))
        return canonical_bytes(cast(JsonValue, safe.model_dump(mode="json")))

    @classmethod
    def from_json(cls, raw: bytes | str) -> EvaluationReportV1:
        value = parse_json_strict(raw)
        schema_version = value.get("schema_version") if isinstance(value, dict) else None
        if type(schema_version) is not int or schema_version != EVALUATION_SCHEMA_VERSION:
            raise UnsupportedEvaluationReportVersion(
                "evaluation report schema version is unsupported"
            )
        return cls.model_validate(value)


class QualifiedBaselineV1(ContractModel):
    """An explicitly selected baseline plus its immutable qualification record."""

    report: EvaluationReportV1
    qualification: CanonicalRecordIdentity

    @field_validator("report", "qualification", mode="before")
    @classmethod
    def _revalidate_nested(cls, value: object) -> object:
        if isinstance(value, ContractModel):
            return value.model_dump(mode="python")
        return value


class _GroundTruthCorpusArtifactV1(ContractModel):
    record_type: Literal["evaluation-corpus"] = "evaluation-corpus"
    schema_version: Literal[1] = 1
    corpus_id: EvaluationToken
    corpus_version: PositiveCount
    dataset: ManifestReference
    split: ManifestReference
    conversion: ManifestReference
    partition: DatasetPartition
    partition_membership: CanonicalRecordIdentity
    duplicate_report: CanonicalRecordIdentity
    samples: tuple[EvaluationSampleV1, ...]
    exclusions: tuple[EvaluationExclusion, ...]
    integrity_findings: tuple[IntegrityFinding, ...]
    tracking_units: tuple[TrackingEvaluationUnit, ...]


@dataclass(frozen=True, slots=True)
class EvaluationArtifact:
    payload: bytes
    identity: BlobIdentity

    def __post_init__(self) -> None:
        if type(self.payload) is not bytes:
            raise ValueError("evaluation artifact payload must be immutable bytes")
        try:
            safe_identity = BlobIdentity.model_validate(self.identity.model_dump(mode="python"))
        except (AttributeError, TypeError, ValueError) as error:
            raise ValueError("evaluation artifact identity is invalid") from error
        object.__setattr__(self, "identity", safe_identity)
        if not self.payload or len(self.payload) > MAX_EVALUATION_ARTIFACT_BYTES:
            raise ValueError("evaluation artifact has an invalid byte size")
        digest = hashlib.sha256(self.payload).hexdigest()
        if safe_identity.byte_size != len(self.payload) or not hmac.compare_digest(
            safe_identity.sha256, digest
        ):
            raise ValueError("evaluation artifact identity does not match its bytes")


@dataclass(frozen=True, slots=True)
class EvaluationResult:
    report: EvaluationReportV1
    report_artifact: EvaluationArtifact
    corpus_artifact: EvaluationArtifact
    measurement_policy_artifact: EvaluationArtifact
    gate_policy_artifact: EvaluationArtifact
    error_detail_artifact: EvaluationArtifact
    prediction_artifacts: tuple[tuple[str, EvaluationArtifact], ...]
    baseline_report_artifact: EvaluationArtifact | None

    def prediction_artifact_for(self, attempt_id: str) -> EvaluationArtifact:
        for candidate_id, artifact in self.prediction_artifacts:
            if candidate_id == attempt_id:
                return artifact
        raise EvaluationError("prediction artifact is unavailable for this attempt")


@dataclass(frozen=True, slots=True)
class _DetectionEvaluation:
    counts: DetectionCountsV1
    matches: Mapping[tuple[str, str], str]
    errors: tuple[EvaluationErrorRecordV1, ...]
    calibration_pairs: tuple[tuple[float, bool], ...]
    average_precision: float | None


@dataclass(frozen=True, slots=True)
class _CanonicalPredictions:
    predictions: tuple[tuple[str, ObjectObservation], ...]
    unresolved_count: int
    out_of_scope_count: int
    not_observable_count: int
    uncertain_count: int
    resolved_groups: frozenset[str]
    uncertain_groups: frozenset[str]


def _artifact(payload: bytes, media_type: str) -> EvaluationArtifact:
    return EvaluationArtifact(
        payload=payload,
        identity=BlobIdentity(
            sha256=hashlib.sha256(payload).hexdigest(),
            byte_size=len(payload),
            media_type=media_type,
        ),
    )


def _record_artifact(record: ContractModel, media_type: str) -> EvaluationArtifact:
    safe = type(record).model_validate(record.model_dump(mode="python"))
    return _artifact(canonical_bytes(cast(JsonValue, safe.model_dump(mode="json"))), media_type)


def _jsonl_artifact(records: Iterable[ContractModel], media_type: str) -> EvaluationArtifact:
    payload = bytearray()
    for record in records:
        safe = type(record).model_validate(record.model_dump(mode="python"))
        line = canonical_bytes(cast(JsonValue, safe.model_dump(mode="json"))) + b"\n"
        if len(payload) + len(line) > MAX_EVALUATION_ARTIFACT_BYTES:
            raise EvaluationError("evaluation artifact exceeds its byte limit")
        payload.extend(line)
    if not payload:
        payload.extend(b"{}\n")
    return _artifact(bytes(payload), media_type)


def _iou(left: PixelBox, right: PixelBox) -> float:
    intersection_width = max(0.0, min(left.x2, right.x2) - max(left.x1, right.x1))
    intersection_height = max(0.0, min(left.y2, right.y2) - max(left.y1, right.y1))
    intersection = intersection_width * intersection_height
    left_area = (left.x2 - left.x1) * (left.y2 - left.y1)
    right_area = (right.x2 - right.x1) * (right.y2 - right.y1)
    union = left_area + right_area - intersection
    return 0.0 if union <= 0.0 else intersection / union


def _wilson_bounds(successes: int, total: int, confidence_basis_points: int) -> tuple[float, float]:
    if total <= 0:
        raise ValueError("Wilson interval requires a positive denominator")
    confidence = confidence_basis_points / 10_000.0
    z = NormalDist().inv_cdf(confidence)
    observed = successes / total
    denominator = 1.0 + (z * z / total)
    center = (observed + (z * z / (2.0 * total))) / denominator
    spread = (
        z
        * math.sqrt((observed * (1.0 - observed) / total) + (z * z / (4.0 * total * total)))
        / denominator
    )
    return max(0.0, center - spread), min(1.0, center + spread)


def _proportion_metric(
    metric_id: MetricId,
    numerator: int,
    denominator: int,
    independent_group_count: int,
    confidence_basis_points: int,
) -> MetricValueV1:
    if denominator == 0:
        return MetricValueV1(
            metric_id=metric_id,
            value=None,
            numerator=None,
            denominator=0,
            independent_group_count=0,
        )
    value = numerator / denominator
    if denominator != independent_group_count:
        return MetricValueV1(
            metric_id=metric_id,
            value=value,
            numerator=numerator,
            denominator=denominator,
            independent_group_count=independent_group_count,
        )
    lower, upper = _wilson_bounds(numerator, denominator, confidence_basis_points)
    return MetricValueV1(
        metric_id=metric_id,
        value=value,
        numerator=numerator,
        denominator=denominator,
        independent_group_count=independent_group_count,
        confidence_method=ConfidenceMethod.WILSON_INDEPENDENT_TRIAL,
        confidence_level_basis_points=confidence_basis_points,
        lower_confidence_bound=lower,
        upper_confidence_bound=upper,
    )


def _point_metric(
    metric_id: MetricId,
    value: float | None,
    denominator: int,
    independent_group_count: int,
) -> MetricValueV1:
    return MetricValueV1(
        metric_id=metric_id,
        value=value,
        denominator=denominator,
        independent_group_count=independent_group_count,
    )


def _frame_key(frame: FrameReference) -> tuple[str, str, int, int]:
    return (
        frame.source_asset_sha256,
        frame.sequence_id,
        frame.frame_index,
        frame.timestamp_ms,
    )


def _safe_attempt(attempt: EvaluationAttemptV1) -> EvaluationAttemptV1:
    return EvaluationAttemptV1.model_validate(attempt.model_dump(mode="python"))


def _safe_inputs(
    corpus: EvaluationCorpusV1,
    measurement_policy: MeasurementPolicyV1,
    gate_policy: GatePolicyV1,
    attempts: Sequence[EvaluationAttemptV1],
) -> tuple[EvaluationCorpusV1, MeasurementPolicyV1, GatePolicyV1, tuple[EvaluationAttemptV1, ...]]:
    try:
        safe_corpus = EvaluationCorpusV1.model_validate(corpus.model_dump(mode="python"))
        safe_measurement = MeasurementPolicyV1.model_validate(
            measurement_policy.model_dump(mode="python")
        )
        safe_gates = GatePolicyV1.model_validate(gate_policy.model_dump(mode="python"))
        safe_attempts = tuple(
            sorted((_safe_attempt(item) for item in attempts), key=lambda item: item.attempt_id)
        )
    except (AttributeError, TypeError, ValueError) as error:
        raise EvaluationError("evaluation input is invalid") from error
    if not safe_attempts:
        raise EvaluationError("evaluation requires at least one attempted run")
    if len(safe_attempts) > MAX_EVALUATION_ATTEMPTS:
        raise EvaluationError("evaluation exceeds the attempted-run limit")
    if len({item.attempt_id for item in safe_attempts}) != len(safe_attempts):
        raise EvaluationError("evaluation attempt identities must be unique")
    if len({(item.run.run_id, item.run.attempt) for item in safe_attempts}) != len(safe_attempts):
        raise EvaluationError("evaluation run-attempt identities must be unique")
    return safe_corpus, safe_measurement, safe_gates, safe_attempts


def _validate_corpus_policy(
    corpus: EvaluationCorpusV1,
    policy: MeasurementPolicyV1,
) -> None:
    evaluated_tasks = tuple(policy.evaluated_tasks)
    evaluated_classes = {item.class_id for item in policy.class_operating_points}
    tracking_evaluated = WarehouseModelTask.PROCESS_LOCAL_TRACKING in evaluated_tasks
    ppe_evaluated = WarehouseModelTask.VISIBLE_PPE in evaluated_tasks
    for sample in corpus.samples:
        if tuple(item.task_id for item in sample.task_observability) != evaluated_tasks:
            raise EvaluationError("sample task authority does not match the measurement policy")
        observability = {item.task_id: item.expected for item in sample.task_observability}
        for target in sample.objects:
            task = _class_task(target.class_id)
            if target.class_id not in evaluated_classes:
                raise EvaluationError(
                    "ground truth contains a class outside the measurement policy"
                )
            if observability[task] is not ExpectedObservability.OBSERVABLE:
                raise EvaluationError("ground truth cannot claim an object for a hidden task")
        if sample.ppe_associations:
            if not ppe_evaluated:
                raise EvaluationError("PPE ground truth requires PPE evaluation authority")
            if any(
                observability[task] is not ExpectedObservability.OBSERVABLE
                for task in (WarehouseModelTask.PEOPLE, WarehouseModelTask.VISIBLE_PPE)
            ):
                raise EvaluationError("PPE ground truth requires observable people and PPE tasks")
        if sample.person_regions:
            if not ppe_evaluated:
                raise EvaluationError("PPE visibility truth requires PPE evaluation authority")
            if any(
                observability[task] is not ExpectedObservability.OBSERVABLE
                for task in (WarehouseModelTask.PEOPLE, WarehouseModelTask.VISIBLE_PPE)
            ):
                raise EvaluationError(
                    "PPE visibility truth requires observable people and PPE tasks"
                )
    if tracking_evaluated != bool(corpus.tracking_units):
        raise EvaluationError(
            "non-overlapping tracking units must exist exactly when tracking evaluation is authorized"
        )


def _validate_attempt_results(
    corpus: EvaluationCorpusV1,
    attempt: EvaluationAttemptV1,
    *,
    require_complete: bool,
) -> dict[str, WarehouseModelResultV1]:
    samples = {item.sample_id: item for item in corpus.samples}
    results: dict[str, WarehouseModelResultV1] = {}
    for item in attempt.results:
        sample = samples.get(item.sample_id)
        if sample is None:
            raise EvaluationError("attempt contains a result outside the evaluation corpus")
        result = WarehouseModelResultV1.model_validate(item.result.model_dump(mode="python"))
        if result.artifact != corpus.subject.artifact:
            raise EvaluationError("prediction result does not match the evaluation artifact")
        if _frame_key(result.frame) != _frame_key(sample.frame):
            raise EvaluationError("prediction result does not match its ground-truth frame")
        results[item.sample_id] = result
    if require_complete and set(results) != set(samples):
        raise EvaluationError("the selected successful attempt must cover every included sample")
    return results


def _attempt_artifact(attempt: EvaluationAttemptV1) -> EvaluationArtifact | None:
    if not attempt.results:
        return None
    return _jsonl_artifact(
        attempt.results,
        "application/vnd.warehouse-vpc.evaluation-predictions.v1+jsonl",
    )


def _operating_thresholds(policy: MeasurementPolicyV1) -> dict[CanonicalClass, float]:
    return {
        item.class_id: item.confidence_threshold_basis_points / 10_000.0
        for item in policy.class_operating_points
    }


def _scope_samples(
    samples: tuple[EvaluationSampleV1, ...],
) -> tuple[
    tuple[
        ScopeKind,
        str,
        CanonicalClass | ManifestReference | str | None,
        tuple[EvaluationSampleV1, ...],
    ],
    ...,
]:
    scopes: list[
        tuple[
            ScopeKind,
            str,
            CanonicalClass | ManifestReference | str | None,
            tuple[EvaluationSampleV1, ...],
        ]
    ] = [(ScopeKind.ALL, "all", None, samples)]
    sources = sorted({item.source_asset for item in samples}, key=lambda item: item.manifest_digest)
    for source in sources:
        scopes.append(
            (
                ScopeKind.SOURCE,
                f"source.{source.manifest_digest}",
                source,
                tuple(item for item in samples if item.source_asset == source),
            )
        )
    slice_ids = sorted({slice_id for item in samples for slice_id in item.slice_ids})
    for slice_id in slice_ids:
        scopes.append(
            (
                ScopeKind.SLICE,
                f"slice.{slice_id}",
                slice_id,
                tuple(item for item in samples if slice_id in item.slice_ids),
            )
        )
    return tuple(scopes)


def _canonical_predictions(
    samples: Sequence[EvaluationSampleV1],
    results: Mapping[str, WarehouseModelResultV1],
    classes: frozenset[CanonicalClass],
) -> _CanonicalPredictions:
    predictions: list[tuple[str, ObjectObservation]] = []
    unresolved = 0
    out_of_scope = 0
    not_observable = 0
    uncertain = 0
    resolved_groups: set[str] = set()
    uncertain_groups: set[str] = set()
    for sample in samples:
        result = results[sample.sample_id]
        observability = {item.task_id: item.expected for item in sample.task_observability}
        for observation in result.observations:
            if observation.label.status is not LabelStatus.CANONICAL:
                unresolved += 1
                continue
            class_id = observation.label.canonical_class_id
            assert class_id is not None
            if class_id not in classes:
                out_of_scope += 1
                continue
            if observability[_class_task(class_id)] is not ExpectedObservability.OBSERVABLE:
                not_observable += 1
                continue
            if observation.uncertainty.status is UncertaintyStatus.UNCERTAIN:
                uncertain += 1
                uncertain_groups.add(sample.independent_group_sha256)
                continue
            predictions.append((sample.sample_id, observation))
            resolved_groups.add(sample.independent_group_sha256)
    return _CanonicalPredictions(
        predictions=tuple(predictions),
        unresolved_count=unresolved,
        out_of_scope_count=out_of_scope,
        not_observable_count=not_observable,
        uncertain_count=uncertain,
        resolved_groups=frozenset(resolved_groups),
        uncertain_groups=frozenset(uncertain_groups),
    )


def _average_precision(
    samples: Sequence[EvaluationSampleV1],
    predictions: Sequence[tuple[str, ObjectObservation]],
    class_id: CanonicalClass,
    iou_threshold: float,
) -> float | None:
    targets = {
        sample.sample_id: tuple(item for item in sample.objects if item.class_id is class_id)
        for sample in samples
    }
    target_count = sum(len(items) for items in targets.values())
    if target_count == 0:
        return None
    ordered = sorted(
        (
            (sample_id, observation)
            for sample_id, observation in predictions
            if observation.label.canonical_class_id is class_id
        ),
        key=lambda item: (-item[1].score, item[0], item[1].observation_id),
    )
    matched: set[tuple[str, str]] = set()
    true_positives: list[int] = []
    false_positives: list[int] = []
    for sample_id, prediction in ordered:
        candidates = sorted(
            (
                (_iou(prediction.box, target.box), target.target_id)
                for target in targets[sample_id]
                if (sample_id, target.target_id) not in matched
            ),
            key=lambda item: (-item[0], item[1]),
        )
        if candidates and candidates[0][0] >= iou_threshold:
            matched.add((sample_id, candidates[0][1]))
            true_positives.append(1)
            false_positives.append(0)
        else:
            true_positives.append(0)
            false_positives.append(1)
    cumulative_tp = 0
    cumulative_fp = 0
    recall_precision: list[tuple[float, float]] = []
    for true_positive, false_positive in zip(true_positives, false_positives, strict=True):
        cumulative_tp += true_positive
        cumulative_fp += false_positive
        recall = cumulative_tp / target_count
        precision = cumulative_tp / (cumulative_tp + cumulative_fp)
        recall_precision.append((recall, precision))
    return (
        sum(
            max(
                (precision for recall, precision in recall_precision if recall >= level),
                default=0.0,
            )
            for level in (index / 100.0 for index in range(101))
        )
        / 101.0
    )


def _mean_average_precision(
    samples: Sequence[EvaluationSampleV1],
    predictions: Sequence[tuple[str, ObjectObservation]],
    classes: Sequence[CanonicalClass],
    thresholds: Sequence[int],
) -> float | None:
    class_values: list[float] = []
    for class_id in classes:
        threshold_values = [
            value
            for threshold in thresholds
            if (
                value := _average_precision(
                    samples,
                    predictions,
                    class_id,
                    threshold / 10_000.0,
                )
            )
            is not None
        ]
        if threshold_values:
            class_values.append(sum(threshold_values) / len(threshold_values))
    return None if not class_values else sum(class_values) / len(class_values)


def _evaluate_detection(
    samples: Sequence[EvaluationSampleV1],
    results: Mapping[str, WarehouseModelResultV1],
    policy: MeasurementPolicyV1,
    *,
    class_filter: CanonicalClass | None,
) -> _DetectionEvaluation:
    policy_classes = tuple(item.class_id for item in policy.class_operating_points)
    classes = frozenset({class_filter}) if class_filter is not None else frozenset(policy_classes)
    canonical = _canonical_predictions(samples, results, classes)
    predictions = canonical.predictions
    thresholds = _operating_thresholds(policy)
    operating = sorted(
        (
            (sample_id, observation)
            for sample_id, observation in predictions
            if observation.score
            >= thresholds[cast(CanonicalClass, observation.label.canonical_class_id)]
        ),
        key=lambda item: (-item[1].score, item[0], item[1].observation_id),
    )
    targets_by_sample = {
        sample.sample_id: tuple(item for item in sample.objects if item.class_id in classes)
        for sample in samples
    }
    all_targets_by_sample = {sample.sample_id: sample.objects for sample in samples}
    matched_targets: set[tuple[str, str]] = set()
    matches: dict[tuple[str, str], str] = {}
    errors: list[EvaluationErrorRecordV1] = []
    false_positive_count = 0
    duplicate_count = 0
    wrong_class_count = 0
    localization_count = 0
    generic_count = 0
    iou_threshold = policy.operating_iou_threshold_basis_points / 10_000.0

    for sample_id, prediction in operating:
        prediction_class = cast(CanonicalClass, prediction.label.canonical_class_id)
        candidates = sorted(
            (
                (_iou(prediction.box, target.box), target.target_id)
                for target in targets_by_sample[sample_id]
                if target.class_id is prediction_class
                and (sample_id, target.target_id) not in matched_targets
            ),
            key=lambda item: (-item[0], item[1]),
        )
        if candidates and candidates[0][0] >= iou_threshold:
            matched_target_id = candidates[0][1]
            matched_targets.add((sample_id, matched_target_id))
            matches[(sample_id, prediction.observation_id)] = matched_target_id
            continue
        false_positive_count += 1
        same_class_overlaps = [
            (_iou(prediction.box, target.box), target)
            for target in all_targets_by_sample[sample_id]
            if target.class_id is prediction_class
        ]
        different_class_overlaps = [
            (_iou(prediction.box, target.box), target)
            for target in all_targets_by_sample[sample_id]
            if target.class_id is not prediction_class
        ]
        duplicate = next(
            (
                target
                for overlap, target in sorted(
                    same_class_overlaps, key=lambda item: (-item[0], item[1].target_id)
                )
                if overlap >= iou_threshold
            ),
            None,
        )
        wrong_class = next(
            (
                target
                for overlap, target in sorted(
                    different_class_overlaps, key=lambda item: (-item[0], item[1].target_id)
                )
                if overlap >= iou_threshold
            ),
            None,
        )
        localization = next(
            (
                target
                for overlap, target in sorted(
                    same_class_overlaps, key=lambda item: (-item[0], item[1].target_id)
                )
                if overlap > 0.0
            ),
            None,
        )
        error_target_id: str | None
        if duplicate is not None:
            error_kind = ErrorKind.DUPLICATE_OBJECT
            error_target_id = duplicate.target_id
            duplicate_count += 1
        elif wrong_class is not None:
            error_kind = ErrorKind.WRONG_CLASS
            error_target_id = wrong_class.target_id
            wrong_class_count += 1
        elif localization is not None:
            error_kind = ErrorKind.LOCALIZATION
            error_target_id = localization.target_id
            localization_count += 1
        else:
            error_kind = ErrorKind.FALSE_POSITIVE
            error_target_id = None
            generic_count += 1
        errors.append(
            EvaluationErrorRecordV1(
                sample_id=sample_id,
                error_kind=error_kind,
                task_id=_class_task(prediction_class),
                class_id=prediction_class,
                target_id=error_target_id,
                prediction_id=prediction.observation_id,
            )
        )

    for sample in samples:
        for target in targets_by_sample[sample.sample_id]:
            if (sample.sample_id, target.target_id) not in matched_targets:
                errors.append(
                    EvaluationErrorRecordV1(
                        sample_id=sample.sample_id,
                        error_kind=ErrorKind.MISSED_OBJECT,
                        task_id=_class_task(target.class_id),
                        class_id=target.class_id,
                        target_id=target.target_id,
                    )
                )

    all_prediction_order = sorted(
        predictions,
        key=lambda item: (-item[1].score, item[0], item[1].observation_id),
    )
    calibration_matches: set[tuple[str, str]] = set()
    calibration_pairs: list[tuple[float, bool]] = []
    for sample_id, prediction in all_prediction_order:
        prediction_class = cast(CanonicalClass, prediction.label.canonical_class_id)
        candidates = sorted(
            (
                (_iou(prediction.box, target.box), target.target_id)
                for target in targets_by_sample[sample_id]
                if target.class_id is prediction_class
                and (sample_id, target.target_id) not in calibration_matches
            ),
            key=lambda item: (-item[0], item[1]),
        )
        correct = bool(candidates and candidates[0][0] >= iou_threshold)
        if correct:
            calibration_matches.add((sample_id, candidates[0][1]))
        calibration_pairs.append((prediction.score, correct))

    ground_truth_count = sum(len(items) for items in targets_by_sample.values())
    true_positive_count = len(matches)
    groups_by_sample = {item.sample_id: item.independent_group_sha256 for item in samples}
    ground_truth_groups = {
        groups_by_sample[sample_id] for sample_id, targets in targets_by_sample.items() if targets
    }
    operating_groups = {groups_by_sample[sample_id] for sample_id, _ in operating}
    f1_groups = ground_truth_groups | operating_groups
    counts = DetectionCountsV1(
        frame_count=len(samples),
        independent_group_count=len({item.independent_group_sha256 for item in samples}),
        ground_truth_count=ground_truth_count,
        ground_truth_independent_group_count=len(ground_truth_groups),
        resolved_prediction_count=len(predictions),
        resolved_prediction_independent_group_count=len(canonical.resolved_groups),
        operating_prediction_count=len(operating),
        operating_prediction_independent_group_count=len(operating_groups),
        true_positive_count=true_positive_count,
        false_positive_count=false_positive_count,
        false_negative_count=ground_truth_count - true_positive_count,
        duplicate_prediction_count=duplicate_count,
        wrong_class_prediction_count=wrong_class_count,
        localization_failure_count=localization_count,
        generic_false_positive_count=generic_count,
        unresolved_prediction_count=canonical.unresolved_count,
        out_of_scope_prediction_count=canonical.out_of_scope_count,
        not_observable_prediction_count=canonical.not_observable_count,
        uncertain_prediction_count=canonical.uncertain_count,
        uncertain_prediction_independent_group_count=len(canonical.uncertain_groups),
        object_candidate_independent_group_count=len(
            canonical.resolved_groups | canonical.uncertain_groups
        ),
        f1_independent_group_count=len(f1_groups),
    )
    average_precision = _mean_average_precision(
        samples,
        predictions,
        (class_filter,) if class_filter is not None else policy_classes,
        policy.ap_iou_thresholds_basis_points,
    )
    return _DetectionEvaluation(
        counts=counts,
        matches=matches,
        errors=tuple(
            sorted(
                errors,
                key=lambda item: (
                    item.sample_id,
                    item.error_kind.value,
                    item.target_id or "",
                    item.prediction_id or "",
                ),
            )
        ),
        calibration_pairs=tuple(calibration_pairs),
        average_precision=average_precision,
    )


def _calibration_error(pairs: Sequence[tuple[float, bool]], bin_count: int) -> float | None:
    if not pairs:
        return None
    bins: list[list[tuple[float, bool]]] = [[] for _ in range(bin_count)]
    for score, correct in pairs:
        index = min(int(score * bin_count), bin_count - 1)
        bins[index].append((score, correct))
    total = len(pairs)
    return sum(
        (len(bucket) / total)
        * abs(
            (sum(score for score, _ in bucket) / len(bucket))
            - (sum(correct for _, correct in bucket) / len(bucket))
        )
        for bucket in bins
        if bucket
    )


def _association_counts(
    samples: Sequence[EvaluationSampleV1],
    results: Mapping[str, WarehouseModelResultV1],
    matches: Mapping[tuple[str, str], str],
    threshold: float,
) -> tuple[AssociationCountsV1, tuple[EvaluationErrorRecordV1, ...]]:
    ground_truth = {
        (sample.sample_id, item.person_target_id, item.item_target_id): item.association_id
        for sample in samples
        for item in sample.ppe_associations
    }
    matched_truth: set[tuple[str, str, str]] = set()
    predicted_count = 0
    true_positive_count = 0
    false_positive_count = 0
    abstained = 0
    predicted_groups: set[str] = set()
    errors: list[EvaluationErrorRecordV1] = []
    for sample in samples:
        result = results[sample.sample_id]
        for association in result.ppe_associations:
            if association.uncertainty.status is UncertaintyStatus.UNCERTAIN:
                abstained += 1
                continue
            if association.score < threshold:
                continue
            predicted_count += 1
            predicted_groups.add(sample.independent_group_sha256)
            person_target = matches.get((sample.sample_id, association.person_observation_id))
            item_target = matches.get((sample.sample_id, association.item_observation_id))
            candidate = (
                sample.sample_id,
                person_target or "",
                item_target or "",
            )
            if candidate in ground_truth and candidate not in matched_truth:
                matched_truth.add(candidate)
                true_positive_count += 1
            else:
                false_positive_count += 1
                errors.append(
                    EvaluationErrorRecordV1(
                        sample_id=sample.sample_id,
                        error_kind=ErrorKind.PPE_ASSOCIATION_FALSE,
                        task_id=WarehouseModelTask.VISIBLE_PPE,
                        prediction_id=association.association_id,
                    )
                )
    for sample_id, person_target, item_target in sorted(set(ground_truth) - matched_truth):
        errors.append(
            EvaluationErrorRecordV1(
                sample_id=sample_id,
                error_kind=ErrorKind.PPE_ASSOCIATION_MISSED,
                task_id=WarehouseModelTask.VISIBLE_PPE,
                target_id=ground_truth[(sample_id, person_target, item_target)],
            )
        )
    return (
        AssociationCountsV1(
            independent_group_count=len({item.independent_group_sha256 for item in samples}),
            ground_truth_count=len(ground_truth),
            ground_truth_independent_group_count=len(
                {sample.independent_group_sha256 for sample in samples if sample.ppe_associations}
            ),
            prediction_count=predicted_count,
            prediction_independent_group_count=len(predicted_groups),
            true_positive_count=true_positive_count,
            false_positive_count=false_positive_count,
            false_negative_count=len(ground_truth) - true_positive_count,
            abstained_prediction_count=abstained,
        ),
        tuple(errors),
    )


def _ppe_visibility_counts(
    samples: Sequence[EvaluationSampleV1],
    results: Mapping[str, WarehouseModelResultV1],
    matches: Mapping[tuple[str, str], str],
) -> tuple[PpeVisibilityCountsV1, tuple[EvaluationErrorRecordV1, ...]]:
    ground_truth = {
        (sample.sample_id, item.person_target_id, item.region): item
        for sample in samples
        for item in sample.person_regions
    }
    sample_groups = {item.sample_id: item.independent_group_sha256 for item in samples}
    matched_truth: set[tuple[str, str, BodyRegion]] = set()
    prediction_count = 0
    exact_match_count = 0
    mismatch_count = 0
    false_prediction_count = 0
    false_visible_count = 0
    false_not_observable_count = 0
    errors: list[EvaluationErrorRecordV1] = []
    observable = {VisibilityStatus.VISIBLE, VisibilityStatus.PARTIALLY_VISIBLE}
    abstained = {VisibilityStatus.NOT_OBSERVABLE, VisibilityStatus.UNKNOWN}

    for sample in samples:
        for prediction in results[sample.sample_id].person_regions:
            prediction_count += 1
            person_target = matches.get((sample.sample_id, prediction.person_observation_id))
            key = (sample.sample_id, person_target or "", prediction.region)
            expected = ground_truth.get(key)
            if expected is None or key in matched_truth:
                false_prediction_count += 1
                errors.append(
                    EvaluationErrorRecordV1(
                        sample_id=sample.sample_id,
                        error_kind=ErrorKind.PPE_VISIBILITY_FALSE,
                        task_id=WarehouseModelTask.VISIBLE_PPE,
                        prediction_id=prediction.person_observation_id,
                    )
                )
                continue
            matched_truth.add(key)
            actual_status = prediction.visibility.status
            if actual_status is expected.expected_visibility:
                exact_match_count += 1
                continue
            mismatch_count += 1
            if actual_status in observable and expected.expected_visibility in abstained:
                false_visible_count += 1
            if actual_status in abstained and expected.expected_visibility in observable:
                false_not_observable_count += 1
            errors.append(
                EvaluationErrorRecordV1(
                    sample_id=sample.sample_id,
                    error_kind=ErrorKind.PPE_VISIBILITY_MISMATCH,
                    task_id=WarehouseModelTask.VISIBLE_PPE,
                    target_id=expected.region_id,
                    prediction_id=prediction.person_observation_id,
                )
            )

    missed = sorted(set(ground_truth) - matched_truth)
    for sample_id, person_target_id, region in missed:
        expected = ground_truth[(sample_id, person_target_id, region)]
        errors.append(
            EvaluationErrorRecordV1(
                sample_id=sample_id,
                error_kind=ErrorKind.PPE_VISIBILITY_MISSED,
                task_id=WarehouseModelTask.VISIBLE_PPE,
                target_id=expected.region_id,
            )
        )
    ground_truth_groups = {sample_groups[sample_id] for sample_id, _, _ in ground_truth}
    observable_truth = {
        key for key, item in ground_truth.items() if item.expected_visibility in observable
    }
    not_observable_truth = set(ground_truth) - observable_truth
    return (
        PpeVisibilityCountsV1(
            independent_group_count=len(set(sample_groups.values())),
            ground_truth_count=len(ground_truth),
            ground_truth_independent_group_count=len(ground_truth_groups),
            observable_ground_truth_count=len(observable_truth),
            observable_ground_truth_independent_group_count=len(
                {sample_groups[sample_id] for sample_id, _, _ in observable_truth}
            ),
            not_observable_ground_truth_count=len(not_observable_truth),
            not_observable_ground_truth_independent_group_count=len(
                {sample_groups[sample_id] for sample_id, _, _ in not_observable_truth}
            ),
            prediction_count=prediction_count,
            exact_match_count=exact_match_count,
            mismatch_count=mismatch_count,
            missed_count=len(missed),
            false_prediction_count=false_prediction_count,
            false_visible_count=false_visible_count,
            false_not_observable_count=false_not_observable_count,
        ),
        tuple(errors),
    )


def _tracking_counts(units: Sequence[TrackingEvaluationUnit]) -> TrackingCountsV1:
    groups = {item.independent_group_sha256 for item in units}
    eligible_groups = {item.independent_group_sha256 for item in units if item.eligible_links > 0}
    track_groups = {item.independent_group_sha256 for item in units if item.ground_truth_tracks > 0}
    return TrackingCountsV1(
        independent_group_count=len(groups),
        evaluation_unit_count=len(units),
        eligible_links=sum(item.eligible_links for item in units),
        eligible_link_independent_group_count=len(eligible_groups),
        correct_links=sum(item.correct_links for item in units),
        ground_truth_tracks=sum(item.ground_truth_tracks for item in units),
        ground_truth_track_independent_group_count=len(track_groups),
        id_switches=sum(item.id_switches for item in units),
        fragmentations=sum(item.fragmentations for item in units),
        missed_events_due_to_break=sum(item.missed_events_due_to_break for item in units),
        false_events_due_to_identity=sum(item.false_events_due_to_identity for item in units),
        boundary_count_errors=sum(item.boundary_count_errors for item in units),
        reset_state_errors=sum(item.reset_state_errors for item in units),
    )


def _decision_counts(
    samples: Sequence[EvaluationSampleV1],
    results: Mapping[str, WarehouseModelResultV1],
    errors: Sequence[EvaluationErrorRecordV1],
) -> tuple[DecisionCountsV1, tuple[EvaluationErrorRecordV1, ...]]:
    errored_tasks = {(item.sample_id, item.task_id) for item in errors}
    case_count = 0
    observable = 0
    not_observable = 0
    decided = 0
    abstained = 0
    decided_error = 0
    unsafe = 0
    decided_groups: set[str] = set()
    not_observable_groups: set[str] = set()
    decision_errors: list[EvaluationErrorRecordV1] = []
    # NO_OBSERVATION is deliberately not a negative scene claim in P4-002.
    decided_statuses = {TaskResultStatus.PRODUCED}
    for sample in samples:
        task_results = {item.task_id: item for item in results[sample.sample_id].task_results}
        for authority in sample.task_observability:
            case_count += 1
            task_result = task_results[authority.task_id]
            is_decided = task_result.status in decided_statuses
            if is_decided:
                decided += 1
                decided_groups.add(sample.independent_group_sha256)
            else:
                abstained += 1
            if authority.expected is ExpectedObservability.OBSERVABLE:
                observable += 1
                if is_decided and (sample.sample_id, authority.task_id) in errored_tasks:
                    decided_error += 1
                    decision_errors.append(
                        EvaluationErrorRecordV1(
                            sample_id=sample.sample_id,
                            error_kind=ErrorKind.TASK_DECISION_ERROR,
                            task_id=authority.task_id,
                        )
                    )
            else:
                not_observable += 1
                not_observable_groups.add(sample.independent_group_sha256)
                if is_decided:
                    unsafe += 1
                    decided_error += 1
                    decision_errors.append(
                        EvaluationErrorRecordV1(
                            sample_id=sample.sample_id,
                            error_kind=ErrorKind.DECIDED_WHEN_NOT_OBSERVABLE,
                            task_id=authority.task_id,
                        )
                    )
    return (
        DecisionCountsV1(
            independent_group_count=len({item.independent_group_sha256 for item in samples}),
            case_count=case_count,
            case_independent_group_count=len(
                {item.independent_group_sha256 for item in samples if item.task_observability}
            ),
            observable_case_count=observable,
            not_observable_case_count=not_observable,
            decided_count=decided,
            decided_independent_group_count=len(decided_groups),
            abstained_count=abstained,
            decided_error_count=decided_error,
            unsafe_decision_count=unsafe,
            not_observable_independent_group_count=len(not_observable_groups),
        ),
        tuple(decision_errors),
    )


def _scope_metrics(
    detection: _DetectionEvaluation,
    decisions: DecisionCountsV1 | None,
    associations: AssociationCountsV1 | None,
    ppe_visibility: PpeVisibilityCountsV1 | None,
    tracking: TrackingCountsV1 | None,
    policy: MeasurementPolicyV1,
) -> tuple[MetricValueV1, ...]:
    counts = detection.counts
    confidence = policy.confidence_level_basis_points
    metrics = [
        _point_metric(
            MetricId.DIAGNOSTIC_INTERPOLATED_BOX_MAP_50_95,
            detection.average_precision,
            counts.ground_truth_count,
            counts.ground_truth_independent_group_count,
        ),
        _proportion_metric(
            MetricId.PRECISION,
            counts.true_positive_count,
            counts.operating_prediction_count,
            counts.operating_prediction_independent_group_count,
            confidence,
        ),
        _proportion_metric(
            MetricId.RECALL,
            counts.true_positive_count,
            counts.ground_truth_count,
            counts.ground_truth_independent_group_count,
            confidence,
        ),
        _point_metric(
            MetricId.F1,
            (
                None
                if (
                    2 * counts.true_positive_count
                    + counts.false_positive_count
                    + counts.false_negative_count
                )
                == 0
                else (2 * counts.true_positive_count)
                / (
                    2 * counts.true_positive_count
                    + counts.false_positive_count
                    + counts.false_negative_count
                )
            ),
            2 * counts.true_positive_count
            + counts.false_positive_count
            + counts.false_negative_count,
            counts.f1_independent_group_count,
        ),
        _point_metric(
            MetricId.FALSE_POSITIVES_PER_FRAME,
            counts.false_positive_count / counts.frame_count,
            counts.frame_count,
            counts.independent_group_count,
        ),
        _proportion_metric(
            MetricId.DUPLICATE_PREDICTION_RATE,
            counts.duplicate_prediction_count,
            counts.operating_prediction_count,
            counts.operating_prediction_independent_group_count,
            confidence,
        ),
        _proportion_metric(
            MetricId.WRONG_CLASS_PREDICTION_RATE,
            counts.wrong_class_prediction_count,
            counts.operating_prediction_count,
            counts.operating_prediction_independent_group_count,
            confidence,
        ),
        _proportion_metric(
            MetricId.LOCALIZATION_FAILURE_RATE,
            counts.localization_failure_count,
            counts.operating_prediction_count,
            counts.operating_prediction_independent_group_count,
            confidence,
        ),
        _point_metric(
            MetricId.CALIBRATION_ECE,
            _calibration_error(detection.calibration_pairs, policy.calibration_bin_count),
            len(detection.calibration_pairs),
            counts.resolved_prediction_independent_group_count,
        ),
        _proportion_metric(
            MetricId.OBJECT_CANDIDATE_RESOLUTION_RATE,
            counts.resolved_prediction_count,
            counts.resolved_prediction_count + counts.uncertain_prediction_count,
            counts.object_candidate_independent_group_count,
            confidence,
        ),
        _proportion_metric(
            MetricId.OBJECT_CANDIDATE_ABSTENTION_RATE,
            counts.uncertain_prediction_count,
            counts.resolved_prediction_count + counts.uncertain_prediction_count,
            counts.object_candidate_independent_group_count,
            confidence,
        ),
    ]
    if decisions is not None:
        metrics.extend(
            (
                _proportion_metric(
                    MetricId.DECISION_COVERAGE,
                    decisions.decided_count,
                    decisions.case_count,
                    decisions.case_independent_group_count,
                    confidence,
                ),
                _proportion_metric(
                    MetricId.DECIDED_ERROR_RISK,
                    decisions.decided_error_count,
                    decisions.decided_count,
                    decisions.decided_independent_group_count,
                    confidence,
                ),
                _proportion_metric(
                    MetricId.ABSTENTION_RATE,
                    decisions.abstained_count,
                    decisions.case_count,
                    decisions.case_independent_group_count,
                    confidence,
                ),
                _proportion_metric(
                    MetricId.UNSAFE_DECISION_RATE,
                    decisions.unsafe_decision_count,
                    decisions.not_observable_case_count,
                    decisions.not_observable_independent_group_count,
                    confidence,
                ),
            )
        )
    if associations is not None:
        metrics.extend(
            (
                _proportion_metric(
                    MetricId.PPE_ASSOCIATION_PRECISION,
                    associations.true_positive_count,
                    associations.prediction_count,
                    associations.prediction_independent_group_count,
                    confidence,
                ),
                _proportion_metric(
                    MetricId.PPE_ASSOCIATION_RECALL,
                    associations.true_positive_count,
                    associations.ground_truth_count,
                    associations.ground_truth_independent_group_count,
                    confidence,
                ),
            )
        )
    if ppe_visibility is not None:
        metrics.extend(
            (
                _proportion_metric(
                    MetricId.PPE_VISIBILITY_ACCURACY,
                    ppe_visibility.exact_match_count,
                    ppe_visibility.ground_truth_count,
                    ppe_visibility.ground_truth_independent_group_count,
                    confidence,
                ),
                _proportion_metric(
                    MetricId.PPE_FALSE_VISIBLE_RATE,
                    ppe_visibility.false_visible_count,
                    ppe_visibility.not_observable_ground_truth_count,
                    ppe_visibility.not_observable_ground_truth_independent_group_count,
                    confidence,
                ),
                _proportion_metric(
                    MetricId.PPE_FALSE_NOT_OBSERVABLE_RATE,
                    ppe_visibility.false_not_observable_count,
                    ppe_visibility.observable_ground_truth_count,
                    ppe_visibility.observable_ground_truth_independent_group_count,
                    confidence,
                ),
            )
        )
    if tracking is not None:
        metrics.extend(
            (
                _proportion_metric(
                    MetricId.TRACK_ASSOCIATION_ACCURACY,
                    tracking.correct_links,
                    tracking.eligible_links,
                    tracking.eligible_link_independent_group_count,
                    confidence,
                ),
                _proportion_metric(
                    MetricId.TRACK_ID_SWITCH_RATE,
                    tracking.id_switches,
                    tracking.eligible_links,
                    tracking.eligible_link_independent_group_count,
                    confidence,
                ),
                _point_metric(
                    MetricId.TRACK_FRAGMENTATIONS_PER_TRACK,
                    (
                        None
                        if tracking.ground_truth_tracks == 0
                        else tracking.fragmentations / tracking.ground_truth_tracks
                    ),
                    tracking.ground_truth_tracks,
                    tracking.ground_truth_track_independent_group_count,
                ),
            )
        )
    return tuple(sorted(metrics, key=lambda item: item.metric_id.value))


def _build_scope_report(
    *,
    scope_kind: ScopeKind,
    scope_key: str,
    identity: CanonicalClass | ManifestReference | str | None,
    samples: tuple[EvaluationSampleV1, ...],
    tracking_units: tuple[TrackingEvaluationUnit, ...],
    results: Mapping[str, WarehouseModelResultV1],
    policy: MeasurementPolicyV1,
) -> tuple[ScopeReportV1, tuple[EvaluationErrorRecordV1, ...]]:
    class_id = cast(CanonicalClass, identity) if scope_kind is ScopeKind.CLASS else None
    detection = _evaluate_detection(samples, results, policy, class_filter=class_id)
    if scope_kind is ScopeKind.CLASS:
        report = ScopeReportV1(
            scope_kind=scope_kind,
            scope_key=scope_key,
            class_id=class_id,
            detection=detection.counts,
            metrics=_scope_metrics(detection, None, None, None, None, policy),
        )
        return report, detection.errors
    if WarehouseModelTask.VISIBLE_PPE in policy.evaluated_tasks:
        association_counts, association_errors = _association_counts(
            samples,
            results,
            detection.matches,
            policy.ppe_association_threshold_basis_points / 10_000.0,
        )
        visibility_counts, visibility_errors = _ppe_visibility_counts(
            samples,
            results,
            detection.matches,
        )
    else:
        association_counts, association_errors = None, ()
        visibility_counts, visibility_errors = None, ()
    tracking_counts = (
        _tracking_counts(tracking_units)
        if WarehouseModelTask.PROCESS_LOCAL_TRACKING in policy.evaluated_tasks and tracking_units
        else None
    )
    all_errors = (*detection.errors, *association_errors, *visibility_errors)
    decision_counts, decision_errors = _decision_counts(samples, results, all_errors)
    all_errors = (*all_errors, *decision_errors)
    report = ScopeReportV1(
        scope_kind=scope_kind,
        scope_key=scope_key,
        source_asset=(
            cast(ManifestReference, identity) if scope_kind is ScopeKind.SOURCE else None
        ),
        slice_id=cast(str, identity) if scope_kind is ScopeKind.SLICE else None,
        detection=detection.counts,
        decisions=decision_counts,
        associations=association_counts,
        ppe_visibility=visibility_counts,
        tracking=tracking_counts,
        metrics=_scope_metrics(
            detection,
            decision_counts,
            association_counts,
            visibility_counts,
            tracking_counts,
            policy,
        ),
    )
    return report, tuple(all_errors)


def _scope_reports(
    corpus: EvaluationCorpusV1,
    results: Mapping[str, WarehouseModelResultV1],
    policy: MeasurementPolicyV1,
) -> tuple[tuple[ScopeReportV1, ...], tuple[EvaluationErrorRecordV1, ...]]:
    reports: list[ScopeReportV1] = []
    all_scope_errors: tuple[EvaluationErrorRecordV1, ...] = ()
    for scope_kind, scope_key, identity, samples in _scope_samples(corpus.samples):
        if scope_kind is ScopeKind.ALL:
            tracking_units = corpus.tracking_units
        elif scope_kind is ScopeKind.SOURCE:
            tracking_units = tuple(
                item for item in corpus.tracking_units if item.source_asset == identity
            )
        elif scope_kind is ScopeKind.SLICE:
            tracking_units = tuple(
                item for item in corpus.tracking_units if identity in item.slice_ids
            )
        else:  # pragma: no cover - _scope_samples has no class scope
            tracking_units = ()
        report, errors = _build_scope_report(
            scope_kind=scope_kind,
            scope_key=scope_key,
            identity=identity,
            samples=samples,
            tracking_units=tracking_units,
            results=results,
            policy=policy,
        )
        reports.append(report)
        if scope_kind is ScopeKind.ALL:
            all_scope_errors = errors
    for operating_point in policy.class_operating_points:
        report, _ = _build_scope_report(
            scope_kind=ScopeKind.CLASS,
            scope_key=f"class.{operating_point.class_id.value}",
            identity=operating_point.class_id,
            samples=corpus.samples,
            tracking_units=(),
            results=results,
            policy=policy,
        )
        reports.append(report)
    return (
        tuple(sorted(reports, key=lambda item: item.scope_key)),
        tuple(
            sorted(
                all_scope_errors,
                key=lambda item: (
                    item.sample_id,
                    item.error_kind.value,
                    item.target_id or "",
                    item.prediction_id or "",
                ),
            )
        ),
    )


def _metric_index(scopes: Sequence[ScopeReportV1]) -> dict[tuple[str, MetricId], MetricValueV1]:
    return {
        (scope.scope_key, metric.metric_id): metric for scope in scopes for metric in scope.metrics
    }


def _gate_results(
    gates: GatePolicyV1,
    scopes: Sequence[ScopeReportV1],
) -> tuple[GateResultV1, ...]:
    scope_index = {item.scope_key: item for item in scopes}
    metric_index = _metric_index(scopes)
    results: list[GateResultV1] = []
    for gate in gates.metric_gates:
        scope = scope_index.get(gate.scope_key)
        metric = metric_index.get((gate.scope_key, gate.metric_id))
        if scope is None:
            outcome = EvaluationOutcome.INSUFFICIENT_EVIDENCE
            reason = GateReason.MISSING_SCOPE
            observed = None
        elif metric is None:
            outcome = EvaluationOutcome.INSUFFICIENT_EVIDENCE
            reason = GateReason.MISSING_METRIC
            observed = None
        elif metric.independent_group_count < gate.minimum_independent_groups:
            outcome = EvaluationOutcome.INSUFFICIENT_EVIDENCE
            reason = GateReason.INSUFFICIENT_GROUPS
            observed = None
        elif metric.value is None:
            outcome = EvaluationOutcome.INSUFFICIENT_EVIDENCE
            reason = GateReason.MISSING_DENOMINATOR
            observed = None
        else:
            observed = metric.value
            if gate.require_confidence_bound:
                observed = (
                    metric.lower_confidence_bound
                    if gate.metric_id in _HIGHER_IS_BETTER
                    else metric.upper_confidence_bound
                )
                if observed is None:
                    outcome = EvaluationOutcome.INSUFFICIENT_EVIDENCE
                    reason = GateReason.MISSING_CONFIDENCE_BOUND
                else:
                    passed = (
                        observed >= gate.threshold
                        if gate.metric_id in _HIGHER_IS_BETTER
                        else observed <= gate.threshold
                    )
                    outcome = EvaluationOutcome.PASS if passed else EvaluationOutcome.FAIL
                    reason = GateReason.THRESHOLD_MET if passed else GateReason.THRESHOLD_BREACHED
            else:
                passed = (
                    observed >= gate.threshold
                    if gate.metric_id in _HIGHER_IS_BETTER
                    else observed <= gate.threshold
                )
                outcome = EvaluationOutcome.PASS if passed else EvaluationOutcome.FAIL
                reason = GateReason.THRESHOLD_MET if passed else GateReason.THRESHOLD_BREACHED
        results.append(
            GateResultV1(
                gate_id=gate.gate_id,
                scope_key=gate.scope_key,
                metric_id=gate.metric_id,
                threshold=gate.threshold,
                minimum_independent_groups=gate.minimum_independent_groups,
                require_confidence_bound=gate.require_confidence_bound,
                observed_value=observed,
                outcome=outcome,
                reason=reason,
            )
        )
    return tuple(results)


def _compatible_baseline(
    subject: EvaluationSubjectV1,
    corpus: BlobIdentity,
    measurement_policy: CanonicalRecordIdentity,
    baseline: EvaluationReportV1,
) -> bool:
    return (
        baseline.subject.dataset == subject.dataset
        and baseline.subject.split == subject.split
        and baseline.subject.conversion == subject.conversion
        and baseline.subject.partition is subject.partition
        and baseline.subject.partition_membership == subject.partition_membership
        and baseline.corpus == corpus
        and baseline.measurement_policy == measurement_policy
    )


def _regression_results(
    requirements: Sequence[RegressionRequirementV1],
    scopes: Sequence[ScopeReportV1],
    *,
    subject: EvaluationSubjectV1,
    corpus: BlobIdentity,
    measurement_policy: CanonicalRecordIdentity,
    baseline: QualifiedBaselineV1 | None,
) -> tuple[RegressionResultV1, ...]:
    current = _metric_index(scopes)
    baseline_report = None if baseline is None else baseline.report
    baseline_metrics = {} if baseline_report is None else _metric_index(baseline_report.scopes)
    comparable = baseline is not None and _compatible_baseline(
        subject, corpus, measurement_policy, baseline.report
    )
    results: list[RegressionResultV1] = []
    for requirement in requirements:
        current_metric = current.get((requirement.scope_key, requirement.metric_id))
        baseline_metric = baseline_metrics.get((requirement.scope_key, requirement.metric_id))
        candidate_value = None if current_metric is None else current_metric.value
        baseline_value = None if baseline_metric is None else baseline_metric.value
        if baseline is None:
            outcome = EvaluationOutcome.INSUFFICIENT_EVIDENCE
            reason = RegressionReason.BASELINE_UNAVAILABLE
            degradation = None
        elif not comparable:
            outcome = EvaluationOutcome.INSUFFICIENT_EVIDENCE
            reason = RegressionReason.BOUNDARY_NOT_COMPARABLE
            degradation = None
        elif (
            current_metric is None
            or baseline_metric is None
            or candidate_value is None
            or baseline_value is None
        ):
            outcome = EvaluationOutcome.INSUFFICIENT_EVIDENCE
            reason = RegressionReason.METRIC_UNAVAILABLE
            degradation = None
        elif (
            current_metric.independent_group_count < requirement.minimum_independent_groups
            or baseline_metric.independent_group_count < requirement.minimum_independent_groups
        ):
            outcome = EvaluationOutcome.INSUFFICIENT_EVIDENCE
            reason = RegressionReason.INSUFFICIENT_GROUPS
            degradation = None
        elif requirement.require_confidence_bound:
            if requirement.metric_id in _HIGHER_IS_BETTER:
                candidate_value = current_metric.lower_confidence_bound
                baseline_value = baseline_metric.upper_confidence_bound
            else:
                candidate_value = current_metric.upper_confidence_bound
                baseline_value = baseline_metric.lower_confidence_bound
            if candidate_value is None or baseline_value is None:
                outcome = EvaluationOutcome.INSUFFICIENT_EVIDENCE
                reason = RegressionReason.MISSING_CONFIDENCE_BOUND
                degradation = None
            else:
                degradation = (
                    baseline_value - candidate_value
                    if requirement.metric_id in _HIGHER_IS_BETTER
                    else candidate_value - baseline_value
                )
                passed = degradation <= requirement.maximum_degradation
                outcome = EvaluationOutcome.PASS if passed else EvaluationOutcome.FAIL
                reason = (
                    RegressionReason.WITHIN_TOLERANCE
                    if passed
                    else RegressionReason.REGRESSION_EXCEEDED
                )
        else:
            degradation = (
                baseline_value - candidate_value
                if requirement.metric_id in _HIGHER_IS_BETTER
                else candidate_value - baseline_value
            )
            passed = degradation <= requirement.maximum_degradation
            outcome = EvaluationOutcome.PASS if passed else EvaluationOutcome.FAIL
            reason = (
                RegressionReason.WITHIN_TOLERANCE
                if passed
                else RegressionReason.REGRESSION_EXCEEDED
            )
        results.append(
            RegressionResultV1(
                regression_id=requirement.regression_id,
                scope_key=requirement.scope_key,
                metric_id=requirement.metric_id,
                baseline_value=baseline_value,
                candidate_value=candidate_value,
                degradation=degradation,
                maximum_degradation=requirement.maximum_degradation,
                minimum_independent_groups=requirement.minimum_independent_groups,
                require_confidence_bound=requirement.require_confidence_bound,
                outcome=outcome,
                reason=reason,
            )
        )
    return tuple(results)


def _repeatability_result(
    selected: EvaluationAttemptV1,
    attempts: Sequence[EvaluationAttemptV1],
    artifacts: Mapping[str, EvaluationArtifact],
    required: int,
) -> RepeatabilityResultV1:
    group_id = selected.repeatability_group_id
    if group_id is None:
        return RepeatabilityResultV1(
            group_id="unassigned-repeatability-group",
            required_attempt_count=required,
            successful_attempt_count=1,
            distinct_prediction_digest_count=1,
            outcome=(
                EvaluationOutcome.PASS if required == 1 else EvaluationOutcome.INSUFFICIENT_EVIDENCE
            ),
        )
    successful = tuple(
        item
        for item in attempts
        if item.repeatability_group_id == group_id and item.outcome is RunOutcome.SUCCEEDED
    )
    digests = {artifacts[item.attempt_id].identity.sha256 for item in successful}
    if len(successful) < required:
        outcome = EvaluationOutcome.INSUFFICIENT_EVIDENCE
    elif len(digests) != 1:
        outcome = EvaluationOutcome.FAIL
    else:
        outcome = EvaluationOutcome.PASS
    return RepeatabilityResultV1(
        group_id=group_id,
        required_attempt_count=required,
        successful_attempt_count=len(successful),
        distinct_prediction_digest_count=len(digests),
        outcome=outcome,
    )


def _overall_outcome(
    *,
    integrity_findings: Sequence[IntegrityFinding],
    repeatability: RepeatabilityResultV1,
    gates: Sequence[GateResultV1],
    regressions: Sequence[RegressionResultV1],
) -> EvaluationOutcome:
    outcomes = [repeatability.outcome]
    outcomes.extend(item.outcome for item in gates)
    outcomes.extend(item.outcome for item in regressions)
    if integrity_findings or EvaluationOutcome.FAIL in outcomes:
        return EvaluationOutcome.FAIL
    if EvaluationOutcome.INSUFFICIENT_EVIDENCE in outcomes:
        return EvaluationOutcome.INSUFFICIENT_EVIDENCE
    return EvaluationOutcome.PASS


def evaluate_model_predictions(
    *,
    report_id: str,
    report_version: int,
    corpus: EvaluationCorpusV1,
    measurement_policy: MeasurementPolicyV1,
    gate_policy: GatePolicyV1,
    attempts: Sequence[EvaluationAttemptV1],
    selected_attempt_id: str,
    baseline: QualifiedBaselineV1 | None = None,
    access_role: EvaluationAccessRole = EvaluationAccessRole.DEVELOPER,
) -> EvaluationResult:
    """Evaluate one selected framework-neutral result set and retain every attempt."""

    try:
        safe_corpus, safe_measurement, safe_gates, safe_attempts = _safe_inputs(
            corpus, measurement_policy, gate_policy, attempts
        )
        identity_model = _EvaluationReportIdentity(
            report_id=report_id,
            report_version=report_version,
            selected_attempt_id=selected_attempt_id,
        )
        safe_baseline = (
            None
            if baseline is None
            else QualifiedBaselineV1.model_validate(baseline.model_dump(mode="python"))
        )
    except (AttributeError, TypeError, ValueError) as error:
        raise EvaluationError("evaluation input is invalid") from error
    if not isinstance(access_role, EvaluationAccessRole):
        raise EvaluationError("evaluation access role is invalid")
    if (
        safe_corpus.subject.partition is DatasetPartition.BLIND_FINAL_TEST
        and access_role is not EvaluationAccessRole.BLIND_FINAL_CUSTODIAN
    ):
        raise BlindEvaluationAccessError(
            "blind-final evaluation requires the separate custodian role"
        )
    _validate_corpus_policy(safe_corpus, safe_measurement)
    selected = next(
        (item for item in safe_attempts if item.attempt_id == identity_model.selected_attempt_id),
        None,
    )
    if selected is None or selected.outcome is not RunOutcome.SUCCEEDED:
        raise EvaluationError("selected evaluation attempt must exist and succeed")

    prediction_artifacts: dict[str, EvaluationArtifact] = {}
    attempt_results: dict[str, dict[str, WarehouseModelResultV1]] = {}
    for attempt in safe_attempts:
        attempt_results[attempt.attempt_id] = _validate_attempt_results(
            safe_corpus,
            attempt,
            require_complete=attempt.outcome is RunOutcome.SUCCEEDED,
        )
        artifact = _attempt_artifact(attempt)
        if artifact is not None:
            prediction_artifacts[attempt.attempt_id] = artifact

    selected_results = attempt_results[selected.attempt_id]
    corpus_artifact = _record_artifact(
        _GroundTruthCorpusArtifactV1(
            corpus_id=safe_corpus.corpus_id,
            corpus_version=safe_corpus.corpus_version,
            dataset=safe_corpus.subject.dataset,
            split=safe_corpus.subject.split,
            conversion=safe_corpus.subject.conversion,
            partition=safe_corpus.subject.partition,
            partition_membership=safe_corpus.subject.partition_membership,
            duplicate_report=safe_corpus.subject.duplicate_report,
            samples=safe_corpus.samples,
            exclusions=safe_corpus.exclusions,
            integrity_findings=safe_corpus.integrity_findings,
            tracking_units=safe_corpus.tracking_units,
        ),
        "application/vnd.warehouse-vpc.evaluation-corpus.v1+json",
    )
    measurement_artifact = _record_artifact(
        safe_measurement, "application/vnd.warehouse-vpc.measurement-policy.v1+json"
    )
    gate_artifact = _record_artifact(
        safe_gates, "application/vnd.warehouse-vpc.evaluation-gate-policy.v1+json"
    )
    baseline_report_artifact = (
        None
        if safe_baseline is None
        else _artifact(
            safe_baseline.report.canonical_bytes(),
            "application/vnd.warehouse-vpc.model-evaluation-report.v1+json",
        )
    )
    scopes, error_records = _scope_reports(
        safe_corpus,
        selected_results,
        safe_measurement,
    )
    error_detail_artifact = _jsonl_artifact(
        (
            EvaluationErrorDetailHeaderV1(
                corpus=corpus_artifact.identity,
                selected_predictions=prediction_artifacts[selected.attempt_id].identity,
                error_count=len(error_records),
            ),
            *error_records,
        ),
        "application/vnd.warehouse-vpc.evaluation-errors.v1+jsonl",
    )
    error_totals: dict[ErrorKind, int] = defaultdict(int)
    for record in error_records:
        error_totals[record.error_kind] += 1
    exclusion_totals: dict[ExclusionReason, int] = defaultdict(int)
    for exclusion in safe_corpus.exclusions:
        exclusion_totals[exclusion.reason] += 1

    summaries = tuple(
        AttemptSummaryV1(
            attempt_id=attempt.attempt_id,
            outcome=attempt.outcome,
            run=attempt.run,
            repeatability_group_id=attempt.repeatability_group_id,
            failure_code=attempt.failure_code,
            result_count=len(attempt.results),
            predictions=(
                None
                if attempt.attempt_id not in prediction_artifacts
                else prediction_artifacts[attempt.attempt_id].identity
            ),
            selected=attempt.attempt_id == selected.attempt_id,
        )
        for attempt in safe_attempts
    )
    repeatability = _repeatability_result(
        selected,
        safe_attempts,
        prediction_artifacts,
        safe_measurement.minimum_exact_repeatability_attempts,
    )
    gate_results = _gate_results(safe_gates, scopes)
    regression_results = _regression_results(
        safe_gates.regression_requirements,
        scopes,
        subject=safe_corpus.subject,
        corpus=corpus_artifact.identity,
        measurement_policy=CanonicalRecordIdentity(
            sha256=measurement_artifact.identity.sha256,
            byte_size=measurement_artifact.identity.byte_size,
        ),
        baseline=safe_baseline,
    )
    report = EvaluationReportV1(
        report_id=identity_model.report_id,
        report_version=identity_model.report_version,
        subject=safe_corpus.subject,
        corpus=corpus_artifact.identity,
        measurement_policy=CanonicalRecordIdentity(
            sha256=measurement_artifact.identity.sha256,
            byte_size=measurement_artifact.identity.byte_size,
        ),
        gate_policy=CanonicalRecordIdentity(
            sha256=gate_artifact.identity.sha256,
            byte_size=gate_artifact.identity.byte_size,
        ),
        selected_attempt_id=selected.attempt_id,
        selected_predictions=prediction_artifacts[selected.attempt_id].identity,
        error_details=error_detail_artifact.identity,
        attempts=summaries,
        scopes=scopes,
        error_counts=tuple(
            ErrorCountV1(error_kind=kind, count=count)
            for kind, count in sorted(error_totals.items(), key=lambda item: item[0].value)
        ),
        exclusion_counts=tuple(
            ExclusionCountV1(reason=reason, count=count)
            for reason, count in sorted(exclusion_totals.items(), key=lambda item: item[0].value)
        ),
        excluded_sample_count=len(safe_corpus.exclusions),
        integrity_findings=safe_corpus.integrity_findings,
        repeatability=repeatability,
        gate_results=gate_results,
        baseline_report=(
            None
            if baseline_report_artifact is None
            else CanonicalRecordIdentity(
                sha256=baseline_report_artifact.identity.sha256,
                byte_size=baseline_report_artifact.identity.byte_size,
            )
        ),
        baseline_qualification=(None if safe_baseline is None else safe_baseline.qualification),
        regression_results=regression_results,
        outcome=_overall_outcome(
            integrity_findings=safe_corpus.integrity_findings,
            repeatability=repeatability,
            gates=gate_results,
            regressions=regression_results,
        ),
    )
    report_artifact = _artifact(
        report.canonical_bytes(),
        "application/vnd.warehouse-vpc.model-evaluation-report.v1+json",
    )
    return EvaluationResult(
        report=report,
        report_artifact=report_artifact,
        corpus_artifact=corpus_artifact,
        measurement_policy_artifact=measurement_artifact,
        gate_policy_artifact=gate_artifact,
        error_detail_artifact=error_detail_artifact,
        prediction_artifacts=tuple(sorted(prediction_artifacts.items())),
        baseline_report_artifact=baseline_report_artifact,
    )


class _EvaluationReportIdentity(ContractModel):
    report_id: EvaluationToken
    report_version: PositiveCount
    selected_attempt_id: EvaluationToken

    @field_validator("report_version", mode="before")
    @classmethod
    def _require_exact_version(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("evaluation report version must be an exact integer")
        return value


def _parse_record_artifact[RecordT: ContractModel](
    artifact: EvaluationArtifact,
    record_type: type[RecordT],
) -> RecordT:
    try:
        value = parse_json_strict(artifact.payload)
        return record_type.model_validate(value)
    except (TypeError, ValueError) as error:
        raise EvaluationError("evaluation record artifact is invalid") from error


def _parse_prediction_artifact(
    artifact: EvaluationArtifact,
) -> tuple[PredictedSampleResult, ...]:
    records: list[PredictedSampleResult] = []
    try:
        lines = artifact.payload.splitlines()
        if not lines or any(not line for line in lines):
            raise ValueError("prediction JSONL contains an empty record")
        for line in lines:
            records.append(PredictedSampleResult.model_validate(parse_json_strict(line)))
    except (TypeError, ValueError) as error:
        raise EvaluationError("evaluation prediction artifact is invalid") from error
    return tuple(records)


def _semantic_replay_evaluation_result(result: EvaluationResult) -> EvaluationResult:
    """Replay exact artifacts so a manifest cannot bless a forged report."""

    try:
        supplied_report = EvaluationReportV1.model_validate(result.report.model_dump(mode="python"))
        report_artifact = EvaluationArtifact(
            payload=result.report_artifact.payload,
            identity=result.report_artifact.identity,
        )
        corpus_artifact = EvaluationArtifact(
            payload=result.corpus_artifact.payload,
            identity=result.corpus_artifact.identity,
        )
        measurement_artifact = EvaluationArtifact(
            payload=result.measurement_policy_artifact.payload,
            identity=result.measurement_policy_artifact.identity,
        )
        gate_artifact = EvaluationArtifact(
            payload=result.gate_policy_artifact.payload,
            identity=result.gate_policy_artifact.identity,
        )
        error_artifact = EvaluationArtifact(
            payload=result.error_detail_artifact.payload,
            identity=result.error_detail_artifact.identity,
        )
        prediction_artifacts = {
            attempt_id: EvaluationArtifact(payload=artifact.payload, identity=artifact.identity)
            for attempt_id, artifact in result.prediction_artifacts
        }
    except (AttributeError, TypeError, ValueError) as error:
        raise EvaluationError("evaluation result artifact set is invalid") from error
    if len(prediction_artifacts) != len(result.prediction_artifacts):
        raise EvaluationError("evaluation prediction artifact identities must be unique")

    parsed_report = EvaluationReportV1.from_json(report_artifact.payload)
    if supplied_report != parsed_report:
        raise EvaluationError("evaluation report object does not match its exact artifact")
    corpus_record = _parse_record_artifact(
        corpus_artifact,
        _GroundTruthCorpusArtifactV1,
    )
    measurement_policy = _parse_record_artifact(
        measurement_artifact,
        MeasurementPolicyV1,
    )
    gate_policy = _parse_record_artifact(gate_artifact, GatePolicyV1)
    corpus = EvaluationCorpusV1(
        corpus_id=corpus_record.corpus_id,
        corpus_version=corpus_record.corpus_version,
        subject=parsed_report.subject,
        samples=corpus_record.samples,
        exclusions=corpus_record.exclusions,
        integrity_findings=corpus_record.integrity_findings,
        tracking_units=corpus_record.tracking_units,
    )

    attempts: list[EvaluationAttemptV1] = []
    referenced_prediction_ids: set[str] = set()
    for summary in parsed_report.attempts:
        predictions: tuple[PredictedSampleResult, ...] = ()
        if summary.predictions is not None:
            artifact = prediction_artifacts.get(summary.attempt_id)
            if artifact is None or artifact.identity != summary.predictions:
                raise EvaluationError("attempt summary does not bind its prediction artifact")
            predictions = _parse_prediction_artifact(artifact)
            referenced_prediction_ids.add(summary.attempt_id)
        if len(predictions) != summary.result_count:
            raise EvaluationError("attempt result count does not match its prediction artifact")
        attempts.append(
            EvaluationAttemptV1(
                attempt_id=summary.attempt_id,
                outcome=summary.outcome,
                run=summary.run,
                repeatability_group_id=summary.repeatability_group_id,
                failure_code=summary.failure_code,
                results=predictions,
            )
        )
    if referenced_prediction_ids != set(prediction_artifacts):
        raise EvaluationError("evaluation result contains an unreferenced prediction artifact")

    baseline: QualifiedBaselineV1 | None = None
    baseline_artifact: EvaluationArtifact | None = None
    if parsed_report.baseline_report is not None:
        supplied_baseline_artifact = result.baseline_report_artifact
        if supplied_baseline_artifact is None or parsed_report.baseline_qualification is None:
            raise EvaluationError("qualified baseline artifact is unavailable")
        baseline_artifact = EvaluationArtifact(
            payload=supplied_baseline_artifact.payload,
            identity=supplied_baseline_artifact.identity,
        )
        expected_baseline_identity = CanonicalRecordIdentity(
            sha256=baseline_artifact.identity.sha256,
            byte_size=baseline_artifact.identity.byte_size,
        )
        if expected_baseline_identity != parsed_report.baseline_report:
            raise EvaluationError("qualified baseline artifact does not match the report")
        baseline = QualifiedBaselineV1(
            report=EvaluationReportV1.from_json(baseline_artifact.payload),
            qualification=parsed_report.baseline_qualification,
        )
    elif result.baseline_report_artifact is not None:
        raise EvaluationError("evaluation result contains an unreferenced baseline artifact")

    replayed = evaluate_model_predictions(
        report_id=parsed_report.report_id,
        report_version=parsed_report.report_version,
        corpus=corpus,
        measurement_policy=measurement_policy,
        gate_policy=gate_policy,
        attempts=tuple(attempts),
        selected_attempt_id=parsed_report.selected_attempt_id,
        baseline=baseline,
        access_role=(
            EvaluationAccessRole.BLIND_FINAL_CUSTODIAN
            if parsed_report.subject.partition is DatasetPartition.BLIND_FINAL_TEST
            else EvaluationAccessRole.DEVELOPER
        ),
    )
    artifact_pairs = (
        ("report", replayed.report_artifact, report_artifact),
        ("corpus", replayed.corpus_artifact, corpus_artifact),
        ("measurement policy", replayed.measurement_policy_artifact, measurement_artifact),
        ("gate policy", replayed.gate_policy_artifact, gate_artifact),
        ("error detail", replayed.error_detail_artifact, error_artifact),
    )
    for label, replayed_artifact, supplied_artifact in artifact_pairs:
        if replayed_artifact != supplied_artifact:
            raise EvaluationError(f"replayed {label} artifact does not match the supplied result")
    if replayed.prediction_artifacts != tuple(sorted(prediction_artifacts.items())):
        raise EvaluationError("replayed prediction artifacts do not match the supplied result")
    if replayed.baseline_report_artifact != baseline_artifact:
        raise EvaluationError("replayed baseline artifact does not match the supplied result")
    return replayed


def build_evaluation_run_manifest(
    *,
    result: EvaluationResult,
    run: RunRecord,
) -> ManifestDocumentV1:
    """Bind one successful report to the existing P4-003 evaluation-run manifest."""

    result = _semantic_replay_evaluation_result(result)
    try:
        safe_report = EvaluationReportV1.model_validate(result.report.model_dump(mode="python"))
        safe_run = RunRecord.model_validate(run.model_dump(mode="python"))
        safe_report_artifact = EvaluationArtifact(
            payload=result.report_artifact.payload,
            identity=result.report_artifact.identity,
        )
        safe_corpus_artifact = EvaluationArtifact(
            payload=result.corpus_artifact.payload,
            identity=result.corpus_artifact.identity,
        )
        safe_measurement_artifact = EvaluationArtifact(
            payload=result.measurement_policy_artifact.payload,
            identity=result.measurement_policy_artifact.identity,
        )
        safe_gate_artifact = EvaluationArtifact(
            payload=result.gate_policy_artifact.payload,
            identity=result.gate_policy_artifact.identity,
        )
        safe_error_artifact = EvaluationArtifact(
            payload=result.error_detail_artifact.payload,
            identity=result.error_detail_artifact.identity,
        )
        safe_prediction_artifact = EvaluationArtifact(
            payload=result.prediction_artifact_for(safe_report.selected_attempt_id).payload,
            identity=result.prediction_artifact_for(safe_report.selected_attempt_id).identity,
        )
    except (AttributeError, TypeError, ValueError) as error:
        raise EvaluationError("evaluation manifest input is invalid") from error
    if safe_report_artifact.payload != safe_report.canonical_bytes():
        raise EvaluationError("evaluation result does not bind its exact report bytes")
    measurement_identity = CanonicalRecordIdentity(
        sha256=safe_measurement_artifact.identity.sha256,
        byte_size=safe_measurement_artifact.identity.byte_size,
    )
    gate_identity = CanonicalRecordIdentity(
        sha256=safe_gate_artifact.identity.sha256,
        byte_size=safe_gate_artifact.identity.byte_size,
    )
    if (
        safe_report.corpus != safe_corpus_artifact.identity
        or safe_report.measurement_policy != measurement_identity
        or safe_report.gate_policy != gate_identity
        or safe_report.error_details != safe_error_artifact.identity
        or safe_report.selected_predictions != safe_prediction_artifact.identity
    ):
        raise EvaluationError("evaluation result artifact set does not match the report")
    if safe_run.outcome is not RunOutcome.SUCCEEDED:
        raise EvaluationError("a completed evaluation report requires a successful run")
    selected_summary = next(item for item in safe_report.attempts if item.selected)
    if safe_run != selected_summary.run:
        raise EvaluationError("evaluation manifest must use the selected attempt's exact run")
    subject = safe_report.subject
    return ManifestDocumentV1.create(
        EvaluationRunManifestBody(
            run=safe_run,
            model_artifact=subject.model_artifact,
            dataset=subject.dataset,
            split=subject.split,
            conversion=subject.conversion,
            partitions=(subject.partition,),
            predictions=safe_report.selected_predictions,
            report=safe_report_artifact.identity,
        )
    )


__all__ = [
    "EVALUATION_METRIC_SUITE_VERSION",
    "EVALUATION_SCHEMA_VERSION",
    "MAX_EVALUATION_ARTIFACT_BYTES",
    "MAX_EVALUATION_ATTEMPTS",
    "MAX_EVALUATION_RESULTS",
    "MAX_EVALUATION_SAMPLES",
    "AssociationCountsV1",
    "BlindEvaluationAccessError",
    "ClassOperatingPoint",
    "ConfidenceMethod",
    "DecisionCountsV1",
    "DetectionCountsV1",
    "ErrorCountV1",
    "ErrorKind",
    "EvaluationAccessRole",
    "EvaluationArtifact",
    "EvaluationAttemptV1",
    "EvaluationCorpusV1",
    "EvaluationError",
    "EvaluationErrorRecordV1",
    "EvaluationExclusion",
    "EvaluationOutcome",
    "EvaluationReportV1",
    "EvaluationResult",
    "EvaluationSampleV1",
    "EvaluationSubjectV1",
    "ExclusionCountV1",
    "ExclusionReason",
    "ExpectedObservability",
    "GatePolicyV1",
    "GateReason",
    "GateResultV1",
    "GroundTruthObject",
    "GroundTruthPersonRegion",
    "GroundTruthPpeAssociation",
    "IntegrityFinding",
    "IntegrityFindingKind",
    "MeasurementPolicyV1",
    "MetricGateV1",
    "MetricId",
    "MetricValueV1",
    "PpeVisibilityCountsV1",
    "PredictedSampleResult",
    "QualifiedBaselineV1",
    "RegressionReason",
    "RegressionRequirementV1",
    "RegressionResultV1",
    "RepeatabilityResultV1",
    "ScopeKind",
    "ScopeReportV1",
    "TaskObservability",
    "TrackingCountsV1",
    "TrackingEvaluationUnit",
    "UnsupportedEvaluationReportVersion",
    "build_evaluation_run_manifest",
    "evaluate_model_predictions",
]
