from __future__ import annotations

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

from warehouse_vpc.contracts.canonical import JsonValue, canonical_bytes, canonical_sha256
from warehouse_vpc.contracts.catalogue import (
    AdvertisedContractSupport,
    AgentCapabilityAdvertisement,
)
from warehouse_vpc.contracts.envelope import ContractEnvelope, OperationReference
from warehouse_vpc.contracts.identity import IdentityKind, new_identity
from warehouse_vpc.contracts.synchronization import (
    EventLifecycle,
    EventLifecycleAcknowledgement,
    EvidenceManifest,
    EvidenceManifestAcknowledgement,
    EvidenceUploadCompletion,
    EvidenceUploadCompletionAcknowledgement,
)
from warehouse_vpc.edge.installation import EdgeInstallation
from warehouse_vpc.edge.outbox_sync import (
    EdgeOutboxDispatcher,
    EdgeOutboxSyncError,
    EvidenceManifestAuthorization,
    EvidenceUploadGrant,
)
from warehouse_vpc.edge.store import EdgeOperationalStore, EdgeTransaction

NOW = datetime(2026, 8, 19, 14, 0, tzinfo=UTC)
ORG = "org_" + "a" * 32
FAC = "fac_" + "a" * 32
AGENT = "agent_" + "a" * 32
CAMERA = "cam_" + "a" * 32
EVENT = "evt_" + "a" * 32
RUN = "run_" + "a" * 32
ASSET = "asset_" + "a" * 64
EVIDENCE = "evd_" + "a" * 32


@dataclass(frozen=True, slots=True)
class _Grant:
    evidence_id: str
    operation: str = "PUT"
    object_key: str = "evidence/v1/synthetic"


class _Clock:
    def __init__(self) -> None:
        self.value = NOW

    def now(self) -> datetime:
        return self.value

    def advance(self, value: timedelta) -> None:
        self.value += value


class _Transport:
    def __init__(self) -> None:
        self.events: list[ContractEnvelope[EventLifecycle]] = []
        self.manifests: list[ContractEnvelope[EvidenceManifest]] = []
        self.completions: list[ContractEnvelope[EvidenceUploadCompletion]] = []
        self.uploads = 0
        self.reconciled_version: str | None = None
        self.upload_error: Exception | None = None
        self.event_error: Exception | None = None
        self._events: dict[str, str] = {}

    def submit_event(
        self, request: ContractEnvelope[EventLifecycle]
    ) -> ContractEnvelope[EventLifecycleAcknowledgement]:
        self.events.append(request)
        if self.event_error is not None:
            raise self.event_error
        return ContractEnvelope[EventLifecycleAcknowledgement].create(
            contract_name="event.lifecycle_result",
            schema_version=1,
            operation=OperationReference(kind="event_lifecycle_result", identity=new_identity(IdentityKind.OPERATION)),
            scope=request.scope,
            payload=EventLifecycleAcknowledgement(
                request_message_id=request.message_id,
                outbox_item_id=request.payload.outbox_item_id,
                event_id=request.payload.event_id,
                transition_version=request.payload.transition_version,
                lifecycle_status=request.payload.lifecycle_status,
            ),
            produced_at=NOW,
        )

    def authorize_evidence_manifest(
        self, request: ContractEnvelope[EvidenceManifest]
    ) -> EvidenceManifestAuthorization:
        self.manifests.append(request)
        self._events[request.payload.evidence_id] = request.payload.event_id
        acknowledgement = ContractEnvelope[EvidenceManifestAcknowledgement].create(
            contract_name="evidence.manifest_result",
            schema_version=1,
            operation=OperationReference(kind="evidence_manifest_result", identity=new_identity(IdentityKind.OPERATION)),
            scope=request.scope,
            payload=EvidenceManifestAcknowledgement(
                request_message_id=request.message_id,
                outbox_item_id=request.payload.outbox_item_id,
                evidence_id=request.payload.evidence_id,
                event_id=request.payload.event_id,
            ),
            produced_at=NOW,
        )
        return EvidenceManifestAuthorization(acknowledgement, _Grant(request.payload.evidence_id))

    def reconcile_evidence_upload(self, _request: ContractEnvelope[EvidenceManifest]) -> str | None:
        return self.reconciled_version

    def upload_evidence(self, _grant: EvidenceUploadGrant, _source: Path) -> str:
        self.uploads += 1
        if self.upload_error is not None:
            error = self.upload_error
            self.upload_error = None
            raise error
        return "version-synthetic-1"

    def complete_evidence_upload(
        self, request: ContractEnvelope[EvidenceUploadCompletion]
    ) -> ContractEnvelope[EvidenceUploadCompletionAcknowledgement]:
        self.completions.append(request)
        return ContractEnvelope[EvidenceUploadCompletionAcknowledgement].create(
            contract_name="evidence.upload_completion_result",
            schema_version=1,
            operation=OperationReference(
                kind="evidence_upload_completion_result", identity=new_identity(IdentityKind.OPERATION)
            ),
            scope=request.scope,
            payload=EvidenceUploadCompletionAcknowledgement(
                request_message_id=request.message_id,
                outbox_item_id=request.payload.outbox_item_id,
                evidence_id=request.payload.evidence_id,
                event_id=self._events[request.payload.evidence_id],
                object_version_id=request.payload.object_version_id,
            ),
            produced_at=NOW,
        )


