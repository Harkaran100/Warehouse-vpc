from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

import pytest
from pydantic import ValidationError

from warehouse_vpc.modeling import (
    AnnotationConversionError,
    AnnotationCoverage,
    AnnotationResolution,
    CanonicalClass,
    ConversionIssueKind,
    ManifestDocumentV1,
    ManifestKind,
    ManifestReference,
    MappingDisposition,
    MappingEffect,
    OntologyConversionManifestBody,
    PixelBox,
    SourceAdapterMetadata,
    SourceAnnotation,
    SourceAnnotationFlag,
    SourceAnnotationSample,
    SourceBox,
    SourceClassMapping,
    SourceCoordinateFormat,
    SourceLabelQuality,
    SourceVisibility,
    UnsupportedCanonicalAnnotationVersion,
    YoloBlockReason,
    YoloExportDisposition,
    YoloExportSpec,
    YoloLossKind,
    YoloSampleView,
    convert_annotation_sample,
    export_yolo_sample,
    iter_converted_samples,
    reconstruct_source_sample,
)


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _metadata(
    *, namespace: str = "synthetic-source", version: str = "fixture-1"
) -> SourceAdapterMetadata:
    return SourceAdapterMetadata(
        source_asset=ManifestReference(
            manifest_kind=ManifestKind.SOURCE_ASSET,
            manifest_digest=_digest("synthetic-source-manifest"),
        ),
        source_namespace=namespace,
        source_version=version,
    )


def _conversion(
    mappings: tuple[SourceClassMapping, ...] | None = None,
    *,
    namespace: str = "synthetic-source",
    version: str = "fixture-1",
) -> ManifestDocumentV1:
    selected = mappings or (
        SourceClassMapping(
            source_label="worker",
            disposition=MappingDisposition.CANONICAL,
            canonical_class_id=CanonicalClass.PERSON,
        ),
        SourceClassMapping(
            source_label="lift-truck",
            disposition=MappingDisposition.CANONICAL,
            canonical_class_id=CanonicalClass.FORKLIFT,
        ),
    )
    return ManifestDocumentV1.create(
        OntologyConversionManifestBody(
            conversion_id="synthetic-conversion",
            conversion_version=1,
            source_namespace=namespace,
            source_version=version,
            ontology_contract_sha256=_digest("warehouse-ontology-v1"),
            converter_source_sha256=_digest("annotation-converter-v1"),
            class_mappings=selected,
        )
    )


def _box(
    values: tuple[float, float, float, float] = (10.0, 20.0, 30.0, 60.0),
    *,
    coordinate_format: SourceCoordinateFormat = SourceCoordinateFormat.PIXEL_XYXY,
) -> SourceBox:
    return SourceBox(coordinate_format=coordinate_format, values=values)


def _annotation(
    annotation_id: str,
    label: str | None = "worker",
    *,
    label_quality: SourceLabelQuality = SourceLabelQuality.RESOLVED,
    box: SourceBox | None = None,
    visibility: SourceVisibility = SourceVisibility.VISIBLE,
    flags: tuple[SourceAnnotationFlag, ...] = (),
    unsupported_fields: tuple[str, ...] = (),
) -> SourceAnnotation:
    selected_box = box
    if selected_box is None and visibility in {
        SourceVisibility.VISIBLE,
        SourceVisibility.PARTIALLY_VISIBLE,
    }:
        selected_box = _box()
    return SourceAnnotation(
        source_annotation_id=annotation_id,
        source_label=label,
        label_quality=label_quality,
        box=selected_box,
        visibility=visibility,
        flags=flags,
        unsupported_fields=unsupported_fields,
    )


def _sample(
    annotations: tuple[SourceAnnotation, ...],
    *,
    sample_id: str = "sample-001",
    coverage: AnnotationCoverage = AnnotationCoverage.COMPLETE,
) -> SourceAnnotationSample:
    return SourceAnnotationSample(
        source_sample_id=sample_id,
        source_media_sha256=_digest(sample_id),
        width=100,
        height=200,
        annotation_coverage=coverage,
        annotations=annotations,
    )


