"""P1-016 fault-focused recovery and resource-diagnostic coverage."""

from __future__ import annotations

import hashlib
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from warehouse_vpc.edge.recovery import (
    BufferedHealthObservation,
    EdgeRecoveryCode,
    EdgeRecoveryState,
    EdgeStoragePolicy,
    HealthBufferCapacityError,
    assess_edge_startup,
    enqueue_health_observation,
)
from warehouse_vpc.edge.store import EdgeOperationalStore
from warehouse_vpc.observability.classification import OutputChannel
from warehouse_vpc.observability.redaction import serialize_fields

_INSTALLATION_ID = "inst_" + "1" * 32
_ORGANIZATION_ID = "org_" + "2" * 32
_FACILITY_ID = "fac_" + "3" * 32
_SITE_AGENT_ID = "agent_" + "4" * 32


def _paired_store(path: Path) -> EdgeOperationalStore:
    store = EdgeOperationalStore(path)
    with store.transaction() as transaction:
        transaction.execute(
            """INSERT INTO agent_installations(
                   agent_installation_id, organization_id, facility_id, site_agent_id,
                   pairing_state, schema_version, created_at, updated_at
               ) VALUES (?, ?, ?, ?, 'PAIRED', 1,
                         '2026-08-16T00:00:00Z', '2026-08-16T00:00:00Z')""",
            (_INSTALLATION_ID, _ORGANIZATION_ID, _FACILITY_ID, _SITE_AGENT_ID),
        )
    return store


def _observation(payload: bytes = b'{"health":"ok"}') -> BufferedHealthObservation:
    return BufferedHealthObservation(
        agent_installation_id=_INSTALLATION_ID,
        organization_id=_ORGANIZATION_ID,
        facility_id=_FACILITY_ID,
        observation_schema_version=1,
        observed_at="2026-08-16T00:00:00Z",
        payload_digest=hashlib.sha256(payload).hexdigest(),
        canonical_payload=payload,
    )


def test_startup_reports_ready_empty_store_and_safe_diagnostic_fields(tmp_path: Path) -> None:
    database = tmp_path / "edge.db"
    with EdgeOperationalStore(database):
        pass

    report = assess_edge_startup(database)

    assert report.state is EdgeRecoveryState.READY
    assert report.codes == ()
    assert report.may_start_execution is True
    assert serialize_fields(OutputChannel.DIAGNOSTIC, report.diagnostic_fields())


