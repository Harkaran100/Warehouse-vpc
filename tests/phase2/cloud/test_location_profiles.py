from __future__ import annotations

import math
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
from warehouse_vpc.cloud.location_profiles import (
    CameraLocationProfileService,
    LocationProfileError,
    LocationProfileRecord,
)
from warehouse_vpc.cloud.migrations import upgrade_database
from warehouse_vpc.cloud.repositories import CloudRepositoryStore
from warehouse_vpc.cloud.schema import audit_records, camera_location_profiles, metadata
from warehouse_vpc.cloud.setup_operations import CameraSetupOperationService
from warehouse_vpc.contracts.live import (
    FrameSpace,
    LocationProfileContent,
    LocationProfileZone,
    PixelPoint,
    SetupOperationTerminalState,
    SetupSnapshotResult,
    SourceCodec,
    SourceTestFacts,
    SourceTestResult,
)
from warehouse_vpc.contracts.scope import FacilityScope

ORG = "org_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
FAC = "fac_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
OTHER_FAC = "fac_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
USER = "usr_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
OUTSIDER = "usr_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
AGENT = "agent_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
INSTALLATION = "inst_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
CAMERA = "cam_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
CREDENTIAL = "cred_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
SOURCE_OPERATION = "op_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
SNAPSHOT_OPERATION = "op_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
NOW = datetime(2026, 8, 23, 12, 0, tzinfo=UTC)
TEST_TOKEN = "test-token"  # noqa: S105 - synthetic bearer value, never a credential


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
                sa.insert(metadata.tables["camera_credentials"]).values(
                    credential_id=CREDENTIAL,
                    organization_id=ORG,
                    facility_id=FAC,
                    camera_id=CAMERA,
                    credential_version=1,
                    secret_reference="opaque-secret-reference",  # noqa: S106 - inert reference
                    secret_version_reference="opaque-secret-version-reference",  # noqa: S106 - inert reference
                    username_hint="camera-user",
                    rotated_at=NOW,
                    rotated_by_user_id=USER,
                )
            )
        yield CloudRepositoryStore(database)
    finally:
        engine.dispose()


def _content(*, zone_name: str = "Dock", right: float = 100.0) -> LocationProfileContent:
    return LocationProfileContent(
        location_profile_id="camera-west-profile",
        procedure_template_id="W-SAF-004",
        zones=(
            LocationProfileZone(
                zone_id="dock-zone",
                name=zone_name,
                purpose="dock",
                polygon=(
                    PixelPoint(x=0.0, y=0.0),
                    PixelPoint(x=right, y=0.0),
                    PixelPoint(x=right, y=100.0),
                    PixelPoint(x=0.0, y=100.0),
                ),
            ),
        ),
    )


def _completed_setup(
    store: CloudRepositoryStore, *, clock: list[datetime]
) -> tuple[CameraSetupOperationService, str, str]:
    setup = CameraSetupOperationService(store, now=lambda: clock[0])
    source = setup.request_source_test(
        session=_session(),
        scope=_scope(),
        agent_installation_id=INSTALLATION,
        camera_id=CAMERA,
        operation_id=SOURCE_OPERATION,
    )
    setup.record_result(
        scope=_scope(),
        agent_installation_id=INSTALLATION,
        result=SourceTestResult(
            operation_id=source.operation_id,
            scope=source.request.scope,
            terminal_state=SetupOperationTerminalState.SUCCEEDED,
            observed_at=NOW + timedelta(minutes=1),
            fresh_until=NOW + timedelta(minutes=20),
            facts=SourceTestFacts(
                frame_space=FrameSpace(width=1920, height=1080),
                codec=SourceCodec.H264,
                sampled_frame_count=12,
                sampled_cadence_milliseconds=1000,
            ),
        ),
    )
    snapshot = setup.request_setup_snapshot(
        session=_session(),
        scope=_scope(),
        agent_installation_id=INSTALLATION,
        camera_id=CAMERA,
        operation_id=SNAPSHOT_OPERATION,
        successful_source_test_operation_id=SOURCE_OPERATION,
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
            manifest.evidence_id,
            version_id="version-1",
            verified_at=NOW + timedelta(minutes=2),
        )
    setup.record_result(
        scope=_scope(),
        agent_installation_id=INSTALLATION,
        result=SetupSnapshotResult(
            operation_id=snapshot.operation_id,
            scope=snapshot.request.scope,
            terminal_state=SetupOperationTerminalState.SUCCEEDED,
            observed_at=NOW + timedelta(minutes=2),
            fresh_until=NOW + timedelta(minutes=20),
            evidence_id=manifest.evidence_id,
        ),
    )
    return setup, source.operation_id, snapshot.operation_id


