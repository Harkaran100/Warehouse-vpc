import json

import pytest

from scripts.evaluate_spatial import evaluate_files


def test_reads_completed_run_and_scores_observations(tmp_path) -> None:
    reference = tmp_path / "reference.jsonl"
    output = tmp_path / "combined.jsonl"
    truth = {"frame_index": 4, "worker_track_id": 1, "vehicle_track_id": 2,
             "distance_m": 3.0, "vehicle_speed_m_s": 2.0,
             "vehicle_direction": [1, 0], "inside_dynamic_zone": True}
    reference.write_text(json.dumps(truth) + "\n")
    observation = {**truth, "distance_m": 2.5, "timestamp_s": 0.2}
    del observation["frame_index"]
    records = [{"type": "run_started"}, {"type": "frame", "frame_index": 4,
               "proximity_observations": [observation]}, {"type": "run_completed", "frames": 1}]
    output.write_text("\n".join(json.dumps(r) for r in records) + "\n")
    report = evaluate_files(reference, output)
    assert report["matched_pairs"] == 1
    assert report["distance_mae_m"] == pytest.approx(0.5)
    output.write_text("\n".join(json.dumps(r) for r in records[:-1]))
    with pytest.raises(ValueError, match="completed"):
        evaluate_files(reference, output)


def test_multiple_spatial_rules_require_selection(tmp_path) -> None:
    reference, output = tmp_path / "ref.jsonl", tmp_path / "out.jsonl"
    item = {"worker_track_id": 1, "vehicle_track_id": 2, "distance_m": 1,
            "vehicle_speed_m_s": 1, "vehicle_direction": [1, 0], "inside_dynamic_zone": True}
    reference.write_text(json.dumps({"frame_index": 0, **item}) + "\n")
    records = [{"type": "run_started", "spatial_configurations": [{"rule_id": "a"}, {"rule_id": "b"}]},
               {"type": "frame", "frame_index": 0, "proximity_observations": [
                   {**item, "rule_id": "a"}, {**item, "rule_id": "b", "distance_m": 3}]},
               {"type": "run_completed", "frames": 1}]
    output.write_text("\n".join(json.dumps(r) for r in records))
    with pytest.raises(ValueError, match="multiple spatial"):
        evaluate_files(reference, output)
    assert evaluate_files(reference, output, spatial_rule_id="b")["distance_mae_m"] == 2
    with pytest.raises(ValueError, match="not present"):
        evaluate_files(reference, output, spatial_rule_id="c")
    records[1]["proximity_observations"][0].pop("rule_id")
    output.write_text("\n".join(json.dumps(r) for r in records))
    with pytest.raises(ValueError, match="unknown or missing"):
        evaluate_files(reference, output, spatial_rule_id="b")


def test_single_rule_accepts_legacy_untagged_but_rejects_wrong_tag(tmp_path) -> None:
    reference, output = tmp_path / "ref.jsonl", tmp_path / "out.jsonl"
    item = {"worker_track_id": 1, "vehicle_track_id": 2, "distance_m": 1,
            "vehicle_speed_m_s": 1, "vehicle_direction": [1, 0], "inside_dynamic_zone": True}
    reference.write_text(json.dumps({"frame_index": 0, **item}) + "\n")
    records = [{"type": "run_started", "spatial_configurations": [{"rule_id": "a"}]},
               {"type": "frame", "frame_index": 0, "proximity_observations": [item]},
               {"type": "run_completed", "frames": 1}]
    output.write_text("\n".join(json.dumps(r) for r in records))
    assert evaluate_files(reference, output)["matched_pairs"] == 1
    item["rule_id"] = "wrong"
    output.write_text("\n".join(json.dumps(r) for r in records))
    with pytest.raises(ValueError, match="unknown or missing"):
        evaluate_files(reference, output)
