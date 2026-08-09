"""Typed contracts for evidence capture and violation lifecycle state."""
from __future__ import annotations

import dataclasses
import math
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from warehouse_vpc.evidence.identity import (
    EvidenceIdentityContext,
    SourceKind,
    require_opaque_id,
)
from warehouse_vpc.vpd.model import EventOutcome, ProcedureMode


class EventStatus(str, Enum):
    """Current state of the real-world violation."""

    OPEN = "OPEN"
    RESOLVED = "RESOLVED"
    OBSERVATION_LOST = "OBSERVATION_LOST"


class TerminationReason(str, Enum):
    """Why an event stopped being open to observation."""

    TRACK_LOST = "TRACK_LOST"
    OBSERVED_EXIT = "OBSERVED_EXIT"
    SOURCE_EOF = "SOURCE_EOF"
    SOURCE_FAILURE = "SOURCE_FAILURE"
    SHUTDOWN = "SHUTDOWN"
    PROCESS_RECOVERY = "PROCESS_RECOVERY"


class EvidenceStatus(str, Enum):
    """Current state of the event's single review clip."""

    CAPTURING = "CAPTURING"
    COMPLETE = "COMPLETE"
    TRUNCATED = "TRUNCATED"
    FAILED = "FAILED"


class EvidenceEndReason(str, Enum):
    """Why the evidence clip stopped capturing."""

    POLICY_COMPLETE = "POLICY_COMPLETE"
    BUFFER_TRUNCATED = "BUFFER_TRUNCATED"
    SOURCE_EOF = "SOURCE_EOF"
    SOURCE_FAILURE = "SOURCE_FAILURE"
    SHUTDOWN = "SHUTDOWN"
    PROCESS_RECOVERY = "PROCESS_RECOVERY"


class DwellStatus(str, Enum):
    """Whether dwell_s is exact or only a known lower bound."""

    EXACT = "EXACT"
    LOWER_BOUND = "LOWER_BOUND"


class CaptureEndReason(str, Enum):
    """Reason the caller is flushing an unfinished capture."""

    SOURCE_EOF = "SOURCE_EOF"
    SOURCE_FAILURE = "SOURCE_FAILURE"
    SHUTDOWN = "SHUTDOWN"


