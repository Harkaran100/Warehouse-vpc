"""Versioned SQLite operational-store boundary for the Phase 1 site agent."""

from __future__ import annotations

import re
import sqlite3
import threading
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType
from typing import Any, Self

from warehouse_vpc.edge.migrations import (
    CURRENT_SCHEMA_VERSION,
    EdgeMigrationError,
    InvalidEdgeSchemaError,
    Migration,
    MigrationSession,
    NewerEdgeSchemaError,
    Phase0ImportRequiredError,
    create_recovery_backup,
    database_identity,
    expected_schema_fingerprint,
    recover_prior_schema,
    remove_recovery_backup,
    schema_fingerprint,
    sqlite_read_only_uri,
    utc_now_text,
    validate_migration_registry,
)
from warehouse_vpc.edge.migrations import MIGRATIONS as _CANONICAL_MIGRATIONS

DEFAULT_BUSY_TIMEOUT_MS = 5_000
_PHASE0_TABLES = frozenset(
    {"events", "event_transitions", "review_labels", "procedures", "location_profiles"}
)

_PUBLIC_TRANSACTION_DENIED_ACTIONS = frozenset(
    {
        sqlite3.SQLITE_ALTER_TABLE,
        sqlite3.SQLITE_ANALYZE,
        sqlite3.SQLITE_ATTACH,
        sqlite3.SQLITE_CREATE_INDEX,
        sqlite3.SQLITE_CREATE_TABLE,
        sqlite3.SQLITE_CREATE_TEMP_INDEX,
        sqlite3.SQLITE_CREATE_TEMP_TABLE,
        sqlite3.SQLITE_CREATE_TEMP_TRIGGER,
        sqlite3.SQLITE_CREATE_TEMP_VIEW,
        sqlite3.SQLITE_CREATE_TRIGGER,
        sqlite3.SQLITE_CREATE_VIEW,
        sqlite3.SQLITE_DELETE,
        sqlite3.SQLITE_DETACH,
        sqlite3.SQLITE_DROP_INDEX,
        sqlite3.SQLITE_DROP_TABLE,
        sqlite3.SQLITE_DROP_TEMP_INDEX,
        sqlite3.SQLITE_DROP_TEMP_TABLE,
        sqlite3.SQLITE_DROP_TEMP_TRIGGER,
        sqlite3.SQLITE_DROP_TEMP_VIEW,
        sqlite3.SQLITE_DROP_TRIGGER,
        sqlite3.SQLITE_DROP_VIEW,
        sqlite3.SQLITE_PRAGMA,
        sqlite3.SQLITE_REINDEX,
        sqlite3.SQLITE_SAVEPOINT,
        sqlite3.SQLITE_TRANSACTION,
    }
)
_PLAIN_SELECT = re.compile(r"^SELECT(?:\s|$)", re.IGNORECASE)
_PLAIN_INSERT = re.compile(r"^INSERT\s+INTO(?:\s|$)", re.IGNORECASE)
_PLAIN_UPDATE = re.compile(r"^UPDATE\s+(?!OR(?:\s|$))", re.IGNORECASE)
_UPSERT_CLAUSE = re.compile(r"\bON\s+CONFLICT\b", re.IGNORECASE)


def _authorize_public_transaction(
    action: int,
    _argument_one: str | None,
    _argument_two: str | None,
    _database_name: str | None,
    _trigger_name: str | None,
) -> int:
    if action in _PUBLIC_TRANSACTION_DENIED_ACTIONS:
        return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK


def _validate_public_statement(sql: str, *, batch: bool) -> None:
    """Allow only plain DML forms whose conflict policy cannot replace rows."""

    statement = sql.lstrip()
    if not statement or "\x00" in statement:
        raise ValueError("Edge transaction SQL is empty or invalid")
    if not batch and _PLAIN_SELECT.match(statement):
        return
    if _PLAIN_INSERT.match(statement) and _UPSERT_CLAUSE.search(statement) is None:
        return
    if _PLAIN_UPDATE.match(statement):
        return
    allowed = "INSERT INTO and UPDATE" if batch else "SELECT, INSERT INTO, and UPDATE"
    raise ValueError(
        f"Edge transactions accept plain {allowed} only; replacement and upsert forms are forbidden"
    )


