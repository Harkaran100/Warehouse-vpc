"""Deterministic pre-review planning for the P4-012A semantic data audit."""

from __future__ import annotations

import hashlib
import hmac
import importlib.metadata
import math
import os
import platform
import stat
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import Annotated, Literal, cast

from pydantic import Field, Strict, StringConstraints, field_validator, model_validator

from warehouse_vpc.contracts.canonical import (
    JsonValue,
    canonical_bytes,
    canonical_sha256,
    parse_json_strict,
)
from warehouse_vpc.contracts.envelope import Sha256Digest
from warehouse_vpc.contracts.model import ContractModel
from warehouse_vpc.modeling.annotations import SourceAnnotation
from warehouse_vpc.modeling.characterization import (
    CharacterizationOutcome,
    DataCharacterizationReportV1,
    _source_files,
    _verify_all_inputs,
)
from warehouse_vpc.modeling.dependencies import (
    DataDependencyReportV1,
    DependencyDisposition,
    DependencyOutcome,
    _stable_regular_bytes,
)
from warehouse_vpc.modeling.intake import (
    AdmissionErrorCode,
    ModelingWorkspace,
    ModelInputAdmissionError,
    open_modeling_workspace,
)
from warehouse_vpc.modeling.source_adapters import (
    CONSTRUCTION_PPE_CLASS_NAMES,
    MAX_SOURCE_ANNOTATION_BYTES,
    SourceAdapterError,
    _coco_annotations,
    _coco_categories,
    _coco_images,
    _coco_source_annotation,
    _parse_dataset_json,
    _parse_yolo_labels,
    read_bounded_source_bytes,
    source_sample_identity,
)

SEMANTIC_AUDIT_PLAN_SCHEMA_VERSION = 1
AUDIT_BATCH_SIZE = 50
MAX_AUDIT_IMAGES = 1_500
MAX_AUDIT_PAIR_REVIEWS = 750
INDEPENDENT_REVIEW_PERCENT = 10
MIN_SOURCE_LABEL_COMPONENTS = 12
MIN_SOURCE_LABEL_SIZE_COMPONENTS = 3
MIN_SOURCE_COUNT_BAND_COMPONENTS = 10
MIN_DEPENDENCY_RISK_COMPONENTS = 10
MIN_SOURCE_PARTITION_COMPONENTS = 10
LOCO_UNREFERENCED_PER_GROUP = 10
EXACT_DUPLICATE_CONTROL_PAIRS = 10
MAX_PROTECTED_LINE_BYTES = 16 * 1024
MAX_PLAN_BYTES = 8 * 1024 * 1024
MAX_REPORT_BYTES = 256 * 1024
MAX_RUNNER_FILE_BYTES = 2 * 1024 * 1024
PLAN_WALL_TIME_SECONDS = 30 * 60

P4_010B_REPORT_SHA256 = "16df78c8cadf9bd5502375c632f342ae50fc8e39f278b161969cb819a262a107"
P4_010B_REPORT_BYTE_SIZE = 8_989
P4_010B_DETAIL_SHA256 = "ad802e610f0d91ef8cdb530ad8e7077771862cc45d7dc256d4017a78d9186620"
P4_010B_DETAIL_BYTE_SIZE = 21_156_011
P4_011A_REPORT_SHA256 = "cdf6d315a4760091e5aade9f7f8072f78e7b2dd91406238af81c320e7a7dca30"
P4_011A_REPORT_BYTE_SIZE = 3_268
P4_011A_DETAIL_SHA256 = "8e36c734fc7dcb17900bf7e29c76b6dc33446b398e8fd54c7264f2e2de9dd7b9"
P4_011A_DETAIL_BYTE_SIZE = 178_432_857
EXPECTED_MEDIA = 28_401
EXPECTED_CANDIDATE_PAIRS = 396_249
EXPECTED_CANDIDATE_CLUSTERS = 288
EXPECTED_DEPENDENCY_COMPONENTS = 6_278
EXPECTED_EXACT_DUPLICATE_GROUPS = 285
EXPECTED_CONSTRUCTION_ORPHAN_RECORDS = 10
EXPECTED_CONSTRUCTION_ORPHAN_ANNOTATIONS = 93
EXPECTED_CONSTRUCTION_EDGE_ANNOTATIONS = 113

_NETWORK_SANDBOX_MARKER = "WAREHOUSE_VPC_P4_012A_PLAN_NETWORK_SANDBOX"
_NETWORK_SANDBOX_PROFILE = "(version 1)(allow default)(deny network*)"
_CURRENT_SOURCES = frozenset({"addverb-warehouse", "construction-ppe", "loco"})
_RESIDUAL_LIMITS = (
    "no-corpus-wide-label-correctness-claim",
    "no-camera-or-temporal-identity-from-similarity",
    "no-negative-qualification-from-unreferenced-media",
    "no-training-or-model-performance-claim",
    "unresolved-strata-become-insufficient-evidence",
)

type SafeToken = Annotated[
    str,
    StringConstraints(
        strict=True,
        min_length=1,
        max_length=128,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9]*(?:[._:-][A-Za-z0-9]+)*$",
    ),
]
type NonNegativeCount = Annotated[int, Strict(), Field(ge=0, le=(2**53) - 1)]
type PositiveCount = Annotated[int, Strict(), Field(ge=1, le=(2**53) - 1)]


class SemanticAuditPlanOutcome(StrEnum):
    COMPLETE = "COMPLETE"
    FAILED = "FAILED"


class SemanticAuditPlanFailureCode(StrEnum):
    INPUT_VERIFICATION_FAILED = "input-verification-failed"
    UPSTREAM_BINDING_FAILED = "upstream-binding-failed"
    ANNOTATION_REINSPECTION_FAILED = "annotation-reinspection-failed"
    SELECTION_FAILED = "selection-failed"
    BOUND_EXCEEDED = "bound-exceeded"
    RUNNER_INTEGRITY_FAILED = "runner-integrity-failed"
    SANDBOX_EXECUTION_FAILED = "sandbox-execution-failed"
    REPORT_PERSISTENCE_FAILED = "report-persistence-failed"


class ObjectAreaBand(StrEnum):
    TINY = "tiny-le-0.1pct"
    SMALL = "small-0.1-to-1pct"
    MEDIUM = "medium-1-to-10pct"
    LARGE = "large-gt-10pct"


class AuditSelectionError(RuntimeError):
    """The immutable plan cannot produce a complete bounded selection."""


class AuditRunnerIntegrityError(RuntimeError):
    """The plan runner identity is unavailable or changed during execution."""


class SelectedSourceCount(ContractModel):
    source_id: SafeToken
    selected_images: NonNegativeCount


class ConstructionPpePlanCoverage(ContractModel):
    literal_classes: tuple[SafeToken, ...]
    selected_images: PositiveCount
    media_anomaly_types: tuple[SafeToken, ...]
    nonvisual_anomaly_records: PositiveCount
    nonvisual_anomaly_annotations: PositiveCount

    @model_validator(mode="after")
    def _validate_current_coverage(self) -> ConstructionPpePlanCoverage:
        if (
            self.literal_classes != CONSTRUCTION_PPE_CLASS_NAMES
            or self.media_anomaly_types != ("frame-edge-quantized-annotation",)
            or self.nonvisual_anomaly_records != EXPECTED_CONSTRUCTION_ORPHAN_RECORDS
            or self.nonvisual_anomaly_annotations != EXPECTED_CONSTRUCTION_ORPHAN_ANNOTATIONS
        ):
            raise ValueError("Construction-PPE plan coverage is incomplete")
        return self


