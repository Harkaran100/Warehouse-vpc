"""Scoped evidence manifests, verification, grants, and fixed retention state."""

from __future__ import annotations

import base64
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import TYPE_CHECKING

import sqlalchemy as sa

from warehouse_vpc.cloud.access import ProtectedActionExecutor
from warehouse_vpc.cloud.audit import AuditPayload, AuditTarget
from warehouse_vpc.cloud.auth import AuthenticatedHumanSession
from warehouse_vpc.cloud.authorization import HumanAction
from warehouse_vpc.cloud.object_store import (
    MAX_EVENT_CLIP_BYTES,
    MAX_SETUP_SNAPSHOT_BYTES,
    PresignedObjectGrant,
    S3EvidenceObjectStore,
    StoredObjectMetadata,
    StoredObjectSpec,
)
from warehouse_vpc.cloud.repositories import (
    CloudRepositoryStore,
    CloudRepositoryTransaction,
    RepositoryConflictError,
    RepositoryNotFoundError,
    RepositoryScopeError,
)
from warehouse_vpc.cloud.schema import cameras, evidence_manifests, retention_policies
from warehouse_vpc.contracts.identity import IdentityKind, new_identity, require_identity
from warehouse_vpc.contracts.scope import FacilityScope

if TYPE_CHECKING:
    from sqlalchemy.engine import RowMapping

EVENT_CLIP_RETENTION_DAYS = 30
SETUP_SNAPSHOT_RETENTION_DAYS = 30
EVIDENCE_METADATA_RETENTION_MONTHS = 12
_SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
_DELETION_FAILURE_PATTERN = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")


class EvidenceObjectKind(StrEnum):
    EVENT_CLIP = "EVENT_CLIP"
    SETUP_SNAPSHOT = "SETUP_SNAPSHOT"


class EvidenceVerificationState(StrEnum):
    PENDING = "PENDING"
    VERIFIED = "VERIFIED"
    FAILED = "FAILED"


class EvidenceDeletionState(StrEnum):
    RETAINED = "RETAINED"
    DUE = "DUE"
    DELETING = "DELETING"
    DELETED = "DELETED"
    FAILED = "FAILED"


class EvidenceVerificationFailure(StrEnum):
    VERSION_MISMATCH = "VERSION_MISMATCH"
    BYTE_SIZE_MISMATCH = "BYTE_SIZE_MISMATCH"
    MEDIA_TYPE_MISMATCH = "MEDIA_TYPE_MISMATCH"
    CHECKSUM_MISMATCH = "CHECKSUM_MISMATCH"
    METADATA_MISMATCH = "METADATA_MISMATCH"
    ENCRYPTION_MISMATCH = "ENCRYPTION_MISMATCH"


class EvidenceVerificationError(RuntimeError):
    """An uploaded object did not match its immutable authorized manifest."""

    def __init__(self, failure: EvidenceVerificationFailure) -> None:
        super().__init__("The uploaded evidence object failed verification.")
        self.failure = failure


@dataclass(frozen=True, slots=True)
class RetentionPolicyRecord:
    organization_id: str
    policy_mode: str
    event_clip_days: int
    setup_snapshot_days: int
    evidence_metadata_months: int
    created_at: datetime
    schema_version: int


@dataclass(frozen=True, slots=True)
class EvidenceManifestRecord:
    evidence_id: str
    organization_id: str
    facility_id: str
    camera_id: str
    setup_operation_id: str | None
    object_kind: EvidenceObjectKind
    object_key: str
    media_type: str
    expected_byte_size: int
    expected_sha256: str
    verification_state: EvidenceVerificationState
    object_version_id: str | None
    verified_at: datetime | None
    verification_failed_at: datetime | None
    verification_failure_code: str | None
    object_retain_until: datetime
    metadata_retain_until: datetime
    deletion_state: EvidenceDeletionState
    deletion_requested_at: datetime | None
    deleted_at: datetime | None
    last_deletion_failure_code: str | None
    created_at: datetime
    updated_at: datetime
    schema_version: int

    def object_spec(self) -> StoredObjectSpec:
        return StoredObjectSpec(
            evidence_id=self.evidence_id,
            object_key=self.object_key,
            media_type=self.media_type,
            expected_byte_size=self.expected_byte_size,
            expected_sha256_base64=_sha256_base64(self.expected_sha256),
        )


