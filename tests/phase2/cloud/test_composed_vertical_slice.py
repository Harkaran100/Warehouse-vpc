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
    _content,
    _scope,
    _session,
)
from tests.phase2.edge import test_live_evidence as edge_evidence
from tests.phase2.edge import test_live_execution as execution
from tests.phase2.edge.test_live_state import _paired_store
from warehouse_vpc.cloud.agent_auth import AgentRequestAuthenticator, AgentRequestPolicy
from warehouse_vpc.cloud.event_ingest import EventLifecycleIngestionService
from warehouse_vpc.cloud.evidence import EvidenceObjectKind
from warehouse_vpc.cloud.evidence_delivery import EvidenceObjectDeliveryService
from warehouse_vpc.cloud.live_configuration_polling import LiveConfigurationPollingService
from warehouse_vpc.cloud.live_configurations import LiveShadowConfigurationService
from warehouse_vpc.cloud.live_review import LiveReviewService
from warehouse_vpc.cloud.location_profiles import CameraLocationProfileService
from warehouse_vpc.cloud.object_store import ObjectStoreConfig, S3EvidenceObjectStore
from warehouse_vpc.cloud.repositories import CloudRepositoryStore
from warehouse_vpc.cloud.schema import agent_device_certificates, pairing_challenges
from warehouse_vpc.cloud.setup_operation_polling import SetupOperationPollingService
from warehouse_vpc.cloud.setup_operations import CameraSetupOperationService
from warehouse_vpc.contracts.envelope import ContractEnvelope
from warehouse_vpc.contracts.live import (
    DesiredLiveState,
    FrameSpace,
    LiveShadowConfigurationBundle,
    LiveShadowConfigurationPollRequest,
    LiveShadowConfigurationPollResponse,
    SetupOperationPollRequest,
    SetupOperationPollResponse,
    SetupOperationResultDelivery,
    SetupOperationTerminalState,
    SetupSnapshotRequest,
    SetupSnapshotResult,
    SourceCodec,
    SourceTestFacts,
    SourceTestRequest,
    SourceTestResult,
)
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
from warehouse_vpc.edge.live_control import LiveShadowControlService
from warehouse_vpc.edge.live_evidence import LiveEvidenceFinalizationState, LiveEvidenceObserver
from warehouse_vpc.edge.live_evidence_sync import LiveEvidenceSyncAdapter
from warehouse_vpc.edge.live_execution import (
    ClockObservation,
    ContinuousLiveShadowAdapter,
)
from warehouse_vpc.edge.live_state import LiveEdgeState
from warehouse_vpc.edge.outbox_sync import (
    EdgeOutboxDispatcher,
    EvidenceManifestAuthorization,
    EvidenceUploadGrant,
)
from warehouse_vpc.edge.setup_operations import LiveSetupOperationExecutor
from warehouse_vpc.edge.supervisor import EdgeSupervisor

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


class _SetupTransport:
    def __init__(self, polling: SetupOperationPollingService) -> None:
        self._polling = polling

    def poll(
        self, request: ContractEnvelope[SetupOperationPollRequest]
    ) -> ContractEnvelope[SetupOperationPollResponse]:
        return self._polling.poll(
            certificate_principal=phase1.PRINCIPAL, request=request
        )

    def report_result(
        self, request: ContractEnvelope[SetupOperationResultDelivery]
    ) -> None:
        self._polling.record_result(
            certificate_principal=phase1.PRINCIPAL, request=request
        )


class _ConfigurationTransport:
    def __init__(self, polling: LiveConfigurationPollingService) -> None:
        self._polling = polling

    def poll(
        self, request: ContractEnvelope[LiveShadowConfigurationPollRequest]
    ) -> ContractEnvelope[LiveShadowConfigurationPollResponse]:
        return self._polling.poll(
            certificate_principal=phase1.PRINCIPAL,
            request=request,
        )


class _SetupSource:
    def test(self, request: SourceTestRequest) -> SourceTestResult:
        return SourceTestResult(
            operation_id=request.operation_id,
            scope=request.scope,
            terminal_state=SetupOperationTerminalState.SUCCEEDED,
            observed_at=NOW,
            fresh_until=NOW + timedelta(minutes=5),
            facts=SourceTestFacts(
                frame_space=FrameSpace(width=1920, height=1080),
                codec=SourceCodec.H264,
                sampled_frame_count=12,
                sampled_cadence_milliseconds=33,
            ),
        )

    def credential_is_current(self, _request: SetupSnapshotRequest) -> bool:
        return True


class _SetupSnapshotCapture:
    def __init__(self, store: CloudRepositoryStore) -> None:
        self._store = store

    def capture(self, request: SetupSnapshotRequest, _state: LiveEdgeState) -> SetupSnapshotResult:
        with self._store.transaction(_scope()) as transaction:
            manifest = transaction.evidence.create(
                camera_id=request.scope.camera_id,
                setup_operation_id=request.operation_id,
                object_kind=EvidenceObjectKind.SETUP_SNAPSHOT,
                media_type="image/jpeg",
                expected_byte_size=3,
                expected_sha256="a" * 64,
                created_at=NOW,
            )
            transaction.evidence.mark_verified(
                manifest.evidence_id,
                version_id="composed-setup-snapshot-version",
                verified_at=NOW,
            )
        return SetupSnapshotResult(
            operation_id=request.operation_id,
            scope=request.scope,
            terminal_state=SetupOperationTerminalState.SUCCEEDED,
            observed_at=NOW,
            fresh_until=NOW + timedelta(minutes=5),
            evidence_id=manifest.evidence_id,
        )


