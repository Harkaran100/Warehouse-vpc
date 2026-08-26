"""Narrow S3 adapter for encrypted, version-specific Phase 1 evidence objects."""

from __future__ import annotations

import base64
import binascii
import ipaddress
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from types import MappingProxyType
from typing import Any
from urllib.parse import urlsplit

import boto3  # type: ignore[import-untyped]
from botocore.client import BaseClient  # type: ignore[import-untyped]
from botocore.config import Config  # type: ignore[import-untyped]
from botocore.exceptions import BotoCoreError, ClientError  # type: ignore[import-untyped]

DEFAULT_PRESIGN_TTL_SECONDS = 300
MIN_PRESIGN_TTL_SECONDS = 60
MAX_PRESIGN_TTL_SECONDS = 900
MAX_EVENT_CLIP_BYTES = 250 * 1024 * 1024
MAX_SETUP_SNAPSHOT_BYTES = 20 * 1024 * 1024
_BUCKET_PATTERN = re.compile(r"^(?![0-9]+(?:\.[0-9]+){3}$)[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$")
_REGION_PATTERN = re.compile(r"^[a-z]{2}(?:-gov)?-[a-z]+-[1-9][0-9]*$")
_KMS_ARN_PATTERN = re.compile(
    r"^arn:(aws|aws-us-gov|aws-cn):kms:([a-z0-9-]+):[0-9]{12}:key/[A-Za-z0-9-]{1,128}$"
)
_OBJECT_KEY_PATTERN = re.compile(
    r"^evidence/v1/(org_[0-9a-f]{32})/(fac_[0-9a-f]{32})/"
    r"(cam_[0-9a-f]{32})/(evd_[0-9a-f]{32})$"
)
_EVIDENCE_ID_PATTERN = re.compile(r"^evd_[0-9a-f]{32}$")


class ObjectStorageConfigurationError(ValueError):
    """The object-store boundary was configured unsafely or inconsistently."""


class ObjectStorageError(RuntimeError):
    """Base class for bounded object-storage failures without provider detail."""


class ObjectStorageNotFoundError(ObjectStorageError):
    """The requested exact object version does not exist."""


class ObjectStorageUnavailable(ObjectStorageError):
    """The object store could not complete the requested operation."""


@dataclass(frozen=True, slots=True)
class ObjectStoreConfig:
    bucket: str
    region: str
    kms_key_arn: str
    endpoint_url: str | None = None
    presign_ttl_seconds: int = DEFAULT_PRESIGN_TTL_SECONDS

    def __post_init__(self) -> None:
        if type(self.bucket) is not str or _BUCKET_PATTERN.fullmatch(self.bucket) is None:
            raise ObjectStorageConfigurationError("object bucket name is invalid")
        if ".." in self.bucket or ".-" in self.bucket or "-." in self.bucket:
            raise ObjectStorageConfigurationError("object bucket name is invalid")
        if type(self.region) is not str or _REGION_PATTERN.fullmatch(self.region) is None:
            raise ObjectStorageConfigurationError("AWS region is invalid")
        kms_match = (
            _KMS_ARN_PATTERN.fullmatch(self.kms_key_arn) if type(self.kms_key_arn) is str else None
        )
        expected_partition = (
            "aws-cn"
            if self.region.startswith("cn-")
            else "aws-us-gov"
            if self.region.startswith("us-gov-")
            else "aws"
        )
        if (
            kms_match is None
            or kms_match.group(1) != expected_partition
            or kms_match.group(2) != self.region
        ):
            raise ObjectStorageConfigurationError("evidence KMS key ARN is invalid")
        if (
            type(self.presign_ttl_seconds) is not int
            or not MIN_PRESIGN_TTL_SECONDS <= self.presign_ttl_seconds <= MAX_PRESIGN_TTL_SECONDS
        ):
            raise ObjectStorageConfigurationError("presign TTL must be between 60 and 900 seconds")
        if self.endpoint_url is not None:
            _validate_local_endpoint(self.endpoint_url)


