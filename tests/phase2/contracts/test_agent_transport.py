"""P2-028 transport framing and object-grant integrity tests."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import cast

import pytest
from pydantic import ValidationError

from warehouse_vpc.contracts.agent_transport import (
    AgentTransportResponse,
    AgentUploadGrant,
)

_EVIDENCE = "evd_" + "a" * 32
_OBJECT_KEY = (
    "evidence/v1/org_"
    + "b" * 32
    + "/fac_"
    + "c" * 32
    + "/cam_"
    + "d" * 32
    + f"/{_EVIDENCE}"
)
_CHECKSUM = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="


def _grant() -> dict[str, object]:
    return {
        "evidence_id": _EVIDENCE,
        "operation": "PUT",
        "object_key": _OBJECT_KEY,
        "expires_at": datetime.now(UTC) + timedelta(minutes=5),
        "required_headers": {
            "Content-Length": "123",
            "Content-Type": "image/jpeg",
            "x-amz-checksum-sha256": _CHECKSUM,
            "x-amz-meta-evidence-id": _EVIDENCE,
            "x-amz-meta-expected-byte-size": "123",
            "x-amz-meta-sha256": _CHECKSUM,
            "x-amz-server-side-encryption": "aws:kms",
            "x-amz-server-side-encryption-aws-kms-key-id": (
                "arn:aws:kms:us-east-1:123456789012:key/"
                "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
            ),
        },
        "url": (
            "https:"
            f"//evidence.s3.us-east-1.amazonaws.com/{_OBJECT_KEY}?X-Amz-Signature=test"
        ),
    }


def test_upload_grant_accepts_only_exact_aws_object_and_headers() -> None:
    grant = AgentUploadGrant.model_validate(_grant())

    assert grant.object_key == _OBJECT_KEY
    assert "X-Amz-Signature" not in repr(grant)
    assert "x-amz-server-side-encryption-aws-kms-key-id" not in repr(grant)


def test_upload_grant_accepts_regional_dualstack_s3_url() -> None:
    raw = _grant()
    raw["url"] = (
        "https:"
        f"//evidence.s3.dualstack.us-east-1.amazonaws.com/{_OBJECT_KEY}"
        "?X-Amz-Signature=test"
    )

    grant = AgentUploadGrant.model_validate(raw)

    assert grant.object_key == _OBJECT_KEY


@pytest.mark.parametrize(
    ("field", "replacement"),
    (
        ("url", "https:" + "//example.test/evidence?signature=test"),
        (
            "url",
            "https:"
            + "//evidence.s3.us-east-1.amazonaws.com/evidence/v1/wrong?signature=test",
        ),
        (
            "url",
            "https:" + f"//not-s3.amazonaws.com/{_OBJECT_KEY}?signature=test",
        ),
        (
            "url",
            (
                "https:"
                f"//evidence.s3.dualstack.amazonaws.com/{_OBJECT_KEY}?signature=test"
            ),
        ),
    ),
)
def test_upload_grant_rejects_non_aws_or_substituted_url(
    field: str, replacement: str
) -> None:
    raw = _grant()
    raw[field] = replacement

    with pytest.raises(ValidationError):
        AgentUploadGrant.model_validate(raw)


def test_transport_response_rejects_conflicting_success_shapes() -> None:
    with pytest.raises(ValidationError, match="sole successful result"):
        AgentTransportResponse(
            request_message_id="msg_" + "f" * 32,
            status="SUCCEEDED",
            envelope={},
            object_version_id="synthetic-version",
        )


def test_upload_grant_rejects_header_substitution() -> None:
    raw = _grant()
    headers = dict(cast(dict[str, str], raw["required_headers"]))
    headers["x-amz-meta-evidence-id"] = "evd_" + "e" * 32
    raw["required_headers"] = headers

    with pytest.raises(ValidationError):
        AgentUploadGrant.model_validate(raw)