@pytest.mark.parametrize(
    ("coordinate_format", "values", "expected"),
    [
        (SourceCoordinateFormat.PIXEL_XYXY, (10.0, 20.0, 30.0, 60.0), (10, 20, 30, 60)),
        (SourceCoordinateFormat.PIXEL_XYWH, (10.0, 20.0, 20.0, 40.0), (10, 20, 30, 60)),
        (SourceCoordinateFormat.NORMALIZED_XYXY, (0.1, 0.1, 0.3, 0.3), (10, 20, 30, 60)),
        (
            SourceCoordinateFormat.YOLO_NORMALIZED_CXCYWH,
            (0.2, 0.2, 0.2, 0.2),
            (10, 20, 30, 60),
        ),
    ],
)
def test_source_coordinate_formats_normalize_to_the_same_pixel_box(
    coordinate_format: SourceCoordinateFormat,
    values: tuple[float, float, float, float],
    expected: tuple[int, int, int, int],
) -> None:
    pixel = _box(values, coordinate_format=coordinate_format).to_pixel_box(width=100, height=200)

    assert (pixel.x1, pixel.y1, pixel.x2, pixel.y2) == expected


def test_invalid_or_out_of_frame_source_geometry_fails_closed() -> None:
    with pytest.raises(ValidationError, match="within zero and one"):
        _box((0.0, 0.0, 1.1, 1.0), coordinate_format=SourceCoordinateFormat.NORMALIZED_XYXY)
    with pytest.raises(ValidationError, match="positive width"):
        _box((10.0, 20.0, 10.0, 30.0))
    with pytest.raises(ValidationError, match="negative zero"):
        _box((-0.0, 0.0, 0.5, 0.5), coordinate_format=SourceCoordinateFormat.NORMALIZED_XYXY)
    with pytest.raises(AnnotationConversionError, match="image dimensions"):
        _box(
            (90.0, 10.0, 20.0, 20.0), coordinate_format=SourceCoordinateFormat.PIXEL_XYWH
        ).to_pixel_box(width=100, height=200)


def test_normalized_yolo_box_tolerates_only_bounded_frame_edge_reconstruction_drift() -> None:
    pixel = _box(
        (
            0.7469186151894145,
            0.5596524115142658,
            0.5061627696211709,
            0.8806951769714685,
        ),
        coordinate_format=SourceCoordinateFormat.YOLO_NORMALIZED_CXCYWH,
    ).to_pixel_box(width=22_068, height=31_474)

    assert pixel.x2 == 22_068
    assert pixel.y2 == 31_474

    quantized = _box(
        (0.597352, 0.719805, 0.805297, 0.551953),
        coordinate_format=SourceCoordinateFormat.YOLO_NORMALIZED_CXCYWH,
    ).to_pixel_box(width=640, height=480)
    assert quantized.x2 == 640

    with pytest.raises(AnnotationConversionError, match="image dimensions"):
        _box(
            (0.75, 0.5, 0.5000012, 0.5),
            coordinate_format=SourceCoordinateFormat.YOLO_NORMALIZED_CXCYWH,
        ).to_pixel_box(width=100, height=200)


def test_conversion_is_deterministic_reversible_and_preserves_exact_lineage() -> None:
    first_source = _sample(
        (
            _annotation("annotation-b", "lift-truck"),
            _annotation("annotation-a", "worker"),
        )
    )
    second_source = _sample(tuple(reversed(first_source.annotations)))

    first = convert_annotation_sample(first_source, metadata=_metadata(), conversion=_conversion())
    second = convert_annotation_sample(
        second_source, metadata=_metadata(), conversion=_conversion()
    )

    assert first == second
    assert first.canonical_bytes() == second.canonical_bytes()
    assert first.content_digest == second.content_digest
    assert reconstruct_source_sample(first) == first_source
    assert first.source_asset == _metadata().source_asset
    assert first.conversion == _conversion().reference
    assert [item.mapping_effect for item in first.annotations] == [
        MappingEffect.RENAMED,
        MappingEffect.RENAMED,
    ]


