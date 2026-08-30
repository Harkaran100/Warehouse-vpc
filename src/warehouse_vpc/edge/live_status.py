"""P2 bounded durable reporting of existing live camera-state transitions."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal, Protocol

from warehouse_vpc.contracts.canonical import canonical_bytes, canonical_sha256, parse_json_strict
from warehouse_vpc.contracts.catalogue import (
    AdvertisedContractSupport,
    AgentCapabilityAdvertisement,
)
from warehouse_vpc.contracts.envelope import ContractEnvelope, OperationReference
from warehouse_vpc.contracts.identity import IdentityKind, new_identity
from warehouse_vpc.contracts.live import (
    LIVE_SHADOW_SCHEMA_VERSION,
    CameraObservedState,
    CameraOperationalObservation,
    ClockSafetyCondition,
    CoverageGap,
    CoverageGapReason,
    LiveCameraStatusDelivery,
    LiveShadowConfigurationBundle,
)
from warehouse_vpc.contracts.scope import CameraScope
from warehouse_vpc.contracts.timestamps import require_utc_datetime
from warehouse_vpc.edge.installation import EdgeInstallation, _bootstrap_record
from warehouse_vpc.edge.live_state import (
    LiveCoverageGapSnapshot,
    LiveEdgeState,
    LiveRuntimeSnapshot,
)
from warehouse_vpc.edge.store import EdgeOperationalStore


class LiveStatusDeliveryError(RuntimeError):
    """A safe live-state delivery cannot be constructed or acknowledged."""


class LiveStatusTransport(Protocol):
    def report(self, request: ContractEnvelope[LiveCameraStatusDelivery]) -> None: ...


@dataclass(frozen=True, slots=True)
class LiveStatusPolicy:
    """Bounded cadence for current facts; material and gap changes bypass it."""

    cadence: timedelta = timedelta(seconds=60)

    def __post_init__(self) -> None:
        if self.cadence < timedelta(seconds=1) or self.cadence > timedelta(hours=1):
            raise ValueError("live status cadence must be between one second and one hour")


@dataclass(frozen=True, slots=True)
class LiveStatusDeliveryResult:
    disposition: Literal["DELIVERED", "DELIVERY_DEFERRED", "NOT_DUE", "NOT_READY"]
    report_operation_id: str | None = None

    def __post_init__(self) -> None:
        has_identity = self.report_operation_id is not None
        if has_identity != (self.disposition in {"DELIVERED", "DELIVERY_DEFERRED"}):
            raise ValueError("only a delivery outcome carries a report operation identity")


class LiveCameraStatusReporter:
    """Retain and retry one exact report from P2-009's existing durable state.

    This is a delivery projection, not a second runtime state machine.  The
    source adapter remains the sole writer of runtime/gap transitions; this
    service reads them, freezes a bounded typed payload, and removes it only
    after the authenticated transport accepts it.
    """

    def __init__(
        self,
        installation: EdgeInstallation,
        state: LiveEdgeState,
        transport: LiveStatusTransport,
        *,
        policy: LiveStatusPolicy | None = None,
        now: Callable[[], datetime] | None = None,
        advertisement: AgentCapabilityAdvertisement | None = None,
    ) -> None:
        self._installation = installation
        self._state = state
        self._transport = transport
        self._policy = policy or LiveStatusPolicy()
        self._now = now or (lambda: datetime.now(UTC))
        self._advertisement = advertisement or _advertisement()
        support = self._advertisement.support_for("live-shadow.status")
        if support is None or LIVE_SHADOW_SCHEMA_VERSION not in support.schema_versions:
            raise ValueError("live status delivery requires live-shadow.status schema support")

    def publish(self, scope: CameraScope) -> LiveStatusDeliveryResult:
        """Deliver a retained report, or create one current/material report."""

        with self._installation.new_lease():
            record = _bootstrap_record(self._installation.paths)
            self._installation.record = record
            pending = self._pending()
            if pending is None:
                pending = self._create_due_report(scope)
            if pending is None:
                snapshot = self._state.snapshot(scope)
                return LiveStatusDeliveryResult("NOT_READY" if snapshot is None else "NOT_DUE")
            envelope, report_id, gap_id, gap_ended_at = pending
            if envelope.scope != scope:
                raise LiveStatusDeliveryError(
                    "retained live status report belongs to another camera"
                )
            try:
                self._transport.report(envelope)
            except Exception:  # noqa: BLE001 - transport detail must not escape the boundary.
                # Preserve the exact persisted report for retry.
                return LiveStatusDeliveryResult("DELIVERY_DEFERRED", envelope.operation.identity)
            self._acknowledge(
                report_id=report_id,
                camera_id=scope.camera_id,
                payload=envelope.payload,
                gap_id=gap_id,
                gap_ended_at=gap_ended_at,
            )
            return LiveStatusDeliveryResult("DELIVERED", envelope.operation.identity)

    def _pending(
        self,
    ) -> tuple[ContractEnvelope[LiveCameraStatusDelivery], int, int | None, str | None] | None:
        with EdgeOperationalStore(self._installation.paths.database_path) as store:
            row = store.fetch_one(
                """SELECT report_id, report_operation_id, canonical_payload, coverage_gap_id
                   FROM live_status_delivery_reports WHERE delivered_at IS NULL
                   ORDER BY report_id LIMIT 1"""
            )
            if row is None:
                return None
        try:
            payload = LiveCameraStatusDelivery.model_validate(parse_json_strict(bytes(row[2])))
            envelope = ContractEnvelope[LiveCameraStatusDelivery].create(
                contract_name="live-shadow.status",
                schema_version=LIVE_SHADOW_SCHEMA_VERSION,
                operation=OperationReference(kind="live_shadow_status", identity=str(row[1])),
                scope=payload.observation.scope,
                payload=payload,
                produced_at=require_utc_datetime(self._now()),
            )
        except (TypeError, ValueError) as exc:
            raise LiveStatusDeliveryError("retained live status report is invalid") from exc
        gap_ended_at = (
            None
            if payload.coverage_gap is None or payload.coverage_gap.ended_at is None
            else payload.coverage_gap.ended_at.isoformat().replace("+00:00", "Z")
        )
        return envelope, int(row[0]), None if row[3] is None else int(row[3]), gap_ended_at

    def _create_due_report(
        self, scope: CameraScope
    ) -> tuple[ContractEnvelope[LiveCameraStatusDelivery], int, int | None, str | None] | None:
        snapshot = self._state.snapshot(scope)
        bundle = self._state.configuration_bundle(scope)
        if snapshot is None or bundle is None:
            return None
        observation = _observation(snapshot, bundle)
        next_gap = self._next_gap(scope)
        now = require_utc_datetime(self._now())
        material_digest = _material_digest(observation, snapshot.clock_safety)
        with EdgeOperationalStore(self._installation.paths.database_path) as store:
            published = store.fetch_one(
                """SELECT material_digest, last_delivered_at FROM live_status_publication_state
                   WHERE camera_id = ?""",
                (scope.camera_id,),
            )
        material_changed = published is None or str(published[0]) != material_digest
        due = published is None or now - _parse_time(str(published[1])) >= self._policy.cadence
        if next_gap is None and not material_changed and not due:
            return None
        gap_id: int | None = None
        gap_operation_id: str | None = None
        coverage_gap: CoverageGap | None = None
        if next_gap is not None:
            gap_id, gap_operation_id, coverage_gap = next_gap
        payload = LiveCameraStatusDelivery(
            correlation_id=new_identity(IdentityKind.CORRELATION),
            advertisement=self._advertisement,
            observation=observation,
            clock_safety=snapshot.clock_safety,
            coverage_gap_operation_id=gap_operation_id,
            coverage_gap=coverage_gap,
        )
        raw = canonical_bytes(payload.model_dump(mode="json"))
        with (
            EdgeOperationalStore(self._installation.paths.database_path) as store,
            store.transaction() as transaction,
        ):
            inserted = transaction.execute(
                """INSERT INTO live_status_delivery_reports(
                       report_operation_id, agent_installation_id, camera_id, payload_digest,
                       canonical_payload, coverage_gap_id, coverage_gap_operation_id, created_at,
                       delivered_at, schema_version
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, 1)""",
                (
                    new_identity(IdentityKind.OPERATION),
                    scope.agent_installation_id,
                    scope.camera_id,
                    canonical_sha256(payload.model_dump(mode="json")),
                    raw,
                    gap_id,
                    gap_operation_id,
                    now.isoformat().replace("+00:00", "Z"),
                ),
            )
            if inserted.lastrowid is None:
                raise LiveStatusDeliveryError(
                    "live status report did not receive a durable coordinate"
                )
        pending = self._pending()
        if pending is None:
            raise LiveStatusDeliveryError("live status report was not retained")
        return pending

    def _next_gap(self, scope: CameraScope) -> tuple[int, str, CoverageGap] | None:
        for local in self._state.coverage_gaps(scope):
            state = self._gap_delivery_state(local.coverage_gap_id)
            if state is None:
                return (
                    local.coverage_gap_id,
                    new_identity(IdentityKind.OPERATION),
                    _coverage_gap(local),
                )
            operation_id, delivered_ended_at = state
            if local.ended_at is not None and delivered_ended_at is None:
                return local.coverage_gap_id, operation_id, _coverage_gap(local)
        return None

    def _gap_delivery_state(self, coverage_gap_id: int) -> tuple[str, str | None] | None:
        with EdgeOperationalStore(self._installation.paths.database_path) as store:
            row = store.fetch_one(
                """SELECT gap_operation_id, delivered_ended_at FROM live_status_gap_delivery_state
                   WHERE coverage_gap_id = ?""",
                (coverage_gap_id,),
            )
        return None if row is None else (str(row[0]), None if row[1] is None else str(row[1]))

    def _acknowledge(
        self,
        *,
        report_id: int,
        camera_id: str,
        payload: LiveCameraStatusDelivery,
        gap_id: int | None,
        gap_ended_at: str | None,
    ) -> None:
        now = require_utc_datetime(self._now()).isoformat().replace("+00:00", "Z")
        material_digest = _material_digest(payload.observation, payload.clock_safety)
        with (
            EdgeOperationalStore(self._installation.paths.database_path) as store,
            store.transaction() as transaction,
        ):
            if gap_id is not None:
                assert payload.coverage_gap_operation_id is not None
                existing_gap = transaction.execute(
                    """SELECT gap_operation_id FROM live_status_gap_delivery_state
                       WHERE coverage_gap_id = ?""",
                    (gap_id,),
                ).fetchone()
                if existing_gap is None:
                    transaction.execute(
                        """INSERT INTO live_status_gap_delivery_state(
                               coverage_gap_id, gap_operation_id, delivered_ended_at, schema_version
                           ) VALUES (?, ?, ?, 1)""",
                        (gap_id, payload.coverage_gap_operation_id, gap_ended_at),
                    )
                elif str(existing_gap[0]) != payload.coverage_gap_operation_id:
                    raise LiveStatusDeliveryError("live status gap identity changed unexpectedly")
                else:
                    transaction.execute(
                        """UPDATE live_status_gap_delivery_state SET delivered_ended_at = ?
                           WHERE coverage_gap_id = ?""",
                        (gap_ended_at, gap_id),
                    )
            existing_publication = transaction.execute(
                "SELECT 1 FROM live_status_publication_state WHERE camera_id = ?", (camera_id,)
            ).fetchone()
            if existing_publication is None:
                transaction.execute(
                    """INSERT INTO live_status_publication_state(
                           camera_id, material_digest, last_delivered_at, schema_version
                       ) VALUES (?, ?, ?, 1)""",
                    (camera_id, material_digest, now),
                )
            else:
                transaction.execute(
                    """UPDATE live_status_publication_state
                       SET material_digest = ?, last_delivered_at = ? WHERE camera_id = ?""",
                    (material_digest, now, camera_id),
                )
            delivered = transaction.execute(
                """UPDATE live_status_delivery_reports SET delivered_at = ?
                   WHERE report_id = ? AND delivered_at IS NULL""",
                (now, report_id),
            )
            if delivered.rowcount != 1:
                raise LiveStatusDeliveryError("live status delivery state changed unexpectedly")
            transaction.prune_delivered_live_status_reports()


def _observation(
    snapshot: LiveRuntimeSnapshot, bundle: LiveShadowConfigurationBundle
) -> CameraOperationalObservation:
    if (
        snapshot.configuration_bundle_id != bundle.configuration_bundle_id
        or snapshot.updated_at is None
    ):
        raise LiveStatusDeliveryError("live runtime configuration is unavailable")
    try:
        observed_state = CameraObservedState(snapshot.observed_state)
    except ValueError as exc:
        raise LiveStatusDeliveryError("live runtime observed state is invalid") from exc
    if snapshot.last_transition_reason == "SHUTDOWN":
        observed_state = CameraObservedState.AGENT_OFFLINE
    elif snapshot.last_transition_reason in {
        CoverageGapReason.SOURCE_AUTHENTICATION_FAILED.value,
        CoverageGapReason.SOURCE_DECODE_FAILED.value,
        CoverageGapReason.SOURCE_UNAVAILABLE.value,
        CoverageGapReason.INFERENCE_UNAVAILABLE.value,
        CoverageGapReason.EVIDENCE_UNAVAILABLE.value,
        CoverageGapReason.RUNTIME_UNAVAILABLE.value,
    }:
        observed_state = CameraObservedState(snapshot.last_transition_reason)
    observed_at = (
        snapshot.last_observed_at
        if observed_state is CameraObservedState.MONITORING
        else snapshot.updated_at
    )
    if observed_at is None:
        raise LiveStatusDeliveryError("live runtime observation time is unavailable")
    return CameraOperationalObservation(
        scope=snapshot.scope,
        configuration_bundle_id=bundle.configuration_bundle_id,
        configuration_content_digest=bundle.content_digest,
        requested_state=snapshot.requested_state,
        acknowledged_state=snapshot.acknowledged_state,
        observed_state=observed_state,
        observed_at=_parse_time(observed_at),
        stream_session_id=snapshot.stream_session_id
        if observed_state is CameraObservedState.MONITORING
        else None,
    )


def _coverage_gap(local: LiveCoverageGapSnapshot) -> CoverageGap:
    return CoverageGap(
        scope=local.scope,
        prior_stream_session_id=local.prior_stream_session_id,
        started_at=_parse_time(local.started_at),
        ended_at=None if local.ended_at is None else _parse_time(local.ended_at),
        reason=local.reason,
    )


def _material_digest(
    observation: CameraOperationalObservation, clock_safety: ClockSafetyCondition
) -> str:
    return canonical_sha256(
        {
            "observation": observation.model_dump(mode="json"),
            "clock_safety": clock_safety.value,
        }
    )


def _parse_time(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise LiveStatusDeliveryError("stored live status time is invalid") from exc
    return require_utc_datetime(parsed).astimezone(UTC)


def _advertisement() -> AgentCapabilityAdvertisement:
    return AgentCapabilityAdvertisement(
        agent_software_version="0.2.0",
        supported_contracts=(
            AdvertisedContractSupport(contract_name="live-shadow.status", schema_versions=(1,)),
        ),
    )


__all__ = [
    "LiveCameraStatusReporter",
    "LiveStatusDeliveryError",
    "LiveStatusDeliveryResult",
    "LiveStatusPolicy",
    "LiveStatusTransport",
]
