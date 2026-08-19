"""P1-033 bounded edge heartbeat production.

This module records authenticated-message-ready observations locally.  It does
not contact the cloud or derive a customer-visible health label: P1-034 owns
the authenticated ingest, Device Shadow, and state projection boundary.
"""

from __future__ import annotations

import shutil
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from warehouse_vpc.contracts.canonical import canonical_bytes, canonical_sha256, parse_json_strict
from warehouse_vpc.contracts.catalogue import AgentCapabilityAdvertisement, CapabilityName
from warehouse_vpc.contracts.configuration import ConfigurationAcknowledgement
from warehouse_vpc.contracts.health import (
    HeartbeatAccelerator,
    HeartbeatFacts,
    HeartbeatObservation,
)
from warehouse_vpc.contracts.identity import IdentityKind, new_identity
from warehouse_vpc.contracts.timestamps import require_utc_datetime
from warehouse_vpc.edge.configuration import _load_active_configuration, _paired_scope
from warehouse_vpc.edge.installation import EdgeInstallation, _bootstrap_record
from warehouse_vpc.edge.recovery import (
    DEFAULT_EDGE_STORAGE_POLICY,
    BufferedHealthObservation,
    EdgeStoragePolicy,
    HealthBufferCapacityError,
    enqueue_health_observation,
)
from warehouse_vpc.edge.store import EdgeOperationalStore, EdgeTransaction

DEFAULT_HEARTBEAT_CADENCE = timedelta(seconds=60)


class EdgeHeartbeatError(RuntimeError):
    """A heartbeat cannot be safely produced or durably buffered."""


@dataclass(frozen=True, slots=True)
class HeartbeatPolicy:
    """Deployment-tunable cadence; stale/offline thresholds belong to P1-034."""

    cadence: timedelta = DEFAULT_HEARTBEAT_CADENCE

    def __post_init__(self) -> None:
        if self.cadence < timedelta(seconds=1) or self.cadence > timedelta(hours=1):
            raise ValueError("heartbeat cadence must be between one second and one hour")


@dataclass(frozen=True, slots=True)
class HeartbeatPublishResult:
    disposition: Literal["BUFFERED", "NOT_DUE"]
    observation: HeartbeatObservation | None
    sequence: int | None
    material_change: bool


def collect_local_heartbeat_facts(
    installation: EdgeInstallation,
    *,
    process_state: Literal["RUNNING", "DEGRADED", "BLOCKED"],
    accelerator: HeartbeatAccelerator,
    last_successful_control_contact_at: datetime | None = None,
    clock_offset_milliseconds: int | None = None,
    issue_codes: tuple[CapabilityName, ...] = (),
) -> HeartbeatFacts:
    """Collect only bounded local aggregates; callers supply measured time facts.

    The control transport owns its last successful contact timestamp and the
    clock synchronizer owns its estimate, so this function accepts them rather
    than inferring either from a local write or wall clock.
    """

    usage = shutil.disk_usage(installation.paths.root)
    record = _bootstrap_record(installation.paths)
    scope = _paired_scope(record)
    with EdgeOperationalStore(installation.paths.database_path) as store:
        outbox = store.fetch_one(
            """SELECT COUNT(*), MIN(created_at) FROM outbox_operations
               WHERE agent_installation_id = ?
                 AND state IN ('PENDING', 'IN_FLIGHT', 'RETRYABLE_FAILURE')""",
            (scope.agent_installation_id,),
        )
        quarantine = store.fetch_one(
            """SELECT COUNT(*) FROM quarantine_entries
               INNER JOIN outbox_operations
                 ON quarantine_entries.outbox_item_id = outbox_operations.outbox_item_id
               WHERE quarantine_entries.released_at IS NULL
                 AND outbox_operations.agent_installation_id = ?""",
            (scope.agent_installation_id,),
        )
        last_sync = store.fetch_one(
            """SELECT MAX(acknowledgements.acknowledged_at) FROM acknowledgements
               INNER JOIN outbox_operations
                 ON acknowledgements.outbox_item_id = outbox_operations.outbox_item_id
               WHERE outbox_operations.agent_installation_id = ?""",
            (scope.agent_installation_id,),
        )
        acknowledgement = store.fetch_one(
            """SELECT canonical_payload FROM outbox_operations WHERE agent_installation_id = ?
                 AND operation_kind = 'configuration.acknowledgement'
                 ORDER BY created_at DESC, outbox_item_id DESC LIMIT 1""",
            (scope.agent_installation_id,),
        )
    active_configuration = _load_active_configuration(installation.paths.database_path, scope)
    pending = int(outbox[0]) if outbox is not None else 0
    oldest_age: int | None = None
    if pending and outbox is not None and outbox[1] is not None:
        oldest_age = max(0, int((datetime.now(UTC) - _parse_store_time(str(outbox[1]))).total_seconds()))
    configuration_status: Literal["NONE", "APPLIED", "REJECTED", "UNAVAILABLE"]
    if active_configuration is not None:
        configuration_status = "APPLIED"
    elif acknowledgement is not None and _is_rejected_configuration_acknowledgement(
        bytes(acknowledgement[0])
    ):
        configuration_status = "REJECTED"
    else:
        configuration_status = "NONE"
    return HeartbeatFacts(
        active_configuration_bundle_id=(
            active_configuration.configuration_bundle_id if active_configuration is not None else None
        ),
        active_configuration_content_digest=(
            active_configuration.content_digest if active_configuration is not None else None
        ),
        configuration_status=configuration_status,
        last_successful_control_contact_at=last_successful_control_contact_at,
        outbox_pending_count=pending,
        outbox_oldest_age_seconds=oldest_age,
        outbox_quarantine_count=int(quarantine[0]) if quarantine is not None else 0,
        last_successful_sync_at=(
            _parse_store_time(str(last_sync[0])) if last_sync is not None and last_sync[0] is not None else None
        ),
        disk_free_bytes=usage.free,
        disk_total_bytes=usage.total,
        process_state=process_state,
        accelerator=accelerator,
        clock_offset_milliseconds=clock_offset_milliseconds,
        issue_codes=issue_codes,
    )


