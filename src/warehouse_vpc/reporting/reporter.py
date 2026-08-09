"""Layer 8 — read-only, configuration-scoped shadow-mode reporting.

ShadowReport separates raw database observations from calculated review
metrics. No estimated business-impact fields are produced in v1.

Precision is calculated only over judged events:

    judged = correct + judged_false_positives
    precision = correct / judged

``NOT_OBSERVABLE`` reviews are unjudgeable and therefore excluded from both
the precision numerator and denominator. Evidence lifecycle counts remain
visible so capture failures and unfinished clips cannot masquerade as an empty
or fully reviewed dataset.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from warehouse_vpc.review.model import IncorrectCause, PrimaryLabel, ReviewLabel
from warehouse_vpc.review.store import CURRENT_SCHEMA_VERSION

_REVIEWABLE_EVIDENCE = {"COMPLETE", "TRUNCATED"}
_EVIDENCE_STATUSES = {"CAPTURING", "COMPLETE", "TRUNCATED", "FAILED"}
_REQUIRED_COLUMNS = {
    "events": {
        "event_id",
        "camera_id",
        "procedure_id",
        "procedure_version",
        "procedure_hash",
        "location_profile_id",
        "location_profile_version",
        "location_profile_hash",
        "event_status",
        "evidence_status",
    },
    "review_labels": {
        "label_id",
        "event_id",
        "primary_label",
        "cause",
        "note",
        "reviewer",
        "reviewed_at",
    },
}


class ReportingDataError(RuntimeError):
    """Raised when stored data cannot support an honest report."""


@dataclass(frozen=True)
class ShadowReport:
    """One exact configuration scope with observed and calculated metrics."""

    # Report metadata shared by every scope in one reporting run.
    generated_at: datetime

    # Configuration scope.
    camera_id: str | None
    procedure_id: str | None
    procedure_version: int | None
    procedure_hash: str | None
    location_profile_id: str | None
    location_profile_version: int | None
    location_profile_hash: str | None

    # Observed event/evidence lifecycle counts.
    total_fired: int
    review_eligible: int
    awaiting_evidence: int
    evidence_failed: int
    evidence_complete: int
    evidence_truncated: int
    observation_lost: int

    # Observed human-review counts.
    reviewed: int
    correct: int
    incorrect: int
    not_observable: int
    wrong_boundary: int
    valid_exception: int
    model_error: int

    # Calculated review metrics.
    precision: float | None
    unreviewed_eligible: int
    judged: int
    judged_false_positives: int

    @property
    def traceability_complete(self) -> bool:
        """Whether the scope has an exact procedure and profile identity."""
        return all(
            value is not None
            for value in (
                self.procedure_hash,
                self.location_profile_id,
                self.location_profile_version,
                self.location_profile_hash,
            )
        )


class Reporter:
    """Compute reports without creating, migrating, or modifying the database."""

    def __init__(self, db_path: str | Path) -> None:
        self._path = Path(db_path).expanduser()
        self._generated_at: datetime | None = None
        if not self._path.exists():
            raise FileNotFoundError(
                f"Reporting database does not exist: {self._path}"
            )
        if not self._path.is_file():
            raise ValueError(
                f"Reporting database must be an existing regular file: {self._path}"
            )

        uri = f"{self._path.resolve().as_uri()}?mode=ro"
        try:
            self._con = sqlite3.connect(uri, uri=True)
            self._con.execute("PRAGMA query_only = ON")
            self._validate_schema()
        except BaseException:
            connection = getattr(self, "_con", None)
            if connection is not None:
                connection.close()
            raise

    def compute(self) -> ShadowReport:
        """Compute one report, refusing to mix configuration scopes."""
        reports = self.compute_all()
        if not reports:
            assert self._generated_at is not None
            return self._empty_report(self._generated_at)
        if len(reports) > 1:
            raise ValueError(
                "Database contains multiple camera/procedure/profile scopes; "
                "use compute_all() so incompatible configurations are not mixed"
            )
        return reports[0]

    def compute_all(self) -> list[ShadowReport]:
        """Return every scope from one stable read snapshot and aggregation."""
        if self._con.in_transaction:
            raise RuntimeError(
                "Cannot start a reporting snapshot while another transaction "
                "is active on this Reporter"
            )
        self._generated_at = None
        self._con.execute("BEGIN")
        try:
            generated_raw = self._con.execute(
                """
                SELECT strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
                FROM sqlite_schema
                LIMIT 1
                """
            ).fetchone()[0]
            generated_at = datetime.fromisoformat(generated_raw)
            offset = generated_at.utcoffset()
            if offset is None or offset.total_seconds() != 0:
                raise ReportingDataError(
                    "SQLite returned a non-UTC generated_at timestamp"
                )

            self._validate_events()
            self._validate_labels()
            rows = self._aggregate_scopes()
            reports = [
                self._report_from_aggregate(row, generated_at) for row in rows
            ]
            self._con.commit()
        except BaseException:
            self._con.rollback()
            raise
        self._generated_at = generated_at
        return reports

    @property
    def generated_at(self) -> datetime | None:
        """UTC snapshot timestamp for the most recent successful computation."""
        return self._generated_at

    def _aggregate_scopes(self) -> list[tuple]:
        """Aggregate every configuration scope with one event-table query."""
        return self._con.execute(
            """
            SELECT
                e.camera_id,
                e.procedure_id,
                e.procedure_version,
                e.procedure_hash,
                e.location_profile_id,
                e.location_profile_version,
                e.location_profile_hash,
                COUNT(*),
                COALESCE(SUM(e.evidence_status IN ('COMPLETE', 'TRUNCATED')), 0),
                COALESCE(SUM(e.evidence_status = 'CAPTURING'), 0),
                COALESCE(SUM(e.evidence_status = 'FAILED'), 0),
                COALESCE(SUM(e.evidence_status = 'COMPLETE'), 0),
                COALESCE(SUM(e.evidence_status = 'TRUNCATED'), 0),
                COALESCE(SUM(e.event_status = 'OBSERVATION_LOST'), 0),
                COALESCE(SUM(r.event_id IS NOT NULL), 0),
                COALESCE(SUM(r.primary_label = 'CORRECT'), 0),
                COALESCE(SUM(r.primary_label = 'INCORRECT'), 0),
                COALESCE(SUM(r.cause = 'NOT_OBSERVABLE'), 0),
                COALESCE(SUM(r.cause = 'WRONG_BOUNDARY'), 0),
                COALESCE(SUM(r.cause = 'VALID_EXCEPTION'), 0),
                COALESCE(SUM(r.cause = 'MODEL_ERROR'), 0)
            FROM events e
            LEFT JOIN review_labels r ON r.event_id = e.event_id
            GROUP BY e.camera_id, e.procedure_id, e.procedure_version,
                     e.procedure_hash, e.location_profile_id,
                     e.location_profile_version, e.location_profile_hash
            ORDER BY e.camera_id, e.procedure_id, e.procedure_version,
                     e.procedure_hash, e.location_profile_id,
                     e.location_profile_version, e.location_profile_hash
            """
        ).fetchall()

    def _report_from_aggregate(
        self,
        row: tuple,
        generated_at: datetime,
    ) -> ShadowReport:
        scope = row[:7]
        self._validate_trace_scope(scope)
        (
            total_fired,
            review_eligible,
            awaiting_evidence,
            evidence_failed,
            evidence_complete,
            evidence_truncated,
            observation_lost,
            reviewed,
            correct,
            incorrect,
            not_observable,
            wrong_boundary,
            valid_exception,
            model_error,
        ) = row[7:]

        self._validate_count_invariants(
            scope=scope,
            total_fired=total_fired,
            review_eligible=review_eligible,
            awaiting_evidence=awaiting_evidence,
            evidence_failed=evidence_failed,
            evidence_complete=evidence_complete,
            evidence_truncated=evidence_truncated,
            reviewed=reviewed,
            correct=correct,
            incorrect=incorrect,
            not_observable=not_observable,
            wrong_boundary=wrong_boundary,
            valid_exception=valid_exception,
            model_error=model_error,
        )

        judged_false_positives = incorrect - not_observable
        judged = correct + judged_false_positives
        precision = (correct / judged) if judged > 0 else None

        return ShadowReport(
            generated_at=generated_at,
            camera_id=scope[0],
            procedure_id=scope[1],
            procedure_version=scope[2],
            procedure_hash=scope[3],
            location_profile_id=scope[4],
            location_profile_version=scope[5],
            location_profile_hash=scope[6],
            total_fired=total_fired,
            review_eligible=review_eligible,
            awaiting_evidence=awaiting_evidence,
            evidence_failed=evidence_failed,
            evidence_complete=evidence_complete,
            evidence_truncated=evidence_truncated,
            observation_lost=observation_lost,
            reviewed=reviewed,
            correct=correct,
            incorrect=incorrect,
            not_observable=not_observable,
            wrong_boundary=wrong_boundary,
            valid_exception=valid_exception,
            model_error=model_error,
            precision=precision,
            unreviewed_eligible=review_eligible - reviewed,
            judged=judged,
            judged_false_positives=judged_false_positives,
        )

    def _validate_schema(self) -> None:
        try:
            version = self._con.execute("PRAGMA user_version").fetchone()[0]
        except sqlite3.DatabaseError as exc:
            raise ReportingDataError(
                f"Reporting database is not a readable SQLite database: {self._path}"
            ) from exc
        if version != CURRENT_SCHEMA_VERSION:
            direction = "older" if version < CURRENT_SCHEMA_VERSION else "newer"
            raise ReportingDataError(
                f"Reporting database schema version {version} is {direction} than "
                f"the supported version {CURRENT_SCHEMA_VERSION}. Run the Layer 7 "
                "migration with the matching application before reporting."
            )

        for table, required in _REQUIRED_COLUMNS.items():
            columns = {
                row[1]
                for row in self._con.execute(f"PRAGMA table_info({table})")
            }
            missing = sorted(required - columns)
            if missing:
                raise ReportingDataError(
                    f"Reporting database schema is missing {table} column(s): "
                    f"{', '.join(missing)}"
                )

    def _validate_events(self) -> None:
        invalid = self._con.execute(
            """
            SELECT event_id, evidence_status
            FROM events
            WHERE evidence_status IS NULL
               OR evidence_status NOT IN ('CAPTURING', 'COMPLETE', 'TRUNCATED', 'FAILED')
            ORDER BY event_id
            LIMIT 1
            """
        ).fetchone()
        if invalid is not None:
            raise ReportingDataError(
                f"Event '{invalid[0]}' has unsupported evidence_status "
                f"{invalid[1]!r}; expected one of {sorted(_EVIDENCE_STATUSES)}"
            )

    def _validate_labels(self) -> None:
        duplicate = self._con.execute(
            """
            SELECT event_id, COUNT(*)
            FROM review_labels
            GROUP BY event_id
            HAVING COUNT(*) > 1
            ORDER BY event_id
            LIMIT 1
            """
        ).fetchone()
        if duplicate is not None:
            raise ReportingDataError(
                f"Event '{duplicate[0]}' has {duplicate[1]} review labels; "
                "reporting requires exactly zero or one label per event"
            )

        rows = self._con.execute(
            """
            SELECT r.label_id, r.event_id, r.primary_label, r.cause, r.note,
                   r.reviewer, r.reviewed_at, e.evidence_status
            FROM review_labels r
            LEFT JOIN events e ON e.event_id = r.event_id
            ORDER BY r.label_id
            """
        )
        for row in rows:
            label_id, event_id, primary, cause, note, reviewer, reviewed_at, status = row
            if status is None:
                raise ReportingDataError(
                    f"Review label {label_id} references missing event '{event_id}'"
                )
            if status not in _REVIEWABLE_EVIDENCE:
                raise ReportingDataError(
                    f"Review label {label_id} references event '{event_id}' with "
                    f"non-reviewable evidence_status {status!r}"
                )
            try:
                parsed_primary = PrimaryLabel(primary)
                parsed_cause = IncorrectCause(cause) if cause is not None else None
                parsed_reviewed_at = datetime.fromisoformat(reviewed_at)
                ReviewLabel(
                    event_id=event_id,
                    primary=parsed_primary,
                    cause=parsed_cause,
                    note=note,
                    reviewer=reviewer,
                    reviewed_at=parsed_reviewed_at,
                )
            except (TypeError, ValueError) as exc:
                raise ReportingDataError(
                    f"Review label {label_id} for event '{event_id}' is malformed: "
                    f"{exc}"
                ) from exc

    @staticmethod
    def _validate_trace_scope(scope: tuple) -> None:
        profile_values = scope[4:7]
        populated = [value is not None for value in profile_values]
        if any(populated) and not all(populated):
            names = (
                "location_profile_id",
                "location_profile_version",
                "location_profile_hash",
            )
            missing = [name for name, present in zip(names, populated) if not present]
            raise ReportingDataError(
                "Configuration trace is incomplete for camera "
                f"{scope[0]!r}, procedure {scope[1]!r} v{scope[2]}: missing "
                f"{', '.join(missing)}"
            )

    @staticmethod
    def _validate_count_invariants(
        *,
        scope: tuple,
        total_fired: int,
        review_eligible: int,
        awaiting_evidence: int,
        evidence_failed: int,
        evidence_complete: int,
        evidence_truncated: int,
        reviewed: int,
        correct: int,
        incorrect: int,
        not_observable: int,
        wrong_boundary: int,
        valid_exception: int,
        model_error: int,
    ) -> None:
        problems: list[str] = []
        if total_fired != review_eligible + awaiting_evidence + evidence_failed:
            problems.append("event evidence states do not sum to total fired")
        if review_eligible != evidence_complete + evidence_truncated:
            problems.append("review-eligible states do not sum correctly")
        if reviewed > review_eligible:
            problems.append("reviewed exceeds review eligible")
        if reviewed != correct + incorrect:
            problems.append("review labels do not sum to reviewed")
        if incorrect != not_observable + wrong_boundary + valid_exception + model_error:
            problems.append("incorrect causes do not sum to incorrect")
        if problems:
            raise ReportingDataError(
                "Invalid reporting counts for camera "
                f"{scope[0]!r}, procedure {scope[1]!r} v{scope[2]}: "
                + "; ".join(problems)
            )

    @staticmethod
    def _empty_report(generated_at: datetime) -> ShadowReport:
        return ShadowReport(
            generated_at=generated_at,
            camera_id=None,
            procedure_id=None,
            procedure_version=None,
            procedure_hash=None,
            location_profile_id=None,
            location_profile_version=None,
            location_profile_hash=None,
            total_fired=0,
            review_eligible=0,
            awaiting_evidence=0,
            evidence_failed=0,
            evidence_complete=0,
            evidence_truncated=0,
            observation_lost=0,
            reviewed=0,
            correct=0,
            incorrect=0,
            not_observable=0,
            wrong_boundary=0,
            valid_exception=0,
            model_error=0,
            precision=None,
            unreviewed_eligible=0,
            judged=0,
            judged_false_positives=0,
        )

    def close(self) -> None:
        self._con.close()
