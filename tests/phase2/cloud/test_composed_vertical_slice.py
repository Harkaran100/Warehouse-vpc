"""One composed cloud-to-edge-to-cloud Phase 2 evidence/review journey."""

from __future__ import annotations

import base64
import hashlib
from datetime import timedelta
from pathlib import Path
from typing import cast

import sqlalchemy as sa
from botocore.client import BaseClient  # type: ignore[import-untyped]

from tests.phase1.cloud import test_event_ingest as phase1
from tests.phase1.edge.test_outbox_sync import _advertisement
from tests.phase2.cloud import test_live_review_reporting as review
from tests.phase2.cloud import test_live_shadow_configurations as configurations
from tests.phase2.cloud.test_location_profiles import (
    AGENT,
    CAMERA,
    FAC,
    INSTALLATION,
    NOW,
    ORG,
    USER,
    _scope,
    _session,
)
from tests.phase2.edge import test_live_evidence as edge_evidence
from tests.phase2.edge.test_live_state import _RUN_ID, _STREAM_ID, _paired_store
from warehouse_vpc.cloud.agent_auth import AgentRequestAuthenticator, AgentRequestPolicy
from warehouse_vpc.cloud.event_ingest import EventLifecycleIngestionService
from warehouse_vpc.cloud.evidence_delivery import EvidenceObjectDeliveryService
from warehouse_vpc.cloud.live_configurations import LiveShadowConfigurationService
from warehouse_vpc.cloud.live_review import LiveReviewService
from warehouse_vpc.cloud.object_store import ObjectStoreConfig, S3EvidenceObjectStore
from warehouse_vpc.cloud.repositories import CloudRepositoryStore
from warehouse_vpc.cloud.schema import agent_device_certificates, pairing_challenges
from warehouse_vpc.contracts.envelope import ContractEnvelope
from warehouse_vpc.contracts.live import DesiredLiveState
from warehouse_vpc.contracts.scope import AgentInstallationScope
from warehouse_vpc.contracts.synchronization import (
    EventLifecycle,
    EventLifecycleAcknowledgement,
    EvidenceManifest,
    EvidenceUploadCompletion,
    EvidenceUploadCompletionAcknowledgement,
)
from warehouse_vpc.edge.installation import (
    EdgeInstallation,
    EdgeStatePaths,
    InstallationPairingState,
    InstallationRecord,
)
from warehouse_vpc.edge.live_evidence_sync import LiveEvidenceSyncAdapter
from warehouse_vpc.edge.live_execution import LiveCandidateObservation
from warehouse_vpc.edge.live_state import LiveEdgeState
from warehouse_vpc.edge.outbox_sync import (
    EdgeOutboxDispatcher,
    EvidenceManifestAuthorization,
    EvidenceUploadGrant,
)

pytest_plugins = ("tests.phase2.cloud.test_location_profiles",)


class _ObjectClient(phase1._EvidenceObjectClient):
    pass


