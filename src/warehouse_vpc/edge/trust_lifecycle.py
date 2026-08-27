"""P1-022 protected local certificate rotation and post-revocation reset state."""

from __future__ import annotations

import base64
import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from warehouse_vpc.edge.installation import (
    EdgeInstallation,
    InstallationPairingState,
    _bootstrap_record,
)
from warehouse_vpc.edge.local_secrets import LocalSecretPurpose, LocalSecretRef, LocalSecretStore
from warehouse_vpc.edge.migrations import utc_now_text
from warehouse_vpc.edge.pairing import (
    EdgeEnrollmentError,
    _load_or_create_private_key,
    _validate_certificate_for_key,
)
from warehouse_vpc.edge.store import EdgeOperationalStore


class EdgeTrustLifecycleError(RuntimeError):
    """The local lifecycle operation cannot safely continue."""


class EdgeRotationExpiredError(EdgeTrustLifecycleError):
    """The edge restored its former credential after cloud expired a cutover."""


class RotationTransport(Protocol):
    """Authenticated outbound lifecycle boundary supplied by the MQTT adapter."""

    def request_rotation(self, certificate_signing_request: str) -> RotationOffer: ...

    def confirm_rotation(
        self, operation_id: str, certificate_principal: str
    ) -> RotationConfirmation: ...


class RotationOffer(Protocol):
    """Public, non-secret replacement material returned by the cloud adapter."""

    @property
    def operation_id(self) -> str: ...

    @property
    def device_certificate(self) -> str: ...

    @property
    def control_endpoint(self) -> str: ...

    @property
    def certificate_principal(self) -> str: ...

    @property
    def expires_at(self) -> datetime: ...


@dataclass(frozen=True, slots=True)
class RotationConfirmation:
    """Result of proving a replacement certificate over the mTLS channel."""

    retired: bool
    expired: bool = False

    def __post_init__(self) -> None:
        if self.retired and self.expired:
            raise ValueError("a rotation confirmation cannot retire and expire together")


@dataclass(frozen=True, slots=True)
class CompletedRotation:
    operation_id: str
    certificate_sha256: str
    retired: bool


class EdgeTrustLifecycleService:
    """Use staged Keychain entries so a crash never loses both credentials.

    A replacement key/certificate is stored under dedicated ``next`` references
    first.  Repeating the same rotation repairs an interrupted current-slot
    replacement and repeats the idempotent cloud confirmation using the new
    certificate.  Ordinary local SQLite contains only its digest and operation
    identity, never certificate or private-key bytes.
    """

    def __init__(
        self,
        installation: EdgeInstallation,
        secret_store: LocalSecretStore,
        transport: RotationTransport,
    ) -> None:
        self._installation = installation
        self._secret_store = secret_store
        self._transport = transport

    def rotate(self) -> CompletedRotation:
        with self._installation.new_lease():
            current = _bootstrap_record(self._installation.paths)
            self._installation.record = current
            if current.pairing_state is not InstallationPairingState.PAIRED:
                raise EdgeTrustLifecycleError("installation is not eligible for credential rotation")
            next_key_ref = LocalSecretRef(current.installation_id, LocalSecretPurpose.DEVICE_NEXT_PRIVATE_KEY)
            next_certificate_ref = LocalSecretRef(current.installation_id, LocalSecretPurpose.DEVICE_NEXT_CERTIFICATE)
            previous_key_ref = LocalSecretRef(current.installation_id, LocalSecretPurpose.DEVICE_PREVIOUS_PRIVATE_KEY)
            previous_certificate_ref = LocalSecretRef(current.installation_id, LocalSecretPurpose.DEVICE_PREVIOUS_CERTIFICATE)
            try:
                resumed = _resumable_rotation(
                    self._installation,
                    current.installation_id,
                    self._secret_store.read(next_certificate_ref),
                )
                if resumed is not None:
                    confirmation = self._transport.confirm_rotation(
                        resumed.operation_id, resumed.certificate_principal
                    )
                    if confirmation.expired:
                        _restore_previous_credential(
                            self._secret_store,
                            current.installation_id,
                            previous_key_ref,
                            previous_certificate_ref,
                        )
                        _clear_rotation_material(
                            self._secret_store,
                            next_key_ref,
                            next_certificate_ref,
                            previous_key_ref,
                            previous_certificate_ref,
                        )
                        raise EdgeRotationExpiredError(
                            "credential cutover expired; the prior credential was restored"
                        )
                    if confirmation.retired:
                        _clear_rotation_material(
                            self._secret_store,
                            next_key_ref,
                            next_certificate_ref,
                            previous_key_ref,
                            previous_certificate_ref,
                        )
                    return CompletedRotation(
                        resumed.operation_id, resumed.certificate_sha256, confirmation.retired
                    )
                next_key = _load_or_create_private_key(self._secret_store, next_key_ref)
                _stage_previous_credential(
                    self._secret_store,
                    current.installation_id,
                    previous_key_ref,
                    previous_certificate_ref,
                )
                offer = self._transport.request_rotation(_csr(current.installation_id, next_key))
                _validate_certificate_for_key(offer.device_certificate, next_key)
                self._secret_store.replace(next_certificate_ref, offer.device_certificate.encode("ascii"))
                # Preserve the staged pair before changing either active slot.
                self._secret_store.replace(
                    LocalSecretRef(current.installation_id, LocalSecretPurpose.DEVICE_PRIVATE_KEY),
                    next_key.private_bytes(
                        serialization.Encoding.PEM,
                        serialization.PrivateFormat.PKCS8,
                        serialization.NoEncryption(),
                    ),
                )
                self._secret_store.replace(
                    LocalSecretRef(current.installation_id, LocalSecretPurpose.DEVICE_CERTIFICATE),
                    offer.device_certificate.encode("ascii"),
                )
                _record_rotated_certificate(self._installation, current.installation_id, offer)
                confirmation = self._transport.confirm_rotation(
                    offer.operation_id, offer.certificate_principal
                )
                if confirmation.expired:
                    _restore_previous_credential(
                        self._secret_store,
                        current.installation_id,
                        previous_key_ref,
                        previous_certificate_ref,
                    )
                    _clear_rotation_material(
                        self._secret_store,
                        next_key_ref,
                        next_certificate_ref,
                        previous_key_ref,
                        previous_certificate_ref,
                    )
                    raise EdgeRotationExpiredError(
                        "credential cutover expired; the prior credential was restored"
                    )
            except (EdgeEnrollmentError, EdgeTrustLifecycleError):
                raise
            except Exception as exc:
                raise EdgeTrustLifecycleError("protected credential rotation is incomplete") from exc
            # Do not forget recovery material until the cloud has durably
            # retired the former certificate.  A lost confirmation response
            # must resume this operation, not start another rotation.
            if confirmation.retired:
                _clear_rotation_material(
                    self._secret_store,
                    next_key_ref,
                    next_certificate_ref,
                    previous_key_ref,
                    previous_certificate_ref,
                )
            return CompletedRotation(
                offer.operation_id,
                hashlib.sha256(offer.device_certificate.encode("ascii")).hexdigest(),
                confirmation.retired,
            )

    def apply_revocation(self) -> None:
        """Persist cloud-confirmed revocation before a local factory reset."""

        apply_cloud_confirmed_revocation(self._installation)