@dataclass(frozen=True)
class _MigrationFault:
    """Private fail-only seam for exercising migration rollback."""

    from_version: int
    action: Callable[[MigrationSession], None]


@dataclass(frozen=True)
class EdgeQueryResult:
    """Materialized SQL result that cannot expose the underlying connection."""

    rows: tuple[tuple[Any, ...], ...]
    rowcount: int
    lastrowid: int | None

    def fetchone(self) -> tuple[Any, ...] | None:
        return self.rows[0] if self.rows else None

    def fetchall(self) -> tuple[tuple[Any, ...], ...]:
        return self.rows


class EdgeTransaction:
    """Restricted transaction session with no lifecycle or connection escape."""

    __slots__ = ("__connection",)

    def __init__(self, connection: sqlite3.Connection) -> None:
        self.__connection = connection

    def execute(
        self,
        sql: str,
        parameters: Sequence[Any] = (),
    ) -> EdgeQueryResult:
        _validate_public_statement(sql, batch=False)
        cursor = self.__connection.execute(sql, parameters)
        rows = tuple(tuple(row) for row in cursor.fetchall()) if cursor.description else ()
        return EdgeQueryResult(rows, cursor.rowcount, cursor.lastrowid)

    def executemany(
        self,
        sql: str,
        parameters: Sequence[Sequence[Any]],
    ) -> EdgeQueryResult:
        _validate_public_statement(sql, batch=True)
        cursor = self.__connection.executemany(sql, parameters)
        return EdgeQueryResult((), cursor.rowcount, cursor.lastrowid)

    def prune_delivered_health_observations(self) -> int:
        """Remove only health observations already durably marked delivered.

        This deliberately exposes no general ``DELETE`` capability.  Event,
        evidence, retry, and undelivered health rows remain outside this narrow
        bounded-buffer housekeeping operation.
        """

        # The public transaction authorizer intentionally denies DELETE. This
        # method is the sole audited exception, and restores that guard before
        # returning to arbitrary caller-controlled transaction statements.
        self.__connection.set_authorizer(None)
        try:
            self.__connection.execute(
                "DELETE FROM heartbeat_delivery_operations "
                "WHERE sequence IN (SELECT sequence FROM health_buffer WHERE delivered_at IS NOT NULL)"
            )
            cursor = self.__connection.execute(
                "DELETE FROM health_buffer WHERE delivered_at IS NOT NULL"
            )
        finally:
            self.__connection.set_authorizer(_authorize_public_transaction)
        return cursor.rowcount

    def prune_delivered_live_status_reports(self) -> int:
        """Remove only acknowledged bounded P2 camera-status delivery bytes."""

        self.__connection.set_authorizer(None)
        try:
            cursor = self.__connection.execute(
                "DELETE FROM live_status_delivery_reports WHERE delivered_at IS NOT NULL"
            )
        finally:
            self.__connection.set_authorizer(_authorize_public_transaction)
        return cursor.rowcount

    def delete_live_setup_snapshot_progress(self, operation_id: str) -> int:
        """Remove only the bounded JPEG for one terminal setup operation."""

        self.__connection.set_authorizer(None)
        try:
            cursor = self.__connection.execute(
                "DELETE FROM live_setup_snapshot_progress WHERE operation_id = ?",
                (operation_id,),
            )
        finally:
            self.__connection.set_authorizer(_authorize_public_transaction)
        return cursor.rowcount

    def prune_expired_live_setup_snapshot_progress(self, expires_at: str) -> int:
        """Remove only bounded JPEGs whose setup receipt is already expired."""

        self.__connection.set_authorizer(None)
        try:
            cursor = self.__connection.execute(
                """DELETE FROM live_setup_snapshot_progress
                   WHERE operation_id IN (
                       SELECT operation_id FROM live_setup_operation_receipts
                       WHERE state IN ('PENDING', 'INTERRUPTED') AND expires_at <= ?
                   )""",
                (expires_at,),
            )
        finally:
            self.__connection.set_authorizer(_authorize_public_transaction)
        return cursor.rowcount


