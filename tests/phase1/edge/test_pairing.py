from __future__ import annotations

import base64
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from warehouse_vpc.contracts.catalogue import (
    AdvertisedContractSupport,
    AgentCapabilityAdvertisement,
)
from warehouse_vpc.contracts.envelope import ContractEnvelope, OperationReference
from warehouse_vpc.contracts.identity import IdentityKind, new_identity
from warehouse_vpc.contracts.scope import AgentInstallationScope, EnrollmentScope
from warehouse_vpc.contracts.trust import (
    EnrollmentClaim,
    EnrollmentConfirmed,
    EnrollmentPending,
    EnrollmentResponse,
)
from warehouse_vpc.edge import pairing as pairing_module
from warehouse_vpc.edge.installation import EdgeInstallation, InstallationPairingState
from warehouse_vpc.edge.local_secrets import (
    LocalSecretPurpose,
    LocalSecretRef,
    MacOSKeychainSecretStore,
)
from warehouse_vpc.edge.pairing import (
    EdgeEnrollmentError,
    EdgeEnrollmentService,
    EnrollmentRetryableError,
    HttpsEnrollmentClient,
    PairingCompleted,
    PairingPending,
)


class _FakeKeychainApi:
    def __init__(self) -> None:
        self.values: dict[tuple[str, str], bytes] = {}
        self.fail_certificate_replace = False

    def read(self, service: str, account: str) -> bytes | None:
        return self.values.get((service, account))

    def replace(self, service: str, account: str, value: bytes) -> None:
        if self.fail_certificate_replace and account.endswith(":device_certificate"):
            raise RuntimeError("synthetic keychain failure")
        self.values[(service, account)] = value

    def remove(self, service: str, account: str) -> bool:
        return self.values.pop((service, account), None) is not None


class _Transport:
    def __init__(self, outcomes: list[object]) -> None:
        self.outcomes = outcomes
        self.requests: list[ContractEnvelope[EnrollmentClaim]] = []

    def submit(
        self, envelope: ContractEnvelope[EnrollmentClaim]
    ) -> ContractEnvelope[EnrollmentResponse]:
        self.requests.append(envelope)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        assert isinstance(outcome, (EnrollmentPending, EnrollmentConfirmed))
        return ContractEnvelope[EnrollmentResponse].create(
            contract_name="trust.enrollment_result",
            schema_version=1,
            operation=OperationReference(
                kind="enrollment_result",
                identity=new_identity(IdentityKind.OPERATION),
            ),
            scope=envelope.scope,
            payload=EnrollmentResponse(result=outcome),
            produced_at=datetime(2026, 8, 17, tzinfo=UTC),
        )


def _advertisement() -> AgentCapabilityAdvertisement:
    return AgentCapabilityAdvertisement(
        agent_software_version="1.0.0",
        supported_contracts=(
            AdvertisedContractSupport(contract_name="trust.enrollment_claim", schema_versions=(1,)),
            AdvertisedContractSupport(
                contract_name="trust.enrollment_result", schema_versions=(1,)
            ),
        ),
    )


def _certificate_for_claim(claim: ContractEnvelope[EnrollmentClaim]) -> str:
    payload = claim.payload
    certificate_request = base64.b64decode(payload.certificate_signing_request)
    csr = x509.load_der_x509_csr(certificate_request)
    issuer_key = ec.generate_private_key(ec.SECP256R1())
    certificate = (
        x509.CertificateBuilder()
        .subject_name(csr.subject)
        .issuer_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "test issuer")]))
        .public_key(csr.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(datetime(2026, 8, 16, tzinfo=UTC))
        .not_valid_after(datetime(2027, 8, 16, tzinfo=UTC))
        .sign(issuer_key, hashes.SHA256())
    )
    return certificate.public_bytes(serialization.Encoding.PEM).decode("ascii")


def _confirmed_for(request: ContractEnvelope[EnrollmentClaim]) -> EnrollmentConfirmed:
    assert isinstance(request.scope, EnrollmentScope)
    return EnrollmentConfirmed(
        assigned_scope=AgentInstallationScope(
            organization_id="org_" + "1" * 32,
            facility_id="fac_" + "2" * 32,
            site_agent_id="agent_" + "3" * 32,
            agent_installation_id=request.scope.agent_installation_id,
        ),
        device_certificate=_certificate_for_claim(request),
        control_endpoint="edge.iot.example.com",
    )


def _service(
    tmp_path: Path,
    transport: _Transport,
    keychain: _FakeKeychainApi | None = None,
) -> tuple[EdgeEnrollmentService, EdgeInstallation, _FakeKeychainApi]:
    installation = EdgeInstallation.bootstrap(tmp_path / "edge-state")
    api = keychain or _FakeKeychainApi()
    return (
        EdgeEnrollmentService(
            installation,
            MacOSKeychainSecretStore(api),
            transport,
            _advertisement(),
            now=lambda: datetime(2026, 8, 17, tzinfo=UTC),
        ),
        installation,
        api,
    )


