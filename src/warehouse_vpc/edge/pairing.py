"""P1-020 protected edge enrollment and recoverable pairing receipt."""

from __future__ import annotations

import base64
import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol
from urllib.parse import urlsplit

import httpx
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from warehouse_vpc.contracts.catalogue import AgentCapabilityAdvertisement, ContractDirection
from warehouse_vpc.contracts.envelope import ContractEnvelope, OperationReference
from warehouse_vpc.contracts.errors import SafeContractError
from warehouse_vpc.contracts.identity import IdentityKind, new_identity
from warehouse_vpc.contracts.scope import AgentInstallationScope, EnrollmentScope
from warehouse_vpc.contracts.trust import (
    TRUST_CONTRACT_CATALOGUE,
    EnrollmentClaim,
    EnrollmentConfirmed,
    EnrollmentPending,
    EnrollmentRejected,
    EnrollmentResponse,
    validate_enrollment_result_envelope,
    validate_envelope_policy,
)
from warehouse_vpc.edge.installation import (
    EdgeInstallation,
    InstallationPairingState,
    InstallationRecord,
    _bootstrap_record,
)
from warehouse_vpc.edge.local_secrets import LocalSecretPurpose, LocalSecretRef, LocalSecretStore
from warehouse_vpc.edge.migrations import utc_now_text
from warehouse_vpc.edge.store import EdgeOperationalStore

_ENROLLMENT_PATH = "/api/v1/agent/enrollment"


class EdgeEnrollmentError(RuntimeError):
    """A pairing attempt did not safely produce a usable local receipt."""


class EnrollmentRetryableError(EdgeEnrollmentError):
    """The caller may resubmit the same challenge to recover an ambiguous boundary."""


class EnrollmentRejectedError(EdgeEnrollmentError):
    """The cloud returned only a safe, non-disclosing permanent rejection."""

    def __init__(self, error: SafeContractError) -> None:
        self.error = error
        super().__init__(error.code.value)


class EnrollmentTransport(Protocol):
    """Outbound-only enrollment boundary; it never receives tenant scope."""

    def submit(
        self,
        envelope: ContractEnvelope[EnrollmentClaim],
    ) -> ContractEnvelope[EnrollmentResponse]: ...


class HttpsEnrollmentClient:
    """Strict HTTPS adapter around the P1-020 enrollment HTTP route."""

    def __init__(
        self,
        endpoint: str,
        *,
        client: httpx.Client | None = None,
    ) -> None:
        parsed = urlsplit(endpoint)
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
            or parsed.path not in ("", "/")
        ):
            raise ValueError("enrollment endpoint must be an origin-only HTTPS URL")
        self._url = f"{endpoint.rstrip('/')}{_ENROLLMENT_PATH}"
        self._client = client or httpx.Client(timeout=10.0, follow_redirects=False)
        self._owns_client = client is None

    def close(self) -> None:
        if self._owns_client:
            self._client.close()
            self._owns_client = False

    def submit(
        self,
        envelope: ContractEnvelope[EnrollmentClaim],
    ) -> ContractEnvelope[EnrollmentResponse]:
        try:
            response = self._client.post(
                self._url,
                content=envelope.canonical_bytes(),
                headers={"Content-Type": "application/json", "Accept": "application/json"},
            )
        except httpx.HTTPError as exc:
            raise EnrollmentRetryableError("enrollment transport is unavailable") from exc
        if response.status_code < 200 or response.status_code >= 300:
            _raise_http_enrollment_error(response)
        try:
            result = ContractEnvelope[EnrollmentResponse].from_json(response.content)
            definition = TRUST_CONTRACT_CATALOGUE.definition("trust.enrollment_result")
            if definition is None:
                raise ValueError("enrollment result is not registered")
            validate_envelope_policy(
                result,
                definition,
                expected_direction=ContractDirection.CLOUD_TO_EDGE,
                expected_payload_type=EnrollmentResponse,
            )
            validate_enrollment_result_envelope(result)
            if result.scope != envelope.scope:
                raise ValueError("enrollment response scope does not match request")
        except Exception as exc:
            raise EnrollmentRetryableError("enrollment response is invalid") from exc
        return result


@dataclass(frozen=True)
class PairingReceipt:
    """Non-secret local receipt; the matching certificate stays in Keychain."""

    assigned_scope: AgentInstallationScope
    control_endpoint: str
    certificate_sha256: str
    received_at: str


