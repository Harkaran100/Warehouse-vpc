"""Bounded, framework-neutral adapters for admitted Phase 4 annotation sources."""

from __future__ import annotations

import hashlib
import json
import math
import os
import stat
import struct
import unicodedata
import xml.etree.ElementTree as ET
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import cast

from warehouse_vpc.contracts.canonical import JsonValue
from warehouse_vpc.modeling.annotations import (
    AnnotationConversionError,
    AnnotationCoverage,
    SourceAdapterMetadata,
    SourceAnnotation,
    SourceAnnotationFlag,
    SourceAnnotationSample,
    SourceBox,
    SourceCoordinateFormat,
    SourceLabelQuality,
    SourceVisibility,
)

MAX_SOURCE_ANNOTATION_BYTES = 256 * 1024 * 1024
MAX_SOURCE_LABEL_BYTES = 256 * 1024
MAX_SOURCE_MEDIA_BYTES = 256 * 1024 * 1024
MAX_IMAGE_HEADER_BYTES = 1024 * 1024
MAX_SOURCE_METADATA_BYTES = 64 * 1024
_IMAGE_SUFFIXES = frozenset({".jpeg", ".jpg", ".png"})
_JPEG_START_OF_FRAME = frozenset(
    {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}
)


class SourceAdapterError(AnnotationConversionError):
    """An admitted source does not match its bounded adapter contract."""


@dataclass(frozen=True, slots=True)
class _CocoImage:
    relative_path: PurePosixPath
    dataset_id: int
    width: int
    height: int


@dataclass(frozen=True, slots=True)
class SourceMediaIdentity:
    """Path-free identity facts from one stable admitted image read."""

    width: int
    height: int
    sha256: str
    byte_size: int


@dataclass(frozen=True, slots=True)
class CocoSourceContext:
    """Path-free publisher context retained for objective characterization."""

    source_sample_id: str
    publisher_dataset_id: int
    publisher_top_level_sha256: str
    publisher_parent_sha256: str


@dataclass(frozen=True, slots=True)
class VocSourceDeclaration:
    """Literal bounded VOC declarations retained before strict box conversion."""

    filename: str
    width: int
    height: int
    depth: int
    labels: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class VocRecordInspection:
    """Complete objective VOC facts, retaining invalid geometry separately."""

    declaration: VocSourceDeclaration
    valid_annotations: tuple[SourceAnnotation, ...]
    invalid_box_labels: tuple[str, ...]


CONSTRUCTION_PPE_CLASS_NAMES = (
    "helmet",
    "gloves",
    "vest",
    "boots",
    "goggles",
    "none",
    "Person",
    "no_helmet",
    "no_goggle",
    "no_gloves",
    "no_boots",
)
CONSTRUCTION_PPE_PARTITIONS = ("test", "train", "val")


@dataclass(frozen=True, slots=True)
class ConstructionPpeOrphanLabel:
    """Path-obscured publisher label that has no corresponding source image."""

    source_label_id: str
    content_sha256: str
    annotations: tuple[SourceAnnotation, ...]

    @property
    def annotation_count(self) -> int:
        return len(self.annotations)


@dataclass(frozen=True, slots=True)
class ConstructionPpePartitionInspection:
    """Complete source-layout facts for one declared publisher partition."""

    partition: str
    media_files: int
    label_files: int
    training_samples: int
    orphan_label_files: int
    sample_annotation_count: int
    orphan_annotation_count: int
    frame_edge_quantized_annotations: int


@dataclass(frozen=True, slots=True)
class ConstructionPpeSourceInspection:
    """Complete strict inspection with orphans isolated from training samples."""

    metadata_sha256: str
    documentation_sha256: str
    accounted_file_count: int
    class_names: tuple[str, ...]
    partitions: tuple[ConstructionPpePartitionInspection, ...]
    orphan_labels: tuple[ConstructionPpeOrphanLabel, ...]
    samples: tuple[SourceAnnotationSample, ...]


def _file_signature(value: os.stat_result) -> tuple[int, int, int, int, int, int]:
    return (
        value.st_dev,
        value.st_ino,
        value.st_mode,
        value.st_size,
        value.st_mtime_ns,
        value.st_ctime_ns,
    )


def _reject_json_constant(value: str) -> JsonValue:
    raise ValueError(f"non-finite JSON number is forbidden: {value}")


def _unique_json_object(pairs: list[tuple[str, JsonValue]]) -> dict[str, JsonValue]:
    result: dict[str, JsonValue] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON property")
        result[key] = value
    return result


def _parse_dataset_json(content: bytes) -> JsonValue:
    try:
        return cast(
            JsonValue,
            json.loads(
                content,
                object_pairs_hook=_unique_json_object,
                parse_constant=_reject_json_constant,
            ),
        )
    except (json.JSONDecodeError, RecursionError, UnicodeDecodeError, ValueError) as error:
        raise SourceAdapterError("COCO annotation JSON is invalid") from error


def _validated_metadata(metadata: SourceAdapterMetadata) -> SourceAdapterMetadata:
    try:
        return SourceAdapterMetadata.model_validate(metadata.model_dump(mode="python"))
    except (AttributeError, TypeError, ValueError) as error:
        raise SourceAdapterError("source adapter metadata is invalid") from error


def _resolved_directory(path: Path, *, label: str) -> Path:
    if path.is_symlink():
        raise SourceAdapterError(f"{label} cannot be a symbolic link")
    try:
        resolved = path.resolve(strict=True)
    except OSError as error:
        raise SourceAdapterError(f"{label} is unavailable") from error
    if not resolved.is_dir():
        raise SourceAdapterError(f"{label} must be a directory")
    return resolved


