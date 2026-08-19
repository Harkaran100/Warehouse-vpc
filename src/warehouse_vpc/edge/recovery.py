"""Safe edge-startup recovery, storage reserve, and bounded health buffering.

This module deliberately owns *local* recovery only.  It does not contact the
cloud, acknowledge or retry an outbox operation, open an RTSP stream, or delete
unacknowledged evidence.  P1-032 owns delivery/retry execution and P1-033 owns
the versioned heartbeat payload itself.
"""

from __future__ import annotations

import shutil
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Final

from warehouse_vpc.contracts.identity import (
    IdentityKind,
    require_identity,
)
from warehouse_vpc.edge.migrations import (
    EdgeMigrationError,
    InvalidEdgeSchemaError,
    NewerEdgeSchemaError,
    Phase0ImportRequiredError,
    utc_now_text,
)
from warehouse_vpc.edge.store import EdgeOperationalStore, EdgeTransaction
from warehouse_vpc.observability.redaction import TelemetryValue

DEFAULT_DISK_RESERVE_BYTES = 512 * 1024 * 1024
DEFAULT_HEALTH_BUFFER_MAX_PENDING_ENTRIES = 240
DEFAULT_HEALTH_BUFFER_MAX_PENDING_BYTES = 1 * 1024 * 1024


class EdgeRecoveryState(StrEnum):
    """Externally reportable local startup readiness."""

    READY = "ready"
    RECOVERABLE = "recoverable"
    DEGRADED = "degraded"
    BLOCKED = "blocked"


class EdgeRecoveryCode(StrEnum):
    """Stable, path-free local recovery/diagnostic codes."""

    STARTUP_RECOVERED = "startup_recovered"
    OUTBOX_RETAINED = "outbox_retained"
    HEALTH_BUFFER_AT_CAPACITY = "health_buffer_at_capacity"
    DISK_RESERVE_LOW = "disk_reserve_low"
    DATABASE_CORRUPT = "database_corrupt"
    DATABASE_UNSUPPORTED = "database_unsupported"
    DATABASE_UNAVAILABLE = "database_unavailable"


class EdgeRecoveryError(RuntimeError):
    """A local startup or bounded-health-buffer operation cannot proceed safely."""


class HealthBufferCapacityError(EdgeRecoveryError):
    """No acknowledged health rows can be removed to make safe local capacity."""


@dataclass(frozen=True)
class EdgeStoragePolicy:
    """Conservative, configurable limits for one protected state directory."""

    disk_reserve_bytes: int = DEFAULT_DISK_RESERVE_BYTES
    health_buffer_max_pending_entries: int = DEFAULT_HEALTH_BUFFER_MAX_PENDING_ENTRIES
    health_buffer_max_pending_bytes: int = DEFAULT_HEALTH_BUFFER_MAX_PENDING_BYTES

    def __post_init__(self) -> None:
        for name, value, minimum in (
            ("disk_reserve_bytes", self.disk_reserve_bytes, 32 * 1024 * 1024),
            ("health_buffer_max_pending_entries", self.health_buffer_max_pending_entries, 1),
            ("health_buffer_max_pending_bytes", self.health_buffer_max_pending_bytes, 1024),
        ):
            if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
                raise ValueError(f"{name} must be an integer of at least {minimum}")


DEFAULT_EDGE_STORAGE_POLICY: Final = EdgeStoragePolicy()


@dataclass(frozen=True)
class EdgeRecoveryReport:
    """Secret-free assessment returned before an execution adapter starts."""

    state: EdgeRecoveryState
    codes: tuple[EdgeRecoveryCode, ...]
    free_bytes: int
    disk_reserve_bytes: int
    pending_outbox_count: int
    pending_outbox_bytes: int
    pending_health_count: int
    pending_health_bytes: int

    @property
    def may_start_execution(self) -> bool:
        """Only a blocked local state prevents a new workload from starting."""

        return self.state is not EdgeRecoveryState.BLOCKED

    def diagnostic_fields(self) -> dict[str, TelemetryValue]:
        """Return only registered, bounded fields suitable for safe diagnostics."""

        return {
            "schema_version": 1,
            "runtime_state": self.state.value,
            "entries": [code.value for code in self.codes],
            "count": self.pending_outbox_count + self.pending_health_count,
            "byte_count": self.pending_outbox_bytes + self.pending_health_bytes,
        }


