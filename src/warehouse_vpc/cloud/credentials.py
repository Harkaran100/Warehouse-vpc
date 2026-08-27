"""P1-026 cloud-only RTSP credential lifecycle with no plaintext readback."""

from __future__ import annotations

import ipaddress
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Protocol
from urllib.parse import unquote, urlsplit

import sqlalchemy as sa
from botocore.client import BaseClient  # type: ignore[import-untyped]
from botocore.exceptions import BotoCoreError, ClientError  # type: ignore[import-untyped]

from warehouse_vpc.cloud.access import ProtectedActionExecutor
from warehouse_vpc.cloud.audit import AuditPayload, AuditTarget
from warehouse_vpc.cloud.auth import AuthenticatedHumanSession
from warehouse_vpc.cloud.authorization import HumanAction
from warehouse_vpc.cloud.repositories import CloudRepositoryStore, CloudRepositoryTransaction
from warehouse_vpc.cloud.schema import camera_credentials, cameras
from warehouse_vpc.contracts.canonical import canonical_bytes
from warehouse_vpc.contracts.credentials import CameraCredentialMetadata
from warehouse_vpc.contracts.identity import IdentityKind, new_identity, require_identity
from warehouse_vpc.contracts.scope import FacilityScope
from warehouse_vpc.contracts.timestamps import require_utc_datetime


class CredentialError(RuntimeError):
    """A bounded credential lifecycle failure that never includes plaintext."""


class CredentialSecretStoreError(CredentialError):
    """The protected credential provider is unavailable or inconsistent."""


class CredentialSecretReader(Protocol):
    def read(self, *, secret_reference: str, version_reference: str) -> bytes: ...


class CredentialSecretStore(CredentialSecretReader, Protocol):
    def create(self, *, secret_name: str, value: bytes) -> StoredCredentialSecret: ...

    def replace(self, *, secret_reference: str, value: bytes) -> StoredCredentialSecret: ...

    def delete(self, *, secret_reference: str) -> None: ...

    def restore(
        self, *, secret_reference: str, current_version: str, previous_version: str
    ) -> None: ...



@dataclass(frozen=True, slots=True)
class StoredCredentialSecret:
    secret_reference: str
    version_reference: str


@dataclass(frozen=True, slots=True)
class RtspCredentialSubmission:
    """Write-only RTSP URI. Its representation deliberately hides the value."""

    rtsp_uri: str = field(repr=False)
    username_hint: str

    def __post_init__(self) -> None:
        if type(self.rtsp_uri) is not str or not 1 <= len(self.rtsp_uri) <= 4096:
            raise CredentialError("credential submission is invalid")
        try:
            parsed = urlsplit(self.rtsp_uri)
            port = 554 if parsed.port is None else parsed.port
            decoded_username = (
                None
                if parsed.username is None
                else unquote(parsed.username, errors="strict")
            )
        except ValueError:
            raise CredentialError("credential submission is invalid") from None
        if (
            parsed.scheme.casefold() != "rtsp"
            or not parsed.hostname
            or parsed.hostname.casefold().rstrip(".") == "localhost"
            or parsed.username in {None, ""}
            or parsed.password in {None, ""}
            or not parsed.path.startswith("/")
            or parsed.query
            or parsed.fragment
            or port not in {554, 8554}
        ):
            raise CredentialError("credential submission is invalid")
        try:
            address = ipaddress.ip_address(parsed.hostname)
        except ValueError:
            address = None
        if address is not None and not any(
            address in network
            for network in (
                ipaddress.ip_network("10.0.0.0/8"),
                ipaddress.ip_network("172.16.0.0/12"),
                ipaddress.ip_network("192.168.0.0/16"),
                ipaddress.ip_network("fc00::/7"),
            )
        ):
            raise CredentialError("credential submission is invalid")
        if (
            type(self.username_hint) is not str
            or not 1 <= len(self.username_hint) <= 64
            or self.username_hint != self.username_hint.strip()
            or "\n" in self.username_hint
            or "\r" in self.username_hint
            or decoded_username != self.username_hint
        ):
            raise CredentialError("credential submission is invalid")

    def secret_bytes(self) -> bytes:
        return canonical_bytes({"rtsp_uri": self.rtsp_uri})