def test_canonical_record_has_strict_versioned_json_round_trip() -> None:
    canonical = convert_annotation_sample(
        _sample((_annotation("annotation-a"),)),
        metadata=_metadata(),
        conversion=_conversion(),
    )

    assert canonical.from_json(canonical.canonical_bytes()) == canonical
    assert canonical.content_digest == (
        "4ecc47c5e8e9a4df1d26bb5ce5b7e7fd166de19d774a953f97b40260cdf7bb95"
    )
    payload = canonical.model_dump(mode="json")
    payload["schema_version"] = 2
    with pytest.raises(UnsupportedCanonicalAnnotationVersion):
        canonical.from_json(json.dumps(payload))
    payload.pop("schema_version")
    with pytest.raises(UnsupportedCanonicalAnnotationVersion):
        canonical.from_json(json.dumps(payload))
    with pytest.raises(ValueError, match="duplicate JSON property"):
        canonical.from_json('{"schema_version":1,"schema_version":1}')


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("schema_version", True),
        ("schema_version", 1.0),
        ("ontology_version", True),
        ("ontology_version", 1.0),
    ],
)
def test_canonical_record_rejects_coercible_version_values(field: str, value: object) -> None:
    canonical = convert_annotation_sample(
        _sample((_annotation("annotation-a"),)),
        metadata=_metadata(),
        conversion=_conversion(),
    )
    payload = canonical.model_dump(mode="json")
    payload[field] = value

    with pytest.raises(UnsupportedCanonicalAnnotationVersion):
        canonical.from_json(json.dumps(payload))


def test_canonical_record_rejects_geometry_that_does_not_match_source_lineage() -> None:
    canonical = convert_annotation_sample(
        _sample((_annotation("annotation-a"),)),
        metadata=_metadata(),
        conversion=_conversion(),
    )
    altered_annotation = canonical.annotations[0].model_copy(
        update={"pixel_box": PixelBox(x1=11.0, y1=20.0, x2=30.0, y2=60.0)}
    )
    altered = canonical.model_copy(update={"annotations": (altered_annotation,)})

    with pytest.raises(ValidationError, match="must equal the declared source conversion"):
        type(canonical).model_validate(altered.model_dump(mode="python"))
    with pytest.raises(ValidationError, match="must equal the declared source conversion"):
        altered.canonical_bytes()


def test_canonical_record_recursively_revalidates_nested_model_instances() -> None:
    canonical = convert_annotation_sample(
        _sample((_annotation("annotation-a"),)),
        metadata=_metadata(),
        conversion=_conversion(),
    )
    invalid_reference = canonical.source_asset.model_copy(
        update={"manifest_digest": "not-a-digest"}
    )
    payload = canonical.model_dump(mode="python")
    payload["source_asset"] = invalid_reference

    with pytest.raises(ValidationError, match="manifest_digest"):
        type(canonical)(**payload)
    altered = canonical.model_copy(update={"source_asset": invalid_reference})
    with pytest.raises(ValidationError, match="manifest_digest"):
        altered.canonical_bytes()


def test_canonical_record_rejects_tampered_identity_and_rename_effects() -> None:
    renamed = convert_annotation_sample(
        _sample((_annotation("annotation-a", "worker"),)),
        metadata=_metadata(),
        conversion=_conversion(),
    )
    false_identity = renamed.annotations[0].model_copy(
        update={"mapping_effect": MappingEffect.IDENTITY}
    )
    with pytest.raises(ValidationError, match="identity mapping requires equal"):
        type(renamed).model_validate(
            renamed.model_copy(update={"annotations": (false_identity,)}).model_dump(mode="python")
        )

    identity_conversion = _conversion(
        (
            SourceClassMapping(
                source_label="pallet",
                disposition=MappingDisposition.CANONICAL,
                canonical_class_id=CanonicalClass.PALLET,
            ),
        )
    )
    identity = convert_annotation_sample(
        _sample((_annotation("annotation-a", "pallet"),)),
        metadata=_metadata(),
        conversion=identity_conversion,
    )
    false_rename = identity.annotations[0].model_copy(
        update={"mapping_effect": MappingEffect.RENAMED}
    )
    with pytest.raises(ValidationError, match="renamed mapping requires different"):
        type(identity).model_validate(
            identity.model_copy(update={"annotations": (false_rename,)}).model_dump(mode="python")
        )