class EdgeOperationalStore:
    """Own one controlled SQLite writer with bounded busy handling.

    Transactions use ``BEGIN IMMEDIATE`` so a writer either acquires the lock
    within the configured busy timeout or fails before partially applying work.
    WAL is intentionally not enabled without the later workload evidence
    required by TD-008.
    """

    def __init__(
        self,
        database_path: str | Path,
        *,
        busy_timeout_ms: int = DEFAULT_BUSY_TIMEOUT_MS,
    ) -> None:
        self._initialize(database_path, busy_timeout_ms, migration_fault=None)

    @classmethod
    def _open_for_migration_test(
        cls,
        database_path: str | Path,
        *,
        migration_from_version: int,
        fault: Callable[[MigrationSession], None],
        busy_timeout_ms: int = DEFAULT_BUSY_TIMEOUT_MS,
    ) -> Self:
        """Open with a fail-only migration callback for rollback tests."""
        store = cls.__new__(cls)
        store._initialize(
            database_path,
            busy_timeout_ms,
            migration_fault=_MigrationFault(migration_from_version, fault),
        )
        return store

    def _initialize(
        self,
        database_path: str | Path,
        busy_timeout_ms: int,
        *,
        migration_fault: _MigrationFault | None,
    ) -> None:
        if isinstance(busy_timeout_ms, bool) or not 1 <= busy_timeout_ms <= 60_000:
            raise ValueError("busy_timeout_ms must be an integer from 1 to 60000")
        self._path = Path(database_path).expanduser().resolve()
        self._path.parent.mkdir(parents=True, exist_ok=True)
        if self._path.exists() and not self._path.is_file():
            raise ValueError(f"Edge database path is not a file: '{self._path}'")

        validate_migration_registry(_CANONICAL_MIGRATIONS)
        self._lock = threading.RLock()
        self._connection = sqlite3.connect(
            self._path,
            timeout=busy_timeout_ms / 1_000,
            isolation_level=None,
            # EdgeSupervisor invokes the one owned execution adapter in its
            # worker thread. The store remains a single controlled writer;
            # this permits that owner to use the connection after setup on the
            # main thread without silently creating a second writer.
            check_same_thread=False,
        )
        self._closed = False
        try:
            self._connection.execute(f"PRAGMA busy_timeout = {busy_timeout_ms}")
            self._connection.execute("PRAGMA foreign_keys = ON")
            self._connection.execute("PRAGMA recursive_triggers = ON")
            self._connection.execute("PRAGMA synchronous = FULL")
            # Setup snapshots are the only bounded raw-media bytes admitted to
            # this database.  SQLite's default logical DELETE may leave their
            # content in reusable pages, so require deletion-time scrubbing for
            # every operational-store connection before any migration or write.
            self._connection.execute("PRAGMA secure_delete = ON")
            self._validate_database_before_migration()
            self._migrate(migration_fault)
            self._validate_complete_schema()
        except BaseException:
            self._connection.close()
            self._closed = True
            raise

    @property
    def path(self) -> Path:
        return self._path

    @property
    def schema_version(self) -> int:
        with self._lock:
            self._require_open()
            return int(self._connection.execute("PRAGMA user_version").fetchone()[0])

    @contextmanager
    def transaction(self) -> Iterator[EdgeTransaction]:
        """Yield the controlled writer inside one bounded immediate transaction."""
        with self._lock:
            self._require_open()
            if self._connection.in_transaction:
                raise RuntimeError("Nested edge operational-store transactions are forbidden")
            try:
                self._connection.execute("BEGIN IMMEDIATE")
                self._connection.set_authorizer(_authorize_public_transaction)
                try:
                    yield EdgeTransaction(self._connection)
                finally:
                    self._connection.set_authorizer(None)
                violations = self._connection.execute("PRAGMA foreign_key_check").fetchall()
                if violations:
                    raise sqlite3.IntegrityError(
                        f"Foreign-key check failed before commit: {violations[:5]}"
                    )
                self._connection.commit()
            except BaseException:
                self._connection.set_authorizer(None)
                self._connection.rollback()
                raise

    def fetch_one(
        self,
        sql: str,
        parameters: Sequence[Any] = (),
    ) -> tuple[Any, ...] | None:
        """Run a read query without exposing an uncontrolled write helper."""
        with self._lock:
            self._require_open()
            self._require_select(sql)
            row = self._connection.execute(sql, parameters).fetchone()
            return tuple(row) if row is not None else None

    def fetch_all(
        self,
        sql: str,
        parameters: Sequence[Any] = (),
    ) -> tuple[tuple[Any, ...], ...]:
        """Run a read query and materialize its result."""
        with self._lock:
            self._require_open()
            self._require_select(sql)
            return tuple(tuple(row) for row in self._connection.execute(sql, parameters))

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            if self._connection.in_transaction:
                raise RuntimeError("Cannot close edge store during an active transaction")
            self._connection.close()
            self._closed = True

    def __enter__(self) -> Self:
        self._require_open()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()

    def _validate_database_before_migration(self) -> None:
        try:
            integrity = self._connection.execute("PRAGMA integrity_check").fetchone()[0]
            version = self.schema_version
            tables = {
                str(row[0])
                for row in self._connection.execute(
                    """SELECT name FROM sqlite_master
                       WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"""
                )
            }
        except sqlite3.DatabaseError as exc:
            raise InvalidEdgeSchemaError("Edge database integrity check could not run") from exc
        if integrity != "ok":
            raise InvalidEdgeSchemaError(f"Edge database failed integrity_check: {integrity}")
        if tables & _PHASE0_TABLES and "edge_schema_migrations" not in tables:
            raise Phase0ImportRequiredError(
                "Phase 0 review SQLite cannot be opened as the Phase 1 operational "
                "store; use Phase0ReviewStoreSource and an explicit versioned importer"
            )
        if version > CURRENT_SCHEMA_VERSION:
            raise NewerEdgeSchemaError(
                f"Edge schema version {version} is newer than supported version "
                f"{CURRENT_SCHEMA_VERSION}; refusing to modify it"
            )
        if version == 0 and tables:
            raise InvalidEdgeSchemaError(
                "Unversioned non-empty SQLite database is not an edge operational store"
            )
        if version > 0 and "edge_schema_migrations" not in tables:
            raise InvalidEdgeSchemaError("Versioned edge database is missing its migration ledger")
        if version > 0:
            database_identity(self._connection)

    def _migrate(self, migration_fault: _MigrationFault | None) -> None:
        registry = _CANONICAL_MIGRATIONS
        starting_version = self.schema_version
        if migration_fault is not None and (
            migration_fault.from_version != starting_version
            or starting_version >= CURRENT_SCHEMA_VERSION
        ):
            raise ValueError("Migration fault hook must target the next pending migration")
        self._validate_ledger_prefix(registry, starting_version)
        self._validate_schema_fingerprint(starting_version)
        for migration in registry[starting_version:]:
            if self.schema_version != migration.from_version:
                raise InvalidEdgeSchemaError(
                    f"Expected edge schema version {migration.from_version} before "
                    f"migration '{migration.name}'"
                )
            backup_path: Path | None = None
            try:
                self._connection.execute("BEGIN IMMEDIATE")
                if migration.requires_recovery_backup:
                    backup_path = create_recovery_backup(self._connection, self._path, migration)
                migration_session = MigrationSession(self._connection.execute)
                if (
                    migration_fault is not None
                    and migration_fault.from_version == migration.from_version
                ):
                    migration_fault.action(migration_session)
                    raise RuntimeError("Migration fault hook must raise an exception")
                migration.apply(migration_session)
                self._connection.execute(
                    """INSERT INTO edge_schema_migrations(version, name, applied_at)
                       VALUES (?, ?, ?)""",
                    (migration.to_version, migration.name, utc_now_text()),
                )
                self._connection.execute(f"PRAGMA user_version = {migration.to_version}")
                violations = self._connection.execute("PRAGMA foreign_key_check").fetchall()
                if violations:
                    raise InvalidEdgeSchemaError(
                        f"Migration '{migration.name}' introduced foreign-key violations: "
                        f"{violations[:5]}"
                    )
                integrity = self._connection.execute("PRAGMA integrity_check").fetchone()[0]
                if integrity != "ok":
                    raise InvalidEdgeSchemaError(
                        f"Migration '{migration.name}' failed integrity_check: {integrity}"
                    )
                self._validate_schema_fingerprint(migration.to_version)
                self._connection.commit()
            except BaseException:
                self._connection.rollback()
                if backup_path is not None:
                    try:
                        recover_prior_schema(
                            self._connection,
                            migration,
                            backup_path,
                        )
                    except BaseException as recovery_error:
                        raise EdgeMigrationError(
                            f"Migration '{migration.name}' failed and its prior "
                            "schema could not be recovered"
                        ) from recovery_error
                raise
            else:
                if backup_path is not None:
                    remove_recovery_backup(backup_path)

    def _validate_ledger_prefix(
        self,
        registry: Sequence[Migration],
        version: int,
    ) -> None:
        if version == 0:
            return
        rows = self._connection.execute(
            "SELECT version, name FROM edge_schema_migrations ORDER BY version"
        ).fetchall()
        expected = [(migration.to_version, migration.name) for migration in registry[:version]]
        actual = [(int(row[0]), str(row[1])) for row in rows]
        if actual != expected:
            raise InvalidEdgeSchemaError(
                f"Edge migration ledger does not match schema version {version}"
            )

    def _validate_complete_schema(self) -> None:
        if self.schema_version != CURRENT_SCHEMA_VERSION:
            raise InvalidEdgeSchemaError(f"Edge schema stopped at version {self.schema_version}")
        self._validate_ledger_prefix(_CANONICAL_MIGRATIONS, CURRENT_SCHEMA_VERSION)
        self._validate_schema_fingerprint(CURRENT_SCHEMA_VERSION)
        violations = self._connection.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            raise InvalidEdgeSchemaError(
                f"Edge database has foreign-key violations: {violations[:5]}"
            )
        integrity = self._connection.execute("PRAGMA integrity_check").fetchone()[0]
        if integrity != "ok":
            raise InvalidEdgeSchemaError(f"Edge database failed integrity_check: {integrity}")
        if self._connection.execute("PRAGMA foreign_keys").fetchone()[0] != 1:
            raise InvalidEdgeSchemaError("SQLite foreign-key enforcement is disabled")
        if self._connection.execute("PRAGMA recursive_triggers").fetchone()[0] != 1:
            raise InvalidEdgeSchemaError("SQLite recursive-trigger enforcement is disabled")
        if self._connection.execute("PRAGMA secure_delete").fetchone()[0] != 1:
            raise InvalidEdgeSchemaError("SQLite secure deletion is disabled")

    def _validate_schema_fingerprint(
        self,
        version: int,
    ) -> None:
        actual = schema_fingerprint(self._connection)
        expected = expected_schema_fingerprint(_CANONICAL_MIGRATIONS, version)
        if actual != expected:
            raise InvalidEdgeSchemaError(
                f"Edge schema objects do not match exact version {version}"
            )

    def _require_open(self) -> None:
        if self._closed:
            raise RuntimeError("Edge operational store is closed")

    @staticmethod
    def _require_select(sql: str) -> None:
        if not sql.lstrip().upper().startswith("SELECT"):
            raise ValueError("Operational-store read helpers accept SELECT only")