@dataclass(frozen=True)
class PairingPending:
    installation_id: str
    confirmation_expires_at: datetime


@dataclass(frozen=True)
class PairingCompleted:
    receipt: PairingReceipt


class EdgeEnrollmentService:
    """Keep one local key/identity stable through HTTPS and receipt failures.

    The caller supplies the challenge for each submission. It is deliberately
    never retained locally: a lost response is recovered by resubmitting the
    same displayed challenge, while P1-019 returns its durable pending or
    confirmed outcome for this installation only.
    """

    def __init__(
        self,
        installation: EdgeInstallation,
        secret_store: LocalSecretStore,
        transport: EnrollmentTransport,
        advertisement: AgentCapabilityAdvertisement,
        *,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._installation = installation
        self._secret_store = secret_store
        self._transport = transport
        self._advertisement = advertisement
        self._now = now or (lambda: datetime.now(UTC))

    def pair(self, enrollment_challenge: str) -> PairingPending | PairingCompleted:
        """Submit one challenge and atomically finish only a protected receipt.

        Keychain is written before local SQLite is marked paired. A process
        failure between those stores leaves the installation retryable, never
        falsely paired. A retry reuses its stable Keychain private key and the
        cloud's durable same-installation result.
        """

        with self._installation.new_lease():
            current = _bootstrap_record(self._installation.paths)
            self._installation.record = current
            if current.pairing_state is InstallationPairingState.PAIRED:
                return PairingCompleted(
                    _load_receipt(self._installation, self._secret_store, current)
                )
            if current.pairing_state not in {
                InstallationPairingState.UNPAIRED,
                InstallationPairingState.PAIRING_PENDING,
                InstallationPairingState.EXPIRED,
            }:
                raise EdgeEnrollmentError("installation pairing state does not permit enrollment")

            try:
                private_key = _load_or_create_private_key(
                    self._secret_store,
                    LocalSecretRef(current.installation_id, LocalSecretPurpose.DEVICE_PRIVATE_KEY),
                )
            except EdgeEnrollmentError:
                raise
            except Exception as exc:
                raise EnrollmentRetryableError("protected device key is unavailable") from exc
            claim = _claim_for(
                installation_id=current.installation_id,
                enrollment_challenge=enrollment_challenge,
                private_key=private_key,
                advertisement=self._advertisement,
            )
            request = ContractEnvelope[EnrollmentClaim].create(
                contract_name="trust.enrollment_claim",
                schema_version=1,
                operation=OperationReference(
                    kind="enrollment_claim",
                    identity=new_identity(IdentityKind.OPERATION),
                ),
                scope=EnrollmentScope(agent_installation_id=current.installation_id),
                payload=claim,
                produced_at=self._now(),
            )
            try:
                response = self._transport.submit(request)
            except EnrollmentRetryableError:
                raise
            except Exception as exc:
                raise EnrollmentRetryableError("enrollment transport is unavailable") from exc

            result = response.payload.result
            if isinstance(result, EnrollmentRejected):
                raise EnrollmentRejectedError(result.error)
            if isinstance(result, EnrollmentPending):
                pending = _mark_pairing_pending(self._installation, current)
                return PairingPending(
                    installation_id=pending.installation_id,
                    confirmation_expires_at=result.confirmation_expires_at,
                )
            if not isinstance(result, EnrollmentConfirmed):
                raise EnrollmentRetryableError("enrollment result is invalid")
            _validate_certificate_for_key(result.device_certificate, private_key)
            certificate_ref = LocalSecretRef(
                current.installation_id,
                LocalSecretPurpose.DEVICE_CERTIFICATE,
            )
            try:
                self._secret_store.replace(
                    certificate_ref, result.device_certificate.encode("ascii")
                )
                receipt = _complete_pairing(self._installation, current, result)
            except EdgeEnrollmentError:
                raise
            except Exception as exc:
                raise EnrollmentRetryableError("protected pairing receipt is incomplete") from exc
            return PairingCompleted(receipt)


def load_pairing_receipt(
    installation: EdgeInstallation,
    secret_store: LocalSecretStore,
) -> PairingReceipt:
    """Load one already-paired receipt after revalidating its protected key pair."""

    with installation.new_lease():
        current = _bootstrap_record(installation.paths)
        installation.record = current
        if current.pairing_state is not InstallationPairingState.PAIRED:
            raise EdgeEnrollmentError("edge installation is not paired")
        return _load_receipt(installation, secret_store, current)


def _raise_http_enrollment_error(response: httpx.Response) -> None:
    try:
        error = SafeContractError.model_validate_json(response.content)
    except Exception as exc:
        raise EnrollmentRetryableError("enrollment endpoint is unavailable") from exc
    if error.retry_disposition.value == "RETRYABLE":
        raise EnrollmentRetryableError(error.code.value)
    raise EnrollmentRejectedError(error)


def _load_or_create_private_key(
    secret_store: LocalSecretStore,
    reference: LocalSecretRef,
) -> ec.EllipticCurvePrivateKey:
    existing = secret_store.read(reference)
    if existing is None:
        key = ec.generate_private_key(ec.SECP256R1())
        encoded = key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        secret_store.replace(reference, encoded)
        return key
    try:
        loaded = serialization.load_pem_private_key(existing, password=None)
    except (TypeError, ValueError) as exc:
        raise EdgeEnrollmentError("stored device key is invalid") from exc
    if (
        not isinstance(loaded, ec.EllipticCurvePrivateKey)
        or loaded.curve.name != "secp256r1"
    ):
        raise EdgeEnrollmentError("stored device key is not an approved enrollment key")
    return loaded


def _claim_for(
    *,
    installation_id: str,
    enrollment_challenge: str,
    private_key: ec.EllipticCurvePrivateKey,
    advertisement: AgentCapabilityAdvertisement,
) -> EnrollmentClaim:
    csr = (
        x509.CertificateSigningRequestBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, installation_id)]))
        .sign(private_key, hashes.SHA256())
    )
    return EnrollmentClaim(
        enrollment_challenge=enrollment_challenge,
        certificate_signing_request=base64.b64encode(
            csr.public_bytes(serialization.Encoding.DER)
        ).decode("ascii"),
        advertisement=advertisement,
    )