def test_identity_rename_and_merge_are_explicitly_distinct() -> None:
    conversion = _conversion(
        (
            SourceClassMapping(
                source_label="pallet",
                disposition=MappingDisposition.CANONICAL,
                canonical_class_id=CanonicalClass.PALLET,
            ),
            SourceClassMapping(
                source_label="employee",
                disposition=MappingDisposition.CANONICAL,
                canonical_class_id=CanonicalClass.PERSON,
            ),
            SourceClassMapping(
                source_label="worker",
                disposition=MappingDisposition.CANONICAL,
                canonical_class_id=CanonicalClass.PERSON,
            ),
        )
    )
    source = _sample(
        (
            _annotation("annotation-c", "worker"),
            _annotation("annotation-a", "pallet"),
            _annotation("annotation-b", "employee"),
        )
    )

    converted = convert_annotation_sample(source, metadata=_metadata(), conversion=conversion)

    assert [item.mapping_effect for item in converted.annotations] == [
        MappingEffect.IDENTITY,
        MappingEffect.MERGED,
        MappingEffect.MERGED,
    ]
    merged = converted.annotations[1:]
    assert all(
        any(issue.kind is ConversionIssueKind.SOURCE_CLASS_MERGED for issue in item.issues)
        for item in merged
    )


def test_unmapped_dropped_ambiguous_and_unknown_labels_never_become_negatives() -> None:
    conversion = _conversion(
        (
            SourceClassMapping(
                source_label="known-but-unused",
                disposition=MappingDisposition.DROPPED,
                reason_code="outside-approved-ontology",
            ),
            SourceClassMapping(
                source_label="needs-review",
                disposition=MappingDisposition.UNMAPPED,
                reason_code="mapping-unresolved",
            ),
        )
    )
    source = _sample(
        (
            _annotation("annotation-a", "not-declared"),
            _annotation("annotation-b", "known-but-unused"),
            _annotation(
                "annotation-c", "possible-vehicle", label_quality=SourceLabelQuality.AMBIGUOUS
            ),
            _annotation(
                "annotation-d",
                None,
                label_quality=SourceLabelQuality.UNKNOWN,
                visibility=SourceVisibility.UNKNOWN,
            ),
        )
    )

    converted = convert_annotation_sample(source, metadata=_metadata(), conversion=conversion)
    view = export_yolo_sample(converted, YoloExportSpec(class_order=(CanonicalClass.PERSON,)))

    assert [item.resolution for item in converted.annotations] == [
        AnnotationResolution.UNMAPPED,
        AnnotationResolution.DROPPED,
        AnnotationResolution.AMBIGUOUS,
        AnnotationResolution.UNKNOWN,
    ]
    assert view.disposition is YoloExportDisposition.BLOCKED
    assert view.label_text is None
    assert set(view.blocking_reasons) == {
        YoloBlockReason.INCOMPLETE_CLASS_COVERAGE,
        YoloBlockReason.UNMAPPED_LABEL,
        YoloBlockReason.DROPPED_LABEL,
        YoloBlockReason.AMBIGUOUS_LABEL,
        YoloBlockReason.UNKNOWN_LABEL,
        YoloBlockReason.NOT_OBSERVABLE,
    }


def test_hidden_canonical_annotation_blocks_yolo_export() -> None:
    source = _sample(
        (
            _annotation(
                "annotation-a",
                visibility=SourceVisibility.NOT_OBSERVABLE,
            ),
        )
    )
    converted = convert_annotation_sample(source, metadata=_metadata(), conversion=_conversion())

    assert converted.annotations[0].resolution is AnnotationResolution.CANONICAL
    assert converted.annotations[0].pixel_box is None
    view = export_yolo_sample(converted, YoloExportSpec(class_order=(CanonicalClass.PERSON,)))
    assert view.disposition is YoloExportDisposition.BLOCKED
    assert view.blocking_reasons == (YoloBlockReason.NOT_OBSERVABLE,)


