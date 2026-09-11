"""Framework-neutral, loss-accounted annotation normalization for Phase 4."""

from __future__ import annotations

import hashlib
import math
from collections import Counter
from collections.abc import Iterable, Iterator
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Annotated, Literal, Protocol, cast

from pydantic import Field, Strict, StringConstraints, field_validator, model_validator

from warehouse_vpc.contracts.canonical import (
    ContractCanonicalizationError,
    JsonValue,
    canonical_bytes,
    parse_json_strict,
)
from warehouse_vpc.contracts.envelope import Sha256Digest
from warehouse_vpc.contracts.model import ContractModel
from warehouse_vpc.modeling.contracts import (
    TASK_CLASS_BOUNDARIES,
    WAREHOUSE_ONTOLOGY_ID,
    WAREHOUSE_ONTOLOGY_VERSION,
    CanonicalClass,
    PixelBox,
    WarehouseModelTask,
)
from warehouse_vpc.modeling.manifests import (
    ManifestDocumentV1,
    ManifestKind,
    ManifestReference,
    MappingDisposition,
    OntologyConversionManifestBody,
    SourceClassMapping,
)

CANONICAL_ANNOTATION_SCHEMA_VERSION = 1
MAX_CANONICAL_SAMPLE_BYTES = 8 * 1024 * 1024
# Six-decimal YOLO publishers serialize center and size independently. A box
# that ends exactly at a frame edge can therefore reconstruct one half-unit in
# the final decimal place outside [0, 1]. Preserve the source values and snap
# only that bounded sub-pixel representation drift during pixel conversion.
_YOLO_RECONSTRUCTED_EDGE_TOLERANCE = Decimal("5.000001e-7")

