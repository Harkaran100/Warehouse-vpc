"""Deterministic, path-safe P4-011 dependency and similarity analysis."""

from __future__ import annotations

import hashlib
import hmac
import importlib.metadata
import os
import platform
import stat
import subprocess
import sys
import tempfile
from collections import defaultdict
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import Annotated, Literal, cast

import cv2
import numpy as np
from pydantic import Field, Strict, StringConstraints, field_validator, model_validator

from warehouse_vpc.contracts.canonical import (
    JsonValue,
    canonical_bytes,
    canonical_sha256,
    parse_json_strict,
)
from warehouse_vpc.contracts.envelope import Sha256Digest
from warehouse_vpc.contracts.model import ContractModel
from warehouse_vpc.modeling.characterization import (
    CharacterizationOutcome,
    DataCharacterizationReportV1,
    _recursive_media_files,
    _source_files,
    _verify_all_inputs,
)
from warehouse_vpc.modeling.intake import (
    AdmissionErrorCode,
    AdmissionResult,
    ModelingWorkspace,
    ModelInputAdmissionError,
    open_modeling_workspace,
)
from warehouse_vpc.modeling.source_adapters import (
    MAX_SOURCE_MEDIA_BYTES,
    SourceAdapterError,
    source_sample_identity,
)

DEPENDENCY_ANALYSIS_SCHEMA_VERSION = 1
MAX_DEPENDENCY_SAMPLES = 50_000
MAX_DEPENDENCY_DETAIL_BYTES = 512 * 1024 * 1024
MAX_DEPENDENCY_REPORT_BYTES = 256 * 1024
MAX_DEPENDENCY_RUNNER_FILE_BYTES = 2 * 1024 * 1024
DEPENDENCY_WALL_TIME_SECONDS = 4 * 60 * 60
MAX_INDEX_BUCKET_MEMBERS = 4_096
MAX_INDEX_COMPARISONS = 20_000_000
MAX_SIMILARITY_CANDIDATES = 1_000_000
SIMILARITY_HAMMING_RADIUS = 10
SIMILARITY_THUMBNAIL_MAE = 24
SIMILARITY_INDEX_BLOCKS = 11
_HISTORICAL_P4_010_REPORT_SHA256 = (
    "a79196c41ad32bbe8dae1c3197257ebfa5fbfbb52d411196ca4fcd63a25a5d2c"
)
_HISTORICAL_P4_010_DETAIL_SHA256 = (
    "6bf26d8211225ef0ce3654b68ee2e8a1eb7e2fdd714fe50d872c340868214417"
)
_HISTORICAL_DEPENDENCY_POLICY_SHA256 = (
    "14ae0310105e13173c1f37d3a40219ac1233e3613005c8ce9090012d8e97df7d"
)
P4_010B_REPORT_SHA256 = "16df78c8cadf9bd5502375c632f342ae50fc8e39f278b161969cb819a262a107"
P4_010B_DETAIL_SHA256 = "ad802e610f0d91ef8cdb530ad8e7077771862cc45d7dc256d4017a78d9186620"
P4_010B_DETAIL_BYTE_SIZE = 21_156_011
_NETWORK_SANDBOX_MARKER = "WAREHOUSE_VPC_P4_011_NETWORK_SANDBOX"
_NETWORK_SANDBOX_PROFILE = "(version 1)(allow default)(deny network*)"

_AUTO_CONNECT_METHODS = frozenset(
    {
        ("addverb-warehouse", "publisher-export-prefix"),
        ("loco", "publisher-top-level-path"),
    }
)
_CONTEXT_ONLY_METHODS = frozenset(
    {
        ("construction-ppe", "publisher-filename-stem"),
        ("loco", "publisher-parent-path"),
    }
)
_IGNORED_METHODS = frozenset({("loco", "publisher-dataset-id")})
_EXPECTED_METHODS = _AUTO_CONNECT_METHODS | _CONTEXT_ONLY_METHODS | _IGNORED_METHODS

type SafeToken = Annotated[
    str,
    StringConstraints(
        strict=True,
        min_length=1,
        max_length=128,
        pattern=r"^[a-z][a-z0-9]*(?:[._-][a-z0-9]+)*$",
    ),
]
type SafeName = Annotated[
    str,
    StringConstraints(strict=True, min_length=1, max_length=256, pattern=r"^[^\x00-\x1f\x7f]+$"),
]
type NonNegativeCount = Annotated[int, Strict(), Field(ge=0, le=(2**53) - 1)]
type PositiveCount = Annotated[int, Strict(), Field(ge=1, le=(2**53) - 1)]


class DependencyOutcome(StrEnum):
    COMPLETE = "COMPLETE"
    FAILED = "FAILED"


class DependencyFailureCode(StrEnum):
    INPUT_VERIFICATION_FAILED = "input-verification-failed"
    CHARACTERIZATION_BINDING_FAILED = "characterization-binding-failed"
    SOURCE_SCAN_FAILED = "source-scan-failed"
    BOUND_EXCEEDED = "bound-exceeded"
    RUNNER_INTEGRITY_FAILED = "runner-integrity-failed"
    SANDBOX_EXECUTION_FAILED = "sandbox-execution-failed"
    REPORT_PERSISTENCE_FAILED = "report-persistence-failed"


class DependencyConfidence(StrEnum):
    PROVEN = "PROVEN"
    SOURCE_PROVIDED = "SOURCE_PROVIDED"
    CONSERVATIVE = "CONSERVATIVE"
    AMBIGUOUS = "AMBIGUOUS"
    UNKNOWN = "UNKNOWN"


class DependencyDisposition(StrEnum):
    AUTO_CONNECTED = "AUTO_CONNECTED"
    P4_012_REVIEW = "P4_012_REVIEW"
    CONTEXT_ONLY = "CONTEXT_ONLY"
    IGNORED = "IGNORED"


class DependencyBoundError(ValueError):
    """A hard analysis bound was exceeded; partial output is not complete."""


class CharacterizationBindingError(ValueError):
    """The exact P4-010 evidence boundary is unavailable or inconsistent."""


class EvidenceSummary(ContractModel):
    method: SafeToken
    confidence: DependencyConfidence
    disposition: DependencyDisposition
    distinct_groups: NonNegativeCount
    grouped_members: NonNegativeCount
    repeated_groups: NonNegativeCount
    largest_group: NonNegativeCount
    cross_publisher_partition_groups: NonNegativeCount

    @model_validator(mode="after")
    def _validate_counts(self) -> EvidenceSummary:
        if (
            self.distinct_groups > self.grouped_members
            or self.repeated_groups > self.distinct_groups
            or self.cross_publisher_partition_groups > self.repeated_groups
            or self.largest_group > self.grouped_members
            or (self.distinct_groups == 0) != (self.largest_group == 0)
        ):
            raise ValueError("dependency evidence counts are inconsistent")
        return self


class ComponentSummary(ContractModel):
    components: NonNegativeCount
    non_singleton_components: NonNegativeCount
    largest_component: NonNegativeCount
    cross_source_components: NonNegativeCount
    cross_publisher_partition_components: NonNegativeCount

    @model_validator(mode="after")
    def _validate_counts(self) -> ComponentSummary:
        if (
            self.non_singleton_components > self.components
            or self.cross_source_components > self.non_singleton_components
            or self.cross_publisher_partition_components > self.non_singleton_components
            or (self.components == 0) != (self.largest_component == 0)
        ):
            raise ValueError("dependency component counts are inconsistent")
        return self


