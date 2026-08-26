from __future__ import annotations

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from warehouse_vpc.cloud.api import create_human_api
from warehouse_vpc.cloud.auth import AuthenticatedHumanSession
from warehouse_vpc.cloud.authorization import AuthorizationDeniedError
from warehouse_vpc.cloud.database import CloudDatabaseConfig, create_cloud_engine
from warehouse_vpc.cloud.evidence import EvidenceObjectKind
from warehouse_vpc.cloud.migrations import upgrade_database
from warehouse_vpc.cloud.repositories import CloudRepositoryStore, RepositoryConflictError
from warehouse_vpc.cloud.schema import audit_records, camera_setup_operations, metadata
from warehouse_vpc.cloud.setup_operations import (
    CameraSetupOperation,
    CameraSetupOperationError,
    CameraSetupOperationService,
    CameraSetupOperationStatus,
)
from warehouse_vpc.contracts.live import (
    FrameSpace,
    SetupOperationTerminalState,
    SetupSnapshotResult,
    SourceCodec,
    SourceTestFacts,
    SourceTestResult,
)
from warehouse_vpc.contracts.scope import AgentInstallationScope, FacilityScope

ORG = "org_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
FAC = "fac_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
OTHER_FAC = "fac_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
USER = "usr_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
OUTSIDER = "usr_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
AGENT = "agent_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
INSTALLATION = "inst_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
CAMERA = "cam_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
OTHER_CAMERA = "cam_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
CREDENTIAL = "cred_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
NOW = datetime(2026, 8, 23, 12, 0, tzinfo=UTC)
SOURCE_OPERATION = "op_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
SNAPSHOT_OPERATION = "op_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
RETRY_OPERATION = "op_cccccccccccccccccccccccccccccccc"
NO_CREDENTIAL_OPERATION = "op_dddddddddddddddddddddddddddddddd"
TEST_TOKEN = "test-token"  # noqa: S105 - synthetic bearer value, never a credential
SECRET_REFERENCE = "opaque-secret-reference"  # noqa: S105 - inert database reference
SECRET_VERSION_REFERENCE = "opaque-secret-version"  # noqa: S105 - inert database reference


class _Authenticator:
    def authenticate(self, token: str) -> AuthenticatedHumanSession:
        if token != TEST_TOKEN:
            raise RuntimeError("unexpected token")
        return _session()


def _scope() -> FacilityScope:
    return FacilityScope(organization_id=ORG, facility_id=FAC)


def _session(user_id: str = USER) -> AuthenticatedHumanSession:
    return AuthenticatedHumanSession(
        user_id=user_id,
        issued_at=NOW - timedelta(minutes=1),
        expires_at=NOW + timedelta(minutes=30),
        authenticated_at=NOW - timedelta(hours=1),
    )


