"""SQLite-backed lifecycle, traceability, and review storage — Layer 7.

``events`` keeps the current lifecycle snapshot, ``event_transitions`` keeps
its append-only history, and ``review_labels`` remains separate human input.
Exact repeats are idempotent; identity changes and backwards transitions are
rejected rather than silently overwriting traceability.
"""
from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

from warehouse_vpc.evidence.model import EvidenceRecord
from warehouse_vpc.review.model import ReviewLabel
from warehouse_vpc.vpd.model import ProcedureConfig
from warehouse_vpc.zones.model import LocationProfile

CURRENT_SCHEMA_VERSION = 5
EvidenceChecker = Callable[[str], str | None]
RecordPayload = dict[str, Any]

_TABLE_DDL = (
    """CREATE TABLE IF NOT EXISTS location_profiles (
    location_profile_id TEXT NOT NULL,
    version             INTEGER NOT NULL,
    content_hash        TEXT NOT NULL,
    snapshot_json       TEXT NOT NULL,
    registered_at       TEXT NOT NULL,
    PRIMARY KEY (location_profile_id, version)
)
""",
    """CREATE TABLE IF NOT EXISTS procedures (
    procedure_id  TEXT NOT NULL,
    version       INTEGER NOT NULL,
    content_hash  TEXT NOT NULL,
    snapshot_json TEXT NOT NULL,
    registered_at TEXT NOT NULL,
    PRIMARY KEY (procedure_id, version)
)
""",
    """CREATE TABLE IF NOT EXISTS events (
    event_id          TEXT PRIMARY KEY,
    occurrence_id     TEXT NOT NULL,
    source_kind       TEXT NOT NULL,
    source_asset_id   TEXT,
    processing_run_id TEXT NOT NULL,
    stream_session_id TEXT,
    camera_id         TEXT NOT NULL,
    template_id       TEXT NOT NULL,
    procedure_id      TEXT NOT NULL,
    procedure_version INTEGER NOT NULL,
    procedure_hash    TEXT,
    procedure_snapshot_path TEXT,
    location_profile_id      TEXT NOT NULL,
    location_profile_version INTEGER NOT NULL,
    location_profile_hash    TEXT NOT NULL,
    profile_snapshot_path    TEXT NOT NULL,
    event_schema_version     INTEGER NOT NULL,
    entry_ts          REAL NOT NULL,
    violation_ts      REAL NOT NULL,
    observed_through_ts REAL NOT NULL,
    exit_ts           REAL,
    dwell_s           REAL NOT NULL,
    dwell_status      TEXT NOT NULL,
    event_status      TEXT NOT NULL,
    termination_reason TEXT,
    evidence_status   TEXT NOT NULL,
    evidence_end_reason TEXT,
    clip_start_ts     REAL,
    clip_end_ts       REAL,
    rule_text         TEXT NOT NULL,
    severity          TEXT NOT NULL,
    clip_path         TEXT,
    overlay_path      TEXT,
    created_at        TEXT NOT NULL,
    updated_at        TEXT NOT NULL,
    record_json       TEXT NOT NULL
)
""",
    """CREATE TABLE IF NOT EXISTS event_transitions (
    event_id       TEXT NOT NULL REFERENCES events(event_id),
    sequence       INTEGER NOT NULL,
    recorded_at    TEXT NOT NULL,
    record_json    TEXT NOT NULL,
    PRIMARY KEY (event_id, sequence)
)
""",
    """CREATE TABLE IF NOT EXISTS review_labels (
    label_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id       TEXT NOT NULL REFERENCES events(event_id),
    primary_label  TEXT NOT NULL,
    cause          TEXT,
    note           TEXT NOT NULL DEFAULT '',
    reviewer       TEXT NOT NULL,
    reviewed_at    TEXT NOT NULL
)
""",
)

_INDEX_DDL = (
    """CREATE INDEX IF NOT EXISTS idx_events_review_queue
       ON events(evidence_status, created_at, entry_ts, event_id)""",
    """CREATE UNIQUE INDEX IF NOT EXISTS uq_review_labels_event
       ON review_labels(event_id)""",
)

