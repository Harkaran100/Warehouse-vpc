"""Provider-neutral request/reply framing for the paired AWS IoT channel.

The trust catalogue continues to own every feature envelope.  These models add
only the broker correlation needed to carry an envelope through AWS IoT Rule
ingress and return a result on the installation's exact response topic.  They
must never carry camera credentials or continuous media bytes.
"""

from __future__ import annotations

import base64
import binascii
import re
from typing import Literal, cast
from urllib.parse import unquote, urlsplit

from pydantic import Field, field_validator, model_validator

from warehouse_vpc.contracts.canonical import JsonValue
from warehouse_vpc.contracts.errors import SafeContractError
from warehouse_vpc.contracts.identity import EvidenceId, MessageId
from warehouse_vpc.contracts.model import ContractModel
from warehouse_vpc.contracts.timestamps import UtcDateTime

_KMS_KEY = re.compile(
    r"^arn:aws:kms:[a-z0-9-]+:[0-9]{12}:key/[A-Za-z0-9-]{1,128}$"
)
_AWS_REGION = r"[a-z]{2}(?:-gov)?-[a-z]+-[1-9][0-9]*"
_S3_HOST = re.compile(
    rf"^[a-z0-9][a-z0-9.-]{{1,61}}[a-z0-9]\.s3"
    rf"(?:\.{_AWS_REGION}|\.dualstack\.{_AWS_REGION})?\.amazonaws\.com$"
)


class AgentTransportRequest(ContractModel):
    """One exact feature envelope plus a tightly bounded transport action."""

    action: Literal["EXECUTE", "RECONCILE_EVIDENCE"] = "EXECUTE"
    envelope: dict[str, JsonValue]


class AgentUploadGrant(ContractModel):
    """Short-lived object grant returned only on an authenticated response topic."""

    evidence_id: EvidenceId
    operation: Literal["PUT"] = "PUT"
    object_key: str = Field(
        pattern=(
            r"^evidence/v1/org_[0-9a-f]{32}/fac_[0-9a-f]{32}/"
            r"cam_[0-9a-f]{32}/evd_[0-9a-f]{32}$"
        ),
        max_length=256,
    )
    expires_at: UtcDateTime
    required_headers: dict[str, str] = Field(max_length=16, repr=False)
    url: str = Field(min_length=1, max_length=8192, repr=False)

    @field_validator("url")
    @classmethod
    def _validate_url(cls, value: str) -> str:
        parsed = urlsplit(value)
        if (
            parsed.scheme != "https"
            or parsed.hostname is None
            or _S3_HOST.fullmatch(parsed.hostname) is None
            or parsed.username is not None
            or parsed.password is not None
            or parsed.port not in (None, 443)
            or not parsed.path.startswith("/evidence/v1/")
            or not parsed.query
            or parsed.fragment
        ):
            raise ValueError("upload grant URL is invalid")
        return value

    @model_validator(mode="after")
    def _validate_headers(self) -> AgentUploadGrant:
        expected_names = {
            "Content-Length",
            "Content-Type",
            "x-amz-checksum-sha256",
            "x-amz-meta-evidence-id",
            "x-amz-meta-expected-byte-size",
            "x-amz-meta-sha256",
            "x-amz-server-side-encryption",
            "x-amz-server-side-encryption-aws-kms-key-id",
        }
        if set(self.required_headers) != expected_names:
            raise ValueError("upload grant headers are invalid")
        for name, value in self.required_headers.items():
            if (
                not name
                or len(name) > 128
                or len(value) > 2048
                or "\r" in name
                or "\n" in name
                or "\r" in value
                or "\n" in value
            ):
                raise ValueError("upload grant headers are invalid")
        parsed = urlsplit(self.url)
        headers = self.required_headers
        checksum = headers["x-amz-checksum-sha256"]
        try:
            checksum_bytes = base64.b64decode(checksum, validate=True)
            byte_size = int(headers["Content-Length"])
        except (ValueError, binascii.Error):
            raise ValueError("upload grant headers are invalid") from None
        media_type = headers["Content-Type"]
        maximum = {
            "video/mp4": 250 * 1024 * 1024,
            "image/jpeg": 20 * 1024 * 1024,
            "image/png": 20 * 1024 * 1024,
        }.get(media_type)
        if (
            unquote(parsed.path).lstrip("/") != self.object_key
            or headers["x-amz-meta-evidence-id"] != self.evidence_id
            or headers["x-amz-meta-expected-byte-size"] != str(byte_size)
            or headers["x-amz-meta-sha256"] != checksum
            or len(checksum_bytes) != 32
            or maximum is None
            or not 1 <= byte_size <= maximum
            or headers["x-amz-server-side-encryption"] != "aws:kms"
            or _KMS_KEY.fullmatch(
                headers["x-amz-server-side-encryption-aws-kms-key-id"]
            )
            is None
        ):
            raise ValueError("upload grant headers are invalid")
        return self

    @property
    def url_string(self) -> str:
        return self.url


class AgentTransportResponse(ContractModel):
    """Correlated success/error reply with optional typed feature data."""

    request_message_id: MessageId
    status: Literal["SUCCEEDED", "FAILED"]
    envelope: dict[str, JsonValue] | None = None
    upload_grant: AgentUploadGrant | None = None
    object_version_id: str | None = Field(default=None, min_length=1, max_length=1024)
    error: SafeContractError | None = None

    @model_validator(mode="after")
    def _validate_result_shape(self) -> AgentTransportResponse:
        if self.status == "FAILED":
            if (
                self.error is None
                or self.envelope is not None
                or self.upload_grant is not None
                or self.object_version_id is not None
            ):
                raise ValueError("failed transport result must contain only a safe error")
        elif self.error is not None:
            raise ValueError("successful transport result cannot contain an error")
        if self.object_version_id is not None and (
            self.envelope is not None or self.upload_grant is not None
        ):
            raise ValueError("an object version must be the sole successful result")
        if self.upload_grant is not None and self.envelope is None:
            raise ValueError("an upload grant requires its durable acknowledgement")
        return self

    def envelope_document(self) -> JsonValue | None:
        return cast(JsonValue | None, self.envelope)


__all__ = [
    "AgentTransportRequest",
    "AgentTransportResponse",
    "AgentUploadGrant",
]
