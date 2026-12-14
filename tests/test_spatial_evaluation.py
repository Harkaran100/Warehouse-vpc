import pytest

from warehouse_vpc.spatial_evaluation import SpatialPrediction, SpatialReference, evaluate_spatial


def pair(frame: int, **changes: object) -> dict[str, object]:
    return {"frame_index": frame, "worker_track_id": 1, "vehicle_track_id": 2,
            "distance_m": 2.0, "vehicle_speed_m_s": 1.0,
            "vehicle_direction": (1.0, 0.0), "inside_dynamic_zone": True, **changes}


def test_evaluation_reports_errors_missing_and_false_negatives() -> None:
    refs = [SpatialReference(**pair(0)), SpatialReference(**pair(1)), SpatialReference(**pair(2))]
    predictions = [SpatialPrediction(**pair(0, distance_m=2.5, vehicle_speed_m_s=2.0,
                                            vehicle_direction=(0.0, 1.0), inside_dynamic_zone=False)),
                   SpatialPrediction(**pair(1, vehicle_direction=None)),
                   SpatialPrediction(**pair(3))]
    result = evaluate_spatial(refs, predictions)
    assert (result.matched_pairs, result.missing_pairs, result.unmatched_predictions) == (2, 1, 1)
    assert result.distance_mae_m == pytest.approx(0.25)
    assert result.speed_mae_m_s == pytest.approx(0.5)
    assert result.direction_mean_error_deg == pytest.approx(90)
    assert result.direction_missing == 1
    assert (result.zone_true_positive, result.zone_false_negative) == (1, 1)


def test_empty_and_invalid_inputs_are_not_reported_as_perfect() -> None:
    result = evaluate_spatial([], [])
    assert result.distance_mae_m is None
    with pytest.raises(ValueError):
        SpatialReference(**pair(0, vehicle_direction=(0.0, 0.0)))
    with pytest.raises(ValueError):
        evaluate_spatial([SpatialReference(**pair(0)), SpatialReference(**pair(0))], [])


def test_distance_scored_when_motion_and_zone_are_unknown() -> None:
    reference = SpatialReference(**pair(0))
    prediction = SpatialPrediction(**pair(0, distance_m=2.5, vehicle_speed_m_s=None,
                                          vehicle_direction=None, inside_dynamic_zone=None))
    result = evaluate_spatial([reference], [prediction])
    assert result.matched_pairs == 1 and result.missing_pairs == 0
    assert result.distance_mae_m == pytest.approx(0.5)
    assert result.speed_mae_m_s is None and result.speed_missing == 1
    assert result.direction_missing == 1 and result.zone_unscored == 1
