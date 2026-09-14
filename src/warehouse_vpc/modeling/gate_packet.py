"""Canonical P4-014 numeric-gate and experiment-matrix proposal."""

from __future__ import annotations

import hashlib
from enum import StrEnum
from typing import Annotated, Literal, cast

from pydantic import Field, Strict, StrictBool, StringConstraints, field_validator, model_validator

from warehouse_vpc.contracts.canonical import JsonValue, canonical_bytes, parse_json_strict
from warehouse_vpc.contracts.envelope import Sha256Digest
from warehouse_vpc.contracts.model import ContractModel
from warehouse_vpc.modeling.contracts import (
    TASK_CLASS_BOUNDARIES,
    CanonicalClass,
    WarehouseModelTask,
)
from warehouse_vpc.modeling.final_data_disposition import (
    ArtifactIdentityV1,
    EvidenceDisposition,
    P4013DispositionReportV1,
)

P4_014_GATE_PACKET_SCHEMA_VERSION = 1
MAX_P4_014_GATE_PACKET_BYTES = 256 * 1024

type GateToken = Annotated[
    str,
    StringConstraints(
        strict=True,
        min_length=1,
        max_length=128,
        pattern=r"^[a-z0-9][a-z0-9]*(?:[._-][a-z0-9]+)*$",
    ),
]
type PositiveCount = Annotated[int, Strict(), Field(ge=1, le=(2**53) - 1)]
type NonNegativeCount = Annotated[int, Strict(), Field(ge=0, le=(2**53) - 1)]
type BasisPoints = Annotated[int, Strict(), Field(ge=0, le=10_000)]

_P4_013_REPORT = (
    "7a6c3a9495a34dacfc14e9db6fd87a01908235733f8915d00bde2fc98012e599",
    6_523,
)
_YOLO26S_ARTIFACT = (
    "646f8bc3fe0a656803d95c294f7852321748cb29d13466a1af8862e2db384a1b",
    20_422_725,
)
_YOLO26S_SOURCE_MANIFEST = (
    "21c7184997a189207c35df8f7546cf455c5752bb0a8ac5118bf785aaec944e30"
)
_CURRENT_GAPS = (
    "complete-development-evaluation-evidence-unavailable",
    "hard-negative-evidence-unavailable",
    "independent-final-test-unavailable",
    "model-result-ppe-association-adapter-unavailable",
    "partial-label-loss-adapter-unavailable",
    "temporal-tracking-evidence-unavailable",
)
_CURRENT_SUPPORTED_CLASSES = {
    WarehouseModelTask.PEOPLE: (CanonicalClass.PERSON,),
    WarehouseModelTask.POWERED_VEHICLES: (
        CanonicalClass.FORKLIFT,
        CanonicalClass.MOBILE_INDUSTRIAL_ROBOT,
    ),
    WarehouseModelTask.PALLETS_AND_LOAD_UNITS: (
        CanonicalClass.PALLET,
        CanonicalClass.SMALL_LOAD_CARRIER,
    ),
    WarehouseModelTask.VISIBLE_PPE: (
        CanonicalClass.EYE_PROTECTION,
        CanonicalClass.HARD_HAT,
        CanonicalClass.HIGH_VISIBILITY_GARMENT,
        CanonicalClass.PROTECTIVE_GLOVES,
        CanonicalClass.SAFETY_FOOTWEAR,
    ),
    WarehouseModelTask.CLASS_BOUNDED_OBSTRUCTIONS: (
        CanonicalClass.CART,
        CanonicalClass.LADDER,
    ),
}
_UNSUPPORTED_CLASSES = (
    CanonicalClass.HEARING_PROTECTION,
    CanonicalClass.POWERED_PALLET_TRUCK,
)
_REQUIRED_DETECTION_REPORTING_DIMENSIONS = (
    "capture-origin-real-synthetic",
    "crowding-level",
    "lighting-condition",
    "negative-scene-type",
    "object-area-band",
    "occlusion-level",
    "source-id",
    "truncation-level",
    "viewpoint",
    "visibility-state",
    "warehouse-subtype",
)
_REQUIRED_TEMPORAL_REPORTING_DIMENSIONS = (
    "duration-band",
    "entry-exit-state",
    "motion-state",
    "recovery-state",
    "source-interruption-state",
)


class GatePacketState(StrEnum):
    PROPOSED = "PROPOSED"


class GateDecisionOutcome(StrEnum):
    PASS = "PASS"  # noqa: S105 - evaluation verdict, not a credential
    FAIL = "FAIL"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
    NOT_COMPARABLE = "NOT_COMPARABLE"
    UNSUPPORTED = "UNSUPPORTED"


class ProductImpact(StrEnum):
    MODERATE = "MODERATE"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class GateDirection(StrEnum):
    MINIMUM = "MINIMUM"
    MAXIMUM = "MAXIMUM"
    EXACT_ZERO = "EXACT_ZERO"


class GateMetric(StrEnum):
    PRECISION = "PRECISION"
    RECALL = "RECALL"
    CALIBRATION_ECE = "CALIBRATION_ECE"
    DECISION_COVERAGE = "DECISION_COVERAGE"
    DECIDED_ERROR_RISK = "DECIDED_ERROR_RISK"
    UNSAFE_DECISION_RATE = "UNSAFE_DECISION_RATE"
    PPE_ASSOCIATION_PRECISION = "PPE_ASSOCIATION_PRECISION"
    PPE_ASSOCIATION_RECALL = "PPE_ASSOCIATION_RECALL"
    PPE_VISIBILITY_ACCURACY = "PPE_VISIBILITY_ACCURACY"
    PPE_FALSE_VISIBLE_RATE = "PPE_FALSE_VISIBLE_RATE"
    PPE_FALSE_NOT_OBSERVABLE_RATE = "PPE_FALSE_NOT_OBSERVABLE_RATE"
    NEGATIVE_FRAME_FALSE_POSITIVE_RATE = "NEGATIVE_FRAME_FALSE_POSITIVE_RATE"
    HOTA = "HOTA"
    DETECTION_ACCURACY = "DETECTION_ACCURACY"
    ASSOCIATION_ACCURACY = "ASSOCIATION_ACCURACY"
    ID_SWITCHES_PER_TRACK = "ID_SWITCHES_PER_TRACK"
    FRAGMENTATIONS_PER_TRACK = "FRAGMENTATIONS_PER_TRACK"
    RESET_STATE_ERRORS = "RESET_STATE_ERRORS"


class ConfidenceMethod(StrEnum):
    GROUPED_PERCENTILE_BOOTSTRAP = "GROUPED_PERCENTILE_BOOTSTRAP"
    EXACT_POISSON_RATE = "EXACT_POISSON_RATE"
    WILSON_INDEPENDENT_TRIAL = "WILSON_INDEPENDENT_TRIAL"


class ExperimentKind(StrEnum):
    BASELINE_EVALUATION = "BASELINE_EVALUATION"
    ADAPTER_QUALIFICATION = "ADAPTER_QUALIFICATION"
    TRAINING_SMOKE = "TRAINING_SMOKE"
    SMALL_CANDIDATE_TRAINING = "SMALL_CANDIDATE_TRAINING"
    MODEL_RESULT_ADAPTER_QUALIFICATION = "MODEL_RESULT_ADAPTER_QUALIFICATION"
    CANDIDATE_EVALUATION = "CANDIDATE_EVALUATION"
    TRACKER_QUALIFICATION = "TRACKER_QUALIFICATION"
    EXPORT_EQUIVALENCE = "EXPORT_EQUIVALENCE"
    BLIND_FINAL_EVALUATION = "BLIND_FINAL_EVALUATION"


