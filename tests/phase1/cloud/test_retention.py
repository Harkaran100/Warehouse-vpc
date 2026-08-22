"""P1-039 fixed evidence-retention execution tests."""

from __future__ import annotations

import base64
import hashlib
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any, cast

import pytest
import sqlalchemy as sa
from botocore.client import BaseClient  # type: ignore[import-untyped]
from botocore.exceptions import BotoCoreError  # type: ignore[import-untyped]

from warehouse_vpc.cloud.database import CloudDatabaseConfig, create_cloud_engine
from warehouse_vpc.cloud.evidence import EvidenceDeletionState
from warehouse_vpc.cloud.migrations import upgrade_database
from warehouse_vpc.cloud.object_store import (
    ObjectStorageUnavailable,
    ObjectStoreConfig,
    S3EvidenceObjectStore,
    StoredObjectSpec,
)
from warehouse_vpc.cloud.repositories import CloudRepositoryStore
from warehouse_vpc.cloud.retention import EvidenceRetentionService
from warehouse_vpc.cloud.schema import metadata

ORG = "org_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
FAC = "fac_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
CAM = "cam_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
EVIDENCE_A = "evd_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
EVIDENCE_B = "evd_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
KMS_ARN = "arn:aws:kms:us-east-1:123456789012:key/aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"


class _RetentionS3Client:
    def __init__(self) -> None:
        self.deleted = False
        self.unavailable = False
        self.list_calls: list[dict[str, Any]] = []
        self.delete_calls: list[dict[str, Any]] = []

    def list_object_versions(self, **kwargs: Any) -> dict[str, Any]:
        self.list_calls.append(kwargs)
        if self.unavailable:
            raise BotoCoreError()
        if self.deleted:
            return {"Versions": [], "DeleteMarkers": [], "IsTruncated": False}
        return {
            "Versions": [{"Key": kwargs["Prefix"], "VersionId": "version-a"}],
            "DeleteMarkers": [],
            "IsTruncated": False,
        }

    def delete_objects(self, **kwargs: Any) -> dict[str, Any]:
        self.delete_calls.append(kwargs)
        self.deleted = True
        return {"Deleted": kwargs["Delete"]["Objects"]}


class _PagedRetentionS3Client(_RetentionS3Client):
    def __init__(self, pages: list[dict[str, Any]]) -> None:
        super().__init__()
        self._pages = iter(pages)

    def list_object_versions(self, **kwargs: Any) -> dict[str, Any]:
        self.list_calls.append(kwargs)
        return next(self._pages)


class _IncompleteDeleteS3Client(_PagedRetentionS3Client):
    def delete_objects(self, **kwargs: Any) -> dict[str, Any]:
        self.delete_calls.append(kwargs)
        return {"Deleted": []}


def _objects(client: _RetentionS3Client, now: datetime) -> S3EvidenceObjectStore:
    return S3EvidenceObjectStore(
        ObjectStoreConfig(
            bucket="wvpc-synthetic-evidence",
            region="us-east-1",
            kms_key_arn=KMS_ARN,
            endpoint_url="http://127.0.0.1:5000",
        ),
        client=cast(BaseClient, client),
        now=lambda: now,
    )


def _spec(evidence_id: str = EVIDENCE_A) -> StoredObjectSpec:
    return StoredObjectSpec(
        evidence_id=evidence_id,
        object_key=f"evidence/v1/{ORG}/{FAC}/{CAM}/{evidence_id}",
        media_type="video/mp4",
        expected_byte_size=1,
        expected_sha256_base64=base64.b64encode(hashlib.sha256(b"x").digest()).decode("ascii"),
    )


def _one_year_later(value: datetime) -> datetime:
    try:
        return value.replace(year=value.year + 1)
    except ValueError:
        return value.replace(year=value.year + 1, day=28)


def _manifest_values(
    evidence_id: str,
    *,
    created_at: datetime,
    state: EvidenceDeletionState = EvidenceDeletionState.RETAINED,
) -> dict[str, object]:
    object_retain_until = created_at + timedelta(days=30)
    metadata_retain_until = _one_year_later(created_at)
    values: dict[str, object] = {
        "evidence_id": evidence_id,
        "organization_id": ORG,
        "facility_id": FAC,
        "camera_id": CAM,
        "object_kind": "EVENT_CLIP",
        "object_key": f"evidence/v1/{ORG}/{FAC}/{CAM}/{evidence_id}",
        "media_type": "video/mp4",
        "expected_byte_size": 1,
        "expected_sha256": hashlib.sha256(b"x").hexdigest(),
        "verification_state": "VERIFIED",
        "object_version_id": "version-a",
        "verified_at": created_at,
        "object_retain_until": object_retain_until,
        "metadata_retain_until": metadata_retain_until,
        "deletion_state": state.value,
        "deletion_requested_at": None,
        "deleted_at": None,
        "created_at": created_at,
        "updated_at": created_at,
    }
    if state == EvidenceDeletionState.DELETED:
        values["deletion_requested_at"] = object_retain_until
        values["deleted_at"] = object_retain_until
    return values


