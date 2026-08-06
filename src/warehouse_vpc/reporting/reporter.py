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

from warehouse_vpc.review.store import ReviewStore


@dataclass(frozen=True)
class ShadowReport:
    """Structured output of one shadow-mode reporting run.

    All integer fields are OBSERVED (raw DB counts).
    precision, unreviewed, and judged are CALCULATED from observed facts.
    """
    # --- CONFIGURATION SCOPE ---
    camera_id: str | None
    procedure_id: str | None
    procedure_version: int | None
    location_profile_id: str | None
    location_profile_version: int | None
    location_profile_hash: str | None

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

    @property
    def traceability_complete(self) -> bool:
        return self.location_profile_id is not None


class Reporter:
    """Compute a ShadowReport from the warehouse SQLite database."""

    def __init__(self, db_path: str | Path) -> None:
        # Apply Layer 7's non-destructive schema migration before querying.
        migration_store = ReviewStore(db_path)
        migration_store.close()
        self._con = sqlite3.connect(str(db_path))

    def compute(self) -> ShadowReport:
        """Compute one report, refusing to mix multiple configuration scopes."""
        reports = self.compute_all()
        if not reports:
            return self._empty_report()
        if len(reports) > 1:
            raise ValueError(
                "Database contains multiple camera/procedure/profile scopes; "
                "use compute_all() so incompatible configurations are not mixed"
            )
        return reports[0]

    def compute_all(self) -> list[ShadowReport]:
        """Return one report per exact camera/procedure/profile configuration."""
        scopes = self._con.execute(
            """
            SELECT camera_id, procedure_id, procedure_version,
                   location_profile_id, location_profile_version,
                   location_profile_hash
            FROM events
            GROUP BY camera_id, procedure_id, procedure_version,
                     location_profile_id, location_profile_version,
                     location_profile_hash
            ORDER BY camera_id, procedure_id, procedure_version,
                     location_profile_version
            """
        ).fetchall()
        return [self._compute_scope(scope) for scope in scopes]

    def _compute_scope(self, scope: tuple) -> ShadowReport:
        row = self._con.execute(
            """
            WITH scoped AS (
                SELECT event_id
                FROM events
                WHERE camera_id IS ?
                  AND procedure_id IS ?
                  AND procedure_version IS ?
                  AND location_profile_id IS ?
                  AND location_profile_version IS ?
                  AND location_profile_hash IS ?
            )
            SELECT
                COUNT(DISTINCT s.event_id),
                COUNT(DISTINCT r.event_id),
                COALESCE(SUM(r.primary_label = 'CORRECT'), 0),
                COALESCE(SUM(r.primary_label = 'INCORRECT'), 0),
                COALESCE(SUM(r.cause = 'NOT_OBSERVABLE'), 0),
                COALESCE(SUM(r.cause = 'WRONG_BOUNDARY'), 0),
                COALESCE(SUM(r.cause = 'VALID_EXCEPTION'), 0),
                COALESCE(SUM(r.cause = 'MODEL_ERROR'), 0)
            FROM scoped s
            LEFT JOIN review_labels r ON r.event_id = s.event_id
            """,
            scope,
        ).fetchone()
        total, reviewed, correct, incorrect, not_obs, wrong_b, valid_ex, model_err = row

        judged = reviewed - not_obs
        precision = (correct / judged) if judged > 0 else None

        return ShadowReport(
            camera_id=scope[0],
            procedure_id=scope[1],
            procedure_version=scope[2],
            location_profile_id=scope[3],
            location_profile_version=scope[4],
            location_profile_hash=scope[5],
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

    @staticmethod
    def _empty_report() -> ShadowReport:
        return ShadowReport(
            camera_id=None,
            procedure_id=None,
            procedure_version=None,
            location_profile_id=None,
            location_profile_version=None,
            location_profile_hash=None,
            total_events=0,
            reviewed=0,
            correct=0,
            incorrect=0,
            not_observable=0,
            wrong_boundary=0,
            valid_exception=0,
            model_error=0,
            precision=None,
            unreviewed=0,
            judged=0,
        )

    def close(self) -> None:
        self._con.close()
