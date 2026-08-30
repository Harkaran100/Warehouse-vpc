"""P1-012 storage, migration, recovery, and Phase 0 boundary tests."""

from __future__ import annotations

import dataclasses
import hashlib
import shutil
import sqlite3
import threading
from pathlib import Path
from typing import Any

import pytest

from warehouse_vpc.edge import migrations as migration_module
from warehouse_vpc.edge.migrations import (
    CURRENT_SCHEMA_VERSION,
    MIGRATIONS,
    MigrationSession,
    migration_backup_metadata_path,
    migration_backup_path,
    validate_migration_registry,
)
from warehouse_vpc.edge.store import (
    EdgeOperationalStore,
    InvalidEdgeSchemaError,
    NewerEdgeSchemaError,
    Phase0ImportRequiredError,
    Phase0ReviewStoreSource,
)

_NOW = "2026-08-14T12:00:00+00:00"
_DIGEST = "a" * 64

_EXPECTED_TABLES = {
    "edge_schema_migrations",
    "edge_store_metadata",
    "agent_installations",
    "cameras",
    "configuration_bundles",
    "bundle_pointers",
    "credential_metadata",
    "processing_runs",
    "operational_events",
    "evidence_manifests",
    "outbox_operations",
    "acknowledgements",
    "outbox_retry_attempts",
    "quarantine_entries",
    "evidence_upload_progress",
    "outbox_wire_payloads",
    "health_buffer",
    "heartbeat_publication_state",
    "pairing_receipts",
}


def _create_schema_at_version(path: Path, target_version: int) -> None:
    connection = sqlite3.connect(path, isolation_level=None)
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        for migration in MIGRATIONS[:target_version]:
            connection.execute("BEGIN IMMEDIATE")
            migration.apply(MigrationSession(connection.execute))
            connection.execute(
                """INSERT INTO edge_schema_migrations(version, name, applied_at)
                   VALUES (?, ?, ?)""",
                (migration.to_version, migration.name, _NOW),
            )
            connection.execute(f"PRAGMA user_version = {migration.to_version}")
            connection.commit()
    finally:
        connection.close()


def _insert_installation(connection: Any) -> None:
    connection.execute(
        """INSERT INTO agent_installations(
               agent_installation_id, organization_id, facility_id,
               site_agent_id, pairing_state, schema_version, created_at, updated_at
           ) VALUES (?, ?, ?, ?, 'PAIRED', 1, ?, ?)""",
        (
            "inst_" + "1" * 32,
            "org_" + "2" * 32,
            "fac_" + "3" * 32,
            "agent_" + "4" * 32,
            _NOW,
            _NOW,
        ),
    )
    connection.execute(
        """INSERT INTO cameras(
               camera_id, agent_installation_id, organization_id, facility_id,
               schema_version, created_at
           ) VALUES (?, ?, ?, ?, 1, ?)""",
        (
            "cam_" + "6" * 32,
            "inst_" + "1" * 32,
            "org_" + "2" * 32,
            "fac_" + "3" * 32,
            _NOW,
        ),
    )


def _insert_processing_run(connection: Any) -> None:
    connection.execute(
        """INSERT INTO processing_runs(
               processing_run_id, agent_installation_id, organization_id,
               facility_id, camera_id, configuration_bundle_id, source_kind,
               source_asset_id, stream_session_id, status, software_version,
               model_version, pipeline_version, started_at, finished_at,
               schema_version
           ) VALUES (?, ?, ?, ?, ?, NULL, 'UPLOAD', ?, NULL, 'COMPLETED',
                     '1.0.0', 'model-1', 'pipeline-1', ?, ?, 1)""",
        (
            "run_" + "5" * 32,
            "inst_" + "1" * 32,
            "org_" + "2" * 32,
            "fac_" + "3" * 32,
            "cam_" + "6" * 32,
            "asset_" + "7" * 64,
            _NOW,
            _NOW,
        ),
    )


def _insert_outbox(connection: Any) -> None:
    connection.execute(
        """INSERT INTO outbox_operations(
               outbox_item_id, agent_installation_id, organization_id,
               facility_id, camera_id, operation_kind,
               operation_schema_version, referenced_resource_kind,
               referenced_resource_id, payload_digest, canonical_payload,
               state, attempt_count, next_attempt_at, created_at, schema_version
           ) VALUES (?, ?, ?, ?, ?, 'event_snapshot', 1, 'event', ?, ?, ?,
                     'PENDING', 0, ?, ?, 1)""",
        (
            "outbox_" + "8" * 32,
            "inst_" + "1" * 32,
            "org_" + "2" * 32,
            "fac_" + "3" * 32,
            "cam_" + "6" * 32,
            "evt_" + "9" * 32,
            _DIGEST,
            sqlite3.Binary(b"{}"),
            _NOW,
            _NOW,
        ),
    )


def _table_names(store: EdgeOperationalStore) -> set[str]:
    return {
        str(row[0])
        for row in store.fetch_all(
            """SELECT name FROM sqlite_master
               WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"""
        )
    }


