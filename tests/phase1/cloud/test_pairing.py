from __future__ import annotations

import base64
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from warehouse_vpc.cloud.auth import AuthenticatedHumanSession
from warehouse_vpc.cloud.database import CloudDatabaseConfig, create_cloud_engine
from warehouse_vpc.cloud.migrations import upgrade_database
from warehouse_vpc.cloud.pairing import (
    MAX_FAILED_ATTEMPTS,
    AwsIotCertificateIssuer,
    ConfirmedPairing,
    IssuedDeviceCertificate,
    PairingChallengeService,
    PairingChallengeStatus,
    PairingError,
    PendingPairing,
)
from warehouse_vpc.cloud.repositories import CloudRepositoryStore
from warehouse_vpc.cloud.schema import agent_installations, metadata, pairing_challenges
from warehouse_vpc.contracts.scope import AgentInstallationScope, FacilityScope

ORG_A = "org_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
ORG_B = "org_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
FAC_A = "fac_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
FAC_B = "fac_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
ADMIN_A = "usr_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
AGENT_A = "agent_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
AGENT_B = "agent_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
INST_A = "inst_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
INST_B = "inst_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
NOW = datetime.now(UTC)
CERTIFICATE = (
    "-----BEGIN CERTIFICATE-----\n"
    f"{base64.b64encode(b'c' * 64).decode('ascii')}\n"
    "-----END CERTIFICATE-----\n"
)


class _Issuer:
    def __init__(self, expected_csr: str) -> None:
        self._expected_csr = expected_csr
        self.calls = 0

    def issue(
        self,
        certificate_signing_request: str,
        scope: AgentInstallationScope,
    ) -> IssuedDeviceCertificate:
        assert certificate_signing_request == self._expected_csr
        assert scope.agent_installation_id in {INST_A, INST_B}
        self.calls += 1
        return IssuedDeviceCertificate(
            CERTIFICATE,
            "control.example.test",
            "a" * 64,
            "arn:aws:iot:ca-central-1:123456789012:cert/" + "a" * 64,
        )

    def activate(self, issued: IssuedDeviceCertificate, scope: AgentInstallationScope) -> None:
        del issued, scope

    def discard(self, issued: IssuedDeviceCertificate) -> None:
        del issued


class _FailingIssuer:
    def issue(
        self,
        certificate_signing_request: str,
        scope: AgentInstallationScope,
    ) -> IssuedDeviceCertificate:
        del certificate_signing_request, scope
        raise RuntimeError("provider request failed with sensitive detail")

    def activate(self, issued: IssuedDeviceCertificate, scope: AgentInstallationScope) -> None:
        del issued, scope

    def discard(self, issued: IssuedDeviceCertificate) -> None:
        del issued


class _InterruptedActivationIssuer(_Issuer):
    def __init__(self, expected_csr: str) -> None:
        super().__init__(expected_csr)
        self.activation_attempts = 0

    def activate(self, issued: IssuedDeviceCertificate, scope: AgentInstallationScope) -> None:
        del issued, scope
        self.activation_attempts += 1
        if self.activation_attempts == 1:
            raise RuntimeError("synthetic provider interruption")


class _AwsIotClient:
    def __init__(self) -> None:
        self.request: dict[str, object] | None = None

    def create_certificate_from_csr(self, **request: object) -> dict[str, str]:
        self.request = request
        return {
            "certificatePem": CERTIFICATE,
            "certificateId": "b" * 64,
            "certificateArn": "arn:aws:iot:ca-central-1:123456789012:cert/" + "b" * 64,
        }

    def list_certificates(self, **request: object) -> dict[str, object]:
        del request
        return {"certificates": []}

    def create_policy(self, **request: object) -> None:
        self.policy_request = request

    def attach_policy(self, **request: object) -> None:
        self.attach_request = request

    def update_certificate(self, **request: object) -> None:
        self.update_request = request

    def delete_certificate(self, **request: object) -> None:
        self.delete_request = request


def _csr() -> str:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    request = (
        x509.CertificateSigningRequestBuilder()
        .subject_name(x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "agent")]))
        .sign(key, hashes.SHA256())
    )
    return base64.b64encode(request.public_bytes(serialization.Encoding.DER)).decode("ascii")


@pytest.fixture(scope="module")
def valid_csr() -> str:
    return _csr()


def _session() -> AuthenticatedHumanSession:
    return AuthenticatedHumanSession(
        user_id=ADMIN_A,
        issued_at=NOW - timedelta(minutes=1),
        expires_at=NOW + timedelta(minutes=14),
        authenticated_at=NOW - timedelta(hours=1),
    )


def _scope(facility_id: str = FAC_A) -> FacilityScope:
    return FacilityScope(organization_id=ORG_A, facility_id=facility_id)


