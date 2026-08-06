"""Evidence layer data model — v1.

EvidenceRecord is the permanent, serialisable output of the evidence capture
layer.  It extends CandidateEvent (Layer 5) with the fields that are only
knowable after the person exits the zone: exit timestamp, true dwell time,
and paths to the saved clip and overlay frame.

EvidenceConfig holds the tuning knobs for the capture layer (pre/post roll,
output directory).  It is loaded once at startup and passed into
EvidenceCapture — no magic numbers in the capture logic.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from pydantic import BaseModel, ConfigDict, Field, field_validator

from warehouse_vpc.vpd.model import EventOutcome, ProcedureMode


@dataclass(frozen=True)
class EvidenceRecord:
    """Permanent, reviewable record of one violation dwell.

    One record is produced per track entry that satisfies the violation
    condition — regardless of how many internal VIOLATED signals the evaluator
    fired during the dwell (cooldown re-fires are collapsed by EvidenceCapture).

    All timestamp fields are in source-video seconds (float) relative to
    stream start, matching the convention used throughout Layers 3–5.
    wall_time_violation is the ISO-8601 wall-clock string for human display.

    clip_path and overlay_path are relative to the workspace root so the
    record is portable across machines (absolute paths would break on move).

    schema_version allows future migrations without breaking old records.
    """
    # --- event identity ---
    event_id: str                  # deterministic: "{procedure_id}_{track_id}_{entry_ts:.3f}"
    camera_id: str                 # from the LocationProfile — ties this record to a camera

    # --- identity (from CandidateEvent) ---
    procedure_id: str
    procedure_version: int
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

    # --- timing ---
    entry_timestamp_s: float       # when the track first entered the zone
    violation_timestamp_s: float   # when the min_duration threshold was crossed
    exit_timestamp_s: float        # when the track left the zone (or EOF)
    dwell_s: float                 # exit_timestamp_s - entry_timestamp_s

    # --- wall clock ---
    wall_time_violation: str       # ISO-8601, e.g. "2026-08-03T09:00:04.400+00:00"
    created_at: str                # ISO-8601 when the record was finalised

    # --- evidence paths (relative to workspace root) ---
    clip_path: str                 # relative path to clip.mp4
    overlay_path: str              # relative path to overlay.jpg
    location_profile_snapshot_path: str  # exact evaluated profile JSON

    # --- schema (default last — dataclass ordering rule) ---
    schema_version: int = field(default=2)

    def __post_init__(self) -> None:
        expected = self.exit_timestamp_s - self.entry_timestamp_s
        if abs(self.dwell_s - expected) > 0.001:
            raise ValueError(
                f"dwell_s={self.dwell_s} is inconsistent with "
                f"exit_timestamp_s({self.exit_timestamp_s}) - "
                f"entry_timestamp_s({self.entry_timestamp_s}) = {expected:.6f}"
            )


class EvidenceConfig(BaseModel):
    """Tuning knobs for the EvidenceCapture layer.

    pre_roll_s   — seconds of video before entry_timestamp_s to include in
                   the clip.  Capped to available buffer at startup.
    post_roll_s  — seconds of video after exit_timestamp_s to include in the
                   clip.  The clip writer waits this long after exit before
                   finalising.
    output_dir   — root directory for event packages.  Each event gets its
                   own subdirectory: {output_dir}/{procedure_id}/{timestamp}_{track_id}/
    """
    model_config = ConfigDict(extra="forbid")

    pre_roll_s: float = Field(default=5.0, gt=0.0)
    post_roll_s: float = Field(default=3.0, gt=0.0)
    output_dir: str = "data/events"

    @field_validator("output_dir")
    @classmethod
    def _non_empty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("output_dir must not be empty")
        return v
