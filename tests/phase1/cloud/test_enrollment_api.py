from __future__ import annotations

import base64
from datetime import UTC, datetime, timedelta

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from fastapi.testclient import TestClient

from warehouse_vpc.cloud.api import create_cloud_api
from warehouse_vpc.cloud.auth import AuthenticatedHumanSession
from warehouse_vpc.cloud.pairing import ConfirmedPairing, PairingError, PendingPairing
from warehouse_vpc.contracts.catalogue import (
    AdvertisedContractSupport,
    AgentCapabilityAdvertisement,
)
from warehouse_vpc.contracts.envelope import ContractEnvelope, OperationReference
from warehouse_vpc.contracts.identity import IdentityKind, new_identity
from warehouse_vpc.contracts.scope import AgentInstallationScope, EnrollmentScope
from warehouse_vpc.contracts.trust import EnrollmentClaim, EnrollmentResponse


class _Authenticator:
    def authenticate(self, _access_token: str) -> AuthenticatedHumanSession:
        now = datetime(2026, 8, 17, tzinfo=UTC)
        return AuthenticatedHumanSession(
            user_id="usr_" + "a" * 32,
            issued_at=now,
            expires_at=now + timedelta(minutes=15),
            authenticated_at=now,
        )


class _PairingService:
    def __init__(self, result: PendingPairing | ConfirmedPairing | BaseException) -> None:
        self.result = result
        self.calls: list[tuple[str, str, str]] = []

    def consume(
        self,
        *,
        challenge: str,
        agent_installation_id: str,
        certificate_signing_request: str,
    ) -> PendingPairing | ConfirmedPairing:
        self.calls.append((challenge, agent_installation_id, certificate_signing_request))
        if isinstance(self.result, BaseException):
            raise self.result
        return self.result


def _advertisement() -> AgentCapabilityAdvertisement:
    return AgentCapabilityAdvertisement(
        agent_software_version="1.0.0",
        supported_contracts=(
            AdvertisedContractSupport(
                contract_name="trust.enrollment_claim",
                schema_versions=(1,),
            ),
            AdvertisedContractSupport(
                contract_name="trust.enrollment_result",
                schema_versions=(1,),
            ),
        ),
    )


def _claim_envelope(challenge: str) -> ContractEnvelope[EnrollmentClaim]:
    private_key = ec.generate_private_key(ec.SECP256R1())
    csr = (
        x509.CertificateSigningRequestBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "edge")]))
        .sign(private_key, hashes.SHA256())
    )
    installation_id = new_identity(IdentityKind.AGENT_INSTALLATION)
    return ContractEnvelope[EnrollmentClaim].create(
        contract_name="trust.enrollment_claim",
        schema_version=1,
        operation=OperationReference(
            kind="enrollment_claim",
            identity=new_identity(IdentityKind.OPERATION),
        ),
        scope=EnrollmentScope(agent_installation_id=installation_id),
        payload=EnrollmentClaim(
            enrollment_challenge=challenge,
            certificate_signing_request=base64.b64encode(
                csr.public_bytes(serialization.Encoding.DER)
            ).decode("ascii"),
            advertisement=_advertisement(),
        ),
        produced_at=datetime(2026, 8, 17, tzinfo=UTC),
    )


def test_enrollment_endpoint_uses_pending_scope_and_returns_typed_pending_result() -> None:
    challenge = "SYNTHETIC_ENROLLMENT_CHALLENGE_01"
    request = _claim_envelope(challenge)
    service = _PairingService(
        PendingPairing(confirmation_expires_at=datetime(2026, 8, 17, 12, 15, tzinfo=UTC))
    )

    response = TestClient(create_cloud_api(_Authenticator(), pairing_service=service)).post(
        "/api/v1/agent/enrollment",
        content=request.canonical_bytes(),
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 200
    received = ContractEnvelope[EnrollmentResponse].from_json(response.content)
    assert isinstance(request.scope, EnrollmentScope)
    assert received.scope == request.scope
    assert received.payload.result.status == "PAIRING_PENDING"
    assert service.calls == [
        (
            challenge,
            request.scope.agent_installation_id,
            request.payload.certificate_signing_request,
        )
    ]
    assert "organization" not in response.text
    assert "facility" not in response.text


def test_enrollment_endpoint_returns_confirmed_scope_only_from_pairing_service() -> None:
    request = _claim_envelope("SYNTHETIC_ENROLLMENT_CHALLENGE_02")
    assert isinstance(request.scope, EnrollmentScope)
    scope = AgentInstallationScope(
        organization_id=new_identity(IdentityKind.ORGANIZATION),
        facility_id=new_identity(IdentityKind.FACILITY),
        site_agent_id=new_identity(IdentityKind.SITE_AGENT),
        agent_installation_id=request.scope.agent_installation_id,
    )
    certificate = "-----BEGIN CERTIFICATE-----\n" + "A" * 88 + "\n-----END CERTIFICATE-----\n"
    service = _PairingService(
        ConfirmedPairing(
            assigned_scope=scope,
            device_certificate=certificate,
            control_endpoint="edge.iot.example.com",
            certificate_principal="a" * 64,
        )
    )

    response = TestClient(create_cloud_api(_Authenticator(), pairing_service=service)).post(
        "/api/v1/agent/enrollment",
        content=request.canonical_bytes(),
        headers={"Content-Type": "application/json"},
    )

    received = ContractEnvelope[EnrollmentResponse].from_json(response.content)
    assert received.payload.result.status == "PAIRED"
    assert received.payload.result.assigned_scope == scope
    assert received.payload.result.device_certificate == certificate


def test_enrollment_rejection_is_a_non_disclosing_contract_result() -> None:
    challenge = "SYNTHETIC_ENROLLMENT_CHALLENGE_03"
    request = _claim_envelope(challenge)
    service = _PairingService(PairingError("internal challenge digest detail"))

    response = TestClient(create_cloud_api(_Authenticator(), pairing_service=service)).post(
        "/api/v1/agent/enrollment",
        content=request.canonical_bytes(),
        headers={"Content-Type": "application/json"},
    )

    received = ContractEnvelope[EnrollmentResponse].from_json(response.content)
    assert received.payload.result.status == "REJECTED"
    assert received.payload.result.error.code == "FORBIDDEN"
    assert challenge not in response.text
    assert "internal challenge" not in response.text


def test_enrollment_endpoint_rejects_malformed_input_without_echoing_it() -> None:
    canary = "SYNTHETIC_SECRET_MUST_NOT_BE_ECHOED"
    response = TestClient(
        create_cloud_api(
            _Authenticator(),
            pairing_service=_PairingService(
                PendingPairing(confirmation_expires_at=datetime(2026, 8, 17, tzinfo=UTC))
            ),
        )
    ).post(
        "/api/v1/agent/enrollment",
        content=('{"enrollment_challenge":"' + canary + '"}').encode(),
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 422
    assert response.json()["code"] == "INVALID_REQUEST"
    assert canary not in response.text
