"""Aggregate-only P4-014A development-evaluation qualification contracts."""

from __future__ import annotations

import hashlib
from enum import StrEnum
from typing import Annotated, Literal, cast

from pydantic import Field, Strict, StringConstraints, field_validator, model_validator

from warehouse_vpc.contracts.canonical import JsonValue, canonical_bytes, parse_json_strict
from warehouse_vpc.contracts.envelope import Sha256Digest
from warehouse_vpc.contracts.model import ContractModel
from warehouse_vpc.modeling.contracts import CanonicalClass, WarehouseModelTask
from warehouse_vpc.modeling.final_data_disposition import (
    ArtifactIdentityV1,
    EvidenceDisposition,
    P4013DispositionReportV1,
)
from warehouse_vpc.modeling.gate_packet import (
    GateDirection,
    GateMetric,
    GatePacketState,
    P4014GatePacketV1,
)

P4_014A_SCHEMA_VERSION = 1
MAX_P4_014A_PROPOSAL_BYTES = 128 * 1024
MAX_P4_014A_REPORT_BYTES = 256 * 1024
MAX_P4_014A_ATTEMPT_BYTES = 64 * 1024

P4_013_REPORT_IDENTITY = ArtifactIdentityV1(
    sha256="7a6c3a9495a34dacfc14e9db6fd87a01908235733f8915d00bde2fc98012e599",
    byte_size=6_523,
)
P4_014_GATE_PACKET_IDENTITY = ArtifactIdentityV1(
    sha256="5961711f49f468dacbc718cfec60dfe0f59d7355cfce0295899d5802e7eaa30d",
    byte_size=18_698,
)
P4_013_RUNNER_SHA256 = "6e0c4de971c00a7454d86eab03b0f82e83eba4000e12ef5746ebab6b37df4644"
P4_014_RUNNER_SHA256 = "405c2eba689b20d450ad21b52aefb2ea5278b44b76b4d3277b1c79456629a8bb"

type FullGitCommit = Annotated[
    str,
    StringConstraints(strict=True, min_length=40, max_length=40, pattern=r"^[0-9a-f]{40}$"),
]
type SafeToken = Annotated[
    str,
    StringConstraints(
        strict=True,
        min_length=1,
        max_length=128,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9]*(?:[._-][A-Za-z0-9]+)*$",
    ),
]
type NonNegativeCount = Annotated[int, Strict(), Field(ge=0, le=(2**53) - 1)]
type PositiveCount = Annotated[int, Strict(), Field(ge=1, le=(2**53) - 1)]