def _validate_certificate_for_key(
    certificate: str,
    private_key: ec.EllipticCurvePrivateKey,
) -> None:
    try:
        parsed = x509.load_pem_x509_certificate(certificate.encode("ascii"))
        certificate_public = parsed.public_key().public_bytes(
            serialization.Encoding.DER,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        private_public = private_key.public_key().public_bytes(
            serialization.Encoding.DER,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        )
    except (TypeError, ValueError) as exc:
        raise EdgeEnrollmentError("received device certificate is invalid") from exc
    if certificate_public != private_public:
        raise EdgeEnrollmentError("received device certificate does not match local key")


def _mark_pairing_pending(
    installation: EdgeInstallation,
    expected: InstallationRecord,
) -> InstallationRecord:
    current = expected
    with (
        EdgeOperationalStore(installation.paths.database_path) as store,
        store.transaction() as transaction,
    ):
        row = transaction.execute(
            """SELECT pairing_state, organization_id, facility_id, site_agent_id
               FROM agent_installations WHERE agent_installation_id = ?""",
            (current.installation_id,),
        ).fetchone()
        if row is None or any(value is not None for value in row[1:]):
            raise EdgeEnrollmentError("local installation state is inconsistent")
        if str(row[0]) not in {
            InstallationPairingState.UNPAIRED.value,
            InstallationPairingState.PAIRING_PENDING.value,
            InstallationPairingState.EXPIRED.value,
        }:
            raise EdgeEnrollmentError("local installation cannot enter pairing pending")
        transaction.execute(
            """UPDATE agent_installations
               SET pairing_state = ?, updated_at = ?
               WHERE agent_installation_id = ?""",
            (
                InstallationPairingState.PAIRING_PENDING.value,
                utc_now_text(),
                current.installation_id,
            ),
        )
    refreshed = _bootstrap_record(installation.paths)
    installation.record = refreshed
    return refreshed


def _complete_pairing(
    installation: EdgeInstallation,
    expected: InstallationRecord,
    result: EnrollmentConfirmed,
) -> PairingReceipt:
    current = expected
    scope = result.assigned_scope
    if scope.agent_installation_id != current.installation_id:
        raise EdgeEnrollmentError("enrollment result installation does not match local identity")
    certificate_sha256 = hashlib.sha256(result.device_certificate.encode("ascii")).hexdigest()
    received_at = utc_now_text()
    with (
        EdgeOperationalStore(installation.paths.database_path) as store,
        store.transaction() as transaction,
    ):
        row = transaction.execute(
            """SELECT pairing_state, organization_id, facility_id, site_agent_id
               FROM agent_installations WHERE agent_installation_id = ?""",
            (current.installation_id,),
        ).fetchone()
        if row is None or any(value is not None for value in row[1:]):
            raise EdgeEnrollmentError("local installation state is inconsistent")
        if str(row[0]) not in {
            InstallationPairingState.UNPAIRED.value,
            InstallationPairingState.PAIRING_PENDING.value,
            InstallationPairingState.EXPIRED.value,
        }:
            raise EdgeEnrollmentError("local installation cannot complete pairing")
        transaction.execute(
            """UPDATE agent_installations
               SET organization_id = ?, facility_id = ?, site_agent_id = ?,
                   pairing_state = ?, updated_at = ?
               WHERE agent_installation_id = ?""",
            (
                scope.organization_id,
                scope.facility_id,
                scope.site_agent_id,
                InstallationPairingState.PAIRED.value,
                received_at,
                current.installation_id,
            ),
        )
        transaction.execute(
            """INSERT INTO pairing_receipts(
                   agent_installation_id, control_endpoint, certificate_sha256,
                   received_at, schema_version
               ) VALUES (?, ?, ?, ?, 1)""",
            (
                current.installation_id,
                result.control_endpoint,
                certificate_sha256,
                received_at,
            ),
        )
    refreshed = _bootstrap_record(installation.paths)
    installation.record = refreshed
    return PairingReceipt(scope, result.control_endpoint, certificate_sha256, received_at)


def _load_receipt(
    installation: EdgeInstallation,
    secret_store: LocalSecretStore,
    record: InstallationRecord,
) -> PairingReceipt:
    current = record
    if (
        current.organization_id is None
        or current.facility_id is None
        or current.site_agent_id is None
    ):
        raise EdgeEnrollmentError("paired installation lacks local scope")
    try:
        private_key_bytes = secret_store.read(
            LocalSecretRef(current.installation_id, LocalSecretPurpose.DEVICE_PRIVATE_KEY)
        )
        certificate_bytes = secret_store.read(
            LocalSecretRef(current.installation_id, LocalSecretPurpose.DEVICE_CERTIFICATE)
        )
    except Exception as exc:
        raise EdgeEnrollmentError(
            "paired installation protected credential is unavailable"
        ) from exc
    if private_key_bytes is None or certificate_bytes is None:
        raise EdgeEnrollmentError("paired installation lacks protected device credential")
    try:
        private_key = serialization.load_pem_private_key(private_key_bytes, password=None)
        certificate = certificate_bytes.decode("ascii")
    except (TypeError, UnicodeDecodeError, ValueError) as exc:
        raise EdgeEnrollmentError("paired installation protected credential is invalid") from exc
    if (
        not isinstance(private_key, ec.EllipticCurvePrivateKey)
        or private_key.curve.name != "secp256r1"
    ):
        raise EdgeEnrollmentError("paired installation protected key is invalid")
    _validate_certificate_for_key(certificate, private_key)
    with EdgeOperationalStore(installation.paths.database_path) as store:
        row = store.fetch_one(
            """SELECT control_endpoint, certificate_sha256, received_at
               FROM pairing_receipts WHERE agent_installation_id = ?""",
            (current.installation_id,),
        )
    if row is None:
        raise EdgeEnrollmentError("paired installation lacks pairing receipt")
    if hashlib.sha256(certificate_bytes).hexdigest() != str(row[1]):
        raise EdgeEnrollmentError("paired installation certificate does not match local receipt")
    return PairingReceipt(
        assigned_scope=AgentInstallationScope(
            organization_id=current.organization_id,
            facility_id=current.facility_id,
            site_agent_id=current.site_agent_id,
            agent_installation_id=current.installation_id,
        ),
        control_endpoint=str(row[0]),
        certificate_sha256=str(row[1]),
        received_at=str(row[2]),
    )


__all__ = [
    "EdgeEnrollmentError",
    "EdgeEnrollmentService",
    "EnrollmentRejectedError",
    "EnrollmentRetryableError",
    "EnrollmentTransport",
    "HttpsEnrollmentClient",
    "PairingCompleted",
    "PairingPending",
    "PairingReceipt",
    "load_pairing_receipt",
]