@dataclass(frozen=True, slots=True)
class RegisteredEvidenceUpload:
    manifest: EvidenceManifestRecord
    grant: PresignedObjectGrant


def _retention_policy_record(row: RowMapping) -> RetentionPolicyRecord:
    return RetentionPolicyRecord(
        organization_id=str(row["organization_id"]),
        policy_mode=str(row["policy_mode"]),
        event_clip_days=int(row["event_clip_days"]),
        setup_snapshot_days=int(row["setup_snapshot_days"]),
        evidence_metadata_months=int(row["evidence_metadata_months"]),
        created_at=row["created_at"],
        schema_version=int(row["schema_version"]),
    )


def _evidence_manifest_record(row: RowMapping) -> EvidenceManifestRecord:
    return EvidenceManifestRecord(
        evidence_id=str(row["evidence_id"]),
        organization_id=str(row["organization_id"]),
        facility_id=str(row["facility_id"]),
        camera_id=str(row["camera_id"]),
        setup_operation_id=(
            None if row["setup_operation_id"] is None else str(row["setup_operation_id"])
        ),
        object_kind=EvidenceObjectKind(row["object_kind"]),
        object_key=str(row["object_key"]),
        media_type=str(row["media_type"]),
        expected_byte_size=int(row["expected_byte_size"]),
        expected_sha256=str(row["expected_sha256"]),
        verification_state=EvidenceVerificationState(row["verification_state"]),
        object_version_id=(
            str(row["object_version_id"]) if row["object_version_id"] is not None else None
        ),
        verified_at=row["verified_at"],
        verification_failed_at=row["verification_failed_at"],
        verification_failure_code=(
            str(row["verification_failure_code"])
            if row["verification_failure_code"] is not None
            else None
        ),
        object_retain_until=row["object_retain_until"],
        metadata_retain_until=row["metadata_retain_until"],
        deletion_state=EvidenceDeletionState(row["deletion_state"]),
        deletion_requested_at=row["deletion_requested_at"],
        deleted_at=row["deleted_at"],
        last_deletion_failure_code=(
            str(row["last_deletion_failure_code"])
            if row["last_deletion_failure_code"] is not None
            else None
        ),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        schema_version=int(row["schema_version"]),
    )


def _validate_kind_media_size(
    kind: EvidenceObjectKind,
    media_type: str,
    byte_size: int,
) -> None:
    if type(kind) is not EvidenceObjectKind:
        raise TypeError("evidence object kind must be an EvidenceObjectKind")
    if type(media_type) is not str:
        raise TypeError("evidence media type must be a string")
    if type(byte_size) is not int:
        raise TypeError("evidence byte size must be an integer")
    if kind is EvidenceObjectKind.EVENT_CLIP:
        if media_type != "video/mp4" or not 1 <= byte_size <= MAX_EVENT_CLIP_BYTES:
            raise ValueError("event clips must be bounded video/mp4 objects")
    elif media_type not in {"image/jpeg", "image/png"} or not (
        1 <= byte_size <= MAX_SETUP_SNAPSHOT_BYTES
    ):
        raise ValueError("setup snapshots must be bounded JPEG or PNG objects")


def _validate_sha256(value: str) -> str:
    if type(value) is not str or _SHA256_PATTERN.fullmatch(value) is None:
        raise ValueError("evidence SHA-256 must be 64 lowercase hexadecimal characters")
    return value


def _validate_version_id(value: str) -> str:
    if (
        type(value) is not str
        or not 1 <= len(value) <= 1024
        or any(ord(character) < 32 or ord(character) == 127 for character in value)
    ):
        raise ValueError("object version ID is invalid")
    return value