def apply_cloud_confirmed_revocation(installation: EdgeInstallation) -> None:
    """Persist an already-confirmed cloud revocation before local reset."""

    with installation.new_lease():
        current = _bootstrap_record(installation.paths)
        if current.pairing_state not in {
            InstallationPairingState.PAIRED,
            InstallationPairingState.ROTATION_REQUIRED,
            InstallationPairingState.REVOKED,
        }:
            raise EdgeTrustLifecycleError("installation cannot apply revocation")
        with (
            EdgeOperationalStore(installation.paths.database_path) as store,
            store.transaction() as transaction,
        ):
            transaction.execute(
                """UPDATE agent_installations SET pairing_state = ?, updated_at = ?
                   WHERE agent_installation_id = ?""",
                (
                    InstallationPairingState.REVOKED.value,
                    utc_now_text(),
                    current.installation_id,
                ),
            )
        installation.record = _bootstrap_record(installation.paths)


def _csr(installation_id: str, private_key: ec.EllipticCurvePrivateKey) -> str:
    request = x509.CertificateSigningRequestBuilder().subject_name(
        x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, installation_id)])
    ).sign(private_key, hashes.SHA256())
    return base64.b64encode(
        request.public_bytes(serialization.Encoding.DER)
    ).decode("ascii")


def _record_rotated_certificate(
    installation: EdgeInstallation,
    installation_id: str,
    offer: RotationOffer,
) -> None:
    certificate_sha256 = hashlib.sha256(offer.device_certificate.encode("ascii")).hexdigest()
    with EdgeOperationalStore(installation.paths.database_path) as store, store.transaction() as transaction:
        row = transaction.execute(
            "SELECT pairing_state FROM agent_installations WHERE agent_installation_id = ?",
            (installation_id,),
        ).fetchone()
        if row is None or str(row[0]) != InstallationPairingState.PAIRED.value:
            raise EdgeTrustLifecycleError("installation changed during credential rotation")
        existing = transaction.execute(
            """SELECT agent_installation_id, certificate_principal, certificate_sha256
               FROM agent_rotation_receipts WHERE operation_id = ?""",
            (offer.operation_id,),
        ).fetchone()
        if existing is None:
            transaction.execute(
                """INSERT INTO agent_rotation_receipts(
                       operation_id, agent_installation_id, certificate_principal, certificate_sha256,
                       cutover_expires_at, received_at, schema_version
                   ) VALUES (?, ?, ?, ?, ?, ?, 1)""",
                (
                    offer.operation_id,
                    installation_id,
                    offer.certificate_principal,
                    certificate_sha256,
                    _utc_text(offer.expires_at),
                    utc_now_text(),
                ),
            )
        elif (
            str(existing[0]) != installation_id
            or str(existing[1]) != offer.certificate_principal
            or str(existing[2]) != certificate_sha256
        ):
            raise EdgeTrustLifecycleError("rotation receipt conflicts with protected local state")