def test_location_profiles_are_immutable_scoped_and_audited(
    store: CloudRepositoryStore,
) -> None:
    clock = [NOW]
    _, source_operation, snapshot_operation = _completed_setup(store, clock=clock)
    profiles = CameraLocationProfileService(store, now=lambda: clock[0])

    first = profiles.create(
        session=_session(),
        scope=_scope(),
        camera_id=CAMERA,
        source_test_operation_id=source_operation,
        setup_snapshot_operation_id=snapshot_operation,
        content=_content(),
    )
    second = profiles.create(
        session=_session(),
        scope=_scope(),
        camera_id=CAMERA,
        source_test_operation_id=source_operation,
        setup_snapshot_operation_id=snapshot_operation,
        content=_content(zone_name="Dock receiving"),
    )

    assert first.version == 1
    assert second.version == 2
    assert first.reference().frame_space == FrameSpace(width=1920, height=1080)
    assert first.content_digest != second.content_digest
    assert (
        profiles.get(
            session=_session(),
            scope=_scope(),
            camera_id=CAMERA,
            location_profile_id=first.location_profile_id,
            version=1,
        )
        == first
    )
    assert [
        record.version
        for record in profiles.list_for_camera(session=_session(), scope=_scope(), camera_id=CAMERA)
    ] == [2, 1]

    with pytest.raises(LocationProfileError, match="identity cannot change"):
        profiles.create(
            session=_session(),
            scope=_scope(),
            camera_id=CAMERA,
            source_test_operation_id=source_operation,
            setup_snapshot_operation_id=snapshot_operation,
            content=_content().model_copy(update={"location_profile_id": "another-profile"}),
        )
    with pytest.raises(LocationProfileError, match="conflicts"):
        profiles.create(
            session=_session(),
            scope=_scope(),
            camera_id=CAMERA,
            source_test_operation_id=source_operation,
            setup_snapshot_operation_id=snapshot_operation,
            content=_content(),
        )
    with pytest.raises(AuthorizationDeniedError):
        profiles.list_for_camera(session=_session(OUTSIDER), scope=_scope(), camera_id=CAMERA)
    with pytest.raises(AuthorizationDeniedError):
        profiles.list_for_camera(
            session=_session(),
            scope=FacilityScope(organization_id=ORG, facility_id=OTHER_FAC),
            camera_id=CAMERA,
        )

    with store.transaction(_scope()) as transaction:
        rows = transaction._execute(sa.select(camera_location_profiles)).mappings().all()
        audit = transaction._execute(sa.select(audit_records)).mappings().all()
    assert len(rows) == 2
    assert {row["action"] for row in audit} >= {
        "location-profile.create",
        "location-profile.read",
    }
    persisted = str([dict(row) for row in rows] + [dict(row) for row in audit]).lower()
    assert "rtsp" not in persisted
    assert "secret" not in persisted
    assert "frame_bytes" not in persisted


