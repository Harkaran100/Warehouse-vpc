"""Deterministic, path-free P4-012D source-aware candidate manifests."""

from __future__ import annotations

import hashlib
import hmac
import importlib.metadata
import io
import os
import platform
import stat
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import Annotated, Literal, cast

from pydantic import Field, Strict, StringConstraints, field_validator, model_validator

from warehouse_vpc.contracts.canonical import JsonValue, canonical_bytes, parse_json_strict
from warehouse_vpc.contracts.envelope import Sha256Digest
from warehouse_vpc.contracts.model import ContractModel
from warehouse_vpc.modeling.characterization import (
    CharacterizationOutcome,
    DataCharacterizationReportV1,
)
from warehouse_vpc.modeling.contracts import CanonicalClass
from warehouse_vpc.modeling.curation import (
    P4_010B_CHARACTERIZATION_DETAIL_SHA256,
    P4_010B_CHARACTERIZATION_REPORT_SHA256,
    P4_011A_DEPENDENCY_DETAIL_SHA256,
    P4_011A_DEPENDENCY_REPORT_SHA256,
    AnnotationCompleteness,
    NegativeSupervision,
    RecordState,
    RecordStateRule,
    RecordUse,
    SourceAwareCurationPolicyV1,
    SourceClassRule,
    SourceClassUse,
    admit_current_source_aware_curation_policy,
    build_current_source_aware_curation_policy,
    current_source_aware_curation_policy_sha256,
    decide_record_use,
)
from warehouse_vpc.modeling.dependencies import DataDependencyReportV1, DependencyOutcome
from warehouse_vpc.modeling.intake import ModelingWorkspace, open_modeling_workspace
from warehouse_vpc.modeling.source_adapters import read_bounded_source_bytes

CURATION_MANIFEST_SCHEMA_VERSION = 1
MAX_CURATION_RECORDS = 40_000
MAX_CURATION_RELATIONSHIPS = 1_000_000
MAX_CURATION_LINE_BYTES = 64 * 1024
MAX_SOURCE_SHARD_BYTES = 128 * 1024 * 1024
MAX_FINAL_MANIFEST_BYTES = 512 * 1024 * 1024
CURATION_WALL_TIME_SECONDS = 30 * 60
P4_010B_DETAIL_BYTE_SIZE = 21_156_011
P4_011A_REPORT_BYTE_SIZE = 3_268
P4_011A_DETAIL_BYTE_SIZE = 178_432_857
_NETWORK_SANDBOX_MARKER = "WAREHOUSE_VPC_P4_012D_NETWORK_SANDBOX"
_NETWORK_SANDBOX_PROFILE = "(version 1)(allow default)(deny network*)"

_CURRENT_SOURCE_IDS = ("addverb-warehouse", "construction-ppe", "loco")
_CURATION_RUNNER_SOURCE_PATHS = tuple(
    PurePosixPath(value)
    for value in (
        "pyproject.toml",
        "uv.lock",
        "scripts/phase4_build_curation_manifests.py",
        "src/warehouse_vpc/__init__.py",
        "src/warehouse_vpc/contracts/__init__.py",
        "src/warehouse_vpc/contracts/agent_transport.py",
        "src/warehouse_vpc/contracts/canonical.py",
        "src/warehouse_vpc/contracts/catalogue.py",
        "src/warehouse_vpc/contracts/configuration.py",
        "src/warehouse_vpc/contracts/credentials.py",
        "src/warehouse_vpc/contracts/envelope.py",
        "src/warehouse_vpc/contracts/errors.py",
        "src/warehouse_vpc/contracts/health.py",
        "src/warehouse_vpc/contracts/identity.py",
        "src/warehouse_vpc/contracts/live.py",
        "src/warehouse_vpc/contracts/model.py",
        "src/warehouse_vpc/contracts/notifications.py",
        "src/warehouse_vpc/contracts/scope.py",
        "src/warehouse_vpc/contracts/synchronization.py",
        "src/warehouse_vpc/contracts/timestamps.py",
        "src/warehouse_vpc/contracts/trust.py",
        "src/warehouse_vpc/contracts/versions.py",
        "src/warehouse_vpc/modeling/__init__.py",
        "src/warehouse_vpc/modeling/annotations.py",
        "src/warehouse_vpc/modeling/characterization.py",
        "src/warehouse_vpc/modeling/construction_ppe.py",
        "src/warehouse_vpc/modeling/contracts.py",
        "src/warehouse_vpc/modeling/curation.py",
        "src/warehouse_vpc/modeling/curation_manifests.py",
        "src/warehouse_vpc/modeling/dependencies.py",
        "src/warehouse_vpc/modeling/evaluation.py",
        "src/warehouse_vpc/modeling/intake.py",
        "src/warehouse_vpc/modeling/manifests.py",
        "src/warehouse_vpc/modeling/real_smoke.py",
        "src/warehouse_vpc/modeling/semantic_audit.py",
        "src/warehouse_vpc/modeling/source_adapters.py",
        "src/warehouse_vpc/modeling/splits.py",
        "src/warehouse_vpc/modeling/training.py",
    )
)
_CURATION_RUNNER_DISTRIBUTIONS = ("pydantic", "pydantic-core", "rfc8785")
_CURATION_REQUIRED_MODULE_PATHS = {
    "warehouse_vpc": PurePosixPath("src/warehouse_vpc/__init__.py"),
    "warehouse_vpc.contracts": PurePosixPath("src/warehouse_vpc/contracts/__init__.py"),
    "warehouse_vpc.contracts.canonical": PurePosixPath("src/warehouse_vpc/contracts/canonical.py"),
    "warehouse_vpc.contracts.envelope": PurePosixPath("src/warehouse_vpc/contracts/envelope.py"),
    "warehouse_vpc.contracts.model": PurePosixPath("src/warehouse_vpc/contracts/model.py"),
    "warehouse_vpc.modeling": PurePosixPath("src/warehouse_vpc/modeling/__init__.py"),
    "warehouse_vpc.modeling.characterization": PurePosixPath(
        "src/warehouse_vpc/modeling/characterization.py"
    ),
    "warehouse_vpc.modeling.contracts": PurePosixPath("src/warehouse_vpc/modeling/contracts.py"),
    "warehouse_vpc.modeling.curation": PurePosixPath("src/warehouse_vpc/modeling/curation.py"),
    "warehouse_vpc.modeling.curation_manifests": PurePosixPath(
        "src/warehouse_vpc/modeling/curation_manifests.py"
    ),
    "warehouse_vpc.modeling.dependencies": PurePosixPath(
        "src/warehouse_vpc/modeling/dependencies.py"
    ),
    "warehouse_vpc.modeling.intake": PurePosixPath("src/warehouse_vpc/modeling/intake.py"),
    "warehouse_vpc.modeling.source_adapters": PurePosixPath(
        "src/warehouse_vpc/modeling/source_adapters.py"
    ),
}

type PositiveCount = Annotated[int, Strict(), Field(ge=1, le=(2**53) - 1)]
type NonNegativeCount = Annotated[int, Strict(), Field(ge=0, le=(2**53) - 1)]
type SafeToken = Annotated[
    str,
    StringConstraints(
        strict=True,
        min_length=1,
        max_length=128,
        pattern=r"^[a-z0-9][a-z0-9]*(?:[._-][a-z0-9]+)*$",
    ),
]
type CountName = Annotated[
    str,
    StringConstraints(
        strict=True,
        min_length=1,
        max_length=128,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9]*(?:[._-][A-Za-z0-9]+)*$",
    ),
]
type SourceLabel = Annotated[
    str,
    StringConstraints(
        strict=True,
        min_length=1,
        max_length=256,
        pattern=r"^[^\x00-\x1f\x7f/\\]+$",
    ),
]
type SampleId = Annotated[
    str,
    StringConstraints(strict=True, pattern=r"^sample-[0-9a-f]{64}$"),
]
type RecordId = Annotated[
    str,
    StringConstraints(strict=True, pattern=r"^curation-[0-9a-f]{64}$"),
]
type ComponentId = Annotated[
    str,
    StringConstraints(strict=True, pattern=r"^component-[0-9a-f]{64}$"),
]
type AmbiguityClusterId = Annotated[
    str,
    StringConstraints(strict=True, pattern=r"^ambiguity-[0-9a-f]{64}$"),
]


class CurationManifestError(ValueError):
    """P4-012D inputs or outputs cannot be admitted safely."""


class CurationOutcome(StrEnum):
    CANDIDATE = "CANDIDATE"
    EXCLUDED = "EXCLUDED"
    QUARANTINED = "QUARANTINED"
    GAP = "GAP"


class CurationArtifactKind(StrEnum):
    SOURCE_SHARD = "SOURCE_SHARD"
    CANDIDATES = "CANDIDATES"
    DISPOSITIONS = "DISPOSITIONS"
    UNRESOLVED_SIMILARITY = "UNRESOLVED_SIMILARITY"


class TransformationDisposition(StrEnum):
    SOURCE_EVIDENCE_UNCHANGED = "SOURCE_EVIDENCE_UNCHANGED"


class NamedCount(ContractModel):
    name: CountName
    count: NonNegativeCount


class EvidenceGroup(ContractModel):
    method: SafeToken
    key_sha256: Sha256Digest


class SourceLabelDisposition(ContractModel):
    source_label: SourceLabel
    count: PositiveCount
    use: SourceClassUse | None = None
    canonical_class_id: CanonicalClass | None = None
    reason_code: SafeToken

    @model_validator(mode="after")
    def _validate_mapping(self) -> SourceLabelDisposition:
        if self.use is SourceClassUse.POSITIVE_BOX_ONLY:
            if self.canonical_class_id is None:
                raise ValueError("positive source labels require a canonical class")
        elif self.canonical_class_id is not None:
            raise ValueError("non-positive source labels cannot claim a canonical class")
        if self.use is None and self.reason_code != "unknown-source-label":
            raise ValueError("unknown source labels require the unknown-label reason")
        return self


class CanonicalPositiveCount(ContractModel):
    canonical_class_id: CanonicalClass
    count: PositiveCount


