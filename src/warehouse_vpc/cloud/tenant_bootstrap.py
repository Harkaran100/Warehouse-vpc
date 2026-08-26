"""Controlled, durable creation of a first tenant and its first administrator.

This module deliberately has no FastAPI route.  A deployment/operations IAM
principal invokes its composed handler directly; browser sessions and existing
tenant administrators have no path to this authority.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Protocol, cast
from uuid import UUID

import boto3  # type: ignore[import-untyped]
import sqlalchemy as sa
from botocore.exceptions import BotoCoreError, ClientError  # type: ignore[import-untyped]

from warehouse_vpc.cloud.audit import AuditPayload, AuditResult, AuditTarget
from warehouse_vpc.cloud.auth import CognitoAuthConfig
from warehouse_vpc.cloud.authorization import HumanAction
from warehouse_vpc.cloud.repositories import (
    CloudRepositoryStore,
    _normalize_display_name,
)
from warehouse_vpc.cloud.schema import (
    audit_records,
    organization_memberships,
    organization_role_assignments,
    organizations,
    tenant_bootstrap_operations,
    users,
)
from warehouse_vpc.contracts.identity import IdentityKind, new_identity, require_identity

_EMAIL = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$")
_INTERNAL_AUDIT_ISSUER = "urn:warehouse-vpc:internal"


class TenantBootstrapStatus(StrEnum):
    RESERVED = "RESERVED"
    IDENTITY_PROVISIONED = "IDENTITY_PROVISIONED"
    DATABASE_COMMITTED = "DATABASE_COMMITTED"
    INVITATION_DELIVERED = "INVITATION_DELIVERED"


class TenantBootstrapError(RuntimeError):
    """A bounded controlled-onboarding failure with no provider detail."""


class TenantBootstrapConflictError(TenantBootstrapError):
    """An operation key was reused with a conflicting intended tenant."""


class TenantBootstrapUnavailableError(TenantBootstrapError):
    """A provider failure leaves a durable operation safe to retry."""


@dataclass(frozen=True, slots=True)
class ProvisionedBootstrapIdentity:
    """The immutable provider identity needed for the internal user mapping."""

    subject: str
    username: str


class TenantBootstrapIdentityDirectory(Protocol):
    """Provider-neutral minimum needed by the internal provisioning workflow."""

    @property
    def issuer(self) -> str: ...

    def ensure_identity(
        self,
        *,
        operation_id: str,
        email: str,
    ) -> ProvisionedBootstrapIdentity: ...

    def send_invitation(self, *, email: str) -> None: ...


@dataclass(frozen=True, slots=True)
class TenantBootstrapResult:
    """Non-sensitive operation completion result for the internal caller."""

    operation_id: str
    status: TenantBootstrapStatus


@dataclass(frozen=True, slots=True)
class _BootstrapOperation:
    operation_id: str
    request_digest: str
    organization_id: str
    user_id: str
    organization_display_name: str
    issuer: str
    subject: str | None
    username: str | None
    status: TenantBootstrapStatus


def _operation(row: sa.RowMapping) -> _BootstrapOperation:
    return _BootstrapOperation(
        operation_id=str(row["operation_id"]),
        request_digest=str(row["request_digest"]),
        organization_id=str(row["organization_id"]),
        user_id=str(row["user_id"]),
        organization_display_name=str(row["organization_display_name"]),
        issuer=str(row["identity_provider_issuer"]),
        subject=str(row["identity_provider_subject"])
        if row["identity_provider_subject"] is not None
        else None,
        username=str(row["identity_provider_username"])
        if row["identity_provider_username"] is not None
        else None,
        status=TenantBootstrapStatus(str(row["status"])),
    )


def _normalized_email(value: str) -> str:
    if not isinstance(value, str):
        raise TypeError("bootstrap email must be a string")
    normalized = value.strip().lower()
    if (
        len(normalized.encode("utf-8")) > 254
        or _EMAIL.fullmatch(normalized) is None
        or any(character.isspace() or ord(character) < 32 for character in normalized)
    ):
        raise ValueError("bootstrap email must be a valid bounded email address")
    return normalized


def _request_digest(*, organization_display_name: str, email: str, issuer: str) -> str:
    # The durable record binds the retry key to the intended inputs without
    # retaining the recipient email in PostgreSQL.
    canonical = json.dumps(
        {"email": email, "issuer": issuer, "organization_display_name": organization_display_name},
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _provider_subject(value: str) -> str:
    if not isinstance(value, str) or len(value) > 255:
        raise TenantBootstrapUnavailableError("The identity service returned an invalid response.")
    try:
        if str(UUID(value)) != value:
            raise ValueError
    except ValueError:
        raise TenantBootstrapUnavailableError(
            "The identity service returned an invalid response."
        ) from None
    return value


class CognitoTenantBootstrapDirectory:
    """Cognito admin adapter with immutable operation ownership markers."""

    _MARKER = "custom:tenant_bootstrap_id"

    def __init__(self, config: CognitoAuthConfig, client: Any) -> None:
        self._config = config
        self._client = client

    @property
    def issuer(self) -> str:
        return self._config.issuer

    def ensure_identity(
        self,
        *,
        operation_id: str,
        email: str,
    ) -> ProvisionedBootstrapIdentity:
        operation_id = require_identity(operation_id, IdentityKind.OPERATION)
        try:
            response = self._existing_user_for_email(email)
        except ClientError:
            raise TenantBootstrapUnavailableError(
                "The identity service could not complete provisioning."
            ) from None
        except BotoCoreError:
            raise TenantBootstrapUnavailableError(
                "The identity service could not complete provisioning."
            ) from None
        if response is None:
            response = self._create_suppressed(operation_id=operation_id, email=email)
        return self._validated_identity(response, operation_id)

    def send_invitation(self, *, email: str) -> None:
        normalized_email = _normalized_email(email)
        try:
            self._client.admin_create_user(
                UserPoolId=self._config.user_pool_id,
                Username=normalized_email,
                MessageAction="RESEND",
                UserAttributes=[{"Name": "email", "Value": normalized_email}],
                DesiredDeliveryMediums=["EMAIL"],
            )
        except (ClientError, BotoCoreError):
            raise TenantBootstrapUnavailableError(
                "The identity service could not deliver the invitation."
            ) from None

    def _create_suppressed(self, *, operation_id: str, email: str) -> object:
        try:
            return self._client.admin_create_user(
                UserPoolId=self._config.user_pool_id,
                Username=email,
                MessageAction="SUPPRESS",
                UserAttributes=[
                    {"Name": "email", "Value": email},
                    {"Name": self._MARKER, "Value": operation_id},
                ],
            )
        except ClientError as error:
            if self._error_code(error) not in {"UsernameExistsException", "AliasExistsException"}:
                raise TenantBootstrapUnavailableError(
                    "The identity service could not complete provisioning."
                ) from None
            try:
                existing = self._existing_user_for_email(email)
                if existing is None:
                    raise TenantBootstrapUnavailableError(
                        "The identity service could not complete provisioning."
                    )
                return existing
            except (ClientError, BotoCoreError):
                raise TenantBootstrapUnavailableError(
                    "The identity service could not complete provisioning."
                ) from None

    def _existing_user_for_email(self, email: str) -> object | None:
        # Cognito does not make custom attributes searchable.  Email is a
        # supported exact server-side filter and is supplied again by the
        # controlled retry; it is never stored in the operation table.
        response = self._client.list_users(
            UserPoolId=self._config.user_pool_id,
            Filter=f'email = "{email}"',
            Limit=2,
        )
        if not isinstance(response, dict):
            raise TenantBootstrapUnavailableError("The identity service returned an invalid response.")
        users = response.get("Users")
        if not isinstance(users, list) or len(users) > 1:
            raise TenantBootstrapConflictError("The bootstrap identity lookup conflicts with existing state.")
        return users[0] if users else None

    def _validated_identity(self, response: object, operation_id: str) -> ProvisionedBootstrapIdentity:
        user = response.get("User", response) if isinstance(response, dict) else None
        if not isinstance(user, dict) or user.get("Enabled") is not True:
            raise TenantBootstrapUnavailableError("The identity service returned an invalid response.")
        username = user.get("Username")
        attributes = user.get("Attributes")
        if attributes is None:
            attributes = user.get("UserAttributes")
        if not isinstance(username, str) or not username or not isinstance(attributes, list):
            raise TenantBootstrapUnavailableError("The identity service returned an invalid response.")
        values = {
            item.get("Name"): item.get("Value")
            for item in attributes
            if isinstance(item, dict) and isinstance(item.get("Name"), str)
        }
        if values.get(self._MARKER) != operation_id:
            raise TenantBootstrapConflictError("The bootstrap operation conflicts with existing identity state.")
        subject = values.get("sub")
        if not isinstance(subject, str):
            raise TenantBootstrapUnavailableError("The identity service returned an invalid response.")
        return ProvisionedBootstrapIdentity(subject=_provider_subject(subject), username=username)

    @staticmethod
    def _error_code(error: ClientError) -> str:
        return str(error.response.get("Error", {}).get("Code", ""))


def create_cognito_tenant_bootstrap_directory(
    config: CognitoAuthConfig,
    *,
    endpoint_url: str | None = None,
) -> CognitoTenantBootstrapDirectory:
    """Create the production Cognito admin adapter with no browser credentials."""

    client = boto3.client(
        "cognito-idp",
        region_name=config.region,
        endpoint_url=endpoint_url,
        aws_access_key_id="testing" if endpoint_url else None,
        aws_secret_access_key="testing" if endpoint_url else None,
    )
    return CognitoTenantBootstrapDirectory(config, cast(Any, client))


class TenantBootstrapService:
    """Durably converge the first tenant across Cognito and PostgreSQL."""

    def __init__(self, store: CloudRepositoryStore, directory: TenantBootstrapIdentityDirectory) -> None:
        self._store = store
        self._directory = directory

    def provision(
        self,
        *,
        operation_id: str,
        organization_display_name: str,
        initial_administrator_email: str,
    ) -> TenantBootstrapResult:
        operation_id = require_identity(operation_id, IdentityKind.OPERATION)
        display_name = _normalize_display_name(organization_display_name)
        email = _normalized_email(initial_administrator_email)
        issuer = self._directory.issuer
        if not isinstance(issuer, str) or not issuer or len(issuer) > 512:
            raise TenantBootstrapUnavailableError("The identity service configuration is invalid.")
        digest = _request_digest(organization_display_name=display_name, email=email, issuer=issuer)
        with self._store.tenant_bootstrap_provisioning_lock(operation_id):
            operation = self._reserve(
                operation_id=operation_id,
                request_digest=digest,
                organization_display_name=display_name,
                issuer=issuer,
            )
            if operation.status is TenantBootstrapStatus.RESERVED:
                identity = self._directory.ensure_identity(operation_id=operation_id, email=email)
                operation = self._record_identity(operation, identity)
            if operation.status is TenantBootstrapStatus.IDENTITY_PROVISIONED:
                operation = self._commit_database(operation)
            if operation.status is TenantBootstrapStatus.DATABASE_COMMITTED:
                if operation.username is None:
                    raise TenantBootstrapUnavailableError("The bootstrap operation is incomplete.")
                self._directory.send_invitation(email=email)
                operation = self._mark_invitation_delivered(operation)
            return TenantBootstrapResult(operation_id=operation.operation_id, status=operation.status)

    def _reserve(
        self,
        *,
        operation_id: str,
        request_digest: str,
        organization_display_name: str,
        issuer: str,
    ) -> _BootstrapOperation:
        with self._store.tenant_bootstrap_transaction() as connection:
            existing = (
                connection.execute(
                    sa.select(tenant_bootstrap_operations)
                    .where(tenant_bootstrap_operations.c.operation_id == operation_id)
                    .with_for_update()
                )
                .mappings()
                .one_or_none()
            )
            if existing is not None:
                operation = _operation(existing)
                if operation.request_digest != request_digest or operation.issuer != issuer:
                    raise TenantBootstrapConflictError(
                        "The bootstrap operation conflicts with its prior request."
                    )
                return operation
            values = {
                "operation_id": operation_id,
                "request_digest": request_digest,
                "organization_id": new_identity(IdentityKind.ORGANIZATION),
                "user_id": new_identity(IdentityKind.USER),
                "organization_display_name": organization_display_name,
                "identity_provider_issuer": issuer,
                "status": TenantBootstrapStatus.RESERVED.value,
            }
            row = connection.execute(
                sa.insert(tenant_bootstrap_operations).values(**values).returning(tenant_bootstrap_operations)
            ).mappings().one()
            return _operation(row)

    def _record_identity(
        self,
        operation: _BootstrapOperation,
        identity: ProvisionedBootstrapIdentity,
    ) -> _BootstrapOperation:
        with self._store.tenant_bootstrap_transaction() as connection:
            row = self._locked_operation(connection, operation.operation_id)
            if row.status is not TenantBootstrapStatus.RESERVED:
                self._require_matching_identity(row, identity)
                return row
            updated = connection.execute(
                sa.update(tenant_bootstrap_operations)
                .where(tenant_bootstrap_operations.c.operation_id == row.operation_id)
                .values(
                    identity_provider_subject=identity.subject,
                    identity_provider_username=identity.username,
                    status=TenantBootstrapStatus.IDENTITY_PROVISIONED.value,
                    updated_at=sa.func.clock_timestamp(),
                )
                .returning(tenant_bootstrap_operations)
            ).mappings().one()
            return _operation(updated)

    def _commit_database(self, operation: _BootstrapOperation) -> _BootstrapOperation:
        with self._store.tenant_bootstrap_transaction() as connection:
            row = self._locked_operation(connection, operation.operation_id)
            if row.status is not TenantBootstrapStatus.IDENTITY_PROVISIONED:
                return row
            if row.subject is None:
                raise TenantBootstrapUnavailableError("The bootstrap operation is incomplete.")
            connection.execute(
                sa.insert(organizations).values(
                    organization_id=row.organization_id,
                    display_name=row.organization_display_name,
                )
            )
            connection.execute(
                sa.insert(users).values(
                    user_id=row.user_id,
                    identity_provider_issuer=row.issuer,
                    identity_provider_subject=row.subject,
                    status="ACTIVE",
                )
            )
            connection.execute(
                sa.insert(organization_memberships).values(
                    organization_id=row.organization_id,
                    user_id=row.user_id,
                    status="ACTIVE",
                )
            )
            connection.execute(
                sa.insert(organization_role_assignments).values(
                    organization_id=row.organization_id,
                    user_id=row.user_id,
                    role="ORGANIZATION_ADMINISTRATOR",
                )
            )
            # The invitee did not perform this action.  Audit it under a
            # per-operation non-login internal actor, which has no membership
            # or role and can never authenticate through Cognito.  CloudTrail
            # records the exact IAM operations principal that invoked Lambda.
            audit_actor_user_id = new_identity(IdentityKind.USER)
            connection.execute(
                sa.insert(users).values(
                    user_id=audit_actor_user_id,
                    identity_provider_issuer=_INTERNAL_AUDIT_ISSUER,
                    identity_provider_subject=row.operation_id,
                    status="ACTIVE",
                )
            )
            payload = AuditPayload.create({"operation_id": row.operation_id, "user_id": row.user_id})
            connection.execute(
                sa.insert(audit_records).values(
                    operation_id=new_identity(IdentityKind.OPERATION),
                    organization_id=row.organization_id,
                    facility_id=None,
                    actor_user_id=audit_actor_user_id,
                    action=HumanAction.TENANT_BOOTSTRAP.value,
                    resource_type=AuditTarget("organization", row.organization_id).resource_type,
                    resource_id=row.organization_id,
                    result=AuditResult.SUCCEEDED.value,
                    payload=payload.as_json(),
                    occurred_at=sa.func.clock_timestamp(),
                )
            )
            updated = connection.execute(
                sa.update(tenant_bootstrap_operations)
                .where(tenant_bootstrap_operations.c.operation_id == row.operation_id)
                .values(
                    status=TenantBootstrapStatus.DATABASE_COMMITTED.value,
                    updated_at=sa.func.clock_timestamp(),
                )
                .returning(tenant_bootstrap_operations)
            ).mappings().one()
            return _operation(updated)

    def _mark_invitation_delivered(self, operation: _BootstrapOperation) -> _BootstrapOperation:
        with self._store.tenant_bootstrap_transaction() as connection:
            row = self._locked_operation(connection, operation.operation_id)
            if row.status is TenantBootstrapStatus.INVITATION_DELIVERED:
                return row
            if row.status is not TenantBootstrapStatus.DATABASE_COMMITTED:
                raise TenantBootstrapUnavailableError("The bootstrap operation is incomplete.")
            updated = connection.execute(
                sa.update(tenant_bootstrap_operations)
                .where(tenant_bootstrap_operations.c.operation_id == row.operation_id)
                .values(
                    status=TenantBootstrapStatus.INVITATION_DELIVERED.value,
                    updated_at=sa.func.clock_timestamp(),
                )
                .returning(tenant_bootstrap_operations)
            ).mappings().one()
            return _operation(updated)

    @staticmethod
    def _require_matching_identity(
        operation: _BootstrapOperation,
        identity: ProvisionedBootstrapIdentity,
    ) -> None:
        if operation.subject != identity.subject or operation.username != identity.username:
            raise TenantBootstrapConflictError("The bootstrap operation conflicts with identity state.")

    @staticmethod
    def _locked_operation(connection: sa.Connection, operation_id: str) -> _BootstrapOperation:
        row = (
            connection.execute(
                sa.select(tenant_bootstrap_operations)
                .where(tenant_bootstrap_operations.c.operation_id == operation_id)
                .with_for_update()
            )
            .mappings()
            .one_or_none()
        )
        if row is None:
            raise TenantBootstrapConflictError("The bootstrap operation is unavailable.")
        return _operation(row)


def create_tenant_bootstrap_lambda_handler(
    service: TenantBootstrapService,
) -> Callable[[Mapping[str, object], object], dict[str, str]]:
    """Return a direct-invocation Lambda handler for the IAM-only operation.

    This is deliberately not attached to FastAPI or API Gateway. The deployed
    Lambda resource policy and IAM grant are the authorization boundary; this
    adapter validates a bounded event shape and never returns recipient,
    credential, provider, organization, or user details.
    """

    def handle(event: Mapping[str, object], context: object) -> dict[str, str]:
        del context
        if not isinstance(event, Mapping) or set(event) != {
            "operation_id",
            "organization_display_name",
            "initial_administrator_email",
        }:
            raise TenantBootstrapError("The bootstrap request is invalid.")
        operation_id = event["operation_id"]
        organization_display_name = event["organization_display_name"]
        initial_administrator_email = event["initial_administrator_email"]
        if not all(
            isinstance(value, str)
            for value in (operation_id, organization_display_name, initial_administrator_email)
        ):
            raise TenantBootstrapError("The bootstrap request is invalid.")
        assert isinstance(operation_id, str)
        assert isinstance(organization_display_name, str)
        assert isinstance(initial_administrator_email, str)
        try:
            result = service.provision(
                operation_id=operation_id,
                organization_display_name=organization_display_name,
                initial_administrator_email=initial_administrator_email,
            )
        except (TypeError, ValueError) as error:
            raise TenantBootstrapError("The bootstrap request is invalid.") from error
        return {"operation_id": result.operation_id, "status": result.status.value}

    return handle


__all__ = [
    "CognitoTenantBootstrapDirectory",
    "ProvisionedBootstrapIdentity",
    "TenantBootstrapConflictError",
    "TenantBootstrapError",
    "TenantBootstrapIdentityDirectory",
    "TenantBootstrapResult",
    "TenantBootstrapService",
    "TenantBootstrapStatus",
    "TenantBootstrapUnavailableError",
    "create_cognito_tenant_bootstrap_directory",
    "create_tenant_bootstrap_lambda_handler",
]
