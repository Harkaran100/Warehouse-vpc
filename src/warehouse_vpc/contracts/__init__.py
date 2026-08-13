"""Provider-neutral Phase 1 edge/cloud contract boundary."""

from warehouse_vpc.contracts.canonical import (
    ContractCanonicalizationError,
    canonical_bytes,
    canonical_sha256,
    parse_json_strict,
    verify_canonical_sha256,
)
from warehouse_vpc.contracts.catalogue import (
    AgentCapabilityAdvertisement,
    CompatibleRepresentation,
    ContractCatalogue,
    ContractDefinition,
    ContractDirection,
    ContractRepresentation,
    UpgradeRequired,
    negotiate_contract,
)
from warehouse_vpc.contracts.envelope import ContractEnvelope, OperationReference
from warehouse_vpc.contracts.errors import ErrorCode, FieldIssue, SafeContractError
from warehouse_vpc.contracts.identity import IdentityKind, new_identity, require_identity
from warehouse_vpc.contracts.notifications import (
    NotificationAttemptIdentity,
    NotificationIntentIdentity,
)
from warehouse_vpc.contracts.trust import (
    TRUST_CONTRACT_CATALOGUE,
    AuthenticatedAgentRequest,
    AuthenticatedAgentResponse,
    EnrollmentClaim,
    EnrollmentConfirmed,
    EnrollmentPending,
    EnrollmentRejected,
    EnrollmentResponse,
    FreshnessDisposition,
    ReplayDisposition,
    RequestFingerprint,
    classify_freshness,
    classify_replay,
    validate_enrollment_result_envelope,
    validate_envelope_policy,
)

__all__ = [
    "TRUST_CONTRACT_CATALOGUE",
    "AgentCapabilityAdvertisement",
    "AuthenticatedAgentRequest",
    "AuthenticatedAgentResponse",
    "CompatibleRepresentation",
    "ContractCanonicalizationError",
    "ContractCatalogue",
    "ContractDefinition",
    "ContractDirection",
    "ContractEnvelope",
    "ContractRepresentation",
    "EnrollmentClaim",
    "EnrollmentConfirmed",
    "EnrollmentPending",
    "EnrollmentRejected",
    "EnrollmentResponse",
    "ErrorCode",
    "FieldIssue",
    "FreshnessDisposition",
    "IdentityKind",
    "NotificationAttemptIdentity",
    "NotificationIntentIdentity",
    "OperationReference",
    "ReplayDisposition",
    "RequestFingerprint",
    "SafeContractError",
    "UpgradeRequired",
    "canonical_bytes",
    "canonical_sha256",
    "classify_freshness",
    "classify_replay",
    "negotiate_contract",
    "new_identity",
    "parse_json_strict",
    "require_identity",
    "validate_enrollment_result_envelope",
    "validate_envelope_policy",
    "verify_canonical_sha256",
]
