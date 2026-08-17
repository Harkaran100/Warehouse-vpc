"""P1-019 confirmed, challenge-only cloud pairing lifecycle."""

from __future__ import annotations

import base64
import hashlib
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any, Protocol

import sqlalchemy as sa
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from pydantic import TypeAdapter
from sqlalchemy.engine import Connection

from warehouse_vpc.cloud.access import ProtectedActionExecutor
from warehouse_vpc.cloud.audit import AuditPayload, AuditTarget
from warehouse_vpc.cloud.auth import AuthenticatedHumanSession
from warehouse_vpc.cloud.authorization import HumanAction
from warehouse_vpc.cloud.repositories import CloudRepositoryStore, CloudRepositoryTransaction
from warehouse_vpc.cloud.schema import agent_installations, pairing_challenges, site_agents
from warehouse_vpc.contracts.identity import IdentityKind, require_identity
from warehouse_vpc.contracts.scope import AgentInstallationScope, FacilityScope
from warehouse_vpc.contracts.trust import ControlEndpoint, DeviceCertificate

CHALLENGE_LIFETIME = timedelta(minutes=15)
CONFIRMATION_LIFETIME = timedelta(minutes=15)
MAX_FAILED_ATTEMPTS = 5
_CERTIFICATE: TypeAdapter[str] = TypeAdapter(DeviceCertificate)
_ENDPOINT: TypeAdapter[str] = TypeAdapter(ControlEndpoint)


class PairingChallengeStatus(StrEnum):
    ACTIVE = "ACTIVE"
    PENDING = "PENDING"
    LOCKED = "LOCKED"
    EXPIRED = "EXPIRED"
    CONFIRMED = "CONFIRMED"


class PairingError(RuntimeError):
    """A bounded, non-disclosing pairing failure."""


@dataclass(frozen=True, slots=True)
class CreatedPairingChallenge:
    challenge: str
    expires_at: datetime

    def __repr__(self) -> str:
        return f"{type(self).__name__}(challenge='[REDACTED]', expires_at={self.expires_at!r})"


@dataclass(frozen=True, slots=True)
class PendingPairing:
    confirmation_expires_at: datetime


@dataclass(frozen=True, slots=True)
class ConfirmedPairing:
    assigned_scope: AgentInstallationScope
    device_certificate: str
    control_endpoint: str

    @property
    def agent_installation_id(self) -> str:
        """Keep the installation coordinate explicit for service consumers."""
        return self.assigned_scope.agent_installation_id


class DeviceCertificateIssuer(Protocol):
    """Provider boundary: the caller never supplies a certificate or endpoint."""

    def issue(self, certificate_signing_request: str) -> tuple[str, str]: ...


class AwsIotCertificateIssuer:
    """AWS IoT issuance adapter selected by TD-004."""

    def __init__(self, client: Any, *, control_endpoint: str) -> None:
        self._client = client
        self._control_endpoint = _ENDPOINT.validate_python(control_endpoint)

    def issue(self, certificate_signing_request: str) -> tuple[str, str]:
        response = self._client.create_certificate_from_csr(
            certificateSigningRequest=certificate_signing_request,
            setAsActive=True,
        )
        certificate = _CERTIFICATE.validate_python(str(response["certificatePem"]))
        return certificate, self._control_endpoint


def _digest(value: str) -> str:
    if type(value) is not str:
        raise PairingError("The pairing request was rejected.")
    try:
        return hashlib.sha256(value.encode("ascii")).hexdigest()
    except UnicodeEncodeError:
        raise PairingError("The pairing request was rejected.") from None


def _new_challenge() -> str:
    return secrets.token_urlsafe(32)


def _validate_csr(value: str) -> str:
    try:
        raw = base64.b64decode(value, validate=True)
        if base64.b64encode(raw).decode("ascii") != value:
            raise ValueError
        csr = x509.load_der_x509_csr(raw)
        if not csr.is_signature_valid:
            raise ValueError
        csr.public_bytes(serialization.Encoding.DER)
    except (ValueError, TypeError):
        raise PairingError("The pairing request was rejected.") from None
    return value


