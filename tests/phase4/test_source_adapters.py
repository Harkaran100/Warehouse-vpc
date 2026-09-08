from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from warehouse_vpc.modeling import source_adapters
from warehouse_vpc.modeling.annotations import (
    AnnotationCoverage,
    SourceAdapterMetadata,
    SourceAnnotationFlag,
    SourceCoordinateFormat,
    SourceVisibility,
)
from warehouse_vpc.modeling.manifests import ManifestKind, ManifestReference
from warehouse_vpc.modeling.source_adapters import (
    CocoSourceAdapter,
    SourceAdapterError,
    VocDirectorySourceAdapter,
    YoloDirectorySourceAdapter,
)


def _metadata() -> SourceAdapterMetadata:
    return SourceAdapterMetadata(
        source_asset=ManifestReference(
            manifest_kind=ManifestKind.SOURCE_ASSET,
            manifest_digest=hashlib.sha256(b"fixture-source").hexdigest(),
        ),
        source_namespace="fixture-source",
        source_version="fixture-1",
    )


def _jpeg(width: int, height: int) -> bytes:
    return (
        b"\xff\xd8"
        b"\xff\xc0\x00\x11\x08"
        + height.to_bytes(2, "big")
        + width.to_bytes(2, "big")
        + b"\x03\x01\x11\x00\x02\x11\x00\x03\x11\x00"
        + b"\xff\xd9"
    )


def _yolo_layout(root: Path, *, label: str = "0 0.5 0.5 0.5 0.5") -> Path:
    image_directory = root / "train/images"
    label_directory = root / "train/labels"
    image_directory.mkdir(parents=True)
    label_directory.mkdir(parents=True)
    (image_directory / "frame.jpg").write_bytes(_jpeg(640, 480))
    (label_directory / "frame.txt").write_text(label)
    return root


def test_yolo_adapter_preserves_exact_media_and_normalized_labels(tmp_path: Path) -> None:
    root = _yolo_layout(tmp_path)
    adapter = YoloDirectorySourceAdapter(
        metadata=_metadata(),
        dataset_root=root,
        class_names=("person",),
        partitions=("train",),
    )

    samples = tuple(adapter.iter_samples())

    assert len(samples) == 1
    assert samples[0].width == 640
    assert samples[0].height == 480
    assert samples[0].source_media_sha256 == hashlib.sha256(_jpeg(640, 480)).hexdigest()
    assert samples[0].annotation_coverage is AnnotationCoverage.UNKNOWN
    assert samples[0].annotations[0].source_label == "person"
    assert (
        samples[0].annotations[0].box is not None
        and samples[0].annotations[0].box.coordinate_format
        is SourceCoordinateFormat.YOLO_NORMALIZED_CXCYWH
    )


def test_yolo_adapter_fails_on_orphan_labels_and_invalid_rows(tmp_path: Path) -> None:
    root = _yolo_layout(tmp_path)
    (root / "train/labels/orphan.txt").write_text("")
    adapter = YoloDirectorySourceAdapter(
        metadata=_metadata(),
        dataset_root=root,
        class_names=("person",),
        partitions=("train",),
    )
    with pytest.raises(SourceAdapterError, match="identities do not match"):
        tuple(adapter.iter_samples())

    (root / "train/labels/orphan.txt").unlink()
    (root / "train/labels/frame.txt").write_text("1 0.5 0.5 0.5 0.5\n")
    with pytest.raises(SourceAdapterError, match="outside the declared schema"):
        tuple(adapter.iter_samples())


def test_yolo_adapter_rejects_out_of_frame_boxes_and_unbounded_counts(tmp_path: Path) -> None:
    root = _yolo_layout(tmp_path, label="0 0.95 0.5 0.2 0.5")
    adapter = YoloDirectorySourceAdapter(
        metadata=_metadata(),
        dataset_root=root,
        class_names=("person",),
        partitions=("train",),
    )
    with pytest.raises(SourceAdapterError, match="box is invalid"):
        tuple(adapter.iter_samples())

    (root / "train/labels/frame.txt").write_text(
        "\n".join("0 0.5 0.5 0.5 0.5" for _ in range(1025))
    )
    with pytest.raises(SourceAdapterError, match="annotation limit"):
        tuple(adapter.iter_samples())