class AwsSecretsManagerCredentialStore:
    """Narrow AWS Secrets Manager adapter; callers never receive secret bytes."""

    def __init__(self, client: BaseClient) -> None:
        self._client = client

    def create(self, *, secret_name: str, value: bytes) -> StoredCredentialSecret:
        try:
            response = self._client.create_secret(Name=secret_name, SecretBinary=value)
            return _stored_secret(response)
        except (BotoCoreError, ClientError, KeyError, TypeError) as exc:
            raise CredentialSecretStoreError("credential secret storage is unavailable") from exc

    def replace(self, *, secret_reference: str, value: bytes) -> StoredCredentialSecret:
        try:
            response = self._client.put_secret_value(SecretId=secret_reference, SecretBinary=value)
            version = response.get("VersionId")
            if not isinstance(version, str) or not version:
                raise ValueError("missing secret version")
            return StoredCredentialSecret(
                secret_reference=secret_reference, version_reference=version
            )
        except (BotoCoreError, ClientError, KeyError, TypeError, ValueError) as exc:
            raise CredentialSecretStoreError("credential secret storage is unavailable") from exc

    def delete(self, *, secret_reference: str) -> None:
        try:
            self._client.delete_secret(SecretId=secret_reference, ForceDeleteWithoutRecovery=True)
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") in {"ResourceNotFoundException"}:
                return
            raise CredentialSecretStoreError("credential secret cleanup is unavailable") from exc
        except BotoCoreError as exc:
            raise CredentialSecretStoreError("credential secret cleanup is unavailable") from exc

    def restore(
        self, *, secret_reference: str, current_version: str, previous_version: str
    ) -> None:
        try:
            self._client.update_secret_version_stage(
                SecretId=secret_reference,
                VersionStage="AWSCURRENT",
                MoveToVersionId=previous_version,
                RemoveFromVersionId=current_version,
            )
        except (BotoCoreError, ClientError) as exc:
            raise CredentialSecretStoreError("credential secret cleanup is unavailable") from exc

    def read(self, *, secret_reference: str, version_reference: str) -> bytes:
        try:
            response = self._client.get_secret_value(
                SecretId=secret_reference, VersionId=version_reference
            )
            value = response.get("SecretBinary")
            if not isinstance(value, bytes) or not value:
                raise ValueError("missing secret binary")
            return value
        except (BotoCoreError, ClientError, KeyError, TypeError, ValueError) as exc:
            raise CredentialSecretStoreError("credential secret retrieval is unavailable") from exc


def _stored_secret(response: object) -> StoredCredentialSecret:
    if not isinstance(response, dict):
        raise CredentialSecretStoreError("credential secret storage is unavailable")
    reference = response.get("ARN")
    version = response.get("VersionId")
    if (
        not isinstance(reference, str)
        or not reference
        or not isinstance(version, str)
        or not version
    ):
        raise CredentialSecretStoreError("credential secret storage is unavailable")
    return StoredCredentialSecret(secret_reference=reference, version_reference=version)