class PairingChallengeService:
    """Create/consume pending pairing challenges without exposing tenant existence."""

    def __init__(self, store: CloudRepositoryStore, *, now: Callable[[], datetime] | None = None) -> None:
        self._store = store
        self._executor = ProtectedActionExecutor(store)
        self._now = now or (lambda: datetime.now(UTC))

    def create(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: FacilityScope,
        site_agent_id: str,
    ) -> CreatedPairingChallenge:
        agent_id = require_identity(site_agent_id, IdentityKind.SITE_AGENT)
        challenge = _new_challenge()
        expires_at = self._now() + CHALLENGE_LIFETIME

        def mutation(transaction: CloudRepositoryTransaction) -> CreatedPairingChallenge:
            exists = transaction._execute(
                sa.select(site_agents.c.site_agent_id).where(
                    site_agents.c.organization_id == scope.organization_id,
                    site_agents.c.facility_id == scope.facility_id,
                    site_agents.c.site_agent_id == agent_id,
                )
            ).one_or_none()
            if exists is None:
                raise PairingError("The pairing operation could not be completed.")
            transaction._execute(
                sa.insert(pairing_challenges).values(
                    challenge_digest=_digest(challenge), organization_id=scope.organization_id,
                    facility_id=scope.facility_id, site_agent_id=agent_id,
                    created_by_user_id=session.user_id, expires_at=expires_at,
                )
            )
            return CreatedPairingChallenge(challenge, expires_at)

        return self._executor.execute(
            session=session, scope=scope, action=HumanAction.PAIRING_CREATE,
            target=AuditTarget("site-agent", agent_id), payload=AuditPayload.create(), mutation=mutation,
        )

    def consume(
        self,
        *,
        challenge: str,
        agent_installation_id: str,
        certificate_signing_request: str,
    ) -> PendingPairing | ConfirmedPairing:
        """Consume exactly one valid challenge; callers receive one generic denial otherwise."""

        try:
            installation_id = require_identity(agent_installation_id, IdentityKind.AGENT_INSTALLATION)
        except (TypeError, ValueError):
            raise PairingError("The pairing request was rejected.") from None
        digest = _digest(challenge)
        now = self._now()
        # The first lookup is digest-only. No unpaired payload can select tenant scope.
        outcome: PendingPairing | ConfirmedPairing | None = None
        rejected = False
        expire_challenge = False
        try:
            with self._store.pairing_transaction() as connection:
                row = connection.execute(
                    sa.select(pairing_challenges)
                    .where(pairing_challenges.c.challenge_digest == digest)
                    .with_for_update()
                ).mappings().one_or_none()
                if row is None:
                    rejected = True
                elif row["status"] == PairingChallengeStatus.ACTIVE.value:
                    if row["expires_at"] <= now:
                        connection.execute(
                            sa.update(pairing_challenges)
                            .where(pairing_challenges.c.challenge_digest == digest)
                            .values(
                                status=PairingChallengeStatus.EXPIRED.value,
                                updated_at=sa.func.clock_timestamp(),
                            )
                        )
                        expire_challenge = True
                    else:
                        try:
                            csr = _validate_csr(certificate_signing_request)
                        except PairingError:
                            attempts = int(row["failed_attempts"]) + 1
                            status = (
                                PairingChallengeStatus.LOCKED.value
                                if attempts >= MAX_FAILED_ATTEMPTS
                                else PairingChallengeStatus.ACTIVE.value
                            )
                            connection.execute(
                                sa.update(pairing_challenges)
                                .where(pairing_challenges.c.challenge_digest == digest)
                                .values(
                                    failed_attempts=attempts,
                                    status=status,
                                    updated_at=sa.func.clock_timestamp(),
                                )
                            )
                            rejected = True
                        else:
                            pending_until = now + CONFIRMATION_LIFETIME
                            existing_installation = connection.execute(
                                sa.select(agent_installations.c.pairing_state)
                                .where(
                                    agent_installations.c.agent_installation_id
                                    == installation_id
                                )
                                .with_for_update()
                            ).scalar_one_or_none()
                            if existing_installation is None:
                                connection.execute(
                                    sa.insert(agent_installations).values(
                                        agent_installation_id=installation_id,
                                        pairing_state="PAIRING_PENDING",
                                    )
                                )
                            elif existing_installation == "UNPAIRED":
                                connection.execute(
                                    sa.update(agent_installations)
                                    .where(
                                        agent_installations.c.agent_installation_id
                                        == installation_id
                                    )
                                    .values(
                                        pairing_state="PAIRING_PENDING",
                                        updated_at=sa.func.clock_timestamp(),
                                    )
                                )
                            else:
                                rejected = True
                            if not rejected:
                                connection.execute(
                                    sa.update(pairing_challenges)
                                    .where(
                                        pairing_challenges.c.challenge_digest == digest,
                                        pairing_challenges.c.status
                                        == PairingChallengeStatus.ACTIVE.value,
                                    )
                                    .values(
                                        status=PairingChallengeStatus.PENDING.value,
                                        agent_installation_id=installation_id,
                                        certificate_signing_request=csr,
                                        confirmation_expires_at=pending_until,
                                        updated_at=sa.func.clock_timestamp(),
                                    )
                                )
                                outcome = PendingPairing(pending_until)
                elif row["status"] == PairingChallengeStatus.PENDING.value:
                    if row["confirmation_expires_at"] <= now:
                        self._expire_pending(connection, row, now)
                        expire_challenge = True
                    elif row["agent_installation_id"] == installation_id:
                        outcome = PendingPairing(row["confirmation_expires_at"])
                    else:
                        rejected = True
                elif row["status"] == PairingChallengeStatus.CONFIRMED.value:
                    if row["agent_installation_id"] == installation_id:
                        outcome = self._confirmed_from_row(row)
                    else:
                        rejected = True
                else:
                    rejected = True
        except (sa.exc.IntegrityError, RuntimeError):
            raise PairingError("The pairing request was rejected.") from None
        if rejected or expire_challenge or outcome is None:
            raise PairingError("The pairing request was rejected.")
        return outcome

    def confirm(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: FacilityScope,
        agent_installation_id: str,
        issuer: DeviceCertificateIssuer,
    ) -> ConfirmedPairing:
        try:
            installation_id = require_identity(agent_installation_id, IdentityKind.AGENT_INSTALLATION)
        except (TypeError, ValueError):
            raise PairingError("The pairing operation could not be completed.") from None
        now = self._now()

        def mutation(transaction: CloudRepositoryTransaction) -> ConfirmedPairing | None:
            row = transaction._execute(
                sa.select(pairing_challenges)
                .where(
                    pairing_challenges.c.organization_id == scope.organization_id,
                    pairing_challenges.c.facility_id == scope.facility_id,
                    pairing_challenges.c.agent_installation_id == installation_id,
                )
                .with_for_update()
            ).mappings().one_or_none()
            if row is None:
                raise PairingError("The pairing operation could not be completed.")
            if row["status"] == PairingChallengeStatus.CONFIRMED.value:
                return self._confirmed_from_row(row)
            if row["status"] != PairingChallengeStatus.PENDING.value or row["confirmation_expires_at"] <= now:
                if row["status"] == PairingChallengeStatus.PENDING.value:
                    self._expire_pending(transaction, row, now)
                return None
            try:
                certificate, endpoint = issuer.issue(str(row["certificate_signing_request"]))
                certificate = _CERTIFICATE.validate_python(certificate)
                endpoint = _ENDPOINT.validate_python(endpoint)
            except Exception:  # noqa: BLE001 - provider exceptions must remain non-disclosing
                raise PairingError("The pairing operation could not be completed.") from None
            transaction._execute(
                sa.update(agent_installations)
                .where(agent_installations.c.agent_installation_id == installation_id)
                .values(
                    organization_id=scope.organization_id, facility_id=scope.facility_id,
                    site_agent_id=row["site_agent_id"],
                    pairing_state="PAIRED",
                    updated_at=sa.func.clock_timestamp(),
                )
            )
            transaction._execute(
                sa.update(pairing_challenges)
                .where(pairing_challenges.c.challenge_digest == row["challenge_digest"])
                .values(
                    status="CONFIRMED",
                    device_certificate=certificate,
                    control_endpoint=endpoint,
                    updated_at=sa.func.clock_timestamp(),
                )
            )
            return ConfirmedPairing(
                assigned_scope=AgentInstallationScope(
                    organization_id=scope.organization_id,
                    facility_id=scope.facility_id,
                    site_agent_id=str(row["site_agent_id"]),
                    agent_installation_id=installation_id,
                ),
                device_certificate=certificate,
                control_endpoint=endpoint,
            )

        confirmed = self._executor.execute(
            session=session, scope=scope, action=HumanAction.PAIRING_CONFIRM,
            target=AuditTarget("facility", scope.facility_id),
            payload=AuditPayload.create(),
            mutation=mutation,
        )
        if confirmed is None:
            raise PairingError("The pairing operation could not be completed.")
        return confirmed

    @staticmethod
    def _confirmed_from_row(row: sa.RowMapping) -> ConfirmedPairing:
        """Materialize the complete cloud-derived scope for edge receipt."""
        return ConfirmedPairing(
            assigned_scope=AgentInstallationScope(
                organization_id=str(row["organization_id"]),
                facility_id=str(row["facility_id"]),
                site_agent_id=str(row["site_agent_id"]),
                agent_installation_id=str(row["agent_installation_id"]),
            ),
            device_certificate=str(row["device_certificate"]),
            control_endpoint=str(row["control_endpoint"]),
        )

    @staticmethod
    def _expire_pending(
        transaction: CloudRepositoryTransaction | Connection,
        row: sa.RowMapping,
        now: datetime,
    ) -> None:
        """Return the unscoped installation to reusable, authority-free state."""

        installation_id = str(row["agent_installation_id"])
        expire_challenge = (
            sa.update(pairing_challenges)
            .where(pairing_challenges.c.challenge_digest == row["challenge_digest"])
            .values(
                status=PairingChallengeStatus.EXPIRED.value,
                agent_installation_id=None,
                certificate_signing_request=None,
                confirmation_expires_at=None,
                device_certificate=None,
                control_endpoint=None,
                updated_at=sa.func.clock_timestamp(),
            )
        )
        reset_installation = (
            sa.update(agent_installations)
            .where(
                agent_installations.c.agent_installation_id == installation_id
            )
            .values(pairing_state="UNPAIRED", updated_at=sa.func.clock_timestamp())
        )
        if isinstance(transaction, CloudRepositoryTransaction):
            transaction._execute(expire_challenge)
            transaction._execute(reset_installation)
        else:
            transaction.execute(expire_challenge)
            transaction.execute(reset_installation)


__all__ = [
    "CHALLENGE_LIFETIME",
    "CONFIRMATION_LIFETIME",
    "MAX_FAILED_ATTEMPTS",
    "AwsIotCertificateIssuer",
    "ConfirmedPairing",
    "CreatedPairingChallenge",
    "DeviceCertificateIssuer",
    "PairingChallengeService",
    "PairingChallengeStatus",
    "PairingError",
    "PendingPairing",
]