def _resumable_rotation(
    installation: EdgeInstallation,
    installation_id: str,
    staged_certificate: bytes | None,
) -> _RotationReceipt | None:
    """Return the one unfinished local cutover without trusting SQLite alone."""

    if staged_certificate is None:
        return None
    digest = hashlib.sha256(staged_certificate).hexdigest()
    with EdgeOperationalStore(installation.paths.database_path) as store:
        row = store.fetch_one(
            """SELECT operation_id, certificate_principal, certificate_sha256, cutover_expires_at
               FROM agent_rotation_receipts
               WHERE agent_installation_id = ? AND certificate_sha256 = ?""",
            (installation_id, digest),
        )
    if row is None:
        return None
    return _RotationReceipt(str(row[0]), str(row[1]), str(row[2]), _receipt_expiry(str(row[3])))


@dataclass(frozen=True, slots=True)
class _RotationReceipt:
    operation_id: str
    certificate_principal: str
    certificate_sha256: str
    cutover_expires_at: datetime


def _stage_previous_credential(
    secret_store: LocalSecretStore,
    installation_id: str,
    previous_key_ref: LocalSecretRef,
    previous_certificate_ref: LocalSecretRef,
) -> None:
    """Copy the usable predecessor before changing either active slot."""

    existing_private_key = secret_store.read(previous_key_ref)
    existing_certificate = secret_store.read(previous_certificate_ref)
    if existing_private_key is not None or existing_certificate is not None:
        if existing_private_key is None or existing_certificate is None:
            raise EdgeTrustLifecycleError("the protected predecessor is incomplete")
        return
    private_key = secret_store.read(
        LocalSecretRef(installation_id, LocalSecretPurpose.DEVICE_PRIVATE_KEY)
    )
    certificate = secret_store.read(
        LocalSecretRef(installation_id, LocalSecretPurpose.DEVICE_CERTIFICATE)
    )
    if private_key is None or certificate is None:
        raise EdgeTrustLifecycleError("the current protected credential is unavailable")
    secret_store.replace(previous_key_ref, private_key)
    secret_store.replace(previous_certificate_ref, certificate)


def _restore_previous_credential(
    secret_store: LocalSecretStore,
    installation_id: str,
    previous_key_ref: LocalSecretRef,
    previous_certificate_ref: LocalSecretRef,
) -> None:
    """Repair active slots from the protected predecessor after expiration."""

    private_key = secret_store.read(previous_key_ref)
    certificate = secret_store.read(previous_certificate_ref)
    if private_key is None or certificate is None:
        raise EdgeTrustLifecycleError("the prior protected credential is unavailable")
    secret_store.replace(
        LocalSecretRef(installation_id, LocalSecretPurpose.DEVICE_PRIVATE_KEY), private_key
    )
    secret_store.replace(
        LocalSecretRef(installation_id, LocalSecretPurpose.DEVICE_CERTIFICATE), certificate
    )


def _clear_rotation_material(
    secret_store: LocalSecretStore,
    next_key_ref: LocalSecretRef,
    next_certificate_ref: LocalSecretRef,
    previous_key_ref: LocalSecretRef,
    previous_certificate_ref: LocalSecretRef,
) -> None:
    for reference in (next_key_ref, next_certificate_ref, previous_key_ref, previous_certificate_ref):
        secret_store.remove(reference)


def _utc_text(value: datetime) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise EdgeTrustLifecycleError("rotation expiry must be timezone-aware")
    return value.astimezone(UTC).isoformat()


def _receipt_expiry(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise EdgeTrustLifecycleError("rotation receipt expiry is invalid") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise EdgeTrustLifecycleError("rotation receipt expiry is invalid")
    return parsed.astimezone(UTC)


__all__ = [
    "CompletedRotation",
    "EdgeRotationExpiredError",
    "EdgeTrustLifecycleError",
    "EdgeTrustLifecycleService",
    "RotationConfirmation",
    "RotationOffer",
    "RotationTransport",
    "apply_cloud_confirmed_revocation",
]
