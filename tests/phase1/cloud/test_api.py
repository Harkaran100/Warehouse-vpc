from __future__ import annotations

import base64
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from warehouse_vpc.cloud.api import (
    CORRELATION_HEADER,
    create_cloud_api,
    create_human_api,
    create_lambda_handler,
)
from warehouse_vpc.cloud.auth import (
    AuthenticatedHumanSession,
    AuthenticationServiceUnavailable,
    SessionAuthenticationError,
)
from warehouse_vpc.cloud.authorization import AuthorizationDeniedError
from warehouse_vpc.cloud.credentials import CredentialError, CredentialSecretStoreError
from warehouse_vpc.cloud.health import AgentHealthSnapshot
from warehouse_vpc.cloud.health_diagnostics import (
    ConfigurationDiagnostics,
    OutboxDiagnostics,
    PlatformHealthDiagnostics,
)
from warehouse_vpc.contracts.catalogue import (
    AdvertisedContractSupport,
    AgentCapabilityAdvertisement,
)
from warehouse_vpc.contracts.credentials import (
    CameraCredentialMetadata,
    CredentialDeliveryRequest,
    CredentialDeliveryResponse,
    CredentialLifecycleRequest,
    CredentialLifecycleResponse,
)
from warehouse_vpc.contracts.envelope import ContractEnvelope, OperationReference
from warehouse_vpc.contracts.errors import ErrorCode
from warehouse_vpc.contracts.identity import IdentityKind, new_identity
from warehouse_vpc.contracts.scope import AgentInstallationScope, FacilityScope

USER_ID = "usr_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
TEST_ACCESS_TOKEN = "synthetic.access.token"  # noqa: S105 - deliberately non-secret test value
ORG = "org_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
FAC = "fac_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
CAM = "cam_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
CANARY = "rtsp://canary:phase1-api-canary@camera.example.test/live"


class _Authenticator:
    def __init__(self, result: AuthenticatedHumanSession | BaseException) -> None:
        self.result = result
        self.received: list[str] = []

    def authenticate(self, access_token: str) -> AuthenticatedHumanSession:
        self.received.append(access_token)
        if isinstance(self.result, BaseException):
            raise self.result
        return self.result


class _CredentialService:
    def __init__(self) -> None:
        self.received: list[object] = []

    def create(self, **kwargs: object) -> CameraCredentialMetadata:
        self.received.append(kwargs)
        return _credential_metadata()

    def replace(self, **kwargs: object) -> CameraCredentialMetadata:
        self.received.append(kwargs)
        return _credential_metadata()


class _FailingCredentialService:
    def __init__(self, error: CredentialError) -> None:
        self.error = error

    def create(self, **_: object) -> CameraCredentialMetadata:
        raise self.error

    def replace(self, **_: object) -> CameraCredentialMetadata:
        raise self.error


class _CredentialDeliveryService:
    def __init__(self) -> None:
        self.received: list[tuple[object, str, object]] = []

    def deliver_from_api_gateway_iam(
        self, *, api_gateway_event: object, certificate_principal: str, request: object
    ) -> CredentialDeliveryResponse:
        self.received.append((api_gateway_event, certificate_principal, request))
        assert isinstance(request, ContractEnvelope)
        assert isinstance(request.scope, AgentInstallationScope)
        return CredentialDeliveryResponse(
            request_message_id=request.message_id,
            credential_id="cred_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            credential_version=1,
            camera_id=CAM,
            scope=request.scope,
            secret_payload=base64.b64encode(
                b'{"rtsp_uri":"rtsp://synthetic@example.test/live"}'
            ).decode(),
        )

    def lifecycle_from_api_gateway_iam(
        self, *, api_gateway_event: object, certificate_principal: str, request: object
    ) -> CredentialLifecycleResponse:
        self.received.append((api_gateway_event, certificate_principal, request))
        assert isinstance(request, ContractEnvelope)
        assert isinstance(request.scope, AgentInstallationScope)
        return CredentialLifecycleResponse(
            request_message_id=request.message_id,
            credential_id="cred_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            camera_id=CAM,
            scope=request.scope,
            status="REVOKED",
        )