def _validate_local_endpoint(endpoint_url: str) -> None:
    if type(endpoint_url) is not str:
        raise ObjectStorageConfigurationError("custom object endpoint must be loopback HTTP")
    parsed = urlsplit(endpoint_url)
    try:
        port = parsed.port
    except ValueError:
        raise ObjectStorageConfigurationError(
            "custom object endpoint must be loopback HTTP"
        ) from None
    if (
        parsed.scheme != "http"
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or parsed.path not in ("", "/")
        or parsed.hostname is None
        or port is None
    ):
        raise ObjectStorageConfigurationError("custom object endpoint must be loopback HTTP")
    try:
        loopback = ipaddress.ip_address(parsed.hostname).is_loopback
    except ValueError:
        loopback = False
    if not loopback:
        raise ObjectStorageConfigurationError("custom object endpoint must be loopback HTTP")


@dataclass(frozen=True, slots=True)
class StoredObjectSpec:
    evidence_id: str
    object_key: str
    media_type: str
    expected_byte_size: int
    expected_sha256_base64: str

    def __post_init__(self) -> None:
        if (
            type(self.evidence_id) is not str
            or _EVIDENCE_ID_PATTERN.fullmatch(self.evidence_id) is None
        ):
            raise ValueError("stored evidence identity is invalid")
        key_match = (
            _OBJECT_KEY_PATTERN.fullmatch(self.object_key) if type(self.object_key) is str else None
        )
        if key_match is None or key_match.group(4) != self.evidence_id:
            raise ValueError("stored evidence object key is invalid")
        if type(self.expected_byte_size) is not int:
            raise TypeError("stored evidence byte size must be an integer")
        maximum = {
            "video/mp4": MAX_EVENT_CLIP_BYTES,
            "image/jpeg": MAX_SETUP_SNAPSHOT_BYTES,
            "image/png": MAX_SETUP_SNAPSHOT_BYTES,
        }.get(self.media_type)
        if maximum is None or not 1 <= self.expected_byte_size <= maximum:
            raise ValueError("stored evidence media type or byte size is invalid")
        if type(self.expected_sha256_base64) is not str:
            raise TypeError("stored evidence checksum must be a string")
        try:
            digest = base64.b64decode(self.expected_sha256_base64, validate=True)
        except (ValueError, binascii.Error):
            raise ValueError("stored evidence checksum is invalid") from None
        if (
            len(digest) != 32
            or base64.b64encode(digest).decode("ascii") != self.expected_sha256_base64
        ):
            raise ValueError("stored evidence checksum is invalid")


@dataclass(frozen=True, slots=True)
class PresignedObjectGrant:
    evidence_id: str
    operation: str
    object_key: str
    expires_at: datetime
    required_headers: MappingProxyType[str, str]
    url: str = field(repr=False)

    def __post_init__(self) -> None:
        if self.operation not in {"PUT", "GET"}:
            raise ValueError("presigned operation is invalid")
        if self.expires_at.tzinfo is None or self.expires_at.utcoffset() is None:
            raise ValueError("presigned expiry must be timezone-aware")
        if type(self.url) is not str or not self.url:
            raise ValueError("presigned URL is required")


@dataclass(frozen=True, slots=True)
class StoredObjectMetadata:
    version_id: str
    content_length: int
    content_type: str
    checksum_sha256_base64: str | None
    metadata: MappingProxyType[str, str]
    server_side_encryption: str | None
    kms_key_id: str | None


def create_s3_client(config: ObjectStoreConfig) -> BaseClient:
    """Create one SigV4/path-safe client; custom endpoints are loopback-only test seams."""

    client_config = Config(
        signature_version="s3v4",
        s3={"addressing_style": "path" if config.endpoint_url is not None else "virtual"},
    )
    return boto3.session.Session(region_name=config.region).client(
        "s3",
        endpoint_url=config.endpoint_url,
        use_ssl=config.endpoint_url is None,
        config=client_config,
    )


