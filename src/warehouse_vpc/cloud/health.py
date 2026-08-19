"""P1-034 authenticated heartbeat ingestion and server-side health projection."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, Protocol, cast

import sqlalchemy as sa
from sqlalchemy.engine import RowMapping

from warehouse_vpc.cloud.agent_auth import AgentRequestAuthenticator
from warehouse_vpc.cloud.repositories import CloudRepositoryStore, RepositoryConflictError
from warehouse_vpc.cloud.schema import (
    agent_health_current,
    agent_health_transitions,
    agent_installations,
)
from warehouse_vpc.contracts.envelope import ContractEnvelope
from warehouse_vpc.contracts.health import HeartbeatObservation
from warehouse_vpc.contracts.identity import IdentityKind, new_identity, require_identity
from warehouse_vpc.contracts.scope import AgentInstallationScope, FacilityScope
from warehouse_vpc.contracts.timestamps import require_utc_datetime
from warehouse_vpc.contracts.trust import TRUST_CONTRACT_CATALOGUE, validate_envelope_policy

type HealthState = Literal["HEALTHY", "DEGRADED", "STALE", "OFFLINE", "UNPAIRED", "REVOKED"]
type ConfigurationStatus = Literal["NONE", "APPLIED", "REJECTED", "UNAVAILABLE"]
type HealthRow = RowMapping | Mapping[str, Any]

DEFAULT_STALE_AFTER = timedelta(minutes=2)
DEFAULT_OFFLINE_AFTER = timedelta(minutes=5)


class HealthIngestionError(RuntimeError):
    """A heartbeat cannot safely update the cloud health projection."""


@dataclass(frozen=True, slots=True)
class HealthProjectionPolicy:
    """Deployment-configurable server thresholds for a sixty-second heartbeat."""

    stale_after: timedelta = DEFAULT_STALE_AFTER
    offline_after: timedelta = DEFAULT_OFFLINE_AFTER

    def __post_init__(self) -> None:
        if self.stale_after <= timedelta(0) or self.offline_after <= self.stale_after:
            raise ValueError("health thresholds must be positive and offline must follow stale")
        if self.offline_after > timedelta(minutes=5):
            raise ValueError("offline threshold must preserve five-minute disconnect visibility")


@dataclass(frozen=True, slots=True)
class AgentHealthSnapshot:
    """Safe current projection for one scoped agent installation."""

    scope: AgentInstallationScope
    state: HealthState
    last_observation_id: str | None
    last_observation_sequence: int | None
    last_observed_at: datetime | None
    last_received_at: datetime | None
    configuration_status: ConfigurationStatus | None
    reported_snapshot: Mapping[str, Any] | None


@dataclass(frozen=True, slots=True)
class HeartbeatIngestResult:
    """Result of one idempotent cloud heartbeat effect."""

    snapshot: AgentHealthSnapshot
    accepted_new_snapshot: bool
    shadow_version: int


class DeviceShadowStore(Protocol):
    """Narrow AWS-specific current-snapshot boundary; never a domain model."""

    def update_reported(self, *, thing_name: str, reported: Mapping[str, Any]) -> int:
        """Replace the bounded reported health document and return its Shadow version."""


class AwsIotDeviceShadowStore:
    """Production adapter for AWS IoT Device Shadow's reported document."""

    def __init__(self, client: Any) -> None:
        self._client = client

    def update_reported(self, *, thing_name: str, reported: Mapping[str, Any]) -> int:
        try:
            response = self._client.update_thing_shadow(
                thingName=thing_name,
                payload=json.dumps(
                    {"state": {"reported": reported}}, separators=(",", ":"), sort_keys=True
                ).encode("utf-8"),
            )
            body = response["payload"].read()
            document = json.loads(body.decode("utf-8"))
            version = document.get("version")
            if isinstance(version, bool) or not isinstance(version, int) or version <= 0:
                raise ValueError("AWS IoT Shadow response omitted a positive version")
            return version
        except Exception as exc:  # provider detail must not cross the feature boundary
            raise HealthIngestionError("agent health shadow is unavailable") from exc


