"""P1-034 durable delivery of P1-033 heartbeat-buffer observations."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from warehouse_vpc.contracts.canonical import parse_json_strict
from warehouse_vpc.contracts.envelope import ContractEnvelope, OperationReference
from warehouse_vpc.contracts.health import HeartbeatObservation
from warehouse_vpc.contracts.identity import IdentityKind, new_identity
from warehouse_vpc.contracts.scope import AgentInstallationScope
from warehouse_vpc.contracts.timestamps import require_utc_datetime
from warehouse_vpc.edge.configuration import _paired_scope
from warehouse_vpc.edge.installation import EdgeInstallation, _bootstrap_record
from warehouse_vpc.edge.migrations import utc_now_text
from warehouse_vpc.edge.store import EdgeOperationalStore


class EdgeHeartbeatDeliveryError(RuntimeError):
    """A retained heartbeat could not safely cross the cloud boundary."""


@dataclass(frozen=True, slots=True)
class HeartbeatDeliveryResult:
    """One durable delivery pass; failures leave the exact payload retryable."""

    attempted: int
    delivered: int


type HeartbeatDeliveryTransport = Callable[[ContractEnvelope[HeartbeatObservation]], None]


class EdgeHeartbeatDeliveryService:
    """Retry buffered observations with identities frozen before network work."""

    def __init__(
        self,
        installation: EdgeInstallation,
        transport: HeartbeatDeliveryTransport,
        *,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._installation = installation
        self._transport = transport
        self._now = now or (lambda: datetime.now(UTC))

    def deliver_pending(self, *, limit: int = 32) -> HeartbeatDeliveryResult:
        """Deliver at most ``limit`` retained rows, marking only accepted rows complete."""

        if isinstance(limit, bool) or not 1 <= limit <= 240:
            raise ValueError("heartbeat delivery limit must be between 1 and 240")
        attempted = 0
        delivered = 0
        with self._installation.new_lease():
            record = _bootstrap_record(self._installation.paths)
            self._installation.record = record
            scope = _paired_scope(record)
            with EdgeOperationalStore(self._installation.paths.database_path) as store:
                rows = store.fetch_all(
                    """SELECT sequence, observation_schema_version, canonical_payload FROM health_buffer
                       WHERE delivered_at IS NULL ORDER BY sequence LIMIT ?""",
                    (limit,),
                )
            for sequence, schema_version, canonical_payload in rows:
                attempted += 1
                envelope = self._load_or_create_envelope(
                    scope, int(sequence), int(schema_version), bytes(canonical_payload)
                )
                try:
                    self._transport(envelope)
                except Exception as exc:  # preserve bytes and IDs for a later retry
                    raise EdgeHeartbeatDeliveryError(
                        "heartbeat delivery failed; observation remains retained"
                    ) from exc
                with (
                    EdgeOperationalStore(self._installation.paths.database_path) as store,
                    store.transaction() as transaction,
                ):
                    updated = transaction.execute(
                        """UPDATE health_buffer SET delivered_at = ?
                           WHERE sequence = ? AND delivered_at IS NULL""",
                        (utc_now_text(), int(sequence)),
                    )
                    if updated.rowcount != 1:
                        raise EdgeHeartbeatDeliveryError(
                            "heartbeat delivery state changed unexpectedly"
                        )
                delivered += 1
        return HeartbeatDeliveryResult(attempted=attempted, delivered=delivered)

    def _load_or_create_envelope(
        self,
        scope: AgentInstallationScope,
        sequence: int,
        schema_version: int,
        raw_payload: bytes,
    ) -> ContractEnvelope[HeartbeatObservation]:
        try:
            payload = HeartbeatObservation.model_validate(parse_json_strict(raw_payload))
        except (TypeError, ValueError) as exc:
            raise EdgeHeartbeatDeliveryError("buffered heartbeat payload is invalid") from exc
        if payload.observation_sequence != sequence:
            raise EdgeHeartbeatDeliveryError(
                "buffered heartbeat sequence does not match its payload"
            )
        if schema_version not in {1, 2}:
            raise EdgeHeartbeatDeliveryError("buffered heartbeat schema version is unsupported")
        with (
            EdgeOperationalStore(self._installation.paths.database_path) as store,
            store.transaction() as transaction,
        ):
            row = transaction.execute(
                """SELECT operation_id FROM heartbeat_delivery_operations
                   WHERE sequence = ?""",
                (sequence,),
            ).fetchone()
            if row is None:
                operation_id = new_identity(IdentityKind.OPERATION)
                transaction.execute(
                    """INSERT INTO heartbeat_delivery_operations(
                           sequence, operation_id, created_at, schema_version
                       ) VALUES (?, ?, ?, 1)""",
                    (sequence, operation_id, utc_now_text()),
                )
            else:
                operation_id = str(row[0])
        return ContractEnvelope[HeartbeatObservation].create(
            contract_name="health.heartbeat",
            schema_version=schema_version,
            message_id=new_identity(IdentityKind.MESSAGE),
            operation=OperationReference(kind="heartbeat", identity=operation_id),
            scope=scope,
            payload=payload,
            produced_at=require_utc_datetime(self._now()),
        )


__all__ = [
    "EdgeHeartbeatDeliveryError",
    "EdgeHeartbeatDeliveryService",
    "HeartbeatDeliveryResult",
    "HeartbeatDeliveryTransport",
]