def _regular_child(root: Path, relative: PurePosixPath, *, label: str) -> Path:
    if (
        relative.is_absolute()
        or not relative.parts
        or any(part in {"", ".", ".."} for part in relative.parts)
    ):
        raise SourceAdapterError(f"{label} path is unsafe")
    try:
        candidate = root.joinpath(*relative.parts)
        current = root
        for part in relative.parts:
            current /= part
            if current.is_symlink():
                raise SourceAdapterError(f"{label} cannot traverse a symbolic link")
        resolved = candidate.resolve(strict=True)
        resolved.relative_to(root)
    except SourceAdapterError:
        raise
    except (OSError, ValueError) as error:
        raise SourceAdapterError(f"{label} escapes or is missing from its admitted root") from error
    if not resolved.is_file():
        raise SourceAdapterError(f"{label} must be a regular file")
    return resolved


def _read_bounded(path: Path, *, maximum_bytes: int, label: str) -> bytes:
    try:
        if path.is_symlink():
            raise SourceAdapterError(f"{label} cannot be a symbolic link")
        with path.open("rb") as handle:
            before = os.fstat(handle.fileno())
            if not stat.S_ISREG(before.st_mode) or before.st_size > maximum_bytes:
                raise SourceAdapterError(f"{label} exceeds its byte limit")
            content = handle.read(maximum_bytes + 1)
            after = os.fstat(handle.fileno())
        current = path.stat(follow_symlinks=False)
    except SourceAdapterError:
        raise
    except OSError as error:
        raise SourceAdapterError(f"{label} is unavailable") from error
    if (
        len(content) != before.st_size
        or len(content) > maximum_bytes
        or _file_signature(before) != _file_signature(after)
        or _file_signature(after) != _file_signature(current)
    ):
        raise SourceAdapterError(f"{label} changed while it was read")
    return content


def read_bounded_source_bytes(path: Path, *, maximum_bytes: int) -> bytes:
    """Read one stable regular source file under an explicit byte ceiling."""

    if (
        type(maximum_bytes) is not int
        or maximum_bytes < 1
        or maximum_bytes > MAX_SOURCE_ANNOTATION_BYTES
    ):
        raise SourceAdapterError("source record byte limit is invalid")
    return _read_bounded(path, maximum_bytes=maximum_bytes, label="source record")


def source_media_identity(path: Path) -> SourceMediaIdentity:
    """Read and identify one bounded image without retaining its local path."""

    digest = hashlib.sha256()
    prefix = bytearray()
    try:
        if path.is_symlink():
            raise SourceAdapterError("source media cannot be a symbolic link")
        with path.open("rb") as handle:
            before = os.fstat(handle.fileno())
            if not stat.S_ISREG(before.st_mode) or before.st_size > MAX_SOURCE_MEDIA_BYTES:
                raise SourceAdapterError("source media must be a regular bounded file")
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
                if len(prefix) < MAX_IMAGE_HEADER_BYTES:
                    prefix.extend(chunk[: MAX_IMAGE_HEADER_BYTES - len(prefix)])
            after = os.fstat(handle.fileno())
        current = path.stat(follow_symlinks=False)
    except SourceAdapterError:
        raise
    except OSError as error:
        raise SourceAdapterError("source media is unavailable") from error
    if _file_signature(before) != _file_signature(after) or _file_signature(
        after
    ) != _file_signature(current):
        raise SourceAdapterError("source media changed while it was read")
    width, height = _image_dimensions(bytes(prefix))
    return SourceMediaIdentity(
        width=width,
        height=height,
        sha256=digest.hexdigest(),
        byte_size=before.st_size,
    )


def _media_identity(path: Path) -> tuple[int, int, str]:
    identity = source_media_identity(path)
    return identity.width, identity.height, identity.sha256


def _source_sample_id(relative_path: PurePosixPath) -> str:
    digest = hashlib.sha256(relative_path.as_posix().encode("utf-8")).hexdigest()
    return f"sample-{digest}"


def source_sample_identity(relative_path: PurePosixPath) -> str:
    """Return the adapter's path-obscuring identity for an admitted relative path."""

    if (
        relative_path.is_absolute()
        or not relative_path.parts
        or any(part in {"", ".", ".."} for part in relative_path.parts)
        or "\\" in relative_path.as_posix()
    ):
        raise SourceAdapterError("source sample identity requires a safe relative path")
    return _source_sample_id(relative_path)


def _image_dimensions(content: bytes) -> tuple[int, int]:
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        if len(content) < 24 or content[12:16] != b"IHDR":
            raise SourceAdapterError("PNG image has no valid IHDR dimensions")
        width, height = struct.unpack(">II", content[16:24])
    elif content.startswith(b"\xff\xd8"):
        width, height = _jpeg_dimensions(content)
    else:
        raise SourceAdapterError("source media is not an admitted JPEG or PNG image")
    if not (1 <= width <= 32_768 and 1 <= height <= 32_768):
        raise SourceAdapterError("source image dimensions exceed the model contract")
    return width, height


def _jpeg_dimensions(content: bytes) -> tuple[int, int]:
    position = 2
    while position < len(content):
        if content[position] != 0xFF:
            raise SourceAdapterError("JPEG image has an invalid marker sequence")
        while position < len(content) and content[position] == 0xFF:
            position += 1
        if position >= len(content):
            break
        marker = content[position]
        position += 1
        if marker in {0x01, 0xD8, 0xD9}:
            continue
        if marker == 0xDA or position + 2 > len(content):
            break
        segment_length = int.from_bytes(content[position : position + 2], "big")
        if segment_length < 2 or position + segment_length > len(content):
            raise SourceAdapterError("JPEG image has an invalid marker length")
        if marker in _JPEG_START_OF_FRAME:
            if segment_length < 7:
                raise SourceAdapterError("JPEG image has an invalid frame header")
            height = int.from_bytes(content[position + 3 : position + 5], "big")
            width = int.from_bytes(content[position + 5 : position + 7], "big")
            return width, height
        position += segment_length
    raise SourceAdapterError("JPEG image dimensions are unavailable within the header limit")


