"""P2-019 setup-snapshot playback through existing bounded cloud services."""

from __future__ import annotations

import sqlalchemy as sa
from fastapi.testclient import TestClient

from tests.phase1.cloud import test_evidence_objects as phase1_evidence
from tests.phase2.cloud import test_camera_setup_operations as setup
from warehouse_vpc.cloud.api import create_human_api
from warehouse_vpc.cloud.evidence import EvidenceObjectKind, EvidencePlaybackService
from warehouse_vpc.cloud.repositories import CloudRepositoryStore
from warehouse_vpc.cloud.schema import audit_records, metadata
from warehouse_vpc.cloud.setup_operations import CameraSetupOperationService
from warehouse_vpc.contracts.live import SetupOperationTerminalState, SetupSnapshotResult

pytest_plugins = ("tests.phase2.cloud.test_camera_setup_operations",)


def _completed_snapshot(
    store: CloudRepositoryStore, service: CameraSetupOperationService
) -> str:
    source = service.request_source_test(
        session=setup._session(),
        scope=setup._scope(),
        agent_installation_id=setup.INSTALLATION,
        camera_id=setup.CAMERA,
        operation_id=setup.SOURCE_OPERATION,
    )
    service.record_result(
        scope=setup._scope(),
        agent_installation_id=setup.INSTALLATION,
        result=setup._source_success(source),
    )
    snapshot = service.request_setup_snapshot(
        session=setup._session(),
        scope=setup._scope(),
        agent_installation_id=setup.INSTALLATION,
        camera_id=setup.CAMERA,
        operation_id=setup.SNAPSHOT_OPERATION,
        successful_source_test_operation_id=source.operation_id,
    )
    with store.transaction(setup._scope()) as transaction:
        manifest = transaction.evidence.create(
            camera_id=setup.CAMERA,
            setup_operation_id=snapshot.operation_id,
            object_kind=EvidenceObjectKind.SETUP_SNAPSHOT,
            media_type="image/jpeg",
            expected_byte_size=3,
            expected_sha256="a" * 64,
            created_at=setup.NOW,
        )
        transaction.evidence.mark_verified(
            manifest.evidence_id,
            version_id="snapshot-version-1",
            verified_at=setup.NOW,
        )
    service.record_result(
        scope=setup._scope(),
        agent_installation_id=setup.INSTALLATION,
        result=SetupSnapshotResult(
            operation_id=snapshot.operation_id,
            scope=snapshot.request.scope,
            terminal_state=SetupOperationTerminalState.SUCCEEDED,
            observed_at=setup.NOW,
            fresh_until=setup.NOW,
            evidence_id=manifest.evidence_id,
        ),
    )
    return snapshot.operation_id


def test_snapshot_playback_is_scoped_verified_exact_and_audited(store: CloudRepositoryStore) -> None:
    operations = CameraSetupOperationService(store, now=lambda: setup.NOW)
    objects = phase1_evidence._objects(phase1_evidence._FakeS3Client())
    playback = EvidencePlaybackService(store, objects, now=lambda: setup.NOW)
    operation_id = _completed_snapshot(store, operations)
    client = TestClient(
        create_human_api(
            setup._Authenticator(),
            setup_operations_service=operations,
            evidence_playback_service=playback,
        )
    )
    base = (
        f"/api/v1/organizations/{setup.ORG}/facilities/{setup.FAC}"
        f"/agent-installations/{setup.INSTALLATION}/cameras/{setup.CAMERA}"
        f"/setup-operations/{operation_id}/snapshot-playback-grant"
    )
    headers = {"Authorization": f"Bearer {setup.TEST_TOKEN}"}

    source_operation = client.post(
        base.replace(operation_id, setup.SOURCE_OPERATION), headers=headers
    )
    assert source_operation.status_code == 422
    wrong_camera = client.post(
        base.replace(setup.CAMERA, setup.OTHER_CAMERA), headers=headers
    )
    assert wrong_camera.status_code == 404
    wrong_installation = client.post(
        base.replace(setup.INSTALLATION, "inst_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"), headers=headers
    )
    assert wrong_installation.status_code == 404
    grant = client.post(base, headers=headers)
    assert grant.status_code == 200
    assert grant.json()["operation"] == "GET"
    assert "object_key" not in grant.json()

    with store.transaction(setup._scope()) as transaction:
        actions = transaction._execute(sa.select(audit_records.c.action)).scalars().all()
        transaction._execute(
            sa.update(metadata.tables["users"])
            .where(metadata.tables["users"].c.user_id == setup.USER)
            .values(status="DISABLED")
        )
    assert client.post(base, headers=headers).status_code == 403
    assert {"camera-setup.operation.read", "evidence.read"} <= set(actions)