class CurationRecordV1(ContractModel):
    schema_version: Literal[1] = 1
    record_id: RecordId
    source_id: SafeToken
    source_sample_id: SampleId
    record_state: RecordState
    outcome: CurationOutcome
    reason_codes: tuple[SafeToken, ...] = Field(min_length=1, max_length=64)
    annotation_completeness: Literal[AnnotationCompleteness.UNKNOWN] = (
        AnnotationCompleteness.UNKNOWN
    )
    negative_supervision: Literal[NegativeSupervision.PROHIBITED] = NegativeSupervision.PROHIBITED
    direct_standard_yolo_export_allowed: Literal[False] = False
    publisher_partition: SafeToken | None = None
    publisher_partition_is_final_split: Literal[False] = False
    source_labels: tuple[SourceLabelDisposition, ...] = Field(max_length=64)
    mapped_positive_counts: tuple[CanonicalPositiveCount, ...] = Field(max_length=32)
    declared_annotation_count: NonNegativeCount
    source_issue_codes: tuple[SafeToken, ...] = Field(default=(), max_length=64)
    annotation_flags: tuple[NamedCount, ...] = Field(default=(), max_length=32)
    unsupported_fields: tuple[NamedCount, ...] = Field(default=(), max_length=64)
    media_sha256: Sha256Digest | None = None
    annotation_sha256: Sha256Digest | None = None
    dependency_global_sample_id: SampleId | None = None
    dependency_component_id: ComponentId | None = None
    ambiguity_cluster_id: AmbiguityClusterId | None = None
    unresolved_similarity: bool
    source_groups: tuple[EvidenceGroup, ...] = Field(default=(), max_length=32)
    transformation: Literal[TransformationDisposition.SOURCE_EVIDENCE_UNCHANGED] = (
        TransformationDisposition.SOURCE_EVIDENCE_UNCHANGED
    )

    @field_validator("schema_version", "declared_annotation_count", mode="before")
    @classmethod
    def _require_exact_integers(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("curation record integers must be exact")
        return value

    @field_validator(
        "direct_standard_yolo_export_allowed",
        "publisher_partition_is_final_split",
        "unresolved_similarity",
        mode="before",
    )
    @classmethod
    def _require_exact_flags(cls, value: object) -> object:
        if type(value) is not bool:
            raise ValueError("curation record flags must be booleans")
        return value

    @field_validator(
        "source_labels",
        "mapped_positive_counts",
        "annotation_flags",
        "unsupported_fields",
        "source_groups",
        mode="before",
    )
    @classmethod
    def _revalidate_nested_sequences(cls, value: object) -> object:
        if isinstance(value, tuple | list):
            return tuple(
                item.model_dump(mode="python") if isinstance(item, ContractModel) else item
                for item in value
            )
        return value

    @field_validator("reason_codes", "source_issue_codes")
    @classmethod
    def _sort_unique_tokens(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        ordered = tuple(sorted(values))
        if len(set(ordered)) != len(ordered):
            raise ValueError("curation record tokens must be unique")
        return ordered

    @field_validator("source_labels")
    @classmethod
    def _sort_source_labels(
        cls, values: tuple[SourceLabelDisposition, ...]
    ) -> tuple[SourceLabelDisposition, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.source_label.encode("utf-8")))
        if len({item.source_label for item in ordered}) != len(ordered):
            raise ValueError("source label entries must be unique")
        return ordered

    @field_validator("mapped_positive_counts")
    @classmethod
    def _sort_positive_counts(
        cls, values: tuple[CanonicalPositiveCount, ...]
    ) -> tuple[CanonicalPositiveCount, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.canonical_class_id.value))
        if len({item.canonical_class_id for item in ordered}) != len(ordered):
            raise ValueError("canonical positive counts must be unique")
        return ordered

    @field_validator("annotation_flags", "unsupported_fields")
    @classmethod
    def _sort_named_counts(cls, values: tuple[NamedCount, ...]) -> tuple[NamedCount, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.name))
        if len({item.name for item in ordered}) != len(ordered):
            raise ValueError("named counts must be unique")
        return ordered

    @field_validator("source_groups")
    @classmethod
    def _sort_groups(cls, values: tuple[EvidenceGroup, ...]) -> tuple[EvidenceGroup, ...]:
        ordered = tuple(sorted(values, key=lambda item: (item.method, item.key_sha256)))
        if len({(item.method, item.key_sha256) for item in ordered}) != len(ordered):
            raise ValueError("source groups must be unique")
        return ordered

    @model_validator(mode="after")
    def _validate_semantics(self) -> CurationRecordV1:
        expected_record_id = curation_record_id(self.source_id, self.source_sample_id)
        if not hmac.compare_digest(self.record_id, expected_record_id):
            raise ValueError("curation record identity is invalid")
        if sum(item.count for item in self.source_labels) != self.declared_annotation_count:
            raise ValueError("source label counts do not reconcile")
        expected_positive = Counter[CanonicalClass]()
        for item in self.source_labels:
            if item.use is SourceClassUse.POSITIVE_BOX_ONLY:
                assert item.canonical_class_id is not None
                expected_positive[item.canonical_class_id] += item.count
        if {item.canonical_class_id: item.count for item in self.mapped_positive_counts} != dict(
            expected_positive
        ):
            raise ValueError("mapped positive counts do not reconcile")
        has_media = self.record_state is not RecordState.UNREFERENCED_LABEL_NO_MEDIA
        has_annotation = self.record_state is not RecordState.UNREFERENCED_MEDIA
        dependency_fields = (
            self.media_sha256,
            self.dependency_global_sample_id,
            self.dependency_component_id,
        )
        if has_media:
            if any(item is None for item in dependency_fields):
                raise ValueError("media records require dependency lineage")
            assert self.dependency_global_sample_id is not None
            if self.dependency_global_sample_id != dependency_global_sample_id(
                self.source_id, self.source_sample_id
            ):
                raise ValueError("dependency global sample identity is invalid")
        elif any(item is not None for item in dependency_fields) or self.source_groups:
            raise ValueError("label-only records cannot claim media dependency lineage")
        if has_annotation:
            if self.annotation_sha256 is None or self.publisher_partition is None:
                raise ValueError("annotation records require annotation lineage")
        elif (
            self.annotation_sha256 is not None
            or self.publisher_partition is not None
            or self.source_labels
            or self.mapped_positive_counts
            or self.declared_annotation_count != 0
            or self.source_issue_codes
            or self.annotation_flags
            or self.unsupported_fields
        ):
            raise ValueError("unreferenced media cannot claim annotation evidence")
        if (self.ambiguity_cluster_id is not None) != self.unresolved_similarity:
            raise ValueError("unresolved similarity state is inconsistent")
        if self.ambiguity_cluster_id is not None and self.dependency_component_id is None:
            raise ValueError("similarity clusters require dependency components")
        if self.outcome is CurationOutcome.CANDIDATE and not self.mapped_positive_counts:
            raise ValueError("candidate records require mapped positive evidence")
        if self.outcome is CurationOutcome.GAP and not any(
            item.use is SourceClassUse.BLOCKING_MAPPING_GAP or item.use is None
            for item in self.source_labels
        ):
            raise ValueError("gap records require a visible mapping gap")
        return self

    def canonical_bytes(self) -> bytes:
        validated = type(self).model_validate(self.model_dump(mode="python"))
        return canonical_bytes(
            cast(JsonValue, validated.model_dump(mode="json")),
            max_bytes=MAX_CURATION_LINE_BYTES,
        )


class CurationBindingsV1(ContractModel):
    policy_sha256: Sha256Digest
    characterization_report_sha256: Sha256Digest
    characterization_detail_sha256: Sha256Digest
    dependency_report_sha256: Sha256Digest
    dependency_detail_sha256: Sha256Digest
    runner_bundle_sha256: Sha256Digest

    @model_validator(mode="after")
    def _validate_current(self) -> CurationBindingsV1:
        expected = (
            current_source_aware_curation_policy_sha256(),
            P4_010B_CHARACTERIZATION_REPORT_SHA256,
            P4_010B_CHARACTERIZATION_DETAIL_SHA256,
            P4_011A_DEPENDENCY_REPORT_SHA256,
            P4_011A_DEPENDENCY_DETAIL_SHA256,
        )
        actual = (
            self.policy_sha256,
            self.characterization_report_sha256,
            self.characterization_detail_sha256,
            self.dependency_report_sha256,
            self.dependency_detail_sha256,
        )
        if actual != expected:
            raise ValueError("curation bindings do not match current admitted evidence")
        return self


