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
from warehouse_vpc.cloud.schema import (
    agent_device_certificates,
    agent_installations,
    agent_trust_operations,
    metadata,
    pairing_challenges,
)
from warehouse_vpc.cloud.trust_lifecycle import (
    AgentTrustLifecycleService,
    RotationCutoverExpiredError,
)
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


def _device_certificate() -> str:
    """Return parseable public material, as AWS IoT would issue in production."""

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "test-device")])
    return (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(NOW - timedelta(days=1))
        .not_valid_after(NOW + timedelta(days=30))
        .sign(key, hashes.SHA256())
        .public_bytes(serialization.Encoding.PEM)
        .decode("ascii")
    )


CERTIFICATE = _device_certificate()


class _Issuer:
    def __init__(self, expected_csr: str) -> None:
        self._expected_csr = expected_csr
        self._certificate = _device_certificate()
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
            self._certificate,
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


class _RotationIssuer(_Issuer):
    def __init__(self, expected_csr: str) -> None:
        super().__init__(expected_csr)
        self.deactivated: list[tuple[str, str]] = []

    def issue(
        self,
        certificate_signing_request: str,
        scope: AgentInstallationScope,
    ) -> IssuedDeviceCertificate:
        assert certificate_signing_request == self._expected_csr
        assert scope.agent_installation_id == INST_A
        self.calls += 1
        return IssuedDeviceCertificate(
            self._certificate,
            "control.example.test",
            "b" * 64,
            "arn:aws:iot:ca-central-1:123456789012:cert/" + "b" * 64,
        )

    def deactivate(self, *, certificate_principal: str, certificate_arn: str) -> None:
        self.deactivated.append((certificate_principal, certificate_arn))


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


class ResourceAlreadyExistsException(Exception):
    """Provider-shaped conflict used to exercise policy convergence."""


class _ExistingAwsIotClient(_AwsIotClient):
    def __init__(self, current_policy: object) -> None:
        super().__init__()
        self.current_policy = current_policy
        self.deleted_versions: list[dict[str, object]] = []
        self.policy_version_request: dict[str, object] | None = None

    def create_policy(self, **request: object) -> None:
        self.policy_request = request
        raise ResourceAlreadyExistsException

    def get_policy(self, **request: object) -> dict[str, str]:
        assert request["policyName"] == f"warehouse-vpc-agent-{INST_A}"
        return {"defaultVersionId": "3"}

    def get_policy_version(self, **request: object) -> dict[str, str]:
        assert request == {
            "policyName": f"warehouse-vpc-agent-{INST_A}",
            "policyVersionId": "3",
        }
        return {"policyDocument": json.dumps(self.current_policy)}

    def list_policy_versions(self, **request: object) -> dict[str, object]:
        assert request["policyName"] == f"warehouse-vpc-agent-{INST_A}"
        return {
            "policyVersions": [
                {"versionId": "2", "isDefaultVersion": False},
                {"versionId": "3", "isDefaultVersion": True},
            ]
        }

    def delete_policy_version(self, **request: object) -> None:
        self.deleted_versions.append(request)

    def create_policy_version(self, **request: object) -> None:
        self.policy_version_request = request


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
            device_certificate=issuer._certificate,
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


def test_new_challenge_atomically_replaces_same_installation_expired_pending_attempt(
    isolated_cloud_database_url: str,
    valid_csr: str,
) -> None:
    clock = [NOW]
    with _seed(isolated_cloud_database_url) as store:
        service = PairingChallengeService(store, now=lambda: clock[0])
        original = service.create(session=_session(), scope=_scope(), site_agent_id=AGENT_A)
        service.consume(
            challenge=original.challenge,
            agent_installation_id=INST_A,
            certificate_signing_request=valid_csr,
        )

        # A replacement may be created before the old confirmation expires, but
        # it must not be accepted until the old attempt is genuinely expired.
        clock[0] += timedelta(minutes=14)
        replacement = service.create(session=_session(), scope=_scope(), site_agent_id=AGENT_A)
        clock[0] += timedelta(minutes=1)
        recovered = service.consume(
            challenge=replacement.challenge,
            agent_installation_id=INST_A,
            certificate_signing_request=valid_csr,
        )
        assert isinstance(recovered, PendingPairing)
        assert recovered.confirmation_expires_at == clock[0] + timedelta(minutes=15)

        engine = create_cloud_engine(CloudDatabaseConfig(database_url=isolated_cloud_database_url))
        try:
            with engine.connect() as connection:
                rows = connection.execute(
                    sa.select(
                        pairing_challenges.c.status,
                        pairing_challenges.c.agent_installation_id,
                        pairing_challenges.c.certificate_signing_request,
                        pairing_challenges.c.confirmation_expires_at,
                    ).order_by(pairing_challenges.c.expires_at)
                ).mappings().all()
                installation_state = connection.execute(
                    sa.select(agent_installations.c.pairing_state).where(
                        agent_installations.c.agent_installation_id == INST_A
                    )
                ).scalar_one()
        finally:
            engine.dispose()

        assert [row["status"] for row in rows] == [
            PairingChallengeStatus.EXPIRED.value,
            PairingChallengeStatus.PENDING.value,
        ]
        assert rows[0]["agent_installation_id"] is None
        assert rows[0]["certificate_signing_request"] is None
        assert rows[0]["confirmation_expires_at"] is None
        assert rows[1]["agent_installation_id"] == INST_A
        assert rows[1]["certificate_signing_request"] == valid_csr
        assert installation_state == "PAIRING_PENDING"


