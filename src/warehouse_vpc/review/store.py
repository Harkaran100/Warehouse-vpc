"""SQLite-backed store for shadow-mode events and review labels — Layer 7.

Two tables:
  events        — immutable system results, written once per EvidenceRecord.
  review_labels — human labels, written later by the review CLI.

Keeping them separate enforces FR-079: the original system result is never
erased or mutated when a human correction is added.

Exact duplicate records are idempotent. Reusing an event ID for different
immutable content is rejected so traceability cannot be silently overwritten.
"""
from __future__ import annotations

import dataclasses
import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from warehouse_vpc.evidence.model import EvidenceRecord
from warehouse_vpc.review.model import ReviewLabel
from warehouse_vpc.zones.model import LocationProfile

_DDL = """
CREATE TABLE IF NOT EXISTS location_profiles (
    location_profile_id TEXT NOT NULL,
    version             INTEGER NOT NULL,
    content_hash        TEXT NOT NULL,
    snapshot_json       TEXT NOT NULL,
    registered_at       TEXT NOT NULL,
    PRIMARY KEY (location_profile_id, version)
);

CREATE TABLE IF NOT EXISTS events (
    event_id          TEXT PRIMARY KEY,
    camera_id         TEXT NOT NULL,
    template_id       TEXT NOT NULL,
    procedure_id      TEXT NOT NULL,
    procedure_version INTEGER NOT NULL,
    location_profile_id      TEXT NOT NULL,
    location_profile_version INTEGER NOT NULL,
    location_profile_hash    TEXT NOT NULL,
    profile_snapshot_path    TEXT NOT NULL,
    event_schema_version     INTEGER NOT NULL,
    entry_ts          REAL NOT NULL,
    exit_ts           REAL NOT NULL,
    dwell_s           REAL NOT NULL,
    rule_text         TEXT NOT NULL,
    severity          TEXT NOT NULL,
    clip_path         TEXT,
    overlay_path      TEXT,
    created_at        TEXT NOT NULL,
    record_json       TEXT NOT NULL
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

_EVENT_MIGRATION_COLUMNS = {
    "location_profile_id": "TEXT",
    "location_profile_version": "INTEGER",
    "location_profile_hash": "TEXT",
    "profile_snapshot_path": "TEXT",
    "event_schema_version": "INTEGER",
    "record_json": "TEXT",
}


class ReviewStore:
    """Persist EvidenceRecords and ReviewLabels; query the review queue."""

    def __init__(self, db_path: str | Path) -> None:
        self._path = Path(db_path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._con = sqlite3.connect(str(self._path))
        self._con.execute("PRAGMA foreign_keys = ON")
        self._con.executescript(_DDL)
        self._migrate_legacy_events_table()
        self._con.commit()

    def _migrate_legacy_events_table(self) -> None:
        """Add traceability columns without inventing values for old events."""
        columns = {
            row[1] for row in self._con.execute("PRAGMA table_info(events)")
        }
        for name, sql_type in _EVENT_MIGRATION_COLUMNS.items():
            if name not in columns:
                self._con.execute(
                    f"ALTER TABLE events ADD COLUMN {name} {sql_type}"
                )
        self._con.execute("PRAGMA user_version = 2")

    # ------------------------------------------------------------------
    # Location profiles
    # ------------------------------------------------------------------

    def register_location_profile(self, profile: LocationProfile) -> None:
        """Register one immutable profile version or validate an existing one.

        Reusing the same profile ID/version with different content is rejected
        before any new event can be stored under ambiguous semantics.
        """
        existing = self._con.execute(
            """
            SELECT content_hash
            FROM location_profiles
            WHERE location_profile_id = ? AND version = ?
            """,
            (profile.location_profile_id, profile.version),
        ).fetchone()
        if existing is not None:
            if existing[0] != profile.content_hash:
                raise ValueError(
                    "Location profile version conflict: "
                    f"'{profile.location_profile_id}' v{profile.version} is "
                    f"already registered with hash {existing[0]}, but the "
                    f"loaded content has hash {profile.content_hash}. Increment "
                    "the profile version before using changed configuration."
                )
            return

        self._con.execute(
            """
            INSERT INTO location_profiles
                (location_profile_id, version, content_hash, snapshot_json,
                 registered_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                profile.location_profile_id,
                profile.version,
                profile.content_hash,
                profile.snapshot_json(),
                datetime.now(UTC).isoformat(),
            ),
        )
        self._con.commit()

    # ------------------------------------------------------------------
    # Events
    # ------------------------------------------------------------------

    def save_event(self, record: EvidenceRecord) -> bool:
        """Persist an event; return True only when a new row is inserted."""
        profile = self._con.execute(
            """
            SELECT content_hash FROM location_profiles
            WHERE location_profile_id = ? AND version = ?
            """,
            (record.location_profile_id, record.location_profile_version),
        ).fetchone()
        if profile is None:
            raise ValueError(
                f"Location profile '{record.location_profile_id}' "
                f"v{record.location_profile_version} is not registered"
            )
        if profile[0] != record.location_profile_hash:
            raise ValueError(
                "EvidenceRecord location_profile_hash does not match the "
                "registered profile version"
            )

        record_dict = dataclasses.asdict(record)
        record_dict["mode"] = record.mode.value
        record_dict["outcome"] = record.outcome.value
        record_json = json.dumps(
            record_dict,
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        )

        existing = self._con.execute(
            "SELECT record_json FROM events WHERE event_id = ?",
            (record.event_id,),
        ).fetchone()
        if existing is not None:
            if existing[0] == record_json:
                return False
            raise ValueError(
                f"Event ID collision for '{record.event_id}': existing event "
                "has different immutable content"
            )

        self._con.execute(
            """
            INSERT INTO events
                (event_id, camera_id, template_id, procedure_id, procedure_version,
                 location_profile_id, location_profile_version,
                 location_profile_hash, profile_snapshot_path,
                 event_schema_version,
                 entry_ts, exit_ts, dwell_s, rule_text, severity,
                 clip_path, overlay_path, created_at, record_json)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                record.event_id,
                record.camera_id,
                record.template_id,
                record.procedure_id,
                record.procedure_version,
                record.location_profile_id,
                record.location_profile_version,
                record.location_profile_hash,
                record.location_profile_snapshot_path,
                record.schema_version,
                record.entry_timestamp_s,
                record.exit_timestamp_s,
                record.dwell_s,
                record.rule_text,
                record.severity,
                record.clip_path,
                record.overlay_path,
                record.created_at,
                record_json,
            ),
        )
        self._con.commit()
        return True

    # ------------------------------------------------------------------
    # Review queue
    # ------------------------------------------------------------------

    def next_unlabelled(self) -> dict | None:
        """Return the oldest event that has no label, or None if queue is empty."""
        row = self._con.execute(
            """
            SELECT e.event_id, e.camera_id, e.template_id, e.procedure_id,
                   e.procedure_version, e.location_profile_id,
                   e.location_profile_version, e.location_profile_hash,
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
            "procedure_version", "location_profile_id",
            "location_profile_version", "location_profile_hash",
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