class AgentHealthService:
    """Commit one authenticated heartbeat effect, then synchronize its Shadow cache.

    PostgreSQL is the durable projection authority.  Its one monotonic current
    row is the feature-owned effect: retries re-run the same idempotent compare
    and re-synchronize the latest accepted snapshot without adding history.
    """

    def __init__(
        self,
        store: CloudRepositoryStore,
        authenticator: AgentRequestAuthenticator,
        shadow_store: DeviceShadowStore,
        *,
        policy: HealthProjectionPolicy | None = None,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._store = store
        self._authenticator = authenticator
        self._shadow_store = shadow_store
        self._policy = policy or HealthProjectionPolicy()
        self._now = now or (lambda: datetime.now(UTC))

    def ingest(
        self,
        *,
        certificate_principal: str,
        request: ContractEnvelope[HeartbeatObservation],
        mqtt_topic: str | None = None,
    ) -> HeartbeatIngestResult:
        """Authenticate and apply a heartbeat without allowing it to move time backward."""

        self._validate(request)
        decision = self._authenticator.authenticate(
            certificate_principal=certificate_principal,
            envelope=request,
            mqtt_topic=mqtt_topic,
            record_replay_receipt=False,
        )
        received_at = require_utc_datetime(self._now())
        try:
            snapshot, accepted_new = self._persist(decision.scope, request, received_at)
        except RepositoryConflictError as exc:
            raise HealthIngestionError("agent health conflicts") from exc
        shadow_version = self._sync_shadow(snapshot)
        return HeartbeatIngestResult(snapshot, accepted_new, shadow_version)

    def current_health(
        self,
        *,
        scope: FacilityScope,
        agent_installation_id: str,
        now: datetime | None = None,
    ) -> AgentHealthSnapshot:
        """Return a scoped, current server-time-derived state without a telemetry scan."""

        evaluated_at = require_utc_datetime(now or self._now())
        with self._store.transaction(scope) as transaction:
            return self.current_health_in_transaction(
                transaction, scope=scope, agent_installation_id=agent_installation_id, now=evaluated_at
            )

    def current_health_in_transaction(
        self,
        transaction: Any,
        *,
        scope: FacilityScope,
        agent_installation_id: str,
        now: datetime | None = None,
    ) -> AgentHealthSnapshot:
        """Project one current state in a caller-owned scoped transaction."""

        evaluated_at = require_utc_datetime(now or self._now())
        transaction._execute(
            sa.text("SELECT pg_advisory_xact_lock(hashtext(:installation_id))").bindparams(
                installation_id=agent_installation_id
            )
        )
        row: HealthRow | None = (
            transaction._execute(
                sa.select(
                    agent_installations.c.organization_id.label("installation_organization_id"),
                    agent_installations.c.facility_id.label("installation_facility_id"),
                    agent_installations.c.site_agent_id.label("installation_site_agent_id"),
                    agent_installations.c.agent_installation_id.label("installation_id"),
                    agent_installations.c.pairing_state,
                    agent_health_current,
                )
                .select_from(
                    agent_installations.outerjoin(
                        agent_health_current,
                        agent_installations.c.agent_installation_id == agent_health_current.c.agent_installation_id,
                    )
                )
                .where(
                    agent_installations.c.agent_installation_id == agent_installation_id,
                    agent_installations.c.organization_id == scope.organization_id,
                    agent_installations.c.facility_id == scope.facility_id,
                )
                .with_for_update(of=agent_installations)
            )
            .mappings()
            .one_or_none()
        )
        if row is None:
            raise HealthIngestionError("agent health is unavailable")
        installation_scope = _scope_from_row(row)
        if row["last_observation_id"] is None:
            return AgentHealthSnapshot(
                scope=installation_scope, state=_state_without_snapshot(str(row["pairing_state"])),
                last_observation_id=None, last_observation_sequence=None, last_observed_at=None,
                last_received_at=None, configuration_status=None, reported_snapshot=None,
            )
        state = _project_state(row, str(row["pairing_state"]), evaluated_at, self._policy)
        if state != row["health_state"]:
            self._record_state_transition(
                transaction, installation_scope,
                previous_state=cast(HealthState, str(row["health_state"])), current_state=state,
                observation_id=str(row["last_observation_id"]), occurred_at=evaluated_at,
            )
            transaction._execute(
                sa.update(agent_health_current)
                .where(agent_health_current.c.agent_installation_id == agent_installation_id)
                .values(health_state=state, updated_at=sa.func.clock_timestamp())
            )
            row = dict(row)
            row["health_state"] = state
        return _snapshot_from_row(installation_scope, row)

    def _persist(
        self,
        scope: AgentInstallationScope,
        request: ContractEnvelope[HeartbeatObservation],
        received_at: datetime,
    ) -> tuple[AgentHealthSnapshot, bool]:
        payload = request.payload
        require_identity(request.operation.identity, IdentityKind.OPERATION)
        with self._store.transaction(
            FacilityScope(organization_id=scope.organization_id, facility_id=scope.facility_id)
        ) as transaction:
            transaction._execute(
                sa.text("SELECT pg_advisory_xact_lock(hashtext(:installation_id))").bindparams(
                    installation_id=scope.agent_installation_id
                )
            )
            current = self._current_locked(transaction, scope)
            if (
                current is not None
                and str(current["last_observation_id"]) == payload.observation_id
            ):
                if str(current["last_payload_digest"]) != request.payload_digest:
                    raise HealthIngestionError("agent health conflicts")
                return _snapshot_from_row(scope, current), False
            if current is not None and not _is_newer(payload, current):
                return _snapshot_from_row(scope, current), False

            prior_state = (
                None if current is None else cast(HealthState, str(current["health_state"]))
            )
            prior_configuration = None if current is None else str(current["configuration_status"])
            snapshot = payload.model_dump(mode="json")
            state = _project_payload_state(payload, received_at, self._policy)
            values = {
                "organization_id": scope.organization_id,
                "facility_id": scope.facility_id,
                "site_agent_id": scope.site_agent_id,
                "last_observation_id": payload.observation_id,
                "last_observation_sequence": payload.observation_sequence,
                "last_payload_digest": request.payload_digest,
                "last_observed_at": payload.observed_at,
                "last_received_at": received_at,
                "reported_snapshot": snapshot,
                "configuration_status": payload.facts.configuration_status,
                "health_state": state,
                # A newer observation must be synchronized as a new Shadow
                # revision; retaining the previous completion time would also
                # violate the database's ordering invariant.
                "shadow_version": None,
                "shadow_synced_at": None,
                "updated_at": sa.func.clock_timestamp(),
            }
            if current is None:
                transaction._execute(
                    sa.insert(agent_health_current).values(
                        agent_installation_id=scope.agent_installation_id, **values
                    )
                )
            else:
                transaction._execute(
                    sa.update(agent_health_current)
                    .where(
                        agent_health_current.c.agent_installation_id == scope.agent_installation_id
                    )
                    .values(**values)
                )
            if prior_state != state:
                self._record_state_transition(
                    transaction,
                    scope,
                    previous_state=prior_state,
                    current_state=state,
                    observation_id=payload.observation_id,
                    occurred_at=received_at,
                )
            if (
                payload.facts.configuration_status == "REJECTED"
                and prior_configuration != "REJECTED"
            ):
                self._record_configuration_transition(
                    transaction,
                    scope,
                    "CONFIGURATION_REJECTED",
                    payload.observation_id,
                    received_at,
                )
            elif (
                prior_configuration == "REJECTED"
                and payload.facts.configuration_status != "REJECTED"
            ):
                self._record_configuration_transition(
                    transaction,
                    scope,
                    "CONFIGURATION_RECOVERED",
                    payload.observation_id,
                    received_at,
                )
            return AgentHealthSnapshot(
                scope=scope,
                state=state,
                last_observation_id=payload.observation_id,
                last_observation_sequence=payload.observation_sequence,
                last_observed_at=payload.observed_at,
                last_received_at=received_at,
                configuration_status=payload.facts.configuration_status,
                reported_snapshot=snapshot,
            ), True

    @staticmethod
    def _current_locked(transaction: Any, scope: AgentInstallationScope) -> HealthRow | None:
        result = (
            transaction._execute(
                sa.select(agent_health_current)
                .where(agent_health_current.c.agent_installation_id == scope.agent_installation_id)
                .with_for_update()
            )
            .mappings()
            .one_or_none()
        )
        return cast(HealthRow | None, result)

    @staticmethod
    def _record_state_transition(
        transaction: Any,
        scope: AgentInstallationScope,
        *,
        previous_state: HealthState | None,
        current_state: HealthState,
        observation_id: str | None,
        occurred_at: datetime,
    ) -> None:
        transaction._execute(
            sa.insert(agent_health_transitions).values(
                transition_id=new_identity(IdentityKind.OPERATION),
                organization_id=scope.organization_id,
                facility_id=scope.facility_id,
                site_agent_id=scope.site_agent_id,
                agent_installation_id=scope.agent_installation_id,
                transition_kind="STATE",
                previous_state=previous_state,
                current_state=current_state,
                observation_id=observation_id,
                occurred_at=occurred_at,
            )
        )

    @staticmethod
    def _record_configuration_transition(
        transaction: Any,
        scope: AgentInstallationScope,
        kind: Literal["CONFIGURATION_REJECTED", "CONFIGURATION_RECOVERED"],
        observation_id: str,
        occurred_at: datetime,
    ) -> None:
        transaction._execute(
            sa.insert(agent_health_transitions).values(
                transition_id=new_identity(IdentityKind.OPERATION),
                organization_id=scope.organization_id,
                facility_id=scope.facility_id,
                site_agent_id=scope.site_agent_id,
                agent_installation_id=scope.agent_installation_id,
                transition_kind=kind,
                observation_id=observation_id,
                occurred_at=occurred_at,
            )
        )

    def _sync_shadow(self, snapshot: AgentHealthSnapshot) -> int:
        if snapshot.reported_snapshot is None or snapshot.last_received_at is None:
            raise HealthIngestionError("agent health snapshot is unavailable")
        reported = {
            "schema_version": 1,
            "health": snapshot.reported_snapshot,
            "last_received_at": snapshot.last_received_at.isoformat().replace("+00:00", "Z"),
        }
        version = self._shadow_store.update_reported(
            thing_name=snapshot.scope.agent_installation_id,
            reported=reported,
        )
        synced_at = require_utc_datetime(self._now())
        with self._store.transaction(
            FacilityScope(
                organization_id=snapshot.scope.organization_id,
                facility_id=snapshot.scope.facility_id,
            )
        ) as transaction:
            transaction._execute(
                sa.update(agent_health_current)
                .where(
                    agent_health_current.c.agent_installation_id
                    == snapshot.scope.agent_installation_id,
                    agent_health_current.c.last_observation_id == snapshot.last_observation_id,
                )
                .values(
                    shadow_version=version,
                    shadow_synced_at=synced_at,
                    updated_at=sa.func.clock_timestamp(),
                )
            )
        return version

    @staticmethod
    def _validate(request: ContractEnvelope[HeartbeatObservation]) -> None:
        if not isinstance(request.payload, HeartbeatObservation):
            raise TypeError("agent health ingestion requires its typed request")
        definition = TRUST_CONTRACT_CATALOGUE.definition("health.heartbeat")
        if definition is None:
            raise HealthIngestionError("agent health contract is not registered")
        try:
            validate_envelope_policy(
                request,
                definition,
                expected_direction=definition.direction,
                expected_payload_type=HeartbeatObservation,
            )
            if (
                require_identity(request.operation.identity, IdentityKind.OPERATION)
                != request.operation.identity
            ):
                raise ValueError("heartbeat operation identity is invalid")
        except (TypeError, ValueError) as exc:
            raise HealthIngestionError("agent health request is invalid") from exc


def _scope_from_row(row: HealthRow) -> AgentInstallationScope:
    return AgentInstallationScope(
        organization_id=str(row.get("organization_id") or row["installation_organization_id"]),
        facility_id=str(row.get("facility_id") or row["installation_facility_id"]),
        site_agent_id=str(row.get("site_agent_id") or row["installation_site_agent_id"]),
        agent_installation_id=str(row.get("agent_installation_id") or row["installation_id"]),
    )


def _is_newer(payload: HeartbeatObservation, current: HealthRow) -> bool:
    return (
        payload.observation_sequence > int(current["last_observation_sequence"])
        and payload.observed_at >= current["last_observed_at"]
    )


def _project_payload_state(
    payload: HeartbeatObservation, received_at: datetime, policy: HealthProjectionPolicy
) -> HealthState:
    return _project_facts(
        payload.facts.model_dump(mode="json"), payload.observed_at, received_at, policy
    )


def _project_state(
    row: HealthRow, pairing_state: str, now: datetime, policy: HealthProjectionPolicy
) -> HealthState:
    if pairing_state == "REVOKED":
        return "REVOKED"
    if pairing_state != "PAIRED":
        return "UNPAIRED"
    return _project_facts(
        cast(Mapping[str, Any], row["reported_snapshot"])["facts"],
        row["last_observed_at"],
        now,
        policy,
    )


def _project_facts(
    facts: Mapping[str, Any], observed_at: datetime, now: datetime, policy: HealthProjectionPolicy
) -> HealthState:
    age = now - observed_at
    if age >= policy.offline_after:
        return "OFFLINE"
    if age >= policy.stale_after:
        return "STALE"
    accelerator = cast(Mapping[str, Any], facts["accelerator"])
    if (
        facts["process_state"] != "RUNNING"
        or facts["configuration_status"] in {"REJECTED", "UNAVAILABLE"}
        or not bool(accelerator["execution_available"])
        or bool(facts["issue_codes"])
    ):
        return "DEGRADED"
    return "HEALTHY"


def _state_without_snapshot(pairing_state: str) -> HealthState:
    if pairing_state == "REVOKED":
        return "REVOKED"
    if pairing_state != "PAIRED":
        return "UNPAIRED"
    return "OFFLINE"


def _snapshot_from_row(scope: AgentInstallationScope, row: HealthRow) -> AgentHealthSnapshot:
    return AgentHealthSnapshot(
        scope=scope,
        state=cast(HealthState, str(row["health_state"])),
        last_observation_id=str(row["last_observation_id"]),
        last_observation_sequence=int(row["last_observation_sequence"]),
        last_observed_at=cast(datetime, row["last_observed_at"]),
        last_received_at=cast(datetime, row["last_received_at"]),
        configuration_status=cast(ConfigurationStatus, str(row["configuration_status"])),
        reported_snapshot=cast(Mapping[str, Any], row["reported_snapshot"]),
    )


__all__ = [
    "DEFAULT_OFFLINE_AFTER",
    "DEFAULT_STALE_AFTER",
    "AgentHealthService",
    "AgentHealthSnapshot",
    "AwsIotDeviceShadowStore",
    "DeviceShadowStore",
    "HealthIngestionError",
    "HealthProjectionPolicy",
    "HeartbeatIngestResult",
]
