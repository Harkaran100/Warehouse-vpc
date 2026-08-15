from __future__ import annotations

import base64
import hashlib
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol, cast

import boto3  # type: ignore[import-untyped]
import httpx
import pytest
import sqlalchemy as sa
from botocore.client import BaseClient  # type: ignore[import-untyped]
from botocore.config import Config  # type: ignore[import-untyped]

from warehouse_vpc.cloud.auth import AuthenticatedHumanSession
from warehouse_vpc.cloud.authorization import AuthorizationDeniedError, HumanAction
from warehouse_vpc.cloud.database import CloudDatabaseConfig, create_cloud_engine
from warehouse_vpc.cloud.evidence import (
    EVENT_CLIP_RETENTION_DAYS,
    EVIDENCE_METADATA_RETENTION_MONTHS,
    EvidenceDeletionState,
    EvidenceObjectKind,
    EvidenceObjectService,
    EvidencePlaybackService,
    EvidenceVerificationError,
    EvidenceVerificationFailure,
    EvidenceVerificationState,
)
from warehouse_vpc.cloud.migrations import upgrade_database
from warehouse_vpc.cloud.object_store import (
    ObjectStorageConfigurationError,
    ObjectStoreConfig,
    S3EvidenceObjectStore,
    StoredObjectSpec,
)
from warehouse_vpc.cloud.repositories import (
    CloudRepositoryStore,
    RepositoryConflictError,
    RepositoryNotFoundError,
)
from warehouse_vpc.cloud.schema import metadata
from warehouse_vpc.contracts.scope import FacilityScope

ORG_A = "org_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
ORG_B = "org_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
FAC_A = "fac_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
FAC_B = "fac_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
CAM_A = "cam_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
CAM_B = "cam_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
ADMIN_A = "usr_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
SITE_A = "usr_cccccccccccccccccccccccccccccccc"
ADMIN_B = "usr_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
NOW = datetime(2026, 8, 15, 20, 0, tzinfo=UTC)
KMS_ARN = "arn:aws:kms:us-east-1:123456789012:key/aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
CLIP_BYTES = b"synthetic-triggered-evidence"
CLIP_SHA256 = hashlib.sha256(CLIP_BYTES).hexdigest()
CLIP_CHECKSUM_BASE64 = base64.b64encode(hashlib.sha256(CLIP_BYTES).digest()).decode("ascii")


class _Phase1AwsTestEnvironment(Protocol):
    endpoint_url: str
    region: str
    bucket: str
    access_key_id: str
    secret_access_key: str


class _FakeS3Client:
    def __init__(self) -> None:
        self.presign_calls: list[dict[str, Any]] = []
        self.head_response: dict[str, Any] = {}

    def generate_presigned_url(self, method: str, **kwargs: Any) -> str:
        self.presign_calls.append({"method": method, **kwargs})
        return f"https://synthetic-object.example.test/{method}?signature=withheld"

    def head_object(self, **_kwargs: Any) -> dict[str, Any]:
        return self.head_response


class _MotoChecksumClient:
    """Supply Moto's one missing HEAD checksum from the same exact object version."""

    def __init__(self, client: BaseClient) -> None:
        self._client = client

    def generate_presigned_url(self, method: str, **kwargs: Any) -> str:
        return cast(str, self._client.generate_presigned_url(method, **kwargs))

    def head_object(self, **kwargs: Any) -> dict[str, Any]:
        response = cast(dict[str, Any], self._client.head_object(**kwargs))
        if response.get("ChecksumSHA256") is None:
            body_response = self._client.get_object(
                Bucket=kwargs["Bucket"],
                Key=kwargs["Key"],
                VersionId=kwargs["VersionId"],
            )
            body = body_response["Body"]
            try:
                digest = hashlib.sha256(body.read()).digest()
            finally:
                body.close()
            response["ChecksumSHA256"] = base64.b64encode(digest).decode("ascii")
        return response


