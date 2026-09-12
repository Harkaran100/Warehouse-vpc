"""Immutable source-aware curation policy for the Phase 4 training inputs."""

from __future__ import annotations

import hashlib
import hmac
from enum import StrEnum
from typing import Annotated, Literal, cast

from pydantic import Field, StringConstraints, field_validator, model_validator

from warehouse_vpc.contracts.canonical import JsonValue, canonical_bytes, parse_json_strict
from warehouse_vpc.contracts.envelope import Sha256Digest
from warehouse_vpc.contracts.model import ContractModel
from warehouse_vpc.modeling.characterization import ADDVERB_CLASS_NAMES
from warehouse_vpc.modeling.contracts import CanonicalClass
from warehouse_vpc.modeling.source_adapters import CONSTRUCTION_PPE_CLASS_NAMES

SOURCE_AWARE_CURATION_SCHEMA_VERSION = 1
MAX_SOURCE_AWARE_CURATION_BYTES = 128 * 1024

P4_010B_CHARACTERIZATION_REPORT_SHA256 = (
    "16df78c8cadf9bd5502375c632f342ae50fc8e39f278b161969cb819a262a107"
)
P4_010B_CHARACTERIZATION_DETAIL_SHA256 = (
    "ad802e610f0d91ef8cdb530ad8e7077771862cc45d7dc256d4017a78d9186620"
)
P4_011A_DEPENDENCY_REPORT_SHA256 = (
    "cdf6d315a4760091e5aade9f7f8072f78e7b2dd91406238af81c320e7a7dca30"
)
P4_011A_DEPENDENCY_DETAIL_SHA256 = (
    "8e36c734fc7dcb17900bf7e29c76b6dc33446b398e8fd54c7264f2e2de9dd7b9"
)
P4_012A_PROTECTED_PLAN_SHA256 = "d5a18cc35c3b6e9dede699cb7315b6d2301f53fd8d522dd6766e56318f1ae02b"

LOCO_CLASS_NAMES = (
    "forklift",
    "pallet",
    "pallet_truck",
    "small_load_carrier",
    "stillage",
)

type PolicyToken = Annotated[
    str,
    StringConstraints(
        strict=True,
        min_length=1,
        max_length=128,
        pattern=r"^[a-z0-9][a-z0-9]*(?:[._-][a-z0-9]+)*$",
    ),
]
type SourceLabel = Annotated[
    str,
    StringConstraints(
        strict=True,
        min_length=1,
        max_length=256,
        pattern=r"^[^\x00-\x1f\x7f]+$",
    ),
]


class SourceDomainRole(StrEnum):
    WAREHOUSE_PRIMARY = "WAREHOUSE_PRIMARY"
    LOGISTICS_REINFORCEMENT = "LOGISTICS_REINFORCEMENT"
    OUT_OF_DOMAIN_PPE_TRANSFER = "OUT_OF_DOMAIN_PPE_TRANSFER"


class AnnotationCompleteness(StrEnum):
    UNKNOWN = "UNKNOWN"


class SourceClassUse(StrEnum):
    POSITIVE_BOX_ONLY = "POSITIVE_BOX_ONLY"
    CONTEXT_ONLY = "CONTEXT_ONLY"
    EXCLUDED_OUT_OF_SCOPE = "EXCLUDED_OUT_OF_SCOPE"
    BLOCKING_MAPPING_GAP = "BLOCKING_MAPPING_GAP"


class NegativeSupervision(StrEnum):
    PROHIBITED = "PROHIBITED"


class RecordState(StrEnum):
    REFERENCED_ADAPTER_ACCEPTED = "REFERENCED_ADAPTER_ACCEPTED"
    UNREFERENCED_MEDIA = "UNREFERENCED_MEDIA"
    UNREFERENCED_LABEL_NO_MEDIA = "UNREFERENCED_LABEL_NO_MEDIA"
    ADAPTER_REJECTED = "ADAPTER_REJECTED"


class RecordUse(StrEnum):
    CANDIDATE_IF_MAPPED_POSITIVE = "CANDIDATE_IF_MAPPED_POSITIVE"
    EXCLUDE = "EXCLUDE"
    QUARANTINE = "QUARANTINE"
    GAP = "GAP"