def test_yolo_view_is_deterministic_and_uses_explicit_class_order() -> None:
    source = _sample(
        (
            _annotation("annotation-b", "worker"),
            _annotation(
                "annotation-a",
                "lift-truck",
                box=_box(
                    (0.5, 0.5, 1.0, 1.0),
                    coordinate_format=SourceCoordinateFormat.NORMALIZED_XYXY,
                ),
            ),
        )
    )
    canonical = convert_annotation_sample(source, metadata=_metadata(), conversion=_conversion())
    spec = YoloExportSpec(class_order=(CanonicalClass.FORKLIFT, CanonicalClass.PERSON))

    first = export_yolo_sample(canonical, spec)
    second = export_yolo_sample(canonical, spec)

    assert first == second
    assert first.disposition is YoloExportDisposition.EXPORTED
    assert first.label_text == "0 0.75 0.75 0.5 0.5\n1 0.2 0.2 0.2 0.2\n"
    assert first.exported_annotation_count == 2
    assert set(first.loss_accounting) == {
        YoloLossKind.SOURCE_LINEAGE_OMITTED,
        YoloLossKind.SOURCE_COORDINATE_FORM_OMITTED,
        YoloLossKind.SOURCE_LABEL_IDENTITY_OMITTED,
    }


def test_yolo_view_accepts_valid_boundary_box_after_float_serialization() -> None:
    source = SourceAnnotationSample(
        source_sample_id="boundary-sample",
        source_media_sha256=_digest("boundary-sample"),
        width=30_183,
        height=5_623,
        annotation_coverage=AnnotationCoverage.COMPLETE,
        annotations=(
            _annotation(
                "annotation-a",
                box=_box((336.0, 5607.0, 22782.0, 5623.0)),
            ),
        ),
    )
    canonical = convert_annotation_sample(
        source,
        metadata=_metadata(),
        conversion=_conversion(),
    )

    view = export_yolo_sample(canonical, YoloExportSpec(class_order=(CanonicalClass.PERSON,)))

    assert view.disposition is YoloExportDisposition.EXPORTED
    assert view.label_text == (
        "0 0.38296392008746644 0.9985772719189046 0.7436636517244807 0.002845456162191001\n"
    )


@pytest.mark.parametrize(
    "label_text",
    [
        "",
        "0 0.5 0.5 0.2 0.2",
        "0 0.5 0.5 0.2 0.2\r\n",
        "0  0.5 0.5 0.2 0.2\n",
        "0 0.50 0.5 0.2 0.2\n",
        "1 0.5 0.5 0.2 0.2\n",
        "0 NaN 0.5 0.2 0.2\n",
        "0 0.5 0.5 -0.2 0.2\n",
        "0 0.05 0.5 0.2 0.2\n",
        "0 0.5 0.5 0.2 0.2\n0 0.6 0.6 0.2 0.2\n",
    ],
)
def test_yolo_view_rejects_empty_malformed_or_miscounted_positive_labels(
    label_text: str,
) -> None:
    with pytest.raises(ValidationError):
        YoloSampleView(
            source_sample_id="sample-001",
            canonical_sample_sha256=_digest("canonical-sample"),
            class_order=(CanonicalClass.PERSON,),
            disposition=YoloExportDisposition.EXPORTED,
            label_text=label_text,
            loss_accounting=(
                YoloLossKind.SOURCE_LINEAGE_OMITTED,
                YoloLossKind.SOURCE_COORDINATE_FORM_OMITTED,
                YoloLossKind.SOURCE_LABEL_IDENTITY_OMITTED,
            ),
            canonical_annotation_count=1,
            exported_annotation_count=1,
        )