def _safe_image_files(directory: Path) -> dict[str, Path]:
    files: dict[str, Path] = {}
    try:
        candidates = sorted(directory.iterdir(), key=lambda path: path.name.encode("utf-8"))
    except OSError as error:
        raise SourceAdapterError("source image directory is unavailable") from error
    for candidate in candidates:
        if candidate.name.startswith("."):
            continue
        if candidate.is_symlink() or not candidate.is_file():
            raise SourceAdapterError("source image directory contains a non-regular entry")
        if candidate.suffix.lower() not in _IMAGE_SUFFIXES:
            raise SourceAdapterError("source image directory contains an undeclared media type")
        if candidate.stem in files:
            raise SourceAdapterError("source image stems are not unique")
        files[candidate.stem] = candidate
    return files


def _safe_label_files(directory: Path, *, suffix: str) -> dict[str, Path]:
    files: dict[str, Path] = {}
    try:
        candidates = sorted(directory.iterdir(), key=lambda path: path.name.encode("utf-8"))
    except OSError as error:
        raise SourceAdapterError("source label directory is unavailable") from error
    for candidate in candidates:
        if candidate.name.startswith("."):
            continue
        if candidate.is_symlink() or not candidate.is_file() or candidate.suffix.lower() != suffix:
            raise SourceAdapterError("source label directory contains an undeclared entry")
        if candidate.stem in files:
            raise SourceAdapterError("source label stems are not unique")
        files[candidate.stem] = candidate
    return files


def _source_label(value: object, *, label: str) -> str:
    if not isinstance(value, str) or not value or len(value) > 256:
        raise SourceAdapterError(f"{label} is invalid")
    if value != unicodedata.normalize("NFC", value) or any(
        unicodedata.category(character).startswith("C") for character in value
    ):
        raise SourceAdapterError(f"{label} contains unsafe Unicode")
    return value


@dataclass(frozen=True, slots=True)
class YoloDirectorySourceAdapter:
    """Read an exact YOLO detection layout without importing its training framework."""

    metadata: SourceAdapterMetadata
    dataset_root: Path
    class_names: tuple[str, ...]
    partitions: tuple[str, ...] = ("test", "train", "valid")
    annotation_coverage: AnnotationCoverage = AnnotationCoverage.UNKNOWN

    def iter_samples(self) -> Iterable[SourceAnnotationSample]:
        metadata = _validated_metadata(self.metadata)
        del metadata
        root = _resolved_directory(self.dataset_root, label="YOLO dataset root")
        if not self.class_names or len(set(self.class_names)) != len(self.class_names):
            raise SourceAdapterError("YOLO source classes must be non-empty and unique")
        class_names = tuple(
            _source_label(value, label="YOLO source class") for value in self.class_names
        )
        if not self.partitions or len(set(self.partitions)) != len(self.partitions):
            raise SourceAdapterError("YOLO partitions must be non-empty and unique")

        pairs: list[tuple[str, PurePosixPath, Path, Path]] = []
        for partition in self.partitions:
            if not partition or not partition.isascii() or not partition.replace("-", "").isalnum():
                raise SourceAdapterError("YOLO partition name is invalid")
            image_directory = _resolved_directory(
                root / partition / "images", label="YOLO image directory"
            )
            label_directory = _resolved_directory(
                root / partition / "labels", label="YOLO label directory"
            )
            images = _safe_image_files(image_directory)
            labels = _safe_label_files(label_directory, suffix=".txt")
            if images.keys() != labels.keys():
                raise SourceAdapterError("YOLO image and label identities do not match")
            for stem in images:
                relative = PurePosixPath(partition, "images", images[stem].name)
                pairs.append((_source_sample_id(relative), relative, images[stem], labels[stem]))

        for sample_id, _relative, image_path, label_path in sorted(pairs):
            width, height, media_sha256 = _media_identity(image_path)
            annotations = _parse_yolo_labels(
                label_path,
                class_names,
                width=width,
                height=height,
            )
            yield SourceAnnotationSample(
                source_sample_id=sample_id,
                source_media_sha256=media_sha256,
                width=width,
                height=height,
                annotation_coverage=self.annotation_coverage,
                annotations=annotations,
            )


def _parse_yolo_labels(
    path: Path,
    class_names: tuple[str, ...],
    *,
    width: int,
    height: int,
) -> tuple[SourceAnnotation, ...]:
    content = _read_bounded(path, maximum_bytes=MAX_SOURCE_LABEL_BYTES, label="YOLO label")
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError as error:
        raise SourceAdapterError("YOLO label is not UTF-8") from error
    if "\x00" in text or "\r" in text:
        raise SourceAdapterError("YOLO label contains forbidden bytes")
    annotations: list[SourceAnnotation] = []
    for index, line in enumerate(text.splitlines(), start=1):
        if index > 1024:
            raise SourceAdapterError("YOLO sample exceeds the annotation limit")
        fields = line.split(" ")
        if len(fields) != 5 or any(not field for field in fields):
            raise SourceAdapterError("YOLO label row must contain five single-spaced fields")
        try:
            class_index = int(fields[0])
            values = tuple(float(value) for value in fields[1:])
        except ValueError as error:
            raise SourceAdapterError("YOLO label row contains an invalid number") from error
        if fields[0] != str(class_index) or not 0 <= class_index < len(class_names):
            raise SourceAdapterError("YOLO label class index is outside the declared schema")
        if any(not math.isfinite(value) for value in values):
            raise SourceAdapterError("YOLO label coordinates must be finite")
        try:
            box = SourceBox(
                coordinate_format=SourceCoordinateFormat.YOLO_NORMALIZED_CXCYWH,
                values=cast(tuple[float, float, float, float], values),
            )
            box.to_pixel_box(width=width, height=height)
        except (AnnotationConversionError, ValueError) as error:
            raise SourceAdapterError("YOLO label box is invalid") from error
        annotations.append(
            SourceAnnotation(
                source_annotation_id=f"annotation-{index:04d}",
                source_label=class_names[class_index],
                label_quality=SourceLabelQuality.RESOLVED,
                box=box,
                visibility=SourceVisibility.VISIBLE,
            )
        )
    return tuple(annotations)


