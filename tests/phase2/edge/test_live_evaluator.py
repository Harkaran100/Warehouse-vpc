"""P2-028 tests for the confirmation-bound live evaluator."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from tests.phase2.edge.test_live_execution import _bundle
from warehouse_vpc.common.types import BoundingBox, TrackedDetection
from warehouse_vpc.edge.live_evaluator import ConfirmedLiveShadowEvaluator
from warehouse_vpc.vpd.model import EventOutcome, ProcedureMode

_NOW = datetime(2026, 8, 26, tzinfo=UTC)


def _detection(
    timestamp: float,
    *,
    track_id: int = 7,
    label: str = "person",
    inside: bool = True,
) -> TrackedDetection:
    box = (
        BoundingBox(x1=200, y1=100, x2=300, y2=200)
        if inside
        else BoundingBox(x1=1_000, y1=800, x2=1_100, y2=900)
    )
    return TrackedDetection(
        label=label,
        confidence=0.9,
        box=box,
        frame_index=int(timestamp * 10),
        timestamp_s=timestamp,
        track_id=track_id,
    )


def test_emits_exact_confirmed_shadow_candidate_at_threshold() -> None:
    bundle = _bundle()
    evaluator = ConfirmedLiveShadowEvaluator(bundle)

    assert evaluator.evaluate([_detection(0)], 0, _NOW) == []
    assert evaluator.evaluate([_detection(1)], 1, _NOW) == []
    assert evaluator.evaluate([_detection(2)], 2, _NOW) == []
    assert evaluator.evaluate([_detection(2.999)], 2.999, _NOW) == []
    candidates = evaluator.evaluate([_detection(3)], 3, _NOW)

    assert len(candidates) == 1
    candidate = candidates[0]
    semantic = bundle.semantic_configuration
    assert candidate.procedure_id == semantic.procedure.procedure_id
    assert candidate.procedure_hash == semantic.procedure.content_hash
    assert candidate.location_profile_hash == semantic.location_profile.content_hash
    assert candidate.zone_id == "dock-zone"
    assert candidate.track_id == 7
    assert candidate.entry_timestamp_s == 0
    assert candidate.violation_timestamp_s == 3
    assert candidate.rule_text == bundle.threshold_policy_content.rule_text
    assert candidate.severity == bundle.threshold_policy_content.severity
    assert candidate.mode is ProcedureMode.SHADOW
    assert candidate.outcome is EventOutcome.VIOLATED
    assert evaluator.evaluate([_detection(4)], 4, _NOW) == []


def test_ignores_non_person_untracked_and_outside_detections() -> None:
    evaluator = ConfirmedLiveShadowEvaluator(_bundle())

    ignored = [
        _detection(0, label="forklift"),
        _detection(0, track_id=-1),
        _detection(0, inside=False),
    ]
    assert evaluator.evaluate(ignored, 0, _NOW) == []
    assert evaluator.evaluate(ignored, 4, _NOW) == []


def test_reappearance_after_gap_starts_a_new_presence_window() -> None:
    evaluator = ConfirmedLiveShadowEvaluator(_bundle())

    assert evaluator.evaluate([_detection(0)], 0, _NOW) == []
    assert evaluator.evaluate([], 1.001, _NOW) == []
    assert evaluator.evaluate([_detection(1.1)], 1.1, _NOW) == []
    assert evaluator.evaluate([_detection(2.1)], 2.1, _NOW) == []
    assert evaluator.evaluate([_detection(3.1)], 3.1, _NOW) == []
    assert evaluator.evaluate([_detection(4.099)], 4.099, _NOW) == []
    assert len(evaluator.evaluate([_detection(4.101)], 4.101, _NOW)) == 1


def test_reset_and_backwards_timestamp_fail_closed() -> None:
    evaluator = ConfirmedLiveShadowEvaluator(_bundle())
    evaluator.evaluate([_detection(2)], 2, _NOW)

    with pytest.raises(ValueError, match="must not move backwards"):
        evaluator.evaluate([_detection(1)], 1, _NOW)

    evaluator.reset()
    assert evaluator.evaluate([_detection(1)], 1, _NOW) == []
