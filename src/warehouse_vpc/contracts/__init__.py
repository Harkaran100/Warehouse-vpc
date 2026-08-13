"""Provider-neutral Phase 1 edge/cloud contract boundary."""

from warehouse_vpc.contracts.canonical import (
    ContractCanonicalizationError,
    canonical_bytes,
    canonical_sha256,
    parse_json_strict,
    verify_canonical_sha256,
)
from warehouse_vpc.contracts.envelope import ContractEnvelope, OperationReference
from warehouse_vpc.contracts.errors import ErrorCode, FieldIssue, SafeContractError
from warehouse_vpc.contracts.identity import IdentityKind, new_identity, require_identity
from warehouse_vpc.contracts.notifications import (
    NotificationAttemptIdentity,
    NotificationIntentIdentity,
)

__all__ = [
    "ContractCanonicalizationError",
    "ContractEnvelope",
    "ErrorCode",
    "FieldIssue",
    "IdentityKind",
    "NotificationAttemptIdentity",
    "NotificationIntentIdentity",
    "OperationReference",
    "SafeContractError",
    "canonical_bytes",
    "canonical_sha256",
    "new_identity",
    "parse_json_strict",
    "require_identity",
    "verify_canonical_sha256",
]