def _construction_ppe_metadata(path: Path) -> str:
    content = _read_bounded(
        path,
        maximum_bytes=MAX_SOURCE_METADATA_BYTES,
        label="Construction-PPE metadata",
    )
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError as error:
        raise SourceAdapterError("Construction-PPE metadata is not UTF-8") from error
    if "\x00" in text or "\r" in text or "\t" in text:
        raise SourceAdapterError("Construction-PPE metadata contains forbidden bytes")

    scalar_values: dict[str, str] = {}
    class_names: dict[int, str] = {}
    names_seen = False
    reading_names = False
    for raw_line in text.splitlines():
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        statement = raw_line.split(" #", maxsplit=1)[0].rstrip()
        if statement == "names:":
            if names_seen:
                raise SourceAdapterError("Construction-PPE metadata repeats the class map")
            names_seen = True
            reading_names = True
            continue
        if statement.startswith("  "):
            if not reading_names or statement.startswith("   "):
                raise SourceAdapterError("Construction-PPE metadata indentation is invalid")
            key_text, separator, value = statement[2:].partition(": ")
            try:
                class_index = int(key_text)
            except ValueError as error:
                raise SourceAdapterError("Construction-PPE class index is invalid") from error
            if separator != ": " or key_text != str(class_index) or class_index in class_names:
                raise SourceAdapterError("Construction-PPE class map is invalid")
            class_names[class_index] = _source_label(value, label="Construction-PPE class")
            continue

        reading_names = False
        scalar_key, separator, value = statement.partition(": ")
        if (
            separator != ": "
            or scalar_key not in {"download", "path", "test", "train", "val"}
            or scalar_key in scalar_values
        ):
            raise SourceAdapterError("Construction-PPE metadata schema is invalid")
        scalar_values[scalar_key] = _source_label(value, label="Construction-PPE metadata value")

    if scalar_values.keys() != {"download", "path", "test", "train", "val"} or not names_seen:
        raise SourceAdapterError("Construction-PPE metadata is incomplete")
    if scalar_values["path"] != "construction-ppe" or any(
        scalar_values[partition] != f"images/{partition}"
        for partition in CONSTRUCTION_PPE_PARTITIONS
    ):
        raise SourceAdapterError("Construction-PPE split declarations are invalid")
    if (
        tuple(class_names) != tuple(range(len(CONSTRUCTION_PPE_CLASS_NAMES)))
        or tuple(class_names[index] for index in range(len(class_names)))
        != CONSTRUCTION_PPE_CLASS_NAMES
    ):
        raise SourceAdapterError("Construction-PPE class order does not match the adapter")
    return hashlib.sha256(content).hexdigest()


def _construction_ppe_partition_files(
    directory: Path,
    *,
    label: str,
    suffixes: frozenset[str],
) -> dict[str, Path]:
    root = _resolved_directory(directory, label=label)
    files: dict[str, Path] = {}
    try:
        candidates = sorted(root.iterdir(), key=lambda path: path.name.encode("utf-8"))
    except (OSError, UnicodeEncodeError) as error:
        raise SourceAdapterError(f"{label} is unavailable") from error
    for candidate in candidates:
        _source_label(candidate.name, label=f"{label} filename")
        if (
            candidate.is_symlink()
            or not candidate.is_file()
            or candidate.suffix not in suffixes
            or not candidate.stem
        ):
            raise SourceAdapterError(f"{label} contains an undeclared entry")
        if candidate.stem in files:
            raise SourceAdapterError(f"{label} contains duplicate source identities")
        files[candidate.stem] = candidate
    return files


def _construction_ppe_topology(root: Path) -> tuple[Path, Path, Path, Path]:
    expected = {"LICENSE", "data.yaml", "images", "labels"}
    try:
        entries = {path.name: path for path in root.iterdir()}
    except OSError as error:
        raise SourceAdapterError("Construction-PPE root is unavailable") from error
    if entries.keys() != expected:
        raise SourceAdapterError("Construction-PPE root layout is invalid")
    metadata = entries["data.yaml"]
    documentation = entries["LICENSE"]
    images = entries["images"]
    labels = entries["labels"]
    if (
        metadata.is_symlink()
        or documentation.is_symlink()
        or images.is_symlink()
        or labels.is_symlink()
        or not metadata.is_file()
        or not documentation.is_file()
        or not images.is_dir()
        or not labels.is_dir()
    ):
        raise SourceAdapterError("Construction-PPE root entry type is invalid")
    for parent, label in ((images, "image"), (labels, "label")):
        try:
            children = {path.name: path for path in parent.iterdir()}
        except OSError as error:
            raise SourceAdapterError(f"Construction-PPE {label} root is unavailable") from error
        if children.keys() != set(CONSTRUCTION_PPE_PARTITIONS) or any(
            child.is_symlink() or not child.is_dir() for child in children.values()
        ):
            raise SourceAdapterError(f"Construction-PPE {label} partitions are invalid")
    return metadata, documentation, images, labels


def _frame_edge_quantized_annotation(annotation: SourceAnnotation) -> bool:
    box = annotation.box
    if box is None or box.coordinate_format is not SourceCoordinateFormat.YOLO_NORMALIZED_CXCYWH:
        return False
    center_x, center_y, width, height = box.values
    return (
        center_x - width / 2.0 < 0.0
        or center_x + width / 2.0 > 1.0
        or center_y - height / 2.0 < 0.0
        or center_y + height / 2.0 > 1.0
    )