class SimilaritySummary(ContractModel):
    candidate_pairs: NonNegativeCount
    candidate_component_pairs: NonNegativeCount
    candidate_clusters: NonNegativeCount
    clustered_components: NonNegativeCount
    largest_candidate_cluster_components: NonNegativeCount
    cross_source_pairs: NonNegativeCount
    cross_publisher_partition_pairs: NonNegativeCount
    index_comparisons: NonNegativeCount
    maximum_bucket_members: NonNegativeCount

    @model_validator(mode="after")
    def _validate_counts(self) -> SimilaritySummary:
        if (
            self.candidate_component_pairs > self.candidate_pairs
            or self.cross_source_pairs > self.candidate_pairs
            or self.cross_publisher_partition_pairs > self.candidate_pairs
            or self.candidate_clusters > self.candidate_component_pairs
            or self.clustered_components < self.candidate_clusters * 2
            or (self.candidate_clusters == 0) != (self.largest_candidate_cluster_components == 0)
            or self.largest_candidate_cluster_components > self.clustered_components
            or self.maximum_bucket_members > MAX_INDEX_BUCKET_MEMBERS
            or self.index_comparisons > MAX_INDEX_COMPARISONS
            or self.candidate_pairs > MAX_SIMILARITY_CANDIDATES
        ):
            raise ValueError("dependency similarity counts are inconsistent")
        return self


class SourceDependencySummary(ContractModel):
    source_id: SafeToken
    media_scanned: NonNegativeCount
    referenced_media: NonNegativeCount
    unreferenced_media: NonNegativeCount
    evidence: tuple[EvidenceSummary, ...] = Field(max_length=8)

    @field_validator("evidence")
    @classmethod
    def _sort_evidence(cls, values: tuple[EvidenceSummary, ...]) -> tuple[EvidenceSummary, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.method))
        if len({item.method for item in ordered}) != len(ordered):
            raise ValueError("dependency evidence methods must be unique")
        return ordered

    @model_validator(mode="after")
    def _validate_counts(self) -> SourceDependencySummary:
        if self.referenced_media + self.unreferenced_media != self.media_scanned:
            raise ValueError("dependency source counts do not reconcile")
        return self


