from __future__ import annotations

import base64
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from warehouse_vpc.edge.installation import EdgeInstallation, InstallationPairingState
from warehouse_vpc.edge.local_secrets import (
    LocalSecretPurpose,
    LocalSecretRef,
    MacOSKeychainSecretStore,
)
from warehouse_vpc.edge.store import EdgeOperationalStore
from warehouse_vpc.edge.trust_lifecycle import (
    CompletedRotation,
    EdgeRotationExpiredError,
    EdgeTrustLifecycleError,
    EdgeTrustLifecycleService,
    RotationConfirmation,
    RotationOffer,
)


@dataclass(frozen=True, slots=True)
class _RotationOffer:
    operation_id: str
    device_certificate: str
    control_endpoint: str
    certificate_principal: str
    expires_at: datetime


class _FakeKeychainApi:
    def __init__(self) -> None:
        self.values: dict[tuple[str, str], bytes] = {}
        self.fail_once_account: str | None = None

    def read(self, service: str, account: str) -> bytes | None:
        return self.values.get((service, account))

    def replace(self, service: str, account: str, value: bytes) -> None:
        if self.fail_once_account == account:
            self.fail_once_account = None
            raise RuntimeError("synthetic keychain interruption")
        self.values[(service, account)] = value

    def remove(self, service: str, account: str) -> bool:
        return self.values.pop((service, account), None) is not None


class _RotationTransport:
    def __init__(self) -> None:
        self.confirmations: list[tuple[str, str]] = []
        self.requests = 0
        self.confirmation_results: list[RotationConfirmation] = [RotationConfirmation(retired=True)]
        self.offer: RotationOffer | None = None

    def request_rotation(self, certificate_signing_request: str) -> RotationOffer:
        self.requests += 1
        csr = x509.load_der_x509_csr(base64.b64decode(certificate_signing_request))
        signer = ec.generate_private_key(ec.SECP256R1())
        certificate = (
            x509.CertificateBuilder()
            .subject_name(csr.subject)
            .issuer_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "test issuer")]))
            .public_key(csr.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(datetime(2026, 8, 16, tzinfo=UTC))
            .not_valid_after(datetime(2027, 8, 16, tzinfo=UTC))
            .sign(signer, hashes.SHA256())
            .public_bytes(serialization.Encoding.PEM)
            .decode("ascii")
        )
        offer = _RotationOffer(
            "op_" + "a" * 32,
            certificate,
            "edge.iot.example.com",
            "b" * 64,
            datetime(2026, 8, 17, tzinfo=UTC) + timedelta(minutes=15),
        )
        self.offer = offer
        return offer

    def confirm_rotation(
        self, operation_id: str, certificate_principal: str
    ) -> RotationConfirmation:
        self.confirmations.append((operation_id, certificate_principal))
        return self.confirmation_results.pop(0)


def _paired_installation(tmp_path: Path) -> tuple[EdgeInstallation, MacOSKeychainSecretStore, _FakeKeychainApi]:
    installation = EdgeInstallation.bootstrap(tmp_path / "edge-state")
    with EdgeOperationalStore(installation.paths.database_path) as store, store.transaction() as transaction:
        transaction.execute(
            """UPDATE agent_installations
               SET organization_id = 'org_11111111111111111111111111111111',
                   facility_id = 'fac_22222222222222222222222222222222',
                   site_agent_id = 'agent_33333333333333333333333333333333',
                   pairing_state = 'PAIRED', updated_at = '2026-08-17T00:00:00Z'"""
        )
        transaction.execute(
            """INSERT INTO pairing_receipts(
                   agent_installation_id, control_endpoint, certificate_sha256, received_at, schema_version
               ) VALUES (?, 'edge.iot.example.com', ?, '2026-08-17T00:00:00Z', 1)""",
            (installation.record.installation_id, "a" * 64),
        )
    installation = EdgeInstallation.inspect(installation.paths.root)
    api = _FakeKeychainApi()
    secrets = MacOSKeychainSecretStore(api)
    private_key = ec.generate_private_key(ec.SECP256R1())
    certificate = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "previous")]))
        .issuer_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "test issuer")]))
        .public_key(private_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(datetime(2026, 8, 16, tzinfo=UTC))
        .not_valid_after(datetime(2027, 8, 16, tzinfo=UTC))
        .sign(ec.generate_private_key(ec.SECP256R1()), hashes.SHA256())
        .public_bytes(serialization.Encoding.PEM)
    )
    secrets.replace(
        LocalSecretRef(installation.record.installation_id, LocalSecretPurpose.DEVICE_PRIVATE_KEY),
        private_key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ),
    )
    secrets.replace(
        LocalSecretRef(installation.record.installation_id, LocalSecretPurpose.DEVICE_CERTIFICATE),
        certificate,
    )
    return installation, secrets, api


