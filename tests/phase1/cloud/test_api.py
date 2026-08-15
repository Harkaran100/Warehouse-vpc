from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from warehouse_vpc.cloud.api import CORRELATION_HEADER, create_human_api, create_lambda_handler
from warehouse_vpc.cloud.auth import (
    AuthenticatedHumanSession,
    AuthenticationServiceUnavailable,
    SessionAuthenticationError,
)
from warehouse_vpc.cloud.authorization import AuthorizationDeniedError
from warehouse_vpc.contracts.errors import ErrorCode
from warehouse_vpc.contracts.identity import IdentityKind, new_identity

USER_ID = "usr_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
TEST_ACCESS_TOKEN = "synthetic.access.token"  # noqa: S105 - deliberately non-secret test value


class _Authenticator:
    def __init__(self, result: AuthenticatedHumanSession | BaseException) -> None:
        self.result = result
        self.received: list[str] = []

    def authenticate(self, access_token: str) -> AuthenticatedHumanSession:
        self.received.append(access_token)
        if isinstance(self.result, BaseException):
            raise self.result
        return self.result


def _session() -> AuthenticatedHumanSession:
    now = datetime(2026, 8, 15, 16, 0, tzinfo=UTC)
    return AuthenticatedHumanSession(
        user_id=USER_ID,
        issued_at=now,
        expires_at=now + timedelta(minutes=15),
        authenticated_at=now - timedelta(hours=1),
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