class _HealthService:
    def __init__(self) -> None:
        self.received: list[str] = []

    def get(
        self, *, session: object, scope: FacilityScope, agent_installation_id: str
    ) -> PlatformHealthDiagnostics:
        del session
        self.received.append("get")
        assert scope == FacilityScope(organization_id=ORG, facility_id=FAC)
        assert agent_installation_id == "inst_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
        return _health_diagnostics(scope)

    def list_for_facility(
        self, *, session: object, scope: FacilityScope, limit: int
    ) -> tuple[PlatformHealthDiagnostics, ...]:
        del session
        assert limit == 100
        self.received.append("list")
        return (_health_diagnostics(scope),)


def _credential_metadata() -> CameraCredentialMetadata:
    return CameraCredentialMetadata(
        credential_id="cred_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        scope=FacilityScope(organization_id=ORG, facility_id=FAC),
        camera_id=CAM,
        credential_version=1,
        username_hint="canary",
        rotated_at=datetime(2026, 8, 19, 12, 0, tzinfo=UTC),
    )


def _health_diagnostics(scope: FacilityScope) -> PlatformHealthDiagnostics:
    now = datetime(2026, 8, 19, 16, 0, tzinfo=UTC)
    installation_id = "inst_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    agent_id = "agent_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    return PlatformHealthDiagnostics(
        scope=scope,
        agent_installation_id=installation_id,
        site_agent_id=agent_id,
        pairing_state="PAIRED",
        health=AgentHealthSnapshot(
            scope=AgentInstallationScope(
                organization_id=ORG,
                facility_id=FAC,
                site_agent_id=agent_id,
                agent_installation_id=installation_id,
            ),
            state="HEALTHY",
            last_observation_id="msg_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            last_observation_sequence=3,
            last_observed_at=now,
            last_received_at=now,
            configuration_status="APPLIED",
            reported_snapshot=None,
        ),
        configuration=ConfigurationDiagnostics(
            selected_bundle_id=None, selected_version=None, selected_content_digest=None,
            selected_at=None, selection_reason=None, acknowledged_bundle_id=None,
            acknowledged_content_digest=None, acknowledgement_result=None,
            acknowledgement_error_code=None, acknowledged_at=None, reported_bundle_id=None,
            reported_content_digest=None, reported_status="APPLIED",
        ),
        outbox=OutboxDiagnostics(
            pending_count=3, oldest_age_seconds=12, quarantine_count=1,
            last_successful_sync_at=now, last_successful_control_contact_at=now,
        ),
        disk_free_bytes=100,
        disk_total_bytes=1_000,
        process_state="RUNNING",
        accelerator=None,
        clock_offset_milliseconds=5,
        issue_codes=("outbox_backlog",),
    )


def _session() -> AuthenticatedHumanSession:
    now = datetime(2026, 8, 15, 16, 0, tzinfo=UTC)
    return AuthenticatedHumanSession(
        user_id=USER_ID,
        issued_at=now,
        expires_at=now + timedelta(minutes=15),
        authenticated_at=now - timedelta(hours=1),
    )


def _credential_delivery_request() -> ContractEnvelope[CredentialDeliveryRequest]:
    scope = AgentInstallationScope(
        organization_id=ORG,
        facility_id=FAC,
        site_agent_id="agent_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        agent_installation_id="inst_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    )
    return ContractEnvelope[CredentialDeliveryRequest].create(
        contract_name="credential.delivery",
        schema_version=1,
        operation=OperationReference(
            kind="credential_delivery",
            identity="op_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        ),
        scope=scope,
        payload=CredentialDeliveryRequest(
            credential_id="cred_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            camera_id=CAM,
            correlation_id="corr_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            advertisement=AgentCapabilityAdvertisement(
                agent_software_version="1.0.0",
                supported_contracts=(
                    AdvertisedContractSupport(
                        contract_name="credential.delivery", schema_versions=(1,)
                    ),
                ),
            ),
        ),
        produced_at=datetime(2026, 8, 15, 16, 0, tzinfo=UTC),
    )