@dataclass(frozen=True, slots=True)
class ConstructionPpeSourceAdapter:
    """Validate the exact Construction-PPE layout without executing publisher metadata."""

    metadata: SourceAdapterMetadata
    dataset_root: Path

    def inspect(self) -> ConstructionPpeSourceInspection:
        metadata = _validated_metadata(self.metadata)
        del metadata
        root = _resolved_directory(self.dataset_root, label="Construction-PPE dataset root")
        metadata_path, documentation_path, image_root, label_root = _construction_ppe_topology(root)
        metadata_sha256 = _construction_ppe_metadata(metadata_path)
        documentation = _read_bounded(
            documentation_path,
            maximum_bytes=MAX_SOURCE_METADATA_BYTES,
            label="Construction-PPE documentation",
        )

        partitions: list[ConstructionPpePartitionInspection] = []
        orphan_labels: list[ConstructionPpeOrphanLabel] = []
        samples: list[SourceAnnotationSample] = []
        for partition in CONSTRUCTION_PPE_PARTITIONS:
            images = _construction_ppe_partition_files(
                image_root / partition,
                label="Construction-PPE image partition",
                suffixes=frozenset({".jpeg", ".jpg"}),
            )
            labels = _construction_ppe_partition_files(
                label_root / partition,
                label="Construction-PPE label partition",
                suffixes=frozenset({".txt"}),
            )
            missing_labels = images.keys() - labels.keys()
            partition_orphans = labels.keys() - images.keys()
            if not images or missing_labels:
                raise SourceAdapterError("Construction-PPE media must have one matching label")
            if partition != "train" and partition_orphans:
                raise SourceAdapterError(
                    "Construction-PPE non-training partitions cannot contain orphan labels"
                )

            sample_annotation_count = 0
            frame_edge_quantized_annotations = 0
            for stem in sorted(images, key=lambda value: value.encode("utf-8")):
                image_path = images[stem]
                identity = source_media_identity(image_path)
                annotations = _parse_yolo_labels(
                    labels[stem],
                    CONSTRUCTION_PPE_CLASS_NAMES,
                    width=identity.width,
                    height=identity.height,
                )
                sample_annotation_count += len(annotations)
                frame_edge_quantized_annotations += sum(
                    _frame_edge_quantized_annotation(annotation) for annotation in annotations
                )
                samples.append(
                    SourceAnnotationSample(
                        source_sample_id=source_sample_identity(
                            PurePosixPath("images", partition, image_path.name)
                        ),
                        source_media_sha256=identity.sha256,
                        width=identity.width,
                        height=identity.height,
                        annotation_coverage=AnnotationCoverage.UNKNOWN,
                        annotations=annotations,
                    )
                )

            orphan_annotation_count = 0
            for stem in sorted(partition_orphans, key=lambda value: value.encode("utf-8")):
                label_path = labels[stem]
                annotations = _parse_yolo_labels(
                    label_path,
                    CONSTRUCTION_PPE_CLASS_NAMES,
                    width=32_768,
                    height=32_768,
                )
                content = _read_bounded(
                    label_path,
                    maximum_bytes=MAX_SOURCE_LABEL_BYTES,
                    label="Construction-PPE orphan label",
                )
                orphan_annotation_count += len(annotations)
                orphan_labels.append(
                    ConstructionPpeOrphanLabel(
                        source_label_id=source_sample_identity(
                            PurePosixPath("labels", partition, label_path.name)
                        ),
                        content_sha256=hashlib.sha256(content).hexdigest(),
                        annotations=annotations,
                    )
                )

            partitions.append(
                ConstructionPpePartitionInspection(
                    partition=partition,
                    media_files=len(images),
                    label_files=len(labels),
                    training_samples=len(images),
                    orphan_label_files=len(partition_orphans),
                    sample_annotation_count=sample_annotation_count,
                    orphan_annotation_count=orphan_annotation_count,
                    frame_edge_quantized_annotations=frame_edge_quantized_annotations,
                )
            )

        ordered_samples = tuple(sorted(samples, key=lambda sample: sample.source_sample_id))
        if len({sample.source_sample_id for sample in ordered_samples}) != len(ordered_samples):
            raise SourceAdapterError("Construction-PPE sample identities are duplicated")
        accounted_files = 2 + sum(
            partition.media_files + partition.label_files for partition in partitions
        )
        return ConstructionPpeSourceInspection(
            metadata_sha256=metadata_sha256,
            documentation_sha256=hashlib.sha256(documentation).hexdigest(),
            accounted_file_count=accounted_files,
            class_names=CONSTRUCTION_PPE_CLASS_NAMES,
            partitions=tuple(partitions),
            orphan_labels=tuple(sorted(orphan_labels, key=lambda item: item.source_label_id)),
            samples=ordered_samples,
        )

    def iter_samples(self) -> Iterable[SourceAnnotationSample]:
        """Yield only media-backed records; orphan labels remain inspection facts."""

        return iter(self.inspect().samples)


@dataclass(frozen=True, slots=True)
class VocDirectorySourceAdapter:
    """Read bounded Pascal VOC XML and retain source flags and named labels."""

    metadata: SourceAdapterMetadata
    dataset_root: Path
    image_directory: str = "images"
    annotation_directory: str = "voc_labels"
    allow_jpeg_named_png_normalization: bool = False
    annotation_coverage: AnnotationCoverage = AnnotationCoverage.UNKNOWN

    def iter_samples(self) -> Iterable[SourceAnnotationSample]:
        metadata = _validated_metadata(self.metadata)
        del metadata
        root = _resolved_directory(self.dataset_root, label="VOC dataset root")
        image_root = _resolved_directory(root / self.image_directory, label="VOC image directory")
        annotation_root = _resolved_directory(
            root / self.annotation_directory, label="VOC annotation directory"
        )
        images = _safe_image_files(image_root)
        labels = _safe_label_files(annotation_root, suffix=".xml")
        if images.keys() != labels.keys():
            raise SourceAdapterError("VOC image and annotation identities do not match")

        records = [
            (
                _source_sample_id(PurePosixPath(self.image_directory, images[stem].name)),
                images[stem],
                labels[stem],
            )
            for stem in images
        ]
        for sample_id, image_path, annotation_path in sorted(records):
            width, height, annotations = _parse_voc_annotation(
                annotation_path,
                image_path.name,
                allow_jpeg_named_png_normalization=self.allow_jpeg_named_png_normalization,
            )
            actual_width, actual_height, media_sha256 = _media_identity(image_path)
            if (width, height) != (actual_width, actual_height):
                raise SourceAdapterError("VOC annotation dimensions do not match source media")
            yield SourceAnnotationSample(
                source_sample_id=sample_id,
                source_media_sha256=media_sha256,
                width=width,
                height=height,
                annotation_coverage=self.annotation_coverage,
                annotations=annotations,
            )