class RecordDecisionStage(StrEnum):
    ADAPTER_REJECTED = "ADAPTER_REJECTED"
    UNPAIRED_RECORD = "UNPAIRED_RECORD"
    BLOCKING_MAPPING = "BLOCKING_MAPPING"
    NO_MAPPED_POSITIVE = "NO_MAPPED_POSITIVE"
    POSITIVE_ONLY_CANDIDATE = "POSITIVE_ONLY_CANDIDATE"


class TargetSupport(StrEnum):
    POSITIVE_ONLY = "POSITIVE_ONLY"
    DERIVED_PARENT_ONLY = "DERIVED_PARENT_ONLY"
    ABSTRACT_PARENT_ONLY = "ABSTRACT_PARENT_ONLY"
    BLOCKING_GAP = "BLOCKING_GAP"


class CalibrationDisposition(StrEnum):
    METHOD_RETIRED = "METHOD_RETIRED"


class PartialLabelLossPolicy(ContractModel):
    unknown_coverage_zero_targets: Literal["SUPPRESS_EVERY_ZERO_VALUED_ANCHOR_CLASS_TERM"] = (
        "SUPPRESS_EVERY_ZERO_VALUED_ANCHOR_CLASS_TERM"
    )
    mapped_positive_classification: Literal["RETAIN_ASSIGNED_POSITIVE_TERMS"] = (
        "RETAIN_ASSIGNED_POSITIVE_TERMS"
    )
    box_regression: Literal["MAPPED_POSITIVES_ONLY"] = "MAPPED_POSITIVES_ONLY"
    identity_preserving_augmentations: Literal["MASK_PROPAGATION_REQUIRED"] = (
        "MASK_PROPAGATION_REQUIRED"
    )
    composite_augmentations: Literal["PROHIBITED_UNTIL_EXACT_MASK_PROPAGATION_VERIFIED"] = (
        "PROHIBITED_UNTIL_EXACT_MASK_PROPAGATION_VERIFIED"
    )
    negative_supervision: Literal["SEPARATELY_QUALIFIED_ONLY"] = "SEPARATELY_QUALIFIED_ONLY"


class SourceClassRule(ContractModel):
    source_label: SourceLabel
    completeness: Literal[AnnotationCompleteness.UNKNOWN] = AnnotationCompleteness.UNKNOWN
    use: SourceClassUse
    canonical_class_id: CanonicalClass | None = None
    negative_supervision: Literal[NegativeSupervision.PROHIBITED] = NegativeSupervision.PROHIBITED
    reason_code: PolicyToken

    @model_validator(mode="after")
    def _validate_use(self) -> SourceClassRule:
        if self.use is SourceClassUse.POSITIVE_BOX_ONLY:
            if self.canonical_class_id is None:
                raise ValueError("positive-only source class requires a canonical target")
            if self.canonical_class_id in {
                CanonicalClass.PPE_ITEM,
                CanonicalClass.OBSTRUCTION_OBJECT,
            }:
                raise ValueError("abstract canonical classes cannot receive positive boxes")
        elif self.canonical_class_id is not None:
            raise ValueError("non-positive source class cannot claim a canonical target")
        return self


class RecordStateRule(ContractModel):
    state: RecordState
    use: RecordUse
    reason_code: PolicyToken

    @model_validator(mode="after")
    def _validate_record_use(self) -> RecordStateRule:
        if self.state is RecordState.REFERENCED_ADAPTER_ACCEPTED:
            if self.use is not RecordUse.CANDIDATE_IF_MAPPED_POSITIVE:
                raise ValueError("accepted referenced records must remain conditional candidates")
        elif self.state is RecordState.ADAPTER_REJECTED:
            if self.use is not RecordUse.QUARANTINE:
                raise ValueError("adapter-rejected records must be quarantined")
        elif self.use is not RecordUse.EXCLUDE:
            raise ValueError("records without a usable media/label pair must be excluded")
        return self