@dataclass(frozen=True)
class BufferedHealthObservation:
    """Opaque, canonical heartbeat bytes awaiting a later P1-033 publisher."""

    agent_installation_id: str
    organization_id: str
    facility_id: str
    observation_schema_version: int
    observed_at: str
    payload_digest: str
    canonical_payload: bytes

    def __post_init__(self) -> None:
        require_identity(
            self.agent_installation_id,
            IdentityKind.AGENT_INSTALLATION,
            "agent_installation_id",
        )
        require_identity(self.organization_id, IdentityKind.ORGANIZATION, "organization_id")
        require_identity(self.facility_id, IdentityKind.FACILITY, "facility_id")
        if (
            isinstance(self.observation_schema_version, bool)
            or not isinstance(self.observation_schema_version, int)
            or self.observation_schema_version < 1
        ):
            raise ValueError("observation_schema_version must be a positive integer")
        if not isinstance(self.observed_at, str) or not self.observed_at.strip() or len(self.observed_at) > 64:
            raise ValueError("observed_at must be a bounded non-blank timestamp string")
        if (
            not isinstance(self.payload_digest, str)
            or len(self.payload_digest) != 64
            or any(character not in "0123456789abcdef" for character in self.payload_digest)
        ):
            raise ValueError("payload_digest must be a lowercase SHA-256 digest")
        if not isinstance(self.canonical_payload, bytes) or not self.canonical_payload:
            raise ValueError("canonical_payload must be non-empty bytes")


def assess_edge_startup(
    database_path: str | Path,
    *,
    policy: EdgeStoragePolicy = DEFAULT_EDGE_STORAGE_POLICY,
) -> EdgeRecoveryReport:
    """Open and validate one existing edge store without mutating retained work.

    SQLite itself rolls back an interrupted transaction or recovers a hot
    journal while opening the database.  We report that recovery when a journal
    sidecar existed, then validate the completed schema and count retained work.
    A corrupt, unknown, or low-reserve state is intentionally not repaired or
    deleted here: it is surfaced as a stable blocking diagnostic.
    """

    database = Path(database_path).expanduser().resolve()
    try:
        usage = shutil.disk_usage(database.parent)
    except OSError:
        return _blocked_report(EdgeRecoveryCode.DATABASE_UNAVAILABLE, policy)
    if usage.free < policy.disk_reserve_bytes:
        return EdgeRecoveryReport(
            state=EdgeRecoveryState.BLOCKED,
            codes=(EdgeRecoveryCode.DISK_RESERVE_LOW,),
            free_bytes=usage.free,
            disk_reserve_bytes=policy.disk_reserve_bytes,
            pending_outbox_count=0,
            pending_outbox_bytes=0,
            pending_health_count=0,
            pending_health_bytes=0,
        )

    had_journal = database.with_name(f"{database.name}-journal").exists()
    try:
        with EdgeOperationalStore(database) as store:
            pending_outbox = store.fetch_one(
                """SELECT COUNT(*), COALESCE(SUM(LENGTH(canonical_payload)), 0)
                   FROM outbox_operations
                   WHERE state IN ('PENDING', 'IN_FLIGHT', 'RETRYABLE_FAILURE')"""
            )
            pending_health = store.fetch_one(
                """SELECT COUNT(*), COALESCE(SUM(LENGTH(canonical_payload)), 0)
                   FROM health_buffer WHERE delivered_at IS NULL"""
            )
    except (InvalidEdgeSchemaError, sqlite3.DatabaseError) as error:
        if isinstance(error, sqlite3.OperationalError):
            return _blocked_report(
                EdgeRecoveryCode.DATABASE_UNAVAILABLE,
                policy,
                free_bytes=usage.free,
            )
        return _blocked_report(EdgeRecoveryCode.DATABASE_CORRUPT, policy, free_bytes=usage.free)
    except (NewerEdgeSchemaError, Phase0ImportRequiredError):
        return _blocked_report(EdgeRecoveryCode.DATABASE_UNSUPPORTED, policy, free_bytes=usage.free)
    except (EdgeMigrationError, OSError):
        return _blocked_report(EdgeRecoveryCode.DATABASE_UNAVAILABLE, policy, free_bytes=usage.free)

    assert pending_outbox is not None
    assert pending_health is not None
    outbox_count, outbox_bytes = (int(pending_outbox[0]), int(pending_outbox[1]))
    health_count, health_bytes = (int(pending_health[0]), int(pending_health[1]))
    codes: list[EdgeRecoveryCode] = []
    if had_journal:
        codes.append(EdgeRecoveryCode.STARTUP_RECOVERED)
    if outbox_count:
        codes.append(EdgeRecoveryCode.OUTBOX_RETAINED)
    if (
        health_count >= policy.health_buffer_max_pending_entries
        or health_bytes >= policy.health_buffer_max_pending_bytes
    ):
        codes.append(EdgeRecoveryCode.HEALTH_BUFFER_AT_CAPACITY)

    if EdgeRecoveryCode.HEALTH_BUFFER_AT_CAPACITY in codes:
        state = EdgeRecoveryState.DEGRADED
    elif codes:
        state = EdgeRecoveryState.RECOVERABLE
    else:
        state = EdgeRecoveryState.READY
    return EdgeRecoveryReport(
        state=state,
        codes=tuple(codes),
        free_bytes=usage.free,
        disk_reserve_bytes=policy.disk_reserve_bytes,
        pending_outbox_count=outbox_count,
        pending_outbox_bytes=outbox_bytes,
        pending_health_count=health_count,
        pending_health_bytes=health_bytes,
    )


