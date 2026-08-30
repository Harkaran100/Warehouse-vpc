"""P1-019 confirmed, challenge-only cloud pairing lifecycle."""

from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any, Protocol

import sqlalchemy as sa
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from pydantic import TypeAdapter
from sqlalchemy.engine import Connection

from warehouse_vpc.cloud.access import ProtectedActionExecutor
from warehouse_vpc.cloud.audit import AuditPayload, AuditTarget
from warehouse_vpc.cloud.auth import AuthenticatedHumanSession
from warehouse_vpc.cloud.authorization import HumanAction
from warehouse_vpc.cloud.repositories import CloudRepositoryStore, CloudRepositoryTransaction
from warehouse_vpc.cloud.schema import (
    agent_device_certificates,
    agent_installations,
    pairing_challenges,
    site_agents,
)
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


class PairingTransportState(StrEnum):
    READY_TO_ISSUE = "READY_TO_ISSUE"
    ISSUING = "ISSUING"
    ISSUED = "ISSUED"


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
    certificate_principal: str | None

    @property
    def agent_installation_id(self) -> str:
        """Keep the installation coordinate explicit for service consumers."""
        return self.assigned_scope.agent_installation_id


@dataclass(frozen=True, slots=True)
class IssuedDeviceCertificate:
    """An inactive provider certificate retained before it can authorize MQTT."""

    device_certificate: str
    control_endpoint: str
    certificate_principal: str
    certificate_arn: str


@dataclass(frozen=True, slots=True)
class _IotArnCoordinates:
    partition: str
    region: str
    account_id: str


@dataclass(frozen=True, slots=True)
class _ProvisioningPlan:
    scope: AgentInstallationScope
    certificate_signing_request: str


class DeviceCertificateIssuer(Protocol):
    """Provider boundary: the caller never supplies a certificate or endpoint."""

    def issue(
        self,
        certificate_signing_request: str,
        scope: AgentInstallationScope,
    ) -> IssuedDeviceCertificate: ...

    def activate(self, issued: IssuedDeviceCertificate, scope: AgentInstallationScope) -> None: ...

    def discard(self, issued: IssuedDeviceCertificate) -> None: ...