@pytest.fixture()
def store(isolated_phase2_cloud_database_url: str) -> Iterator[CloudRepositoryStore]:
    database = CloudDatabaseConfig(database_url=isolated_phase2_cloud_database_url)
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
                sa.insert(metadata.tables["users"]),
                [
                    {
                        "user_id": USER,
                        "identity_provider_issuer": "http://127.0.0.1:4444/identity",
                        "identity_provider_subject": "site-admin",
                    },
                    {
                        "user_id": OUTSIDER,
                        "identity_provider_issuer": "http://127.0.0.1:4444/identity",
                        "identity_provider_subject": "outsider",
                    },
                ],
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
                        "display_name": "Other facility",
                        "time_zone": "America/Toronto",
                    },
                ],
            )
            connection.execute(
                sa.insert(metadata.tables["organization_memberships"]).values(
                    organization_id=ORG, user_id=USER
                )
            )
            connection.execute(
                sa.insert(metadata.tables["facility_role_assignments"]).values(
                    organization_id=ORG, facility_id=FAC, user_id=USER, role="SITE_ADMINISTRATOR"
                )
            )
            connection.execute(
                sa.insert(metadata.tables["site_agents"]).values(
                    site_agent_id=AGENT,
                    organization_id=ORG,
                    facility_id=FAC,
                    display_name="Agent",
                )
            )
            connection.execute(
                sa.insert(metadata.tables["agent_installations"]).values(
                    agent_installation_id=INSTALLATION,
                    organization_id=ORG,
                    facility_id=FAC,
                    site_agent_id=AGENT,
                    pairing_state="PAIRED",
                )
            )
            connection.execute(
                sa.insert(metadata.tables["cameras"]).values(
                    camera_id=CAMERA,
                    organization_id=ORG,
                    facility_id=FAC,
                    display_name="Camera",
                    time_zone="America/Toronto",
                )
            )
            connection.execute(
                sa.insert(metadata.tables["cameras"]).values(
                    camera_id=OTHER_CAMERA,
                    organization_id=ORG,
                    facility_id=FAC,
                    display_name="Other camera",
                    time_zone="America/Toronto",
                )
            )
            connection.execute(
                sa.insert(metadata.tables["camera_credentials"]).values(
                    credential_id=CREDENTIAL,
                    organization_id=ORG,
                    facility_id=FAC,
                    camera_id=CAMERA,
                    credential_version=1,
                    secret_reference=SECRET_REFERENCE,
                    secret_version_reference=SECRET_VERSION_REFERENCE,
                    username_hint="camera-user",
                    rotated_at=NOW,
                    rotated_by_user_id=USER,
                )
            )
        yield CloudRepositoryStore(database)
    finally:
        engine.dispose()


def _source_success(operation: CameraSetupOperation) -> SourceTestResult:
    return SourceTestResult(
        operation_id=operation.operation_id,
        scope=operation.request.scope,
        terminal_state=SetupOperationTerminalState.SUCCEEDED,
        observed_at=NOW + timedelta(minutes=1),
        fresh_until=NOW + timedelta(minutes=20),
        facts=SourceTestFacts(
            frame_space=FrameSpace(width=1920, height=1080),
            codec=SourceCodec.H264,
            sampled_frame_count=12,
            sampled_cadence_milliseconds=1000,
        ),
    )


def test_edge_poll_returns_only_its_oldest_unexpired_setup_operation(
    store: CloudRepositoryStore,
) -> None:
    clock = [NOW]
    service = CameraSetupOperationService(store, now=lambda: clock[0])
    created = service.request_source_test(
        session=_session(),
        scope=_scope(),
        agent_installation_id=INSTALLATION,
        camera_id=CAMERA,
        operation_id=SOURCE_OPERATION,
    )
    agent_scope = AgentInstallationScope(
        organization_id=ORG,
        facility_id=FAC,
        site_agent_id=AGENT,
        agent_installation_id=INSTALLATION,
    )

    first = service.poll_next(scope=agent_scope)
    replay = service.poll_next(scope=agent_scope)
    clock[0] = NOW + timedelta(minutes=11)
    expired = service.poll_next(scope=agent_scope)

    assert first == created
    assert replay == created
    assert expired is None