def test_startup_reports_recovered_journal_and_retained_outbox_without_discarding_it(
    tmp_path: Path,
) -> None:
    database = tmp_path / "edge.db"
    with _paired_store(database) as store, store.transaction() as transaction:
        transaction.execute(
                """INSERT INTO outbox_operations(
                       outbox_item_id, agent_installation_id, organization_id, facility_id,
                       camera_id, operation_kind, operation_schema_version,
                       referenced_resource_kind, referenced_resource_id, payload_digest,
                       canonical_payload, state, attempt_count, next_attempt_at, created_at,
                       acknowledged_at, schema_version
                   ) VALUES (?, ?, ?, ?, NULL, 'event.lifecycle.v1', 1,
                             'event', ?, ?, ?, 'PENDING', 0, NULL,
                             '2026-08-16T00:00:00Z', NULL, 1)""",
            (
                "outbox_" + "5" * 32,
                _INSTALLATION_ID,
                _ORGANIZATION_ID,
                _FACILITY_ID,
                "evt_" + "6" * 32,
                "a" * 64,
                b"{}",
            ),
        )
    # Leave a real uncommitted SQLite journal behind as a subprocess dies.  A
    # later startup must let SQLite recover it before reporting durable work.
    crash_script = """import os, sqlite3, sys
connection = sqlite3.connect(sys.argv[1])
connection.execute('BEGIN IMMEDIATE')
connection.execute(\"UPDATE agent_installations SET updated_at = 'interrupted'\")
os._exit(0)
"""
    completed = subprocess.run(
        [sys.executable, "-c", crash_script, str(database)],
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0
    assert database.with_name(f"{database.name}-journal").exists()

    report = assess_edge_startup(database)

    assert report.state is EdgeRecoveryState.RECOVERABLE
    assert report.codes == (
        EdgeRecoveryCode.STARTUP_RECOVERED,
        EdgeRecoveryCode.OUTBOX_RETAINED,
    )
    assert report.pending_outbox_count == 1
    with EdgeOperationalStore(database) as store:
        assert store.fetch_one("SELECT state FROM outbox_operations") == ("PENDING",)
        assert store.fetch_one("SELECT updated_at FROM agent_installations") == (
            "2026-08-16T00:00:00Z",
        )


def test_low_disk_blocks_before_opening_or_mutating_the_database(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = tmp_path / "not-created.db"
    actual = shutil.disk_usage(tmp_path)
    monkeypatch.setattr(
        shutil,
        "disk_usage",
        lambda _path: shutil._ntuple_diskusage(actual.total, actual.total, 1),
    )

    report = assess_edge_startup(
        database,
        policy=EdgeStoragePolicy(disk_reserve_bytes=32 * 1024 * 1024),
    )

    assert report.state is EdgeRecoveryState.BLOCKED
    assert report.codes == (EdgeRecoveryCode.DISK_RESERVE_LOW,)
    assert not database.exists()


def test_corrupt_database_is_explicitly_blocked_and_never_replaced(tmp_path: Path) -> None:
    database = tmp_path / "edge.db"
    corrupt_bytes = b"not a sqlite database"
    database.write_bytes(corrupt_bytes)

    report = assess_edge_startup(database)

    assert report.state is EdgeRecoveryState.BLOCKED
    assert report.codes == (EdgeRecoveryCode.DATABASE_CORRUPT,)
    assert database.read_bytes() == corrupt_bytes


def test_legacy_phase0_database_is_explicitly_blocked_without_modification(tmp_path: Path) -> None:
    database = tmp_path / "phase0.db"
    connection = sqlite3.connect(database)
    try:
        connection.execute("CREATE TABLE events (event_id TEXT PRIMARY KEY)")
        connection.execute("CREATE TABLE review_labels (event_id TEXT)")
        connection.commit()
    finally:
        connection.close()

    report = assess_edge_startup(database)

    assert report.state is EdgeRecoveryState.BLOCKED
    assert report.codes == (EdgeRecoveryCode.DATABASE_UNSUPPORTED,)
    connection = sqlite3.connect(database)
    try:
        assert connection.execute("SELECT name FROM sqlite_master WHERE name = 'events'").fetchone()
    finally:
        connection.close()


def test_health_buffer_is_bounded_and_refuses_to_discard_undelivered_rows(tmp_path: Path) -> None:
    policy = EdgeStoragePolicy(
        health_buffer_max_pending_entries=1,
        health_buffer_max_pending_bytes=1024,
    )
    with _paired_store(tmp_path / "edge.db") as store:
        sequence = enqueue_health_observation(store, _observation(), policy=policy)
        assert sequence == 1
        with pytest.raises(HealthBufferCapacityError, match="retained rows were preserved"):
            enqueue_health_observation(store, _observation(b'{"health":"changed"}'), policy=policy)
        assert store.fetch_one("SELECT COUNT(*) FROM health_buffer") == (1,)

        report = assess_edge_startup(store.path, policy=policy)
        assert report.state is EdgeRecoveryState.DEGRADED
        assert report.codes == (EdgeRecoveryCode.HEALTH_BUFFER_AT_CAPACITY,)


def test_health_buffer_reclaims_only_already_delivered_rows(tmp_path: Path) -> None:
    policy = EdgeStoragePolicy(
        health_buffer_max_pending_entries=1,
        health_buffer_max_pending_bytes=1024,
    )
    with _paired_store(tmp_path / "edge.db") as store:
        first_sequence = enqueue_health_observation(store, _observation(), policy=policy)
        with store.transaction() as transaction:
            transaction.execute(
                "UPDATE health_buffer SET delivered_at = '2026-08-16T00:01:00Z' WHERE sequence = ?",
                (first_sequence,),
            )
        second_sequence = enqueue_health_observation(
            store,
            _observation(b'{"health":"changed"}'),
            policy=policy,
        )

        assert second_sequence > first_sequence
        assert store.fetch_one("SELECT COUNT(*) FROM health_buffer") == (1,)
        assert store.fetch_one("SELECT delivered_at FROM health_buffer") == (None,)
