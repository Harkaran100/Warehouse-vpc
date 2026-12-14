"""Local count metadata has zone-level identity and durable provenance."""

from __future__ import annotations

import datetime
from dataclasses import replace
from pathlib import Path

import pytest
from pydantic import ValidationError

from warehouse_vpc.common.types import BoundingBox, TrackedDetection
from warehouse_vpc.evidence.identity import EvidenceIdentityContext
from warehouse_vpc.vpd.count import ZoneCountConfig, ZoneCountEvaluator
from warehouse_vpc.vpd.count_evidence import CountCandidateRecord, CountCandidateStore
from warehouse_vpc.zones import load_location_profile

START = datetime.datetime(2026, 8, 3, 13, tzinfo=datetime.UTC)


def _candidate():
    profile = load_location_profile("config/cameras/sample_profile.json")
    rule = ZoneCountConfig(
        rule_id="two-people", version=2, category="person", zone_id="aisle_1",
        schedule_id="forklift_hours", minimum_count=2,
        minimum_duration_s=1, max_observation_gap_s=1,
    )
    evaluator = ZoneCountEvaluator(rule, profile)
    detections = [TrackedDetection(
        label="person", confidence=0.9, box=BoundingBox(300, 150, 350, 250),
        frame_index=0, timestamp_s=0, track_id=tid,
    ) for tid in (1, 2)]
    evaluator.evaluate(detections, 0, START)
    return evaluator.evaluate(detections, 1, START)[0], rule, profile


def _record() -> CountCandidateRecord:
    candidate, rule, profile = _candidate()
    return CountCandidateRecord.from_candidate(
        candidate, rule=rule, profile=profile, wall_start=START,
        identity=EvidenceIdentityContext.for_upload("asset_" + "a" * 64),
    )


def test_snapshot_preserves_count_provenance_and_reopens(tmp_path: Path) -> None:
    record = _record()
    assert record.participant_track_ids == (1, 2)
    assert record.wall_time_triggered == START + datetime.timedelta(seconds=1)
    assert record.rule_hash == record.rule.content_hash
    assert record.profile_hash == record.profile.content_hash
    assert "track_id" not in record.model_dump()
    database = tmp_path / "count-candidates.db"
    with CountCandidateStore(database) as store:
        assert store.save(record)
        assert not store.save(record)
    with CountCandidateStore(database) as store:
        assert store.get(record.event_id) == record
        assert store.get("not-present") is None
        assert store._connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='events'"
        ).fetchone() is None


def test_event_id_reuse_with_different_content_is_rejected(tmp_path: Path) -> None:
    record = _record()
    changed = record.model_copy(update={"created_at": record.created_at + datetime.timedelta(seconds=1)})
    with CountCandidateStore(tmp_path / "candidates.db") as store:
        store.save(record)
        with pytest.raises(ValueError, match="already bound"):
            store.save(changed)
        assert store.get(record.event_id) == record


def test_store_revalidates_model_copy_and_snapshot_hash(tmp_path: Path) -> None:
    record = _record()
    invalid_count = record.model_copy(update={"observed_count": 3})
    invalid_hash = record.model_copy(update={"profile_hash": "a" * 64})
    with CountCandidateStore(tmp_path / "candidates.db") as store:
        for invalid in (invalid_count, invalid_hash):
            with pytest.raises(ValidationError):
                store.save(invalid)
        assert store.get(record.event_id) is None


def test_rejects_mismatched_event_and_untrusted_identity() -> None:
    candidate, rule, profile = _candidate()
    identity = EvidenceIdentityContext.for_upload("asset_" + "a" * 64)
    with pytest.raises(ValueError, match="provenance"):
        CountCandidateRecord.from_candidate(
            replace(candidate, rule_hash="b" * 64), rule=rule, profile=profile,
            identity=identity, wall_start=START,
        )
    with pytest.raises(ValueError, match="upload identity"):
        CountCandidateRecord.from_candidate(
            candidate, rule=rule, profile=profile,
            identity=EvidenceIdentityContext.for_stream(), wall_start=START,
        )
    with pytest.raises(ValueError, match="timezone"):
        CountCandidateRecord.from_candidate(
            candidate, rule=rule, profile=profile, identity=identity,
            wall_start=START.replace(tzinfo=None),
        )


@pytest.mark.parametrize("updates", [
    {"participant_track_ids": [1, 1]}, {"participant_track_ids": [True, 2]},
    {"participant_track_ids": [2, 1]}, {"observed_count": 1},
    {"triggered_at_s": 0.5}, {"wall_time_triggered": "2026-08-03T13:00:05+00:00"},
])
def test_rejects_inconsistent_serialized_record(updates: dict[str, object]) -> None:
    value = _record().model_dump(mode="json")
    value.update(updates)
    with pytest.raises(ValidationError):
        CountCandidateRecord.model_validate(value)
