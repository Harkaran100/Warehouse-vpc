"""Select and visually smoke-test the provisional P4-017 development model."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from collections import Counter
from pathlib import Path
from typing import Any, cast

from ultralytics import YOLO  # type: ignore[attr-defined]
from ultralytics.engine.results import Results

from warehouse_vpc.contracts.canonical import JsonValue, canonical_bytes
from warehouse_vpc.modeling.candidate_comparison import (
    CandidateComparisonError,
    artifact_binding,
    require_frozen_class_order,
    sha256_file,
)
from warehouse_vpc.modeling.contracts import FrameReference, PixelBox
from warehouse_vpc.modeling.model_result_adapter import (
    P4_016A_CLASS_ORDER,
    CandidateFrameDetectionsV1,
    RawCandidateDetectionV1,
    adapt_candidate_frame,
)

SELECTED_ARTIFACT_ID = "seed-4016003"
SELECTED_ARTIFACT_SHA256 = (
    "85df01f6c69b86ed061a861ec6fc4be6670b2b966dd11870033ee6d2f29b6c3d"
)


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--comparison-root", type=Path, required=True)
    parser.add_argument("--dataset-root", type=Path, required=True)
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--repository-commit", required=True)
    parser.add_argument("--device", default="mps")
    return parser.parse_args()


def _json_object(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_bytes())
    if not isinstance(value, dict):
        raise CandidateComparisonError("selection input is not a JSON object")
    return value


def _write_new(path: Path, value: JsonValue) -> tuple[str, int]:
    payload = canonical_bytes(value) + b"\n"
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        offset = 0
        while offset < len(payload):
            offset += os.write(descriptor, payload[offset:])
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    return hashlib.sha256(payload).hexdigest(), len(payload)


def _tensor_list(value: Any) -> list[Any]:
    return cast(Any, value).cpu().tolist()


def select_representative_images(dataset_root: Path) -> tuple[Path, ...]:
    """Choose one deterministic, preferably unique validation image per class."""

    labels = tuple(sorted((dataset_root / "labels" / "validation").glob("*.txt")))
    images_by_stem = {
        path.stem: path for path in (dataset_root / "images" / "validation").iterdir()
    }
    selected: list[Path] = []
    used: set[str] = set()
    for class_index in range(len(P4_016A_CLASS_ORDER)):
        candidates = tuple(
            path
            for path in labels
            if any(
                int(line.split()[0]) == class_index
                for line in path.read_text().splitlines()
                if line.split()
            )
        )
        if not candidates:
            raise CandidateComparisonError("a representative class sample is unavailable")
        chosen = next((path for path in candidates if path.stem not in used), candidates[0])
        image = images_by_stem.get(chosen.stem)
        if image is None:
            raise CandidateComparisonError("representative image and label do not pair")
        selected.append(image)
        used.add(chosen.stem)
    return tuple(selected)


def _adapt_result(
    result: Results, *, binding: Any, frame_index: int, source_sha256: str
) -> bytes:
    height, width = result.orig_shape
    detections = []
    if result.boxes is not None:
        for coordinates, class_value, confidence in zip(
            _tensor_list(result.boxes.xyxy),
            _tensor_list(result.boxes.cls),
            _tensor_list(result.boxes.conf),
            strict=True,
        ):
            class_index = int(class_value)
            detections.append(
                RawCandidateDetectionV1(
                    source_class_index=class_index,
                    source_label=P4_016A_CLASS_ORDER[class_index],
                    score=float(confidence),
                    box=PixelBox(
                        x1=max(0.0, float(coordinates[0])),
                        y1=max(0.0, float(coordinates[1])),
                        x2=min(float(width), float(coordinates[2])),
                        y2=min(float(height), float(coordinates[3])),
                    ),
                )
            )
    candidate = CandidateFrameDetectionsV1(
        artifact_id=binding.artifact.artifact_id,
        artifact_sha256=binding.artifact.artifact_sha256,
        frame=FrameReference(
            source_asset_sha256=source_sha256,
            sequence_id="provisional-smoke",
            frame_index=frame_index,
            timestamp_ms=frame_index,
            width=width,
            height=height,
        ),
        detections=tuple(detections),
    )
    adapted = adapt_candidate_frame(binding=binding, candidate=candidate)
    return cast(bytes, canonical_bytes(cast(JsonValue, adapted.model_dump(mode="json"))))


def main() -> int:
    args = _arguments()
    if (
        len(args.repository_commit) != 40
        or any(character not in "0123456789abcdef" for character in args.repository_commit)
    ):
        raise CandidateComparisonError("repository commit is invalid")
    comparison_root = args.comparison_root.resolve(strict=True)
    dataset_root = args.dataset_root.resolve(strict=True)
    checkpoint = args.checkpoint.resolve(strict=True)
    comparison_path = comparison_root / "comparison.json"
    analysis_path = comparison_root / "diagnostic-analysis.json"
    comparison = _json_object(comparison_path)
    analysis = _json_object(analysis_path)
    if (
        analysis.get("diagnostic_leader") != SELECTED_ARTIFACT_ID
        or analysis.get("formal_selection_outcome") != "INSUFFICIENT_EVIDENCE"
        or analysis.get("candidate_frozen") is not False
        or sha256_file(checkpoint) != SELECTED_ARTIFACT_SHA256
    ):
        raise CandidateComparisonError("provisional selection evidence changed")

    model = YOLO(str(checkpoint))
    require_frozen_class_order(model.names)
    sources = select_representative_images(dataset_root)
    smoke_root = comparison_root / "selected-seed-4016003-smoke"
    results = cast(
        list[Results],
        model.predict(
            source=[str(path) for path in sources],
            device=args.device,
            conf=0.25,
            imgsz=640,
            deterministic=True,
            seed=0,
            save=False,
            verbose=True,
        ),
    )
    if len(results) != len(sources):
        raise CandidateComparisonError("provisional smoke result count changed")
    visual_root = smoke_root / "annotated"
    visual_root.mkdir(mode=0o700, parents=True, exist_ok=False)
    binding = artifact_binding(
        artifact_id=SELECTED_ARTIFACT_ID,
        artifact_sha256=SELECTED_ARTIFACT_SHA256,
    )
    result_digest = hashlib.sha256()
    counts: Counter[str] = Counter()
    result_rows = []
    for index, (source, result) in enumerate(zip(sources, results, strict=True)):
        result.save(filename=str(visual_root / source.name))
        if result.boxes is not None:
            counts.update(
                P4_016A_CLASS_ORDER[int(value)]
                for value in _tensor_list(result.boxes.cls)
            )
        row = _adapt_result(
            result,
            binding=binding,
            frame_index=index,
            source_sha256=sha256_file(source),
        )
        result_rows.append(row)
        result_digest.update(row + b"\n")
    _write_new(
        smoke_root / "smoke-results.json",
        cast(
            JsonValue,
            {
                "schema_version": 1,
                "smoke_id": "p4-017-selected-candidate-visual-smoke-v1",
                "artifact_id": SELECTED_ARTIFACT_ID,
                "artifact_sha256": SELECTED_ARTIFACT_SHA256,
                "development_only": True,
                "repository_commit": args.repository_commit,
                "representative_images": [path.name for path in sources],
                "result_count": len(result_rows),
                "result_sha256": result_digest.hexdigest(),
                "detections_by_class": dict(sorted(counts.items())),
                "small_load_carrier_reliable": False,
            },
        ),
    )
    selection: dict[str, Any] = {
        "schema_version": 1,
        "selection_id": "p4-017-provisional-development-selection-v1",
        "artifact_id": SELECTED_ARTIFACT_ID,
        "artifact_sha256": SELECTED_ARTIFACT_SHA256,
        "checkpoint_byte_size": checkpoint.stat().st_size,
        "repository_commit": args.repository_commit,
        "comparison_sha256": sha256_file(comparison_path),
        "diagnostic_analysis_sha256": sha256_file(analysis_path),
        "validation_membership_sha256": comparison["validation_membership_sha256"],
        "status": "PROVISIONAL_DEVELOPMENT",
        "basis": "highest-development-diagnostic-map",
        "formal_gate_outcome": "INSUFFICIENT_EVIDENCE",
        "release_qualified": False,
        "deployment_authorized": False,
        "known_unreliable_classes": ["small-load-carrier"],
        "smoke_result_sha256": sha256_file(smoke_root / "smoke-results.json"),
    }
    digest, byte_size = _write_new(
        comparison_root / "provisional-selection.json", cast(JsonValue, selection)
    )
    print(
        json.dumps(
            {
                "selection_sha256": digest,
                "selection_byte_size": byte_size,
                "selected_artifact_id": SELECTED_ARTIFACT_ID,
                "representative_images": len(sources),
                "detections": sum(counts.values()),
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (CandidateComparisonError, OSError, ValueError) as error:
        print(f"provisional candidate verification failed safely: {error}", file=sys.stderr)
        raise SystemExit(1) from None