def test_new_challenge_cannot_replace_same_installation_unexpired_pending_attempt(
    isolated_cloud_database_url: str,
    valid_csr: str,
) -> None:
    with _seed(isolated_cloud_database_url) as store:
        service = PairingChallengeService(store, now=lambda: NOW)
        original = service.create(session=_session(), scope=_scope(), site_agent_id=AGENT_A)
        original_pending = service.consume(
            challenge=original.challenge,
            agent_installation_id=INST_A,
            certificate_signing_request=valid_csr,
        )
        replacement = service.create(session=_session(), scope=_scope(), site_agent_id=AGENT_A)

        with pytest.raises(PairingError, match="pairing request was rejected"):
            service.consume(
                challenge=replacement.challenge,
                agent_installation_id=INST_A,
                certificate_signing_request=valid_csr,
            )
        assert (
            service.consume(
                challenge=original.challenge,
                agent_installation_id=INST_A,
                certificate_signing_request=valid_csr,
            )
            == original_pending
        )

        engine = create_cloud_engine(CloudDatabaseConfig(database_url=isolated_cloud_database_url))
        try:
            with engine.connect() as connection:
                statuses = connection.execute(
                    sa.select(pairing_challenges.c.status)
                ).scalars().all()
                installation_state = connection.execute(
                    sa.select(agent_installations.c.pairing_state).where(
                        agent_installations.c.agent_installation_id == INST_A
                    )
                ).scalar_one()
        finally:
            engine.dispose()

        assert sorted(statuses) == [
            PairingChallengeStatus.ACTIVE.value,
            PairingChallengeStatus.PENDING.value,
        ]
        assert installation_state == "PAIRING_PENDING"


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
    role_alias_arn = (
        "arn:aws:iot:ca-central-1:123456789012:rolealias/"
        "warehouse-vpc-development-agent-credential"
    )
    issuer = AwsIotCertificateIssuer(
        client,
        control_endpoint="control.example.test",
        credential_role_alias_arn=role_alias_arn,
    )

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
    assert all(
        INST_A in resource or resource == role_alias_arn for resource in resources
    )
    assert all("${AWS::" not in resource for resource in resources)
    assume = next(
        statement
        for statement in policy["Statement"]
        if statement["Action"] == "iot:AssumeRoleWithCertificate"
    )
    assert assume["Resource"] == role_alias_arn


def test_aws_iot_issuer_converges_existing_policy_before_activation() -> None:
    role_alias_arn = (
        "arn:aws:iot:ca-central-1:123456789012:rolealias/"
        "warehouse-vpc-development-agent-credential"
    )
    scope = AgentInstallationScope(
        organization_id=ORG_A,
        facility_id=FAC_A,
        site_agent_id=AGENT_A,
        agent_installation_id=INST_A,
    )
    issued = IssuedDeviceCertificate(
        CERTIFICATE,
        "control.example.test",
        "b" * 64,
        "arn:aws:iot:ca-central-1:123456789012:cert/" + "b" * 64,
    )
    client = _ExistingAwsIotClient({"Version": "2012-10-17", "Statement": []})
    issuer = AwsIotCertificateIssuer(
        client,
        control_endpoint="control.example.test",
        credential_role_alias_arn=role_alias_arn,
    )

    issuer.activate(issued, scope)

    assert client.deleted_versions == [
        {
            "policyName": f"warehouse-vpc-agent-{INST_A}",
            "policyVersionId": "2",
        }
    ]
    assert client.policy_version_request is not None
    assert client.policy_version_request["setAsDefault"] is True
    updated = json.loads(str(client.policy_version_request["policyDocument"]))
    assert any(
        statement["Action"] == "iot:AssumeRoleWithCertificate"
        and statement["Resource"] == role_alias_arn
        for statement in updated["Statement"]
    )
    assert client.update_request == {
        "certificateId": "b" * 64,
        "newStatus": "ACTIVE",
    }

    unchanged = _ExistingAwsIotClient(updated)
    AwsIotCertificateIssuer(
        unchanged,
        control_endpoint="control.example.test",
        credential_role_alias_arn=role_alias_arn,
    ).activate(issued, scope)
    assert unchanged.policy_version_request is None
    assert unchanged.deleted_versions == []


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