def _credential_lifecycle_request() -> ContractEnvelope[CredentialLifecycleRequest]:
    delivery = _credential_delivery_request()
    return ContractEnvelope[CredentialLifecycleRequest].create(
        contract_name="credential.lifecycle",
        schema_version=1,
        operation=OperationReference(
            kind="credential_lifecycle", identity="op_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
        ),
        scope=delivery.scope,
        payload=CredentialLifecycleRequest(
            credential_id=delivery.payload.credential_id,
            camera_id=delivery.payload.camera_id,
            correlation_id="corr_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
            advertisement=AgentCapabilityAdvertisement(
                agent_software_version="1.0.0",
                supported_contracts=(
                    AdvertisedContractSupport(
                        contract_name="credential.lifecycle", schema_versions=(1,)
                    ),
                ),
            ),
        ),
        produced_at=delivery.produced_at,
    )


def test_session_endpoint_authenticates_and_returns_identity_without_authority_or_token() -> None:
    authenticator = _Authenticator(_session())
    client = TestClient(create_human_api(authenticator))
    correlation_id = new_identity(IdentityKind.CORRELATION)

    response = client.get(
        "/api/v1/session",
        headers={
            "Authorization": f"Bearer {TEST_ACCESS_TOKEN}",
            CORRELATION_HEADER: correlation_id,
        },
    )

    assert response.status_code == 200
    assert response.headers[CORRELATION_HEADER] == correlation_id
    assert response.headers["Cache-Control"] == "no-store"
    assert response.json() == {
        "user_id": USER_ID,
        "issued_at": "2026-08-15T16:00:00.000000Z",
        "expires_at": "2026-08-15T16:15:00.000000Z",
        "authenticated_at": "2026-08-15T15:00:00.000000Z",
    }
    rendered = response.text
    assert TEST_ACCESS_TOKEN not in rendered
    assert "organization" not in rendered
    assert "facility" not in rendered
    assert authenticator.received == [TEST_ACCESS_TOKEN]


@pytest.mark.parametrize(
    ("authorization", "expected_calls"),
    [
        (None, []),
        ("Basic dXNlcjpwYXNz", []),
        (f"bearer {TEST_ACCESS_TOKEN}", [TEST_ACCESS_TOKEN]),
        (f"Bearer {TEST_ACCESS_TOKEN}", [TEST_ACCESS_TOKEN]),
    ],
)
def test_absent_wrong_scheme_and_invalid_sessions_share_one_safe_denial(
    authorization: str | None, expected_calls: list[str]
) -> None:
    authenticator = _Authenticator(
        SessionAuthenticationError("attacker-controlled upstream token detail")
    )
    client = TestClient(create_human_api(authenticator))
    headers = {"Authorization": authorization} if authorization is not None else {}

    response = client.get("/api/v1/session", headers=headers)

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"
    assert response.json()["code"] == ErrorCode.UNAUTHORIZED
    assert response.json()["message"] == "Authentication is required."
    assert response.json()["retry_disposition"] == "PERMANENT"
    assert TEST_ACCESS_TOKEN not in response.text
    assert "attacker-controlled" not in response.text
    assert response.headers[CORRELATION_HEADER] == response.json()["correlation_id"]
    assert response.headers["Cache-Control"] == "no-store"
    assert authenticator.received == expected_calls


def test_lowercase_bearer_scheme_is_accepted_by_the_http_authentication_scheme() -> None:
    authenticator = _Authenticator(_session())
    response = TestClient(create_human_api(authenticator)).get(
        "/api/v1/session", headers={"Authorization": f"bearer {TEST_ACCESS_TOKEN}"}
    )
    assert response.status_code == 200
    assert authenticator.received == [TEST_ACCESS_TOKEN]


def test_authentication_dependency_failure_is_safe_and_retryable() -> None:
    authenticator = _Authenticator(
        AuthenticationServiceUnavailable("database password and endpoint details")
    )
    client = TestClient(create_human_api(authenticator))

    response = client.get(
        "/api/v1/session", headers={"Authorization": f"Bearer {TEST_ACCESS_TOKEN}"}
    )

    assert response.status_code == 503
    assert response.json()["code"] == ErrorCode.SERVICE_UNAVAILABLE
    assert response.json()["retry_disposition"] == "RETRYABLE"
    assert "password" not in response.text
    assert TEST_ACCESS_TOKEN not in response.text