class _CloudTransport:
    """Use the real cloud ingest and evidence services behind the edge protocol."""

    def __init__(self, store: CloudRepositoryStore) -> None:
        authenticator = AgentRequestAuthenticator(
            store,
            policy=AgentRequestPolicy(
                maximum_age=timedelta(minutes=2),
                maximum_future_skew=timedelta(seconds=10),
            ),
            now=lambda: NOW,
        )
        self._events = EventLifecycleIngestionService(store, authenticator, now=lambda: NOW)
        self._client = _ObjectClient()
        objects = S3EvidenceObjectStore(
            ObjectStoreConfig(
                bucket="wvpc-synthetic-evidence",
                region="us-east-1",
                kms_key_arn=phase1.KMS_ARN,
                endpoint_url="http://127.0.0.1:5000",
            ),
            client=cast(BaseClient, self._client),
            now=lambda: NOW,
        )
        self._evidence = EvidenceObjectDeliveryService(
            store, authenticator, objects, now=lambda: NOW
        )

    def submit_event(
        self, request: ContractEnvelope[EventLifecycle]
    ) -> ContractEnvelope[EventLifecycleAcknowledgement]:
        return self._events.ingest(
            certificate_principal=phase1.PRINCIPAL, request=request
        )

    def authorize_evidence_manifest(
        self, request: ContractEnvelope[EvidenceManifest]
    ) -> EvidenceManifestAuthorization:
        result = self._evidence.authorize_manifest(
            certificate_principal=phase1.PRINCIPAL, request=request
        )
        return EvidenceManifestAuthorization(
            result.acknowledgement, result.upload_grant
        )

    def reconcile_evidence_upload(
        self, _request: ContractEnvelope[EvidenceManifest]
    ) -> str | None:
        return None

    def upload_evidence(self, grant: EvidenceUploadGrant, source: Path) -> str:
        content = source.read_bytes()
        checksum = base64.b64encode(hashlib.sha256(content).digest()).decode("ascii")
        version = "composed-vertical-slice-version"
        self._client.head_response = {
            "VersionId": version,
            "ContentLength": len(content),
            "ContentType": "video/mp4",
            "ChecksumSHA256": checksum,
            "Metadata": {
                "evidence-id": grant.evidence_id,
                "expected-byte-size": str(len(content)),
                "sha256": checksum,
            },
            "ServerSideEncryption": "aws:kms",
            "SSEKMSKeyId": phase1.KMS_ARN,
        }
        return version

    def complete_evidence_upload(
        self, request: ContractEnvelope[EvidenceUploadCompletion]
    ) -> ContractEnvelope[EvidenceUploadCompletionAcknowledgement]:
        return self._evidence.complete_upload(
            certificate_principal=phase1.PRINCIPAL, request=request
        )


def _seed_agent_certificate(store: CloudRepositoryStore) -> None:
    certificate_arn = f"arn:aws:iot:us-east-1:123456789012:cert/{phase1.PRINCIPAL}"
    with store.transaction(_scope()) as transaction:
        transaction._execute(
            sa.insert(pairing_challenges).values(
                challenge_digest="f" * 64,
                organization_id=ORG,
                facility_id=FAC,
                site_agent_id=AGENT,
                created_by_user_id=USER,
                status="CONFIRMED",
                expires_at=NOW + timedelta(minutes=15),
                agent_installation_id=INSTALLATION,
                certificate_signing_request="synthetic-csr",
                confirmation_expires_at=NOW + timedelta(minutes=15),
                device_certificate="synthetic-certificate",
                control_endpoint="edge.iot.example.test",
                certificate_principal=phase1.PRINCIPAL,
                certificate_arn=certificate_arn,
                transport_state="ISSUED",
                created_at=NOW - timedelta(minutes=1),
                updated_at=NOW - timedelta(minutes=1),
            )
        )
        transaction._execute(
            sa.insert(agent_device_certificates).values(
                certificate_principal=phase1.PRINCIPAL,
                certificate_arn=certificate_arn,
                agent_installation_id=INSTALLATION,
                status="ACTIVE",
            )
        )


def _installation(tmp_path: Path) -> EdgeInstallation:
    return EdgeInstallation(
        EdgeStatePaths(
            root=tmp_path,
            database_path=tmp_path / "edge.db",
            lock_path=tmp_path / "edge.lock",
        ),
        InstallationRecord(
            installation_id=INSTALLATION,
            pairing_state=InstallationPairingState.PAIRED,
            organization_id=ORG,
            facility_id=FAC,
            site_agent_id=AGENT,
            created_at=NOW.isoformat(),
            updated_at=NOW.isoformat(),
        ),
    )


