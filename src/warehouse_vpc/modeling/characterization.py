"""Deterministic, path-safe P4-010 characterization of exact admitted corpora."""

from __future__ import annotations

import hashlib
import hmac
import importlib.metadata
import os
import platform
import re
import stat
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import Annotated, Literal, cast

import yaml
from pydantic import Field, Strict, StringConstraints, field_validator, model_validator

from warehouse_vpc.contracts.canonical import (
    JsonValue,
    canonical_bytes,
    canonical_sha256,
    parse_json_strict,
)
from warehouse_vpc.contracts.envelope import Sha256Digest
from warehouse_vpc.contracts.model import ContractModel
from warehouse_vpc.modeling.annotations import (
    AnnotationCoverage,
    SourceAdapterMetadata,
    SourceAnnotation,
)
from warehouse_vpc.modeling.construction_ppe import (
    CONSTRUCTION_PPE_DOCUMENTATION_SHA256,
    CONSTRUCTION_PPE_INVENTORY_SHA256,
    CONSTRUCTION_PPE_METADATA_SHA256,
    CONSTRUCTION_PPE_SHA256,
    CONSTRUCTION_PPE_SOURCE_MANIFEST_SHA256,
)
from warehouse_vpc.modeling.intake import (
    AdmissionErrorCode,
    AdmissionResult,
    ModelingWorkspace,
    ModelInputAdmissionError,
    open_modeling_workspace,
    verify_admitted_input,
)
from warehouse_vpc.modeling.manifests import ManifestKind, ManifestReference
from warehouse_vpc.modeling.source_adapters import (
    CONSTRUCTION_PPE_CLASS_NAMES,
    CONSTRUCTION_PPE_PARTITIONS,
    MAX_SOURCE_LABEL_BYTES,
    CocoSourceAdapter,
    ConstructionPpeSourceAdapter,
    SourceAdapterError,
    YoloDirectorySourceAdapter,
    coco_source_contexts,
    inspect_voc_source_record,
    parse_voc_source_annotation,
    read_bounded_source_bytes,
    source_media_identity,
    source_sample_identity,
)

CHARACTERIZATION_SCHEMA_VERSION = 1
MAX_CHARACTERIZATION_REPORT_BYTES = 256 * 1024
MAX_CHARACTERIZATION_DETAIL_BYTES = 128 * 1024 * 1024
MAX_CHARACTERIZATION_RUNNER_FILE_BYTES = 2 * 1024 * 1024
CHARACTERIZATION_WALL_TIME_SECONDS = 4 * 60 * 60
_NETWORK_SANDBOX_MARKER = "WAREHOUSE_VPC_P4_010_NETWORK_SANDBOX"
_NETWORK_SANDBOX_PROFILE = "(version 1)(allow default)(deny network*)"
_PUBLISHER_PREFIX = re.compile(r"^(?P<prefix>.+)\.rf\.[0-9a-f]{32}$")
_PPM = 1_000_000

ADDVERB_SHA256 = "f7bed14c48a8dc30f2ae3c9ca7f0e5b83fd498da3c334ae48674a4c3c3b8e901"
ADDVERB_SOURCE_MANIFEST_SHA256 = "899bad6aac4fe81a19ad46473a335d74cb92b62ff3f214e26f64b762f11e33cb"
ADDVERB_INVENTORY_SHA256 = "cd4efbe4a10e912719506e706f245290f73c6f2ab83290ec852cacab45948451"
ADDVERB_CLASS_NAMES = ("AMR", "cart", "forklift", "ladder", "pallet", "palletjack", "person")

SH17_SHA256 = "4747f51cac891a59a55c354a7b0f3c3addb4478ab214e74c16f26a6a205abf73"
SH17_SOURCE_MANIFEST_SHA256 = "9258424eafa0bb6c201082cca645157c8cf29eafbaa7e4045be259f7ce8a1938"
SH17_INVENTORY_SHA256 = "2cb9959364fe29787b0c9fa38e6c7882088859aaff4636b30b7f3f0a092a4ad7"
_HISTORICAL_COUNTING_POLICY_SHA256 = (
    "47da8e241bf2e99b516433da7fa30f93cadeaa2e023620e3625a84303ec8f2c7"
)

LOCO_MEDIA_SHA256 = "f3629d989071b824edc63e000f45ccc5826cfbb201a338f16ed87ab3e10bcdcf"
LOCO_MEDIA_SOURCE_MANIFEST_SHA256 = (
    "3becf1e563fbd4c75eeae9c8ba7073f8001fa6c23d86841355889c48befb14ca"
)
LOCO_MEDIA_INVENTORY_SHA256 = "80133ae58c402139604a3438fa787192a9b7d09a50448293ad01481ad61940dc"
LOCO_ANNOTATION_SHA256 = "5a794d2e61f308150039e3e1953bc57e8fad208bb3e2b9117245230ec1c22054"
LOCO_ANNOTATION_SOURCE_MANIFEST_SHA256 = (
    "685e304fc772eac9112db464ebc58b7f5b5ebcc7d945b64232a07962adce3815"
)

_HISTORICAL_SOURCE_CONTRACTS = {
    "addverb-warehouse": (
        "yolo-directory-v1",
        "93669cd9dd366c85dd7d80b51685eb54f4ed1c9fbe9e60a30c4051c830ca35fd",
        ((ADDVERB_SHA256, ADDVERB_SOURCE_MANIFEST_SHA256, ADDVERB_INVENTORY_SHA256),),
    ),
    "loco": (
        "coco-detection-v1",
        "f95ddc010f1700f798bb15ab141452dfd78027897ab50361e73d1c7def19267a",
        (
            (
                LOCO_ANNOTATION_SHA256,
                LOCO_ANNOTATION_SOURCE_MANIFEST_SHA256,
                "f77381cf2cd4a59b500f8f4d7a1bd98a9996b6700e462656c453876ad88ba3d2",
            ),
            (
                LOCO_MEDIA_SHA256,
                LOCO_MEDIA_SOURCE_MANIFEST_SHA256,
                LOCO_MEDIA_INVENTORY_SHA256,
            ),
        ),
    ),
    "sh17": (
        "pascal-voc-v1",
        "2ab6e92e036f10568c22c42d15bc8a83c661e797c7de1d370e08f42743643176",
        ((SH17_SHA256, SH17_SOURCE_MANIFEST_SHA256, SH17_INVENTORY_SHA256),),
    ),
}

_RUNNER_SOURCE_PATHS = tuple(
    PurePosixPath(value)
    for value in (
        "pyproject.toml",
        "uv.lock",
        "scripts/phase4_characterize_data.py",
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
        "src/warehouse_vpc/modeling/evaluation.py",
        "src/warehouse_vpc/modeling/intake.py",
        "src/warehouse_vpc/modeling/manifests.py",
        "src/warehouse_vpc/modeling/real_smoke.py",
        "src/warehouse_vpc/modeling/source_adapters.py",
        "src/warehouse_vpc/modeling/splits.py",
        "src/warehouse_vpc/modeling/training.py",
    )
)
_RUNNER_DISTRIBUTIONS = (
    "pydantic",
    "pydantic-core",
    "PyYAML",
    "rfc8785",
)
_REQUIRED_MODULE_PATHS = {
    "warehouse_vpc": PurePosixPath("src/warehouse_vpc/__init__.py"),
    "warehouse_vpc.contracts": PurePosixPath("src/warehouse_vpc/contracts/__init__.py"),
    "warehouse_vpc.contracts.canonical": PurePosixPath("src/warehouse_vpc/contracts/canonical.py"),
    "warehouse_vpc.contracts.envelope": PurePosixPath("src/warehouse_vpc/contracts/envelope.py"),
    "warehouse_vpc.contracts.model": PurePosixPath("src/warehouse_vpc/contracts/model.py"),
    "warehouse_vpc.modeling": PurePosixPath("src/warehouse_vpc/modeling/__init__.py"),
    "warehouse_vpc.modeling.annotations": PurePosixPath(
        "src/warehouse_vpc/modeling/annotations.py"
    ),
    "warehouse_vpc.modeling.characterization": PurePosixPath(
        "src/warehouse_vpc/modeling/characterization.py"
    ),
    "warehouse_vpc.modeling.construction_ppe": PurePosixPath(
        "src/warehouse_vpc/modeling/construction_ppe.py"
    ),
    "warehouse_vpc.modeling.intake": PurePosixPath("src/warehouse_vpc/modeling/intake.py"),
    "warehouse_vpc.modeling.manifests": PurePosixPath("src/warehouse_vpc/modeling/manifests.py"),
    "warehouse_vpc.modeling.source_adapters": PurePosixPath(
        "src/warehouse_vpc/modeling/source_adapters.py"
    ),
}

type SafeName = Annotated[
    str,
    StringConstraints(strict=True, min_length=1, max_length=256, pattern=r"^[^\x00-\x1f\x7f]+$"),
]
type SafeToken = Annotated[
    str,
    StringConstraints(
        strict=True,
        min_length=1,
        max_length=128,
        pattern=r"^[a-z][a-z0-9]*(?:[._-][a-z0-9]+)*$",
    ),
]
type NonNegativeCount = Annotated[int, Strict(), Field(ge=0, le=(2**53) - 1)]
type PositiveCount = Annotated[int, Strict(), Field(ge=1, le=(2**53) - 1)]
type ImageDimension = Annotated[int, Strict(), Field(ge=1, le=32_768)]
type ProtectedDetailSize = Annotated[
    int, Strict(), Field(ge=1, le=MAX_CHARACTERIZATION_DETAIL_BYTES)
]


class CharacterizationOutcome(StrEnum):
    COMPLETE = "COMPLETE"
    FAILED = "FAILED"


class CharacterizationFailureCode(StrEnum):
    INPUT_VERIFICATION_FAILED = "input-verification-failed"
    SOURCE_SCAN_FAILED = "source-scan-failed"
    RUNNER_INTEGRITY_FAILED = "runner-integrity-failed"
    SANDBOX_EXECUTION_FAILED = "sandbox-execution-failed"
    REPORT_PERSISTENCE_FAILED = "report-persistence-failed"


class NamedCount(ContractModel):
    name: SafeName
    count: NonNegativeCount


class AdmittedInputBinding(ContractModel):
    blob_sha256: Sha256Digest
    source_manifest_sha256: Sha256Digest
    content_inventory_sha256: Sha256Digest
    archive_member_count: NonNegativeCount
    extracted_byte_size: NonNegativeCount


class ImageDimensionSummary(ContractModel):
    distinct_pairs: PositiveCount
    minimum_width: ImageDimension
    maximum_width: ImageDimension
    minimum_height: ImageDimension
    maximum_height: ImageDimension

    @model_validator(mode="after")
    def _validate_ranges(self) -> ImageDimensionSummary:
        if self.minimum_width > self.maximum_width or self.minimum_height > self.maximum_height:
            raise ValueError("image dimension summary is inconsistent")
        return self