def test_setup_operations_are_scoped_idempotent_and_safe(
    store: CloudRepositoryStore,
) -> None:
    clock = [NOW]
    service = CameraSetupOperationService(store, now=lambda: clock[0])
    source = service.request_source_test(
        session=_session(),
        scope=_scope(),
        agent_installation_id=INSTALLATION,
        camera_id=CAMERA,
        operation_id=SOURCE_OPERATION,
    )
    replay = service.request_source_test(
        session=_session(),
        scope=_scope(),
        agent_installation_id=INSTALLATION,
        camera_id=CAMERA,
        operation_id=SOURCE_OPERATION,
    )
    assert replay == source
    assert source.status is CameraSetupOperationStatus.PENDING

    completed_source = service.record_result(
        scope=_scope(), agent_installation_id=INSTALLATION, result=_source_success(source)
    )
    assert completed_source.status is CameraSetupOperationStatus.SUCCEEDED
    snapshot = service.request_setup_snapshot(
        session=_session(),
        scope=_scope(),
        agent_installation_id=INSTALLATION,
        camera_id=CAMERA,
        operation_id=SNAPSHOT_OPERATION,
        successful_source_test_operation_id=SOURCE_OPERATION,
    )

    unverified_result = SetupSnapshotResult(
        operation_id=snapshot.operation_id,
        scope=snapshot.request.scope,
        terminal_state=SetupOperationTerminalState.SUCCEEDED,
        observed_at=NOW + timedelta(minutes=2),
        fresh_until=NOW + timedelta(minutes=20),
        evidence_id="evd_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    )
    with pytest.raises(CameraSetupOperationError, match="verified setup snapshot"):
        service.record_result(
            scope=_scope(), agent_installation_id=INSTALLATION, result=unverified_result
        )

    with pytest.raises(RepositoryConflictError), store.transaction(_scope()) as transaction:
        transaction.evidence.create(
            camera_id=OTHER_CAMERA,
            setup_operation_id=snapshot.operation_id,
            object_kind=EvidenceObjectKind.SETUP_SNAPSHOT,
            media_type="image/jpeg",
            expected_byte_size=3,
            expected_sha256="b" * 64,
            created_at=NOW,
        )

    with store.transaction(_scope()) as transaction:
        unbound_manifest = transaction.evidence.create(
            camera_id=CAMERA,
            object_kind=EvidenceObjectKind.SETUP_SNAPSHOT,
            media_type="image/jpeg",
            expected_byte_size=3,
            expected_sha256="c" * 64,
            created_at=NOW,
        )
        transaction.evidence.mark_verified(
            unbound_manifest.evidence_id,
            version_id="legacy-version",
            verified_at=NOW + timedelta(minutes=2),
        )
    with pytest.raises(CameraSetupOperationError, match="verified setup snapshot"):
        service.record_result(
            scope=_scope(),
            agent_installation_id=INSTALLATION,
            result=unverified_result.model_copy(
                update={"evidence_id": unbound_manifest.evidence_id}
            ),
        )

    with store.transaction(_scope()) as transaction:
        manifest = transaction.evidence.create(
            camera_id=CAMERA,
            setup_operation_id=snapshot.operation_id,
            object_kind=EvidenceObjectKind.SETUP_SNAPSHOT,
            media_type="image/jpeg",
            expected_byte_size=3,
            expected_sha256="a" * 64,
            created_at=NOW,
        )
        transaction.evidence.mark_verified(
            manifest.evidence_id, version_id="version-1", verified_at=NOW + timedelta(minutes=2)
        )
    verified_result = unverified_result.model_copy(update={"evidence_id": manifest.evidence_id})
    completed_snapshot = service.record_result(
        scope=_scope(), agent_installation_id=INSTALLATION, result=verified_result
    )
    assert completed_snapshot.status is CameraSetupOperationStatus.SUCCEEDED

    with store.transaction(_scope()) as transaction:
        operation_rows = transaction._execute(sa.select(camera_setup_operations)).mappings().all()
        audit_rows = transaction._execute(sa.select(audit_records)).mappings().all()
    persisted = str(
        [dict(row) for row in operation_rows] + [dict(row) for row in audit_rows]
    ).lower()
    assert "rtsp" not in persisted
    assert "presigned" not in persisted
    assert "frame_bytes" not in persisted
    assert {row["action"] for row in audit_rows} >= {
        "camera-setup.source-test.request",
        "camera-setup.snapshot.request",
    }


def test_setup_operations_fail_closed_for_scope_expiry_and_unfresh_source(
    store: CloudRepositoryStore,
) -> None:
    clock = [NOW]
    service = CameraSetupOperationService(store, now=lambda: clock[0])
    with pytest.raises(AuthorizationDeniedError):
        service.request_source_test(
            session=_session(OUTSIDER),
            scope=_scope(),
            agent_installation_id=INSTALLATION,
            camera_id=CAMERA,
            operation_id=SOURCE_OPERATION,
        )
    source = service.request_source_test(
        session=_session(),
        scope=_scope(),
        agent_installation_id=INSTALLATION,
        camera_id=CAMERA,
        operation_id=SOURCE_OPERATION,
    )
    clock[0] = NOW + timedelta(minutes=11)
    assert (
        service.get(
            session=_session(),
            scope=_scope(),
            agent_installation_id=INSTALLATION,
            camera_id=CAMERA,
            operation_id=SOURCE_OPERATION,
        ).status
        is CameraSetupOperationStatus.EXPIRED
    )
    with pytest.raises(CameraSetupOperationError, match="fresh successful source test"):
        service.request_setup_snapshot(
            session=_session(),
            scope=_scope(),
            agent_installation_id=INSTALLATION,
            camera_id=CAMERA,
            operation_id=SNAPSHOT_OPERATION,
            successful_source_test_operation_id=source.operation_id,
        )
    with pytest.raises(AuthorizationDeniedError):
        service.get(
            session=_session(),
            scope=FacilityScope(organization_id=ORG, facility_id=OTHER_FAC),
            agent_installation_id=INSTALLATION,
            camera_id=CAMERA,
            operation_id=SOURCE_OPERATION,
        )


def test_concurrent_replay_cancellation_and_missing_credential_fail_closed(
    store: CloudRepositoryStore,
) -> None:
    service = CameraSetupOperationService(store, now=lambda: NOW)

    def request() -> object:
        return service.request_source_test(
            session=_session(),
            scope=_scope(),
            agent_installation_id=INSTALLATION,
            camera_id=CAMERA,
            operation_id=RETRY_OPERATION,
        )

    with ThreadPoolExecutor(max_workers=2) as executor:
        first, second = tuple(executor.map(lambda _: request(), range(2)))
    assert first == second
    with store.transaction(_scope()) as transaction:
        assert (
            transaction._execute(
                sa.select(sa.func.count())
                .select_from(camera_setup_operations)
                .where(camera_setup_operations.c.operation_id == RETRY_OPERATION)
            ).scalar_one()
            == 1
        )

    cancelled = service.cancel(
        session=_session(),
        scope=_scope(),
        agent_installation_id=INSTALLATION,
        camera_id=CAMERA,
        operation_id=RETRY_OPERATION,
    )
    assert cancelled.status is CameraSetupOperationStatus.CANCELLED
    assert (
        service.cancel(
            session=_session(),
            scope=_scope(),
            agent_installation_id=INSTALLATION,
            camera_id=CAMERA,
            operation_id=RETRY_OPERATION,
        ).status
        is CameraSetupOperationStatus.CANCELLED
    )

    with store.transaction(_scope()) as transaction:
        transaction._execute(
            sa.update(metadata.tables["camera_credentials"])
            .where(metadata.tables["camera_credentials"].c.credential_id == CREDENTIAL)
            .values(status="REVOKED")
        )
    with pytest.raises(CameraSetupOperationError, match="active credential"):
        service.request_source_test(
            session=_session(),
            scope=_scope(),
            agent_installation_id=INSTALLATION,
            camera_id=CAMERA,
            operation_id=NO_CREDENTIAL_OPERATION,
        )


def test_human_api_exposes_only_deferred_setup_operations(store: CloudRepositoryStore) -> None:
    service = CameraSetupOperationService(store, now=lambda: NOW)
    app = create_human_api(_Authenticator(), setup_operations_service=service)
    client = TestClient(app)
    prefix = f"/api/v1/organizations/{ORG}/facilities/{FAC}/agent-installations/{INSTALLATION}/cameras/{CAMERA}"
    response = client.post(
        f"{prefix}/setup/source-test",
        headers={"Authorization": f"Bearer {TEST_TOKEN}"},
        json={"operation_id": SOURCE_OPERATION},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["request"]["request_kind"] == "source_test"
    assert "secret" not in str(body).lower()
    assert "rtsp" not in str(body).lower()
    listed = client.get(
        f"{prefix}/setup-operations",
        headers={"Authorization": f"Bearer {TEST_TOKEN}"},
    )
    assert listed.status_code == 200
    assert [item["request"]["operation_id"] for item in listed.json()] == [
        SOURCE_OPERATION
    ]
    assert "secret" not in listed.text.lower()
    assert "rtsp" not in listed.text.lower()
    routes = {route.path for route in app.routes if isinstance(route, APIRoute)}
    assert not any("setup/results" in route or "source/open" in route for route in routes)