class CameraCredentialService:
    """Authorize and audit cloud credential writes while exposing metadata only."""

    def __init__(
        self,
        store: CloudRepositoryStore,
        secret_store: CredentialSecretStore,
        *,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._store = store
        self._secrets = secret_store
        self._executor = ProtectedActionExecutor(store)
        self._now = now or (lambda: datetime.now(UTC))

    def create(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: FacilityScope,
        camera_id: str,
        submission: RtspCredentialSubmission,
    ) -> CameraCredentialMetadata:
        return self._change(
            session=session, scope=scope, camera_id=camera_id, submission=submission, replace=False
        )

    def replace(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: FacilityScope,
        camera_id: str,
        submission: RtspCredentialSubmission,
    ) -> CameraCredentialMetadata:
        return self._change(
            session=session, scope=scope, camera_id=camera_id, submission=submission, replace=True
        )

    def revoke(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: FacilityScope,
        camera_id: str,
    ) -> None:
        """Fail closed in cloud before idempotently removing the provider secret."""

        validated_camera_id = require_identity(camera_id, IdentityKind.CAMERA)

        def mutation(transaction: CloudRepositoryTransaction) -> str:
            row = (
                transaction._execute(
                    sa.select(camera_credentials)
                    .where(
                        camera_credentials.c.camera_id == validated_camera_id,
                        camera_credentials.c.organization_id == scope.organization_id,
                        camera_credentials.c.facility_id == scope.facility_id,
                    )
                    .order_by(
                        sa.case((camera_credentials.c.status == "ACTIVE", 0), else_=1),
                        camera_credentials.c.created_at.desc(),
                    )
                    .with_for_update()
                )
                .mappings()
                .first()
            )
            if row is None:
                raise CredentialError("credential operation is unavailable")
            if row["status"] == "ACTIVE":
                transaction._execute(
                    sa.update(camera_credentials)
                    .where(camera_credentials.c.credential_id == row["credential_id"])
                    .values(status="REVOKED", updated_at=require_utc_datetime(self._now()))
                )
            return str(row["secret_reference"])

        secret_reference = self._executor.execute(
            session=session,
            scope=scope,
            action=HumanAction.CREDENTIAL_REVOKE,
            target=AuditTarget("camera", validated_camera_id),
            payload=AuditPayload.create({"camera_id": validated_camera_id}),
            mutation=mutation,
        )
        self._secrets.delete(secret_reference=secret_reference)

    def _change(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: FacilityScope,
        camera_id: str,
        submission: RtspCredentialSubmission,
        replace: bool,
    ) -> CameraCredentialMetadata:
        validated_camera_id = require_identity(camera_id, IdentityKind.CAMERA)
        if type(submission) is not RtspCredentialSubmission:
            raise TypeError("submission must be an RtspCredentialSubmission")
        action = HumanAction.CREDENTIAL_REPLACE if replace else HumanAction.CREDENTIAL_CREATE
        written: list[tuple[StoredCredentialSecret, str | None]] = []

        def mutation(transaction: CloudRepositoryTransaction) -> CameraCredentialMetadata:
            camera = transaction._execute(
                sa.select(cameras.c.camera_id)
                .where(
                    cameras.c.camera_id == validated_camera_id,
                    cameras.c.organization_id == scope.organization_id,
                    cameras.c.facility_id == scope.facility_id,
                )
                .with_for_update()
            ).one_or_none()
            current = (
                transaction._execute(
                    sa.select(camera_credentials)
                    .where(
                        camera_credentials.c.camera_id == validated_camera_id,
                        camera_credentials.c.organization_id == scope.organization_id,
                        camera_credentials.c.facility_id == scope.facility_id,
                        camera_credentials.c.status == "ACTIVE",
                    )
                    .with_for_update()
                )
                .mappings()
                .one_or_none()
            )
            if (
                camera is None
                or (replace and current is None)
                or (not replace and current is not None)
            ):
                raise CredentialError("credential operation is unavailable")
            if current is None:
                credential_id = new_identity(IdentityKind.CREDENTIAL)
                secret = self._secrets.create(
                    secret_name=f"warehouse-vpc/credentials/v1/{credential_id}",
                    value=submission.secret_bytes(),
                )
                written.append((secret, None))
                version = 1
                values = {
                    "credential_id": credential_id,
                    "organization_id": scope.organization_id,
                    "facility_id": scope.facility_id,
                    "camera_id": validated_camera_id,
                    "credential_version": version,
                    "secret_reference": secret.secret_reference,
                    "secret_version_reference": secret.version_reference,
                    "username_hint": submission.username_hint,
                    "rotated_at": require_utc_datetime(self._now()),
                    "rotated_by_user_id": session.user_id,
                }
                row = (
                    transaction._execute(
                        sa.insert(camera_credentials).values(**values).returning(camera_credentials)
                    )
                    .mappings()
                    .one()
                )
            else:
                secret = self._secrets.replace(
                    secret_reference=str(current["secret_reference"]),
                    value=submission.secret_bytes(),
                )
                written.append((secret, str(current["secret_version_reference"])))
                row = (
                    transaction._execute(
                        sa.update(camera_credentials)
                        .where(camera_credentials.c.credential_id == current["credential_id"])
                        .values(
                            credential_version=int(current["credential_version"]) + 1,
                            secret_version_reference=secret.version_reference,
                            username_hint=submission.username_hint,
                            rotated_at=require_utc_datetime(self._now()),
                            rotated_by_user_id=session.user_id,
                            updated_at=require_utc_datetime(self._now()),
                        )
                        .returning(camera_credentials)
                    )
                    .mappings()
                    .one()
                )
            return _metadata(row)

        try:
            return self._executor.execute(
                session=session,
                scope=scope,
                action=action,
                target=AuditTarget("camera", validated_camera_id),
                payload=AuditPayload.create({"camera_id": validated_camera_id}),
                mutation=mutation,
            )
        except Exception:
            if written:
                secret, previous = written[-1]
                try:
                    if previous is None:
                        self._secrets.delete(secret_reference=secret.secret_reference)
                    else:
                        self._secrets.restore(
                            secret_reference=secret.secret_reference,
                            current_version=secret.version_reference,
                            previous_version=previous,
                        )
                except CredentialError as cleanup_error:
                    raise CredentialSecretStoreError(
                        "credential secret compensation is unavailable"
                    ) from cleanup_error
            raise

    def get_metadata(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: FacilityScope,
        camera_id: str,
    ) -> CameraCredentialMetadata | None:
        validated_camera_id = require_identity(camera_id, IdentityKind.CAMERA)

        def mutation(transaction: CloudRepositoryTransaction) -> CameraCredentialMetadata | None:
            row = (
                transaction._execute(
                    sa.select(camera_credentials).where(
                        camera_credentials.c.camera_id == validated_camera_id,
                        camera_credentials.c.organization_id == scope.organization_id,
                        camera_credentials.c.facility_id == scope.facility_id,
                        camera_credentials.c.status == "ACTIVE",
                    )
                )
                .mappings()
                .one_or_none()
            )
            return None if row is None else _metadata(row)

        return self._executor.execute(
            session=session,
            scope=scope,
            action=HumanAction.CAMERA_READ,
            target=AuditTarget("camera", validated_camera_id),
            payload=AuditPayload.create({"camera_id": validated_camera_id}),
            mutation=mutation,
        )

    def list_metadata(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: FacilityScope,
        camera_ids: tuple[str, ...],
    ) -> tuple[CameraCredentialMetadata, ...]:
        """Return current safe metadata for a bounded, already-authorized camera list."""

        validated_camera_ids = tuple(
            require_identity(camera_id, IdentityKind.CAMERA) for camera_id in camera_ids
        )
        if not validated_camera_ids:
            return ()

        def mutation(transaction: CloudRepositoryTransaction) -> tuple[CameraCredentialMetadata, ...]:
            rows = transaction._execute(
                sa.select(camera_credentials)
                .where(
                    camera_credentials.c.camera_id.in_(validated_camera_ids),
                    camera_credentials.c.organization_id == scope.organization_id,
                    camera_credentials.c.facility_id == scope.facility_id,
                    camera_credentials.c.status == "ACTIVE",
                )
                .order_by(camera_credentials.c.camera_id)
            ).mappings()
            return tuple(_metadata(row) for row in rows)

        return self._executor.execute(
            session=session,
            scope=scope,
            action=HumanAction.CAMERA_READ,
            target=AuditTarget("facility", scope.facility_id),
            payload=AuditPayload.create(),
            mutation=mutation,
        )


def _metadata(row: sa.RowMapping) -> CameraCredentialMetadata:
    return CameraCredentialMetadata(
        credential_id=str(row["credential_id"]),
        scope=FacilityScope(
            organization_id=str(row["organization_id"]), facility_id=str(row["facility_id"])
        ),
        camera_id=str(row["camera_id"]),
        credential_version=int(row["credential_version"]),
        username_hint=str(row["username_hint"]),
        rotated_at=require_utc_datetime(row["rotated_at"]),
    )


__all__ = [
    "AwsSecretsManagerCredentialStore",
    "CameraCredentialService",
    "CredentialError",
    "CredentialSecretReader",
    "CredentialSecretStore",
    "CredentialSecretStoreError",
    "RtspCredentialSubmission",
    "StoredCredentialSecret",
]
