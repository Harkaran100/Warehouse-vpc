"""Cognito access-token verification and internal human-session mapping."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol, cast
from urllib.parse import urlsplit
from uuid import UUID

import boto3  # type: ignore[import-untyped]
import jwt
import sqlalchemy as sa
from botocore.exceptions import BotoCoreError, ClientError  # type: ignore[import-untyped]
from jwt import PyJWK, PyJWKClient
from jwt.exceptions import (
    InvalidTokenError,
    PyJWKClientConnectionError,
    PyJWKClientError,
    PyJWKError,
)
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from warehouse_vpc.cloud.database import (
    CloudDatabaseConfig,
    CloudDatabaseUnavailable,
    cloud_connection,
    create_cloud_engine,
)
from warehouse_vpc.cloud.schema import users
from warehouse_vpc.contracts.identity import IdentityKind, require_identity

ACCESS_TOKEN_MAX_BYTES = 8 * 1024
ACCESS_TOKEN_LIFETIME = timedelta(minutes=15)
ABSOLUTE_SESSION_LIFETIME = timedelta(hours=8)
CLOCK_SKEW = timedelta(seconds=30)
JWKS_CACHE_LIFETIME_SECONDS = 300
JWKS_TIMEOUT_SECONDS = 3

_REGION = re.compile(r"^[a-z]{2}(?:-[a-z0-9]+)+-\d+$")
_USER_POOL_SUFFIX = re.compile(r"^[A-Za-z0-9]{1,128}$")
_CLIENT_ID = re.compile(r"^[a-z0-9]{1,128}$")
_JWT_KEY_ID = re.compile(r"^[A-Za-z0-9_+=/-]{1,128}$")
_TOKEN_PART = re.compile(r"^[A-Za-z0-9_-]+$")
_ACTIVE = "ACTIVE"


class SessionAuthenticationError(RuntimeError):
    """A session is missing, invalid, expired, revoked, stale, or unmapped."""


class AuthenticationServiceUnavailable(RuntimeError):
    """Authentication could not safely complete because a dependency failed."""


@dataclass(frozen=True, slots=True)
class CognitoAuthConfig:
    """Non-secret Cognito validation inputs fixed by deployed infrastructure."""

    region: str
    user_pool_id: str
    client_id: str
    access_token_lifetime: timedelta = ACCESS_TOKEN_LIFETIME
    absolute_session_lifetime: timedelta = ABSOLUTE_SESSION_LIFETIME
    clock_skew: timedelta = CLOCK_SKEW
    issuer: str = field(init=False)
    jwks_uri: str = field(init=False)

    def __post_init__(self) -> None:
        if _REGION.fullmatch(self.region) is None:
            raise ValueError("Cognito region is invalid")
        prefix, separator, suffix = self.user_pool_id.partition("_")
        if (
            not separator
            or prefix != self.region
            or _USER_POOL_SUFFIX.fullmatch(suffix) is None
            or len(self.user_pool_id) > 160
        ):
            raise ValueError("Cognito user pool ID is invalid for the configured region")
        if _CLIENT_ID.fullmatch(self.client_id) is None:
            raise ValueError("Cognito app client ID is invalid")
        if not timedelta(minutes=5) <= self.access_token_lifetime <= timedelta(hours=1):
            raise ValueError("Cognito access-token lifetime must be between 5 and 60 minutes")
        if not self.access_token_lifetime <= self.absolute_session_lifetime <= timedelta(days=1):
            raise ValueError("absolute human-session lifetime must be bounded by one day")
        if not timedelta(0) <= self.clock_skew <= timedelta(minutes=1):
            raise ValueError("authentication clock skew must be between 0 and 60 seconds")
        dns_suffix = "amazonaws.com.cn" if self.region.startswith("cn-") else "amazonaws.com"
        issuer = f"https://cognito-idp.{self.region}.{dns_suffix}/{self.user_pool_id}"
        object.__setattr__(self, "issuer", issuer)
        object.__setattr__(self, "jwks_uri", f"{issuer}/.well-known/jwks.json")


@dataclass(frozen=True, slots=True)
class VerifiedCognitoIdentity:
    issuer: str
    subject: str
    issued_at: datetime
    expires_at: datetime
    authenticated_at: datetime
    token_id: str
    origin_token_id: str


@dataclass(frozen=True, slots=True)
class InternalUserIdentity:
    user_id: str
    issuer: str
    subject: str


@dataclass(frozen=True, slots=True)
class AuthenticatedHumanSession:
    user_id: str
    issued_at: datetime
    expires_at: datetime
    authenticated_at: datetime


class SigningKeyResolver(Protocol):
    def resolve(self, token: str) -> PyJWK: ...


class CognitoIdentityVerifier(Protocol):
    def verify(self, access_token: str) -> VerifiedCognitoIdentity: ...


class InternalUserStatus(Protocol):
    def require_active(self, issuer: str, subject: str) -> InternalUserIdentity: ...


class CognitoSessionStatus(Protocol):
    def require_active(self, access_token: str, expected_subject: str) -> None: ...


class HumanSessionAuthenticator(Protocol):
    def authenticate(self, access_token: str) -> AuthenticatedHumanSession: ...


class CachedCognitoSigningKeys:
    """Bounded canonical Cognito JWKS retrieval with rotation-aware caching."""

    def __init__(self, config: CognitoAuthConfig) -> None:
        self._client = PyJWKClient(
            config.jwks_uri,
            cache_keys=True,
            max_cached_keys=8,
            cache_jwk_set=True,
            lifespan=JWKS_CACHE_LIFETIME_SECONDS,
            timeout=JWKS_TIMEOUT_SECONDS,
        )

    def resolve(self, token: str) -> PyJWK:
        failure: RuntimeError | None = None
        try:
            return self._client.get_signing_key_from_jwt(token)
        except PyJWKClientConnectionError:
            failure = AuthenticationServiceUnavailable(
                "The authentication service is temporarily unavailable."
            )
        except (PyJWKClientError, PyJWKError, InvalidTokenError):
            failure = SessionAuthenticationError("The authenticated session is invalid.")
        raise failure


class CognitoAccessTokenVerifier:
    """Verify one Cognito access token without trusting attacker-selected algorithms."""

    def __init__(
        self,
        config: CognitoAuthConfig,
        signing_keys: SigningKeyResolver | None = None,
        *,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._config = config
        self._signing_keys = signing_keys or CachedCognitoSigningKeys(config)
        self._now = now or (lambda: datetime.now(UTC))

    def verify(self, access_token: str) -> VerifiedCognitoIdentity:
        token = _validate_token_container(access_token)
        header: Mapping[str, Any] | None = None
        try:
            header = jwt.get_unverified_header(token)
        except InvalidTokenError:
            pass
        if header is None:
            raise SessionAuthenticationError("The authenticated session is invalid.")
        if set(header) - {"alg", "kid", "typ"}:
            raise SessionAuthenticationError("The authenticated session is invalid.")
        if header.get("alg") != "RS256" or header.get("typ", "JWT") != "JWT":
            raise SessionAuthenticationError("The authenticated session is invalid.")
        key_id = header.get("kid")
        if not isinstance(key_id, str) or _JWT_KEY_ID.fullmatch(key_id) is None:
            raise SessionAuthenticationError("The authenticated session is invalid.")

        signing_key = self._signing_keys.resolve(token)
        if signing_key.key_id != key_id or signing_key.algorithm_name != "RS256":
            raise SessionAuthenticationError("The authenticated session is invalid.")
        claims: Mapping[str, Any] | None = None
        try:
            decoded = jwt.decode(
                token,
                signing_key,
                algorithms=["RS256"],
                issuer=self._config.issuer,
                leeway=self._config.clock_skew,
                options={
                    "require": [
                        "auth_time",
                        "client_id",
                        "exp",
                        "iat",
                        "iss",
                        "jti",
                        "origin_jti",
                        "sub",
                        "token_use",
                    ],
                    "verify_aud": False,
                    "verify_exp": False,
                    "verify_iat": False,
                    "verify_iss": True,
                    "verify_nbf": False,
                    "verify_signature": True,
                },
            )
            claims = decoded
        except InvalidTokenError:
            pass
        if claims is None:
            raise SessionAuthenticationError("The authenticated session is invalid.")
        return self._validated_identity(claims)

    def _validated_identity(self, claims: Mapping[str, Any]) -> VerifiedCognitoIdentity:
        if claims.get("token_use") != "access" or claims.get("client_id") != self._config.client_id:
            raise SessionAuthenticationError("The authenticated session is invalid.")
        subject = claims.get("sub")
        if not isinstance(subject, str) or not _canonical_uuid(subject):
            raise SessionAuthenticationError("The authenticated session is invalid.")
        token_id = claims.get("jti")
        origin_token_id = claims.get("origin_jti")
        if not isinstance(token_id, str) or not _canonical_uuid(token_id):
            raise SessionAuthenticationError("The authenticated session is invalid.")
        if not isinstance(origin_token_id, str) or not _canonical_uuid(origin_token_id):
            raise SessionAuthenticationError("The authenticated session is invalid.")

        issued_at = _numeric_date(claims.get("iat"))
        expires_at = _numeric_date(claims.get("exp"))
        authenticated_at = _numeric_date(claims.get("auth_time"))
        not_before_value = claims.get("nbf")
        not_before = _numeric_date(not_before_value) if not_before_value is not None else None
        now = self._now()
        if now.tzinfo is None or now.utcoffset() is None:
            raise RuntimeError("authentication clock must return a timezone-aware datetime")
        now = now.astimezone(UTC)
        if (
            issued_at > now + self._config.clock_skew
            or authenticated_at > now + self._config.clock_skew
            or authenticated_at > issued_at + self._config.clock_skew
            or now >= expires_at + self._config.clock_skew
            or (not_before is not None and not_before > now + self._config.clock_skew)
            or expires_at <= issued_at
            or expires_at - issued_at > self._config.access_token_lifetime + self._config.clock_skew
            or now - authenticated_at
            > self._config.absolute_session_lifetime + self._config.clock_skew
        ):
            raise SessionAuthenticationError("The authenticated session is invalid.")
        return VerifiedCognitoIdentity(
            issuer=self._config.issuer,
            subject=subject,
            issued_at=issued_at,
            expires_at=expires_at,
            authenticated_at=authenticated_at,
            token_id=token_id,
            origin_token_id=origin_token_id,
        )


def _validate_token_container(value: str) -> str:
    if not isinstance(value, str):
        raise SessionAuthenticationError("The authenticated session is invalid.")
    if not 1 <= len(value.encode("utf-8")) <= ACCESS_TOKEN_MAX_BYTES or value != value.strip():
        raise SessionAuthenticationError("The authenticated session is invalid.")
    parts = value.split(".")
    if len(parts) != 3 or any(not part or _TOKEN_PART.fullmatch(part) is None for part in parts):
        raise SessionAuthenticationError("The authenticated session is invalid.")
    return value


def _canonical_uuid(value: str) -> bool:
    try:
        return str(UUID(value)) == value
    except (ValueError, AttributeError):
        return False


def _numeric_date(value: object) -> datetime:
    if type(value) is not int or not 0 <= value <= 253_402_300_799:
        raise SessionAuthenticationError("The authenticated session is invalid.")
    try:
        converted = datetime.fromtimestamp(value, tz=UTC)
    except (OverflowError, OSError, ValueError):
        converted = None
    if converted is None:
        raise SessionAuthenticationError("The authenticated session is invalid.")
    return converted


class CognitoGetUserStatus:
    """Use the access token against Cognito to enforce current revocation state."""

    def __init__(self, client: Any) -> None:
        self._client = client

    def require_active(self, access_token: str, expected_subject: str) -> None:
        failure: RuntimeError | None = None
        response: object | None = None
        try:
            response = self._client.get_user(AccessToken=access_token)
        except ClientError as error:
            code = str(error.response.get("Error", {}).get("Code", ""))
            if code in {
                "NotAuthorizedException",
                "ResourceNotFoundException",
                "UserNotFoundException",
            }:
                failure = SessionAuthenticationError("The authenticated session is invalid.")
            else:
                failure = AuthenticationServiceUnavailable(
                    "The authentication service is temporarily unavailable."
                )
        except BotoCoreError:
            failure = AuthenticationServiceUnavailable(
                "The authentication service is temporarily unavailable."
            )
        if failure is not None:
            raise failure
        if not isinstance(response, Mapping):
            raise AuthenticationServiceUnavailable(
                "The authentication service returned an invalid response."
            )
        attributes = response.get("UserAttributes")
        if not isinstance(attributes, list):
            raise AuthenticationServiceUnavailable(
                "The authentication service returned an invalid response."
            )
        subjects = [
            item.get("Value")
            for item in attributes
            if isinstance(item, dict) and item.get("Name") == "sub"
        ]
        if subjects != [expected_subject]:
            raise SessionAuthenticationError("The authenticated session is invalid.")


class InternalUserDirectory:
    """Map an immutable provider identity to one currently active internal user."""

    def __init__(self, database: CloudDatabaseConfig) -> None:
        self._database = database
        self._engine: Engine = create_cloud_engine(database)
        self._closed = False

    def require_active(self, issuer: str, subject: str) -> InternalUserIdentity:
        if self._closed:
            raise AuthenticationServiceUnavailable(
                "The authentication service is temporarily unavailable."
            )
        statement = sa.select(
            users.c.user_id,
            users.c.identity_provider_issuer,
            users.c.identity_provider_subject,
            users.c.status,
        ).where(
            users.c.identity_provider_issuer == issuer,
            users.c.identity_provider_subject == subject,
        )
        failure: AuthenticationServiceUnavailable | None = None
        try:
            with cloud_connection(self._engine, self._database) as connection:
                row = connection.execute(statement).mappings().one_or_none()
        except (CloudDatabaseUnavailable, SQLAlchemyError):
            failure = AuthenticationServiceUnavailable(
                "The authentication service is temporarily unavailable."
            )
        if failure is not None:
            raise failure
        if row is None or row["status"] != _ACTIVE:
            raise SessionAuthenticationError("The authenticated session is invalid.")
        user_id = str(row["user_id"])
        try:
            require_identity(user_id, IdentityKind.USER)
        except (TypeError, ValueError):
            valid_identity = False
        else:
            valid_identity = True
        if not valid_identity:
            raise AuthenticationServiceUnavailable(
                "The authentication service is temporarily unavailable."
            )
        return InternalUserIdentity(
            user_id=user_id,
            issuer=str(row["identity_provider_issuer"]),
            subject=str(row["identity_provider_subject"]),
        )

    def close(self) -> None:
        if self._closed:
            return
        self._engine.dispose()
        self._closed = True


class CognitoHumanSessionAuthenticator:
    """Compose cryptographic, internal-status, and Cognito-status checks."""

    def __init__(
        self,
        verifier: CognitoIdentityVerifier,
        users_directory: InternalUserStatus,
        cognito_status: CognitoSessionStatus,
    ) -> None:
        self._verifier = verifier
        self._users = users_directory
        self._cognito_status = cognito_status

    def authenticate(self, access_token: str) -> AuthenticatedHumanSession:
        verified = self._verifier.verify(access_token)
        internal = self._users.require_active(verified.issuer, verified.subject)
        self._cognito_status.require_active(access_token, verified.subject)
        return AuthenticatedHumanSession(
            user_id=internal.user_id,
            issued_at=verified.issued_at,
            expires_at=verified.expires_at,
            authenticated_at=verified.authenticated_at,
        )


def create_cognito_status_client(
    config: CognitoAuthConfig,
    *,
    endpoint_url: str | None = None,
) -> CognitoGetUserStatus:
    """Create the status adapter; endpoint override is loopback-only test support."""

    if endpoint_url is not None:
        parsed = urlsplit(endpoint_url)
        try:
            port = parsed.port
        except ValueError:
            port = None
        if (
            parsed.scheme != "http"
            or parsed.hostname != "127.0.0.1"
            or parsed.username is not None
            or parsed.password is not None
            or port is None
            or not 1 <= port <= 65_535
            or parsed.path
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("Cognito endpoint override must be loopback HTTP for isolated tests")
    client = boto3.client(
        "cognito-idp",
        region_name=config.region,
        endpoint_url=endpoint_url,
        aws_access_key_id="testing" if endpoint_url else None,
        aws_secret_access_key="testing" if endpoint_url else None,
    )
    return CognitoGetUserStatus(cast(Any, client))


__all__ = [
    "ABSOLUTE_SESSION_LIFETIME",
    "ACCESS_TOKEN_LIFETIME",
    "ACCESS_TOKEN_MAX_BYTES",
    "AuthenticatedHumanSession",
    "AuthenticationServiceUnavailable",
    "CachedCognitoSigningKeys",
    "CognitoAccessTokenVerifier",
    "CognitoAuthConfig",
    "CognitoGetUserStatus",
    "CognitoHumanSessionAuthenticator",
    "CognitoIdentityVerifier",
    "CognitoSessionStatus",
    "HumanSessionAuthenticator",
    "InternalUserDirectory",
    "InternalUserIdentity",
    "InternalUserStatus",
    "SessionAuthenticationError",
    "SigningKeyResolver",
    "VerifiedCognitoIdentity",
    "create_cognito_status_client",
]