class Phase0ReviewStoreSource:
    """Read unchanged Phase 0 rows through an explicit import boundary.

    This class deliberately performs no identity mapping. P1-015 owns the
    versioned transformation and transactional creation of Phase 1 records and
    outbox operations.
    """

    _ALLOWED_TABLES = (
        "location_profiles",
        "procedures",
        "events",
        "event_transitions",
        "review_labels",
    )

    def __init__(self, database_path: str | Path) -> None:
        self._path = Path(database_path).expanduser().resolve()
        if not self._path.is_file():
            raise ValueError(f"Phase 0 review database does not exist: '{self._path}'")
        uri = sqlite_read_only_uri(self._path)
        self._connection = sqlite3.connect(uri, uri=True)
        self._connection.row_factory = sqlite3.Row
        self._closed = False
        try:
            tables = self._table_names()
            if "events" not in tables or "review_labels" not in tables:
                raise ValueError("SQLite file is not a recognized Phase 0 review database")
            if self._connection.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("Phase 0 review database failed integrity_check")
        except BaseException:
            self._connection.close()
            self._closed = True
            raise

    @property
    def schema_version(self) -> int:
        self._require_open()
        return int(self._connection.execute("PRAGMA user_version").fetchone()[0])

    @property
    def table_names(self) -> frozenset[str]:
        self._require_open()
        return self._table_names()

    def _table_names(self) -> frozenset[str]:
        return frozenset(
            str(row[0])
            for row in self._connection.execute(
                """SELECT name FROM sqlite_master
                   WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"""
            )
        )

    @contextmanager
    def snapshot(self) -> Iterator[Phase0ReviewSnapshot]:
        """Yield all selected Phase 0 rows from one coherent read generation."""
        self._require_open()
        if self._connection.in_transaction:
            raise RuntimeError("Nested Phase 0 review snapshots are forbidden")
        try:
            self._connection.execute("BEGIN")
            # Pin the read generation before control reaches importer code.
            self._connection.execute("SELECT name FROM sqlite_master LIMIT 1").fetchone()
            snapshot = Phase0ReviewSnapshot(self._connection, self._ALLOWED_TABLES)
            yield snapshot
        finally:
            if "snapshot" in locals():
                snapshot._invalidate()
            self._connection.rollback()

    def close(self) -> None:
        if not self._closed:
            if self._connection.in_transaction:
                raise RuntimeError("Cannot close Phase 0 source during an active snapshot")
            self._connection.close()
            self._closed = True

    def __enter__(self) -> Self:
        self._require_open()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()

    def _require_open(self) -> None:
        if self._closed:
            raise RuntimeError("Phase 0 review-store source is closed")


