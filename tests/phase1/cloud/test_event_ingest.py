from __future__ import annotations

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Literal

import pytest
import sqlalchemy as sa

from warehouse_vpc.cloud.agent_auth import (
    AgentRequestAuthenticationError,
    AgentRequestAuthenticator,
    AgentRequestPolicy,
)
from warehouse_vpc.cloud.database import CloudDatabaseConfig, create_cloud_engine
from warehouse_vpc.cloud.event_ingest import EventIngestionError, EventLifecycleIngestionService
from warehouse_vpc.cloud.migrations import upgrade_database
from warehouse_vpc.cloud.repositories import CloudRepositoryStore, RepositoryConflictError
from warehouse_vpc.cloud.schema import (
    agent_device_certificates,
    agent_installations,
    cameras,
    event_lifecycle_events,
    event_lifecycle_receipts,
    idempotency_receipts,
    metadata,
    pairing_challenges,
)
from warehouse_vpc.contracts.catalogue import (
    AdvertisedContractSupport,
    AgentCapabilityAdvertisement,
)
from warehouse_vpc.contracts.envelope import ContractEnvelope, OperationReference
from warehouse_vpc.contracts.errors import ErrorCode
from warehouse_vpc.contracts.scope import AgentInstallationScope, FacilityScope
from warehouse_vpc.contracts.synchronization import EventLifecycle

ORG = "org_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
FAC = "fac_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
OTHER_FAC = "fac_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
AGENT = "agent_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
INSTALLATION = "inst_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
OTHER_INSTALLATION = "inst_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
ADMIN = "usr_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
CAMERA = "cam_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
OTHER_CAMERA = "cam_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
PRINCIPAL = "a" * 64
NOW = datetime(2026, 8, 18, 20, 0, tzinfo=UTC)


def _scope(*, facility_id: str = FAC, installation_id: str = INSTALLATION) -> AgentInstallationScope:
    return AgentInstallationScope(
        organization_id=ORG,
        facility_id=facility_id,
        site_agent_id=AGENT,
        agent_installation_id=installation_id,
    )


def _advertisement() -> AgentCapabilityAdvertisement:
    return AgentCapabilityAdvertisement(
        agent_software_version="1.0.0",
        supported_contracts=(
            AdvertisedContractSupport(contract_name="event.lifecycle", schema_versions=(1,)),
            AdvertisedContractSupport(
                contract_name="event.lifecycle_result", schema_versions=(1,)
            ),
            AdvertisedContractSupport(contract_name="evidence.manifest", schema_versions=(1,)),
            AdvertisedContractSupport(
                contract_name="evidence.upload_completion", schema_versions=(1,)
            ),
        ),
        capabilities=("evidence.recorded-upload",),
    )