_EVENT_MIGRATION_COLUMNS = {
    "occurrence_id": "TEXT",
    "source_kind": "TEXT",
    "source_asset_id": "TEXT",
    "processing_run_id": "TEXT",
    "stream_session_id": "TEXT",
    "procedure_hash": "TEXT",
    "procedure_snapshot_path": "TEXT",
    "location_profile_id": "TEXT",
    "location_profile_version": "INTEGER",
    "location_profile_hash": "TEXT",
    "profile_snapshot_path": "TEXT",
    "event_schema_version": "INTEGER",
    "record_json": "TEXT",
    "violation_ts": "REAL",
    "observed_through_ts": "REAL",
    "dwell_status": "TEXT",
    "event_status": "TEXT",
    "termination_reason": "TEXT",
    "evidence_status": "TEXT",
    "evidence_end_reason": "TEXT",
    "clip_start_ts": "REAL",
    "clip_end_ts": "REAL",
    "updated_at": "TEXT",
}


class ReviewStore:
    """Persist EvidenceRecords and ReviewLabels; query the review queue."""

    def __init__(
        self,
        db_path: str | Path,
        *,
        evidence_checker: EvidenceChecker | None = None,
    ) -> None:
        self._path = Path(db_path)
        self._evidence_checker = evidence_checker or self._local_evidence_issue
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._con = sqlite3.connect(str(self._path))
        schema_version = self._con.execute("PRAGMA user_version").fetchone()[0]
        if schema_version > CURRENT_SCHEMA_VERSION:
            self._con.close()
            raise RuntimeError(
                f"Database schema version {schema_version} is newer than this "
                f"application supports ({CURRENT_SCHEMA_VERSION}); refusing to "
                "open it with older code"
            )
        try:
            self._migrate_schema(schema_version)
            self._con.execute("PRAGMA foreign_keys = ON")
            violations = self._con.execute("PRAGMA foreign_key_check").fetchall()
            if violations:
                raise RuntimeError(
                    f"Foreign-key check failed after schema migration: {violations}"
                )
        except BaseException:
            self._con.rollback()
            self._con.close()
            raise

    def _migrate_schema(self, starting_version: int) -> None:
        """Atomically advance an older schema without ever moving backwards."""
        if starting_version == CURRENT_SCHEMA_VERSION:
            self._con.execute("PRAGMA foreign_keys = ON")
            return

        self._con.execute("PRAGMA foreign_keys = OFF")
        try:
            self._con.execute("BEGIN IMMEDIATE")
            for statement in _TABLE_DDL:
                self._con.execute(statement)
            self._migrate_legacy_events_table()
            duplicates = self._con.execute(
                """
                SELECT event_id, COUNT(*)
                FROM review_labels
                GROUP BY event_id
                HAVING COUNT(*) > 1
                ORDER BY event_id
                """
            ).fetchall()
            if duplicates:
                sample = ", ".join(
                    f"{event_id} ({count} labels)"
                    for event_id, count in duplicates[:5]
                )
                raise RuntimeError(
                    "Cannot migrate review_labels to one-label-per-event: "
                    f"duplicate reviews exist for {sample}. Resolve them "
                    "explicitly before retrying the migration."
                )
            for statement in _INDEX_DDL:
                self._con.execute(statement)
            self._con.execute(f"PRAGMA user_version = {CURRENT_SCHEMA_VERSION}")
            self._con.commit()
        except BaseException:
            self._con.rollback()
            raise
        finally:
            self._con.execute("PRAGMA foreign_keys = ON")

    def _migrate_legacy_events_table(self) -> None:
        """Add lifecycle columns and make a legacy exit timestamp nullable."""
        columns = {
            row[1] for row in self._con.execute("PRAGMA table_info(events)")
        }
        for name, sql_type in _EVENT_MIGRATION_COLUMNS.items():
            if name not in columns:
                self._con.execute(
                    f"ALTER TABLE events ADD COLUMN {name} {sql_type}"
                )

        # Existing v1/v2 rows were finalized only after an assumed exit. Keep
        # their historical values, but mark them as legacy exact/complete so
        # new lifecycle queries remain usable without fabricating new facts.
        self._con.execute(
            """
            UPDATE events
            SET violation_ts = COALESCE(violation_ts, entry_ts),
                observed_through_ts = COALESCE(observed_through_ts, exit_ts),
                dwell_status = COALESCE(dwell_status, 'EXACT'),
                event_status = COALESCE(event_status, 'RESOLVED'),
                termination_reason = COALESCE(termination_reason, 'LEGACY_EXIT'),
                evidence_status = COALESCE(evidence_status, 'COMPLETE'),
                evidence_end_reason = COALESCE(
                    evidence_end_reason, 'POLICY_COMPLETE'
                ),
                updated_at = COALESCE(updated_at, created_at)
            """
        )

        exit_info = next(
            row for row in self._con.execute("PRAGMA table_info(events)")
            if row[1] == "exit_ts"
        )
        if exit_info[3]:
            self._rebuild_events_with_nullable_exit()

    def _rebuild_events_with_nullable_exit(self) -> None:
        """Rebuild a legacy table inside the active migration transaction."""
        self._con.execute(
            """CREATE TABLE events_migrated (
                    event_id          TEXT PRIMARY KEY,
                    occurrence_id     TEXT,
                    source_kind       TEXT,
                    source_asset_id   TEXT,
                    processing_run_id TEXT,
                    stream_session_id TEXT,
                    camera_id         TEXT NOT NULL,
                    template_id       TEXT NOT NULL,
                    procedure_id      TEXT NOT NULL,
                    procedure_version INTEGER NOT NULL,
                    procedure_hash    TEXT,
                    procedure_snapshot_path TEXT,
                    location_profile_id      TEXT,
                    location_profile_version INTEGER,
                    location_profile_hash    TEXT,
                    profile_snapshot_path    TEXT,
                    event_schema_version     INTEGER,
                    entry_ts          REAL NOT NULL,
                    violation_ts      REAL,
                    observed_through_ts REAL,
                    exit_ts           REAL,
                    dwell_s           REAL NOT NULL,
                    dwell_status      TEXT,
                    event_status      TEXT,
                    termination_reason TEXT,
                    evidence_status   TEXT,
                    evidence_end_reason TEXT,
                    clip_start_ts     REAL,
                    clip_end_ts       REAL,
                    rule_text         TEXT NOT NULL,
                    severity          TEXT NOT NULL,
                    clip_path         TEXT,
                    overlay_path      TEXT,
                    created_at        TEXT NOT NULL,
                    updated_at        TEXT,
                    record_json       TEXT
                )"""
        )
        self._con.execute(
            """INSERT INTO events_migrated
                SELECT event_id, occurrence_id, source_kind, source_asset_id,
                       processing_run_id, stream_session_id,
                       camera_id, template_id, procedure_id,
                       procedure_version, procedure_hash,
                       procedure_snapshot_path, location_profile_id,
                       location_profile_version, location_profile_hash,
                       profile_snapshot_path, event_schema_version,
                       entry_ts, violation_ts, observed_through_ts, exit_ts,
                       dwell_s, dwell_status, event_status,
                       termination_reason, evidence_status,
                       evidence_end_reason, clip_start_ts, clip_end_ts,
                       rule_text, severity, clip_path, overlay_path,
                       created_at, updated_at, record_json
                FROM events"""
        )
        self._con.execute("DROP TABLE events")
        self._con.execute("ALTER TABLE events_migrated RENAME TO events")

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

    def register_procedure(self, procedure: ProcedureConfig) -> None:
        """Register one immutable procedure version or validate an existing one."""
        existing = self._con.execute(
            """
            SELECT content_hash
            FROM procedures
            WHERE procedure_id = ? AND version = ?
            """,
            (procedure.procedure_id, procedure.version),
        ).fetchone()
        if existing is not None:
            if existing[0] != procedure.content_hash:
                raise ValueError(
                    "Procedure version conflict: "
                    f"'{procedure.procedure_id}' v{procedure.version} is already "
                    f"registered with hash {existing[0]}, but the loaded content "
                    f"has hash {procedure.content_hash}. Increment the procedure "
                    "version before using changed rule semantics."
                )
            return

        self._con.execute(
            """
            INSERT INTO procedures
                (procedure_id, version, content_hash, snapshot_json, registered_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                procedure.procedure_id,
                procedure.version,
                procedure.content_hash,
                procedure.snapshot_json(),
                datetime.now(UTC).isoformat(),
            ),
        )
        self._con.commit()

    # ------------------------------------------------------------------
    # Events
    # ------------------------------------------------------------------

    def save_event(self, record: EvidenceRecord) -> bool:
        """Atomically persist an event and transition with rollback on failure."""
        try:
            inserted = self._save_event_transaction(record)
            self._con.commit()
        except BaseException:
            self._con.rollback()
            raise
        return inserted

    def _save_event_transaction(self, record: EvidenceRecord) -> bool:
        """Apply one event snapshot inside the caller-owned transaction."""
        procedure = self._con.execute(
            """
            SELECT content_hash, snapshot_json FROM procedures
            WHERE procedure_id = ? AND version = ?
            """,
            (record.procedure_id, record.procedure_version),
        ).fetchone()
        if record.procedure_hash is None:
            if record.schema_version >= 5:
                raise ValueError(
                    "Schema-v5 EvidenceRecord is missing procedure_hash"
                )
        else:
            if procedure is None:
                raise ValueError(
                    f"Procedure '{record.procedure_id}' "
                    f"v{record.procedure_version} is not registered"
                )
            if procedure[0] != record.procedure_hash:
                raise ValueError(
                    "EvidenceRecord procedure_hash does not match the registered "
                    "procedure version"
                )
            try:
                registered_procedure = ProcedureConfig.model_validate_json(procedure[1])
            except ValueError as exc:
                raise RuntimeError(
                    "Registered procedure snapshot is invalid for "
                    f"'{record.procedure_id}' v{record.procedure_version}"
                ) from exc
            if registered_procedure.content_hash != record.procedure_hash:
                raise RuntimeError(
                    "Registered procedure snapshot content does not match its hash"
                )

        profile = self._con.execute(
            """
            SELECT content_hash, snapshot_json FROM location_profiles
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
        try:
            registered_profile = LocationProfile.model_validate_json(profile[1])
        except ValueError as exc:
            raise RuntimeError(
                "Registered location-profile snapshot is invalid for "
                f"'{record.location_profile_id}' "
                f"v{record.location_profile_version}"
            ) from exc
        if registered_profile.camera_id != record.camera_id:
            raise ValueError(
                "EvidenceRecord camera/profile mismatch: event camera "
                f"'{record.camera_id}' does not match camera "
                f"'{registered_profile.camera_id}' declared by location profile "
                f"'{record.location_profile_id}' "
                f"v{record.location_profile_version}"
            )

        record_dict = record.to_dict()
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
            if existing[0] is None:
                raise ValueError(
                    f"Event ID collision for legacy event '{record.event_id}'"
                )
            self._validate_lifecycle_advance(
                json.loads(existing[0]),
                record_dict,
                record.event_id,
            )
            self._con.execute(
                """
                UPDATE events
                SET violation_ts = ?, observed_through_ts = ?, exit_ts = ?,
                    dwell_s = ?, dwell_status = ?, event_status = ?,
                    termination_reason = ?, evidence_status = ?,
                    evidence_end_reason = ?, clip_start_ts = ?, clip_end_ts = ?,
                    clip_path = ?, overlay_path = ?, updated_at = ?,
                    record_json = ?
                WHERE event_id = ?
                """,
                (
                    record.violation_timestamp_s,
                    record.observed_through_timestamp_s,
                    self._resolved_exit_timestamp(record),
                    record.dwell_s,
                    record.dwell_status.value,
                    record.event_status.value,
                    (
                        record.termination_reason.value
                        if record.termination_reason is not None
                        else None
                    ),
                    record.evidence_status.value,
                    (
                        record.evidence_end_reason.value
                        if record.evidence_end_reason is not None
                        else None
                    ),
                    record.clip_start_timestamp_s,
                    record.clip_end_timestamp_s,
                    record.clip_path,
                    record.overlay_path,
                    record.updated_at,
                    record_json,
                    record.event_id,
                ),
            )
            inserted = False
        else:
            self._con.execute(
                """
                INSERT INTO events
                    (event_id, occurrence_id, source_kind, source_asset_id,
                     processing_run_id, stream_session_id,
                     camera_id, template_id, procedure_id,
                     procedure_version, procedure_hash,
                     procedure_snapshot_path, location_profile_id,
                     location_profile_version, location_profile_hash,
                     profile_snapshot_path, event_schema_version,
                     entry_ts, violation_ts, observed_through_ts, exit_ts,
                     dwell_s, dwell_status, event_status, termination_reason,
                     evidence_status, evidence_end_reason, clip_start_ts,
                     clip_end_ts, rule_text, severity, clip_path, overlay_path,
                     created_at, updated_at, record_json)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    record.event_id,
                    record.occurrence_id,
                    record.source_kind.value,
                    record.source_asset_id,
                    record.processing_run_id,
                    record.stream_session_id,
                    record.camera_id,
                    record.template_id,
                    record.procedure_id,
                    record.procedure_version,
                    record.procedure_hash,
                    record.procedure_snapshot_path,
                    record.location_profile_id,
                    record.location_profile_version,
                    record.location_profile_hash,
                    record.location_profile_snapshot_path,
                    record.schema_version,
                    record.entry_timestamp_s,
                    record.violation_timestamp_s,
                    record.observed_through_timestamp_s,
                    self._resolved_exit_timestamp(record),
                    record.dwell_s,
                    record.dwell_status.value,
                    record.event_status.value,
                    (
                        record.termination_reason.value
                        if record.termination_reason is not None
                        else None
                    ),
                    record.evidence_status.value,
                    (
                        record.evidence_end_reason.value
                        if record.evidence_end_reason is not None
                        else None
                    ),
                    record.clip_start_timestamp_s,
                    record.clip_end_timestamp_s,
                    record.rule_text,
                    record.severity,
                    record.clip_path,
                    record.overlay_path,
                    record.created_at,
                    record.updated_at,
                    record_json,
                ),
            )
            inserted = True

        next_sequence = self._con.execute(
            """
            SELECT COALESCE(MAX(sequence), 0) + 1
            FROM event_transitions WHERE event_id = ?
            """,
            (record.event_id,),
        ).fetchone()[0]
        self._con.execute(
            """
            INSERT INTO event_transitions
                (event_id, sequence, recorded_at, record_json)
            VALUES (?, ?, ?, ?)
            """,
            (record.event_id, next_sequence, record.updated_at, record_json),
        )
        return inserted

    @staticmethod
    def _resolved_exit_timestamp(record: EvidenceRecord) -> float | None:
        """Populate the legacy exit column only for a genuine resolution."""
        if record.event_status.value == "RESOLVED":
            return cast(float, record.event_status_timestamp_s)
        return None

    @staticmethod
    def _validate_lifecycle_advance(
        previous: RecordPayload,
        current: RecordPayload,
        event_id: str,
    ) -> None:
        """Reject identity collisions and backwards lifecycle transitions."""
        immutable = (
            "event_id",
            "occurrence_id",
            "source_kind",
            "source_asset_id",
            "processing_run_id",
            "stream_session_id",
            "camera_id",
            "procedure_id",
            "procedure_version",
            "procedure_hash",
            "procedure_snapshot_path",
            "location_profile_id",
            "location_profile_version",
            "location_profile_hash",
            "template_id",
            "mode",
            "outcome",
            "track_id",
            "zone_id",
            "entity_category",
            "rule_text",
            "severity",
            "entry_timestamp_s",
            "violation_timestamp_s",
            "wall_time_violation",
            "created_at",
            "overlay_path",
            "location_profile_snapshot_path",
            "schema_version",
        )
        changed = [key for key in immutable if previous.get(key) != current.get(key)]
        if changed:
            raise ValueError(
                f"Event ID collision for '{event_id}': immutable fields changed: "
                + ", ".join(changed)
            )

        old_event = previous["event_status"]
        new_event = current["event_status"]
        if old_event != "OPEN" and new_event != old_event:
            raise ValueError(
                f"Event '{event_id}' cannot transition {old_event} -> {new_event}"
            )

        evidence_rank = {
            "CAPTURING": 0,
            "COMPLETE": 1,
            "TRUNCATED": 1,
            "FAILED": 1,
        }
        old_evidence = previous["evidence_status"]
        new_evidence = current["evidence_status"]
        if evidence_rank[new_evidence] < evidence_rank[old_evidence]:
            raise ValueError(
                f"Event '{event_id}' evidence cannot transition "
                f"{old_evidence} -> {new_evidence}"
            )
        if old_evidence != "CAPTURING" and new_evidence != old_evidence:
            raise ValueError(
                f"Event '{event_id}' evidence is already terminal as "
                f"{old_evidence}"
            )
        if old_evidence != "CAPTURING":
            artifact_fields = (
                "evidence_end_reason",
                "clip_start_timestamp_s",
                "clip_end_timestamp_s",
                "clip_path",
            )
            changed_artifacts = [
                key
                for key in artifact_fields
                if previous.get(key) != current.get(key)
            ]
            if changed_artifacts:
                raise ValueError(
                    f"Event '{event_id}' terminal evidence artifact is immutable: "
                    + ", ".join(changed_artifacts)
                )

        if (
            current["observed_through_timestamp_s"]
            < previous["observed_through_timestamp_s"]
        ):
            raise ValueError(f"Event '{event_id}' observed time moved backwards")

    # ------------------------------------------------------------------
    # Review queue
    # ------------------------------------------------------------------

    def next_unlabelled(
        self,
        *,
        exclude_event_ids: set[str] | None = None,
    ) -> RecordPayload | None:
        """Return the oldest unlabelled event and its current evidence availability."""
        rows = self._con.execute(
            """
            SELECT e.event_id, e.occurrence_id, e.source_kind,
                   e.source_asset_id, e.processing_run_id, e.stream_session_id,
                   e.camera_id, e.template_id, e.procedure_id,
                   e.procedure_version, e.procedure_hash, e.location_profile_id,
                   e.location_profile_version, e.location_profile_hash,
                   e.entry_ts, e.violation_ts, e.observed_through_ts,
                   e.exit_ts, e.dwell_s, e.dwell_status, e.event_status,
                   e.termination_reason, e.evidence_status,
                   e.evidence_end_reason, e.clip_start_ts, e.clip_end_ts,
                   e.rule_text, e.clip_path, e.overlay_path
            FROM   events e
            LEFT JOIN review_labels r ON r.event_id = e.event_id
            WHERE  r.label_id IS NULL
              AND  e.evidence_status IN ('COMPLETE', 'TRUNCATED')
            ORDER  BY e.created_at, e.entry_ts, e.event_id
            """
        )
        cols = [
            "event_id", "occurrence_id", "source_kind", "source_asset_id",
            "processing_run_id", "stream_session_id", "camera_id",
            "template_id", "procedure_id",
            "procedure_version", "procedure_hash", "location_profile_id",
            "location_profile_version", "location_profile_hash",
            "entry_ts", "violation_ts", "observed_through_ts", "exit_ts",
            "dwell_s", "dwell_status", "event_status", "termination_reason",
            "evidence_status", "evidence_end_reason", "clip_start_ts",
            "clip_end_ts",
            "rule_text", "clip_path", "overlay_path",
        ]
        excluded = exclude_event_ids or set()
        for row in rows:
            event = dict(zip(cols, row))
            if event["event_id"] in excluded:
                continue
            issue = self._evidence_issue(event["clip_path"])
            event["review_available"] = issue is None
            event["review_blocked_reason"] = issue
            return event
        return None

    # ------------------------------------------------------------------
    # Labels
    # ------------------------------------------------------------------

    def save_label(self, label: ReviewLabel) -> None:
        """Persist a label only for evidence that reached a reviewable state."""
        try:
            event = self._con.execute(
                "SELECT evidence_status, clip_path FROM events WHERE event_id = ?",
                (label.event_id,),
            ).fetchone()
            if event is None:
                raise ValueError(
                    f"Cannot review unknown event '{label.event_id}'"
                )
            if event[0] not in {"COMPLETE", "TRUNCATED"}:
                raise ValueError(
                    f"Event '{label.event_id}' is not reviewable: evidence "
                    f"status is {event[0]}; expected COMPLETE or TRUNCATED"
                )
            if self._con.execute(
                "SELECT 1 FROM review_labels WHERE event_id = ?",
                (label.event_id,),
            ).fetchone() is not None:
                raise ValueError(
                    f"Event '{label.event_id}' has already been reviewed"
                )
            issue = self._evidence_issue(event[1])
            if issue is not None:
                raise ValueError(
                    f"Event '{label.event_id}' is not reviewable: evidence "
                    f"unavailable ({issue})"
                )
            try:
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
            except sqlite3.IntegrityError as exc:
                if "review_labels.event_id" in str(exc):
                    raise ValueError(
                        f"Event '{label.event_id}' has already been reviewed"
                    ) from exc
                raise
            self._con.commit()
        except BaseException:
            self._con.rollback()
            raise

    # ------------------------------------------------------------------
    # Summary
    # ------------------------------------------------------------------

    def summary(self) -> dict[str, int]:
        """Return high-level counts used by Layer 8 reporting."""
        (total,) = self._con.execute(
            """
            SELECT COUNT(*) FROM events
            WHERE evidence_status IN ('COMPLETE', 'TRUNCATED')
            """
        ).fetchone()
        (reviewed,) = self._con.execute(
            """
            SELECT COUNT(DISTINCT r.event_id)
            FROM review_labels r
            JOIN events e ON e.event_id = r.event_id
            WHERE e.evidence_status IN ('COMPLETE', 'TRUNCATED')
            """
        ).fetchone()
        (correct,) = self._con.execute(
            """
            SELECT COUNT(*)
            FROM review_labels r
            JOIN events e ON e.event_id = r.event_id
            WHERE r.primary_label = 'CORRECT'
              AND e.evidence_status IN ('COMPLETE', 'TRUNCATED')
            """
        ).fetchone()
        return {
            "total": cast(int, total),
            "reviewed": cast(int, reviewed),
            "correct": cast(int, correct),
        }

    def close(self) -> None:
        self._con.close()

    def _evidence_issue(self, clip_path: str | None) -> str | None:
        if clip_path is None or not clip_path.strip():
            return "the event has no clip path"
        try:
            return self._evidence_checker(clip_path)
        except OSError as exc:
            return f"availability check failed: {exc}"

    @staticmethod
    def _local_evidence_issue(clip_path: str) -> str | None:
        """Return why a local clip cannot be reviewed, or None when available."""
        if "://" in clip_path:
            return (
                "no availability checker is configured for non-local evidence "
                f"URI '{clip_path}'"
            )
        path = Path(clip_path).expanduser()
        if not path.exists():
            return f"clip does not exist at '{path}'"
        if not path.is_file():
            return f"clip path is not a file: '{path}'"
        if path.stat().st_size == 0:
            return f"clip is empty: '{path}'"
        if not os.access(path, os.R_OK):
            return f"clip is not readable: '{path}'"
        return None