class BoxDimensionSummary(ContractModel):
    valid_box_count: PositiveCount
    minimum_width_ppm: NonNegativeCount
    maximum_width_ppm: NonNegativeCount
    minimum_height_ppm: NonNegativeCount
    maximum_height_ppm: NonNegativeCount
    minimum_area_ppm: NonNegativeCount
    maximum_area_ppm: NonNegativeCount
    frame_edge_touch_count: NonNegativeCount

    @model_validator(mode="after")
    def _validate_ranges(self) -> BoxDimensionSummary:
        if (
            self.maximum_width_ppm > _PPM
            or self.maximum_height_ppm > _PPM
            or self.maximum_area_ppm > _PPM
            or self.minimum_width_ppm > self.maximum_width_ppm
            or self.minimum_height_ppm > self.maximum_height_ppm
            or self.minimum_area_ppm > self.maximum_area_ppm
            or self.frame_edge_touch_count > self.valid_box_count
        ):
            raise ValueError("box dimension summary is inconsistent")
        return self


class ExactDuplicateSummary(ContractModel):
    unique_payloads: NonNegativeCount
    duplicate_groups: NonNegativeCount
    redundant_members: NonNegativeCount
    cross_partition_groups: NonNegativeCount

    @model_validator(mode="after")
    def _validate_counts(self) -> ExactDuplicateSummary:
        if (
            self.duplicate_groups > self.unique_payloads
            or self.redundant_members < self.duplicate_groups
            or self.cross_partition_groups > self.duplicate_groups
        ):
            raise ValueError("exact duplicate summary is inconsistent")
        return self


class PublisherGroupingSummary(ContractModel):
    method: SafeToken
    grouped_members: NonNegativeCount
    distinct_groups: NonNegativeCount
    repeated_groups: NonNegativeCount
    largest_group: NonNegativeCount
    cross_partition_groups: NonNegativeCount

    @model_validator(mode="after")
    def _validate_counts(self) -> PublisherGroupingSummary:
        if (
            self.distinct_groups > self.grouped_members
            or self.repeated_groups > self.distinct_groups
            or self.cross_partition_groups > self.repeated_groups
            or (self.distinct_groups == 0) != (self.largest_group == 0)
            or self.largest_group > self.grouped_members
        ):
            raise ValueError("publisher grouping summary is inconsistent")
        return self


class SourceCharacterizationFacts(ContractModel):
    source_id: SafeToken
    adapter_id: SafeToken
    adapter_query_sha256: Sha256Digest
    annotation_coverage: Literal[AnnotationCoverage.UNKNOWN] = AnnotationCoverage.UNKNOWN
    input_bindings: tuple[AdmittedInputBinding, ...] = Field(min_length=1, max_length=2)
    total_media_files: NonNegativeCount
    annotation_records: NonNegativeCount
    unreferenced_media_files: NonNegativeCount
    unreferenced_annotation_records: NonNegativeCount = 0
    adapter_accepted_records: NonNegativeCount
    adapter_rejected_records: NonNegativeCount
    declared_annotations: NonNegativeCount
    unreferenced_declared_annotations: NonNegativeCount = 0
    valid_box_annotations: NonNegativeCount
    empty_annotation_records: NonNegativeCount
    unreferenced_empty_annotation_records: NonNegativeCount = 0
    literal_label_counts: tuple[NamedCount, ...] = Field(max_length=256)
    unreferenced_literal_label_counts: tuple[NamedCount, ...] = Field(default=(), max_length=256)
    publisher_partition_counts: tuple[NamedCount, ...] = Field(max_length=32)
    issue_counts: tuple[NamedCount, ...] = Field(max_length=64)
    annotation_flag_counts: tuple[NamedCount, ...] = Field(max_length=32)
    unsupported_field_counts: tuple[NamedCount, ...] = Field(max_length=64)
    objective_source_counts: tuple[NamedCount, ...] = Field(max_length=128)
    image_dimensions: ImageDimensionSummary | None = None
    box_dimensions: BoxDimensionSummary | None = None
    exact_media_duplicates: ExactDuplicateSummary
    exact_annotation_payload_duplicates: ExactDuplicateSummary
    publisher_groupings: tuple[PublisherGroupingSummary, ...] = Field(max_length=16)

    @field_validator(
        "literal_label_counts",
        "unreferenced_literal_label_counts",
        "publisher_partition_counts",
        "issue_counts",
        "annotation_flag_counts",
        "unsupported_field_counts",
        "objective_source_counts",
    )
    @classmethod
    def _sort_named_counts(cls, values: tuple[NamedCount, ...]) -> tuple[NamedCount, ...]:
        if len({item.name for item in values}) != len(values):
            raise ValueError("named counts must have unique names")
        return tuple(sorted(values, key=lambda item: item.name.encode("utf-8")))

    @field_validator("input_bindings")
    @classmethod
    def _sort_input_bindings(
        cls, values: tuple[AdmittedInputBinding, ...]
    ) -> tuple[AdmittedInputBinding, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.blob_sha256))
        if len({item.blob_sha256 for item in ordered}) != len(ordered):
            raise ValueError("input bindings must be unique")
        return ordered

    @field_validator("publisher_groupings")
    @classmethod
    def _sort_groupings(
        cls, values: tuple[PublisherGroupingSummary, ...]
    ) -> tuple[PublisherGroupingSummary, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.method))
        if len({item.method for item in ordered}) != len(ordered):
            raise ValueError("publisher grouping methods must be unique")
        return ordered

    @model_validator(mode="after")
    def _validate_totals(self) -> SourceCharacterizationFacts:
        if self.adapter_accepted_records + self.adapter_rejected_records != self.annotation_records:
            raise ValueError("adapter record totals do not reconcile")
        if self.annotation_records + self.unreferenced_media_files != self.total_media_files:
            raise ValueError("media and annotation record totals do not reconcile")
        if (
            self.exact_media_duplicates.unique_payloads
            + self.exact_media_duplicates.redundant_members
            != self.total_media_files
            or self.exact_annotation_payload_duplicates.unique_payloads
            + self.exact_annotation_payload_duplicates.redundant_members
            != self.annotation_records + self.unreferenced_annotation_records
        ):
            raise ValueError("exact payload identities do not reconcile")
        if sum(item.count for item in self.literal_label_counts) != self.declared_annotations:
            raise ValueError("literal labels do not reconcile with declared annotations")
        if (
            sum(item.count for item in self.unreferenced_literal_label_counts)
            != self.unreferenced_declared_annotations
        ):
            raise ValueError("unreferenced labels do not reconcile with declared annotations")
        if sum(item.count for item in self.publisher_partition_counts) != self.annotation_records:
            raise ValueError("publisher partitions do not reconcile with annotation records")
        if self.valid_box_annotations > self.declared_annotations:
            raise ValueError("valid boxes exceed declared annotations")
        if self.empty_annotation_records > self.annotation_records:
            raise ValueError("empty annotations exceed annotation records")
        if self.unreferenced_empty_annotation_records > self.unreferenced_annotation_records:
            raise ValueError("empty unreferenced annotations exceed unreferenced records")
        if (self.total_media_files == 0) != (self.image_dimensions is None):
            raise ValueError("image dimension summary presence is inconsistent")
        if (self.valid_box_annotations == 0) != (self.box_dimensions is None):
            raise ValueError("box dimension summary presence is inconsistent")
        if (
            self.box_dimensions is not None
            and self.box_dimensions.valid_box_count != self.valid_box_annotations
        ):
            raise ValueError("box dimension count does not reconcile")
        return self