class SourceCurationRule(ContractModel):
    source_id: PolicyToken
    domain_role: SourceDomainRole
    annotation_completeness: Literal[AnnotationCompleteness.UNKNOWN] = (
        AnnotationCompleteness.UNKNOWN
    )
    class_rules: tuple[SourceClassRule, ...] = Field(min_length=1, max_length=64)
    record_rules: tuple[RecordStateRule, ...] = Field(min_length=4, max_length=4)
    publisher_partitions_are_final_splits: Literal[False] = False

    @field_validator("publisher_partitions_are_final_splits", mode="before")
    @classmethod
    def _require_exact_partition_flag(cls, value: object) -> object:
        if type(value) is not bool:
            raise ValueError("publisher partition flag must be a boolean")
        return value

    @field_validator("class_rules")
    @classmethod
    def _sort_class_rules(cls, values: tuple[SourceClassRule, ...]) -> tuple[SourceClassRule, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.source_label.encode("utf-8")))
        if len({item.source_label for item in ordered}) != len(ordered):
            raise ValueError("source class rules must be unique")
        return ordered

    @field_validator("record_rules")
    @classmethod
    def _sort_record_rules(cls, values: tuple[RecordStateRule, ...]) -> tuple[RecordStateRule, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.state.value))
        if {item.state for item in ordered} != set(RecordState):
            raise ValueError("every record state requires one disposition")
        return ordered