def test_yolo_view_accepts_only_bounded_six_decimal_frame_edge_drift() -> None:
    accepted = YoloSampleView(
        source_sample_id="sample-001",
        canonical_sample_sha256=_digest("canonical-sample"),
        class_order=(CanonicalClass.PERSON,),
        disposition=YoloExportDisposition.EXPORTED,
        label_text="0 0.597352 0.719805 0.805297 0.551953\n",
        loss_accounting=(
            YoloLossKind.SOURCE_LINEAGE_OMITTED,
            YoloLossKind.SOURCE_COORDINATE_FORM_OMITTED,
            YoloLossKind.SOURCE_LABEL_IDENTITY_OMITTED,
        ),
        canonical_annotation_count=1,
        exported_annotation_count=1,
    )
    assert accepted.label_text == "0 0.597352 0.719805 0.805297 0.551953\n"

    with pytest.raises(ValidationError, match="normalized frame bounds"):
        YoloSampleView(
            source_sample_id="sample-001",
            canonical_sample_sha256=_digest("canonical-sample"),
            class_order=(CanonicalClass.PERSON,),
            disposition=YoloExportDisposition.EXPORTED,
            label_text="0 0.75 0.5 0.5000012 0.5\n",
            loss_accounting=(
                YoloLossKind.SOURCE_LINEAGE_OMITTED,
                YoloLossKind.SOURCE_COORDINATE_FORM_OMITTED,
                YoloLossKind.SOURCE_LABEL_IDENTITY_OMITTED,
            ),
            canonical_annotation_count=1,
            exported_annotation_count=1,
        )


def test_yolo_view_rejects_noncanonical_order_and_missing_loss_accounting() -> None:
    with pytest.raises(ValidationError, match="deterministic canonical ordering"):
        YoloSampleView(
            source_sample_id="sample-001",
            canonical_sample_sha256=_digest("canonical-sample"),
            class_order=(CanonicalClass.PERSON, CanonicalClass.FORKLIFT),
            disposition=YoloExportDisposition.EXPORTED,
            label_text="1 0.5 0.5 0.2 0.2\n0 0.5 0.5 0.2 0.2\n",
            loss_accounting=(
                YoloLossKind.SOURCE_LINEAGE_OMITTED,
                YoloLossKind.SOURCE_COORDINATE_FORM_OMITTED,
                YoloLossKind.SOURCE_LABEL_IDENTITY_OMITTED,
            ),
            canonical_annotation_count=2,
            exported_annotation_count=2,
        )
    with pytest.raises(ValidationError, match="omitted canonical metadata"):
        YoloSampleView(
            source_sample_id="sample-001",
            canonical_sample_sha256=_digest("canonical-sample"),
            class_order=(CanonicalClass.PERSON, CanonicalClass.FORKLIFT),
            disposition=YoloExportDisposition.EXPORTED,
            label_text="0 0.5 0.5 0.2 0.2\n1 0.5 0.5 0.2 0.2\n",
            canonical_annotation_count=2,
            exported_annotation_count=2,
        )


def test_partial_visibility_records_yolo_loss_but_remains_a_positive_box() -> None:
    source = _sample(
        (
            _annotation(
                "annotation-a",
                visibility=SourceVisibility.PARTIALLY_VISIBLE,
                flags=(SourceAnnotationFlag.OCCLUDED, SourceAnnotationFlag.TRUNCATED),
            ),
        )
    )
    canonical = convert_annotation_sample(source, metadata=_metadata(), conversion=_conversion())

    view = export_yolo_sample(canonical, YoloExportSpec(class_order=(CanonicalClass.PERSON,)))

    assert view.disposition is YoloExportDisposition.EXPORTED
    assert YoloLossKind.VISIBILITY_METADATA_OMITTED in view.loss_accounting
    assert YoloLossKind.SOURCE_FLAGS_OMITTED in view.loss_accounting