def _advertisement(*, version: str = "1.0.0") -> AgentCapabilityAdvertisement:
    return AgentCapabilityAdvertisement(
        agent_software_version=version,
        supported_contracts=(
            AdvertisedContractSupport(contract_name="event.lifecycle", schema_versions=(1,)),
            AdvertisedContractSupport(contract_name="event.lifecycle_result", schema_versions=(1,)),
            AdvertisedContractSupport(contract_name="evidence.manifest", schema_versions=(1,)),
            AdvertisedContractSupport(contract_name="evidence.manifest_result", schema_versions=(1,)),
            AdvertisedContractSupport(contract_name="evidence.upload_completion", schema_versions=(1,)),
            AdvertisedContractSupport(
                contract_name="evidence.upload_completion_result", schema_versions=(1,)
            ),
        ),
        capabilities=("evidence.recorded-upload",),
    )


def _seed(tmp_path: Path, *, artifact_kind: str = "clip") -> tuple[EdgeInstallation, Path, str, str]:
    root = tmp_path / "state"
    evidence_root = tmp_path / "evidence"
    clip = evidence_root / "clips" / "event.mp4"
    clip.parent.mkdir(parents=True)
    clip.write_bytes(b"bounded synthetic evidence")
    installation = EdgeInstallation.bootstrap(root)
    installation_id = installation.record.installation_id
    event_outbox = "outbox_" + "1" * 32
    evidence_outbox = "outbox_" + "2" * 32
    now_text = NOW.isoformat()
    event_document: dict[str, Any] = {
        "event_id": EVENT,
        "processing_run_id": RUN,
        "source_asset_id": ASSET,
        "occurred_at": now_text,
        "lifecycle": {"status": "OPEN", "transition_version": 1, "status_at": now_text},
    }
    evidence_document: dict[str, Any] = {"evidence_id": EVIDENCE, "schema_version": 1}
    digest = hashlib.sha256(clip.read_bytes()).hexdigest()
    with EdgeOperationalStore(installation.paths.database_path) as store, store.transaction() as tx:
        tx.execute(
            """UPDATE agent_installations
               SET organization_id = ?, facility_id = ?, site_agent_id = ?, pairing_state = 'PAIRED'
               WHERE agent_installation_id = ?""",
            (ORG, FAC, AGENT, installation_id),
        )
        tx.execute(
            """INSERT INTO cameras(camera_id, agent_installation_id, organization_id, facility_id,
                                     schema_version, created_at)
               VALUES (?, ?, ?, ?, 1, ?)""",
            (CAMERA, installation_id, ORG, FAC, now_text),
        )
        tx.execute(
            """INSERT INTO processing_runs(processing_run_id, agent_installation_id, organization_id,
                                             facility_id, camera_id, configuration_bundle_id, source_kind,
                                             source_asset_id, stream_session_id, status, software_version,
                                             model_version, pipeline_version, started_at, finished_at, schema_version)
               VALUES (?, ?, ?, ?, ?, NULL, 'UPLOAD', ?, NULL, 'COMPLETED', '1.0.0', 'model', 'pipeline', ?, ?, 1)""",
            (RUN, installation_id, ORG, FAC, CAMERA, ASSET, now_text, now_text),
        )
        tx.execute(
            """INSERT INTO operational_events(event_id, occurrence_id, processing_run_id,
                                                agent_installation_id, organization_id, facility_id, camera_id,
                                                configuration_bundle_id, procedure_id, procedure_version,
                                                procedure_hash, location_profile_id, location_profile_version,
                                                location_profile_hash, lifecycle_status, transition_version,
                                                status_at, payload_digest, canonical_payload, created_at,
                                                updated_at, schema_version)
               VALUES (?, ?, ?, ?, ?, ?, ?, NULL, 'procedure', 1, ?, 'profile', 1, ?, 'OPEN', 1, ?, ?, ?, ?, ?, 1)""",
            (
                EVENT,
                "occ_" + "a" * 32,
                RUN,
                installation_id,
                ORG,
                FAC,
                CAMERA,
                "b" * 64,
                "c" * 64,
                now_text,
                canonical_sha256(cast(JsonValue, event_document)),
                canonical_bytes(cast(JsonValue, event_document)),
                now_text,
                now_text,
            ),
        )
        tx.execute(
            """INSERT INTO evidence_manifests(evidence_id, event_id, artifact_version, artifact_kind,
                                                mime_type, byte_size, sha256_digest, local_relative_path,
                                                cloud_object_key, capture_status, capture_end_reason,
                                                media_start_at, media_end_at, created_at, finalized_at, schema_version)
               VALUES (?, ?, 1, ?, 'video/mp4', ?, ?, 'clips/event.mp4', NULL, 'COMPLETE', NULL,
                       NULL, NULL, ?, ?, 1)""",
            (EVIDENCE, EVENT, artifact_kind, len(clip.read_bytes()), digest, now_text, now_text),
        )
        _insert_outbox(tx, event_outbox, installation_id, "event.lifecycle.v1", "event", EVENT, CAMERA, event_document, now_text)
        _insert_outbox(
            tx,
            evidence_outbox,
            installation_id,
            "evidence.manifest.v1",
            "evidence",
            EVIDENCE,
            CAMERA,
            evidence_document,
            now_text,
        )
    return installation, evidence_root, event_outbox, evidence_outbox