def _seed(database_url: str) -> CloudRepositoryStore:
    config = CloudDatabaseConfig(database_url=database_url)
    upgrade_database(config)
    engine = create_cloud_engine(config)
    try:
        with engine.begin() as connection:
            connection.execute(
                sa.insert(metadata.tables["organizations"]),
                [
                    {"organization_id": ORG_A, "display_name": "Tenant A"},
                    {"organization_id": ORG_B, "display_name": "Tenant B"},
                ],
            )
            connection.execute(
                sa.insert(metadata.tables["users"]).values(
                    user_id=ADMIN_A,
                    identity_provider_issuer="https://identity.example.test/pool",
                    identity_provider_subject="subject-a",
                )
            )
            connection.execute(
                sa.insert(metadata.tables["facilities"]),
                [
                    {
                        "organization_id": ORG_A,
                        "facility_id": FAC_A,
                        "display_name": "Facility A",
                        "time_zone": "America/Toronto",
                    },
                    {
                        "organization_id": ORG_A,
                        "facility_id": FAC_B,
                        "display_name": "Facility B",
                        "time_zone": "America/Toronto",
                    },
                ],
            )
            connection.execute(
                sa.insert(metadata.tables["organization_memberships"]).values(
                    organization_id=ORG_A, user_id=ADMIN_A
                )
            )
            connection.execute(
                sa.insert(metadata.tables["organization_role_assignments"]).values(
                    organization_id=ORG_A, user_id=ADMIN_A
                )
            )
            connection.execute(
                sa.insert(metadata.tables["site_agents"]),
                [
                    {
                        "organization_id": ORG_A,
                        "facility_id": FAC_A,
                        "site_agent_id": AGENT_A,
                        "display_name": "Agent A",
                    },
                    {
                        "organization_id": ORG_A,
                        "facility_id": FAC_B,
                        "site_agent_id": AGENT_B,
                        "display_name": "Agent B",
                    },
                ],
            )
    finally:
        engine.dispose()
    return CloudRepositoryStore(config)


def _row(database_url: str) -> sa.RowMapping:
    engine = create_cloud_engine(CloudDatabaseConfig(database_url=database_url))
    try:
        with engine.connect() as connection:
            return connection.execute(sa.select(pairing_challenges)).mappings().one()
    finally:
        engine.dispose()


def test_confirmed_pairing_is_single_use_idempotent_and_audited(
    isolated_cloud_database_url: str,
    valid_csr: str,
) -> None:
    with _seed(isolated_cloud_database_url) as store:
        service = PairingChallengeService(store, now=lambda: NOW)
        challenge = service.create(session=_session(), scope=_scope(), site_agent_id=AGENT_A)

        first = service.consume(
            challenge=challenge.challenge,
            agent_installation_id=INST_A,
            certificate_signing_request=valid_csr,
        )
        retry = service.consume(
            challenge=challenge.challenge,
            agent_installation_id=INST_A,
            certificate_signing_request=valid_csr,
        )
        assert isinstance(first, PendingPairing)
        assert retry == first
        with pytest.raises(PairingError, match="pairing request was rejected"):
            service.consume(
                challenge=challenge.challenge,
                agent_installation_id=INST_B,
                certificate_signing_request=valid_csr,
            )

        issuer = _Issuer(valid_csr)
        with ThreadPoolExecutor(max_workers=2) as executor:
            confirmations = list(
                executor.map(
                    lambda _: service.confirm(
                        session=_session(),
                        scope=_scope(),
                        agent_installation_id=INST_A,
                        issuer=issuer,
                    ),
                    range(2),
                )
            )
        confirmed = confirmations[0]
        assert confirmed == ConfirmedPairing(
            assigned_scope=AgentInstallationScope(
                organization_id=ORG_A,
                facility_id=FAC_A,
                site_agent_id=AGENT_A,
                agent_installation_id=INST_A,
            ),
            device_certificate=CERTIFICATE,
            control_endpoint="control.example.test",
            certificate_principal="a" * 64,
        )
        assert confirmations == [confirmed, confirmed]
        assert issuer.calls == 1
        assert (
            service.confirm(
                session=_session(), scope=_scope(), agent_installation_id=INST_A, issuer=issuer
            )
            == confirmed
        )
        assert (
            service.consume(
                challenge=challenge.challenge,
                agent_installation_id=INST_A,
                certificate_signing_request=valid_csr,
            )
            == confirmed
        )
        assert issuer.calls == 1

    row = _row(isolated_cloud_database_url)
    assert row["status"] == PairingChallengeStatus.CONFIRMED.value
    assert row["challenge_digest"] != challenge.challenge
    assert row["certificate_signing_request"] == valid_csr