def test_fresh_database_applies_the_complete_ordered_registry(tmp_path: Path) -> None:
    database = tmp_path / "edge.db"
    with EdgeOperationalStore(database) as store:
        assert store.schema_version == CURRENT_SCHEMA_VERSION
        assert _EXPECTED_TABLES <= _table_names(store)
        assert store.fetch_all(
            "SELECT version, name FROM edge_schema_migrations ORDER BY version"
        ) == tuple((migration.to_version, migration.name) for migration in MIGRATIONS)
        assert store.fetch_one("SELECT 1 FROM pragma_foreign_keys") == (1,)
        assert store.fetch_one("SELECT synchronous FROM pragma_synchronous") == (2,)
        assert store.fetch_one("SELECT secure_delete FROM pragma_secure_delete") == (1,)
        assert store.fetch_one("SELECT journal_mode FROM pragma_journal_mode") == ("delete",)


def test_runtime_accepts_only_the_canonical_migration_registry(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    complex_migration = MIGRATIONS[2]

    def noncanonical_action(_session: MigrationSession) -> None:
        return

    altered_registries = (
        (
            *MIGRATIONS[:2],
            dataclasses.replace(complex_migration, name="003_unregistered_name"),
            *MIGRATIONS[3:],
        ),
        (
            *MIGRATIONS[:2],
            dataclasses.replace(complex_migration, requires_recovery_backup=False),
            *MIGRATIONS[3:],
        ),
        (
            *MIGRATIONS[:2],
            dataclasses.replace(complex_migration, apply=noncanonical_action),
            *MIGRATIONS[3:],
        ),
    )
    for registry in altered_registries:
        with pytest.raises(InvalidEdgeSchemaError, match="not canonical"):
            validate_migration_registry(registry)

    constructor: Any = EdgeOperationalStore
    with pytest.raises(TypeError, match="unexpected keyword argument 'migrations'"):
        constructor(tmp_path / "noncanonical.db", migrations=MIGRATIONS)
    assert not (tmp_path / "noncanonical.db").exists()

    monkeypatch.setattr(migration_module, "MIGRATIONS", altered_registries[0])
    with EdgeOperationalStore(tmp_path / "canonical.db") as store:
        assert store.fetch_all("SELECT name FROM edge_schema_migrations ORDER BY version") == tuple(
            (migration.name,) for migration in MIGRATIONS
        )


def test_private_migration_fault_seam_is_fail_only(tmp_path: Path) -> None:
    database = tmp_path / "fail-only.db"
    _create_schema_at_version(database, 2)

    def accidentally_returns(session: MigrationSession) -> None:
        session.execute("CREATE TABLE unregistered_schema(value TEXT)")

    with pytest.raises(RuntimeError, match="fault hook must raise"):
        EdgeOperationalStore._open_for_migration_test(
            database,
            migration_from_version=2,
            fault=accidentally_returns,
        )

    with EdgeOperationalStore(database) as store:
        assert store.schema_version == CURRENT_SCHEMA_VERSION
        assert (
            store.fetch_one("SELECT name FROM sqlite_master WHERE name = 'unregistered_schema'")
            is None
        )


@pytest.mark.parametrize("starting_version", [0, 1, 2, 3])
def test_every_supported_upgrade_preserves_existing_rows(
    tmp_path: Path,
    starting_version: int,
) -> None:
    database = tmp_path / f"edge-v{starting_version}.db"
    _create_schema_at_version(database, starting_version)
    if starting_version >= 1:
        connection = sqlite3.connect(database)
        _insert_installation(connection)
        if starting_version >= 2:
            _insert_processing_run(connection)
            _insert_outbox(connection)
        connection.commit()
        connection.close()

    with EdgeOperationalStore(database) as store:
        assert store.schema_version == CURRENT_SCHEMA_VERSION
        assert _EXPECTED_TABLES <= _table_names(store)
        if starting_version >= 1:
            assert store.fetch_one("SELECT pairing_state FROM agent_installations") == ("PAIRED",)
        if starting_version >= 2:
            assert store.fetch_one("SELECT state, attempt_count FROM outbox_operations") == (
                "PENDING",
                0,
            )


def test_failed_complex_migration_keeps_prior_state_and_recovery_artifact(
    tmp_path: Path,
) -> None:
    database = tmp_path / "edge-v2.db"
    _create_schema_at_version(database, 2)
    connection = sqlite3.connect(database)
    _insert_installation(connection)
    _insert_processing_run(connection)
    _insert_outbox(connection)
    connection.commit()
    connection.close()

    complex_migration = MIGRATIONS[2]

    def fail_after_partial_ddl(connection: MigrationSession) -> None:
        connection.execute("CREATE TABLE migration_must_rollback(value TEXT)")
        raise RuntimeError("simulated complex migration failure")

    backup = migration_backup_path(database, complex_migration)
    metadata = migration_backup_metadata_path(backup)

    with pytest.raises(RuntimeError, match="simulated complex migration failure"):
        EdgeOperationalStore._open_for_migration_test(
            database,
            migration_from_version=2,
            fault=fail_after_partial_ddl,
        )

    assert backup.is_file()
    assert metadata.is_file()
    connection = sqlite3.connect(database)
    try:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 2
        assert (
            connection.execute(
                "SELECT name FROM sqlite_master WHERE name = 'migration_must_rollback'"
            ).fetchone()
            is None
        )
        assert connection.execute("SELECT state FROM outbox_operations").fetchone() == ("PENDING",)
    finally:
        connection.close()

    with EdgeOperationalStore(database) as recovered:
        assert recovered.schema_version == CURRENT_SCHEMA_VERSION
        assert recovered.fetch_one("SELECT state FROM outbox_operations") == ("PENDING",)
    assert not backup.exists()
    assert not metadata.exists()


def test_migration_session_blocks_commit_and_preserves_data_and_first_good_backup(
    tmp_path: Path,
) -> None:
    database = tmp_path / "escaped.db"
    _create_schema_at_version(database, 2)
    connection = sqlite3.connect(database)
    _insert_installation(connection)
    _insert_processing_run(connection)
    _insert_outbox(connection)
    connection.commit()
    connection.close()
    complex_migration = MIGRATIONS[2]

    def delete_then_try_commit(connection: MigrationSession) -> None:
        connection.execute("DELETE FROM outbox_operations")
        assert not hasattr(connection, "commit")
        assert not hasattr(connection, "rollback")
        assert not hasattr(connection, "close")
        with pytest.raises(ValueError, match="registered DDL"):
            connection.execute("COMMIT")
        raise RuntimeError("restricted migration failure")

    with pytest.raises(RuntimeError, match="restricted migration failure"):
        EdgeOperationalStore._open_for_migration_test(
            database,
            migration_from_version=2,
            fault=delete_then_try_commit,
        )

    backup = migration_backup_path(database, complex_migration)
    assert backup.is_file()
    metadata = migration_backup_metadata_path(backup)
    assert metadata.is_file()
    first_backup_digest = hashlib.sha256(backup.read_bytes()).digest()
    first_metadata = metadata.read_bytes()

    live = sqlite3.connect(database)
    try:
        assert live.execute("PRAGMA user_version").fetchone() == (2,)
        assert live.execute("SELECT state FROM outbox_operations").fetchone() == ("PENDING",)
    finally:
        live.close()

    recovery = sqlite3.connect(backup)
    try:
        assert recovery.execute("PRAGMA user_version").fetchone() == (2,)
        assert recovery.execute("SELECT state FROM outbox_operations").fetchone() == ("PENDING",)
    finally:
        recovery.close()

    def fail_retry(_connection: MigrationSession) -> None:
        raise RuntimeError("retry still fails")

    with pytest.raises(RuntimeError, match="retry still fails"):
        EdgeOperationalStore._open_for_migration_test(
            database,
            migration_from_version=2,
            fault=fail_retry,
        )
    assert hashlib.sha256(backup.read_bytes()).digest() == first_backup_digest
    assert metadata.read_bytes() == first_metadata

    with EdgeOperationalStore(database) as recovered:
        assert recovered.fetch_one("SELECT state FROM outbox_operations") == ("PENDING",)
    assert not backup.exists()
    assert not metadata.exists()


def test_newer_schema_is_refused_without_modification(tmp_path: Path) -> None:
    database = tmp_path / "future.db"
    connection = sqlite3.connect(database)
    connection.execute(
        "CREATE TABLE edge_schema_migrations(version INTEGER, name TEXT, applied_at TEXT)"
    )
    connection.execute("CREATE TABLE future_marker(value TEXT)")
    connection.execute("INSERT INTO future_marker VALUES ('untouched')")
    connection.execute("PRAGMA user_version = 99")
    connection.commit()
    connection.close()
    before = hashlib.sha256(database.read_bytes()).digest()

    with pytest.raises(NewerEdgeSchemaError, match="newer than supported"):
        EdgeOperationalStore(database)

    assert hashlib.sha256(database.read_bytes()).digest() == before
    connection = sqlite3.connect(database)
    try:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 99
        assert connection.execute("SELECT value FROM future_marker").fetchone() == ("untouched",)
    finally:
        connection.close()


def test_transaction_rolls_back_all_writes_on_failure(tmp_path: Path) -> None:
    with EdgeOperationalStore(tmp_path / "edge.db") as store:
        with (
            pytest.raises(RuntimeError, match="stop transaction"),
            store.transaction() as connection,
        ):
            _insert_installation(connection)
            raise RuntimeError("stop transaction")

        assert store.fetch_one("SELECT COUNT(*) FROM agent_installations") == (0,)
        with store.transaction() as connection:
            _insert_installation(connection)
        assert store.fetch_one("SELECT COUNT(*) FROM agent_installations") == (1,)


def test_busy_timeout_fails_before_a_second_writer_partially_writes(
    tmp_path: Path,
) -> None:
    database = tmp_path / "busy.db"
    store = EdgeOperationalStore(database, busy_timeout_ms=20)
    locker = sqlite3.connect(database, isolation_level=None)
    try:
        locker.execute("BEGIN IMMEDIATE")
        with (
            pytest.raises(sqlite3.OperationalError, match="locked"),
            store.transaction() as connection,
        ):
            _insert_installation(connection)
        assert store.fetch_one("SELECT COUNT(*) FROM agent_installations") == (0,)
        locker.rollback()
        with store.transaction() as connection:
            _insert_installation(connection)
        assert store.fetch_one("SELECT COUNT(*) FROM agent_installations") == (1,)
    finally:
        locker.rollback()
        locker.close()
        store.close()


def test_constraints_reject_cross_installation_bundle_and_unsafe_path(
    tmp_path: Path,
) -> None:
    with EdgeOperationalStore(tmp_path / "constraints.db") as store:
        with store.transaction() as connection:
            _insert_installation(connection)
            connection.execute(
                """INSERT INTO configuration_bundles(
                       configuration_bundle_id, agent_installation_id,
                       organization_id, facility_id, configuration_version,
                       schema_version, payload_digest, canonical_payload, received_at
                   ) VALUES (?, ?, ?, ?, 1, 1, ?, ?, ?)""",
                (
                    "cfg_" + "a" * 32,
                    "inst_" + "1" * 32,
                    "org_" + "2" * 32,
                    "fac_" + "3" * 32,
                    _DIGEST,
                    sqlite3.Binary(b"{}"),
                    _NOW,
                ),
            )

        with (
            pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY constraint"),
            store.transaction() as connection,
        ):
            connection.execute(
                """INSERT INTO credential_metadata(
                       credential_id, credential_version, agent_installation_id,
                       organization_id, facility_id, camera_id, status,
                       updated_at, schema_version
                   ) VALUES (?, 1, ?, ?, ?, ?, 'AVAILABLE', ?, 1)""",
                (
                    "cred_" + "d" * 32,
                    "inst_" + "1" * 32,
                    "org_" + "e" * 32,
                    "fac_" + "3" * 32,
                    "cam_" + "6" * 32,
                    _NOW,
                ),
            )

        with store.transaction() as connection:
            _insert_processing_run(connection)
            connection.execute(
                """INSERT INTO operational_events(
                       event_id, occurrence_id, processing_run_id,
                       agent_installation_id, organization_id, facility_id,
                       camera_id, configuration_bundle_id, procedure_id,
                       procedure_version, procedure_hash, location_profile_id,
                       location_profile_version, location_profile_hash,
                       lifecycle_status, transition_version, status_at,
                       payload_digest, canonical_payload, created_at, updated_at,
                       schema_version
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, NULL, 'proc', 1, ?, 'profile',
                             1, ?, 'RESOLVED', 1, ?, ?, ?, ?, ?, 1)""",
                (
                    "evt_" + "9" * 32,
                    "occ_" + "b" * 32,
                    "run_" + "5" * 32,
                    "inst_" + "1" * 32,
                    "org_" + "2" * 32,
                    "fac_" + "3" * 32,
                    "cam_" + "6" * 32,
                    _DIGEST,
                    _DIGEST,
                    _NOW,
                    _DIGEST,
                    sqlite3.Binary(b"{}"),
                    _NOW,
                    _NOW,
                ),
            )

        with (
            pytest.raises(sqlite3.IntegrityError, match="CHECK constraint"),
            store.transaction() as connection,
        ):
            connection.execute(
                """INSERT INTO evidence_manifests(
                           evidence_id, event_id, artifact_version, artifact_kind,
                           mime_type, byte_size, sha256_digest, local_relative_path,
                           capture_status, created_at, schema_version
                       ) VALUES (?, ?, 1, 'clip', 'video/mp4', 1, ?, '../escape.mp4',
                                 'COMPLETE', ?, 1)""",
                (
                    "evd_" + "c" * 32,
                    "evt_" + "9" * 32,
                    _DIGEST,
                    _NOW,
                ),
            )


def test_schema_contains_metadata_only_for_credentials(tmp_path: Path) -> None:
    with EdgeOperationalStore(tmp_path / "edge.db") as store:
        columns = {
            str(row[1])
            for row in store.fetch_all("SELECT * FROM pragma_table_info('credential_metadata')")
        }
        assert "credential_id" in columns
        assert not columns & {"password", "secret", "secret_value", "rtsp_url"}


def test_phase0_database_requires_explicit_read_only_import_boundary(
    tmp_path: Path,
) -> None:
    database = tmp_path / "phase0-review.db"
    connection = sqlite3.connect(database)
    connection.executescript(
        """
        CREATE TABLE events(event_id TEXT PRIMARY KEY, record_json TEXT);
        CREATE TABLE review_labels(
            label_id INTEGER PRIMARY KEY, event_id TEXT, primary_label TEXT
        );
        INSERT INTO events VALUES ('legacy-event', '{"schema_version":5}');
        PRAGMA user_version = 5;
        """
    )
    connection.commit()
    connection.close()
    before = hashlib.sha256(database.read_bytes()).digest()

    with pytest.raises(Phase0ImportRequiredError, match="explicit versioned importer"):
        EdgeOperationalStore(database)

    with Phase0ReviewStoreSource(database) as source:
        assert source.schema_version == 5
        with source.snapshot() as snapshot:
            assert snapshot.schema_version == 5
            assert snapshot.read_rows("events") == (
                {"event_id": "legacy-event", "record_json": '{"schema_version":5}'},
            )
            with pytest.raises(ValueError, match="not allowlisted"):
                snapshot.read_rows("sqlite_master")

    assert hashlib.sha256(database.read_bytes()).digest() == before


def test_invalid_migration_ledger_is_refused(tmp_path: Path) -> None:
    database = tmp_path / "invalid-ledger.db"
    _create_schema_at_version(database, 1)
    connection = sqlite3.connect(database)
    connection.execute(
        "UPDATE edge_schema_migrations SET name = 'unreviewed_migration' WHERE version = 1"
    )
    connection.commit()
    connection.close()

    with pytest.raises(InvalidEdgeSchemaError, match="ledger does not match"):
        EdgeOperationalStore(database)


def test_read_helpers_reject_write_statements(tmp_path: Path) -> None:
    with (
        EdgeOperationalStore(tmp_path / "edge.db") as store,
        pytest.raises(ValueError, match="SELECT only"),
    ):
        store.fetch_one("DELETE FROM agent_installations")


def test_encoded_sqlite_uris_support_question_and_hash_filenames(tmp_path: Path) -> None:
    edge_database = tmp_path / "edge?warehouse#one.db"
    _create_schema_at_version(edge_database, 2)
    with EdgeOperationalStore(edge_database) as store:
        assert store.schema_version == CURRENT_SCHEMA_VERSION

    phase0_database = tmp_path / "review?warehouse#one.db"
    connection = sqlite3.connect(phase0_database)
    connection.executescript(
        """
        CREATE TABLE events(event_id TEXT PRIMARY KEY);
        CREATE TABLE review_labels(label_id INTEGER PRIMARY KEY);
        INSERT INTO events VALUES ('legacy-event');
        """
    )
    connection.commit()
    connection.close()
    with Phase0ReviewStoreSource(phase0_database) as source, source.snapshot() as snapshot:
        assert snapshot.read_rows("events") == ({"event_id": "legacy-event"},)


def test_backup_is_bound_to_source_database_identity(tmp_path: Path) -> None:
    first = tmp_path / "first.db"
    second = tmp_path / "second.db"
    _create_schema_at_version(first, 2)
    _create_schema_at_version(second, 2)
    complex_migration = MIGRATIONS[2]

    def fail(connection: MigrationSession) -> None:
        connection.execute("CREATE TABLE rolled_back(value TEXT)")
        raise RuntimeError("retain backup")

    with pytest.raises(RuntimeError, match="retain backup"):
        EdgeOperationalStore._open_for_migration_test(
            first,
            migration_from_version=2,
            fault=fail,
        )

    first_backup = migration_backup_path(first, complex_migration)
    second_backup = migration_backup_path(second, complex_migration)
    shutil.copyfile(first_backup, second_backup)
    shutil.copyfile(
        migration_backup_metadata_path(first_backup),
        migration_backup_metadata_path(second_backup),
    )
    with pytest.raises(
        InvalidEdgeSchemaError,
        match="source_database_identity",
    ):
        EdgeOperationalStore(second)

    connection = sqlite3.connect(second)
    try:
        assert connection.execute("PRAGMA user_version").fetchone() == (2,)
    finally:
        connection.close()

    with first_backup.open("ab") as handle:
        handle.write(b"tamper")
    with pytest.raises(InvalidEdgeSchemaError, match="digest does not match"):
        EdgeOperationalStore(first)


def test_failed_migration_does_not_overwrite_concurrent_writer(
    tmp_path: Path,
) -> None:
    database = tmp_path / "concurrent.db"
    _create_schema_at_version(database, 2)
    writer_started = threading.Event()
    writer_errors: list[sqlite3.Error] = []
    lock_was_held: list[bool] = []
    writer: threading.Thread | None = None

    def write_after_snapshot() -> None:
        try:
            connection = sqlite3.connect(database, timeout=5)
            writer_started.set()
            connection.execute(
                """INSERT INTO agent_installations(
                       agent_installation_id, pairing_state, schema_version,
                       created_at, updated_at
                   ) VALUES (?, 'UNPAIRED', 1, ?, ?)""",
                ("inst_" + "f" * 32, _NOW, _NOW),
            )
            connection.commit()
            connection.close()
        except sqlite3.Error as exc:  # pragma: no cover - asserted below
            writer_errors.append(exc)

    def fail_while_writer_waits(connection: MigrationSession) -> None:
        nonlocal writer
        probe = sqlite3.connect(database, timeout=0.01, isolation_level=None)
        try:
            with pytest.raises(sqlite3.OperationalError, match="locked"):
                probe.execute("BEGIN IMMEDIATE")
            lock_was_held.append(True)
        finally:
            probe.close()
        writer = threading.Thread(target=write_after_snapshot)
        writer.start()
        assert writer_started.wait(timeout=2)
        connection.execute("CREATE TABLE rolled_back(value TEXT)")
        raise RuntimeError("migration failed under contention")

    with pytest.raises(RuntimeError, match="under contention"):
        EdgeOperationalStore._open_for_migration_test(
            database,
            migration_from_version=2,
            fault=fail_while_writer_waits,
        )
    assert writer is not None
    writer.join(timeout=5)
    assert not writer.is_alive()
    assert writer_errors == []
    assert lock_was_held == [True]

    connection = sqlite3.connect(database)
    try:
        assert connection.execute("PRAGMA user_version").fetchone() == (2,)
        assert connection.execute(
            "SELECT pairing_state FROM agent_installations WHERE agent_installation_id = ?",
            ("inst_" + "f" * 32,),
        ).fetchone() == ("UNPAIRED",)
        assert (
            connection.execute(
                "SELECT name FROM sqlite_master WHERE name = 'rolled_back'"
            ).fetchone()
            is None
        )
    finally:
        connection.close()


@pytest.mark.parametrize(
    "tamper_sql",
    [
        "DROP TABLE cameras",
        "DROP INDEX idx_outbox_due",
        "DROP TRIGGER immutable_processing_run_coordinates",
        "ALTER TABLE health_buffer ADD COLUMN unreviewed_value TEXT",
    ],
)
def test_exact_schema_fingerprint_rejects_tampered_objects(
    tmp_path: Path,
    tamper_sql: str,
) -> None:
    database = tmp_path / "tampered.db"
    with EdgeOperationalStore(database):
        pass
    connection = sqlite3.connect(database)
    connection.execute("PRAGMA foreign_keys = OFF")
    connection.execute(tamper_sql)
    connection.commit()
    connection.close()

    with pytest.raises(InvalidEdgeSchemaError, match="schema objects do not match"):
        EdgeOperationalStore(database)


def test_transaction_session_blocks_lifecycle_and_connection_escape(
    tmp_path: Path,
) -> None:
    with EdgeOperationalStore(tmp_path / "restricted.db") as store:
        with (
            pytest.raises(RuntimeError, match="abort"),
            store.transaction() as transaction,
        ):
            assert not hasattr(transaction, "commit")
            assert not hasattr(transaction, "rollback")
            assert not hasattr(transaction, "close")
            result = transaction.execute("SELECT 1")
            assert result.fetchone() == (1,)
            assert not hasattr(result, "connection")
            with pytest.raises(ValueError, match="SELECT, INSERT"):
                transaction.execute("COMMIT")
            with pytest.raises(ValueError, match="SELECT, INSERT"):
                transaction.execute("PRAGMA user_version")
            with pytest.raises(RuntimeError, match="active transaction"):
                store.close()
            _insert_installation(transaction)
            raise RuntimeError("abort")
        assert store.fetch_one("SELECT COUNT(*) FROM agent_installations") == (0,)


def test_replace_delete_and_upsert_cannot_change_identity_or_camera_scope(
    tmp_path: Path,
) -> None:
    with EdgeOperationalStore(tmp_path / "replacement.db") as store:
        identity = store.fetch_one("SELECT database_identity, created_at FROM edge_store_metadata")
        assert identity is not None

        with (
            pytest.raises(ValueError, match="replacement and upsert"),
            store.transaction() as transaction,
        ):
            transaction.execute(
                """INSERT OR REPLACE INTO edge_store_metadata(
                       singleton, database_identity, created_at
                   ) VALUES (1, ?, ?)""",
                ("f" * 64, _NOW),
            )
        assert (
            store.fetch_one("SELECT database_identity, created_at FROM edge_store_metadata")
            == identity
        )

        with store.transaction() as transaction:
            _insert_installation(transaction)
            transaction.execute(
                """INSERT INTO agent_installations(
                       agent_installation_id, organization_id, facility_id,
                       site_agent_id, pairing_state, schema_version,
                       created_at, updated_at
                   ) VALUES (?, ?, ?, ?, 'PAIRED', 1, ?, ?)""",
                (
                    "inst_" + "a" * 32,
                    "org_" + "b" * 32,
                    "fac_" + "c" * 32,
                    "agent_" + "d" * 32,
                    _NOW,
                    _NOW,
                ),
            )
            transaction.execute(
                """INSERT INTO cameras(
                       camera_id, agent_installation_id, organization_id,
                       facility_id, schema_version, created_at
                   ) VALUES (?, ?, ?, ?, 1, ?)""",
                (
                    "cam_" + "7" * 32,
                    "inst_" + "a" * 32,
                    "org_" + "b" * 32,
                    "fac_" + "c" * 32,
                    _NOW,
                ),
            )
            transaction.execute(
                """INSERT INTO credential_metadata(
                       credential_id, credential_version, agent_installation_id,
                       organization_id, facility_id, camera_id, status,
                       updated_at, schema_version
                   ) VALUES (?, 1, ?, ?, ?, ?, 'AVAILABLE', ?, 1)""",
                (
                    "cred_" + "e" * 32,
                    "inst_" + "1" * 32,
                    "org_" + "2" * 32,
                    "fac_" + "3" * 32,
                    "cam_" + "6" * 32,
                    _NOW,
                ),
            )

        with (
            pytest.raises(ValueError, match="replacement and upsert"),
            store.transaction() as transaction,
        ):
            transaction.execute(
                """INSERT OR REPLACE INTO cameras(
                       camera_id, agent_installation_id, organization_id,
                       facility_id, schema_version, created_at
                   ) VALUES (?, ?, ?, ?, 1, ?)""",
                (
                    "cam_" + "6" * 32,
                    "inst_" + "a" * 32,
                    "org_" + "b" * 32,
                    "fac_" + "c" * 32,
                    _NOW,
                ),
            )
        assert store.fetch_one(
            """SELECT agent_installation_id, organization_id, facility_id
               FROM cameras WHERE camera_id = ?""",
            ("cam_" + "6" * 32,),
        ) == (
            "inst_" + "1" * 32,
            "org_" + "2" * 32,
            "fac_" + "3" * 32,
        )

        with (
            pytest.raises(ValueError, match="replacement and upsert"),
            store.transaction() as transaction,
        ):
            transaction.execute(
                """INSERT OR REPLACE INTO credential_metadata(
                       credential_id, credential_version, agent_installation_id,
                       organization_id, facility_id, camera_id, status,
                       updated_at, schema_version
                   ) VALUES (?, 1, ?, ?, ?, ?, 'AVAILABLE', ?, 1)""",
                (
                    "cred_" + "e" * 32,
                    "inst_" + "a" * 32,
                    "org_" + "b" * 32,
                    "fac_" + "c" * 32,
                    "cam_" + "7" * 32,
                    _NOW,
                ),
            )
        assert store.fetch_one(
            """SELECT agent_installation_id, organization_id, facility_id, camera_id
               FROM credential_metadata
               WHERE credential_id = ? AND credential_version = 1""",
            ("cred_" + "e" * 32,),
        ) == (
            "inst_" + "1" * 32,
            "org_" + "2" * 32,
            "fac_" + "3" * 32,
            "cam_" + "6" * 32,
        )

        with (
            pytest.raises(ValueError, match="replacement and upsert"),
            store.transaction() as transaction,
        ):
            transaction.execute(
                """INSERT INTO cameras(
                       camera_id, agent_installation_id, organization_id,
                       facility_id, schema_version, created_at
                   ) VALUES (?, ?, ?, ?, 1, ?)
                   ON CONFLICT(camera_id) DO UPDATE
                   SET facility_id = excluded.facility_id""",
                (
                    "cam_" + "6" * 32,
                    "inst_" + "a" * 32,
                    "org_" + "b" * 32,
                    "fac_" + "c" * 32,
                    _NOW,
                ),
            )

        with store.transaction() as transaction:
            with pytest.raises(ValueError, match="SELECT, INSERT"):
                transaction.execute("REPLACE INTO cameras(camera_id) VALUES ('invalid')")
            with pytest.raises(ValueError, match="SELECT, INSERT"):
                transaction.execute("DELETE FROM cameras")


def test_sqlite_authorizer_denies_delete_below_the_public_sql_filter(
    tmp_path: Path,
) -> None:
    with EdgeOperationalStore(tmp_path / "authorized.db") as store:
        with store.transaction() as transaction:
            _insert_installation(transaction)

        with (
            pytest.raises(sqlite3.DatabaseError, match="not authorized"),
            store.transaction() as transaction,
        ):
            raw_connection: sqlite3.Connection = object.__getattribute__(
                transaction, "_EdgeTransaction__connection"
            )
            raw_connection.execute("DELETE FROM cameras")

        assert store.fetch_one("SELECT COUNT(*) FROM cameras") == (1,)


def test_opaque_identity_scope_and_immutable_coordinates_are_enforced(
    tmp_path: Path,
) -> None:
    with EdgeOperationalStore(tmp_path / "identity.db") as store:
        with (
            pytest.raises(sqlite3.IntegrityError, match="CHECK constraint"),
            store.transaction() as transaction,
        ):
            transaction.execute(
                """INSERT INTO agent_installations(
                       agent_installation_id, pairing_state, schema_version,
                       created_at, updated_at
                   ) VALUES ('customer-name', 'UNPAIRED', 1, ?, ?)""",
                (_NOW, _NOW),
            )

        with store.transaction() as transaction:
            _insert_installation(transaction)
            transaction.execute(
                """INSERT INTO configuration_bundles(
                       configuration_bundle_id, agent_installation_id,
                       organization_id, facility_id, configuration_version,
                       schema_version, payload_digest, canonical_payload, received_at
                   ) VALUES (?, ?, ?, ?, 1, 1, ?, ?, ?)""",
                (
                    "cfg_" + "a" * 32,
                    "inst_" + "1" * 32,
                    "org_" + "2" * 32,
                    "fac_" + "3" * 32,
                    _DIGEST,
                    sqlite3.Binary(b"{}"),
                    _NOW,
                ),
            )

        with (
            pytest.raises(sqlite3.IntegrityError, match="store identity is immutable"),
            store.transaction() as transaction,
        ):
            transaction.execute(
                "UPDATE edge_store_metadata SET database_identity = ? WHERE singleton = 1",
                ("f" * 64,),
            )

        with store.transaction() as transaction:
            transaction.execute(
                """INSERT INTO agent_installations(
                       agent_installation_id, organization_id, facility_id,
                       site_agent_id, pairing_state, schema_version,
                       created_at, updated_at
                   ) VALUES (?, ?, ?, ?, 'PAIRED', 1, ?, ?)""",
                (
                    "inst_" + "a" * 32,
                    "org_" + "b" * 32,
                    "fac_" + "c" * 32,
                    "agent_" + "d" * 32,
                    _NOW,
                    _NOW,
                ),
            )
            # P1-014 owns pairing-state transitions; this schema constrains
            # complete scope without guessing which lifecycle state assigns it.
            transaction.execute(
                """INSERT INTO agent_installations(
                       agent_installation_id, organization_id, facility_id,
                       site_agent_id, pairing_state, schema_version,
                       created_at, updated_at
                   ) VALUES (?, ?, ?, ?, 'UNPAIRED', 1, ?, ?)""",
                (
                    "inst_" + "0" * 32,
                    "org_" + "7" * 32,
                    "fac_" + "8" * 32,
                    "agent_" + "9" * 32,
                    _NOW,
                    _NOW,
                ),
            )

        with (
            pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY constraint"),
            store.transaction() as transaction,
        ):
            transaction.execute(
                """INSERT INTO processing_runs(
                       processing_run_id, agent_installation_id, organization_id,
                       facility_id, camera_id, source_kind, source_asset_id,
                       status, software_version, model_version, pipeline_version,
                       started_at, schema_version
                   ) VALUES (?, ?, ?, ?, ?, 'UPLOAD', ?, 'STARTED',
                             '1', '1', '1', ?, 1)""",
                (
                    "run_" + "e" * 32,
                    "inst_" + "a" * 32,
                    "org_" + "b" * 32,
                    "fac_" + "c" * 32,
                    "cam_" + "6" * 32,
                    "asset_" + "f" * 64,
                    _NOW,
                ),
            )

        with (
            pytest.raises(sqlite3.IntegrityError, match="camera is immutable"),
            store.transaction() as transaction,
        ):
            transaction.execute(
                "UPDATE cameras SET facility_id = ? WHERE camera_id = ?",
                ("fac_" + "c" * 32, "cam_" + "6" * 32),
            )

        with (
            pytest.raises(sqlite3.IntegrityError, match="CHECK constraint"),
            store.transaction() as transaction,
        ):
            transaction.execute(
                """INSERT INTO bundle_pointers(
                       agent_installation_id, active_bundle_id,
                       previous_bundle_id, updated_at, schema_version
                   ) VALUES (?, NULL, ?, ?, 1)""",
                ("inst_" + "1" * 32, "cfg_" + "a" * 32, _NOW),
            )


def test_phase0_snapshot_cannot_mix_concurrent_generations(tmp_path: Path) -> None:
    database = tmp_path / "phase0-wal.db"
    connection = sqlite3.connect(database)
    connection.execute("PRAGMA journal_mode = WAL")
    connection.executescript(
        """
        CREATE TABLE events(event_id TEXT PRIMARY KEY, generation TEXT);
        CREATE TABLE review_labels(label_id INTEGER PRIMARY KEY, generation TEXT);
        INSERT INTO events VALUES ('event', 'old');
        INSERT INTO review_labels VALUES (1, 'old');
        """
    )
    connection.commit()
    connection.close()

    with Phase0ReviewStoreSource(database) as source:
        with source.snapshot() as snapshot:
            assert snapshot.read_rows("events")[0]["generation"] == "old"
            writer = sqlite3.connect(database)
            writer.execute("UPDATE events SET generation = 'new'")
            writer.execute("UPDATE review_labels SET generation = 'new'")
            writer.commit()
            writer.close()
            assert snapshot.read_rows("review_labels")[0]["generation"] == "old"
        with pytest.raises(RuntimeError, match="no longer active"):
            snapshot.read_rows("events")
        with source.snapshot() as next_snapshot:
            assert next_snapshot.read_rows("events")[0]["generation"] == "new"
            assert next_snapshot.read_rows("review_labels")[0]["generation"] == "new"


def test_phase0_source_cannot_close_during_snapshot(tmp_path: Path) -> None:
    database = tmp_path / "phase0-lifecycle.db"
    connection = sqlite3.connect(database)
    connection.executescript(
        """
        CREATE TABLE events(event_id TEXT PRIMARY KEY);
        CREATE TABLE review_labels(label_id INTEGER PRIMARY KEY);
        """
    )
    connection.commit()
    connection.close()

    with (
        Phase0ReviewStoreSource(database) as source,
        source.snapshot(),
        pytest.raises(RuntimeError, match="active snapshot"),
    ):
        source.close()
