"""P1-034 cloud heartbeat ingestion and current-health projection."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import sqlalchemy as sa

from warehouse_vpc.cloud.agent_auth import AgentRequestAuthenticator, AgentRequestPolicy
from warehouse_vpc.cloud.agent_ingress import AwsIotHeartbeatIngress
from warehouse_vpc.cloud.auth import AuthenticatedHumanSession
from warehouse_vpc.cloud.authorization import AuthorizationDeniedError
from warehouse_vpc.cloud.database import CloudDatabaseConfig, create_cloud_engine
from warehouse_vpc.cloud.health import (
    AgentHealthService,
    HealthIngestionError,
    HealthProjectionPolicy,
)
from warehouse_vpc.cloud.health_diagnostics import PlatformHealthService
from warehouse_vpc.cloud.migrations import upgrade_database
from warehouse_vpc.cloud.repositories import CloudRepositoryStore
from warehouse_vpc.cloud.schema import (
    agent_device_certificates,
    agent_health_current,
    agent_health_transitions,
    agent_installations,
    agent_request_receipts,
    audit_records,
    metadata,
    pairing_challenges,
)
from warehouse_vpc.contracts.catalogue import (
    AdvertisedContractSupport,
    AgentCapabilityAdvertisement,
)
from warehouse_vpc.contracts.envelope import ContractEnvelope, OperationReference
from warehouse_vpc.contracts.health import (
    HeartbeatAccelerator,
    HeartbeatFacts,
    HeartbeatObservation,
)
from warehouse_vpc.contracts.scope import AgentInstallationScope, FacilityScope

ORG = "org_" + "a" * 32
FAC = "fac_" + "a" * 32
AGENT = "agent_" + "a" * 32
INSTALLATION = "inst_" + "a" * 32
ADMIN = "usr_" + "a" * 32
PRINCIPAL = "a" * 64
NOW = datetime(2026, 8, 19, 20, 0, tzinfo=UTC)


class _Shadow:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def update_reported(self, *, thing_name: str, reported: Mapping[str, Any]) -> int:
        if self.fail:
            raise HealthIngestionError("synthetic shadow outage")
        self.calls.append((thing_name, dict(reported)))
        return len(self.calls)


def _scope() -> AgentInstallationScope:
    return AgentInstallationScope(
        organization_id=ORG,
        facility_id=FAC,
        site_agent_id=AGENT,
        agent_installation_id=INSTALLATION,
    )


def _advertisement() -> AgentCapabilityAdvertisement:
    return AgentCapabilityAdvertisement(
        agent_software_version="1.0.0",
        supported_contracts=(
            AdvertisedContractSupport(contract_name="health.heartbeat", schema_versions=(2, 1)),
        ),
    )


def _request(
    *,
    sequence: int,
    now: datetime,
    observed_at: datetime | None = None,
    configuration_status: str = "NONE",
    process_state: str = "RUNNING",
    outbox_pending_count: int = 0,
    outbox_quarantine_count: int | None = None,
    last_successful_sync_at: datetime | None = None,
) -> ContractEnvelope[HeartbeatObservation]:
    token = f"{sequence:032x}"
    schema_version = 2 if outbox_quarantine_count is not None or last_successful_sync_at is not None else 1
    return ContractEnvelope[HeartbeatObservation].create(
        contract_name="health.heartbeat",
        schema_version=schema_version,
        message_id=f"msg_{token}",
        operation=OperationReference(kind="heartbeat", identity=f"op_{token}"),
        scope=_scope(),
        produced_at=now,
        payload=HeartbeatObservation(
            correlation_id="corr_" + token,
            advertisement=_advertisement(),
            observation_id=f"msg_{token}",
            observation_sequence=sequence,
            observed_at=observed_at or now,
            facts=HeartbeatFacts(
                configuration_status=configuration_status,  # type: ignore[arg-type]
                outbox_pending_count=outbox_pending_count,
                outbox_quarantine_count=outbox_quarantine_count,
                last_successful_sync_at=last_successful_sync_at,
                disk_free_bytes=900,
                disk_total_bytes=1_000,
                process_state=process_state,  # type: ignore[arg-type]
                accelerator=HeartbeatAccelerator(configured_device="MPS", execution_available=True),
            ),
        ),
    )


@pytest.fixture()
def store(isolated_cloud_database_url: str) -> Iterator[CloudRepositoryStore]:
    database = CloudDatabaseConfig(database_url=isolated_cloud_database_url)
    upgrade_database(database)
    engine = create_cloud_engine(database)
    try:
        with engine.begin() as connection:
            connection.execute(
                sa.insert(metadata.tables["organizations"]).values(
                    organization_id=ORG, display_name="Tenant"
                )
            )
            connection.execute(
                sa.insert(metadata.tables["users"]).values(
                    user_id=ADMIN,
                    identity_provider_issuer="https://identity.example.test",
                    identity_provider_subject="admin",
                )
            )
            connection.execute(
                sa.insert(metadata.tables["organization_memberships"]).values(
                    organization_id=ORG, user_id=ADMIN, status="ACTIVE"
                )
            )
            connection.execute(
                sa.insert(metadata.tables["organization_role_assignments"]).values(
                    organization_id=ORG, user_id=ADMIN, role="ORGANIZATION_ADMINISTRATOR"
                )
            )
            connection.execute(
                sa.insert(metadata.tables["facilities"]).values(
                    organization_id=ORG,
                    facility_id=FAC,
                    display_name="Facility",
                    time_zone="America/Toronto",
                )
            )
            connection.execute(
                sa.insert(metadata.tables["site_agents"]).values(
                    organization_id=ORG, facility_id=FAC, site_agent_id=AGENT, display_name="Agent"
                )
            )
            connection.execute(
                sa.insert(agent_installations).values(
                    agent_installation_id=INSTALLATION,
                    organization_id=ORG,
                    facility_id=FAC,
                    site_agent_id=AGENT,
                    pairing_state="PAIRED",
                )
            )
            certificate_arn = f"arn:aws:iot:us-east-1:123456789012:cert/{PRINCIPAL}"
            connection.execute(
                sa.insert(pairing_challenges).values(
                    challenge_digest="a" * 64,
                    organization_id=ORG,
                    facility_id=FAC,
                    site_agent_id=AGENT,
                    created_by_user_id=ADMIN,
                    status="CONFIRMED",
                    expires_at=NOW + timedelta(minutes=15),
                    agent_installation_id=INSTALLATION,
                    certificate_signing_request="csr",
                    confirmation_expires_at=NOW + timedelta(minutes=15),
                    device_certificate="certificate",
                    control_endpoint="edge.iot.example.test",
                    certificate_principal=PRINCIPAL,
                    certificate_arn=certificate_arn,
                    transport_state="ISSUED",
                    created_at=NOW - timedelta(minutes=1),
                    updated_at=NOW - timedelta(minutes=1),
                )
            )
            connection.execute(
                sa.insert(agent_device_certificates).values(
                    certificate_principal=PRINCIPAL,
                    certificate_arn=certificate_arn,
                    agent_installation_id=INSTALLATION,
                    status="ACTIVE",
                )
            )
        cloud_store = CloudRepositoryStore(database)
        yield cloud_store
        cloud_store.close()
    finally:
        engine.dispose()


def _service(
    store: CloudRepositoryStore, clock: list[datetime], shadow: _Shadow
) -> AgentHealthService:
    return AgentHealthService(
        store,
        AgentRequestAuthenticator(
            store,
            policy=AgentRequestPolicy(
                maximum_age=timedelta(minutes=2), maximum_future_skew=timedelta(seconds=10)
            ),
            now=lambda: clock[0],
        ),
        shadow,
        policy=HealthProjectionPolicy(
            stale_after=timedelta(minutes=2), offline_after=timedelta(minutes=5)
        ),
        now=lambda: clock[0],
    )


def _session(user_id: str = ADMIN) -> AuthenticatedHumanSession:
    return AuthenticatedHumanSession(
        user_id=user_id,
        issued_at=NOW - timedelta(minutes=1),
        expires_at=NOW + timedelta(minutes=14),
        authenticated_at=NOW - timedelta(hours=1),
    )


def _transition_count(store: CloudRepositoryStore) -> int:
    with store.transaction(FacilityScope(organization_id=ORG, facility_id=FAC)) as transaction:
        return int(
            transaction._execute(
                sa.select(sa.func.count()).select_from(agent_health_transitions)
            ).scalar_one()
        )


def test_routine_health_updates_one_current_snapshot_without_transition_history(
    store: CloudRepositoryStore,
) -> None:
    clock = [NOW]
    shadow = _Shadow()
    service = _service(store, clock, shadow)
    first = service.ingest(
        certificate_principal=PRINCIPAL, request=_request(sequence=1, now=clock[0])
    )
    clock[0] += timedelta(seconds=60)
    second = service.ingest(
        certificate_principal=PRINCIPAL, request=_request(sequence=2, now=clock[0])
    )

    assert first.snapshot.state == second.snapshot.state == "HEALTHY"
    assert first.accepted_new_snapshot is second.accepted_new_snapshot is True
    assert _transition_count(store) == 1
    with store.transaction(FacilityScope(organization_id=ORG, facility_id=FAC)) as transaction:
        assert (
            int(
                transaction._execute(
                    sa.select(sa.func.count()).select_from(agent_health_current)
                ).scalar_one()
            )
            == 1
        )
        assert (
            int(
                transaction._execute(
                    sa.select(sa.func.count()).select_from(agent_request_receipts)
                ).scalar_one()
            )
            == 0
        )
    assert [call[0] for call in shadow.calls] == [INSTALLATION, INSTALLATION]


def test_late_heartbeat_cannot_move_last_seen_backward(store: CloudRepositoryStore) -> None:
    clock = [NOW]
    service = _service(store, clock, _Shadow())
    service.ingest(certificate_principal=PRINCIPAL, request=_request(sequence=2, now=clock[0]))
    clock[0] += timedelta(seconds=30)
    late = service.ingest(
        certificate_principal=PRINCIPAL,
        request=_request(sequence=1, now=clock[0]),
    )

    assert late.accepted_new_snapshot is False
    assert late.snapshot.last_observation_sequence == 2
    assert late.snapshot.last_observed_at == NOW
    assert _transition_count(store) == 1


def test_fresh_delivery_metadata_accepts_a_delayed_retained_observation(
    store: CloudRepositoryStore,
) -> None:
    clock = [NOW + timedelta(minutes=10)]
    service = _service(store, clock, _Shadow())

    result = service.ingest(
        certificate_principal=PRINCIPAL,
        request=_request(sequence=1, now=clock[0], observed_at=NOW),
    )

    assert result.accepted_new_snapshot is True
    assert result.snapshot.last_observed_at == NOW
    assert result.snapshot.state == "OFFLINE"


def test_concurrent_duplicate_heartbeat_creates_one_current_effect(
    store: CloudRepositoryStore,
) -> None:
    clock = [NOW]
    shadow = _Shadow()
    service = _service(store, clock, shadow)
    request = _request(sequence=1, now=clock[0])

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(
            executor.map(
                lambda _: service.ingest(certificate_principal=PRINCIPAL, request=request), range(2)
            )
        )

    assert sum(result.accepted_new_snapshot for result in results) == 1
    assert _transition_count(store) == 1
    with store.transaction(FacilityScope(organization_id=ORG, facility_id=FAC)) as transaction:
        assert (
            int(
                transaction._execute(
                    sa.select(sa.func.count()).select_from(agent_health_current)
                ).scalar_one()
            )
            == 1
        )


def test_server_time_projects_stale_offline_and_revoked_once(store: CloudRepositoryStore) -> None:
    clock = [NOW]
    service = _service(store, clock, _Shadow())
    service.ingest(certificate_principal=PRINCIPAL, request=_request(sequence=1, now=clock[0]))
    scope = FacilityScope(organization_id=ORG, facility_id=FAC)

    assert (
        service.current_health(
            scope=scope, agent_installation_id=INSTALLATION, now=NOW + timedelta(minutes=2)
        ).state
        == "STALE"
    )
    assert (
        service.current_health(
            scope=scope, agent_installation_id=INSTALLATION, now=NOW + timedelta(minutes=5)
        ).state
        == "OFFLINE"
    )
    with store.transaction(scope) as transaction:
        transaction._execute(
            sa.update(agent_installations)
            .where(agent_installations.c.agent_installation_id == INSTALLATION)
            .values(pairing_state="REVOKED")
        )
    assert (
        service.current_health(
            scope=scope, agent_installation_id=INSTALLATION, now=NOW + timedelta(minutes=5)
        ).state
        == "REVOKED"
    )
    assert _transition_count(store) == 4


def test_configuration_rejection_and_recovery_are_each_persisted_once(
    store: CloudRepositoryStore,
) -> None:
    clock = [NOW]
    service = _service(store, clock, _Shadow())
    service.ingest(
        certificate_principal=PRINCIPAL,
        request=_request(sequence=1, now=clock[0], configuration_status="REJECTED"),
    )
    clock[0] += timedelta(seconds=60)
    service.ingest(certificate_principal=PRINCIPAL, request=_request(sequence=2, now=clock[0]))

    with store.transaction(FacilityScope(organization_id=ORG, facility_id=FAC)) as transaction:
        kinds = (
            transaction._execute(
                sa.select(agent_health_transitions.c.transition_kind).order_by(
                    agent_health_transitions.c.created_at
                )
            )
            .scalars()
            .all()
        )
    assert kinds == ["STATE", "CONFIGURATION_REJECTED", "STATE", "CONFIGURATION_RECOVERED"]


def test_shadow_failure_keeps_one_retryable_current_effect(store: CloudRepositoryStore) -> None:
    clock = [NOW]
    failing_shadow = _Shadow(fail=True)
    service = _service(store, clock, failing_shadow)
    request = _request(sequence=1, now=clock[0])

    with pytest.raises(HealthIngestionError, match="synthetic shadow outage"):
        service.ingest(certificate_principal=PRINCIPAL, request=request)
    recovered_shadow = _Shadow()
    recovered = _service(store, clock, recovered_shadow).ingest(
        certificate_principal=PRINCIPAL, request=request
    )

    assert recovered.accepted_new_snapshot is False
    assert recovered.shadow_version == 1
    assert _transition_count(store) == 1


def test_health_diagnostics_are_current_scoped_audited_and_do_not_claim_camera_health(
    store: CloudRepositoryStore,
) -> None:
    clock = [NOW]
    health = _service(store, clock, _Shadow())
    health.ingest(
        certificate_principal=PRINCIPAL,
        request=_request(
            sequence=1,
            now=clock[0],
            outbox_pending_count=3,
            outbox_quarantine_count=1,
            last_successful_sync_at=NOW - timedelta(seconds=30),
        ),
    )

    diagnostics = PlatformHealthService(store, health).get(
        session=_session(), scope=FacilityScope(organization_id=ORG, facility_id=FAC),
        agent_installation_id=INSTALLATION,
    )

    assert diagnostics.health.state == "HEALTHY"
    assert diagnostics.outbox.pending_count == 3
    assert diagnostics.outbox.quarantine_count == 1
    assert diagnostics.outbox.last_successful_sync_at == NOW - timedelta(seconds=30)
    assert diagnostics.configuration.reported_status == "NONE"
    assert not hasattr(diagnostics, "camera_health")
    with store.transaction(FacilityScope(organization_id=ORG, facility_id=FAC)) as transaction:
        rows = transaction._execute(
            sa.select(audit_records.c.action, audit_records.c.resource_id)
        ).all()
    assert [(str(row[0]), str(row[1])) for row in rows] == [("health.read", INSTALLATION)]


def test_health_diagnostics_denies_a_user_without_current_scope_authority(
    store: CloudRepositoryStore,
) -> None:
    service = PlatformHealthService(store, _service(store, [NOW], _Shadow()))

    with pytest.raises(AuthorizationDeniedError):
        service.get(
            session=_session("usr_" + "b" * 32),
            scope=FacilityScope(organization_id=ORG, facility_id=FAC),
            agent_installation_id=INSTALLATION,
        )


def test_iot_rule_heartbeat_handler_accepts_only_broker_scoped_contract(
    store: CloudRepositoryStore,
) -> None:
    clock = [NOW]
    request = _request(sequence=1, now=clock[0])
    result = AwsIotHeartbeatIngress(_service(store, clock, _Shadow())).handle(
        {
            **request.model_dump(mode="json"),
            "certificate_principal": PRINCIPAL,
            "mqtt_topic": f"warehouse-vpc/v1/{INSTALLATION}/requests",
        }
    )

    assert result.accepted is True
    assert result.should_execute is True
    assert result.error is None