def _only_text(parent: ET.Element, name: str) -> str:
    children = parent.findall(name)
    if len(children) != 1 or children[0].attrib or len(children[0]) or children[0].text is None:
        raise SourceAdapterError(f"VOC annotation requires exactly one {name} value")
    return children[0].text.strip()


def _voc_integer(parent: ET.Element, name: str, *, minimum: int = 0) -> int:
    text = _only_text(parent, name)
    try:
        value = int(text)
    except ValueError as error:
        raise SourceAdapterError(f"VOC {name} must be an integer") from error
    if text != str(value) or value < minimum:
        raise SourceAdapterError(f"VOC {name} is outside its declared range")
    return value


def _parse_voc_annotation(
    path: Path,
    expected_filename: str,
    *,
    allow_jpeg_named_png_normalization: bool,
) -> tuple[int, int, tuple[SourceAnnotation, ...]]:
    inspection = inspect_voc_source_record(
        path,
        expected_filename,
        allow_jpeg_named_png_normalization=allow_jpeg_named_png_normalization,
    )
    if inspection.invalid_box_labels:
        raise SourceAdapterError("VOC bounding box is outside the source media")
    return (
        inspection.declaration.width,
        inspection.declaration.height,
        inspection.valid_annotations,
    )


def parse_voc_source_annotation(
    path: Path,
    expected_filename: str,
    *,
    allow_jpeg_named_png_normalization: bool = False,
) -> tuple[int, int, tuple[SourceAnnotation, ...]]:
    """Apply the exact VOC adapter parser to one bounded source record."""

    return _parse_voc_annotation(
        path,
        expected_filename,
        allow_jpeg_named_png_normalization=allow_jpeg_named_png_normalization,
    )


def inspect_voc_source_record(
    path: Path,
    expected_filename: str,
    *,
    allow_jpeg_named_png_normalization: bool = False,
) -> VocRecordInspection:
    """Inspect every structurally valid object without clipping invalid boxes."""

    content = _read_bounded(path, maximum_bytes=MAX_SOURCE_LABEL_BYTES, label="VOC annotation")
    upper = content.upper()
    if b"<!DOCTYPE" in upper or b"<!ENTITY" in upper:
        raise SourceAdapterError("VOC annotation cannot declare a document type or entity")
    try:
        root = ET.fromstring(content)
    except ET.ParseError as error:
        raise SourceAdapterError("VOC annotation XML is invalid") from error
    if root.tag != "annotation" or root.attrib:
        raise SourceAdapterError("VOC annotation root is invalid")
    allowed_root = {"filename", "size", "object"}
    if any(child.tag not in allowed_root for child in root):
        raise SourceAdapterError("VOC annotation contains an unsupported root field")
    declared_filename = _only_text(root, "filename")
    normalized_jpeg_match = (
        allow_jpeg_named_png_normalization
        and PurePosixPath(declared_filename).suffix.lower() == ".png"
        and PurePosixPath(expected_filename).suffix.lower() == ".jpg"
        and PurePosixPath(declared_filename).stem == PurePosixPath(expected_filename).stem
    )
    if declared_filename != expected_filename and not normalized_jpeg_match:
        raise SourceAdapterError("VOC annotation filename does not match source media")
    sizes = root.findall("size")
    if (
        len(sizes) != 1
        or sizes[0].attrib
        or {child.tag for child in sizes[0]} != {"width", "height", "depth"}
    ):
        raise SourceAdapterError("VOC annotation size is invalid")
    width = _voc_integer(sizes[0], "width", minimum=1)
    height = _voc_integer(sizes[0], "height", minimum=1)
    depth = _voc_integer(sizes[0], "depth", minimum=1)
    if depth not in {1, 3, 4}:
        raise SourceAdapterError("VOC annotation depth is unsupported")

    annotations: list[SourceAnnotation] = []
    invalid_box_labels: list[str] = []
    labels: list[str] = []
    allowed_object = {"name", "pose", "truncated", "difficult", "occluded", "bndbox"}
    for index, item in enumerate(root.findall("object"), start=1):
        if index > 1024:
            raise SourceAdapterError("VOC sample exceeds the annotation limit")
        if item.attrib or any(child.tag not in allowed_object for child in item):
            raise SourceAdapterError("VOC object contains an unsupported field")
        name = _source_label(_only_text(item, "name"), label="VOC source class")
        labels.append(name)
        pose_nodes = item.findall("pose")
        if len(pose_nodes) > 1 or (pose_nodes and _only_text(item, "pose") != "Unspecified"):
            raise SourceAdapterError("VOC object pose is unsupported")
        truncated = _voc_integer(item, "truncated")
        difficult = _voc_integer(item, "difficult")
        if truncated not in {0, 1} or difficult not in {0, 1}:
            raise SourceAdapterError("VOC object flags must be zero or one")
        occluded_nodes = item.findall("occluded")
        occluded = 0
        if occluded_nodes:
            if len(occluded_nodes) != 1:
                raise SourceAdapterError("VOC occluded flag is duplicated")
            occluded = _voc_integer(item, "occluded")
            if occluded not in {0, 1}:
                raise SourceAdapterError("VOC occluded flag must be zero or one")
        boxes = item.findall("bndbox")
        if (
            len(boxes) != 1
            or boxes[0].attrib
            or {child.tag for child in boxes[0]} != {"xmin", "xmax", "ymin", "ymax"}
        ):
            raise SourceAdapterError("VOC bounding box is invalid")
        values = (
            float(_voc_integer(boxes[0], "xmin")),
            float(_voc_integer(boxes[0], "ymin")),
            float(_voc_integer(boxes[0], "xmax")),
            float(_voc_integer(boxes[0], "ymax")),
        )
        try:
            box = SourceBox(
                coordinate_format=SourceCoordinateFormat.PIXEL_XYXY,
                values=values,
            )
            box.to_pixel_box(width=width, height=height)
        except (AnnotationConversionError, ValueError):
            invalid_box_labels.append(name)
            continue
        flags: list[SourceAnnotationFlag] = []
        if truncated:
            flags.append(SourceAnnotationFlag.TRUNCATED)
        if difficult:
            flags.append(SourceAnnotationFlag.DIFFICULT)
        if occluded:
            flags.append(SourceAnnotationFlag.OCCLUDED)
        annotations.append(
            SourceAnnotation(
                source_annotation_id=f"annotation-{index:04d}",
                source_label=name,
                label_quality=SourceLabelQuality.RESOLVED,
                box=box,
                visibility=(
                    SourceVisibility.PARTIALLY_VISIBLE
                    if truncated or occluded
                    else SourceVisibility.VISIBLE
                ),
                flags=tuple(flags),
            )
        )
    return VocRecordInspection(
        declaration=VocSourceDeclaration(
            filename=declared_filename,
            width=width,
            height=height,
            depth=depth,
            labels=tuple(labels),
        ),
        valid_annotations=tuple(annotations),
        invalid_box_labels=tuple(invalid_box_labels),
    )


