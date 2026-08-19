"""P1-027 version-pinned RTSP delivery through authenticated agent requests."""

from __future__ import annotations

import base64
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime

import sqlalchemy as sa
from cryptography import x509
from cryptography.hazmat.primitives import hashes

from warehouse_vpc.cloud.agent_auth import AgentRequestAuthenticator
from warehouse_vpc.cloud.credentials import CredentialError, CredentialSecretReader
from warehouse_vpc.cloud.repositories import CloudRepositoryStore
from warehouse_vpc.cloud.schema import (
    agent_device_certificates,
    camera_credentials,
    credential_delivery_receipts,
)
from warehouse_vpc.contracts.credentials import (
    CredentialDeliveryRequest,
    CredentialDeliveryResponse,
    CredentialLifecycleRequest,
    CredentialLifecycleResponse,
)
from warehouse_vpc.contracts.envelope import ContractEnvelope
from warehouse_vpc.contracts.identity import IdentityKind, require_identity
from warehouse_vpc.contracts.scope import AgentInstallationScope, FacilityScope
from warehouse_vpc.contracts.trust import TRUST_CONTRACT_CATALOGUE, validate_envelope_policy


class CredentialDeliveryError(RuntimeError):
    """A bounded delivery failure that never includes credential plaintext."""


class CredentialDeliveryAuthenticationError(CredentialDeliveryError):
    """The mTLS gateway did not present one currently known device certificate."""


@dataclass(frozen=True, slots=True)
class _PinnedCredential:
    credential_id: str
    credential_version: int
    camera_id: str
    secret_reference: str
    secret_version_reference: str