def test_source_media_hashing_has_an_independent_byte_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _yolo_layout(tmp_path)
    monkeypatch.setattr(source_adapters, "MAX_SOURCE_MEDIA_BYTES", 8)
    adapter = YoloDirectorySourceAdapter(
        metadata=_metadata(),
        dataset_root=root,
        class_names=("person",),
        partitions=("train",),
    )

    with pytest.raises(SourceAdapterError, match="bounded file"):
        tuple(adapter.iter_samples())


def _voc_layout(root: Path, *, extra_xml: str = "", declared_filename: str = "frame.jpg") -> Path:
    (root / "images").mkdir(parents=True)
    (root / "voc_labels").mkdir()
    (root / "images/frame.jpg").write_bytes(_jpeg(16, 12))
    (root / "voc_labels/frame.xml").write_text(
        f"""<?xml version="1.0"?>
<annotation>{extra_xml}
  <filename>{declared_filename}</filename>
  <size><width>16</width><height>12</height><depth>3</depth></size>
  <object>
    <name>safety-vest</name><pose>Unspecified</pose><truncated>1</truncated><difficult>0</difficult>
    <bndbox><xmin>1</xmin><xmax>10</xmax><ymin>2</ymin><ymax>11</ymax></bndbox>
  </object>
</annotation>
"""
    )
    return root


def test_voc_adapter_preserves_named_labels_dimensions_and_flags(tmp_path: Path) -> None:
    adapter = VocDirectorySourceAdapter(metadata=_metadata(), dataset_root=_voc_layout(tmp_path))

    sample = next(iter(adapter.iter_samples()))

    assert (sample.width, sample.height) == (16, 12)
    assert sample.annotations[0].source_label == "safety-vest"
    assert sample.annotations[0].visibility is SourceVisibility.PARTIALLY_VISIBLE
    assert sample.annotations[0].flags == (SourceAnnotationFlag.TRUNCATED,)


def test_voc_adapter_rejects_unsupported_xml_and_dimension_mismatch(tmp_path: Path) -> None:
    adapter = VocDirectorySourceAdapter(
        metadata=_metadata(), dataset_root=_voc_layout(tmp_path, extra_xml="<unknown>x</unknown>")
    )
    with pytest.raises(SourceAdapterError, match="unsupported root field"):
        tuple(adapter.iter_samples())

    (tmp_path / "voc_labels/frame.xml").write_text(
        (tmp_path / "voc_labels/frame.xml")
        .read_text()
        .replace("<unknown>x</unknown>", "")
        .replace("<width>16</width>", "<width>15</width>")
    )
    with pytest.raises(SourceAdapterError, match="dimensions do not match"):
        tuple(adapter.iter_samples())


@pytest.mark.parametrize(
    ("original", "replacement"),
    [
        ("<name>safety-vest</name>", '<name source="other">safety-vest</name>'),
        ("<name>safety-vest</name>", "<name>safety<alias/>-vest</name>"),
        ("<size>", '<size source="other">'),
        ("<bndbox>", '<bndbox source="other">'),
    ],
)
def test_voc_adapter_rejects_attributes_and_nested_leaf_markup(
    tmp_path: Path, original: str, replacement: str
) -> None:
    root = _voc_layout(tmp_path)
    annotation = root / "voc_labels/frame.xml"
    annotation.write_text(annotation.read_text().replace(original, replacement))

    with pytest.raises(SourceAdapterError, match="requires exactly one|size|bounding box"):
        tuple(VocDirectorySourceAdapter(metadata=_metadata(), dataset_root=root).iter_samples())


