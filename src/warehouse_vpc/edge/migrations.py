"""Ordered, transactional migrations for the Phase 1 edge operational store.

This registry is deliberately independent of the Phase 0 ``ReviewStore``
schema.  A Phase 0 database is an import source, never an earlier version of
this database.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

CURRENT_SCHEMA_VERSION = 19


class EdgeMigrationError(RuntimeError):
    """An edge schema could not be migrated without ambiguity."""


class NewerEdgeSchemaError(EdgeMigrationError):
    """The database was created by newer edge-agent code."""


class InvalidEdgeSchemaError(EdgeMigrationError):
    """The schema version, migration ledger, or database contents disagree."""


class Phase0ImportRequiredError(EdgeMigrationError):
    """A Phase 0 review database was supplied as an operational database."""


_MIGRATION_SQL_STATEMENTS = frozenset({"ALTER", "CREATE", "DELETE", "INSERT", "UPDATE"})


@dataclass(frozen=True)
class MigrationResult:
    """Materialized migration result without a cursor or connection escape."""

    rows: tuple[tuple[Any, ...], ...]
    rowcount: int
    lastrowid: int | None

    def fetchone(self) -> tuple[Any, ...] | None:
        return self.rows[0] if self.rows else None

    def fetchall(self) -> tuple[tuple[Any, ...], ...]:
        return self.rows


class MigrationSession:
    """Restricted schema/data session; the store alone owns SQLite lifecycle."""

    __slots__ = ("__execute_sql",)

    def __init__(self, execute_sql: Callable[[str, Sequence[Any]], sqlite3.Cursor]) -> None:
        self.__execute_sql = execute_sql

    def execute(
        self,
        sql: str,
        parameters: Sequence[Any] = (),
    ) -> MigrationResult:
        statement = sql.lstrip().split(maxsplit=1)
        keyword = statement[0].upper() if statement else ""
        if keyword not in _MIGRATION_SQL_STATEMENTS:
            raise ValueError("Migration sessions accept registered DDL and data mutation only")
        cursor = self.__execute_sql(sql, parameters)
        rows = tuple(tuple(row) for row in cursor.fetchall()) if cursor.description else ()
        return MigrationResult(rows, cursor.rowcount, cursor.lastrowid)


MigrationAction = Callable[[MigrationSession], None]


def _opaque_id_check(
    column: str,
    prefix: str,
    *,
    hex_length: int = 32,
    nullable: bool = False,
) -> str:
    """Return a SQLite CHECK fragment for one ratified opaque identity."""
    prefix_length = len(prefix)
    expression = (
        f"(length({column}) = {prefix_length + hex_length} "
        f"AND substr({column}, 1, {prefix_length}) = '{prefix}' "
        f"AND substr({column}, {prefix_length + 1}) NOT GLOB '*[^0-9a-f]*')"
    )
    return f"({column} IS NULL OR {expression})" if nullable else expression


@dataclass(frozen=True)
class Migration:
    """One exact one-version edge schema transition."""

    from_version: int
    to_version: int
    name: str
    apply: MigrationAction
    requires_recovery_backup: bool = False


def _execute_statements(
    connection: MigrationSession,
    statements: Sequence[str],
) -> None:
    for statement in statements:
        connection.execute(statement)


def _migrate_0_to_1(connection: MigrationSession) -> None:
    _execute_statements(
        connection,
        (
            """CREATE TABLE edge_schema_migrations (
                version     INTEGER PRIMARY KEY CHECK (version > 0),
                name        TEXT NOT NULL UNIQUE,
                applied_at  TEXT NOT NULL
            )""",
            """CREATE TABLE edge_store_metadata (
                singleton         INTEGER PRIMARY KEY CHECK (singleton = 1),
                database_identity TEXT NOT NULL UNIQUE CHECK (
                    length(database_identity) = 64
                    AND database_identity NOT GLOB '*[^0-9a-f]*'
                ),
                created_at        TEXT NOT NULL
            )""",
            """INSERT INTO edge_store_metadata(
                   singleton, database_identity, created_at
               ) VALUES (
                   1, lower(hex(randomblob(32))),
                   strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
               )""",
            f"""CREATE TABLE agent_installations (
                agent_installation_id TEXT PRIMARY KEY,
                organization_id       TEXT,
                facility_id           TEXT,
                site_agent_id         TEXT,
                pairing_state         TEXT NOT NULL CHECK (
                    pairing_state IN (
                        'UNPAIRED', 'PAIRING_PENDING', 'PAIRED', 'EXPIRED',
                        'REVOKED', 'ROTATION_REQUIRED'
                    )
                ),
                schema_version        INTEGER NOT NULL CHECK (schema_version > 0),
                created_at            TEXT NOT NULL,
                updated_at            TEXT NOT NULL,
                CHECK ({_opaque_id_check("agent_installation_id", "inst_")}),
                CHECK ({_opaque_id_check("organization_id", "org_", nullable=True)}),
                CHECK ({_opaque_id_check("facility_id", "fac_", nullable=True)}),
                CHECK ({_opaque_id_check("site_agent_id", "agent_", nullable=True)}),
                UNIQUE (
                    agent_installation_id, organization_id, facility_id
                ),
                CHECK (
                    (
                        organization_id IS NULL
                        AND facility_id IS NULL
                        AND site_agent_id IS NULL
                    ) OR (
                        organization_id IS NOT NULL
                        AND facility_id IS NOT NULL
                        AND site_agent_id IS NOT NULL
                    )
                )
            )""",
            f"""CREATE TABLE cameras (
                camera_id             TEXT PRIMARY KEY,
                agent_installation_id TEXT NOT NULL,
                organization_id       TEXT NOT NULL,
                facility_id           TEXT NOT NULL,
                schema_version        INTEGER NOT NULL CHECK (schema_version > 0),
                created_at            TEXT NOT NULL,
                CHECK ({_opaque_id_check("camera_id", "cam_")}),
                FOREIGN KEY (
                    agent_installation_id, organization_id, facility_id
                ) REFERENCES agent_installations(
                    agent_installation_id, organization_id, facility_id
                ),
                UNIQUE (
                    camera_id, agent_installation_id,
                    organization_id, facility_id
                )
            )""",
            f"""CREATE TABLE configuration_bundles (
                configuration_bundle_id TEXT PRIMARY KEY,
                agent_installation_id    TEXT NOT NULL
                    REFERENCES agent_installations(agent_installation_id),
                organization_id          TEXT NOT NULL,
                facility_id              TEXT NOT NULL,
                configuration_version    INTEGER NOT NULL
                    CHECK (configuration_version > 0),
                schema_version           INTEGER NOT NULL CHECK (schema_version > 0),
                payload_digest           TEXT NOT NULL CHECK (
                    length(payload_digest) = 64
                    AND payload_digest NOT GLOB '*[^0-9a-f]*'
                ),
                canonical_payload        BLOB NOT NULL CHECK (
                    typeof(canonical_payload) = 'blob'
                ),
                received_at              TEXT NOT NULL,
                CHECK ({_opaque_id_check("configuration_bundle_id", "cfg_")}),
                FOREIGN KEY (
                    agent_installation_id, organization_id, facility_id
                ) REFERENCES agent_installations(
                    agent_installation_id, organization_id, facility_id
                ),
                UNIQUE (agent_installation_id, configuration_version),
                UNIQUE (agent_installation_id, configuration_bundle_id)
            )""",
            """CREATE TABLE bundle_pointers (
                agent_installation_id    TEXT PRIMARY KEY
                    REFERENCES agent_installations(agent_installation_id),
                active_bundle_id         TEXT,
                previous_bundle_id       TEXT,
                updated_at               TEXT NOT NULL,
                schema_version          INTEGER NOT NULL CHECK (schema_version > 0),
                FOREIGN KEY (agent_installation_id, active_bundle_id)
                    REFERENCES configuration_bundles(
                        agent_installation_id, configuration_bundle_id
                    ),
                FOREIGN KEY (agent_installation_id, previous_bundle_id)
                    REFERENCES configuration_bundles(
                        agent_installation_id, configuration_bundle_id
                    ),
                CHECK (
                    previous_bundle_id IS NULL OR active_bundle_id IS NOT NULL
                ),
                CHECK (
                    previous_bundle_id IS NULL
                    OR previous_bundle_id <> active_bundle_id
                )
            )""",
            f"""CREATE TABLE credential_metadata (
                credential_id          TEXT NOT NULL,
                credential_version     INTEGER NOT NULL
                    CHECK (credential_version > 0),
                agent_installation_id  TEXT NOT NULL
                    REFERENCES agent_installations(agent_installation_id),
                organization_id        TEXT NOT NULL,
                facility_id            TEXT NOT NULL,
                camera_id              TEXT NOT NULL,
                status                 TEXT NOT NULL CHECK (
                    status IN ('AVAILABLE', 'RECEIVED', 'REVOKED', 'REMOVED')
                ),
                received_at            TEXT,
                revoked_at             TEXT,
                updated_at             TEXT NOT NULL,
                schema_version         INTEGER NOT NULL CHECK (schema_version > 0),
                CHECK ({_opaque_id_check("credential_id", "cred_")}),
                CHECK ({_opaque_id_check("camera_id", "cam_")}),
                FOREIGN KEY (
                    agent_installation_id, organization_id, facility_id
                ) REFERENCES agent_installations(
                    agent_installation_id, organization_id, facility_id
                ),
                FOREIGN KEY (
                    camera_id, agent_installation_id,
                    organization_id, facility_id
                ) REFERENCES cameras(
                    camera_id, agent_installation_id,
                    organization_id, facility_id
                ),
                PRIMARY KEY (credential_id, credential_version)
            )""",
            f"""CREATE TABLE processing_runs (
                processing_run_id       TEXT PRIMARY KEY,
                agent_installation_id   TEXT NOT NULL
                    REFERENCES agent_installations(agent_installation_id),
                organization_id         TEXT NOT NULL,
                facility_id             TEXT NOT NULL,
                camera_id               TEXT NOT NULL,
                configuration_bundle_id TEXT,
                source_kind             TEXT NOT NULL
                    CHECK (source_kind IN ('UPLOAD', 'STREAM')),
                source_asset_id         TEXT,
                stream_session_id       TEXT,
                status                  TEXT NOT NULL CHECK (
                    status IN ('STARTED', 'COMPLETED', 'FAILED', 'INTERRUPTED')
                ),
                software_version        TEXT NOT NULL,
                model_version           TEXT NOT NULL,
                pipeline_version        TEXT NOT NULL,
                started_at              TEXT NOT NULL,
                finished_at             TEXT,
                schema_version          INTEGER NOT NULL CHECK (schema_version > 0),
                CHECK ({_opaque_id_check("processing_run_id", "run_")}),
                CHECK ({_opaque_id_check("camera_id", "cam_")}),
                CHECK ({_opaque_id_check("configuration_bundle_id", "cfg_", nullable=True)}),
                CHECK ({_opaque_id_check("source_asset_id", "asset_", hex_length=64, nullable=True)}),
                CHECK ({_opaque_id_check("stream_session_id", "stream_", nullable=True)}),
                FOREIGN KEY (
                    agent_installation_id, organization_id, facility_id
                ) REFERENCES agent_installations(
                    agent_installation_id, organization_id, facility_id
                ),
                FOREIGN KEY (agent_installation_id, configuration_bundle_id)
                    REFERENCES configuration_bundles(
                    agent_installation_id, configuration_bundle_id
                ),
                FOREIGN KEY (
                    camera_id, agent_installation_id,
                    organization_id, facility_id
                ) REFERENCES cameras(
                    camera_id, agent_installation_id,
                    organization_id, facility_id
                ),
                CHECK (
                    (source_kind = 'UPLOAD'
                     AND source_asset_id IS NOT NULL
                     AND stream_session_id IS NULL)
                    OR
                    (source_kind = 'STREAM'
                     AND source_asset_id IS NULL
                     AND stream_session_id IS NOT NULL)
                ),
                UNIQUE (processing_run_id, camera_id),
                UNIQUE (
                    processing_run_id, agent_installation_id,
                    organization_id, facility_id, camera_id
                )
            )""",
            """CREATE TRIGGER immutable_edge_store_identity
                BEFORE UPDATE ON edge_store_metadata
                BEGIN
                    SELECT RAISE(ABORT, 'edge store identity is immutable');
                END""",
            """CREATE TRIGGER undeletable_edge_store_identity
                BEFORE DELETE ON edge_store_metadata
                BEGIN
                    SELECT RAISE(ABORT, 'edge store identity cannot be deleted');
                END""",
            """CREATE TRIGGER undeletable_agent_installation
                BEFORE DELETE ON agent_installations
                BEGIN
                    SELECT RAISE(ABORT, 'agent installation cannot be deleted');
                END""",
            """CREATE TRIGGER immutable_bound_installation_scope
                BEFORE UPDATE OF agent_installation_id, organization_id,
                    facility_id, site_agent_id, schema_version, created_at
                    ON agent_installations
                WHEN NEW.agent_installation_id IS NOT OLD.agent_installation_id
                  OR NEW.schema_version IS NOT OLD.schema_version
                  OR NEW.created_at IS NOT OLD.created_at
                  OR (
                    OLD.organization_id IS NOT NULL
                    AND (
                        NEW.organization_id IS NOT OLD.organization_id
                        OR NEW.facility_id IS NOT OLD.facility_id
                        OR NEW.site_agent_id IS NOT OLD.site_agent_id
                    )
                  )
                BEGIN
                    SELECT RAISE(ABORT, 'bound installation scope is immutable');
                END""",
            """CREATE TRIGGER immutable_camera
                BEFORE UPDATE ON cameras
                BEGIN
                    SELECT RAISE(ABORT, 'camera is immutable');
                END""",
            """CREATE TRIGGER undeletable_camera
                BEFORE DELETE ON cameras
                BEGIN
                    SELECT RAISE(ABORT, 'camera cannot be deleted');
                END""",
            """CREATE TRIGGER immutable_configuration_bundle
                BEFORE UPDATE ON configuration_bundles
                BEGIN
                    SELECT RAISE(ABORT, 'configuration bundle is immutable');
                END""",
            """CREATE TRIGGER undeletable_configuration_bundle
                BEFORE DELETE ON configuration_bundles
                BEGIN
                    SELECT RAISE(ABORT, 'configuration bundle cannot be deleted');
                END""",
            """CREATE TRIGGER immutable_bundle_pointer_scope
                BEFORE UPDATE OF agent_installation_id ON bundle_pointers
                BEGIN
                    SELECT RAISE(ABORT, 'bundle-pointer scope is immutable');
                END""",
            """CREATE TRIGGER immutable_credential_coordinates
                BEFORE UPDATE OF credential_id, credential_version,
                    agent_installation_id, organization_id, facility_id,
                    camera_id, schema_version ON credential_metadata
                BEGIN
                    SELECT RAISE(ABORT, 'credential coordinates are immutable');
                END""",
            """CREATE TRIGGER immutable_processing_run_coordinates
                BEFORE UPDATE OF processing_run_id, agent_installation_id,
                    organization_id, facility_id, camera_id,
                    configuration_bundle_id, source_kind, source_asset_id,
                    stream_session_id, software_version, model_version,
                    pipeline_version, started_at, schema_version
                    ON processing_runs
                BEGIN
                    SELECT RAISE(ABORT, 'processing-run coordinates are immutable');
                END""",
            """CREATE INDEX idx_processing_runs_installation_started
                ON processing_runs(agent_installation_id, started_at)""",
        ),
    )


def _migrate_1_to_2(connection: MigrationSession) -> None:
    _execute_statements(
        connection,
        (
            f"""CREATE TABLE operational_events (
                event_id                 TEXT PRIMARY KEY,
                occurrence_id            TEXT NOT NULL UNIQUE,
                processing_run_id        TEXT NOT NULL,
                agent_installation_id    TEXT NOT NULL
                    REFERENCES agent_installations(agent_installation_id),
                organization_id          TEXT NOT NULL,
                facility_id              TEXT NOT NULL,
                camera_id                TEXT NOT NULL,
                configuration_bundle_id  TEXT,
                procedure_id             TEXT NOT NULL,
                procedure_version        INTEGER NOT NULL
                    CHECK (procedure_version > 0),
                procedure_hash           TEXT NOT NULL,
                location_profile_id      TEXT NOT NULL,
                location_profile_version INTEGER NOT NULL
                    CHECK (location_profile_version > 0),
                location_profile_hash    TEXT NOT NULL,
                lifecycle_status         TEXT NOT NULL CHECK (
                    lifecycle_status IN ('OPEN', 'RESOLVED', 'OBSERVATION_LOST')
                ),
                transition_version       INTEGER NOT NULL
                    CHECK (transition_version > 0),
                status_at                TEXT NOT NULL,
                payload_digest           TEXT NOT NULL CHECK (
                    length(payload_digest) = 64
                    AND payload_digest NOT GLOB '*[^0-9a-f]*'
                ),
                canonical_payload        BLOB NOT NULL CHECK (
                    typeof(canonical_payload) = 'blob'
                ),
                created_at               TEXT NOT NULL,
                updated_at               TEXT NOT NULL,
                schema_version           INTEGER NOT NULL CHECK (schema_version > 0),
                CHECK ({_opaque_id_check("event_id", "evt_")}),
                CHECK ({_opaque_id_check("occurrence_id", "occ_")}),
                CHECK ({_opaque_id_check("processing_run_id", "run_")}),
                CHECK ({_opaque_id_check("camera_id", "cam_")}),
                CHECK ({_opaque_id_check("configuration_bundle_id", "cfg_", nullable=True)}),
                FOREIGN KEY (
                    processing_run_id, agent_installation_id,
                    organization_id, facility_id, camera_id
                ) REFERENCES processing_runs(
                    processing_run_id, agent_installation_id,
                    organization_id, facility_id, camera_id
                ),
                FOREIGN KEY (agent_installation_id, configuration_bundle_id)
                    REFERENCES configuration_bundles(
                        agent_installation_id, configuration_bundle_id
                    )
            )""",
            f"""CREATE TABLE evidence_manifests (
                evidence_id             TEXT PRIMARY KEY,
                event_id                TEXT NOT NULL
                    REFERENCES operational_events(event_id),
                artifact_version        INTEGER NOT NULL CHECK (artifact_version > 0),
                artifact_kind           TEXT NOT NULL,
                mime_type               TEXT NOT NULL,
                byte_size               INTEGER NOT NULL CHECK (byte_size >= 0),
                sha256_digest           TEXT NOT NULL CHECK (
                    length(sha256_digest) = 64
                    AND sha256_digest NOT GLOB '*[^0-9a-f]*'
                ),
                local_relative_path     TEXT NOT NULL CHECK (
                    length(local_relative_path) > 0
                    AND substr(local_relative_path, 1, 1) <> '/'
                    AND instr(local_relative_path, '\\') = 0
                    AND instr(local_relative_path, ':') = 0
                    AND local_relative_path <> '..'
                    AND local_relative_path NOT LIKE '../%'
                    AND local_relative_path NOT LIKE '%/../%'
                    AND local_relative_path NOT LIKE '%/..'
                ),
                cloud_object_key        TEXT,
                capture_status          TEXT NOT NULL CHECK (
                    capture_status IN ('CAPTURING', 'COMPLETE', 'TRUNCATED', 'FAILED')
                ),
                capture_end_reason      TEXT,
                media_start_at          TEXT,
                media_end_at            TEXT,
                created_at              TEXT NOT NULL,
                finalized_at            TEXT,
                schema_version          INTEGER NOT NULL CHECK (schema_version > 0),
                CHECK ({_opaque_id_check("evidence_id", "evd_")}),
                CHECK ({_opaque_id_check("event_id", "evt_")}),
                UNIQUE (event_id, artifact_kind, artifact_version)
            )""",
            f"""CREATE TABLE outbox_operations (
                outbox_item_id          TEXT PRIMARY KEY,
                agent_installation_id   TEXT NOT NULL
                    REFERENCES agent_installations(agent_installation_id),
                organization_id         TEXT NOT NULL,
                facility_id             TEXT NOT NULL,
                camera_id               TEXT,
                operation_kind          TEXT NOT NULL,
                operation_schema_version INTEGER NOT NULL
                    CHECK (operation_schema_version > 0),
                referenced_resource_kind TEXT NOT NULL,
                referenced_resource_id  TEXT NOT NULL,
                payload_digest          TEXT NOT NULL CHECK (
                    length(payload_digest) = 64
                    AND payload_digest NOT GLOB '*[^0-9a-f]*'
                ),
                canonical_payload       BLOB NOT NULL CHECK (
                    typeof(canonical_payload) = 'blob'
                ),
                state                   TEXT NOT NULL CHECK (
                    state IN (
                        'PENDING', 'IN_FLIGHT', 'RETRYABLE_FAILURE',
                        'ACKNOWLEDGED', 'PERMANENT_FAILURE', 'QUARANTINED'
                    )
                ),
                attempt_count           INTEGER NOT NULL DEFAULT 0
                    CHECK (attempt_count >= 0),
                next_attempt_at         TEXT,
                last_error_code         TEXT,
                last_error_correlation_id TEXT,
                last_error_retryable    INTEGER CHECK (
                    last_error_retryable IN (0, 1)
                ),
                created_at              TEXT NOT NULL,
                acknowledged_at         TEXT,
                schema_version          INTEGER NOT NULL CHECK (schema_version > 0),
                CHECK ({_opaque_id_check("outbox_item_id", "outbox_")}),
                CHECK ({_opaque_id_check("camera_id", "cam_", nullable=True)}),
                CHECK ({_opaque_id_check("last_error_correlation_id", "corr_", nullable=True)}),
                FOREIGN KEY (
                    agent_installation_id, organization_id, facility_id
                ) REFERENCES agent_installations(
                    agent_installation_id, organization_id, facility_id
                ),
                FOREIGN KEY (
                    camera_id, agent_installation_id,
                    organization_id, facility_id
                ) REFERENCES cameras(
                    camera_id, agent_installation_id,
                    organization_id, facility_id
                )
            )""",
            """CREATE TABLE acknowledgements (
                outbox_item_id          TEXT PRIMARY KEY
                    REFERENCES outbox_operations(outbox_item_id),
                acknowledgement_schema_version INTEGER NOT NULL
                    CHECK (acknowledgement_schema_version > 0),
                acknowledgement_digest TEXT NOT NULL CHECK (
                    length(acknowledgement_digest) = 64
                    AND acknowledgement_digest NOT GLOB '*[^0-9a-f]*'
                ),
                canonical_acknowledgement BLOB NOT NULL CHECK (
                    typeof(canonical_acknowledgement) = 'blob'
                ),
                cloud_result_id         TEXT,
                acknowledged_at         TEXT NOT NULL,
                schema_version          INTEGER NOT NULL CHECK (schema_version > 0)
            )""",
            """CREATE TRIGGER immutable_event_coordinates
                BEFORE UPDATE OF event_id, occurrence_id, processing_run_id,
                    agent_installation_id, organization_id, facility_id,
                    camera_id, configuration_bundle_id, procedure_id,
                    procedure_version, procedure_hash, location_profile_id,
                    location_profile_version, location_profile_hash,
                    created_at, schema_version ON operational_events
                BEGIN
                    SELECT RAISE(ABORT, 'event coordinates are immutable');
                END""",
            """CREATE TRIGGER immutable_evidence_coordinates
                BEFORE UPDATE OF evidence_id, event_id, artifact_version,
                    artifact_kind, mime_type, byte_size, sha256_digest,
                    local_relative_path, created_at, schema_version
                    ON evidence_manifests
                BEGIN
                    SELECT RAISE(ABORT, 'evidence coordinates are immutable');
                END""",
            """CREATE TRIGGER immutable_outbox_operation
                BEFORE UPDATE OF outbox_item_id, agent_installation_id,
                    organization_id, facility_id, camera_id, operation_kind,
                    operation_schema_version, referenced_resource_kind,
                    referenced_resource_id, payload_digest,
                    canonical_payload, created_at, schema_version
                    ON outbox_operations
                BEGIN
                    SELECT RAISE(ABORT, 'outbox operation is immutable');
                END""",
            """CREATE TRIGGER immutable_acknowledgement
                BEFORE UPDATE ON acknowledgements
                BEGIN
                    SELECT RAISE(ABORT, 'acknowledgement is immutable');
                END""",
            """CREATE INDEX idx_outbox_due
                ON outbox_operations(state, next_attempt_at, created_at)""",
            """CREATE INDEX idx_outbox_resource
                ON outbox_operations(referenced_resource_kind, referenced_resource_id)""",
            """CREATE INDEX idx_evidence_event
                ON evidence_manifests(event_id, artifact_version)""",
        ),
    )


def _migrate_2_to_3(connection: MigrationSession) -> None:
    """Add operational histories; guarded by a recovery backup."""
    _execute_statements(
        connection,
        (
            f"""CREATE TABLE outbox_retry_attempts (
                outbox_item_id          TEXT NOT NULL
                    REFERENCES outbox_operations(outbox_item_id),
                attempt_number          INTEGER NOT NULL CHECK (attempt_number > 0),
                started_at              TEXT NOT NULL,
                completed_at            TEXT,
                disposition             TEXT NOT NULL CHECK (
                    disposition IN (
                        'IN_FLIGHT', 'RETRYABLE_FAILURE',
                        'PERMANENT_FAILURE', 'ACKNOWLEDGED'
                    )
                ),
                error_code              TEXT,
                correlation_id          TEXT,
                next_attempt_at         TEXT,
                schema_version          INTEGER NOT NULL CHECK (schema_version > 0),
                CHECK ({_opaque_id_check("outbox_item_id", "outbox_")}),
                CHECK ({_opaque_id_check("correlation_id", "corr_", nullable=True)}),
                PRIMARY KEY (outbox_item_id, attempt_number)
            )""",
            f"""CREATE TABLE quarantine_entries (
                outbox_item_id          TEXT PRIMARY KEY
                    REFERENCES outbox_operations(outbox_item_id),
                reason_code             TEXT NOT NULL,
                correlation_id          TEXT,
                quarantined_at          TEXT NOT NULL,
                released_at             TEXT,
                resolution_code         TEXT,
                schema_version          INTEGER NOT NULL CHECK (schema_version > 0),
                CHECK ({_opaque_id_check("outbox_item_id", "outbox_")}),
                CHECK ({_opaque_id_check("correlation_id", "corr_", nullable=True)})
            )""",
            """CREATE TABLE health_buffer (
                sequence               INTEGER PRIMARY KEY AUTOINCREMENT,
                agent_installation_id  TEXT NOT NULL
                    REFERENCES agent_installations(agent_installation_id),
                organization_id        TEXT NOT NULL,
                facility_id            TEXT NOT NULL,
                observation_schema_version INTEGER NOT NULL
                    CHECK (observation_schema_version > 0),
                observed_at            TEXT NOT NULL,
                payload_digest         TEXT NOT NULL CHECK (
                    length(payload_digest) = 64
                    AND payload_digest NOT GLOB '*[^0-9a-f]*'
                ),
                canonical_payload      BLOB NOT NULL CHECK (
                    typeof(canonical_payload) = 'blob'
                ),
                buffered_at            TEXT NOT NULL,
                delivered_at           TEXT,
                schema_version         INTEGER NOT NULL CHECK (schema_version > 0),
                FOREIGN KEY (
                    agent_installation_id, organization_id, facility_id
                ) REFERENCES agent_installations(
                    agent_installation_id, organization_id, facility_id
                )
            )""",
            """CREATE TRIGGER immutable_retry_coordinates
                BEFORE UPDATE OF outbox_item_id, attempt_number, started_at,
                    schema_version ON outbox_retry_attempts
                BEGIN
                    SELECT RAISE(ABORT, 'retry coordinates are immutable');
                END""",
            """CREATE TRIGGER immutable_quarantine_coordinates
                BEFORE UPDATE OF outbox_item_id, reason_code, correlation_id,
                    quarantined_at, schema_version ON quarantine_entries
                BEGIN
                    SELECT RAISE(ABORT, 'quarantine coordinates are immutable');
                END""",
            """CREATE TRIGGER immutable_health_observation
                BEFORE UPDATE OF sequence, agent_installation_id,
                    organization_id, facility_id,
                    observation_schema_version, observed_at, payload_digest,
                    canonical_payload, buffered_at, schema_version
                    ON health_buffer
                BEGIN
                    SELECT RAISE(ABORT, 'health observation is immutable');
                END""",
            """CREATE INDEX idx_retry_attempts_outbox
                ON outbox_retry_attempts(outbox_item_id, attempt_number)""",
            """CREATE INDEX idx_quarantine_open
                ON quarantine_entries(released_at, quarantined_at)""",
            """CREATE INDEX idx_health_buffer_pending
                ON health_buffer(delivered_at, sequence)""",
        ),
    )


def _migrate_3_to_4(connection: MigrationSession) -> None:
    """Retain only non-secret proof that protected pairing receipt completed."""
    _execute_statements(
        connection,
        (
            f"""CREATE TABLE pairing_receipts (
                agent_installation_id  TEXT PRIMARY KEY
                    REFERENCES agent_installations(agent_installation_id),
                control_endpoint       TEXT NOT NULL CHECK (
                    length(control_endpoint) BETWEEN 1 AND 253
                ),
                certificate_sha256     TEXT NOT NULL CHECK (
                    length(certificate_sha256) = 64
                    AND certificate_sha256 NOT GLOB '*[^0-9a-f]*'
                ),
                received_at            TEXT NOT NULL,
                schema_version         INTEGER NOT NULL CHECK (schema_version > 0),
                CHECK ({_opaque_id_check("agent_installation_id", "inst_")})
            )""",
            """CREATE TRIGGER immutable_pairing_receipt
                BEFORE UPDATE ON pairing_receipts
                BEGIN
                    SELECT RAISE(ABORT, 'pairing receipt is immutable');
                END""",
            """CREATE TRIGGER undeletable_pairing_receipt
                BEFORE DELETE ON pairing_receipts
                BEGIN
                    SELECT RAISE(ABORT, 'pairing receipt cannot be deleted');
                END""",
        ),
    )


def _migrate_4_to_5(connection: MigrationSession) -> None:
    """Append non-secret proof of each completed local certificate cutover."""
    _execute_statements(
        connection,
        (
            f"""CREATE TABLE agent_rotation_receipts (
                operation_id           TEXT PRIMARY KEY CHECK ({_opaque_id_check("operation_id", "op_")} ),
                agent_installation_id  TEXT NOT NULL
                    REFERENCES agent_installations(agent_installation_id),
                certificate_principal  TEXT NOT NULL CHECK (
                    length(certificate_principal) = 64
                    AND certificate_principal NOT GLOB '*[^0-9a-f]*'
                ),
                certificate_sha256     TEXT NOT NULL CHECK (
                    length(certificate_sha256) = 64
                    AND certificate_sha256 NOT GLOB '*[^0-9a-f]*'
                ),
                cutover_expires_at     TEXT NOT NULL,
                received_at            TEXT NOT NULL,
                schema_version         INTEGER NOT NULL CHECK (schema_version > 0)
            )""",
            """CREATE TRIGGER immutable_agent_rotation_receipt_update
                BEFORE UPDATE ON agent_rotation_receipts
                BEGIN
                    SELECT RAISE(ABORT, 'agent rotation receipt is immutable');
                END""",
            """CREATE TRIGGER immutable_agent_rotation_receipt_delete
                BEFORE DELETE ON agent_rotation_receipts
                BEGIN
                    SELECT RAISE(ABORT, 'agent rotation receipt is immutable');
                END""",
            """CREATE INDEX idx_agent_rotation_receipts_installation
                ON agent_rotation_receipts(agent_installation_id, received_at)""",
        ),
    )


def _migrate_5_to_6(connection: MigrationSession) -> None:
    """Persist non-secret, stable credential delivery requests for safe retry."""
    _execute_statements(
        connection,
        (
            f"""CREATE TABLE credential_delivery_requests (
                operation_id            TEXT PRIMARY KEY,
                credential_id           TEXT NOT NULL,
                camera_id               TEXT NOT NULL,
                agent_installation_id   TEXT NOT NULL
                    REFERENCES agent_installations(agent_installation_id),
                organization_id         TEXT NOT NULL,
                facility_id             TEXT NOT NULL,
                canonical_payload       BLOB NOT NULL,
                payload_digest          TEXT NOT NULL CHECK (
                    length(payload_digest) = 64
                    AND payload_digest NOT GLOB '*[^0-9a-f]*'
                ),
                state                   TEXT NOT NULL CHECK (state IN ('PENDING', 'RECEIVED')),
                received_version        INTEGER CHECK (received_version IS NULL OR received_version > 0),
                created_at              TEXT NOT NULL,
                updated_at              TEXT NOT NULL,
                schema_version          INTEGER NOT NULL CHECK (schema_version > 0),
                CHECK ({_opaque_id_check("operation_id", "op_")} ),
                CHECK ({_opaque_id_check("credential_id", "cred_")} ),
                CHECK ({_opaque_id_check("camera_id", "cam_")} ),
                FOREIGN KEY (agent_installation_id, organization_id, facility_id)
                    REFERENCES agent_installations(agent_installation_id, organization_id, facility_id)
            )""",
        ),
    )


def _migrate_6_to_7(connection: MigrationSession) -> None:
    _execute_statements(
        connection,
        (
            f"""CREATE TABLE credential_lifecycle_requests (
                operation_id            TEXT PRIMARY KEY,
                credential_id           TEXT NOT NULL,
                camera_id               TEXT NOT NULL,
                agent_installation_id   TEXT NOT NULL
                    REFERENCES agent_installations(agent_installation_id),
                organization_id         TEXT NOT NULL,
                facility_id             TEXT NOT NULL,
                canonical_payload       BLOB NOT NULL,
                state                   TEXT NOT NULL CHECK (state IN ('PENDING', 'COMPLETED')),
                result_status           TEXT CHECK (result_status IN ('ACTIVE', 'REVOKED')),
                result_version          INTEGER CHECK (result_version IS NULL OR result_version > 0),
                created_at              TEXT NOT NULL,
                updated_at              TEXT NOT NULL,
                schema_version          INTEGER NOT NULL CHECK (schema_version > 0),
                CHECK ({_opaque_id_check("operation_id", "op_")}),
                CHECK ({_opaque_id_check("credential_id", "cred_")}),
                CHECK ({_opaque_id_check("camera_id", "cam_")}),
                CHECK (
                    (state = 'PENDING' AND result_status IS NULL AND result_version IS NULL)
                    OR (state = 'COMPLETED' AND result_status = 'ACTIVE' AND result_version IS NOT NULL)
                    OR (state = 'COMPLETED' AND result_status = 'REVOKED' AND result_version IS NULL)
                ),
                FOREIGN KEY (agent_installation_id, organization_id, facility_id)
                    REFERENCES agent_installations(agent_installation_id, organization_id, facility_id)
            )""",
        ),
    )


def _migrate_7_to_8(connection: MigrationSession) -> None:
    """Persist the evidence-upload recovery boundary owned by P1-032.

    An S3 PUT and the following local completion operation cannot share one
    transaction.  This table is deliberately small: it records only the
    immutable manifest identity and, after a confirmed PUT/reconciliation, the
    exact object version that the separately durable completion outbox item
    must verify.  It contains neither a presigned URL nor object credentials.
    """

    _execute_statements(
        connection,
        (
            f"""CREATE TABLE evidence_upload_progress (
                manifest_outbox_item_id TEXT PRIMARY KEY
                    REFERENCES outbox_operations(outbox_item_id),
                completion_outbox_item_id TEXT UNIQUE
                    REFERENCES outbox_operations(outbox_item_id),
                evidence_id              TEXT NOT NULL
                    REFERENCES evidence_manifests(evidence_id),
                state                    TEXT NOT NULL CHECK (
                    state IN ('MANIFEST_ACKNOWLEDGED', 'COMPLETION_ENQUEUED')
                ),
                object_version_id        TEXT,
                created_at               TEXT NOT NULL,
                updated_at               TEXT NOT NULL,
                schema_version           INTEGER NOT NULL CHECK (schema_version > 0),
                CHECK ({_opaque_id_check("manifest_outbox_item_id", "outbox_")}),
                CHECK ({_opaque_id_check("completion_outbox_item_id", "outbox_", nullable=True)}),
                CHECK (
                    (state = 'MANIFEST_ACKNOWLEDGED'
                     AND completion_outbox_item_id IS NULL
                     AND object_version_id IS NULL)
                    OR
                    (state = 'COMPLETION_ENQUEUED'
                     AND completion_outbox_item_id IS NOT NULL
                     AND object_version_id IS NOT NULL
                     AND length(object_version_id) BETWEEN 1 AND 1024)
                )
            )""",
            """CREATE TRIGGER immutable_evidence_upload_progress_coordinates
                BEFORE UPDATE OF manifest_outbox_item_id, evidence_id,
                    created_at, schema_version ON evidence_upload_progress
                BEGIN
                    SELECT RAISE(ABORT, 'evidence upload progress coordinates are immutable');
                END""",
            """CREATE INDEX idx_evidence_upload_progress_pending
                ON evidence_upload_progress(state, updated_at)""",
        ),
    )


def _migrate_8_to_9(connection: MigrationSession) -> None:
    """Freeze the first authenticated wire payload for every legacy outbox item."""

    _execute_statements(
        connection,
        (
            f"""CREATE TABLE outbox_wire_payloads (
                outbox_item_id          TEXT PRIMARY KEY
                    REFERENCES outbox_operations(outbox_item_id),
                contract_name           TEXT NOT NULL,
                operation_kind          TEXT NOT NULL,
                operation_schema_version INTEGER NOT NULL
                    CHECK (operation_schema_version > 0),
                payload_digest          TEXT NOT NULL CHECK (
                    length(payload_digest) = 64
                    AND payload_digest NOT GLOB '*[^0-9a-f]*'
                ),
                canonical_payload       BLOB NOT NULL CHECK (
                    typeof(canonical_payload) = 'blob'
                ),
                created_at              TEXT NOT NULL,
                schema_version          INTEGER NOT NULL CHECK (schema_version > 0),
                CHECK ({_opaque_id_check("outbox_item_id", "outbox_")})
            )""",
            """CREATE TRIGGER immutable_outbox_wire_payload
                BEFORE UPDATE ON outbox_wire_payloads
                BEGIN
                    SELECT RAISE(ABORT, 'outbox wire payload is immutable');
                END""",
        ),
    )


def _migrate_9_to_10(connection: MigrationSession) -> None:
    """Remember the last material heartbeat facts without retaining telemetry history."""
    _execute_statements(
        connection,
        (
            f"""CREATE TABLE heartbeat_publication_state (
                agent_installation_id  TEXT PRIMARY KEY
                    REFERENCES agent_installations(agent_installation_id),
                material_digest        TEXT NOT NULL CHECK (
                    length(material_digest) = 64
                    AND material_digest NOT GLOB '*[^0-9a-f]*'
                ),
                last_observed_at       TEXT NOT NULL,
                schema_version         INTEGER NOT NULL CHECK (schema_version > 0),
                CHECK ({_opaque_id_check("agent_installation_id", "inst_")})
            )""",
            """CREATE TRIGGER immutable_heartbeat_publication_coordinates
                BEFORE UPDATE OF agent_installation_id, schema_version
                    ON heartbeat_publication_state
                BEGIN
                    SELECT RAISE(ABORT, 'heartbeat publication coordinates are immutable');
                END""",
        ),
    )


def _migrate_10_to_11(connection: MigrationSession) -> None:
    """Freeze the envelope identities used to retry each buffered heartbeat."""
    _execute_statements(
        connection,
        (
            f"""CREATE TABLE heartbeat_delivery_operations (
                sequence               INTEGER PRIMARY KEY,
                operation_id           TEXT NOT NULL UNIQUE CHECK (
                    {_opaque_id_check("operation_id", "op_")}
                ),
                created_at             TEXT NOT NULL,
                schema_version         INTEGER NOT NULL CHECK (schema_version > 0)
            )""",
            """CREATE TRIGGER immutable_heartbeat_delivery_operation
                BEFORE UPDATE ON heartbeat_delivery_operations
                BEGIN
                    SELECT RAISE(ABORT, 'heartbeat delivery operation is immutable');
                END""",
        ),
    )


def _migrate_11_to_12(connection: MigrationSession) -> None:
    """Add secret-free, restart-safe coordinates for the Phase 2 live adapter.

    The Phase 1 ``processing_runs`` table remains the recorded/evidence outbox
    boundary.  A live adapter starts before it has observed a valid frame, so
    its durable run/session state needs a separate, forward-only representation
    rather than weakening the older table's source-session invariant.
    """
    _execute_statements(
        connection,
        (
            f"""CREATE TABLE live_configuration_applications (
                configuration_bundle_id TEXT PRIMARY KEY,
                agent_installation_id   TEXT NOT NULL
                    REFERENCES agent_installations(agent_installation_id),
                organization_id         TEXT NOT NULL,
                facility_id             TEXT NOT NULL,
                camera_id               TEXT NOT NULL,
                configuration_version   INTEGER NOT NULL CHECK (configuration_version > 0),
                content_digest          TEXT NOT NULL CHECK (
                    length(content_digest) = 64
                    AND content_digest NOT GLOB '*[^0-9a-f]*'
                ),
                semantic_digest         TEXT NOT NULL CHECK (
                    length(semantic_digest) = 64
                    AND semantic_digest NOT GLOB '*[^0-9a-f]*'
                ),
                confirmation_operation_id TEXT NOT NULL CHECK (
                    {_opaque_id_check("confirmation_operation_id", "op_")}
                ),
                location_profile_id     TEXT NOT NULL CHECK (
                    length(location_profile_id) BETWEEN 1 AND 128
                ),
                location_profile_version INTEGER NOT NULL CHECK (location_profile_version > 0),
                location_profile_hash   TEXT NOT NULL CHECK (
                    length(location_profile_hash) = 64
                    AND location_profile_hash NOT GLOB '*[^0-9a-f]*'
                ),
                requested_state         TEXT NOT NULL CHECK (
                    requested_state IN ('SHADOW', 'PAUSED')
                ),
                application_state       TEXT NOT NULL CHECK (
                    application_state IN ('STAGED', 'ACKNOWLEDGED', 'BLOCKED', 'SUPERSEDED')
                ),
                staged_at               TEXT NOT NULL,
                acknowledged_at         TEXT,
                blocked_at              TEXT,
                safe_block_code         TEXT CHECK (
                    safe_block_code IN (
                        'CONFIGURATION_INVALID', 'CAPABILITY_UNSUPPORTED',
                        'CREDENTIAL_UNAVAILABLE', 'CONFIRMATION_STALE',
                        'PROFILE_FRAME_MISMATCH', 'HOST_ADMISSION_FAILED',
                        'DISK_RESERVE_LOW'
                    )
                ),
                schema_version          INTEGER NOT NULL CHECK (schema_version > 0),
                CHECK ({_opaque_id_check("configuration_bundle_id", "cfg_")}),
                CHECK ({_opaque_id_check("camera_id", "cam_")}),
                FOREIGN KEY (
                    camera_id, agent_installation_id, organization_id, facility_id
                ) REFERENCES cameras(
                    camera_id, agent_installation_id, organization_id, facility_id
                ),
                UNIQUE (camera_id, configuration_bundle_id),
                UNIQUE (agent_installation_id, configuration_version)
            )""",
            f"""CREATE TABLE live_processing_runs (
                processing_run_id       TEXT PRIMARY KEY,
                agent_installation_id   TEXT NOT NULL
                    REFERENCES agent_installations(agent_installation_id),
                organization_id         TEXT NOT NULL,
                facility_id             TEXT NOT NULL,
                camera_id               TEXT NOT NULL,
                configuration_bundle_id TEXT NOT NULL,
                status                  TEXT NOT NULL CHECK (
                    status IN ('STARTED', 'COMPLETED', 'INTERRUPTED')
                ),
                started_at              TEXT NOT NULL,
                finished_at             TEXT,
                tracker_generation      INTEGER NOT NULL CHECK (tracker_generation > 0),
                schema_version          INTEGER NOT NULL CHECK (schema_version > 0),
                CHECK ({_opaque_id_check("processing_run_id", "run_")}),
                CHECK ({_opaque_id_check("camera_id", "cam_")}),
                CHECK ({_opaque_id_check("configuration_bundle_id", "cfg_")}),
                FOREIGN KEY (
                    camera_id, configuration_bundle_id
                ) REFERENCES live_configuration_applications(
                    camera_id, configuration_bundle_id
                ),
                FOREIGN KEY (
                    camera_id, agent_installation_id, organization_id, facility_id
                ) REFERENCES cameras(
                    camera_id, agent_installation_id, organization_id, facility_id
                )
            )""",
            f"""CREATE TABLE live_stream_sessions (
                stream_session_id       TEXT PRIMARY KEY,
                processing_run_id       TEXT NOT NULL
                    REFERENCES live_processing_runs(processing_run_id),
                agent_installation_id   TEXT NOT NULL,
                organization_id         TEXT NOT NULL,
                facility_id             TEXT NOT NULL,
                camera_id               TEXT NOT NULL,
                configuration_bundle_id TEXT NOT NULL,
                started_at              TEXT NOT NULL,
                ended_at                TEXT,
                end_reason              TEXT CHECK (
                    end_reason IN (
                        'PAUSED', 'BLOCKED_CONFIGURATION', 'SOURCE_AUTHENTICATION_FAILED',
                        'SOURCE_DECODE_FAILED', 'SOURCE_UNAVAILABLE', 'RESOLUTION_CHANGED',
                        'RECOVERY_RESTART', 'SHUTDOWN'
                    )
                ),
                tracker_generation      INTEGER NOT NULL CHECK (tracker_generation > 0),
                schema_version          INTEGER NOT NULL CHECK (schema_version > 0),
                CHECK ({_opaque_id_check("stream_session_id", "stream_")}),
                CHECK ({_opaque_id_check("camera_id", "cam_")}),
                CHECK ({_opaque_id_check("configuration_bundle_id", "cfg_")}),
                FOREIGN KEY (
                    camera_id, configuration_bundle_id
                ) REFERENCES live_configuration_applications(
                    camera_id, configuration_bundle_id
                ),
                FOREIGN KEY (
                    camera_id, agent_installation_id, organization_id, facility_id
                ) REFERENCES cameras(
                    camera_id, agent_installation_id, organization_id, facility_id
                )
            )""",
            f"""CREATE TABLE live_coverage_gaps (
                coverage_gap_id         INTEGER PRIMARY KEY AUTOINCREMENT,
                agent_installation_id   TEXT NOT NULL,
                organization_id         TEXT NOT NULL,
                facility_id             TEXT NOT NULL,
                camera_id               TEXT NOT NULL,
                prior_stream_session_id TEXT,
                started_at              TEXT NOT NULL,
                ended_at                TEXT,
                reason                  TEXT NOT NULL CHECK (
                    reason IN (
                        'AGENT_OFFLINE', 'PAUSED', 'BLOCKED_CONFIGURATION',
                        'SOURCE_AUTHENTICATION_FAILED', 'SOURCE_DECODE_FAILED',
                        'SOURCE_UNAVAILABLE', 'RESOLUTION_CHANGED', 'RECOVERY_RESTART'
                    )
                ),
                schema_version          INTEGER NOT NULL CHECK (schema_version > 0),
                CHECK ({_opaque_id_check("camera_id", "cam_")}),
                CHECK ({_opaque_id_check("prior_stream_session_id", "stream_", nullable=True)}),
                CHECK (ended_at IS NULL OR ended_at >= started_at),
                FOREIGN KEY (prior_stream_session_id)
                    REFERENCES live_stream_sessions(stream_session_id),
                FOREIGN KEY (
                    camera_id, agent_installation_id, organization_id, facility_id
                ) REFERENCES cameras(
                    camera_id, agent_installation_id, organization_id, facility_id
                )
            )""",
            f"""CREATE TABLE live_setup_operation_receipts (
                operation_id             TEXT PRIMARY KEY CHECK (
                    {_opaque_id_check("operation_id", "op_")}
                ),
                agent_installation_id    TEXT NOT NULL,
                organization_id          TEXT NOT NULL,
                facility_id              TEXT NOT NULL,
                camera_id                TEXT NOT NULL,
                operation_kind           TEXT NOT NULL CHECK (
                    operation_kind IN ('source_test', 'setup_snapshot')
                ),
                request_digest           TEXT NOT NULL CHECK (
                    length(request_digest) = 64
                    AND request_digest NOT GLOB '*[^0-9a-f]*'
                ),
                state                    TEXT NOT NULL CHECK (
                    state IN ('PENDING', 'INTERRUPTED', 'SUCCEEDED', 'FAILED', 'CAMERA_BUSY', 'EXPIRED')
                ),
                requested_at             TEXT NOT NULL,
                expires_at               TEXT NOT NULL,
                completed_at             TEXT,
                result_digest            TEXT CHECK (
                    length(result_digest) = 64
                    AND result_digest NOT GLOB '*[^0-9a-f]*'
                ),
                canonical_result         BLOB CHECK (
                    canonical_result IS NULL OR typeof(canonical_result) = 'blob'
                ),
                schema_version           INTEGER NOT NULL CHECK (schema_version > 0),
                CHECK ({_opaque_id_check("camera_id", "cam_")}),
                CHECK (expires_at > requested_at),
                CHECK (
                    (state IN ('PENDING', 'INTERRUPTED')
                     AND completed_at IS NULL AND result_digest IS NULL AND canonical_result IS NULL)
                    OR
                    (state IN ('SUCCEEDED', 'FAILED', 'CAMERA_BUSY', 'EXPIRED')
                     AND completed_at IS NOT NULL AND result_digest IS NOT NULL
                     AND canonical_result IS NOT NULL)
                ),
                FOREIGN KEY (
                    camera_id, agent_installation_id, organization_id, facility_id
                ) REFERENCES cameras(
                    camera_id, agent_installation_id, organization_id, facility_id
                )
            )""",
            f"""CREATE TABLE live_camera_operational_state (
                camera_id                     TEXT PRIMARY KEY,
                agent_installation_id         TEXT NOT NULL,
                organization_id               TEXT NOT NULL,
                facility_id                   TEXT NOT NULL,
                current_configuration_bundle_id TEXT,
                requested_state               TEXT NOT NULL CHECK (
                    requested_state IN ('SHADOW', 'PAUSED')
                ),
                acknowledged_state            TEXT CHECK (
                    acknowledged_state IN ('SHADOW', 'PAUSED')
                ),
                observed_state                TEXT NOT NULL CHECK (
                    observed_state IN (
                        'UNCONFIGURED', 'READY', 'TESTING', 'SETUP_READY',
                        'SHADOW_STARTING', 'MONITORING', 'PAUSED',
                        'BLOCKED_CONFIGURATION', 'AGENT_OFFLINE',
                        'SOURCE_AUTHENTICATION_FAILED', 'SOURCE_DECODE_FAILED',
                        'SOURCE_UNAVAILABLE'
                    )
                ),
                active_processing_run_id      TEXT,
                active_stream_session_id      TEXT,
                last_observed_at              TEXT,
                last_transition_reason        TEXT CHECK (
                    last_transition_reason IN (
                        'PAUSED', 'BLOCKED_CONFIGURATION', 'SOURCE_AUTHENTICATION_FAILED',
                        'SOURCE_DECODE_FAILED', 'SOURCE_UNAVAILABLE', 'RESOLUTION_CHANGED',
                        'RECOVERY_RESTART', 'SHUTDOWN'
                    )
                ),
                updated_at                    TEXT NOT NULL,
                schema_version                INTEGER NOT NULL CHECK (schema_version > 0),
                CHECK ({_opaque_id_check("camera_id", "cam_")}),
                CHECK ({_opaque_id_check("current_configuration_bundle_id", "cfg_", nullable=True)}),
                CHECK ({_opaque_id_check("active_processing_run_id", "run_", nullable=True)}),
                CHECK ({_opaque_id_check("active_stream_session_id", "stream_", nullable=True)}),
                CHECK (
                    (observed_state = 'MONITORING' AND requested_state = 'SHADOW'
                     AND acknowledged_state = 'SHADOW'
                     AND active_processing_run_id IS NOT NULL
                     AND active_stream_session_id IS NOT NULL)
                    OR observed_state <> 'MONITORING'
                ),
                FOREIGN KEY (
                    camera_id, current_configuration_bundle_id
                ) REFERENCES live_configuration_applications(
                    camera_id, configuration_bundle_id
                ),
                FOREIGN KEY (active_processing_run_id)
                    REFERENCES live_processing_runs(processing_run_id),
                FOREIGN KEY (active_stream_session_id)
                    REFERENCES live_stream_sessions(stream_session_id),
                FOREIGN KEY (
                    camera_id, agent_installation_id, organization_id, facility_id
                ) REFERENCES cameras(
                    camera_id, agent_installation_id, organization_id, facility_id
                )
            )""",
            """CREATE TRIGGER immutable_live_configuration_coordinates
                BEFORE UPDATE OF configuration_bundle_id, agent_installation_id,
                    organization_id, facility_id, camera_id, configuration_version,
                    content_digest, semantic_digest, confirmation_operation_id,
                    location_profile_id, location_profile_version, location_profile_hash,
                    requested_state, staged_at, schema_version
                    ON live_configuration_applications
                BEGIN
                    SELECT RAISE(ABORT, 'live configuration coordinates are immutable');
                END""",
            """CREATE TRIGGER immutable_live_processing_run_coordinates
                BEFORE UPDATE OF processing_run_id, agent_installation_id,
                    organization_id, facility_id, camera_id, configuration_bundle_id,
                    started_at, tracker_generation, schema_version
                    ON live_processing_runs
                BEGIN
                    SELECT RAISE(ABORT, 'live processing-run coordinates are immutable');
                END""",
            """CREATE TRIGGER immutable_live_stream_session_coordinates
                BEFORE UPDATE OF stream_session_id, processing_run_id,
                    agent_installation_id, organization_id, facility_id, camera_id,
                    configuration_bundle_id, started_at, tracker_generation, schema_version
                    ON live_stream_sessions
                BEGIN
                    SELECT RAISE(ABORT, 'live stream-session coordinates are immutable');
                END""",
            """CREATE TRIGGER immutable_live_coverage_gap_coordinates
                BEFORE UPDATE OF coverage_gap_id, agent_installation_id,
                    organization_id, facility_id, camera_id, prior_stream_session_id,
                    started_at, reason, schema_version
                    ON live_coverage_gaps
                BEGIN
                    SELECT RAISE(ABORT, 'live coverage-gap coordinates are immutable');
                END""",
            """CREATE TRIGGER immutable_live_setup_operation_coordinates
                BEFORE UPDATE OF operation_id, agent_installation_id, organization_id,
                    facility_id, camera_id, operation_kind, request_digest,
                    requested_at, expires_at, schema_version
                    ON live_setup_operation_receipts
                BEGIN
                    SELECT RAISE(ABORT, 'live setup-operation coordinates are immutable');
                END""",
            """CREATE UNIQUE INDEX one_open_live_coverage_gap_per_camera
                ON live_coverage_gaps(camera_id) WHERE ended_at IS NULL""",
            """CREATE INDEX idx_live_stream_sessions_camera_started
                ON live_stream_sessions(camera_id, started_at)""",
            """CREATE INDEX idx_live_setup_operations_camera_state
                ON live_setup_operation_receipts(camera_id, state, requested_at)""",
        ),
    )


def _migrate_12_to_13(connection: MigrationSession) -> None:
    """Persist one triggered live clip finalization without a new delivery path."""

    _execute_statements(
        connection,
        (
            f"""CREATE TABLE live_event_evidence_finalizations (
                event_id                    TEXT PRIMARY KEY,
                occurrence_id               TEXT NOT NULL UNIQUE,
                evidence_id                 TEXT NOT NULL UNIQUE,
                outbox_item_id              TEXT NOT NULL UNIQUE,
                candidate_digest            TEXT NOT NULL UNIQUE CHECK (
                    length(candidate_digest) = 64
                    AND candidate_digest NOT GLOB '*[^0-9a-f]*'
                ),
                agent_installation_id       TEXT NOT NULL,
                organization_id             TEXT NOT NULL,
                facility_id                 TEXT NOT NULL,
                camera_id                   TEXT NOT NULL,
                processing_run_id           TEXT NOT NULL,
                stream_session_id           TEXT NOT NULL,
                configuration_bundle_id     TEXT NOT NULL,
                configuration_content_digest TEXT NOT NULL CHECK (
                    length(configuration_content_digest) = 64
                    AND configuration_content_digest NOT GLOB '*[^0-9a-f]*'
                ),
                semantic_digest             TEXT NOT NULL CHECK (
                    length(semantic_digest) = 64
                    AND semantic_digest NOT GLOB '*[^0-9a-f]*'
                ),
                confirmation_operation_id   TEXT NOT NULL,
                procedure_id                TEXT NOT NULL,
                procedure_version           INTEGER NOT NULL CHECK (procedure_version > 0),
                procedure_hash              TEXT NOT NULL CHECK (
                    length(procedure_hash) = 64
                    AND procedure_hash NOT GLOB '*[^0-9a-f]*'
                ),
                location_profile_id         TEXT NOT NULL,
                location_profile_version    INTEGER NOT NULL CHECK (location_profile_version > 0),
                location_profile_hash       TEXT NOT NULL CHECK (
                    length(location_profile_hash) = 64
                    AND location_profile_hash NOT GLOB '*[^0-9a-f]*'
                ),
                model_id                    TEXT NOT NULL,
                model_version               TEXT NOT NULL,
                pipeline_id                 TEXT NOT NULL,
                pipeline_version            TEXT NOT NULL,
                occurrence_at               TEXT NOT NULL,
                monotonic_at                REAL NOT NULL CHECK (monotonic_at >= 0),
                state                       TEXT NOT NULL CHECK (
                    state IN ('STAGING', 'FINALIZED', 'BLOCKED')
                ),
                block_code                  TEXT CHECK (
                    block_code IN (
                        'GAP_BOUNDARY', 'DISK_RESERVE_LOW', 'INSUFFICIENT_FRAMES',
                        'ENCODER_FAILED', 'ARTIFACT_INVALID', 'RECOVERY_FAILED'
                    )
                ),
                local_relative_path         TEXT CHECK (
                    local_relative_path IS NULL OR (
                        length(local_relative_path) > 0
                        AND substr(local_relative_path, 1, 1) <> '/'
                        AND instr(local_relative_path, '\\') = 0
                        AND instr(local_relative_path, ':') = 0
                        AND local_relative_path NOT LIKE '../%'
                        AND local_relative_path NOT LIKE '%/../%'
                    )
                ),
                byte_size                   INTEGER CHECK (byte_size IS NULL OR byte_size > 0),
                sha256_digest               TEXT CHECK (
                    sha256_digest IS NULL OR (
                        length(sha256_digest) = 64
                        AND sha256_digest NOT GLOB '*[^0-9a-f]*'
                    )
                ),
                capture_status              TEXT CHECK (
                    capture_status IN ('COMPLETE', 'TRUNCATED')
                ),
                capture_end_reason          TEXT,
                media_start_timestamp_s     REAL,
                media_end_timestamp_s       REAL,
                created_at                  TEXT NOT NULL,
                finalized_at                TEXT,
                schema_version              INTEGER NOT NULL CHECK (schema_version > 0),
                CHECK ({_opaque_id_check("event_id", "evt_")} ),
                CHECK ({_opaque_id_check("occurrence_id", "occ_")} ),
                CHECK ({_opaque_id_check("evidence_id", "evd_")} ),
                CHECK ({_opaque_id_check("outbox_item_id", "outbox_")} ),
                CHECK ({_opaque_id_check("camera_id", "cam_")} ),
                CHECK ({_opaque_id_check("processing_run_id", "run_")} ),
                CHECK ({_opaque_id_check("stream_session_id", "stream_")} ),
                CHECK ({_opaque_id_check("configuration_bundle_id", "cfg_")} ),
                CHECK ({_opaque_id_check("confirmation_operation_id", "op_")} ),
                CHECK (
                    (state = 'STAGING' AND block_code IS NULL
                     AND local_relative_path IS NULL AND byte_size IS NULL
                     AND sha256_digest IS NULL AND capture_status IS NULL
                     AND capture_end_reason IS NULL
                     AND media_start_timestamp_s IS NULL AND media_end_timestamp_s IS NULL
                     AND finalized_at IS NULL)
                    OR
                    (state = 'FINALIZED' AND block_code IS NULL
                     AND local_relative_path IS NOT NULL AND byte_size IS NOT NULL
                     AND sha256_digest IS NOT NULL AND capture_status IS NOT NULL
                     AND capture_end_reason IS NOT NULL
                     AND media_start_timestamp_s IS NOT NULL AND media_end_timestamp_s IS NOT NULL
                     AND finalized_at IS NOT NULL)
                    OR
                    (state = 'BLOCKED' AND block_code IS NOT NULL
                     AND local_relative_path IS NULL AND byte_size IS NULL
                     AND sha256_digest IS NULL AND capture_status IS NULL
                     AND capture_end_reason IS NULL
                     AND media_start_timestamp_s IS NULL AND media_end_timestamp_s IS NULL
                     AND finalized_at IS NOT NULL)
                ),
                CHECK (
                    (media_start_timestamp_s IS NULL AND media_end_timestamp_s IS NULL)
                    OR (media_start_timestamp_s >= 0 AND media_end_timestamp_s >= media_start_timestamp_s)
                ),
                FOREIGN KEY (camera_id, agent_installation_id, organization_id, facility_id)
                    REFERENCES cameras(camera_id, agent_installation_id, organization_id, facility_id),
                FOREIGN KEY (processing_run_id) REFERENCES live_processing_runs(processing_run_id),
                FOREIGN KEY (stream_session_id) REFERENCES live_stream_sessions(stream_session_id),
                FOREIGN KEY (camera_id, configuration_bundle_id)
                    REFERENCES live_configuration_applications(camera_id, configuration_bundle_id)
            )""",
            """CREATE TRIGGER immutable_live_event_evidence_finalization_coordinates
                BEFORE UPDATE OF event_id, occurrence_id, evidence_id, outbox_item_id,
                    candidate_digest, agent_installation_id, organization_id, facility_id,
                    camera_id, processing_run_id, stream_session_id,
                    configuration_bundle_id, configuration_content_digest, semantic_digest,
                    confirmation_operation_id, procedure_id, procedure_version,
                    procedure_hash, location_profile_id, location_profile_version,
                    location_profile_hash, model_id, model_version, pipeline_id,
                    pipeline_version, occurrence_at, monotonic_at, created_at,
                    schema_version ON live_event_evidence_finalizations
                BEGIN
                    SELECT RAISE(ABORT, 'live event evidence coordinates are immutable');
                END""",
            """CREATE INDEX idx_live_event_evidence_finalizations_state
                ON live_event_evidence_finalizations(state, created_at)""",
            """CREATE INDEX idx_live_event_evidence_finalizations_camera
                ON live_event_evidence_finalizations(camera_id, occurrence_at)""",
        ),
    )


def _migrate_13_to_14(connection: MigrationSession) -> None:
    """Retain the exact safe live bundle needed after restart before execution.

    P2-009 intentionally retained only immutable coordinates.  P2-015 must be
    able to revalidate and construct the exact acknowledged configuration after
    a process restart, without re-polling or reconstructing semantics from
    mutable local references.  This canonical document contains no source URI,
    credential material, or media.
    """

    _execute_statements(
        connection,
        (
            f"""CREATE TABLE live_configuration_documents (
                configuration_bundle_id TEXT PRIMARY KEY REFERENCES live_configuration_applications(configuration_bundle_id),
                content_digest          TEXT NOT NULL CHECK (
                    length(content_digest) = 64
                    AND content_digest NOT GLOB '*[^0-9a-f]*'
                ),
                canonical_bundle        BLOB NOT NULL CHECK (typeof(canonical_bundle) = 'blob'),
                stored_at               TEXT NOT NULL,
                schema_version          INTEGER NOT NULL CHECK (schema_version > 0),
                CHECK ({_opaque_id_check("configuration_bundle_id", "cfg_")})
            )""",
            """CREATE TRIGGER immutable_live_configuration_document
                BEFORE UPDATE ON live_configuration_documents
                BEGIN
                    SELECT RAISE(ABORT, 'live configuration document is immutable');
                END""",
        ),
    )


def _migrate_14_to_15(connection: MigrationSession) -> None:
    """Persist bounded P2 camera-status delivery without a telemetry history."""

    _execute_statements(
        connection,
        (
            f"""CREATE TABLE live_status_delivery_reports (
                report_id               INTEGER PRIMARY KEY AUTOINCREMENT,
                report_operation_id     TEXT NOT NULL UNIQUE CHECK (
                    {_opaque_id_check("report_operation_id", "op_")}
                ),
                agent_installation_id   TEXT NOT NULL REFERENCES agent_installations(agent_installation_id),
                camera_id               TEXT NOT NULL,
                payload_digest          TEXT NOT NULL CHECK (
                    length(payload_digest) = 64 AND payload_digest NOT GLOB '*[^0-9a-f]*'
                ),
                canonical_payload       BLOB NOT NULL CHECK (typeof(canonical_payload) = 'blob'),
                coverage_gap_id         INTEGER REFERENCES live_coverage_gaps(coverage_gap_id),
                coverage_gap_operation_id TEXT UNIQUE CHECK (
                    {_opaque_id_check("coverage_gap_operation_id", "op_", nullable=True)}
                ),
                created_at              TEXT NOT NULL,
                delivered_at            TEXT,
                schema_version          INTEGER NOT NULL CHECK (schema_version > 0),
                CHECK ({_opaque_id_check("camera_id", "cam_")})
            )""",
            """CREATE TRIGGER immutable_live_status_delivery_report
                BEFORE UPDATE OF report_id, report_operation_id, agent_installation_id,
                    camera_id, payload_digest, canonical_payload, coverage_gap_id,
                    coverage_gap_operation_id, created_at, schema_version
                ON live_status_delivery_reports
                BEGIN
                    SELECT RAISE(ABORT, 'live status delivery report is immutable');
                END""",
            f"""CREATE TABLE live_status_gap_delivery_state (
                coverage_gap_id         INTEGER PRIMARY KEY REFERENCES live_coverage_gaps(coverage_gap_id),
                gap_operation_id        TEXT NOT NULL UNIQUE CHECK (
                    {_opaque_id_check("gap_operation_id", "op_")}
                ),
                delivered_ended_at      TEXT,
                schema_version          INTEGER NOT NULL CHECK (schema_version > 0)
            )""",
            """CREATE TRIGGER immutable_live_status_gap_delivery_coordinates
                BEFORE UPDATE OF coverage_gap_id, gap_operation_id, schema_version
                ON live_status_gap_delivery_state
                BEGIN
                    SELECT RAISE(ABORT, 'live status gap delivery coordinates are immutable');
                END""",
            """CREATE TABLE live_status_publication_state (
                camera_id               TEXT PRIMARY KEY REFERENCES cameras(camera_id),
                material_digest         TEXT NOT NULL CHECK (
                    length(material_digest) = 64 AND material_digest NOT GLOB '*[^0-9a-f]*'
                ),
                last_delivered_at       TEXT NOT NULL,
                schema_version          INTEGER NOT NULL CHECK (schema_version > 0),
                CHECK (camera_id GLOB 'cam_[0-9A-Za-z]*')
            )""",
            """CREATE INDEX idx_live_status_delivery_reports_pending
                ON live_status_delivery_reports(delivered_at, report_id)""",
            """ALTER TABLE live_camera_operational_state
                ADD COLUMN clock_safety TEXT NOT NULL DEFAULT 'TRUSTED' CHECK (
                    clock_safety IN ('TRUSTED', 'UNTRUSTED')
                )""",
        ),
    )


def _migrate_15_to_16(connection: MigrationSession) -> None:
    """Link a finalized live journal item to the established P1 sync lanes."""

    _execute_statements(
        connection,
        (
            f"""CREATE TABLE live_event_evidence_delivery_links (
                finalization_outbox_item_id TEXT PRIMARY KEY
                    REFERENCES outbox_operations(outbox_item_id),
                event_outbox_item_id        TEXT NOT NULL UNIQUE
                    REFERENCES outbox_operations(outbox_item_id),
                manifest_outbox_item_id     TEXT NOT NULL UNIQUE
                    REFERENCES outbox_operations(outbox_item_id),
                event_id                    TEXT NOT NULL UNIQUE
                    REFERENCES operational_events(event_id),
                evidence_id                 TEXT NOT NULL UNIQUE
                    REFERENCES evidence_manifests(evidence_id),
                materialized_at             TEXT NOT NULL,
                schema_version              INTEGER NOT NULL CHECK (schema_version > 0),
                CHECK ({_opaque_id_check("finalization_outbox_item_id", "outbox_")}),
                CHECK ({_opaque_id_check("event_outbox_item_id", "outbox_")}),
                CHECK ({_opaque_id_check("manifest_outbox_item_id", "outbox_")}),
                CHECK ({_opaque_id_check("event_id", "evt_")}),
                CHECK ({_opaque_id_check("evidence_id", "evd_")})
            )""",
            """CREATE TRIGGER immutable_live_event_evidence_delivery_link
                BEFORE UPDATE ON live_event_evidence_delivery_links
                BEGIN
                    SELECT RAISE(ABORT, 'live event evidence delivery link is immutable');
                END""",
            """CREATE INDEX idx_live_event_evidence_delivery_links_event
                ON live_event_evidence_delivery_links(event_id)""",
        ),
    )


def _migrate_16_to_17(connection: MigrationSession) -> None:
    """Retain one bounded setup JPEG only while exact delivery is unresolved."""

    _execute_statements(
        connection,
        (
            f"""CREATE TABLE live_setup_snapshot_progress (
                operation_id              TEXT PRIMARY KEY
                    REFERENCES live_setup_operation_receipts(operation_id),
                frame_width               INTEGER NOT NULL CHECK (
                    frame_width > 0 AND frame_width <= 16384
                ),
                frame_height              INTEGER NOT NULL CHECK (
                    frame_height > 0 AND frame_height <= 16384
                ),
                byte_size                 INTEGER NOT NULL CHECK (
                    byte_size > 0 AND byte_size <= 20971520
                ),
                sha256_digest             TEXT NOT NULL CHECK (
                    length(sha256_digest) = 64
                    AND sha256_digest NOT GLOB '*[^0-9a-f]*'
                ),
                jpeg_content              BLOB NOT NULL CHECK (
                    typeof(jpeg_content) = 'blob'
                    AND length(jpeg_content) = byte_size
                ),
                manifest_operation_id     TEXT NOT NULL CHECK (
                    {_opaque_id_check("manifest_operation_id", "op_")}
                ),
                manifest_correlation_id   TEXT NOT NULL CHECK (
                    {_opaque_id_check("manifest_correlation_id", "corr_")}
                ),
                completion_operation_id   TEXT NOT NULL CHECK (
                    {_opaque_id_check("completion_operation_id", "op_")}
                ),
                completion_correlation_id TEXT NOT NULL CHECK (
                    {_opaque_id_check("completion_correlation_id", "corr_")}
                ),
                evidence_id               TEXT CHECK (
                    {_opaque_id_check("evidence_id", "evd_", nullable=True)}
                ),
                object_version_id         TEXT CHECK (
                    object_version_id IS NULL
                    OR length(object_version_id) BETWEEN 1 AND 1024
                ),
                created_at                TEXT NOT NULL,
                updated_at                TEXT NOT NULL,
                schema_version            INTEGER NOT NULL CHECK (schema_version > 0),
                CHECK (object_version_id IS NULL OR evidence_id IS NOT NULL)
            )""",
            """CREATE TRIGGER immutable_live_setup_snapshot_coordinates
                BEFORE UPDATE OF operation_id, frame_width, frame_height, byte_size,
                    sha256_digest, jpeg_content, manifest_operation_id,
                    manifest_correlation_id, completion_operation_id,
                    completion_correlation_id, created_at, schema_version
                    ON live_setup_snapshot_progress
                BEGIN
                    SELECT RAISE(ABORT, 'setup snapshot progress coordinates are immutable');
                END""",
            """CREATE TRIGGER monotonic_live_setup_snapshot_evidence
                BEFORE UPDATE OF evidence_id ON live_setup_snapshot_progress
                WHEN OLD.evidence_id IS NOT NULL AND NEW.evidence_id IS NOT OLD.evidence_id
                BEGIN
                    SELECT RAISE(ABORT, 'setup snapshot evidence identity is immutable');
                END""",
            """CREATE TRIGGER monotonic_live_setup_snapshot_version
                BEFORE UPDATE OF object_version_id ON live_setup_snapshot_progress
                WHEN OLD.object_version_id IS NOT NULL
                     AND NEW.object_version_id IS NOT OLD.object_version_id
                BEGIN
                    SELECT RAISE(ABORT, 'setup snapshot object version is immutable');
                END""",
        ),
    )


def _migrate_17_to_18(connection: MigrationSession) -> None:
    """Link an evidence-blocked live candidate to its event-only sync lane."""

    _execute_statements(
        connection,
        (
            f"""CREATE TABLE live_event_evidence_failure_delivery_links (
                finalization_outbox_item_id TEXT PRIMARY KEY
                    REFERENCES outbox_operations(outbox_item_id),
                event_outbox_item_id        TEXT NOT NULL UNIQUE
                    REFERENCES outbox_operations(outbox_item_id),
                event_id                    TEXT NOT NULL UNIQUE
                    REFERENCES operational_events(event_id),
                evidence_id                 TEXT NOT NULL UNIQUE,
                failure_code                TEXT NOT NULL CHECK (
                    failure_code IN (
                        'GAP_BOUNDARY', 'DISK_RESERVE_LOW', 'INSUFFICIENT_FRAMES',
                        'ENCODER_FAILED', 'ARTIFACT_INVALID', 'RECOVERY_FAILED'
                    )
                ),
                materialized_at             TEXT NOT NULL,
                schema_version              INTEGER NOT NULL CHECK (schema_version > 0),
                CHECK ({_opaque_id_check("finalization_outbox_item_id", "outbox_")}),
                CHECK ({_opaque_id_check("event_outbox_item_id", "outbox_")}),
                CHECK ({_opaque_id_check("event_id", "evt_")}),
                CHECK ({_opaque_id_check("evidence_id", "evd_")})
            )""",
            """CREATE TRIGGER immutable_live_event_evidence_failure_delivery_link
                BEFORE UPDATE ON live_event_evidence_failure_delivery_links
                BEGIN
                    SELECT RAISE(ABORT, 'live event evidence failure delivery link is immutable');
                END""",
            """CREATE INDEX idx_live_event_evidence_failure_delivery_links_event
                ON live_event_evidence_failure_delivery_links(event_id)""",
        ),
    )


def _migrate_18_to_19(connection: MigrationSession) -> None:
    """Retain bounded processing-failure meaning without weakening v12 checks."""

    _execute_statements(
        connection,
        (
            """ALTER TABLE live_configuration_applications
                ADD COLUMN processing_failure_code TEXT CHECK (
                    processing_failure_code IS NULL OR (
                        application_state = 'BLOCKED' AND safe_block_code IS NULL
                        AND processing_failure_code IN (
                            'INFERENCE_UNAVAILABLE', 'EVIDENCE_UNAVAILABLE',
                            'RUNTIME_UNAVAILABLE'
                        )
                    )
                )""",
            """ALTER TABLE live_camera_operational_state
                ADD COLUMN processing_failure_state TEXT CHECK (
                    processing_failure_state IS NULL OR (
                        observed_state = 'BLOCKED_CONFIGURATION'
                        AND acknowledged_state IS NULL
                        AND processing_failure_state IN (
                            'INFERENCE_UNAVAILABLE', 'EVIDENCE_UNAVAILABLE',
                            'RUNTIME_UNAVAILABLE'
                        )
                    )
                )""",
            """ALTER TABLE live_stream_sessions
                ADD COLUMN processing_failure_reason TEXT CHECK (
                    processing_failure_reason IS NULL OR (
                        ended_at IS NOT NULL AND end_reason = 'BLOCKED_CONFIGURATION'
                        AND processing_failure_reason IN (
                            'INFERENCE_UNAVAILABLE', 'EVIDENCE_UNAVAILABLE',
                            'RUNTIME_UNAVAILABLE'
                        )
                    )
                )""",
            """ALTER TABLE live_coverage_gaps
                ADD COLUMN processing_failure_reason TEXT CHECK (
                    processing_failure_reason IS NULL OR (
                        reason = 'BLOCKED_CONFIGURATION'
                        AND processing_failure_reason IN (
                            'INFERENCE_UNAVAILABLE', 'EVIDENCE_UNAVAILABLE',
                            'RUNTIME_UNAVAILABLE'
                        )
                    )
                )""",
            """CREATE TRIGGER immutable_live_processing_failure_gap_reason
                BEFORE UPDATE OF processing_failure_reason ON live_coverage_gaps
                WHEN NEW.processing_failure_reason IS NOT OLD.processing_failure_reason
                BEGIN
                    SELECT RAISE(ABORT, 'coverage processing failure reason is immutable');
                END""",
        ),
    )


_CANONICAL_MIGRATIONS: tuple[Migration, ...] = (
    Migration(0, 1, "001_edge_identity_and_configuration", _migrate_0_to_1),
    Migration(1, 2, "002_edge_events_evidence_and_outbox", _migrate_1_to_2),
    Migration(
        2,
        3,
        "003_edge_retry_quarantine_and_health",
        _migrate_2_to_3,
        requires_recovery_backup=True,
    ),
    Migration(3, 4, "004_edge_pairing_receipt", _migrate_3_to_4),
    Migration(4, 5, "005_edge_agent_rotation_receipts", _migrate_4_to_5),
    Migration(5, 6, "006_edge_credential_delivery_requests", _migrate_5_to_6),
    Migration(6, 7, "007_edge_credential_lifecycle_requests", _migrate_6_to_7),
    Migration(7, 8, "008_edge_evidence_upload_recovery", _migrate_7_to_8),
    Migration(8, 9, "009_edge_outbox_wire_payloads", _migrate_8_to_9),
    Migration(9, 10, "010_edge_heartbeat_publication_state", _migrate_9_to_10),
    Migration(10, 11, "011_edge_heartbeat_delivery_operations", _migrate_10_to_11),
    Migration(11, 12, "012_edge_live_state", _migrate_11_to_12),
    Migration(12, 13, "013_edge_live_event_evidence_finalization", _migrate_12_to_13),
    Migration(13, 14, "014_edge_live_configuration_documents", _migrate_13_to_14),
    Migration(14, 15, "015_edge_live_status_delivery", _migrate_14_to_15),
    Migration(15, 16, "016_edge_live_event_evidence_delivery", _migrate_15_to_16),
    Migration(16, 17, "017_edge_setup_snapshot_delivery_progress", _migrate_16_to_17),
    Migration(17, 18, "018_edge_live_event_evidence_failures", _migrate_17_to_18),
    Migration(18, 19, "019_edge_live_processing_failures", _migrate_18_to_19),
)
MIGRATIONS = _CANONICAL_MIGRATIONS


def validate_migration_registry(migrations: Sequence[Migration]) -> None:
    """Accept only the canonical, code-owned migration registry."""
    expected_from = 0
    names: set[str] = set()
    for migration in migrations:
        if migration.from_version != expected_from:
            raise InvalidEdgeSchemaError(
                "Edge migration registry is not contiguous: expected migration "
                f"from version {expected_from}, found {migration.from_version}"
            )
        if migration.to_version != migration.from_version + 1:
            raise InvalidEdgeSchemaError(
                f"Edge migration '{migration.name}' is not an exact one-version step"
            )
        if migration.name in names:
            raise InvalidEdgeSchemaError(f"Duplicate edge migration name '{migration.name}'")
        names.add(migration.name)
        expected_from = migration.to_version
    if expected_from != CURRENT_SCHEMA_VERSION:
        raise InvalidEdgeSchemaError(
            "Edge migration registry ends at version "
            f"{expected_from}, expected {CURRENT_SCHEMA_VERSION}"
        )
    if len(migrations) != len(_CANONICAL_MIGRATIONS):
        raise InvalidEdgeSchemaError("Edge migration registry is not canonical")
    for migration, canonical in zip(migrations, _CANONICAL_MIGRATIONS, strict=True):
        if (
            migration.from_version != canonical.from_version
            or migration.to_version != canonical.to_version
            or migration.name != canonical.name
            or migration.requires_recovery_backup != canonical.requires_recovery_backup
            or migration.apply is not canonical.apply
        ):
            raise InvalidEdgeSchemaError("Edge migration registry is not canonical")


def migration_backup_path(database_path: Path, migration: Migration) -> Path:
    """Return the deterministic recovery artifact for one complex migration."""
    return database_path.with_name(
        f"{database_path.name}.migration-v{migration.from_version}"
        f"-to-v{migration.to_version}.backup"
    )


def migration_backup_metadata_path(backup_path: Path) -> Path:
    """Return the authenticated metadata sidecar for a recovery artifact."""
    return backup_path.with_name(f"{backup_path.name}.json")


def sqlite_read_only_uri(path: Path) -> str:
    """Build a percent-encoded SQLite URI for any legal local filename."""
    return f"{path.resolve().as_uri()}?mode=ro"


def schema_fingerprint(connection: sqlite3.Connection) -> str:
    """Hash the complete application-owned SQLite schema deterministically."""
    rows = connection.execute(
        """SELECT type, name, tbl_name, sql
           FROM sqlite_master
           WHERE name NOT LIKE 'sqlite_%' AND sql IS NOT NULL
           ORDER BY type, name"""
    ).fetchall()
    canonical = json.dumps(
        [[str(value) for value in row] for row in rows],
        ensure_ascii=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def expected_schema_fingerprint(
    migrations: Sequence[Migration],
    version: int,
) -> str:
    """Build the exact expected schema at one supported registry boundary."""
    expected = sqlite3.connect(":memory:", isolation_level=None)
    try:
        expected.execute("PRAGMA foreign_keys = ON")
        for migration in migrations[:version]:
            migration.apply(MigrationSession(expected.execute))
        return schema_fingerprint(expected)
    finally:
        expected.close()


def database_identity(connection: sqlite3.Connection) -> str:
    """Read the immutable identity assigned when the edge store is created."""
    try:
        rows = connection.execute(
            "SELECT singleton, database_identity FROM edge_store_metadata"
        ).fetchall()
    except sqlite3.DatabaseError as exc:
        raise InvalidEdgeSchemaError("Edge database identity metadata is missing") from exc
    if len(rows) != 1 or int(rows[0][0]) != 1:
        raise InvalidEdgeSchemaError("Edge database identity metadata is invalid")
    identity = str(rows[0][1])
    if len(identity) != 64 or any(character not in "0123456789abcdef" for character in identity):
        raise InvalidEdgeSchemaError("Edge database identity is not a ratified digest")
    return identity


def _file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load_backup_metadata(metadata_path: Path) -> dict[str, Any]:
    try:
        value = json.loads(metadata_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise InvalidEdgeSchemaError("Recovery backup metadata is unreadable") from exc
    if not isinstance(value, dict):
        raise InvalidEdgeSchemaError("Recovery backup metadata is invalid")
    return value


def _validate_recovery_backup(
    backup_path: Path,
    migration: Migration,
    *,
    source_database_identity: str,
    source_schema_fingerprint: str,
) -> None:
    metadata_path = migration_backup_metadata_path(backup_path)
    if not backup_path.is_file() or not metadata_path.is_file():
        raise InvalidEdgeSchemaError("Recovery backup and metadata must both exist")
    metadata = _load_backup_metadata(metadata_path)
    expected_metadata: dict[str, Any] = {
        "manifest_version": 1,
        "migration_name": migration.name,
        "from_version": migration.from_version,
        "to_version": migration.to_version,
        "source_database_identity": source_database_identity,
        "source_schema_fingerprint": source_schema_fingerprint,
    }
    for key, expected_value in expected_metadata.items():
        if metadata.get(key) != expected_value:
            raise InvalidEdgeSchemaError(
                f"Recovery backup metadata does not match source field '{key}'"
            )
    if metadata.get("backup_sha256") != _file_digest(backup_path):
        raise InvalidEdgeSchemaError("Recovery backup digest does not match metadata")

    try:
        with sqlite3.connect(sqlite_read_only_uri(backup_path), uri=True) as backup:
            version = int(backup.execute("PRAGMA user_version").fetchone()[0])
            integrity = str(backup.execute("PRAGMA integrity_check").fetchone()[0])
            identity = database_identity(backup)
            fingerprint = schema_fingerprint(backup)
    except sqlite3.DatabaseError as exc:
        raise InvalidEdgeSchemaError("Recovery backup is not readable SQLite") from exc
    if (
        version != migration.from_version
        or integrity != "ok"
        or identity != source_database_identity
        or fingerprint != source_schema_fingerprint
    ):
        raise InvalidEdgeSchemaError("Recovery backup does not match its source schema")


def create_recovery_backup(
    connection: sqlite3.Connection,
    database_path: Path,
    migration: Migration,
) -> Path:
    """Create a source-bound snapshot while the caller owns the writer lock."""
    if not connection.in_transaction:
        raise EdgeMigrationError("Recovery backup requires an active SQLite writer lock")
    backup_path = migration_backup_path(database_path, migration)
    metadata_path = migration_backup_metadata_path(backup_path)
    source_identity = database_identity(connection)
    source_fingerprint = schema_fingerprint(connection)
    if backup_path.exists() or metadata_path.exists():
        _validate_recovery_backup(
            backup_path,
            migration,
            source_database_identity=source_identity,
            source_schema_fingerprint=source_fingerprint,
        )
        return backup_path

    backup_descriptor, backup_temporary_name = tempfile.mkstemp(
        prefix=f".{backup_path.name}.", suffix=".tmp", dir=backup_path.parent
    )
    os.close(backup_descriptor)
    backup_temporary_path = Path(backup_temporary_name)
    metadata_descriptor, metadata_temporary_name = tempfile.mkstemp(
        prefix=f".{metadata_path.name}.", suffix=".tmp", dir=metadata_path.parent
    )
    metadata_temporary_path = Path(metadata_temporary_name)
    try:
        with (
            sqlite3.connect(sqlite_read_only_uri(database_path), uri=True) as source,
            sqlite3.connect(backup_temporary_path) as backup,
        ):
            source.backup(backup)
            backup.commit()
        os.chmod(backup_temporary_path, 0o600)
        with backup_temporary_path.open("rb") as handle:
            os.fsync(handle.fileno())
        metadata = {
            "manifest_version": 1,
            "migration_name": migration.name,
            "from_version": migration.from_version,
            "to_version": migration.to_version,
            "source_database_identity": source_identity,
            "source_schema_fingerprint": source_fingerprint,
            "backup_sha256": _file_digest(backup_temporary_path),
        }
        with os.fdopen(metadata_descriptor, "w", encoding="utf-8") as metadata_handle:
            metadata_handle.write(
                json.dumps(metadata, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
            )
            metadata_handle.write("\n")
            metadata_handle.flush()
            os.fsync(metadata_handle.fileno())
        metadata_descriptor = -1
        os.chmod(metadata_temporary_path, 0o600)
        os.replace(backup_temporary_path, backup_path)
        os.replace(metadata_temporary_path, metadata_path)
        _fsync_directory(database_path.parent)
    finally:
        if metadata_descriptor >= 0:
            os.close(metadata_descriptor)
        backup_temporary_path.unlink(missing_ok=True)
        metadata_temporary_path.unlink(missing_ok=True)

    _validate_recovery_backup(
        backup_path,
        migration,
        source_database_identity=source_identity,
        source_schema_fingerprint=source_fingerprint,
    )
    return backup_path


def remove_recovery_backup(backup_path: Path) -> None:
    backup_path.unlink(missing_ok=True)
    migration_backup_metadata_path(backup_path).unlink(missing_ok=True)
    _fsync_directory(backup_path.parent)


def recover_prior_schema(
    connection: sqlite3.Connection,
    migration: Migration,
    backup_path: Path,
) -> None:
    """Verify rollback retained the exact source; never overwrite later commits."""
    source_identity = database_identity(connection)
    source_fingerprint = schema_fingerprint(connection)
    _validate_recovery_backup(
        backup_path,
        migration,
        source_database_identity=source_identity,
        source_schema_fingerprint=source_fingerprint,
    )
    try:
        version = int(connection.execute("PRAGMA user_version").fetchone()[0])
        integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
    except sqlite3.DatabaseError:
        version = -1
        integrity = "unreadable"
    if version == migration.from_version and integrity == "ok":
        return
    raise EdgeMigrationError(
        f"Migration '{migration.name}' escaped transactional rollback; "
        "the source-bound recovery backup was retained for explicit recovery"
    )


def utc_now_text() -> str:
    return datetime.now(UTC).isoformat()


def _fsync_directory(directory: Path) -> None:
    descriptor = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


validate_migration_registry(MIGRATIONS)