def _scope_a() -> FacilityScope:
    return FacilityScope(organization_id=ORG_A, facility_id=FAC_A)


def _scope_b() -> FacilityScope:
    return FacilityScope(organization_id=ORG_B, facility_id=FAC_B)


def _session(user_id: str) -> AuthenticatedHumanSession:
    return AuthenticatedHumanSession(
        user_id=user_id,
        issued_at=NOW - timedelta(minutes=1),
        expires_at=NOW + timedelta(minutes=14),
        authenticated_at=NOW - timedelta(hours=1),
    )


def _object_config() -> ObjectStoreConfig:
    return ObjectStoreConfig(
        bucket="wvpc-synthetic-evidence",
        region="us-east-1",
        kms_key_arn=KMS_ARN,
        endpoint_url="http://127.0.0.1:5000",
    )


def _objects(fake: _FakeS3Client) -> S3EvidenceObjectStore:
    return S3EvidenceObjectStore(
        _object_config(),
        client=cast(BaseClient, fake),
        now=lambda: NOW,
    )


def _seed(database_url: str) -> CloudRepositoryStore:
    config = CloudDatabaseConfig(database_url=database_url)
    upgrade_database(config)
    engine = create_cloud_engine(config)
    try:
        with engine.begin() as connection:
            connection.execute(
                sa.insert(metadata.tables["organizations"]),
                [
                    {"organization_id": ORG_A, "display_name": "Tenant A"},
                    {"organization_id": ORG_B, "display_name": "Tenant B"},
                ],
            )
            connection.execute(
                sa.insert(metadata.tables["users"]),
                [
                    {
                        "user_id": user_id,
                        "identity_provider_issuer": "https://identity.example.test/pool",
                        "identity_provider_subject": f"subject-{index}",
                    }
                    for index, user_id in enumerate((ADMIN_A, SITE_A, ADMIN_B), start=1)
                ],
            )
            connection.execute(
                sa.insert(metadata.tables["facilities"]),
                [
                    {
                        "facility_id": FAC_A,
                        "organization_id": ORG_A,
                        "display_name": "Facility A",
                        "time_zone": "America/Toronto",
                    },
                    {
                        "facility_id": FAC_B,
                        "organization_id": ORG_B,
                        "display_name": "Facility B",
                        "time_zone": "America/New_York",
                    },
                ],
            )
            connection.execute(
                sa.insert(metadata.tables["organization_memberships"]),
                [
                    {"organization_id": ORG_A, "user_id": ADMIN_A},
                    {"organization_id": ORG_A, "user_id": SITE_A},
                    {"organization_id": ORG_B, "user_id": ADMIN_B},
                ],
            )
            connection.execute(
                sa.insert(metadata.tables["organization_role_assignments"]),
                [
                    {"organization_id": ORG_A, "user_id": ADMIN_A},
                    {"organization_id": ORG_B, "user_id": ADMIN_B},
                ],
            )
            connection.execute(
                sa.insert(metadata.tables["facility_role_assignments"]).values(
                    organization_id=ORG_A,
                    facility_id=FAC_A,
                    user_id=SITE_A,
                )
            )
            connection.execute(
                sa.insert(metadata.tables["cameras"]),
                [
                    {
                        "camera_id": CAM_A,
                        "organization_id": ORG_A,
                        "facility_id": FAC_A,
                        "display_name": "Camera A",
                        "time_zone": "America/Toronto",
                    },
                    {
                        "camera_id": CAM_B,
                        "organization_id": ORG_B,
                        "facility_id": FAC_B,
                        "display_name": "Camera B",
                        "time_zone": "America/New_York",
                    },
                ],
            )
    finally:
        engine.dispose()
    return CloudRepositoryStore(config)