@dataclass(frozen=True, slots=True)
class CocoSourceAdapter:
    """Read a bounded COCO object-detection document and exact admitted media."""

    metadata: SourceAdapterMetadata
    annotation_path: Path
    media_root: Path
    annotation_coverage: AnnotationCoverage = AnnotationCoverage.UNKNOWN

    def iter_samples(self) -> Iterable[SourceAnnotationSample]:
        metadata = _validated_metadata(self.metadata)
        del metadata
        media_root = _resolved_directory(self.media_root, label="COCO media root")
        if self.annotation_path.is_symlink():
            raise SourceAdapterError("COCO annotation cannot be a symbolic link")
        try:
            annotation_path = self.annotation_path.resolve(strict=True)
        except OSError as error:
            raise SourceAdapterError("COCO annotation is unavailable") from error
        if not annotation_path.is_file():
            raise SourceAdapterError("COCO annotation must be a regular file")
        content = _read_bounded(
            annotation_path,
            maximum_bytes=MAX_SOURCE_ANNOTATION_BYTES,
            label="COCO annotation",
        )
        document = _parse_dataset_json(content)
        if not isinstance(document, dict) or set(document) != {
            "annotations",
            "categories",
            "images",
        }:
            raise SourceAdapterError("COCO annotation root has an unsupported schema")

        categories = _coco_categories(document["categories"])
        images = _coco_images(document["images"])
        grouped = _coco_annotations(document["annotations"], images=images, categories=categories)
        records = sorted(
            (
                _source_sample_id(record.relative_path),
                image_id,
                record,
            )
            for image_id, record in images.items()
        )
        for sample_id, image_id, record in records:
            image_path = _regular_child(
                media_root,
                record.relative_path,
                label="COCO source media",
            )
            width, height, media_sha256 = _media_identity(image_path)
            if (width, height) != (record.width, record.height):
                raise SourceAdapterError("COCO annotation dimensions do not match source media")
            annotations = tuple(
                _coco_source_annotation(item, categories=categories, width=width, height=height)
                for item in sorted(grouped.get(image_id, ()), key=lambda item: item["id"])
            )
            if len(annotations) > 1024:
                raise SourceAdapterError("COCO sample exceeds the annotation limit")
            yield SourceAnnotationSample(
                source_sample_id=sample_id,
                source_media_sha256=media_sha256,
                width=width,
                height=height,
                annotation_coverage=self.annotation_coverage,
                annotations=annotations,
            )


def _exact_int(value: object, *, label: str, minimum: int = 0) -> int:
    if type(value) is not int or value < minimum or value > (2**53) - 1:
        raise SourceAdapterError(f"{label} must be an exact bounded integer")
    return value