def test_rotation_stages_keychain_material_then_records_only_a_digest(tmp_path: Path) -> None:
    installation, secrets, api = _paired_installation(tmp_path)
    transport = _RotationTransport()
    completed = EdgeTrustLifecycleService(installation, secrets, transport).rotate()

    assert completed.operation_id == "op_" + "a" * 32
    assert completed.retired
    assert transport.requests == 1
    assert transport.confirmations == [(completed.operation_id, "b" * 64)]
    current_key = secrets.read(
        LocalSecretRef(installation.record.installation_id, LocalSecretPurpose.DEVICE_PRIVATE_KEY)
    )
    current_certificate = secrets.read(
        LocalSecretRef(installation.record.installation_id, LocalSecretPurpose.DEVICE_CERTIFICATE)
    )
    assert current_key is not None and current_certificate is not None
    assert secrets.read(LocalSecretRef(installation.record.installation_id, LocalSecretPurpose.DEVICE_NEXT_PRIVATE_KEY)) is None
    assert secrets.read(LocalSecretRef(installation.record.installation_id, LocalSecretPurpose.DEVICE_NEXT_CERTIFICATE)) is None
    assert secrets.read(LocalSecretRef(installation.record.installation_id, LocalSecretPurpose.DEVICE_PREVIOUS_PRIVATE_KEY)) is None
    assert secrets.read(LocalSecretRef(installation.record.installation_id, LocalSecretPurpose.DEVICE_PREVIOUS_CERTIFICATE)) is None
    assert current_key not in installation.paths.database_path.read_bytes()
    assert current_certificate not in installation.paths.database_path.read_bytes()
    assert api.values


def test_lost_retirement_confirmation_resumes_the_same_staged_operation(tmp_path: Path) -> None:
    installation, secrets, _api = _paired_installation(tmp_path)
    transport = _RotationTransport()
    transport.confirmation_results = [RotationConfirmation(retired=False), RotationConfirmation(retired=True)]
    lifecycle = EdgeTrustLifecycleService(installation, secrets, transport)

    first = lifecycle.rotate()
    assert not first.retired
    assert secrets.read(
        LocalSecretRef(installation.record.installation_id, LocalSecretPurpose.DEVICE_NEXT_CERTIFICATE)
    ) is not None
    assert secrets.read(
        LocalSecretRef(installation.record.installation_id, LocalSecretPurpose.DEVICE_PREVIOUS_CERTIFICATE)
    ) is not None

    retried = lifecycle.rotate()
    assert retried == CompletedRotation(first.operation_id, first.certificate_sha256, True)
    assert transport.requests == 1
    assert transport.confirmations == [(first.operation_id, "b" * 64)] * 2
    assert secrets.read(
        LocalSecretRef(installation.record.installation_id, LocalSecretPurpose.DEVICE_NEXT_CERTIFICATE)
    ) is None