def test_rotation_keeps_short_cutover_then_retires_only_the_old_certificate(
    isolated_cloud_database_url: str,
    valid_csr: str,
) -> None:
    rotation_csr = _csr()
    with _seed(isolated_cloud_database_url) as store:
        pairing = PairingChallengeService(store, now=lambda: NOW)
        challenge = pairing.create(session=_session(), scope=_scope(), site_agent_id=AGENT_A)
        pairing.consume(
            challenge=challenge.challenge,
            agent_installation_id=INST_A,
            certificate_signing_request=valid_csr,
        )
        pairing.confirm(
            session=_session(), scope=_scope(), agent_installation_id=INST_A, issuer=_Issuer(valid_csr)
        )
        issuer = _RotationIssuer(rotation_csr)
        lifecycle = AgentTrustLifecycleService(store, now=lambda: NOW)
        offer = lifecycle.rotate(
            session=_session(), scope=_scope(), agent_installation_id=INST_A,
            certificate_signing_request=rotation_csr, issuer=issuer,
        )
        assert offer.certificate_principal == "b" * 64
        assert offer.control_endpoint == "control.example.test"
        # Reconciliation may only retire a replacement that has proved its
        # private key over mTLS; it must never shorten an unconfirmed cutover.
        assert not lifecycle.reconcile(operation_id=offer.operation_id, issuer=issuer)
        assert issuer.deactivated == []
        assert lifecycle.confirm_rotation(
            operation_id=offer.operation_id, certificate_principal="b" * 64, issuer=issuer
        )
        assert issuer.deactivated == [
            ("a" * 64, "arn:aws:iot:ca-central-1:123456789012:cert/" + "a" * 64)
        ]
        with store.pairing_transaction() as connection:
            rows = connection.execute(
                sa.select(
                    agent_device_certificates.c.certificate_principal,
                    agent_device_certificates.c.status,
                ).order_by(agent_device_certificates.c.certificate_principal)
            ).all()
            operation = connection.execute(
                sa.select(agent_trust_operations.c.status).where(
                    agent_trust_operations.c.operation_id == offer.operation_id
                )
            ).scalar_one()
        assert [(str(row[0]), str(row[1])) for row in rows] == [
            ("a" * 64, "RETIRED"),
            ("b" * 64, "ACTIVE"),
        ]
        assert operation == "COMPLETED"


def test_retirement_confirmation_retries_one_durable_rotation_operation(
    isolated_cloud_database_url: str,
    valid_csr: str,
) -> None:
    class _InterruptedRetirementIssuer(_RotationIssuer):
        def __init__(self, expected_csr: str) -> None:
            super().__init__(expected_csr)
            self.fail_once = True

        def deactivate(self, *, certificate_principal: str, certificate_arn: str) -> None:
            if self.fail_once:
                self.fail_once = False
                raise RuntimeError("synthetic provider interruption")
            super().deactivate(
                certificate_principal=certificate_principal,
                certificate_arn=certificate_arn,
            )

    rotation_csr = _csr()
    with _seed(isolated_cloud_database_url) as store:
        pairing = PairingChallengeService(store, now=lambda: NOW)
        challenge = pairing.create(session=_session(), scope=_scope(), site_agent_id=AGENT_A)
        pairing.consume(
            challenge=challenge.challenge,
            agent_installation_id=INST_A,
            certificate_signing_request=valid_csr,
        )
        pairing.confirm(
            session=_session(), scope=_scope(), agent_installation_id=INST_A, issuer=_Issuer(valid_csr)
        )
        issuer = _InterruptedRetirementIssuer(rotation_csr)
        lifecycle = AgentTrustLifecycleService(store, now=lambda: NOW)
        offer = lifecycle.rotate(
            session=_session(), scope=_scope(), agent_installation_id=INST_A,
            certificate_signing_request=rotation_csr, issuer=issuer,
        )
        assert not lifecycle.confirm_rotation(
            operation_id=offer.operation_id, certificate_principal=offer.certificate_principal, issuer=issuer
        )
        assert lifecycle.confirm_rotation(
            operation_id=offer.operation_id, certificate_principal=offer.certificate_principal, issuer=issuer
        )
        assert issuer.deactivated == [
            ("a" * 64, "arn:aws:iot:ca-central-1:123456789012:cert/" + "a" * 64)
        ]