class _CredentialCurrentness:
    def credential_is_current_for(self, _bundle: LiveShadowConfigurationBundle) -> bool:
        return True


class _MpsAdmission:
    def require_mps(self) -> None:
        return None


class _StorageReadiness:
    def require_live_reserve(self) -> None:
        return None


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
    """Carry the same IDs through setup, control, execution, delivery, and review."""

    _seed_agent_certificate(store)
    clock = [NOW]
    authenticator = AgentRequestAuthenticator(
        store,
        policy=AgentRequestPolicy(
            maximum_age=timedelta(minutes=2),
            maximum_future_skew=timedelta(seconds=10),
        ),
        now=lambda: NOW,
    )
    installation = _installation(tmp_path)
    edge_store = _paired_store(tmp_path / "edge.db")
    edge_state = LiveEdgeState(edge_store, now=lambda: NOW)

    setup_operations = CameraSetupOperationService(store, now=lambda: clock[0])
    setup_polling = SetupOperationPollingService(
        setup_operations, authenticator, now=lambda: clock[0]
    )
    setup_executor = LiveSetupOperationExecutor(
        installation,
        edge_state,
        _SetupSource(),
        _SetupSnapshotCapture(store),
        _SetupTransport(setup_polling),
        now=lambda: NOW,
    )
    source_operation = setup_operations.request_source_test(
        session=_session(),
        scope=_scope(),
        agent_installation_id=INSTALLATION,
        camera_id=CAMERA,
        operation_id="op_11111111111111111111111111111111",
    )
    source_execution = setup_executor.poll_once()
    assert source_execution.disposition == "DELIVERED"
    assert source_execution.terminal_state is SetupOperationTerminalState.SUCCEEDED
    snapshot_operation = setup_operations.request_setup_snapshot(
        session=_session(),
        scope=_scope(),
        agent_installation_id=INSTALLATION,
        camera_id=CAMERA,
        operation_id="op_22222222222222222222222222222222",
        successful_source_test_operation_id=source_operation.operation_id,
    )
    snapshot_execution = setup_executor.poll_once()
    assert snapshot_execution.disposition == "DELIVERED"
    assert snapshot_execution.terminal_state is SetupOperationTerminalState.SUCCEEDED

    profile = CameraLocationProfileService(store, now=lambda: clock[0]).create(
        session=_session(),
        scope=_scope(),
        camera_id=CAMERA,
        source_test_operation_id=source_operation.operation_id,
        setup_snapshot_operation_id=snapshot_operation.operation_id,
        content=_content(),
    )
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

    configuration_polling = LiveConfigurationPollingService(
        store, authenticator, now=lambda: clock[0]
    )
    control = LiveShadowControlService(
        installation,
        edge_state,
        _ConfigurationTransport(configuration_polling),
        _CredentialCurrentness(),
        _MpsAdmission(),
        _StorageReadiness(),
        now=lambda: NOW,
    )
    applied = control.poll_and_apply()
    assert applied.disposition == "ACKNOWLEDGED"
    assert control.monitoring_bundle(started.bundle.semantic_configuration.scope) == started.bundle

    evidence_root = tmp_path / "evidence"
    with edge_store:
        finalizer = edge_evidence._finalizer(
            edge_store,
            edge_state,
            started.bundle,
            evidence_root,
            edge_evidence._Encoder(),
        )
        observer = LiveEvidenceObserver(finalizer)
        holder: list[ContinuousLiveShadowAdapter] = []
        tracker = execution._Tracker(
            on_detect=lambda _frame: holder[0].request_shutdown(
                execution._shutdown_request()
            )
        )
        adapter = ContinuousLiveShadowAdapter(
            state=edge_state,
            scope=started.bundle.semantic_configuration.scope,
            expected_frame_space=(
                started.bundle.semantic_configuration.frame_space
            ),
            source=execution._ScriptedSource(
                [execution._ScriptedStream([[execution._frame(1)]])]
            ),
            tracker=tracker,
            evaluator_factory=lambda: execution._Evaluator(
                [edge_evidence._candidate(started.bundle)]
            ),
            mps_admission=execution._MpsAdmission(),
            evidence_ring_factory=lambda _capacity: edge_evidence._ring(),
            observer=observer,
            monotonic=lambda: 10.0,
            clock=execution._clock_sequence(ClockObservation(NOW, 1.0, 0)),
        )
        holder.append(adapter)
        execution_result = EdgeSupervisor(adapter).run()
        assert execution_result.succeeded
        assert execution_result.adapter_result is not None
        assert execution_result.adapter_result.payload.candidates_emitted == 1
        assert len(observer.results) == 1
        finalized = observer.results[0]
        assert finalized.state is LiveEvidenceFinalizationState.FINALIZED
    assert finalized.event_id is not None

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