class DataCharacterizationReportV1(ContractModel):
    schema_version: Literal[1] = 1
    command_id: Literal["phase4-data-characterization"] = "phase4-data-characterization"
    authorization_reference: Literal["p4-010", "p4-010b"] = "p4-010b"
    outcome: CharacterizationOutcome
    failure_code: CharacterizationFailureCode | None = None
    runner_bundle_sha256: Sha256Digest | None = None
    counting_policy_sha256: Sha256Digest | None = None
    network_profile_sha256: Literal[
        "80de7c41c4cac0234db39d259c29450b17c4e5768f24bc7dd9f9f8c75d2c12a3"
    ] = "80de7c41c4cac0234db39d259c29450b17c4e5768f24bc7dd9f9f8c75d2c12a3"
    protected_detail_sha256: Sha256Digest | None = None
    protected_detail_byte_size: ProtectedDetailSize | None = None
    sources: tuple[SourceCharacterizationFacts, ...] = Field(max_length=8)

    @field_validator("sources")
    @classmethod
    def _sort_sources(
        cls, values: tuple[SourceCharacterizationFacts, ...]
    ) -> tuple[SourceCharacterizationFacts, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.source_id))
        if len({item.source_id for item in ordered}) != len(ordered):
            raise ValueError("characterized source identities must be unique")
        return ordered

    @model_validator(mode="after")
    def _validate_outcome(self) -> DataCharacterizationReportV1:
        complete_values = (
            self.runner_bundle_sha256,
            self.counting_policy_sha256,
            self.protected_detail_sha256,
            self.protected_detail_byte_size,
        )
        if self.outcome is CharacterizationOutcome.COMPLETE:
            if self.failure_code is not None or any(value is None for value in complete_values):
                raise ValueError("complete characterization requires all integrity bindings")
            expected_contracts = _source_contracts(self.authorization_reference)
            if {item.source_id for item in self.sources} != set(expected_contracts):
                raise ValueError("complete characterization requires all three declared sources")
            expected_policy = (
                _HISTORICAL_COUNTING_POLICY_SHA256
                if self.authorization_reference == "p4-010"
                else characterization_counting_policy_sha256()
            )
            if self.counting_policy_sha256 != expected_policy:
                raise ValueError("complete characterization counting policy is invalid")
            for source in self.sources:
                expected_adapter, expected_query, expected_bindings = expected_contracts[
                    source.source_id
                ]
                actual_bindings = tuple(
                    (
                        binding.blob_sha256,
                        binding.source_manifest_sha256,
                        binding.content_inventory_sha256,
                    )
                    for binding in source.input_bindings
                )
                if (
                    source.adapter_id != expected_adapter
                    or source.adapter_query_sha256 != expected_query
                    or actual_bindings != tuple(sorted(expected_bindings))
                ):
                    raise ValueError("complete characterization source binding is invalid")
        elif (
            self.failure_code is None
            or self.sources
            or any(value is not None for value in complete_values)
        ):
            raise ValueError("failed characterization exposes only one safe failure code")
        return self

    def canonical_bytes(self) -> bytes:
        payload = cast(dict[str, JsonValue], self.model_dump(mode="json"))
        if self.authorization_reference == "p4-010":
            historical_sources = cast(list[dict[str, JsonValue]], payload["sources"])
            for source in historical_sources:
                for field_name in (
                    "unreferenced_annotation_records",
                    "unreferenced_declared_annotations",
                    "unreferenced_empty_annotation_records",
                    "unreferenced_literal_label_counts",
                ):
                    source.pop(field_name, None)
        return canonical_bytes(
            cast(JsonValue, payload), max_bytes=MAX_CHARACTERIZATION_REPORT_BYTES
        )

    @property
    def content_digest(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()

    @classmethod
    def from_json(cls, raw: bytes | str) -> DataCharacterizationReportV1:
        value = parse_json_strict(raw, max_bytes=MAX_CHARACTERIZATION_REPORT_BYTES)
        if not isinstance(value, dict) or type(value.get("schema_version")) is not int:
            raise ValueError("characterization report version is invalid")
        return cls.model_validate(value)


@dataclass(frozen=True, slots=True)
class CharacterizationArtifacts:
    report: DataCharacterizationReportV1
    protected_detail: bytes


@dataclass(frozen=True, slots=True)
class _ObservedRecord:
    source_id: str
    sample_id: str
    partition: str
    group_keys: tuple[tuple[str, str], ...]
    media_sha256: str
    media_byte_size: int
    width: int
    height: int
    annotation_sha256: str
    declared_labels: tuple[str, ...]
    valid_annotations: tuple[SourceAnnotation, ...]
    adapter_accepted: bool
    issue_codes: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class _ObservedMediaOnly:
    source_id: str
    sample_id: str
    group_keys: tuple[tuple[str, str], ...]
    media_sha256: str
    media_byte_size: int
    width: int
    height: int


@dataclass(frozen=True, slots=True)
class _ObservedAnnotationOnly:
    source_id: str
    sample_id: str
    partition: str
    annotation_sha256: str
    declared_labels: tuple[str, ...]
    issue_code: str = "unreferenced-label-no-media"


def _named_counts(values: Mapping[str, int]) -> tuple[NamedCount, ...]:
    return tuple(NamedCount(name=name, count=count) for name, count in values.items())


def _opaque_group(kind: str, value: str) -> str:
    return hashlib.sha256(f"{kind}\x00{value}".encode()).hexdigest()


def _box_ppm(annotation: SourceAnnotation, width: int, height: int) -> tuple[int, int, int, bool]:
    if annotation.box is None:
        raise ValueError("characterized visible annotation has no box")
    box = annotation.box.to_pixel_box(width=width, height=height)
    box_width = box.x2 - box.x1
    box_height = box.y2 - box.y1
    width_ppm = min(_PPM, max(0, round(box_width * _PPM / width)))
    height_ppm = min(_PPM, max(0, round(box_height * _PPM / height)))
    area_ppm = min(_PPM, max(0, round(box_width * box_height * _PPM / (width * height))))
    touches = box.x1 == 0.0 or box.y1 == 0.0 or box.x2 == width or box.y2 == height
    return width_ppm, height_ppm, area_ppm, touches


def _detail_line(
    record: _ObservedRecord | _ObservedMediaOnly | _ObservedAnnotationOnly,
) -> bytes:
    if isinstance(record, _ObservedMediaOnly):
        payload: JsonValue = {
            "annotation_state": "UNREFERENCED",
            "groups": [{"key_sha256": key, "method": method} for method, key in record.group_keys],
            "height": record.height,
            "media_byte_size": record.media_byte_size,
            "media_sha256": record.media_sha256,
            "sample_id": record.sample_id,
            "source_id": record.source_id,
            "width": record.width,
        }
    elif isinstance(record, _ObservedAnnotationOnly):
        label_counts = Counter(record.declared_labels)
        payload = {
            "annotation_sha256": record.annotation_sha256,
            "annotation_state": "UNREFERENCED_LABEL_NO_MEDIA",
            "declared_annotation_count": len(record.declared_labels),
            "issues": [record.issue_code],
            "labels": [
                {"count": count, "name": name} for name, count in sorted(label_counts.items())
            ],
            "partition": record.partition,
            "sample_id": record.sample_id,
            "source_id": record.source_id,
        }
    else:
        label_counts = Counter(record.declared_labels)
        flag_counts = Counter(
            flag.value for item in record.valid_annotations for flag in item.flags
        )
        unsupported_counts = Counter(
            field for item in record.valid_annotations for field in item.unsupported_fields
        )
        payload = {
            "adapter_accepted": record.adapter_accepted,
            "annotation_sha256": record.annotation_sha256,
            "annotation_state": "REFERENCED",
            "declared_annotation_count": len(record.declared_labels),
            "flags": [
                {"count": count, "name": name} for name, count in sorted(flag_counts.items())
            ],
            "groups": [{"key_sha256": key, "method": method} for method, key in record.group_keys],
            "height": record.height,
            "issues": [cast(JsonValue, item) for item in sorted(record.issue_codes)],
            "labels": [
                {"count": count, "name": name} for name, count in sorted(label_counts.items())
            ],
            "media_byte_size": record.media_byte_size,
            "media_sha256": record.media_sha256,
            "partition": record.partition,
            "sample_id": record.sample_id,
            "source_id": record.source_id,
            "unsupported_fields": [
                {"count": count, "name": name} for name, count in sorted(unsupported_counts.items())
            ],
            "valid_box_count": len(record.valid_annotations),
            "width": record.width,
        }
    return canonical_bytes(payload, max_bytes=64 * 1024) + b"\n"


class _SourceAccumulator:
    def __init__(
        self,
        *,
        source_id: str,
        adapter_id: str,
        adapter_query_sha256: str,
        input_bindings: tuple[AdmittedInputBinding, ...],
    ) -> None:
        self.source_id = source_id
        self.adapter_id = adapter_id
        self.adapter_query_sha256 = adapter_query_sha256
        self.input_bindings = input_bindings
        self.total_media_files = 0
        self.annotation_records = 0
        self.unreferenced_media_files = 0
        self.unreferenced_annotation_records = 0
        self.accepted_records = 0
        self.rejected_records = 0
        self.declared_annotations = 0
        self.unreferenced_declared_annotations = 0
        self.valid_box_annotations = 0
        self.empty_annotation_records = 0
        self.unreferenced_empty_annotation_records = 0
        self.labels: Counter[str] = Counter()
        self.unreferenced_labels: Counter[str] = Counter()
        self.partitions: Counter[str] = Counter()
        self.issues: Counter[str] = Counter()
        self.flags: Counter[str] = Counter()
        self.unsupported: Counter[str] = Counter()
        self.objective: Counter[str] = Counter()
        self.dimensions: set[tuple[int, int]] = set()
        self.media_payloads: dict[str, list[str]] = defaultdict(list)
        self.annotation_payloads: dict[str, list[str]] = defaultdict(list)
        self.groups: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
        self.box_width_min: int | None = None
        self.box_width_max: int | None = None
        self.box_height_min: int | None = None
        self.box_height_max: int | None = None
        self.box_area_min: int | None = None
        self.box_area_max: int | None = None
        self.box_edge_touches = 0
        self.detail = bytearray()

    def _append_detail(
        self, value: _ObservedRecord | _ObservedMediaOnly | _ObservedAnnotationOnly
    ) -> None:
        line = _detail_line(value)
        if len(self.detail) + len(line) > MAX_CHARACTERIZATION_DETAIL_BYTES:
            raise ValueError("protected characterization detail exceeds its byte limit")
        self.detail.extend(line)

    def _add_media(
        self,
        *,
        media_sha256: str,
        width: int,
        height: int,
        partition: str,
        group_keys: tuple[tuple[str, str], ...],
    ) -> None:
        self.total_media_files += 1
        self.dimensions.add((width, height))
        self.media_payloads[media_sha256].append(partition)
        for method, key in group_keys:
            self.groups[method][key].append(partition)

    def add_record(self, record: _ObservedRecord) -> None:
        if record.source_id != self.source_id:
            raise ValueError("characterization record source mismatch")
        self._add_media(
            media_sha256=record.media_sha256,
            width=record.width,
            height=record.height,
            partition=record.partition,
            group_keys=record.group_keys,
        )
        self.annotation_records += 1
        self.partitions[record.partition] += 1
        self.annotation_payloads[record.annotation_sha256].append(record.partition)
        self.labels.update(record.declared_labels)
        self.declared_annotations += len(record.declared_labels)
        if not record.declared_labels:
            self.empty_annotation_records += 1
        if record.adapter_accepted:
            self.accepted_records += 1
        else:
            self.rejected_records += 1
        self.issues.update(record.issue_codes)
        for annotation in record.valid_annotations:
            self.valid_box_annotations += 1
            self.flags.update(flag.value for flag in annotation.flags)
            self.unsupported.update(annotation.unsupported_fields)
            width_ppm, height_ppm, area_ppm, touches = _box_ppm(
                annotation, record.width, record.height
            )
            self.box_width_min = (
                width_ppm if self.box_width_min is None else min(self.box_width_min, width_ppm)
            )
            self.box_width_max = (
                width_ppm if self.box_width_max is None else max(self.box_width_max, width_ppm)
            )
            self.box_height_min = (
                height_ppm if self.box_height_min is None else min(self.box_height_min, height_ppm)
            )
            self.box_height_max = (
                height_ppm if self.box_height_max is None else max(self.box_height_max, height_ppm)
            )
            self.box_area_min = (
                area_ppm if self.box_area_min is None else min(self.box_area_min, area_ppm)
            )
            self.box_area_max = (
                area_ppm if self.box_area_max is None else max(self.box_area_max, area_ppm)
            )
            self.box_edge_touches += int(touches)
        self._append_detail(record)

    def add_unreferenced_media(self, record: _ObservedMediaOnly) -> None:
        if record.source_id != self.source_id:
            raise ValueError("characterization media source mismatch")
        self._add_media(
            media_sha256=record.media_sha256,
            width=record.width,
            height=record.height,
            partition="unreferenced",
            group_keys=record.group_keys,
        )
        self.unreferenced_media_files += 1
        self._append_detail(record)

    def add_unreferenced_annotation(self, record: _ObservedAnnotationOnly) -> None:
        if record.source_id != self.source_id:
            raise ValueError("characterization annotation source mismatch")
        self.unreferenced_annotation_records += 1
        self.unreferenced_declared_annotations += len(record.declared_labels)
        self.unreferenced_empty_annotation_records += int(not record.declared_labels)
        self.unreferenced_labels.update(record.declared_labels)
        self.annotation_payloads[record.annotation_sha256].append(
            f"{record.partition}-unreferenced"
        )
        self.issues[record.issue_code] += 1
        self._append_detail(record)

    def _duplicates(self, values: Mapping[str, list[str]]) -> ExactDuplicateSummary:
        duplicate_groups = [partitions for partitions in values.values() if len(partitions) > 1]
        return ExactDuplicateSummary(
            unique_payloads=len(values),
            duplicate_groups=len(duplicate_groups),
            redundant_members=sum(len(group) - 1 for group in duplicate_groups),
            cross_partition_groups=sum(
                1 for group in duplicate_groups if len(set(group) - {"unreferenced"}) > 1
            ),
        )

    def finish(self) -> SourceCharacterizationFacts:
        image_dimensions = None
        if self.dimensions:
            widths = [item[0] for item in self.dimensions]
            heights = [item[1] for item in self.dimensions]
            image_dimensions = ImageDimensionSummary(
                distinct_pairs=len(self.dimensions),
                minimum_width=min(widths),
                maximum_width=max(widths),
                minimum_height=min(heights),
                maximum_height=max(heights),
            )
        box_dimensions = None
        if self.valid_box_annotations:
            if any(
                value is None
                for value in (
                    self.box_width_min,
                    self.box_width_max,
                    self.box_height_min,
                    self.box_height_max,
                    self.box_area_min,
                    self.box_area_max,
                )
            ):
                raise ValueError("box characterization ranges are incomplete")
            box_dimensions = BoxDimensionSummary(
                valid_box_count=self.valid_box_annotations,
                minimum_width_ppm=cast(int, self.box_width_min),
                maximum_width_ppm=cast(int, self.box_width_max),
                minimum_height_ppm=cast(int, self.box_height_min),
                maximum_height_ppm=cast(int, self.box_height_max),
                minimum_area_ppm=cast(int, self.box_area_min),
                maximum_area_ppm=cast(int, self.box_area_max),
                frame_edge_touch_count=self.box_edge_touches,
            )
        group_summaries: list[PublisherGroupingSummary] = []
        for method, groups in self.groups.items():
            repeated = [members for members in groups.values() if len(members) > 1]
            group_summaries.append(
                PublisherGroupingSummary(
                    method=method,
                    grouped_members=sum(len(members) for members in groups.values()),
                    distinct_groups=len(groups),
                    repeated_groups=len(repeated),
                    largest_group=max((len(members) for members in groups.values()), default=0),
                    cross_partition_groups=sum(
                        1 for members in repeated if len(set(members) - {"unreferenced"}) > 1
                    ),
                )
            )
        return SourceCharacterizationFacts(
            source_id=self.source_id,
            adapter_id=self.adapter_id,
            adapter_query_sha256=self.adapter_query_sha256,
            input_bindings=self.input_bindings,
            total_media_files=self.total_media_files,
            annotation_records=self.annotation_records,
            unreferenced_media_files=self.unreferenced_media_files,
            unreferenced_annotation_records=self.unreferenced_annotation_records,
            adapter_accepted_records=self.accepted_records,
            adapter_rejected_records=self.rejected_records,
            declared_annotations=self.declared_annotations,
            unreferenced_declared_annotations=self.unreferenced_declared_annotations,
            valid_box_annotations=self.valid_box_annotations,
            empty_annotation_records=self.empty_annotation_records,
            unreferenced_empty_annotation_records=self.unreferenced_empty_annotation_records,
            literal_label_counts=_named_counts(self.labels),
            unreferenced_literal_label_counts=_named_counts(self.unreferenced_labels),
            publisher_partition_counts=_named_counts(self.partitions),
            issue_counts=_named_counts(self.issues),
            annotation_flag_counts=_named_counts(self.flags),
            unsupported_field_counts=_named_counts(self.unsupported),
            objective_source_counts=_named_counts(self.objective),
            image_dimensions=image_dimensions,
            box_dimensions=box_dimensions,
            exact_media_duplicates=self._duplicates(self.media_payloads),
            exact_annotation_payload_duplicates=self._duplicates(self.annotation_payloads),
            publisher_groupings=tuple(sorted(group_summaries, key=lambda item: item.method)),
        )


def _binding(result: AdmissionResult, *, expected_manifest: str) -> AdmittedInputBinding:
    record = result.record
    if (
        record.source_asset.manifest_digest != expected_manifest
        or record.blob.sha256 != result.directory.name
    ):
        raise ModelInputAdmissionError(AdmissionErrorCode.ADMITTED_STATE_CORRUPT)
    return AdmittedInputBinding(
        blob_sha256=record.blob.sha256,
        source_manifest_sha256=record.source_asset.manifest_digest,
        content_inventory_sha256=record.content_inventory_sha256,
        archive_member_count=record.archive_member_count,
        extracted_byte_size=record.extracted_byte_size,
    )


def _query_digest(value: JsonValue) -> str:
    return canonical_sha256(value, max_bytes=64 * 1024)


def _construction_ppe_adapter_query_sha256() -> str:
    return _query_digest(
        {
            "adapter": "construction-ppe-yolo-v1",
            "annotation-coverage": AnnotationCoverage.UNKNOWN.value,
            "classes": list(CONSTRUCTION_PPE_CLASS_NAMES),
            "input-inventory": CONSTRUCTION_PPE_INVENTORY_SHA256,
            "metadata-sha256": CONSTRUCTION_PPE_METADATA_SHA256,
            "orphan-label-disposition": "UNREFERENCED_LABEL_NO_MEDIA",
            "partitions": list(CONSTRUCTION_PPE_PARTITIONS),
            "source-manifest": CONSTRUCTION_PPE_SOURCE_MANIFEST_SHA256,
        }
    )


def _source_contracts(
    authorization_reference: Literal["p4-010", "p4-010b"],
) -> dict[str, tuple[str, str, tuple[tuple[str, str, str], ...]]]:
    if authorization_reference == "p4-010":
        return _HISTORICAL_SOURCE_CONTRACTS
    return {
        "addverb-warehouse": _HISTORICAL_SOURCE_CONTRACTS["addverb-warehouse"],
        "construction-ppe": (
            "construction-ppe-yolo-v1",
            _construction_ppe_adapter_query_sha256(),
            (
                (
                    CONSTRUCTION_PPE_SHA256,
                    CONSTRUCTION_PPE_SOURCE_MANIFEST_SHA256,
                    CONSTRUCTION_PPE_INVENTORY_SHA256,
                ),
            ),
        ),
        "loco": _HISTORICAL_SOURCE_CONTRACTS["loco"],
    }


def characterization_counting_policy_sha256() -> str:
    return _query_digest(
        {
            "annotation-authority": {
                "addverb-warehouse": "yolo-detection",
                "construction-ppe": "yolo-detection-with-isolated-label-only-records",
                "loco": "coco-detection",
            },
            "box-dimensions": "relative-parts-per-million-round-half-even",
            "coverage": "UNKNOWN",
            "duplicates": "sha256-exact-bytes",
            "publisher-group-meaning": "uninterpreted-objective-key",
            "schema-version": CHARACTERIZATION_SCHEMA_VERSION,
            "unreferenced-media": "not-an-empty-annotation-record-and-not-a-negative",
            "unreferenced-label": "not-a-training-record-and-not-a-negative",
        }
    )


def _metadata(source_manifest: str, namespace: str, version: str) -> SourceAdapterMetadata:
    return SourceAdapterMetadata(
        source_asset=ManifestReference(
            manifest_kind=ManifestKind.SOURCE_ASSET,
            manifest_digest=source_manifest,
        ),
        source_namespace=namespace,
        source_version=version,
    )


def _source_files(directory: Path, *, suffixes: frozenset[str]) -> dict[str, Path]:
    if directory.is_symlink():
        raise SourceAdapterError("characterization directory cannot be a symbolic link")
    try:
        resolved = directory.resolve(strict=True)
        entries = sorted(resolved.iterdir(), key=lambda item: item.name.encode("utf-8"))
    except OSError as error:
        raise SourceAdapterError("characterization directory is unavailable") from error
    if not resolved.is_dir():
        raise SourceAdapterError("characterization directory must be a directory")
    result: dict[str, Path] = {}
    for entry in entries:
        if (
            entry.name.startswith(".")
            or entry.is_symlink()
            or not entry.is_file()
            or entry.suffix.lower() not in suffixes
        ):
            raise SourceAdapterError("characterization directory contains an undeclared entry")
        if entry.stem in result:
            raise SourceAdapterError("characterization file stems are not unique")
        result[entry.stem] = entry
    return result


def _hash_source_record(path: Path) -> str:
    return hashlib.sha256(
        read_bounded_source_bytes(path, maximum_bytes=MAX_SOURCE_LABEL_BYTES)
    ).hexdigest()


def _validate_addverb_metadata(payload: Path) -> str:
    content = read_bounded_source_bytes(payload / "data.yaml", maximum_bytes=64 * 1024)
    try:
        document = yaml.safe_load(content)
    except yaml.YAMLError as error:
        raise SourceAdapterError("Addverb publisher metadata is invalid") from error
    if not isinstance(document, dict):
        raise SourceAdapterError("Addverb publisher metadata root is invalid")
    if (
        document.get("nc") != len(ADDVERB_CLASS_NAMES)
        or tuple(cast(list[object], document.get("names", []))) != ADDVERB_CLASS_NAMES
    ):
        raise SourceAdapterError("Addverb publisher class order does not match the adapter")
    expected_partitions = {
        "train": "../train/images",
        "val": "../valid/images",
        "test": "../test/images",
    }
    if any(document.get(key) != value for key, value in expected_partitions.items()):
        raise SourceAdapterError("Addverb publisher partitions do not match the adapter")
    publisher = document.get("roboflow")
    if not isinstance(publisher, dict) or publisher.get("version") != 1:
        raise SourceAdapterError("Addverb publisher version does not match the admitted source")
    return hashlib.sha256(content).hexdigest()


def _scan_addverb(admitted: AdmissionResult) -> tuple[SourceCharacterizationFacts, bytes]:
    payload = admitted.directory / "payload"
    metadata_sha256 = _validate_addverb_metadata(payload)
    query = _query_digest(
        {
            "adapter": "yolo-directory-v1",
            "classes": list(ADDVERB_CLASS_NAMES),
            "input-inventory": admitted.record.content_inventory_sha256,
            "metadata-sha256": metadata_sha256,
            "partitions": ["test", "train", "valid"],
            "source-manifest": ADDVERB_SOURCE_MANIFEST_SHA256,
        }
    )
    accumulator = _SourceAccumulator(
        source_id="addverb-warehouse",
        adapter_id="yolo-directory-v1",
        adapter_query_sha256=query,
        input_bindings=(_binding(admitted, expected_manifest=ADDVERB_SOURCE_MANIFEST_SHA256),),
    )
    for partition in ("test", "train", "valid"):
        images = _source_files(payload / partition / "images", suffixes=frozenset({".jpg"}))
        labels = _source_files(payload / partition / "labels", suffixes=frozenset({".txt"}))
        if images.keys() != labels.keys():
            raise SourceAdapterError("Addverb image and label identities do not match")
        contexts: dict[str, tuple[Path, Path, tuple[tuple[str, str], ...]]] = {}
        for stem, image_path in images.items():
            match = _PUBLISHER_PREFIX.fullmatch(stem)
            if match is None:
                raise SourceAdapterError("Addverb publisher filename pattern is inconsistent")
            sample_id = source_sample_identity(PurePosixPath(partition, "images", image_path.name))
            contexts[sample_id] = (
                image_path,
                labels[stem],
                (
                    (
                        "publisher-export-prefix",
                        _opaque_group("publisher-export-prefix", match.group("prefix")),
                    ),
                ),
            )
        adapter = YoloDirectorySourceAdapter(
            metadata=_metadata(ADDVERB_SOURCE_MANIFEST_SHA256, "addverb-warehouse", "1-yolo26"),
            dataset_root=payload,
            class_names=ADDVERB_CLASS_NAMES,
            partitions=(partition,),
        )
        observed_ids: set[str] = set()
        for sample in adapter.iter_samples():
            image_path, label_path, groups = contexts[sample.source_sample_id]
            identity = source_media_identity(image_path)
            if (
                identity.sha256 != sample.source_media_sha256
                or identity.width != sample.width
                or identity.height != sample.height
            ):
                raise SourceAdapterError("Addverb media identity changed during characterization")
            accumulator.add_record(
                _ObservedRecord(
                    source_id="addverb-warehouse",
                    sample_id=sample.source_sample_id,
                    partition=partition,
                    group_keys=groups,
                    media_sha256=identity.sha256,
                    media_byte_size=identity.byte_size,
                    width=identity.width,
                    height=identity.height,
                    annotation_sha256=_hash_source_record(label_path),
                    declared_labels=tuple(
                        cast(str, annotation.source_label) for annotation in sample.annotations
                    ),
                    valid_annotations=sample.annotations,
                    adapter_accepted=True,
                )
            )
            observed_ids.add(sample.source_sample_id)
        if observed_ids != contexts.keys():
            raise SourceAdapterError("Addverb adapter did not account for every source record")
    accumulator.objective["publisher-adapter-metadata-files-verified"] = 1
    return accumulator.finish(), bytes(accumulator.detail)


def _scan_construction_ppe(
    admitted: AdmissionResult,
) -> tuple[SourceCharacterizationFacts, bytes]:
    payload = admitted.directory / "payload"
    inspection = ConstructionPpeSourceAdapter(
        metadata=_metadata(
            CONSTRUCTION_PPE_SOURCE_MANIFEST_SHA256,
            "construction-ppe",
            "1.0.0",
        ),
        dataset_root=payload,
    ).inspect()
    if (
        inspection.metadata_sha256 != CONSTRUCTION_PPE_METADATA_SHA256
        or inspection.documentation_sha256 != CONSTRUCTION_PPE_DOCUMENTATION_SHA256
        or inspection.class_names != CONSTRUCTION_PPE_CLASS_NAMES
        or inspection.accounted_file_count != admitted.record.archive_member_count
    ):
        raise SourceAdapterError("Construction-PPE source identity changed")

    query = _construction_ppe_adapter_query_sha256()
    accumulator = _SourceAccumulator(
        source_id="construction-ppe",
        adapter_id="construction-ppe-yolo-v1",
        adapter_query_sha256=query,
        input_bindings=(
            _binding(admitted, expected_manifest=CONSTRUCTION_PPE_SOURCE_MANIFEST_SHA256),
        ),
    )
    samples = {sample.source_sample_id: sample for sample in inspection.samples}
    orphans = {item.source_label_id: item for item in inspection.orphan_labels}
    for partition in CONSTRUCTION_PPE_PARTITIONS:
        images = _source_files(
            payload / "images" / partition,
            suffixes=frozenset({".jpeg", ".jpg"}),
        )
        labels = _source_files(
            payload / "labels" / partition,
            suffixes=frozenset({".txt"}),
        )
        for stem, image_path in images.items():
            label_path = labels.get(stem)
            if label_path is None:
                raise SourceAdapterError("Construction-PPE media label is unavailable")
            sample_id = source_sample_identity(PurePosixPath("images", partition, image_path.name))
            sample = samples.pop(sample_id, None)
            if sample is None:
                raise SourceAdapterError("Construction-PPE adapter sample is unavailable")
            identity = source_media_identity(image_path)
            if (
                identity.sha256 != sample.source_media_sha256
                or identity.width != sample.width
                or identity.height != sample.height
            ):
                raise SourceAdapterError(
                    "Construction-PPE media identity changed during characterization"
                )
            accumulator.add_record(
                _ObservedRecord(
                    source_id="construction-ppe",
                    sample_id=sample_id,
                    partition=partition,
                    group_keys=(
                        (
                            "publisher-filename-stem",
                            _opaque_group("publisher-filename-stem", stem),
                        ),
                    ),
                    media_sha256=identity.sha256,
                    media_byte_size=identity.byte_size,
                    width=identity.width,
                    height=identity.height,
                    annotation_sha256=_hash_source_record(label_path),
                    declared_labels=tuple(
                        cast(str, annotation.source_label) for annotation in sample.annotations
                    ),
                    valid_annotations=sample.annotations,
                    adapter_accepted=True,
                )
            )

        for stem in sorted(labels.keys() - images.keys(), key=lambda value: value.encode("utf-8")):
            label_path = labels[stem]
            orphan_id = source_sample_identity(PurePosixPath("labels", partition, label_path.name))
            orphan = orphans.pop(orphan_id, None)
            if orphan is None or orphan.content_sha256 != _hash_source_record(label_path):
                raise SourceAdapterError("Construction-PPE orphan label identity changed")
            accumulator.add_unreferenced_annotation(
                _ObservedAnnotationOnly(
                    source_id="construction-ppe",
                    sample_id=orphan_id,
                    partition=partition,
                    annotation_sha256=orphan.content_sha256,
                    declared_labels=tuple(
                        cast(str, annotation.source_label) for annotation in orphan.annotations
                    ),
                )
            )

    if samples or orphans:
        raise SourceAdapterError("Construction-PPE adapter did not account for every record")
    accumulator.objective["publisher-source-files-accounted"] = inspection.accounted_file_count
    accumulator.objective["publisher-metadata-files-verified"] = 2
    accumulator.objective["frame-edge-quantized-annotations"] = sum(
        item.frame_edge_quantized_annotations for item in inspection.partitions
    )
    return accumulator.finish(), bytes(accumulator.detail)


def _split_stems(path: Path) -> tuple[str, ...]:
    content = read_bounded_source_bytes(path, maximum_bytes=2 * 1024 * 1024)
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError as error:
        raise SourceAdapterError("SH17 split list is not UTF-8") from error
    values: list[str] = []
    for line in text.splitlines():
        if not line or "/" in line or "\\" in line:
            raise SourceAdapterError("SH17 split list contains an invalid entry")
        item = PurePosixPath(line)
        if item.suffix.lower() not in {".jpeg", ".jpg", ".png"}:
            raise SourceAdapterError("SH17 split list contains an invalid media type")
        values.append(item.stem)
    if not values or len(values) != len(set(values)):
        raise SourceAdapterError("SH17 split list contains missing or duplicate entries")
    return tuple(values)


def _sh17_metadata(path: Path) -> tuple[str, int, int, str]:
    raw = read_bounded_source_bytes(path, maximum_bytes=256 * 1024)
    value = parse_json_strict(raw, max_bytes=256 * 1024)
    expected = {
        "alt",
        "avg_color",
        "height",
        "id",
        "liked",
        "photographer",
        "photographer_id",
        "photographer_url",
        "src",
        "url",
        "width",
    }
    if not isinstance(value, dict) or set(value) != expected:
        raise SourceAdapterError("SH17 publisher metadata schema is invalid")
    publisher_id = value["id"]
    photographer_id = value["photographer_id"]
    width = value["width"]
    height = value["height"]
    if (
        type(width) is not int
        or type(height) is not int
        or width < 1
        or height < 1
        or isinstance(publisher_id, bool)
        or not isinstance(publisher_id, int | str)
        or isinstance(photographer_id, bool)
        or not isinstance(photographer_id, int | str)
    ):
        raise SourceAdapterError("SH17 publisher metadata values are invalid")
    return str(publisher_id), width, height, str(photographer_id)


def _parallel_yolo_row_count(path: Path) -> tuple[int, str, bool]:
    content = read_bounded_source_bytes(path, maximum_bytes=MAX_SOURCE_LABEL_BYTES)
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError as error:
        raise SourceAdapterError("SH17 parallel YOLO annotation is not UTF-8") from error
    uses_crlf = "\r\n" in text
    if "\x00" in text or "\r" in text.replace("\r\n", ""):
        raise SourceAdapterError("SH17 parallel YOLO annotation contains forbidden bytes")
    rows = text.splitlines()
    if len(rows) > 1024 or any(not row for row in rows):
        raise SourceAdapterError("SH17 parallel YOLO row count is invalid")
    return len(rows), hashlib.sha256(content).hexdigest(), uses_crlf


def _scan_sh17(admitted: AdmissionResult) -> tuple[SourceCharacterizationFacts, bytes]:
    payload = admitted.directory / "payload"
    images = _source_files(payload / "images", suffixes=frozenset({".jpeg", ".jpg"}))
    labels = _source_files(payload / "voc_labels", suffixes=frozenset({".xml"}))
    parallel = _source_files(payload / "labels", suffixes=frozenset({".txt"}))
    metadata_files = _source_files(payload / "meta-data", suffixes=frozenset({".json"}))
    if not (images.keys() == labels.keys() == parallel.keys() == metadata_files.keys()):
        raise SourceAdapterError("SH17 publisher record identities do not match")
    member_policy = admitted.record.member_policy
    if member_policy is None or not member_policy.normalize_jpeg_named_png:
        raise SourceAdapterError("SH17 filename normalization is not manifest-authorized")
    train = set(_split_stems(payload / "train_files.txt"))
    validation = set(_split_stems(payload / "val_files.txt"))
    if train & validation or train | validation != images.keys():
        raise SourceAdapterError("SH17 publisher split lists do not partition every record")
    query = _query_digest(
        {
            "adapter": "pascal-voc-v1",
            "authoritative-annotations": "voc_labels",
            "input-inventory": admitted.record.content_inventory_sha256,
            "parallel-annotations": "labels-count-consistency-only",
            "partitions": ["train", "validation"],
            "source-manifest": SH17_SOURCE_MANIFEST_SHA256,
        }
    )
    accumulator = _SourceAccumulator(
        source_id="sh17",
        adapter_id="pascal-voc-v1",
        adapter_query_sha256=query,
        input_bindings=(_binding(admitted, expected_manifest=SH17_SOURCE_MANIFEST_SHA256),),
    )
    publisher_ids: set[str] = set()
    yolo_payloads: Counter[str] = Counter()
    metadata_payloads: Counter[str] = Counter()
    for stem in sorted(images, key=lambda value: value.encode("utf-8")):
        image_path = images[stem]
        annotation_path = labels[stem]
        identity = source_media_identity(image_path)
        inspection = inspect_voc_source_record(
            annotation_path,
            image_path.name,
            allow_jpeg_named_png_normalization=member_policy.normalize_jpeg_named_png,
        )
        if (inspection.declaration.width, inspection.declaration.height) != (
            identity.width,
            identity.height,
        ):
            raise SourceAdapterError("SH17 VOC dimensions do not match source media")
        accepted = True
        issue_codes: tuple[str, ...] = ()
        try:
            parsed_width, parsed_height, parsed_annotations = parse_voc_source_annotation(
                annotation_path,
                image_path.name,
                allow_jpeg_named_png_normalization=member_policy.normalize_jpeg_named_png,
            )
            if (parsed_width, parsed_height) != (
                identity.width,
                identity.height,
            ) or parsed_annotations != inspection.valid_annotations:
                raise SourceAdapterError("SH17 strict and inspection parsers disagree")
        except SourceAdapterError:
            if not inspection.invalid_box_labels:
                raise
            accepted = False
            issue_codes = tuple(
                "annotation-box-outside-media" for _ in inspection.invalid_box_labels
            )
        publisher_id, metadata_width, metadata_height, photographer_id = _sh17_metadata(
            metadata_files[stem]
        )
        if publisher_id in publisher_ids:
            raise SourceAdapterError("SH17 publisher image identities are duplicated")
        publisher_ids.add(publisher_id)
        if (metadata_width, metadata_height) != (identity.width, identity.height):
            accumulator.objective["publisher-metadata-dimension-disagreements"] += 1
        if inspection.declaration.depth == 1:
            accumulator.objective["voc-declared-depth-one-records"] += 1
        elif inspection.declaration.depth == 3:
            accumulator.objective["voc-declared-depth-three-records"] += 1
        else:
            accumulator.objective["voc-declared-other-supported-depth-records"] += 1
        if inspection.declaration.filename != image_path.name:
            accumulator.objective["manifest-authorized-jpeg-name-normalizations"] += 1
        yolo_rows, yolo_sha256, yolo_uses_crlf = _parallel_yolo_row_count(parallel[stem])
        yolo_payloads[yolo_sha256] += 1
        accumulator.objective["parallel-yolo-crlf-files"] += int(yolo_uses_crlf)
        if yolo_rows != len(inspection.declaration.labels):
            accumulator.objective["parallel-yolo-row-count-disagreements"] += 1
        metadata_payloads[_hash_source_record(metadata_files[stem])] += 1
        partition = "train" if stem in train else "validation"
        accumulator.add_record(
            _ObservedRecord(
                source_id="sh17",
                sample_id=source_sample_identity(PurePosixPath("images", image_path.name)),
                partition=partition,
                group_keys=(
                    (
                        "publisher-photographer-id",
                        _opaque_group("publisher-photographer-id", photographer_id),
                    ),
                ),
                media_sha256=identity.sha256,
                media_byte_size=identity.byte_size,
                width=identity.width,
                height=identity.height,
                annotation_sha256=_hash_source_record(annotation_path),
                declared_labels=inspection.declaration.labels,
                valid_annotations=inspection.valid_annotations,
                adapter_accepted=accepted,
                issue_codes=issue_codes,
            )
        )
    accumulator.objective["publisher-records"] = len(publisher_ids)
    accumulator.objective["parallel-yolo-files"] = len(parallel)
    accumulator.objective["parallel-yolo-duplicate-payload-groups"] = sum(
        1 for count in yolo_payloads.values() if count > 1
    )
    accumulator.objective["publisher-metadata-duplicate-payload-groups"] = sum(
        1 for count in metadata_payloads.values() if count > 1
    )
    return accumulator.finish(), bytes(accumulator.detail)


def _recursive_media_files(root: Path) -> dict[str, tuple[Path, PurePosixPath]]:
    if root.is_symlink():
        raise SourceAdapterError("media root cannot be a symbolic link")
    try:
        resolved = root.resolve(strict=True)
    except OSError as error:
        raise SourceAdapterError("media root is unavailable") from error
    if not resolved.is_dir():
        raise SourceAdapterError("media root must be a directory")
    result: dict[str, tuple[Path, PurePosixPath]] = {}
    pending = [resolved]
    while pending:
        directory = pending.pop()
        try:
            entries = sorted(directory.iterdir(), key=lambda item: item.name.encode("utf-8"))
        except OSError as error:
            raise SourceAdapterError("media directory is unavailable") from error
        for entry in entries:
            if entry.name.startswith(".") or entry.is_symlink():
                raise SourceAdapterError("media directory contains an undeclared entry")
            if entry.is_dir():
                pending.append(entry)
                continue
            if not entry.is_file() or entry.suffix.lower() not in {".jpeg", ".jpg"}:
                raise SourceAdapterError("media directory contains an undeclared file")
            relative = PurePosixPath(entry.relative_to(resolved).as_posix())
            sample_id = source_sample_identity(relative)
            if sample_id in result:
                raise SourceAdapterError("media source identities are duplicated")
            result[sample_id] = (entry, relative)
    return result


def _canonical_annotation_record_sha256(sample_annotations: tuple[SourceAnnotation, ...]) -> str:
    payload = cast(
        JsonValue,
        [annotation.model_dump(mode="json") for annotation in sample_annotations],
    )
    return hashlib.sha256(canonical_bytes(payload, max_bytes=8 * 1024 * 1024)).hexdigest()


def _loco_publisher_subset(relative: PurePosixPath) -> str:
    if len(relative.parts) > 2 and relative.parts[0] == "dataset":
        return relative.parts[1]
    return relative.parts[0]


def _scan_loco(
    media_admitted: AdmissionResult, annotation_admitted: AdmissionResult
) -> tuple[SourceCharacterizationFacts, bytes]:
    media_root = media_admitted.directory / "payload"
    annotation_path = annotation_admitted.directory / "source.blob"
    query = _query_digest(
        {
            "adapter": "coco-detection-v1",
            "annotation-input": LOCO_ANNOTATION_SHA256,
            "annotation-source-manifest": LOCO_ANNOTATION_SOURCE_MANIFEST_SHA256,
            "media-input": LOCO_MEDIA_SHA256,
            "media-inventory": media_admitted.record.content_inventory_sha256,
            "media-source-manifest": LOCO_MEDIA_SOURCE_MANIFEST_SHA256,
            "publisher-partition": "not-provided",
        }
    )
    accumulator = _SourceAccumulator(
        source_id="loco",
        adapter_id="coco-detection-v1",
        adapter_query_sha256=query,
        input_bindings=(
            _binding(annotation_admitted, expected_manifest=LOCO_ANNOTATION_SOURCE_MANIFEST_SHA256),
            _binding(media_admitted, expected_manifest=LOCO_MEDIA_SOURCE_MANIFEST_SHA256),
        ),
    )
    media_files = _recursive_media_files(media_root)
    contexts = {item.source_sample_id: item for item in coco_source_contexts(annotation_path)}
    adapter = CocoSourceAdapter(
        metadata=_metadata(LOCO_ANNOTATION_SOURCE_MANIFEST_SHA256, "loco", "1"),
        annotation_path=annotation_path,
        media_root=media_root,
    )
    referenced_ids: set[str] = set()
    referenced_by_top: Counter[str] = Counter()
    for sample in adapter.iter_samples():
        context = contexts.get(sample.source_sample_id)
        media_entry = media_files.get(sample.source_sample_id)
        if context is None or media_entry is None:
            raise SourceAdapterError("LOCO source context is incomplete")
        media_path, relative = media_entry
        identity = source_media_identity(media_path)
        if (
            identity.sha256 != sample.source_media_sha256
            or identity.width != sample.width
            or identity.height != sample.height
        ):
            raise SourceAdapterError("LOCO media identity changed during characterization")
        top_level = _loco_publisher_subset(relative)
        referenced_by_top[top_level] += 1
        accumulator.add_record(
            _ObservedRecord(
                source_id="loco",
                sample_id=sample.source_sample_id,
                partition="unspecified",
                group_keys=(
                    (
                        "publisher-dataset-id",
                        _opaque_group("publisher-dataset-id", str(context.publisher_dataset_id)),
                    ),
                    ("publisher-top-level-path", context.publisher_top_level_sha256),
                    ("publisher-parent-path", context.publisher_parent_sha256),
                ),
                media_sha256=identity.sha256,
                media_byte_size=identity.byte_size,
                width=identity.width,
                height=identity.height,
                annotation_sha256=_canonical_annotation_record_sha256(sample.annotations),
                declared_labels=tuple(
                    cast(str, annotation.source_label) for annotation in sample.annotations
                ),
                valid_annotations=sample.annotations,
                adapter_accepted=True,
            )
        )
        referenced_ids.add(sample.source_sample_id)
    if referenced_ids != contexts.keys():
        raise SourceAdapterError("LOCO adapter did not account for every annotation record")

    media_by_top: Counter[str] = Counter()
    for sample_id, (media_path, relative) in sorted(media_files.items()):
        top_level = _loco_publisher_subset(relative)
        media_by_top[top_level] += 1
        if sample_id in referenced_ids:
            continue
        identity = source_media_identity(media_path)
        accumulator.add_unreferenced_media(
            _ObservedMediaOnly(
                source_id="loco",
                sample_id=sample_id,
                group_keys=(
                    (
                        "publisher-top-level-path",
                        hashlib.sha256(top_level.encode("utf-8")).hexdigest(),
                    ),
                    (
                        "publisher-parent-path",
                        hashlib.sha256(relative.parent.as_posix().encode("utf-8")).hexdigest(),
                    ),
                ),
                media_sha256=identity.sha256,
                media_byte_size=identity.byte_size,
                width=identity.width,
                height=identity.height,
            )
        )
    for top_level, count in media_by_top.items():
        accumulator.objective[f"{top_level}-media-files"] = count
        accumulator.objective[f"{top_level}-referenced-media"] = referenced_by_top[top_level]
        accumulator.objective[f"{top_level}-unreferenced-media"] = (
            count - referenced_by_top[top_level]
        )
    return accumulator.finish(), bytes(accumulator.detail)


def _failed(code: CharacterizationFailureCode) -> DataCharacterizationReportV1:
    return DataCharacterizationReportV1(
        outcome=CharacterizationOutcome.FAILED,
        failure_code=code,
        sources=(),
    )


def _verify_declared_input(
    workspace: ModelingWorkspace,
    *,
    blob_sha256: str,
    source_manifest_sha256: str,
    inventory_sha256: str | None = None,
) -> AdmissionResult:
    result = verify_admitted_input(workspace, blob_sha256)
    if result.record.source_asset.manifest_digest != source_manifest_sha256 or (
        inventory_sha256 is not None
        and not hmac.compare_digest(result.record.content_inventory_sha256, inventory_sha256)
    ):
        raise ModelInputAdmissionError(AdmissionErrorCode.ADMITTED_STATE_CORRUPT)
    return result


def _verify_all_inputs(workspace: ModelingWorkspace) -> dict[str, AdmissionResult]:
    return {
        "addverb": _verify_declared_input(
            workspace,
            blob_sha256=ADDVERB_SHA256,
            source_manifest_sha256=ADDVERB_SOURCE_MANIFEST_SHA256,
            inventory_sha256=ADDVERB_INVENTORY_SHA256,
        ),
        "loco-annotations": _verify_declared_input(
            workspace,
            blob_sha256=LOCO_ANNOTATION_SHA256,
            source_manifest_sha256=LOCO_ANNOTATION_SOURCE_MANIFEST_SHA256,
        ),
        "loco-media": _verify_declared_input(
            workspace,
            blob_sha256=LOCO_MEDIA_SHA256,
            source_manifest_sha256=LOCO_MEDIA_SOURCE_MANIFEST_SHA256,
            inventory_sha256=LOCO_MEDIA_INVENTORY_SHA256,
        ),
        "construction-ppe": _verify_declared_input(
            workspace,
            blob_sha256=CONSTRUCTION_PPE_SHA256,
            source_manifest_sha256=CONSTRUCTION_PPE_SOURCE_MANIFEST_SHA256,
            inventory_sha256=CONSTRUCTION_PPE_INVENTORY_SHA256,
        ),
    }


def characterize_admitted_data(
    *, repository_root: Path, storage_volume: Path
) -> CharacterizationArtifacts:
    """Characterize exact inputs completely; never return partial totals as complete."""

    runner_before = characterization_runner_digest(repository_root)
    workspace = open_modeling_workspace(repository_root, storage_volume=storage_volume)
    before = _verify_all_inputs(workspace)
    addverb_facts, addverb_detail = _scan_addverb(before["addverb"])
    loco_facts, loco_detail = _scan_loco(before["loco-media"], before["loco-annotations"])
    construction_facts, construction_detail = _scan_construction_ppe(before["construction-ppe"])
    detail_size = len(addverb_detail) + len(loco_detail) + len(construction_detail)
    if detail_size < 1 or detail_size > MAX_CHARACTERIZATION_DETAIL_BYTES:
        raise ValueError("protected characterization detail is outside its byte limit")
    protected_detail = addverb_detail + construction_detail + loco_detail
    after = _verify_all_inputs(workspace)
    if any(after[key].record != before[key].record for key in before):
        raise ModelInputAdmissionError(AdmissionErrorCode.ADMITTED_STATE_CORRUPT)
    runner_after = characterization_runner_digest(repository_root)
    if not hmac.compare_digest(runner_before, runner_after):
        raise ValueError("characterization runner changed during execution")
    detail_sha256 = hashlib.sha256(protected_detail).hexdigest()
    report = DataCharacterizationReportV1(
        outcome=CharacterizationOutcome.COMPLETE,
        runner_bundle_sha256=runner_after,
        counting_policy_sha256=characterization_counting_policy_sha256(),
        protected_detail_sha256=detail_sha256,
        protected_detail_byte_size=len(protected_detail),
        sources=(addverb_facts, construction_facts, loco_facts),
    )
    return CharacterizationArtifacts(report=report, protected_detail=protected_detail)


def _stable_runner_file(repository_root: Path, relative: PurePosixPath) -> bytes:
    current = repository_root
    for part in relative.parts:
        current /= part
        if current.is_symlink():
            raise ValueError("characterization runner cannot traverse a symbolic link")
    try:
        path = current.resolve(strict=True)
        path.relative_to(repository_root)
        with path.open("rb") as handle:
            before = os.fstat(handle.fileno())
            if (
                not stat.S_ISREG(before.st_mode)
                or before.st_size > MAX_CHARACTERIZATION_RUNNER_FILE_BYTES
            ):
                raise ValueError("characterization runner file is invalid")
            content = handle.read(MAX_CHARACTERIZATION_RUNNER_FILE_BYTES + 1)
            after = os.fstat(handle.fileno())
        current_state = path.stat(follow_symlinks=False)
    except OSError as error:
        raise ValueError("characterization runner file is unavailable") from error
    signatures = {
        (
            value.st_dev,
            value.st_ino,
            value.st_mode,
            value.st_size,
            value.st_mtime_ns,
            value.st_ctime_ns,
        )
        for value in (before, after, current_state)
    }
    if len(content) != before.st_size or len(signatures) != 1:
        raise ValueError("characterization runner file changed while it was read")
    return content


def _stable_regular_file_sha256(path: Path, *, maximum_bytes: int, label: str) -> str:
    digest = hashlib.sha256()
    try:
        if path.is_symlink():
            raise ValueError(f"{label} cannot be a symbolic link")
        with path.open("rb") as handle:
            before = os.fstat(handle.fileno())
            if not stat.S_ISREG(before.st_mode) or before.st_size > maximum_bytes:
                raise ValueError(f"{label} is not a bounded regular file")
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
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


def _runtime_identity_bytes() -> bytes:
    try:
        interpreter = Path(sys.executable).resolve(strict=True)
        distributions: list[JsonValue] = [
            cast(JsonValue, {"name": name, "version": importlib.metadata.version(name)})
            for name in _RUNNER_DISTRIBUTIONS
        ]
    except (importlib.metadata.PackageNotFoundError, OSError) as error:
        raise ValueError("characterization runtime identity is unavailable") from error
    payload: JsonValue = {
        "byteorder": sys.byteorder,
        "dependency-versions": distributions,
        "implementation": sys.implementation.name,
        "implementation-cache-tag": sys.implementation.cache_tag or "none",
        "machine": platform.machine(),
        "python-executable-sha256": _stable_regular_file_sha256(
            interpreter,
            maximum_bytes=64 * 1024 * 1024,
            label="characterization interpreter",
        ),
        "python-version": [sys.version_info.major, sys.version_info.minor, sys.version_info.micro],
        "system": platform.system(),
    }
    return canonical_bytes(payload, max_bytes=16 * 1024)


def characterization_runner_digest(repository_root: Path) -> str:
    """Bind reports to all loaded project code, lock state, and runtime identity."""

    if not repository_root.is_absolute() or repository_root.is_symlink():
        raise ValueError("characterization repository root is invalid")
    try:
        root = repository_root.resolve(strict=True)
    except OSError as error:
        raise ValueError("characterization repository root is unavailable") from error
    if not root.is_dir():
        raise ValueError("characterization repository root must be a directory")
    digest = hashlib.sha256()
    runtime = _runtime_identity_bytes()
    digest.update(len(runtime).to_bytes(8, "big"))
    digest.update(runtime)
    for relative in _RUNNER_SOURCE_PATHS:
        encoded_path = relative.as_posix().encode("utf-8")
        content = _stable_runner_file(root, relative)
        digest.update(len(encoded_path).to_bytes(4, "big"))
        digest.update(encoded_path)
        digest.update(len(content).to_bytes(8, "big"))
        digest.update(content)
    return digest.hexdigest()


def _module_provenance_is_exact(repository_root: Path) -> bool:
    observed: dict[str, tuple[PurePosixPath, str]] = {}
    for module_name in sorted(sys.modules):
        if not (
            module_name in {"warehouse_vpc", "warehouse_vpc.contracts", "warehouse_vpc.modeling"}
            or module_name.startswith(("warehouse_vpc.contracts.", "warehouse_vpc.modeling."))
        ):
            continue
        module = sys.modules[module_name]
        module_file = getattr(module, "__file__", None)
        if not isinstance(module_file, str):
            return False
        loader = getattr(module, "__loader__", None)
        if getattr(loader, "warehouse_vpc_source_only", False) is not True:
            return False
        loaded_source_sha256 = getattr(loader, "warehouse_vpc_source_sha256", None)
        if not isinstance(loaded_source_sha256, str):
            return False
        try:
            relative = PurePosixPath(
                Path(module_file).resolve(strict=True).relative_to(repository_root).as_posix()
            )
        except (OSError, ValueError):
            return False
        observed[module_name] = (relative, loaded_source_sha256)
    if any(
        observed.get(name, (None, None))[0] != relative
        for name, relative in _REQUIRED_MODULE_PATHS.items()
    ):
        return False
    allowed_paths = set(_RUNNER_SOURCE_PATHS)
    for relative, loaded_source_sha256 in observed.values():
        if relative not in allowed_paths:
            return False
        try:
            source = _stable_runner_file(repository_root, relative)
        except (OSError, ValueError):
            return False
        if not hmac.compare_digest(hashlib.sha256(source).hexdigest(), loaded_source_sha256):
            return False
    return True


def _canonical_execution_paths(
    *,
    python_executable: Path,
    entry_point: Path,
    repository_root: Path,
) -> tuple[Path, Path, Path]:
    if any(not value.is_absolute() for value in (python_executable, entry_point, repository_root)):
        raise ValueError("characterization runner paths must be absolute")
    if repository_root.is_symlink():
        raise ValueError("characterization repository root cannot be a symbolic link")
    try:
        root = repository_root.resolve(strict=True)
        if root != repository_root or not root.is_dir():
            raise ValueError("characterization repository root is not canonical")
        canonical_entry = root / "scripts" / "phase4_characterize_data.py"
        if entry_point.is_symlink() or entry_point.resolve(strict=True) != canonical_entry:
            raise ValueError("characterization entry point is not canonical")
        _stable_runner_file(root, PurePosixPath("scripts/phase4_characterize_data.py"))
        environment_root = root / ".venv"
        environment_bin = environment_root / "bin"
        if environment_root.is_symlink() or environment_bin.is_symlink():
            raise ValueError("characterization environment path is unsafe")
        canonical_interpreter = environment_bin / "python"
        expected_interpreter = canonical_interpreter.resolve(strict=True)
        interpreter = python_executable.resolve(strict=True)
        if interpreter != expected_interpreter:
            raise ValueError("characterization interpreter is not canonical")
        value = interpreter.stat(follow_symlinks=False)
    except OSError as error:
        raise ValueError("characterization runner path is unavailable") from error
    if (
        interpreter.is_symlink()
        or not stat.S_ISREG(value.st_mode)
        or value.st_uid != os.getuid()
        or value.st_mode & 0o022
        or not value.st_mode & stat.S_IXUSR
    ):
        raise ValueError("characterization interpreter is unsafe")
    return canonical_interpreter, canonical_entry, root


def _isolated_runtime_active() -> bool:
    return sys.flags.isolated == 1


@dataclass(frozen=True, slots=True)
class CharacterizationPersistence:
    report_path: Path
    protected_detail_path: Path


def _safe_report_root(workspace: ModelingWorkspace) -> Path:
    root = workspace.runs / "p4-010-characterization"
    root.mkdir(mode=0o700, exist_ok=True)
    value = root.stat(follow_symlinks=False)
    if (
        root.is_symlink()
        or not stat.S_ISDIR(value.st_mode)
        or value.st_uid != os.getuid()
        or value.st_mode & 0o077
    ):
        raise ValueError("characterization report directory is unsafe")
    return root


def _persist_exact(root: Path, destination: Path, payload: bytes) -> Path:
    if destination.exists():
        value = destination.stat(follow_symlinks=False)
        if (
            destination.is_symlink()
            or not stat.S_ISREG(value.st_mode)
            or value.st_uid != os.getuid()
            or stat.S_IMODE(value.st_mode) != 0o600
            or value.st_size != len(payload)
            or read_bounded_source_bytes(destination, maximum_bytes=len(payload)) != payload
        ):
            raise ValueError("characterization artifact identity conflicts with existing bytes")
        return destination
    descriptor, temporary_name = tempfile.mkstemp(prefix=".artifact-", suffix=".tmp", dir=root)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            os.fchmod(handle.fileno(), 0o600)
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.link(temporary, destination, follow_symlinks=False)
        except FileExistsError:
            value = destination.stat(follow_symlinks=False)
            if (
                destination.is_symlink()
                or not stat.S_ISREG(value.st_mode)
                or value.st_uid != os.getuid()
                or stat.S_IMODE(value.st_mode) != 0o600
                or value.st_size != len(payload)
                or read_bounded_source_bytes(destination, maximum_bytes=len(payload)) != payload
            ):
                raise ValueError("characterization artifact identity conflicts with existing bytes")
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


def persist_characterization_artifacts(
    artifacts: CharacterizationArtifacts,
    *,
    repository_root: Path,
    storage_volume: Path,
) -> CharacterizationPersistence:
    """Persist immutable report and protected detail outside Git."""

    if artifacts.report.outcome is not CharacterizationOutcome.COMPLETE:
        raise ValueError("only complete characterization artifacts may be persisted")
    if (
        artifacts.report.protected_detail_sha256 is None
        or artifacts.report.protected_detail_byte_size != len(artifacts.protected_detail)
        or not hmac.compare_digest(
            artifacts.report.protected_detail_sha256,
            hashlib.sha256(artifacts.protected_detail).hexdigest(),
        )
    ):
        raise ValueError("protected characterization detail identity is invalid")
    workspace = open_modeling_workspace(repository_root, storage_volume=storage_volume)
    root = _safe_report_root(workspace)
    detail_path = _persist_exact(
        root,
        root / f"detail-{artifacts.report.protected_detail_sha256}.jsonl",
        artifacts.protected_detail,
    )
    report_path = _persist_exact(
        root,
        root / f"report-{artifacts.report.content_digest}.json",
        artifacts.report.canonical_bytes(),
    )
    return CharacterizationPersistence(report_path=report_path, protected_detail_path=detail_path)


def verify_characterization_persistence(
    report: DataCharacterizationReportV1,
    *,
    repository_root: Path,
    storage_volume: Path,
) -> CharacterizationPersistence:
    """Reopen and verify the exact persisted artifacts named by a complete report."""

    if (
        report.outcome is not CharacterizationOutcome.COMPLETE
        or report.protected_detail_sha256 is None
        or report.protected_detail_byte_size is None
    ):
        raise ValueError("only complete characterization persistence can be verified")
    workspace = open_modeling_workspace(repository_root, storage_volume=storage_volume)
    root = _safe_report_root(workspace)
    result = CharacterizationPersistence(
        report_path=root / f"report-{report.content_digest}.json",
        protected_detail_path=root / f"detail-{report.protected_detail_sha256}.jsonl",
    )
    for path, size, digest, expected in (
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
        try:
            value = path.stat(follow_symlinks=False)
            content = read_bounded_source_bytes(path, maximum_bytes=size)
        except OSError as error:
            raise ValueError("characterization persistence is unavailable") from error
        if (
            path.is_symlink()
            or not stat.S_ISREG(value.st_mode)
            or value.st_uid != os.getuid()
            or stat.S_IMODE(value.st_mode) != 0o600
            or value.st_size != size
            or not hmac.compare_digest(hashlib.sha256(content).hexdigest(), digest)
            or (expected is not None and content != expected)
        ):
            raise ValueError("characterization persistence identity is invalid")
    return result


def build_sandboxed_characterization_command(
    *,
    python_executable: Path,
    entry_point: Path,
    repository_root: Path,
    storage_volume: Path,
) -> tuple[str, ...]:
    if not storage_volume.is_absolute():
        raise ValueError("characterization paths must be absolute")
    interpreter, canonical_entry, root = _canonical_execution_paths(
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
        os.fspath(canonical_entry),
        "--inside-network-sandbox",
        "--repository-root",
        os.fspath(root),
        "--storage-volume",
        os.fspath(storage_volume),
    )


def execute_network_denied_characterization(
    *, repository_root: Path, storage_volume: Path
) -> DataCharacterizationReportV1:
    if os.environ.get(_NETWORK_SANDBOX_MARKER) != "1":
        return _failed(CharacterizationFailureCode.SANDBOX_EXECUTION_FAILED)
    if not _isolated_runtime_active() or not _module_provenance_is_exact(repository_root):
        return _failed(CharacterizationFailureCode.RUNNER_INTEGRITY_FAILED)
    try:
        artifacts = characterize_admitted_data(
            repository_root=repository_root,
            storage_volume=storage_volume,
        )
    except ModelInputAdmissionError:
        return _failed(CharacterizationFailureCode.INPUT_VERIFICATION_FAILED)
    except (OSError, SourceAdapterError, TypeError, ValueError):
        return _failed(CharacterizationFailureCode.SOURCE_SCAN_FAILED)
    try:
        persist_characterization_artifacts(
            artifacts,
            repository_root=repository_root,
            storage_volume=storage_volume,
        )
        return artifacts.report
    except (ModelInputAdmissionError, OSError, TypeError, ValueError):
        return _failed(CharacterizationFailureCode.REPORT_PERSISTENCE_FAILED)


def run_sandboxed_characterization(
    *,
    python_executable: Path,
    entry_point: Path,
    repository_root: Path,
    storage_volume: Path,
) -> DataCharacterizationReportV1:
    if not _isolated_runtime_active() or not _module_provenance_is_exact(repository_root):
        return _failed(CharacterizationFailureCode.RUNNER_INTEGRITY_FAILED)
    try:
        command = build_sandboxed_characterization_command(
            python_executable=python_executable,
            entry_point=entry_point,
            repository_root=repository_root,
            storage_volume=storage_volume,
        )
        environment = {
            "LANG": "C",
            "LC_ALL": "C",
            _NETWORK_SANDBOX_MARKER: "1",
        }
        runner_before = characterization_runner_digest(repository_root)
    except (OSError, TypeError, ValueError):
        return _failed(CharacterizationFailureCode.RUNNER_INTEGRITY_FAILED)
    try:
        completed = subprocess.run(
            command,
            check=False,
            capture_output=True,
            timeout=CHARACTERIZATION_WALL_TIME_SECONDS,
            env=environment,
        )
        try:
            runner_after = characterization_runner_digest(repository_root)
        except (OSError, TypeError, ValueError):
            return _failed(CharacterizationFailureCode.RUNNER_INTEGRITY_FAILED)
        if runner_after != runner_before:
            return _failed(CharacterizationFailureCode.RUNNER_INTEGRITY_FAILED)
        if completed.returncode not in {0, 1} or completed.stderr or not completed.stdout:
            return _failed(CharacterizationFailureCode.SANDBOX_EXECUTION_FAILED)
        report = DataCharacterizationReportV1.from_json(completed.stdout)
        expected_returncode = 0 if report.outcome is CharacterizationOutcome.COMPLETE else 1
        if completed.returncode != expected_returncode:
            return _failed(CharacterizationFailureCode.SANDBOX_EXECUTION_FAILED)
        if report.outcome is CharacterizationOutcome.COMPLETE and (
            report.runner_bundle_sha256 != runner_before
            or report.runner_bundle_sha256 != runner_after
        ):
            return _failed(CharacterizationFailureCode.RUNNER_INTEGRITY_FAILED)
        if report.outcome is CharacterizationOutcome.COMPLETE:
            try:
                verify_characterization_persistence(
                    report,
                    repository_root=repository_root,
                    storage_volume=storage_volume,
                )
            except (ModelInputAdmissionError, OSError, TypeError, ValueError):
                return _failed(CharacterizationFailureCode.REPORT_PERSISTENCE_FAILED)
        return report
    except subprocess.TimeoutExpired:
        try:
            if characterization_runner_digest(repository_root) != runner_before:
                return _failed(CharacterizationFailureCode.RUNNER_INTEGRITY_FAILED)
        except (OSError, TypeError, ValueError):
            return _failed(CharacterizationFailureCode.RUNNER_INTEGRITY_FAILED)
        return _failed(CharacterizationFailureCode.SANDBOX_EXECUTION_FAILED)
    except (OSError, TypeError, ValueError):
        try:
            if characterization_runner_digest(repository_root) != runner_before:
                return _failed(CharacterizationFailureCode.RUNNER_INTEGRITY_FAILED)
        except (OSError, TypeError, ValueError):
            return _failed(CharacterizationFailureCode.RUNNER_INTEGRITY_FAILED)
        return _failed(CharacterizationFailureCode.SANDBOX_EXECUTION_FAILED)


__all__ = [
    "ADDVERB_CLASS_NAMES",
    "ADDVERB_INVENTORY_SHA256",
    "ADDVERB_SHA256",
    "ADDVERB_SOURCE_MANIFEST_SHA256",
    "CHARACTERIZATION_SCHEMA_VERSION",
    "LOCO_ANNOTATION_SHA256",
    "LOCO_ANNOTATION_SOURCE_MANIFEST_SHA256",
    "LOCO_MEDIA_INVENTORY_SHA256",
    "LOCO_MEDIA_SHA256",
    "LOCO_MEDIA_SOURCE_MANIFEST_SHA256",
    "MAX_CHARACTERIZATION_DETAIL_BYTES",
    "MAX_CHARACTERIZATION_REPORT_BYTES",
    "SH17_INVENTORY_SHA256",
    "SH17_SHA256",
    "SH17_SOURCE_MANIFEST_SHA256",
    "CharacterizationArtifacts",
    "CharacterizationFailureCode",
    "CharacterizationOutcome",
    "CharacterizationPersistence",
    "DataCharacterizationReportV1",
    "SourceCharacterizationFacts",
    "build_sandboxed_characterization_command",
    "characterization_counting_policy_sha256",
    "characterization_runner_digest",
    "characterize_admitted_data",
    "execute_network_denied_characterization",
    "persist_characterization_artifacts",
    "run_sandboxed_characterization",
    "verify_characterization_persistence",
]
