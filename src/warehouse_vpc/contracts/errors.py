"""Bounded, allowlisted errors safe to return across trust boundaries."""

from __future__ import annotations

import re
from enum import StrEnum
from typing import Annotated, Any

from pydantic import AfterValidator, Field, StringConstraints, model_validator

from warehouse_vpc.contracts.identity import CorrelationId
from warehouse_vpc.contracts.model import ContractModel


class ErrorCode(StrEnum):
    INVALID_REQUEST = "INVALID_REQUEST"
    PAYLOAD_TOO_LARGE = "PAYLOAD_TOO_LARGE"
    UNSUPPORTED_SCHEMA = "UNSUPPORTED_SCHEMA"
    UNSUPPORTED_CAPABILITY = "UNSUPPORTED_CAPABILITY"
    UNAUTHORIZED = "UNAUTHORIZED"
    FORBIDDEN = "FORBIDDEN"
    NOT_FOUND = "NOT_FOUND"
    CONFLICT = "CONFLICT"
    INTEGRITY_CONFLICT = "INTEGRITY_CONFLICT"
    REPLAY_DETECTED = "REPLAY_DETECTED"
    REQUEST_EXPIRED = "REQUEST_EXPIRED"
    RATE_LIMITED = "RATE_LIMITED"
    SERVICE_UNAVAILABLE = "SERVICE_UNAVAILABLE"
    INTERNAL_ERROR = "INTERNAL_ERROR"


class RetryDisposition(StrEnum):
    PERMANENT = "PERMANENT"
    RETRYABLE = "RETRYABLE"


class FieldIssueCode(StrEnum):
    MISSING = "MISSING"
    INVALID = "INVALID"
    OUT_OF_RANGE = "OUT_OF_RANGE"
    UNSUPPORTED = "UNSUPPORTED"


_PUBLIC_MESSAGE: dict[ErrorCode, str] = {
    ErrorCode.INVALID_REQUEST: "The request is invalid.",
    ErrorCode.PAYLOAD_TOO_LARGE: "The request exceeds the allowed size.",
    ErrorCode.UNSUPPORTED_SCHEMA: "The contract version is not supported.",
    ErrorCode.UNSUPPORTED_CAPABILITY: "The requested capability is not supported.",
    ErrorCode.UNAUTHORIZED: "Authentication is required.",
    ErrorCode.FORBIDDEN: "The operation is not permitted.",
    ErrorCode.NOT_FOUND: "The requested resource was not found.",
    ErrorCode.CONFLICT: "The operation conflicts with the current state.",
    ErrorCode.INTEGRITY_CONFLICT: "The operation failed an integrity check.",
    ErrorCode.REPLAY_DETECTED: "The request was rejected by replay protection.",
    ErrorCode.REQUEST_EXPIRED: "The request is outside the accepted time window.",
    ErrorCode.RATE_LIMITED: "The service is temporarily rate limited.",
    ErrorCode.SERVICE_UNAVAILABLE: "The service is temporarily unavailable.",
    ErrorCode.INTERNAL_ERROR: "The operation could not be completed.",
}
_DISPOSITION: dict[ErrorCode, RetryDisposition] = {
    ErrorCode.INVALID_REQUEST: RetryDisposition.PERMANENT,
    ErrorCode.PAYLOAD_TOO_LARGE: RetryDisposition.PERMANENT,
    ErrorCode.UNSUPPORTED_SCHEMA: RetryDisposition.PERMANENT,
    ErrorCode.UNSUPPORTED_CAPABILITY: RetryDisposition.PERMANENT,
    ErrorCode.UNAUTHORIZED: RetryDisposition.PERMANENT,
    ErrorCode.FORBIDDEN: RetryDisposition.PERMANENT,
    ErrorCode.NOT_FOUND: RetryDisposition.PERMANENT,
    ErrorCode.CONFLICT: RetryDisposition.PERMANENT,
    ErrorCode.INTEGRITY_CONFLICT: RetryDisposition.PERMANENT,
    ErrorCode.REPLAY_DETECTED: RetryDisposition.PERMANENT,
    ErrorCode.REQUEST_EXPIRED: RetryDisposition.RETRYABLE,
    ErrorCode.RATE_LIMITED: RetryDisposition.RETRYABLE,
    ErrorCode.SERVICE_UNAVAILABLE: RetryDisposition.RETRYABLE,
    ErrorCode.INTERNAL_ERROR: RetryDisposition.RETRYABLE,
}
_FIELD_PATH = re.compile(r"^[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*|\[[0-9]{1,4}\])*$")


def _field_path(value: str) -> str:
    if len(value) > 160 or _FIELD_PATH.fullmatch(value) is None:
        raise ValueError("field path must be a bounded schema path")
    return value


type FieldPath = Annotated[
    str,
    StringConstraints(strict=True, max_length=160, pattern=_FIELD_PATH),
    AfterValidator(_field_path),
]


class FieldIssue(ContractModel):
    """One safe validation location without rejected values or exception text."""

    path: FieldPath
    code: FieldIssueCode


class SafeContractError(ContractModel):
    """Public error whose message and retry behavior are fixed by its code."""

    code: ErrorCode
    message: str
    correlation_id: CorrelationId
    retry_disposition: RetryDisposition
    issues: tuple[FieldIssue, ...] = Field(default=(), max_length=16)

    @model_validator(mode="before")
    @classmethod
    def _supply_and_lock_public_fields(cls, value: Any) -> Any:
        if not isinstance(value, dict):
            return value
        normalized = dict(value)
        if "code" not in normalized:
            return normalized
        try:
            code = ErrorCode(normalized["code"])
        except (TypeError, ValueError):
            raise ValueError("error code must be allowlisted") from None
        expected_message = _PUBLIC_MESSAGE[code]
        expected_disposition = _DISPOSITION[code]
        supplied_message = normalized.get("message", expected_message)
        supplied_disposition = normalized.get("retry_disposition", expected_disposition)
        if supplied_message != expected_message:
            raise ValueError("error message must be the allowlisted message for its code")
        try:
            normalized_disposition = RetryDisposition(supplied_disposition)
        except (TypeError, ValueError):
            raise ValueError("retry disposition must match the error code") from None
        if normalized_disposition is not expected_disposition:
            raise ValueError("retry disposition must match the error code")
        normalized["message"] = expected_message
        normalized["retry_disposition"] = expected_disposition
        return normalized

    @classmethod
    def create(
        cls,
        code: ErrorCode,
        correlation_id: str,
        *,
        issues: tuple[FieldIssue, ...] = (),
    ) -> SafeContractError:
        """Build an error without accepting arbitrary public text."""

        return cls(
            code=code,
            message=_PUBLIC_MESSAGE[code],
            correlation_id=correlation_id,
            retry_disposition=_DISPOSITION[code],
            issues=issues,
        )