def _insert_outbox(
    tx: EdgeTransaction,
    outbox_item_id: str,
    installation_id: str,
    operation_kind: str,
    resource_kind: str,
    resource_id: str,
    camera_id: str,
    document: Mapping[str, Any],
    now_text: str,
) -> None:
    canonical = canonical_bytes(cast(JsonValue, document))
    tx.execute(
        """INSERT INTO outbox_operations(outbox_item_id, agent_installation_id, organization_id,
                                           facility_id, camera_id, operation_kind, operation_schema_version,
                                           referenced_resource_kind, referenced_resource_id, payload_digest,
                                           canonical_payload, state, attempt_count, next_attempt_at,
                                           last_error_code, last_error_correlation_id, last_error_retryable,
                                           created_at, acknowledged_at, schema_version)
           VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, 'PENDING', 0, NULL, NULL, NULL, NULL, ?, NULL, 1)""",
        (
            outbox_item_id,
            installation_id,
            ORG,
            FAC,
            camera_id,
            operation_kind,
            resource_kind,
            resource_id,
            canonical_sha256(cast(JsonValue, document)),
            canonical,
            now_text,
        ),
    )


def _dispatcher(
    installation: EdgeInstallation,
    root: Path,
    transport: _Transport,
    clock: _Clock,
    *,
    advertisement_version: str = "1.0.0",
) -> EdgeOutboxDispatcher:
    return EdgeOutboxDispatcher(
        installation,
        transport,
        _advertisement(version=advertisement_version),
        evidence_root=root,
        now=clock.now,
        jitter=lambda: 0.0,
    )