class DataDependencyReportV1(ContractModel):
    schema_version: Literal[1] = 1
    command_id: Literal["phase4-data-dependency-analysis"] = "phase4-data-dependency-analysis"
    authorization_reference: Literal["p4-011", "p4-011a"] = "p4-011a"
    outcome: DependencyOutcome
    failure_code: DependencyFailureCode | None = None
    runner_bundle_sha256: Sha256Digest | None = None
    policy_sha256: Sha256Digest | None = None
    characterization_report_sha256: Sha256Digest | None = None
    characterization_detail_sha256: Sha256Digest | None = None
    network_profile_sha256: Literal[
        "80de7c41c4cac0234db39d259c29450b17c4e5768f24bc7dd9f9f8c75d2c12a3"
    ] = "80de7c41c4cac0234db39d259c29450b17c4e5768f24bc7dd9f9f8c75d2c12a3"
    protected_detail_sha256: Sha256Digest | None = None
    protected_detail_byte_size: NonNegativeCount | None = None
    total_media_scanned: NonNegativeCount = 0
    exact_media_evidence: EvidenceSummary | None = None
    exact_decoded_pixel_evidence: EvidenceSummary | None = None
    connected_components: ComponentSummary | None = None
    similarity: SimilaritySummary | None = None
    sources: tuple[SourceDependencySummary, ...] = Field(max_length=8)
    explicit_unknowns: tuple[SafeName, ...] = Field(max_length=16)

    @field_validator("sources")
    @classmethod
    def _sort_sources(
        cls, values: tuple[SourceDependencySummary, ...]
    ) -> tuple[SourceDependencySummary, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.source_id))
        if len({item.source_id for item in ordered}) != len(ordered):
            raise ValueError("dependency sources must be unique")
        return ordered

    @field_validator("explicit_unknowns")
    @classmethod
    def _sort_unknowns(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        ordered = tuple(sorted(values))
        if len(set(ordered)) != len(ordered):
            raise ValueError("dependency unknowns must be unique")
        return ordered

    @model_validator(mode="after")
    def _validate_outcome(self) -> DataDependencyReportV1:
        complete = (
            self.runner_bundle_sha256,
            self.policy_sha256,
            self.characterization_report_sha256,
            self.characterization_detail_sha256,
            self.protected_detail_sha256,
            self.protected_detail_byte_size,
            self.exact_media_evidence,
            self.exact_decoded_pixel_evidence,
            self.connected_components,
            self.similarity,
        )
        if self.outcome is DependencyOutcome.COMPLETE:
            if self.failure_code is not None or any(item is None for item in complete):
                raise ValueError("complete dependency analysis requires every integrity binding")
            historical = self.authorization_reference == "p4-011"
            expected_sources = (
                {"addverb-warehouse", "loco", "sh17"}
                if historical
                else {"addverb-warehouse", "construction-ppe", "loco"}
            )
            expected_policy = (
                _HISTORICAL_DEPENDENCY_POLICY_SHA256 if historical else dependency_policy_sha256()
            )
            expected_characterization_report = (
                _HISTORICAL_P4_010_REPORT_SHA256 if historical else P4_010B_REPORT_SHA256
            )
            expected_characterization_detail = (
                _HISTORICAL_P4_010_DETAIL_SHA256 if historical else P4_010B_DETAIL_SHA256
            )
            if (
                self.total_media_scanned == 0
                or {item.source_id for item in self.sources} != expected_sources
            ):
                raise ValueError("complete dependency analysis requires all declared sources")
            if sum(item.media_scanned for item in self.sources) != self.total_media_scanned:
                raise ValueError("dependency source totals do not reconcile")
            if (
                self.policy_sha256 != expected_policy
                or self.characterization_report_sha256 != expected_characterization_report
                or self.characterization_detail_sha256 != expected_characterization_detail
                or self.protected_detail_byte_size is None
                or not (0 < self.protected_detail_byte_size <= MAX_DEPENDENCY_DETAIL_BYTES)
                or self.connected_components is None
                or self.connected_components.components > self.total_media_scanned
                or self.connected_components.largest_component > self.total_media_scanned
                or self.exact_media_evidence is None
                or self.exact_media_evidence.grouped_members != self.total_media_scanned
                or self.exact_decoded_pixel_evidence is None
                or self.exact_decoded_pixel_evidence.grouped_members != self.total_media_scanned
                or self.explicit_unknowns
                != (
                    "camera identity",
                    "capture timing",
                    "facility identity",
                    "physical scene identity",
                    "temporal sequence",
                )
            ):
                raise ValueError("dependency analysis policy binding is invalid")
        elif (
            self.failure_code is None
            or any(item is not None for item in complete)
            or self.total_media_scanned
            or self.sources
            or self.explicit_unknowns
        ):
            raise ValueError("failed dependency analysis exposes only one safe failure code")
        return self

    def canonical_bytes(self) -> bytes:
        return canonical_bytes(
            cast(JsonValue, self.model_dump(mode="json")),
            max_bytes=MAX_DEPENDENCY_REPORT_BYTES,
        )

    @property
    def content_digest(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()

    @classmethod
    def from_json(cls, raw: bytes | str) -> DataDependencyReportV1:
        value = parse_json_strict(raw, max_bytes=MAX_DEPENDENCY_REPORT_BYTES)
        if not isinstance(value, dict) or type(value.get("schema_version")) is not int:
            raise ValueError("dependency report version is invalid")
        return cls.model_validate(value)


@dataclass(frozen=True, slots=True)
class DependencyArtifacts:
    report: DataDependencyReportV1
    protected_detail: bytes


@dataclass(frozen=True, slots=True)
class DependencyPersistence:
    report_path: Path
    protected_detail_path: Path


@dataclass(frozen=True, slots=True)
class _DetailRecord:
    source_id: str
    sample_id: str
    media_sha256: str
    media_byte_size: int
    width: int
    height: int
    annotation_state: str
    partition: str
    groups: tuple[tuple[str, str], ...]


@dataclass(frozen=True, slots=True)
class _SourceSample:
    detail: _DetailRecord
    path: Path


@dataclass(frozen=True, slots=True)
class _Descriptor:
    global_id: str
    detail: _DetailRecord
    decoded_pixel_sha256: str
    phash: int
    dhash: int
    thumbnail: bytes
    alternate_phash: int | None = None
    alternate_dhash: int | None = None
    alternate_thumbnail: bytes | None = None

    @property
    def fingerprint(self) -> int:
        return (self.phash << 64) | self.dhash

    @property
    def orientation_variants(self) -> tuple[tuple[int, int, bytes], ...]:
        alternate = (
            self.alternate_phash,
            self.alternate_dhash,
            self.alternate_thumbnail,
        )
        if alternate == (None, None, None):
            return ((self.phash, self.dhash, self.thumbnail),)
        if any(value is None for value in alternate):
            raise ValueError("dependency orientation descriptor is incomplete")
        values = {
            (self.phash, self.dhash, self.thumbnail),
            cast(tuple[int, int, bytes], alternate),
        }
        return tuple(sorted(values))


class _UnionFind:
    def __init__(self, identities: list[str]) -> None:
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
        first, second = self.find(left), self.find(right)
        if first == second:
            return
        low, high = sorted((first, second))
        self.parent[high] = low


def dependency_policy_sha256() -> str:
    """Return the frozen P4-011A decision policy identity."""

    policy = cast(
        JsonValue,
        {
            "auto-connect": {
                "exact-decoded-pixels": "conservative-mechanical-equivalence",
                "exact-media-bytes": "proven",
                "publisher-methods": sorted(
                    f"{source}:{method}" for source, method in _AUTO_CONNECT_METHODS
                ),
            },
            "context-only": sorted(
                f"{source}:{method}" for source, method in _CONTEXT_ONLY_METHODS
            ),
            "ignored": sorted(f"{source}:{method}" for source, method in _IGNORED_METHODS),
            "publisher-partition-crossing": "within-one-source-only-excluding-unreferenced",
            "perceptual": {
                "auto-connect": False,
                "candidate-disposition": "p4-012-review",
                "dhash": "grayscale-9x8-horizontal-comparison-64-bit",
                "hamming-radius": SIMILARITY_HAMMING_RADIUS,
                "index": "complete-multi-index-t-plus-one-blocks",
                "index-blocks": SIMILARITY_INDEX_BLOCKS,
                "mirror-policy": "index-and-compare-both-original-and-horizontal-mirror",
                "phash": "grayscale-32x32-dct-top-left-8x8-median-excluding-dc-64-bit",
                "thumbnail": "canonical-orientation-grayscale-16x16-area",
                "thumbnail-mae-maximum": SIMILARITY_THUMBNAIL_MAE,
            },
            "hard-bounds": {
                "bucket-members": MAX_INDEX_BUCKET_MEMBERS,
                "candidate-pairs": MAX_SIMILARITY_CANDIDATES,
                "index-comparisons": MAX_INDEX_COMPARISONS,
                "samples": MAX_DEPENDENCY_SAMPLES,
            },
            "schema-version": DEPENDENCY_ANALYSIS_SCHEMA_VERSION,
            "sample-identity-namespace": "p4-011a",
            "unknowns": [
                "camera",
                "capture-time",
                "facility",
                "physical-scene",
                "temporal-sequence",
            ],
        },
    )
    return canonical_sha256(policy, max_bytes=64 * 1024)


def _global_id(source_id: str, sample_id: str) -> str:
    return "sample-" + hashlib.sha256(f"p4-011a\x00{source_id}\x00{sample_id}".encode()).hexdigest()


def _validate_sha256(value: object, *, label: str) -> str:
    if not isinstance(value, str) or len(value) != 64:
        raise ValueError(f"{label} is invalid")
    try:
        bytes.fromhex(value)
    except ValueError as error:
        raise ValueError(f"{label} is invalid") from error
    return value


def _load_characterization_detail(
    workspace: ModelingWorkspace,
) -> tuple[DataCharacterizationReportV1, dict[tuple[str, str], _DetailRecord]]:
    root = workspace.runs / "p4-010-characterization"
    report_path = root / f"report-{P4_010B_REPORT_SHA256}.json"
    detail_path = root / f"detail-{P4_010B_DETAIL_SHA256}.jsonl"
    report_bytes = _stable_regular_bytes(
        report_path, maximum_bytes=MAX_DEPENDENCY_REPORT_BYTES, label="P4-010 report"
    )
    if hashlib.sha256(report_bytes).hexdigest() != P4_010B_REPORT_SHA256:
        raise ValueError("P4-010B report identity is invalid")
    report = DataCharacterizationReportV1.from_json(report_bytes)
    if (
        report.outcome is not CharacterizationOutcome.COMPLETE
        or report.authorization_reference != "p4-010b"
        or report.content_digest != P4_010B_REPORT_SHA256
        or report.protected_detail_sha256 != P4_010B_DETAIL_SHA256
        or report.protected_detail_byte_size != P4_010B_DETAIL_BYTE_SIZE
    ):
        raise ValueError("P4-010B report binding is invalid")
    detail_bytes = _stable_regular_bytes(
        detail_path, maximum_bytes=P4_010B_DETAIL_BYTE_SIZE, label="P4-010B detail"
    )
    if (
        len(detail_bytes) != P4_010B_DETAIL_BYTE_SIZE
        or hashlib.sha256(detail_bytes).hexdigest() != P4_010B_DETAIL_SHA256
    ):
        raise ValueError("P4-010B detail identity is invalid")
    records: dict[tuple[str, str], _DetailRecord] = {}
    detail_identities: set[tuple[str, str]] = set()
    annotation_only_records = 0
    for raw_line in detail_bytes.splitlines():
        value = parse_json_strict(raw_line, max_bytes=64 * 1024)
        if not isinstance(value, dict):
            raise TypeError("P4-010B detail row is invalid")
        source_id = value.get("source_id")
        sample_id = value.get("sample_id")
        if not isinstance(source_id, str) or not isinstance(sample_id, str):
            raise TypeError("P4-010B detail identity is invalid")
        key = (source_id, sample_id)
        if key in detail_identities:
            raise ValueError("P4-010B detail sample identities are duplicated")
        detail_identities.add(key)
        if value.get("annotation_state") == "UNREFERENCED_LABEL_NO_MEDIA":
            if (
                source_id != "construction-ppe"
                or value.get("partition") != "train"
                or type(value.get("declared_annotation_count")) is not int
                or cast(int, value["declared_annotation_count"]) < 0
                or "media_sha256" in value
                or "media_byte_size" in value
            ):
                raise ValueError("P4-010B label-only detail row is invalid")
            annotation_only_records += 1
            continue
        media_sha256 = value.get("media_sha256")
        groups = value.get("groups")
        required_ints = ("media_byte_size", "width", "height")
        if (
            not isinstance(groups, list)
            or any(type(value.get(name)) is not int for name in required_ints)
            or value.get("annotation_state") not in {"REFERENCED", "UNREFERENCED"}
        ):
            raise ValueError("P4-010B media detail row fields are invalid")
        parsed_groups: list[tuple[str, str]] = []
        for group in groups:
            if not isinstance(group, dict) or set(group) != {"key_sha256", "method"}:
                raise ValueError("P4-010B detail group is invalid")
            method = group["method"]
            if not isinstance(method, str):
                raise TypeError("P4-010B detail group method is invalid")
            parsed_groups.append(
                (method, _validate_sha256(group["key_sha256"], label="P4-010B group digest"))
            )
        partition = value.get("partition", "unreferenced")
        if not isinstance(partition, str):
            raise TypeError("P4-010B detail partition is invalid")
        record = _DetailRecord(
            source_id=source_id,
            sample_id=sample_id,
            media_sha256=_validate_sha256(media_sha256, label="P4-010B media digest"),
            media_byte_size=cast(int, value["media_byte_size"]),
            width=cast(int, value["width"]),
            height=cast(int, value["height"]),
            annotation_state=cast(str, value["annotation_state"]),
            partition=partition,
            groups=tuple(sorted(parsed_groups)),
        )
        records[key] = record
    expected_media_records = sum(source.total_media_files for source in report.sources)
    expected_annotation_only_records = sum(
        source.unreferenced_annotation_records for source in report.sources
    )
    if (
        len(records) != expected_media_records
        or annotation_only_records != expected_annotation_only_records
        or len(detail_identities) != expected_media_records + expected_annotation_only_records
    ):
        raise ValueError("P4-010B detail record counts are invalid")
    return report, records


def _source_samples(
    inputs: dict[str, AdmissionResult], records: dict[tuple[str, str], _DetailRecord]
) -> tuple[_SourceSample, ...]:
    # AdmissionResult is deliberately kept out of the public contract; this function
    # validates that the live extracted tree is an exact path-to-P4-010 bijection.
    paths: dict[tuple[str, str], Path] = {}
    addverb_root = inputs["addverb"].directory / "payload"
    for partition in ("test", "train", "valid"):
        for path in _source_files(
            addverb_root / partition / "images", suffixes=frozenset({".jpg"})
        ).values():
            sample_id = source_sample_identity(PurePosixPath(partition, "images", path.name))
            paths[("addverb-warehouse", sample_id)] = path
    for sample_id, (path, _) in _recursive_media_files(
        inputs["loco-media"].directory / "payload"
    ).items():
        paths[("loco", sample_id)] = path
    construction_root = inputs["construction-ppe"].directory / "payload"
    for partition in ("test", "train", "val"):
        for path in _source_files(
            construction_root / "images" / partition,
            suffixes=frozenset({".jpeg", ".jpg"}),
        ).values():
            sample_id = source_sample_identity(PurePosixPath("images", partition, path.name))
            paths[("construction-ppe", sample_id)] = path
    if paths.keys() != records.keys() or len(paths) > MAX_DEPENDENCY_SAMPLES:
        raise ValueError("live source tree does not match P4-010B detail")
    source_order = {"addverb-warehouse": 0, "construction-ppe": 1, "loco": 2}
    return tuple(
        _SourceSample(detail=records[key], path=path)
        for key, path in sorted(
            paths.items(), key=lambda item: (source_order[item[0][0]], item[0][1])
        )
    )


def _stable_regular_bytes(path: Path, *, maximum_bytes: int, label: str) -> bytes:
    try:
        if path.is_symlink():
            raise ValueError(f"{label} cannot be a symbolic link")
        with path.open("rb") as handle:
            before = os.fstat(handle.fileno())
            if not stat.S_ISREG(before.st_mode) or before.st_size > maximum_bytes:
                raise ValueError(f"{label} is not a bounded regular file")
            content = handle.read(maximum_bytes + 1)
            after = os.fstat(handle.fileno())
        current = path.stat(follow_symlinks=False)
    except ValueError:
        raise
    except OSError as error:
        raise ValueError(f"{label} is unavailable") from error

    def signature(value: os.stat_result) -> tuple[int, int, int, int, int, int]:
        return (
            value.st_dev,
            value.st_ino,
            value.st_mode,
            value.st_size,
            value.st_mtime_ns,
            value.st_ctime_ns,
        )

    if (
        len(content) != before.st_size
        or len({signature(before), signature(after), signature(current)}) != 1
    ):
        raise ValueError(f"{label} changed while it was read")
    return content


def _pack_bits(bits: np.ndarray) -> int:
    return int.from_bytes(np.packbits(bits.astype(np.uint8), bitorder="big").tobytes(), "big")


def _phash64(gray: np.ndarray) -> int:
    resized = cv2.resize(gray, (32, 32), interpolation=cv2.INTER_AREA).astype(np.float32)
    low = cv2.dct(resized)[:8, :8].reshape(-1)
    median = float(np.median(low[1:]))
    return _pack_bits(low >= median)


def _dhash64(gray: np.ndarray) -> int:
    resized = cv2.resize(gray, (9, 8), interpolation=cv2.INTER_AREA)
    return _pack_bits(resized[:, 1:] >= resized[:, :-1])


def _descriptor(sample: _SourceSample) -> _Descriptor:
    content = _stable_regular_bytes(
        sample.path, maximum_bytes=MAX_SOURCE_MEDIA_BYTES, label="admitted media"
    )
    detail = sample.detail
    if (
        len(content) != detail.media_byte_size
        or hashlib.sha256(content).hexdigest() != detail.media_sha256
    ):
        raise ValueError("admitted media identity differs from P4-010")
    encoded = np.frombuffer(content, dtype=np.uint8)
    image = cv2.imdecode(encoded, cv2.IMREAD_COLOR_BGR | cv2.IMREAD_IGNORE_ORIENTATION)
    if image is None or image.ndim != 3 or image.shape[2] != 3:
        raise ValueError("admitted media cannot be decoded deterministically")
    if image.shape[:2] != (detail.height, detail.width):
        raise ValueError("decoded dimensions differ from P4-010")
    pixel_header = f"bgr-u8\x00{detail.width}\x00{detail.height}\x00".encode("ascii")
    decoded_pixel_sha256 = hashlib.sha256(pixel_header + image.tobytes(order="C")).hexdigest()
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    variants: list[tuple[int, int, bytes]] = []
    for value in (gray, cv2.flip(gray, 1)):
        thumbnail = cv2.resize(value, (16, 16), interpolation=cv2.INTER_AREA).tobytes(order="C")
        variants.append((_phash64(value), _dhash64(value), thumbnail))
    variants.sort()
    (phash, dhash, thumbnail), (alternate_phash, alternate_dhash, alternate_thumbnail) = variants
    return _Descriptor(
        global_id=_global_id(detail.source_id, detail.sample_id),
        detail=detail,
        decoded_pixel_sha256=decoded_pixel_sha256,
        phash=phash,
        dhash=dhash,
        thumbnail=thumbnail,
        alternate_phash=alternate_phash,
        alternate_dhash=alternate_dhash,
        alternate_thumbnail=alternate_thumbnail,
    )


def _groups(values: dict[str, list[_Descriptor]]) -> list[list[_Descriptor]]:
    return [
        sorted(group, key=lambda item: item.global_id)
        for group in values.values()
        if len(group) > 1
    ]


def _partition_crosses(items: list[_Descriptor]) -> bool:
    by_source: dict[str, set[str]] = defaultdict(set)
    for item in items:
        if item.detail.partition != "unreferenced":
            by_source[item.detail.source_id].add(item.detail.partition)
    return any(len(partitions) > 1 for partitions in by_source.values())


def _candidate_pair_crosses_publisher_partition(left: _Descriptor, right: _Descriptor) -> bool:
    return (
        left.detail.source_id == right.detail.source_id
        and left.detail.partition != right.detail.partition
        and "unreferenced" not in {left.detail.partition, right.detail.partition}
    )


def _evidence_summary(
    *,
    method: str,
    confidence: DependencyConfidence,
    disposition: DependencyDisposition,
    all_groups: dict[str, list[_Descriptor]],
) -> EvidenceSummary:
    repeated = _groups(all_groups)
    members = sum(len(group) for group in all_groups.values())
    return EvidenceSummary(
        method=method,
        confidence=confidence,
        disposition=disposition,
        distinct_groups=len(all_groups),
        grouped_members=members,
        repeated_groups=len(repeated),
        largest_group=max((len(group) for group in all_groups.values()), default=0),
        cross_publisher_partition_groups=sum(_partition_crosses(group) for group in repeated),
    )


def _component_members(
    union: _UnionFind, descriptors: tuple[_Descriptor, ...]
) -> list[list[_Descriptor]]:
    groups: dict[str, list[_Descriptor]] = defaultdict(list)
    for item in descriptors:
        groups[union.find(item.global_id)].append(item)
    return [sorted(group, key=lambda item: item.global_id) for group in groups.values()]


def _block_fragments(fingerprint: int) -> tuple[int, ...]:
    widths = (12,) * 7 + (11,) * 4
    if len(widths) != SIMILARITY_INDEX_BLOCKS or sum(widths) != 128:
        raise AssertionError("similarity index partition is invalid")
    result: list[int] = []
    offset = 0
    for width in widths:
        result.append((fingerprint >> offset) & ((1 << width) - 1))
        offset += width
    return tuple(result)


def _similarity_candidates(
    descriptors: tuple[_Descriptor, ...], base_union: _UnionFind
) -> tuple[list[tuple[_Descriptor, _Descriptor, int, int]], int, int]:
    buckets: dict[tuple[int, int], list[int]] = defaultdict(list)
    for index, item in enumerate(descriptors):
        keys = {
            (block, fragment)
            for phash, dhash, _ in item.orientation_variants
            for block, fragment in enumerate(_block_fragments((phash << 64) | dhash))
        }
        for key in sorted(keys):
            bucket = buckets[key]
            bucket.append(index)
            if len(bucket) > MAX_INDEX_BUCKET_MEMBERS:
                raise DependencyBoundError("similarity index bucket bound exceeded")
    seen: set[int] = set()
    pairs: list[tuple[_Descriptor, _Descriptor, int, int]] = []
    maximum_bucket = max((len(value) for value in buckets.values()), default=0)
    count = len(descriptors)
    for key in sorted(buckets):
        members = buckets[key]
        for position, left_index in enumerate(members):
            left = descriptors[left_index]
            for right_index in members[position + 1 :]:
                right = descriptors[right_index]
                if base_union.find(left.global_id) == base_union.find(right.global_id):
                    continue
                identity = left_index * count + right_index
                if identity in seen:
                    continue
                seen.add(identity)
                if len(seen) > MAX_INDEX_COMPARISONS:
                    raise DependencyBoundError("similarity comparison bound exceeded")
                qualifying: list[tuple[int, int]] = []
                for left_phash, left_dhash, left_thumbnail in left.orientation_variants:
                    left_fingerprint = (left_phash << 64) | left_dhash
                    for right_phash, right_dhash, right_thumbnail in right.orientation_variants:
                        right_fingerprint = (right_phash << 64) | right_dhash
                        hamming = (left_fingerprint ^ right_fingerprint).bit_count()
                        if hamming > SIMILARITY_HAMMING_RADIUS:
                            continue
                        thumbnail_l1 = sum(
                            abs(a - b) for a, b in zip(left_thumbnail, right_thumbnail, strict=True)
                        )
                        if thumbnail_l1 <= SIMILARITY_THUMBNAIL_MAE * 256:
                            qualifying.append((hamming, thumbnail_l1))
                if qualifying:
                    hamming, thumbnail_l1 = min(qualifying)
                    pairs.append((left, right, hamming, thumbnail_l1))
                    if len(pairs) > MAX_SIMILARITY_CANDIDATES:
                        raise DependencyBoundError("similarity candidate bound exceeded")
    pairs.sort(key=lambda item: (item[0].global_id, item[1].global_id))
    return pairs, len(seen), maximum_bucket


def _detail_line(value: JsonValue) -> bytes:
    return canonical_bytes(value, max_bytes=64 * 1024) + b"\n"


def _analyze_descriptors(
    descriptors: tuple[_Descriptor, ...], *, runner_sha256: str
) -> DependencyArtifacts:
    if not descriptors or len(descriptors) > MAX_DEPENDENCY_SAMPLES:
        raise DependencyBoundError("dependency sample bound exceeded")
    identities = [item.global_id for item in descriptors]
    if len(set(identities)) != len(identities):
        raise ValueError("dependency sample identities are duplicated")
    union = _UnionFind(identities)
    exact: dict[str, list[_Descriptor]] = defaultdict(list)
    pixels: dict[str, list[_Descriptor]] = defaultdict(list)
    publishers: dict[tuple[str, str, str], list[_Descriptor]] = defaultdict(list)
    observed_methods: set[tuple[str, str]] = set()
    for item in descriptors:
        exact[item.detail.media_sha256].append(item)
        pixels[item.decoded_pixel_sha256].append(item)
        for method, key in item.detail.groups:
            observed_methods.add((item.detail.source_id, method))
            publishers[(item.detail.source_id, method, key)].append(item)
    if observed_methods != _EXPECTED_METHODS:
        raise ValueError("publisher dependency methods differ from the frozen policy")
    for groups in (exact, pixels):
        for members in _groups(groups):
            for member in members[1:]:
                union.union(members[0].global_id, member.global_id)
    for (source_id, method, _), members in publishers.items():
        if (source_id, method) in _AUTO_CONNECT_METHODS and len(members) > 1:
            for member in members[1:]:
                union.union(members[0].global_id, member.global_id)
    candidates, comparisons, maximum_bucket = _similarity_candidates(descriptors, union)
    components = _component_members(union, descriptors)
    component_id_by_sample: dict[str, str] = {}
    for members in components:
        component_id = (
            "component-"
            + hashlib.sha256(
                b"\x00".join(item.global_id.encode("ascii") for item in members)
            ).hexdigest()
        )
        for member in members:
            component_id_by_sample[member.global_id] = component_id
    candidate_components = _UnionFind(sorted(set(component_id_by_sample.values())))
    component_pairs: set[tuple[str, str]] = set()
    for left, right, _, _ in candidates:
        pair = tuple(
            sorted(
                (component_id_by_sample[left.global_id], component_id_by_sample[right.global_id])
            )
        )
        component_pairs.add(cast(tuple[str, str], pair))
        candidate_components.union(pair[0], pair[1])
    candidate_cluster_map: dict[str, set[str]] = defaultdict(set)
    involved_components = {item for pair in component_pairs for item in pair}
    for component_id in involved_components:
        candidate_cluster_map[candidate_components.find(component_id)].add(component_id)
    candidate_clusters = [value for value in candidate_cluster_map.values() if len(value) > 1]

    detail = bytearray()
    detail.extend(
        _detail_line(
            {
                "characterization_detail_sha256": P4_010B_DETAIL_SHA256,
                "characterization_report_sha256": P4_010B_REPORT_SHA256,
                "policy_sha256": dependency_policy_sha256(),
                "record_type": "header",
                "runner_bundle_sha256": runner_sha256,
                "schema_version": DEPENDENCY_ANALYSIS_SCHEMA_VERSION,
            }
        )
    )
    for item in descriptors:
        detail.extend(
            _detail_line(
                {
                    "annotation_state": item.detail.annotation_state,
                    "decoded_pixel_sha256": item.decoded_pixel_sha256,
                    "global_sample_id": item.global_id,
                    "groups": [
                        {"key_sha256": key, "method": method} for method, key in item.detail.groups
                    ],
                    "media_sha256": item.detail.media_sha256,
                    "partition": item.detail.partition,
                    "record_type": "sample",
                    "source_id": item.detail.source_id,
                    "source_sample_id": item.detail.sample_id,
                    "orientation_variants": [
                        {
                            "dhash_hex": f"{dhash:016x}",
                            "phash_hex": f"{phash:016x}",
                            "thumbnail_hex": thumbnail.hex(),
                        }
                        for phash, dhash, thumbnail in item.orientation_variants
                    ],
                }
            )
        )
    for left, right, hamming, thumbnail_l1 in candidates:
        detail.extend(
            _detail_line(
                {
                    "confidence": DependencyConfidence.AMBIGUOUS.value,
                    "disposition": DependencyDisposition.P4_012_REVIEW.value,
                    "fingerprint_hamming": hamming,
                    "record_type": "similarity-candidate",
                    "sample_ids": [left.global_id, right.global_id],
                    "thumbnail_l1": thumbnail_l1,
                }
            )
        )
    for item in descriptors:
        detail.extend(
            _detail_line(
                {
                    "component_id": component_id_by_sample[item.global_id],
                    "global_sample_id": item.global_id,
                    "record_type": "dependency-component-membership",
                }
            )
        )
    detail.extend(
        _detail_line(
            {
                "candidate_pairs": len(candidates),
                "component_pairs": len(component_pairs),
                "index_comparisons": comparisons,
                "media_scanned": len(descriptors),
                "record_type": "footer",
            }
        )
    )
    if len(detail) > MAX_DEPENDENCY_DETAIL_BYTES:
        raise DependencyBoundError("protected dependency detail bound exceeded")

    source_summaries: list[SourceDependencySummary] = []
    by_source: dict[str, list[_Descriptor]] = defaultdict(list)
    for item in descriptors:
        by_source[item.detail.source_id].append(item)
    dispositions = {
        DependencyDisposition.AUTO_CONNECTED: DependencyConfidence.SOURCE_PROVIDED,
        DependencyDisposition.CONTEXT_ONLY: DependencyConfidence.SOURCE_PROVIDED,
        DependencyDisposition.IGNORED: DependencyConfidence.UNKNOWN,
    }
    for source_id, members in by_source.items():
        evidence: list[EvidenceSummary] = []
        methods = sorted(method for source, method in observed_methods if source == source_id)
        for method in methods:
            method_key = (source_id, method)
            disposition = (
                DependencyDisposition.AUTO_CONNECTED
                if method_key in _AUTO_CONNECT_METHODS
                else DependencyDisposition.CONTEXT_ONLY
                if method_key in _CONTEXT_ONLY_METHODS
                else DependencyDisposition.IGNORED
            )
            grouped = {
                digest: values
                for (source, observed_method, digest), values in publishers.items()
                if source == source_id and observed_method == method
            }
            evidence.append(
                _evidence_summary(
                    method=method,
                    confidence=dispositions[disposition],
                    disposition=disposition,
                    all_groups=grouped,
                )
            )
        source_summaries.append(
            SourceDependencySummary(
                source_id=source_id,
                media_scanned=len(members),
                referenced_media=sum(
                    item.detail.annotation_state == "REFERENCED" for item in members
                ),
                unreferenced_media=sum(
                    item.detail.annotation_state == "UNREFERENCED" for item in members
                ),
                evidence=tuple(evidence),
            )
        )
    exact_summary = _evidence_summary(
        method="exact-media-bytes",
        confidence=DependencyConfidence.PROVEN,
        disposition=DependencyDisposition.AUTO_CONNECTED,
        all_groups=exact,
    )
    pixel_summary = _evidence_summary(
        method="exact-decoded-pixels",
        confidence=DependencyConfidence.CONSERVATIVE,
        disposition=DependencyDisposition.AUTO_CONNECTED,
        all_groups=pixels,
    )
    similarity = SimilaritySummary(
        candidate_pairs=len(candidates),
        candidate_component_pairs=len(component_pairs),
        candidate_clusters=len(candidate_clusters),
        clustered_components=sum(len(item) for item in candidate_clusters),
        largest_candidate_cluster_components=max(
            (len(item) for item in candidate_clusters), default=0
        ),
        cross_source_pairs=sum(
            left.detail.source_id != right.detail.source_id for left, right, _, _ in candidates
        ),
        cross_publisher_partition_pairs=sum(
            _candidate_pair_crosses_publisher_partition(left, right)
            for left, right, _, _ in candidates
        ),
        index_comparisons=comparisons,
        maximum_bucket_members=maximum_bucket,
    )
    report = DataDependencyReportV1(
        outcome=DependencyOutcome.COMPLETE,
        runner_bundle_sha256=runner_sha256,
        policy_sha256=dependency_policy_sha256(),
        characterization_report_sha256=P4_010B_REPORT_SHA256,
        characterization_detail_sha256=P4_010B_DETAIL_SHA256,
        protected_detail_sha256=hashlib.sha256(detail).hexdigest(),
        protected_detail_byte_size=len(detail),
        total_media_scanned=len(descriptors),
        exact_media_evidence=exact_summary,
        exact_decoded_pixel_evidence=pixel_summary,
        connected_components=ComponentSummary(
            components=len(components),
            non_singleton_components=sum(len(group) > 1 for group in components),
            largest_component=max(len(group) for group in components),
            cross_source_components=sum(
                len({item.detail.source_id for item in group}) > 1 for group in components
            ),
            cross_publisher_partition_components=sum(
                _partition_crosses(group) for group in components
            ),
        ),
        similarity=similarity,
        sources=tuple(source_summaries),
        explicit_unknowns=(
            "camera identity",
            "capture timing",
            "facility identity",
            "physical scene identity",
            "temporal sequence",
        ),
    )
    return DependencyArtifacts(report=report, protected_detail=bytes(detail))


def analyze_admitted_dependencies(
    *, repository_root: Path, storage_volume: Path
) -> DependencyArtifacts:
    """Scan exact admitted inputs sequentially and fail rather than publish partial output."""

    runner_before = dependency_runner_digest(repository_root)
    workspace = open_modeling_workspace(repository_root, storage_volume=storage_volume)
    before = _verify_all_inputs(workspace)
    try:
        _, detail_records = _load_characterization_detail(workspace)
    except (OSError, TypeError, ValueError) as error:
        raise CharacterizationBindingError("P4-010 evidence binding failed") from error
    samples = _source_samples(before, detail_records)
    cv2.setNumThreads(1)
    cv2.setUseOptimized(False)
    cv2.ocl.setUseOpenCL(False)
    descriptors = tuple(_descriptor(sample) for sample in samples)
    after = _verify_all_inputs(workspace)
    if any(after[key].record != before[key].record for key in before):
        raise ModelInputAdmissionError(AdmissionErrorCode.ADMITTED_STATE_CORRUPT)
    runner_after = dependency_runner_digest(repository_root)
    if not hmac.compare_digest(runner_before, runner_after):
        raise ValueError("dependency runner changed during execution")
    return _analyze_descriptors(descriptors, runner_sha256=runner_after)


def _runner_files(repository_root: Path) -> tuple[tuple[PurePosixPath, bytes], ...]:
    values: list[tuple[PurePosixPath, bytes]] = []
    fixed = (
        PurePosixPath("pyproject.toml"),
        PurePosixPath("uv.lock"),
        PurePosixPath("scripts/phase4_analyze_dependencies.py"),
    )
    for relative in fixed:
        values.append(
            (
                relative,
                _stable_regular_bytes(
                    repository_root / relative,
                    maximum_bytes=MAX_DEPENDENCY_RUNNER_FILE_BYTES,
                    label="dependency runner file",
                ),
            )
        )
    source_root = repository_root / "src" / "warehouse_vpc"
    for path in sorted(source_root.rglob("*.py"), key=lambda item: item.as_posix().encode("utf-8")):
        if path.is_symlink():
            raise ValueError("dependency runner source cannot be a symbolic link")
        relative = PurePosixPath(path.relative_to(repository_root).as_posix())
        values.append(
            (
                relative,
                _stable_regular_bytes(
                    path,
                    maximum_bytes=MAX_DEPENDENCY_RUNNER_FILE_BYTES,
                    label="dependency runner source",
                ),
            )
        )
    if len({item[0] for item in values}) != len(values):
        raise ValueError("dependency runner files are duplicated")
    return tuple(values)


def dependency_runner_digest(repository_root: Path) -> str:
    if not repository_root.is_absolute() or repository_root.is_symlink():
        raise ValueError("dependency repository root is invalid")
    root = repository_root.resolve(strict=True)
    if root != repository_root or not root.is_dir():
        raise ValueError("dependency repository root is not canonical")
    interpreter = Path(sys.executable).resolve(strict=True)
    runtime: JsonValue = {
        "byteorder": sys.byteorder,
        "dependency-versions": [
            {"name": name, "version": importlib.metadata.version(name)}
            for name in ("numpy", "opencv-python", "pydantic", "pydantic-core", "PyYAML", "rfc8785")
        ],
        "implementation": sys.implementation.name,
        "implementation-cache-tag": sys.implementation.cache_tag or "none",
        "machine": platform.machine(),
        "python-executable-sha256": hashlib.sha256(
            _stable_regular_bytes(
                interpreter, maximum_bytes=64 * 1024 * 1024, label="dependency interpreter"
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


def dependency_module_provenance_is_exact(repository_root: Path) -> bool:
    for name, module in sorted(sys.modules.items()):
        if not (name == "warehouse_vpc" or name.startswith("warehouse_vpc.")):
            continue
        loader = getattr(module, "__loader__", None)
        module_file = getattr(module, "__file__", None)
        loaded_sha = getattr(loader, "warehouse_vpc_source_sha256", None)
        if (
            getattr(loader, "warehouse_vpc_source_only", False) is not True
            or not isinstance(module_file, str)
            or not isinstance(loaded_sha, str)
        ):
            return False
        try:
            path = Path(module_file).resolve(strict=True)
            path.relative_to(repository_root / "src" / "warehouse_vpc")
            current = _stable_regular_bytes(
                path,
                maximum_bytes=MAX_DEPENDENCY_RUNNER_FILE_BYTES,
                label="loaded dependency source",
            )
        except (OSError, ValueError):
            return False
        if not hmac.compare_digest(hashlib.sha256(current).hexdigest(), loaded_sha):
            return False
    return True


def _artifact_root(workspace: ModelingWorkspace) -> Path:
    root = workspace.runs / "p4-011-dependencies"
    root.mkdir(mode=0o700, exist_ok=True)
    value = root.stat(follow_symlinks=False)
    if (
        root.is_symlink()
        or not stat.S_ISDIR(value.st_mode)
        or value.st_uid != os.getuid()
        or value.st_mode & 0o077
    ):
        raise ValueError("dependency artifact directory is unsafe")
    return root


def _persist_exact(root: Path, destination: Path, payload: bytes) -> Path:
    if destination.exists():
        current = _stable_regular_bytes(
            destination, maximum_bytes=len(payload), label="dependency artifact"
        )
        value = destination.stat(follow_symlinks=False)
        if stat.S_IMODE(value.st_mode) != 0o600 or current != payload:
            raise ValueError("dependency artifact identity conflicts with existing bytes")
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


def persist_dependency_artifacts(
    artifacts: DependencyArtifacts, *, repository_root: Path, storage_volume: Path
) -> DependencyPersistence:
    if artifacts.report.outcome is not DependencyOutcome.COMPLETE:
        raise ValueError("only complete dependency analysis may be persisted")
    if (
        artifacts.report.protected_detail_sha256 is None
        or artifacts.report.protected_detail_byte_size != len(artifacts.protected_detail)
        or hashlib.sha256(artifacts.protected_detail).hexdigest()
        != artifacts.report.protected_detail_sha256
    ):
        raise ValueError("protected dependency detail identity is invalid")
    workspace = open_modeling_workspace(repository_root, storage_volume=storage_volume)
    root = _artifact_root(workspace)
    detail = _persist_exact(
        root,
        root / f"detail-{artifacts.report.protected_detail_sha256}.jsonl",
        artifacts.protected_detail,
    )
    report = _persist_exact(
        root,
        root / f"report-{artifacts.report.content_digest}.json",
        artifacts.report.canonical_bytes(),
    )
    return DependencyPersistence(report_path=report, protected_detail_path=detail)


def verify_dependency_persistence(
    report: DataDependencyReportV1, *, repository_root: Path, storage_volume: Path
) -> DependencyPersistence:
    if (
        report.outcome is not DependencyOutcome.COMPLETE
        or report.protected_detail_sha256 is None
        or report.protected_detail_byte_size is None
    ):
        raise ValueError("only complete dependency persistence can be verified")
    workspace = open_modeling_workspace(repository_root, storage_volume=storage_volume)
    root = _artifact_root(workspace)
    result = DependencyPersistence(
        report_path=root / f"report-{report.content_digest}.json",
        protected_detail_path=root / f"detail-{report.protected_detail_sha256}.jsonl",
    )
    for path, maximum, digest, expected in (
        (
            result.report_path,
            len(report.canonical_bytes()),
            report.content_digest,
            report.canonical_bytes(),
        ),
        (
            result.protected_detail_path,
            report.protected_detail_byte_size,
            report.protected_detail_sha256,
            None,
        ),
    ):
        content = _stable_regular_bytes(path, maximum_bytes=maximum, label="dependency persistence")
        value = path.stat(follow_symlinks=False)
        if (
            stat.S_IMODE(value.st_mode) != 0o600
            or len(content) != maximum
            or hashlib.sha256(content).hexdigest() != digest
            or (expected is not None and content != expected)
        ):
            raise ValueError("dependency persistence identity is invalid")
    return result


def _failed(code: DependencyFailureCode) -> DataDependencyReportV1:
    return DataDependencyReportV1(
        outcome=DependencyOutcome.FAILED, failure_code=code, sources=(), explicit_unknowns=()
    )


def _canonical_execution_paths(
    *, python_executable: Path, entry_point: Path, repository_root: Path
) -> tuple[Path, Path, Path]:
    if any(not item.is_absolute() for item in (python_executable, entry_point, repository_root)):
        raise ValueError("dependency runner paths must be absolute")
    root = repository_root.resolve(strict=True)
    canonical_entry = root / "scripts" / "phase4_analyze_dependencies.py"
    canonical_python = root / ".venv" / "bin" / "python"
    if (
        root != repository_root
        or repository_root.is_symlink()
        or entry_point.is_symlink()
        or entry_point.resolve(strict=True) != canonical_entry
        or python_executable.resolve(strict=True) != canonical_python.resolve(strict=True)
    ):
        raise ValueError("dependency runner path is not canonical")
    value = canonical_python.resolve(strict=True).stat(follow_symlinks=False)
    if (
        canonical_python.resolve(strict=True).is_symlink()
        or not stat.S_ISREG(value.st_mode)
        or value.st_uid != os.getuid()
        or value.st_mode & 0o022
        or not value.st_mode & stat.S_IXUSR
    ):
        raise ValueError("dependency interpreter is unsafe")
    return canonical_python, canonical_entry, root


def build_sandboxed_dependency_command(
    *, python_executable: Path, entry_point: Path, repository_root: Path, storage_volume: Path
) -> tuple[str, ...]:
    if not storage_volume.is_absolute():
        raise ValueError("dependency storage path must be absolute")
    interpreter, entry, root = _canonical_execution_paths(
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
        "--repository-root",
        os.fspath(root),
        "--storage-volume",
        os.fspath(storage_volume),
    )


def execute_network_denied_dependency_analysis(
    *, repository_root: Path, storage_volume: Path
) -> DataDependencyReportV1:
    if os.environ.get(_NETWORK_SANDBOX_MARKER) != "1":
        return _failed(DependencyFailureCode.SANDBOX_EXECUTION_FAILED)
    if sys.flags.isolated != 1 or not dependency_module_provenance_is_exact(repository_root):
        return _failed(DependencyFailureCode.RUNNER_INTEGRITY_FAILED)
    try:
        artifacts = analyze_admitted_dependencies(
            repository_root=repository_root, storage_volume=storage_volume
        )
    except CharacterizationBindingError:
        return _failed(DependencyFailureCode.CHARACTERIZATION_BINDING_FAILED)
    except ModelInputAdmissionError:
        return _failed(DependencyFailureCode.INPUT_VERIFICATION_FAILED)
    except DependencyBoundError:
        return _failed(DependencyFailureCode.BOUND_EXCEEDED)
    except (OSError, SourceAdapterError, TypeError, ValueError):
        return _failed(DependencyFailureCode.SOURCE_SCAN_FAILED)
    try:
        persist_dependency_artifacts(
            artifacts, repository_root=repository_root, storage_volume=storage_volume
        )
        return artifacts.report
    except (ModelInputAdmissionError, OSError, TypeError, ValueError):
        return _failed(DependencyFailureCode.REPORT_PERSISTENCE_FAILED)


def run_sandboxed_dependency_analysis(
    *, python_executable: Path, entry_point: Path, repository_root: Path, storage_volume: Path
) -> DataDependencyReportV1:
    if sys.flags.isolated != 1 or not dependency_module_provenance_is_exact(repository_root):
        return _failed(DependencyFailureCode.RUNNER_INTEGRITY_FAILED)
    try:
        command = build_sandboxed_dependency_command(
            python_executable=python_executable,
            entry_point=entry_point,
            repository_root=repository_root,
            storage_volume=storage_volume,
        )
        before = dependency_runner_digest(repository_root)
    except (OSError, TypeError, ValueError):
        return _failed(DependencyFailureCode.RUNNER_INTEGRITY_FAILED)
    try:
        completed = subprocess.run(
            command,
            check=False,
            capture_output=True,
            timeout=DEPENDENCY_WALL_TIME_SECONDS,
            env={"LANG": "C", "LC_ALL": "C", _NETWORK_SANDBOX_MARKER: "1"},
        )
        after = dependency_runner_digest(repository_root)
        if (
            before != after
            or completed.returncode not in {0, 1}
            or completed.stderr
            or not completed.stdout
        ):
            return _failed(DependencyFailureCode.SANDBOX_EXECUTION_FAILED)
        report = DataDependencyReportV1.from_json(completed.stdout)
        if completed.returncode != (0 if report.outcome is DependencyOutcome.COMPLETE else 1):
            return _failed(DependencyFailureCode.SANDBOX_EXECUTION_FAILED)
        if report.outcome is DependencyOutcome.COMPLETE:
            if report.runner_bundle_sha256 != before:
                return _failed(DependencyFailureCode.RUNNER_INTEGRITY_FAILED)
            verify_dependency_persistence(
                report, repository_root=repository_root, storage_volume=storage_volume
            )
        return report
    except subprocess.TimeoutExpired:
        try:
            if dependency_runner_digest(repository_root) != before:
                return _failed(DependencyFailureCode.RUNNER_INTEGRITY_FAILED)
        except (OSError, TypeError, ValueError):
            return _failed(DependencyFailureCode.RUNNER_INTEGRITY_FAILED)
        return _failed(DependencyFailureCode.SANDBOX_EXECUTION_FAILED)
    except (OSError, TypeError, ValueError):
        try:
            if dependency_runner_digest(repository_root) != before:
                return _failed(DependencyFailureCode.RUNNER_INTEGRITY_FAILED)
        except (OSError, TypeError, ValueError):
            return _failed(DependencyFailureCode.RUNNER_INTEGRITY_FAILED)
        return _failed(DependencyFailureCode.SANDBOX_EXECUTION_FAILED)


__all__ = [
    "DEPENDENCY_ANALYSIS_SCHEMA_VERSION",
    "CharacterizationBindingError",
    "DataDependencyReportV1",
    "DependencyArtifacts",
    "DependencyBoundError",
    "DependencyConfidence",
    "DependencyDisposition",
    "DependencyFailureCode",
    "DependencyOutcome",
    "DependencyPersistence",
    "analyze_admitted_dependencies",
    "build_sandboxed_dependency_command",
    "dependency_policy_sha256",
    "dependency_runner_digest",
    "execute_network_denied_dependency_analysis",
    "persist_dependency_artifacts",
    "run_sandboxed_dependency_analysis",
    "verify_dependency_persistence",
]