@pytest.mark.parametrize("flag", [SourceAnnotationFlag.CROWD, SourceAnnotationFlag.DIFFICULT])
def test_yolo_export_blocks_source_semantics_it_cannot_represent(
    flag: SourceAnnotationFlag,
) -> None:
    source = _sample((_annotation("annotation-a", flags=(flag,)),))
    canonical = convert_annotation_sample(source, metadata=_metadata(), conversion=_conversion())

    view = export_yolo_sample(canonical, YoloExportSpec(class_order=(CanonicalClass.PERSON,)))

    assert view.disposition is YoloExportDisposition.BLOCKED
    assert view.blocking_reasons == (YoloBlockReason.UNSUPPORTED_TRAINER_SEMANTICS,)


def test_unsupported_source_fields_are_loss_accounted_and_block_export() -> None:
    source = _sample(
        (
            _annotation(
                "annotation-a",
                unsupported_fields=("segmentation-mask", "track-identity"),
            ),
        )
    )
    canonical = convert_annotation_sample(source, metadata=_metadata(), conversion=_conversion())

    issues = canonical.annotations[0].issues
    assert [item.source_field for item in issues] == ["segmentation-mask", "track-identity"]
    assert all(item.kind is ConversionIssueKind.SOURCE_FIELD_UNSUPPORTED for item in issues)
    view = export_yolo_sample(canonical, YoloExportSpec(class_order=(CanonicalClass.PERSON,)))
    assert view.disposition is YoloExportDisposition.BLOCKED
    assert view.blocking_reasons == (YoloBlockReason.UNSUPPORTED_SOURCE_FIELD,)


def test_complete_empty_sample_exports_an_empty_label_but_incomplete_empty_does_not() -> None:
    complete = convert_annotation_sample(
        _sample(()), metadata=_metadata(), conversion=_conversion()
    )
    incomplete = convert_annotation_sample(
        _sample((), coverage=AnnotationCoverage.UNKNOWN),
        metadata=_metadata(),
        conversion=_conversion(),
    )
    spec = YoloExportSpec(class_order=(CanonicalClass.PERSON,))

    complete_view = export_yolo_sample(complete, spec)
    incomplete_view = export_yolo_sample(incomplete, spec)

    assert complete_view.disposition is YoloExportDisposition.EXPORTED
    assert complete_view.label_text == ""
    assert complete_view.loss_accounting == ()
    assert incomplete_view.disposition is YoloExportDisposition.BLOCKED
    assert incomplete_view.label_text is None
    assert incomplete_view.blocking_reasons == (YoloBlockReason.INCOMPLETE_ANNOTATION_COVERAGE,)


def test_complete_empty_sample_requires_coverage_for_every_exported_class() -> None:
    ppe_conversion = _conversion(
        (
            SourceClassMapping(
                source_label="helmet",
                disposition=MappingDisposition.CANONICAL,
                canonical_class_id=CanonicalClass.HARD_HAT,
            ),
        )
    )
    canonical = convert_annotation_sample(
        _sample(()),
        metadata=_metadata(),
        conversion=ppe_conversion,
    )

    assert canonical.complete_canonical_class_ids == (CanonicalClass.HARD_HAT,)
    hard_hat_view = export_yolo_sample(
        canonical,
        YoloExportSpec(class_order=(CanonicalClass.HARD_HAT,)),
    )
    mixed_view = export_yolo_sample(
        canonical,
        YoloExportSpec(class_order=(CanonicalClass.HARD_HAT, CanonicalClass.FORKLIFT)),
    )

    assert hard_hat_view.disposition is YoloExportDisposition.EXPORTED
    assert hard_hat_view.label_text == ""
    assert mixed_view.disposition is YoloExportDisposition.BLOCKED
    assert mixed_view.label_text is None
    assert mixed_view.blocking_reasons == (YoloBlockReason.INCOMPLETE_CLASS_COVERAGE,)


def test_complete_sample_cannot_omit_a_resolved_class_from_coverage() -> None:
    canonical = convert_annotation_sample(
        _sample((_annotation("annotation-a"),)),
        metadata=_metadata(),
        conversion=_conversion(),
    )
    altered = canonical.model_copy(update={"complete_canonical_class_ids": ()})

    with pytest.raises(ValidationError, match="requires canonical coverage"):
        altered.canonical_bytes()


