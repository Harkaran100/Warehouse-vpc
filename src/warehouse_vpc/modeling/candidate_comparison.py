"""Deterministic helpers for development-only P4-017 candidate comparison."""

from __future__ import annotations

import hashlib
import math
from collections.abc import Iterable
from pathlib import Path

from warehouse_vpc.contracts.canonical import JsonValue, canonical_bytes
from warehouse_vpc.modeling.contracts import ArtifactReference, FrameReference, PixelBox
from warehouse_vpc.modeling.model_result_adapter import (
    P4_016A_CLASS_ORDER,
    P4_016A_PIPELINE_ID,
    P4_016A_PIPELINE_VERSION,
    CandidateAdapterBindingV1,
    CandidateFrameDetectionsV1,
    RawCandidateDetectionV1,
    adapt_candidate_frame,
)


class CandidateComparisonError(ValueError):
    """Candidate comparison input is unsafe, ambiguous, or incompatible."""


def sha256_file(path: Path) -> str:
    """Hash a regular file without loading it into memory."""

    if not path.is_file() or path.is_symlink():
        raise CandidateComparisonError("candidate comparison file is unavailable")
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def frozen_validation_membership(
    image_directory: Path, label_directory: Path
) -> tuple[tuple[tuple[Path, Path], ...], str]:
    """Return exact image/label pairs and a content-bound membership digest."""

    image_paths = tuple(
        sorted(
            (
                path
                for path in image_directory.iterdir()
                if path.is_file() and not path.is_symlink()
            ),
            key=lambda path: path.name,
        )
    )
    label_paths = tuple(
        sorted(
            (
                path
                for path in label_directory.iterdir()
                if path.is_file() and not path.is_symlink()
            ),
            key=lambda path: path.name,
        )
    )
    labels_by_stem = {path.stem: path for path in label_paths}
    if len(labels_by_stem) != len(label_paths):
        raise CandidateComparisonError("validation label stems are ambiguous")
    if not image_paths or {path.stem for path in image_paths} != set(labels_by_stem):
        raise CandidateComparisonError("validation images and labels do not pair exactly")

    pairs = tuple((image, labels_by_stem[image.stem]) for image in image_paths)
    digest = hashlib.sha256()
    for image, label in pairs:
        for role, path in ((b"image", image), (b"label", label)):
            name = path.name.encode("utf-8")
            digest.update(role + b"\0" + name + b"\0")
            digest.update(bytes.fromhex(sha256_file(path)))
    return pairs, digest.hexdigest()


def require_frozen_class_order(names: object) -> None:
    """Accept only the exact P4-016 class-index mapping."""

    if isinstance(names, dict):
        try:
            observed = tuple(str(names[index]) for index in range(len(names)))
        except (KeyError, TypeError) as error:
            raise CandidateComparisonError("candidate class mapping is not contiguous") from error
    elif isinstance(names, list | tuple):
        observed = tuple(str(value) for value in names)
    else:
        raise CandidateComparisonError("candidate class mapping is unavailable")
    if observed != P4_016A_CLASS_ORDER:
        raise CandidateComparisonError("candidate class mapping changed")


def artifact_binding(*, artifact_id: str, artifact_sha256: str) -> CandidateAdapterBindingV1:
    return CandidateAdapterBindingV1(
        artifact=ArtifactReference(
            artifact_id=artifact_id,
            artifact_sha256=artifact_sha256,
            pipeline_id=P4_016A_PIPELINE_ID,
            pipeline_version=P4_016A_PIPELINE_VERSION,
        ),
        source_class_order=P4_016A_CLASS_ORDER,
    )


def parse_yolo_prediction_lines(
    lines: Iterable[str],
    *,
    width: int,
    height: int,
    minimum_confidence: float,
) -> tuple[RawCandidateDetectionV1, ...]:
    """Parse Ultralytics ``save_txt`` rows into original-pixel detections."""

    detections: list[RawCandidateDetectionV1] = []
    for line in lines:
        fields = line.split()
        if len(fields) != 6:
            raise CandidateComparisonError("candidate prediction row has an invalid shape")
        try:
            class_value, center_x, center_y, box_width, box_height, confidence = map(
                float, fields
            )
        except ValueError as error:
            raise CandidateComparisonError("candidate prediction row is not numeric") from error
        values = (class_value, center_x, center_y, box_width, box_height, confidence)
        if not all(math.isfinite(value) for value in values):
            raise CandidateComparisonError("candidate prediction row is not finite")
        class_index = int(class_value)
        if class_value != class_index or not 0 <= class_index < len(P4_016A_CLASS_ORDER):
            raise CandidateComparisonError("candidate prediction class is invalid")
        if not 0.0 <= confidence <= 1.0:
            raise CandidateComparisonError("candidate prediction confidence is invalid")
        if confidence < minimum_confidence:
            continue
        x1 = max(0.0, (center_x - box_width / 2.0) * width)
        y1 = max(0.0, (center_y - box_height / 2.0) * height)
        x2 = min(float(width), (center_x + box_width / 2.0) * width)
        y2 = min(float(height), (center_y + box_height / 2.0) * height)
        if x2 <= x1 or y2 <= y1:
            raise CandidateComparisonError("candidate prediction box is empty")
        detections.append(
            RawCandidateDetectionV1(
                source_class_index=class_index,
                source_label=P4_016A_CLASS_ORDER[class_index],
                score=confidence,
                box=PixelBox(x1=x1, y1=y1, x2=x2, y2=y2),
            )
        )
    return tuple(detections)


def adapt_saved_prediction(
    *,
    binding: CandidateAdapterBindingV1,
    source_asset_sha256: str,
    frame_index: int,
    width: int,
    height: int,
    prediction_lines: Iterable[str],
) -> bytes:
    """Convert one saved YOLO prediction to canonical model-result bytes."""

    candidate = CandidateFrameDetectionsV1(
        artifact_id=binding.artifact.artifact_id,
        artifact_sha256=binding.artifact.artifact_sha256,
        frame=FrameReference(
            source_asset_sha256=source_asset_sha256,
            sequence_id="frozen-validation",
            frame_index=frame_index,
            timestamp_ms=frame_index,
            width=width,
            height=height,
        ),
        detections=parse_yolo_prediction_lines(
            prediction_lines,
            width=width,
            height=height,
            minimum_confidence=binding.resolved_confidence_threshold,
        ),
    )
    result = adapt_candidate_frame(binding=binding, candidate=candidate)
    return canonical_bytes(result.model_dump(mode="json"))


def canonical_document(value: JsonValue) -> bytes:
    """Serialize one bounded comparison document canonically with a newline."""

    return canonical_bytes(value) + b"\n"


__all__ = [
    "CandidateComparisonError",
    "adapt_saved_prediction",
    "artifact_binding",
    "canonical_document",
    "frozen_validation_membership",
    "parse_yolo_prediction_lines",
    "require_frozen_class_order",
    "sha256_file",
]