class EvidenceRole(StrEnum):
    POSITIVE_DEVELOPMENT = "POSITIVE_DEVELOPMENT"
    COMPLETE_DEVELOPMENT_EVALUATION = "COMPLETE_DEVELOPMENT_EVALUATION"
    HARD_NEGATIVE = "HARD_NEGATIVE"
    TRAINED_CANDIDATE = "TRAINED_CANDIDATE"
    TEMPORAL_TRACKING = "TEMPORAL_TRACKING"
    BLIND_FINAL = "BLIND_FINAL"


class P4014EvidenceBindingsV1(ContractModel):
    p4_013_report: ArtifactIdentityV1
    p4_013_runner_bundle_sha256: Sha256Digest
    yolo26s_artifact: ArtifactIdentityV1
    yolo26s_source_manifest_sha256: Sha256Digest
    gate_packet_runner_sha256: Sha256Digest

    @field_validator("p4_013_report", "yolo26s_artifact", mode="before")
    @classmethod
    def _revalidate_artifact(cls, value: object) -> object:
        if isinstance(value, ContractModel):
            return value.model_dump(mode="python")
        return value

    @model_validator(mode="after")
    def _require_exact_inputs(self) -> P4014EvidenceBindingsV1:
        if (
            (self.p4_013_report.sha256, self.p4_013_report.byte_size) != _P4_013_REPORT
            or (self.yolo26s_artifact.sha256, self.yolo26s_artifact.byte_size)
            != _YOLO26S_ARTIFACT
            or self.yolo26s_source_manifest_sha256 != _YOLO26S_SOURCE_MANIFEST
        ):
            raise ValueError("P4-014 inputs do not match the exact current evidence")
        return self