class CredentialDeliveryService:
    def __init__(
        self,
        store: CloudRepositoryStore,
        authenticator: AgentRequestAuthenticator,
        secret_store: CredentialSecretReader,
        *,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._store = store
        self._authenticator = authenticator
        self._secrets = secret_store
        self._now = now or (lambda: datetime.now(UTC))

    def deliver(
        self,
        *,
        certificate_principal: str,
        request: ContractEnvelope[CredentialDeliveryRequest],
    ) -> CredentialDeliveryResponse:
        if not isinstance(request.payload, CredentialDeliveryRequest):
            raise TypeError("credential delivery requires its typed request")
        definition = TRUST_CONTRACT_CATALOGUE.definition("credential.delivery")
        if definition is None:
            raise CredentialDeliveryError("credential delivery contract is not registered")
        try:
            validate_envelope_policy(
                request,
                definition,
                expected_direction=definition.direction,
                expected_payload_type=CredentialDeliveryRequest,
            )
        except (TypeError, ValueError) as exc:
            raise CredentialDeliveryError("credential delivery request is invalid") from exc
        decision = self._authenticator.authenticate(
            certificate_principal=certificate_principal,
            envelope=request,
        )
        receipt = self._receipt(decision.scope, request)
        try:
            secret = self._secrets.read(
                secret_reference=receipt.secret_reference,
                version_reference=receipt.secret_version_reference,
            )
        except CredentialError as exc:
            raise CredentialDeliveryError("credential delivery is unavailable") from exc
        return CredentialDeliveryResponse(
            request_message_id=request.message_id,
            credential_id=receipt.credential_id,
            credential_version=receipt.credential_version,
            camera_id=receipt.camera_id,
            scope=decision.scope,
            secret_payload=base64.b64encode(secret).decode("ascii"),
        )

    def deliver_from_api_gateway_mtls(
        self,
        *,
        api_gateway_event: Mapping[str, object],
        request: ContractEnvelope[CredentialDeliveryRequest],
    ) -> CredentialDeliveryResponse:
        """Accept only a certificate supplied by the mTLS API Gateway context.

        The caller cannot provide a principal in an HTTP header or payload. API
        Gateway performs the TLS trust-store check; this boundary derives a
        stable public fingerprint from its forwarded certificate, maps it to
        the issued installation certificate, then lets P1-021 check current
        paired/revocation state and the request scope.
        """

        return self.deliver(
            certificate_principal=self._mtls_certificate_principal(api_gateway_event),
            request=request,
        )

    def lifecycle_from_api_gateway_mtls(
        self,
        *,
        api_gateway_event: Mapping[str, object],
        request: ContractEnvelope[CredentialLifecycleRequest],
    ) -> CredentialLifecycleResponse:
        return self.lifecycle(
            certificate_principal=self._mtls_certificate_principal(api_gateway_event),
            request=request,
        )

    def lifecycle(
        self,
        *,
        certificate_principal: str,
        request: ContractEnvelope[CredentialLifecycleRequest],
    ) -> CredentialLifecycleResponse:
        if not isinstance(request.payload, CredentialLifecycleRequest):
            raise TypeError("credential lifecycle requires its typed request")
        definition = TRUST_CONTRACT_CATALOGUE.definition("credential.lifecycle")
        if definition is None:
            raise CredentialDeliveryError("credential lifecycle contract is not registered")
        try:
            validate_envelope_policy(
                request,
                definition,
                expected_direction=definition.direction,
                expected_payload_type=CredentialLifecycleRequest,
            )
        except (TypeError, ValueError) as exc:
            raise CredentialDeliveryError("credential lifecycle request is invalid") from exc
        decision = self._authenticator.authenticate(
            certificate_principal=certificate_principal,
            envelope=request,
        )
        with self._store.transaction(
            FacilityScope(organization_id=decision.scope.organization_id, facility_id=decision.scope.facility_id)
        ) as transaction:
            credential = (
                transaction._execute(
                    sa.select(camera_credentials).where(
                        camera_credentials.c.credential_id == request.payload.credential_id,
                        camera_credentials.c.camera_id == request.payload.camera_id,
                        camera_credentials.c.organization_id == decision.scope.organization_id,
                        camera_credentials.c.facility_id == decision.scope.facility_id,
                    )
                )
                .mappings()
                .one_or_none()
            )
        if credential is None:
            raise CredentialDeliveryError("credential delivery is unavailable")
        active = str(credential["status"]) == "ACTIVE"
        return CredentialLifecycleResponse(
            request_message_id=request.message_id,
            credential_id=str(credential["credential_id"]),
            camera_id=str(credential["camera_id"]),
            scope=decision.scope,
            status="ACTIVE" if active else "REVOKED",
            credential_version=int(credential["credential_version"]) if active else None,
        )

    def _mtls_certificate_principal(self, event: Mapping[str, object]) -> str:
        try:
            request_context = event["requestContext"]
            if not isinstance(request_context, Mapping):
                raise TypeError("request context is invalid")
            identity = request_context["identity"]
            if not isinstance(identity, Mapping):
                raise TypeError("request identity is invalid")
            client_certificate = identity["clientCert"]
            if not isinstance(client_certificate, Mapping):
                raise TypeError("client certificate is invalid")
            certificate_pem = client_certificate["clientCertPem"]
            if not isinstance(certificate_pem, str):
                raise TypeError("client certificate is invalid")
            certificate = x509.load_pem_x509_certificate(certificate_pem.encode("ascii"))
            certificate_sha256 = certificate.fingerprint(hashes.SHA256()).hex()
        except (KeyError, TypeError, ValueError) as exc:
            raise CredentialDeliveryAuthenticationError(
                "credential delivery is unavailable"
            ) from exc
        with self._store.pairing_transaction() as connection:
            principal = connection.execute(
                sa.select(agent_device_certificates.c.certificate_principal).where(
                    agent_device_certificates.c.certificate_sha256 == certificate_sha256
                )
            ).scalar_one_or_none()
        if principal is None:
            raise CredentialDeliveryAuthenticationError("credential delivery is unavailable")
        return str(principal)

    def _receipt(
        self,
        scope: AgentInstallationScope,
        request: ContractEnvelope[CredentialDeliveryRequest],
    ) -> _PinnedCredential:
        operation_identity = require_identity(request.operation.identity, IdentityKind.OPERATION)
        payload = request.payload
        with self._store.transaction(
            FacilityScope(organization_id=scope.organization_id, facility_id=scope.facility_id)
        ) as transaction:
            existing = (
                transaction._execute(
                    sa.select(credential_delivery_receipts)
                    .where(credential_delivery_receipts.c.operation_identity == operation_identity)
                    .with_for_update()
                )
                .mappings()
                .one_or_none()
            )
            if existing is not None:
                if (
                    str(existing["agent_installation_id"]) != scope.agent_installation_id
                    or str(existing["credential_id"]) != payload.credential_id
                    or str(existing["camera_id"]) != payload.camera_id
                ):
                    raise CredentialDeliveryError("credential delivery request conflicts")
                credential_status = transaction._execute(
                    sa.select(camera_credentials.c.status).where(
                        camera_credentials.c.credential_id == payload.credential_id,
                        camera_credentials.c.organization_id == scope.organization_id,
                        camera_credentials.c.facility_id == scope.facility_id,
                    )
                ).scalar_one_or_none()
                if credential_status != "ACTIVE":
                    raise CredentialDeliveryError("credential delivery is unavailable")
                return _receipt_values(existing)
            credential = (
                transaction._execute(
                    sa.select(camera_credentials)
                    .where(
                        camera_credentials.c.credential_id == payload.credential_id,
                        camera_credentials.c.organization_id == scope.organization_id,
                        camera_credentials.c.facility_id == scope.facility_id,
                        camera_credentials.c.camera_id == payload.camera_id,
                        camera_credentials.c.status == "ACTIVE",
                    )
                    .with_for_update()
                )
                .mappings()
                .one_or_none()
            )
            if credential is None:
                raise CredentialDeliveryError("credential delivery is unavailable")
            pinned = _PinnedCredential(
                credential_id=str(credential["credential_id"]),
                credential_version=int(credential["credential_version"]),
                camera_id=str(credential["camera_id"]),
                secret_reference=str(credential["secret_reference"]),
                secret_version_reference=str(credential["secret_version_reference"]),
            )
            values = {
                "operation_identity": operation_identity,
                "agent_installation_id": scope.agent_installation_id,
                "organization_id": scope.organization_id,
                "facility_id": scope.facility_id,
                "credential_id": pinned.credential_id,
                "credential_version": pinned.credential_version,
                "camera_id": pinned.camera_id,
                "secret_reference": pinned.secret_reference,
                "secret_version_reference": pinned.secret_version_reference,
            }
            transaction._execute(sa.insert(credential_delivery_receipts).values(**values))
            return pinned


def _receipt_values(row: sa.RowMapping) -> _PinnedCredential:
    return _PinnedCredential(
        credential_id=str(row["credential_id"]),
        credential_version=int(row["credential_version"]),
        camera_id=str(row["camera_id"]),
        secret_reference=str(row["secret_reference"]),
        secret_version_reference=str(row["secret_version_reference"]),
    )


__all__ = [
    "CredentialDeliveryAuthenticationError",
    "CredentialDeliveryError",
    "CredentialDeliveryService",
]
