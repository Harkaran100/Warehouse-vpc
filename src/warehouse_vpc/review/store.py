"""SQLite-backed store for shadow-mode events and review labels — Layer 7.

Two tables:
  events        — immutable system results, written once per EvidenceRecord.
  review_labels — human labels, written later by the review CLI.

Keeping them separate enforces FR-079: the original system result is never
erased or mutated when a human correction is added.

INSERT OR IGNORE on save_event() makes re-running the pipeline on the same
clip idempotent — the event row is not duplicated.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from warehouse_vpc.evidence.model import EvidenceRecord
from warehouse_vpc.review.model import IncorrectCause, PrimaryLabel, ReviewLabel

_DDL = """
CREATE TABLE IF NOT EXISTS events (
    event_id          TEXT PRIMARY KEY,
    camera_id         TEXT NOT NULL,
    template_id       TEXT NOT NULL,
    procedure_id      TEXT NOT NULL,
    procedure_version INTEGER NOT NULL,
    entry_ts          REAL NOT NULL,
    exit_ts           REAL NOT NULL,
    dwell_s           REAL NOT NULL,
    rule_text         TEXT NOT NULL,
    severity          TEXT NOT NULL,
    clip_path         TEXT,
    overlay_path      TEXT,
    created_at        TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS review_labels (
    label_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id       TEXT NOT NULL REFERENCES events(event_id),
    primary_label  TEXT NOT NULL,
    cause          TEXT,
    note           TEXT NOT NULL DEFAULT '',
    reviewer       TEXT NOT NULL,
    reviewed_at    TEXT NOT NULL
);
"""


class ReviewStore:
    """Persist EvidenceRecords and ReviewLabels; query the review queue."""

    def __init__(self, db_path: str | Path) -> None:
        self._path = Path(db_path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._con = sqlite3.connect(str(self._path))
        self._con.execute("PRAGMA foreign_keys = ON")
        self._con.executescript(_DDL)
        self._con.commit()

    # ------------------------------------------------------------------
    # Events
    # ------------------------------------------------------------------

    def save_event(self, record: EvidenceRecord) -> None:
        """Persist an EvidenceRecord.  Silently ignored if event_id already exists."""
        self._con.execute(
            """
            INSERT OR IGNORE INTO events
                (event_id, camera_id, template_id, procedure_id, procedure_version,
                 entry_ts, exit_ts, dwell_s, rule_text, severity,
                 clip_path, overlay_path, created_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                record.event_id,
                record.camera_id,
                record.template_id,
                record.procedure_id,
                record.procedure_version,
                record.entry_timestamp_s,
                record.exit_timestamp_s,
                record.dwell_s,
                record.rule_text,
                record.severity,
                record.clip_path,
                record.overlay_path,
                datetime.now(timezone.utc).isoformat(),
            ),
        )
        self._con.commit()

    # ------------------------------------------------------------------
    # Review queue
    # ------------------------------------------------------------------

    def next_unlabelled(self) -> dict | None:
        """Return the oldest event that has no label, or None if queue is empty."""
        row = self._con.execute(
            """
            SELECT e.event_id, e.camera_id, e.template_id, e.procedure_id,
                   e.entry_ts, e.exit_ts, e.dwell_s,
                   e.rule_text, e.clip_path, e.overlay_path
            FROM   events e
            LEFT JOIN review_labels r ON r.event_id = e.event_id
            WHERE  r.label_id IS NULL
            ORDER  BY e.entry_ts
            LIMIT  1
            """
        ).fetchone()
        if row is None:
            return None
        cols = [
            "event_id", "camera_id", "template_id", "procedure_id",
            "entry_ts", "exit_ts", "dwell_s",
            "rule_text", "clip_path", "overlay_path",
        ]
        return dict(zip(cols, row))

    # ------------------------------------------------------------------
    # Labels
    # ------------------------------------------------------------------

    def save_label(self, label: ReviewLabel) -> None:
        """Persist a ReviewLabel.  The event_id must already exist in events."""
        self._con.execute(
            """
            INSERT INTO review_labels
                (event_id, primary_label, cause, note, reviewer, reviewed_at)
            VALUES (?,?,?,?,?,?)
            """,
            (
                label.event_id,
                label.primary.value,
                label.cause.value if label.cause else None,
                label.note,
                label.reviewer,
                label.reviewed_at.isoformat(),
            ),
        )
        self._con.commit()

    # ------------------------------------------------------------------
    # Summary
    # ------------------------------------------------------------------

    def summary(self) -> dict:
        """Return high-level counts used by Layer 8 reporting."""
        (total,) = self._con.execute("SELECT COUNT(*) FROM events").fetchone()
        (reviewed,) = self._con.execute(
            "SELECT COUNT(DISTINCT event_id) FROM review_labels"
        ).fetchone()
        (correct,) = self._con.execute(
            "SELECT COUNT(*) FROM review_labels WHERE primary_label = 'CORRECT'"
        ).fetchone()
        return {"total": total, "reviewed": reviewed, "correct": correct}

    def close(self) -> None:
        self._con.close()
