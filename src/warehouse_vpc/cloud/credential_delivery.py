"""P1-027 version-pinned RTSP delivery through authenticated agent requests."""

from __future__ import annotations

import base64
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime

import sqlalchemy as sa

from warehouse_vpc.cloud.agent_auth import AgentRequestAuthenticator
from warehouse_vpc.cloud.credentials import CredentialError, CredentialSecretReader
from warehouse_vpc.cloud.repositories import CloudRepositoryStore
from warehouse_vpc.cloud.schema import camera_credentials, credential_delivery_receipts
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
    """The IAM gateway did not present the one approved device role session."""


_DEVICE_ROLE_ARN = re.compile(
    r"^arn:(aws(?:-[a-z]+)?):iam::([0-9]{12}):role/([A-Za-z0-9+=,.@_-]{1,64})$"
)


def _device_role_arn(value: str) -> str:
    if not isinstance(value, str) or _DEVICE_ROLE_ARN.fullmatch(value) is None:
        raise ValueError("agent credential IAM role ARN is invalid")
    return value


def _assumed_role_prefix(role_arn: str) -> str:
    matched = _DEVICE_ROLE_ARN.fullmatch(role_arn)
    if matched is None:  # pragma: no cover - constructor validation owns this.
        raise ValueError("agent credential IAM role ARN is invalid")
    partition, account_id, role_name = matched.groups()
    return f"arn:{partition}:sts::{account_id}:assumed-role/{role_name}/"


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
        iam_role_arn: str,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._store = store
        self._authenticator = authenticator
        self._secrets = secret_store
        self._iam_role_arn = _device_role_arn(iam_role_arn)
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

    def deliver_from_api_gateway_iam(
        self,
        *,
        api_gateway_event: Mapping[str, object],
        certificate_principal: str,
        request: ContractEnvelope[CredentialDeliveryRequest],
    ) -> CredentialDeliveryResponse:
        """Accept only the certificate ID bound into the IoT-issued IAM policy.

        API Gateway verifies SigV4 and the device role allows only a resource
        path containing ``credentials-iot:AwsCertificateId``. This boundary
        independently requires that exact role session and path parameter,
        then lets the existing P1-021 gate enforce current certificate,
        pairing, scope, freshness, and replay state.
        """

        return self.deliver(
            certificate_principal=self._iam_certificate_principal(
                api_gateway_event, certificate_principal
            ),
            request=request,
        )

    def lifecycle_from_api_gateway_iam(
        self,
        *,
        api_gateway_event: Mapping[str, object],
        certificate_principal: str,
        request: ContractEnvelope[CredentialLifecycleRequest],
    ) -> CredentialLifecycleResponse:
        return self.lifecycle(
            certificate_principal=self._iam_certificate_principal(
                api_gateway_event, certificate_principal
            ),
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

    def _iam_certificate_principal(
        self, event: Mapping[str, object], certificate_principal: str
    ) -> str:
        try:
            principal = certificate_principal.lower()
            if re.fullmatch(r"[0-9a-f]{64}", principal) is None:
                raise ValueError("certificate principal is invalid")
            request_context = event["requestContext"]
            if not isinstance(request_context, Mapping):
                raise TypeError("request context is invalid")
            identity = request_context["identity"]
            if not isinstance(identity, Mapping):
                raise TypeError("request identity is invalid")
            user_arn = identity["userArn"]
            access_key = identity["accessKey"]
            if not isinstance(user_arn, str) or not isinstance(access_key, str):
                raise TypeError("request identity is invalid")
            expected_session_prefix = _assumed_role_prefix(self._iam_role_arn)
            if (
                not user_arn.startswith(expected_session_prefix)
                or not user_arn.removeprefix(expected_session_prefix)
                or re.fullmatch(r"ASIA[A-Z0-9]{12,124}", access_key) is None
            ):
                raise ValueError("request identity is invalid")
            path_parameters = event["pathParameters"]
            if (
                not isinstance(path_parameters, Mapping)
                or path_parameters.get("certificate_principal") != principal
            ):
                raise ValueError("request path identity is invalid")
        except (KeyError, TypeError, ValueError) as exc:
            raise CredentialDeliveryAuthenticationError(
                "credential delivery is unavailable"
            ) from exc
        return principal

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