class CanonicalTargetRule(ContractModel):
    canonical_class_id: CanonicalClass
    support: TargetSupport
    source_ids: tuple[PolicyToken, ...] = Field(default=(), max_length=8)
    reason_code: PolicyToken

    @field_validator("source_ids")
    @classmethod
    def _sort_source_ids(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        ordered = tuple(sorted(values))
        if len(set(ordered)) != len(ordered):
            raise ValueError("canonical target source IDs must be unique")
        return ordered

    @model_validator(mode="after")
    def _validate_support(self) -> CanonicalTargetRule:
        if self.support in {TargetSupport.POSITIVE_ONLY, TargetSupport.DERIVED_PARENT_ONLY}:
            if not self.source_ids:
                raise ValueError("available target support requires a source")
        elif self.source_ids:
            raise ValueError("abstract or blocked targets cannot claim a source")
        if self.support is TargetSupport.ABSTRACT_PARENT_ONLY and self.canonical_class_id not in {
            CanonicalClass.PPE_ITEM,
            CanonicalClass.OBSTRUCTION_OBJECT,
        }:
            raise ValueError("only abstract ontology parents may use abstract support")
        return self


class BatchCalibrationRecord(ContractModel):
    source_plan_sha256: Sha256Digest
    completed_batch_count: Literal[1] = 1
    stopped_batch_count: Literal[21] = 21
    disposition: Literal[CalibrationDisposition.METHOD_RETIRED] = (
        CalibrationDisposition.METHOD_RETIRED
    )
    reason_codes: tuple[PolicyToken, ...] = Field(min_length=1, max_length=8)
    evidence_status: Literal["DECISION_ONLY_UNBOUND"] = "DECISION_ONLY_UNBOUND"
    replayable_judgments: Literal[False] = False
    claim_limit: Literal["decision-only-no-judgment-replay"] = "decision-only-no-judgment-replay"

    @field_validator("completed_batch_count", "stopped_batch_count", mode="before")
    @classmethod
    def _require_exact_counts(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("batch counts must be integers")
        return value

    @field_validator("replayable_judgments", mode="before")
    @classmethod
    def _require_exact_replayable_flag(cls, value: object) -> object:
        if type(value) is not bool:
            raise ValueError("replayable-judgments flag must be a boolean")
        return value

    @field_validator("reason_codes")
    @classmethod
    def _sort_reason_codes(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        ordered = tuple(sorted(values))
        if len(set(ordered)) != len(ordered):
            raise ValueError("calibration reasons must be unique")
        return ordered


class SourceAwareCurationPolicyV1(ContractModel):
    schema_version: Literal[1] = 1
    policy_id: Literal["warehouse-source-aware-curation"] = "warehouse-source-aware-curation"
    policy_version: Literal[1] = 1
    authorization_reference: Literal["p4-012c"] = "p4-012c"
    target_model_family: Literal["yolo26s"] = "yolo26s"
    experiment_shape: Literal["unified-detector-first"] = "unified-detector-first"
    characterization_report_sha256: Sha256Digest
    characterization_detail_sha256: Sha256Digest
    dependency_report_sha256: Sha256Digest
    dependency_detail_sha256: Sha256Digest
    calibration: BatchCalibrationRecord
    sources: tuple[SourceCurationRule, ...] = Field(min_length=1, max_length=8)
    target_rules: tuple[CanonicalTargetRule, ...] = Field(min_length=1, max_length=32)
    record_decision_precedence: tuple[RecordDecisionStage, ...] = Field(min_length=5, max_length=5)
    direct_standard_yolo_export_allowed: Literal[False] = False
    anchor_target_loss_mask_required: Literal[True] = True
    partial_label_loss: PartialLabelLossPolicy = Field(default_factory=PartialLabelLossPolicy)
    model_assisted_flagging_allowed: Literal[True] = True
    model_assisted_exclusion_mode: Literal["POLICY_REASON_REQUIRED"] = "POLICY_REASON_REQUIRED"
    model_assisted_certification_allowed: Literal[False] = False
    model_assisted_label_changes_allowed: Literal[False] = False
    residual_gaps: tuple[PolicyToken, ...] = Field(min_length=1, max_length=32)

    @field_validator("schema_version", "policy_version", mode="before")
    @classmethod
    def _require_exact_versions(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("policy versions must be integers")
        return value

    @field_validator(
        "direct_standard_yolo_export_allowed",
        "anchor_target_loss_mask_required",
        "model_assisted_flagging_allowed",
        "model_assisted_certification_allowed",
        "model_assisted_label_changes_allowed",
        mode="before",
    )
    @classmethod
    def _require_exact_policy_flags(cls, value: object) -> object:
        if type(value) is not bool:
            raise ValueError("policy flags must be booleans")
        return value

    @field_validator("sources")
    @classmethod
    def _sort_sources(
        cls, values: tuple[SourceCurationRule, ...]
    ) -> tuple[SourceCurationRule, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.source_id))
        if len({item.source_id for item in ordered}) != len(ordered):
            raise ValueError("source policies must be unique")
        return ordered

    @field_validator("target_rules")
    @classmethod
    def _sort_target_rules(
        cls, values: tuple[CanonicalTargetRule, ...]
    ) -> tuple[CanonicalTargetRule, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.canonical_class_id.value))
        if len({item.canonical_class_id for item in ordered}) != len(ordered):
            raise ValueError("canonical target rules must be unique")
        return ordered

    @field_validator("residual_gaps")
    @classmethod
    def _sort_residual_gaps(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        ordered = tuple(sorted(values))
        if len(set(ordered)) != len(ordered):
            raise ValueError("residual gaps must be unique")
        return ordered

    @field_validator("record_decision_precedence")
    @classmethod
    def _validate_record_decision_precedence(
        cls, values: tuple[RecordDecisionStage, ...]
    ) -> tuple[RecordDecisionStage, ...]:
        expected = (
            RecordDecisionStage.ADAPTER_REJECTED,
            RecordDecisionStage.UNPAIRED_RECORD,
            RecordDecisionStage.BLOCKING_MAPPING,
            RecordDecisionStage.NO_MAPPED_POSITIVE,
            RecordDecisionStage.POSITIVE_ONLY_CANDIDATE,
        )
        if values != expected:
            raise ValueError("record decision precedence must remain fail-closed")
        return values

    @model_validator(mode="after")
    def _validate_source_and_target_consistency(self) -> SourceAwareCurationPolicyV1:
        source_ids = {source.source_id for source in self.sources}
        mapped_sources: dict[CanonicalClass, set[str]] = {}
        for source in self.sources:
            for rule in source.class_rules:
                if rule.canonical_class_id is not None:
                    mapped_sources.setdefault(rule.canonical_class_id, set()).add(source.source_id)

        for target in self.target_rules:
            if not set(target.source_ids).issubset(source_ids):
                raise ValueError("canonical target references an unknown source")
            if target.support is TargetSupport.POSITIVE_ONLY and set(target.source_ids) != (
                mapped_sources.get(target.canonical_class_id, set())
            ):
                raise ValueError("positive target support must match source mappings")
        if set(mapped_sources) != {
            target.canonical_class_id
            for target in self.target_rules
            if target.support is TargetSupport.POSITIVE_ONLY
        }:
            raise ValueError("every positive source mapping requires one target rule")
        return self

    def canonical_bytes(self) -> bytes:
        validated = type(self).model_validate(self.model_dump(mode="python"))
        return canonical_bytes(
            cast(JsonValue, validated.model_dump(mode="json")),
            max_bytes=MAX_SOURCE_AWARE_CURATION_BYTES,
        )

    @property
    def content_digest(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()

    @classmethod
    def from_json(cls, raw: bytes | str) -> SourceAwareCurationPolicyV1:
        value = parse_json_strict(raw, max_bytes=MAX_SOURCE_AWARE_CURATION_BYTES)
        schema_version = value.get("schema_version") if isinstance(value, dict) else None
        if (
            type(schema_version) is not int
            or schema_version != SOURCE_AWARE_CURATION_SCHEMA_VERSION
        ):
            raise ValueError("source-aware curation policy version is unsupported")
        return cls.model_validate(value)


def _positive(source_label: str, target: CanonicalClass) -> SourceClassRule:
    return SourceClassRule(
        source_label=source_label,
        use=SourceClassUse.POSITIVE_BOX_ONLY,
        canonical_class_id=target,
        reason_code="publisher-positive-only",
    )


def _non_target(source_label: str, use: SourceClassUse, reason: str) -> SourceClassRule:
    return SourceClassRule(source_label=source_label, use=use, reason_code=reason)


def _record_rules() -> tuple[RecordStateRule, ...]:
    return (
        RecordStateRule(
            state=RecordState.REFERENCED_ADAPTER_ACCEPTED,
            use=RecordUse.CANDIDATE_IF_MAPPED_POSITIVE,
            reason_code="requires-mapped-positive",
        ),
        RecordStateRule(
            state=RecordState.UNREFERENCED_MEDIA,
            use=RecordUse.EXCLUDE,
            reason_code="no-publisher-annotation-record",
        ),
        RecordStateRule(
            state=RecordState.UNREFERENCED_LABEL_NO_MEDIA,
            use=RecordUse.EXCLUDE,
            reason_code="no-source-media",
        ),
        RecordStateRule(
            state=RecordState.ADAPTER_REJECTED,
            use=RecordUse.QUARANTINE,
            reason_code="source-adapter-rejected",
        ),
    )


def _target(
    class_id: CanonicalClass,
    support: TargetSupport,
    sources: tuple[str, ...] = (),
    reason: str = "publisher-positive-only",
) -> CanonicalTargetRule:
    return CanonicalTargetRule(
        canonical_class_id=class_id,
        support=support,
        source_ids=sources,
        reason_code=reason,
    )


def build_current_source_aware_curation_policy() -> SourceAwareCurationPolicyV1:
    """Build the exact P4-012C policy without reading media or external storage."""

    sources = (
        SourceCurationRule(
            source_id="addverb-warehouse",
            domain_role=SourceDomainRole.WAREHOUSE_PRIMARY,
            class_rules=(
                _positive("AMR", CanonicalClass.MOBILE_INDUSTRIAL_ROBOT),
                _positive("cart", CanonicalClass.CART),
                _positive("forklift", CanonicalClass.FORKLIFT),
                _positive("ladder", CanonicalClass.LADDER),
                _positive("pallet", CanonicalClass.PALLET),
                _non_target(
                    "palletjack",
                    SourceClassUse.BLOCKING_MAPPING_GAP,
                    "powered-state-unresolved",
                ),
                _positive("person", CanonicalClass.PERSON),
            ),
            record_rules=_record_rules(),
        ),
        SourceCurationRule(
            source_id="construction-ppe",
            domain_role=SourceDomainRole.OUT_OF_DOMAIN_PPE_TRANSFER,
            class_rules=(
                _positive("Person", CanonicalClass.PERSON),
                _positive("boots", CanonicalClass.SAFETY_FOOTWEAR),
                _positive("gloves", CanonicalClass.PROTECTIVE_GLOVES),
                _positive("goggles", CanonicalClass.EYE_PROTECTION),
                _positive("helmet", CanonicalClass.HARD_HAT),
                _non_target("no_boots", SourceClassUse.CONTEXT_ONLY, "absence-state-label"),
                _non_target("no_gloves", SourceClassUse.CONTEXT_ONLY, "absence-state-label"),
                _non_target("no_goggle", SourceClassUse.CONTEXT_ONLY, "absence-state-label"),
                _non_target("no_helmet", SourceClassUse.CONTEXT_ONLY, "absence-state-label"),
                _non_target("none", SourceClassUse.CONTEXT_ONLY, "generic-state-label"),
                _positive("vest", CanonicalClass.HIGH_VISIBILITY_GARMENT),
            ),
            record_rules=_record_rules(),
        ),
        SourceCurationRule(
            source_id="loco",
            domain_role=SourceDomainRole.LOGISTICS_REINFORCEMENT,
            class_rules=(
                _positive("forklift", CanonicalClass.FORKLIFT),
                _positive("pallet", CanonicalClass.PALLET),
                _non_target(
                    "pallet_truck",
                    SourceClassUse.BLOCKING_MAPPING_GAP,
                    "powered-state-unresolved",
                ),
                _positive("small_load_carrier", CanonicalClass.SMALL_LOAD_CARRIER),
                _non_target(
                    "stillage",
                    SourceClassUse.EXCLUDED_OUT_OF_SCOPE,
                    "ontology-v1-excludes-stillage",
                ),
            ),
            record_rules=_record_rules(),
        ),
    )
    targets = (
        _target(
            CanonicalClass.PERSON,
            TargetSupport.POSITIVE_ONLY,
            ("addverb-warehouse", "construction-ppe"),
        ),
        _target(
            CanonicalClass.POWERED_VEHICLE,
            TargetSupport.DERIVED_PARENT_ONLY,
            ("addverb-warehouse", "loco"),
            "subclass-evidence-only",
        ),
        _target(
            CanonicalClass.FORKLIFT,
            TargetSupport.POSITIVE_ONLY,
            ("addverb-warehouse", "loco"),
        ),
        _target(
            CanonicalClass.POWERED_PALLET_TRUCK,
            TargetSupport.BLOCKING_GAP,
            reason="powered-state-unresolved",
        ),
        _target(
            CanonicalClass.MOBILE_INDUSTRIAL_ROBOT,
            TargetSupport.POSITIVE_ONLY,
            ("addverb-warehouse",),
        ),
        _target(
            CanonicalClass.LOAD_UNIT,
            TargetSupport.DERIVED_PARENT_ONLY,
            ("addverb-warehouse", "loco"),
            "subclass-evidence-only",
        ),
        _target(
            CanonicalClass.PALLET,
            TargetSupport.POSITIVE_ONLY,
            ("addverb-warehouse", "loco"),
        ),
        _target(
            CanonicalClass.SMALL_LOAD_CARRIER,
            TargetSupport.POSITIVE_ONLY,
            ("loco",),
        ),
        _target(
            CanonicalClass.PPE_ITEM,
            TargetSupport.ABSTRACT_PARENT_ONLY,
            reason="abstract-ontology-parent",
        ),
        _target(
            CanonicalClass.HARD_HAT,
            TargetSupport.POSITIVE_ONLY,
            ("construction-ppe",),
        ),
        _target(
            CanonicalClass.HIGH_VISIBILITY_GARMENT,
            TargetSupport.POSITIVE_ONLY,
            ("construction-ppe",),
        ),
        _target(
            CanonicalClass.EYE_PROTECTION,
            TargetSupport.POSITIVE_ONLY,
            ("construction-ppe",),
        ),
        _target(
            CanonicalClass.HEARING_PROTECTION,
            TargetSupport.BLOCKING_GAP,
            reason="no-current-source-label",
        ),
        _target(
            CanonicalClass.PROTECTIVE_GLOVES,
            TargetSupport.POSITIVE_ONLY,
            ("construction-ppe",),
        ),
        _target(
            CanonicalClass.SAFETY_FOOTWEAR,
            TargetSupport.POSITIVE_ONLY,
            ("construction-ppe",),
        ),
        _target(
            CanonicalClass.OBSTRUCTION_OBJECT,
            TargetSupport.ABSTRACT_PARENT_ONLY,
            reason="abstract-ontology-parent",
        ),
        _target(CanonicalClass.CART, TargetSupport.POSITIVE_ONLY, ("addverb-warehouse",)),
        _target(CanonicalClass.LADDER, TargetSupport.POSITIVE_ONLY, ("addverb-warehouse",)),
    )
    return SourceAwareCurationPolicyV1(
        characterization_report_sha256=P4_010B_CHARACTERIZATION_REPORT_SHA256,
        characterization_detail_sha256=P4_010B_CHARACTERIZATION_DETAIL_SHA256,
        dependency_report_sha256=P4_011A_DEPENDENCY_REPORT_SHA256,
        dependency_detail_sha256=P4_011A_DEPENDENCY_DETAIL_SHA256,
        calibration=BatchCalibrationRecord(
            source_plan_sha256=P4_012A_PROTECTED_PLAN_SHA256,
            reason_codes=(
                "annotation-completeness-conflated",
                "domain-fit-conflated",
                "training-eligibility-conflated",
            ),
        ),
        sources=sources,
        target_rules=targets,
        record_decision_precedence=(
            RecordDecisionStage.ADAPTER_REJECTED,
            RecordDecisionStage.UNPAIRED_RECORD,
            RecordDecisionStage.BLOCKING_MAPPING,
            RecordDecisionStage.NO_MAPPED_POSITIVE,
            RecordDecisionStage.POSITIVE_ONLY_CANDIDATE,
        ),
        residual_gaps=(
            "anchor-target-loss-mask-not-implemented",
            "batch1-ledger-not-bound",
            "hearing-protection-positive-source-missing",
            "no-class-complete-negative-supervision",
            "powered-pallet-truck-mapping-unresolved",
        ),
    )


def decide_record_use(
    policy: SourceAwareCurationPolicyV1,
    source_id: str,
    state: RecordState,
    source_labels: tuple[str, ...],
) -> RecordUse:
    """Apply the policy's fail-closed record precedence for P4-012D."""

    validated = SourceAwareCurationPolicyV1.model_validate(policy.model_dump(mode="python"))
    if not hmac.compare_digest(
        validated.content_digest,
        current_source_aware_curation_policy_sha256(),
    ):
        raise ValueError("record decisions require the approved current policy")
    source = next(
        (candidate for candidate in validated.sources if candidate.source_id == source_id),
        None,
    )
    if source is None:
        raise ValueError("record decision source is not in the approved current policy")
    state_use = next(rule.use for rule in source.record_rules if rule.state is state)
    if state_use is not RecordUse.CANDIDATE_IF_MAPPED_POSITIVE:
        return state_use

    rules = {rule.source_label: rule for rule in source.class_rules}
    if any(label not in rules for label in source_labels):
        return RecordUse.GAP
    present_rules = tuple(rules[label] for label in source_labels)
    if any(rule.use is SourceClassUse.BLOCKING_MAPPING_GAP for rule in present_rules):
        return RecordUse.GAP
    if not any(rule.use is SourceClassUse.POSITIVE_BOX_ONLY for rule in present_rules):
        return RecordUse.EXCLUDE
    return RecordUse.CANDIDATE_IF_MAPPED_POSITIVE


def current_source_aware_curation_policy_sha256() -> str:
    return build_current_source_aware_curation_policy().content_digest


def admit_current_source_aware_curation_policy(
    raw: bytes | str,
) -> SourceAwareCurationPolicyV1:
    """Parse only the exact current policy; later policy changes require a new version."""

    parsed = SourceAwareCurationPolicyV1.from_json(raw)
    supplied = raw.encode("utf-8") if isinstance(raw, str) else raw
    canonical = parsed.canonical_bytes()
    if not hmac.compare_digest(supplied, canonical):
        raise ValueError("source-aware curation policy must use its canonical encoding")
    if not hmac.compare_digest(
        parsed.content_digest,
        current_source_aware_curation_policy_sha256(),
    ):
        raise ValueError("source-aware curation policy is not the approved current artifact")
    return parsed


def current_literal_class_names() -> dict[str, tuple[str, ...]]:
    """Return the exact literal source-class sets governed by this policy."""

    return {
        "addverb-warehouse": ADDVERB_CLASS_NAMES,
        "construction-ppe": CONSTRUCTION_PPE_CLASS_NAMES,
        "loco": LOCO_CLASS_NAMES,
    }


__all__ = [
    "LOCO_CLASS_NAMES",
    "MAX_SOURCE_AWARE_CURATION_BYTES",
    "P4_010B_CHARACTERIZATION_DETAIL_SHA256",
    "P4_010B_CHARACTERIZATION_REPORT_SHA256",
    "P4_011A_DEPENDENCY_DETAIL_SHA256",
    "P4_011A_DEPENDENCY_REPORT_SHA256",
    "P4_012A_PROTECTED_PLAN_SHA256",
    "SOURCE_AWARE_CURATION_SCHEMA_VERSION",
    "AnnotationCompleteness",
    "BatchCalibrationRecord",
    "CalibrationDisposition",
    "CanonicalTargetRule",
    "NegativeSupervision",
    "PartialLabelLossPolicy",
    "RecordDecisionStage",
    "RecordState",
    "RecordStateRule",
    "RecordUse",
    "SourceAwareCurationPolicyV1",
    "SourceClassRule",
    "SourceClassUse",
    "SourceCurationRule",
    "SourceDomainRole",
    "TargetSupport",
    "admit_current_source_aware_curation_policy",
    "build_current_source_aware_curation_policy",
    "current_literal_class_names",
    "current_source_aware_curation_policy_sha256",
    "decide_record_use",
]