def test_voc_adapter_requires_explicit_jpeg_named_png_normalization(tmp_path: Path) -> None:
    root = _voc_layout(tmp_path, declared_filename="frame.png")
    strict = VocDirectorySourceAdapter(metadata=_metadata(), dataset_root=root)
    with pytest.raises(SourceAdapterError, match="filename does not match"):
        tuple(strict.iter_samples())

    normalized = VocDirectorySourceAdapter(
        metadata=_metadata(),
        dataset_root=root,
        allow_jpeg_named_png_normalization=True,
    )
    assert next(iter(normalized.iter_samples())).width == 16


def _coco_document(*, path: str = "/dataset/frame.jpg", width: int = 16) -> dict[str, object]:
    return {
        "categories": [
            {"id": 7, "name": "pallet", "supercategory": "", "color": "#000000", "metadata": {}}
        ],
        "images": [
            {
                "id": 11,
                "dataset_id": 3,
                "path": path,
                "width": width,
                "height": 12,
                "file_name": "frame.jpg",
            }
        ],
        "annotations": [
            {
                "id": 21,
                "image_id": 11,
                "category_id": 7,
                "segmentation": [[1.0, 2.0, 10.0, 2.0, 10.0, 11.0, 1.0, 11.0]],
                "area": 81,
                "bbox": [1, 2, 9, 9],
                "iscrowd": False,
                "isbbox": True,
                "color": "#ffffff",
                "metadata": {},
            }
        ],
    }


def _coco_layout(root: Path, document: dict[str, object]) -> tuple[Path, Path]:
    media_root = root / "media"
    (media_root / "dataset").mkdir(parents=True)
    (media_root / "dataset/frame.jpg").write_bytes(_jpeg(16, 12))
    annotation_path = root / "annotations.json"
    annotation_path.write_text(json.dumps(document))
    return annotation_path, media_root


def test_coco_adapter_preserves_bbox_and_marks_segmentation_unsupported(
    tmp_path: Path,
) -> None:
    annotation_path, media_root = _coco_layout(tmp_path, _coco_document())
    adapter = CocoSourceAdapter(
        metadata=_metadata(), annotation_path=annotation_path, media_root=media_root
    )

    sample = next(iter(adapter.iter_samples()))

    assert (sample.width, sample.height) == (16, 12)
    assert sample.annotations[0].source_annotation_id == "annotation-21"
    assert sample.annotations[0].source_label == "pallet"
    assert sample.annotations[0].unsupported_fields == ("segmentation",)
    assert (
        sample.annotations[0].box is not None
        and sample.annotations[0].box.coordinate_format is SourceCoordinateFormat.PIXEL_XYWH
    )


def test_coco_adapter_marks_non_bbox_semantics_unsupported(tmp_path: Path) -> None:
    document = _coco_document()
    annotations = document["annotations"]
    assert isinstance(annotations, list)
    assert isinstance(annotations[0], dict)
    annotations[0]["isbbox"] = False
    annotation_path, media_root = _coco_layout(tmp_path, document)
    adapter = CocoSourceAdapter(
        metadata=_metadata(), annotation_path=annotation_path, media_root=media_root
    )

    sample = next(iter(adapter.iter_samples()))

    assert sample.annotations[0].unsupported_fields == ("isbbox", "segmentation")


def test_coco_adapter_rejects_path_escape_and_dimension_mismatch(tmp_path: Path) -> None:
    annotation_path, media_root = _coco_layout(tmp_path, _coco_document(path="/../frame.jpg"))
    adapter = CocoSourceAdapter(
        metadata=_metadata(), annotation_path=annotation_path, media_root=media_root
    )
    with pytest.raises(SourceAdapterError, match="unsafe|escapes"):
        tuple(adapter.iter_samples())

    annotation_path.write_text(json.dumps(_coco_document(width=15)))
    with pytest.raises(SourceAdapterError, match="dimensions do not match"):
        tuple(adapter.iter_samples())