def test_confirmed_pairing_receipt_keeps_key_and_certificate_out_of_sqlite(tmp_path: Path) -> None:
    transport = _Transport(
        [EnrollmentPending(confirmation_expires_at=datetime(2026, 8, 17, 12, 15, tzinfo=UTC))]
    )
    service, installation, keychain = _service(tmp_path, transport)
    pending = service.pair("SYNTHETIC_ENROLLMENT_CHALLENGE_11")
    assert isinstance(pending, PairingPending)

    transport.outcomes.append(_confirmed_for(transport.requests[0]))
    completed = service.pair("SYNTHETIC_ENROLLMENT_CHALLENGE_11")

    assert isinstance(completed, PairingCompleted)
    assert installation.record.pairing_state is InstallationPairingState.PAIRED
    assert completed.receipt.control_endpoint == "edge.iot.example.com"
    private_key = keychain.values[
        (
            "com.warehouse-vpc.edge.v1",
            f"{installation.record.installation_id}:device_private_key",
        )
    ]
    certificate = keychain.values[
        (
            "com.warehouse-vpc.edge.v1",
            f"{installation.record.installation_id}:device_certificate",
        )
    ]
    database = installation.paths.database_path.read_bytes()
    assert private_key not in database
    assert certificate not in database
    assert b"SYNTHETIC_ENROLLMENT_CHALLENGE_11" not in database

    before_calls = len(transport.requests)
    repeated = service.pair("SYNTHETIC_ENROLLMENT_CHALLENGE_IGNORED")
    assert isinstance(repeated, PairingCompleted)
    assert repeated.receipt == completed.receipt
    assert len(transport.requests) == before_calls


def test_lost_response_reuses_one_key_and_installation_for_retry(tmp_path: Path) -> None:
    transport = _Transport([EnrollmentRetryableError("lost response")])
    service, installation, _keychain = _service(tmp_path, transport)

    with pytest.raises(EnrollmentRetryableError):
        service.pair("SYNTHETIC_ENROLLMENT_CHALLENGE_12")
    first = transport.requests[0]
    assert installation.record.pairing_state is InstallationPairingState.UNPAIRED

    transport.outcomes.append(
        EnrollmentPending(confirmation_expires_at=datetime(2026, 8, 17, 12, 15, tzinfo=UTC))
    )
    retry = service.pair("SYNTHETIC_ENROLLMENT_CHALLENGE_12")
    assert isinstance(retry, PairingPending)
    second = transport.requests[1]
    assert first.scope == second.scope
    first_csr = x509.load_der_x509_csr(base64.b64decode(first.payload.certificate_signing_request))
    second_csr = x509.load_der_x509_csr(
        base64.b64decode(second.payload.certificate_signing_request)
    )
    assert first_csr.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    ) == second_csr.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )


def test_keychain_receipt_failure_leaves_retryable_state_without_second_identity(
    tmp_path: Path,
) -> None:
    transport = _Transport(
        [EnrollmentPending(confirmation_expires_at=datetime(2026, 8, 17, 12, 15, tzinfo=UTC))]
    )
    service, installation, keychain = _service(tmp_path, transport)
    service.pair("SYNTHETIC_ENROLLMENT_CHALLENGE_13")
    installation_id = installation.record.installation_id
    transport.outcomes.append(_confirmed_for(transport.requests[0]))
    keychain.fail_certificate_replace = True

    with pytest.raises(EnrollmentRetryableError, match="receipt"):
        service.pair("SYNTHETIC_ENROLLMENT_CHALLENGE_13")
    assert installation.record.pairing_state is InstallationPairingState.PAIRING_PENDING

    keychain.fail_certificate_replace = False
    transport.outcomes.append(_confirmed_for(transport.requests[0]))
    completed = service.pair("SYNTHETIC_ENROLLMENT_CHALLENGE_13")
    assert isinstance(completed, PairingCompleted)
    assert installation.record.installation_id == installation_id
    assert (
        EdgeInstallation.inspect(installation.paths.root).record.pairing_state
        is InstallationPairingState.PAIRED
    )