def enqueue_health_observation(
    store: EdgeOperationalStore,
    observation: BufferedHealthObservation,
    *,
    policy: EdgeStoragePolicy = DEFAULT_EDGE_STORAGE_POLICY,
    after_insert: Callable[[EdgeTransaction, int], None] | None = None,
) -> int:
    """Persist one heartbeat only while its undelivered buffer has capacity.

    Health observations are deliberately lower priority than evidence/outbox
    records.  This function never deletes or replaces an undelivered row to
    make room; callers receive an explicit error and can report degraded health.
    P1-033 owns the heartbeat payload format and delivery state transition.
    """

    payload_size = len(observation.canonical_payload)
    if payload_size > policy.health_buffer_max_pending_bytes:
        raise HealthBufferCapacityError("health observation exceeds the configured buffer bound")
    with store.transaction() as transaction:
        _require_paired_health_scope(transaction, observation)
        transaction.prune_delivered_health_observations()
        current = transaction.execute(
            """SELECT COUNT(*), COALESCE(SUM(LENGTH(canonical_payload)), 0)
               FROM health_buffer WHERE delivered_at IS NULL"""
        ).fetchone()
        assert current is not None
        pending_count, pending_bytes = int(current[0]), int(current[1])
        if (
            pending_count + 1 > policy.health_buffer_max_pending_entries
            or pending_bytes + payload_size > policy.health_buffer_max_pending_bytes
        ):
            raise HealthBufferCapacityError(
                "undelivered health buffer is at its configured capacity; retained rows were preserved"
            )
        inserted = transaction.execute(
            """INSERT INTO health_buffer(
                   agent_installation_id, organization_id, facility_id,
                   observation_schema_version, observed_at, payload_digest,
                   canonical_payload, buffered_at, delivered_at, schema_version
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, 1)""",
            (
                observation.agent_installation_id,
                observation.organization_id,
                observation.facility_id,
                observation.observation_schema_version,
                observation.observed_at,
                observation.payload_digest,
                observation.canonical_payload,
                utc_now_text(),
            ),
        )
        if inserted.lastrowid is None:
            raise EdgeRecoveryError("health observation did not receive a durable sequence")
        sequence = int(inserted.lastrowid)
        if after_insert is not None:
            after_insert(transaction, sequence)
    return sequence


def _require_paired_health_scope(
    transaction: EdgeTransaction,
    observation: BufferedHealthObservation,
) -> None:
    row = transaction.execute(
        """SELECT pairing_state FROM agent_installations
           WHERE agent_installation_id = ? AND organization_id = ? AND facility_id = ?""",
        (
            observation.agent_installation_id,
            observation.organization_id,
            observation.facility_id,
        ),
    ).fetchone()
    if row != ("PAIRED",):
        raise EdgeRecoveryError("health observation requires a paired installation scope")


def _blocked_report(
    code: EdgeRecoveryCode,
    policy: EdgeStoragePolicy,
    *,
    free_bytes: int = 0,
) -> EdgeRecoveryReport:
    return EdgeRecoveryReport(
        state=EdgeRecoveryState.BLOCKED,
        codes=(code,),
        free_bytes=free_bytes,
        disk_reserve_bytes=policy.disk_reserve_bytes,
        pending_outbox_count=0,
        pending_outbox_bytes=0,
        pending_health_count=0,
        pending_health_bytes=0,
    )