type AnnotationToken = Annotated[
    str,
    StringConstraints(
        strict=True,
        min_length=1,
        max_length=128,
        pattern=r"^[a-z][a-z0-9]*(?:[._-][a-z0-9]+)*$",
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
type BoundedText = Annotated[
    str,
    StringConstraints(
        strict=True,
        min_length=1,
        max_length=256,
        pattern=r"^[^\x00-\x1f\x7f]+$",
    ),
]
type SourceFieldToken = Annotated[
    str,
    StringConstraints(
        strict=True,
        min_length=1,
        max_length=96,
        pattern=r"^[a-z][a-z0-9]*(?:[._-][a-z0-9]+)*$",
    ),
]
type ImageDimension = Annotated[int, Strict(), Field(ge=1, le=32_768)]
type FiniteCoordinate = Annotated[float, Strict(), Field(allow_inf_nan=False)]
type YoloLabelText = Annotated[str, StringConstraints(strict=True, max_length=256 * 1024)]


class SourceCoordinateFormat(StrEnum):
    PIXEL_XYXY = "PIXEL_XYXY"
    PIXEL_XYWH = "PIXEL_XYWH"
    NORMALIZED_XYXY = "NORMALIZED_XYXY"
    YOLO_NORMALIZED_CXCYWH = "YOLO_NORMALIZED_CXCYWH"


class AnnotationCoverage(StrEnum):
    """Whether an empty/unlisted source region may honestly mean background."""

    COMPLETE = "COMPLETE"
    PARTIAL = "PARTIAL"
    UNKNOWN = "UNKNOWN"


class SourceLabelQuality(StrEnum):
    RESOLVED = "RESOLVED"
    AMBIGUOUS = "AMBIGUOUS"
    UNKNOWN = "UNKNOWN"


class SourceVisibility(StrEnum):
    VISIBLE = "VISIBLE"
    PARTIALLY_VISIBLE = "PARTIALLY_VISIBLE"
    NOT_OBSERVABLE = "NOT_OBSERVABLE"
    UNKNOWN = "UNKNOWN"


class SourceAnnotationFlag(StrEnum):
    CROWD = "CROWD"
    DIFFICULT = "DIFFICULT"
    OCCLUDED = "OCCLUDED"
    TRUNCATED = "TRUNCATED"


class AnnotationResolution(StrEnum):
    CANONICAL = "CANONICAL"
    UNMAPPED = "UNMAPPED"
    DROPPED = "DROPPED"
    AMBIGUOUS = "AMBIGUOUS"
    UNKNOWN = "UNKNOWN"


class MappingEffect(StrEnum):
    IDENTITY = "IDENTITY"
    RENAMED = "RENAMED"
    MERGED = "MERGED"
    UNMAPPED = "UNMAPPED"
    DROPPED = "DROPPED"
    AMBIGUOUS = "AMBIGUOUS"
    UNKNOWN = "UNKNOWN"


class ConversionIssueKind(StrEnum):
    SOURCE_CLASS_MERGED = "SOURCE_CLASS_MERGED"
    SOURCE_CLASS_UNMAPPED = "SOURCE_CLASS_UNMAPPED"
    SOURCE_CLASS_DROPPED = "SOURCE_CLASS_DROPPED"
    SOURCE_CLASS_AMBIGUOUS = "SOURCE_CLASS_AMBIGUOUS"
    SOURCE_CLASS_UNKNOWN = "SOURCE_CLASS_UNKNOWN"
    SOURCE_FIELD_UNSUPPORTED = "SOURCE_FIELD_UNSUPPORTED"


class YoloExportDisposition(StrEnum):
    EXPORTED = "EXPORTED"
    BLOCKED = "BLOCKED"


class YoloBlockReason(StrEnum):
    INCOMPLETE_ANNOTATION_COVERAGE = "INCOMPLETE_ANNOTATION_COVERAGE"
    INCOMPLETE_CLASS_COVERAGE = "INCOMPLETE_CLASS_COVERAGE"
    UNMAPPED_LABEL = "UNMAPPED_LABEL"
    DROPPED_LABEL = "DROPPED_LABEL"
    AMBIGUOUS_LABEL = "AMBIGUOUS_LABEL"
    UNKNOWN_LABEL = "UNKNOWN_LABEL"
    NOT_OBSERVABLE = "NOT_OBSERVABLE"
    UNSUPPORTED_SOURCE_FIELD = "UNSUPPORTED_SOURCE_FIELD"
    UNSUPPORTED_TRAINER_SEMANTICS = "UNSUPPORTED_TRAINER_SEMANTICS"
    CLASS_NOT_SELECTED = "CLASS_NOT_SELECTED"


class YoloLossKind(StrEnum):
    SOURCE_LINEAGE_OMITTED = "SOURCE_LINEAGE_OMITTED"
    SOURCE_COORDINATE_FORM_OMITTED = "SOURCE_COORDINATE_FORM_OMITTED"
    SOURCE_LABEL_IDENTITY_OMITTED = "SOURCE_LABEL_IDENTITY_OMITTED"
    VISIBILITY_METADATA_OMITTED = "VISIBILITY_METADATA_OMITTED"
    SOURCE_FLAGS_OMITTED = "SOURCE_FLAGS_OMITTED"
    MERGED_CLASS_DETAIL_OMITTED = "MERGED_CLASS_DETAIL_OMITTED"


_EXPORTABLE_CLASSES = frozenset(
    class_id
    for task_id, class_ids in TASK_CLASS_BOUNDARIES.items()
    if task_id is not WarehouseModelTask.PROCESS_LOCAL_TRACKING
    for class_id in class_ids
)


class AnnotationConversionError(ValueError):
    """Source annotations cannot be converted under the declared contract."""


class UnsupportedCanonicalAnnotationVersion(ValueError):
    """The supplied canonical annotation record uses an unsupported version."""


class SourceBox(ContractModel):
    coordinate_format: SourceCoordinateFormat
    values: tuple[FiniteCoordinate, FiniteCoordinate, FiniteCoordinate, FiniteCoordinate]

    @model_validator(mode="after")
    def _validate_coordinates(self) -> SourceBox:
        if any(value == 0.0 and math.copysign(1.0, value) < 0 for value in self.values):
            raise ValueError("source coordinates cannot contain negative zero")
        if self.coordinate_format in {
            SourceCoordinateFormat.NORMALIZED_XYXY,
            SourceCoordinateFormat.YOLO_NORMALIZED_CXCYWH,
        }:
            if any(value < 0.0 or value > 1.0 for value in self.values):
                raise ValueError("normalized source coordinates must remain within zero and one")
        elif any(value < 0.0 for value in self.values):
            raise ValueError("pixel source coordinates cannot be negative")

        first, second, third, fourth = self.values
        if self.coordinate_format in {
            SourceCoordinateFormat.PIXEL_XYXY,
            SourceCoordinateFormat.NORMALIZED_XYXY,
        }:
            if third <= first or fourth <= second:
                raise ValueError("source xyxy box must have positive width and height")
        elif third <= 0.0 or fourth <= 0.0:
            raise ValueError("source xywh box must have positive width and height")
        return self

    def to_pixel_box(self, *, width: int, height: int) -> PixelBox:
        first, second, third, fourth = self.values
        if self.coordinate_format is SourceCoordinateFormat.PIXEL_XYXY:
            x1, y1, x2, y2 = first, second, third, fourth
        elif self.coordinate_format is SourceCoordinateFormat.PIXEL_XYWH:
            x1, y1, x2, y2 = first, second, first + third, second + fourth
        elif self.coordinate_format is SourceCoordinateFormat.NORMALIZED_XYXY:
            x1, y1, x2, y2 = (
                first * width,
                second * height,
                third * width,
                fourth * height,
            )
        else:
            # Independently serialized normalized centers and sizes can
            # reconstruct a conceptual frame-edge box just outside [0, 1].
            # Snap only the bounded representation drift declared above.
            normalized_x1 = first - third / 2.0
            normalized_y1 = second - fourth / 2.0
            normalized_x2 = first + third / 2.0
            normalized_y2 = second + fourth / 2.0
            tolerance = float(_YOLO_RECONSTRUCTED_EDGE_TOLERANCE)
            if (
                normalized_x1 < -tolerance
                or normalized_y1 < -tolerance
                or normalized_x2 > 1.0 + tolerance
                or normalized_y2 > 1.0 + tolerance
            ):
                raise AnnotationConversionError(
                    "normalized YOLO source box exceeds its declared image dimensions"
                )
            center_x = first * width
            center_y = second * height
            box_width = third * width
            box_height = fourth * height
            x1 = center_x - box_width / 2.0
            y1 = center_y - box_height / 2.0
            x2 = center_x + box_width / 2.0
            y2 = center_y + box_height / 2.0
            if x1 < 0.0 and normalized_x1 >= -tolerance:
                x1 = 0.0
            if y1 < 0.0 and normalized_y1 >= -tolerance:
                y1 = 0.0
            if x2 > width and normalized_x2 <= 1.0 + tolerance:
                x2 = float(width)
            if y2 > height and normalized_y2 <= 1.0 + tolerance:
                y2 = float(height)
        if x1 < 0.0 or y1 < 0.0 or x2 > width or y2 > height:
            raise AnnotationConversionError("source box exceeds its declared image dimensions")
        try:
            return PixelBox(x1=x1, y1=y1, x2=x2, y2=y2)
        except ValueError as error:
            raise AnnotationConversionError("source box cannot become a valid pixel box") from error


class SourceAnnotation(ContractModel):
    source_annotation_id: AnnotationToken
    source_label: SourceLabel | None = None
    label_quality: SourceLabelQuality
    box: SourceBox | None = None
    visibility: SourceVisibility
    flags: tuple[SourceAnnotationFlag, ...] = Field(default=(), max_length=4)
    unsupported_fields: tuple[SourceFieldToken, ...] = Field(default=(), max_length=32)

    @field_validator("flags")
    @classmethod
    def _sort_flags(
        cls, values: tuple[SourceAnnotationFlag, ...]
    ) -> tuple[SourceAnnotationFlag, ...]:
        if len(set(values)) != len(values):
            raise ValueError("source annotation flags must be unique")
        return tuple(sorted(values, key=lambda value: value.value))

    @field_validator("unsupported_fields")
    @classmethod
    def _sort_unsupported_fields(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        if len(set(values)) != len(values):
            raise ValueError("unsupported source fields must be unique")
        return tuple(sorted(values))

    @model_validator(mode="after")
    def _validate_source_truth(self) -> SourceAnnotation:
        if self.label_quality is SourceLabelQuality.UNKNOWN:
            if self.source_label is not None:
                raise ValueError("an unknown source label cannot claim label text")
        elif self.source_label is None:
            raise ValueError("resolved or ambiguous source labels require label text")
        if (
            self.visibility
            in {
                SourceVisibility.VISIBLE,
                SourceVisibility.PARTIALLY_VISIBLE,
            }
            and self.box is None
        ):
            raise ValueError("visible source annotations require a box")
        return self


class SourceAnnotationSample(ContractModel):
    source_sample_id: AnnotationToken
    source_media_sha256: Sha256Digest
    width: ImageDimension
    height: ImageDimension
    annotation_coverage: AnnotationCoverage
    annotations: tuple[SourceAnnotation, ...] = Field(default=(), max_length=1024)

    @field_validator("annotations")
    @classmethod
    def _sort_annotations(
        cls, values: tuple[SourceAnnotation, ...]
    ) -> tuple[SourceAnnotation, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.source_annotation_id))
        if len({item.source_annotation_id for item in ordered}) != len(ordered):
            raise ValueError("source annotation identities must be unique within a sample")
        return ordered


class SourceAdapterMetadata(ContractModel):
    source_asset: ManifestReference
    source_namespace: AnnotationToken
    source_version: BoundedText

    @model_validator(mode="after")
    def _validate_source_asset(self) -> SourceAdapterMetadata:
        if self.source_asset.manifest_kind is not ManifestKind.SOURCE_ASSET:
            raise ValueError("annotation adapter requires a source-asset manifest reference")
        return self


class AnnotationSourceAdapter(Protocol):
    """Minimal streaming seam; source-specific parsing is deferred until P4-009."""

    @property
    def metadata(self) -> SourceAdapterMetadata: ...

    def iter_samples(self) -> Iterable[SourceAnnotationSample]: ...


class ConversionIssue(ContractModel):
    kind: ConversionIssueKind
    reason_code: AnnotationToken
    source_field: SourceFieldToken | None = None

    @model_validator(mode="after")
    def _validate_field(self) -> ConversionIssue:
        has_field = self.kind is ConversionIssueKind.SOURCE_FIELD_UNSUPPORTED
        if has_field != (self.source_field is not None):
            raise ValueError("only unsupported-field issues identify a source field")
        return self


class CanonicalAnnotation(ContractModel):
    source: SourceAnnotation
    resolution: AnnotationResolution
    mapping_effect: MappingEffect
    canonical_class_id: CanonicalClass | None = None
    pixel_box: PixelBox | None = None
    mapping_reason_code: AnnotationToken | None = None
    issues: tuple[ConversionIssue, ...] = Field(default=(), max_length=40)

    @field_validator("issues")
    @classmethod
    def _sort_issues(cls, values: tuple[ConversionIssue, ...]) -> tuple[ConversionIssue, ...]:
        ordered = tuple(sorted(values, key=lambda item: (item.kind.value, item.source_field or "")))
        identities = {(item.kind, item.source_field) for item in ordered}
        if len(identities) != len(ordered):
            raise ValueError("conversion issues must be unique")
        return ordered

    @model_validator(mode="after")
    def _validate_resolution(self) -> CanonicalAnnotation:
        if self.resolution is AnnotationResolution.CANONICAL:
            if self.canonical_class_id is None or self.mapping_reason_code is not None:
                raise ValueError("canonical annotations require only a canonical class")
            if self.canonical_class_id not in _EXPORTABLE_CLASSES:
                raise ValueError("canonical annotations cannot use an abstract class")
            if self.mapping_effect not in {
                MappingEffect.IDENTITY,
                MappingEffect.RENAMED,
                MappingEffect.MERGED,
            }:
                raise ValueError("canonical annotation has an incompatible mapping effect")
            if (
                self.mapping_effect is MappingEffect.IDENTITY
                and self.source.source_label != self.canonical_class_id.value
            ):
                raise ValueError("identity mapping requires equal source and canonical labels")
            if (
                self.mapping_effect is MappingEffect.RENAMED
                and self.source.source_label == self.canonical_class_id.value
            ):
                raise ValueError("renamed mapping requires different source and canonical labels")
        else:
            if self.canonical_class_id is not None or self.mapping_reason_code is None:
                raise ValueError("unresolved annotations require only a mapping reason")
            if self.mapping_effect.value != self.resolution.value:
                raise ValueError("unresolved annotation effect must match its resolution")
        if (self.source.label_quality is SourceLabelQuality.UNKNOWN) != (
            self.resolution is AnnotationResolution.UNKNOWN
        ):
            raise ValueError("unknown source labels must remain unknown")
        if (self.source.label_quality is SourceLabelQuality.AMBIGUOUS) != (
            self.resolution is AnnotationResolution.AMBIGUOUS
        ):
            raise ValueError("ambiguous source labels must remain ambiguous")
        if (self.source.box is None) != (self.pixel_box is None):
            raise ValueError("canonical geometry must preserve source geometry presence")
        unsupported_fields = {
            item.source_field
            for item in self.issues
            if item.kind is ConversionIssueKind.SOURCE_FIELD_UNSUPPORTED
        }
        if unsupported_fields != set(self.source.unsupported_fields):
            raise ValueError("canonical issues must account for every unsupported source field")
        mapping_issue_kinds = {
            item.kind
            for item in self.issues
            if item.kind is not ConversionIssueKind.SOURCE_FIELD_UNSUPPORTED
        }
        expected_issue = {
            MappingEffect.MERGED: ConversionIssueKind.SOURCE_CLASS_MERGED,
            MappingEffect.UNMAPPED: ConversionIssueKind.SOURCE_CLASS_UNMAPPED,
            MappingEffect.DROPPED: ConversionIssueKind.SOURCE_CLASS_DROPPED,
            MappingEffect.AMBIGUOUS: ConversionIssueKind.SOURCE_CLASS_AMBIGUOUS,
            MappingEffect.UNKNOWN: ConversionIssueKind.SOURCE_CLASS_UNKNOWN,
        }.get(self.mapping_effect)
        if mapping_issue_kinds != ({expected_issue} if expected_issue is not None else set()):
            raise ValueError("canonical mapping effect requires exact loss accounting")
        if self.mapping_reason_code is not None and any(
            item.kind is expected_issue and item.reason_code != self.mapping_reason_code
            for item in self.issues
        ):
            raise ValueError("canonical mapping reason and issue accounting must agree")
        return self


class CanonicalAnnotationSampleV1(ContractModel):
    schema_version: Literal[1] = 1
    ontology_id: Literal["warehouse-observation"] = "warehouse-observation"
    ontology_version: Literal[1] = 1
    source_asset: ManifestReference
    conversion: ManifestReference
    source_namespace: AnnotationToken
    source_version: BoundedText
    source: SourceAnnotationSample
    complete_canonical_class_ids: tuple[CanonicalClass, ...] = Field(max_length=32)
    annotations: tuple[CanonicalAnnotation, ...] = Field(max_length=1024)

    @field_validator("schema_version", "ontology_version", mode="before")
    @classmethod
    def _require_exact_integer_version(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("canonical annotation versions must be exact integers")
        return value

    @field_validator("source_asset", "conversion", "source", mode="before")
    @classmethod
    def _revalidate_nested_record(cls, value: object) -> object:
        if isinstance(value, ContractModel):
            return value.model_dump(mode="python")
        return value

    @field_validator("annotations", mode="before")
    @classmethod
    def _revalidate_nested_annotations(cls, value: object) -> object:
        if isinstance(value, tuple | list):
            return tuple(
                item.model_dump(mode="python") if isinstance(item, ContractModel) else item
                for item in value
            )
        return value

    @field_validator("complete_canonical_class_ids")
    @classmethod
    def _canonicalize_complete_classes(
        cls, values: tuple[CanonicalClass, ...]
    ) -> tuple[CanonicalClass, ...]:
        if len(set(values)) != len(values):
            raise ValueError("complete canonical classes must be unique")
        if any(value not in _EXPORTABLE_CLASSES for value in values):
            raise ValueError("complete canonical classes cannot contain an abstract class")
        return tuple(sorted(values, key=lambda value: value.value))

    @model_validator(mode="after")
    def _validate_identity(self) -> CanonicalAnnotationSampleV1:
        if self.schema_version != CANONICAL_ANNOTATION_SCHEMA_VERSION:
            raise ValueError("unsupported canonical annotation schema version")
        if self.ontology_id != WAREHOUSE_ONTOLOGY_ID:
            raise ValueError("canonical annotation ontology id is incompatible")
        if self.ontology_version != WAREHOUSE_ONTOLOGY_VERSION:
            raise ValueError("canonical annotation ontology version is incompatible")
        if self.source_asset.manifest_kind is not ManifestKind.SOURCE_ASSET:
            raise ValueError("canonical annotations require a source-asset reference")
        if self.conversion.manifest_kind is not ManifestKind.ONTOLOGY_CONVERSION:
            raise ValueError("canonical annotations require a conversion reference")
        if len(self.annotations) != len(self.source.annotations):
            raise ValueError("every source annotation requires one conversion outcome")
        if tuple(item.source for item in self.annotations) != self.source.annotations:
            raise ValueError("canonical annotation lineage must preserve every source record")
        complete_classes = set(self.complete_canonical_class_ids)
        if self.source.annotation_coverage is not AnnotationCoverage.COMPLETE and complete_classes:
            raise ValueError("incomplete source coverage cannot claim complete canonical classes")
        if self.source.annotation_coverage is AnnotationCoverage.COMPLETE and any(
            item.canonical_class_id is not None and item.canonical_class_id not in complete_classes
            for item in self.annotations
        ):
            raise ValueError("every resolved source class requires canonical coverage")
        for item in self.annotations:
            expected_box = (
                None
                if item.source.box is None
                else item.source.box.to_pixel_box(
                    width=self.source.width,
                    height=self.source.height,
                )
            )
            if item.pixel_box != expected_box:
                raise ValueError("canonical geometry must equal the declared source conversion")
        try:
            canonical_bytes(
                cast(JsonValue, self.model_dump(mode="json")),
                max_bytes=MAX_CANONICAL_SAMPLE_BYTES,
            )
        except ContractCanonicalizationError as error:
            raise ValueError(
                "canonical annotation record exceeds its serialization limit"
            ) from error
        return self

    def canonical_bytes(self) -> bytes:
        validated = type(self).model_validate(self.model_dump(mode="python"))
        return canonical_bytes(
            cast(JsonValue, validated.model_dump(mode="json")),
            max_bytes=MAX_CANONICAL_SAMPLE_BYTES,
        )

    @property
    def content_digest(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()

    @classmethod
    def from_json(cls, raw: bytes | str) -> CanonicalAnnotationSampleV1:
        parsed = parse_json_strict(raw, max_bytes=MAX_CANONICAL_SAMPLE_BYTES)
        if (
            not isinstance(parsed, dict)
            or type(parsed.get("schema_version")) is not int
            or parsed.get("schema_version") != CANONICAL_ANNOTATION_SCHEMA_VERSION
            or type(parsed.get("ontology_version")) is not int
            or parsed.get("ontology_version") != WAREHOUSE_ONTOLOGY_VERSION
        ):
            raise UnsupportedCanonicalAnnotationVersion(
                "unsupported canonical annotation schema version"
            )
        return cls.model_validate(parsed)


class YoloExportSpec(ContractModel):
    class_order: tuple[CanonicalClass, ...] = Field(min_length=1, max_length=32)

    @field_validator("class_order")
    @classmethod
    def _validate_classes(cls, values: tuple[CanonicalClass, ...]) -> tuple[CanonicalClass, ...]:
        if len(set(values)) != len(values):
            raise ValueError("YOLO class order cannot contain duplicates")
        if any(value not in _EXPORTABLE_CLASSES for value in values):
            raise ValueError("YOLO class order contains a non-observable abstract class")
        return values


def _canonical_number(value: float) -> str:
    return canonical_bytes(cast(JsonValue, value)).decode("ascii")


def _validated_yolo_rows(
    label_text: str,
    *,
    class_count: int,
    expected_count: int,
) -> tuple[tuple[int, Decimal, Decimal, Decimal, Decimal], ...]:
    if expected_count == 0:
        if label_text:
            raise ValueError("an empty YOLO sample cannot contain label rows")
        return ()
    if not label_text or not label_text.endswith("\n") or "\r" in label_text:
        raise ValueError("YOLO label text requires one newline-terminated row per annotation")
    lines = label_text[:-1].split("\n")
    if len(lines) != expected_count:
        raise ValueError("YOLO label row count must equal the exported annotation count")

    rows: list[tuple[int, Decimal, Decimal, Decimal, Decimal]] = []
    for line in lines:
        tokens = line.split(" ")
        if len(tokens) != 5 or any(not token for token in tokens):
            raise ValueError("each YOLO label row requires exactly five single-spaced fields")
        try:
            class_index = int(tokens[0])
        except ValueError as error:
            raise ValueError("YOLO class index must be a canonical integer") from error
        if tokens[0] != str(class_index) or not 0 <= class_index < class_count:
            raise ValueError("YOLO class index is outside the declared class order")

        number_tokens = tokens[1:]
        try:
            float_values = tuple(float(token) for token in number_tokens)
            decimal_values = tuple(Decimal(token) for token in number_tokens)
        except (InvalidOperation, ValueError) as error:
            raise ValueError("YOLO coordinates must be canonical finite numbers") from error
        if any(
            not math.isfinite(value) or _canonical_number(value) != token
            for value, token in zip(float_values, number_tokens, strict=True)
        ):
            raise ValueError("YOLO coordinates must use canonical finite number text")
        center_x, center_y, width, height = decimal_values
        if (
            not Decimal(0) <= center_x <= Decimal(1)
            or not Decimal(0) <= center_y <= Decimal(1)
            or not Decimal(0) < width <= Decimal(1)
            or not Decimal(0) < height <= Decimal(1)
            # Center and size are independently serialized values. Permit only
            # the bounded frame-edge reconstruction drift declared above;
            # each component remains strictly bounded.
            or center_x - width / 2 < -_YOLO_RECONSTRUCTED_EDGE_TOLERANCE
            or center_x + width / 2 > 1 + _YOLO_RECONSTRUCTED_EDGE_TOLERANCE
            or center_y - height / 2 < -_YOLO_RECONSTRUCTED_EDGE_TOLERANCE
            or center_y + height / 2 > 1 + _YOLO_RECONSTRUCTED_EDGE_TOLERANCE
        ):
            raise ValueError("YOLO label box must remain within normalized frame bounds")
        rows.append((class_index, center_x, center_y, width, height))
    if rows != sorted(rows):
        raise ValueError("YOLO label rows must use deterministic canonical ordering")
    return tuple(rows)


class YoloSampleView(ContractModel):
    source_sample_id: AnnotationToken
    canonical_sample_sha256: Sha256Digest
    class_order: tuple[CanonicalClass, ...]
    disposition: YoloExportDisposition
    label_text: YoloLabelText | None = None
    blocking_reasons: tuple[YoloBlockReason, ...] = Field(default=(), max_length=10)
    loss_accounting: tuple[YoloLossKind, ...] = Field(default=(), max_length=6)
    canonical_annotation_count: int = Field(strict=True, ge=0, le=1024)
    exported_annotation_count: int = Field(strict=True, ge=0, le=1024)

    @field_validator("class_order")
    @classmethod
    def _validate_class_order(
        cls, values: tuple[CanonicalClass, ...]
    ) -> tuple[CanonicalClass, ...]:
        return YoloExportSpec(class_order=values).class_order

    @field_validator("blocking_reasons")
    @classmethod
    def _sort_blocking_reasons(
        cls, values: tuple[YoloBlockReason, ...]
    ) -> tuple[YoloBlockReason, ...]:
        if len(set(values)) != len(values):
            raise ValueError("YOLO blocking reasons must be unique")
        return tuple(sorted(values, key=lambda value: value.value))

    @field_validator("loss_accounting")
    @classmethod
    def _sort_losses(cls, values: tuple[YoloLossKind, ...]) -> tuple[YoloLossKind, ...]:
        if len(set(values)) != len(values):
            raise ValueError("YOLO loss accounting must be unique")
        return tuple(sorted(values, key=lambda value: value.value))

    @model_validator(mode="after")
    def _validate_disposition(self) -> YoloSampleView:
        if self.disposition is YoloExportDisposition.EXPORTED:
            if self.label_text is None or self.blocking_reasons:
                raise ValueError("an exported YOLO sample requires label text and no blockers")
            if self.exported_annotation_count != self.canonical_annotation_count:
                raise ValueError("an exported YOLO sample cannot silently omit annotations")
            _validated_yolo_rows(
                self.label_text,
                class_count=len(self.class_order),
                expected_count=self.exported_annotation_count,
            )
            baseline_losses = {
                YoloLossKind.SOURCE_LINEAGE_OMITTED,
                YoloLossKind.SOURCE_COORDINATE_FORM_OMITTED,
                YoloLossKind.SOURCE_LABEL_IDENTITY_OMITTED,
            }
            if self.exported_annotation_count == 0:
                if self.loss_accounting:
                    raise ValueError("an empty YOLO sample cannot claim annotation losses")
            elif not baseline_losses.issubset(self.loss_accounting):
                raise ValueError("YOLO output must account for omitted canonical metadata")
        elif (
            self.label_text is not None
            or not self.blocking_reasons
            or self.exported_annotation_count != 0
            or self.loss_accounting
        ):
            raise ValueError("a blocked YOLO sample requires only blockers and no label output")
        return self


def _validated_conversion(
    conversion: ManifestDocumentV1,
) -> tuple[ManifestDocumentV1, OntologyConversionManifestBody]:
    try:
        validated = ManifestDocumentV1.model_validate(conversion.model_dump(mode="python"))
    except (TypeError, ValueError) as error:
        raise AnnotationConversionError("conversion manifest is invalid") from error
    body = validated.body
    if not isinstance(body, OntologyConversionManifestBody):
        raise AnnotationConversionError("annotation conversion requires an ontology manifest")
    for mapping in body.class_mappings:
        if (
            mapping.disposition is MappingDisposition.CANONICAL
            and mapping.canonical_class_id not in _EXPORTABLE_CLASSES
        ):
            raise AnnotationConversionError("conversion maps to a non-observable abstract class")
    return validated, body


def _conversion_issue(
    kind: ConversionIssueKind,
    reason_code: str,
    *,
    source_field: str | None = None,
) -> ConversionIssue:
    return ConversionIssue(kind=kind, reason_code=reason_code, source_field=source_field)


def _convert_annotation(
    annotation: SourceAnnotation,
    *,
    width: int,
    height: int,
    mappings: dict[str, SourceClassMapping],
    merged_targets: frozenset[CanonicalClass],
) -> CanonicalAnnotation:
    pixel_box = (
        None if annotation.box is None else annotation.box.to_pixel_box(width=width, height=height)
    )
    issues = [
        _conversion_issue(
            ConversionIssueKind.SOURCE_FIELD_UNSUPPORTED,
            "unsupported-source-field",
            source_field=field,
        )
        for field in annotation.unsupported_fields
    ]
    if annotation.label_quality is SourceLabelQuality.UNKNOWN:
        issues.append(
            _conversion_issue(ConversionIssueKind.SOURCE_CLASS_UNKNOWN, "source-label-unknown")
        )
        return CanonicalAnnotation(
            source=annotation,
            resolution=AnnotationResolution.UNKNOWN,
            mapping_effect=MappingEffect.UNKNOWN,
            pixel_box=pixel_box,
            mapping_reason_code="source-label-unknown",
            issues=tuple(issues),
        )
    if annotation.label_quality is SourceLabelQuality.AMBIGUOUS:
        issues.append(
            _conversion_issue(ConversionIssueKind.SOURCE_CLASS_AMBIGUOUS, "source-label-ambiguous")
        )
        return CanonicalAnnotation(
            source=annotation,
            resolution=AnnotationResolution.AMBIGUOUS,
            mapping_effect=MappingEffect.AMBIGUOUS,
            pixel_box=pixel_box,
            mapping_reason_code="source-label-ambiguous",
            issues=tuple(issues),
        )

    assert annotation.source_label is not None
    mapping = mappings.get(annotation.source_label)
    if mapping is None or mapping.disposition is MappingDisposition.UNMAPPED:
        reason_code = mapping.reason_code if mapping is not None else "mapping-not-declared"
        assert reason_code is not None
        issues.append(_conversion_issue(ConversionIssueKind.SOURCE_CLASS_UNMAPPED, reason_code))
        return CanonicalAnnotation(
            source=annotation,
            resolution=AnnotationResolution.UNMAPPED,
            mapping_effect=MappingEffect.UNMAPPED,
            pixel_box=pixel_box,
            mapping_reason_code=reason_code,
            issues=tuple(issues),
        )
    if mapping.disposition is MappingDisposition.DROPPED:
        assert mapping.reason_code is not None
        issues.append(
            _conversion_issue(ConversionIssueKind.SOURCE_CLASS_DROPPED, mapping.reason_code)
        )
        return CanonicalAnnotation(
            source=annotation,
            resolution=AnnotationResolution.DROPPED,
            mapping_effect=MappingEffect.DROPPED,
            pixel_box=pixel_box,
            mapping_reason_code=mapping.reason_code,
            issues=tuple(issues),
        )

    canonical_class = mapping.canonical_class_id
    assert canonical_class is not None
    if canonical_class in merged_targets:
        effect = MappingEffect.MERGED
        issues.append(
            _conversion_issue(ConversionIssueKind.SOURCE_CLASS_MERGED, "source-classes-merged")
        )
    elif annotation.source_label == canonical_class.value:
        effect = MappingEffect.IDENTITY
    else:
        effect = MappingEffect.RENAMED
    return CanonicalAnnotation(
        source=annotation,
        resolution=AnnotationResolution.CANONICAL,
        mapping_effect=effect,
        canonical_class_id=canonical_class,
        pixel_box=pixel_box,
        issues=tuple(issues),
    )


def convert_annotation_sample(
    sample: SourceAnnotationSample,
    *,
    metadata: SourceAdapterMetadata,
    conversion: ManifestDocumentV1,
) -> CanonicalAnnotationSampleV1:
    """Convert one fully retained source record under one exact mapping manifest."""

    try:
        safe_sample = SourceAnnotationSample.model_validate(sample.model_dump(mode="python"))
        safe_metadata = SourceAdapterMetadata.model_validate(metadata.model_dump(mode="python"))
    except (TypeError, ValueError) as error:
        raise AnnotationConversionError("source annotation record is invalid") from error
    safe_conversion, body = _validated_conversion(conversion)
    if (
        body.source_namespace != safe_metadata.source_namespace
        or body.source_version != safe_metadata.source_version
    ):
        raise AnnotationConversionError("source adapter and conversion identities do not match")
    mappings = {item.source_label: item for item in body.class_mappings}
    canonical_counts = Counter(
        item.canonical_class_id
        for item in body.class_mappings
        if item.disposition is MappingDisposition.CANONICAL
    )
    merged_targets = frozenset(
        class_id
        for class_id, count in canonical_counts.items()
        if class_id is not None and count > 1
    )
    converted = tuple(
        _convert_annotation(
            annotation,
            width=safe_sample.width,
            height=safe_sample.height,
            mappings=mappings,
            merged_targets=merged_targets,
        )
        for annotation in safe_sample.annotations
    )
    complete_canonical_class_ids = (
        tuple(
            sorted(
                {
                    mapping.canonical_class_id
                    for mapping in body.class_mappings
                    if mapping.disposition is MappingDisposition.CANONICAL
                    and mapping.canonical_class_id is not None
                },
                key=lambda value: value.value,
            )
        )
        if safe_sample.annotation_coverage is AnnotationCoverage.COMPLETE
        else ()
    )
    try:
        return CanonicalAnnotationSampleV1(
            source_asset=safe_metadata.source_asset,
            conversion=safe_conversion.reference,
            source_namespace=safe_metadata.source_namespace,
            source_version=safe_metadata.source_version,
            source=safe_sample,
            complete_canonical_class_ids=complete_canonical_class_ids,
            annotations=converted,
        )
    except ValueError as error:
        raise AnnotationConversionError("converted annotation record is invalid") from error


def iter_converted_samples(
    adapter: AnnotationSourceAdapter,
    conversion: ManifestDocumentV1,
) -> Iterator[CanonicalAnnotationSampleV1]:
    """Stream canonical samples while requiring deterministic adapter ordering."""

    try:
        metadata = SourceAdapterMetadata.model_validate(adapter.metadata.model_dump(mode="python"))
    except (AttributeError, TypeError, ValueError) as error:
        raise AnnotationConversionError("source adapter metadata is invalid") from error
    previous_id: str | None = None
    try:
        samples = adapter.iter_samples()
        for supplied in samples:
            sample = SourceAnnotationSample.model_validate(supplied.model_dump(mode="python"))
            if previous_id is not None and sample.source_sample_id <= previous_id:
                raise AnnotationConversionError(
                    "source adapter samples must be unique and strictly ordered"
                )
            previous_id = sample.source_sample_id
            yield convert_annotation_sample(sample, metadata=metadata, conversion=conversion)
    except AnnotationConversionError:
        raise
    except (AttributeError, TypeError, ValueError) as error:
        raise AnnotationConversionError("source adapter emitted an invalid sample") from error


def reconstruct_source_sample(sample: CanonicalAnnotationSampleV1) -> SourceAnnotationSample:
    """Return the exact validated source record retained by canonical conversion."""

    try:
        validated = CanonicalAnnotationSampleV1.model_validate(sample.model_dump(mode="python"))
    except (TypeError, ValueError) as error:
        raise AnnotationConversionError("canonical annotation record is invalid") from error
    return validated.source


def export_yolo_sample(
    sample: CanonicalAnnotationSampleV1,
    spec: YoloExportSpec,
) -> YoloSampleView:
    """Derive one YOLO label view without allowing unresolved objects to become negatives."""

    try:
        canonical = CanonicalAnnotationSampleV1.model_validate(sample.model_dump(mode="python"))
        export_spec = YoloExportSpec.model_validate(spec.model_dump(mode="python"))
    except (TypeError, ValueError) as error:
        raise AnnotationConversionError("YOLO export input is invalid") from error

    blockers: set[YoloBlockReason] = set()
    if canonical.source.annotation_coverage is not AnnotationCoverage.COMPLETE:
        blockers.add(YoloBlockReason.INCOMPLETE_ANNOTATION_COVERAGE)
    elif not set(export_spec.class_order).issubset(canonical.complete_canonical_class_ids):
        blockers.add(YoloBlockReason.INCOMPLETE_CLASS_COVERAGE)
    class_indices = {class_id: index for index, class_id in enumerate(export_spec.class_order)}
    losses = {
        YoloLossKind.SOURCE_LINEAGE_OMITTED,
        YoloLossKind.SOURCE_COORDINATE_FORM_OMITTED,
        YoloLossKind.SOURCE_LABEL_IDENTITY_OMITTED,
    }
    rows: list[tuple[int, float, float, float, float, str]] = []
    for annotation in canonical.annotations:
        if annotation.resolution is AnnotationResolution.UNMAPPED:
            blockers.add(YoloBlockReason.UNMAPPED_LABEL)
        elif annotation.resolution is AnnotationResolution.DROPPED:
            blockers.add(YoloBlockReason.DROPPED_LABEL)
        elif annotation.resolution is AnnotationResolution.AMBIGUOUS:
            blockers.add(YoloBlockReason.AMBIGUOUS_LABEL)
        elif annotation.resolution is AnnotationResolution.UNKNOWN:
            blockers.add(YoloBlockReason.UNKNOWN_LABEL)
        if annotation.source.visibility in {
            SourceVisibility.NOT_OBSERVABLE,
            SourceVisibility.UNKNOWN,
        }:
            blockers.add(YoloBlockReason.NOT_OBSERVABLE)
        elif annotation.source.visibility is SourceVisibility.PARTIALLY_VISIBLE:
            losses.add(YoloLossKind.VISIBILITY_METADATA_OMITTED)
        if annotation.source.unsupported_fields:
            blockers.add(YoloBlockReason.UNSUPPORTED_SOURCE_FIELD)
        if {SourceAnnotationFlag.CROWD, SourceAnnotationFlag.DIFFICULT}.intersection(
            annotation.source.flags
        ):
            blockers.add(YoloBlockReason.UNSUPPORTED_TRAINER_SEMANTICS)
        elif annotation.source.flags:
            losses.add(YoloLossKind.SOURCE_FLAGS_OMITTED)
        if annotation.mapping_effect is MappingEffect.MERGED:
            losses.add(YoloLossKind.MERGED_CLASS_DETAIL_OMITTED)

        class_id = annotation.canonical_class_id
        if class_id is None:
            continue
        if class_id not in class_indices:
            blockers.add(YoloBlockReason.CLASS_NOT_SELECTED)
            continue
        if annotation.pixel_box is None:
            blockers.add(YoloBlockReason.NOT_OBSERVABLE)
            continue
        box = annotation.pixel_box
        center_x = ((box.x1 + box.x2) / 2.0) / canonical.source.width
        center_y = ((box.y1 + box.y2) / 2.0) / canonical.source.height
        box_width = (box.x2 - box.x1) / canonical.source.width
        box_height = (box.y2 - box.y1) / canonical.source.height
        rows.append(
            (
                class_indices[class_id],
                center_x,
                center_y,
                box_width,
                box_height,
                annotation.source.source_annotation_id,
            )
        )

    if blockers:
        return YoloSampleView(
            source_sample_id=canonical.source.source_sample_id,
            canonical_sample_sha256=canonical.content_digest,
            class_order=export_spec.class_order,
            disposition=YoloExportDisposition.BLOCKED,
            blocking_reasons=tuple(blockers),
            canonical_annotation_count=len(canonical.annotations),
            exported_annotation_count=0,
        )
    ordered_rows = sorted(rows)
    label_text = "".join(
        f"{class_index} {_canonical_number(x)} {_canonical_number(y)} "
        f"{_canonical_number(width)} {_canonical_number(height)}\n"
        for class_index, x, y, width, height, _annotation_id in ordered_rows
    )
    return YoloSampleView(
        source_sample_id=canonical.source.source_sample_id,
        canonical_sample_sha256=canonical.content_digest,
        class_order=export_spec.class_order,
        disposition=YoloExportDisposition.EXPORTED,
        label_text=label_text,
        loss_accounting=tuple(losses) if canonical.annotations else (),
        canonical_annotation_count=len(canonical.annotations),
        exported_annotation_count=len(rows),
    )


__all__ = [
    "CANONICAL_ANNOTATION_SCHEMA_VERSION",
    "MAX_CANONICAL_SAMPLE_BYTES",
    "AnnotationConversionError",
    "AnnotationCoverage",
    "AnnotationResolution",
    "AnnotationSourceAdapter",
    "CanonicalAnnotation",
    "CanonicalAnnotationSampleV1",
    "ConversionIssue",
    "ConversionIssueKind",
    "MappingEffect",
    "SourceAdapterMetadata",
    "SourceAnnotation",
    "SourceAnnotationFlag",
    "SourceAnnotationSample",
    "SourceBox",
    "SourceCoordinateFormat",
    "SourceLabelQuality",
    "SourceVisibility",
    "UnsupportedCanonicalAnnotationVersion",
    "YoloBlockReason",
    "YoloExportDisposition",
    "YoloExportSpec",
    "YoloLossKind",
    "YoloSampleView",
    "convert_annotation_sample",
    "export_yolo_sample",
    "iter_converted_samples",
    "reconstruct_source_sample",
]