def test_location_profile_rejects_invalid_stale_and_concurrent_writes(
    store: CloudRepositoryStore,
) -> None:
    clock = [NOW]
    _, source_operation, snapshot_operation = _completed_setup(store, clock=clock)
    profiles = CameraLocationProfileService(store, now=lambda: clock[0])

    with pytest.raises(LocationProfileError, match="outside"):
        profiles.create(
            session=_session(),
            scope=_scope(),
            camera_id=CAMERA,
            source_test_operation_id=source_operation,
            setup_snapshot_operation_id=snapshot_operation,
            content=_content(right=1921.0),
        )
    with pytest.raises(ValueError, match="negative zero"):
        LocationProfileContent(
            location_profile_id="camera-west-profile",
            procedure_template_id="W-SAF-004",
            zones=(
                LocationProfileZone(
                    zone_id="negative-zero",
                    name="Negative zero",
                    purpose="other",
                    polygon=(
                        PixelPoint(x=-0.0, y=0.0),
                        PixelPoint(x=100.0, y=0.0),
                        PixelPoint(x=0.0, y=100.0),
                    ),
                ),
            ),
        )
    with pytest.raises(ValueError, match="finite"):
        LocationProfileContent(
            location_profile_id="camera-west-profile",
            procedure_template_id="W-SAF-004",
            zones=(
                LocationProfileZone(
                    zone_id="non-finite",
                    name="Non finite",
                    purpose="other",
                    polygon=(
                        PixelPoint(x=math.nan, y=0.0),
                        PixelPoint(x=100.0, y=0.0),
                        PixelPoint(x=0.0, y=100.0),
                    ),
                ),
            ),
        )
    with pytest.raises(ValueError, match="names must be unique"):
        LocationProfileContent(
            location_profile_id="camera-west-profile",
            procedure_template_id="W-SAF-004",
            zones=(
                _content().zones[0],
                LocationProfileZone(
                    zone_id="second-dock-zone",
                    name="dock",
                    purpose="dock",
                    polygon=(
                        PixelPoint(x=200.0, y=0.0),
                        PixelPoint(x=300.0, y=0.0),
                        PixelPoint(x=200.0, y=100.0),
                    ),
                ),
            ),
        )
    with pytest.raises(LocationProfileError, match="geometry is invalid"):
        profiles.create(
            session=_session(),
            scope=_scope(),
            camera_id=CAMERA,
            source_test_operation_id=source_operation,
            setup_snapshot_operation_id=snapshot_operation,
            content=LocationProfileContent(
                location_profile_id="camera-west-profile",
                procedure_template_id="W-SAF-004",
                zones=(
                    LocationProfileZone(
                        zone_id="bow-tie",
                        name="Bow tie",
                        purpose="other",
                        polygon=(
                            PixelPoint(x=0.0, y=0.0),
                            PixelPoint(x=100.0, y=100.0),
                            PixelPoint(x=100.0, y=0.0),
                            PixelPoint(x=0.0, y=100.0),
                        ),
                    ),
                ),
            ),
        )
    with pytest.raises(LocationProfileError, match="provenance"):
        profiles.create(
            session=_session(),
            scope=_scope(),
            camera_id=CAMERA,
            source_test_operation_id=snapshot_operation,
            setup_snapshot_operation_id=source_operation,
            content=_content(),
        )

    def create(number: int) -> LocationProfileRecord:
        return profiles.create(
            session=_session(),
            scope=_scope(),
            camera_id=CAMERA,
            source_test_operation_id=source_operation,
            setup_snapshot_operation_id=snapshot_operation,
            content=_content(zone_name=f"Dock {number}"),
        )

    with ThreadPoolExecutor(max_workers=2) as executor:
        records = tuple(executor.map(create, range(2)))
    assert sorted(record.version for record in records) == [1, 2]
    clock[0] = NOW + timedelta(minutes=21)
    with pytest.raises(LocationProfileError, match="fresh successful source test"):
        create(3)


def test_human_api_exposes_create_and_historical_reads_only(
    store: CloudRepositoryStore,
) -> None:
    clock = [NOW]
    _, source_operation, snapshot_operation = _completed_setup(store, clock=clock)
    profiles = CameraLocationProfileService(store, now=lambda: clock[0])
    app = create_human_api(_Authenticator(), location_profile_service=profiles)
    client = TestClient(app)
    prefix = f"/api/v1/organizations/{ORG}/facilities/{FAC}/cameras/{CAMERA}/location-profiles"

    response = client.post(
        prefix,
        headers={"Authorization": f"Bearer {TEST_TOKEN}"},
        json={
            "source_test_operation_id": source_operation,
            "setup_snapshot_operation_id": snapshot_operation,
            "content": _content().model_dump(mode="json"),
        },
    )
    assert response.status_code == 200
    assert response.json()["version"] == 1
    assert client.get(prefix, headers={"Authorization": f"Bearer {TEST_TOKEN}"}).status_code == 200
    assert (
        client.get(
            f"{prefix}/camera-west-profile/versions/1",
            headers={"Authorization": f"Bearer {TEST_TOKEN}"},
        ).status_code
        == 200
    )
    methods = {
        (route.path, method)
        for route in app.routes
        if isinstance(route, APIRoute)
        for method in (route.methods or set())
    }
    assert (prefix, "PUT") not in methods
    assert (prefix, "PATCH") not in methods
    assert (prefix, "DELETE") not in methods