def test_invalid_correlation_is_replaced_and_public_docs_are_not_exposed() -> None:
    client = TestClient(create_human_api(_Authenticator(_session())))
    response = client.get(
        "/api/v1/session",
        headers={
            "Authorization": f"Bearer {TEST_ACCESS_TOKEN}",
            CORRELATION_HEADER: "../../attacker-value",
        },
    )
    assert response.status_code == 200
    assert response.headers[CORRELATION_HEADER].startswith("corr_")
    assert response.headers[CORRELATION_HEADER] != "../../attacker-value"

    assert client.get("/docs").status_code == 404
    assert client.get("/redoc").status_code == 404
    assert client.get("/openapi.json").status_code == 404
    assert client.post("/api/v1/signup").status_code == 404


def test_unexpected_authenticator_exception_returns_no_internal_detail() -> None:
    client = TestClient(
        create_human_api(_Authenticator(RuntimeError("database DSN and token detail"))),
        raise_server_exceptions=False,
    )
    response = client.get(
        "/api/v1/session", headers={"Authorization": f"Bearer {TEST_ACCESS_TOKEN}"}
    )
    assert response.status_code == 500
    assert response.json()["code"] == ErrorCode.INTERNAL_ERROR
    assert "database DSN" not in response.text
    assert TEST_ACCESS_TOKEN not in response.text


def test_authorization_denial_uses_one_secret_safe_forbidden_response() -> None:
    app = create_human_api(_Authenticator(_session()))

    @app.get("/synthetic-protected-action")
    def synthetic_protected_action() -> None:
        raise AuthorizationDeniedError("cross-tenant internal detail")

    response = TestClient(app).get("/synthetic-protected-action")

    assert response.status_code == 403
    assert response.json()["code"] == ErrorCode.FORBIDDEN
    assert response.json()["message"] == "The operation is not permitted."
    assert "cross-tenant" not in response.text
    assert response.headers[CORRELATION_HEADER] == response.json()["correlation_id"]


def test_credential_api_is_write_only_and_never_returns_the_submitted_secret() -> None:
    service = _CredentialService()
    client = TestClient(create_cloud_api(_Authenticator(_session()), credential_service=service))  # type: ignore[arg-type]
    response = client.post(
        f"/api/v1/facilities/{FAC}/cameras/{CAM}/credential",
        headers={"Authorization": f"Bearer {TEST_ACCESS_TOKEN}"},
        json={"organization_id": ORG, "username_hint": "canary", "rtsp_uri": CANARY},
    )
    assert response.status_code == 200
    assert response.json()["credential_id"] == "cred_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    assert CANARY not in response.text
    assert len(service.received) == 1
    assert client.get(f"/api/v1/facilities/{FAC}/cameras/{CAM}/credential").status_code == 405


@pytest.mark.parametrize(
    ("error", "expected_status", "expected_code"),
    [
        (CredentialError("private validation detail"), 422, ErrorCode.INVALID_REQUEST),
        (
            CredentialSecretStoreError("private provider detail"),
            503,
            ErrorCode.SERVICE_UNAVAILABLE,
        ),
    ],
)
def test_credential_api_distinguishes_invalid_input_from_provider_unavailability(
    error: CredentialError,
    expected_status: int,
    expected_code: ErrorCode,
) -> None:
    client = TestClient(
        create_cloud_api(
            _Authenticator(_session()),
            credential_service=_FailingCredentialService(error),  # type: ignore[arg-type]
        )
    )

    response = client.post(
        f"/api/v1/facilities/{FAC}/cameras/{CAM}/credential",
        headers={"Authorization": f"Bearer {TEST_ACCESS_TOKEN}"},
        json={"organization_id": ORG, "username_hint": "canary", "rtsp_uri": CANARY},
    )

    assert response.status_code == expected_status
    assert response.json()["code"] == expected_code
    assert response.json()["retry_disposition"] == (
        "RETRYABLE" if expected_status == 503 else "PERMANENT"
    )
    assert "private" not in response.text


