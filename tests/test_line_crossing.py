"""Development line crossing uses finite geometry and conservative gaps."""
import pytest

from warehouse_vpc.line_crossing import CrossingDirection, LineCrossingEvaluator


def test_directions_dead_band_and_independent_tracks() -> None:
    crossing = LineCrossingEvaluator((0, 0), (10, 0), dead_band=1)
    assert crossing.update(1, 0, (5, -2)) is None
    assert crossing.update(2, 0, (5, 2)) is None
    assert crossing.update(1, 0.2, (5, 0.5)) is None
    result = crossing.update(1, 0.4, (5, 2))
    assert result is not None
    assert result.direction == CrossingDirection.NEGATIVE_TO_POSITIVE
    assert result.point == pytest.approx((5, 0))
    reverse = crossing.update(2, 0.4, (5, -2))
    assert reverse is not None and reverse.direction == CrossingDirection.POSITIVE_TO_NEGATIVE


def test_crossing_beyond_endpoint_is_ignored() -> None:
    crossing = LineCrossingEvaluator((0, 0), (10, 0), dead_band=0)
    crossing.update(1, 0, (11, -1))
    assert crossing.update(1, 0.1, (11, 1)) is None


def test_path_around_endpoint_does_not_create_chord_crossing() -> None:
    crossing = LineCrossingEvaluator((0, 0), (10, 0), dead_band=1)
    assert crossing.update(1, 0, (0, -2)) is None
    assert crossing.update(1, 0.2, (20, 0)) is None
    assert crossing.update(1, 0.4, (5, 2)) is None


def test_path_crossing_line_in_dead_band_uses_actual_intersection() -> None:
    crossing = LineCrossingEvaluator((0, 0), (10, 0), dead_band=1)
    assert crossing.update(1, 0, (0, -2)) is None
    assert crossing.update(1, 0.2, (8, 0)) is None
    result = crossing.update(1, 0.4, (15, 2))
    assert result is not None
    assert result.point == pytest.approx((8, 0))


def test_movement_along_line_is_ambiguous() -> None:
    crossing = LineCrossingEvaluator((0, 0), (10, 0), dead_band=1)
    crossing.update(1, 0, (2, -2))
    crossing.update(1, 0.2, (2, 0))
    crossing.update(1, 0.4, (8, 0))
    assert crossing.update(1, 0.6, (8, 2)) is None


def test_repeated_crossings_at_same_point_are_ambiguous() -> None:
    crossing = LineCrossingEvaluator((0, 0), (10, 0), dead_band=1)
    crossing.update(1, 0, (5, -2))
    crossing.update(1, 0.2, (5, 0.5))
    crossing.update(1, 0.4, (5, -0.5))
    assert crossing.update(1, 0.6, (5, 2)) is None


def test_gap_reset_and_session_reset() -> None:
    crossing = LineCrossingEvaluator((0, 0), (10, 0), max_gap_s=1)
    crossing.update(1, 0, (5, -2))
    assert crossing.update(1, 2, (5, 2)) is None
    crossing.reset()
    assert crossing.update(1, 0, (5, -2)) is None
    crossing.forget_stale(2)
    assert crossing.update(1, 2, (5, 2)) is None


def test_rejects_invalid_input_and_out_of_order_timestamps() -> None:
    with pytest.raises(ValueError):
        LineCrossingEvaluator((0, 0), (0, 0))
    crossing = LineCrossingEvaluator((0, 0), (10, 0))
    with pytest.raises(ValueError):
        crossing.update(-1, 0, (5, 1))
    with pytest.raises(ValueError):
        crossing.update(1, 0, (float("nan"), 1))
    crossing.update(1, 1, (5, 1))
    with pytest.raises(ValueError):
        crossing.update(1, 1, (5, -1))