def test_expired_challenge_and_pending_confirmation_are_irrevocable(
    isolated_cloud_database_url: str,
    valid_csr: str,
) -> None:
    clock = [NOW]
    with _seed(isolated_cloud_database_url) as store:
        service = PairingChallengeService(store, now=lambda: clock[0])
        expired = service.create(session=_session(), scope=_scope(), site_agent_id=AGENT_A)
        clock[0] += timedelta(minutes=15)
        with pytest.raises(PairingError, match="pairing request was rejected"):
            service.consume(
                challenge=expired.challenge,
                agent_installation_id=INST_A,
                certificate_signing_request=valid_csr,
            )
        engine = create_cloud_engine(CloudDatabaseConfig(database_url=isolated_cloud_database_url))
        try:
            with engine.connect() as connection:
                assert (
                    connection.execute(
                        sa.select(pairing_challenges.c.status).where(
                            pairing_challenges.c.challenge_digest != ""
                        )
                    ).scalar_one()
                    == PairingChallengeStatus.EXPIRED.value
                )
        finally:
            engine.dispose()

        fresh = service.create(session=_session(), scope=_scope(), site_agent_id=AGENT_A)
        assert isinstance(
            service.consume(
                challenge=fresh.challenge,
                agent_installation_id=INST_A,
                certificate_signing_request=valid_csr,
            ),
            PendingPairing,
        )
        clock[0] += timedelta(minutes=15)
        with pytest.raises(PairingError, match="pairing operation could not be completed"):
            service.confirm(
                session=_session(),
                scope=_scope(),
                agent_installation_id=INST_A,
                issuer=_Issuer(valid_csr),
            )
        engine = create_cloud_engine(CloudDatabaseConfig(database_url=isolated_cloud_database_url))
        try:
            with engine.connect() as connection:
                assert (
                    connection.execute(
                        sa.select(agent_installations.c.pairing_state).where(
                            agent_installations.c.agent_installation_id == INST_A
                        )
                    ).scalar_one()
                    == "UNPAIRED"
                )
        finally:
            engine.dispose()
        retry_challenge = service.create(session=_session(), scope=_scope(), site_agent_id=AGENT_A)
        assert isinstance(
            service.consume(
                challenge=retry_challenge.challenge,
                agent_installation_id=INST_A,
                certificate_signing_request=valid_csr,
            ),
            PendingPairing,
        )


def test_interrupted_activation_resumes_the_one_durable_issued_certificate(
    isolated_cloud_database_url: str,
    valid_csr: str,
) -> None:
    with _seed(isolated_cloud_database_url) as store:
        service = PairingChallengeService(store, now=lambda: NOW)
        challenge = service.create(session=_session(), scope=_scope(), site_agent_id=AGENT_A)
        service.consume(
            challenge=challenge.challenge,
            agent_installation_id=INST_A,
            certificate_signing_request=valid_csr,
        )
        issuer = _InterruptedActivationIssuer(valid_csr)
        with pytest.raises(PairingError, match="pairing operation could not be completed"):
            service.confirm(
                session=_session(), scope=_scope(), agent_installation_id=INST_A, issuer=issuer
            )
        assert _row(isolated_cloud_database_url)["transport_state"] == "ISSUED"
        recovered = service.confirm(
            session=_session(), scope=_scope(), agent_installation_id=INST_A, issuer=issuer
        )
        assert recovered.agent_installation_id == INST_A
        assert issuer.calls == 1
        assert issuer.activation_attempts == 2


def test_brute_force_locks_only_the_specific_challenge(
    isolated_cloud_database_url: str,
    valid_csr: str,
) -> None:
    with _seed(isolated_cloud_database_url) as store:
        service = PairingChallengeService(store, now=lambda: NOW)
        challenge = service.create(session=_session(), scope=_scope(), site_agent_id=AGENT_A)
        for _ in range(MAX_FAILED_ATTEMPTS):
            with pytest.raises(PairingError, match="pairing request was rejected"):
                service.consume(
                    challenge=challenge.challenge,
                    agent_installation_id=INST_A,
                    certificate_signing_request="not-a-csr",
                )
        row = _row(isolated_cloud_database_url)
        assert row["failed_attempts"] == MAX_FAILED_ATTEMPTS
        assert row["status"] == PairingChallengeStatus.LOCKED.value
        with pytest.raises(PairingError, match="pairing request was rejected"):
            service.consume(
                challenge=challenge.challenge,
                agent_installation_id=INST_A,
                certificate_signing_request=valid_csr,
            )
        fresh = service.create(session=_session(), scope=_scope(), site_agent_id=AGENT_A)
        assert isinstance(
            service.consume(
                challenge=fresh.challenge,
                agent_installation_id=INST_A,
                certificate_signing_request=valid_csr,
            ),
            PendingPairing,
        )


