from __future__ import annotations

import base64
import hashlib
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, cast

import pytest
import sqlalchemy as sa
from botocore.client import BaseClient  # type: ignore[import-untyped]

from warehouse_vpc.cloud.agent_auth import (
    AgentRequestAuthenticationError,
    AgentRequestAuthenticator,
    AgentRequestPolicy,
)
from warehouse_vpc.cloud.database import CloudDatabaseConfig, create_cloud_engine
from warehouse_vpc.cloud.event_ingest import EventIngestionError, EventLifecycleIngestionService
from warehouse_vpc.cloud.evidence_delivery import (
    EvidenceDeliveryError,
    EvidenceObjectDeliveryService,
)
from warehouse_vpc.cloud.migrations import upgrade_database
from warehouse_vpc.cloud.object_store import ObjectStoreConfig, S3EvidenceObjectStore
from warehouse_vpc.cloud.repositories import CloudRepositoryStore, RepositoryConflictError
from warehouse_vpc.cloud.schema import (
    agent_device_certificates,
    agent_installations,
    cameras,
    event_lifecycle_events,
    event_lifecycle_receipts,
    evidence_delivery_receipts,
    evidence_manifests,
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
from warehouse_vpc.contracts.synchronization import (
    EventLifecycle,
    EvidenceCaptureStatus,
    EvidenceManifest,
    EvidenceObjectKind,
    EvidenceUploadCompletion,
)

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
KMS_ARN = "arn:aws:kms:us-east-1:123456789012:key/aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
EVIDENCE_BYTES = b"P1-031 synthetic triggered evidence"
EVIDENCE_SHA256 = hashlib.sha256(EVIDENCE_BYTES).hexdigest()
EVIDENCE_CHECKSUM = base64.b64encode(hashlib.sha256(EVIDENCE_BYTES).digest()).decode("ascii")


class _EvidenceObjectClient:
    def __init__(self) -> None:
        self.grant_count = 0
        self.head_response: dict[str, Any] | None = None

    def generate_presigned_url(self, _method: str, **_kwargs: Any) -> str:
        self.grant_count += 1
        return f"https://synthetic.example.test/evidence?signature=withheld-{self.grant_count}"

    def head_object(self, **_kwargs: Any) -> dict[str, Any]:
        if self.head_response is None:
            from botocore.exceptions import ClientError  # type: ignore[import-untyped]

            raise ClientError(
                {"Error": {"Code": "NoSuchKey"}, "ResponseMetadata": {"HTTPStatusCode": 404}},
                "HeadObject",
            )
        return self.head_response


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


def _delivery_service(
    store: CloudRepositoryStore, client: _EvidenceObjectClient
) -> EvidenceObjectDeliveryService:
    authenticator = AgentRequestAuthenticator(
        store,
        policy=AgentRequestPolicy(
            maximum_age=timedelta(minutes=2), maximum_future_skew=timedelta(seconds=10)
        ),
        now=lambda: NOW,
    )
    objects = S3EvidenceObjectStore(
        ObjectStoreConfig(
            bucket="wvpc-synthetic-evidence",
            region="us-east-1",
            kms_key_arn=KMS_ARN,
            endpoint_url="http://127.0.0.1:5000",
        ),
        client=cast(BaseClient, client),
        now=lambda: NOW,
    )
    return EvidenceObjectDeliveryService(store, authenticator, objects, now=lambda: NOW)


def _manifest_request(
    *,
    evidence_id: str = "evd_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    outbox_item_id: str = "outbox_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
    camera_id: str = CAMERA,
    scope: AgentInstallationScope | None = None,
) -> ContractEnvelope[EvidenceManifest]:
    return ContractEnvelope[EvidenceManifest].create(
        contract_name="evidence.manifest",
        schema_version=1,
        operation=OperationReference(kind="evidence_manifest", identity=outbox_item_id),
        scope=scope or _scope(),
        payload=EvidenceManifest(
            correlation_id="corr_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
            advertisement=_advertisement(),
            outbox_item_id=outbox_item_id,
            evidence_id=evidence_id,
            event_id="evt_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            camera_id=camera_id,
            processing_run_id="run_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            source_asset_id="asset_" + "a" * 64,
            artifact_version=1,
            object_kind=EvidenceObjectKind.EVENT_CLIP,
            media_type="video/mp4",
            byte_size=len(EVIDENCE_BYTES),
            sha256=EVIDENCE_SHA256,
            capture_status=EvidenceCaptureStatus.COMPLETE,
            capture_end_reason="POLICY_COMPLETE",
            media_started_at=NOW - timedelta(seconds=5),
            media_ended_at=NOW,
        ),
        produced_at=NOW,
    )


def _completion_request(
    *,
    evidence_id: str = "evd_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    outbox_item_id: str = "outbox_cccccccccccccccccccccccccccccccc",
    scope: AgentInstallationScope | None = None,
) -> ContractEnvelope[EvidenceUploadCompletion]:
    return ContractEnvelope[EvidenceUploadCompletion].create(
        contract_name="evidence.upload_completion",
        schema_version=1,
        operation=OperationReference(kind="evidence_upload_completion", identity=outbox_item_id),
        scope=scope or _scope(),
        payload=EvidenceUploadCompletion(
            correlation_id="corr_cccccccccccccccccccccccccccccccc",
            advertisement=_advertisement(),
            outbox_item_id=outbox_item_id,
            evidence_id=evidence_id,
            object_version_id="synthetic-version-1",
        ),
        produced_at=NOW,
    )


def _head_response() -> dict[str, Any]:
    return {
        "VersionId": "synthetic-version-1",
        "ContentLength": len(EVIDENCE_BYTES),
        "ContentType": "video/mp4",
        "ChecksumSHA256": EVIDENCE_CHECKSUM,
        "Metadata": {
            "evidence-id": "evd_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            "expected-byte-size": str(len(EVIDENCE_BYTES)),
            "sha256": EVIDENCE_CHECKSUM,
        },
        "ServerSideEncryption": "aws:kms",
        "SSEKMSKeyId": KMS_ARN,
    }


def _delivery_counts(store: CloudRepositoryStore) -> tuple[str, str, int]:
    with store.transaction(FacilityScope(organization_id=ORG, facility_id=FAC)) as transaction:
        event_state = transaction._execute(
            sa.select(event_lifecycle_events.c.evidence_status)
        ).scalar_one()
        manifest_state = transaction._execute(
            sa.select(evidence_manifests.c.verification_state)
        ).scalar_one()
        receipts = transaction._execute(
            sa.select(sa.func.count()).select_from(evidence_delivery_receipts)
        ).scalar_one()
    return str(event_state), str(manifest_state), int(receipts)


def test_evidence_delivery_authorizes_one_manifest_then_verifies_one_exact_object(
    store: CloudRepositoryStore,
) -> None:
    _service(store).ingest(certificate_principal=PRINCIPAL, request=_request())
    client = _EvidenceObjectClient()
    service = _delivery_service(store, client)
    manifest = _manifest_request()
    first = service.authorize_manifest(certificate_principal=PRINCIPAL, request=manifest)
    retry = service.authorize_manifest(certificate_principal=PRINCIPAL, request=manifest)
    assert first.acknowledgement.payload.verification_state == "PENDING"
    assert first.upload_grant.url != retry.upload_grant.url
    assert "signature=withheld" not in repr(first.upload_grant)
    assert _delivery_counts(store) == ("AWAITING_EVIDENCE", "PENDING", 1)

    client.head_response = _head_response()
    completion = _completion_request()
    acknowledged = service.complete_upload(certificate_principal=PRINCIPAL, request=completion)
    retried = service.complete_upload(certificate_principal=PRINCIPAL, request=completion)
    assert acknowledged.payload.status == "VERIFIED"
    assert retried.payload.object_version_id == "synthetic-version-1"
    assert _delivery_counts(store) == ("VERIFIED", "VERIFIED", 2)

    later_lifecycle = _service(store).ingest(
        certificate_principal=PRINCIPAL,
        request=_request(
            outbox_item_id="outbox_dddddddddddddddddddddddddddddddd",
            message_id="msg_dddddddddddddddddddddddddddddddd",
            transition_version=2,
            lifecycle_status="RESOLVED",
        ),
    )
    assert later_lifecycle.payload.evidence_status == "VERIFIED"


@pytest.mark.parametrize("field", ["ContentLength", "ContentType", "ChecksumSHA256", "Metadata"])
def test_evidence_delivery_marks_bad_objects_failed_without_completion_acknowledgement(
    store: CloudRepositoryStore, field: str
) -> None:
    _service(store).ingest(certificate_principal=PRINCIPAL, request=_request())
    client = _EvidenceObjectClient()
    service = _delivery_service(store, client)
    service.authorize_manifest(certificate_principal=PRINCIPAL, request=_manifest_request())
    response = _head_response()
    response[field] = {
        "ContentLength": len(EVIDENCE_BYTES) + 1,
        "ContentType": "image/png",
        "ChecksumSHA256": base64.b64encode(b"x" * 32).decode("ascii"),
        "Metadata": {},
    }[field]
    client.head_response = response
    with pytest.raises(EvidenceDeliveryError, match="verification failed") as failure:
        service.complete_upload(certificate_principal=PRINCIPAL, request=_completion_request())
    assert failure.value.retryable is False
    assert failure.value.failure_code is not None
    assert failure.value.safe_code is ErrorCode.INTEGRITY_CONFLICT
    assert _delivery_counts(store) == ("FAILED", "FAILED", 2)


def test_evidence_delivery_leaves_partial_or_wrong_key_upload_pending_and_retryable(
    store: CloudRepositoryStore,
) -> None:
    _service(store).ingest(certificate_principal=PRINCIPAL, request=_request())
    service = _delivery_service(store, _EvidenceObjectClient())
    service.authorize_manifest(certificate_principal=PRINCIPAL, request=_manifest_request())
    with pytest.raises(EvidenceDeliveryError, match="not available") as failure:
        service.complete_upload(certificate_principal=PRINCIPAL, request=_completion_request())
    assert failure.value.retryable is True
    assert failure.value.safe_code is ErrorCode.SERVICE_UNAVAILABLE
    assert _delivery_counts(store) == ("AWAITING_EVIDENCE", "PENDING", 1)


def test_evidence_delivery_database_guards_preserve_verified_artifacts_and_receipts(
    store: CloudRepositoryStore,
) -> None:
    _service(store).ingest(certificate_principal=PRINCIPAL, request=_request())
    client = _EvidenceObjectClient()
    service = _delivery_service(store, client)
    service.authorize_manifest(certificate_principal=PRINCIPAL, request=_manifest_request())
    client.head_response = _head_response()
    service.complete_upload(certificate_principal=PRINCIPAL, request=_completion_request())
    scope = FacilityScope(organization_id=ORG, facility_id=FAC)

    with pytest.raises(RepositoryConflictError), store.transaction(scope) as transaction:
        transaction._execute(
            sa.update(evidence_manifests)
            .where(evidence_manifests.c.evidence_id == "evd_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")
            .values(verification_state="PENDING")
        )
    with pytest.raises(RepositoryConflictError), store.transaction(scope) as transaction:
        transaction._execute(
            sa.update(evidence_delivery_receipts)
            .where(evidence_delivery_receipts.c.outbox_item_id == "outbox_cccccccccccccccccccccccccccccccc")
            .values(verification_state="FAILED")
        )
    with pytest.raises(RepositoryConflictError), store.transaction(scope) as transaction:
        transaction._execute(
            sa.update(event_lifecycle_events)
            .where(event_lifecycle_events.c.event_id == "evt_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")
            .values(evidence_status="AWAITING_EVIDENCE")
        )
    assert _delivery_counts(store) == ("VERIFIED", "VERIFIED", 2)


def test_evidence_delivery_rejects_manifest_camera_or_authenticated_scope_substitution(
    store: CloudRepositoryStore,
) -> None:
    _service(store).ingest(certificate_principal=PRINCIPAL, request=_request())
    service = _delivery_service(store, _EvidenceObjectClient())
    with pytest.raises(EvidenceDeliveryError, match="manifest conflicts"):
        service.authorize_manifest(
            certificate_principal=PRINCIPAL,
            request=_manifest_request(camera_id=OTHER_CAMERA),
        )
    with pytest.raises(AgentRequestAuthenticationError):
        service.authorize_manifest(
            certificate_principal=PRINCIPAL,
            request=_manifest_request(scope=_scope(facility_id=OTHER_FAC)),
        )