def test_health_api_is_authenticated_scoped_and_never_claims_camera_stream_health() -> None:
    service = _HealthService()
    client = TestClient(
        create_cloud_api(_Authenticator(_session()), health_service=service)  # type: ignore[arg-type]
    )
    base = f"/api/v1/organizations/{ORG}/facilities/{FAC}/agents"

    response = client.get(
        f"{base}/inst_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/health",
        headers={"Authorization": f"Bearer {TEST_ACCESS_TOKEN}"},
    )

    assert response.status_code == 200
    assert response.json()["health_state"] == "HEALTHY"
    assert response.json()["outbox"]["quarantine_count"] == 1
    assert "camera" not in response.json()
    assert service.received == ["get"]
    listed = client.get(f"{base}/health", headers={"Authorization": f"Bearer {TEST_ACCESS_TOKEN}"})
    assert listed.status_code == 200
    assert len(listed.json()) == 1
    assert service.received == ["get", "list"]


def test_lambda_adapter_preserves_the_same_authenticated_api_contract() -> None:
    authenticator = _Authenticator(_session())
    handler = create_lambda_handler(authenticator)
    event = {
        "version": "2.0",
        "routeKey": "GET /api/v1/session",
        "rawPath": "/api/v1/session",
        "rawQueryString": "",
        "headers": {"authorization": f"Bearer {TEST_ACCESS_TOKEN}"},
        "requestContext": {
            "http": {
                "method": "GET",
                "path": "/api/v1/session",
                "protocol": "HTTP/1.1",
                "sourceIp": "127.0.0.1",
            },
            "requestId": "synthetic-request",
            "routeKey": "GET /api/v1/session",
            "stage": "$default",
            "time": "15/Aug/2026:16:00:00 +0000",
            "timeEpoch": 1_787_328_000_000,
        },
        "isBase64Encoded": False,
    }
    response = handler(event, SimpleNamespace(aws_request_id="synthetic-request"))
    assert response["statusCode"] == 200
    assert TEST_ACCESS_TOKEN not in response["body"]
    assert authenticator.received == [TEST_ACCESS_TOKEN]


def test_lambda_credential_delivery_uses_the_gateway_iam_path_identity() -> None:
    request = _credential_delivery_request()
    service = _CredentialDeliveryService()
    handler = create_lambda_handler(
        _Authenticator(_session()),
        credential_delivery_service=service,  # type: ignore[arg-type]
    )
    principal = "a" * 64
    event = {
        "resource": "/api/v1/agent/certificates/{certificate_principal}/credential-delivery",
        "path": f"/api/v1/agent/certificates/{principal}/credential-delivery",
        "pathParameters": {"certificate_principal": principal},
        "httpMethod": "POST",
        "headers": {
            "content-type": "application/json",
            "host": "api.example.test",
            # A caller-controlled header is deliberately irrelevant to the route.
            "x-certificate-principal": "b" * 64,
        },
        "requestContext": {
            "identity": {"sourceIp": "127.0.0.1"}
        },
        "body": request.canonical_bytes().decode("utf-8"),
        "isBase64Encoded": False,
    }

    response = handler(event, SimpleNamespace(aws_request_id="synthetic-request"))

    assert response["statusCode"] == 200
    assert len(service.received) == 1
    received_event, received_principal, received_request = service.received[0]
    assert received_event is event
    assert received_principal == principal
    assert received_request == request
    assert "b" * 64 not in response["body"]


def test_lambda_credential_lifecycle_returns_only_safe_iam_bound_state() -> None:
    request = _credential_lifecycle_request()
    service = _CredentialDeliveryService()
    handler = create_lambda_handler(
        _Authenticator(_session()), credential_delivery_service=service  # type: ignore[arg-type]
    )
    principal = "a" * 64
    event = {
        "resource": "/api/v1/agent/certificates/{certificate_principal}/credential-lifecycle",
        "path": f"/api/v1/agent/certificates/{principal}/credential-lifecycle",
        "pathParameters": {"certificate_principal": principal},
        "httpMethod": "POST",
        "headers": {"content-type": "application/json", "host": "api.example.test"},
        "requestContext": {"identity": {"sourceIp": "127.0.0.1"}},
        "body": request.canonical_bytes().decode("utf-8"),
        "isBase64Encoded": False,
    }

    response = handler(event, SimpleNamespace(aws_request_id="synthetic-request"))

    assert response["statusCode"] == 200
    assert '"status":"REVOKED"' in response["body"]
    assert "rtsp" not in response["body"].lower()