def test_expired_cutover_restores_the_former_protected_credential(tmp_path: Path) -> None:
    installation, secrets, _api = _paired_installation(tmp_path)
    previous_private_key = secrets.read(
        LocalSecretRef(installation.record.installation_id, LocalSecretPurpose.DEVICE_PRIVATE_KEY)
    )
    previous_certificate = secrets.read(
        LocalSecretRef(installation.record.installation_id, LocalSecretPurpose.DEVICE_CERTIFICATE)
    )
    assert previous_private_key is not None and previous_certificate is not None
    transport = _RotationTransport()
    transport.confirmation_results = [RotationConfirmation(retired=False, expired=True)]

    with pytest.raises(EdgeRotationExpiredError, match="prior credential was restored"):
        EdgeTrustLifecycleService(installation, secrets, transport).rotate()

    assert secrets.read(
        LocalSecretRef(installation.record.installation_id, LocalSecretPurpose.DEVICE_PRIVATE_KEY)
    ) == previous_private_key
    assert secrets.read(
        LocalSecretRef(installation.record.installation_id, LocalSecretPurpose.DEVICE_CERTIFICATE)
    ) == previous_certificate
    for purpose in (
        LocalSecretPurpose.DEVICE_NEXT_PRIVATE_KEY,
        LocalSecretPurpose.DEVICE_NEXT_CERTIFICATE,
        LocalSecretPurpose.DEVICE_PREVIOUS_PRIVATE_KEY,
        LocalSecretPurpose.DEVICE_PREVIOUS_CERTIFICATE,
    ):
        assert secrets.read(LocalSecretRef(installation.record.installation_id, purpose)) is None


def test_interrupted_expiry_restore_retries_from_the_protected_previous_pair(tmp_path: Path) -> None:
    installation, secrets, api = _paired_installation(tmp_path)
    previous_private_key = secrets.read(
        LocalSecretRef(installation.record.installation_id, LocalSecretPurpose.DEVICE_PRIVATE_KEY)
    )
    previous_certificate = secrets.read(
        LocalSecretRef(installation.record.installation_id, LocalSecretPurpose.DEVICE_CERTIFICATE)
    )
    assert previous_private_key is not None and previous_certificate is not None
    transport = _RotationTransport()
    transport.confirmation_results = [
        RotationConfirmation(retired=False, expired=True),
        RotationConfirmation(retired=False, expired=True),
    ]
    api.fail_once_account = (
        f"{installation.record.installation_id}:{LocalSecretPurpose.DEVICE_CERTIFICATE.value}"
    )
    lifecycle = EdgeTrustLifecycleService(installation, secrets, transport)

    with pytest.raises(EdgeTrustLifecycleError, match="protected credential rotation is incomplete"):
        lifecycle.rotate()
    assert secrets.read(
        LocalSecretRef(installation.record.installation_id, LocalSecretPurpose.DEVICE_PREVIOUS_CERTIFICATE)
    ) == previous_certificate

    with pytest.raises(EdgeRotationExpiredError, match="prior credential was restored"):
        lifecycle.rotate()
    assert secrets.read(
        LocalSecretRef(installation.record.installation_id, LocalSecretPurpose.DEVICE_PRIVATE_KEY)
    ) == previous_private_key
    assert secrets.read(
        LocalSecretRef(installation.record.installation_id, LocalSecretPurpose.DEVICE_CERTIFICATE)
    ) == previous_certificate


def test_cloud_confirmed_revocation_allows_reset_and_removes_every_local_secret(tmp_path: Path) -> None:
    installation, secrets, _api = _paired_installation(tmp_path)
    for purpose in LocalSecretPurpose:
        secrets.replace(LocalSecretRef(installation.record.installation_id, purpose), b"WVPC_LIFECYCLE_CANARY")
    lifecycle = EdgeTrustLifecycleService(installation, secrets, _RotationTransport())
    lifecycle.apply_revocation()
    assert installation.record.pairing_state is InstallationPairingState.REVOKED

    old_id = installation.record.installation_id
    replacement = installation.factory_reset(confirmed=True, secret_store=secrets)
    assert replacement.installation_id != old_id
    assert replacement.pairing_state is InstallationPairingState.UNPAIRED
    for purpose in LocalSecretPurpose:
        assert secrets.read(LocalSecretRef(old_id, purpose)) is None
