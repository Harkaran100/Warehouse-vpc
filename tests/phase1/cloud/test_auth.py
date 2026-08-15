from __future__ import annotations

import uuid
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
import pytest
import sqlalchemy as sa
from botocore.exceptions import ClientError  # type: ignore[import-untyped]
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt import PyJWK

from warehouse_vpc.cloud.auth import (
    ACCESS_TOKEN_MAX_BYTES,
    AuthenticatedHumanSession,
    AuthenticationServiceUnavailable,
    CognitoAccessTokenVerifier,
    CognitoAuthConfig,
    CognitoGetUserStatus,
    CognitoHumanSessionAuthenticator,
    InternalUserDirectory,
    SessionAuthenticationError,
    VerifiedCognitoIdentity,
    create_cognito_status_client,
)
from warehouse_vpc.cloud.database import CloudDatabaseConfig, create_cloud_engine
from warehouse_vpc.cloud.migrations import upgrade_database
from warehouse_vpc.cloud.schema import users

REGION = "us-east-1"
USER_POOL_ID = "us-east-1_AbCdEf123"
CLIENT_ID = "client1234567890"
ISSUER = f"https://cognito-idp.{REGION}.amazonaws.com/{USER_POOL_ID}"
SUBJECT = "11111111-1111-4111-8111-111111111111"
TOKEN_ID = "22222222-2222-4222-8222-222222222222"  # noqa: S105 - JWT ID, not a secret
ORIGIN_TOKEN_ID = "33333333-3333-4333-8333-333333333333"  # noqa: S105 - JWT ID, not a secret
USER_ID = "usr_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"


class _StaticSigningKeys:
    def __init__(self, key: PyJWK, *, key_id: str = "test-key") -> None:
        self._key = key
        self._key_id = key_id

    def resolve(self, token: str) -> PyJWK:
        if jwt.get_unverified_header(token).get("kid") != self._key_id:
            raise SessionAuthenticationError("The authenticated session is invalid.")
        return self._key


@pytest.fixture
def token_material() -> tuple[Any, PyJWK]:
    private_key = rsa.generate_private_key(public_exponent=65_537, key_size=2048)
    public_jwk = PyJWK.from_dict(
        {
            **jwt.algorithms.RSAAlgorithm.to_jwk(private_key.public_key(), as_dict=True),
            "alg": "RS256",
            "kid": "test-key",
            "use": "sig",
        }
    )
    return private_key, public_jwk


def _claims(now: datetime, **changes: object) -> dict[str, object]:
    values: dict[str, object] = {
        "auth_time": int((now - timedelta(minutes=5)).timestamp()),
        "client_id": CLIENT_ID,
        "exp": int((now + timedelta(minutes=15)).timestamp()),
        "iat": int(now.timestamp()),
        "iss": ISSUER,
        "jti": TOKEN_ID,
        "origin_jti": ORIGIN_TOKEN_ID,
        "sub": SUBJECT,
        "token_use": "access",
    }
    values.update(changes)
    return values


def _token(private_key: Any, claims: Mapping[str, object], **headers: object) -> str:
    return jwt.encode(
        dict(claims),
        private_key,
        algorithm="RS256",
        headers={"kid": "test-key", **headers},
    )


def _verifier(key: PyJWK, now: datetime) -> CognitoAccessTokenVerifier:
    return CognitoAccessTokenVerifier(
        CognitoAuthConfig(region=REGION, user_pool_id=USER_POOL_ID, client_id=CLIENT_ID),
        _StaticSigningKeys(key),
        now=lambda: now,
    )


def test_cognito_config_constructs_only_the_canonical_aws_issuer_and_jwks_uri() -> None:
    config = CognitoAuthConfig(region=REGION, user_pool_id=USER_POOL_ID, client_id=CLIENT_ID)
    assert config.issuer == ISSUER
    assert config.jwks_uri == f"{ISSUER}/.well-known/jwks.json"

    for changes in (
        {"region": "https://attacker.invalid"},
        {"user_pool_id": "us-west-2_WrongRegion"},
        {"user_pool_id": "us-east-1_bad/path"},
        {"client_id": "client with spaces"},
        {"access_token_lifetime": timedelta(minutes=61)},
        {"absolute_session_lifetime": timedelta(days=2)},
        {"clock_skew": timedelta(minutes=2)},
    ):
        values: dict[str, object] = {
            "region": REGION,
            "user_pool_id": USER_POOL_ID,
            "client_id": CLIENT_ID,
            **changes,
        }
        with pytest.raises(ValueError):
            CognitoAuthConfig(**values)  # type: ignore[arg-type]


def test_valid_access_token_produces_only_bounded_verified_identity(
    token_material: tuple[Any, PyJWK],
) -> None:
    private_key, public_key = token_material
    now = datetime.now(UTC).replace(microsecond=0)
    token = _token(private_key, _claims(now))
    verified = _verifier(public_key, now).verify(token)

    assert verified == VerifiedCognitoIdentity(
        issuer=ISSUER,
        subject=SUBJECT,
        issued_at=now,
        expires_at=now + timedelta(minutes=15),
        authenticated_at=now - timedelta(minutes=5),
        token_id=TOKEN_ID,
        origin_token_id=ORIGIN_TOKEN_ID,
    )
    assert token not in repr(verified)


