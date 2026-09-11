from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from warehouse_vpc.modeling.annotations import (
    AnnotationCoverage,
    SourceAdapterMetadata,
)
from warehouse_vpc.modeling.manifests import ManifestKind, ManifestReference
from warehouse_vpc.modeling.source_adapters import (
    CONSTRUCTION_PPE_CLASS_NAMES,
    ConstructionPpeSourceAdapter,
    SourceAdapterError,
)


def _metadata() -> SourceAdapterMetadata:
    return SourceAdapterMetadata(
        source_asset=ManifestReference(
            manifest_kind=ManifestKind.SOURCE_ASSET,
            manifest_digest=hashlib.sha256(b"construction-ppe-fixture").hexdigest(),
        ),
        source_namespace="construction-ppe-fixture",
        source_version="fixture-1",
    )


def _jpeg(width: int = 640, height: int = 480) -> bytes:
    return (
        b"\xff\xd8"
        b"\xff\xc0\x00\x11\x08"
        + height.to_bytes(2, "big")
        + width.to_bytes(2, "big")
        + b"\x03\x01\x11\x00\x02\x11\x00\x03\x11\x00"
        + b"\xff\xd9"
    )


def _data_yaml() -> str:
    classes = "\n".join(
        f"  {index}: {class_name}" for index, class_name in enumerate(CONSTRUCTION_PPE_CLASS_NAMES)
    )
    return f"""path: construction-ppe
train: images/train
val: images/val
test: images/test
names:
{classes}
download: fixture-metadata-only
"""


def _layout(root: Path) -> Path:
    (root / "data.yaml").write_text(_data_yaml())
    (root / "LICENSE").write_text("publisher documentation")
    for partition in ("test", "train", "val"):
        (root / "images" / partition).mkdir(parents=True)
        (root / "labels" / partition).mkdir(parents=True)
        (root / "images" / partition / f"{partition}.jpg").write_bytes(_jpeg())
        (root / "labels" / partition / f"{partition}.txt").write_text("0 0.5 0.5 0.5 0.5\n")
    return root


def _adapter(root: Path) -> ConstructionPpeSourceAdapter:
    return ConstructionPpeSourceAdapter(metadata=_metadata(), dataset_root=root)


def test_construction_ppe_adapter_preserves_literal_classes_and_isolates_orphans(
    tmp_path: Path,
) -> None:
    root = _layout(tmp_path)
    all_classes = "\n".join(
        ("0 0.597352 0.719805 0.805297 0.551953" if index == 0 else f"{index} 0.5 0.5 0.25 0.25")
        for index in range(len(CONSTRUCTION_PPE_CLASS_NAMES))
    )
    (root / "labels/train/train.txt").write_text(all_classes + "\n")
    orphan_content = "10 0.5 0.5 0.25 0.25\n"
    (root / "labels/train/orphan.txt").write_text(orphan_content)

    inspection = _adapter(root).inspect()

    assert inspection.class_names == CONSTRUCTION_PPE_CLASS_NAMES
    assert inspection.accounted_file_count == 9
    assert len(inspection.samples) == 3
    assert all(
        sample.annotation_coverage is AnnotationCoverage.UNKNOWN for sample in inspection.samples
    )
    train = next(item for item in inspection.partitions if item.partition == "train")
    assert (train.media_files, train.label_files, train.training_samples) == (1, 2, 1)
    assert (train.orphan_label_files, train.orphan_annotation_count) == (1, 1)
    assert train.frame_edge_quantized_annotations == 1
    train_sample = next(sample for sample in inspection.samples if len(sample.annotations) == 11)
    assert tuple(item.source_label for item in train_sample.annotations) == (
        CONSTRUCTION_PPE_CLASS_NAMES
    )
    assert len(inspection.orphan_labels) == 1
    assert (
        inspection.orphan_labels[0].content_sha256
        == hashlib.sha256(orphan_content.encode()).hexdigest()
    )
    assert inspection.orphan_labels[0].source_label_id not in {
        sample.source_sample_id for sample in inspection.samples
    }


@pytest.mark.parametrize(
    "replacement",
    [
        "path: wrong-source",
        "train: train/images",
        "  10: no_glove",
        "  11: extra",
        "names:\nnames:",
    ],
)
def test_construction_ppe_adapter_rejects_incorrect_metadata(
    tmp_path: Path, replacement: str
) -> None:
    root = _layout(tmp_path)
    metadata = (root / "data.yaml").read_text()
    if replacement == "names:\nnames:":
        metadata = metadata.replace("names:", replacement, 1)
    elif replacement.startswith("path:"):
        metadata = metadata.replace("path: construction-ppe", replacement)
    elif replacement.startswith("train:"):
        metadata = metadata.replace("train: images/train", replacement)
    elif replacement.startswith("  10:"):
        metadata = metadata.replace("  10: no_boots", replacement)
    else:
        metadata = metadata.replace("download:", f"{replacement}\ndownload:")
    (root / "data.yaml").write_text(metadata)

    with pytest.raises(SourceAdapterError, match="metadata|class|split"):
        _adapter(root).inspect()


def test_construction_ppe_adapter_rejects_missing_and_unclassified_labels(
    tmp_path: Path,
) -> None:
    root = _layout(tmp_path)
    (root / "labels/train/train.txt").unlink()
    with pytest.raises(SourceAdapterError, match="one matching label"):
        _adapter(root).inspect()

    (root / "labels/train/train.txt").write_text("0 0.5 0.5 0.5 0.5\n")
    (root / "labels/val/orphan.txt").write_text("0 0.5 0.5 0.5 0.5\n")
    with pytest.raises(SourceAdapterError, match="non-training partitions"):
        _adapter(root).inspect()


@pytest.mark.parametrize(
    ("row", "message"),
    [
        ("11 0.5 0.5 0.5 0.5\n", "outside the declared schema"),
        ("0 invalid 0.5 0.5 0.5\n", "invalid number"),
        ("0 0.95 0.5 0.2 0.5\n", "box is invalid"),
        ("0 0.5  0.5 0.5 0.5\n", "five single-spaced fields"),
    ],
)
def test_construction_ppe_adapter_rejects_malformed_rows(
    tmp_path: Path, row: str, message: str
) -> None:
    root = _layout(tmp_path)
    (root / "labels/train/train.txt").write_text(row)

    with pytest.raises(SourceAdapterError, match=message):
        _adapter(root).inspect()


def test_construction_ppe_adapter_validates_orphan_rows_without_emitting_samples(
    tmp_path: Path,
) -> None:
    root = _layout(tmp_path)
    (root / "labels/train/orphan.txt").write_text("12 0.5 0.5 0.5 0.5\n")

    with pytest.raises(SourceAdapterError, match="outside the declared schema"):
        _adapter(root).inspect()


def test_construction_ppe_adapter_rejects_extra_layout_and_invalid_media(
    tmp_path: Path,
) -> None:
    root = _layout(tmp_path)
    (root / "unexpected.txt").write_text("not declared")
    with pytest.raises(SourceAdapterError, match="root layout"):
        _adapter(root).inspect()

    (root / "unexpected.txt").unlink()
    (root / "images/test/test.jpg").write_bytes(b"not-an-image")
    with pytest.raises(SourceAdapterError, match="not an admitted JPEG"):
        _adapter(root).inspect()
