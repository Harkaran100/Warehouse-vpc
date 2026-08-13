"""Stable shared envelope for versioned edge/cloud messages."""

from __future__ import annotations

import re
from typing import Annotated, cast

from pydantic import AfterValidator, StringConstraints, model_validator

from warehouse_vpc.contracts.canonical import (
    MAX_ENVELOPE_BYTES,
    JsonValue,
    canonical_bytes,
    canonical_sha256,
    parse_json_strict,
    verify_canonical_sha256,
)
from warehouse_vpc.contracts.identity import (
    IdentityKind,
    MessageId,
    OperationId,
    OutboxItemId,
    new_identity,
)
from warehouse_vpc.contracts.model import ContractModel
from warehouse_vpc.contracts.scope import ContractScope
from warehouse_vpc.contracts.timestamps import UtcDateTime
from warehouse_vpc.contracts.versions import SchemaVersion

_CONTRACT_NAME = re.compile(r"^[a-z][a-z0-9]*(?:[._-][a-z0-9]+)*$")
_OPERATION_KIND = re.compile(r"^[a-z][a-z0-9]*(?:[._-][a-z0-9]+)*$")


def _bounded_token(value: str, *, label: str, pattern: re.Pattern[str], limit: int) -> str:
    if len(value) > limit or pattern.fullmatch(value) is None:
        raise ValueError(
            f"{label} must be a lowercase contract token no longer than {limit} characters"
        )
    return value


def _contract_name(value: str) -> str:
    return _bounded_token(value, label="contract_name", pattern=_CONTRACT_NAME, limit=96)


def _operation_kind(value: str) -> str:
    return _bounded_token(value, label="operation_kind", pattern=_OPERATION_KIND, limit=64)


def _sha256_digest(value: str) -> str:
    if len(value) != 64 or any(character not in "0123456789abcdef" for character in value):
        raise ValueError("payload_digest must be a lowercase SHA-256 digest")
    return value


type ContractName = Annotated[
    str,
    StringConstraints(strict=True, max_length=96, pattern=_CONTRACT_NAME),
    AfterValidator(_contract_name),
]
type OperationKind = Annotated[
    str,
    StringConstraints(strict=True, max_length=64, pattern=_OPERATION_KIND),
    AfterValidator(_operation_kind),
]
type Sha256Digest = Annotated[
    str,
    StringConstraints(strict=True, pattern=r"^[0-9a-f]{64}$"),
    AfterValidator(_sha256_digest),
]


class OperationReference(ContractModel):
    """Stable logical operation identity reused across transport retries."""

    kind: OperationKind
    identity: OperationId | OutboxItemId


class ContractEnvelope[PayloadT: ContractModel](ContractModel):
    """Provider-neutral metadata wrapped around one strictly typed payload."""

    contract_name: ContractName
    schema_version: SchemaVersion
    message_id: MessageId
    operation: OperationReference
    scope: ContractScope
    produced_at: UtcDateTime
    payload_digest: Sha256Digest
    payload: PayloadT

    def _verified_canonical_bytes(self) -> bytes:
        payload = cast(JsonValue, self.payload.model_dump(mode="json"))
        if not verify_canonical_sha256(payload, self.payload_digest):
            raise ValueError("payload_digest does not match the canonical payload")
        document = cast(JsonValue, self.model_dump(mode="json"))
        return canonical_bytes(document, max_bytes=MAX_ENVELOPE_BYTES)

    @model_validator(mode="after")
    def _verify_payload_and_size(self) -> ContractEnvelope[PayloadT]:
        self._verified_canonical_bytes()
        return self

    @classmethod
    def create(
        cls,
        *,
        contract_name: str,
        schema_version: int,
        operation: OperationReference,
        scope: ContractScope,
        payload: PayloadT,
        produced_at: UtcDateTime,
        message_id: str | None = None,
    ) -> ContractEnvelope[PayloadT]:
        """Create an envelope and bind its digest to the validated payload."""

        payload_value = cast(JsonValue, payload.model_dump(mode="json"))
        return cls(
            contract_name=contract_name,
            schema_version=schema_version,
            message_id=message_id or new_identity(IdentityKind.MESSAGE),
            operation=operation,
            scope=scope,
            produced_at=produced_at,
            payload_digest=canonical_sha256(payload_value),
            payload=payload,
        )

    def canonical_bytes(self) -> bytes:
        """Return the verified envelope in its canonical wire form."""

        # Pydantic's frozen models prevent field reassignment but cannot make a
        # caller-owned list or dictionary inside a payload deeply immutable.
        # Recheck at emission so nested mutation cannot produce wire bytes with
        # a stale digest.
        return self._verified_canonical_bytes()

    @classmethod
    def from_json(cls, raw: bytes | str) -> ContractEnvelope[PayloadT]:
        """Strictly parse JSON before applying the typed envelope schema."""

        value = parse_json_strict(raw)
        return cls.model_validate(value)