def test_coco_adapter_rejects_windows_paths_and_symlink_traversal(tmp_path: Path) -> None:
    annotation_path, media_root = _coco_layout(
        tmp_path, _coco_document(path=r"C:\dataset\frame.jpg")
    )
    adapter = CocoSourceAdapter(
        metadata=_metadata(), annotation_path=annotation_path, media_root=media_root
    )
    with pytest.raises(SourceAdapterError, match="unsupported separator"):
        tuple(adapter.iter_samples())

    annotation_path.write_text(json.dumps(_coco_document()))
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "frame.jpg").write_bytes(_jpeg(16, 12))
    (media_root / "dataset/frame.jpg").unlink()
    (media_root / "dataset").rmdir()
    (media_root / "dataset").symlink_to(outside, target_is_directory=True)
    with pytest.raises(SourceAdapterError, match="symbolic link"):
        tuple(adapter.iter_samples())


def test_coco_adapter_rejects_unsafe_unicode_paths(tmp_path: Path) -> None:
    annotation_path, media_root = _coco_layout(
        tmp_path, _coco_document(path="/dataset/frame\ud800.jpg")
    )
    adapter = CocoSourceAdapter(
        metadata=_metadata(), annotation_path=annotation_path, media_root=media_root
    )

    with pytest.raises(SourceAdapterError, match="unsafe Unicode"):
        tuple(adapter.iter_samples())


def test_coco_adapter_rejects_negative_area_and_unsafe_integer_ids(tmp_path: Path) -> None:
    document = _coco_document()
    annotations = document["annotations"]
    assert isinstance(annotations, list)
    assert isinstance(annotations[0], dict)
    annotations[0]["area"] = -1
    annotation_path, media_root = _coco_layout(tmp_path, document)
    adapter = CocoSourceAdapter(
        metadata=_metadata(), annotation_path=annotation_path, media_root=media_root
    )
    with pytest.raises(SourceAdapterError, match="display metadata"):
        tuple(adapter.iter_samples())

    categories = document["categories"]
    assert isinstance(categories, list)
    assert isinstance(categories[0], dict)
    categories[0]["id"] = 2**53
    annotation_path.write_text(json.dumps(document))
    with pytest.raises(SourceAdapterError, match="exact bounded integer"):
        tuple(adapter.iter_samples())


def test_coco_adapter_wraps_numeric_overflow_as_a_safe_source_error(tmp_path: Path) -> None:
    document = _coco_document()
    annotations = document["annotations"]
    assert isinstance(annotations, list)
    assert isinstance(annotations[0], dict)
    annotations[0]["area"] = 10**1000
    annotation_path, media_root = _coco_layout(tmp_path, document)
    adapter = CocoSourceAdapter(
        metadata=_metadata(), annotation_path=annotation_path, media_root=media_root
    )
    with pytest.raises(SourceAdapterError, match="finite number"):
        tuple(adapter.iter_samples())

    annotations[0]["area"] = 81
    annotations[0]["bbox"] = [10**1000, 2, 9, 9]
    annotation_path.write_text(json.dumps(document))
    with pytest.raises(SourceAdapterError, match="finite number"):
        tuple(adapter.iter_samples())


def test_coco_adapter_rejects_duplicate_properties_and_non_finite_numbers(
    tmp_path: Path,
) -> None:
    annotation_path, media_root = _coco_layout(tmp_path, _coco_document())
    adapter = CocoSourceAdapter(
        metadata=_metadata(), annotation_path=annotation_path, media_root=media_root
    )
    annotation_path.write_text('{"images":[],"images":[],"categories":[],"annotations":[]}')
    with pytest.raises(SourceAdapterError, match="JSON is invalid"):
        tuple(adapter.iter_samples())

    annotation_path.write_text(json.dumps(_coco_document()).replace('"area": 81', '"area": NaN'))
    with pytest.raises(SourceAdapterError, match="JSON is invalid"):
        tuple(adapter.iter_samples())