@pytest.mark.parametrize(
    ("changes", "time_shift"),
    [
        ({"iss": "https://attacker.invalid"}, timedelta()),
        ({"client_id": "wrongclient"}, timedelta()),
        ({"token_use": "id", "aud": CLIENT_ID}, timedelta()),
        ({"exp": 0}, timedelta()),
        ({"iat": True}, timedelta()),
        ({"auth_time": "1"}, timedelta()),
        ({"sub": "not-a-uuid"}, timedelta()),
        ({"jti": "not-a-uuid"}, timedelta()),
        ({"origin_jti": "not-a-uuid"}, timedelta()),
        ({"iat": 253_402_300_800}, timedelta()),
        ({}, timedelta(hours=9)),
    ],
)
def test_claim_confusion_expiry_and_stale_sessions_are_rejected(
    token_material: tuple[Any, PyJWK],
    changes: dict[str, object],
    time_shift: timedelta,
) -> None:
    private_key, public_key = token_material
    now = datetime.now(UTC).replace(microsecond=0)
    claims = _claims(now, **changes)
    if time_shift:
        claims["auth_time"] = int((now - time_shift).timestamp())
    with pytest.raises(SessionAuthenticationError, match="session is invalid") as error:
        _verifier(public_key, now).verify(_token(private_key, claims))
    assert error.value.__context__ is None


def test_missing_required_claims_wrong_key_and_oversized_or_malformed_tokens_are_rejected(
    token_material: tuple[Any, PyJWK],
) -> None:
    private_key, public_key = token_material
    now = datetime.now(UTC).replace(microsecond=0)
    verifier = _verifier(public_key, now)
    for claim in (
        "auth_time",
        "client_id",
        "exp",
        "iat",
        "iss",
        "jti",
        "origin_jti",
        "sub",
        "token_use",
    ):
        claims = _claims(now)
        del claims[claim]
        with pytest.raises(SessionAuthenticationError):
            verifier.verify(_token(private_key, claims))

    another_key = rsa.generate_private_key(public_exponent=65_537, key_size=2048)
    for token in (
        "",
        "not-a-token",
        " a.b.c",
        "a.b.c ",
        "a..c",
        f"a.{('b' * ACCESS_TOKEN_MAX_BYTES)}.c",
        _token(another_key, _claims(now)),
        _token(private_key, _claims(now), kid="unknown-key"),
        _token(private_key, _claims(now), x5u="https://attacker.invalid/key"),
    ):
        with pytest.raises(SessionAuthenticationError):
            verifier.verify(token)


def test_access_token_lifetime_future_issuance_and_authentication_order_are_bounded(
    token_material: tuple[Any, PyJWK],
) -> None:
    private_key, public_key = token_material
    now = datetime.now(UTC).replace(microsecond=0)
    invalid_claims = (
        _claims(now, exp=int((now + timedelta(minutes=16)).timestamp())),
        _claims(now, iat=int((now + timedelta(minutes=2)).timestamp())),
        _claims(now, auth_time=int((now + timedelta(minutes=2)).timestamp())),
        _claims(now, exp=int((now - timedelta(seconds=1)).timestamp())),
    )
    for claims in invalid_claims:
        with pytest.raises(SessionAuthenticationError):
            _verifier(public_key, now).verify(_token(private_key, claims))


def test_time_validation_uses_the_injected_security_clock(
    token_material: tuple[Any, PyJWK],
) -> None:
    private_key, public_key = token_material
    injected_now = datetime(2035, 1, 1, 12, 0, tzinfo=UTC)
    verifier = _verifier(public_key, injected_now)
    assert verifier.verify(_token(private_key, _claims(injected_now))).subject == SUBJECT

    for claims in (
        _claims(injected_now, exp=int((injected_now - timedelta(minutes=1)).timestamp())),
        _claims(injected_now, nbf=int((injected_now + timedelta(minutes=1)).timestamp())),
        _claims(injected_now, nbf="not-a-numeric-date"),
    ):
        with pytest.raises(SessionAuthenticationError) as error:
            verifier.verify(_token(private_key, claims))
        assert error.value.__context__ is None


class _CognitoClient:
    def __init__(self, result: object) -> None:
        self.result = result
        self.received_token: str | None = None

    def get_user(self, *, AccessToken: str) -> object:
        self.received_token = AccessToken
        if isinstance(self.result, BaseException):
            raise self.result
        return self.result


def _client_error(code: str) -> ClientError:
    return ClientError({"Error": {"Code": code, "Message": "synthetic detail"}}, "GetUser")