class CurrentEvidenceAvailabilityV1(ContractModel):
    target_complete_development_evaluation_available: Literal[False] = False
    qualified_negative_record_count: Literal[0] = 0
    qualified_negative_independent_group_count: Literal[0] = 0
    qualified_negative_duration_milliseconds: Literal[0] = 0
    qualifying_temporal_sequence_count: Literal[0] = 0
    qualifying_temporal_frame_count: Literal[0] = 0
    qualifying_temporal_track_count: Literal[0] = 0
    blind_final_eligible_record_count: Literal[0] = 0
    new_data_acquisition_authorized: Literal[False] = False

    @field_validator(
        "qualified_negative_record_count",
        "qualified_negative_independent_group_count",
        "qualified_negative_duration_milliseconds",
        "qualifying_temporal_sequence_count",
        "qualifying_temporal_frame_count",
        "qualifying_temporal_track_count",
        "blind_final_eligible_record_count",
        mode="before",
    )
    @classmethod
    def _require_exact_integer(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("current-evidence counts must be exact integers")
        return value

    @field_validator(
        "target_complete_development_evaluation_available",
        "new_data_acquisition_authorized",
        mode="before",
    )
    @classmethod
    def _require_exact_boolean(cls, value: object) -> object:
        if type(value) is not bool:
            raise ValueError("current-evidence flags must be booleans")
        return value


class GateDecisionBehaviorV1(ContractModel):
    missing_scope_denominator_bound_or_evidence: Literal[
        GateDecisionOutcome.INSUFFICIENT_EVIDENCE
    ] = GateDecisionOutcome.INSUFFICIENT_EVIDENCE
    adequately_powered_threshold_breach: Literal[GateDecisionOutcome.FAIL] = (
        GateDecisionOutcome.FAIL
    )
    every_required_gate_met: Literal[GateDecisionOutcome.PASS] = GateDecisionOutcome.PASS
    unsupported_task_or_class: Literal[GateDecisionOutcome.UNSUPPORTED] = (
        GateDecisionOutcome.UNSUPPORTED
    )
    baseline_without_shared_task_boundary: Literal[GateDecisionOutcome.NOT_COMPARABLE] = (
        GateDecisionOutcome.NOT_COMPARABLE
    )
    aggregate_may_override_required_failure: Literal[False] = False
    zero_denominator_may_mean_zero_error: Literal[False] = False

    @field_validator(
        "aggregate_may_override_required_failure", "zero_denominator_may_mean_zero_error", mode="before"
    )
    @classmethod
    def _require_exact_boolean(cls, value: object) -> object:
        if type(value) is not bool:
            raise ValueError("gate-decision flags must be booleans")
        return value


class ConfidencePlanV1(ContractModel):
    primary_method: Literal[ConfidenceMethod.GROUPED_PERCENTILE_BOOTSTRAP] = (
        ConfidenceMethod.GROUPED_PERCENTILE_BOOTSTRAP
    )
    confidence_level_basis_points: Literal[9_500] = 9_500
    bootstrap_resamples: Literal[10_000] = 10_000
    bootstrap_seed: Literal[4_014_001] = 4_014_001
    independent_unit: Literal["source-group"] = "source-group"
    duration_rate_method: Literal[ConfidenceMethod.EXACT_POISSON_RATE] = (
        ConfidenceMethod.EXACT_POISSON_RATE
    )
    one_trial_per_group_method: Literal[ConfidenceMethod.WILSON_INDEPENDENT_TRIAL] = (
        ConfidenceMethod.WILSON_INDEPENDENT_TRIAL
    )
    one_sided_release_bounds_required: Literal[True] = True
    point_estimate_alone_may_pass: Literal[False] = False

    @field_validator(
        "confidence_level_basis_points", "bootstrap_resamples", "bootstrap_seed", mode="before"
    )
    @classmethod
    def _require_exact_integer(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("confidence-plan values must be exact integers")
        return value

    @field_validator(
        "one_sided_release_bounds_required", "point_estimate_alone_may_pass", mode="before"
    )
    @classmethod
    def _require_exact_boolean(cls, value: object) -> object:
        if type(value) is not bool:
            raise ValueError("confidence-plan flags must be booleans")
        return value


class TaskGateProfileV1(ContractModel):
    task_id: WarehouseModelTask
    classes: tuple[CanonicalClass, ...] = Field(min_length=1, max_length=8)
    false_positive_impact: ProductImpact
    false_negative_impact: ProductImpact
    wrong_decision_impact: ProductImpact
    minimum_precision_basis_points: BasisPoints
    minimum_recall_basis_points: BasisPoints
    maximum_calibration_ece_basis_points: BasisPoints
    minimum_independent_groups_per_class: PositiveCount
    minimum_eligible_truth_per_class: PositiveCount
    minimum_eligible_predictions_per_class: PositiveCount

    @field_validator("classes")
    @classmethod
    def _sort_classes(cls, values: tuple[CanonicalClass, ...]) -> tuple[CanonicalClass, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.value))
        if len(set(ordered)) != len(ordered):
            raise ValueError("task-gate classes must be unique")
        return ordered

    @model_validator(mode="after")
    def _validate_task_classes(self) -> TaskGateProfileV1:
        if self.task_id is WarehouseModelTask.PROCESS_LOCAL_TRACKING:
            raise ValueError("tracking uses its separate temporal gates")
        if not set(self.classes).issubset(TASK_CLASS_BOUNDARIES[self.task_id]):
            raise ValueError("task-gate class is outside its task boundary")
        if any(item in _UNSUPPORTED_CLASSES for item in self.classes):
            raise ValueError("an unsupported class cannot receive a passing gate")
        return self


class CriticalSliceGateV1(ContractModel):
    slice_id: GateToken
    task_id: WarehouseModelTask
    metric: GateMetric
    direction: GateDirection
    threshold_basis_points: BasisPoints
    minimum_independent_groups: PositiveCount
    minimum_eligible_trials: PositiveCount
    every_applicable_class_must_pass: Literal[True] = True

    @field_validator("every_applicable_class_must_pass", mode="before")
    @classmethod
    def _require_exact_boolean(cls, value: object) -> object:
        if type(value) is not bool:
            raise ValueError("critical-slice flags must be booleans")
        return value

    @model_validator(mode="after")
    def _validate_direction(self) -> CriticalSliceGateV1:
        lower_is_better = {
            GateMetric.CALIBRATION_ECE,
            GateMetric.DECIDED_ERROR_RISK,
            GateMetric.UNSAFE_DECISION_RATE,
            GateMetric.PPE_FALSE_VISIBLE_RATE,
            GateMetric.PPE_FALSE_NOT_OBSERVABLE_RATE,
            GateMetric.NEGATIVE_FRAME_FALSE_POSITIVE_RATE,
        }
        if (self.metric in lower_is_better) != (self.direction is GateDirection.MAXIMUM):
            raise ValueError("critical-slice gate direction disagrees with its metric")
        return self


class PpeDecisionGatesV1(ContractModel):
    minimum_association_precision_basis_points: Literal[9_000] = 9_000
    minimum_association_recall_basis_points: Literal[9_000] = 9_000
    minimum_visibility_accuracy_basis_points: Literal[9_000] = 9_000
    maximum_false_visible_basis_points: Literal[500] = 500
    maximum_false_not_observable_basis_points: Literal[1_000] = 1_000
    minimum_decision_coverage_basis_points: Literal[7_000] = 7_000
    maximum_decided_error_risk_basis_points: Literal[1_000] = 1_000
    maximum_unsafe_decision_rate_basis_points: Literal[200] = 200
    minimum_independent_groups: Literal[75] = 75
    minimum_association_trials: Literal[100] = 100
    minimum_not_observable_trials: Literal[50] = 50
    every_ppe_class_must_pass_separately: Literal[True] = True

    @field_validator(
        "minimum_association_precision_basis_points",
        "minimum_association_recall_basis_points",
        "minimum_visibility_accuracy_basis_points",
        "maximum_false_visible_basis_points",
        "maximum_false_not_observable_basis_points",
        "minimum_decision_coverage_basis_points",
        "maximum_decided_error_risk_basis_points",
        "maximum_unsafe_decision_rate_basis_points",
        "minimum_independent_groups",
        "minimum_association_trials",
        "minimum_not_observable_trials",
        mode="before",
    )
    @classmethod
    def _require_exact_integer(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("PPE gate values must be exact integers")
        return value

    @field_validator("every_ppe_class_must_pass_separately", mode="before")
    @classmethod
    def _require_exact_boolean(cls, value: object) -> object:
        if type(value) is not bool:
            raise ValueError("PPE gate flags must be booleans")
        return value


class DevelopmentEvaluationMinimumV1(ContractModel):
    target_complete_annotations_required: Literal[True] = True
    independent_group_metadata_required: Literal[True] = True
    every_task_class_and_slice_minimum_required: Literal[True] = True
    isolated_from_training_and_validation: Literal[True] = True
    missing_target_labels_may_mean_absent: Literal[False] = False

    @field_validator("*", mode="before")
    @classmethod
    def _require_exact_boolean(cls, value: object) -> object:
        if type(value) is not bool:
            raise ValueError("development-evaluation flags must be booleans")
        return value


class RequiredSliceReportingPlanV1(ContractModel):
    detection_dimensions: tuple[GateToken, ...] = Field(min_length=11, max_length=11)
    temporal_dimensions: tuple[GateToken, ...] = Field(min_length=5, max_length=5)
    cell_definition: Literal["one-dimension-by-task-class"] = (
        "one-dimension-by-task-class"
    )
    minimum_independent_groups_per_eligible_cell: Literal[30] = 30
    minimum_eligible_trials_per_eligible_cell: Literal[40] = 40
    every_eligible_cell_reported: Literal[True] = True
    applicability_and_values_frozen_before_execution: Literal[True] = True
    inapplicable_cells_explicit: Literal[True] = True
    insufficient_cells_may_be_merged_away: Literal[False] = False
    rule_and_multi_rule_slices_deferred_to: Literal["phase-5"] = "phase-5"

    @field_validator("detection_dimensions")
    @classmethod
    def _require_exact_detection_dimensions(
        cls, values: tuple[str, ...]
    ) -> tuple[str, ...]:
        ordered = tuple(sorted(values))
        if ordered != _REQUIRED_DETECTION_REPORTING_DIMENSIONS:
            raise ValueError("required detection dimensions do not match the approved protocol")
        return ordered

    @field_validator("temporal_dimensions")
    @classmethod
    def _require_exact_temporal_dimensions(
        cls, values: tuple[str, ...]
    ) -> tuple[str, ...]:
        ordered = tuple(sorted(values))
        if ordered != _REQUIRED_TEMPORAL_REPORTING_DIMENSIONS:
            raise ValueError("required temporal dimensions do not match the approved protocol")
        return ordered

    @field_validator(
        "minimum_independent_groups_per_eligible_cell",
        "minimum_eligible_trials_per_eligible_cell",
        mode="before",
    )
    @classmethod
    def _require_exact_integer(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("required-slice counts must be exact integers")
        return value

    @field_validator(
        "every_eligible_cell_reported",
        "applicability_and_values_frozen_before_execution",
        "inapplicable_cells_explicit",
        "insufficient_cells_may_be_merged_away",
        mode="before",
    )
    @classmethod
    def _require_exact_boolean(cls, value: object) -> object:
        if type(value) is not bool:
            raise ValueError("required-slice flags must be booleans")
        return value


class TaskDecisionGatesV1(ContractModel):
    minimum_decision_coverage_basis_points: Literal[8_000] = 8_000
    maximum_decided_error_risk_basis_points: Literal[1_000] = 1_000
    maximum_unsafe_decision_rate_basis_points: Literal[200] = 200
    minimum_independent_groups: Literal[75] = 75
    minimum_decision_cases: Literal[100] = 100
    minimum_not_observable_cases: Literal[50] = 50

    @field_validator("*", mode="before")
    @classmethod
    def _require_exact_integer(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("task-decision gate values must be exact integers")
        return value


class DetectionMetricPlanV1(ContractModel):
    box_ap_implementation: Literal["pycocotools.cocoeval"] = "pycocotools.cocoeval"
    box_ap_iou_thresholds_basis_points: tuple[
        Literal[5_000, 5_500, 6_000, 6_500, 7_000, 7_500, 8_000, 8_500, 9_000, 9_500], ...
    ] = (5_000, 5_500, 6_000, 6_500, 7_000, 7_500, 8_000, 8_500, 9_000, 9_500)
    operating_iou_threshold_basis_points: Literal[5_000] = 5_000
    per_class_results_required: Literal[True] = True
    per_area_results_required: Literal[True] = True
    ap50_only_may_pass: Literal[False] = False
    ap_is_sole_release_gate: Literal[False] = False

    @field_validator("operating_iou_threshold_basis_points", mode="before")
    @classmethod
    def _require_exact_integer(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("detection-metric values must be exact integers")
        return value

    @field_validator("box_ap_iou_thresholds_basis_points", mode="before")
    @classmethod
    def _require_exact_thresholds(cls, value: object) -> object:
        if not isinstance(value, tuple | list) or any(type(item) is not int for item in value):
            raise ValueError("detection-metric thresholds must be exact integers")
        return value

    @field_validator(
        "per_class_results_required",
        "per_area_results_required",
        "ap50_only_may_pass",
        "ap_is_sole_release_gate",
        mode="before",
    )
    @classmethod
    def _require_exact_boolean(cls, value: object) -> object:
        if type(value) is not bool:
            raise ValueError("detection-metric flags must be booleans")
        return value


class NegativeEvidenceMinimumV1(ContractModel):
    minimum_independent_source_groups: Literal[50] = 50
    minimum_verified_negative_frames: Literal[18_000] = 18_000
    minimum_verified_negative_duration_milliseconds: Literal[7_200_000] = 7_200_000
    minimum_hard_lookalike_categories: Literal[5] = 5
    maximum_negative_frame_false_positive_rate_basis_points: Literal[200] = 200
    exact_target_completeness_required: Literal[True] = True
    unknown_may_mean_absent: Literal[False] = False

    @field_validator(
        "minimum_independent_source_groups",
        "minimum_verified_negative_frames",
        "minimum_verified_negative_duration_milliseconds",
        "minimum_hard_lookalike_categories",
        "maximum_negative_frame_false_positive_rate_basis_points",
        mode="before",
    )
    @classmethod
    def _require_exact_integer(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("negative-evidence values must be exact integers")
        return value

    @field_validator("exact_target_completeness_required", "unknown_may_mean_absent", mode="before")
    @classmethod
    def _require_exact_boolean(cls, value: object) -> object:
        if type(value) is not bool:
            raise ValueError("negative-evidence flags must be booleans")
        return value


class TemporalEvidenceMinimumV1(ContractModel):
    minimum_independent_sequences: Literal[30] = 30
    minimum_ground_truth_tracks: Literal[100] = 100
    minimum_eligible_links: Literal[5_000] = 5_000
    minimum_occlusion_reappearance_cases: Literal[20] = 20
    minimum_entry_exit_cases: Literal[20] = 20
    minimum_stationary_moving_transitions: Literal[20] = 20
    minimum_reset_recovery_cases: Literal[10] = 10
    minimum_hota_basis_points: Literal[7_000] = 7_000
    minimum_detection_accuracy_basis_points: Literal[7_500] = 7_500
    minimum_association_accuracy_basis_points: Literal[7_500] = 7_500
    maximum_id_switches_per_track_basis_points: Literal[500] = 500
    maximum_fragmentations_per_track_basis_points: Literal[1_000] = 1_000
    maximum_reset_state_errors: Literal[0] = 0
    cross_session_identity_allowed: Literal[False] = False

    @field_validator(
        "minimum_independent_sequences",
        "minimum_ground_truth_tracks",
        "minimum_eligible_links",
        "minimum_occlusion_reappearance_cases",
        "minimum_entry_exit_cases",
        "minimum_stationary_moving_transitions",
        "minimum_reset_recovery_cases",
        "minimum_hota_basis_points",
        "minimum_detection_accuracy_basis_points",
        "minimum_association_accuracy_basis_points",
        "maximum_id_switches_per_track_basis_points",
        "maximum_fragmentations_per_track_basis_points",
        "maximum_reset_state_errors",
        mode="before",
    )
    @classmethod
    def _require_exact_integer(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("temporal-evidence values must be exact integers")
        return value

    @field_validator("cross_session_identity_allowed", mode="before")
    @classmethod
    def _require_exact_boolean(cls, value: object) -> object:
        if type(value) is not bool:
            raise ValueError("temporal-evidence flags must be booleans")
        return value


class BlindFinalMinimumV1(ContractModel):
    minimum_independent_source_groups: Literal[150] = 150
    minimum_independent_capture_contexts: Literal[3] = 3
    every_task_and_slice_minimum_required: Literal[True] = True
    previous_developer_access_count: Literal[0] = 0
    permitted_data_bearing_attempts: Literal[1] = 1
    aggregate_only_release: Literal[True] = True
    data_bearing_failure_consumes_access: Literal[True] = True

    @field_validator(
        "minimum_independent_source_groups",
        "minimum_independent_capture_contexts",
        "previous_developer_access_count",
        "permitted_data_bearing_attempts",
        mode="before",
    )
    @classmethod
    def _require_exact_integer(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("blind-final counts must be exact integers")
        return value

    @field_validator(
        "every_task_and_slice_minimum_required",
        "aggregate_only_release",
        "data_bearing_failure_consumes_access",
        mode="before",
    )
    @classmethod
    def _require_exact_boolean(cls, value: object) -> object:
        if type(value) is not bool:
            raise ValueError("blind-final flags must be booleans")
        return value


class RegressionPlanV1(ContractModel):
    maximum_critical_metric_degradation_basis_points: Literal[200] = 200
    maximum_supporting_metric_degradation_basis_points: Literal[300] = 300
    maximum_unsafe_decision_degradation_basis_points: Literal[0] = 0
    new_integrity_or_safety_error_categories_allowed: Literal[0] = 0
    unsupported_baseline_result: Literal["NOT_COMPARABLE"] = "NOT_COMPARABLE"
    aggregate_gain_may_offset_critical_regression: Literal[False] = False

    @field_validator(
        "maximum_critical_metric_degradation_basis_points",
        "maximum_supporting_metric_degradation_basis_points",
        "maximum_unsafe_decision_degradation_basis_points",
        "new_integrity_or_safety_error_categories_allowed",
        mode="before",
    )
    @classmethod
    def _require_exact_integer(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("regression-plan values must be exact integers")
        return value

    @field_validator("aggregate_gain_may_offset_critical_regression", mode="before")
    @classmethod
    def _require_exact_boolean(cls, value: object) -> object:
        if type(value) is not bool:
            raise ValueError("regression-plan flags must be booleans")
        return value


class RepeatabilityPlanV1(ContractModel):
    training_seed_values: tuple[Literal[4_016_001, 4_016_002, 4_016_003], ...] = (
        4_016_001,
        4_016_002,
        4_016_003,
    )
    required_training_seed_count: Literal[3] = 3
    required_native_inference_reruns: Literal[2] = 2
    native_prediction_bytes_must_match: Literal[True] = True
    checkpoint_selection_metric: Literal["validation.minimum-gate-margin"] = (
        "validation.minimum-gate-margin"
    )
    checkpoint_selection_direction: Literal["MAXIMIZE"] = "MAXIMIZE"
    checkpoint_tie_breaker: Literal["EARLIEST_STEP"] = "EARLIEST_STEP"
    candidate_selection_rule: Literal["highest-gate-margin-then-lowest-seed"] = (
        "highest-gate-margin-then-lowest-seed"
    )
    every_seed_reported: Literal[True] = True

    @field_validator("required_training_seed_count", "required_native_inference_reruns", mode="before")
    @classmethod
    def _require_exact_integer(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("repeatability counts must be exact integers")
        return value

    @field_validator("training_seed_values", mode="before")
    @classmethod
    def _require_exact_seed_values(cls, value: object) -> object:
        if not isinstance(value, tuple | list) or any(type(item) is not int for item in value):
            raise ValueError("repeatability seeds must be exact integers")
        return value

    @field_validator("native_prediction_bytes_must_match", "every_seed_reported", mode="before")
    @classmethod
    def _require_exact_boolean(cls, value: object) -> object:
        if type(value) is not bool:
            raise ValueError("repeatability flags must be booleans")
        return value

    @model_validator(mode="after")
    def _reconcile_seeds(self) -> RepeatabilityPlanV1:
        if (
            len(self.training_seed_values) != self.required_training_seed_count
            or len(set(self.training_seed_values)) != self.required_training_seed_count
        ):
            raise ValueError("repeatability seeds do not reconcile")
        return self


class ExportEquivalencePlanV1(ContractModel):
    minimum_independent_groups: Literal[50] = 50
    minimum_frames: Literal[500] = 500
    maximum_box_coordinate_delta_pixels: Literal[1] = 1
    maximum_confidence_delta_basis_points: Literal[10] = 10
    allowed_class_differences: Literal[0] = 0
    allowed_task_status_differences: Literal[0] = 0
    allowed_abstention_differences: Literal[0] = 0
    allowed_missing_or_extra_objects: Literal[0] = 0
    all_critical_slices_required: Literal[True] = True

    @field_validator(
        "minimum_independent_groups",
        "minimum_frames",
        "maximum_box_coordinate_delta_pixels",
        "maximum_confidence_delta_basis_points",
        "allowed_class_differences",
        "allowed_task_status_differences",
        "allowed_abstention_differences",
        "allowed_missing_or_extra_objects",
        mode="before",
    )
    @classmethod
    def _require_exact_integer(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("export-equivalence values must be exact integers")
        return value

    @field_validator("all_critical_slices_required", mode="before")
    @classmethod
    def _require_exact_boolean(cls, value: object) -> object:
        if type(value) is not bool:
            raise ValueError("export-equivalence flags must be booleans")
        return value


class LocalTrainingBoundaryV1(ContractModel):
    platform_os: Literal["darwin"] = "darwin"
    platform_architecture: Literal["arm64"] = "arm64"
    accelerator: Literal["mps"] = "mps"
    input_width: Literal[640] = 640
    input_height: Literal[640] = 640
    batch_size: Literal[4] = 4
    worker_count: Literal[2] = 2
    maximum_epochs_per_run: Literal[80] = 80
    checkpoint_interval_epochs: Literal[1] = 1
    early_stopping_patience_epochs: Literal[15] = 15
    maximum_resident_bytes: Literal[12_884_901_888] = 12_884_901_888
    maximum_run_artifact_bytes: Literal[53_687_091_200] = 53_687_091_200
    maximum_wall_time_seconds_per_attempt: Literal[7_200] = 7_200
    maximum_attempts_per_run: Literal[12] = 12
    augmentation_policy_id: Literal["single-sample-mask-safe-v1"] = (
        "single-sample-mask-safe-v1"
    )
    sample_composing_augmentation_allowed: Literal[False] = False
    dataset_cache_in_memory: Literal[False] = False
    automatic_downloads_allowed: Literal[False] = False

    @field_validator(
        "input_width",
        "input_height",
        "batch_size",
        "worker_count",
        "maximum_epochs_per_run",
        "checkpoint_interval_epochs",
        "early_stopping_patience_epochs",
        "maximum_resident_bytes",
        "maximum_run_artifact_bytes",
        "maximum_wall_time_seconds_per_attempt",
        "maximum_attempts_per_run",
        mode="before",
    )
    @classmethod
    def _require_exact_integer(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("local-training values must be exact integers")
        return value

    @field_validator(
        "sample_composing_augmentation_allowed",
        "dataset_cache_in_memory",
        "automatic_downloads_allowed",
        mode="before",
    )
    @classmethod
    def _require_exact_boolean(cls, value: object) -> object:
        if type(value) is not bool:
            raise ValueError("local-training flags must be booleans")
        return value


class ExperimentSpecV1(ContractModel):
    experiment_id: GateToken
    ticket_id: GateToken
    kind: ExperimentKind
    required_evidence: tuple[EvidenceRole, ...] = Field(default=(), max_length=4)
    seed_values: tuple[NonNegativeCount, ...] = Field(default=(), max_length=3)
    maximum_runs: PositiveCount
    maximum_attempts_per_run: PositiveCount
    maximum_epochs_per_run: NonNegativeCount
    maximum_wall_time_seconds_per_attempt: PositiveCount
    network_access_allowed: Literal[False] = False
    paid_compute_allowed: Literal[False] = False
    blind_final_access: StrictBool = False
    execution_authorized: Literal[False] = False

    @field_validator("required_evidence")
    @classmethod
    def _sort_evidence(cls, values: tuple[EvidenceRole, ...]) -> tuple[EvidenceRole, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.value))
        if len(set(ordered)) != len(ordered):
            raise ValueError("experiment evidence roles must be unique")
        return ordered

    @field_validator("seed_values")
    @classmethod
    def _validate_seeds(cls, values: tuple[int, ...]) -> tuple[int, ...]:
        if len(set(values)) != len(values):
            raise ValueError("experiment seeds must be unique")
        return values

    @field_validator(
        "network_access_allowed",
        "paid_compute_allowed",
        "blind_final_access",
        "execution_authorized",
        mode="before",
    )
    @classmethod
    def _require_exact_boolean(cls, value: object) -> object:
        if type(value) is not bool:
            raise ValueError("experiment flags must be booleans")
        return value

    @model_validator(mode="after")
    def _validate_experiment(self) -> ExperimentSpecV1:
        if self.kind is ExperimentKind.SMALL_CANDIDATE_TRAINING:
            if len(self.seed_values) != 3 or self.maximum_runs != 3:
                raise ValueError("candidate training requires exactly three planned seeds")
        elif len(self.seed_values) > 1:
            raise ValueError("only candidate training may declare multiple seeds")
        if self.kind is ExperimentKind.BLIND_FINAL_EVALUATION:
            if not self.blind_final_access or self.maximum_runs != 1:
                raise ValueError("blind-final experiment must expose its one-access boundary")
        elif self.blind_final_access:
            raise ValueError("only the blind-final experiment may access final data")
        if self.maximum_epochs_per_run > 0 and self.kind not in {
            ExperimentKind.TRAINING_SMOKE,
            ExperimentKind.SMALL_CANDIDATE_TRAINING,
        }:
            raise ValueError("non-training experiments cannot declare epochs")
        return self


class P4014GatePacketV1(ContractModel):
    schema_version: Literal[1] = 1
    packet_id: Literal["warehouse-phase4-gates"] = "warehouse-phase4-gates"
    packet_version: Literal[1] = 1
    ticket_id: Literal["p4-014"] = "p4-014"
    state: Literal[GatePacketState.PROPOSED] = GatePacketState.PROPOSED
    evidence_disposition: Literal[EvidenceDisposition.INSUFFICIENT_EVIDENCE] = (
        EvidenceDisposition.INSUFFICIENT_EVIDENCE
    )
    bindings: P4014EvidenceBindingsV1
    current_evidence: CurrentEvidenceAvailabilityV1
    decision_behavior: GateDecisionBehaviorV1
    confidence: ConfidencePlanV1
    task_gates: tuple[TaskGateProfileV1, ...] = Field(min_length=5, max_length=5)
    critical_slices: tuple[CriticalSliceGateV1, ...] = Field(min_length=5, max_length=32)
    detection_metrics: DetectionMetricPlanV1
    task_decisions: TaskDecisionGatesV1
    ppe_decisions: PpeDecisionGatesV1
    development_evaluation_minimum: DevelopmentEvaluationMinimumV1
    required_slice_reporting: RequiredSliceReportingPlanV1
    negative_minimum: NegativeEvidenceMinimumV1
    temporal_minimum: TemporalEvidenceMinimumV1
    blind_final_minimum: BlindFinalMinimumV1
    regression: RegressionPlanV1
    repeatability: RepeatabilityPlanV1
    export_equivalence: ExportEquivalencePlanV1
    local_training: LocalTrainingBoundaryV1
    experiments: tuple[ExperimentSpecV1, ...] = Field(min_length=9, max_length=9)
    unsupported_classes: tuple[CanonicalClass, ...] = Field(min_length=2, max_length=2)
    unresolved_gap_codes: tuple[GateToken, ...] = Field(min_length=6, max_length=6)
    g4_gates_required: Literal[True] = True
    g4_gates_granted: Literal[False] = False
    g4_final_data_required: Literal[True] = True
    g4_train_required: Literal[True] = True
    baseline_execution_authorized: Literal[False] = False
    training_authorized: Literal[False] = False
    tracker_qualification_authorized: Literal[False] = False
    blind_final_access_authorized: Literal[False] = False
    paid_compute_authorized: Literal[False] = False

    @field_validator("schema_version", "packet_version", mode="before")
    @classmethod
    def _require_exact_version(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("gate-packet versions must be exact integers")
        return value

    @field_validator(
        "g4_gates_required",
        "g4_gates_granted",
        "g4_final_data_required",
        "g4_train_required",
        "baseline_execution_authorized",
        "training_authorized",
        "tracker_qualification_authorized",
        "blind_final_access_authorized",
        "paid_compute_authorized",
        mode="before",
    )
    @classmethod
    def _require_exact_boolean(cls, value: object) -> object:
        if type(value) is not bool:
            raise ValueError("gate-packet authorization fields must be booleans")
        return value

    @field_validator(
        "bindings",
        "current_evidence",
        "decision_behavior",
        "confidence",
        "detection_metrics",
        "task_decisions",
        "ppe_decisions",
        "development_evaluation_minimum",
        "required_slice_reporting",
        "negative_minimum",
        "temporal_minimum",
        "blind_final_minimum",
        "regression",
        "repeatability",
        "export_equivalence",
        "local_training",
        mode="before",
    )
    @classmethod
    def _revalidate_nested(cls, value: object) -> object:
        if isinstance(value, ContractModel):
            return value.model_dump(mode="python")
        return value

    @field_validator("task_gates", "critical_slices", "experiments", mode="before")
    @classmethod
    def _revalidate_collections(cls, value: object) -> object:
        if isinstance(value, tuple | list):
            return tuple(
                item.model_dump(mode="python") if isinstance(item, ContractModel) else item
                for item in value
            )
        return value

    @field_validator("task_gates")
    @classmethod
    def _sort_task_gates(
        cls, values: tuple[TaskGateProfileV1, ...]
    ) -> tuple[TaskGateProfileV1, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.task_id.value))
        if len({item.task_id for item in ordered}) != len(ordered):
            raise ValueError("task gates must be unique")
        return ordered

    @field_validator("critical_slices")
    @classmethod
    def _sort_slices(
        cls, values: tuple[CriticalSliceGateV1, ...]
    ) -> tuple[CriticalSliceGateV1, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.slice_id))
        if len({item.slice_id for item in ordered}) != len(ordered):
            raise ValueError("critical slices must be unique")
        return ordered

    @field_validator("experiments")
    @classmethod
    def _sort_experiments(
        cls, values: tuple[ExperimentSpecV1, ...]
    ) -> tuple[ExperimentSpecV1, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.experiment_id))
        if len({item.experiment_id for item in ordered}) != len(ordered):
            raise ValueError("experiments must be unique")
        return ordered

    @field_validator("unsupported_classes")
    @classmethod
    def _sort_unsupported(
        cls, values: tuple[CanonicalClass, ...]
    ) -> tuple[CanonicalClass, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.value))
        if ordered != tuple(sorted(_UNSUPPORTED_CLASSES, key=lambda item: item.value)):
            raise ValueError("unsupported classes do not match the current evidence")
        return ordered

    @field_validator("unresolved_gap_codes")
    @classmethod
    def _sort_gaps(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        ordered = tuple(sorted(values))
        if ordered != _CURRENT_GAPS:
            raise ValueError("gate packet must retain every unresolved prerequisite")
        return ordered

    @model_validator(mode="after")
    def _reconcile_packet(self) -> P4014GatePacketV1:
        actual_classes = {item.task_id: item.classes for item in self.task_gates}
        expected_classes = {
            task: tuple(sorted(classes, key=lambda item: item.value))
            for task, classes in _CURRENT_SUPPORTED_CLASSES.items()
        }
        if actual_classes != expected_classes:
            raise ValueError("task gates do not cover the exact supported class boundary")
        experiment_kinds = {item.kind for item in self.experiments}
        if experiment_kinds != set(ExperimentKind):
            raise ValueError("experiment matrix must contain every planned experiment exactly once")
        return self

    def canonical_bytes(self) -> bytes:
        validated = type(self).model_validate(self.model_dump(mode="python"))
        return canonical_bytes(
            cast(JsonValue, validated.model_dump(mode="json")),
            max_bytes=MAX_P4_014_GATE_PACKET_BYTES,
        )

    @property
    def content_digest(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()

    @classmethod
    def from_json(cls, raw: bytes | str) -> P4014GatePacketV1:
        encoded = raw.encode("utf-8") if isinstance(raw, str) else raw
        value = parse_json_strict(encoded, max_bytes=MAX_P4_014_GATE_PACKET_BYTES)
        if not isinstance(value, dict) or type(value.get("schema_version")) is not int:
            raise ValueError("P4-014 gate-packet version is invalid")
        packet = cls.model_validate(value)
        if packet.canonical_bytes() != encoded:
            raise ValueError("P4-014 gate packet must use canonical JSON bytes")
        return packet


def build_proposed_p4_014_gate_packet(
    disposition: P4013DispositionReportV1,
    *,
    gate_packet_runner_sha256: str,
) -> P4014GatePacketV1:
    """Build the non-authorizing proposal from the exact P4-013 disposition."""

    if (
        disposition.content_digest != _P4_013_REPORT[0]
        or len(disposition.canonical_bytes()) != _P4_013_REPORT[1]
        or disposition.disposition is not EvidenceDisposition.INSUFFICIENT_EVIDENCE
        or not disposition.g4_final_data_required
        or disposition.training_authorized
        or disposition.blind_final_access_authorized
        or disposition.tracker_qualification_authorized
    ):
        raise ValueError("P4-014 requires the exact insufficient P4-013 disposition")

    task_gates = (
        TaskGateProfileV1(
            task_id=WarehouseModelTask.PEOPLE,
            classes=_CURRENT_SUPPORTED_CLASSES[WarehouseModelTask.PEOPLE],
            false_positive_impact=ProductImpact.HIGH,
            false_negative_impact=ProductImpact.CRITICAL,
            wrong_decision_impact=ProductImpact.CRITICAL,
            minimum_precision_basis_points=9_000,
            minimum_recall_basis_points=9_000,
            maximum_calibration_ece_basis_points=1_000,
            minimum_independent_groups_per_class=75,
            minimum_eligible_truth_per_class=100,
            minimum_eligible_predictions_per_class=100,
        ),
        TaskGateProfileV1(
            task_id=WarehouseModelTask.POWERED_VEHICLES,
            classes=_CURRENT_SUPPORTED_CLASSES[WarehouseModelTask.POWERED_VEHICLES],
            false_positive_impact=ProductImpact.HIGH,
            false_negative_impact=ProductImpact.CRITICAL,
            wrong_decision_impact=ProductImpact.CRITICAL,
            minimum_precision_basis_points=9_000,
            minimum_recall_basis_points=9_000,
            maximum_calibration_ece_basis_points=1_000,
            minimum_independent_groups_per_class=75,
            minimum_eligible_truth_per_class=100,
            minimum_eligible_predictions_per_class=100,
        ),
        TaskGateProfileV1(
            task_id=WarehouseModelTask.PALLETS_AND_LOAD_UNITS,
            classes=_CURRENT_SUPPORTED_CLASSES[WarehouseModelTask.PALLETS_AND_LOAD_UNITS],
            false_positive_impact=ProductImpact.MODERATE,
            false_negative_impact=ProductImpact.HIGH,
            wrong_decision_impact=ProductImpact.HIGH,
            minimum_precision_basis_points=8_500,
            minimum_recall_basis_points=9_000,
            maximum_calibration_ece_basis_points=1_000,
            minimum_independent_groups_per_class=60,
            minimum_eligible_truth_per_class=100,
            minimum_eligible_predictions_per_class=100,
        ),
        TaskGateProfileV1(
            task_id=WarehouseModelTask.VISIBLE_PPE,
            classes=_CURRENT_SUPPORTED_CLASSES[WarehouseModelTask.VISIBLE_PPE],
            false_positive_impact=ProductImpact.HIGH,
            false_negative_impact=ProductImpact.CRITICAL,
            wrong_decision_impact=ProductImpact.CRITICAL,
            minimum_precision_basis_points=9_000,
            minimum_recall_basis_points=8_500,
            maximum_calibration_ece_basis_points=1_000,
            minimum_independent_groups_per_class=60,
            minimum_eligible_truth_per_class=75,
            minimum_eligible_predictions_per_class=75,
        ),
        TaskGateProfileV1(
            task_id=WarehouseModelTask.CLASS_BOUNDED_OBSTRUCTIONS,
            classes=_CURRENT_SUPPORTED_CLASSES[WarehouseModelTask.CLASS_BOUNDED_OBSTRUCTIONS],
            false_positive_impact=ProductImpact.MODERATE,
            false_negative_impact=ProductImpact.CRITICAL,
            wrong_decision_impact=ProductImpact.CRITICAL,
            minimum_precision_basis_points=8_000,
            minimum_recall_basis_points=9_000,
            maximum_calibration_ece_basis_points=1_000,
            minimum_independent_groups_per_class=50,
            minimum_eligible_truth_per_class=75,
            minimum_eligible_predictions_per_class=75,
        ),
    )
    recall_slice_specs = (
        ("crowded-people-recall", WarehouseModelTask.PEOPLE, 8_500),
        ("low-light-people-recall", WarehouseModelTask.PEOPLE, 8_500),
        ("low-light-powered-vehicle-recall", WarehouseModelTask.POWERED_VEHICLES, 8_500),
        ("occluded-load-unit-recall", WarehouseModelTask.PALLETS_AND_LOAD_UNITS, 8_000),
        ("occluded-obstruction-recall", WarehouseModelTask.CLASS_BOUNDED_OBSTRUCTIONS, 8_000),
        ("occluded-people-recall", WarehouseModelTask.PEOPLE, 8_500),
        ("occluded-powered-vehicle-recall", WarehouseModelTask.POWERED_VEHICLES, 8_500),
        ("partially-visible-ppe-recall", WarehouseModelTask.VISIBLE_PPE, 8_000),
        ("small-object-load-unit-recall", WarehouseModelTask.PALLETS_AND_LOAD_UNITS, 8_000),
        ("small-object-people-recall", WarehouseModelTask.PEOPLE, 8_500),
        ("small-object-ppe-recall", WarehouseModelTask.VISIBLE_PPE, 8_000),
        ("small-object-powered-vehicle-recall", WarehouseModelTask.POWERED_VEHICLES, 8_500),
        (
            "warehouse-fixed-camera-load-unit-recall",
            WarehouseModelTask.PALLETS_AND_LOAD_UNITS,
            8_000,
        ),
        (
            "warehouse-fixed-camera-obstruction-recall",
            WarehouseModelTask.CLASS_BOUNDED_OBSTRUCTIONS,
            8_500,
        ),
        ("warehouse-fixed-camera-people-recall", WarehouseModelTask.PEOPLE, 8_500),
        ("warehouse-fixed-camera-ppe-recall", WarehouseModelTask.VISIBLE_PPE, 8_000),
        (
            "warehouse-fixed-camera-powered-vehicle-recall",
            WarehouseModelTask.POWERED_VEHICLES,
            8_500,
        ),
    )
    hard_negative_tasks = (
        ("hard-negative-load-unit-false-positive-rate", WarehouseModelTask.PALLETS_AND_LOAD_UNITS),
        (
            "hard-negative-obstruction-false-positive-rate",
            WarehouseModelTask.CLASS_BOUNDED_OBSTRUCTIONS,
        ),
        ("hard-negative-people-false-positive-rate", WarehouseModelTask.PEOPLE),
        ("hard-negative-ppe-false-positive-rate", WarehouseModelTask.VISIBLE_PPE),
        (
            "hard-negative-powered-vehicle-false-positive-rate",
            WarehouseModelTask.POWERED_VEHICLES,
        ),
    )
    critical_slices = tuple(
        CriticalSliceGateV1(
            slice_id=slice_id,
            task_id=task_id,
            metric=GateMetric.RECALL,
            direction=GateDirection.MINIMUM,
            threshold_basis_points=threshold,
            minimum_independent_groups=30,
            minimum_eligible_trials=40,
        )
        for slice_id, task_id, threshold in recall_slice_specs
    ) + tuple(
        CriticalSliceGateV1(
            slice_id=slice_id,
            task_id=task_id,
            metric=GateMetric.NEGATIVE_FRAME_FALSE_POSITIVE_RATE,
            direction=GateDirection.MAXIMUM,
            threshold_basis_points=200,
            minimum_independent_groups=50,
            minimum_eligible_trials=18_000,
        )
        for slice_id, task_id in hard_negative_tasks
    )
    experiments = (
        ExperimentSpecV1(
            experiment_id="p4-015-base-evaluation",
            ticket_id="p4-015",
            kind=ExperimentKind.BASELINE_EVALUATION,
            required_evidence=(EvidenceRole.COMPLETE_DEVELOPMENT_EVALUATION,),
            maximum_runs=1,
            maximum_attempts_per_run=1,
            maximum_epochs_per_run=0,
            maximum_wall_time_seconds_per_attempt=7_200,
        ),
        ExperimentSpecV1(
            experiment_id="p4-014b-adapter-qualification",
            ticket_id="p4-014b",
            kind=ExperimentKind.ADAPTER_QUALIFICATION,
            required_evidence=(EvidenceRole.POSITIVE_DEVELOPMENT, EvidenceRole.HARD_NEGATIVE),
            maximum_runs=1,
            maximum_attempts_per_run=1,
            maximum_epochs_per_run=0,
            maximum_wall_time_seconds_per_attempt=3_600,
        ),
        ExperimentSpecV1(
            experiment_id="p4-016-training-smoke",
            ticket_id="p4-016",
            kind=ExperimentKind.TRAINING_SMOKE,
            required_evidence=(EvidenceRole.POSITIVE_DEVELOPMENT, EvidenceRole.HARD_NEGATIVE),
            seed_values=(4_016_000,),
            maximum_runs=1,
            maximum_attempts_per_run=2,
            maximum_epochs_per_run=1,
            maximum_wall_time_seconds_per_attempt=600,
        ),
        ExperimentSpecV1(
            experiment_id="p4-016-yolo26s-candidates",
            ticket_id="p4-016",
            kind=ExperimentKind.SMALL_CANDIDATE_TRAINING,
            required_evidence=(EvidenceRole.POSITIVE_DEVELOPMENT, EvidenceRole.HARD_NEGATIVE),
            seed_values=(4_016_001, 4_016_002, 4_016_003),
            maximum_runs=3,
            maximum_attempts_per_run=12,
            maximum_epochs_per_run=80,
            maximum_wall_time_seconds_per_attempt=7_200,
        ),
        ExperimentSpecV1(
            experiment_id="p4-016a-model-result-adapter",
            ticket_id="p4-016a",
            kind=ExperimentKind.MODEL_RESULT_ADAPTER_QUALIFICATION,
            required_evidence=(
                EvidenceRole.COMPLETE_DEVELOPMENT_EVALUATION,
                EvidenceRole.TRAINED_CANDIDATE,
            ),
            maximum_runs=1,
            maximum_attempts_per_run=1,
            maximum_epochs_per_run=0,
            maximum_wall_time_seconds_per_attempt=7_200,
        ),
        ExperimentSpecV1(
            experiment_id="p4-017-candidate-evaluation",
            ticket_id="p4-017",
            kind=ExperimentKind.CANDIDATE_EVALUATION,
            required_evidence=(
                EvidenceRole.COMPLETE_DEVELOPMENT_EVALUATION,
                EvidenceRole.TRAINED_CANDIDATE,
            ),
            maximum_runs=3,
            maximum_attempts_per_run=1,
            maximum_epochs_per_run=0,
            maximum_wall_time_seconds_per_attempt=7_200,
        ),
        ExperimentSpecV1(
            experiment_id="p4-019-tracker-qualification",
            ticket_id="p4-019",
            kind=ExperimentKind.TRACKER_QUALIFICATION,
            required_evidence=(EvidenceRole.TEMPORAL_TRACKING,),
            maximum_runs=1,
            maximum_attempts_per_run=1,
            maximum_epochs_per_run=0,
            maximum_wall_time_seconds_per_attempt=7_200,
        ),
        ExperimentSpecV1(
            experiment_id="p4-020-export-equivalence",
            ticket_id="p4-020",
            kind=ExperimentKind.EXPORT_EQUIVALENCE,
            required_evidence=(EvidenceRole.COMPLETE_DEVELOPMENT_EVALUATION,),
            maximum_runs=1,
            maximum_attempts_per_run=1,
            maximum_epochs_per_run=0,
            maximum_wall_time_seconds_per_attempt=7_200,
        ),
        ExperimentSpecV1(
            experiment_id="p4-021-blind-final",
            ticket_id="p4-021",
            kind=ExperimentKind.BLIND_FINAL_EVALUATION,
            required_evidence=(
                EvidenceRole.BLIND_FINAL,
                EvidenceRole.HARD_NEGATIVE,
                EvidenceRole.TEMPORAL_TRACKING,
            ),
            maximum_runs=1,
            maximum_attempts_per_run=1,
            maximum_epochs_per_run=0,
            maximum_wall_time_seconds_per_attempt=14_400,
            blind_final_access=True,
        ),
    )
    return P4014GatePacketV1(
        bindings=P4014EvidenceBindingsV1(
            p4_013_report=ArtifactIdentityV1(
                sha256=_P4_013_REPORT[0], byte_size=_P4_013_REPORT[1]
            ),
            p4_013_runner_bundle_sha256=disposition.bindings.runner_bundle_sha256,
            yolo26s_artifact=ArtifactIdentityV1(
                sha256=_YOLO26S_ARTIFACT[0], byte_size=_YOLO26S_ARTIFACT[1]
            ),
            yolo26s_source_manifest_sha256=_YOLO26S_SOURCE_MANIFEST,
            gate_packet_runner_sha256=gate_packet_runner_sha256,
        ),
        current_evidence=CurrentEvidenceAvailabilityV1(),
        decision_behavior=GateDecisionBehaviorV1(),
        confidence=ConfidencePlanV1(),
        task_gates=task_gates,
        critical_slices=critical_slices,
        detection_metrics=DetectionMetricPlanV1(),
        task_decisions=TaskDecisionGatesV1(),
        ppe_decisions=PpeDecisionGatesV1(),
        development_evaluation_minimum=DevelopmentEvaluationMinimumV1(),
        required_slice_reporting=RequiredSliceReportingPlanV1(
            detection_dimensions=_REQUIRED_DETECTION_REPORTING_DIMENSIONS,
            temporal_dimensions=_REQUIRED_TEMPORAL_REPORTING_DIMENSIONS,
        ),
        negative_minimum=NegativeEvidenceMinimumV1(),
        temporal_minimum=TemporalEvidenceMinimumV1(),
        blind_final_minimum=BlindFinalMinimumV1(),
        regression=RegressionPlanV1(),
        repeatability=RepeatabilityPlanV1(),
        export_equivalence=ExportEquivalencePlanV1(),
        local_training=LocalTrainingBoundaryV1(),
        experiments=experiments,
        unsupported_classes=_UNSUPPORTED_CLASSES,
        unresolved_gap_codes=_CURRENT_GAPS,
    )


__all__ = [
    "MAX_P4_014_GATE_PACKET_BYTES",
    "P4_014_GATE_PACKET_SCHEMA_VERSION",
    "BlindFinalMinimumV1",
    "ConfidenceMethod",
    "ConfidencePlanV1",
    "CriticalSliceGateV1",
    "CurrentEvidenceAvailabilityV1",
    "DetectionMetricPlanV1",
    "DevelopmentEvaluationMinimumV1",
    "EvidenceRole",
    "ExperimentKind",
    "ExperimentSpecV1",
    "ExportEquivalencePlanV1",
    "GateDecisionBehaviorV1",
    "GateDecisionOutcome",
    "GateDirection",
    "GateMetric",
    "GatePacketState",
    "LocalTrainingBoundaryV1",
    "NegativeEvidenceMinimumV1",
    "P4014EvidenceBindingsV1",
    "P4014GatePacketV1",
    "PpeDecisionGatesV1",
    "ProductImpact",
    "RegressionPlanV1",
    "RepeatabilityPlanV1",
    "RequiredSliceReportingPlanV1",
    "TaskDecisionGatesV1",
    "TaskGateProfileV1",
    "TemporalEvidenceMinimumV1",
    "build_proposed_p4_014_gate_packet",
]
