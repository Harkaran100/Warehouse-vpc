"""Evaluate combined recorded spatial output against independently supplied JSONL labels."""
from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from pathlib import Path

from warehouse_vpc.spatial_evaluation import SpatialPrediction, SpatialReference, evaluate_spatial


def evaluate_files(
    reference_file: Path, prediction_file: Path, *, spatial_rule_id: str | None = None,
) -> dict[str, object]:
    """Read a completed combined run and one reference object per JSONL line."""
    references = [SpatialReference.model_validate_json(line)
                  for line in reference_file.read_text(encoding="utf-8").splitlines()
                  if line.strip()]
    records = [json.loads(line) for line in prediction_file.read_text(encoding="utf-8").splitlines()
               if line.strip()]
    if (not records or not all(isinstance(record, dict) for record in records)
            or records[0].get("type") != "run_started" or records[-1].get("type") != "run_completed"):
        raise ValueError("prediction input must be a completed combined analysis run")
    configs = records[0].get("spatial_configurations")
    if configs is not None:
        if not isinstance(configs, list) or not configs:
            raise ValueError("spatial configurations must be a nonempty list")
        if not all(isinstance(config, dict) for config in configs):
            raise ValueError("invalid spatial configuration")
        ids = [config.get("rule_id", "proximity") for config in configs]
        if any(not isinstance(rule_id, str) or not rule_id.strip() for rule_id in ids):
            raise ValueError("spatial rule IDs must be nonempty strings")
        if len(ids) != len(set(ids)):
            raise ValueError("spatial rule IDs must be unique")
        if len(ids) > 1 and spatial_rule_id is None:
            raise ValueError("multiple spatial rules require --spatial-rule-id")
        if spatial_rule_id is not None and spatial_rule_id not in ids:
            raise ValueError("selected spatial rule is not present in the run")
        if spatial_rule_id is None:
            spatial_rule_id = ids[0]
    elif spatial_rule_id is not None:
        raise ValueError("run does not identify a selectable spatial rule")
    predictions = []
    frames = records[1:-1]
    if records[-1].get("frames") != len(frames):
        raise ValueError("completion frame count does not match observations")
    seen_frames: set[int] = set()
    for record in frames:
        if record.get("type") != "frame" or not isinstance(record.get("proximity_observations"), list):
            raise ValueError("invalid combined frame record")
        frame_index = record.get("frame_index")
        if isinstance(frame_index, bool) or not isinstance(frame_index, int) or frame_index < 0 or frame_index in seen_frames:
            raise ValueError("frame indexes must be distinct nonnegative integers")
        seen_frames.add(frame_index)
        for item in record["proximity_observations"]:
            if not isinstance(item, dict):
                raise TypeError("invalid spatial observation")
            if isinstance(configs, list):
                if ("rule_id" in item and item["rule_id"] not in ids) or (
                    len(configs) > 1 and "rule_id" not in item
                ):
                    raise ValueError("spatial observation has an unknown or missing rule ID")
                if len(configs) > 1 and item["rule_id"] != spatial_rule_id:
                    continue
            predictions.append(SpatialPrediction.model_validate({
                "frame_index": frame_index,
                **{key: item[key] for key in ("worker_track_id", "vehicle_track_id", "distance_m",
                                               "vehicle_speed_m_s", "vehicle_direction",
                                               "inside_dynamic_zone")},
            }))
    return {"schema_version": 1, "scope": "supplied reference pairs only",
            "spatial_rule_id": spatial_rule_id,
            **asdict(evaluate_spatial(references, predictions))}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--predictions", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True, help="new JSON report")
    parser.add_argument("--spatial-rule-id", help="required when the run contains multiple spatial rules")
    args = parser.parse_args()
    report = evaluate_files(args.reference, args.predictions, spatial_rule_id=args.spatial_rule_id)
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(report, output, indent=2, allow_nan=False)
        output.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