def test_composed_configuration_evidence_delivery_and_review_journey(
    store: CloudRepositoryStore, tmp_path: Path
) -> None:
    """Carry the same IDs through cloud authority, edge evidence, and review."""

    _seed_agent_certificate(store)
    clock = [NOW]
    profile = configurations._profile(store, clock)
    configuration_service = LiveShadowConfigurationService(
        store, now=lambda: clock[0]
    )
    confirmation = configuration_service.confirm(
        session=_session(),
        scope=_scope(),
        semantic_configuration=configurations._semantic(profile),
    )
    configuration_service.publish(
        session=_session(),
        scope=_scope(),
        agent_installation_id=INSTALLATION,
        request_operation_id="op_44444444444444444444444444444444",
        confirmation_operation_id=confirmation.confirmation.confirmation_operation_id,
    )
    started = configuration_service.request_start(
        session=_session(),
        scope=_scope(),
        agent_installation_id=INSTALLATION,
        request_operation_id="op_55555555555555555555555555555555",
    )
    assert started.bundle.desired_state is DesiredLiveState.SHADOW

    edge_store = _paired_store(tmp_path / "edge.db")
    edge_state = LiveEdgeState(edge_store, now=lambda: NOW)
    edge_state.stage_configuration(started.bundle)
    edge_state.acknowledge_configuration(
        started.bundle.semantic_configuration.scope,
        started.bundle.configuration_bundle_id,
    )
    edge_state.start_processing_run(started.bundle.semantic_configuration.scope, _RUN_ID)
    edge_state.open_stream_session(started.bundle.semantic_configuration.scope, _STREAM_ID)
    observation = LiveCandidateObservation(
        candidate=edge_evidence._candidate(started.bundle),
        scope=started.bundle.semantic_configuration.scope,
        processing_run_id=_RUN_ID,
        stream_session_id=_STREAM_ID,
        occurrence_at=NOW,
        monotonic_at=12.5,
        evidence_ring=edge_evidence._ring(),
    )
    evidence_root = tmp_path / "evidence"
    with edge_store:
        finalized = edge_evidence._finalizer(
            edge_store,
            edge_state,
            started.bundle,
            evidence_root,
            edge_evidence._Encoder(),
        ).finalize(observation)
    assert finalized.event_id is not None

    installation = _installation(tmp_path)
    transport = _CloudTransport(store)
    dispatcher = EdgeOutboxDispatcher(
        installation,
        transport,
        _advertisement(),
        evidence_root=evidence_root,
        now=lambda: NOW,
        jitter=lambda: 0.0,
    )
    first = dispatcher.dispatch_due()
    second = dispatcher.dispatch_due()
    assert [item.disposition for item in first] == ["ACKNOWLEDGED", "ACKNOWLEDGED"]
    assert [item.disposition for item in second] == ["ACKNOWLEDGED"]
    assert LiveEvidenceSyncAdapter(
        database_path=tmp_path / "edge.db", evidence_root=evidence_root
    ).materialize_due(
        AgentInstallationScope(
            organization_id=ORG,
            facility_id=FAC,
            site_agent_id=AGENT,
            agent_installation_id=INSTALLATION,
        )
    ) == ()

    review_service = LiveReviewService(store, now=lambda: NOW)
    procedure_id = started.bundle.semantic_configuration.procedure.procedure_id
    candidates = review_service.list_candidates(
        session=_session(),
        scope=_scope(),
        camera_id=CAMERA,
        procedure_id=procedure_id,
    )
    assert [(item.event_id, item.configuration_bundle_id) for item in candidates] == [
        (finalized.event_id, started.bundle.configuration_bundle_id)
    ]
    submitted = review_service.submit(
        session=_session(),
        scope=_scope(),
        camera_id=CAMERA,
        event_id=finalized.event_id,
        submission=review._submission(),
    )
    report = review_service.report(
        session=_session(), scope=_scope(), camera_id=CAMERA, procedure_id=procedure_id
    )
    assert submitted.event_id == finalized.event_id
    assert (report.candidate_count, report.reviewed_count, report.unreviewed_count) == (
        1,
        1,
        0,
    )