@dataclass(frozen=True)
class EvidenceRecord:
    """Durable snapshot of one violation and its single evidence clip.

    A record is first emitted at activation with ``event_status=OPEN`` and
    ``evidence_status=CAPTURING``. Later snapshots advance the same event ID as
    the clip finishes and the violation resolves (or observation is lost).
    ``dwell_s`` is measured only through the last confirmed observation and is
    never presented as exact unless ``dwell_status`` explicitly says so.
    """

    # Event and configuration identity.
    event_id: str
    occurrence_id: str
    source_kind: SourceKind
    source_asset_id: str | None
    processing_run_id: str
    stream_session_id: str | None
    camera_id: str
    procedure_id: str
    procedure_version: int
    procedure_hash: str | None
    location_profile_id: str
    location_profile_version: int
    location_profile_hash: str
    template_id: str
    mode: ProcedureMode
    outcome: EventOutcome
    track_id: int
    zone_id: str
    entity_category: str
    rule_text: str
    severity: str

    # Timing and lifecycle.
    entry_timestamp_s: float
    violation_timestamp_s: float
    observed_through_timestamp_s: float
    dwell_s: float
    dwell_status: DwellStatus
    event_status: EventStatus
    event_status_timestamp_s: float | None
    termination_reason: TerminationReason | None

    # Wall clock.
    wall_time_violation: str
    created_at: str
    updated_at: str

    # Evidence lifecycle and paths.
    evidence_status: EvidenceStatus
    evidence_end_reason: EvidenceEndReason | None
    clip_start_timestamp_s: float | None
    clip_end_timestamp_s: float | None
    clip_path: str | None
    overlay_path: str
    location_profile_snapshot_path: str
    procedure_snapshot_path: str | None

    schema_version: int = field(default=5)

    def __post_init__(self) -> None:
        require_opaque_id(self.event_id, "event_id", "evt")
        require_opaque_id(self.occurrence_id, "occurrence_id", "occ")
        EvidenceIdentityContext(
            source_kind=self.source_kind,
            source_asset_id=self.source_asset_id,
            processing_run_id=self.processing_run_id,
            stream_session_id=self.stream_session_id,
        )
        if self.schema_version >= 5:
            if (
                self.procedure_hash is None
                or len(self.procedure_hash) != 64
                or any(c not in "0123456789abcdef" for c in self.procedure_hash)
            ):
                raise ValueError(
                    "schema-v5 evidence requires a lowercase SHA-256 procedure_hash"
                )
            if not self.procedure_snapshot_path:
                raise ValueError(
                    "schema-v5 evidence requires procedure_snapshot_path"
                )

        numeric = {
            "entry_timestamp_s": self.entry_timestamp_s,
            "violation_timestamp_s": self.violation_timestamp_s,
            "observed_through_timestamp_s": self.observed_through_timestamp_s,
            "dwell_s": self.dwell_s,
        }
        for name, value in numeric.items():
            if not math.isfinite(value) or value < 0:
                raise ValueError(f"{name} must be finite and >= 0, got {value}")

        if not (
            self.entry_timestamp_s
            <= self.violation_timestamp_s
            <= self.observed_through_timestamp_s
        ):
            raise ValueError(
                "timestamps must satisfy entry <= violation <= observed_through"
            )

        expected = self.observed_through_timestamp_s - self.entry_timestamp_s
        if abs(self.dwell_s - expected) > 0.001:
            raise ValueError(
                f"dwell_s={self.dwell_s} is inconsistent with "
                "observed_through_timestamp_s"
                f"({self.observed_through_timestamp_s}) - "
                f"entry_timestamp_s({self.entry_timestamp_s}) = {expected:.6f}"
            )

        if self.event_status is EventStatus.OPEN:
            if self.event_status_timestamp_s is not None or self.termination_reason is not None:
                raise ValueError(
                    "OPEN events cannot have a status timestamp or termination reason"
                )
        else:
            if self.event_status_timestamp_s is None or self.termination_reason is None:
                raise ValueError(
                    "terminal events require a status timestamp and termination reason"
                )
            if not math.isfinite(self.event_status_timestamp_s):
                raise ValueError("event_status_timestamp_s must be finite")
            if self.event_status_timestamp_s < self.observed_through_timestamp_s:
                raise ValueError(
                    "event_status_timestamp_s cannot precede observed_through_timestamp_s"
                )

        if self.event_status is EventStatus.RESOLVED and self.termination_reason not in {
            TerminationReason.TRACK_LOST,
            TerminationReason.OBSERVED_EXIT,
        }:
            raise ValueError("RESOLVED events require an exit/track termination reason")
        if (
            self.event_status is EventStatus.OBSERVATION_LOST
            and self.termination_reason
            not in {
                TerminationReason.SOURCE_EOF,
                TerminationReason.SOURCE_FAILURE,
                TerminationReason.SHUTDOWN,
                TerminationReason.PROCESS_RECOVERY,
            }
        ):
            raise ValueError(
                "OBSERVATION_LOST events require a source/shutdown reason"
            )

        clip_values = (self.clip_start_timestamp_s, self.clip_end_timestamp_s)
        if self.evidence_status is EvidenceStatus.CAPTURING:
            if self.clip_path is not None or any(v is not None for v in clip_values):
                raise ValueError("CAPTURING evidence cannot reference a finished clip")
            if self.evidence_end_reason is not None:
                raise ValueError("CAPTURING evidence cannot have an end reason")
        elif self.evidence_status is EvidenceStatus.FAILED:
            if self.clip_path is not None or any(v is not None for v in clip_values):
                raise ValueError("FAILED evidence cannot reference a finished clip")
            if self.evidence_end_reason is not EvidenceEndReason.PROCESS_RECOVERY:
                raise ValueError("FAILED evidence requires PROCESS_RECOVERY")
        else:
            if self.clip_path is None or any(v is None for v in clip_values):
                raise ValueError("finished evidence requires clip path/start/end")
            if self.evidence_end_reason is None:
                raise ValueError("finished evidence requires an end reason")
            start = self.clip_start_timestamp_s
            end = self.clip_end_timestamp_s
            assert start is not None and end is not None
            if not math.isfinite(start) or not math.isfinite(end) or start > end:
                raise ValueError("clip timestamps must be finite and start <= end")

        if self.evidence_status is EvidenceStatus.COMPLETE and (
            self.evidence_end_reason is not EvidenceEndReason.POLICY_COMPLETE
        ):
            raise ValueError("COMPLETE evidence requires POLICY_COMPLETE")
        if self.evidence_status is EvidenceStatus.TRUNCATED and (
            self.evidence_end_reason is EvidenceEndReason.POLICY_COMPLETE
        ):
            raise ValueError("TRUNCATED evidence cannot use POLICY_COMPLETE")

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-ready snapshot with Enum values converted to strings."""

        def convert(value: Any) -> Any:
            if isinstance(value, Enum):
                return value.value
            if isinstance(value, dict):
                return {key: convert(item) for key, item in value.items()}
            if isinstance(value, list):
                return [convert(item) for item in value]
            return value

        return convert(dataclasses.asdict(self))

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> EvidenceRecord:
        """Restore a lifecycle snapshot, preserving honest legacy trace gaps."""
        restored = dict(value)
        if restored.get("schema_version", 4) <= 4:
            restored.setdefault("procedure_hash", None)
            restored.setdefault("procedure_snapshot_path", None)
        enum_fields: dict[str, type[Enum]] = {
            "source_kind": SourceKind,
            "mode": ProcedureMode,
            "outcome": EventOutcome,
            "dwell_status": DwellStatus,
            "event_status": EventStatus,
            "termination_reason": TerminationReason,
            "evidence_status": EvidenceStatus,
            "evidence_end_reason": EvidenceEndReason,
        }
        for field_name, enum_type in enum_fields.items():
            raw = restored.get(field_name)
            if raw is not None:
                restored[field_name] = enum_type(raw)
        return cls(**restored)


class EvidenceConfig(BaseModel):
    """Validated tuning knobs for one bounded review clip per event."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    pre_roll_s: float = Field(default=5.0, gt=0.0, allow_inf_nan=False)
    post_resolution_s: float = Field(default=2.0, gt=0.0, allow_inf_nan=False)
    max_post_activation_s: float = Field(
        default=10.0,
        gt=0.0,
        allow_inf_nan=False,
    )
    output_dir: str = "data/events"

    @field_validator("output_dir")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("output_dir must not be empty")
        return stripped