def _sha256_base64(hex_digest: str) -> str:
    return base64.b64encode(bytes.fromhex(hex_digest)).decode("ascii")


def _add_twelve_months(value: datetime) -> datetime:
    try:
        return value.replace(year=value.year + 1)
    except ValueError:
        return value.replace(year=value.year + 1, day=28)


class EvidenceManifestRepository:
    """Exact-facility evidence and retention persistence inside one transaction."""

    __slots__ = ("_transaction",)

    def __init__(self, transaction: CloudRepositoryTransaction) -> None:
        if type(transaction.scope) is not FacilityScope:
            raise RepositoryScopeError("Evidence manifests require facility scope.")
        self._transaction = transaction

    @property
    def _scope(self) -> FacilityScope:
        scope = self._transaction.scope
        if type(scope) is not FacilityScope:
            raise RepositoryScopeError("Evidence manifests require facility scope.")
        return scope

    def ensure_fixed_policy(self) -> RetentionPolicyRecord:
        scope = self._scope
        insert = sa.dialects.postgresql.insert(retention_policies).values(
            organization_id=scope.organization_id
        )
        self._transaction._execute(
            insert.on_conflict_do_nothing(index_elements=[retention_policies.c.organization_id])
        )
        row = (
            self._transaction._execute(
                sa.select(retention_policies).where(
                    retention_policies.c.organization_id == scope.organization_id
                )
            )
            .mappings()
            .one()
        )
        return _retention_policy_record(row)

    def create(
        self,
        *,
        camera_id: str,
        object_kind: EvidenceObjectKind,
        media_type: str,
        expected_byte_size: int,
        expected_sha256: str,
        created_at: datetime,
        setup_operation_id: str | None = None,
    ) -> EvidenceManifestRecord:
        scope = self._scope
        validated_camera_id = require_identity(camera_id, IdentityKind.CAMERA)
        _validate_kind_media_size(object_kind, media_type, expected_byte_size)
        validated_sha256 = _validate_sha256(expected_sha256)
        validated_setup_operation = (
            None
            if setup_operation_id is None
            else require_identity(setup_operation_id, IdentityKind.OPERATION)
        )
        if validated_setup_operation is not None and object_kind is not EvidenceObjectKind.SETUP_SNAPSHOT:
            raise ValueError("only a setup snapshot may reference a setup operation")
        if created_at.tzinfo is None or created_at.utcoffset() is None:
            raise ValueError("evidence creation timestamp must be timezone-aware")
        timestamp = created_at.astimezone(UTC)
        camera_exists = self._transaction._execute(
            sa.select(sa.literal(True)).where(
                sa.exists(
                    sa.select(cameras.c.camera_id).where(
                        cameras.c.organization_id == scope.organization_id,
                        cameras.c.facility_id == scope.facility_id,
                        cameras.c.camera_id == validated_camera_id,
                    )
                )
            )
        ).scalar_one_or_none()
        if camera_exists is None:
            raise RepositoryNotFoundError("The requested repository resource was not found.")
        self.ensure_fixed_policy()
        evidence_id = new_identity(IdentityKind.EVIDENCE)
        object_key = (
            f"evidence/v1/{scope.organization_id}/{scope.facility_id}/"
            f"{validated_camera_id}/{evidence_id}"
        )
        retention_days = (
            EVENT_CLIP_RETENTION_DAYS
            if object_kind is EvidenceObjectKind.EVENT_CLIP
            else SETUP_SNAPSHOT_RETENTION_DAYS
        )
        statement = (
            sa.insert(evidence_manifests)
            .values(
                evidence_id=evidence_id,
                organization_id=scope.organization_id,
                facility_id=scope.facility_id,
                camera_id=validated_camera_id,
                setup_operation_id=validated_setup_operation,
                object_kind=object_kind.value,
                object_key=object_key,
                media_type=media_type,
                expected_byte_size=expected_byte_size,
                expected_sha256=validated_sha256,
                object_retain_until=timestamp + timedelta(days=retention_days),
                metadata_retain_until=_add_twelve_months(timestamp),
                created_at=timestamp,
                updated_at=timestamp,
            )
            .returning(evidence_manifests)
        )
        return _evidence_manifest_record(self._transaction._execute(statement).mappings().one())

    def get(self, evidence_id: str) -> EvidenceManifestRecord:
        validated_id = require_identity(evidence_id, IdentityKind.EVIDENCE)
        scope = self._scope
        row = (
            self._transaction._execute(
                sa.select(evidence_manifests).where(
                    evidence_manifests.c.organization_id == scope.organization_id,
                    evidence_manifests.c.facility_id == scope.facility_id,
                    evidence_manifests.c.evidence_id == validated_id,
                )
            )
            .mappings()
            .one_or_none()
        )
        if row is None:
            raise RepositoryNotFoundError("The requested repository resource was not found.")
        return _evidence_manifest_record(row)

    def mark_verified(
        self,
        evidence_id: str,
        *,
        version_id: str,
        verified_at: datetime,
    ) -> EvidenceManifestRecord:
        validated_id = require_identity(evidence_id, IdentityKind.EVIDENCE)
        validated_version = _validate_version_id(version_id)
        if verified_at.tzinfo is None or verified_at.utcoffset() is None:
            raise ValueError("evidence verification timestamp must be timezone-aware")
        timestamp = verified_at.astimezone(UTC)
        scope = self._scope
        row = (
            self._transaction._execute(
                sa.update(evidence_manifests)
                .where(
                    evidence_manifests.c.organization_id == scope.organization_id,
                    evidence_manifests.c.facility_id == scope.facility_id,
                    evidence_manifests.c.evidence_id == validated_id,
                    evidence_manifests.c.verification_state
                    == EvidenceVerificationState.PENDING.value,
                    evidence_manifests.c.deletion_state == EvidenceDeletionState.RETAINED.value,
                    evidence_manifests.c.object_retain_until > timestamp,
                )
                .values(
                    verification_state=EvidenceVerificationState.VERIFIED.value,
                    object_version_id=validated_version,
                    verified_at=timestamp,
                    updated_at=timestamp,
                )
                .returning(evidence_manifests)
            )
            .mappings()
            .one_or_none()
        )
        if row is not None:
            return _evidence_manifest_record(row)
        current = self.get(validated_id)
        if (
            current.verification_state is EvidenceVerificationState.VERIFIED
            and current.object_version_id == validated_version
        ):
            return current
        raise RepositoryConflictError("The repository operation conflicts with existing state.")

    def transition_deletion(
        self,
        evidence_id: str,
        *,
        from_state: EvidenceDeletionState,
        to_state: EvidenceDeletionState,
        transitioned_at: datetime,
        failure_code: str | None = None,
    ) -> EvidenceManifestRecord:
        if (
            type(from_state) is not EvidenceDeletionState
            or type(to_state) is not EvidenceDeletionState
        ):
            raise TypeError("deletion states must be EvidenceDeletionState values")
        allowed = {
            (EvidenceDeletionState.RETAINED, EvidenceDeletionState.DUE),
            (EvidenceDeletionState.DUE, EvidenceDeletionState.DELETING),
            (EvidenceDeletionState.DELETING, EvidenceDeletionState.DELETED),
            (EvidenceDeletionState.DELETING, EvidenceDeletionState.FAILED),
            (EvidenceDeletionState.FAILED, EvidenceDeletionState.DELETING),
        }
        if (from_state, to_state) not in allowed:
            raise ValueError("evidence deletion transition is invalid")
        if transitioned_at.tzinfo is None or transitioned_at.utcoffset() is None:
            raise ValueError("deletion transition timestamp must be timezone-aware")
        if to_state is EvidenceDeletionState.FAILED:
            if (
                type(failure_code) is not str
                or _DELETION_FAILURE_PATTERN.fullmatch(failure_code) is None
            ):
                raise ValueError("deletion failure code is invalid")
        elif failure_code is not None:
            raise ValueError("deletion failure code is allowed only for FAILED")
        timestamp = transitioned_at.astimezone(UTC)
        values: dict[str, object] = {
            "deletion_state": to_state.value,
            "updated_at": timestamp,
        }
        if to_state is EvidenceDeletionState.DELETING:
            values.update(
                deletion_requested_at=timestamp,
                deleted_at=None,
                last_deletion_failure_code=None,
            )
        elif to_state is EvidenceDeletionState.DELETED:
            values.update(deleted_at=timestamp, last_deletion_failure_code=None)
        elif to_state is EvidenceDeletionState.FAILED:
            values.update(deleted_at=None, last_deletion_failure_code=failure_code)
        scope = self._scope
        row = (
            self._transaction._execute(
                sa.update(evidence_manifests)
                .where(
                    evidence_manifests.c.organization_id == scope.organization_id,
                    evidence_manifests.c.facility_id == scope.facility_id,
                    evidence_manifests.c.evidence_id
                    == require_identity(evidence_id, IdentityKind.EVIDENCE),
                    evidence_manifests.c.deletion_state == from_state.value,
                )
                .values(**values)
                .returning(evidence_manifests)
            )
            .mappings()
            .one_or_none()
        )
        if row is None:
            self.get(evidence_id)
            raise RepositoryConflictError("The repository operation conflicts with existing state.")
        return _evidence_manifest_record(row)