def test_expired_cutover_is_fail_closed_then_allows_a_fresh_rotation(
    isolated_cloud_database_url: str,
    valid_csr: str,
) -> None:
    class _FreshRotationIssuer(_RotationIssuer):
        def issue(
            self,
            certificate_signing_request: str,
            scope: AgentInstallationScope,
        ) -> IssuedDeviceCertificate:
            assert certificate_signing_request == self._expected_csr
            assert scope.agent_installation_id == INST_A
            self.calls += 1
            return IssuedDeviceCertificate(
                self._certificate,
                "control.example.test",
                "c" * 64,
                "arn:aws:iot:ca-central-1:123456789012:cert/" + "c" * 64,
            )

    first_csr = _csr()
    second_csr = _csr()
    clock = [NOW]
    class _UnavailableRetirementIssuer(_RotationIssuer):
        def deactivate(self, *, certificate_principal: str, certificate_arn: str) -> None:
            del certificate_principal, certificate_arn
            raise RuntimeError("synthetic AWS outage")

    with _seed(isolated_cloud_database_url) as store:
        pairing = PairingChallengeService(store, now=lambda: NOW)
        challenge = pairing.create(session=_session(), scope=_scope(), site_agent_id=AGENT_A)
        pairing.consume(
            challenge=challenge.challenge,
            agent_installation_id=INST_A,
            certificate_signing_request=valid_csr,
        )
        pairing.confirm(
            session=_session(), scope=_scope(), agent_installation_id=INST_A, issuer=_Issuer(valid_csr)
        )
        first_issuer = _RotationIssuer(first_csr)
        lifecycle = AgentTrustLifecycleService(store, now=lambda: clock[0])
        first = lifecycle.rotate(
            session=_session(), scope=_scope(), agent_installation_id=INST_A,
            certificate_signing_request=first_csr, issuer=first_issuer,
        )
        clock[0] += timedelta(minutes=16)
        with pytest.raises(RotationCutoverExpiredError):
            lifecycle.confirm_rotation(
                operation_id=first.operation_id,
                certificate_principal=first.certificate_principal,
                issuer=first_issuer,
            )
        assert not lifecycle.reconcile(
            operation_id=first.operation_id,
            issuer=_UnavailableRetirementIssuer(first_csr),
        )
        second = lifecycle.rotate(
            session=_session(), scope=_scope(), agent_installation_id=INST_A,
            certificate_signing_request=second_csr,
            issuer=_FreshRotationIssuer(second_csr),
        )
        assert second.certificate_principal == "c" * 64
        assert lifecycle.reconcile(operation_id=first.operation_id, issuer=first_issuer)
        with store.pairing_transaction() as connection:
            statuses = connection.execute(
                sa.select(
                    agent_device_certificates.c.certificate_principal,
                    agent_device_certificates.c.status,
                ).order_by(agent_device_certificates.c.certificate_principal)
            ).all()
            expired_operation = connection.execute(
                sa.select(agent_trust_operations.c.status).where(
                    agent_trust_operations.c.operation_id == first.operation_id
                )
            ).scalar_one()
        assert [(str(row[0]), str(row[1])) for row in statuses] == [
            ("a" * 64, "ACTIVE"),
            ("b" * 64, "RETIRED"),
            ("c" * 64, "CUTOVER"),
        ]
        assert expired_operation == "EXPIRED"


def test_revocation_fails_closed_before_provider_reconciliation(
    isolated_cloud_database_url: str,
    valid_csr: str,
) -> None:
    class _UnavailableRevocationIssuer(_Issuer):
        def deactivate(self, *, certificate_principal: str, certificate_arn: str) -> None:
            del certificate_principal, certificate_arn
            raise RuntimeError("synthetic AWS outage")

    with _seed(isolated_cloud_database_url) as store:
        pairing = PairingChallengeService(store, now=lambda: NOW)
        challenge = pairing.create(session=_session(), scope=_scope(), site_agent_id=AGENT_A)
        pairing.consume(
            challenge=challenge.challenge,
            agent_installation_id=INST_A,
            certificate_signing_request=valid_csr,
        )
        pairing.confirm(
            session=_session(), scope=_scope(), agent_installation_id=INST_A, issuer=_Issuer(valid_csr)
        )
        lifecycle = AgentTrustLifecycleService(store, now=lambda: NOW)
        revoked = lifecycle.revoke(
            session=_session(), scope=_scope(), agent_installation_id=INST_A,
            issuer=_UnavailableRevocationIssuer(valid_csr),
        )
        assert not revoked.complete
        with store.pairing_transaction() as connection:
            pairing_state = connection.execute(
                sa.select(agent_installations.c.pairing_state).where(
                    agent_installations.c.agent_installation_id == INST_A
                )
            ).scalar_one()
            certificate_state = connection.execute(
                sa.select(agent_device_certificates.c.status).where(
                    agent_device_certificates.c.agent_installation_id == INST_A
                )
            ).scalar_one()
        assert pairing_state == "REVOKED"
        assert certificate_state == "REVOKING"