def test_cognito_status_check_matches_subject_and_classifies_safe_failures() -> None:
    token = "synthetic-access-token"  # noqa: S105 - deliberately non-secret test value
    active_client = _CognitoClient({"UserAttributes": [{"Name": "sub", "Value": SUBJECT}]})
    CognitoGetUserStatus(active_client).require_active(token, SUBJECT)
    assert active_client.received_token == token

    authentication_failures: tuple[object, ...] = (
        {"UserAttributes": []},
        {"UserAttributes": [{"Name": "sub", "Value": str(uuid.uuid4())}]},
        _client_error("NotAuthorizedException"),
        _client_error("UserNotFoundException"),
    )
    for response in authentication_failures:
        with pytest.raises(SessionAuthenticationError) as authentication_error:
            CognitoGetUserStatus(_CognitoClient(response)).require_active(token, SUBJECT)
        assert token not in str(authentication_error.value)
        assert "synthetic detail" not in str(authentication_error.value)
        assert authentication_error.value.__context__ is None

    unavailable_failures: tuple[object, ...] = (
        [],
        {},
        _client_error("TooManyRequestsException"),
    )
    for response in unavailable_failures:
        with pytest.raises(AuthenticationServiceUnavailable) as unavailable_error:
            CognitoGetUserStatus(_CognitoClient(response)).require_active(token, SUBJECT)
        assert token not in str(unavailable_error.value)
        assert unavailable_error.value.__context__ is None


def test_test_endpoint_override_is_loopback_only() -> None:
    config = CognitoAuthConfig(region=REGION, user_pool_id=USER_POOL_ID, client_id=CLIENT_ID)
    for endpoint in (
        "https://attacker.invalid",
        "http://localhost:5000",
        "http://127.0.0.1:5000/path",
        "http://127.0.0.2:5000",
        "http://127.0.0.1:99999",
    ):
        with pytest.raises(ValueError, match="loopback"):
            create_cognito_status_client(config, endpoint_url=endpoint)


def test_internal_user_mapping_accepts_only_current_active_provider_identity(
    isolated_cloud_database_url: str,
) -> None:
    config = CloudDatabaseConfig(database_url=isolated_cloud_database_url)
    upgrade_database(config)
    engine = create_cloud_engine(config)
    try:
        with engine.begin() as connection:
            connection.execute(
                sa.insert(users).values(
                    user_id=USER_ID,
                    identity_provider_issuer=ISSUER,
                    identity_provider_subject=SUBJECT,
                )
            )
    finally:
        engine.dispose()

    directory = InternalUserDirectory(config)
    try:
        assert directory.require_active(ISSUER, SUBJECT).user_id == USER_ID
        for issuer, subject in (
            ("https://attacker.invalid", SUBJECT),
            (ISSUER, str(uuid.uuid4())),
        ):
            with pytest.raises(SessionAuthenticationError) as error:
                directory.require_active(issuer, subject)
            assert issuer not in str(error.value)
            assert subject not in str(error.value)

        engine = create_cloud_engine(config)
        try:
            with engine.begin() as connection:
                connection.execute(
                    sa.update(users).where(users.c.user_id == USER_ID).values(status="DISABLED")
                )
        finally:
            engine.dispose()
        with pytest.raises(SessionAuthenticationError):
            directory.require_active(ISSUER, SUBJECT)
    finally:
        directory.close()
    with pytest.raises(AuthenticationServiceUnavailable):
        directory.require_active(ISSUER, SUBJECT)


class _Verifier:
    def __init__(self, identity: VerifiedCognitoIdentity) -> None:
        self.identity = identity

    def verify(self, _token: str) -> VerifiedCognitoIdentity:
        return self.identity


class _Directory:
    def require_active(self, issuer: str, subject: str) -> Any:
        assert issuer == ISSUER
        assert subject == SUBJECT
        return type("Internal", (), {"user_id": USER_ID})()


class _Status:
    def __init__(self) -> None:
        self.called = False

    def require_active(self, access_token: str, expected_subject: str) -> None:
        assert access_token == "secret-token"  # noqa: S105 - deliberately non-secret test value
        assert expected_subject == SUBJECT
        self.called = True


def test_composed_authenticator_returns_no_token_or_tenant_claims() -> None:
    now = datetime.now(UTC).replace(microsecond=0)
    identity = VerifiedCognitoIdentity(
        issuer=ISSUER,
        subject=SUBJECT,
        issued_at=now,
        expires_at=now + timedelta(minutes=15),
        authenticated_at=now - timedelta(minutes=5),
        token_id=TOKEN_ID,
        origin_token_id=ORIGIN_TOKEN_ID,
    )
    status = _Status()
    authenticator = CognitoHumanSessionAuthenticator(
        _Verifier(identity),
        _Directory(),
        status,
    )
    session = authenticator.authenticate("secret-token")
    assert session == AuthenticatedHumanSession(
        user_id=USER_ID,
        issued_at=identity.issued_at,
        expires_at=identity.expires_at,
        authenticated_at=identity.authenticated_at,
    )
    assert status.called is True
    assert "secret-token" not in repr(session)
    assert not hasattr(session, "organization_id")
    assert not hasattr(session, "facility_id")
