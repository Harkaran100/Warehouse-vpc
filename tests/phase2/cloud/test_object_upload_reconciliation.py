"""Exact object-version reconciliation after an ambiguous edge PUT."""

from __future__ import annotations

import base64
import hashlib
from typing import Any, cast

import pytest
from botocore.client import BaseClient  # type: ignore[import-untyped]

from warehouse_vpc.cloud.object_store import (
    ObjectStorageUnavailable,
    ObjectStoreConfig,
    S3EvidenceObjectStore,
    StoredObjectSpec,
)

_EVIDENCE = "evd_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
_KEY = (
    "evidence/v1/org_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/"
    "fac_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/"
    "cam_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/"
    f"{_EVIDENCE}"
)
_KMS = "arn:aws:kms:us-east-1:123456789012:key/aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
_CONTENT = b"synthetic-reconciliation-content"
_CHECKSUM = base64.b64encode(hashlib.sha256(_CONTENT).digest()).decode("ascii")


class _S3Client:
    def __init__(
        self,
        pages: list[dict[str, Any]],
        *,
        matching_versions: set[str],
    ) -> None:
        self._pages = pages
        self._matching_versions = matching_versions
        self.list_calls: list[dict[str, Any]] = []
        self.head_calls: list[dict[str, Any]] = []

    def list_object_versions(self, **kwargs: Any) -> dict[str, Any]:
        self.list_calls.append(kwargs)
        return self._pages[len(self.list_calls) - 1]

    def head_object(self, **kwargs: Any) -> dict[str, Any]:
        self.head_calls.append(kwargs)
        version_id = str(kwargs["VersionId"])
        matches = version_id in self._matching_versions
        return {
            "VersionId": version_id,
            "ContentLength": len(_CONTENT) if matches else len(_CONTENT) + 1,
            "ContentType": "video/mp4",
            "ChecksumSHA256": _CHECKSUM,
            "Metadata": {
                "evidence-id": _EVIDENCE,
                "expected-byte-size": str(len(_CONTENT)),
                "sha256": _CHECKSUM,
            },
            "ServerSideEncryption": "aws:kms",
            "SSEKMSKeyId": _KMS,
        }


def _spec() -> StoredObjectSpec:
    return StoredObjectSpec(
        evidence_id=_EVIDENCE,
        object_key=_KEY,
        media_type="video/mp4",
        expected_byte_size=len(_CONTENT),
        expected_sha256_base64=_CHECKSUM,
    )


def _objects(client: _S3Client) -> S3EvidenceObjectStore:
    return S3EvidenceObjectStore(
        ObjectStoreConfig(
            bucket="warehouse-vpc-synthetic-evidence",
            region="us-east-1",
            kms_key_arn=_KMS,
        ),
        client=cast(BaseClient, client),
    )


def test_reconciliation_scans_all_pages_and_ignores_neighboring_prefix_keys() -> None:
    client = _S3Client(
        [
            {
                "Versions": [{"Key": f"{_KEY}-neighbor", "VersionId": "neighbor"}],
                "IsTruncated": True,
                "NextKeyMarker": _KEY,
                "NextVersionIdMarker": "page-one",
            },
            {
                "Versions": [{"Key": _KEY, "VersionId": "exact-version"}],
                "IsTruncated": False,
            },
        ],
        matching_versions={"exact-version"},
    )

    assert _objects(client).find_matching_version(_spec()) == "exact-version"
    assert [call["VersionId"] for call in client.head_calls] == ["exact-version"]
    assert client.list_calls[1]["KeyMarker"] == _KEY
    assert client.list_calls[1]["VersionIdMarker"] == "page-one"


def test_reconciliation_returns_absence_only_after_the_complete_listing() -> None:
    client = _S3Client(
        [{"Versions": [], "IsTruncated": False}], matching_versions=set()
    )

    assert _objects(client).find_matching_version(_spec()) is None
    assert client.head_calls == []


def test_reconciliation_rejects_multiple_exact_matching_immutable_versions() -> None:
    client = _S3Client(
        [
            {
                "Versions": [
                    {"Key": _KEY, "VersionId": "version-one"},
                    {"Key": _KEY, "VersionId": "version-two"},
                ],
                "IsTruncated": False,
            }
        ],
        matching_versions={"version-one", "version-two"},
    )

    with pytest.raises(ObjectStorageUnavailable, match="ambiguous versions"):
        _objects(client).find_matching_version(_spec())
