from __future__ import annotations

import pytest

from warehouse_vpc.modeling.candidate_analysis import (
    CandidateAnalysisError,
    analyze_frame,
    summarize_frames,
)


def test_exact_prediction_produces_perfect_class_metrics() -> None:
    frame = analyze_frame(
        ground_truth_lines=("0 0.5 0.5 0.2 0.2",),
        prediction_lines=("0 0.5 0.5 0.2 0.2 0.9",),
    )
    person = summarize_frames((frame,))[0]

    assert person["class_id"] == "person"
    assert person["ground_truth_objects"] == 1
    assert person["precision_at_0_25_iou_0_50"] == 1.0
    assert person["recall_at_0_25_iou_0_50"] == 1.0
    assert person["ap_0_50"] == pytest.approx(0.995)
    assert person["ap_0_50_0_95"] == pytest.approx(0.995)


def test_wrong_class_does_not_match() -> None:
    frame = analyze_frame(
        ground_truth_lines=("0 0.5 0.5 0.2 0.2",),
        prediction_lines=("1 0.5 0.5 0.2 0.2 0.9",),
    )
    person, forklift = summarize_frames((frame,))[:2]

    assert person["recall_at_0_25_iou_0_50"] == 0.0
    assert forklift["precision_at_0_25_iou_0_50"] == 0.0


def test_one_prediction_can_match_only_one_target() -> None:
    frame = analyze_frame(
        ground_truth_lines=("0 0.5 0.5 0.2 0.2", "0 0.5 0.5 0.2 0.2"),
        prediction_lines=("0 0.5 0.5 0.2 0.2 0.9",),
    )
    person = summarize_frames((frame,))[0]

    assert person["precision_at_0_25_iou_0_50"] == 1.0
    assert person["recall_at_0_25_iou_0_50"] == 0.5


def test_serialized_zero_area_prediction_is_counted_and_excluded() -> None:
    frame = analyze_frame(
        ground_truth_lines=("0 0.5 0.5 0.2 0.2",),
        prediction_lines=("0 0.5 0.5 0 0.2 0.9",),
    )

    assert frame.excluded_serialized_zero_area_predictions == 1
    assert len(frame.prediction_classes) == 0


@pytest.mark.parametrize("row", ["0 0.5", "x 0 0 1 1", "12 0.5 0.5 0.2 0.2"])
def test_invalid_rows_fail_closed(row: str) -> None:
    with pytest.raises(CandidateAnalysisError):
        analyze_frame(ground_truth_lines=(row,), prediction_lines=())
