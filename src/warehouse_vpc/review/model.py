"""Review label data model — Layer 7.

Two-step label flow:
  Step 1 — PrimaryLabel: CORRECT or INCORRECT.
  Step 2 — IncorrectCause: only required (and only shown) when primary is INCORRECT.

This keeps CORRECT reviews as a single click and forces a structured cause
when a false positive is reported — producing actionable signal for the
correction hierarchy (FR-066) rather than a free-text blob.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum


class PrimaryLabel(str, Enum):
    CORRECT = "CORRECT"
    INCORRECT = "INCORRECT"


class IncorrectCause(str, Enum):
    WRONG_BOUNDARY  = "WRONG_BOUNDARY"   # zone polygon too wide / wrong placement
    VALID_EXCEPTION = "VALID_EXCEPTION"  # rule fired correctly but site-specific norm
    NOT_OBSERVABLE  = "NOT_OBSERVABLE"   # occlusion / camera angle — can't judge
    MODEL_ERROR     = "MODEL_ERROR"      # zone + schedule correct; detector was wrong


@dataclass(frozen=True)
class ReviewLabel:
    """Immutable record of one human review decision.

    primary   — CORRECT or INCORRECT.
    cause     — required iff primary is INCORRECT; None otherwise.
    note      — free-text; required when cause is set, optional otherwise.
    reviewer  — identifier for the person submitting the label.
    reviewed_at — UTC datetime of submission.
    """
    event_id: str
    primary: PrimaryLabel
    cause: IncorrectCause | None
    note: str
    reviewer: str
    reviewed_at: datetime

    def __post_init__(self) -> None:
        if not isinstance(self.primary, PrimaryLabel):
            raise TypeError("primary must be a PrimaryLabel")
        if self.cause is not None and not isinstance(self.cause, IncorrectCause):
            raise TypeError("cause must be an IncorrectCause or None")
        if self.primary == PrimaryLabel.INCORRECT and self.cause is None:
            raise ValueError("cause is required when primary is INCORRECT")
        if self.primary == PrimaryLabel.CORRECT and self.cause is not None:
            raise ValueError("cause must be None when primary is CORRECT")
        if not isinstance(self.event_id, str) or not self.event_id.strip():
            raise ValueError("event_id must be a non-empty string")
        if not isinstance(self.note, str):
            raise TypeError("note must be a string")
        if self.primary is PrimaryLabel.INCORRECT and not self.note.strip():
            raise ValueError("note is required when primary is INCORRECT")
        if not isinstance(self.reviewer, str) or not self.reviewer.strip():
            raise ValueError("reviewer must be a non-empty string")
        if not isinstance(self.reviewed_at, datetime):
            raise TypeError("reviewed_at must be a datetime")
        offset = self.reviewed_at.utcoffset()
        if offset is None or offset.total_seconds() != 0:
            raise ValueError("reviewed_at must be timezone-aware UTC")