class SemanticAuditPlanReportV1(ContractModel):
    schema_version: Literal[1] = 1
    command_id: Literal["phase4-semantic-audit-plan"] = "phase4-semantic-audit-plan"
    authorization_reference: Literal["p4-012a"] = "p4-012a"
    outcome: SemanticAuditPlanOutcome
    failure_code: SemanticAuditPlanFailureCode | None = None
    runner_bundle_sha256: Sha256Digest | None = None
    policy_sha256: Sha256Digest | None = None
    rubric_sha256: Sha256Digest | None = None
    characterization_report_sha256: Sha256Digest | None = None
    characterization_detail_sha256: Sha256Digest | None = None
    dependency_report_sha256: Sha256Digest | None = None
    dependency_detail_sha256: Sha256Digest | None = None
    protected_plan_sha256: Sha256Digest | None = None
    protected_plan_byte_size: NonNegativeCount | None = None
    eligible_images: NonNegativeCount | None = None
    selected_unique_images: NonNegativeCount | None = None
    batch_size: PositiveCount | None = None
    batch_count: NonNegativeCount | None = None
    full_batches: NonNegativeCount | None = None
    final_batch_images: NonNegativeCount | None = None
    maximum_unique_images: PositiveCount | None = None
    maximum_pair_reviews: PositiveCount | None = None
    candidate_clusters_covered: NonNegativeCount | None = None
    candidate_pair_reviews: NonNegativeCount | None = None
    exact_duplicate_control_pairs: NonNegativeCount | None = None
    independent_blind_rereview_minimum: NonNegativeCount | None = None
    selected_sources: tuple[SelectedSourceCount, ...] = Field(default=(), max_length=8)
    construction_ppe: ConstructionPpePlanCoverage | None = None
    residual_limits: tuple[SafeToken, ...] = Field(default=(), max_length=16)

    @field_validator("selected_sources")
    @classmethod
    def _sort_sources(
        cls, values: tuple[SelectedSourceCount, ...]
    ) -> tuple[SelectedSourceCount, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.source_id))
        if len({item.source_id for item in ordered}) != len(ordered):
            raise ValueError("semantic audit source counts must be unique")
        return ordered

    @model_validator(mode="after")
    def _validate_outcome(self) -> SemanticAuditPlanReportV1:
        bindings = (
            self.runner_bundle_sha256,
            self.policy_sha256,
            self.rubric_sha256,
            self.characterization_report_sha256,
            self.characterization_detail_sha256,
            self.dependency_report_sha256,
            self.dependency_detail_sha256,
            self.protected_plan_sha256,
            self.protected_plan_byte_size,
            self.eligible_images,
            self.selected_unique_images,
            self.batch_size,
            self.batch_count,
            self.full_batches,
            self.final_batch_images,
            self.maximum_unique_images,
            self.maximum_pair_reviews,
            self.candidate_clusters_covered,
            self.candidate_pair_reviews,
            self.exact_duplicate_control_pairs,
            self.independent_blind_rereview_minimum,
            self.construction_ppe,
        )
        if self.outcome is SemanticAuditPlanOutcome.COMPLETE:
            if self.failure_code is not None or any(value is None for value in bindings):
                raise ValueError("complete semantic audit plan requires every binding")
            if (
                self.policy_sha256 != semantic_audit_policy_sha256()
                or self.rubric_sha256 != semantic_audit_rubric_sha256()
                or self.characterization_report_sha256 != P4_010B_REPORT_SHA256
                or self.characterization_detail_sha256 != P4_010B_DETAIL_SHA256
                or self.dependency_report_sha256 != P4_011A_REPORT_SHA256
                or self.dependency_detail_sha256 != P4_011A_DETAIL_SHA256
                or self.eligible_images != EXPECTED_MEDIA
                or self.batch_size != AUDIT_BATCH_SIZE
                or self.maximum_unique_images != MAX_AUDIT_IMAGES
                or self.maximum_pair_reviews != MAX_AUDIT_PAIR_REVIEWS
                or self.candidate_clusters_covered != EXPECTED_CANDIDATE_CLUSTERS
                or self.exact_duplicate_control_pairs != EXACT_DUPLICATE_CONTROL_PAIRS
                or {item.source_id for item in self.selected_sources} != _CURRENT_SOURCES
                or sum(item.selected_images for item in self.selected_sources)
                != self.selected_unique_images
                or self.selected_unique_images is None
                or self.selected_unique_images < 1
                or self.selected_unique_images > MAX_AUDIT_IMAGES
                or self.candidate_pair_reviews is None
                or self.candidate_pair_reviews < EXPECTED_CANDIDATE_CLUSTERS
                or self.candidate_pair_reviews > MAX_AUDIT_PAIR_REVIEWS
                or self.independent_blind_rereview_minimum
                != math.ceil(self.selected_unique_images * INDEPENDENT_REVIEW_PERCENT / 100)
                or self.residual_limits != _RESIDUAL_LIMITS
            ):
                raise ValueError("semantic audit plan evidence is inconsistent")
            assert self.batch_count is not None
            assert self.full_batches is not None
            assert self.final_batch_images is not None
            expected_batch_count = math.ceil(self.selected_unique_images / AUDIT_BATCH_SIZE)
            expected_final = self.selected_unique_images - (
                (expected_batch_count - 1) * AUDIT_BATCH_SIZE
            )
            expected_full = expected_batch_count - (expected_final < AUDIT_BATCH_SIZE)
            if (
                self.batch_count != expected_batch_count
                or self.full_batches != expected_full
                or self.final_batch_images != expected_final
            ):
                raise ValueError("semantic audit batch summary is inconsistent")
        elif (
            self.failure_code is None
            or any(value is not None for value in bindings)
            or (self.selected_sources or self.residual_limits)
        ):
            raise ValueError("failed semantic audit plan exposes only one safe failure code")
        return self

    def canonical_bytes(self) -> bytes:
        return canonical_bytes(
            cast(JsonValue, self.model_dump(mode="json")), max_bytes=MAX_REPORT_BYTES
        )

    @property
    def content_digest(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()

    @classmethod
    def from_json(cls, raw: bytes | str) -> SemanticAuditPlanReportV1:
        value = parse_json_strict(raw, max_bytes=MAX_REPORT_BYTES)
        if not isinstance(value, dict) or type(value.get("schema_version")) is not int:
            raise ValueError("semantic audit plan report version is invalid")
        return cls.model_validate(value)


@dataclass(frozen=True, slots=True)
class SemanticAuditPlanArtifacts:
    report: SemanticAuditPlanReportV1
    protected_plan: bytes


@dataclass(frozen=True, slots=True)
class SemanticAuditPlanPersistence:
    report_path: Path
    protected_plan_path: Path


@dataclass(slots=True)
class _Sample:
    source_id: str
    source_sample_id: str
    media_sha256: str
    partition: str
    width: int
    height: int
    annotation_count: int
    labels: dict[str, int]
    groups: tuple[tuple[str, str], ...]
    annotation_state: str
    adapter_accepted: bool
    issues: tuple[str, ...]
    flags: dict[str, int]
    unsupported: dict[str, int]
    global_id: str = ""
    component_id: str = ""
    object_size_cells: set[tuple[str, ObjectAreaBand]] = field(default_factory=set)
    anomaly_codes: set[str] = field(default_factory=set)


@dataclass(frozen=True, slots=True)
class _NonvisualAnomaly:
    source_id: str
    source_sample_id: str
    partition: str
    annotation_count: int
    labels: tuple[tuple[str, int], ...]
    annotation_sha256: str
    reason: str


@dataclass(frozen=True, slots=True)
class _Candidate:
    left: str
    right: str
    hamming: int
    thumbnail_l1: int

    @property
    def key(self) -> tuple[str, str]:
        return (self.left, self.right) if self.left < self.right else (self.right, self.left)


@dataclass(frozen=True, slots=True)
class _PairReview:
    pair_id: str
    kind: str
    left: str
    right: str
    cluster_id: str | None
    focus: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class _Requirement:
    stratum_id: str
    quota: int
    eligible: frozenset[str]
    diversity: Literal["component", "sample"] = "component"


@dataclass(frozen=True, slots=True)
class _Plan:
    selected: frozenset[str]
    reasons: Mapping[str, frozenset[str]]
    pair_reviews: tuple[_PairReview, ...]
    batch_by_sample: Mapping[str, int]
    ordinal_by_sample: Mapping[str, int]
    candidate_cluster_count: int
    nonvisual_anomalies: tuple[_NonvisualAnomaly, ...]


class _UnionFind:
    def __init__(self, values: Iterable[str] = ()) -> None:
        self.parent = {value: value for value in values}

    def find(self, value: str) -> str:
        self.parent.setdefault(value, value)
        root = value
        while self.parent[root] != root:
            root = self.parent[root]
        while self.parent[value] != value:
            parent = self.parent[value]
            self.parent[value] = root
            value = parent
        return root

    def union(self, left: str, right: str) -> None:
        first = self.find(left)
        second = self.find(right)
        if first != second:
            low, high = sorted((first, second))
            self.parent[high] = low


def semantic_audit_policy() -> JsonValue:
    """Return the predeclared P4-012A selection and expansion policy."""

    return {
        "schema-version": SEMANTIC_AUDIT_PLAN_SCHEMA_VERSION,
        "batch": {"unique-images": AUDIT_BATCH_SIZE, "pause-after-each": True},
        "bounds": {
            "initial-and-expanded-unique-images": MAX_AUDIT_IMAGES,
            "pair-reviews": MAX_AUDIT_PAIR_REVIEWS,
        },
        "object-area-bands-ppm": {
            ObjectAreaBand.TINY.value: [0, 1_000],
            ObjectAreaBand.SMALL.value: [1_001, 10_000],
            ObjectAreaBand.MEDIUM.value: [10_001, 100_000],
            ObjectAreaBand.LARGE.value: [100_001, 1_000_000],
        },
        "minimum-component-diverse-coverage": {
            "source-literal-label": MIN_SOURCE_LABEL_COMPONENTS,
            "source-literal-label-object-area": MIN_SOURCE_LABEL_SIZE_COMPONENTS,
            "source-object-count-band": MIN_SOURCE_COUNT_BAND_COMPONENTS,
            "source-dependency-risk-band": MIN_DEPENDENCY_RISK_COMPONENTS,
            "source-publisher-partition": MIN_SOURCE_PARTITION_COMPONENTS,
        },
        "anomalies": {
            "all-media-components": [
                "frame-edge-quantized-annotation",
                "loco-isbbox-false",
            ],
            "all-nonvisual-records": ["unreferenced-label-no-media"],
            "loco-unreferenced-per-publisher-top-level": LOCO_UNREFERENCED_PER_GROUP,
        },
        "similarity-cluster-pairs": {
            "2-to-5-components": 1,
            "6-to-20-components": 2,
            "21-to-100-components": 3,
            "over-100-components": 5,
            "selection": [
                "cross-partition-first",
                "uncovered-components",
                "uncovered-score-bands",
                "unseen-samples",
                "lowest-distance",
                "digest-tie-break",
            ],
        },
        "candidate-score-bands": {
            "hamming": ["0", "1-5", "6-10"],
            "thumbnail-l1-sum": ["0-2048", "2049-4096", "4097-6144"],
            "partition": ["same", "cross"],
        },
        "exact-duplicate-control-pairs": EXACT_DUPLICATE_CONTROL_PAIRS,
        "expansion": {
            "matching-material-defects": {"trigger": 2, "add-images": 20},
            "material-mapping-disagreement": {"trigger": 1, "add-images": 20},
            "indeterminate-candidate-cluster": {
                "add-uncovered-edges": 3,
                "maximum-reviewed-edges": 10,
            },
            "new-anomaly-subtype": {"add-images": 20, "complete-if-fewer": True},
            "missing-evidence-family": "record-gap-without-unrelated-expansion",
            "ceiling-result": "INSUFFICIENT_EVIDENCE",
        },
        "independent-review": {
            "routine-blind-percent": INDEPENDENT_REVIEW_PERCENT,
            "routine-assignment": (
                "after-primary-outcomes-by-policy-rank-within-source-label-size-outcome"
            ),
            "critical-decisions-percent": 100,
            "disagreement": "third-blind-review-or-conservative-uncertain-gap",
        },
        "selection-rank": "sha256-policy-digest-stratum-id-global-sample-id",
    }


def semantic_audit_policy_sha256() -> str:
    return canonical_sha256(semantic_audit_policy(), max_bytes=64 * 1024)


def semantic_audit_rubric() -> JsonValue:
    """Return closed review choices without containing any reviewed decision."""

    return {
        "schema-version": 1,
        "single-image": {
            "label-meaning": ["PASS", "WRONG", "AMBIGUOUS", "NOT_ASSESSABLE"],
            "annotation": [
                "CONSISTENT",
                "LOOSE",
                "CUT_OFF",
                "SHIFTED",
                "WRONG_INSTANCE",
                "DUPLICATE",
                "WRONG_CLASS",
                "APPARENT_OMISSION",
                "AMBIGUOUS",
                "NOT_ASSESSABLE",
            ],
            "domain": [
                "WAREHOUSE_LOGISTICS",
                "ADJACENT_INDUSTRIAL",
                "CONSTRUCTION_NON_WAREHOUSE",
                "UNRELATED",
                "SYNTHETIC",
                "AMBIGUOUS",
            ],
            "visibility": [
                "FULL",
                "PARTIAL_OCCLUSION",
                "HEAVY_OCCLUSION",
                "TRUNCATED",
                "NOT_OBSERVABLE",
            ],
            "negative-fitness": ["POTENTIAL", "UNSUITABLE", "UNKNOWN", "NOT_APPLICABLE"],
            "ppe-person-association": ["OBSERVABLE", "AMBIGUOUS", "ABSENT", "NOT_APPLICABLE"],
            "outcome": ["PASS", "UNCERTAIN", "QUARANTINE", "GAP"],
        },
        "pair": {
            "relationship": [
                "SAME_CONTENT",
                "PROBABLE_DERIVATIVE",
                "RELATED_SCENE",
                "VISUALLY_SIMILAR_APPARENTLY_INDEPENDENT",
                "DISTINCT",
                "INDETERMINATE",
            ],
            "prohibited-inference": ["camera", "capture-time", "facility", "sequence"],
        },
        "evidence-families": [
            "canonical-label-mapping",
            "annotation-disagreement",
            "warehouse-domain-relevance",
            "occlusion-visibility",
            "negative-fitness",
            "ppe-person-association",
            "temporal-tracking",
            "hard-negatives",
            "class-bounded-egress-obstruction",
            "independent-fixed-camera-final",
        ],
    }


def semantic_audit_rubric_sha256() -> str:
    return canonical_sha256(semantic_audit_rubric(), max_bytes=64 * 1024)


def _validate_sha256(value: object, *, label: str) -> str:
    if not isinstance(value, str) or len(value) != 64:
        raise ValueError(f"{label} is invalid")
    try:
        bytes.fromhex(value)
    except ValueError as error:
        raise ValueError(f"{label} is invalid") from error
    return value


def _safe_str(value: JsonValue | None, *, label: str, maximum: int = 256) -> str:
    if not isinstance(value, str) or not value or len(value) > maximum:
        raise ValueError(f"{label} is invalid")
    return value


def _content_addressed_id(value: JsonValue | None, *, prefix: str, label: str) -> str:
    result = _safe_str(value, label=label, maximum=len(prefix) + 64)
    if not result.startswith(prefix):
        raise ValueError(f"{label} is invalid")
    _validate_sha256(result.removeprefix(prefix), label=label)
    return result


def _safe_int(value: JsonValue | None, *, label: str, maximum: int = (2**53) - 1) -> int:
    if type(value) is not int or value < 0 or value > maximum:
        raise ValueError(f"{label} is invalid")
    return value


def _string_tuple(value: JsonValue | None, *, label: str) -> tuple[str, ...]:
    if not isinstance(value, list) or len(value) > 1_024:
        raise ValueError(f"{label} is invalid")
    result = tuple(_safe_str(item, label=label) for item in value)
    if len(result) != len(set(result)):
        raise ValueError(f"{label} contains duplicates")
    return tuple(sorted(result))


def _named_count_map(value: JsonValue | None, *, label: str) -> dict[str, int]:
    if not isinstance(value, list) or len(value) > 1_024:
        raise ValueError(f"{label} is invalid")
    result: dict[str, int] = {}
    for item in value:
        if not isinstance(item, dict) or set(item) != {"count", "name"}:
            raise ValueError(f"{label} entry is invalid")
        name = _safe_str(item.get("name"), label=f"{label} name")
        count = _safe_int(item.get("count"), label=f"{label} count")
        if name in result:
            raise ValueError(f"{label} entry is duplicated")
        result[name] = count
    return result


def _groups(value: JsonValue | None) -> tuple[tuple[str, str], ...]:
    if not isinstance(value, list) or len(value) > 16:
        raise ValueError("semantic audit groups are invalid")
    result: list[tuple[str, str]] = []
    for item in value:
        if not isinstance(item, dict) or set(item) != {"key_sha256", "method"}:
            raise ValueError("semantic audit group entry is invalid")
        method = _safe_str(item.get("method"), label="group method")
        digest = _validate_sha256(item.get("key_sha256"), label="group digest")
        result.append((method, digest))
    ordered = tuple(sorted(result))
    if len(ordered) != len(set(ordered)):
        raise ValueError("semantic audit groups are duplicated")
    return ordered


def _stable_file_sha256(path: Path, *, expected_size: int, label: str) -> str:
    if path.is_symlink():
        raise ValueError(f"{label} cannot be a symbolic link")
    try:
        with path.open("rb") as handle:
            before = os.fstat(handle.fileno())
            if not stat.S_ISREG(before.st_mode) or before.st_size != expected_size:
                raise ValueError(f"{label} size is invalid")
            digest = hashlib.sha256()
            while chunk := handle.read(1024 * 1024):
                digest.update(chunk)
            after = os.fstat(handle.fileno())
        current = path.stat(follow_symlinks=False)
    except ValueError:
        raise
    except OSError as error:
        raise ValueError(f"{label} is unavailable") from error
    signatures = {
        (
            value.st_dev,
            value.st_ino,
            value.st_mode,
            value.st_size,
            value.st_mtime_ns,
            value.st_ctime_ns,
        )
        for value in (before, after, current)
    }
    if len(signatures) != 1:
        raise ValueError(f"{label} changed while it was read")
    return digest.hexdigest()


def _jsonl_records(
    path: Path, *, expected_size: int, expected_sha256: str, label: str
) -> Iterable[dict[str, JsonValue]]:
    if path.is_symlink():
        raise ValueError(f"{label} cannot be a symbolic link")
    try:
        with path.open("rb") as handle:
            before = os.fstat(handle.fileno())
            if not stat.S_ISREG(before.st_mode) or before.st_size != expected_size:
                raise ValueError(f"{label} size is invalid")
            digest = hashlib.sha256()
            observed_size = 0
            for raw_line in handle:
                observed_size += len(raw_line)
                digest.update(raw_line)
                if len(raw_line) > MAX_PROTECTED_LINE_BYTES or not raw_line.endswith(b"\n"):
                    raise ValueError(f"{label} contains an invalid line")
                value = parse_json_strict(raw_line, max_bytes=MAX_PROTECTED_LINE_BYTES)
                if not isinstance(value, dict):
                    raise TypeError(f"{label} record is not an object")
                yield value
            after = os.fstat(handle.fileno())
        current = path.stat(follow_symlinks=False)
    except (TypeError, ValueError):
        raise
    except OSError as error:
        raise ValueError(f"{label} is unavailable") from error
    signatures = {
        (
            value.st_dev,
            value.st_ino,
            value.st_mode,
            value.st_size,
            value.st_mtime_ns,
            value.st_ctime_ns,
        )
        for value in (before, after, current)
    }
    if (
        len(signatures) != 1
        or observed_size != expected_size
        or not hmac.compare_digest(digest.hexdigest(), expected_sha256)
    ):
        raise ValueError(f"{label} identity changed")


def _load_report(
    path: Path,
    *,
    expected_size: int,
    expected_sha256: str,
    label: str,
) -> bytes:
    raw = _stable_regular_bytes(path, maximum_bytes=expected_size, label=label)
    if len(raw) != expected_size or not hmac.compare_digest(
        hashlib.sha256(raw).hexdigest(), expected_sha256
    ):
        raise ValueError(f"{label} identity is invalid")
    return raw


def _characterization_sample(value: dict[str, JsonValue]) -> _Sample:
    state = _safe_str(value.get("annotation_state"), label="annotation state")
    if state == "REFERENCED":
        expected = {
            "adapter_accepted",
            "annotation_sha256",
            "annotation_state",
            "declared_annotation_count",
            "flags",
            "groups",
            "height",
            "issues",
            "labels",
            "media_byte_size",
            "media_sha256",
            "partition",
            "sample_id",
            "source_id",
            "unsupported_fields",
            "valid_box_count",
            "width",
        }
        if set(value) != expected or type(value.get("adapter_accepted")) is not bool:
            raise ValueError("P4-010B referenced sample schema is invalid")
        adapter_accepted = cast(bool, value["adapter_accepted"])
        annotation_count = _safe_int(
            value.get("declared_annotation_count"), label="annotation count", maximum=1_024
        )
        labels = _named_count_map(value.get("labels"), label="labels")
        if sum(labels.values()) != annotation_count:
            raise ValueError("P4-010B label counts are inconsistent")
        issues = _string_tuple(value.get("issues"), label="issues")
        flags = _named_count_map(value.get("flags"), label="flags")
        unsupported = _named_count_map(value.get("unsupported_fields"), label="unsupported fields")
    elif state == "UNREFERENCED":
        expected = {
            "annotation_state",
            "groups",
            "height",
            "media_byte_size",
            "media_sha256",
            "sample_id",
            "source_id",
            "width",
        }
        if set(value) != expected:
            raise ValueError("P4-010B unreferenced sample schema is invalid")
        adapter_accepted = False
        annotation_count = 0
        labels = {}
        issues = ()
        flags = {}
        unsupported = {}
    else:
        raise ValueError("P4-010B media annotation state is invalid")
    source_id = _safe_str(value.get("source_id"), label="source id")
    source_sample_id = _content_addressed_id(
        value.get("sample_id"), prefix="sample-", label="source sample id"
    )
    if source_id not in _CURRENT_SOURCES:
        raise ValueError("P4-010B sample identity is invalid")
    sample = _Sample(
        source_id=source_id,
        source_sample_id=source_sample_id,
        media_sha256=_validate_sha256(value.get("media_sha256"), label="media digest"),
        partition=(
            _safe_str(value.get("partition"), label="partition")
            if state == "REFERENCED"
            else "unreferenced"
        ),
        width=_safe_int(value.get("width"), label="width", maximum=32_768),
        height=_safe_int(value.get("height"), label="height", maximum=32_768),
        annotation_count=annotation_count,
        labels=labels,
        groups=_groups(value.get("groups")),
        annotation_state=state,
        adapter_accepted=adapter_accepted,
        issues=issues,
        flags=flags,
        unsupported=unsupported,
    )
    if sample.width < 1 or sample.height < 1:
        raise ValueError("P4-010B media dimensions are invalid")
    if source_id == "loco" and unsupported.get("isbbox", 0):
        sample.anomaly_codes.add("loco-isbbox-false")
    return sample


def _nonvisual_anomaly(value: dict[str, JsonValue]) -> _NonvisualAnomaly:
    expected = {
        "annotation_sha256",
        "annotation_state",
        "declared_annotation_count",
        "issues",
        "labels",
        "partition",
        "sample_id",
        "source_id",
    }
    if set(value) != expected or value.get("annotation_state") != "UNREFERENCED_LABEL_NO_MEDIA":
        raise ValueError("P4-010B label-only sample schema is invalid")
    labels = _named_count_map(value.get("labels"), label="label-only labels")
    annotation_count = _safe_int(
        value.get("declared_annotation_count"), label="label-only annotation count", maximum=1_024
    )
    issues = _string_tuple(value.get("issues"), label="label-only issues")
    if (
        value.get("source_id") != "construction-ppe"
        or value.get("partition") != "train"
        or issues != ("unreferenced-label-no-media",)
        or sum(labels.values()) != annotation_count
    ):
        raise ValueError("P4-010B label-only sample is inconsistent")
    return _NonvisualAnomaly(
        source_id="construction-ppe",
        source_sample_id=_content_addressed_id(
            value.get("sample_id"), prefix="sample-", label="label-only sample id"
        ),
        partition="train",
        annotation_count=annotation_count,
        labels=tuple(sorted(labels.items())),
        annotation_sha256=_validate_sha256(
            value.get("annotation_sha256"), label="label-only annotation digest"
        ),
        reason="unreferenced-label-no-media",
    )


def _load_upstream(
    workspace: ModelingWorkspace,
) -> tuple[dict[str, _Sample], tuple[_Candidate, ...], tuple[_NonvisualAnomaly, ...]]:
    characterization_root = workspace.runs / "p4-010-characterization"
    dependency_root = workspace.runs / "p4-011-dependencies"
    characterization_raw = _load_report(
        characterization_root / f"report-{P4_010B_REPORT_SHA256}.json",
        expected_size=P4_010B_REPORT_BYTE_SIZE,
        expected_sha256=P4_010B_REPORT_SHA256,
        label="P4-010B report",
    )
    characterization = DataCharacterizationReportV1.from_json(characterization_raw)
    if (
        characterization.outcome is not CharacterizationOutcome.COMPLETE
        or characterization.authorization_reference != "p4-010b"
        or characterization.content_digest != P4_010B_REPORT_SHA256
        or characterization.protected_detail_sha256 != P4_010B_DETAIL_SHA256
        or characterization.protected_detail_byte_size != P4_010B_DETAIL_BYTE_SIZE
    ):
        raise ValueError("P4-010B report is incomplete")

    samples_by_source: dict[tuple[str, str], _Sample] = {}
    nonvisual: list[_NonvisualAnomaly] = []
    for value in _jsonl_records(
        characterization_root / f"detail-{P4_010B_DETAIL_SHA256}.jsonl",
        expected_size=P4_010B_DETAIL_BYTE_SIZE,
        expected_sha256=P4_010B_DETAIL_SHA256,
        label="P4-010B detail",
    ):
        if value.get("annotation_state") == "UNREFERENCED_LABEL_NO_MEDIA":
            anomaly = _nonvisual_anomaly(value)
            key = (anomaly.source_id, anomaly.source_sample_id)
            if key in samples_by_source or any(
                (item.source_id, item.source_sample_id) == key for item in nonvisual
            ):
                raise ValueError("P4-010B sample identity is duplicated")
            nonvisual.append(anomaly)
            continue
        sample = _characterization_sample(value)
        key = (sample.source_id, sample.source_sample_id)
        if key in samples_by_source:
            raise ValueError("P4-010B sample identity is duplicated")
        samples_by_source[key] = sample
    expected_media = sum(item.total_media_files for item in characterization.sources)
    expected_nonvisual = sum(
        item.unreferenced_annotation_records for item in characterization.sources
    )
    if (
        expected_media != EXPECTED_MEDIA
        or len(samples_by_source) != expected_media
        or expected_nonvisual != EXPECTED_CONSTRUCTION_ORPHAN_RECORDS
        or len(nonvisual) != expected_nonvisual
        or sum(item.annotation_count for item in nonvisual)
        != EXPECTED_CONSTRUCTION_ORPHAN_ANNOTATIONS
    ):
        raise ValueError("P4-010B sample counts are inconsistent")

    dependency_raw = _load_report(
        dependency_root / f"report-{P4_011A_REPORT_SHA256}.json",
        expected_size=P4_011A_REPORT_BYTE_SIZE,
        expected_sha256=P4_011A_REPORT_SHA256,
        label="P4-011A report",
    )
    dependency = DataDependencyReportV1.from_json(dependency_raw)
    if (
        dependency.outcome is not DependencyOutcome.COMPLETE
        or dependency.authorization_reference != "p4-011a"
        or dependency.content_digest != P4_011A_REPORT_SHA256
        or dependency.characterization_report_sha256 != P4_010B_REPORT_SHA256
        or dependency.characterization_detail_sha256 != P4_010B_DETAIL_SHA256
        or dependency.protected_detail_sha256 != P4_011A_DETAIL_SHA256
        or dependency.protected_detail_byte_size != P4_011A_DETAIL_BYTE_SIZE
        or dependency.total_media_scanned != EXPECTED_MEDIA
        or dependency.connected_components is None
        or dependency.connected_components.components != EXPECTED_DEPENDENCY_COMPONENTS
        or dependency.similarity is None
        or dependency.similarity.candidate_pairs != EXPECTED_CANDIDATE_PAIRS
        or dependency.similarity.candidate_clusters != EXPECTED_CANDIDATE_CLUSTERS
        or dependency.exact_media_evidence is None
        or dependency.exact_media_evidence.repeated_groups != EXPECTED_EXACT_DUPLICATE_GROUPS
    ):
        raise ValueError("P4-011A report is incomplete")

    samples: dict[str, _Sample] = {}
    memberships: dict[str, str] = {}
    candidates: list[_Candidate] = []
    header_seen = False
    footer_seen = False
    dependency_records = 0
    detail_phase = 0
    previous_candidate_record: tuple[str, str] | None = None
    candidate_keys: set[tuple[str, str]] = set()
    for index, value in enumerate(
        _jsonl_records(
            dependency_root / f"detail-{P4_011A_DETAIL_SHA256}.jsonl",
            expected_size=P4_011A_DETAIL_BYTE_SIZE,
            expected_sha256=P4_011A_DETAIL_SHA256,
            label="P4-011A detail",
        )
    ):
        record_type = _safe_str(value.get("record_type"), label="P4-011A record type")
        if footer_seen:
            raise ValueError("P4-011A footer position is invalid")
        if record_type == "header":
            if (
                index != 0
                or header_seen
                or set(value)
                != {
                    "characterization_detail_sha256",
                    "characterization_report_sha256",
                    "policy_sha256",
                    "record_type",
                    "runner_bundle_sha256",
                    "schema_version",
                }
            ):
                raise ValueError("P4-011A header is invalid")
            if (
                value.get("characterization_report_sha256") != P4_010B_REPORT_SHA256
                or value.get("characterization_detail_sha256") != P4_010B_DETAIL_SHA256
                or value.get("policy_sha256") != dependency.policy_sha256
                or value.get("runner_bundle_sha256") != dependency.runner_bundle_sha256
                or value.get("schema_version") != 1
            ):
                raise ValueError("P4-011A header binding is invalid")
            header_seen = True
            detail_phase = 1
        elif record_type == "sample":
            if detail_phase != 1 or set(value) != {
                "annotation_state",
                "decoded_pixel_sha256",
                "global_sample_id",
                "groups",
                "media_sha256",
                "orientation_variants",
                "partition",
                "record_type",
                "source_id",
                "source_sample_id",
            }:
                raise ValueError("P4-011A sample schema is invalid")
            key = (
                _safe_str(value.get("source_id"), label="dependency source"),
                _safe_str(value.get("source_sample_id"), label="dependency source sample"),
            )
            joined_sample = samples_by_source.get(key)
            global_id = _content_addressed_id(
                value.get("global_sample_id"), prefix="sample-", label="global sample"
            )
            if (
                joined_sample is None
                or global_id in samples
                or value.get("media_sha256") != joined_sample.media_sha256
                or value.get("annotation_state") != joined_sample.annotation_state
                or value.get("partition") != joined_sample.partition
                or _groups(value.get("groups")) != joined_sample.groups
            ):
                raise ValueError("P4-010B/P4-011A sample join is invalid")
            joined_sample.global_id = global_id
            samples[global_id] = joined_sample
            dependency_records += 1
        elif record_type == "similarity-candidate":
            endpoints = value.get("sample_ids")
            if (
                detail_phase not in {1, 2}
                or set(value)
                != {
                    "confidence",
                    "disposition",
                    "fingerprint_hamming",
                    "record_type",
                    "sample_ids",
                    "thumbnail_l1",
                }
                or not isinstance(endpoints, list)
                or len(endpoints) != 2
                or endpoints[0] == endpoints[1]
                or value.get("confidence") != "AMBIGUOUS"
                or value.get("disposition") != DependencyDisposition.P4_012_REVIEW.value
            ):
                raise ValueError("P4-011A candidate is invalid")
            detail_phase = 2
            left = _content_addressed_id(endpoints[0], prefix="sample-", label="candidate endpoint")
            right = _content_addressed_id(
                endpoints[1], prefix="sample-", label="candidate endpoint"
            )
            candidate_record = (left, right)
            candidate_key = (min(left, right), max(left, right))
            if (
                previous_candidate_record is not None
                and candidate_record <= previous_candidate_record
            ):
                raise ValueError("P4-011A candidate records are out of order")
            if candidate_key in candidate_keys:
                raise ValueError("P4-011A candidates are duplicated")
            previous_candidate_record = candidate_record
            candidate_keys.add(candidate_key)
            candidates.append(
                _Candidate(
                    left=candidate_key[0],
                    right=candidate_key[1],
                    hamming=_safe_int(
                        value.get("fingerprint_hamming"), label="candidate hamming", maximum=10
                    ),
                    thumbnail_l1=_safe_int(
                        value.get("thumbnail_l1"), label="candidate thumbnail", maximum=6_144
                    ),
                )
            )
        elif record_type == "dependency-component-membership":
            if detail_phase not in {2, 3} or set(value) != {
                "component_id",
                "global_sample_id",
                "record_type",
            }:
                raise ValueError("P4-011A component membership schema is invalid")
            detail_phase = 3
            global_id = _content_addressed_id(
                value.get("global_sample_id"), prefix="sample-", label="membership sample"
            )
            component = _content_addressed_id(
                value.get("component_id"), prefix="component-", label="component id"
            )
            if global_id in memberships:
                raise ValueError("P4-011A component membership is duplicated")
            memberships[global_id] = component
        elif record_type == "footer":
            if (
                detail_phase != 3
                or set(value)
                != {
                    "candidate_pairs",
                    "component_pairs",
                    "index_comparisons",
                    "media_scanned",
                    "record_type",
                }
                or value.get("media_scanned") != EXPECTED_MEDIA
                or value.get("candidate_pairs") != EXPECTED_CANDIDATE_PAIRS
            ):
                raise ValueError("P4-011A footer totals are invalid")
            detail_phase = 4
            footer_seen = True
        else:
            raise ValueError("P4-011A detail contains an unknown record")
    if (
        not header_seen
        or not footer_seen
        or dependency_records != EXPECTED_MEDIA
        or samples.keys() != memberships.keys()
        or len(candidates) != EXPECTED_CANDIDATE_PAIRS
        or len(set(memberships.values())) != EXPECTED_DEPENDENCY_COMPONENTS
        or any(item.left not in samples or item.right not in samples for item in candidates)
    ):
        raise ValueError("P4-011A detail is incomplete")
    for global_id, component in memberships.items():
        samples[global_id].component_id = component
    return (
        samples,
        tuple(candidates),
        tuple(sorted(nonvisual, key=lambda item: item.source_sample_id)),
    )


def _area_band(annotation: SourceAnnotation, *, width: int, height: int) -> ObjectAreaBand:
    if annotation.box is None:
        raise ValueError("visible semantic audit annotation has no box")
    box = annotation.box.to_pixel_box(width=width, height=height)
    area_ppm = round((box.x2 - box.x1) * (box.y2 - box.y1) * 1_000_000 / (width * height))
    if area_ppm <= 1_000:
        return ObjectAreaBand.TINY
    if area_ppm <= 10_000:
        return ObjectAreaBand.SMALL
    if area_ppm <= 100_000:
        return ObjectAreaBand.MEDIUM
    return ObjectAreaBand.LARGE


def _frame_edge_quantized(annotation: SourceAnnotation) -> bool:
    if annotation.box is None:
        return False
    center_x, center_y, width, height = annotation.box.values
    return (
        center_x - width / 2.0 < 0.0
        or center_x + width / 2.0 > 1.0
        or center_y - height / 2.0 < 0.0
        or center_y + height / 2.0 > 1.0
    )


def _record_annotation_cells(sample: _Sample, annotations: tuple[SourceAnnotation, ...]) -> None:
    counts = Counter(cast(str, item.source_label) for item in annotations)
    flags = Counter(flag.value for item in annotations for flag in item.flags)
    unsupported = Counter(field for item in annotations for field in item.unsupported_fields)
    if (
        len(annotations) != sample.annotation_count
        or dict(counts) != sample.labels
        or dict(flags) != sample.flags
        or dict(unsupported) != sample.unsupported
    ):
        raise ValueError("semantic audit annotations disagree with P4-010B")
    for annotation in annotations:
        label = cast(str, annotation.source_label)
        sample.object_size_cells.add(
            (label, _area_band(annotation, width=sample.width, height=sample.height))
        )


def _sample_index(samples: Mapping[str, _Sample]) -> dict[tuple[str, str], _Sample]:
    result = {(sample.source_id, sample.source_sample_id): sample for sample in samples.values()}
    if len(result) != len(samples):
        raise ValueError("semantic audit source identities are duplicated")
    return result


def _reinspect_annotations(
    workspace: ModelingWorkspace,
    samples: Mapping[str, _Sample],
    nonvisual: tuple[_NonvisualAnomaly, ...],
) -> None:
    admitted = _verify_all_inputs(workspace)
    by_source = _sample_index(samples)
    observed: set[tuple[str, str]] = set()

    addverb_payload = admitted["addverb"].directory / "payload"
    addverb_classes = ("AMR", "cart", "forklift", "ladder", "pallet", "palletjack", "person")
    for partition in ("test", "train", "valid"):
        images = _source_files(addverb_payload / partition / "images", suffixes=frozenset({".jpg"}))
        labels = _source_files(addverb_payload / partition / "labels", suffixes=frozenset({".txt"}))
        if images.keys() != labels.keys():
            raise SourceAdapterError("Addverb source pairs changed")
        for stem, image_path in images.items():
            sample_id = source_sample_identity(PurePosixPath(partition, "images", image_path.name))
            sample = by_source.get(("addverb-warehouse", sample_id))
            if sample is None or sample.partition != partition:
                raise SourceAdapterError("Addverb semantic audit sample is missing")
            annotations = _parse_yolo_labels(
                labels[stem], addverb_classes, width=sample.width, height=sample.height
            )
            _record_annotation_cells(sample, annotations)
            observed.add((sample.source_id, sample.source_sample_id))

    construction_payload = admitted["construction-ppe"].directory / "payload"
    edge_annotations = 0
    observed_nonvisual: set[str] = set()
    nonvisual_by_id = {item.source_sample_id: item for item in nonvisual}
    for partition in ("test", "train", "val"):
        images = _source_files(
            construction_payload / "images" / partition,
            suffixes=frozenset({".jpeg", ".jpg"}),
        )
        labels = _source_files(
            construction_payload / "labels" / partition,
            suffixes=frozenset({".txt"}),
        )
        if not images or images.keys() - labels.keys():
            raise SourceAdapterError("Construction-PPE source pairs changed")
        for stem, image_path in images.items():
            sample_id = source_sample_identity(PurePosixPath("images", partition, image_path.name))
            sample = by_source.get(("construction-ppe", sample_id))
            if sample is None or sample.partition != partition:
                raise SourceAdapterError("Construction-PPE semantic audit sample is missing")
            annotations = _parse_yolo_labels(
                labels[stem],
                CONSTRUCTION_PPE_CLASS_NAMES,
                width=sample.width,
                height=sample.height,
            )
            _record_annotation_cells(sample, annotations)
            sample_edges = sum(_frame_edge_quantized(item) for item in annotations)
            edge_annotations += sample_edges
            if sample_edges:
                sample.anomaly_codes.add("frame-edge-quantized-annotation")
            observed.add((sample.source_id, sample.source_sample_id))
        for stem in sorted(labels.keys() - images.keys()):
            label_path = labels[stem]
            sample_id = source_sample_identity(PurePosixPath("labels", partition, label_path.name))
            anomaly = nonvisual_by_id.get(sample_id)
            annotations = _parse_yolo_labels(
                label_path,
                CONSTRUCTION_PPE_CLASS_NAMES,
                width=32_768,
                height=32_768,
            )
            raw = read_bounded_source_bytes(label_path, maximum_bytes=256 * 1024)
            if (
                anomaly is None
                or partition != anomaly.partition
                or hashlib.sha256(raw).hexdigest() != anomaly.annotation_sha256
                or Counter(cast(str, item.source_label) for item in annotations)
                != Counter(dict(anomaly.labels))
                or len(annotations) != anomaly.annotation_count
            ):
                raise SourceAdapterError("Construction-PPE label-only record changed")
            observed_nonvisual.add(sample_id)
    if (
        edge_annotations != EXPECTED_CONSTRUCTION_EDGE_ANNOTATIONS
        or observed_nonvisual != nonvisual_by_id.keys()
    ):
        raise SourceAdapterError("Construction-PPE anomaly census changed")

    loco_path = admitted["loco-annotations"].directory / "source.blob"
    document = _parse_dataset_json(
        read_bounded_source_bytes(loco_path, maximum_bytes=MAX_SOURCE_ANNOTATION_BYTES)
    )
    if not isinstance(document, dict) or set(document) != {"annotations", "categories", "images"}:
        raise SourceAdapterError("LOCO annotation root changed")
    categories = _coco_categories(document["categories"])
    coco_images = _coco_images(document["images"])
    grouped = _coco_annotations(document["annotations"], images=coco_images, categories=categories)
    for image_id, image in coco_images.items():
        sample_id = source_sample_identity(image.relative_path)
        sample = by_source.get(("loco", sample_id))
        if sample is None:
            raise SourceAdapterError("LOCO semantic audit sample is missing")
        annotations = tuple(
            _coco_source_annotation(
                item,
                categories=categories,
                width=image.width,
                height=image.height,
            )
            for item in sorted(grouped.get(image_id, ()), key=lambda item: item["id"])
        )
        if sample.annotation_state != "REFERENCED":
            raise SourceAdapterError("LOCO annotation record is not marked referenced")
        _record_annotation_cells(sample, annotations)
        observed.add((sample.source_id, sample.source_sample_id))

    # Unreferenced LOCO media has no annotation record to reparse. Its identity is
    # still covered by both the exact admitted-input verification above and the
    # hash-bound characterization record loaded for this plan.
    for sample in samples.values():
        if sample.source_id == "loco" and sample.annotation_state == "UNREFERENCED":
            observed.add((sample.source_id, sample.source_sample_id))

    if observed != set(by_source):
        raise SourceAdapterError("annotation reinspection did not account for every media sample")


def _hamming_band(value: int) -> str:
    if value == 0:
        return "0"
    if value <= 5:
        return "1-5"
    return "6-10"


def _thumbnail_band(value: int) -> str:
    if value <= 2_048:
        return "0-2048"
    if value <= 4_096:
        return "2049-4096"
    return "4097-6144"


def _count_band(value: int) -> str:
    if value == 0:
        return "zero"
    if value == 1:
        return "one"
    if value <= 5:
        return "2-5"
    if value <= 20:
        return "6-20"
    return "21-plus"


def _component_band(value: int) -> str:
    if value == 1:
        return "singleton"
    if value <= 5:
        return "2-5"
    if value <= 20:
        return "6-20"
    if value <= 100:
        return "21-100"
    return "over-100"


def _pair_count_for_cluster(components: int) -> int:
    if components <= 5:
        return 1
    if components <= 20:
        return 2
    if components <= 100:
        return 3
    return 5


def _rank(policy_sha256: str, context: str, *values: str) -> str:
    digest = hashlib.sha256()
    for value in (policy_sha256, context, *values):
        encoded = value.encode("utf-8")
        digest.update(len(encoded).to_bytes(8, "big"))
        digest.update(encoded)
    return digest.hexdigest()


def _partition_band(left: _Sample, right: _Sample) -> str:
    if left.source_id != right.source_id:
        return "cross-source"
    return "same" if left.partition == right.partition else "cross"


def _candidate_pair_reviews(
    samples: Mapping[str, _Sample],
    candidates: tuple[_Candidate, ...],
    *,
    policy_sha256: str,
) -> tuple[tuple[_PairReview, ...], int]:
    graph = _UnionFind()
    by_component_pair: dict[tuple[str, str], list[_Candidate]] = defaultdict(list)
    for candidate in candidates:
        left_component = samples[candidate.left].component_id
        right_component = samples[candidate.right].component_id
        if left_component == right_component:
            raise AuditSelectionError("similarity candidate is already in one dependency component")
        pair = (
            (left_component, right_component)
            if left_component < right_component
            else (right_component, left_component)
        )
        graph.union(*pair)
        by_component_pair[pair].append(candidate)

    cluster_components: dict[str, set[str]] = defaultdict(set)
    cluster_edges: dict[str, list[_Candidate]] = defaultdict(list)
    for pair, edges in by_component_pair.items():
        root = graph.find(pair[0])
        cluster_components[root].update(pair)
        cluster_edges[root].extend(edges)
    if len(cluster_components) != EXPECTED_CANDIDATE_CLUSTERS:
        raise AuditSelectionError("candidate cluster census changed")

    reviews: list[_PairReview] = []
    selected_score_cells: set[tuple[str, str, str]] = set()
    available_score_cells: set[tuple[str, str, str]] = set()
    for candidate in candidates:
        available_score_cells.add(
            (
                _hamming_band(candidate.hamming),
                _thumbnail_band(candidate.thumbnail_l1),
                _partition_band(samples[candidate.left], samples[candidate.right]),
            )
        )

    for root in sorted(cluster_components):
        components = cluster_components[root]
        cluster_id = "cluster-" + _rank(policy_sha256, "candidate-cluster", *sorted(components))
        target = _pair_count_for_cluster(len(components))
        remaining = list(cluster_edges[root])
        used_components: set[str] = set()
        used_samples: set[str] = set()
        chosen: list[_Candidate] = []
        while len(chosen) < target:
            if not remaining:
                raise AuditSelectionError("candidate cluster cannot satisfy its pair allocation")
            ranked: list[tuple[tuple[int, int, int, int, int, int, str], _Candidate]] = []
            for item in remaining:
                left = samples[item.left]
                right = samples[item.right]
                cell = (
                    _hamming_band(item.hamming),
                    _thumbnail_band(item.thumbnail_l1),
                    _partition_band(left, right),
                )
                new_components = len({left.component_id, right.component_id} - used_components)
                new_samples = len({item.left, item.right} - used_samples)
                ranked.append(
                    (
                        (
                            0 if cell[2] == "cross" else 1,
                            -new_components,
                            0 if cell not in selected_score_cells else 1,
                            -new_samples,
                            item.hamming,
                            item.thumbnail_l1,
                            _rank(policy_sha256, "candidate-edge", *item.key),
                        ),
                        item,
                    )
                )
            selected = min(ranked, key=lambda value: value[0])[1]
            remaining.remove(selected)
            chosen.append(selected)
            left = samples[selected.left]
            right = samples[selected.right]
            used_components.update((left.component_id, right.component_id))
            used_samples.update((selected.left, selected.right))
            cell = (
                _hamming_band(selected.hamming),
                _thumbnail_band(selected.thumbnail_l1),
                _partition_band(left, right),
            )
            selected_score_cells.add(cell)
            pair_id = "pair-" + _rank(policy_sha256, "candidate-pair", *selected.key)
            reviews.append(
                _PairReview(
                    pair_id=pair_id,
                    kind="similarity-candidate",
                    left=selected.key[0],
                    right=selected.key[1],
                    cluster_id=cluster_id,
                    focus=(
                        f"hamming:{cell[0]}",
                        f"thumbnail-l1:{cell[1]}",
                        f"partition:{cell[2]}",
                    ),
                )
            )

    missing_cells = available_score_cells - selected_score_cells
    for cell in sorted(missing_cells):
        options = [
            item
            for item in candidates
            if (
                _hamming_band(item.hamming),
                _thumbnail_band(item.thumbnail_l1),
                _partition_band(samples[item.left], samples[item.right]),
            )
            == cell
        ]
        selected = min(
            options,
            key=lambda item: (
                item.hamming,
                item.thumbnail_l1,
                _rank(policy_sha256, "score-cell", *item.key),
            ),
        )
        pair_id = "pair-" + _rank(policy_sha256, "candidate-pair", *selected.key)
        if any(item.pair_id == pair_id for item in reviews):
            continue
        component_root = graph.find(samples[selected.left].component_id)
        cluster_id = "cluster-" + _rank(
            policy_sha256,
            "candidate-cluster",
            *sorted(cluster_components[component_root]),
        )
        reviews.append(
            _PairReview(
                pair_id=pair_id,
                kind="similarity-candidate",
                left=selected.key[0],
                right=selected.key[1],
                cluster_id=cluster_id,
                focus=(
                    f"hamming:{cell[0]}",
                    f"thumbnail-l1:{cell[1]}",
                    f"partition:{cell[2]}",
                ),
            )
        )
    return tuple(sorted(reviews, key=lambda item: item.pair_id)), len(cluster_components)


def _exact_duplicate_reviews(
    samples: Mapping[str, _Sample], *, policy_sha256: str
) -> tuple[_PairReview, ...]:
    by_digest: dict[str, list[str]] = defaultdict(list)
    for sample in samples.values():
        by_digest[sample.media_sha256].append(sample.global_id)
    groups = {digest: tuple(sorted(ids)) for digest, ids in by_digest.items() if len(ids) > 1}
    if len(groups) != EXPECTED_EXACT_DUPLICATE_GROUPS:
        raise AuditSelectionError("exact duplicate census changed")
    selected_digests = sorted(
        groups,
        key=lambda digest: _rank(policy_sha256, "exact-duplicate", digest),
    )[:EXACT_DUPLICATE_CONTROL_PAIRS]
    return tuple(
        _PairReview(
            pair_id="pair-" + _rank(policy_sha256, "exact-duplicate-pair", digest),
            kind="exact-duplicate-control",
            left=groups[digest][0],
            right=groups[digest][1],
            cluster_id=None,
            focus=("same-media-bytes", "annotation-consistency-control"),
        )
        for digest in selected_digests
    )


def _requirement(
    stratum_id: str,
    quota: int,
    eligible: Iterable[str],
    samples: Mapping[str, _Sample],
    *,
    diversity: Literal["component", "sample"] = "component",
) -> _Requirement:
    values = frozenset(eligible)
    if not values:
        raise AuditSelectionError(f"required stratum {stratum_id} is empty")
    units = {samples[value].component_id if diversity == "component" else value for value in values}
    return _Requirement(
        stratum_id=stratum_id,
        quota=min(quota, len(units)),
        eligible=values,
        diversity=diversity,
    )


def _requirement_unit(requirement: _Requirement, sample: _Sample) -> str:
    return sample.component_id if requirement.diversity == "component" else sample.global_id


def _requirements(samples: Mapping[str, _Sample]) -> tuple[_Requirement, ...]:
    requirements: list[_Requirement] = []
    by_source: dict[str, list[_Sample]] = defaultdict(list)
    component_members: dict[str, list[_Sample]] = defaultdict(list)
    for sample in samples.values():
        by_source[sample.source_id].append(sample)
        component_members[sample.component_id].append(sample)

    for source_id in sorted(by_source):
        source_samples = by_source[source_id]
        labels = sorted({label for sample in source_samples for label in sample.labels})
        for label in labels:
            eligible = [sample.global_id for sample in source_samples if label in sample.labels]
            requirements.append(
                _requirement(
                    f"label:{source_id}:{label}",
                    MIN_SOURCE_LABEL_COMPONENTS,
                    eligible,
                    samples,
                )
            )
        cells = sorted(
            {cell for sample in source_samples for cell in sample.object_size_cells},
            key=lambda item: (item[0], item[1].value),
        )
        for label, band in cells:
            eligible = [
                sample.global_id
                for sample in source_samples
                if (label, band) in sample.object_size_cells
            ]
            requirements.append(
                _requirement(
                    f"label-size:{source_id}:{label}:{band.value}",
                    MIN_SOURCE_LABEL_SIZE_COMPONENTS,
                    eligible,
                    samples,
                )
            )
        count_bands = sorted({_count_band(sample.annotation_count) for sample in source_samples})
        for count_band in count_bands:
            eligible = [
                sample.global_id
                for sample in source_samples
                if _count_band(sample.annotation_count) == count_band
            ]
            requirements.append(
                _requirement(
                    f"object-count:{source_id}:{count_band}",
                    MIN_SOURCE_COUNT_BAND_COMPONENTS,
                    eligible,
                    samples,
                )
            )
        partitions = sorted({sample.partition for sample in source_samples})
        for partition in partitions:
            eligible = [
                sample.global_id for sample in source_samples if sample.partition == partition
            ]
            requirements.append(
                _requirement(
                    f"partition:{source_id}:{partition}",
                    MIN_SOURCE_PARTITION_COMPONENTS,
                    eligible,
                    samples,
                )
            )

    component_size = {key: len(value) for key, value in component_members.items()}
    component_crosses: dict[tuple[str, str], bool] = {}
    for component_id, members in component_members.items():
        partitions_by_source: dict[str, set[str]] = defaultdict(set)
        for member in members:
            partitions_by_source[member.source_id].add(member.partition)
        for source_id, component_partitions in partitions_by_source.items():
            component_crosses[(component_id, source_id)] = len(component_partitions) > 1
    dependency_cells = sorted(
        {
            (
                sample.source_id,
                _component_band(component_size[sample.component_id]),
                "cross" if component_crosses[(sample.component_id, sample.source_id)] else "same",
            )
            for sample in samples.values()
        }
    )
    for source_id, size_band, partition_band in dependency_cells:
        eligible = [
            sample.global_id
            for sample in samples.values()
            if sample.source_id == source_id
            and _component_band(component_size[sample.component_id]) == size_band
            and ("cross" if component_crosses[(sample.component_id, sample.source_id)] else "same")
            == partition_band
        ]
        requirements.append(
            _requirement(
                f"dependency:{source_id}:{size_band}:{partition_band}",
                MIN_DEPENDENCY_RISK_COMPONENTS,
                eligible,
                samples,
            )
        )

    anomalies = sorted({code for sample in samples.values() for code in sample.anomaly_codes})
    for code in anomalies:
        eligible = [sample.global_id for sample in samples.values() if code in sample.anomaly_codes]
        distinct_components = {samples[value].component_id for value in eligible}
        requirements.append(
            _requirement(
                f"anomaly:{code}",
                len(distinct_components),
                eligible,
                samples,
            )
        )

    loco_groups: dict[str, list[str]] = defaultdict(list)
    for sample in samples.values():
        if sample.source_id != "loco" or sample.annotation_state != "UNREFERENCED":
            continue
        top_level = next(
            (digest for method, digest in sample.groups if method == "publisher-top-level-path"),
            None,
        )
        if top_level is None:
            raise AuditSelectionError("LOCO unreferenced group is unavailable")
        loco_groups[top_level].append(sample.global_id)
    if len(loco_groups) != 5:
        raise AuditSelectionError("LOCO top-level unreferenced strata changed")
    for group, eligible in sorted(loco_groups.items()):
        requirements.append(
            _requirement(
                f"loco-unreferenced-group:{group}",
                LOCO_UNREFERENCED_PER_GROUP,
                eligible,
                samples,
                diversity="sample",
            )
        )
    return tuple(sorted(requirements, key=lambda item: item.stratum_id))


def _assign_batches(
    selected: set[str], pair_reviews: tuple[_PairReview, ...], *, policy_sha256: str
) -> tuple[dict[str, int], dict[str, int]]:
    graph = _UnionFind(selected)
    for pair in pair_reviews:
        graph.union(pair.left, pair.right)
    connected: dict[str, set[str]] = defaultdict(set)
    for sample_id in selected:
        connected[graph.find(sample_id)].add(sample_id)
    groups = list(connected.values())
    if any(len(group) > AUDIT_BATCH_SIZE for group in groups):
        raise AuditSelectionError("pair-connected review unit exceeds one batch")

    paired = [group for group in groups if len(group) > 1]
    singles = [next(iter(group)) for group in groups if len(group) == 1]
    paired.sort(
        key=lambda group: (
            -len(group),
            _rank(policy_sha256, "batch-group", *sorted(group)),
        )
    )
    bins: list[list[str]] = []
    for group in paired:
        target = next(
            (bucket for bucket in bins if len(bucket) + len(group) <= AUDIT_BATCH_SIZE), None
        )
        if target is None:
            target = []
            bins.append(target)
        target.extend(sorted(group))
    singles.sort(key=lambda value: _rank(policy_sha256, "batch-single", value))
    for sample_id in singles:
        target = next((bucket for bucket in bins if len(bucket) < AUDIT_BATCH_SIZE), None)
        if target is None:
            target = []
            bins.append(target)
        target.append(sample_id)
    if not bins or any(not bucket or len(bucket) > AUDIT_BATCH_SIZE for bucket in bins):
        raise AuditSelectionError("semantic audit batches exceed their capacity")

    batch_by_sample: dict[str, int] = {}
    ordinal_by_sample: dict[str, int] = {}
    ordinal = 1
    for batch_number, bucket in enumerate(bins, start=1):
        ordered = sorted(
            bucket,
            key=lambda value: _rank(policy_sha256, f"batch-{batch_number:03d}", value),
        )
        for sample_id in ordered:
            batch_by_sample[sample_id] = batch_number
            ordinal_by_sample[sample_id] = ordinal
            ordinal += 1
    if batch_by_sample.keys() != selected:
        raise AuditSelectionError("semantic audit batch assignments are incomplete")
    if any(batch_by_sample[pair.left] != batch_by_sample[pair.right] for pair in pair_reviews):
        raise AuditSelectionError("protected pair endpoints cross batches")
    return batch_by_sample, ordinal_by_sample


def _select_plan(
    samples: Mapping[str, _Sample],
    candidates: tuple[_Candidate, ...],
    nonvisual: tuple[_NonvisualAnomaly, ...],
) -> _Plan:
    policy_sha256 = semantic_audit_policy_sha256()
    similarity_pairs, cluster_count = _candidate_pair_reviews(
        samples, candidates, policy_sha256=policy_sha256
    )
    duplicate_pairs = _exact_duplicate_reviews(samples, policy_sha256=policy_sha256)
    pair_reviews = tuple(
        sorted((*similarity_pairs, *duplicate_pairs), key=lambda item: item.pair_id)
    )
    if len(pair_reviews) > MAX_AUDIT_PAIR_REVIEWS:
        raise AuditSelectionError("initial pair reviews exceed the frozen ceiling")

    selected: set[str] = set()
    reasons: dict[str, set[str]] = defaultdict(set)
    for pair in pair_reviews:
        for endpoint in (pair.left, pair.right):
            selected.add(endpoint)
            reasons[endpoint].add(f"pair:{pair.kind}")

    requirements = _requirements(samples)
    covered: dict[str, set[str]] = {item.stratum_id: set() for item in requirements}
    for requirement in requirements:
        for sample_id in selected & requirement.eligible:
            covered[requirement.stratum_id].add(_requirement_unit(requirement, samples[sample_id]))
            reasons[sample_id].add(requirement.stratum_id)

    while True:
        unmet = [item for item in requirements if len(covered[item.stratum_id]) < item.quota]
        if not unmet:
            break
        candidates_by_sample: list[tuple[tuple[int, int, str], str, list[_Requirement]]] = []
        for sample_id, sample in samples.items():
            if sample_id in selected:
                continue
            applicable = [
                item
                for item in unmet
                if sample_id in item.eligible
                and _requirement_unit(item, sample) not in covered[item.stratum_id]
            ]
            if not applicable:
                continue
            rarity = sum(len(item.eligible) for item in applicable)
            priority = (
                -len(applicable),
                rarity,
                _rank(
                    policy_sha256,
                    "coverage-greedy",
                    *(item.stratum_id for item in applicable),
                    sample_id,
                ),
            )
            candidates_by_sample.append((priority, sample_id, applicable))
        if not candidates_by_sample:
            raise AuditSelectionError("mandatory semantic audit strata cannot be satisfied")
        _, sample_id, applicable = min(candidates_by_sample, key=lambda item: item[0])
        selected.add(sample_id)
        for requirement in applicable:
            covered[requirement.stratum_id].add(_requirement_unit(requirement, samples[sample_id]))
            reasons[sample_id].add(requirement.stratum_id)
        if len(selected) > MAX_AUDIT_IMAGES:
            raise AuditSelectionError("initial semantic audit selection exceeds the frozen ceiling")

    if any(len(covered[item.stratum_id]) < item.quota for item in requirements):
        raise AuditSelectionError("semantic audit stratum coverage is incomplete")
    batch_by_sample, ordinal_by_sample = _assign_batches(
        selected, pair_reviews, policy_sha256=policy_sha256
    )
    return _Plan(
        selected=frozenset(selected),
        reasons={key: frozenset(value) for key, value in reasons.items()},
        pair_reviews=pair_reviews,
        batch_by_sample=batch_by_sample,
        ordinal_by_sample=ordinal_by_sample,
        candidate_cluster_count=cluster_count,
        nonvisual_anomalies=nonvisual,
    )


def _plan_bytes(plan: _Plan, samples: Mapping[str, _Sample], *, runner_sha256: str) -> bytes:
    result = bytearray()

    def append(payload: JsonValue) -> None:
        line = canonical_bytes(payload, max_bytes=MAX_PROTECTED_LINE_BYTES) + b"\n"
        if len(line) > MAX_PROTECTED_LINE_BYTES or len(result) + len(line) > MAX_PLAN_BYTES:
            raise AuditSelectionError("protected semantic audit plan exceeds its bound")
        result.extend(line)

    append(
        {
            "record_type": "header",
            "schema_version": SEMANTIC_AUDIT_PLAN_SCHEMA_VERSION,
            "runner_bundle_sha256": runner_sha256,
            "policy_sha256": semantic_audit_policy_sha256(),
            "rubric_sha256": semantic_audit_rubric_sha256(),
            "characterization_report_sha256": P4_010B_REPORT_SHA256,
            "characterization_detail_sha256": P4_010B_DETAIL_SHA256,
            "dependency_report_sha256": P4_011A_REPORT_SHA256,
            "dependency_detail_sha256": P4_011A_DETAIL_SHA256,
            "batch_size": AUDIT_BATCH_SIZE,
            "maximum_unique_images": MAX_AUDIT_IMAGES,
            "maximum_pair_reviews": MAX_AUDIT_PAIR_REVIEWS,
        }
    )
    for sample_id in sorted(plan.selected, key=lambda value: plan.ordinal_by_sample[value]):
        sample = samples[sample_id]
        append(
            cast(
                JsonValue,
                {
                    "record_type": "selected-sample",
                    "ordinal": plan.ordinal_by_sample[sample_id],
                    "batch_number": plan.batch_by_sample[sample_id],
                    "global_sample_id": sample.global_id,
                    "source_id": sample.source_id,
                    "source_sample_id": sample.source_sample_id,
                    "media_sha256": sample.media_sha256,
                    "component_id": sample.component_id,
                    "reasons": sorted(plan.reasons[sample_id]),
                },
            )
        )
    for anomaly in plan.nonvisual_anomalies:
        append(
            {
                "record_type": "nonvisual-anomaly",
                "source_id": anomaly.source_id,
                "source_sample_id": anomaly.source_sample_id,
                "partition": anomaly.partition,
                "annotation_count": anomaly.annotation_count,
                "labels": [{"name": name, "count": count} for name, count in anomaly.labels],
                "annotation_sha256": anomaly.annotation_sha256,
                "reason": anomaly.reason,
                "disposition": "INSUFFICIENT_EVIDENCE_NO_MEDIA",
            }
        )
    for pair in plan.pair_reviews:
        if plan.batch_by_sample[pair.left] != plan.batch_by_sample[pair.right]:
            raise AuditSelectionError("protected pair endpoints cross batches")
        append(
            {
                "record_type": "pair-review",
                "pair_id": pair.pair_id,
                "kind": pair.kind,
                "cluster_id": pair.cluster_id,
                "sample_ids": [pair.left, pair.right],
                "batch_number": plan.batch_by_sample[pair.left],
                "focus": list(pair.focus),
            }
        )
    append(
        {
            "record_type": "footer",
            "selected_unique_images": len(plan.selected),
            "batch_count": max(plan.batch_by_sample.values()),
            "candidate_clusters": plan.candidate_cluster_count,
            "pair_reviews": len(plan.pair_reviews),
            "nonvisual_anomaly_records": len(plan.nonvisual_anomalies),
        }
    )
    return bytes(result)


def _runner_files(repository_root: Path) -> tuple[tuple[PurePosixPath, bytes], ...]:
    values: list[tuple[PurePosixPath, bytes]] = []
    for relative in (
        PurePosixPath("pyproject.toml"),
        PurePosixPath("uv.lock"),
        PurePosixPath("scripts/phase4_plan_semantic_audit.py"),
    ):
        values.append(
            (
                relative,
                _stable_regular_bytes(
                    repository_root / relative,
                    maximum_bytes=MAX_RUNNER_FILE_BYTES,
                    label="semantic audit runner file",
                ),
            )
        )
    source_root = repository_root / "src" / "warehouse_vpc"
    for path in sorted(source_root.rglob("*.py"), key=lambda item: item.as_posix().encode("utf-8")):
        if path.is_symlink():
            raise ValueError("semantic audit runner source cannot be a symbolic link")
        relative = PurePosixPath(path.relative_to(repository_root).as_posix())
        values.append(
            (
                relative,
                _stable_regular_bytes(
                    path,
                    maximum_bytes=MAX_RUNNER_FILE_BYTES,
                    label="semantic audit runner source",
                ),
            )
        )
    if len({item[0] for item in values}) != len(values):
        raise ValueError("semantic audit runner files are duplicated")
    return tuple(values)


def semantic_audit_plan_runner_digest(repository_root: Path) -> str:
    if not repository_root.is_absolute() or repository_root.is_symlink():
        raise ValueError("semantic audit repository root is invalid")
    root = repository_root.resolve(strict=True)
    if root != repository_root or not root.is_dir():
        raise ValueError("semantic audit repository root is not canonical")
    interpreter = Path(sys.executable).resolve(strict=True)
    runtime: JsonValue = {
        "byteorder": sys.byteorder,
        "dependency-versions": [
            {"name": name, "version": importlib.metadata.version(name)}
            for name in ("pydantic", "pydantic-core", "PyYAML", "rfc8785")
        ],
        "implementation": sys.implementation.name,
        "implementation-cache-tag": sys.implementation.cache_tag or "none",
        "machine": platform.machine(),
        "python-executable-sha256": hashlib.sha256(
            _stable_regular_bytes(
                interpreter,
                maximum_bytes=64 * 1024 * 1024,
                label="semantic audit interpreter",
            )
        ).hexdigest(),
        "python-version": [sys.version_info.major, sys.version_info.minor, sys.version_info.micro],
        "system": platform.system(),
    }
    digest = hashlib.sha256()
    runtime_bytes = canonical_bytes(runtime, max_bytes=16 * 1024)
    digest.update(len(runtime_bytes).to_bytes(8, "big"))
    digest.update(runtime_bytes)
    for relative, content in _runner_files(root):
        name = relative.as_posix().encode("utf-8")
        digest.update(len(name).to_bytes(4, "big"))
        digest.update(name)
        digest.update(len(content).to_bytes(8, "big"))
        digest.update(content)
    return digest.hexdigest()


def prepare_semantic_audit_plan(
    *, repository_root: Path, storage_volume: Path
) -> SemanticAuditPlanArtifacts:
    """Freeze the current audit plan without displaying or judging image pixels."""

    runner_before = semantic_audit_plan_runner_digest(repository_root)
    workspace = open_modeling_workspace(repository_root, storage_volume=storage_volume)
    before = _verify_all_inputs(workspace)
    samples, candidates, nonvisual = _load_upstream(workspace)
    _reinspect_annotations(workspace, samples, nonvisual)
    plan = _select_plan(samples, candidates, nonvisual)
    after = _verify_all_inputs(workspace)
    if before.keys() != after.keys() or any(
        before[key].record != after[key].record for key in before
    ):
        raise ModelInputAdmissionError(AdmissionErrorCode.ADMITTED_STATE_CORRUPT)
    runner_after = semantic_audit_plan_runner_digest(repository_root)
    if not hmac.compare_digest(runner_before, runner_after):
        raise AuditRunnerIntegrityError("semantic audit runner changed during execution")
    protected_plan = _plan_bytes(plan, samples, runner_sha256=runner_after)
    selected_sources = Counter(samples[item].source_id for item in plan.selected)
    batch_sizes = Counter(plan.batch_by_sample.values())
    construction_selected = [
        samples[item] for item in plan.selected if samples[item].source_id == "construction-ppe"
    ]
    construction_labels = {label for sample in construction_selected for label in sample.labels}
    if construction_labels != set(CONSTRUCTION_PPE_CLASS_NAMES):
        raise AuditSelectionError("Construction-PPE literal class coverage is incomplete")
    construction_anomalies = {
        code for sample in construction_selected for code in sample.anomaly_codes
    }
    if "frame-edge-quantized-annotation" not in construction_anomalies:
        raise AuditSelectionError("Construction-PPE media anomaly coverage is incomplete")
    report = SemanticAuditPlanReportV1(
        outcome=SemanticAuditPlanOutcome.COMPLETE,
        runner_bundle_sha256=runner_after,
        policy_sha256=semantic_audit_policy_sha256(),
        rubric_sha256=semantic_audit_rubric_sha256(),
        characterization_report_sha256=P4_010B_REPORT_SHA256,
        characterization_detail_sha256=P4_010B_DETAIL_SHA256,
        dependency_report_sha256=P4_011A_REPORT_SHA256,
        dependency_detail_sha256=P4_011A_DETAIL_SHA256,
        protected_plan_sha256=hashlib.sha256(protected_plan).hexdigest(),
        protected_plan_byte_size=len(protected_plan),
        eligible_images=len(samples),
        selected_unique_images=len(plan.selected),
        batch_size=AUDIT_BATCH_SIZE,
        batch_count=len(batch_sizes),
        full_batches=sum(size == AUDIT_BATCH_SIZE for size in batch_sizes.values()),
        final_batch_images=batch_sizes[max(batch_sizes)],
        maximum_unique_images=MAX_AUDIT_IMAGES,
        maximum_pair_reviews=MAX_AUDIT_PAIR_REVIEWS,
        candidate_clusters_covered=plan.candidate_cluster_count,
        candidate_pair_reviews=sum(
            item.kind == "similarity-candidate" for item in plan.pair_reviews
        ),
        exact_duplicate_control_pairs=sum(
            item.kind == "exact-duplicate-control" for item in plan.pair_reviews
        ),
        independent_blind_rereview_minimum=math.ceil(
            len(plan.selected) * INDEPENDENT_REVIEW_PERCENT / 100
        ),
        selected_sources=tuple(
            SelectedSourceCount(source_id=source, selected_images=count)
            for source, count in selected_sources.items()
        ),
        construction_ppe=ConstructionPpePlanCoverage(
            literal_classes=CONSTRUCTION_PPE_CLASS_NAMES,
            selected_images=len(construction_selected),
            media_anomaly_types=("frame-edge-quantized-annotation",),
            nonvisual_anomaly_records=len(nonvisual),
            nonvisual_anomaly_annotations=sum(item.annotation_count for item in nonvisual),
        ),
        residual_limits=_RESIDUAL_LIMITS,
    )
    return SemanticAuditPlanArtifacts(report=report, protected_plan=protected_plan)


def _artifact_root(workspace: ModelingWorkspace) -> Path:
    root = workspace.runs / "p4-012a-semantic-audit-plan"
    root.mkdir(mode=0o700, exist_ok=True)
    value = root.stat(follow_symlinks=False)
    if (
        root.is_symlink()
        or not stat.S_ISDIR(value.st_mode)
        or value.st_uid != os.getuid()
        or value.st_mode & 0o077
    ):
        raise ValueError("semantic audit artifact directory is unsafe")
    return root


def _persist_exact(root: Path, destination: Path, payload: bytes) -> Path:
    if destination.exists():
        current = _stable_regular_bytes(
            destination, maximum_bytes=len(payload), label="semantic audit artifact"
        )
        value = destination.stat(follow_symlinks=False)
        if stat.S_IMODE(value.st_mode) != 0o600 or current != payload:
            raise ValueError("semantic audit artifact identity conflicts with existing bytes")
        return destination
    descriptor, name = tempfile.mkstemp(prefix=".artifact-", suffix=".tmp", dir=root)
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            os.fchmod(handle.fileno(), 0o600)
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.link(temporary, destination, follow_symlinks=False)
        temporary.unlink()
        directory_descriptor = os.open(root, os.O_RDONLY)
        try:
            os.fsync(directory_descriptor)
        finally:
            os.close(directory_descriptor)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise
    return destination


def persist_semantic_audit_plan(
    artifacts: SemanticAuditPlanArtifacts,
    *,
    repository_root: Path,
    storage_volume: Path,
) -> SemanticAuditPlanPersistence:
    report = artifacts.report
    if report.outcome is not SemanticAuditPlanOutcome.COMPLETE:
        raise ValueError("only a complete semantic audit plan may be persisted")
    if (
        report.protected_plan_sha256 is None
        or report.protected_plan_byte_size != len(artifacts.protected_plan)
        or hashlib.sha256(artifacts.protected_plan).hexdigest() != report.protected_plan_sha256
    ):
        raise ValueError("protected semantic audit plan identity is invalid")
    workspace = open_modeling_workspace(repository_root, storage_volume=storage_volume)
    root = _artifact_root(workspace)
    plan_path = _persist_exact(
        root,
        root / f"plan-{report.protected_plan_sha256}.jsonl",
        artifacts.protected_plan,
    )
    report_path = _persist_exact(
        root,
        root / f"report-{report.content_digest}.json",
        report.canonical_bytes(),
    )
    return SemanticAuditPlanPersistence(
        report_path=report_path,
        protected_plan_path=plan_path,
    )


def verify_semantic_audit_plan_persistence(
    persistence: SemanticAuditPlanPersistence,
    artifacts: SemanticAuditPlanArtifacts,
    *,
    repository_root: Path,
    storage_volume: Path,
) -> None:
    observed = verify_semantic_audit_plan_report_persistence(
        artifacts.report,
        repository_root=repository_root,
        storage_volume=storage_volume,
    )
    if persistence != observed:
        raise ValueError("semantic audit artifact path is not canonical")
    protected_plan = _stable_regular_bytes(
        persistence.protected_plan_path,
        maximum_bytes=len(artifacts.protected_plan),
        label="semantic audit persisted plan",
    )
    if protected_plan != artifacts.protected_plan:
        raise ValueError("semantic audit persistence verification failed")


def verify_semantic_audit_plan_report_persistence(
    report: SemanticAuditPlanReportV1,
    *,
    repository_root: Path,
    storage_volume: Path,
) -> SemanticAuditPlanPersistence:
    """Reopen a complete report and its protected plan by content identity."""

    if (
        report.outcome is not SemanticAuditPlanOutcome.COMPLETE
        or report.protected_plan_sha256 is None
        or report.protected_plan_byte_size is None
    ):
        raise ValueError("only complete semantic audit persistence can be verified")
    workspace = open_modeling_workspace(repository_root, storage_volume=storage_volume)
    root = _artifact_root(workspace)
    persistence = SemanticAuditPlanPersistence(
        report_path=root / f"report-{report.content_digest}.json",
        protected_plan_path=root / f"plan-{report.protected_plan_sha256}.jsonl",
    )
    report_bytes = _stable_regular_bytes(
        persistence.report_path,
        maximum_bytes=len(report.canonical_bytes()),
        label="semantic audit persisted report",
    )
    report_value = persistence.report_path.stat(follow_symlinks=False)
    plan_sha256 = _stable_file_sha256(
        persistence.protected_plan_path,
        expected_size=report.protected_plan_byte_size,
        label="semantic audit persisted plan",
    )
    plan_value = persistence.protected_plan_path.stat(follow_symlinks=False)
    if (
        stat.S_IMODE(report_value.st_mode) != 0o600
        or stat.S_IMODE(plan_value.st_mode) != 0o600
        or report_bytes != report.canonical_bytes()
        or not hmac.compare_digest(plan_sha256, report.protected_plan_sha256)
    ):
        raise ValueError("semantic audit persistence identity is invalid")
    return persistence


def _failed(code: SemanticAuditPlanFailureCode) -> SemanticAuditPlanReportV1:
    return SemanticAuditPlanReportV1(outcome=SemanticAuditPlanOutcome.FAILED, failure_code=code)


def execute_network_denied_semantic_audit_plan(
    *, repository_root: Path, storage_volume: Path
) -> SemanticAuditPlanReportV1:
    if os.environ.get(_NETWORK_SANDBOX_MARKER) != "1" or sys.flags.isolated != 1:
        return _failed(SemanticAuditPlanFailureCode.SANDBOX_EXECUTION_FAILED)
    try:
        artifacts = prepare_semantic_audit_plan(
            repository_root=repository_root, storage_volume=storage_volume
        )
    except ModelInputAdmissionError:
        return _failed(SemanticAuditPlanFailureCode.INPUT_VERIFICATION_FAILED)
    except AuditRunnerIntegrityError:
        return _failed(SemanticAuditPlanFailureCode.RUNNER_INTEGRITY_FAILED)
    except AuditSelectionError as error:
        code = (
            SemanticAuditPlanFailureCode.BOUND_EXCEEDED
            if "ceiling" in str(error) or "bound" in str(error)
            else SemanticAuditPlanFailureCode.SELECTION_FAILED
        )
        return _failed(code)
    except SourceAdapterError:
        return _failed(SemanticAuditPlanFailureCode.ANNOTATION_REINSPECTION_FAILED)
    except (OSError, TypeError, ValueError):
        return _failed(SemanticAuditPlanFailureCode.UPSTREAM_BINDING_FAILED)
    try:
        persistence = persist_semantic_audit_plan(
            artifacts, repository_root=repository_root, storage_volume=storage_volume
        )
        verify_semantic_audit_plan_persistence(
            persistence,
            artifacts,
            repository_root=repository_root,
            storage_volume=storage_volume,
        )
    except (OSError, TypeError, ValueError):
        return _failed(SemanticAuditPlanFailureCode.REPORT_PERSISTENCE_FAILED)
    return artifacts.report


def _canonical_execution_paths(
    *, python_executable: Path, entry_point: Path, repository_root: Path
) -> tuple[Path, Path, Path]:
    if any(not item.is_absolute() for item in (python_executable, entry_point, repository_root)):
        raise ValueError("semantic audit runner paths must be absolute")
    root = repository_root.resolve(strict=True)
    canonical_entry = root / "scripts" / "phase4_plan_semantic_audit.py"
    canonical_python = root / ".venv" / "bin" / "python"
    if (
        root != repository_root
        or repository_root.is_symlink()
        or entry_point.is_symlink()
        or entry_point.resolve(strict=True) != canonical_entry
        or python_executable.resolve(strict=True) != canonical_python.resolve(strict=True)
    ):
        raise ValueError("semantic audit runner path is not canonical")
    value = canonical_python.resolve(strict=True).stat(follow_symlinks=False)
    if (
        canonical_python.resolve(strict=True).is_symlink()
        or not stat.S_ISREG(value.st_mode)
        or value.st_uid != os.getuid()
        or value.st_mode & 0o022
        or not value.st_mode & stat.S_IXUSR
    ):
        raise ValueError("semantic audit interpreter is unsafe")
    return canonical_python, canonical_entry, root


def build_sandboxed_semantic_audit_plan_command(
    *, python_executable: Path, entry_point: Path, repository_root: Path, storage_volume: Path
) -> tuple[str, ...]:
    if platform.system() != "Darwin" or not Path("/usr/bin/sandbox-exec").is_file():
        raise RuntimeError("semantic audit plan requires the supported macOS network sandbox")
    canonical_python, canonical_entry, root = _canonical_execution_paths(
        python_executable=python_executable,
        entry_point=entry_point,
        repository_root=repository_root,
    )
    if not storage_volume.is_absolute() or storage_volume.is_symlink():
        raise ValueError("semantic audit storage volume is invalid")
    canonical_storage = storage_volume.resolve(strict=True)
    if canonical_storage != storage_volume or not canonical_storage.is_dir():
        raise ValueError("semantic audit storage volume is not canonical")
    return (
        "/usr/bin/sandbox-exec",
        "-p",
        _NETWORK_SANDBOX_PROFILE,
        os.fspath(canonical_python),
        "-I",
        "-B",
        os.fspath(canonical_entry),
        "--inside-network-sandbox",
        "--repository-root",
        os.fspath(root),
        "--storage-volume",
        os.fspath(canonical_storage),
    )


def run_sandboxed_semantic_audit_plan(
    *, python_executable: Path, entry_point: Path, repository_root: Path, storage_volume: Path
) -> SemanticAuditPlanReportV1:
    try:
        command = build_sandboxed_semantic_audit_plan_command(
            python_executable=python_executable,
            entry_point=entry_point,
            repository_root=repository_root,
            storage_volume=storage_volume,
        )
        runner_before = semantic_audit_plan_runner_digest(repository_root)
    except (OSError, RuntimeError, TypeError, ValueError):
        return _failed(SemanticAuditPlanFailureCode.RUNNER_INTEGRITY_FAILED)
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            check=False,
            timeout=PLAN_WALL_TIME_SECONDS,
            env={"LANG": "C", "LC_ALL": "C", _NETWORK_SANDBOX_MARKER: "1"},
        )
        runner_after = semantic_audit_plan_runner_digest(repository_root)
        if not hmac.compare_digest(runner_before, runner_after):
            return _failed(SemanticAuditPlanFailureCode.RUNNER_INTEGRITY_FAILED)
        if completed.returncode not in {0, 1} or completed.stderr or not completed.stdout:
            return _failed(SemanticAuditPlanFailureCode.SANDBOX_EXECUTION_FAILED)
        report = SemanticAuditPlanReportV1.from_json(completed.stdout)
        expected_returncode = 0 if report.outcome is SemanticAuditPlanOutcome.COMPLETE else 1
        if completed.returncode != expected_returncode:
            return _failed(SemanticAuditPlanFailureCode.SANDBOX_EXECUTION_FAILED)
        if report.outcome is not SemanticAuditPlanOutcome.COMPLETE:
            return report
        if report.runner_bundle_sha256 != runner_before:
            return _failed(SemanticAuditPlanFailureCode.RUNNER_INTEGRITY_FAILED)
        try:
            verify_semantic_audit_plan_report_persistence(
                report,
                repository_root=repository_root,
                storage_volume=storage_volume,
            )
        except (ModelInputAdmissionError, OSError, TypeError, ValueError):
            return _failed(SemanticAuditPlanFailureCode.REPORT_PERSISTENCE_FAILED)
        return report
    except subprocess.TimeoutExpired:
        try:
            if semantic_audit_plan_runner_digest(repository_root) != runner_before:
                return _failed(SemanticAuditPlanFailureCode.RUNNER_INTEGRITY_FAILED)
        except (OSError, TypeError, ValueError):
            return _failed(SemanticAuditPlanFailureCode.RUNNER_INTEGRITY_FAILED)
        return _failed(SemanticAuditPlanFailureCode.SANDBOX_EXECUTION_FAILED)
    except (OSError, TypeError, ValueError):
        try:
            if semantic_audit_plan_runner_digest(repository_root) != runner_before:
                return _failed(SemanticAuditPlanFailureCode.RUNNER_INTEGRITY_FAILED)
        except (OSError, TypeError, ValueError):
            return _failed(SemanticAuditPlanFailureCode.RUNNER_INTEGRITY_FAILED)
        return _failed(SemanticAuditPlanFailureCode.SANDBOX_EXECUTION_FAILED)


__all__ = [
    "AUDIT_BATCH_SIZE",
    "MAX_AUDIT_IMAGES",
    "MAX_AUDIT_PAIR_REVIEWS",
    "ConstructionPpePlanCoverage",
    "SelectedSourceCount",
    "SemanticAuditPlanArtifacts",
    "SemanticAuditPlanFailureCode",
    "SemanticAuditPlanOutcome",
    "SemanticAuditPlanPersistence",
    "SemanticAuditPlanReportV1",
    "build_sandboxed_semantic_audit_plan_command",
    "execute_network_denied_semantic_audit_plan",
    "persist_semantic_audit_plan",
    "prepare_semantic_audit_plan",
    "run_sandboxed_semantic_audit_plan",
    "semantic_audit_plan_runner_digest",
    "semantic_audit_policy",
    "semantic_audit_policy_sha256",
    "semantic_audit_rubric",
    "semantic_audit_rubric_sha256",
    "verify_semantic_audit_plan_persistence",
    "verify_semantic_audit_plan_report_persistence",
]