def test_interruption_after_keychain_receipt_converges_on_same_local_pairing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    transport = _Transport(
        [EnrollmentPending(confirmation_expires_at=datetime(2026, 8, 17, 12, 15, tzinfo=UTC))]
    )
    service, installation, keychain = _service(tmp_path, transport)
    service.pair("SYNTHETIC_ENROLLMENT_CHALLENGE_16")
    first_request = transport.requests[0]
    assert isinstance(first_request.scope, EnrollmentScope)
    confirmed = _confirmed_for(first_request)
    transport.outcomes.append(confirmed)
    original_complete = pairing_module._complete_pairing

    def fail_after_keychain(*_args: object, **_kwargs: object) -> PairingCompleted:
        raise RuntimeError("synthetic process interruption after Keychain receipt")

    monkeypatch.setattr(pairing_module, "_complete_pairing", fail_after_keychain)
    with pytest.raises(EnrollmentRetryableError, match="receipt"):
        service.pair("SYNTHETIC_ENROLLMENT_CHALLENGE_16")
    assert installation.record.pairing_state is InstallationPairingState.PAIRING_PENDING
    certificate_ref = LocalSecretRef(
        installation.record.installation_id,
        LocalSecretPurpose.DEVICE_CERTIFICATE,
    )
    certificate_after_interruption = keychain.values[
        ("com.warehouse-vpc.edge.v1", certificate_ref.account)
    ]

    monkeypatch.setattr(pairing_module, "_complete_pairing", original_complete)
    transport.outcomes.append(confirmed)
    completed = service.pair("SYNTHETIC_ENROLLMENT_CHALLENGE_16")
    assert isinstance(completed, PairingCompleted)
    assert installation.record.installation_id == first_request.scope.agent_installation_id
    assert keychain.values[("com.warehouse-vpc.edge.v1", certificate_ref.account)] == (
        certificate_after_interruption
    )
    assert (
        EdgeInstallation.inspect(installation.paths.root).record.pairing_state
        is InstallationPairingState.PAIRED
    )


def test_mismatched_certificate_never_marks_the_installation_paired(tmp_path: Path) -> None:
    transport = _Transport(
        [EnrollmentPending(confirmation_expires_at=datetime(2026, 8, 17, 12, 15, tzinfo=UTC))]
    )
    service, installation, _keychain = _service(tmp_path, transport)
    service.pair("SYNTHETIC_ENROLLMENT_CHALLENGE_14")
    request = transport.requests[0]
    confirmed = _confirmed_for(request)
    wrong_key = ec.generate_private_key(ec.SECP256R1())
    wrong_certificate = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "wrong")]))
        .issuer_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "wrong")]))
        .public_key(wrong_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(datetime(2026, 8, 16, tzinfo=UTC))
        .not_valid_after(datetime(2027, 8, 16, tzinfo=UTC))
        .sign(wrong_key, hashes.SHA256())
        .public_bytes(serialization.Encoding.PEM)
        .decode("ascii")
    )
    transport.outcomes.append(
        confirmed.model_copy(update={"device_certificate": wrong_certificate})
    )

    with pytest.raises(EdgeEnrollmentError, match="does not match"):
        service.pair("SYNTHETIC_ENROLLMENT_CHALLENGE_14")
    assert installation.record.pairing_state is InstallationPairingState.PAIRING_PENDING
    assert installation.record.organization_id is None


def test_secret_references_remain_fixed_to_the_stable_installation(tmp_path: Path) -> None:
    transport = _Transport([EnrollmentRetryableError("offline")])
    service, installation, keychain = _service(tmp_path, transport)
    with pytest.raises(EnrollmentRetryableError):
        service.pair("SYNTHETIC_ENROLLMENT_CHALLENGE_15")

    key_ref = LocalSecretRef(
        installation.record.installation_id, LocalSecretPurpose.DEVICE_PRIVATE_KEY
    )
    assert keychain.values[("com.warehouse-vpc.edge.v1", key_ref.account)]


def test_https_enrollment_adapter_posts_canonical_claim_without_redirect(tmp_path: Path) -> None:
    captured_urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured_urls.append(str(request.url))
        claim = ContractEnvelope[EnrollmentClaim].from_json(request.content)
        return httpx.Response(
            200,
            content=ContractEnvelope[EnrollmentResponse]
            .create(
                contract_name="trust.enrollment_result",
                schema_version=1,
                operation=OperationReference(
                    kind="enrollment_result",
                    identity=new_identity(IdentityKind.OPERATION),
                ),
                scope=claim.scope,
                payload=EnrollmentResponse(
                    result=EnrollmentPending(
                        confirmation_expires_at=datetime(2026, 8, 17, 12, 15, tzinfo=UTC)
                    )
                ),
                produced_at=datetime(2026, 8, 17, tzinfo=UTC),
            )
            .canonical_bytes(),
            headers={"Content-Type": "application/json"},
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    adapter = HttpsEnrollmentClient("https://pairing.example", client=client)
    installation = EdgeInstallation.bootstrap(tmp_path / "edge-state")
    service = EdgeEnrollmentService(
        installation,
        MacOSKeychainSecretStore(_FakeKeychainApi()),
        adapter,
        _advertisement(),
        now=lambda: datetime(2026, 8, 17, tzinfo=UTC),
    )

    result = service.pair("SYNTHETIC_ENROLLMENT_CHALLENGE_17")

    assert isinstance(result, PairingPending)
    assert captured_urls == ["https://pairing.example/api/v1/agent/enrollment"]
    with pytest.raises(ValueError, match="HTTPS"):
        HttpsEnrollmentClient("http://pairing.example", client=client)