@contextmanager
def _seed(database_url: str, *, now: datetime) -> Iterator[CloudRepositoryStore]:
    config = CloudDatabaseConfig(database_url=database_url)
    upgrade_database(config)
    engine = create_cloud_engine(config)
    try:
        with engine.begin() as connection:
            connection.execute(
                sa.insert(metadata.tables["organizations"]).values(
                    organization_id=ORG, display_name="Tenant"
                )
            )
            connection.execute(
                sa.insert(metadata.tables["facilities"]).values(
                    organization_id=ORG,
                    facility_id=FAC,
                    display_name="Facility",
                    time_zone="America/Toronto",
                )
            )
            connection.execute(
                sa.insert(metadata.tables["cameras"]).values(
                    organization_id=ORG,
                    facility_id=FAC,
                    camera_id=CAM,
                    display_name="Camera",
                    time_zone="America/Toronto",
                )
            )
            connection.execute(
                sa.insert(metadata.tables["retention_policies"]).values(organization_id=ORG)
            )
            connection.execute(
                sa.insert(metadata.tables["evidence_manifests"]),
                [
                    _manifest_values(EVIDENCE_A, created_at=now - timedelta(days=31)),
                    _manifest_values(
                        EVIDENCE_B,
                        created_at=now - timedelta(days=366),
                        state=EvidenceDeletionState.DELETED,
                    ),
                ],
            )
        yield CloudRepositoryStore(config)
    finally:
        engine.dispose()


def test_retention_deletes_only_the_exact_due_key_retries_failures_and_purges_due_metadata(
    isolated_cloud_database_url: str,
) -> None:
    now = datetime.now(UTC)
    client = _RetentionS3Client()
    with _seed(isolated_cloud_database_url, now=now) as store:
        service = EvidenceRetentionService(store, _objects(client, now), now=lambda: now)
        client.unavailable = True
        failed = service.run_once()
        assert failed.due_candidates == 1
        assert failed.deletion_confirmed == 0
        assert failed.deletion_failed == 1
        assert failed.metadata_purged == 1
        with store.retention_transaction() as connection:
            state = connection.scalar(
                sa.select(metadata.tables["evidence_manifests"].c.deletion_state).where(
                    metadata.tables["evidence_manifests"].c.evidence_id == EVIDENCE_A
                )
            )
            purged = connection.scalar(
                sa.select(metadata.tables["evidence_manifests"].c.evidence_id).where(
                    metadata.tables["evidence_manifests"].c.evidence_id == EVIDENCE_B
                )
            )
        assert state == EvidenceDeletionState.FAILED.value
        assert purged is None

        client.unavailable = False
        completed = service.run_once()
        assert completed.due_candidates == 1
        assert completed.deletion_confirmed == 1
        assert completed.deletion_failed == 0
        assert client.delete_calls[0]["Delete"]["Objects"] == [
            {
                "Key": f"evidence/v1/{ORG}/{FAC}/{CAM}/{EVIDENCE_A}",
                "VersionId": "version-a",
            }
        ]
        with store.retention_transaction() as connection:
            state = connection.scalar(
                sa.select(metadata.tables["evidence_manifests"].c.deletion_state).where(
                    metadata.tables["evidence_manifests"].c.evidence_id == EVIDENCE_A
                )
            )
        assert state == EvidenceDeletionState.DELETED.value


def test_retention_rejects_unbounded_batch_sizes(isolated_cloud_database_url: str) -> None:
    now = datetime.now(UTC)
    with _seed(isolated_cloud_database_url, now=now) as store:
        service = EvidenceRetentionService(
            store, _objects(_RetentionS3Client(), now), now=lambda: now
        )
        with pytest.raises(ValueError, match="batch size"):
            service.run_once(limit=201)


def test_retention_object_deletion_removes_every_exact_version_and_delete_marker() -> None:
    now = datetime.now(UTC)
    key = _spec().object_key
    client = _PagedRetentionS3Client(
        [
            {
                "Versions": [{"Key": key, "VersionId": "version-one"}],
                "DeleteMarkers": [{"Key": key, "VersionId": "marker-one"}],
                "IsTruncated": True,
                "NextKeyMarker": key,
                "NextVersionIdMarker": "marker-one",
            },
            {
                "Versions": [{"Key": key, "VersionId": "version-two"}],
                "DeleteMarkers": [],
                "IsTruncated": False,
            },
        ]
    )

    _objects(client, now).delete_all_versions(_spec())

    assert client.list_calls[1]["KeyMarker"] == key
    assert client.list_calls[1]["VersionIdMarker"] == "marker-one"
    assert [call["Delete"]["Objects"] for call in client.delete_calls] == [
        [{"Key": key, "VersionId": "version-one"}, {"Key": key, "VersionId": "marker-one"}],
        [{"Key": key, "VersionId": "version-two"}],
    ]


def test_retention_object_deletion_fails_closed_for_an_unexpected_key() -> None:
    now = datetime.now(UTC)
    client = _PagedRetentionS3Client(
        [
            {
                "Versions": [
                    {
                        "Key": _spec(EVIDENCE_B).object_key,
                        "VersionId": "unrelated-version",
                    }
                ],
                "DeleteMarkers": [],
                "IsTruncated": False,
            }
        ]
    )

    with pytest.raises(ObjectStorageUnavailable, match="invalid metadata"):
        _objects(client, now).delete_all_versions(_spec())

    assert client.delete_calls == []


def test_retention_object_deletion_requires_provider_confirmation() -> None:
    now = datetime.now(UTC)
    key = _spec().object_key
    client = _IncompleteDeleteS3Client(
        [
            {
                "Versions": [{"Key": key, "VersionId": "version-one"}],
                "DeleteMarkers": [],
                "IsTruncated": False,
            }
        ]
    )

    with pytest.raises(ObjectStorageUnavailable, match="unavailable"):
        _objects(client, now).delete_all_versions(_spec())
