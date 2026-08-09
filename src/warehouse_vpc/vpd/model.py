"""VPD data model — v1 executable subset.

A Visual Procedure Definition (VPD) is the canonical, versioned representation
of a monitoring rule.  This module defines only the sections the execution
engine reads at runtime; the full VPD structure (source_request, confirmation
lifecycle, evidence policy, actions, reporting fields, etc.) is a later
milestone.

The types here are the contract between:
  - the config file (L5-03) that declares the rule in JSON, and
  - the ProcedureEvaluator (L5-05) that executes the rule against detections.

The evaluator reads ProcedureConfig fields by name.  It has no knowledge of
which template it is running (W-SAF-004 or any other) — the config file is
the only place the template is named.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass as _dataclass
from enum import Enum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

_NonBlankStr = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1),
]


class ProcedureMode(str, Enum):
    """Operational mode of the procedure instance.

    SHADOW       — candidate events are created but no operational action is
                   permitted (FR-048, FR-049).  All v1 procedures run in this
                   mode.
    REPORTING_ONLY — events contribute to reports; real-time alerts suppressed.
    ACTIVE       — full operational mode; real-time alerts permitted after
                   Procedure Owner approval.
    """
    SHADOW = "SHADOW"
    REPORTING_ONLY = "REPORTING_ONLY"
    ACTIVE = "ACTIVE"


class EventOutcome(str, Enum):
    """Terminal outcomes a procedure instance may produce (FR-044).

    VIOLATED              — violation condition satisfied.
    COMPLETED             — completion condition satisfied (no violation).
    UNCERTAIN             — condition cannot be resolved from available evidence.
    NOT_OBSERVABLE        — required subject not visible; result withheld.
    CANCELLED_BY_EXCEPTION — a declared exception condition cancelled evaluation.
    """
    VIOLATED = "VIOLATED"
    COMPLETED = "COMPLETED"
    UNCERTAIN = "UNCERTAIN"
    NOT_OBSERVABLE = "NOT_OBSERVABLE"
    CANCELLED_BY_EXCEPTION = "CANCELLED_BY_EXCEPTION"


class EntitySpec(BaseModel):
    """Declares what category of object the rule watches.

    category must match Detection.label values produced by the detector
    (e.g. "person", "truck").  The evaluator filters incoming detections
    to this category before testing zone membership.

    v1 supports only ``within-zone`` tracking: a persistent track ID is
    required and duration accumulates independently for each tracked entity.
    Anonymous occupancy and cross-zone paths remain future execution modes;
    declaring either in a v1 config is rejected during validation.
    """
    model_config = ConfigDict(extra="forbid", frozen=True)

    entity_id: _NonBlankStr
    category: _NonBlankStr
    tracking_requirement: Literal["within-zone"] = "within-zone"


class ZoneRef(BaseModel):
    """Reference to a named zone in the location profile.

    The zone geometry lives in LocationProfile (Layer 4), not here.
    The evaluator resolves zone_id against the loaded LocationProfile at
    startup, keeping the VPD template free of camera coordinates (FR-008,
    NFR-033).
    """
    model_config = ConfigDict(extra="forbid", frozen=True)

    zone_id: _NonBlankStr


class ScheduleRef(BaseModel):
    """Reference to a named schedule in the location profile.

    Operating hours are facility-specific data — they belong in the location
    profile, not in the reusable template.  The VPD holds only this reference;
    the evaluator resolves it to a Schedule object (L5-02) at runtime.
    """
    model_config = ConfigDict(extra="forbid", frozen=True)

    schedule_id: _NonBlankStr


class TimingSpec(BaseModel):
    """Duration thresholds that govern when the violation condition fires.

    min_duration_s  — how long the condition must be continuously true before
                      a CandidateEvent is emitted.  Suppresses single-frame
                      noise and brief transients.

    gap_tolerance_s — how long the evaluator will bridge a detection gap before
                      resetting the accumulator.  Handles momentary YOLO misses
                      (motion blur, occlusion) without restarting the timer.
                      0.0 means any gap resets immediately.

    cooldown_s      — minimum gap between successive events for the same track.
                      Prevents a single continuous presence from flooding the
                      event log.
    """
    model_config = ConfigDict(extra="forbid", frozen=True)

    min_duration_s: float = Field(gt=0.0, allow_inf_nan=False)
    gap_tolerance_s: float = Field(default=1.0, ge=0.0, allow_inf_nan=False)
    cooldown_s: float = Field(default=30.0, gt=0.0, allow_inf_nan=False)


class ViolationSpec(BaseModel):
    """What the engine produces when the violation condition is satisfied.

    rule_text is the human-readable rule string attached to every CandidateEvent
    so a reviewer can understand why the event fired without reading code
    (FR-047, NFR-019).

    severity is a customer reporting category label — it is NOT a safety
    certification and MUST NOT be used to trigger automated safety-critical
    control (FR-087).
    """
    model_config = ConfigDict(extra="forbid", frozen=True)

    violation_id: _NonBlankStr
    outcome: EventOutcome = EventOutcome.VIOLATED
    rule_text: _NonBlankStr
    severity: _NonBlankStr = "safety"


class ProcedureConfig(BaseModel):
    """v1 executable VPD — top-level container.

    This is the complete config the execution engine reads.  It carries:
      - no camera coordinates (those are in LocationProfile)
      - no customer identifiers (those are added when the procedure is bound
        to a facility — a later milestone)
      - no model specifics (the detector is swappable behind its interface)

    One ProcedureConfig file can be deployed to any facility that runs the
    same template, by pairing it with that facility's LocationProfile.  This
    is what NFR-033 ("no template-specific code fork") requires.

    version is incremented on every confirmed change; every CandidateEvent
    carries this version so historical events remain traceable to the exact
    rule that produced them (FR-034, NFR-020, NFR-021).
    """
    model_config = ConfigDict(extra="forbid", frozen=True)

    procedure_id: _NonBlankStr
    version: int = Field(default=1, ge=1)
    name: _NonBlankStr
    template_id: _NonBlankStr          # e.g. "W-SAF-004" or "CUSTOM"
    mode: ProcedureMode = ProcedureMode.SHADOW
    entity: EntitySpec
    zone_ref: ZoneRef
    schedule_ref: ScheduleRef
    timing: TimingSpec
    violation: ViolationSpec

    @property
    def canonical_json(self) -> str:
        """Canonical JSON used to identify this exact validated procedure."""
        return json.dumps(
            self.model_dump(mode="json"),
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        )

    @property
    def content_hash(self) -> str:
        """SHA-256 digest of the canonical validated procedure."""
        return hashlib.sha256(self.canonical_json.encode("utf-8")).hexdigest()

    def snapshot_json(self) -> str:
        """Human-readable JSON whose parsed content reproduces content_hash."""
        return json.dumps(
            self.model_dump(mode="json"),
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )


@_dataclass(frozen=True)
class CandidateEvent:
    """Output of the ProcedureEvaluator when a violation condition is met.

    Carries everything needed to identify, trace, and review the event
    (FR-074, FR-075, NFR-019, NFR-020):
      - which procedure and version produced it
      - which track triggered it and in which zone
      - entry and violation timestamps for duration calculation
      - the rule text a reviewer sees
      - mode=SHADOW signals that no operational action is permitted

    CandidateEvent is a pure value object — no methods, no I/O.  Layer 6
    consumes it to write the event record and save the evidence clip.
    """
    procedure_id: str
    procedure_version: int
    procedure_hash: str
    location_profile_id: str
    location_profile_version: int
    location_profile_hash: str
    template_id: str
    mode: ProcedureMode
    outcome: EventOutcome
    track_id: int
    zone_id: str
    entity_category: str
    entry_timestamp_s: float       # when the track first entered the zone
    violation_timestamp_s: float   # when the min_duration threshold was crossed
    rule_text: str
    severity: str
