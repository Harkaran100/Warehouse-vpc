"""Local versioned count-candidate records, separate from track evidence.

These are immutable development metadata snapshots, not production evidence
packages: they do not contain video, assert event resolution, or send alerts.
"""

from __future__ import annotations

import datetime
import sqlite3
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from warehouse_vpc.evidence.identity import (
    EvidenceIdentityContext,
    SourceKind,
    new_opaque_id,
    require_opaque_id,
)
from warehouse_vpc.vpd.count import ZoneCountConfig, ZoneCountEvent
from warehouse_vpc.zones.model import LocationProfile


class CountCandidateRecord(BaseModel):
    """Schema-v1 immutable candidate with event-time participant IDs.

    ``participant_track_ids`` are the IDs visible on the trigger frame, not
    people asserted to have been continuously present for the whole interval.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal[1] = 1
    event_id: str
    occurrence_id: str
    source_asset_id: str
    processing_run_id: str
    rule: ZoneCountConfig
    rule_hash: str
    profile: LocationProfile
    profile_hash: str
    participant_track_ids: tuple[Annotated[int, Field(ge=0, strict=True)], ...]
    observed_count: int = Field(ge=1, strict=True)
    started_at_s: float = Field(ge=0, allow_inf_nan=False)
    triggered_at_s: float = Field(ge=0, allow_inf_nan=False)
    wall_start: datetime.datetime
    wall_time_triggered: datetime.datetime
    created_at: datetime.datetime

    @model_validator(mode="after")
    def validate_record(self) -> Self:
        require_opaque_id(self.event_id, "event_id", "evt")
        require_opaque_id(self.occurrence_id, "occurrence_id", "occ")
        EvidenceIdentityContext.for_upload(
            self.source_asset_id, processing_run_id=self.processing_run_id,
        )
        if self.rule_hash != self.rule.content_hash or self.profile_hash != self.profile.content_hash:
            raise ValueError("configuration snapshot hash mismatch")
        try:
            self.profile.zone(self.rule.zone_id)
            self.profile.schedule(self.rule.schedule_id)
        except KeyError as exc:
            raise ValueError("rule references missing profile content") from exc
        if (
            any(isinstance(value, bool) or value < 0 for value in self.participant_track_ids)
            or tuple(sorted(set(self.participant_track_ids))) != self.participant_track_ids
            or len(self.participant_track_ids) != self.observed_count
            or self.observed_count < self.rule.minimum_count
        ):
            raise ValueError("participant IDs/count do not match the threshold observation")
        if self.triggered_at_s < self.started_at_s or (
            self.triggered_at_s - self.started_at_s + 1e-9 < self.rule.minimum_duration_s
        ):
            raise ValueError("candidate timing does not satisfy rule duration")
        for value in (self.wall_start, self.wall_time_triggered, self.created_at):
            if value.tzinfo is None or value.utcoffset() is None:
                raise ValueError("record wall times must include a timezone")
        if self.wall_time_triggered != self.wall_start + datetime.timedelta(seconds=self.triggered_at_s):
            raise ValueError("trigger wall time does not match wall start and source timestamp")
        return self

    @classmethod
    def from_candidate(
        cls,
        candidate: ZoneCountEvent,
        *,
        rule: ZoneCountConfig,
        profile: LocationProfile,
        identity: EvidenceIdentityContext,
        wall_start: datetime.datetime,
    ) -> CountCandidateRecord:
        """Build a record only when event, rule and profile provenance agree."""
        if identity.source_kind is not SourceKind.UPLOAD or identity.source_asset_id is None:
            raise ValueError("count candidate recording currently requires upload identity")
        if wall_start.tzinfo is None or wall_start.utcoffset() is None:
            raise ValueError("wall start must include a timezone")
        if (
            (candidate.rule_id, candidate.rule_version, candidate.rule_hash)
            != (rule.rule_id, rule.version, rule.content_hash)
            or (candidate.location_profile_id, candidate.location_profile_version,
                candidate.location_profile_hash)
            != (profile.location_profile_id, profile.version, profile.content_hash)
            or (candidate.zone_id, candidate.category, candidate.minimum_count)
            != (rule.zone_id, rule.category, rule.minimum_count)
        ):
            raise ValueError("candidate provenance does not match rule and profile")
        return cls(
            event_id=new_opaque_id("evt"), occurrence_id=new_opaque_id("occ"),
            source_asset_id=identity.source_asset_id, processing_run_id=identity.processing_run_id,
            rule=rule, rule_hash=rule.content_hash, profile=profile, profile_hash=profile.content_hash,
            participant_track_ids=candidate.track_ids, observed_count=candidate.observed_count,
            started_at_s=candidate.started_at_s, triggered_at_s=candidate.triggered_at_s,
            wall_start=wall_start,
            wall_time_triggered=wall_start + datetime.timedelta(seconds=candidate.triggered_at_s),
            created_at=datetime.datetime.now(datetime.UTC),
        )


class CountCandidateStore:
    """Dedicated SQLite store; commits immutable local records transactionally."""

    def __init__(self, db_path: str | Path) -> None:
        self._connection = sqlite3.connect(str(db_path))
        try:
            self._connection.execute("PRAGMA synchronous=FULL")
            self._connection.execute(
                "CREATE TABLE IF NOT EXISTS development_count_candidates_v1 "
                "(event_id TEXT PRIMARY KEY, record_json TEXT NOT NULL)"
            )
            self._connection.commit()
        except BaseException:
            self._connection.close()
            raise

    def save(self, record: CountCandidateRecord) -> bool:
        """Return True for an insertion; identical retries return False."""
        # Revalidate in case callers bypassed frozen models using model_copy.
        validated = CountCandidateRecord.model_validate_json(record.model_dump_json())
        payload = validated.model_dump_json()
        with self._connection:
            inserted = self._connection.execute(
                "INSERT OR IGNORE INTO development_count_candidates_v1 (event_id, record_json) "
                "VALUES (?, ?)", (validated.event_id, payload),
            ).rowcount == 1
            existing = self._connection.execute(
                "SELECT record_json FROM development_count_candidates_v1 WHERE event_id = ?",
                (validated.event_id,),
            ).fetchone()
            if existing is None or existing[0] != payload:
                raise ValueError("event ID is already bound to different count candidate content")
        return inserted

    def get(self, event_id: str) -> CountCandidateRecord | None:
        row = self._connection.execute(
            "SELECT record_json FROM development_count_candidates_v1 WHERE event_id = ?",
            (event_id,),
        ).fetchone()
        return None if row is None else CountCandidateRecord.model_validate_json(row[0])

    def close(self) -> None:
        self._connection.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()
