"""Run a development-only, three-seed comparison on frozen validation data."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path
from typing import Any, cast

from PIL import Image
from ultralytics import YOLO  # type: ignore[attr-defined]

from warehouse_vpc.modeling.candidate_comparison import (
    CandidateComparisonError,
    adapt_saved_prediction,
    artifact_binding,
    canonical_document,
    frozen_validation_membership,
    require_frozen_class_order,
    sha256_file,
)

EXPECTED_CHECKPOINTS = (
    (
        "seed-4016001",
        "a982ab1744bf5c6559291406dd46ff4f024cb72b396ee9c4912a394fee223258",
    ),
    (
        "seed-4016002",
        "24df2f78077fc066efd6a253b32b7ae701f96efa508550cb7d23703c432d158c",
    ),
    (
        "seed-4016003",
        "85df01f6c69b86ed061a861ec6fc4be6670b2b966dd11870033ee6d2f29b6c3d",
    ),
)


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset-root", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--checkpoint", type=Path, action="append", required=True)
    parser.add_argument("--device", default="mps")
    parser.add_argument("--batch", type=int, default=8)
    parser.add_argument("--workers", type=int, default=0)
    return parser.parse_args()


def _write_new(path: Path, payload: bytes) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        offset = 0
        while offset < len(payload):
            offset += os.write(descriptor, payload[offset:])
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _metric_values(metrics: object) -> dict[str, float]:
    raw = getattr(metrics, "results_dict", None)
    if not isinstance(raw, dict):
        raise CandidateComparisonError("Ultralytics validation metrics are unavailable")
    return {str(key): float(value) for key, value in sorted(raw.items())}


def _dataset_yaml(dataset_root: Path, output_root: Path) -> Path:
    names = "\n".join(
        f"  {index}: {name}"
        for index, name in enumerate(
            (
                "person",
                "forklift",
                "mobile-industrial-robot",
                "pallet",
                "small-load-carrier",
                "eye-protection",
                "hard-hat",
                "high-visibility-garment",
                "protective-gloves",
                "safety-footwear",
                "cart",
                "ladder",
            )
        )
    )
    payload = (
        f"path: {dataset_root}\n"
        "train: images/train\n"
        "val: images/validation\n"
        "names:\n"
        f"{names}\n"
    ).encode()
    path = output_root / "frozen-dataset.yaml"
    _write_new(path, payload)
    return path


def _adapt_predictions(
    *,
    pairs: tuple[tuple[Path, Path], ...],
    labels_directory: Path,
    destination: Path,
    artifact_id: str,
    artifact_sha256: str,
) -> tuple[int, str]:
    binding = artifact_binding(artifact_id=artifact_id, artifact_sha256=artifact_sha256)
    digest = hashlib.sha256()
    descriptor = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    count = 0
    try:
        for frame_index, (image_path, _label_path) in enumerate(pairs):
            prediction_path = labels_directory / f"{image_path.stem}.txt"
            lines = prediction_path.read_text().splitlines() if prediction_path.exists() else ()
            with Image.open(image_path) as image:
                width, height = image.size
            result = adapt_saved_prediction(
                binding=binding,
                source_asset_sha256=sha256_file(image_path),
                frame_index=frame_index,
                width=width,
                height=height,
                prediction_lines=lines,
            )
            row = result + b"\n"
            offset = 0
            while offset < len(row):
                offset += os.write(descriptor, row[offset:])
            digest.update(row)
            count += 1
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    return count, digest.hexdigest()


def main() -> int:
    args = _arguments()
    checkpoints = tuple(args.checkpoint)
    if len(checkpoints) != len(EXPECTED_CHECKPOINTS):
        raise CandidateComparisonError("exactly three candidate checkpoints are required")
    dataset_root = args.dataset_root.resolve(strict=True)
    output_root = args.output_root
    output_root.mkdir(mode=0o700, parents=True, exist_ok=False)
    pairs, membership_sha256 = frozen_validation_membership(
        dataset_root / "images" / "validation",
        dataset_root / "labels" / "validation",
    )
    if len(pairs) != 3_574:
        raise CandidateComparisonError("frozen validation sample count changed")
    data_yaml = _dataset_yaml(dataset_root, output_root)
    summaries: list[dict[str, Any]] = []

    for checkpoint, (artifact_id, expected_sha256) in zip(
        checkpoints, EXPECTED_CHECKPOINTS, strict=True
    ):
        observed_sha256 = sha256_file(checkpoint)
        if observed_sha256 != expected_sha256:
            raise CandidateComparisonError(f"checkpoint identity changed for {artifact_id}")
        model = YOLO(str(checkpoint))
        require_frozen_class_order(model.names)
        started = time.time()
        metrics = model.val(
            data=str(data_yaml),
            split="val",
            imgsz=640,
            batch=args.batch,
            device=args.device,
            workers=args.workers,
            deterministic=True,
            seed=0,
            conf=0.001,
            iou=0.7,
            max_det=300,
            save_txt=True,
            save_conf=True,
            save_json=False,
            plots=False,
            project=str(output_root / artifact_id),
            name="ultralytics-validation",
            exist_ok=False,
            verbose=True,
        )
        save_dir = Path(str(metrics.save_dir))
        prediction_path = output_root / artifact_id / "warehouse-model-results.jsonl"
        result_count, result_sha256 = _adapt_predictions(
            pairs=pairs,
            labels_directory=save_dir / "labels",
            destination=prediction_path,
            artifact_id=artifact_id,
            artifact_sha256=observed_sha256,
        )
        summary: dict[str, Any] = {
            "artifact_id": artifact_id,
            "artifact_sha256": observed_sha256,
            "checkpoint_byte_size": checkpoint.stat().st_size,
            "development_only": True,
            "elapsed_seconds": round(time.time() - started, 3),
            "metrics": _metric_values(metrics),
            "result_count": result_count,
            "result_sha256": result_sha256,
            "validation_membership_sha256": membership_sha256,
            "validation_samples": len(pairs),
        }
        _write_new(
            output_root / artifact_id / "comparison-summary.json",
            canonical_document(cast(Any, summary)),
        )
        summaries.append(summary)
        print(json.dumps(summary, sort_keys=True), flush=True)

    comparison: dict[str, Any] = {
        "comparison_id": "p4-017-development-only-three-seed-v1",
        "development_only": True,
        "release_qualification": False,
        "validation_membership_sha256": membership_sha256,
        "validation_samples": len(pairs),
        "candidates": summaries,
    }
    _write_new(output_root / "comparison.json", canonical_document(cast(Any, comparison)))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (CandidateComparisonError, OSError, ValueError) as error:
        print(f"candidate comparison failed safely: {error}", file=sys.stderr)
        raise SystemExit(1) from None
