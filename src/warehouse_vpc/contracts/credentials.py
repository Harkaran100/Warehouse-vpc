"""Reference-only camera credential metadata contracts for Phase 1."""

from __future__ import annotations

import base64
import binascii
from typing import Annotated, Literal

from pydantic import Field, field_validator, model_validator

from warehouse_vpc.contracts.identity import CameraId, CredentialId, MessageId
from warehouse_vpc.contracts.model import ContractModel
from warehouse_vpc.contracts.scope import AgentInstallationScope, FacilityScope
from warehouse_vpc.contracts.timestamps import UtcDateTime
from warehouse_vpc.contracts.trust import AuthenticatedAgentRequest


class CameraCredentialMetadata(ContractModel):
    """Safe credential metadata; no RTSP URI or plaintext secret is representable."""

    credential_id: CredentialId
    scope: FacilityScope
    camera_id: CameraId
    credential_version: int = Field(ge=1)
    username_hint: str = Field(min_length=1, max_length=64)
    rotated_at: UtcDateTime

    @field_validator("username_hint")
    @classmethod
    def _validate_hint(cls, value: str) -> str:
        if value != value.strip() or "\n" in value or "\r" in value:
            raise ValueError("username hint is invalid")
        return value


def _secret_payload(value: str) -> str:
    if type(value) is not str or not 1 <= len(value) <= 8_192:
        raise ValueError("credential delivery payload is invalid")
    try:
        decoded = base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("credential delivery payload is invalid") from exc
    if not decoded or base64.b64encode(decoded).decode("ascii") != value:
        raise ValueError("credential delivery payload is invalid")
    return value


type CredentialSecretPayload = Annotated[str, Field(min_length=1, max_length=8192)]


class CredentialDeliveryRequest(AuthenticatedAgentRequest):
    """One paired agent requests one credential by opaque ID and exact camera."""

    request_kind: Literal["credential_delivery"] = "credential_delivery"
    credential_id: CredentialId
    camera_id: CameraId


class CredentialLifecycleRequest(AuthenticatedAgentRequest):
    """Request the current safe lifecycle state for one locally held credential."""

    request_kind: Literal["credential_lifecycle"] = "credential_lifecycle"
    credential_id: CredentialId
    camera_id: CameraId


class CredentialLifecycleResponse(ContractModel):
    """No-secret paired-agent lifecycle instruction for one credential."""

    request_message_id: MessageId
    credential_id: CredentialId
    camera_id: CameraId
    scope: AgentInstallationScope
    status: Literal["ACTIVE", "REVOKED"]
    credential_version: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def _validate_status_version(self) -> CredentialLifecycleResponse:
        if (self.status == "ACTIVE") != (self.credential_version is not None):
            raise ValueError("credential lifecycle status/version is invalid")
        return self


class CredentialDeliveryResponse(ContractModel):
    """One version-pinned cloud response; its encoded secret never appears in repr."""

    request_message_id: MessageId
    credential_id: CredentialId
    credential_version: int = Field(ge=1)
    camera_id: CameraId
    scope: AgentInstallationScope
    secret_payload: CredentialSecretPayload = Field(repr=False)

    @field_validator("secret_payload")
    @classmethod
    def _validate_payload(cls, value: str) -> str:
        return _secret_payload(value)

    def secret_bytes(self) -> bytes:
        return base64.b64decode(self.secret_payload, validate=True)


__all__ = [
    "CameraCredentialMetadata",
    "CredentialDeliveryRequest",
    "CredentialDeliveryResponse",
    "CredentialLifecycleRequest",
    "CredentialLifecycleResponse",
]
