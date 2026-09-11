"""Exact, path-safe validation for the admitted Construction-PPE v1 source."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Annotated, Literal, cast

from pydantic import Field, model_validator

from warehouse_vpc.contracts.canonical import JsonValue, canonical_bytes
from warehouse_vpc.contracts.envelope import Sha256Digest
from warehouse_vpc.contracts.model import ContractModel
from warehouse_vpc.modeling.annotations import AnnotationCoverage, SourceAdapterMetadata
from warehouse_vpc.modeling.intake import (
    AdmissionResult,
    ModelInputAdmissionError,
    open_modeling_workspace,
    verify_admitted_input,
)
from warehouse_vpc.modeling.manifests import ManifestKind, ManifestReference
from warehouse_vpc.modeling.source_adapters import (
    CONSTRUCTION_PPE_CLASS_NAMES,
    CONSTRUCTION_PPE_PARTITIONS,
    ConstructionPpeSourceAdapter,
    SourceAdapterError,
)

CONSTRUCTION_PPE_VALIDATION_SCHEMA_VERSION = 1
CONSTRUCTION_PPE_SHA256 = "bef8dcb599aa4e9d9f5e602cb6fa7143d3c84d7f6a0ff40463d7f2a4c2632ccc"
CONSTRUCTION_PPE_SOURCE_MANIFEST_SHA256 = (
    "75ddb8844b433111de49695ceeea43a6ac07605ffbe5ab48dc044677b1e1ded4"
)
CONSTRUCTION_PPE_INVENTORY_SHA256 = (
    "6173036c77c7650a5a35b6cea880527a5e764c2d2992f7b4ce28c739d9012737"
)
CONSTRUCTION_PPE_METADATA_SHA256 = (
    "bfbc2471c75a82beaca2c255b7814d7eaf3087f191f1c7e43c8d8e90a27e961a"
)
CONSTRUCTION_PPE_DOCUMENTATION_SHA256 = (
    "0d96a4ff68ad6d4b6f1f30f713b18d5184912ba8dd389f86aa7710db079abcb0"
)
CONSTRUCTION_PPE_ARCHIVE_BYTES = 178_415_813
CONSTRUCTION_PPE_ARCHIVE_MEMBERS = 2_844
CONSTRUCTION_PPE_EXTRACTED_BYTES = 179_301_803
CONSTRUCTION_PPE_EDGE_QUANTIZED_ANNOTATIONS = 113
CONSTRUCTION_PPE_PARTITION_COUNTS = (
    ("test", 141, 141, 0, 1_251, 0, 19),
    ("train", 1_132, 1_142, 10, 9_098, 93, 81),
    ("val", 143, 143, 0, 1_172, 0, 13),
)

NonNegativeInt = Annotated[int, Field(strict=True, ge=0)]
PositiveInt = Annotated[int, Field(strict=True, gt=0)]


class ConstructionPpePartitionValidationV1(ContractModel):
    partition: Literal["test", "train", "val"]
    media_files: PositiveInt
    label_files: PositiveInt
    training_samples: PositiveInt
    orphan_label_files: NonNegativeInt
    sample_annotation_count: NonNegativeInt
    orphan_annotation_count: NonNegativeInt
    frame_edge_quantized_annotations: NonNegativeInt

    @model_validator(mode="after")
    def _validate_counts(self) -> ConstructionPpePartitionValidationV1:
        if self.training_samples != self.media_files:
            raise ValueError("every Construction-PPE training sample requires source media")
        if self.label_files != self.training_samples + self.orphan_label_files:
            raise ValueError("Construction-PPE label disposition totals are inconsistent")
        return self


class ConstructionPpeOrphanLabelV1(ContractModel):
    disposition: Literal["UNREFERENCED_LABEL_NO_MEDIA"] = "UNREFERENCED_LABEL_NO_MEDIA"
    source_label_id: str = Field(pattern=r"^sample-[0-9a-f]{64}$")
    content_sha256: Sha256Digest
    annotation_count: PositiveInt


class ConstructionPpeValidationReportV1(ContractModel):
    schema_version: Literal[1] = 1
    source_asset: ManifestReference
    blob_sha256: Sha256Digest
    source_manifest_sha256: Sha256Digest
    content_inventory_sha256: Sha256Digest
    metadata_sha256: Sha256Digest
    documentation_sha256: Sha256Digest
    annotation_coverage: Literal[AnnotationCoverage.UNKNOWN] = AnnotationCoverage.UNKNOWN
    class_names: tuple[str, ...]
    partitions: tuple[ConstructionPpePartitionValidationV1, ...]
    orphan_labels: tuple[ConstructionPpeOrphanLabelV1, ...]
    accounted_file_count: PositiveInt
    source_sample_count: PositiveInt
    source_annotation_count: NonNegativeInt
    orphan_annotation_count: NonNegativeInt

    @model_validator(mode="after")
    def _validate_exact_source(self) -> ConstructionPpeValidationReportV1:
        if self.source_asset != ManifestReference(
            manifest_kind=ManifestKind.SOURCE_ASSET,
            manifest_digest=CONSTRUCTION_PPE_SOURCE_MANIFEST_SHA256,
        ):
            raise ValueError("Construction-PPE source reference is not exact")
        if (
            self.blob_sha256 != CONSTRUCTION_PPE_SHA256
            or self.source_manifest_sha256 != CONSTRUCTION_PPE_SOURCE_MANIFEST_SHA256
            or self.content_inventory_sha256 != CONSTRUCTION_PPE_INVENTORY_SHA256
            or self.metadata_sha256 != CONSTRUCTION_PPE_METADATA_SHA256
            or self.documentation_sha256 != CONSTRUCTION_PPE_DOCUMENTATION_SHA256
            or self.class_names != CONSTRUCTION_PPE_CLASS_NAMES
            or tuple(item.partition for item in self.partitions) != CONSTRUCTION_PPE_PARTITIONS
            or self.accounted_file_count != CONSTRUCTION_PPE_ARCHIVE_MEMBERS
        ):
            raise ValueError("Construction-PPE validation report is not bound to v1")
        expected = {
            partition: (
                media,
                labels,
                orphan,
                sample_annotations,
                orphan_annotations,
                edge_quantized,
            )
            for (
                partition,
                media,
                labels,
                orphan,
                sample_annotations,
                orphan_annotations,
                edge_quantized,
            ) in CONSTRUCTION_PPE_PARTITION_COUNTS
        }
        if any(
            (
                item.media_files,
                item.label_files,
                item.orphan_label_files,
                item.sample_annotation_count,
                item.orphan_annotation_count,
                item.frame_edge_quantized_annotations,
            )
            != expected[item.partition]
            for item in self.partitions
        ):
            raise ValueError("Construction-PPE partition counts changed")
        if (
            len(self.orphan_labels) != 10
            or tuple(sorted(self.orphan_labels, key=lambda item: item.source_label_id))
            != self.orphan_labels
            or len({item.source_label_id for item in self.orphan_labels}) != len(self.orphan_labels)
            or self.source_sample_count != sum(item.training_samples for item in self.partitions)
            or self.source_annotation_count
            != sum(item.sample_annotation_count for item in self.partitions)
            or self.orphan_annotation_count
            != sum(item.orphan_annotation_count for item in self.partitions)
            or sum(item.frame_edge_quantized_annotations for item in self.partitions)
            != CONSTRUCTION_PPE_EDGE_QUANTIZED_ANNOTATIONS
        ):
            raise ValueError("Construction-PPE validation totals are inconsistent")
        return self

    def canonical_bytes(self) -> bytes:
        return canonical_bytes(cast(JsonValue, self.model_dump(mode="json")))

    def digest(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()


def _verify_exact_admission(admitted: AdmissionResult) -> None:
    record = admitted.record
    if (
        record.blob.sha256 != CONSTRUCTION_PPE_SHA256
        or record.blob.byte_size != CONSTRUCTION_PPE_ARCHIVE_BYTES
        or record.source_asset.manifest_digest != CONSTRUCTION_PPE_SOURCE_MANIFEST_SHA256
        or record.content_inventory_sha256 != CONSTRUCTION_PPE_INVENTORY_SHA256
        or record.archive_member_count != CONSTRUCTION_PPE_ARCHIVE_MEMBERS
        or record.extracted_byte_size != CONSTRUCTION_PPE_EXTRACTED_BYTES
    ):
        raise SourceAdapterError("Construction-PPE admission identity is not exact")


def validate_admitted_construction_ppe(
    *, repository_root: Path, storage_volume: Path
) -> ConstructionPpeValidationReportV1:
    """Reverify and inspect every admitted v1 file without following metadata actions."""

    workspace = open_modeling_workspace(repository_root, storage_volume=storage_volume)
    try:
        before = verify_admitted_input(workspace, CONSTRUCTION_PPE_SHA256)
    except ModelInputAdmissionError as error:
        raise SourceAdapterError("Construction-PPE admitted input is unavailable") from error
    _verify_exact_admission(before)
    source_reference = ManifestReference(
        manifest_kind=ManifestKind.SOURCE_ASSET,
        manifest_digest=CONSTRUCTION_PPE_SOURCE_MANIFEST_SHA256,
    )
    inspection = ConstructionPpeSourceAdapter(
        metadata=SourceAdapterMetadata(
            source_asset=source_reference,
            source_namespace="construction-ppe",
            source_version="1.0.0",
        ),
        dataset_root=before.directory / "payload",
    ).inspect()
    try:
        report = ConstructionPpeValidationReportV1(
            source_asset=source_reference,
            blob_sha256=CONSTRUCTION_PPE_SHA256,
            source_manifest_sha256=CONSTRUCTION_PPE_SOURCE_MANIFEST_SHA256,
            content_inventory_sha256=CONSTRUCTION_PPE_INVENTORY_SHA256,
            metadata_sha256=inspection.metadata_sha256,
            documentation_sha256=inspection.documentation_sha256,
            class_names=inspection.class_names,
            partitions=tuple(
                ConstructionPpePartitionValidationV1(
                    partition=cast(Literal["test", "train", "val"], item.partition),
                    media_files=item.media_files,
                    label_files=item.label_files,
                    training_samples=item.training_samples,
                    orphan_label_files=item.orphan_label_files,
                    sample_annotation_count=item.sample_annotation_count,
                    orphan_annotation_count=item.orphan_annotation_count,
                    frame_edge_quantized_annotations=item.frame_edge_quantized_annotations,
                )
                for item in inspection.partitions
            ),
            orphan_labels=tuple(
                ConstructionPpeOrphanLabelV1(
                    source_label_id=item.source_label_id,
                    content_sha256=item.content_sha256,
                    annotation_count=item.annotation_count,
                )
                for item in inspection.orphan_labels
            ),
            accounted_file_count=inspection.accounted_file_count,
            source_sample_count=len(inspection.samples),
            source_annotation_count=sum(len(sample.annotations) for sample in inspection.samples),
            orphan_annotation_count=sum(item.annotation_count for item in inspection.orphan_labels),
        )
    except ValueError as error:
        raise SourceAdapterError("Construction-PPE exact validation failed") from error

    try:
        after = verify_admitted_input(workspace, CONSTRUCTION_PPE_SHA256)
    except ModelInputAdmissionError as error:
        raise SourceAdapterError("Construction-PPE admitted input changed") from error
    if after.record != before.record:
        raise SourceAdapterError("Construction-PPE admitted input changed during validation")
    return report
