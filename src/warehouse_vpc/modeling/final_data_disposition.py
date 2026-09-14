"""Aggregate-only P4-013 final, temporal, and negative-evidence disposition."""

from __future__ import annotations

import hashlib
from enum import StrEnum
from typing import Annotated, Literal, cast

from pydantic import Field, Strict, StringConstraints, field_validator, model_validator

from warehouse_vpc.contracts.canonical import JsonValue, canonical_bytes, parse_json_strict
from warehouse_vpc.contracts.envelope import Sha256Digest
from warehouse_vpc.contracts.model import ContractModel
from warehouse_vpc.modeling.manifests import AssetPurpose

P4_013_DISPOSITION_SCHEMA_VERSION = 1
MAX_P4_013_DISPOSITION_BYTES = 128 * 1024

type SafeToken = Annotated[
    str,
    StringConstraints(
        strict=True,
        min_length=1,
        max_length=128,
        pattern=r"^[a-z0-9][a-z0-9]*(?:[._-][a-z0-9]+)*$",
    ),
]
type NonNegativeCount = Annotated[int, Strict(), Field(ge=0, le=(2**53) - 1)]
type PositiveCount = Annotated[int, Strict(), Field(ge=1, le=(2**53) - 1)]

_CURRENT_SOURCE_IDS = ("addverb-warehouse", "construction-ppe", "loco")
_UNKNOWN_GROUPING_KEYS = (
    "camera-identity",
    "capture-timing",
    "facility-identity",
    "physical-scene-identity",
    "temporal-sequence",
)
_CURRENT_GAP_CODES = (
    "hard-negative-evidence-unavailable",
    "independent-final-test-unavailable",
    "temporal-tracking-evidence-unavailable",
)


class EvidenceDisposition(StrEnum):
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"


class EvidenceState(StrEnum):
    CONTEXT_ONLY = "CONTEXT_ONLY"
    NOT_PROVIDED = "NOT_PROVIDED"
    UNKNOWN = "UNKNOWN"


class FinalEligibility(StrEnum):
    NO_ELIGIBLE_ASSET = "NO_ELIGIBLE_ASSET"


class FinalGroupingState(StrEnum):
    PARTIAL = "PARTIAL"


class FinalOverlapState(StrEnum):
    UNKNOWN = "UNKNOWN"


class FinalCustodyState(StrEnum):
    DEVELOPER_BOUNDARY = "DEVELOPER_BOUNDARY"


class OneAccessState(StrEnum):
    POLICY_ONLY = "POLICY_ONLY"


class NegativeDisqualifier(StrEnum):
    BLOCKING_MAPPING_GAP = "BLOCKING_MAPPING_GAP"
    CONTEXT_ONLY_STATE_LABELS = "CONTEXT_ONLY_STATE_LABELS"
    EXCLUDED_OUT_OF_SCOPE_LABELS = "EXCLUDED_OUT_OF_SCOPE_LABELS"
    NO_SOURCE_MEDIA = "NO_SOURCE_MEDIA"
    UNREFERENCED_MEDIA = "UNREFERENCED_MEDIA"
    UNKNOWN_ANNOTATION_COMPLETENESS = "UNKNOWN_ANNOTATION_COMPLETENESS"


