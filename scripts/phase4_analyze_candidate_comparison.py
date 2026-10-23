"""Analyze saved three-seed predictions without rerunning model inference."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any, cast

from warehouse_vpc.contracts.canonical import JsonValue, canonical_bytes
from warehouse_vpc.modeling.candidate_analysis import (
    CandidateAnalysisError,
    analyze_frame,
    summarize_frames,
)
from warehouse_vpc.modeling.model_result_adapter import P4_016A_CLASS_ORDER


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--comparison-root", type=Path, required=True)
    parser.add_argument("--dataset-root", type=Path, required=True)
    return parser.parse_args()


def _read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_bytes())
    if not isinstance(value, dict):
        raise CandidateAnalysisError("comparison document is not an object")
    return value


def _write_new(path: Path, value: JsonValue) -> tuple[str, int]:
    payload = canonical_bytes(value) + b"\n"
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        offset = 0
        while offset < len(payload):
            offset += os.write(descriptor, payload[offset:])
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    return hashlib.sha256(payload).hexdigest(), len(payload)


def main() -> int:
    args = _arguments()
    comparison_root = args.comparison_root.resolve(strict=True)
    dataset_root = args.dataset_root.resolve(strict=True)
    comparison = _read_json(comparison_root / "comparison.json")
    candidates = comparison.get("candidates")
    if not isinstance(candidates, list) or len(candidates) != 3:
        raise CandidateAnalysisError("comparison does not contain exactly three candidates")
    image_names = tuple(
        sorted(path.name for path in (dataset_root / "images" / "validation").iterdir())
    )
    if len(image_names) != comparison.get("validation_samples"):
        raise CandidateAnalysisError("comparison validation population changed")

    analyses: list[dict[str, Any]] = []
    for candidate in candidates:
        if not isinstance(candidate, dict) or not isinstance(candidate.get("artifact_id"), str):
            raise CandidateAnalysisError("candidate summary is invalid")
        artifact_id = candidate["artifact_id"]
        prediction_directory = (
            comparison_root / artifact_id / "ultralytics-validation" / "labels"
        )
        frames = []
        for image_name in image_names:
            stem = Path(image_name).stem
            ground_truth = dataset_root / "labels" / "validation" / f"{stem}.txt"
            prediction = prediction_directory / f"{stem}.txt"
            frames.append(
                analyze_frame(
                    ground_truth_lines=ground_truth.read_text().splitlines(),
                    prediction_lines=(
                        prediction.read_text().splitlines() if prediction.exists() else ()
                    ),
                )
            )
        per_class = summarize_frames(frames)
        serialized_exclusions = sum(
            frame.excluded_serialized_zero_area_predictions for frame in frames
        )
        diagnostic_map = sum(
            float(value["ap_0_50_0_95"]) for value in per_class
        ) / len(P4_016A_CLASS_ORDER)
        recorded_metrics = candidate.get("metrics")
        if not isinstance(recorded_metrics, dict):
            raise CandidateAnalysisError("recorded aggregate metrics are unavailable")
        recorded_map = float(recorded_metrics["metrics/mAP50-95(B)"])
        if abs(diagnostic_map - recorded_map) > 0.002:
            raise CandidateAnalysisError(
                "saved predictions do not reproduce aggregate mAP "
                f"({artifact_id}: observed={diagnostic_map:.6f}, recorded={recorded_map:.6f})"
            )
        analyses.append(
            {
                "artifact_id": artifact_id,
                "artifact_sha256": candidate["artifact_sha256"],
                "diagnostic_map_0_50_0_95": diagnostic_map,
                "recorded_map_0_50_0_95": recorded_map,
                "serialized_zero_area_predictions_excluded": serialized_exclusions,
                "per_class": per_class,
            }
        )

    ranking = tuple(
        item["artifact_id"]
        for item in sorted(
            analyses,
            key=lambda item: (-item["diagnostic_map_0_50_0_95"], item["artifact_id"]),
        )
    )
    class_winners = []
    for class_id in P4_016A_CLASS_ORDER:
        values = [
            (
                item["artifact_id"],
                next(
                    row["ap_0_50_0_95"]
                    for row in item["per_class"]
                    if row["class_id"] == class_id
                ),
            )
            for item in analyses
        ]
        winner, value = min(values, key=lambda item: (-item[1], item[0]))
        class_winners.append(
            {"class_id": class_id, "diagnostic_leader": winner, "ap_0_50_0_95": value}
        )

    report: dict[str, Any] = {
        "analysis_id": "p4-017-development-diagnostic-analysis-v1",
        "comparison_id": comparison["comparison_id"],
        "development_only": True,
        "formal_selection_outcome": "INSUFFICIENT_EVIDENCE",
        "candidate_frozen": False,
        "diagnostic_ranking": ranking,
        "diagnostic_leader": ranking[0],
        "selection_metric_required": "validation.minimum-gate-margin",
        "selection_metric_available": False,
        "missing_selection_evidence": (
            "complete-critical-slice-denominators",
            "qualified-comparable-baseline",
            "required-native-repeatability",
        ),
        "validation_membership_sha256": comparison["validation_membership_sha256"],
        "candidates": analyses,
        "class_winners": class_winners,
    }
    canonical_report = cast(JsonValue, json.loads(json.dumps(report, allow_nan=False)))
    digest, byte_size = _write_new(
        comparison_root / "diagnostic-analysis.json", canonical_report
    )
    print(
        json.dumps(
            {
                "analysis_sha256": digest,
                "analysis_byte_size": byte_size,
                "formal_selection_outcome": report["formal_selection_outcome"],
                "diagnostic_ranking": ranking,
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (CandidateAnalysisError, OSError, ValueError) as error:
        print(f"candidate analysis failed safely: {error}", file=sys.stderr)
        raise SystemExit(1) from None
