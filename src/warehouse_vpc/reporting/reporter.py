"""Layer 8 — shadow-mode precision report.

ShadowReport holds all v1 report fields with clear statement types:
  OBSERVED   — raw counts read directly from the database
  CALCULATED — derived from observed facts using a defined formula

No ESTIMATED fields are produced in v1 (customer financial estimates
are a Milestone 4 concern).

Reporter queries the SQLite database used by ReviewStore (Layer 7)
and computes the report. It opens its own read-only connection so it
can be used independently of a live ReviewStore instance.

Precision is calculated only over judged events:
  judged    = reviewed - not_observable
  precision = correct / judged   (None if judged == 0)

NOT_OBSERVABLE events are excluded from the denominator because the
reviewer could not assess them — including them would deflate precision
unfairly (NFR-007: MUST NOT mix unjudgeable events with ground truth).
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ShadowReport:
    """Structured output of one shadow-mode reporting run.

    All integer fields are OBSERVED (raw DB counts).
    precision, unreviewed, and judged are CALCULATED from observed facts.
    """
    # --- OBSERVED ---
    total_events: int       # all rows in the events table
    reviewed: int           # events that have at least one review label
    correct: int            # primary_label == 'CORRECT'
    incorrect: int          # primary_label == 'INCORRECT'
    not_observable: int     # cause == 'NOT_OBSERVABLE'
    wrong_boundary: int     # cause == 'WRONG_BOUNDARY'
    valid_exception: int    # cause == 'VALID_EXCEPTION'
    model_error: int        # cause == 'MODEL_ERROR'

    # --- CALCULATED ---
    precision: float | None  # correct / judged; None when judged == 0
    unreviewed: int          # total_events - reviewed
    judged: int              # reviewed - not_observable


class Reporter:
    """Compute a ShadowReport from the warehouse SQLite database."""

    def __init__(self, db_path: str | Path) -> None:
        self._con = sqlite3.connect(str(db_path))

    def compute(self) -> ShadowReport:
        c = self._con

        (total,) = c.execute("SELECT COUNT(*) FROM events").fetchone()
        (reviewed,) = c.execute(
            "SELECT COUNT(DISTINCT event_id) FROM review_labels"
        ).fetchone()
        (correct,) = c.execute(
            "SELECT COUNT(*) FROM review_labels WHERE primary_label = 'CORRECT'"
        ).fetchone()
        (incorrect,) = c.execute(
            "SELECT COUNT(*) FROM review_labels WHERE primary_label = 'INCORRECT'"
        ).fetchone()
        (not_obs,) = c.execute(
            "SELECT COUNT(*) FROM review_labels WHERE cause = 'NOT_OBSERVABLE'"
        ).fetchone()
        (wrong_b,) = c.execute(
            "SELECT COUNT(*) FROM review_labels WHERE cause = 'WRONG_BOUNDARY'"
        ).fetchone()
        (valid_ex,) = c.execute(
            "SELECT COUNT(*) FROM review_labels WHERE cause = 'VALID_EXCEPTION'"
        ).fetchone()
        (model_err,) = c.execute(
            "SELECT COUNT(*) FROM review_labels WHERE cause = 'MODEL_ERROR'"
        ).fetchone()

        judged = reviewed - not_obs
        precision = (correct / judged) if judged > 0 else None

        return ShadowReport(
            total_events=total,
            reviewed=reviewed,
            correct=correct,
            incorrect=incorrect,
            not_observable=not_obs,
            wrong_boundary=wrong_b,
            valid_exception=valid_ex,
            model_error=model_err,
            precision=precision,
            unreviewed=total - reviewed,
            judged=judged,
        )

    def close(self) -> None:
        self._con.close()