class ProtectedArtifactIdentity(ContractModel):
    sha256: Sha256Digest
    byte_size: PositiveCount
    row_count: NonNegativeCount

    @field_validator("byte_size", "row_count", mode="before")
    @classmethod
    def _require_exact_counts(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("protected artifact counts must be exact integers")
        return value


class SourceOutcomeSummary(ContractModel):
    source_id: SafeToken
    total_records: PositiveCount
    media_records: NonNegativeCount
    annotation_only_records: NonNegativeCount
    outcome_counts: tuple[NamedCount, ...] = Field(min_length=1, max_length=4)

    @field_validator("total_records", "media_records", "annotation_only_records", mode="before")
    @classmethod
    def _require_exact_counts(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("source summary counts must be exact integers")
        return value

    @field_validator("outcome_counts", mode="before")
    @classmethod
    def _revalidate_counts(cls, value: object) -> object:
        if isinstance(value, tuple | list):
            return tuple(
                item.model_dump(mode="python") if isinstance(item, ContractModel) else item
                for item in value
            )
        return value

    @field_validator("outcome_counts")
    @classmethod
    def _sort_counts(cls, values: tuple[NamedCount, ...]) -> tuple[NamedCount, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.name))
        if len({item.name for item in ordered}) != len(ordered):
            raise ValueError("source outcome counts must be unique")
        return ordered

    @model_validator(mode="after")
    def _validate_totals(self) -> SourceOutcomeSummary:
        if self.media_records + self.annotation_only_records != self.total_records:
            raise ValueError("source record kinds do not reconcile")
        if sum(item.count for item in self.outcome_counts) != self.total_records:
            raise ValueError("source outcomes do not reconcile")
        return self


class CurationManifestReportV1(ContractModel):
    schema_version: Literal[1] = 1
    command_id: Literal["phase4-source-aware-curation"] = "phase4-source-aware-curation"
    authorization_reference: Literal["p4-012d"] = "p4-012d"
    outcome: Literal["COMPLETE"] = "COMPLETE"
    bindings: CurationBindingsV1
    total_records: PositiveCount
    media_records: PositiveCount
    annotation_only_records: PositiveCount
    unresolved_similarity_records: NonNegativeCount
    unresolved_similarity_relationships: NonNegativeCount
    source_summaries: tuple[SourceOutcomeSummary, ...] = Field(min_length=3, max_length=3)
    outcome_counts: tuple[NamedCount, ...] = Field(min_length=1, max_length=4)
    reason_counts: tuple[NamedCount, ...] = Field(min_length=1, max_length=64)
    canonical_positive_counts: tuple[NamedCount, ...] = Field(max_length=32)
    candidates: ProtectedArtifactIdentity
    dispositions: ProtectedArtifactIdentity
    unresolved_similarity: ProtectedArtifactIdentity
    training_authorized: Literal[False] = False

    @field_validator(
        "schema_version",
        "total_records",
        "media_records",
        "annotation_only_records",
        "unresolved_similarity_records",
        "unresolved_similarity_relationships",
        mode="before",
    )
    @classmethod
    def _require_exact_integers(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("curation report counts must be exact integers")
        return value

    @field_validator("training_authorized", mode="before")
    @classmethod
    def _require_exact_training_flag(cls, value: object) -> object:
        if type(value) is not bool:
            raise ValueError("training authorization flag must be a boolean")
        return value

    @field_validator(
        "bindings",
        "candidates",
        "dispositions",
        "unresolved_similarity",
        mode="before",
    )
    @classmethod
    def _revalidate_nested_models(cls, value: object) -> object:
        if isinstance(value, ContractModel):
            return value.model_dump(mode="python")
        return value

    @field_validator(
        "source_summaries",
        "outcome_counts",
        "reason_counts",
        "canonical_positive_counts",
        mode="before",
    )
    @classmethod
    def _revalidate_nested_sequences(cls, value: object) -> object:
        if isinstance(value, tuple | list):
            return tuple(
                item.model_dump(mode="python") if isinstance(item, ContractModel) else item
                for item in value
            )
        return value

    @field_validator("source_summaries")
    @classmethod
    def _sort_sources(
        cls, values: tuple[SourceOutcomeSummary, ...]
    ) -> tuple[SourceOutcomeSummary, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.source_id))
        if tuple(item.source_id for item in ordered) != _CURRENT_SOURCE_IDS:
            raise ValueError("curation report requires every current source exactly once")
        return ordered

    @field_validator("outcome_counts", "reason_counts", "canonical_positive_counts")
    @classmethod
    def _sort_named_counts(cls, values: tuple[NamedCount, ...]) -> tuple[NamedCount, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.name))
        if len({item.name for item in ordered}) != len(ordered):
            raise ValueError("curation report named counts must be unique")
        return ordered

    @model_validator(mode="after")
    def _validate_totals(self) -> CurationManifestReportV1:
        if self.media_records + self.annotation_only_records != self.total_records:
            raise ValueError("curation record kinds do not reconcile")
        if sum(item.total_records for item in self.source_summaries) != self.total_records:
            raise ValueError("source summaries do not reconcile")
        if sum(item.count for item in self.outcome_counts) != self.total_records:
            raise ValueError("curation outcomes do not reconcile")
        by_outcome = {item.name: item.count for item in self.outcome_counts}
        if self.candidates.row_count != by_outcome.get(CurationOutcome.CANDIDATE.value, 0):
            raise ValueError("candidate artifact count does not reconcile")
        if self.dispositions.row_count != self.total_records - self.candidates.row_count:
            raise ValueError("disposition artifact count does not reconcile")
        if self.unresolved_similarity.row_count != self.unresolved_similarity_relationships:
            raise ValueError("similarity artifact count does not reconcile")
        return self

    def canonical_bytes(self) -> bytes:
        validated = type(self).model_validate(self.model_dump(mode="python"))
        return canonical_bytes(
            cast(JsonValue, validated.model_dump(mode="json")),
            max_bytes=256 * 1024,
        )

    @property
    def content_digest(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()

    @classmethod
    def from_json(cls, raw: bytes | str) -> CurationManifestReportV1:
        value = parse_json_strict(raw, max_bytes=256 * 1024)
        if not isinstance(value, dict) or type(value.get("schema_version")) is not int:
            raise ValueError("curation report version is invalid")
        return cls.model_validate(value)


class CurationShardHeaderV1(ContractModel):
    schema_version: Literal[1] = 1
    record_type: Literal["header"] = "header"
    artifact_kind: Literal[CurationArtifactKind.SOURCE_SHARD] = CurationArtifactKind.SOURCE_SHARD
    source_id: SafeToken
    bindings: CurationBindingsV1

    @field_validator("schema_version", mode="before")
    @classmethod
    def _require_exact_version(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("source shard version must be an exact integer")
        return value

    @field_validator("bindings", mode="before")
    @classmethod
    def _revalidate_bindings(cls, value: object) -> object:
        if isinstance(value, ContractModel):
            return value.model_dump(mode="python")
        return value


class CurationShardFooterV1(ContractModel):
    schema_version: Literal[1] = 1
    record_type: Literal["footer"] = "footer"
    source_id: SafeToken
    record_count: PositiveCount
    record_payload_sha256: Sha256Digest

    @field_validator("schema_version", "record_count", mode="before")
    @classmethod
    def _require_exact_integers(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("source shard counts must be exact integers")
        return value


class UnresolvedSimilarityRelationshipV1(ContractModel):
    schema_version: Literal[1] = 1
    relationship_id: SafeToken
    sample_ids: tuple[SampleId, SampleId]
    component_ids: tuple[ComponentId, ComponentId]
    ambiguity_cluster_id: AmbiguityClusterId
    confidence: Literal["AMBIGUOUS"] = "AMBIGUOUS"
    disposition: Literal["P4_012_REVIEW"] = "P4_012_REVIEW"
    fingerprint_hamming: NonNegativeCount
    thumbnail_l1: NonNegativeCount

    @field_validator("schema_version", "fingerprint_hamming", "thumbnail_l1", mode="before")
    @classmethod
    def _require_exact_integers(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("similarity relationship integers must be exact")
        return value

    @field_validator("sample_ids", "component_ids")
    @classmethod
    def _sort_pair(cls, values: tuple[str, str]) -> tuple[str, str]:
        if values[0] == values[1]:
            raise ValueError("similarity relationship endpoints must differ")
        return cast(tuple[str, str], tuple(sorted(values)))

    @model_validator(mode="after")
    def _validate_identity(self) -> UnresolvedSimilarityRelationshipV1:
        expected = (
            "relationship-"
            + hashlib.sha256(
                b"\x00".join(item.encode("ascii") for item in self.sample_ids)
            ).hexdigest()
        )
        if not hmac.compare_digest(self.relationship_id, expected):
            raise ValueError("similarity relationship identity is invalid")
        return self

    def canonical_bytes(self) -> bytes:
        validated = type(self).model_validate(self.model_dump(mode="python"))
        return canonical_bytes(
            cast(JsonValue, validated.model_dump(mode="json")),
            max_bytes=MAX_CURATION_LINE_BYTES,
        )


@dataclass(frozen=True, slots=True)
class CharacterizationRecord:
    source_id: str
    sample_id: str
    state: RecordState
    partition: str | None
    labels: tuple[tuple[str, int], ...]
    declared_annotation_count: int
    media_sha256: str | None
    annotation_sha256: str | None
    groups: tuple[tuple[str, str], ...]
    issue_codes: tuple[str, ...]
    flags: tuple[tuple[str, int], ...]
    unsupported_fields: tuple[tuple[str, int], ...]


@dataclass(frozen=True, slots=True)
class DependencySample:
    source_id: str
    source_sample_id: str
    global_sample_id: str
    annotation_state: str
    partition: str
    media_sha256: str
    groups: tuple[tuple[str, str], ...]


@dataclass(frozen=True, slots=True)
class SimilarityRelationship:
    sample_ids: tuple[str, str]
    fingerprint_hamming: int
    thumbnail_l1: int


@dataclass(frozen=True, slots=True)
class DependencyIndex:
    samples: dict[tuple[str, str], DependencySample]
    component_by_global_id: dict[str, str]
    ambiguity_cluster_by_global_id: dict[str, str]
    relationships: tuple[SimilarityRelationship, ...]


@dataclass(frozen=True, slots=True)
class SourceShardArtifact:
    bindings: CurationBindingsV1
    source_id: str
    records: tuple[CurationRecordV1, ...]
    payload: bytes

    @property
    def content_digest(self) -> str:
        return hashlib.sha256(self.payload).hexdigest()


@dataclass(frozen=True, slots=True)
class CurationBundleArtifacts:
    report: CurationManifestReportV1
    candidate_manifest: bytes
    disposition_manifest: bytes
    unresolved_similarity_manifest: bytes


@dataclass(frozen=True, slots=True)
class CurationPersistence:
    report_path: Path
    candidate_path: Path
    disposition_path: Path
    unresolved_similarity_path: Path


@dataclass(frozen=True, slots=True)
class LoadedCurationEvidence:
    characterization_report: DataCharacterizationReportV1
    dependency_report: DataDependencyReportV1
    records: tuple[CharacterizationRecord, ...]
    dependency: DependencyIndex


@dataclass(frozen=True, slots=True)
class SourceShardPersistence:
    path: Path
    source_id: str
    sha256: str
    byte_size: int
    record_count: int


class _UnionFind:
    def __init__(self, identities: tuple[str, ...]) -> None:
        self.parent = {item: item for item in identities}

    def find(self, item: str) -> str:
        root = item
        while self.parent[root] != root:
            root = self.parent[root]
        while self.parent[item] != item:
            parent = self.parent[item]
            self.parent[item] = root
            item = parent
        return root

    def union(self, left: str, right: str) -> None:
        left_root, right_root = self.find(left), self.find(right)
        if left_root == right_root:
            return
        low, high = sorted((left_root, right_root))
        self.parent[high] = low


def curation_record_id(source_id: str, source_sample_id: str) -> str:
    digest = hashlib.sha256(f"p4-012d\x00{source_id}\x00{source_sample_id}".encode()).hexdigest()
    return f"curation-{digest}"


def dependency_global_sample_id(source_id: str, source_sample_id: str) -> str:
    digest = hashlib.sha256(f"p4-011a\x00{source_id}\x00{source_sample_id}".encode()).hexdigest()
    return f"sample-{digest}"


def _component_id(members: tuple[str, ...]) -> str:
    digest = hashlib.sha256(b"\x00".join(item.encode("ascii") for item in members)).hexdigest()
    return f"component-{digest}"


def _ambiguity_cluster_id(components: tuple[str, ...]) -> str:
    digest = hashlib.sha256(b"\x00".join(item.encode("ascii") for item in components)).hexdigest()
    return f"ambiguity-{digest}"


def current_curation_bindings(runner_bundle_sha256: str) -> CurationBindingsV1:
    return CurationBindingsV1(
        policy_sha256=current_source_aware_curation_policy_sha256(),
        characterization_report_sha256=P4_010B_CHARACTERIZATION_REPORT_SHA256,
        characterization_detail_sha256=P4_010B_CHARACTERIZATION_DETAIL_SHA256,
        dependency_report_sha256=P4_011A_DEPENDENCY_REPORT_SHA256,
        dependency_detail_sha256=P4_011A_DEPENDENCY_DETAIL_SHA256,
        runner_bundle_sha256=runner_bundle_sha256,
    )


def current_curation_source_ids() -> tuple[str, ...]:
    """Return the exact closed source universe governed by P4-012D."""

    return _CURRENT_SOURCE_IDS


def curation_runner_digest(repository_root: Path) -> str:
    """Bind a shard run to exact source, lock, interpreter, and runtime versions."""

    if not repository_root.is_absolute() or repository_root.is_symlink():
        raise CurationManifestError("curation repository root is invalid")
    try:
        root = repository_root.resolve(strict=True)
    except OSError as error:
        raise CurationManifestError("curation repository root is unavailable") from error
    if root != repository_root or not root.is_dir():
        raise CurationManifestError("curation repository root is not canonical")
    interpreter = Path(sys.executable).resolve(strict=True)
    interpreter_bytes = read_bounded_source_bytes(interpreter, maximum_bytes=64 * 1024 * 1024)
    runtime: JsonValue = {
        "byteorder": sys.byteorder,
        "dependency-versions": [
            {"name": name, "version": importlib.metadata.version(name)}
            for name in _CURATION_RUNNER_DISTRIBUTIONS
        ],
        "implementation": sys.implementation.name,
        "implementation-cache-tag": sys.implementation.cache_tag or "none",
        "machine": platform.machine(),
        "python-executable-sha256": hashlib.sha256(interpreter_bytes).hexdigest(),
        "python-version": [sys.version_info.major, sys.version_info.minor, sys.version_info.micro],
        "system": platform.system(),
    }
    digest = hashlib.sha256()
    runtime_bytes = canonical_bytes(runtime, max_bytes=16 * 1024)
    digest.update(len(runtime_bytes).to_bytes(8, "big"))
    digest.update(runtime_bytes)
    for relative in _CURATION_RUNNER_SOURCE_PATHS:
        path = root.joinpath(*relative.parts)
        try:
            resolved = path.resolve(strict=True)
            value = path.stat(follow_symlinks=False)
        except OSError as error:
            raise CurationManifestError("curation runner source is unavailable") from error
        if (
            resolved != path
            or path.is_symlink()
            or not stat.S_ISREG(value.st_mode)
            or value.st_uid != os.getuid()
            or value.st_mode & 0o022
            or value.st_nlink != 1
            or not 0 <= value.st_size <= 4 * 1024 * 1024
        ):
            raise CurationManifestError("curation runner source is unsafe")
        content = read_bounded_source_bytes(path, maximum_bytes=4 * 1024 * 1024)
        encoded = relative.as_posix().encode("utf-8")
        digest.update(len(encoded).to_bytes(4, "big"))
        digest.update(encoded)
        digest.update(len(content).to_bytes(8, "big"))
        digest.update(content)
    return digest.hexdigest()


def curation_module_provenance_is_exact(repository_root: Path) -> bool:
    """Prove loaded project modules came from the source bytes bound by the runner."""

    observed: dict[str, tuple[PurePosixPath, str]] = {}
    allowed = set(_CURATION_RUNNER_SOURCE_PATHS)
    for module_name in sorted(sys.modules):
        if not (
            module_name in {"warehouse_vpc", "warehouse_vpc.contracts", "warehouse_vpc.modeling"}
            or module_name.startswith(("warehouse_vpc.contracts.", "warehouse_vpc.modeling."))
        ):
            continue
        module = sys.modules[module_name]
        loader = getattr(module, "__loader__", None)
        module_file = getattr(module, "__file__", None)
        loaded_sha256 = getattr(loader, "warehouse_vpc_source_sha256", None)
        if (
            getattr(loader, "warehouse_vpc_source_only", False) is not True
            or not isinstance(module_file, str)
            or not isinstance(loaded_sha256, str)
        ):
            return False
        try:
            path = Path(module_file).resolve(strict=True)
            relative = PurePosixPath(path.relative_to(repository_root).as_posix())
            if relative not in allowed:
                return False
            current = read_bounded_source_bytes(path, maximum_bytes=4 * 1024 * 1024)
        except (OSError, ValueError):
            return False
        if not hmac.compare_digest(hashlib.sha256(current).hexdigest(), loaded_sha256):
            return False
        observed[module_name] = (relative, loaded_sha256)
    return all(
        observed.get(name, (None, None))[0] == relative
        for name, relative in _CURATION_REQUIRED_MODULE_PATHS.items()
    )


def _canonical_jsonl_line(value: JsonValue) -> bytes:
    return canonical_bytes(value, max_bytes=MAX_CURATION_LINE_BYTES) + b"\n"


def _strict_jsonl_values(raw: bytes, *, maximum_rows: int) -> tuple[dict[str, JsonValue], ...]:
    if not raw or len(raw) > MAX_FINAL_MANIFEST_BYTES or not raw.endswith(b"\n"):
        raise CurationManifestError("protected JSONL framing is invalid")
    lines = raw.splitlines(keepends=True)
    if not lines or len(lines) > maximum_rows:
        raise CurationManifestError("protected JSONL row bound is invalid")
    values: list[dict[str, JsonValue]] = []
    for line in lines:
        if len(line) > MAX_CURATION_LINE_BYTES:
            raise CurationManifestError("protected JSONL line bound is exceeded")
        payload = line[:-1]
        value = parse_json_strict(payload, max_bytes=MAX_CURATION_LINE_BYTES)
        if not isinstance(value, dict) or _canonical_jsonl_line(value) != line:
            raise CurationManifestError("protected JSONL row is not canonical")
        values.append(value)
    return tuple(values)


def _strict_jsonl_row(line: bytes) -> dict[str, JsonValue]:
    if not line.endswith(b"\n") or len(line) > MAX_CURATION_LINE_BYTES:
        raise CurationManifestError("protected JSONL line framing is invalid")
    payload = line[:-1]
    value = parse_json_strict(payload, max_bytes=MAX_CURATION_LINE_BYTES)
    if not isinstance(value, dict) or _canonical_jsonl_line(value) != line:
        raise CurationManifestError("protected JSONL row is not canonical")
    return value


def _exact_keys(value: dict[str, JsonValue], expected: frozenset[str], *, label: str) -> None:
    if set(value) != expected:
        raise CurationManifestError(f"{label} fields are invalid")


def _text(value: object, *, label: str) -> str:
    if not isinstance(value, str) or not value:
        raise CurationManifestError(f"{label} must be non-empty text")
    return value


def _integer(value: object, *, label: str, maximum: int = (2**53) - 1) -> int:
    if type(value) is not int or not 0 <= value <= maximum:
        raise CurationManifestError(f"{label} must be a bounded exact integer")
    return value


def _digest(value: object, *, label: str) -> str:
    text = _text(value, label=label)
    if len(text) != 64:
        raise CurationManifestError(f"{label} is not a SHA-256 digest")
    try:
        bytes.fromhex(text)
    except ValueError as error:
        raise CurationManifestError(f"{label} is not a SHA-256 digest") from error
    return text


def _sample_id(value: object, *, label: str) -> str:
    text = _text(value, label=label)
    if len(text) != 71 or not text.startswith("sample-"):
        raise CurationManifestError(f"{label} is invalid")
    _digest(text[7:], label=label)
    return text


def _named_count_rows(value: object, *, label: str) -> tuple[tuple[str, int], ...]:
    if not isinstance(value, list) or len(value) > 64:
        raise CurationManifestError(f"{label} must be a bounded list")
    rows: list[tuple[str, int]] = []
    for item in value:
        if not isinstance(item, dict):
            raise CurationManifestError(f"{label} row is invalid")
        _exact_keys(item, frozenset({"count", "name"}), label=label)
        rows.append(
            (
                _text(item["name"], label=f"{label} name"),
                _integer(item["count"], label=f"{label} count"),
            )
        )
    if rows != sorted(rows, key=lambda item: item[0].encode("utf-8")):
        raise CurationManifestError(f"{label} rows are not canonically ordered")
    if len({name for name, _ in rows}) != len(rows):
        raise CurationManifestError(f"{label} rows are duplicated")
    return tuple(rows)


def _groups(value: object, *, label: str) -> tuple[tuple[str, str], ...]:
    if not isinstance(value, list) or len(value) > 32:
        raise CurationManifestError(f"{label} must be a bounded list")
    rows: list[tuple[str, str]] = []
    for item in value:
        if not isinstance(item, dict):
            raise CurationManifestError(f"{label} row is invalid")
        _exact_keys(item, frozenset({"key_sha256", "method"}), label=label)
        rows.append(
            (
                _text(item["method"], label=f"{label} method"),
                _digest(item["key_sha256"], label=f"{label} key"),
            )
        )
    if len(set(rows)) != len(rows):
        raise CurationManifestError(f"{label} rows are duplicated")
    return tuple(sorted(rows))


def _issues(value: object, *, label: str) -> tuple[str, ...]:
    if not isinstance(value, list) or len(value) > 64:
        raise CurationManifestError(f"{label} must be a bounded list")
    rows = tuple(_text(item, label=label) for item in value)
    if rows != tuple(sorted(rows)) or len(set(rows)) != len(rows):
        raise CurationManifestError(f"{label} must be sorted and unique")
    return rows


_REFERENCED_KEYS = frozenset(
    {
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
)
_MEDIA_ONLY_KEYS = frozenset(
    {
        "annotation_state",
        "groups",
        "height",
        "media_byte_size",
        "media_sha256",
        "sample_id",
        "source_id",
        "width",
    }
)
_LABEL_ONLY_KEYS = frozenset(
    {
        "annotation_sha256",
        "annotation_state",
        "declared_annotation_count",
        "issues",
        "labels",
        "partition",
        "sample_id",
        "source_id",
    }
)


def parse_characterization_detail(raw: bytes) -> tuple[CharacterizationRecord, ...]:
    """Strictly parse the closed P4-010B record universe without reading media."""

    values = _strict_jsonl_values(raw, maximum_rows=MAX_CURATION_RECORDS)
    records: list[CharacterizationRecord] = []
    identities: set[tuple[str, str]] = set()
    for value in values:
        source_id = _text(value.get("source_id"), label="characterization source")
        sample_id = _sample_id(value.get("sample_id"), label="characterization sample")
        if source_id not in _CURRENT_SOURCE_IDS or (source_id, sample_id) in identities:
            raise CurationManifestError("characterization identity is unknown or duplicated")
        identities.add((source_id, sample_id))
        annotation_state = value.get("annotation_state")
        if annotation_state == "REFERENCED":
            _exact_keys(value, _REFERENCED_KEYS, label="referenced characterization row")
            accepted = value["adapter_accepted"]
            if type(accepted) is not bool:
                raise CurationManifestError("adapter acceptance must be a boolean")
            labels = _named_count_rows(value["labels"], label="characterization labels")
            declared = _integer(
                value["declared_annotation_count"], label="declared annotation count"
            )
            valid = _integer(value["valid_box_count"], label="valid box count")
            if (
                sum(count for _, count in labels) != declared
                or valid > declared
                or (accepted and valid != declared)
            ):
                raise CurationManifestError("characterization annotation counts do not reconcile")
            width = _integer(value["width"], label="media width", maximum=32_768)
            height = _integer(value["height"], label="media height", maximum=32_768)
            media_byte_size = _integer(value["media_byte_size"], label="media byte size")
            if min(width, height, media_byte_size) < 1:
                raise CurationManifestError("characterization media facts must be positive")
            record = CharacterizationRecord(
                source_id=source_id,
                sample_id=sample_id,
                state=(
                    RecordState.REFERENCED_ADAPTER_ACCEPTED
                    if accepted
                    else RecordState.ADAPTER_REJECTED
                ),
                partition=_text(value["partition"], label="publisher partition"),
                labels=labels,
                declared_annotation_count=declared,
                media_sha256=_digest(value["media_sha256"], label="media digest"),
                annotation_sha256=_digest(value["annotation_sha256"], label="annotation digest"),
                groups=_groups(value["groups"], label="characterization groups"),
                issue_codes=_issues(value["issues"], label="characterization issues"),
                flags=_named_count_rows(value["flags"], label="annotation flags"),
                unsupported_fields=_named_count_rows(
                    value["unsupported_fields"], label="unsupported fields"
                ),
            )
        elif annotation_state == "UNREFERENCED":
            _exact_keys(value, _MEDIA_ONLY_KEYS, label="unreferenced media row")
            width = _integer(value["width"], label="media width", maximum=32_768)
            height = _integer(value["height"], label="media height", maximum=32_768)
            media_byte_size = _integer(value["media_byte_size"], label="media byte size")
            if min(width, height, media_byte_size) < 1:
                raise CurationManifestError("characterization media facts must be positive")
            record = CharacterizationRecord(
                source_id=source_id,
                sample_id=sample_id,
                state=RecordState.UNREFERENCED_MEDIA,
                partition=None,
                labels=(),
                declared_annotation_count=0,
                media_sha256=_digest(value["media_sha256"], label="media digest"),
                annotation_sha256=None,
                groups=_groups(value["groups"], label="characterization groups"),
                issue_codes=(),
                flags=(),
                unsupported_fields=(),
            )
        elif annotation_state == "UNREFERENCED_LABEL_NO_MEDIA":
            _exact_keys(value, _LABEL_ONLY_KEYS, label="unreferenced annotation row")
            if source_id != "construction-ppe":
                raise CurationManifestError(
                    "label-only characterization source is not currently admitted"
                )
            labels = _named_count_rows(value["labels"], label="characterization labels")
            declared = _integer(
                value["declared_annotation_count"], label="declared annotation count"
            )
            if sum(count for _, count in labels) != declared:
                raise CurationManifestError("label-only annotation counts do not reconcile")
            record = CharacterizationRecord(
                source_id=source_id,
                sample_id=sample_id,
                state=RecordState.UNREFERENCED_LABEL_NO_MEDIA,
                partition=_text(value["partition"], label="publisher partition"),
                labels=labels,
                declared_annotation_count=declared,
                media_sha256=None,
                annotation_sha256=_digest(value["annotation_sha256"], label="annotation digest"),
                groups=(),
                issue_codes=_issues(value["issues"], label="characterization issues"),
                flags=(),
                unsupported_fields=(),
            )
        else:
            raise CurationManifestError("characterization annotation state is invalid")
        records.append(record)
    return tuple(sorted(records, key=lambda item: (item.source_id, item.sample_id)))


_DEPENDENCY_HEADER_KEYS = frozenset(
    {
        "characterization_detail_sha256",
        "characterization_report_sha256",
        "policy_sha256",
        "record_type",
        "runner_bundle_sha256",
        "schema_version",
    }
)
_DEPENDENCY_SAMPLE_KEYS = frozenset(
    {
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
    }
)
_DEPENDENCY_RELATIONSHIP_KEYS = frozenset(
    {
        "confidence",
        "disposition",
        "fingerprint_hamming",
        "record_type",
        "sample_ids",
        "thumbnail_l1",
    }
)
_DEPENDENCY_MEMBERSHIP_KEYS = frozenset({"component_id", "global_sample_id", "record_type"})
_DEPENDENCY_FOOTER_KEYS = frozenset(
    {"candidate_pairs", "component_pairs", "index_comparisons", "media_scanned", "record_type"}
)
_ORIENTATION_KEYS = frozenset({"dhash_hex", "phash_hex", "thumbnail_hex"})


def _hex(value: object, *, label: str, bytes_length: int) -> str:
    text = _text(value, label=label)
    if len(text) != bytes_length * 2:
        raise CurationManifestError(f"{label} has an invalid length")
    try:
        bytes.fromhex(text)
    except ValueError as error:
        raise CurationManifestError(f"{label} is not hexadecimal") from error
    if text != text.lower():
        raise CurationManifestError(f"{label} must use canonical lowercase hexadecimal")
    return text


def parse_dependency_detail(raw: bytes) -> DependencyIndex:
    """Strictly parse P4-011A lineage and preserve every ambiguous relationship."""

    if not raw or len(raw) > MAX_FINAL_MANIFEST_BYTES or not raw.endswith(b"\n"):
        raise CurationManifestError("dependency detail is incomplete")
    stream = io.BytesIO(raw)
    header = _strict_jsonl_row(stream.readline())
    _exact_keys(header, _DEPENDENCY_HEADER_KEYS, label="dependency header")
    if header["record_type"] != "header":
        raise CurationManifestError("dependency detail framing is invalid")
    if _integer(header["schema_version"], label="dependency schema version") != 1:
        raise CurationManifestError("dependency schema version is unsupported")
    for key in (
        "characterization_detail_sha256",
        "characterization_report_sha256",
        "policy_sha256",
        "runner_bundle_sha256",
    ):
        _digest(header[key], label=f"dependency header {key}")

    samples: dict[tuple[str, str], DependencySample] = {}
    global_ids: set[str] = set()
    memberships: dict[str, str] = {}
    relationships: list[SimilarityRelationship] = []
    relationship_ids: set[tuple[str, str]] = set()
    footer: dict[str, JsonValue] | None = None
    row_count = 1
    for line in stream:
        row_count += 1
        if row_count > MAX_CURATION_RELATIONSHIPS + 100_000:
            raise CurationManifestError("dependency detail row bound is exceeded")
        value = _strict_jsonl_row(line)
        record_type = value.get("record_type")
        if record_type == "footer":
            if footer is not None or stream.read(1):
                raise CurationManifestError("dependency footer is not final")
            footer = value
            break
        if record_type == "sample":
            _exact_keys(value, _DEPENDENCY_SAMPLE_KEYS, label="dependency sample")
            source_id = _text(value["source_id"], label="dependency source")
            source_sample_id = _sample_id(
                value["source_sample_id"], label="dependency source sample"
            )
            global_id = _sample_id(value["global_sample_id"], label="dependency global sample")
            if (
                source_id not in _CURRENT_SOURCE_IDS
                or (source_id, source_sample_id) in samples
                or global_id in global_ids
                or global_id != dependency_global_sample_id(source_id, source_sample_id)
            ):
                raise CurationManifestError("dependency sample identity is invalid or duplicated")
            annotation_state = _text(value["annotation_state"], label="dependency annotation state")
            if annotation_state not in {"REFERENCED", "UNREFERENCED"}:
                raise CurationManifestError("dependency annotation state is invalid")
            variants = value["orientation_variants"]
            if not isinstance(variants, list) or not 1 <= len(variants) <= 2:
                raise CurationManifestError("dependency orientation variants are invalid")
            observed_variants: list[tuple[str, str, str]] = []
            for variant in variants:
                if not isinstance(variant, dict):
                    raise CurationManifestError("dependency orientation variant is invalid")
                _exact_keys(variant, _ORIENTATION_KEYS, label="dependency orientation variant")
                observed_variants.append(
                    (
                        _hex(variant["phash_hex"], label="perceptual hash", bytes_length=8),
                        _hex(variant["dhash_hex"], label="difference hash", bytes_length=8),
                        _hex(variant["thumbnail_hex"], label="thumbnail", bytes_length=256),
                    )
                )
            if observed_variants != sorted(set(observed_variants)):
                raise CurationManifestError("dependency orientation variants are not canonical")
            sample = DependencySample(
                source_id=source_id,
                source_sample_id=source_sample_id,
                global_sample_id=global_id,
                annotation_state=annotation_state,
                partition=_text(value["partition"], label="dependency partition"),
                media_sha256=_digest(value["media_sha256"], label="dependency media digest"),
                groups=_groups(value["groups"], label="dependency groups"),
            )
            samples[(source_id, source_sample_id)] = sample
            global_ids.add(global_id)
            _digest(value["decoded_pixel_sha256"], label="decoded pixel digest")
        elif record_type == "similarity-candidate":
            _exact_keys(value, _DEPENDENCY_RELATIONSHIP_KEYS, label="similarity relationship")
            raw_ids = value["sample_ids"]
            if not isinstance(raw_ids, list) or len(raw_ids) != 2:
                raise CurationManifestError("similarity endpoints are invalid")
            raw_pair = cast(
                tuple[str, str],
                tuple(_sample_id(item, label="similarity endpoint") for item in raw_ids),
            )
            pair = cast(tuple[str, str], tuple(sorted(raw_pair)))
            if pair[0] == pair[1] or pair in relationship_ids:
                raise CurationManifestError("similarity endpoints are invalid or duplicated")
            if value["confidence"] != "AMBIGUOUS" or value["disposition"] != "P4_012_REVIEW":
                raise CurationManifestError("similarity disposition is not unresolved")
            relationships.append(
                SimilarityRelationship(
                    sample_ids=pair,
                    fingerprint_hamming=_integer(
                        value["fingerprint_hamming"],
                        label="similarity fingerprint distance",
                    ),
                    thumbnail_l1=_integer(
                        value["thumbnail_l1"], label="similarity thumbnail distance"
                    ),
                )
            )
            relationship_ids.add(pair)
        elif record_type == "dependency-component-membership":
            _exact_keys(value, _DEPENDENCY_MEMBERSHIP_KEYS, label="dependency membership")
            global_id = _sample_id(value["global_sample_id"], label="dependency membership sample")
            component = _text(value["component_id"], label="dependency component")
            if (
                len(component) != 74
                or not component.startswith("component-")
                or global_id in memberships
            ):
                raise CurationManifestError("dependency membership identity is invalid")
            _digest(component[10:], label="dependency component")
            memberships[global_id] = component
        else:
            raise CurationManifestError("dependency row type is unknown")

    if footer is None:
        raise CurationManifestError("dependency footer is missing")
    _exact_keys(footer, _DEPENDENCY_FOOTER_KEYS, label="dependency footer")

    if global_ids != set(memberships):
        raise CurationManifestError("dependency component membership is incomplete")
    if any(left not in global_ids or right not in global_ids for left, right in relationship_ids):
        raise CurationManifestError("similarity relationship references an unknown sample")
    members_by_component: dict[str, list[str]] = defaultdict(list)
    for global_id, component in memberships.items():
        members_by_component[component].append(global_id)
    for claimed, members in members_by_component.items():
        expected = _component_id(tuple(sorted(members)))
        if not hmac.compare_digest(claimed, expected):
            raise CurationManifestError("dependency component identity is invalid")

    component_pairs = {
        cast(tuple[str, str], tuple(sorted((memberships[left], memberships[right]))))
        for left, right in relationship_ids
    }
    if any(left == right for left, right in component_pairs):
        raise CurationManifestError("unresolved similarity cannot be inside a proven component")
    expected_footer = {
        "candidate_pairs": len(relationships),
        "component_pairs": len(component_pairs),
        "media_scanned": len(samples),
    }
    for key, expected_count in expected_footer.items():
        if _integer(footer[key], label=f"dependency footer {key}") != expected_count:
            raise CurationManifestError("dependency footer counts do not reconcile")
    if _integer(footer["index_comparisons"], label="dependency index comparisons") < len(
        relationships
    ):
        raise CurationManifestError("dependency comparison count is invalid")

    union = _UnionFind(tuple(sorted(members_by_component)))
    for left, right in component_pairs:
        union.union(left, right)
    clusters: dict[str, list[str]] = defaultdict(list)
    involved_components = {item for pair in component_pairs for item in pair}
    for component in sorted(involved_components):
        clusters[union.find(component)].append(component)
    cluster_by_component: dict[str, str] = {}
    for components in clusters.values():
        ordered = tuple(sorted(components))
        if len(ordered) < 2:
            raise CurationManifestError("similarity ambiguity cluster is incomplete")
        cluster_id = _ambiguity_cluster_id(ordered)
        for component in ordered:
            cluster_by_component[component] = cluster_id
    ambiguity_by_global = {
        global_id: cluster_by_component[component]
        for global_id, component in memberships.items()
        if component in cluster_by_component
    }
    return DependencyIndex(
        samples=samples,
        component_by_global_id=memberships,
        ambiguity_cluster_by_global_id=ambiguity_by_global,
        relationships=tuple(sorted(relationships, key=lambda item: item.sample_ids)),
    )


def _source_policy(
    policy: SourceAwareCurationPolicyV1, source_id: str
) -> tuple[dict[str, SourceClassRule], dict[RecordState, RecordStateRule]]:
    source = next((item for item in policy.sources if item.source_id == source_id), None)
    if source is None:
        raise CurationManifestError("curation source has no approved policy")
    return (
        {item.source_label: item for item in source.class_rules},
        {item.state: item for item in source.record_rules},
    )


def _outcome_for(use: RecordUse) -> CurationOutcome:
    if use is RecordUse.CANDIDATE_IF_MAPPED_POSITIVE:
        return CurationOutcome.CANDIDATE
    if use is RecordUse.EXCLUDE:
        return CurationOutcome.EXCLUDED
    if use is RecordUse.QUARANTINE:
        return CurationOutcome.QUARANTINED
    return CurationOutcome.GAP


def _curate_record(
    record: CharacterizationRecord,
    *,
    policy: SourceAwareCurationPolicyV1,
    dependency: DependencyIndex,
) -> CurationRecordV1:
    class_rules, state_rules = _source_policy(policy, record.source_id)
    literal_labels = tuple(name for name, _ in record.labels)
    use = decide_record_use(policy, record.source_id, record.state, literal_labels)
    outcome = _outcome_for(use)

    label_dispositions: list[SourceLabelDisposition] = []
    mapped: Counter[CanonicalClass] = Counter()
    for label, count in record.labels:
        rule = class_rules.get(label)
        if rule is None:
            label_dispositions.append(
                SourceLabelDisposition(
                    source_label=label,
                    count=count,
                    reason_code="unknown-source-label",
                )
            )
            continue
        source_use = rule.use
        canonical_class = rule.canonical_class_id
        label_dispositions.append(
            SourceLabelDisposition(
                source_label=label,
                count=count,
                use=source_use,
                canonical_class_id=canonical_class,
                reason_code=rule.reason_code,
            )
        )
        if source_use is SourceClassUse.POSITIVE_BOX_ONLY:
            assert canonical_class is not None
            mapped[canonical_class] += count

    reason_codes: tuple[str, ...]
    if record.state is not RecordState.REFERENCED_ADAPTER_ACCEPTED:
        reason_codes = (state_rules[record.state].reason_code,)
    elif outcome is CurationOutcome.GAP:
        reasons = {
            item.reason_code
            for item in label_dispositions
            if item.use is SourceClassUse.BLOCKING_MAPPING_GAP or item.use is None
        }
        reason_codes = tuple(sorted(reasons))
    elif outcome is CurationOutcome.EXCLUDED:
        reason_codes = ("no-mapped-positive",)
    else:
        reason_codes = ("positive-only-candidate",)

    dependency_sample: DependencySample | None = None
    component: str | None = None
    ambiguity_cluster: str | None = None
    global_id: str | None = None
    if record.state is not RecordState.UNREFERENCED_LABEL_NO_MEDIA:
        dependency_sample = dependency.samples.get((record.source_id, record.sample_id))
        if dependency_sample is None:
            raise CurationManifestError("media record has no dependency lineage")
        expected_annotation_state = (
            "UNREFERENCED" if record.state is RecordState.UNREFERENCED_MEDIA else "REFERENCED"
        )
        expected_partition = record.partition or "unreferenced"
        if (
            dependency_sample.annotation_state != expected_annotation_state
            or dependency_sample.partition != expected_partition
            or dependency_sample.media_sha256 != record.media_sha256
            or dependency_sample.groups != record.groups
        ):
            raise CurationManifestError("characterization and dependency lineage disagree")
        global_id = dependency_sample.global_sample_id
        component = dependency.component_by_global_id.get(global_id)
        if component is None:
            raise CurationManifestError("media record has no proven dependency component")
        ambiguity_cluster = dependency.ambiguity_cluster_by_global_id.get(global_id)

    return CurationRecordV1(
        record_id=curation_record_id(record.source_id, record.sample_id),
        source_id=record.source_id,
        source_sample_id=record.sample_id,
        record_state=record.state,
        outcome=outcome,
        reason_codes=reason_codes,
        publisher_partition=record.partition,
        source_labels=tuple(label_dispositions),
        mapped_positive_counts=tuple(
            CanonicalPositiveCount(canonical_class_id=class_id, count=count)
            for class_id, count in sorted(mapped.items(), key=lambda item: item[0].value)
        ),
        declared_annotation_count=record.declared_annotation_count,
        source_issue_codes=record.issue_codes,
        annotation_flags=tuple(NamedCount(name=name, count=count) for name, count in record.flags),
        unsupported_fields=tuple(
            NamedCount(name=name, count=count) for name, count in record.unsupported_fields
        ),
        media_sha256=record.media_sha256,
        annotation_sha256=record.annotation_sha256,
        dependency_global_sample_id=global_id,
        dependency_component_id=component,
        ambiguity_cluster_id=ambiguity_cluster,
        unresolved_similarity=ambiguity_cluster is not None,
        source_groups=tuple(
            EvidenceGroup(method=method, key_sha256=key) for method, key in record.groups
        ),
    )


def _validated_current_policy(policy: SourceAwareCurationPolicyV1) -> SourceAwareCurationPolicyV1:
    try:
        return admit_current_source_aware_curation_policy(policy.canonical_bytes())
    except ValueError as error:
        raise CurationManifestError("curation policy is not the current approved policy") from error


def build_source_shard(
    records: tuple[CharacterizationRecord, ...],
    *,
    source_id: str,
    policy: SourceAwareCurationPolicyV1,
    dependency: DependencyIndex,
    bindings: CurationBindingsV1,
) -> SourceShardArtifact:
    """Build one deterministic, restartable source shard from validated metadata."""

    policy = _validated_current_policy(policy)
    if source_id not in _CURRENT_SOURCE_IDS or bindings.policy_sha256 != policy.content_digest:
        raise CurationManifestError("source shard policy binding is invalid")
    selected = tuple(item for item in records if item.source_id == source_id)
    if not selected or len({item.sample_id for item in selected}) != len(selected):
        raise CurationManifestError("source shard record selection is invalid")
    curated = tuple(
        sorted(
            (_curate_record(item, policy=policy, dependency=dependency) for item in selected),
            key=lambda item: item.record_id,
        )
    )
    record_payload = b"".join(
        _canonical_jsonl_line(cast(JsonValue, item.model_dump(mode="json"))) for item in curated
    )
    header = CurationShardHeaderV1(source_id=source_id, bindings=bindings)
    footer = CurationShardFooterV1(
        source_id=source_id,
        record_count=len(curated),
        record_payload_sha256=hashlib.sha256(record_payload).hexdigest(),
    )
    payload = (
        _canonical_jsonl_line(cast(JsonValue, header.model_dump(mode="json")))
        + record_payload
        + _canonical_jsonl_line(cast(JsonValue, footer.model_dump(mode="json")))
    )
    if len(payload) > MAX_SOURCE_SHARD_BYTES:
        raise CurationManifestError("source shard byte bound is exceeded")
    return SourceShardArtifact(
        bindings=bindings,
        source_id=source_id,
        records=curated,
        payload=payload,
    )


def parse_source_shard(raw: bytes) -> SourceShardArtifact:
    """Reopen and verify one exact source shard."""

    if len(raw) > MAX_SOURCE_SHARD_BYTES:
        raise CurationManifestError("source shard byte bound is exceeded")
    values = _strict_jsonl_values(raw, maximum_rows=MAX_CURATION_RECORDS + 2)
    if len(values) < 3:
        raise CurationManifestError("source shard is incomplete")
    header = CurationShardHeaderV1.model_validate(values[0])
    footer = CurationShardFooterV1.model_validate(values[-1])
    records = tuple(CurationRecordV1.model_validate(value) for value in values[1:-1])
    if (
        header.source_id != footer.source_id
        or footer.record_count != len(records)
        or any(item.source_id != header.source_id for item in records)
        or tuple(item.record_id for item in records)
        != tuple(sorted(item.record_id for item in records))
        or len({item.record_id for item in records}) != len(records)
    ):
        raise CurationManifestError("source shard contents do not reconcile")
    record_payload = b"".join(
        _canonical_jsonl_line(cast(JsonValue, item.model_dump(mode="json"))) for item in records
    )
    if not hmac.compare_digest(
        footer.record_payload_sha256, hashlib.sha256(record_payload).hexdigest()
    ):
        raise CurationManifestError("source shard record identity is invalid")
    return SourceShardArtifact(
        bindings=header.bindings,
        source_id=header.source_id,
        records=records,
        payload=raw,
    )


def _artifact_identity(payload: bytes, row_count: int) -> ProtectedArtifactIdentity:
    if not payload:
        raise CurationManifestError("protected curation artifact cannot be empty")
    return ProtectedArtifactIdentity(
        sha256=hashlib.sha256(payload).hexdigest(),
        byte_size=len(payload),
        row_count=row_count,
    )


def _relationship_id(sample_ids: tuple[str, str]) -> str:
    return (
        "relationship-"
        + hashlib.sha256(b"\x00".join(item.encode("ascii") for item in sample_ids)).hexdigest()
    )


def _similarity_artifact(dependency: DependencyIndex) -> bytes:
    payload = bytearray()
    for relationship in dependency.relationships:
        row = _expected_similarity_row(relationship, dependency=dependency)
        payload.extend(_canonical_jsonl_line(cast(JsonValue, row.model_dump(mode="json"))))
        if len(payload) > MAX_FINAL_MANIFEST_BYTES:
            raise CurationManifestError("similarity artifact byte bound is exceeded")
    return bytes(payload)


def _expected_similarity_row(
    relationship: SimilarityRelationship,
    *,
    dependency: DependencyIndex,
) -> UnresolvedSimilarityRelationshipV1:
    left, right = relationship.sample_ids
    left_component = dependency.component_by_global_id[left]
    right_component = dependency.component_by_global_id[right]
    left_cluster = dependency.ambiguity_cluster_by_global_id.get(left)
    right_cluster = dependency.ambiguity_cluster_by_global_id.get(right)
    if left_cluster is None or left_cluster != right_cluster:
        raise CurationManifestError("similarity relationship cluster is inconsistent")
    return UnresolvedSimilarityRelationshipV1(
        relationship_id=_relationship_id(relationship.sample_ids),
        sample_ids=relationship.sample_ids,
        component_ids=(left_component, right_component),
        ambiguity_cluster_id=left_cluster,
        fingerprint_hamming=relationship.fingerprint_hamming,
        thumbnail_l1=relationship.thumbnail_l1,
    )


def _counts(values: Counter[str]) -> tuple[NamedCount, ...]:
    return tuple(NamedCount(name=name, count=count) for name, count in sorted(values.items()))


def _expected_curated_records(
    records: tuple[CharacterizationRecord, ...],
    *,
    dependency: DependencyIndex,
    source_id: str | None = None,
) -> tuple[CurationRecordV1, ...]:
    policy = _validated_current_policy(build_current_source_aware_curation_policy())
    if tuple(sorted({item.source_id for item in records})) != _CURRENT_SOURCE_IDS:
        raise CurationManifestError("curation characterization sources are incomplete")
    if len({(item.source_id, item.sample_id) for item in records}) != len(records):
        raise CurationManifestError("curation characterization records are duplicated")
    selected = (
        records
        if source_id is None
        else tuple(item for item in records if item.source_id == source_id)
    )
    if source_id is not None and (source_id not in _CURRENT_SOURCE_IDS or not selected):
        raise CurationManifestError("curation source selection is invalid")
    return tuple(
        sorted(
            (_curate_record(item, policy=policy, dependency=dependency) for item in selected),
            key=lambda item: item.record_id,
        )
    )


def reduce_source_shards(
    shards: tuple[SourceShardArtifact, ...],
    *,
    characterization_records: tuple[CharacterizationRecord, ...],
    dependency: DependencyIndex,
) -> CurationBundleArtifacts:
    """Reduce verified shards; shard order and execution boundaries cannot affect identity."""

    if len(shards) != len(_CURRENT_SOURCE_IDS):
        raise CurationManifestError("curation reduction requires every source shard")
    reopened = tuple(parse_source_shard(item.payload) for item in shards)
    if tuple(sorted(item.source_id for item in reopened)) != _CURRENT_SOURCE_IDS:
        raise CurationManifestError("curation source shards are missing or duplicated")
    binding_payloads = {
        canonical_bytes(cast(JsonValue, item.bindings.model_dump(mode="json")), max_bytes=64 * 1024)
        for item in reopened
    }
    if len(binding_payloads) != 1:
        raise CurationManifestError("curation source shard bindings disagree")
    bindings = reopened[0].bindings
    curated_records = tuple(
        sorted(
            (record for shard in reopened for record in shard.records),
            key=lambda item: item.record_id,
        )
    )
    if len(curated_records) != len({item.record_id for item in curated_records}):
        raise CurationManifestError("curation records are duplicated across source shards")
    expected_records = _expected_curated_records(characterization_records, dependency=dependency)
    if curated_records != expected_records:
        raise CurationManifestError(
            "curation records do not match exact characterization, policy, and dependency evidence"
        )
    expected_media_ids = {item.global_sample_id for item in dependency.samples.values()}
    observed_media_ids = {
        item.dependency_global_sample_id
        for item in curated_records
        if item.dependency_global_sample_id is not None
    }
    if observed_media_ids != expected_media_ids:
        raise CurationManifestError("curation media universe does not match dependency evidence")

    candidates = tuple(
        item for item in curated_records if item.outcome is CurationOutcome.CANDIDATE
    )
    dispositions = tuple(
        item for item in curated_records if item.outcome is not CurationOutcome.CANDIDATE
    )
    candidate_payload = b"".join(
        _canonical_jsonl_line(cast(JsonValue, item.model_dump(mode="json"))) for item in candidates
    )
    disposition_payload = b"".join(
        _canonical_jsonl_line(cast(JsonValue, item.model_dump(mode="json")))
        for item in dispositions
    )
    similarity_payload = _similarity_artifact(dependency)
    if not candidate_payload or not disposition_payload or not similarity_payload:
        raise CurationManifestError("curation output requires all protected artifact classes")
    if any(
        len(item) > MAX_FINAL_MANIFEST_BYTES
        for item in (candidate_payload, disposition_payload, similarity_payload)
    ):
        raise CurationManifestError("curation output byte bound is exceeded")

    outcomes = Counter(item.outcome.value for item in curated_records)
    reasons = Counter(reason for item in curated_records for reason in item.reason_codes)
    positives: Counter[str] = Counter()
    for item in candidates:
        for positive in item.mapped_positive_counts:
            positives[positive.canonical_class_id.value] += positive.count
    source_summaries: list[SourceOutcomeSummary] = []
    for source_id in _CURRENT_SOURCE_IDS:
        members = tuple(item for item in curated_records if item.source_id == source_id)
        source_summaries.append(
            SourceOutcomeSummary(
                source_id=source_id,
                total_records=len(members),
                media_records=sum(
                    item.record_state is not RecordState.UNREFERENCED_LABEL_NO_MEDIA
                    for item in members
                ),
                annotation_only_records=sum(
                    item.record_state is RecordState.UNREFERENCED_LABEL_NO_MEDIA for item in members
                ),
                outcome_counts=_counts(Counter(item.outcome.value for item in members)),
            )
        )
    report = CurationManifestReportV1(
        bindings=bindings,
        total_records=len(curated_records),
        media_records=len(observed_media_ids),
        annotation_only_records=len(curated_records) - len(observed_media_ids),
        unresolved_similarity_records=sum(item.unresolved_similarity for item in curated_records),
        unresolved_similarity_relationships=len(dependency.relationships),
        source_summaries=tuple(source_summaries),
        outcome_counts=_counts(outcomes),
        reason_counts=_counts(reasons),
        canonical_positive_counts=_counts(positives),
        candidates=_artifact_identity(candidate_payload, len(candidates)),
        dispositions=_artifact_identity(disposition_payload, len(dispositions)),
        unresolved_similarity=_artifact_identity(similarity_payload, len(dependency.relationships)),
    )
    return CurationBundleArtifacts(
        report=report,
        candidate_manifest=candidate_payload,
        disposition_manifest=disposition_payload,
        unresolved_similarity_manifest=similarity_payload,
    )


def _build_curation_bundle_from_validated_details(
    characterization_detail: bytes,
    dependency_detail: bytes,
    *,
    runner_bundle_sha256: str,
    source_order: tuple[str, ...] = _CURRENT_SOURCE_IDS,
) -> CurationBundleArtifacts:
    """Build a bundle after the caller has established evidence identities."""

    if tuple(sorted(source_order)) != _CURRENT_SOURCE_IDS or len(set(source_order)) != len(
        source_order
    ):
        raise CurationManifestError("curation source execution order is invalid")
    policy = build_current_source_aware_curation_policy()
    records = parse_characterization_detail(characterization_detail)
    dependency = parse_dependency_detail(dependency_detail)
    media_record_count = sum(
        item.state is not RecordState.UNREFERENCED_LABEL_NO_MEDIA for item in records
    )
    if media_record_count != len(dependency.samples):
        raise CurationManifestError("characterization and dependency media totals disagree")
    bindings = current_curation_bindings(runner_bundle_sha256)
    shards = tuple(
        build_source_shard(
            records,
            source_id=source_id,
            policy=policy,
            dependency=dependency,
            bindings=bindings,
        )
        for source_id in source_order
    )
    return reduce_source_shards(
        shards,
        characterization_records=records,
        dependency=dependency,
    )


def build_curation_bundle(
    characterization_detail: bytes,
    dependency_detail: bytes,
    *,
    runner_bundle_sha256: str,
    source_order: tuple[str, ...] = _CURRENT_SOURCE_IDS,
) -> CurationBundleArtifacts:
    """Build only from the exact P4-010B and P4-011A admitted evidence bytes."""

    if (
        len(characterization_detail) != P4_010B_DETAIL_BYTE_SIZE
        or not hmac.compare_digest(
            hashlib.sha256(characterization_detail).hexdigest(),
            P4_010B_CHARACTERIZATION_DETAIL_SHA256,
        )
        or len(dependency_detail) != P4_011A_DETAIL_BYTE_SIZE
        or not hmac.compare_digest(
            hashlib.sha256(dependency_detail).hexdigest(), P4_011A_DEPENDENCY_DETAIL_SHA256
        )
    ):
        raise CurationManifestError("curation inputs are not the exact admitted evidence")
    return _build_curation_bundle_from_validated_details(
        characterization_detail,
        dependency_detail,
        runner_bundle_sha256=runner_bundle_sha256,
        source_order=source_order,
    )


def _safe_artifact_root(workspace: ModelingWorkspace) -> Path:
    root = workspace.runs / "p4-012d-curation"
    root.mkdir(mode=0o700, exist_ok=True)
    try:
        resolved = root.resolve(strict=True)
        value = root.stat(follow_symlinks=False)
        runs_device = workspace.runs.stat(follow_symlinks=False).st_dev
    except OSError as error:
        raise CurationManifestError("curation artifact directory is unavailable") from error
    if (
        resolved != root
        or root.is_symlink()
        or not stat.S_ISDIR(value.st_mode)
        or value.st_uid != os.getuid()
        or stat.S_IMODE(value.st_mode) != 0o700
        or value.st_nlink < 2
        or value.st_dev != runs_device
        or (workspace.storage_device_id is not None and value.st_dev != workspace.storage_device_id)
    ):
        raise CurationManifestError("curation artifact directory is unsafe")
    return root


def _stable_owned_bytes(path: Path, *, maximum_bytes: int, label: str) -> bytes:
    try:
        before = path.stat(follow_symlinks=False)
        if (
            path.is_symlink()
            or not stat.S_ISREG(before.st_mode)
            or before.st_uid != os.getuid()
            or stat.S_IMODE(before.st_mode) != 0o600
            or before.st_nlink != 1
            or not 0 < before.st_size <= maximum_bytes
        ):
            raise CurationManifestError(f"{label} is unsafe")
        payload = read_bounded_source_bytes(path, maximum_bytes=maximum_bytes)
        after = path.stat(follow_symlinks=False)
    except OSError as error:
        raise CurationManifestError(f"{label} is unavailable") from error
    signatures = {
        (value.st_dev, value.st_ino, value.st_size, value.st_mtime_ns, value.st_ctime_ns)
        for value in (before, after)
    }
    if len(signatures) != 1 or len(payload) != before.st_size:
        raise CurationManifestError(f"{label} changed while it was read")
    return payload


def _safe_evidence_root(
    workspace: ModelingWorkspace,
    name: str,
    *,
    label: str,
) -> Path:
    root = workspace.runs / name
    try:
        resolved = root.resolve(strict=True)
        value = root.stat(follow_symlinks=False)
        runs_device = workspace.runs.stat(follow_symlinks=False).st_dev
    except OSError as error:
        raise CurationManifestError(f"{label} directory is unavailable") from error
    if (
        resolved != root
        or root.is_symlink()
        or not stat.S_ISDIR(value.st_mode)
        or value.st_uid != os.getuid()
        or stat.S_IMODE(value.st_mode) != 0o700
        or value.st_nlink < 2
        or value.st_dev != runs_device
        or (workspace.storage_device_id is not None and value.st_dev != workspace.storage_device_id)
    ):
        raise CurationManifestError(f"{label} directory is unsafe")
    return root


def load_current_curation_evidence(
    *, repository_root: Path, storage_volume: Path
) -> LoadedCurationEvidence:
    """Load and revalidate only the exact P4-010B/P4-011A metadata artifacts."""

    workspace = open_modeling_workspace(repository_root, storage_volume=storage_volume)
    characterization_root = _safe_evidence_root(
        workspace,
        "p4-010-characterization",
        label="P4-010B characterization evidence",
    )
    dependency_root = _safe_evidence_root(
        workspace,
        "p4-011-dependencies",
        label="P4-011A dependency evidence",
    )
    characterization_report_path = (
        characterization_root / f"report-{P4_010B_CHARACTERIZATION_REPORT_SHA256}.json"
    )
    characterization_detail_path = (
        characterization_root / f"detail-{P4_010B_CHARACTERIZATION_DETAIL_SHA256}.jsonl"
    )
    dependency_report_path = dependency_root / f"report-{P4_011A_DEPENDENCY_REPORT_SHA256}.json"
    dependency_detail_path = dependency_root / f"detail-{P4_011A_DEPENDENCY_DETAIL_SHA256}.jsonl"
    characterization_report_raw = _stable_owned_bytes(
        characterization_report_path,
        maximum_bytes=256 * 1024,
        label="P4-010B characterization report",
    )
    characterization_detail_raw = _stable_owned_bytes(
        characterization_detail_path,
        maximum_bytes=P4_010B_DETAIL_BYTE_SIZE,
        label="P4-010B characterization detail",
    )
    dependency_report_raw = _stable_owned_bytes(
        dependency_report_path,
        maximum_bytes=P4_011A_REPORT_BYTE_SIZE,
        label="P4-011A dependency report",
    )
    dependency_detail_raw = _stable_owned_bytes(
        dependency_detail_path,
        maximum_bytes=P4_011A_DETAIL_BYTE_SIZE,
        label="P4-011A dependency detail",
    )
    supplied = (
        (characterization_report_raw, P4_010B_CHARACTERIZATION_REPORT_SHA256),
        (characterization_detail_raw, P4_010B_CHARACTERIZATION_DETAIL_SHA256),
        (dependency_report_raw, P4_011A_DEPENDENCY_REPORT_SHA256),
        (dependency_detail_raw, P4_011A_DEPENDENCY_DETAIL_SHA256),
    )
    if any(
        not hmac.compare_digest(hashlib.sha256(raw).hexdigest(), expected)
        for raw, expected in supplied
    ):
        raise CurationManifestError("current curation evidence identity is invalid")
    characterization_report = DataCharacterizationReportV1.from_json(characterization_report_raw)
    dependency_report = DataDependencyReportV1.from_json(dependency_report_raw)
    if (
        characterization_report.outcome is not CharacterizationOutcome.COMPLETE
        or characterization_report.authorization_reference != "p4-010b"
        or characterization_report.protected_detail_sha256 != P4_010B_CHARACTERIZATION_DETAIL_SHA256
        or characterization_report.protected_detail_byte_size != P4_010B_DETAIL_BYTE_SIZE
        or dependency_report.outcome is not DependencyOutcome.COMPLETE
        or dependency_report.authorization_reference != "p4-011a"
        or dependency_report.characterization_report_sha256
        != P4_010B_CHARACTERIZATION_REPORT_SHA256
        or dependency_report.characterization_detail_sha256
        != P4_010B_CHARACTERIZATION_DETAIL_SHA256
        or dependency_report.protected_detail_sha256 != P4_011A_DEPENDENCY_DETAIL_SHA256
        or dependency_report.protected_detail_byte_size != P4_011A_DETAIL_BYTE_SIZE
    ):
        raise CurationManifestError("current curation evidence binding is invalid")
    records = parse_characterization_detail(characterization_detail_raw)
    dependency = parse_dependency_detail(dependency_detail_raw)
    expected_media = sum(item.total_media_files for item in characterization_report.sources)
    expected_annotation_only = sum(
        item.unreferenced_annotation_records for item in characterization_report.sources
    )
    if (
        len(records) != expected_media + expected_annotation_only
        or len(dependency.samples) != expected_media
        or dependency_report.total_media_scanned != expected_media
        or {item.source_id for item in characterization_report.sources} != set(_CURRENT_SOURCE_IDS)
        or {item.source_id for item in dependency_report.sources} != set(_CURRENT_SOURCE_IDS)
    ):
        raise CurationManifestError("current curation evidence universe is incomplete")
    return LoadedCurationEvidence(
        characterization_report=characterization_report,
        dependency_report=dependency_report,
        records=records,
        dependency=dependency,
    )


def _persist_exact(root: Path, destination: Path, payload: bytes) -> Path:
    if not payload:
        raise CurationManifestError("empty curation artifacts cannot be persisted")
    if destination.parent != root:
        raise CurationManifestError("curation artifact destination escaped its root")
    if destination.exists():
        current = _stable_owned_bytes(
            destination, maximum_bytes=len(payload), label="existing curation artifact"
        )
        if current != payload:
            raise CurationManifestError("curation artifact identity conflicts with existing bytes")
        return destination
    descriptor, name = tempfile.mkstemp(prefix=".artifact-", suffix=".tmp", dir=root)
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            os.fchmod(handle.fileno(), 0o600)
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.link(temporary, destination, follow_symlinks=False)
        except FileExistsError:
            current = _stable_owned_bytes(
                destination,
                maximum_bytes=len(payload),
                label="existing curation artifact",
            )
            if current != payload:
                raise CurationManifestError(
                    "curation artifact identity conflicts with existing bytes"
                )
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


def persist_source_shard(
    shard: SourceShardArtifact,
    *,
    characterization_records: tuple[CharacterizationRecord, ...],
    dependency: DependencyIndex,
    repository_root: Path,
    storage_volume: Path,
) -> SourceShardPersistence:
    """Persist and reopen one exact source shard outside Git."""

    reopened = parse_source_shard(shard.payload)
    if reopened != shard:
        raise CurationManifestError("source shard does not survive strict reopening")
    if shard.bindings.runner_bundle_sha256 != curation_runner_digest(repository_root):
        raise CurationManifestError("curation runner binding is not current")
    expected = _expected_curated_records(
        characterization_records,
        dependency=dependency,
        source_id=shard.source_id,
    )
    if shard.records != expected:
        raise CurationManifestError("source shard does not match exact admitted evidence")
    workspace = open_modeling_workspace(repository_root, storage_volume=storage_volume)
    root = _safe_artifact_root(workspace)
    destination = root / f"shard-{shard.source_id}-{shard.content_digest}.jsonl"
    path = _persist_exact(root, destination, shard.payload)
    persisted = _stable_owned_bytes(
        path, maximum_bytes=len(shard.payload), label="persisted source shard"
    )
    if persisted != shard.payload or parse_source_shard(persisted) != shard:
        raise CurationManifestError("persisted source shard identity is invalid")
    return SourceShardPersistence(
        path=path,
        source_id=shard.source_id,
        sha256=shard.content_digest,
        byte_size=len(shard.payload),
        record_count=len(shard.records),
    )


def load_current_source_shards(
    *,
    repository_root: Path,
    storage_volume: Path,
    bindings: CurationBindingsV1,
) -> tuple[SourceShardArtifact, ...]:
    """Load exactly one persisted shard per source for the current runner binding."""

    if bindings.runner_bundle_sha256 != curation_runner_digest(repository_root):
        raise CurationManifestError("curation runner binding is not current")
    workspace = open_modeling_workspace(repository_root, storage_volume=storage_volume)
    root = _safe_artifact_root(workspace)
    selected: list[SourceShardArtifact] = []
    for source_id in _CURRENT_SOURCE_IDS:
        matches: list[SourceShardArtifact] = []
        for path in sorted(root.glob(f"shard-{source_id}-*.jsonl")):
            payload = _stable_owned_bytes(
                path, maximum_bytes=MAX_SOURCE_SHARD_BYTES, label="persisted source shard"
            )
            shard = parse_source_shard(payload)
            if (
                shard.source_id != source_id
                or path.name != f"shard-{source_id}-{shard.content_digest}.jsonl"
            ):
                raise CurationManifestError("persisted source shard name is invalid")
            if shard.bindings == bindings:
                matches.append(shard)
        if len(matches) != 1:
            raise CurationManifestError(
                "current curation runner requires exactly one shard per source"
            )
        selected.append(matches[0])
    return tuple(selected)


def _verify_manifest_rows(
    raw: bytes, *, expected_outcome: CurationOutcome | None
) -> tuple[CurationRecordV1, ...]:
    values = _strict_jsonl_values(raw, maximum_rows=MAX_CURATION_RECORDS)
    records = tuple(CurationRecordV1.model_validate(item) for item in values)
    if tuple(item.record_id for item in records) != tuple(
        sorted(item.record_id for item in records)
    ):
        raise CurationManifestError("curation manifest records are not canonically ordered")
    if len({item.record_id for item in records}) != len(records):
        raise CurationManifestError("curation manifest records are duplicated")
    if expected_outcome is CurationOutcome.CANDIDATE and any(
        item.outcome is not CurationOutcome.CANDIDATE for item in records
    ):
        raise CurationManifestError("candidate manifest contains a disposition record")
    if expected_outcome is None and any(
        item.outcome is CurationOutcome.CANDIDATE for item in records
    ):
        raise CurationManifestError("disposition manifest contains a candidate record")
    return records


def _verify_similarity_rows(raw: bytes, *, dependency: DependencyIndex) -> int:
    if not raw or len(raw) > MAX_FINAL_MANIFEST_BYTES or not raw.endswith(b"\n"):
        raise CurationManifestError("similarity manifest framing is invalid")
    stream = io.BytesIO(raw)
    count = 0
    for expected_relationship in dependency.relationships:
        line = stream.readline()
        if not line:
            raise CurationManifestError("similarity manifest is incomplete")
        value = _strict_jsonl_row(line)
        row = UnresolvedSimilarityRelationshipV1.model_validate(value)
        expected = _expected_similarity_row(expected_relationship, dependency=dependency)
        if row != expected:
            raise CurationManifestError(
                "similarity manifest does not match exact dependency evidence"
            )
        count += 1
    if stream.read(1) or count > MAX_CURATION_RELATIONSHIPS:
        raise CurationManifestError("similarity manifest contains unexpected rows")
    return count


def verify_curation_bundle(
    artifacts: CurationBundleArtifacts,
    *,
    characterization_records: tuple[CharacterizationRecord, ...],
    dependency: DependencyIndex,
) -> None:
    """Verify all report counts and byte identities without trusting the caller."""

    report = CurationManifestReportV1.from_json(artifacts.report.canonical_bytes())
    candidates = _verify_manifest_rows(
        artifacts.candidate_manifest, expected_outcome=CurationOutcome.CANDIDATE
    )
    dispositions = _verify_manifest_rows(artifacts.disposition_manifest, expected_outcome=None)
    relationship_count = _verify_similarity_rows(
        artifacts.unresolved_similarity_manifest,
        dependency=dependency,
    )
    identities = (
        (
            report.candidates,
            artifacts.candidate_manifest,
            len(candidates),
        ),
        (
            report.dispositions,
            artifacts.disposition_manifest,
            len(dispositions),
        ),
        (
            report.unresolved_similarity,
            artifacts.unresolved_similarity_manifest,
            relationship_count,
        ),
    )
    for identity, payload, rows in identities:
        if (
            identity.byte_size != len(payload)
            or identity.row_count != rows
            or not hmac.compare_digest(identity.sha256, hashlib.sha256(payload).hexdigest())
        ):
            raise CurationManifestError("curation artifact identity does not match its report")
    all_records = candidates + dispositions
    if (
        len(all_records) != report.total_records
        or len({item.record_id for item in all_records}) != len(all_records)
        or sum(item.unresolved_similarity for item in all_records)
        != report.unresolved_similarity_records
    ):
        raise CurationManifestError("curation bundle record universe does not reconcile")
    expected_records = _expected_curated_records(
        characterization_records,
        dependency=dependency,
    )
    if tuple(sorted(all_records, key=lambda item: item.record_id)) != expected_records:
        raise CurationManifestError(
            "curation bundle does not match exact characterization, policy, and dependency evidence"
        )
    by_global_id = {
        item.dependency_global_sample_id: item
        for item in all_records
        if item.dependency_global_sample_id is not None
    }
    expected_outcomes = _counts(Counter(item.outcome.value for item in all_records))
    expected_reasons = _counts(
        Counter(reason for item in all_records for reason in item.reason_codes)
    )
    expected_positives: Counter[str] = Counter()
    for item in candidates:
        for positive in item.mapped_positive_counts:
            expected_positives[positive.canonical_class_id.value] += positive.count
    expected_source_summaries: list[SourceOutcomeSummary] = []
    for source_id in _CURRENT_SOURCE_IDS:
        members = tuple(item for item in all_records if item.source_id == source_id)
        expected_source_summaries.append(
            SourceOutcomeSummary(
                source_id=source_id,
                total_records=len(members),
                media_records=sum(
                    item.record_state is not RecordState.UNREFERENCED_LABEL_NO_MEDIA
                    for item in members
                ),
                annotation_only_records=sum(
                    item.record_state is RecordState.UNREFERENCED_LABEL_NO_MEDIA for item in members
                ),
                outcome_counts=_counts(Counter(item.outcome.value for item in members)),
            )
        )
    if (
        report.outcome_counts != expected_outcomes
        or report.reason_counts != expected_reasons
        or report.canonical_positive_counts != _counts(expected_positives)
        or report.source_summaries != tuple(expected_source_summaries)
        or report.media_records != len(by_global_id)
    ):
        raise CurationManifestError("curation report summaries do not match protected records")


def persist_curation_bundle(
    artifacts: CurationBundleArtifacts,
    *,
    characterization_records: tuple[CharacterizationRecord, ...],
    dependency: DependencyIndex,
    repository_root: Path,
    storage_volume: Path,
) -> CurationPersistence:
    """Persist protected manifests first and their safe report last."""

    if artifacts.report.bindings.runner_bundle_sha256 != curation_runner_digest(repository_root):
        raise CurationManifestError("curation runner binding is not current")
    verify_curation_bundle(
        artifacts,
        characterization_records=characterization_records,
        dependency=dependency,
    )
    workspace = open_modeling_workspace(repository_root, storage_volume=storage_volume)
    root = _safe_artifact_root(workspace)
    candidates = _persist_exact(
        root,
        root / f"candidates-{artifacts.report.candidates.sha256}.jsonl",
        artifacts.candidate_manifest,
    )
    dispositions = _persist_exact(
        root,
        root / f"dispositions-{artifacts.report.dispositions.sha256}.jsonl",
        artifacts.disposition_manifest,
    )
    unresolved = _persist_exact(
        root,
        root / f"unresolved-similarity-{artifacts.report.unresolved_similarity.sha256}.jsonl",
        artifacts.unresolved_similarity_manifest,
    )
    report = _persist_exact(
        root,
        root / f"report-{artifacts.report.content_digest}.json",
        artifacts.report.canonical_bytes(),
    )
    return CurationPersistence(
        report_path=report,
        candidate_path=candidates,
        disposition_path=dispositions,
        unresolved_similarity_path=unresolved,
    )


def verify_curation_persistence(
    report: CurationManifestReportV1,
    *,
    characterization_records: tuple[CharacterizationRecord, ...],
    dependency: DependencyIndex,
    repository_root: Path,
    storage_volume: Path,
) -> CurationPersistence:
    if report.bindings.runner_bundle_sha256 != curation_runner_digest(repository_root):
        raise CurationManifestError("curation runner binding is not current")
    workspace = open_modeling_workspace(repository_root, storage_volume=storage_volume)
    root = _safe_artifact_root(workspace)
    result = CurationPersistence(
        report_path=root / f"report-{report.content_digest}.json",
        candidate_path=root / f"candidates-{report.candidates.sha256}.jsonl",
        disposition_path=root / f"dispositions-{report.dispositions.sha256}.jsonl",
        unresolved_similarity_path=(
            root / f"unresolved-similarity-{report.unresolved_similarity.sha256}.jsonl"
        ),
    )
    report_raw = _stable_owned_bytes(
        result.report_path, maximum_bytes=len(report.canonical_bytes()), label="curation report"
    )
    candidate_raw = _stable_owned_bytes(
        result.candidate_path,
        maximum_bytes=report.candidates.byte_size,
        label="candidate manifest",
    )
    disposition_raw = _stable_owned_bytes(
        result.disposition_path,
        maximum_bytes=report.dispositions.byte_size,
        label="disposition manifest",
    )
    unresolved_raw = _stable_owned_bytes(
        result.unresolved_similarity_path,
        maximum_bytes=report.unresolved_similarity.byte_size,
        label="similarity manifest",
    )
    reopened_report = CurationManifestReportV1.from_json(report_raw)
    reopened = CurationBundleArtifacts(
        report=reopened_report,
        candidate_manifest=candidate_raw,
        disposition_manifest=disposition_raw,
        unresolved_similarity_manifest=unresolved_raw,
    )
    if reopened_report != report or report_raw != report.canonical_bytes():
        raise CurationManifestError("persisted curation report identity is invalid")
    verify_curation_bundle(
        reopened,
        characterization_records=characterization_records,
        dependency=dependency,
    )
    return result


def _canonical_curation_execution_paths(
    *,
    python_executable: Path,
    entry_point: Path,
    repository_root: Path,
) -> tuple[Path, Path, Path]:
    if any(not item.is_absolute() for item in (python_executable, entry_point, repository_root)):
        raise CurationManifestError("curation runner paths must be absolute")
    root = repository_root.resolve(strict=True)
    canonical_entry = root / "scripts" / "phase4_build_curation_manifests.py"
    canonical_python = root / ".venv" / "bin" / "python"
    resolved_python = canonical_python.resolve(strict=True)
    if (
        root != repository_root
        or repository_root.is_symlink()
        or python_executable != canonical_python
        or entry_point.is_symlink()
        or entry_point.resolve(strict=True) != canonical_entry
        or python_executable.resolve(strict=True) != resolved_python
    ):
        raise CurationManifestError("curation runner path is not canonical")
    value = resolved_python.stat(follow_symlinks=False)
    if (
        resolved_python.is_symlink()
        or not stat.S_ISREG(value.st_mode)
        or value.st_uid != os.getuid()
        or value.st_mode & 0o022
        or not value.st_mode & stat.S_IXUSR
    ):
        raise CurationManifestError("curation interpreter is unsafe")
    return canonical_python, canonical_entry, root


def build_sandboxed_curation_command(
    *,
    action: Literal["shards", "combine"],
    python_executable: Path,
    entry_point: Path,
    repository_root: Path,
    storage_volume: Path,
) -> tuple[str, ...]:
    """Build the only supported real-evidence runner command."""

    if (
        platform.system() != "Darwin"
        or not Path("/usr/bin/sandbox-exec").is_file()
        or not storage_volume.is_absolute()
    ):
        raise CurationManifestError("curation network sandbox is unavailable")
    interpreter, entry, root = _canonical_curation_execution_paths(
        python_executable=python_executable,
        entry_point=entry_point,
        repository_root=repository_root,
    )
    return (
        "/usr/bin/sandbox-exec",
        "-p",
        _NETWORK_SANDBOX_PROFILE,
        os.fspath(interpreter),
        "-I",
        "-B",
        os.fspath(entry),
        "--inside-network-sandbox",
        "--action",
        action,
        "--repository-root",
        os.fspath(root),
        "--storage-volume",
        os.fspath(storage_volume),
    )


def curation_network_sandbox_is_active() -> bool:
    return os.environ.get(_NETWORK_SANDBOX_MARKER) == "1" and sys.flags.isolated == 1


def _exact_execution_receipt(
    raw: bytes,
    *,
    action: Literal["shards", "combine"],
    runner_sha256: str,
) -> dict[str, JsonValue]:
    value = parse_json_strict(raw, max_bytes=64 * 1024)
    if (
        not isinstance(value, dict)
        or canonical_bytes(value, max_bytes=64 * 1024) != raw
        or value.get("action") != action
        or value.get("outcome") != "COMPLETE"
        or type(value.get("schema_version")) is not int
        or value.get("schema_version") != 1
        or value.get("runner_bundle_sha256") != runner_sha256
    ):
        raise CurationManifestError("curation execution receipt is invalid")
    return value


def run_sandboxed_curation_action(
    *,
    action: Literal["shards", "combine"],
    python_executable: Path,
    entry_point: Path,
    repository_root: Path,
    storage_volume: Path,
) -> bytes:
    """Execute and independently verify one deny-network curation action."""

    if sys.flags.isolated != 1 or not curation_module_provenance_is_exact(repository_root):
        raise CurationManifestError("curation runner provenance is invalid")
    command = build_sandboxed_curation_command(
        action=action,
        python_executable=python_executable,
        entry_point=entry_point,
        repository_root=repository_root,
        storage_volume=storage_volume,
    )
    runner_before = curation_runner_digest(repository_root)
    try:
        completed = subprocess.run(
            command,
            check=False,
            capture_output=True,
            timeout=CURATION_WALL_TIME_SECONDS,
            env={"LANG": "C", "LC_ALL": "C", _NETWORK_SANDBOX_MARKER: "1"},
        )
    except subprocess.TimeoutExpired as error:
        raise CurationManifestError("curation sandbox timed out") from error
    runner_after = curation_runner_digest(repository_root)
    if (
        runner_after != runner_before
        or completed.returncode != 0
        or completed.stderr
        or not completed.stdout
    ):
        raise CurationManifestError("curation sandbox execution failed")
    receipt = _exact_execution_receipt(
        completed.stdout,
        action=action,
        runner_sha256=runner_before,
    )
    evidence = load_current_curation_evidence(
        repository_root=repository_root,
        storage_volume=storage_volume,
    )
    if action == "shards":
        expected_keys = {
            "action",
            "outcome",
            "runner_bundle_sha256",
            "schema_version",
            "sources",
        }
        shards = load_current_source_shards(
            repository_root=repository_root,
            storage_volume=storage_volume,
            bindings=current_curation_bindings(runner_before),
        )
        expected_sources: list[JsonValue] = []
        for shard in shards:
            expected = _expected_curated_records(
                evidence.records,
                dependency=evidence.dependency,
                source_id=shard.source_id,
            )
            if shard.records != expected:
                raise CurationManifestError("persisted source shard is not exact")
            expected_sources.append(
                {
                    "byte_size": len(shard.payload),
                    "outcome_counts": dict(
                        sorted(Counter(item.outcome.value for item in shard.records).items())
                    ),
                    "record_count": len(shard.records),
                    "sha256": shard.content_digest,
                    "source_id": shard.source_id,
                }
            )
        expected_receipt: JsonValue = {
            "action": action,
            "outcome": "COMPLETE",
            "runner_bundle_sha256": runner_before,
            "schema_version": 1,
            "sources": expected_sources,
        }
    else:
        expected_keys = {
            "action",
            "candidate_records",
            "disposition_records",
            "outcome",
            "report_sha256",
            "runner_bundle_sha256",
            "schema_version",
            "similarity_relationships",
            "total_records",
        }
        report_digest = _digest(receipt.get("report_sha256"), label="curation report receipt")
        workspace = open_modeling_workspace(repository_root, storage_volume=storage_volume)
        root = _safe_artifact_root(workspace)
        report_raw = _stable_owned_bytes(
            root / f"report-{report_digest}.json",
            maximum_bytes=256 * 1024,
            label="curation report",
        )
        report = CurationManifestReportV1.from_json(report_raw)
        if report.content_digest != report_digest or report_raw != report.canonical_bytes():
            raise CurationManifestError("curation report receipt identity is invalid")
        verify_curation_persistence(
            report,
            characterization_records=evidence.records,
            dependency=evidence.dependency,
            repository_root=repository_root,
            storage_volume=storage_volume,
        )
        expected_receipt = {
            "action": action,
            "candidate_records": report.candidates.row_count,
            "disposition_records": report.dispositions.row_count,
            "outcome": "COMPLETE",
            "report_sha256": report.content_digest,
            "runner_bundle_sha256": runner_before,
            "schema_version": 1,
            "similarity_relationships": report.unresolved_similarity.row_count,
            "total_records": report.total_records,
        }
    if (
        set(receipt) != expected_keys
        or canonical_bytes(expected_receipt, max_bytes=64 * 1024) != completed.stdout
    ):
        raise CurationManifestError("curation execution receipt does not match persistence")
    if curation_runner_digest(
        repository_root
    ) != runner_before or not curation_module_provenance_is_exact(repository_root):
        raise CurationManifestError("curation runner changed during verification")
    return completed.stdout