class Phase0ReviewSnapshot:
    """One lifecycle-bound, coherent Phase 0 read snapshot."""

    __slots__ = ("__active", "__allowed_tables", "__connection")

    def __init__(
        self,
        connection: sqlite3.Connection,
        allowed_tables: Sequence[str],
    ) -> None:
        self.__connection = connection
        self.__allowed_tables = frozenset(allowed_tables)
        self.__active = True

    @property
    def schema_version(self) -> int:
        self.__require_active()
        return int(self.__connection.execute("PRAGMA user_version").fetchone()[0])

    @property
    def table_names(self) -> frozenset[str]:
        self.__require_active()
        return frozenset(
            str(row[0])
            for row in self.__connection.execute(
                """SELECT name FROM sqlite_master
                   WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"""
            )
        )

    def read_rows(self, table: str) -> tuple[Mapping[str, Any], ...]:
        """Return raw named columns without assigning Phase 1 semantics."""
        self.__require_active()
        if table not in self.__allowed_tables:
            raise ValueError(f"Phase 0 import table is not allowlisted: '{table}'")
        if table not in self.table_names:
            return ()
        # `table` must be one of the schema-introspected names above; callers cannot
        # supply an arbitrary identifier or any SQL fragment.
        rows = self.__connection.execute(
            f'SELECT * FROM "{table}"'  # noqa: S608 - allowlisted internal identifier
        ).fetchall()
        return tuple(dict(row) for row in rows)

    def _invalidate(self) -> None:
        self.__active = False

    def __require_active(self) -> None:
        if not self.__active:
            raise RuntimeError("Phase 0 review snapshot is no longer active")


__all__ = [
    "CURRENT_SCHEMA_VERSION",
    "DEFAULT_BUSY_TIMEOUT_MS",
    "EdgeMigrationError",
    "EdgeOperationalStore",
    "EdgeQueryResult",
    "EdgeTransaction",
    "InvalidEdgeSchemaError",
    "NewerEdgeSchemaError",
    "Phase0ImportRequiredError",
    "Phase0ReviewSnapshot",
    "Phase0ReviewStoreSource",
]