class ArtifactIdentityV1(ContractModel):
    sha256: Sha256Digest
    byte_size: PositiveCount

    @field_validator("byte_size", mode="before")
    @classmethod
    def _require_exact_size(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("artifact size must be an exact integer")
        return value


_EXPECTED_ARTIFACTS = {
    "characterization_report": (
        "16df78c8cadf9bd5502375c632f342ae50fc8e39f278b161969cb819a262a107",
        8_989,
    ),
    "characterization_detail": (
        "ad802e610f0d91ef8cdb530ad8e7077771862cc45d7dc256d4017a78d9186620",
        21_156_011,
    ),
    "dependency_report": (
        "cdf6d315a4760091e5aade9f7f8072f78e7b2dd91406238af81c320e7a7dca30",
        3_268,
    ),
    "dependency_detail": (
        "8e36c734fc7dcb17900bf7e29c76b6dc33446b398e8fd54c7264f2e2de9dd7b9",
        178_432_857,
    ),
    "curation_report": (
        "8d176cae6f149e1e6e8e85ca50786e03e07f3fcb6d5b3f97acd3cef2b2268d34",
        2_726,
    ),
    "candidates": (
        "78f3f61149c26863a69792ec4a1b419db1925eef6e13cf04e7d928b9c07e9154",
        29_824_220,
    ),
    "dispositions": (
        "edb84da365dc04b161bd37d64a4587205bdef186b7efd6a938c423305fe62866",
        17_433_559,
    ),
    "unresolved_similarity": (
        "47704fa7b3e4e10ab6db36df55810256588248ae9373a3a2859b619531ee35cc",
        258_641_990,
    ),
}


class P4013EvidenceBindingsV1(ContractModel):
    characterization_report: ArtifactIdentityV1
    characterization_detail: ArtifactIdentityV1
    dependency_report: ArtifactIdentityV1
    dependency_detail: ArtifactIdentityV1
    curation_report: ArtifactIdentityV1
    candidates: ArtifactIdentityV1
    dispositions: ArtifactIdentityV1
    unresolved_similarity: ArtifactIdentityV1
    runner_bundle_sha256: Sha256Digest

    @field_validator(
        "characterization_report",
        "characterization_detail",
        "dependency_report",
        "dependency_detail",
        "curation_report",
        "candidates",
        "dispositions",
        "unresolved_similarity",
        mode="before",
    )
    @classmethod
    def _revalidate_artifact(cls, value: object) -> object:
        if isinstance(value, ContractModel):
            return value.model_dump(mode="python")
        return value

    @model_validator(mode="after")
    def _validate_current_evidence(self) -> P4013EvidenceBindingsV1:
        for field_name, (sha256, byte_size) in _EXPECTED_ARTIFACTS.items():
            identity = cast(ArtifactIdentityV1, getattr(self, field_name))
            if identity.sha256 != sha256 or identity.byte_size != byte_size:
                raise ValueError("P4-013 bindings do not match current exact evidence")
        return self


class SourceFinalTestFactsV1(ContractModel):
    source_id: SafeToken
    source_manifest_sha256s: tuple[Sha256Digest, ...] = Field(min_length=1, max_length=2)
    admitted_purposes: tuple[AssetPurpose, ...] = Field(min_length=1, max_length=4)
    publisher_test_records: NonNegativeCount
    blind_final_eligible: Literal[False] = False
    reason_codes: tuple[SafeToken, ...] = Field(min_length=2, max_length=4)

    @field_validator("publisher_test_records", mode="before")
    @classmethod
    def _require_exact_count(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("publisher test count must be an exact integer")
        return value

    @field_validator("blind_final_eligible", mode="before")
    @classmethod
    def _require_exact_flag(cls, value: object) -> object:
        if type(value) is not bool:
            raise ValueError("blind-final eligibility must be a boolean")
        return value

    @field_validator("source_manifest_sha256s")
    @classmethod
    def _sort_manifests(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        ordered = tuple(sorted(values))
        if len(set(ordered)) != len(ordered):
            raise ValueError("source manifest identities must be unique")
        return ordered

    @field_validator("admitted_purposes")
    @classmethod
    def _sort_purposes(cls, values: tuple[AssetPurpose, ...]) -> tuple[AssetPurpose, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.value))
        if len(set(ordered)) != len(ordered):
            raise ValueError("admitted purposes must be unique")
        if AssetPurpose.BLIND_FINAL_TEST in ordered:
            raise ValueError("current sources are not admitted for blind-final use")
        return ordered

    @field_validator("reason_codes")
    @classmethod
    def _sort_reasons(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        ordered = tuple(sorted(values))
        if len(set(ordered)) != len(ordered):
            raise ValueError("final-test reason codes must be unique")
        return ordered


_EXPECTED_FINAL_SOURCE_FACTS = {
    "addverb-warehouse": {
        "manifests": ("899bad6aac4fe81a19ad46473a335d74cb92b62ff3f214e26f64b762f11e33cb",),
        "purposes": (
            AssetPurpose.DEVELOPMENT_TEST,
            AssetPurpose.TRAINING,
            AssetPurpose.VALIDATION,
        ),
        "publisher_test_records": 412,
        "reasons": ("blind-purpose-not-authorized", "known-development-source"),
    },
    "construction-ppe": {
        "manifests": ("75ddb8844b433111de49695ceeea43a6ac07605ffbe5ab48dc044677b1e1ded4",),
        "purposes": (
            AssetPurpose.DEVELOPMENT_TEST,
            AssetPurpose.TRAINING,
            AssetPurpose.VALIDATION,
        ),
        "publisher_test_records": 141,
        "reasons": ("blind-purpose-not-authorized", "known-development-source"),
    },
    "loco": {
        "manifests": (
            "3becf1e563fbd4c75eeae9c8ba7073f8001fa6c23d86841355889c48befb14ca",
            "685e304fc772eac9112db464ebc58b7f5b5ebcc7d945b64232a07962adce3815",
        ),
        "purposes": (
            AssetPurpose.DEVELOPMENT_TEST,
            AssetPurpose.GAP_ANALYSIS,
            AssetPurpose.TRAINING,
            AssetPurpose.VALIDATION,
        ),
        "publisher_test_records": 0,
        "reasons": ("blind-purpose-not-authorized", "known-development-source"),
    },
}


class FinalTestDispositionV1(ContractModel):
    current_record_count: Literal[28_411] = 28_411
    publisher_test_record_count: Literal[553] = 553
    eligible_final_record_count: Literal[0] = 0
    source_facts: tuple[SourceFinalTestFactsV1, ...] = Field(min_length=3, max_length=3)
    eligibility: Literal[FinalEligibility.NO_ELIGIBLE_ASSET] = FinalEligibility.NO_ELIGIBLE_ASSET
    independence: Literal[EvidenceState.UNKNOWN] = EvidenceState.UNKNOWN
    grouping: Literal[FinalGroupingState.PARTIAL] = FinalGroupingState.PARTIAL
    overlap: Literal[FinalOverlapState.UNKNOWN] = FinalOverlapState.UNKNOWN
    custody: Literal[FinalCustodyState.DEVELOPER_BOUNDARY] = FinalCustodyState.DEVELOPER_BOUNDARY
    one_access: Literal[OneAccessState.POLICY_ONLY] = OneAccessState.POLICY_ONLY
    publisher_test_is_final: Literal[False] = False
    access_authorized: Literal[False] = False
    unknown_grouping_keys: tuple[SafeToken, ...] = Field(min_length=5, max_length=5)
    disposition: Literal[EvidenceDisposition.INSUFFICIENT_EVIDENCE] = (
        EvidenceDisposition.INSUFFICIENT_EVIDENCE
    )

    @field_validator(
        "current_record_count",
        "publisher_test_record_count",
        "eligible_final_record_count",
        mode="before",
    )
    @classmethod
    def _require_exact_counts(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("final-test counts must be exact integers")
        return value

    @field_validator("publisher_test_is_final", "access_authorized", mode="before")
    @classmethod
    def _require_exact_flags(cls, value: object) -> object:
        if type(value) is not bool:
            raise ValueError("final-test flags must be booleans")
        return value

    @field_validator("source_facts", mode="before")
    @classmethod
    def _revalidate_sources(cls, value: object) -> object:
        if isinstance(value, tuple | list):
            return tuple(
                item.model_dump(mode="python") if isinstance(item, ContractModel) else item
                for item in value
            )
        return value

    @field_validator("source_facts")
    @classmethod
    def _sort_sources(
        cls, values: tuple[SourceFinalTestFactsV1, ...]
    ) -> tuple[SourceFinalTestFactsV1, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.source_id))
        if tuple(item.source_id for item in ordered) != _CURRENT_SOURCE_IDS:
            raise ValueError("final-test disposition requires every current source exactly once")
        return ordered

    @field_validator("unknown_grouping_keys")
    @classmethod
    def _validate_unknown_keys(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        ordered = tuple(sorted(values))
        if ordered != _UNKNOWN_GROUPING_KEYS:
            raise ValueError("final-test disposition must retain every unknown grouping key")
        return ordered

    @model_validator(mode="after")
    def _validate_sources(self) -> FinalTestDispositionV1:
        for source in self.source_facts:
            expected = _EXPECTED_FINAL_SOURCE_FACTS[source.source_id]
            if (
                source.source_manifest_sha256s != expected["manifests"]
                or source.admitted_purposes != expected["purposes"]
                or source.publisher_test_records != expected["publisher_test_records"]
                or source.reason_codes != expected["reasons"]
            ):
                raise ValueError("final-test source facts do not match current admitted evidence")
        if sum(item.publisher_test_records for item in self.source_facts) != 553:
            raise ValueError("publisher test counts do not reconcile")
        return self


class SourceTemporalFactsV1(ContractModel):
    source_id: SafeToken
    media_record_count: PositiveCount
    context_methods: tuple[SafeToken, ...] = Field(min_length=1, max_length=3)
    context_use: Literal[EvidenceState.CONTEXT_ONLY] = EvidenceState.CONTEXT_ONLY
    fixed_camera_provenance: EvidenceState
    camera_identity: Literal[EvidenceState.UNKNOWN] = EvidenceState.UNKNOWN
    capture_timing: Literal[EvidenceState.UNKNOWN] = EvidenceState.UNKNOWN
    sequence_identity: Literal[EvidenceState.UNKNOWN] = EvidenceState.UNKNOWN
    continuous_frame_coverage: Literal[EvidenceState.UNKNOWN] = EvidenceState.UNKNOWN
    declared_timebase: Literal[EvidenceState.UNKNOWN] = EvidenceState.UNKNOWN
    evaluation_isolation: Literal[EvidenceState.UNKNOWN] = EvidenceState.UNKNOWN
    persistent_track_identity: Literal[EvidenceState.NOT_PROVIDED] = EvidenceState.NOT_PROVIDED
    session_reset_boundaries: Literal[EvidenceState.NOT_PROVIDED] = EvidenceState.NOT_PROVIDED
    occlusion_entry_exit_truth: Literal[EvidenceState.NOT_PROVIDED] = EvidenceState.NOT_PROVIDED
    motion_state_truth: Literal[EvidenceState.NOT_PROVIDED] = EvidenceState.NOT_PROVIDED
    qualifying_sequence_count: Literal[0] = 0
    qualifying_frame_count: Literal[0] = 0
    qualifying_track_count: Literal[0] = 0
    disposition: Literal[EvidenceDisposition.INSUFFICIENT_EVIDENCE] = (
        EvidenceDisposition.INSUFFICIENT_EVIDENCE
    )
    reason_codes: tuple[SafeToken, ...] = Field(min_length=2, max_length=6)

    @field_validator(
        "media_record_count",
        "qualifying_sequence_count",
        "qualifying_frame_count",
        "qualifying_track_count",
        mode="before",
    )
    @classmethod
    def _require_exact_counts(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("temporal counts must be exact integers")
        return value

    @field_validator("context_methods", "reason_codes")
    @classmethod
    def _sort_unique_tokens(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        ordered = tuple(sorted(values))
        if len(set(ordered)) != len(ordered):
            raise ValueError("temporal tokens must be unique")
        return ordered


_EXPECTED_TEMPORAL_SOURCES = {
    "addverb-warehouse": {
        "media_records": 21_392,
        "methods": ("publisher-export-prefix",),
        "fixed_camera": EvidenceState.UNKNOWN,
        "reasons": (
            "filename-semantics-unverified",
            "frame-continuity-unproven",
            "publisher-prefix-cross-partition-dependency",
            "sequence-identity-unknown",
            "track-identity-not-provided",
        ),
    },
    "construction-ppe": {
        "media_records": 1_416,
        "methods": ("publisher-filename-stem",),
        "fixed_camera": EvidenceState.UNKNOWN,
        "reasons": (
            "filename-order-not-temporal-evidence",
            "sequence-identity-unknown",
            "track-identity-not-provided",
        ),
    },
    "loco": {
        "media_records": 5_593,
        "methods": ("publisher-parent-path", "publisher-top-level-path"),
        "fixed_camera": EvidenceState.NOT_PROVIDED,
        "reasons": (
            "admitted-subset-continuity-unproven",
            "publisher-path-context-only",
            "sequence-identity-unknown",
            "track-identity-not-provided",
            "walking-camera-not-fixed-camera",
        ),
    },
}


class TemporalEvidenceDispositionV1(ContractModel):
    media_record_count: Literal[28_401] = 28_401
    sources: tuple[SourceTemporalFactsV1, ...] = Field(min_length=3, max_length=3)
    qualifying_source_count: Literal[0] = 0
    qualifying_sequence_count: Literal[0] = 0
    qualifying_frame_count: Literal[0] = 0
    qualifying_track_count: Literal[0] = 0
    tracker_qualification_authorized: Literal[False] = False
    disposition: Literal[EvidenceDisposition.INSUFFICIENT_EVIDENCE] = (
        EvidenceDisposition.INSUFFICIENT_EVIDENCE
    )

    @field_validator(
        "media_record_count",
        "qualifying_source_count",
        "qualifying_sequence_count",
        "qualifying_frame_count",
        "qualifying_track_count",
        mode="before",
    )
    @classmethod
    def _require_exact_counts(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("temporal aggregate counts must be exact integers")
        return value

    @field_validator("tracker_qualification_authorized", mode="before")
    @classmethod
    def _require_exact_flag(cls, value: object) -> object:
        if type(value) is not bool:
            raise ValueError("tracker authorization must be a boolean")
        return value

    @field_validator("sources", mode="before")
    @classmethod
    def _revalidate_sources(cls, value: object) -> object:
        if isinstance(value, tuple | list):
            return tuple(
                item.model_dump(mode="python") if isinstance(item, ContractModel) else item
                for item in value
            )
        return value

    @field_validator("sources")
    @classmethod
    def _sort_sources(
        cls, values: tuple[SourceTemporalFactsV1, ...]
    ) -> tuple[SourceTemporalFactsV1, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.source_id))
        if tuple(item.source_id for item in ordered) != _CURRENT_SOURCE_IDS:
            raise ValueError("temporal disposition requires every current source exactly once")
        return ordered

    @model_validator(mode="after")
    def _validate_source_facts(self) -> TemporalEvidenceDispositionV1:
        for source in self.sources:
            expected = _EXPECTED_TEMPORAL_SOURCES[source.source_id]
            if (
                source.media_record_count != expected["media_records"]
                or source.context_methods != expected["methods"]
                or source.fixed_camera_provenance is not expected["fixed_camera"]
                or source.reason_codes != expected["reasons"]
            ):
                raise ValueError("temporal facts do not match the current evidence boundary")
        if sum(source.media_record_count for source in self.sources) != self.media_record_count:
            raise ValueError("temporal media records do not reconcile")
        return self


class NegativeDisqualifierCountV1(ContractModel):
    reason: NegativeDisqualifier
    count: NonNegativeCount

    @field_validator("count", mode="before")
    @classmethod
    def _require_exact_count(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("negative disqualifier count must be an exact integer")
        return value


_EXPECTED_NEGATIVE_DISQUALIFIERS = {
    NegativeDisqualifier.BLOCKING_MAPPING_GAP: 9_979,
    NegativeDisqualifier.CONTEXT_ONLY_STATE_LABELS: 4,
    NegativeDisqualifier.EXCLUDED_OUT_OF_SCOPE_LABELS: 52,
    NegativeDisqualifier.NO_SOURCE_MEDIA: 10,
    NegativeDisqualifier.UNREFERENCED_MEDIA: 496,
    NegativeDisqualifier.UNKNOWN_ANNOTATION_COMPLETENESS: 28_411,
}


class NegativeEvidenceDispositionV1(ContractModel):
    curation_record_count: Literal[28_411] = 28_411
    unknown_completeness_record_count: Literal[28_411] = 28_411
    prohibited_negative_supervision_record_count: Literal[28_411] = 28_411
    qualified_negative_record_count: Literal[0] = 0
    qualified_negative_independent_group_count: Literal[0] = 0
    qualified_negative_duration_milliseconds: Literal[0] = 0
    missing_annotation_semantics: Literal["NOT_TARGET_ABSENCE"] = "NOT_TARGET_ABSENCE"
    disqualifier_counts: tuple[NegativeDisqualifierCountV1, ...] = Field(min_length=6, max_length=6)
    disposition: Literal[EvidenceDisposition.INSUFFICIENT_EVIDENCE] = (
        EvidenceDisposition.INSUFFICIENT_EVIDENCE
    )

    @field_validator(
        "curation_record_count",
        "unknown_completeness_record_count",
        "prohibited_negative_supervision_record_count",
        "qualified_negative_record_count",
        "qualified_negative_independent_group_count",
        "qualified_negative_duration_milliseconds",
        mode="before",
    )
    @classmethod
    def _require_exact_counts(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("negative-evidence counts must be exact integers")
        return value

    @field_validator("disqualifier_counts", mode="before")
    @classmethod
    def _revalidate_disqualifiers(cls, value: object) -> object:
        if isinstance(value, tuple | list):
            return tuple(
                item.model_dump(mode="python") if isinstance(item, ContractModel) else item
                for item in value
            )
        return value

    @field_validator("disqualifier_counts")
    @classmethod
    def _validate_disqualifiers(
        cls, values: tuple[NegativeDisqualifierCountV1, ...]
    ) -> tuple[NegativeDisqualifierCountV1, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.reason.value))
        actual = {item.reason: item.count for item in ordered}
        if len(actual) != len(ordered) or actual != _EXPECTED_NEGATIVE_DISQUALIFIERS:
            raise ValueError("negative disqualifiers do not match current exact evidence")
        return ordered


class P4013DispositionReportV1(ContractModel):
    schema_version: Literal[1] = 1
    command_id: Literal["phase4-final-temporal-disposition"] = "phase4-final-temporal-disposition"
    authorization_reference: Literal["p4-013"] = "p4-013"
    analysis_outcome: Literal["COMPLETE"] = "COMPLETE"
    curation_record_count: Literal[28_411] = 28_411
    media_record_count: Literal[28_401] = 28_401
    annotation_only_record_count: Literal[10] = 10
    bindings: P4013EvidenceBindingsV1
    final_test: FinalTestDispositionV1
    temporal: TemporalEvidenceDispositionV1
    negative_evidence: NegativeEvidenceDispositionV1
    p4_013_gap_codes: tuple[SafeToken, ...] = Field(min_length=3, max_length=3)
    disposition: Literal[EvidenceDisposition.INSUFFICIENT_EVIDENCE] = (
        EvidenceDisposition.INSUFFICIENT_EVIDENCE
    )
    g4_final_data_required: Literal[True] = True
    blind_final_access_authorized: Literal[False] = False
    tracker_qualification_authorized: Literal[False] = False
    new_data_acquisition_authorized: Literal[False] = False
    training_authorized: Literal[False] = False

    @field_validator(
        "schema_version",
        "curation_record_count",
        "media_record_count",
        "annotation_only_record_count",
        mode="before",
    )
    @classmethod
    def _require_exact_version(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("P4-013 schema version must be an exact integer")
        return value

    @field_validator(
        "g4_final_data_required",
        "blind_final_access_authorized",
        "tracker_qualification_authorized",
        "new_data_acquisition_authorized",
        "training_authorized",
        mode="before",
    )
    @classmethod
    def _require_exact_flags(cls, value: object) -> object:
        if type(value) is not bool:
            raise ValueError("P4-013 authorization flags must be booleans")
        return value

    @field_validator("bindings", "final_test", "temporal", "negative_evidence", mode="before")
    @classmethod
    def _revalidate_nested_models(cls, value: object) -> object:
        if isinstance(value, ContractModel):
            return value.model_dump(mode="python")
        return value

    @field_validator("p4_013_gap_codes")
    @classmethod
    def _validate_gaps(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        ordered = tuple(sorted(values))
        if ordered != _CURRENT_GAP_CODES:
            raise ValueError("P4-013 report must retain every current unresolved gap")
        return ordered

    @model_validator(mode="after")
    def _reconcile_sections(self) -> P4013DispositionReportV1:
        if (
            self.media_record_count + self.annotation_only_record_count
            != self.curation_record_count
        ):
            raise ValueError("P4-013 section record universes do not reconcile")
        if self.final_test.current_record_count != self.curation_record_count:
            raise ValueError("final-test record universe does not reconcile")
        if self.temporal.media_record_count != self.media_record_count:
            raise ValueError("temporal media universe does not reconcile")
        if self.negative_evidence.curation_record_count != self.curation_record_count:
            raise ValueError("negative-evidence record universe does not reconcile")
        if self.tracker_qualification_authorized != self.temporal.tracker_qualification_authorized:
            raise ValueError("tracker authorization does not reconcile")
        return self

    def canonical_bytes(self) -> bytes:
        validated = type(self).model_validate(self.model_dump(mode="python"))
        return canonical_bytes(
            cast(JsonValue, validated.model_dump(mode="json")),
            max_bytes=MAX_P4_013_DISPOSITION_BYTES,
        )

    @property
    def content_digest(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()

    @classmethod
    def from_json(cls, raw: bytes | str) -> P4013DispositionReportV1:
        encoded = raw.encode("utf-8") if isinstance(raw, str) else raw
        value = parse_json_strict(encoded, max_bytes=MAX_P4_013_DISPOSITION_BYTES)
        if not isinstance(value, dict) or type(value.get("schema_version")) is not int:
            raise ValueError("P4-013 disposition version is invalid")
        report = cls.model_validate(value)
        if report.canonical_bytes() != encoded:
            raise ValueError("P4-013 disposition must use canonical JSON bytes")
        return report


def _current_p4_013_bindings(runner_bundle_sha256: str) -> P4013EvidenceBindingsV1:
    """Build the current binding template for the later verified runner."""

    identities = {
        name: ArtifactIdentityV1(sha256=sha256, byte_size=byte_size)
        for name, (sha256, byte_size) in _EXPECTED_ARTIFACTS.items()
    }
    return P4013EvidenceBindingsV1(
        **identities,
        runner_bundle_sha256=runner_bundle_sha256,
    )


def _current_p4_013_disposition_template(
    runner_bundle_sha256: str,
) -> P4013DispositionReportV1:
    """Build the current aggregate template; this does not verify evidence bytes."""

    source_final = tuple(
        SourceFinalTestFactsV1(
            source_id=source_id,
            source_manifest_sha256s=cast(tuple[str, ...], values["manifests"]),
            admitted_purposes=cast(tuple[AssetPurpose, ...], values["purposes"]),
            publisher_test_records=cast(int, values["publisher_test_records"]),
            reason_codes=cast(tuple[str, ...], values["reasons"]),
        )
        for source_id, values in _EXPECTED_FINAL_SOURCE_FACTS.items()
    )
    source_temporal = tuple(
        SourceTemporalFactsV1(
            source_id=source_id,
            media_record_count=cast(int, values["media_records"]),
            context_methods=cast(tuple[str, ...], values["methods"]),
            fixed_camera_provenance=cast(EvidenceState, values["fixed_camera"]),
            reason_codes=cast(tuple[str, ...], values["reasons"]),
        )
        for source_id, values in _EXPECTED_TEMPORAL_SOURCES.items()
    )
    disqualifiers = tuple(
        NegativeDisqualifierCountV1(reason=reason, count=count)
        for reason, count in _EXPECTED_NEGATIVE_DISQUALIFIERS.items()
    )
    return P4013DispositionReportV1(
        bindings=_current_p4_013_bindings(runner_bundle_sha256),
        final_test=FinalTestDispositionV1(
            source_facts=source_final,
            unknown_grouping_keys=_UNKNOWN_GROUPING_KEYS,
        ),
        temporal=TemporalEvidenceDispositionV1(sources=source_temporal),
        negative_evidence=NegativeEvidenceDispositionV1(
            disqualifier_counts=disqualifiers,
        ),
        p4_013_gap_codes=_CURRENT_GAP_CODES,
    )


__all__ = [
    "MAX_P4_013_DISPOSITION_BYTES",
    "P4_013_DISPOSITION_SCHEMA_VERSION",
    "ArtifactIdentityV1",
    "EvidenceDisposition",
    "EvidenceState",
    "FinalCustodyState",
    "FinalEligibility",
    "FinalGroupingState",
    "FinalOverlapState",
    "FinalTestDispositionV1",
    "NegativeDisqualifier",
    "NegativeDisqualifierCountV1",
    "NegativeEvidenceDispositionV1",
    "OneAccessState",
    "P4013DispositionReportV1",
    "P4013EvidenceBindingsV1",
    "SourceFinalTestFactsV1",
    "SourceTemporalFactsV1",
    "TemporalEvidenceDispositionV1",
]