def _exact_head_response(manifest_id: str, version_id: str) -> dict[str, Any]:
    return {
        "VersionId": version_id,
        "ContentLength": len(CLIP_BYTES),
        "ContentType": "video/mp4",
        "ChecksumSHA256": CLIP_CHECKSUM_BASE64,
        "Metadata": {
            "evidence-id": manifest_id,
            "expected-byte-size": str(len(CLIP_BYTES)),
            "sha256": CLIP_CHECKSUM_BASE64,
        },
        "ServerSideEncryption": "aws:kms",
        "SSEKMSKeyId": KMS_ARN,
    }


def test_object_store_configuration_and_grants_are_bounded_and_secret_safe() -> None:
    with pytest.raises(ObjectStorageConfigurationError):
        ObjectStoreConfig(bucket="UPPERCASE", region="us-east-1", kms_key_arn=KMS_ARN)
    with pytest.raises(ObjectStorageConfigurationError):
        ObjectStoreConfig(
            bucket="valid-bucket",
            region="us-east-1",
            kms_key_arn=KMS_ARN,
            endpoint_url="http://metadata.internal:80",
        )
    with pytest.raises(ObjectStorageConfigurationError):
        ObjectStoreConfig(
            bucket="valid-bucket",
            region="us-east-1",
            kms_key_arn=KMS_ARN,
            presign_ttl_seconds=901,
        )
    with pytest.raises(ObjectStorageConfigurationError):
        ObjectStoreConfig(
            bucket="valid-bucket",
            region="cn-north-1",
            kms_key_arn=(
                "arn:aws:kms:cn-north-1:123456789012:key/aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
            ),
        )

    safe_key = (
        "evidence/v1/org_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/"
        "fac_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/"
        "cam_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/"
        "evd_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    )
    with pytest.raises(ValueError, match="object key"):
        StoredObjectSpec(
            evidence_id="evd_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            object_key="customer-name/continuous.mp4",
            media_type="video/mp4",
            expected_byte_size=len(CLIP_BYTES),
            expected_sha256_base64=CLIP_CHECKSUM_BASE64,
        )
    with pytest.raises(ValueError, match="checksum"):
        StoredObjectSpec(
            evidence_id="evd_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            object_key=safe_key,
            media_type="video/mp4",
            expected_byte_size=len(CLIP_BYTES),
            expected_sha256_base64="not-a-sha256",
        )

    fake = _FakeS3Client()
    objects = _objects(fake)
    grant = objects.presign_upload(
        StoredObjectSpec(
            evidence_id="evd_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            object_key=safe_key,
            media_type="video/mp4",
            expected_byte_size=len(CLIP_BYTES),
            expected_sha256_base64=CLIP_CHECKSUM_BASE64,
        )
    )
    assert grant.operation == "PUT"
    assert grant.expires_at == NOW + timedelta(minutes=5)
    assert "signature=withheld" not in repr(grant)
    assert grant.required_headers["x-amz-server-side-encryption"] == "aws:kms"
    assert grant.required_headers["Content-Length"] == str(len(CLIP_BYTES))
    assert fake.presign_calls[0]["HttpMethod"] == "PUT"
    assert fake.presign_calls[0]["ExpiresIn"] == 300


def test_registration_uses_opaque_exact_scope_and_rejects_continuous_or_malformed_objects(
    isolated_cloud_database_url: str,
) -> None:
    fake = _FakeS3Client()
    with _seed(isolated_cloud_database_url) as store:
        service = EvidenceObjectService(store, _objects(fake), now=lambda: NOW)
        registered = service.register_upload(
            scope=_scope_a(),
            camera_id=CAM_A,
            object_kind=EvidenceObjectKind.EVENT_CLIP,
            media_type="video/mp4",
            expected_byte_size=len(CLIP_BYTES),
            expected_sha256=CLIP_SHA256,
        )
        assert registered.manifest.object_key == (
            f"evidence/v1/{ORG_A}/{FAC_A}/{CAM_A}/{registered.manifest.evidence_id}"
        )
        assert registered.manifest.object_retain_until == NOW + timedelta(
            days=EVENT_CLIP_RETENTION_DAYS
        )
        assert registered.manifest.metadata_retain_until == NOW.replace(year=NOW.year + 1)
        assert registered.manifest.verification_state is EvidenceVerificationState.PENDING
        snapshot = service.register_upload(
            scope=_scope_a(),
            camera_id=CAM_A,
            object_kind=EvidenceObjectKind.SETUP_SNAPSHOT,
            media_type="image/png",
            expected_byte_size=len(CLIP_BYTES),
            expected_sha256=CLIP_SHA256,
        )
        assert snapshot.manifest.object_kind is EvidenceObjectKind.SETUP_SNAPSHOT
        assert snapshot.manifest.object_retain_until == NOW + timedelta(days=30)

        with store.transaction(_scope_a()) as transaction:
            policy = transaction.evidence.ensure_fixed_policy()
            assert policy.event_clip_days == EVENT_CLIP_RETENTION_DAYS
            assert policy.evidence_metadata_months == EVIDENCE_METADATA_RETENTION_MONTHS

        with pytest.raises(TypeError, match="EvidenceObjectKind"):
            service.register_upload(
                scope=_scope_a(),
                camera_id=CAM_A,
                object_kind="CONTINUOUS_VIDEO",  # type: ignore[arg-type]
                media_type="video/mp4",
                expected_byte_size=len(CLIP_BYTES),
                expected_sha256=CLIP_SHA256,
            )
        with pytest.raises(ValueError, match="event clips"):
            service.register_upload(
                scope=_scope_a(),
                camera_id=CAM_A,
                object_kind=EvidenceObjectKind.EVENT_CLIP,
                media_type="application/octet-stream",
                expected_byte_size=len(CLIP_BYTES),
                expected_sha256=CLIP_SHA256,
            )
        with pytest.raises(ValueError, match="SHA-256"):
            service.register_upload(
                scope=_scope_a(),
                camera_id=CAM_A,
                object_kind=EvidenceObjectKind.EVENT_CLIP,
                media_type="video/mp4",
                expected_byte_size=len(CLIP_BYTES),
                expected_sha256="../customer-name.mp4",
            )
        with pytest.raises(RepositoryNotFoundError):
            service.register_upload(
                scope=_scope_a(),
                camera_id=CAM_B,
                object_kind=EvidenceObjectKind.EVENT_CLIP,
                media_type="video/mp4",
                expected_byte_size=len(CLIP_BYTES),
                expected_sha256=CLIP_SHA256,
            )
        with pytest.raises(RepositoryNotFoundError):
            service.issue_upload_grant(
                scope=_scope_b(),
                evidence_id=registered.manifest.evidence_id,
            )
        expired_service = EvidenceObjectService(
            store,
            _objects(fake),
            now=lambda: NOW + timedelta(days=EVENT_CLIP_RETENTION_DAYS),
        )
        with pytest.raises(RepositoryConflictError):
            expired_service.issue_upload_grant(
                scope=_scope_a(),
                evidence_id=registered.manifest.evidence_id,
            )
        with pytest.raises(RepositoryConflictError):
            expired_service.verify_upload(
                scope=_scope_a(),
                evidence_id=registered.manifest.evidence_id,
                version_id="expired-version",
            )


def test_verification_requires_exact_version_size_type_checksum_metadata_and_encryption(
    isolated_cloud_database_url: str,
) -> None:
    fake = _FakeS3Client()
    with _seed(isolated_cloud_database_url) as store:
        service = EvidenceObjectService(store, _objects(fake), now=lambda: NOW)
        registered = service.register_upload(
            scope=_scope_a(),
            camera_id=CAM_A,
            object_kind=EvidenceObjectKind.EVENT_CLIP,
            media_type="video/mp4",
            expected_byte_size=len(CLIP_BYTES),
            expected_sha256=CLIP_SHA256,
        )
        version_id = "synthetic-version-1"
        exact = _exact_head_response(registered.manifest.evidence_id, version_id)
        mismatch_cases = [
            ("VersionId", "different-version", EvidenceVerificationFailure.VERSION_MISMATCH),
            ("ContentLength", len(CLIP_BYTES) + 1, EvidenceVerificationFailure.BYTE_SIZE_MISMATCH),
            ("ContentType", "video/quicktime", EvidenceVerificationFailure.MEDIA_TYPE_MISMATCH),
            ("ChecksumSHA256", None, EvidenceVerificationFailure.CHECKSUM_MISMATCH),
            ("Metadata", {}, EvidenceVerificationFailure.METADATA_MISMATCH),
            ("ServerSideEncryption", "AES256", EvidenceVerificationFailure.ENCRYPTION_MISMATCH),
            (
                "SSEKMSKeyId",
                "arn:aws:kms:us-east-1:123456789012:key/wrong-key",
                EvidenceVerificationFailure.ENCRYPTION_MISMATCH,
            ),
        ]
        for field, value, expected_failure in mismatch_cases:
            fake.head_response = {**exact, field: value}
            with pytest.raises(EvidenceVerificationError) as captured:
                service.verify_upload(
                    scope=_scope_a(),
                    evidence_id=registered.manifest.evidence_id,
                    version_id=version_id,
                )
            assert captured.value.failure is expected_failure
            with store.transaction(_scope_a()) as transaction:
                assert (
                    transaction.evidence.get(registered.manifest.evidence_id).verification_state
                    is EvidenceVerificationState.PENDING
                )

        fake.head_response = exact
        verified = service.verify_upload(
            scope=_scope_a(),
            evidence_id=registered.manifest.evidence_id,
            version_id=version_id,
        )
        assert verified.verification_state is EvidenceVerificationState.VERIFIED
        assert verified.object_version_id == version_id
        assert (
            service.verify_upload(
                scope=_scope_a(),
                evidence_id=registered.manifest.evidence_id,
                version_id=version_id,
            )
            == verified
        )
        with pytest.raises(RepositoryConflictError):
            service.verify_upload(
                scope=_scope_a(),
                evidence_id=registered.manifest.evidence_id,
                version_id="synthetic-version-2",
            )


def test_playback_is_current_state_authorized_version_specific_and_audited(
    isolated_cloud_database_url: str,
) -> None:
    fake = _FakeS3Client()
    with _seed(isolated_cloud_database_url) as store:
        objects = _objects(fake)
        object_service = EvidenceObjectService(store, objects, now=lambda: NOW)
        registered = object_service.register_upload(
            scope=_scope_a(),
            camera_id=CAM_A,
            object_kind=EvidenceObjectKind.EVENT_CLIP,
            media_type="video/mp4",
            expected_byte_size=len(CLIP_BYTES),
            expected_sha256=CLIP_SHA256,
        )
        version_id = "synthetic-version-playback"
        fake.head_response = _exact_head_response(registered.manifest.evidence_id, version_id)
        object_service.verify_upload(
            scope=_scope_a(),
            evidence_id=registered.manifest.evidence_id,
            version_id=version_id,
        )
        playback = EvidencePlaybackService(store, objects, now=lambda: NOW)
        grant = playback.create_grant(
            session=_session(SITE_A),
            scope=_scope_a(),
            evidence_id=registered.manifest.evidence_id,
        )
        assert grant.operation == "GET"
        params = fake.presign_calls[-1]["Params"]
        assert params["VersionId"] == version_id
        assert params["Key"] == registered.manifest.object_key
        assert fake.presign_calls[-1]["HttpMethod"] == "GET"
        assert "signature=withheld" not in repr(grant)

        expired_playback = EvidencePlaybackService(
            store,
            objects,
            now=lambda: NOW + timedelta(days=EVENT_CLIP_RETENTION_DAYS),
        )
        with pytest.raises(RepositoryNotFoundError):
            expired_playback.create_grant(
                session=_session(SITE_A),
                scope=_scope_a(),
                evidence_id=registered.manifest.evidence_id,
            )

        with pytest.raises(AuthorizationDeniedError):
            playback.create_grant(
                session=_session(ADMIN_B),
                scope=_scope_a(),
                evidence_id=registered.manifest.evidence_id,
            )
        with store.transaction(_scope_a()) as transaction:
            audits = transaction.audits.list()
            assert len(audits) == 1
            assert audits[0].action is HumanAction.EVIDENCE_READ
            assert audits[0].target.resource_id == registered.manifest.evidence_id
            assert "signature=withheld" not in str(audits[0].payload.as_json())


def test_deletion_state_machine_is_forward_only_and_fixed_retention_is_immutable(
    isolated_cloud_database_url: str,
) -> None:
    fake = _FakeS3Client()
    created_at = datetime.now(UTC) - timedelta(days=31)
    transition_at = datetime.now(UTC)
    with _seed(isolated_cloud_database_url) as store:
        service = EvidenceObjectService(store, _objects(fake), now=lambda: created_at)
        registered = service.register_upload(
            scope=_scope_a(),
            camera_id=CAM_A,
            object_kind=EvidenceObjectKind.EVENT_CLIP,
            media_type="video/mp4",
            expected_byte_size=len(CLIP_BYTES),
            expected_sha256=CLIP_SHA256,
        )
        with store.transaction(_scope_a()) as transaction:
            due = transaction.evidence.transition_deletion(
                registered.manifest.evidence_id,
                from_state=EvidenceDeletionState.RETAINED,
                to_state=EvidenceDeletionState.DUE,
                transitioned_at=transition_at,
            )
            assert due.deletion_state is EvidenceDeletionState.DUE
        with store.transaction(_scope_a()) as transaction, pytest.raises(RepositoryConflictError):
            transaction.evidence.mark_verified(
                registered.manifest.evidence_id,
                version_id="too-late-version",
                verified_at=transition_at,
            )
        with store.transaction(_scope_a()) as transaction:
            deleting = transaction.evidence.transition_deletion(
                registered.manifest.evidence_id,
                from_state=EvidenceDeletionState.DUE,
                to_state=EvidenceDeletionState.DELETING,
                transitioned_at=transition_at,
            )
            assert deleting.deletion_requested_at == transition_at
        with store.transaction(_scope_a()) as transaction:
            failed = transaction.evidence.transition_deletion(
                registered.manifest.evidence_id,
                from_state=EvidenceDeletionState.DELETING,
                to_state=EvidenceDeletionState.FAILED,
                transitioned_at=transition_at,
                failure_code="STORAGE_UNAVAILABLE",
            )
            assert failed.last_deletion_failure_code == "STORAGE_UNAVAILABLE"
        with store.transaction(_scope_a()) as transaction:
            transaction.evidence.transition_deletion(
                registered.manifest.evidence_id,
                from_state=EvidenceDeletionState.FAILED,
                to_state=EvidenceDeletionState.DELETING,
                transitioned_at=transition_at + timedelta(seconds=1),
            )
        with store.transaction(_scope_a()) as transaction:
            deleted = transaction.evidence.transition_deletion(
                registered.manifest.evidence_id,
                from_state=EvidenceDeletionState.DELETING,
                to_state=EvidenceDeletionState.DELETED,
                transitioned_at=transition_at + timedelta(seconds=2),
            )
            assert deleted.deletion_state is EvidenceDeletionState.DELETED
        with (
            store.transaction(_scope_a()) as transaction,
            pytest.raises(ValueError),
        ):
            transaction.evidence.transition_deletion(
                registered.manifest.evidence_id,
                from_state=EvidenceDeletionState.DELETED,
                to_state=EvidenceDeletionState.DUE,
                transitioned_at=transition_at + timedelta(seconds=3),
            )

    engine = create_cloud_engine(CloudDatabaseConfig(database_url=isolated_cloud_database_url))
    try:
        with engine.begin() as connection, pytest.raises(sa.exc.IntegrityError):
            connection.execute(
                sa.update(metadata.tables["retention_policies"])
                .where(metadata.tables["retention_policies"].c.organization_id == ORG_A)
                .values(event_clip_days=31)
            )
        with engine.begin() as connection, pytest.raises(sa.exc.IntegrityError):
            connection.execute(
                sa.delete(metadata.tables["evidence_manifests"]).where(
                    metadata.tables["evidence_manifests"].c.evidence_id
                    == registered.manifest.evidence_id
                )
            )
        with engine.begin() as connection, pytest.raises(sa.exc.IntegrityError):
            connection.execute(
                sa.update(metadata.tables["evidence_manifests"])
                .where(
                    metadata.tables["evidence_manifests"].c.evidence_id
                    == registered.manifest.evidence_id
                )
                .values(deletion_state=EvidenceDeletionState.DUE.value)
            )
    finally:
        engine.dispose()


def test_presigned_upload_verification_and_playback_use_one_exact_emulated_s3_version(
    isolated_cloud_database_url: str,
    phase1_aws_environment: _Phase1AwsTestEnvironment,
) -> None:
    aws = phase1_aws_environment
    client_arguments = {
        "region_name": aws.region,
        "endpoint_url": aws.endpoint_url,
        "aws_access_key_id": aws.access_key_id,
        "aws_secret_access_key": aws.secret_access_key,
    }
    kms = boto3.client("kms", **client_arguments)
    key_metadata = kms.create_key(Description="P1-011 isolated test evidence")["KeyMetadata"]
    kms_key_arn = str(key_metadata["Arn"])
    s3 = boto3.client(
        "s3",
        **client_arguments,
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )
    s3.put_bucket_versioning(
        Bucket=aws.bucket,
        VersioningConfiguration={"Status": "Enabled"},
    )
    s3.put_bucket_encryption(
        Bucket=aws.bucket,
        ServerSideEncryptionConfiguration={
            "Rules": [
                {
                    "ApplyServerSideEncryptionByDefault": {
                        "SSEAlgorithm": "aws:kms",
                        "KMSMasterKeyID": kms_key_arn,
                    },
                    "BucketKeyEnabled": True,
                }
            ]
        },
    )
    config = ObjectStoreConfig(
        bucket=aws.bucket,
        region=aws.region,
        kms_key_arn=kms_key_arn,
        endpoint_url=aws.endpoint_url,
    )
    objects = S3EvidenceObjectStore(
        config,
        client=cast(BaseClient, _MotoChecksumClient(s3)),
        now=lambda: NOW,
    )

    with _seed(isolated_cloud_database_url) as store:
        service = EvidenceObjectService(store, objects, now=lambda: NOW)
        registered = service.register_upload(
            scope=_scope_a(),
            camera_id=CAM_A,
            object_kind=EvidenceObjectKind.EVENT_CLIP,
            media_type="video/mp4",
            expected_byte_size=len(CLIP_BYTES),
            expected_sha256=CLIP_SHA256,
        )
        upload = httpx.put(
            registered.grant.url,
            content=CLIP_BYTES,
            headers=dict(registered.grant.required_headers),
            timeout=5.0,
        )
        assert upload.status_code == 200
        version_id = upload.headers["x-amz-version-id"]

        verified = service.verify_upload(
            scope=_scope_a(),
            evidence_id=registered.manifest.evidence_id,
            version_id=version_id,
        )
        assert verified.object_version_id == version_id

        playback = EvidencePlaybackService(store, objects, now=lambda: NOW)
        grant = playback.create_grant(
            session=_session(SITE_A),
            scope=_scope_a(),
            evidence_id=registered.manifest.evidence_id,
        )
        downloaded = httpx.get(grant.url, timeout=5.0)
        assert downloaded.status_code == 200
        assert downloaded.content == CLIP_BYTES
        assert downloaded.headers["x-amz-version-id"] == version_id

        anonymous = httpx.get(
            f"{aws.endpoint_url}/{aws.bucket}/{registered.manifest.object_key}",
            timeout=5.0,
        )
        assert anonymous.status_code in {401, 403}