def test_unselected_canonical_class_blocks_the_entire_sample() -> None:
    canonical = convert_annotation_sample(
        _sample((_annotation("annotation-a", "lift-truck"),)),
        metadata=_metadata(),
        conversion=_conversion(),
    )

    view = export_yolo_sample(canonical, YoloExportSpec(class_order=(CanonicalClass.PERSON,)))

    assert view.disposition is YoloExportDisposition.BLOCKED
    assert view.label_text is None
    assert view.blocking_reasons == (YoloBlockReason.CLASS_NOT_SELECTED,)


def test_source_contract_rejects_ambiguous_identity_and_duplicate_annotations() -> None:
    with pytest.raises(ValidationError, match="require label text"):
        _annotation("annotation-a", None, label_quality=SourceLabelQuality.AMBIGUOUS)
    with pytest.raises(ValidationError, match="cannot claim label text"):
        _annotation("annotation-a", "worker", label_quality=SourceLabelQuality.UNKNOWN)
    duplicate = _annotation("annotation-a")
    with pytest.raises(ValidationError, match="identities must be unique"):
        _sample((duplicate, duplicate))


def test_conversion_rejects_identity_mismatch_abstract_mapping_and_manifest_mutation() -> None:
    source = _sample((_annotation("annotation-a"),))
    with pytest.raises(AnnotationConversionError, match="identities do not match"):
        convert_annotation_sample(
            source,
            metadata=_metadata(namespace="wrong-source"),
            conversion=_conversion(),
        )

    abstract = _conversion(
        (
            SourceClassMapping(
                source_label="ppe",
                disposition=MappingDisposition.CANONICAL,
                canonical_class_id=CanonicalClass.PPE_ITEM,
            ),
        )
    )
    with pytest.raises(AnnotationConversionError, match="abstract class"):
        convert_annotation_sample(source, metadata=_metadata(), conversion=abstract)

    mutated = _conversion().model_copy(update={"manifest_digest": "0" * 64})
    with pytest.raises(AnnotationConversionError, match="manifest is invalid"):
        convert_annotation_sample(source, metadata=_metadata(), conversion=mutated)


def test_conversion_rejects_a_record_larger_than_its_canonical_limit() -> None:
    unsupported_fields = tuple(f"field-{index:02d}-{'x' * 80}" for index in range(32))
    annotations = tuple(
        _annotation(
            f"annotation-{index:04d}",
            unsupported_fields=unsupported_fields,
        )
        for index in range(1024)
    )

    with pytest.raises(AnnotationConversionError, match="converted annotation record is invalid"):
        convert_annotation_sample(
            _sample(annotations),
            metadata=_metadata(),
            conversion=_conversion(),
        )


@dataclass(frozen=True)
class _SyntheticAdapter:
    metadata: SourceAdapterMetadata
    samples: tuple[SourceAnnotationSample, ...]

    def iter_samples(self) -> tuple[SourceAnnotationSample, ...]:
        return self.samples


def test_streaming_adapter_requires_unique_strictly_ordered_samples() -> None:
    first = _sample((), sample_id="sample-001")
    second = _sample((), sample_id="sample-002")
    adapter = _SyntheticAdapter(_metadata(), (first, second))

    converted = tuple(iter_converted_samples(adapter, _conversion()))

    assert [item.source.source_sample_id for item in converted] == [
        "sample-001",
        "sample-002",
    ]

    reversed_adapter = _SyntheticAdapter(_metadata(), (second, first))
    with pytest.raises(AnnotationConversionError, match="strictly ordered"):
        tuple(iter_converted_samples(reversed_adapter, _conversion()))


def test_annotation_boundary_has_no_framework_network_or_source_specific_adapter() -> None:
    source = Path(__file__).parents[2] / "src/warehouse_vpc/modeling/annotations.py"
    content = source.read_text()
    forbidden = (
        "ultralytics",
        "torch",
        "requests",
        "httpx",
        "urllib",
        "socket",
        "addverb",
        "loco",
        "sh17",
    )

    assert all(
        f"import {name}" not in content and f"from {name}" not in content for name in forbidden
    )