class S3EvidenceObjectStore:
    """Generate scoped grants and inspect exact immutable S3 versions."""

    def __init__(
        self,
        config: ObjectStoreConfig,
        *,
        client: BaseClient | None = None,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._config = config
        self._client = client or create_s3_client(config)
        self._now = now or (lambda: datetime.now(UTC))

    @property
    def kms_key_arn(self) -> str:
        return self._config.kms_key_arn

    def presign_upload(self, spec: StoredObjectSpec) -> PresignedObjectGrant:
        metadata = {
            "evidence-id": spec.evidence_id,
            "expected-byte-size": str(spec.expected_byte_size),
            "sha256": spec.expected_sha256_base64,
        }
        headers = MappingProxyType(
            {
                "Content-Length": str(spec.expected_byte_size),
                "Content-Type": spec.media_type,
                "x-amz-checksum-sha256": spec.expected_sha256_base64,
                "x-amz-meta-evidence-id": spec.evidence_id,
                "x-amz-meta-expected-byte-size": str(spec.expected_byte_size),
                "x-amz-meta-sha256": spec.expected_sha256_base64,
                "x-amz-server-side-encryption": "aws:kms",
                "x-amz-server-side-encryption-aws-kms-key-id": self._config.kms_key_arn,
            }
        )
        params: dict[str, Any] = {
            "Bucket": self._config.bucket,
            "Key": spec.object_key,
            "ChecksumSHA256": spec.expected_sha256_base64,
            "ContentLength": spec.expected_byte_size,
            "ContentType": spec.media_type,
            "Metadata": metadata,
            "ServerSideEncryption": "aws:kms",
            "SSEKMSKeyId": self._config.kms_key_arn,
        }
        return self._presign(
            spec=spec,
            operation="PUT",
            client_method="put_object",
            params=params,
            required_headers=headers,
        )

    def presign_download(
        self,
        spec: StoredObjectSpec,
        *,
        version_id: str,
    ) -> PresignedObjectGrant:
        return self._presign(
            spec=spec,
            operation="GET",
            client_method="get_object",
            params={
                "Bucket": self._config.bucket,
                "Key": spec.object_key,
                "VersionId": version_id,
                "ResponseContentType": spec.media_type,
            },
            required_headers=MappingProxyType({}),
        )

    def inspect_version(self, spec: StoredObjectSpec, version_id: str) -> StoredObjectMetadata:
        try:
            response = self._client.head_object(
                Bucket=self._config.bucket,
                Key=spec.object_key,
                VersionId=version_id,
                ChecksumMode="ENABLED",
            )
        except ClientError as error:
            status = error.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
            code = error.response.get("Error", {}).get("Code")
            if status == 404 or code in {"404", "NoSuchKey", "NoSuchVersion", "NotFound"}:
                raise ObjectStorageNotFoundError(
                    "The requested evidence object was not found."
                ) from None
            raise ObjectStorageUnavailable("Evidence object storage is unavailable.") from None
        except BotoCoreError:
            raise ObjectStorageUnavailable("Evidence object storage is unavailable.") from None

        metadata = response.get("Metadata")
        version = response.get("VersionId")
        content_length = response.get("ContentLength")
        content_type = response.get("ContentType")
        if (
            not isinstance(metadata, dict)
            or type(version) is not str
            or not version
            or type(content_length) is not int
            or type(content_type) is not str
        ):
            raise ObjectStorageUnavailable("Evidence object storage returned invalid metadata.")
        safe_metadata = {
            str(key): str(value)
            for key, value in metadata.items()
            if isinstance(key, str) and isinstance(value, str)
        }
        return StoredObjectMetadata(
            version_id=version,
            content_length=content_length,
            content_type=content_type,
            checksum_sha256_base64=(
                str(response["ChecksumSHA256"])
                if isinstance(response.get("ChecksumSHA256"), str)
                else None
            ),
            metadata=MappingProxyType(safe_metadata),
            server_side_encryption=(
                str(response["ServerSideEncryption"])
                if isinstance(response.get("ServerSideEncryption"), str)
                else None
            ),
            kms_key_id=(
                str(response["SSEKMSKeyId"])
                if isinstance(response.get("SSEKMSKeyId"), str)
                else None
            ),
        )

    def find_matching_version(self, spec: StoredObjectSpec) -> str | None:
        """Find the sole exact uploaded version after an ambiguous PUT response.

        Absence is authoritative only after every page for the validated exact
        key has been checked. Multiple matching immutable versions are treated
        as ambiguous instead of silently selecting one.
        """

        key_marker: str | None = None
        version_marker: str | None = None
        seen_markers: set[tuple[str | None, str | None]] = set()
        match: str | None = None
        while True:
            marker = (key_marker, version_marker)
            if marker in seen_markers:
                raise ObjectStorageUnavailable(
                    "Evidence object storage returned invalid metadata."
                )
            seen_markers.add(marker)
            params: dict[str, Any] = {
                "Bucket": self._config.bucket,
                "Prefix": spec.object_key,
            }
            if key_marker is not None:
                params["KeyMarker"] = key_marker
            if version_marker is not None:
                params["VersionIdMarker"] = version_marker
            try:
                response = self._client.list_object_versions(**params)
            except (BotoCoreError, ClientError):
                raise ObjectStorageUnavailable(
                    "Evidence object storage is unavailable."
                ) from None
            versions = response.get("Versions", []) if isinstance(response, dict) else None
            if not isinstance(versions, list):
                raise ObjectStorageUnavailable(
                    "Evidence object storage returned invalid metadata."
                )
            for entry in versions:
                if not isinstance(entry, dict):
                    raise ObjectStorageUnavailable(
                        "Evidence object storage returned invalid metadata."
                    )
                key = entry.get("Key")
                version_id = entry.get("VersionId")
                if not isinstance(key, str):
                    raise ObjectStorageUnavailable(
                        "Evidence object storage returned invalid metadata."
                    )
                # S3 Prefix matching can include a neighboring key whose name
                # begins with this exact opaque key. It is not evidence for or
                # against the requested upload and must never be inspected as
                # though it were the requested immutable object.
                if key != spec.object_key:
                    continue
                if not isinstance(version_id, str) or not version_id:
                    raise ObjectStorageUnavailable(
                        "Evidence object storage returned invalid metadata."
                    )
                metadata = self.inspect_version(spec, version_id)
                if self._matches_spec(spec, metadata):
                    if match is not None and match != version_id:
                        raise ObjectStorageUnavailable(
                            "Evidence object storage contains ambiguous versions."
                        )
                    match = version_id
            if response.get("IsTruncated") is False:
                return match
            if response.get("IsTruncated") is not True:
                raise ObjectStorageUnavailable(
                    "Evidence object storage returned invalid metadata."
                )
            next_key = response.get("NextKeyMarker")
            next_version = response.get("NextVersionIdMarker")
            if (
                not isinstance(next_key, str)
                or not next_key
                or not isinstance(next_version, str)
                or not next_version
            ):
                raise ObjectStorageUnavailable(
                    "Evidence object storage returned invalid metadata."
                )
            key_marker = next_key
            version_marker = next_version

    def _matches_spec(
        self, spec: StoredObjectSpec, metadata: StoredObjectMetadata
    ) -> bool:
        return (
            metadata.content_length == spec.expected_byte_size
            and metadata.content_type == spec.media_type
            and metadata.checksum_sha256_base64 == spec.expected_sha256_base64
            and dict(metadata.metadata)
            == {
                "evidence-id": spec.evidence_id,
                "expected-byte-size": str(spec.expected_byte_size),
                "sha256": spec.expected_sha256_base64,
            }
            and metadata.server_side_encryption == "aws:kms"
            and metadata.kms_key_id == self._config.kms_key_arn
        )

    def delete_all_versions(self, spec: StoredObjectSpec) -> None:
        """Delete only versions and delete markers for one validated evidence key."""

        key_marker: str | None = None
        version_marker: str | None = None
        seen_markers: set[tuple[str | None, str | None]] = set()
        while True:
            marker = (key_marker, version_marker)
            if marker in seen_markers:
                raise ObjectStorageUnavailable("Evidence object storage returned invalid metadata.")
            seen_markers.add(marker)
            params: dict[str, Any] = {"Bucket": self._config.bucket, "Prefix": spec.object_key}
            if key_marker is not None:
                params["KeyMarker"] = key_marker
            if version_marker is not None:
                params["VersionIdMarker"] = version_marker
            try:
                response = self._client.list_object_versions(**params)
            except (BotoCoreError, ClientError):
                raise ObjectStorageUnavailable("Evidence object storage is unavailable.") from None
            if not isinstance(response, dict):
                raise ObjectStorageUnavailable("Evidence object storage returned invalid metadata.")
            versions: list[dict[str, str]] = []
            for response_field in ("Versions", "DeleteMarkers"):
                entries = response.get(response_field, [])
                if not isinstance(entries, list):
                    raise ObjectStorageUnavailable(
                        "Evidence object storage returned invalid metadata."
                    )
                for entry in entries:
                    if not isinstance(entry, dict):
                        raise ObjectStorageUnavailable(
                            "Evidence object storage returned invalid metadata."
                        )
                    key = entry.get("Key")
                    version_id = entry.get("VersionId")
                    if key != spec.object_key or not isinstance(version_id, str) or not version_id:
                        raise ObjectStorageUnavailable(
                            "Evidence object storage returned invalid metadata."
                        )
                    versions.append({"Key": spec.object_key, "VersionId": version_id})
            if versions:
                try:
                    deleted = self._client.delete_objects(
                        Bucket=self._config.bucket,
                        Delete={"Objects": versions, "Quiet": True},
                    )
                except (BotoCoreError, ClientError):
                    raise ObjectStorageUnavailable(
                        "Evidence object storage is unavailable."
                    ) from None
                confirmed = deleted.get("Deleted") if isinstance(deleted, dict) else None
                if (
                    not isinstance(deleted, dict)
                    or deleted.get("Errors")
                    or not isinstance(confirmed, list)
                    or {
                        (entry.get("Key"), entry.get("VersionId"))
                        for entry in confirmed
                        if isinstance(entry, dict)
                    }
                    != {(entry["Key"], entry["VersionId"]) for entry in versions}
                ):
                    raise ObjectStorageUnavailable("Evidence object storage is unavailable.")
            if response.get("IsTruncated") is False:
                return
            if response.get("IsTruncated") is not True:
                raise ObjectStorageUnavailable("Evidence object storage returned invalid metadata.")
            next_key = response.get("NextKeyMarker")
            next_version = response.get("NextVersionIdMarker")
            if (
                not isinstance(next_key, str)
                or not next_key
                or not isinstance(next_version, str)
                or not next_version
            ):
                raise ObjectStorageUnavailable("Evidence object storage returned invalid metadata.")
            key_marker = next_key
            version_marker = next_version

    def _presign(
        self,
        *,
        spec: StoredObjectSpec,
        operation: str,
        client_method: str,
        params: dict[str, Any],
        required_headers: MappingProxyType[str, str],
    ) -> PresignedObjectGrant:
        try:
            url = self._client.generate_presigned_url(
                client_method,
                Params=params,
                ExpiresIn=self._config.presign_ttl_seconds,
                HttpMethod=operation,
            )
        except (BotoCoreError, ClientError, ValueError, TypeError):
            raise ObjectStorageUnavailable("Evidence object storage is unavailable.") from None
        now = self._aware_now()
        return PresignedObjectGrant(
            evidence_id=spec.evidence_id,
            operation=operation,
            object_key=spec.object_key,
            expires_at=now + timedelta(seconds=self._config.presign_ttl_seconds),
            required_headers=required_headers,
            url=url,
        )

    def _aware_now(self) -> datetime:
        value = self._now()
        if value.tzinfo is None or value.utcoffset() is None:
            raise RuntimeError("object-store clock must be timezone-aware")
        return value.astimezone(UTC)


__all__ = [
    "DEFAULT_PRESIGN_TTL_SECONDS",
    "MAX_EVENT_CLIP_BYTES",
    "MAX_PRESIGN_TTL_SECONDS",
    "MAX_SETUP_SNAPSHOT_BYTES",
    "MIN_PRESIGN_TTL_SECONDS",
    "ObjectStorageConfigurationError",
    "ObjectStorageError",
    "ObjectStorageNotFoundError",
    "ObjectStorageUnavailable",
    "ObjectStoreConfig",
    "PresignedObjectGrant",
    "S3EvidenceObjectStore",
    "StoredObjectMetadata",
    "StoredObjectSpec",
    "create_s3_client",
]