def _finite_number(value: object, *, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise SourceAdapterError(f"{label} must be a finite number")
    try:
        result = float(value)
    except (OverflowError, ValueError) as error:
        raise SourceAdapterError(f"{label} must be a finite number") from error
    if not math.isfinite(result):
        raise SourceAdapterError(f"{label} must be a finite number")
    return result


def _object_sequence(value: JsonValue, *, label: str) -> Sequence[Mapping[str, JsonValue]]:
    if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
        raise SourceAdapterError(f"{label} must be an object array")
    return cast(Sequence[Mapping[str, JsonValue]], value)


def _coco_categories(value: JsonValue) -> dict[int, str]:
    result: dict[int, str] = {}
    for item in _object_sequence(value, label="COCO categories"):
        if set(item) != {"color", "id", "metadata", "name", "supercategory"}:
            raise SourceAdapterError("COCO category has an unsupported schema")
        category_id = _exact_int(item["id"], label="COCO category id", minimum=1)
        if category_id in result:
            raise SourceAdapterError("COCO category identities are duplicated")
        if item["metadata"] != {} or item["supercategory"] != "":
            raise SourceAdapterError("COCO category metadata is not empty")
        _source_label(item["color"], label="COCO category color")
        result[category_id] = _source_label(item["name"], label="COCO source class")
    if not result:
        raise SourceAdapterError("COCO categories cannot be empty")
    return result


def _coco_images(value: JsonValue) -> dict[int, _CocoImage]:
    result: dict[int, _CocoImage] = {}
    paths: set[PurePosixPath] = set()
    for item in _object_sequence(value, label="COCO images"):
        if set(item) != {"dataset_id", "file_name", "height", "id", "path", "width"}:
            raise SourceAdapterError("COCO image has an unsupported schema")
        image_id = _exact_int(item["id"], label="COCO image id", minimum=1)
        dataset_id = _exact_int(item["dataset_id"], label="COCO dataset id", minimum=1)
        width = _exact_int(item["width"], label="COCO image width", minimum=1)
        height = _exact_int(item["height"], label="COCO image height", minimum=1)
        raw_path = _source_label(item["path"], label="COCO image path")
        filename = _source_label(item["file_name"], label="COCO image filename")
        if "\\" in raw_path or PureWindowsPath(raw_path).is_absolute():
            raise SourceAdapterError("COCO image path uses an unsupported separator")
        relative = PurePosixPath(raw_path.removeprefix("/"))
        if relative.name != filename or relative.suffix.lower() not in _IMAGE_SUFFIXES:
            raise SourceAdapterError("COCO image path and filename do not agree")
        if image_id in result or relative in paths:
            raise SourceAdapterError("COCO image identities are duplicated")
        paths.add(relative)
        result[image_id] = _CocoImage(
            relative_path=relative,
            dataset_id=dataset_id,
            width=width,
            height=height,
        )
    if not result:
        raise SourceAdapterError("COCO images cannot be empty")
    return result


def coco_source_contexts(annotation_path: Path) -> tuple[CocoSourceContext, ...]:
    """Read exact path-free publisher dataset identifiers from a COCO document."""

    if annotation_path.is_symlink():
        raise SourceAdapterError("COCO annotation cannot be a symbolic link")
    try:
        resolved = annotation_path.resolve(strict=True)
    except OSError as error:
        raise SourceAdapterError("COCO annotation is unavailable") from error
    if not resolved.is_file():
        raise SourceAdapterError("COCO annotation must be a regular file")
    document = _parse_dataset_json(
        _read_bounded(
            resolved,
            maximum_bytes=MAX_SOURCE_ANNOTATION_BYTES,
            label="COCO annotation",
        )
    )
    if not isinstance(document, dict) or set(document) != {
        "annotations",
        "categories",
        "images",
    }:
        raise SourceAdapterError("COCO annotation root has an unsupported schema")
    images = _coco_images(document["images"])

    def publisher_top_level(relative: PurePosixPath) -> str:
        if len(relative.parts) > 2 and relative.parts[0] == "dataset":
            return relative.parts[1]
        return relative.parts[0]

    return tuple(
        sorted(
            (
                CocoSourceContext(
                    source_sample_id=_source_sample_id(record.relative_path),
                    publisher_dataset_id=record.dataset_id,
                    publisher_top_level_sha256=hashlib.sha256(
                        publisher_top_level(record.relative_path).encode("utf-8")
                    ).hexdigest(),
                    publisher_parent_sha256=hashlib.sha256(
                        record.relative_path.parent.as_posix().encode("utf-8")
                    ).hexdigest(),
                )
                for record in images.values()
            ),
            key=lambda item: item.source_sample_id,
        )
    )


def _coco_annotations(
    value: JsonValue,
    *,
    images: Mapping[int, _CocoImage],
    categories: Mapping[int, str],
) -> dict[int, list[Mapping[str, JsonValue]]]:
    result: dict[int, list[Mapping[str, JsonValue]]] = defaultdict(list)
    annotation_ids: set[int] = set()
    expected = {
        "area",
        "bbox",
        "category_id",
        "color",
        "id",
        "image_id",
        "isbbox",
        "iscrowd",
        "metadata",
        "segmentation",
    }
    for item in _object_sequence(value, label="COCO annotations"):
        if set(item) != expected:
            raise SourceAdapterError("COCO annotation has an unsupported schema")
        annotation_id = _exact_int(item["id"], label="COCO annotation id", minimum=1)
        image_id = _exact_int(item["image_id"], label="COCO annotation image id", minimum=1)
        category_id = _exact_int(
            item["category_id"], label="COCO annotation category id", minimum=1
        )
        if annotation_id in annotation_ids:
            raise SourceAdapterError("COCO annotation identities are duplicated")
        if image_id not in images or category_id not in categories:
            raise SourceAdapterError("COCO annotation references an unknown identity")
        if type(item["iscrowd"]) is not bool or type(item["isbbox"]) is not bool:
            raise SourceAdapterError("COCO annotation flags are unsupported")
        if item["metadata"] != {} or not isinstance(item["segmentation"], list):
            raise SourceAdapterError("COCO annotation metadata is unsupported")
        _source_label(item["color"], label="COCO annotation color")
        if _finite_number(item["area"], label="COCO annotation area") < 0.0:
            raise SourceAdapterError("COCO annotation display metadata is invalid")
        annotation_ids.add(annotation_id)
        result[image_id].append(item)
    return result


def _coco_source_annotation(
    item: Mapping[str, JsonValue],
    *,
    categories: Mapping[int, str],
    width: int,
    height: int,
) -> SourceAnnotation:
    annotation_id = cast(int, item["id"])
    category_id = cast(int, item["category_id"])
    raw_box = item["bbox"]
    if not isinstance(raw_box, list) or len(raw_box) != 4:
        raise SourceAdapterError("COCO bounding box requires four values")
    numeric_values: list[float] = []
    for value in raw_box:
        numeric_values.append(_finite_number(value, label="COCO bounding box value"))
    values = cast(tuple[float, float, float, float], tuple(numeric_values))
    try:
        box = SourceBox(coordinate_format=SourceCoordinateFormat.PIXEL_XYWH, values=values)
        box.to_pixel_box(width=width, height=height)
    except (AnnotationConversionError, ValueError) as error:
        raise SourceAdapterError("COCO bounding box is outside the source media") from error
    flags = (SourceAnnotationFlag.CROWD,) if item["iscrowd"] is True else ()
    unsupported_fields = ["segmentation"]
    if item["isbbox"] is False:
        unsupported_fields.append("isbbox")
    return SourceAnnotation(
        source_annotation_id=f"annotation-{annotation_id}",
        source_label=categories[category_id],
        label_quality=SourceLabelQuality.RESOLVED,
        box=box,
        visibility=SourceVisibility.VISIBLE,
        flags=flags,
        unsupported_fields=tuple(unsupported_fields),
    )