class AwsIotCertificateIssuer:
    """AWS IoT issuance adapter selected by TD-004."""

    def __init__(
        self,
        client: Any,
        *,
        control_endpoint: str,
        credential_role_alias_arn: str,
    ) -> None:
        self._client = client
        self._control_endpoint = _ENDPOINT.validate_python(control_endpoint)
        self._credential_role_alias_arn = _credential_role_alias_arn(
            credential_role_alias_arn
        )

    def issue(
        self,
        certificate_signing_request: str,
        scope: AgentInstallationScope,
    ) -> IssuedDeviceCertificate:
        existing = self._find_existing_certificate(certificate_signing_request)
        if existing is not None:
            return existing
        csr = x509.load_der_x509_csr(base64.b64decode(certificate_signing_request, validate=True))
        response = self._client.create_certificate_from_csr(
            certificateSigningRequest=csr.public_bytes(serialization.Encoding.PEM).decode("ascii"),
            setAsActive=False,
        )
        certificate = _CERTIFICATE.validate_python(str(response["certificatePem"]))
        certificate_id = _certificate_principal(str(response["certificateId"]))
        certificate_arn = _certificate_arn(str(response["certificateArn"]), certificate_id)
        return IssuedDeviceCertificate(
            device_certificate=certificate,
            control_endpoint=self._control_endpoint,
            certificate_principal=certificate_id,
            certificate_arn=certificate_arn,
        )

    def activate(self, issued: IssuedDeviceCertificate, scope: AgentInstallationScope) -> None:
        coordinates = _iot_arn_coordinates(issued.certificate_arn, issued.certificate_principal)
        _require_matching_role_alias(self._credential_role_alias_arn, coordinates)
        policy_name = f"warehouse-vpc-agent-{scope.agent_installation_id}"
        policy_document = json.dumps(
            _installation_policy_document(
                scope.agent_installation_id,
                coordinates,
                credential_role_alias_arn=self._credential_role_alias_arn,
            ),
            separators=(",", ":"),
            sort_keys=True,
        )
        try:
            self._client.create_policy(
                policyName=policy_name,
                policyDocument=policy_document,
            )
        except Exception as error:
            if type(error).__name__ not in {"ResourceAlreadyExistsException", "ConflictException"}:
                raise
            self._converge_existing_policy(policy_name, policy_document)
        try:
            self._client.attach_policy(policyName=policy_name, target=issued.certificate_arn)
        except Exception as error:
            if type(error).__name__ not in {"ResourceAlreadyExistsException", "ConflictException"}:
                raise
        self._client.update_certificate(
            certificateId=issued.certificate_principal,
            newStatus="ACTIVE",
        )

    def _converge_existing_policy(self, policy_name: str, policy_document: str) -> None:
        """Version an existing per-installation policy only when it has drifted.

        AWS IoT policies are named per immutable installation and can already
        exist during an interrupted confirmation, certificate rotation, or a
        deployment upgrade. Reattaching an old default document would silently
        omit newly required authority, so activation converges that document
        before making the certificate active. Non-default versions are
        disposable provider history; the application/database retain the
        authoritative certificate and audit history.
        """

        policy = self._client.get_policy(policyName=policy_name)
        default_version = str(policy.get("defaultVersionId", ""))
        if not default_version:
            raise RuntimeError("AWS IoT policy default version is unavailable")
        current = self._client.get_policy_version(
            policyName=policy_name,
            policyVersionId=default_version,
        )
        try:
            current_document = json.loads(str(current["policyDocument"]))
            expected_document = json.loads(policy_document)
        except (KeyError, TypeError, ValueError) as error:
            raise RuntimeError("AWS IoT policy document is unavailable") from error
        if current_document == expected_document:
            return

        versions = self._client.list_policy_versions(policyName=policy_name).get(
            "policyVersions", []
        )
        if not isinstance(versions, list):
            raise TypeError("AWS IoT policy versions are unavailable")
        for version in versions:
            if not isinstance(version, dict):
                raise TypeError("AWS IoT policy versions are unavailable")
            version_id = str(version.get("versionId", ""))
            is_default = bool(version.get("isDefaultVersion", False))
            if not version_id:
                raise RuntimeError("AWS IoT policy versions are unavailable")
            if not is_default:
                self._client.delete_policy_version(
                    policyName=policy_name,
                    policyVersionId=version_id,
                )
        self._client.create_policy_version(
            policyName=policy_name,
            policyDocument=policy_document,
            setAsDefault=True,
        )

    def discard(self, issued: IssuedDeviceCertificate) -> None:
        """Compensate a normal persistence failure without activating a credential."""

        try:
            self._client.update_certificate(
                certificateId=issued.certificate_principal,
                newStatus="INACTIVE",
            )
            self._client.delete_certificate(certificateId=issued.certificate_principal)
        except Exception:  # noqa: BLE001, S110 - best-effort compensation must not mask failure
            # A process crash is reconciled by the stable CSR public key on retry.
            pass

    def deactivate(self, *, certificate_principal: str, certificate_arn: str) -> None:
        """Disable a provider credential without deleting its audit identity.

        P1-022 retains the public certificate record in PostgreSQL.  AWS IoT
        deactivation is idempotent enough for the lifecycle reconciler: a
        repeated request either leaves an inactive certificate inactive or
        reports only a provider-not-found condition already reflected locally.
        """

        principal = _certificate_principal(certificate_principal)
        _certificate_arn(certificate_arn, principal)
        self._client.update_certificate(certificateId=principal, newStatus="INACTIVE")

    def _find_existing_certificate(
        self,
        certificate_signing_request: str,
    ) -> IssuedDeviceCertificate | None:
        """Recover an interrupted issuance by the stable public key in the CSR.

        AWS IoT certificate creation has no caller idempotency key.  The edge's
        CSR is stable across retries and includes that key, so inspecting the
        bounded provisioning retry path is the provider-safe recovery key.
        """

        csr = x509.load_der_x509_csr(base64.b64decode(certificate_signing_request, validate=True))
        expected_key = csr.public_key().public_bytes(
            serialization.Encoding.DER,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        marker: str | None = None
        while True:
            request: dict[str, str] = {} if marker is None else {"marker": marker}
            response = self._client.list_certificates(**request)
            for summary in response.get("certificates", []):
                certificate_id = _certificate_principal(str(summary["certificateId"]))
                description = self._client.describe_certificate(certificateId=certificate_id)
                certificate = _CERTIFICATE.validate_python(
                    str(description["certificateDescription"]["certificatePem"])
                )
                parsed = x509.load_pem_x509_certificate(certificate.encode("ascii"))
                actual_key = parsed.public_key().public_bytes(
                    serialization.Encoding.DER,
                    serialization.PublicFormat.SubjectPublicKeyInfo,
                )
                if actual_key != expected_key:
                    continue
                certificate_arn = _certificate_arn(
                    str(description["certificateDescription"]["certificateArn"]), certificate_id
                )
                return IssuedDeviceCertificate(
                    device_certificate=certificate,
                    control_endpoint=self._control_endpoint,
                    certificate_principal=certificate_id,
                    certificate_arn=certificate_arn,
                )
            marker_value = response.get("nextMarker")
            if not marker_value:
                return None
            marker = str(marker_value)


def _certificate_principal(value: str) -> str:
    """Validate the AWS IoT X.509 principal/certificate identifier."""

    normalized = value.lower()
    if len(normalized) != 64 or any(character not in "0123456789abcdef" for character in normalized):
        raise ValueError("AWS IoT certificate principal must be a 64-character hexadecimal value")
    return normalized


def certificate_fingerprint(certificate_pem: str) -> str:
    """Return the stable public SHA-256 identity of one device certificate."""

    try:
        certificate = x509.load_pem_x509_certificate(certificate_pem.encode("ascii"))
    except (TypeError, ValueError) as exc:
        raise ValueError("device certificate is invalid") from exc
    return certificate.fingerprint(hashes.SHA256()).hex()


def _certificate_arn(value: str, certificate_id: str) -> str:
    """Accept only the AWS IoT certificate ARN returned for this certificate."""

    _iot_arn_coordinates(value, certificate_id)
    return value


def _iot_arn_coordinates(certificate_arn: str, certificate_id: str) -> _IotArnCoordinates:
    parts = certificate_arn.split(":", 5)
    if (
        len(parts) != 6
        or parts[0] != "arn"
        or not parts[1].startswith("aws")
        or parts[2] != "iot"
        or not parts[3]
        or len(parts[4]) != 12
        or not parts[4].isdigit()
        or parts[5] != f"cert/{certificate_id}"
    ):
        raise ValueError("AWS IoT certificate ARN is invalid")
    return _IotArnCoordinates(partition=parts[1], region=parts[3], account_id=parts[4])


def _credential_role_alias_arn(value: str) -> str:
    parts = value.split(":", 5)
    if (
        len(parts) != 6
        or parts[0] != "arn"
        or not parts[1].startswith("aws")
        or parts[2] != "iot"
        or not parts[3]
        or len(parts[4]) != 12
        or not parts[4].isdigit()
        or re.fullmatch(r"rolealias/[A-Za-z0-9=,@-]{1,128}", parts[5]) is None
    ):
        raise ValueError("AWS IoT credential role alias ARN is invalid")
    return value


def _require_matching_role_alias(
    role_alias_arn: str, coordinates: _IotArnCoordinates
) -> None:
    parts = role_alias_arn.split(":", 5)
    if (
        parts[1] != coordinates.partition
        or parts[3] != coordinates.region
        or parts[4] != coordinates.account_id
    ):
        raise ValueError("AWS IoT credential role alias ARN is outside the certificate account")


def _installation_policy_document(
    agent_installation_id: str,
    coordinates: _IotArnCoordinates,
    *,
    credential_role_alias_arn: str,
) -> dict[str, object]:
    """Return the per-installation AWS IoT policy, with no tenant wildcard."""

    prefix = f"warehouse-vpc/v1/{agent_installation_id}"
    resource_prefix = f"arn:{coordinates.partition}:iot:{coordinates.region}:{coordinates.account_id}"
    return {
        "Version": "2012-10-17",
        "Statement": [
            {
                "Effect": "Allow",
                "Action": "iot:Connect",
                "Resource": f"{resource_prefix}:client/{agent_installation_id}",
            },
            {
                "Effect": "Allow",
                "Action": "iot:Publish",
                "Resource": f"{resource_prefix}:topic/{prefix}/requests",
            },
            {
                "Effect": "Allow",
                "Action": "iot:Subscribe",
                "Resource": f"{resource_prefix}:topicfilter/{prefix}/responses",
            },
            {
                "Effect": "Allow",
                "Action": "iot:Receive",
                "Resource": f"{resource_prefix}:topic/{prefix}/responses",
            },
            {
                "Effect": "Allow",
                "Action": "iot:AssumeRoleWithCertificate",
                "Resource": credential_role_alias_arn,
            },
        ],
    }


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
                            prior_pending_rows = connection.execute(
                                sa.select(pairing_challenges)
                                .where(
                                    pairing_challenges.c.agent_installation_id
                                    == installation_id,
                                    pairing_challenges.c.status
                                    == PairingChallengeStatus.PENDING.value,
                                )
                                .with_for_update()
                            ).mappings().all()
                            existing_installation = connection.execute(
                                sa.select(agent_installations.c.pairing_state)
                                .where(
                                    agent_installations.c.agent_installation_id
                                    == installation_id
                                )
                                .with_for_update()
                            ).scalar_one_or_none()
                            if existing_installation == "PAIRING_PENDING":
                                if (
                                    len(prior_pending_rows) == 1
                                    and prior_pending_rows[0]["confirmation_expires_at"] <= now
                                ):
                                    self._expire_pending(
                                        connection,
                                        prior_pending_rows[0],
                                        now,
                                    )
                                    existing_installation = "UNPAIRED"
                                else:
                                    rejected = True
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
                            elif existing_installation != "UNPAIRED":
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
                                        transport_state=PairingTransportState.READY_TO_ISSUE.value,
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

        def reserve(
            transaction: CloudRepositoryTransaction,
        ) -> ConfirmedPairing | IssuedDeviceCertificate | _ProvisioningPlan | None:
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
            issued = self._issued_from_row(row)
            if issued is not None:
                return issued
            transport_state = row["transport_state"] or PairingTransportState.READY_TO_ISSUE.value
            if transport_state not in {
                PairingTransportState.READY_TO_ISSUE.value,
                PairingTransportState.ISSUING.value,
            }:
                raise PairingError("The pairing operation could not be completed.")
            transaction._execute(
                sa.update(pairing_challenges)
                .where(pairing_challenges.c.challenge_digest == row["challenge_digest"])
                .values(
                    transport_state=PairingTransportState.ISSUING.value,
                    updated_at=sa.func.clock_timestamp(),
                )
            )
            return _ProvisioningPlan(
                scope=AgentInstallationScope(
                    organization_id=scope.organization_id,
                    facility_id=scope.facility_id,
                    site_agent_id=str(row["site_agent_id"]),
                    agent_installation_id=installation_id,
                ),
                certificate_signing_request=str(row["certificate_signing_request"]),
            )

        reserved = self._executor.execute(
            session=session, scope=scope, action=HumanAction.PAIRING_CONFIRM,
            target=AuditTarget("facility", scope.facility_id),
            payload=AuditPayload.create(),
            mutation=reserve,
        )
        if reserved is None:
            raise PairingError("The pairing operation could not be completed.")
        if isinstance(reserved, ConfirmedPairing):
            return reserved
        if isinstance(reserved, _ProvisioningPlan):
            with self._store.pairing_provisioning_lock(installation_id):
                latest = self._provisioned_or_confirmed(scope, installation_id)
                if isinstance(latest, ConfirmedPairing):
                    return latest
                try:
                    issued = latest or self._validate_issued(
                        issuer.issue(reserved.certificate_signing_request, reserved.scope)
                    )
                    if latest is None:
                        self._persist_issued(
                            session=session,
                            scope=scope,
                            installation_id=installation_id,
                            issued=issued,
                        )
                    issuer.activate(issued, reserved.scope)
                except Exception:  # noqa: BLE001 - provider/storage details stay non-disclosing
                    # If persistence failed in the normal process, remove the inactive
                    # certificate. A crash is recovered on retry by the stable CSR key.
                    if latest is None and "issued" in locals():
                        issuer.discard(issued)
                    raise PairingError("The pairing operation could not be completed.") from None
                return self._finalize_issued(
                    session=session,
                    scope=scope,
                    installation_id=installation_id,
                )
        else:
            issued = reserved
            provisioning_scope = AgentInstallationScope(
                organization_id=scope.organization_id,
                facility_id=scope.facility_id,
                site_agent_id=self._site_agent_id(scope, installation_id),
                agent_installation_id=installation_id,
            )
        try:
            issuer.activate(issued, provisioning_scope)
        except Exception:  # noqa: BLE001 - durable ISSUED state is retried safely
            raise PairingError("The pairing operation could not be completed.") from None
        return self._finalize_issued(
            session=session,
            scope=scope,
            installation_id=installation_id,
        )

    def _provisioned_or_confirmed(
        self,
        scope: FacilityScope,
        installation_id: str,
    ) -> ConfirmedPairing | IssuedDeviceCertificate | None:
        with self._store.pairing_transaction() as connection:
            row = connection.execute(
                sa.select(pairing_challenges)
                .where(
                    pairing_challenges.c.organization_id == scope.organization_id,
                    pairing_challenges.c.facility_id == scope.facility_id,
                    pairing_challenges.c.agent_installation_id == installation_id,
                )
            ).mappings().one_or_none()
        if row is None:
            raise PairingError("The pairing operation could not be completed.")
        if row["status"] == PairingChallengeStatus.CONFIRMED.value:
            return self._confirmed_from_row(row)
        return self._issued_from_row(row)

    @staticmethod
    def _validate_issued(value: IssuedDeviceCertificate) -> IssuedDeviceCertificate:
        principal = _certificate_principal(value.certificate_principal)
        return IssuedDeviceCertificate(
            device_certificate=_CERTIFICATE.validate_python(value.device_certificate),
            control_endpoint=_ENDPOINT.validate_python(value.control_endpoint),
            certificate_principal=principal,
            certificate_arn=_certificate_arn(value.certificate_arn, principal),
        )

    def _persist_issued(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: FacilityScope,
        installation_id: str,
        issued: IssuedDeviceCertificate,
    ) -> None:
        def mutation(transaction: CloudRepositoryTransaction) -> None:
            row = transaction._execute(
                sa.select(pairing_challenges)
                .where(
                    pairing_challenges.c.organization_id == scope.organization_id,
                    pairing_challenges.c.facility_id == scope.facility_id,
                    pairing_challenges.c.agent_installation_id == installation_id,
                    pairing_challenges.c.status == PairingChallengeStatus.PENDING.value,
                )
                .with_for_update()
            ).mappings().one_or_none()
            if row is None or row["transport_state"] != PairingTransportState.ISSUING.value:
                raise PairingError("The pairing operation could not be completed.")
            transaction._execute(
                sa.update(pairing_challenges)
                .where(pairing_challenges.c.challenge_digest == row["challenge_digest"])
                .values(
                    transport_state=PairingTransportState.ISSUED.value,
                    device_certificate=issued.device_certificate,
                    control_endpoint=issued.control_endpoint,
                    certificate_principal=issued.certificate_principal,
                    certificate_arn=issued.certificate_arn,
                    updated_at=sa.func.clock_timestamp(),
                )
            )

        self._executor.execute(
            session=session, scope=scope, action=HumanAction.PAIRING_CONFIRM,
            target=AuditTarget("facility", scope.facility_id), payload=AuditPayload.create(), mutation=mutation,
        )

    def _finalize_issued(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: FacilityScope,
        installation_id: str,
    ) -> ConfirmedPairing:
        def mutation(transaction: CloudRepositoryTransaction) -> ConfirmedPairing:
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
            issued = self._issued_from_row(row)
            if issued is None:
                raise PairingError("The pairing operation could not be completed.")
            transaction._execute(
                sa.update(agent_installations)
                .where(agent_installations.c.agent_installation_id == installation_id)
                .values(
                    organization_id=scope.organization_id,
                    facility_id=scope.facility_id,
                    site_agent_id=row["site_agent_id"],
                    pairing_state="PAIRED",
                    updated_at=sa.func.clock_timestamp(),
                )
            )
            transaction._execute(
                sa.insert(agent_device_certificates).values(
                    certificate_principal=issued.certificate_principal,
                    certificate_arn=issued.certificate_arn,
                    certificate_sha256=certificate_fingerprint(issued.device_certificate),
                    agent_installation_id=installation_id,
                    status="ACTIVE",
                    activated_at=sa.func.clock_timestamp(),
                )
            )
            transaction._execute(
                sa.update(pairing_challenges)
                .where(pairing_challenges.c.challenge_digest == row["challenge_digest"])
                .values(status=PairingChallengeStatus.CONFIRMED.value, updated_at=sa.func.clock_timestamp())
            )
            return ConfirmedPairing(
                assigned_scope=AgentInstallationScope(
                    organization_id=scope.organization_id,
                    facility_id=scope.facility_id,
                    site_agent_id=str(row["site_agent_id"]),
                    agent_installation_id=installation_id,
                ),
                device_certificate=issued.device_certificate,
                control_endpoint=issued.control_endpoint,
                certificate_principal=issued.certificate_principal,
            )

        return self._executor.execute(
            session=session, scope=scope, action=HumanAction.PAIRING_CONFIRM,
            target=AuditTarget("facility", scope.facility_id), payload=AuditPayload.create(), mutation=mutation,
        )

    def _site_agent_id(self, scope: FacilityScope, installation_id: str) -> str:
        with self._store.pairing_transaction() as connection:
            value = connection.execute(
                sa.select(pairing_challenges.c.site_agent_id).where(
                    pairing_challenges.c.organization_id == scope.organization_id,
                    pairing_challenges.c.facility_id == scope.facility_id,
                    pairing_challenges.c.agent_installation_id == installation_id,
                )
            ).scalar_one_or_none()
        if value is None:
            raise PairingError("The pairing operation could not be completed.")
        return str(value)

    @staticmethod
    def _issued_from_row(row: sa.RowMapping) -> IssuedDeviceCertificate | None:
        if row["transport_state"] != PairingTransportState.ISSUED.value:
            return None
        fields = ("device_certificate", "control_endpoint", "certificate_principal", "certificate_arn")
        if any(row[field] is None for field in fields):
            raise PairingError("The pairing operation could not be completed.")
        return IssuedDeviceCertificate(
            device_certificate=str(row["device_certificate"]),
            control_endpoint=str(row["control_endpoint"]),
            certificate_principal=str(row["certificate_principal"]),
            certificate_arn=str(row["certificate_arn"]),
        )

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
            certificate_principal=(
                str(row["certificate_principal"])
                if row["certificate_principal"] is not None
                else None
            ),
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
                certificate_principal=None,
                certificate_arn=None,
                transport_state=None,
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
    "IssuedDeviceCertificate",
    "PairingChallengeService",
    "PairingChallengeStatus",
    "PairingError",
    "PairingTransportState",
    "PendingPairing",
    "certificate_fingerprint",
]