def _request(
    *,
    event_id: str = "evt_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    outbox_item_id: str = "outbox_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    message_id: str | None = None,
    camera_id: str = CAMERA,
    transition_version: int = 1,
    lifecycle_status: Literal["OPEN", "RESOLVED", "OBSERVATION_LOST"] = "OPEN",
    scope: AgentInstallationScope | None = None,
    correlation_id: str = "corr_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
) -> ContractEnvelope[EventLifecycle]:
    return ContractEnvelope[EventLifecycle].create(
        contract_name="event.lifecycle",
        schema_version=1,
        message_id=message_id,
        operation=OperationReference(kind="event_lifecycle", identity=outbox_item_id),
        scope=scope or _scope(),
        payload=EventLifecycle(
            correlation_id=correlation_id,
            advertisement=_advertisement(),
            outbox_item_id=outbox_item_id,
            event_id=event_id,
            camera_id=camera_id,
            processing_run_id="run_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            source_asset_id="asset_" + "a" * 64,
            lifecycle_status=lifecycle_status,
            transition_version=transition_version,
            status_at=NOW + timedelta(seconds=transition_version),
            occurred_at=NOW,
        ),
        produced_at=NOW,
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
                sa.insert(metadata.tables["facilities"]),
                [
                    {
                        "organization_id": ORG,
                        "facility_id": FAC,
                        "display_name": "Facility",
                        "time_zone": "America/Toronto",
                    },
                    {
                        "organization_id": ORG,
                        "facility_id": OTHER_FAC,
                        "display_name": "Other Facility",
                        "time_zone": "America/Toronto",
                    },
                ],
            )
            connection.execute(
                sa.insert(metadata.tables["site_agents"]).values(
                    organization_id=ORG,
                    facility_id=FAC,
                    site_agent_id=AGENT,
                    display_name="Agent",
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
            connection.execute(
                sa.insert(cameras),
                [
                    {
                        "camera_id": CAMERA,
                        "organization_id": ORG,
                        "facility_id": FAC,
                        "display_name": "Camera",
                        "time_zone": "America/Toronto",
                    },
                    {
                        "camera_id": OTHER_CAMERA,
                        "organization_id": ORG,
                        "facility_id": OTHER_FAC,
                        "display_name": "Other camera",
                        "time_zone": "America/Toronto",
                    },
                ],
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


def _service(store: CloudRepositoryStore) -> EventLifecycleIngestionService:
    authenticator = AgentRequestAuthenticator(
        store,
        policy=AgentRequestPolicy(
            maximum_age=timedelta(minutes=2), maximum_future_skew=timedelta(seconds=10)
        ),
        now=lambda: NOW,
    )
    return EventLifecycleIngestionService(store, authenticator, now=lambda: NOW)


def _counts(store: CloudRepositoryStore) -> tuple[int, int, int]:
    with store.transaction(FacilityScope(organization_id=ORG, facility_id=FAC)) as transaction:
        return (
            int(transaction._execute(sa.select(sa.func.count()).select_from(event_lifecycle_events)).scalar_one()),
            int(transaction._execute(sa.select(sa.func.count()).select_from(event_lifecycle_receipts)).scalar_one()),
            int(transaction._execute(sa.select(sa.func.count()).select_from(idempotency_receipts)).scalar_one()),
        )


def test_event_ingest_replays_the_durable_acknowledgement_after_a_lost_response(
    store: CloudRepositoryStore,
) -> None:
    service = _service(store)
    first = _request(message_id="msg_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")
    retry = _request(message_id="msg_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb")

    first_response = service.ingest(certificate_principal=PRINCIPAL, request=first)
    retry_response = service.ingest(certificate_principal=PRINCIPAL, request=retry)

    assert first_response.payload.event_id == first.payload.event_id
    assert retry_response.payload.model_dump(exclude={"request_message_id"}) == first_response.payload.model_dump(
        exclude={"request_message_id"}
    )
    assert retry_response.payload.evidence_status == "AWAITING_EVIDENCE"
    assert _counts(store) == (1, 1, 1)


def test_authenticated_receipt_before_service_execution_recovers_on_retry(
    store: CloudRepositoryStore,
) -> None:
    service = _service(store)
    request = _request()

    first_decision = service._authenticator.authenticate(
        certificate_principal=PRINCIPAL, envelope=request
    )
    response = service.ingest(certificate_principal=PRINCIPAL, request=request)

    assert first_decision.should_execute is True
    assert response.payload.status == "ACCEPTED"
    assert _counts(store) == (1, 1, 1)


def test_concurrent_duplicate_delivery_creates_one_effect_and_one_receipt(
    store: CloudRepositoryStore,
) -> None:
    service = _service(store)
    request = _request()
    with ThreadPoolExecutor(max_workers=2) as executor:
        responses = list(
            executor.map(
                lambda _: service.ingest(certificate_principal=PRINCIPAL, request=request), range(2)
            )
        )

    assert {response.payload.outbox_item_id for response in responses} == {
        request.payload.outbox_item_id
    }
    assert _counts(store) == (1, 1, 1)


def test_changed_digest_and_scope_are_rejected_without_a_second_effect(
    store: CloudRepositoryStore,
) -> None:
    service = _service(store)
    first = _request()
    service.ingest(certificate_principal=PRINCIPAL, request=first)

    with pytest.raises(AgentRequestAuthenticationError) as changed_digest:
        service.ingest(
            certificate_principal=PRINCIPAL,
            request=_request(correlation_id="corr_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"),
        )
    assert changed_digest.value.error.code is ErrorCode.REPLAY_DETECTED

    with pytest.raises(AgentRequestAuthenticationError) as changed_scope:
        service.ingest(
            certificate_principal=PRINCIPAL,
            request=_request(scope=_scope(facility_id=OTHER_FAC, installation_id=OTHER_INSTALLATION)),
        )
    assert changed_scope.value.error.code is ErrorCode.FORBIDDEN
    assert _counts(store) == (1, 1, 1)


def test_forward_transition_advances_once_and_backward_transition_rolls_back(
    store: CloudRepositoryStore,
) -> None:
    service = _service(store)
    first = _request()
    service.ingest(certificate_principal=PRINCIPAL, request=first)
    forward = _request(
        outbox_item_id="outbox_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
        message_id="msg_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
        transition_version=2,
        lifecycle_status="RESOLVED",
    )
    response = service.ingest(certificate_principal=PRINCIPAL, request=forward)
    assert response.payload.transition_version == 2
    assert response.payload.lifecycle_status == "RESOLVED"

    with pytest.raises(EventIngestionError, match="transition conflicts"):
        service.ingest(
            certificate_principal=PRINCIPAL,
            request=_request(
                outbox_item_id="outbox_cccccccccccccccccccccccccccccccc",
                message_id="msg_cccccccccccccccccccccccccccccccc",
                transition_version=1,
            ),
        )
    assert _counts(store) == (1, 2, 2)


def test_camera_scope_and_operation_outbox_binding_are_enforced(
    store: CloudRepositoryStore,
) -> None:
    service = _service(store)
    with pytest.raises(EventIngestionError, match="conflicts"):
        service.ingest(certificate_principal=PRINCIPAL, request=_request(camera_id=OTHER_CAMERA))

    request = _request()
    invalid = request.model_copy(
        update={
            "operation": OperationReference(
                kind="event_lifecycle", identity="outbox_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
            )
        }
    )
    with pytest.raises(EventIngestionError, match="request is invalid"):
        service.ingest(certificate_principal=PRINCIPAL, request=invalid)
    assert _counts(store) == (0, 0, 0)


def test_database_guards_reject_receipt_mutation_and_non_forward_event_update(
    store: CloudRepositoryStore,
) -> None:
    service = _service(store)
    request = _request()
    service.ingest(certificate_principal=PRINCIPAL, request=request)

    with pytest.raises(RepositoryConflictError), store.transaction(
        FacilityScope(organization_id=ORG, facility_id=FAC)
    ) as transaction:
        transaction._execute(
            sa.update(event_lifecycle_events)
            .where(event_lifecycle_events.c.event_id == request.payload.event_id)
            .values(transition_version=1)
        )
    with pytest.raises(RepositoryConflictError), store.transaction(
        FacilityScope(organization_id=ORG, facility_id=FAC)
    ) as transaction:
        transaction._execute(
            sa.delete(event_lifecycle_receipts).where(
                event_lifecycle_receipts.c.outbox_item_id == request.payload.outbox_item_id
            )
        )
    with pytest.raises(RepositoryConflictError), store.transaction(
        FacilityScope(organization_id=ORG, facility_id=FAC)
    ) as transaction:
        transaction._execute(
            sa.delete(idempotency_receipts).where(
                idempotency_receipts.c.outbox_item_id == request.payload.outbox_item_id
            )
        )
    assert _counts(store) == (1, 1, 1)