SUPPORTED_CLASSES = (
    CanonicalClass.CART,
    CanonicalClass.EYE_PROTECTION,
    CanonicalClass.FORKLIFT,
    CanonicalClass.HARD_HAT,
    CanonicalClass.HIGH_VISIBILITY_GARMENT,
    CanonicalClass.LADDER,
    CanonicalClass.MOBILE_INDUSTRIAL_ROBOT,
    CanonicalClass.PALLET,
    CanonicalClass.PERSON,
    CanonicalClass.PROTECTIVE_GLOVES,
    CanonicalClass.SAFETY_FOOTWEAR,
    CanonicalClass.SMALL_LOAD_CARRIER,
)
UNSUPPORTED_CLASSES = (
    CanonicalClass.HEARING_PROTECTION,
    CanonicalClass.POWERED_PALLET_TRUCK,
)
CRITICAL_SLICE_IDS = (
    "crowded-people-recall",
    "hard-negative-load-unit-false-positive-rate",
    "hard-negative-obstruction-false-positive-rate",
    "hard-negative-people-false-positive-rate",
    "hard-negative-powered-vehicle-false-positive-rate",
    "hard-negative-ppe-false-positive-rate",
    "low-light-people-recall",
    "low-light-powered-vehicle-recall",
    "occluded-load-unit-recall",
    "occluded-obstruction-recall",
    "occluded-people-recall",
    "occluded-powered-vehicle-recall",
    "partially-visible-ppe-recall",
    "small-object-load-unit-recall",
    "small-object-people-recall",
    "small-object-powered-vehicle-recall",
    "small-object-ppe-recall",
    "warehouse-fixed-camera-load-unit-recall",
    "warehouse-fixed-camera-obstruction-recall",
    "warehouse-fixed-camera-people-recall",
    "warehouse-fixed-camera-powered-vehicle-recall",
    "warehouse-fixed-camera-ppe-recall",
)
REPORTING_DIMENSIONS = (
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
INSUFFICIENCY_REASONS = (
    "independent-grouping-unproven",
    "not-observable-truth-unavailable",
    "required-class-and-slice-denominators-unavailable",
    "target-completeness-unknown",
    "verified-negative-evidence-unavailable",
)

_TASK_CLASS_GATE_SPECS = (
    (
        WarehouseModelTask.PEOPLE,
        (CanonicalClass.PERSON,),
        75,
        100,
        100,
    ),
    (
        WarehouseModelTask.POWERED_VEHICLES,
        (CanonicalClass.FORKLIFT, CanonicalClass.MOBILE_INDUSTRIAL_ROBOT),
        75,
        100,
        100,
    ),
    (
        WarehouseModelTask.PALLETS_AND_LOAD_UNITS,
        (CanonicalClass.PALLET, CanonicalClass.SMALL_LOAD_CARRIER),
        60,
        100,
        100,
    ),
    (
        WarehouseModelTask.VISIBLE_PPE,
        (
            CanonicalClass.EYE_PROTECTION,
            CanonicalClass.HARD_HAT,
            CanonicalClass.HIGH_VISIBILITY_GARMENT,
            CanonicalClass.PROTECTIVE_GLOVES,
            CanonicalClass.SAFETY_FOOTWEAR,
        ),
        60,
        75,
        75,
    ),
    (
        WarehouseModelTask.CLASS_BOUNDED_OBSTRUCTIONS,
        (CanonicalClass.CART, CanonicalClass.LADDER),
        50,
        75,
        75,
    ),
)
_TASK_CLASSES = {item[0]: item[1] for item in _TASK_CLASS_GATE_SPECS}
_EXPECTED_CLASS_GATE_SPECS = tuple(
    sorted(
        (
            (task_id, class_id, minimum_groups, minimum_truth, minimum_predictions)
            for task_id, classes, minimum_groups, minimum_truth, minimum_predictions in (
                _TASK_CLASS_GATE_SPECS
            )
            for class_id in classes
        ),
        key=lambda item: item[1].value,
    )
)
_PPE_CLASSES = _TASK_CLASSES[WarehouseModelTask.VISIBLE_PPE]
_TASK_DECISION_MINIMUMS = (75, 100, 50)
_PPE_DECISION_MINIMUMS = (75, 100, 50)

_CRITICAL_SLICE_GATE_SPECS = (
    (
        "crowded-people-recall",
        WarehouseModelTask.PEOPLE,
        GateMetric.RECALL,
        GateDirection.MINIMUM,
        8_500,
        30,
        40,
    ),
    (
        "hard-negative-load-unit-false-positive-rate",
        WarehouseModelTask.PALLETS_AND_LOAD_UNITS,
        GateMetric.NEGATIVE_FRAME_FALSE_POSITIVE_RATE,
        GateDirection.MAXIMUM,
        200,
        50,
        18_000,
    ),
    (
        "hard-negative-obstruction-false-positive-rate",
        WarehouseModelTask.CLASS_BOUNDED_OBSTRUCTIONS,
        GateMetric.NEGATIVE_FRAME_FALSE_POSITIVE_RATE,
        GateDirection.MAXIMUM,
        200,
        50,
        18_000,
    ),
    (
        "hard-negative-people-false-positive-rate",
        WarehouseModelTask.PEOPLE,
        GateMetric.NEGATIVE_FRAME_FALSE_POSITIVE_RATE,
        GateDirection.MAXIMUM,
        200,
        50,
        18_000,
    ),
    (
        "hard-negative-powered-vehicle-false-positive-rate",
        WarehouseModelTask.POWERED_VEHICLES,
        GateMetric.NEGATIVE_FRAME_FALSE_POSITIVE_RATE,
        GateDirection.MAXIMUM,
        200,
        50,
        18_000,
    ),
    (
        "hard-negative-ppe-false-positive-rate",
        WarehouseModelTask.VISIBLE_PPE,
        GateMetric.NEGATIVE_FRAME_FALSE_POSITIVE_RATE,
        GateDirection.MAXIMUM,
        200,
        50,
        18_000,
    ),
    (
        "low-light-people-recall",
        WarehouseModelTask.PEOPLE,
        GateMetric.RECALL,
        GateDirection.MINIMUM,
        8_500,
        30,
        40,
    ),
    (
        "low-light-powered-vehicle-recall",
        WarehouseModelTask.POWERED_VEHICLES,
        GateMetric.RECALL,
        GateDirection.MINIMUM,
        8_500,
        30,
        40,
    ),
    (
        "occluded-load-unit-recall",
        WarehouseModelTask.PALLETS_AND_LOAD_UNITS,
        GateMetric.RECALL,
        GateDirection.MINIMUM,
        8_000,
        30,
        40,
    ),
    (
        "occluded-obstruction-recall",
        WarehouseModelTask.CLASS_BOUNDED_OBSTRUCTIONS,
        GateMetric.RECALL,
        GateDirection.MINIMUM,
        8_000,
        30,
        40,
    ),
    (
        "occluded-people-recall",
        WarehouseModelTask.PEOPLE,
        GateMetric.RECALL,
        GateDirection.MINIMUM,
        8_500,
        30,
        40,
    ),
    (
        "occluded-powered-vehicle-recall",
        WarehouseModelTask.POWERED_VEHICLES,
        GateMetric.RECALL,
        GateDirection.MINIMUM,
        8_500,
        30,
        40,
    ),
    (
        "partially-visible-ppe-recall",
        WarehouseModelTask.VISIBLE_PPE,
        GateMetric.RECALL,
        GateDirection.MINIMUM,
        8_000,
        30,
        40,
    ),
    (
        "small-object-load-unit-recall",
        WarehouseModelTask.PALLETS_AND_LOAD_UNITS,
        GateMetric.RECALL,
        GateDirection.MINIMUM,
        8_000,
        30,
        40,
    ),
    (
        "small-object-people-recall",
        WarehouseModelTask.PEOPLE,
        GateMetric.RECALL,
        GateDirection.MINIMUM,
        8_500,
        30,
        40,
    ),
    (
        "small-object-powered-vehicle-recall",
        WarehouseModelTask.POWERED_VEHICLES,
        GateMetric.RECALL,
        GateDirection.MINIMUM,
        8_500,
        30,
        40,
    ),
    (
        "small-object-ppe-recall",
        WarehouseModelTask.VISIBLE_PPE,
        GateMetric.RECALL,
        GateDirection.MINIMUM,
        8_000,
        30,
        40,
    ),
    (
        "warehouse-fixed-camera-load-unit-recall",
        WarehouseModelTask.PALLETS_AND_LOAD_UNITS,
        GateMetric.RECALL,
        GateDirection.MINIMUM,
        8_000,
        30,
        40,
    ),
    (
        "warehouse-fixed-camera-obstruction-recall",
        WarehouseModelTask.CLASS_BOUNDED_OBSTRUCTIONS,
        GateMetric.RECALL,
        GateDirection.MINIMUM,
        8_500,
        30,
        40,
    ),
    (
        "warehouse-fixed-camera-people-recall",
        WarehouseModelTask.PEOPLE,
        GateMetric.RECALL,
        GateDirection.MINIMUM,
        8_500,
        30,
        40,
    ),
    (
        "warehouse-fixed-camera-powered-vehicle-recall",
        WarehouseModelTask.POWERED_VEHICLES,
        GateMetric.RECALL,
        GateDirection.MINIMUM,
        8_500,
        30,
        40,
    ),
    (
        "warehouse-fixed-camera-ppe-recall",
        WarehouseModelTask.VISIBLE_PPE,
        GateMetric.RECALL,
        GateDirection.MINIMUM,
        8_000,
        30,
        40,
    ),
)
_EXPECTED_SLICE_CELL_SPECS = tuple(
    sorted(
        (
            (*slice_spec, class_id)
            for slice_spec in _CRITICAL_SLICE_GATE_SPECS
            for class_id in _TASK_CLASSES[slice_spec[1]]
        ),
        key=lambda item: (item[0], item[7].value),
    )
)


class ProposalState(StrEnum):
    PROPOSED = "PROPOSED"


class QualificationStatus(StrEnum):
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"


class UnderlyingTruthState(StrEnum):
    UNKNOWN = "UNKNOWN"
    UNAVAILABLE = "UNAVAILABLE"
    NOT_PROVIDED = "NOT_PROVIDED"
    NOT_EXECUTED = "NOT_EXECUTED"


class AttemptOutcome(StrEnum):
    DERIVED = "DERIVED"
    ABORTED = "ABORTED"


class P4014AInputBindingsV1(ContractModel):
    p4_013_report: ArtifactIdentityV1
    p4_013_runner_bundle_sha256: Sha256Digest
    p4_014_gate_packet: ArtifactIdentityV1
    p4_014_runner_bundle_sha256: Sha256Digest

    @field_validator("p4_013_report", "p4_014_gate_packet", mode="before")
    @classmethod
    def _revalidate_artifact(cls, value: object) -> object:
        if isinstance(value, ContractModel):
            return value.model_dump(mode="python")
        return value

    @model_validator(mode="after")
    def _require_exact_inputs(self) -> P4014AInputBindingsV1:
        if (
            self.p4_013_report != P4_013_REPORT_IDENTITY
            or self.p4_014_gate_packet != P4_014_GATE_PACKET_IDENTITY
            or self.p4_013_runner_bundle_sha256 != P4_013_RUNNER_SHA256
            or self.p4_014_runner_bundle_sha256 != P4_014_RUNNER_SHA256
        ):
            raise ValueError("P4-014A inputs do not match the exact approved evidence")
        return self


class P4014AAuthorizationBoundaryV1(ContractModel):
    acquisition_authorized: Literal[False] = False
    annotation_or_source_mutation_authorized: Literal[False] = False
    baseline_evaluation_authorized: Literal[False] = False
    blind_final_access_authorized: Literal[False] = False
    cloud_or_paid_compute_authorized: Literal[False] = False
    commit_or_push_authorized: Literal[False] = False
    complete_evaluation_membership_designation_authorized: Literal[False] = False
    customer_camera_or_hardware_use_authorized: Literal[False] = False
    deployment_authorized: Literal[False] = False
    external_service_or_telemetry_authorized: Literal[False] = False
    model_execution_authorized: Literal[False] = False
    promotion_authorized: Literal[False] = False
    raw_media_or_label_access_authorized: Literal[False] = False
    spending_authorized: Literal[False] = False
    temporal_or_tracker_qualification_authorized: Literal[False] = False
    training_authorized: Literal[False] = False

    @field_validator("*", mode="before")
    @classmethod
    def _require_exact_false(cls, value: object) -> object:
        if value is not False:
            raise ValueError("P4-014A non-authorization fields must be false")
        return value


class P4014AActionProposalV1(ContractModel):
    schema_version: Literal[1] = 1
    proposal_id: Literal["p4-014a-current-evidence-insufficiency"] = (
        "p4-014a-current-evidence-insufficiency"
    )
    proposal_version: Literal[1] = 1
    ticket_id: Literal["p4-014a"] = "p4-014a"
    gate_id: Literal["G4-FINAL-DATA"] = "G4-FINAL-DATA"
    state: Literal[ProposalState.PROPOSED] = ProposalState.PROPOSED
    execution_authorized: Literal[False] = False
    founder_approval_required: Literal[True] = True
    execution_repository_commit: FullGitCommit
    runner_bundle_sha256: Sha256Digest
    inputs: P4014AInputBindingsV1
    permitted_direct_input_count: Literal[2] = 2
    permitted_valid_outcome: Literal[EvidenceDisposition.INSUFFICIENT_EVIDENCE] = (
        EvidenceDisposition.INSUFFICIENT_EVIDENCE
    )
    supported_classes: tuple[CanonicalClass, ...] = Field(min_length=12, max_length=12)
    unsupported_classes: tuple[CanonicalClass, ...] = Field(min_length=2, max_length=2)
    critical_slice_ids: tuple[SafeToken, ...] = Field(min_length=22, max_length=22)
    reporting_dimensions: tuple[SafeToken, ...] = Field(min_length=11, max_length=11)
    maximum_attempts: Literal[2] = 2
    maximum_wall_time_seconds_per_attempt: Literal[900] = 900
    maximum_report_bytes: Literal[262144] = 262_144
    maximum_attempt_record_bytes: Literal[65536] = 65_536
    network_allowed: Literal[False] = False
    raw_data_scan_allowed: Literal[False] = False
    aggregate_only: Literal[True] = True
    row_or_member_identifiers_allowed: Literal[False] = False
    record_media_or_annotation_digests_allowed: Literal[False] = False
    timestamps_or_random_ids_allowed: Literal[False] = False
    authorization: P4014AAuthorizationBoundaryV1

    @field_validator("schema_version", "proposal_version", mode="before")
    @classmethod
    def _require_exact_version(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("P4-014A proposal versions must be exact integers")
        return value

    @field_validator(
        "permitted_direct_input_count",
        "maximum_attempts",
        "maximum_wall_time_seconds_per_attempt",
        "maximum_report_bytes",
        "maximum_attempt_record_bytes",
        mode="before",
    )
    @classmethod
    def _require_exact_integer(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("P4-014A proposal limits must be exact integers")
        return value

    @field_validator(
        "execution_authorized",
        "founder_approval_required",
        "network_allowed",
        "raw_data_scan_allowed",
        "aggregate_only",
        "row_or_member_identifiers_allowed",
        "record_media_or_annotation_digests_allowed",
        "timestamps_or_random_ids_allowed",
        mode="before",
    )
    @classmethod
    def _require_exact_boolean(cls, value: object) -> object:
        if type(value) is not bool:
            raise ValueError("P4-014A proposal flags must be exact booleans")
        return value

    @field_validator("inputs", "authorization", mode="before")
    @classmethod
    def _revalidate_nested(cls, value: object) -> object:
        if isinstance(value, ContractModel):
            return value.model_dump(mode="python")
        return value

    @field_validator("supported_classes", "unsupported_classes", mode="before")
    @classmethod
    def _revalidate_classes(cls, value: object) -> object:
        if isinstance(value, tuple | list):
            return tuple(value)
        return value

    @field_validator("critical_slice_ids", "reporting_dimensions", mode="before")
    @classmethod
    def _revalidate_tokens(cls, value: object) -> object:
        if isinstance(value, tuple | list):
            return tuple(value)
        return value

    @model_validator(mode="after")
    def _require_exact_scope(self) -> P4014AActionProposalV1:
        if (
            self.supported_classes != SUPPORTED_CLASSES
            or self.unsupported_classes != UNSUPPORTED_CLASSES
            or self.critical_slice_ids != CRITICAL_SLICE_IDS
            or self.reporting_dimensions != REPORTING_DIMENSIONS
        ):
            raise ValueError("P4-014A proposal scope does not match the approved gates")
        return self

    def canonical_bytes(self) -> bytes:
        validated = type(self).model_validate(self.model_dump(mode="python"))
        value = cast(JsonValue, validated.model_dump(mode="json"))
        return canonical_bytes(value, max_bytes=MAX_P4_014A_PROPOSAL_BYTES)

    @property
    def content_digest(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()

    @classmethod
    def from_json(cls, raw: bytes | str) -> P4014AActionProposalV1:
        value = parse_json_strict(raw, max_bytes=MAX_P4_014A_PROPOSAL_BYTES)
        parsed = cls.model_validate(value)
        if parsed.canonical_bytes() != (raw.encode("utf-8") if isinstance(raw, str) else raw):
            raise ValueError("P4-014A proposal must use canonical JSON bytes")
        return parsed


class P4014AEvidenceUniverseV1(ContractModel):
    record_count: Literal[28411] = 28_411
    media_record_count: Literal[28401] = 28_401
    annotation_only_record_count: Literal[10] = 10
    positive_only_candidate_count: Literal[17870] = 17_870
    unknown_target_completeness_record_count: Literal[28411] = 28_411
    qualified_complete_evaluation_record_count: Literal[0] = 0
    qualifying_independent_evaluation_group_count: Literal[0] = 0
    actual_independent_group_count: Literal[UnderlyingTruthState.UNKNOWN] = (
        UnderlyingTruthState.UNKNOWN
    )
    target_absence_truth: Literal[UnderlyingTruthState.UNKNOWN] = UnderlyingTruthState.UNKNOWN
    not_observable_truth: Literal[UnderlyingTruthState.NOT_PROVIDED] = (
        UnderlyingTruthState.NOT_PROVIDED
    )
    training_validation_isolation: Literal[UnderlyingTruthState.UNKNOWN] = (
        UnderlyingTruthState.UNKNOWN
    )
    missing_target_labels_may_mean_absent: Literal[False] = False
    unknown_completeness_negative_supervision_allowed: Literal[False] = False

    @field_validator(
        "record_count",
        "media_record_count",
        "annotation_only_record_count",
        "positive_only_candidate_count",
        "unknown_target_completeness_record_count",
        "qualified_complete_evaluation_record_count",
        "qualifying_independent_evaluation_group_count",
        mode="before",
    )
    @classmethod
    def _require_exact_integer(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("P4-014A evidence counts must be exact integers")
        return value

    @field_validator(
        "missing_target_labels_may_mean_absent",
        "unknown_completeness_negative_supervision_allowed",
        mode="before",
    )
    @classmethod
    def _require_exact_false(cls, value: object) -> object:
        if value is not False:
            raise ValueError("unknown labels may not become negative evaluation truth")
        return value

    @model_validator(mode="after")
    def _reconcile_counts(self) -> P4014AEvidenceUniverseV1:
        if (
            self.media_record_count + self.annotation_only_record_count != self.record_count
            or self.unknown_target_completeness_record_count != self.record_count
        ):
            raise ValueError("P4-014A evidence-universe counts do not reconcile")
        return self


class P4014AClassEvidenceV1(ContractModel):
    task_id: WarehouseModelTask
    class_id: CanonicalClass
    minimum_independent_groups: PositiveCount
    minimum_truth_objects: PositiveCount
    minimum_predictions: PositiveCount
    minimum_task_decision_independent_groups: Literal[75] = 75
    minimum_task_decision_cases: Literal[100] = 100
    minimum_task_decision_not_observable_cases: Literal[50] = 50
    minimum_ppe_independent_groups: Literal[75] | None = None
    minimum_ppe_association_trials: Literal[100] | None = None
    minimum_ppe_not_observable_trials: Literal[50] | None = None
    qualified_independent_groups: Literal[0] = 0
    qualified_truth_objects: Literal[0] = 0
    qualified_task_decision_cases: Literal[0] = 0
    qualified_not_observable_cases: Literal[0] = 0
    qualified_ppe_association_trials: Literal[0] = 0
    annotation_completeness: Literal[UnderlyingTruthState.UNKNOWN] = UnderlyingTruthState.UNKNOWN
    actual_independent_groups: Literal[UnderlyingTruthState.UNKNOWN] = UnderlyingTruthState.UNKNOWN
    prediction_evidence: Literal[UnderlyingTruthState.NOT_EXECUTED] = (
        UnderlyingTruthState.NOT_EXECUTED
    )
    status: Literal[QualificationStatus.INSUFFICIENT_EVIDENCE] = (
        QualificationStatus.INSUFFICIENT_EVIDENCE
    )

    @field_validator(
        "minimum_independent_groups",
        "minimum_truth_objects",
        "minimum_predictions",
        "minimum_task_decision_independent_groups",
        "minimum_task_decision_cases",
        "minimum_task_decision_not_observable_cases",
        "minimum_ppe_independent_groups",
        "minimum_ppe_association_trials",
        "minimum_ppe_not_observable_trials",
        "qualified_independent_groups",
        "qualified_truth_objects",
        "qualified_task_decision_cases",
        "qualified_not_observable_cases",
        "qualified_ppe_association_trials",
        mode="before",
    )
    @classmethod
    def _require_exact_integer(cls, value: object) -> object:
        if value is None:
            return value
        if type(value) is not int:
            raise ValueError("P4-014A class counts must be exact integers")
        return value

    @model_validator(mode="after")
    def _require_ppe_denominators_only_for_ppe(self) -> P4014AClassEvidenceV1:
        ppe = self.class_id in _PPE_CLASSES
        observed = (
            self.minimum_ppe_independent_groups,
            self.minimum_ppe_association_trials,
            self.minimum_ppe_not_observable_trials,
        )
        if observed != (_PPE_DECISION_MINIMUMS if ppe else (None, None, None)):
            raise ValueError("P4-014A PPE denominators do not match the class boundary")
        return self


class P4014ACriticalSliceEvidenceV1(ContractModel):
    slice_id: SafeToken
    task_id: WarehouseModelTask
    class_id: CanonicalClass
    metric: GateMetric
    direction: GateDirection
    threshold_basis_points: Annotated[int, Strict(), Field(ge=0, le=10_000)]
    minimum_independent_groups: PositiveCount
    minimum_eligible_trials: PositiveCount
    qualified_independent_groups: Literal[0] = 0
    qualified_eligible_trials: Literal[0] = 0
    status: Literal[QualificationStatus.INSUFFICIENT_EVIDENCE] = (
        QualificationStatus.INSUFFICIENT_EVIDENCE
    )

    @field_validator(
        "minimum_independent_groups",
        "minimum_eligible_trials",
        "threshold_basis_points",
        "qualified_independent_groups",
        "qualified_eligible_trials",
        mode="before",
    )
    @classmethod
    def _require_exact_integer(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("P4-014A slice counts must be exact integers")
        return value


class P4014AReportingDimensionV1(ContractModel):
    dimension_id: SafeToken
    minimum_independent_groups_per_eligible_cell: Literal[30] = 30
    minimum_eligible_trials_per_eligible_cell: Literal[40] = 40
    class_applicability: Literal[UnderlyingTruthState.UNKNOWN] = UnderlyingTruthState.UNKNOWN
    value_catalog: Literal[UnderlyingTruthState.NOT_PROVIDED] = UnderlyingTruthState.NOT_PROVIDED
    eligible_cell_count: None = None
    qualified_cell_count: Literal[0] = 0
    status: Literal[QualificationStatus.INSUFFICIENT_EVIDENCE] = (
        QualificationStatus.INSUFFICIENT_EVIDENCE
    )

    @field_validator(
        "minimum_independent_groups_per_eligible_cell",
        "minimum_eligible_trials_per_eligible_cell",
        "qualified_cell_count",
        mode="before",
    )
    @classmethod
    def _require_exact_integer(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("P4-014A dimension counts must be exact integers")
        return value


class P4014ADownstreamDispositionV1(ContractModel):
    p4_014b: Literal[
        "NOT_AUTHORIZED_OR_QUALIFIED_AND_CANNOT_PASS_WITHOUT_QUALIFIED_HARD_NEGATIVES"
    ] = "NOT_AUTHORIZED_OR_QUALIFIED_AND_CANNOT_PASS_WITHOUT_QUALIFIED_HARD_NEGATIVES"
    p4_014c_and_p4_014d: Literal["RETAIN_SEPARATE_EXACT_G4_FINAL_DATA_APPROVALS"] = (
        "RETAIN_SEPARATE_EXACT_G4_FINAL_DATA_APPROVALS"
    )
    p4_015: Literal["BLOCKED_UNTIL_COMPLETE_DEVELOPMENT_EVIDENCE_EXISTS"] = (
        "BLOCKED_UNTIL_COMPLETE_DEVELOPMENT_EVIDENCE_EXISTS"
    )
    p4_016: Literal["BLOCKED_PENDING_PASSING_P4_015_AND_P4_014B_PLUS_SEPARATE_G4_TRAIN"] = (
        "BLOCKED_PENDING_PASSING_P4_015_AND_P4_014B_PLUS_SEPARATE_G4_TRAIN"
    )
    p4_019_through_p4_023: Literal["BLOCKED_BY_EXISTING_DEPENDENCY_AND_APPROVAL_CHAINS"] = (
        "BLOCKED_BY_EXISTING_DEPENDENCY_AND_APPROVAL_CHAINS"
    )


class P4014AReportBindingsV1(ContractModel):
    approved_action_proposal: ArtifactIdentityV1
    p4_013_report: ArtifactIdentityV1
    p4_014_gate_packet: ArtifactIdentityV1
    execution_repository_commit: FullGitCommit
    runner_bundle_sha256: Sha256Digest

    @field_validator(
        "approved_action_proposal", "p4_013_report", "p4_014_gate_packet", mode="before"
    )
    @classmethod
    def _revalidate_artifact(cls, value: object) -> object:
        if isinstance(value, ContractModel):
            return value.model_dump(mode="python")
        return value

    @model_validator(mode="after")
    def _require_exact_evidence(self) -> P4014AReportBindingsV1:
        proposal = build_p4_014a_action_proposal(
            execution_repository_commit=self.execution_repository_commit,
            runner_bundle_sha256=self.runner_bundle_sha256,
        )
        expected_proposal = ArtifactIdentityV1(
            sha256=proposal.content_digest,
            byte_size=len(proposal.canonical_bytes()),
        )
        if (
            self.approved_action_proposal != expected_proposal
            or self.p4_013_report != P4_013_REPORT_IDENTITY
            or self.p4_014_gate_packet != P4_014_GATE_PACKET_IDENTITY
        ):
            raise ValueError("P4-014A report bindings do not match current evidence")
        return self


class P4014AQualificationReportV1(ContractModel):
    schema_version: Literal[1] = 1
    report_id: Literal["p4-014a-development-evaluation-qualification"] = (
        "p4-014a-development-evaluation-qualification"
    )
    ticket_id: Literal["p4-014a"] = "p4-014a"
    attempt_number: Annotated[int, Strict(), Field(ge=1, le=2)]
    analysis_outcome: Literal["COMPLETE"] = "COMPLETE"
    disposition: Literal[EvidenceDisposition.INSUFFICIENT_EVIDENCE] = (
        EvidenceDisposition.INSUFFICIENT_EVIDENCE
    )
    bindings: P4014AReportBindingsV1
    evidence_universe: P4014AEvidenceUniverseV1
    class_evidence: tuple[P4014AClassEvidenceV1, ...] = Field(min_length=12, max_length=12)
    critical_slice_evidence: tuple[P4014ACriticalSliceEvidenceV1, ...] = Field(
        min_length=50, max_length=50
    )
    reporting_dimensions: tuple[P4014AReportingDimensionV1, ...] = Field(
        min_length=11, max_length=11
    )
    qualified_hard_negative_record_count: Literal[0] = 0
    qualified_hard_negative_frame_count: Literal[0] = 0
    qualified_hard_negative_group_count: Literal[0] = 0
    qualified_hard_negative_duration_milliseconds: Literal[0] = 0
    qualified_hard_lookalike_category_count: Literal[0] = 0
    qualified_not_observable_case_count: Literal[0] = 0
    minimum_hard_negative_frame_count: Literal[18000] = 18_000
    minimum_hard_negative_group_count: Literal[50] = 50
    minimum_hard_negative_duration_milliseconds: Literal[7200000] = 7_200_000
    minimum_hard_lookalike_category_count: Literal[5] = 5
    qualified_development_evaluation_manifest: None = None
    baseline_evaluation_authorized: Literal[False] = False
    p4_014b_execution_authorized: Literal[False] = False
    training_authorized: Literal[False] = False
    insufficiency_reasons: tuple[SafeToken, ...] = Field(min_length=5, max_length=5)
    downstream: P4014ADownstreamDispositionV1
    authorization: P4014AAuthorizationBoundaryV1

    @field_validator("schema_version", "attempt_number", mode="before")
    @classmethod
    def _require_exact_version(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("P4-014A report version must be an exact integer")
        return value

    @field_validator(
        "qualified_hard_negative_record_count",
        "qualified_hard_negative_frame_count",
        "qualified_hard_negative_group_count",
        "qualified_hard_negative_duration_milliseconds",
        "qualified_hard_lookalike_category_count",
        "qualified_not_observable_case_count",
        "minimum_hard_negative_frame_count",
        "minimum_hard_negative_group_count",
        "minimum_hard_negative_duration_milliseconds",
        "minimum_hard_lookalike_category_count",
        mode="before",
    )
    @classmethod
    def _require_exact_integer(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("P4-014A report counts must be exact integers")
        return value

    @field_validator(
        "baseline_evaluation_authorized",
        "p4_014b_execution_authorized",
        "training_authorized",
        mode="before",
    )
    @classmethod
    def _require_exact_false(cls, value: object) -> object:
        if value is not False:
            raise ValueError("P4-014A insufficiency cannot authorize downstream execution")
        return value

    @field_validator(
        "bindings",
        "evidence_universe",
        "downstream",
        "authorization",
        mode="before",
    )
    @classmethod
    def _revalidate_nested(cls, value: object) -> object:
        if isinstance(value, ContractModel):
            return value.model_dump(mode="python")
        return value

    @field_validator(
        "class_evidence", "critical_slice_evidence", "reporting_dimensions", mode="before"
    )
    @classmethod
    def _revalidate_rows(cls, value: object) -> object:
        if isinstance(value, tuple | list):
            return tuple(
                item.model_dump(mode="python") if isinstance(item, ContractModel) else item
                for item in value
            )
        return value

    @field_validator("insufficiency_reasons", mode="before")
    @classmethod
    def _revalidate_reasons(cls, value: object) -> object:
        if isinstance(value, tuple | list):
            return tuple(value)
        return value

    @model_validator(mode="after")
    def _require_complete_insufficiency_matrix(self) -> P4014AQualificationReportV1:
        class_specs = tuple(
            (
                item.task_id,
                item.class_id,
                item.minimum_independent_groups,
                item.minimum_truth_objects,
                item.minimum_predictions,
            )
            for item in self.class_evidence
        )
        slice_specs = tuple(
            (
                item.slice_id,
                item.task_id,
                item.metric,
                item.direction,
                item.threshold_basis_points,
                item.minimum_independent_groups,
                item.minimum_eligible_trials,
                item.class_id,
            )
            for item in self.critical_slice_evidence
        )
        expected_dimensions = tuple(
            P4014AReportingDimensionV1(dimension_id=value) for value in REPORTING_DIMENSIONS
        )
        if (
            class_specs != _EXPECTED_CLASS_GATE_SPECS
            or slice_specs != _EXPECTED_SLICE_CELL_SPECS
            or self.reporting_dimensions != expected_dimensions
            or self.insufficiency_reasons != INSUFFICIENCY_REASONS
        ):
            raise ValueError("P4-014A report does not enumerate the complete gate matrix")
        return self

    def canonical_bytes(self) -> bytes:
        validated = type(self).model_validate(self.model_dump(mode="python"))
        value = cast(JsonValue, validated.model_dump(mode="json"))
        return canonical_bytes(value, max_bytes=MAX_P4_014A_REPORT_BYTES)

    @property
    def content_digest(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()

    @classmethod
    def from_json(cls, raw: bytes | str) -> P4014AQualificationReportV1:
        value = parse_json_strict(raw, max_bytes=MAX_P4_014A_REPORT_BYTES)
        parsed = cls.model_validate(value)
        if parsed.canonical_bytes() != (raw.encode("utf-8") if isinstance(raw, str) else raw):
            raise ValueError("P4-014A report must use canonical JSON bytes")
        return parsed


class P4014AAttemptReservationV1(ContractModel):
    schema_version: Literal[1] = 1
    ticket_id: Literal["p4-014a"] = "p4-014a"
    attempt_number: Annotated[int, Strict(), Field(ge=1, le=2)]
    approved_action_proposal_sha256: Sha256Digest
    execution_repository_commit: FullGitCommit
    runner_bundle_sha256: Sha256Digest

    @field_validator("schema_version", "attempt_number", mode="before")
    @classmethod
    def _require_exact_integer(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("P4-014A reservation integers must be exact")
        return value

    def canonical_bytes(self) -> bytes:
        validated = type(self).model_validate(self.model_dump(mode="python"))
        value = cast(JsonValue, validated.model_dump(mode="json"))
        return canonical_bytes(value, max_bytes=MAX_P4_014A_ATTEMPT_BYTES)

    @property
    def content_digest(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()

    @classmethod
    def from_json(cls, raw: bytes | str) -> P4014AAttemptReservationV1:
        value = parse_json_strict(raw, max_bytes=MAX_P4_014A_ATTEMPT_BYTES)
        parsed = cls.model_validate(value)
        if parsed.canonical_bytes() != (raw.encode("utf-8") if isinstance(raw, str) else raw):
            raise ValueError("P4-014A attempt reservation must use canonical JSON bytes")
        return parsed


class P4014AAttemptRecordV1(ContractModel):
    schema_version: Literal[1] = 1
    ticket_id: Literal["p4-014a"] = "p4-014a"
    attempt_number: Annotated[int, Strict(), Field(ge=1, le=2)]
    approved_action_proposal_sha256: Sha256Digest
    execution_repository_commit: FullGitCommit
    runner_bundle_sha256: Sha256Digest
    outcome: AttemptOutcome
    report: ArtifactIdentityV1 | None = None
    failure_code: SafeToken | None = None

    @field_validator("schema_version", "attempt_number", mode="before")
    @classmethod
    def _require_exact_integer(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("P4-014A attempt integers must be exact")
        return value

    @field_validator("report", mode="before")
    @classmethod
    def _revalidate_report(cls, value: object) -> object:
        if isinstance(value, ContractModel):
            return value.model_dump(mode="python")
        return value

    @model_validator(mode="after")
    def _require_consistent_outcome(self) -> P4014AAttemptRecordV1:
        if self.outcome is AttemptOutcome.DERIVED:
            if self.report is None or self.failure_code is not None:
                raise ValueError("successful P4-014A attempts require only a report")
        elif self.report is not None or self.failure_code is None:
            raise ValueError("aborted P4-014A attempts require only a failure code")
        return self

    def canonical_bytes(self) -> bytes:
        validated = type(self).model_validate(self.model_dump(mode="python"))
        value = cast(JsonValue, validated.model_dump(mode="json"))
        return canonical_bytes(value, max_bytes=MAX_P4_014A_ATTEMPT_BYTES)

    @property
    def content_digest(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()

    @classmethod
    def from_json(cls, raw: bytes | str) -> P4014AAttemptRecordV1:
        value = parse_json_strict(raw, max_bytes=MAX_P4_014A_ATTEMPT_BYTES)
        parsed = cls.model_validate(value)
        if parsed.canonical_bytes() != (raw.encode("utf-8") if isinstance(raw, str) else raw):
            raise ValueError("P4-014A attempt must use canonical JSON bytes")
        return parsed


def current_p4_014a_input_bindings() -> P4014AInputBindingsV1:
    return P4014AInputBindingsV1(
        p4_013_report=P4_013_REPORT_IDENTITY,
        p4_013_runner_bundle_sha256=P4_013_RUNNER_SHA256,
        p4_014_gate_packet=P4_014_GATE_PACKET_IDENTITY,
        p4_014_runner_bundle_sha256=P4_014_RUNNER_SHA256,
    )


def build_p4_014a_action_proposal(
    *, execution_repository_commit: str, runner_bundle_sha256: str
) -> P4014AActionProposalV1:
    """Build the exact non-authorizing action proposed for founder approval."""

    return P4014AActionProposalV1(
        execution_repository_commit=execution_repository_commit,
        runner_bundle_sha256=runner_bundle_sha256,
        inputs=current_p4_014a_input_bindings(),
        supported_classes=SUPPORTED_CLASSES,
        unsupported_classes=UNSUPPORTED_CLASSES,
        critical_slice_ids=CRITICAL_SLICE_IDS,
        reporting_dimensions=REPORTING_DIMENSIONS,
        authorization=P4014AAuthorizationBoundaryV1(),
    )


def build_p4_014a_insufficiency_report(
    disposition: P4013DispositionReportV1,
    gate_packet: P4014GatePacketV1,
    proposal: P4014AActionProposalV1,
    *,
    approved_action_proposal_sha256: str,
    execution_repository_commit: str,
    runner_bundle_sha256: str,
    attempt_number: int,
) -> P4014AQualificationReportV1:
    """Map the exact approved current evidence to every P4-014A gate denominator."""

    if (
        disposition.content_digest != P4_013_REPORT_IDENTITY.sha256
        or len(disposition.canonical_bytes()) != P4_013_REPORT_IDENTITY.byte_size
        or disposition.bindings.runner_bundle_sha256 != P4_013_RUNNER_SHA256
        or disposition.disposition is not EvidenceDisposition.INSUFFICIENT_EVIDENCE
    ):
        raise ValueError("P4-014A requires the exact P4-013 disposition")
    if (
        gate_packet.content_digest != P4_014_GATE_PACKET_IDENTITY.sha256
        or len(gate_packet.canonical_bytes()) != P4_014_GATE_PACKET_IDENTITY.byte_size
        or gate_packet.bindings.gate_packet_runner_sha256 != P4_014_RUNNER_SHA256
        or gate_packet.state is not GatePacketState.PROPOSED
        or gate_packet.current_evidence.target_complete_development_evaluation_available
        or gate_packet.current_evidence.qualified_negative_record_count != 0
    ):
        raise ValueError("P4-014A requires the exact approved P4-014 gate packet")
    if (
        proposal.content_digest != approved_action_proposal_sha256
        or proposal.execution_repository_commit != execution_repository_commit
        or proposal.runner_bundle_sha256 != runner_bundle_sha256
        or proposal.inputs != current_p4_014a_input_bindings()
    ):
        raise ValueError("P4-014A action does not match the exact approved proposal")

    task_classes: dict[WarehouseModelTask, tuple[CanonicalClass, ...]] = {}
    class_rows: list[P4014AClassEvidenceV1] = []
    for task_gate in gate_packet.task_gates:
        ordered_classes = tuple(sorted(task_gate.classes, key=lambda item: item.value))
        task_classes[task_gate.task_id] = ordered_classes
        for class_id in ordered_classes:
            class_rows.append(
                P4014AClassEvidenceV1(
                    task_id=task_gate.task_id,
                    class_id=class_id,
                    minimum_independent_groups=task_gate.minimum_independent_groups_per_class,
                    minimum_truth_objects=task_gate.minimum_eligible_truth_per_class,
                    minimum_predictions=task_gate.minimum_eligible_predictions_per_class,
                    minimum_ppe_independent_groups=(
                        gate_packet.ppe_decisions.minimum_independent_groups
                        if class_id in _PPE_CLASSES
                        else None
                    ),
                    minimum_ppe_association_trials=(
                        gate_packet.ppe_decisions.minimum_association_trials
                        if class_id in _PPE_CLASSES
                        else None
                    ),
                    minimum_ppe_not_observable_trials=(
                        gate_packet.ppe_decisions.minimum_not_observable_trials
                        if class_id in _PPE_CLASSES
                        else None
                    ),
                )
            )
    ordered_class_rows = tuple(sorted(class_rows, key=lambda item: item.class_id.value))
    if tuple(item.class_id for item in ordered_class_rows) != SUPPORTED_CLASSES:
        raise ValueError("P4-014A supported classes changed")

    slice_rows = tuple(
        sorted(
            (
                P4014ACriticalSliceEvidenceV1(
                    slice_id=item.slice_id,
                    task_id=item.task_id,
                    class_id=class_id,
                    metric=item.metric,
                    direction=item.direction,
                    threshold_basis_points=item.threshold_basis_points,
                    minimum_independent_groups=item.minimum_independent_groups,
                    minimum_eligible_trials=item.minimum_eligible_trials,
                )
                for item in gate_packet.critical_slices
                for class_id in task_classes[item.task_id]
            ),
            key=lambda value: (value.slice_id, value.class_id.value),
        )
    )
    if len(slice_rows) != 50 or tuple(sorted({item.slice_id for item in slice_rows})) != (
        CRITICAL_SLICE_IDS
    ):
        raise ValueError("P4-014A critical slice cells changed")

    dimensions = tuple(
        P4014AReportingDimensionV1(
            dimension_id=dimension,
            minimum_independent_groups_per_eligible_cell=(
                gate_packet.required_slice_reporting.minimum_independent_groups_per_eligible_cell
            ),
            minimum_eligible_trials_per_eligible_cell=(
                gate_packet.required_slice_reporting.minimum_eligible_trials_per_eligible_cell
            ),
        )
        for dimension in REPORTING_DIMENSIONS
    )
    proposal_identity = ArtifactIdentityV1(
        sha256=proposal.content_digest,
        byte_size=len(proposal.canonical_bytes()),
    )
    return P4014AQualificationReportV1(
        attempt_number=attempt_number,
        bindings=P4014AReportBindingsV1(
            approved_action_proposal=proposal_identity,
            p4_013_report=P4_013_REPORT_IDENTITY,
            p4_014_gate_packet=P4_014_GATE_PACKET_IDENTITY,
            execution_repository_commit=execution_repository_commit,
            runner_bundle_sha256=runner_bundle_sha256,
        ),
        evidence_universe=P4014AEvidenceUniverseV1(),
        class_evidence=ordered_class_rows,
        critical_slice_evidence=slice_rows,
        reporting_dimensions=dimensions,
        minimum_hard_negative_frame_count=(
            gate_packet.negative_minimum.minimum_verified_negative_frames
        ),
        minimum_hard_negative_group_count=(
            gate_packet.negative_minimum.minimum_independent_source_groups
        ),
        minimum_hard_negative_duration_milliseconds=(
            gate_packet.negative_minimum.minimum_verified_negative_duration_milliseconds
        ),
        minimum_hard_lookalike_category_count=(
            gate_packet.negative_minimum.minimum_hard_lookalike_categories
        ),
        insufficiency_reasons=INSUFFICIENCY_REASONS,
        downstream=P4014ADownstreamDispositionV1(),
        authorization=P4014AAuthorizationBoundaryV1(),
    )


__all__ = [
    "CRITICAL_SLICE_IDS",
    "MAX_P4_014A_ATTEMPT_BYTES",
    "MAX_P4_014A_PROPOSAL_BYTES",
    "MAX_P4_014A_REPORT_BYTES",
    "P4_013_REPORT_IDENTITY",
    "P4_014_GATE_PACKET_IDENTITY",
    "REPORTING_DIMENSIONS",
    "SUPPORTED_CLASSES",
    "UNSUPPORTED_CLASSES",
    "AttemptOutcome",
    "P4014AActionProposalV1",
    "P4014AAttemptRecordV1",
    "P4014AAttemptReservationV1",
    "P4014AQualificationReportV1",
    "build_p4_014a_action_proposal",
    "build_p4_014a_insufficiency_report",
    "current_p4_014a_input_bindings",
]