class EdgeHeartbeatService:
    """Publish due or materially changed facts to the bounded durable buffer."""

    def __init__(
        self,
        installation: EdgeInstallation,
        advertisement: AgentCapabilityAdvertisement,
        *,
        policy: HeartbeatPolicy | None = None,
        storage_policy: EdgeStoragePolicy = DEFAULT_EDGE_STORAGE_POLICY,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._installation = installation
        self._advertisement = advertisement
        support = advertisement.support_for("health.heartbeat")
        if support is None or 2 not in support.schema_versions:
            raise ValueError("heartbeat publication requires health.heartbeat schema version 2 support")
        self._policy = policy or HeartbeatPolicy()
        self._storage_policy = storage_policy
        self._now = now or (lambda: datetime.now(UTC))

    def publish(self, facts: HeartbeatFacts) -> HeartbeatPublishResult:
        """Buffer one heartbeat only when the cadence or material facts require it."""

        now = require_utc_datetime(self._now())
        with self._installation.new_lease():
            record = _bootstrap_record(self._installation.paths)
            self._installation.record = record
            scope = _paired_scope(record)
            material_digest = canonical_sha256(facts.model_dump(mode="json"))
            with EdgeOperationalStore(self._installation.paths.database_path) as store:
                state = store.fetch_one(
                    """SELECT material_digest, last_observed_at FROM heartbeat_publication_state
                       WHERE agent_installation_id = ?""",
                    (scope.agent_installation_id,),
                )
                next_sequence_row = store.fetch_one("SELECT COALESCE(MAX(sequence), 0) + 1 FROM health_buffer")
            previous_digest = str(state[0]) if state is not None else None
            previous_at = _parse_store_time(str(state[1])) if state is not None else None
            material_change = previous_digest != material_digest
            due = previous_at is None or now - previous_at >= self._policy.cadence
            if not material_change and not due:
                return HeartbeatPublishResult("NOT_DUE", None, None, False)
            if next_sequence_row is None:
                raise EdgeHeartbeatError("heartbeat sequence is unavailable")
            observation = HeartbeatObservation(
                observation_id=new_identity(IdentityKind.MESSAGE),
                observation_sequence=int(next_sequence_row[0]),
                observed_at=now,
                facts=facts,
                correlation_id=new_identity(IdentityKind.CORRELATION),
                advertisement=self._advertisement,
            )
            canonical = canonical_bytes(observation.model_dump(mode="json"))
            buffered = BufferedHealthObservation(
                agent_installation_id=scope.agent_installation_id,
                organization_id=scope.organization_id,
                facility_id=scope.facility_id,
                observation_schema_version=2,
                observed_at=now.isoformat().replace("+00:00", "Z"),
                payload_digest=canonical_sha256(observation.model_dump(mode="json")),
                canonical_payload=canonical,
            )

            def persist_state(transaction: EdgeTransaction, sequence: int) -> None:
                if sequence != observation.observation_sequence:
                    raise EdgeHeartbeatError("heartbeat sequence changed before durable insert")
                persisted = transaction.execute(
                    """SELECT agent_installation_id FROM heartbeat_publication_state
                       WHERE agent_installation_id = ?""",
                    (scope.agent_installation_id,),
                ).fetchone()
                parameters = (
                    material_digest,
                    now.isoformat().replace("+00:00", "Z"),
                    scope.agent_installation_id,
                )
                if persisted is None:
                    transaction.execute(
                        """INSERT INTO heartbeat_publication_state(
                               material_digest, last_observed_at, agent_installation_id, schema_version
                           ) VALUES (?, ?, ?, 1)""",
                        parameters,
                    )
                else:
                    transaction.execute(
                        """UPDATE heartbeat_publication_state
                           SET material_digest = ?, last_observed_at = ?
                           WHERE agent_installation_id = ?""",
                        parameters,
                    )

            try:
                with EdgeOperationalStore(self._installation.paths.database_path) as writable_store:
                    sequence = enqueue_health_observation(
                        writable_store,
                        buffered,
                        policy=self._storage_policy,
                        after_insert=persist_state,
                    )
            except HealthBufferCapacityError as exc:
                raise EdgeHeartbeatError("heartbeat buffer is at capacity; retained observations were preserved") from exc
            return HeartbeatPublishResult("BUFFERED", observation, sequence, material_change)


def _parse_store_time(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise EdgeHeartbeatError("stored heartbeat time is invalid") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise EdgeHeartbeatError("stored heartbeat time is invalid")
    return parsed.astimezone(UTC)


def _is_rejected_configuration_acknowledgement(raw: bytes) -> bool:
    """Read the newest bounded local config result without trusting a label."""

    try:
        acknowledgement = ConfigurationAcknowledgement.model_validate(parse_json_strict(raw))
    except (TypeError, ValueError):
        return False
    return acknowledgement.result == "REJECTED"


__all__ = [
    "DEFAULT_HEARTBEAT_CADENCE",
    "EdgeHeartbeatError",
    "EdgeHeartbeatService",
    "HeartbeatPolicy",
    "HeartbeatPublishResult",
    "collect_local_heartbeat_facts",
]
