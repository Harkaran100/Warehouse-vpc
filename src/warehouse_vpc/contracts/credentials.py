"""Reference-only camera credential metadata contracts for Phase 1."""

from __future__ import annotations

from pydantic import Field, field_validator

from warehouse_vpc.contracts.identity import CameraId, CredentialId
from warehouse_vpc.contracts.model import ContractModel
from warehouse_vpc.contracts.scope import FacilityScope
from warehouse_vpc.contracts.timestamps import UtcDateTime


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


__all__ = ["CameraCredentialMetadata"]