class EvidenceObjectService:
    """Internal object foundation consumed after later agent-auth scope derivation."""

    def __init__(
        self,
        store: CloudRepositoryStore,
        objects: S3EvidenceObjectStore,
        *,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._store = store
        self._objects = objects
        self._now = now or (lambda: datetime.now(UTC))

    def register_upload(
        self,
        *,
        scope: FacilityScope,
        camera_id: str,
        object_kind: EvidenceObjectKind,
        media_type: str,
        expected_byte_size: int,
        expected_sha256: str,
    ) -> RegisteredEvidenceUpload:
        with self._store.transaction(scope) as transaction:
            manifest = transaction.evidence.create(
                camera_id=camera_id,
                object_kind=object_kind,
                media_type=media_type,
                expected_byte_size=expected_byte_size,
                expected_sha256=expected_sha256,
                created_at=self._aware_now(),
            )
            grant = self._objects.presign_upload(manifest.object_spec())
        return RegisteredEvidenceUpload(manifest=manifest, grant=grant)

    def issue_upload_grant(
        self,
        *,
        scope: FacilityScope,
        evidence_id: str,
    ) -> PresignedObjectGrant:
        with self._store.transaction(scope) as transaction:
            manifest = transaction.evidence.get(evidence_id)
            if (
                manifest.verification_state is not EvidenceVerificationState.PENDING
                or manifest.deletion_state is not EvidenceDeletionState.RETAINED
                or manifest.object_retain_until <= self._aware_now()
            ):
                raise RepositoryConflictError(
                    "The repository operation conflicts with existing state."
                )
            return self._objects.presign_upload(manifest.object_spec())

    def verify_upload(
        self,
        *,
        scope: FacilityScope,
        evidence_id: str,
        version_id: str,
    ) -> EvidenceManifestRecord:
        validated_version = _validate_version_id(version_id)
        with self._store.transaction(scope) as transaction:
            manifest = transaction.evidence.get(evidence_id)
        if manifest.verification_state is EvidenceVerificationState.VERIFIED:
            if manifest.object_version_id == validated_version:
                return manifest
            raise RepositoryConflictError("The repository operation conflicts with existing state.")
        if (
            manifest.deletion_state is not EvidenceDeletionState.RETAINED
            or manifest.object_retain_until <= self._aware_now()
        ):
            raise RepositoryConflictError("The repository operation conflicts with existing state.")
        metadata = self._objects.inspect_version(manifest.object_spec(), validated_version)
        self._validate_uploaded_object(manifest, metadata, expected_version=validated_version)
        with self._store.transaction(scope) as transaction:
            return transaction.evidence.mark_verified(
                evidence_id,
                version_id=validated_version,
                verified_at=self._aware_now(),
            )

    def _validate_uploaded_object(
        self,
        manifest: EvidenceManifestRecord,
        metadata: StoredObjectMetadata,
        *,
        expected_version: str,
    ) -> None:
        expected_checksum = _sha256_base64(manifest.expected_sha256)
        if metadata.version_id != expected_version:
            raise EvidenceVerificationError(EvidenceVerificationFailure.VERSION_MISMATCH)
        if metadata.content_length != manifest.expected_byte_size:
            raise EvidenceVerificationError(EvidenceVerificationFailure.BYTE_SIZE_MISMATCH)
        if metadata.content_type != manifest.media_type:
            raise EvidenceVerificationError(EvidenceVerificationFailure.MEDIA_TYPE_MISMATCH)
        if metadata.checksum_sha256_base64 != expected_checksum:
            raise EvidenceVerificationError(EvidenceVerificationFailure.CHECKSUM_MISMATCH)
        if dict(metadata.metadata) != {
            "evidence-id": manifest.evidence_id,
            "expected-byte-size": str(manifest.expected_byte_size),
            "sha256": expected_checksum,
        }:
            raise EvidenceVerificationError(EvidenceVerificationFailure.METADATA_MISMATCH)
        if (
            metadata.server_side_encryption != "aws:kms"
            or metadata.kms_key_id != self._objects.kms_key_arn
        ):
            raise EvidenceVerificationError(EvidenceVerificationFailure.ENCRYPTION_MISMATCH)

    def _aware_now(self) -> datetime:
        value = self._now()
        if value.tzinfo is None or value.utcoffset() is None:
            raise RuntimeError("evidence-service clock must be timezone-aware")
        return value.astimezone(UTC)


class EvidencePlaybackService:
    """Issue audited, authorized, version-specific evidence playback grants."""

    def __init__(
        self,
        store: CloudRepositoryStore,
        objects: S3EvidenceObjectStore,
        *,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._executor = ProtectedActionExecutor(store)
        self._objects = objects
        self._now = now or (lambda: datetime.now(UTC))

    def create_grant(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: FacilityScope,
        evidence_id: str,
    ) -> PresignedObjectGrant:
        validated_id = require_identity(evidence_id, IdentityKind.EVIDENCE)

        def grant(transaction: CloudRepositoryTransaction) -> PresignedObjectGrant:
            manifest = transaction.evidence.get(validated_id)
            now = self._aware_now()
            if (
                manifest.verification_state is not EvidenceVerificationState.VERIFIED
                or manifest.object_version_id is None
                or manifest.deletion_state is not EvidenceDeletionState.RETAINED
                or manifest.object_retain_until <= now
            ):
                raise RepositoryNotFoundError("The requested repository resource was not found.")
            return self._objects.presign_download(
                manifest.object_spec(),
                version_id=manifest.object_version_id,
            )

        return self._executor.execute(
            session=session,
            scope=scope,
            action=HumanAction.EVIDENCE_READ,
            target=AuditTarget("evidence", validated_id),
            payload=AuditPayload.create({"evidence_id": validated_id}),
            mutation=grant,
        )

    def _aware_now(self) -> datetime:
        value = self._now()
        if value.tzinfo is None or value.utcoffset() is None:
            raise RuntimeError("evidence-playback clock must be timezone-aware")
        return value.astimezone(UTC)


__all__ = [
    "EVENT_CLIP_RETENTION_DAYS",
    "EVIDENCE_METADATA_RETENTION_MONTHS",
    "MAX_EVENT_CLIP_BYTES",
    "MAX_SETUP_SNAPSHOT_BYTES",
    "SETUP_SNAPSHOT_RETENTION_DAYS",
    "EvidenceDeletionState",
    "EvidenceManifestRecord",
    "EvidenceManifestRepository",
    "EvidenceObjectKind",
    "EvidenceObjectService",
    "EvidencePlaybackService",
    "EvidenceVerificationError",
    "EvidenceVerificationFailure",
    "EvidenceVerificationState",
    "RegisteredEvidenceUpload",
    "RetentionPolicyRecord",
]
