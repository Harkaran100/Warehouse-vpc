from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from warehouse_vpc.modeling.candidate_comparison import (
    CandidateComparisonError,
    adapt_saved_prediction,
    artifact_binding,
    frozen_validation_membership,
    parse_yolo_prediction_lines,
    require_frozen_class_order,
)
from warehouse_vpc.modeling.contracts import TaskResultStatus, WarehouseModelResultV1
from warehouse_vpc.modeling.model_result_adapter import P4_016A_CLASS_ORDER


def test_frozen_membership_is_content_bound_and_order_independent(tmp_path: Path) -> None:
    images = tmp_path / "images"
    labels = tmp_path / "labels"
    images.mkdir()
    labels.mkdir()
    (images / "b.jpg").write_bytes(b"b")
    (images / "a.jpg").write_bytes(b"a")
    (labels / "a.txt").write_bytes(b"label-a")
    (labels / "b.txt").write_bytes(b"label-b")

    pairs, digest = frozen_validation_membership(images, labels)

    assert tuple(image.name for image, _ in pairs) == ("a.jpg", "b.jpg")
    assert len(digest) == 64
    (labels / "a.txt").write_bytes(b"changed")
    assert frozen_validation_membership(images, labels)[1] != digest


def test_frozen_membership_rejects_unpaired_data(tmp_path: Path) -> None:
    images = tmp_path / "images"
    labels = tmp_path / "labels"
    images.mkdir()
    labels.mkdir()
    (images / "a.jpg").write_bytes(b"a")

    with pytest.raises(CandidateComparisonError, match="pair exactly"):
        frozen_validation_membership(images, labels)


def test_class_order_must_match_exactly() -> None:
    require_frozen_class_order(dict(enumerate(P4_016A_CLASS_ORDER)))
    with pytest.raises(CandidateComparisonError, match="changed"):
        require_frozen_class_order(tuple(reversed(P4_016A_CLASS_ORDER)))


def test_prediction_parser_filters_and_converts_to_pixels() -> None:
    detections = parse_yolo_prediction_lines(
        ("0 0.5 0.5 0.4 0.2 0.9", "1 0.5 0.5 0.1 0.1 0.1"),
        width=100,
        height=200,
        minimum_confidence=0.25,
    )

    assert len(detections) == 1
    assert detections[0].box.model_dump() == {
        "x1": 30.0,
        "y1": 80.0,
        "x2": 70.0,
        "y2": 120.0,
    }


@pytest.mark.parametrize("row", ["0 0.5", "x 0 0 1 1 1", "12 0.5 0.5 0.1 0.1 0.9"])
def test_prediction_parser_rejects_malformed_rows(row: str) -> None:
    with pytest.raises(CandidateComparisonError):
        parse_yolo_prediction_lines(
            (row,), width=100, height=100, minimum_confidence=0.25
        )


def test_saved_prediction_passes_through_exact_adapter() -> None:
    artifact_sha256 = hashlib.sha256(b"checkpoint").hexdigest()
    payload = adapt_saved_prediction(
        binding=artifact_binding(
            artifact_id="seed-4016001", artifact_sha256=artifact_sha256
        ),
        source_asset_sha256=hashlib.sha256(b"image").hexdigest(),
        frame_index=7,
        width=100,
        height=200,
        prediction_lines=("0 0.5 0.5 0.4 0.2 0.9",),
    )
    result = WarehouseModelResultV1.from_json(payload)

    assert result.artifact.artifact_sha256 == artifact_sha256
    assert len(result.observations) == 1
    assert result.observations[0].label.source_label == "person"
    assert result.task_results[0].status is TaskResultStatus.PRODUCED