def test_issuer_failure_is_generic_and_leaves_pairing_pending_for_retry(
    isolated_cloud_database_url: str,
    valid_csr: str,
) -> None:
    with _seed(isolated_cloud_database_url) as store:
        service = PairingChallengeService(store, now=lambda: NOW)
        challenge = service.create(session=_session(), scope=_scope(), site_agent_id=AGENT_A)
        service.consume(
            challenge=challenge.challenge,
            agent_installation_id=INST_A,
            certificate_signing_request=valid_csr,
        )
        with pytest.raises(PairingError, match="pairing operation could not be completed"):
            service.confirm(
                session=_session(),
                scope=_scope(),
                agent_installation_id=INST_A,
                issuer=_FailingIssuer(),
            )
        assert _row(isolated_cloud_database_url)["status"] == PairingChallengeStatus.PENDING.value
        assert (
            service.confirm(
                session=_session(),
                scope=_scope(),
                agent_installation_id=INST_A,
                issuer=_Issuer(valid_csr),
            ).agent_installation_id
            == INST_A
        )


def test_aws_iot_issuer_accepts_only_its_public_response(
    valid_csr: str,
) -> None:
    client = _AwsIotClient()
    issuer = AwsIotCertificateIssuer(client, control_endpoint="control.example.test")

    scope = AgentInstallationScope(
        organization_id=ORG_A,
        facility_id=FAC_A,
        site_agent_id=AGENT_A,
        agent_installation_id=INST_A,
    )
    issued = issuer.issue(valid_csr, scope)
    assert issued == IssuedDeviceCertificate(
        CERTIFICATE,
        "control.example.test",
        "b" * 64,
        "arn:aws:iot:ca-central-1:123456789012:cert/" + "b" * 64,
    )
    assert client.request is not None
    assert client.request["setAsActive"] is False
    assert str(client.request["certificateSigningRequest"]).startswith("-----BEGIN CERTIFICATE REQUEST-----")
    issuer.activate(issued, scope)
    assert client.attach_request["policyName"] == f"warehouse-vpc-agent-{INST_A}"
    assert client.update_request == {"certificateId": "b" * 64, "newStatus": "ACTIVE"}
    policy = json.loads(str(client.policy_request["policyDocument"]))
    resources = {
        statement["Resource"]
        for statement in policy["Statement"]
    }
    assert all("*" not in resource for resource in resources)
    assert all(INST_A in resource for resource in resources)
    assert all("${AWS::" not in resource for resource in resources)


def test_database_rejects_locked_status_before_the_fifth_failure(
    isolated_cloud_database_url: str,
) -> None:
    with _seed(isolated_cloud_database_url):
        engine = create_cloud_engine(CloudDatabaseConfig(database_url=isolated_cloud_database_url))
        try:
            with pytest.raises(sa.exc.IntegrityError), engine.begin() as connection:
                connection.execute(
                    sa.insert(pairing_challenges).values(
                        challenge_digest="f" * 64,
                        organization_id=ORG_A,
                        facility_id=FAC_A,
                        site_agent_id=AGENT_A,
                        created_by_user_id=ADMIN_A,
                        status=PairingChallengeStatus.LOCKED.value,
                        failed_attempts=MAX_FAILED_ATTEMPTS - 1,
                        expires_at=NOW + timedelta(minutes=15),
                    )
                )
        finally:
            engine.dispose()


def test_concurrent_consume_and_wrong_facility_preserve_one_binding(
    isolated_cloud_database_url: str,
    valid_csr: str,
) -> None:
    with _seed(isolated_cloud_database_url) as store:
        service = PairingChallengeService(store, now=lambda: NOW)
        challenge = service.create(session=_session(), scope=_scope(), site_agent_id=AGENT_A)

        def consume(installation_id: str) -> PendingPairing | ConfirmedPairing | None:
            try:
                return service.consume(
                    challenge=challenge.challenge,
                    agent_installation_id=installation_id,
                    certificate_signing_request=valid_csr,
                )
            except PairingError:
                return None

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(consume, (INST_A, INST_B)))
        assert sum(result is not None for result in results) == 1
        winning_installation = INST_A if results[0] is not None else INST_B

        with pytest.raises(PairingError, match="pairing operation could not be completed"):
            service.confirm(
                session=_session(),
                scope=_scope(FAC_B),
                agent_installation_id=winning_installation,
                issuer=_Issuer(valid_csr),
            )
        assert (
            service.confirm(
                session=_session(),
                scope=_scope(),
                agent_installation_id=winning_installation,
                issuer=_Issuer(valid_csr),
            ).agent_installation_id
            == winning_installation
        )
