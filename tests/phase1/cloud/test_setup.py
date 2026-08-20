"""P1-037 browser setup boundary tests."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Never

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient

from warehouse_vpc.cloud.api import create_human_api
from warehouse_vpc.cloud.auth import AuthenticatedHumanSession
from warehouse_vpc.cloud.authorization import AuthorizationDeniedError, HumanAction
from warehouse_vpc.cloud.credentials import StoredCredentialSecret
from warehouse_vpc.cloud.database import CloudDatabaseConfig, create_cloud_engine
from warehouse_vpc.cloud.pairing import (
    ConfirmedPairing,
    CreatedPairingChallenge,
    PairingChallengeService,
)
from warehouse_vpc.cloud.repositories import (
    CameraRecord,
    CameraStatus,
    CloudRepositoryStore,
    SiteAgentRecord,
)
from warehouse_vpc.cloud.schema import metadata
from warehouse_vpc.cloud.setup import FacilitySetup, FacilitySetupService
from warehouse_vpc.contracts.credentials import CameraCredentialMetadata
from warehouse_vpc.contracts.scope import AgentInstallationScope, FacilityScope

ORG = "org_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
OTHER_ORG = "org_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
FAC = "fac_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
OTHER_FAC = "fac_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
ADMIN = "usr_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
OUTSIDER = "usr_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
AGENT = "agent_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
CAMERA = "cam_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
INSTALLATION = "inst_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
TOKEN = "synthetic.setup.token"  # noqa: S105 - deliberate test fixture
NOW = datetime.now(UTC)


class _Authenticator:
    def __init__(self, session: AuthenticatedHumanSession) -> None:
        self._session = session

    def authenticate(self, access_token: str) -> AuthenticatedHumanSession:
        assert access_token == TOKEN
        return self._session


class _Issuer:
    def issue(self, *args: object, **kwargs: object) -> Never:
        del args, kwargs
        raise AssertionError("this test never confirms a real pairing")

    def activate(self, *args: object, **kwargs: object) -> Never:
        del args, kwargs
        raise AssertionError("this test never confirms a real pairing")

    def discard(self, *args: object, **kwargs: object) -> None:
        del args, kwargs


class _SecretStore:
    def create(self, **kwargs: object) -> StoredCredentialSecret:
        del kwargs
        return StoredCredentialSecret("arn:example:credential", "v1")

    def replace(self, **kwargs: object) -> StoredCredentialSecret:
        del kwargs
        return StoredCredentialSecret("arn:example:credential", "v2")

    def delete(self, **kwargs: object) -> None:
        del kwargs

    def restore(self, **kwargs: object) -> None:
        del kwargs

    def read(self, **kwargs: object) -> bytes:
        del kwargs
        return b"unused"


def _session(user_id: str = ADMIN) -> AuthenticatedHumanSession:
    return AuthenticatedHumanSession(
        user_id=user_id,
        issued_at=NOW - timedelta(minutes=1),
        expires_at=NOW + timedelta(minutes=14),
        authenticated_at=NOW - timedelta(hours=1),
    )


def _seed(database_url: str) -> CloudRepositoryStore:
    config = CloudDatabaseConfig(database_url=database_url)
    from warehouse_vpc.cloud.migrations import upgrade_database

    upgrade_database(config)
    engine = create_cloud_engine(config)
    try:
        with engine.begin() as connection:
            connection.execute(sa.insert(metadata.tables["organizations"]), [
                {"organization_id": ORG, "display_name": "Tenant"},
                {"organization_id": OTHER_ORG, "display_name": "Other"},
            ])
            connection.execute(sa.insert(metadata.tables["users"]), [
                {
                    "user_id": ADMIN,
                    "identity_provider_issuer": "https://identity.example.test",
                    "identity_provider_subject": "admin",
                },
                {
                    "user_id": OUTSIDER,
                    "identity_provider_issuer": "https://identity.example.test",
                    "identity_provider_subject": "outsider",
                },
            ])
            connection.execute(sa.insert(metadata.tables["facilities"]), [
                {
                    "organization_id": ORG,
                    "facility_id": FAC,
                    "display_name": "Facility",
                    "time_zone": "America/Toronto",
                },
                {
                    "organization_id": OTHER_ORG,
                    "facility_id": OTHER_FAC,
                    "display_name": "Other facility",
                    "time_zone": "America/New_York",
                },
            ])
            connection.execute(sa.insert(metadata.tables["organization_memberships"]).values(
                organization_id=ORG, user_id=ADMIN
            ))
            connection.execute(sa.insert(metadata.tables["organization_role_assignments"]).values(
                organization_id=ORG, user_id=ADMIN
            ))
    finally:
        engine.dispose()
    return CloudRepositoryStore(config)


def test_setup_service_reuses_scoped_domain_records_and_never_retains_challenge_plaintext(
    isolated_cloud_database_url: str,
) -> None:
    with _seed(isolated_cloud_database_url) as store:
        pairing = PairingChallengeService(store, now=lambda: NOW)
        service = FacilitySetupService(store, pairing, _Issuer())
        scope = FacilityScope(organization_id=ORG, facility_id=FAC)

        agent = service.create_site_agent(
            session=_session(), scope=scope, display_name="Edge agent"
        )
        camera = service.create_camera(
            session=_session(),
            scope=scope,
            display_name="Dock camera",
            time_zone="America/Toronto",
            frame_width=1920,
            frame_height=1080,
        )
        created = service.create_pairing_challenge(
            session=_session(), scope=scope, site_agent_id=agent.site_agent_id
        )
        overview = service.overview(session=_session(), scope=scope)

        assert overview.site_agents == (agent,)
        assert overview.cameras == (camera,)
        assert overview.pairing_challenges[0].status == "ACTIVE"
        assert overview.pairing_challenges[0].site_agent_id == agent.site_agent_id
        assert created.challenge not in repr(overview)
        assert created.challenge not in str(overview.pairing_challenges)

        with pytest.raises(AuthorizationDeniedError):
            service.create_camera(
                session=_session(OUTSIDER),
                scope=scope,
                display_name="Attacker camera",
                time_zone="America/Toronto",
                frame_width=None,
                frame_height=None,
            )
        engine = create_cloud_engine(CloudDatabaseConfig(isolated_cloud_database_url))
        try:
            with engine.connect() as connection:
                actions = list(
                    connection.execute(sa.select(metadata.tables["audit_records"].c.action)).scalars()
                )
        finally:
            engine.dispose()
        assert actions == [
            HumanAction.SITE_AGENT_CREATE.value,
            HumanAction.CAMERA_CREATE.value,
            HumanAction.PAIRING_CREATE.value,
        ]


class _SetupService:
    def __init__(self) -> None:
        self.scopes: list[FacilityScope] = []

    def overview(self, *, scope: FacilityScope, **kwargs: object) -> FacilitySetup:
        del kwargs
        self.scopes.append(scope)
        return FacilitySetup(
            cameras=(
                CameraRecord(
                    camera_id=CAMERA,
                    organization_id=ORG,
                    facility_id=FAC,
                    display_name="Camera",
                    time_zone="America/Toronto",
                    frame_width=1920,
                    frame_height=1080,
                    status=CameraStatus.REGISTERED,
                    created_at=NOW,
                    updated_at=NOW,
                    schema_version=1,
                ),
            ),
            site_agents=(
                SiteAgentRecord(
                    site_agent_id=AGENT,
                    organization_id=ORG,
                    facility_id=FAC,
                    display_name="Agent",
                    created_at=NOW,
                    updated_at=NOW,
                    schema_version=1,
                ),
            ),
            installations=(),
            pairing_challenges=(),
        )

    def create_site_agent(self, *, scope: FacilityScope, **kwargs: object) -> SiteAgentRecord:
        del kwargs
        self.scopes.append(scope)
        return self.overview(scope=scope).site_agents[0]

    def create_camera(self, *, scope: FacilityScope, **kwargs: object) -> CameraRecord:
        del kwargs
        self.scopes.append(scope)
        return self.overview(scope=scope).cameras[0]

    def create_pairing_challenge(
        self, *, scope: FacilityScope, **kwargs: object
    ) -> CreatedPairingChallenge:
        del kwargs
        self.scopes.append(scope)
        return CreatedPairingChallenge("enrollment-canary-value", NOW + timedelta(minutes=15))

    def confirm_pairing(self, *, scope: FacilityScope, **kwargs: object) -> ConfirmedPairing:
        del kwargs
        self.scopes.append(scope)
        return ConfirmedPairing(
            assigned_scope=AgentInstallationScope(
                organization_id=ORG,
                facility_id=FAC,
                site_agent_id=AGENT,
                agent_installation_id=INSTALLATION,
            ),
            device_certificate="-----BEGIN CERTIFICATE-----private-to-agent-----END CERTIFICATE-----",
            control_endpoint="example-ats.iot.us-east-1.amazonaws.com",
            certificate_principal="a" * 64,
        )


class _CredentialService:
    def list_metadata(self, **kwargs: object) -> tuple[CameraCredentialMetadata, ...]:
        del kwargs
        return ()

    def create(self, **kwargs: object) -> Never:
        del kwargs
        raise AssertionError("not called")

    def replace(self, **kwargs: object) -> Never:
        del kwargs
        raise AssertionError("not called")

    def revoke(self, **kwargs: object) -> Never:
        del kwargs
        raise AssertionError("not called")


def test_setup_http_routes_use_server_scope_and_filter_pairing_certificate_material() -> None:
    setup = _SetupService()
    client = TestClient(
        create_human_api(
            _Authenticator(_session()),
            setup_service=setup,  # type: ignore[arg-type]
            credential_service=_CredentialService(),  # type: ignore[arg-type]
        )
    )
    headers = {"Authorization": f"Bearer {TOKEN}"}
    prefix = f"/api/v1/organizations/{ORG}/facilities/{FAC}"

    overview = client.get(f"{prefix}/setup", headers=headers)
    assert overview.status_code == 200
    assert overview.json()["cameras"][0]["credential"] is None
    assert "enrollment-canary-value" not in overview.text
    assert "private-to-agent" not in overview.text

    challenge = client.post(
        f"{prefix}/site-agents/{AGENT}/pairing-challenges", headers=headers
    )
    assert challenge.status_code == 200
    assert challenge.json()["challenge"] == "enrollment-canary-value"

    confirmed = client.post(
        f"{prefix}/agent-installations/{INSTALLATION}/confirm", headers=headers
    )
    assert confirmed.status_code == 200
    assert confirmed.json() == {
        "agent_installation_id": INSTALLATION,
        "site_agent_id": AGENT,
        "pairing_state": "PAIRED",
    }
    assert "private-to-agent" not in confirmed.text
    assert all(scope == FacilityScope(organization_id=ORG, facility_id=FAC) for scope in setup.scopes)