def test_dispatches_event_then_evidence_and_persists_every_acknowledgement(tmp_path: Path) -> None:
    installation, root, event_item, evidence_item = _seed(tmp_path)
    clock = _Clock()
    transport = _Transport()
    dispatcher = _dispatcher(installation, root, transport, clock)

    first = dispatcher.dispatch_due()
    second = dispatcher.dispatch_due()

    assert [result.disposition for result in first] == ["ACKNOWLEDGED", "ACKNOWLEDGED"]
    assert [result.disposition for result in second] == ["ACKNOWLEDGED"]
    assert [request.payload.outbox_item_id for request in transport.events] == [event_item]
    assert [request.payload.outbox_item_id for request in transport.manifests] == [evidence_item]
    assert len(transport.completions) == 1
    with EdgeOperationalStore(installation.paths.database_path) as store:
        assert store.fetch_one("SELECT count(*) FROM acknowledgements") == (3,)
        assert store.fetch_all("SELECT state FROM outbox_operations ORDER BY created_at, outbox_item_id") == (
            ("ACKNOWLEDGED",),
            ("ACKNOWLEDGED",),
            ("ACKNOWLEDGED",),
        )


def test_lost_put_response_reconciles_before_any_second_upload(tmp_path: Path) -> None:
    installation, root, _event_item, evidence_item = _seed(tmp_path)
    clock = _Clock()
    transport = _Transport()
    transport.upload_error = RuntimeError("lost response")
    dispatcher = _dispatcher(installation, root, transport, clock)

    first = dispatcher.dispatch_due()
    assert first[-1].disposition == "RETRYABLE_FAILURE"
    assert transport.uploads == 1
    with EdgeOperationalStore(installation.paths.database_path) as store:
        assert store.fetch_one("SELECT state FROM outbox_operations WHERE outbox_item_id = ?", (evidence_item,)) == (
            "RETRYABLE_FAILURE",
        )

    transport.reconciled_version = "version-synthetic-1"
    clock.advance(timedelta(seconds=5))
    assert dispatcher.dispatch_due()[0].disposition == "ACKNOWLEDGED"
    assert transport.uploads == 1
    assert dispatcher.dispatch_due()[0].disposition == "ACKNOWLEDGED"


def test_retries_reuse_the_first_frozen_wire_payload_after_an_agent_upgrade(tmp_path: Path) -> None:
    installation, root, _event_item, _evidence_item = _seed(tmp_path)
    clock = _Clock()
    transport = _Transport()
    transport.event_error = EdgeOutboxSyncError("TEMPORARY_REMOTE_FAILURE", retryable=True)

    assert _dispatcher(installation, root, transport, clock).dispatch_due()[0].disposition == "RETRYABLE_FAILURE"
    transport.event_error = None
    clock.advance(timedelta(seconds=5))
    assert (
        _dispatcher(
            installation,
            root,
            transport,
            clock,
            advertisement_version="2.0.0",
        ).dispatch_due()[0].disposition
        == "ACKNOWLEDGED"
    )
    assert len(transport.events) == 2
    assert transport.events[0].payload.model_dump(mode="json") == transport.events[1].payload.model_dump(
        mode="json"
    )


def test_permanent_contract_failure_is_visible_quarantine_without_deleting_local_evidence(tmp_path: Path) -> None:
    installation, root, _event_item, evidence_item = _seed(tmp_path, artifact_kind="overlay")
    clock = _Clock()
    dispatcher = _dispatcher(installation, root, _Transport(), clock)

    results = dispatcher.dispatch_due()

    assert results[-1].disposition == "QUARANTINED"
    assert results[-1].code == "UNSUPPORTED_EVIDENCE_ARTIFACT"
    with EdgeOperationalStore(installation.paths.database_path) as store:
        assert store.fetch_one("SELECT state FROM outbox_operations WHERE outbox_item_id = ?", (evidence_item,)) == (
            "QUARANTINED",
        )
        assert store.fetch_one("SELECT reason_code FROM quarantine_entries WHERE outbox_item_id = ?", (evidence_item,)) == (
            "UNSUPPORTED_EVIDENCE_ARTIFACT",
        )
    assert (root / "clips/event.mp4").exists()


def test_transport_declared_permanent_failure_quarantines_the_original_item(tmp_path: Path) -> None:
    installation, root, event_item, _evidence_item = _seed(tmp_path)
    clock = _Clock()
    transport = _Transport()

    transport.event_error = EdgeOutboxSyncError("REMOTE_CONFLICT", retryable=False)
    result = _dispatcher(installation, root, transport, clock).dispatch_due()[0]

    assert result.disposition == "QUARANTINED"
    with EdgeOperationalStore(installation.paths.database_path) as store:
        assert store.fetch_one("SELECT state FROM outbox_operations WHERE outbox_item_id = ?", (event_item,)) == (
            "QUARANTINED",
        )
