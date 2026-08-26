"""Pairing and authenticated-request schemas for the Phase 1 trust spine."""

from __future__ import annotations

import base64
import binascii
import datetime
import hashlib
import re
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import AfterValidator, Field, StringConstraints

from warehouse_vpc.contracts.catalogue import (
    AgentCapabilityAdvertisement,
    CompatibilityResult,
    ContractCatalogue,
    ContractDefinition,
    ContractDirection,
    ContractRepresentation,
)
from warehouse_vpc.contracts.envelope import (
    ContractEnvelope,
    ContractName,
    OperationKind,
    Sha256Digest,
)
from warehouse_vpc.contracts.errors import ErrorCode, SafeContractError
from warehouse_vpc.contracts.identity import (
    AgentInstallationId,
    CorrelationId,
    MessageId,
    OperationId,
    OutboxItemId,
)
from warehouse_vpc.contracts.model import ContractModel
from warehouse_vpc.contracts.scope import (
    AgentInstallationScope,
    CameraScope,
    EnrollmentScope,
    ScopeKind,
)
from warehouse_vpc.contracts.timestamps import UtcDateTime, require_utc_datetime
from warehouse_vpc.contracts.versions import SchemaVersion

_CHALLENGE = re.compile(r"^[A-Za-z0-9_-]{32,128}$")
_HOSTNAME = re.compile(
    r"^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+"
    r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$"
)


def _challenge(value: str) -> str:
    if _CHALLENGE.fullmatch(value) is None:
        raise ValueError("enrollment challenge must be a bounded URL-safe opaque value")
    return value


def _csr(value: str) -> str:
    if len(value) > 8192:
        raise ValueError("certificate signing request exceeds the 8192-character limit")
    try:
        decoded = base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("certificate signing request must be canonical base64 DER") from exc
    if len(decoded) < 64 or base64.b64encode(decoded).decode("ascii") != value:
        raise ValueError("certificate signing request must be canonical base64 DER")
    return value


def _certificate(value: str) -> str:
    if len(value) > 16384 or not value.startswith("-----BEGIN CERTIFICATE-----\n"):
        raise ValueError("device certificate must be bounded PEM certificate material")
    if not value.endswith("\n-----END CERTIFICATE-----\n"):
        raise ValueError("device certificate must be bounded PEM certificate material")
    body = value.removeprefix("-----BEGIN CERTIFICATE-----\n").removesuffix(
        "\n-----END CERTIFICATE-----\n"
    )
    compact_body = body.replace("\n", "")
    try:
        decoded = base64.b64decode(compact_body, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("device certificate must be bounded PEM certificate material") from exc
    if len(decoded) < 64 or base64.b64encode(decoded).decode("ascii") != compact_body:
        raise ValueError("device certificate must be bounded PEM certificate material")
    return value


def _hostname(value: str) -> str:
    if _HOSTNAME.fullmatch(value) is None:
        raise ValueError("control endpoint must be a lowercase DNS hostname")
    return value


type EnrollmentChallenge = Annotated[
    str,
    StringConstraints(strict=True, min_length=32, max_length=128, pattern=_CHALLENGE),
    AfterValidator(_challenge),
]
type CertificateSigningRequest = Annotated[
    str,
    StringConstraints(strict=True, min_length=88, max_length=8192),
    AfterValidator(_csr),
]
type DeviceCertificate = Annotated[
    str,
    StringConstraints(strict=True, max_length=16384),
    AfterValidator(_certificate),
]
type ControlEndpoint = Annotated[
    str,
    StringConstraints(strict=True, max_length=253, pattern=_HOSTNAME),
    AfterValidator(_hostname),
]


class EnrollmentClaim(ContractModel):
    """Unpaired installation claim with no field for private key material."""

    enrollment_challenge: EnrollmentChallenge = Field(repr=False)
    certificate_signing_request: CertificateSigningRequest
    advertisement: AgentCapabilityAdvertisement


class EnrollmentPending(ContractModel):
    status: Literal["PAIRING_PENDING"] = "PAIRING_PENDING"
    confirmation_expires_at: UtcDateTime


class EnrollmentConfirmed(ContractModel):
    status: Literal["PAIRED"] = "PAIRED"
    assigned_scope: AgentInstallationScope
    device_certificate: DeviceCertificate
    control_transport: Literal["MQTT_MTLS"] = "MQTT_MTLS"
    control_endpoint: ControlEndpoint


class EnrollmentRejected(ContractModel):
    status: Literal["REJECTED"] = "REJECTED"
    error: SafeContractError


type EnrollmentResult = Annotated[
    EnrollmentPending | EnrollmentConfirmed | EnrollmentRejected,
    Field(discriminator="status"),
]


class EnrollmentResponse(ContractModel):
    result: EnrollmentResult


class AuthenticatedAgentRequest(ContractModel):
    """Common authenticated agent request metadata; message_id is its nonce."""

    request_kind: OperationKind
    correlation_id: CorrelationId
    advertisement: AgentCapabilityAdvertisement


class AuthenticatedAgentResponse(ContractModel):
    request_message_id: MessageId
    compatibility: CompatibilityResult


class ContractPolicyError(ValueError):
    """An envelope violates its registered trust-spine policy."""


def validate_envelope_policy[PayloadT: ContractModel](
    envelope: ContractEnvelope[PayloadT],
    definition: ContractDefinition,
    *,
    expected_direction: ContractDirection,
    expected_payload_type: type[ContractModel],
) -> None:
    """Validate fields the stable envelope intentionally leaves feature-neutral."""

    if definition.direction is not expected_direction:
        raise ContractPolicyError("contract direction does not match the consumer boundary")
    if envelope.contract_name != definition.contract_name:
        raise ContractPolicyError("envelope contract_name does not match contract policy")
    supported_versions = {item.schema_version for item in definition.representations}
    if envelope.schema_version not in supported_versions:
        raise ContractPolicyError("envelope schema_version is not supported by contract policy")
    if envelope.operation.kind != definition.operation_kind:
        raise ContractPolicyError("envelope operation kind does not match contract policy")
    if ScopeKind(envelope.scope.scope_kind) not in definition.allowed_scope_kinds:
        raise ContractPolicyError("envelope scope is not allowed by contract policy")
    if not isinstance(envelope.payload, expected_payload_type):
        raise ContractPolicyError("envelope payload type does not match contract policy")


class RequestFingerprint(ContractModel):
    """Bounded replay coordinates retained by a future authenticated endpoint."""

    agent_installation_id: AgentInstallationId
    contract_name: ContractName
    schema_version: SchemaVersion
    message_id: MessageId
    operation_kind: OperationKind
    operation_identity: OperationId | OutboxItemId
    payload_digest: Sha256Digest
    envelope_digest: Sha256Digest
    produced_at: UtcDateTime

    @classmethod
    def from_envelope[PayloadT: ContractModel](
        cls,
        envelope: ContractEnvelope[PayloadT],
    ) -> RequestFingerprint:
        if not isinstance(envelope.scope, (AgentInstallationScope, CameraScope)):
            raise TypeError("authenticated request requires paired installation scope")
        return cls(
            agent_installation_id=envelope.scope.agent_installation_id,
            contract_name=envelope.contract_name,
            schema_version=envelope.schema_version,
            message_id=envelope.message_id,
            operation_kind=envelope.operation.kind,
            operation_identity=envelope.operation.identity,
            payload_digest=envelope.payload_digest,
            envelope_digest=hashlib.sha256(envelope.canonical_bytes()).hexdigest(),
            produced_at=envelope.produced_at,
        )


class ReplayDisposition(StrEnum):
    FIRST_SEEN = "FIRST_SEEN"
    EXACT_MESSAGE_DUPLICATE = "EXACT_MESSAGE_DUPLICATE"
    LEGITIMATE_OPERATION_RETRY = "LEGITIMATE_OPERATION_RETRY"
    MESSAGE_ID_CONFLICT = "MESSAGE_ID_CONFLICT"
    OPERATION_ID_CONFLICT = "OPERATION_ID_CONFLICT"
    SCOPE_CONFLICT = "SCOPE_CONFLICT"


def classify_replay(
    previous: RequestFingerprint | None,
    incoming: RequestFingerprint,
) -> ReplayDisposition:
    """Classify one request against an existing message or operation receipt."""

    if previous is None:
        return ReplayDisposition.FIRST_SEEN
    if previous.message_id == incoming.message_id:
        if (
            previous.agent_installation_id == incoming.agent_installation_id
            and previous.envelope_digest == incoming.envelope_digest
        ):
            return ReplayDisposition.EXACT_MESSAGE_DUPLICATE
        return ReplayDisposition.MESSAGE_ID_CONFLICT
    if previous.operation_identity != incoming.operation_identity:
        return ReplayDisposition.FIRST_SEEN
    if previous.agent_installation_id != incoming.agent_installation_id:
        return ReplayDisposition.SCOPE_CONFLICT
    if (
        previous.contract_name != incoming.contract_name
        or previous.schema_version != incoming.schema_version
        or previous.operation_kind != incoming.operation_kind
        or previous.payload_digest != incoming.payload_digest
    ):
        return ReplayDisposition.OPERATION_ID_CONFLICT
    return ReplayDisposition.LEGITIMATE_OPERATION_RETRY


class FreshnessDisposition(StrEnum):
    CURRENT = "CURRENT"
    EXPIRED = "EXPIRED"
    FUTURE_CLOCK_SKEW = "FUTURE_CLOCK_SKEW"


def classify_freshness(
    produced_at: datetime.datetime,
    received_at: datetime.datetime,
    *,
    maximum_age: datetime.timedelta,
    maximum_future_skew: datetime.timedelta,
) -> FreshnessDisposition:
    """Apply an endpoint-owned replay window without fixing its duration here."""

    produced = require_utc_datetime(produced_at)
    received = require_utc_datetime(received_at)
    if maximum_age <= datetime.timedelta(0) or maximum_future_skew < datetime.timedelta(0):
        raise ValueError("freshness windows must be positive and non-negative respectively")
    if produced > received + maximum_future_skew:
        return FreshnessDisposition.FUTURE_CLOCK_SKEW
    if produced < received - maximum_age:
        return FreshnessDisposition.EXPIRED
    return FreshnessDisposition.CURRENT


def replay_error(
    disposition: ReplayDisposition | FreshnessDisposition,
    *,
    correlation_id: str,
) -> SafeContractError | None:
    """Map permanent replay/freshness failures to one non-disclosing wire error."""

    if disposition in {
        ReplayDisposition.FIRST_SEEN,
        ReplayDisposition.EXACT_MESSAGE_DUPLICATE,
        ReplayDisposition.LEGITIMATE_OPERATION_RETRY,
        FreshnessDisposition.CURRENT,
    }:
        return None
    if disposition is FreshnessDisposition.EXPIRED:
        return SafeContractError.create(ErrorCode.REQUEST_EXPIRED, correlation_id)
    if disposition is FreshnessDisposition.FUTURE_CLOCK_SKEW:
        return SafeContractError.create(ErrorCode.INVALID_REQUEST, correlation_id)
    return SafeContractError.create(ErrorCode.REPLAY_DETECTED, correlation_id)


def enrollment_scope_matches_claim(envelope: ContractEnvelope[EnrollmentClaim]) -> bool:
    """Enrollment is the only flow allowed to use pending-installation scope."""

    return isinstance(envelope.scope, EnrollmentScope)


def validate_enrollment_result_envelope(
    envelope: ContractEnvelope[EnrollmentResponse],
) -> None:
    """Bind a pairing result to the pending installation that requested it."""

    if not isinstance(envelope.scope, EnrollmentScope):
        raise ContractPolicyError("enrollment result requires pending-installation scope")
    result = envelope.payload.result
    if (
        isinstance(result, EnrollmentConfirmed)
        and result.assigned_scope.agent_installation_id != envelope.scope.agent_installation_id
    ):
        raise ContractPolicyError("assigned installation does not match enrollment scope")


TRUST_CONTRACT_CATALOGUE = ContractCatalogue(
    definitions=(
        ContractDefinition(
            contract_name="configuration.acknowledgement",
            direction=ContractDirection.EDGE_TO_CLOUD,
            operation_kind="configuration_acknowledgement",
            allowed_scope_kinds=(ScopeKind.AGENT_INSTALLATION,),
            representations=(ContractRepresentation(schema_version=1),),
        ),
        ContractDefinition(
            contract_name="configuration.acknowledgement_result",
            direction=ContractDirection.CLOUD_TO_EDGE,
            operation_kind="configuration_acknowledgement_result",
            allowed_scope_kinds=(ScopeKind.AGENT_INSTALLATION,),
            representations=(ContractRepresentation(schema_version=1),),
        ),
        ContractDefinition(
            contract_name="configuration.poll",
            direction=ContractDirection.EDGE_TO_CLOUD,
            operation_kind="configuration_poll",
            allowed_scope_kinds=(ScopeKind.AGENT_INSTALLATION,),
            representations=(ContractRepresentation(schema_version=1),),
        ),
        ContractDefinition(
            contract_name="configuration.poll_result",
            direction=ContractDirection.CLOUD_TO_EDGE,
            operation_kind="configuration_poll_result",
            allowed_scope_kinds=(ScopeKind.AGENT_INSTALLATION,),
            representations=(ContractRepresentation(schema_version=1),),
        ),
        ContractDefinition(
            contract_name="credential.delivery",
            direction=ContractDirection.EDGE_TO_CLOUD,
            operation_kind="credential_delivery",
            allowed_scope_kinds=(ScopeKind.AGENT_INSTALLATION,),
            representations=(ContractRepresentation(schema_version=1),),
        ),
        ContractDefinition(
            contract_name="credential.lifecycle",
            direction=ContractDirection.EDGE_TO_CLOUD,
            operation_kind="credential_lifecycle",
            allowed_scope_kinds=(ScopeKind.AGENT_INSTALLATION,),
            representations=(ContractRepresentation(schema_version=1),),
        ),
        ContractDefinition(
            contract_name="event.lifecycle",
            direction=ContractDirection.EDGE_TO_CLOUD,
            operation_kind="event_lifecycle",
            allowed_scope_kinds=(ScopeKind.AGENT_INSTALLATION,),
            representations=(ContractRepresentation(schema_version=1),),
        ),
        ContractDefinition(
            contract_name="event.lifecycle_result",
            direction=ContractDirection.CLOUD_TO_EDGE,
            operation_kind="event_lifecycle_result",
            allowed_scope_kinds=(ScopeKind.AGENT_INSTALLATION,),
            representations=(ContractRepresentation(schema_version=1),),
        ),
        ContractDefinition(
            contract_name="evidence.manifest",
            direction=ContractDirection.EDGE_TO_CLOUD,
            operation_kind="evidence_manifest",
            allowed_scope_kinds=(ScopeKind.AGENT_INSTALLATION,),
            representations=(ContractRepresentation(schema_version=1),),
        ),
        ContractDefinition(
            contract_name="evidence.manifest_result",
            direction=ContractDirection.CLOUD_TO_EDGE,
            operation_kind="evidence_manifest_result",
            allowed_scope_kinds=(ScopeKind.AGENT_INSTALLATION,),
            representations=(ContractRepresentation(schema_version=1),),
        ),
        ContractDefinition(
            contract_name="evidence.upload_completion",
            direction=ContractDirection.EDGE_TO_CLOUD,
            operation_kind="evidence_upload_completion",
            allowed_scope_kinds=(ScopeKind.AGENT_INSTALLATION,),
            representations=(ContractRepresentation(schema_version=1),),
        ),
        ContractDefinition(
            contract_name="evidence.upload_completion_result",
            direction=ContractDirection.CLOUD_TO_EDGE,
            operation_kind="evidence_upload_completion_result",
            allowed_scope_kinds=(ScopeKind.AGENT_INSTALLATION,),
            representations=(ContractRepresentation(schema_version=1),),
        ),
        ContractDefinition(
            contract_name="health.heartbeat",
            direction=ContractDirection.EDGE_TO_CLOUD,
            operation_kind="heartbeat",
            allowed_scope_kinds=(ScopeKind.AGENT_INSTALLATION,),
            representations=(
                ContractRepresentation(schema_version=2),
                ContractRepresentation(schema_version=1),
            ),
        ),
        ContractDefinition(
            contract_name="live-shadow.configuration",
            direction=ContractDirection.CLOUD_TO_EDGE,
            operation_kind="live_shadow_configuration_delivery",
            allowed_scope_kinds=(ScopeKind.AGENT_INSTALLATION, ScopeKind.CAMERA),
            representations=(ContractRepresentation(schema_version=1),),
        ),
        ContractDefinition(
            contract_name="live-shadow.configuration-poll",
            direction=ContractDirection.EDGE_TO_CLOUD,
            operation_kind="live_shadow_configuration_poll",
            allowed_scope_kinds=(ScopeKind.AGENT_INSTALLATION,),
            representations=(ContractRepresentation(schema_version=1),),
        ),
        ContractDefinition(
            contract_name="live-shadow.setup-operation",
            direction=ContractDirection.CLOUD_TO_EDGE,
            operation_kind="live_shadow_setup_operation",
            allowed_scope_kinds=(ScopeKind.AGENT_INSTALLATION, ScopeKind.CAMERA),
            representations=(ContractRepresentation(schema_version=1),),
        ),
        ContractDefinition(
            contract_name="live-shadow.setup-poll",
            direction=ContractDirection.EDGE_TO_CLOUD,
            operation_kind="live_shadow_setup_poll",
            allowed_scope_kinds=(ScopeKind.AGENT_INSTALLATION,),
            representations=(ContractRepresentation(schema_version=1),),
        ),
        ContractDefinition(
            contract_name="live-shadow.setup-result",
            direction=ContractDirection.EDGE_TO_CLOUD,
            operation_kind="live_shadow_setup_result",
            allowed_scope_kinds=(ScopeKind.AGENT_INSTALLATION,),
            representations=(ContractRepresentation(schema_version=1),),
        ),
        ContractDefinition(
            contract_name="live-shadow.setup-snapshot-manifest",
            direction=ContractDirection.EDGE_TO_CLOUD,
            operation_kind="live_shadow_setup_snapshot_manifest",
            allowed_scope_kinds=(ScopeKind.AGENT_INSTALLATION,),
            representations=(ContractRepresentation(schema_version=1),),
        ),
        ContractDefinition(
            contract_name="live-shadow.setup-snapshot-manifest-result",
            direction=ContractDirection.CLOUD_TO_EDGE,
            operation_kind="live_shadow_setup_snapshot_manifest_result",
            allowed_scope_kinds=(ScopeKind.AGENT_INSTALLATION,),
            representations=(ContractRepresentation(schema_version=1),),
        ),
        ContractDefinition(
            contract_name="live-shadow.setup-snapshot-upload-completion",
            direction=ContractDirection.EDGE_TO_CLOUD,
            operation_kind="live_shadow_setup_snapshot_upload_completion",
            allowed_scope_kinds=(ScopeKind.AGENT_INSTALLATION,),
            representations=(ContractRepresentation(schema_version=1),),
        ),
        ContractDefinition(
            contract_name="live-shadow.setup-snapshot-upload-result",
            direction=ContractDirection.CLOUD_TO_EDGE,
            operation_kind="live_shadow_setup_snapshot_upload_result",
            allowed_scope_kinds=(ScopeKind.AGENT_INSTALLATION,),
            representations=(ContractRepresentation(schema_version=1),),
        ),
        ContractDefinition(
            contract_name="live-shadow.status",
            direction=ContractDirection.EDGE_TO_CLOUD,
            operation_kind="live_shadow_status",
            allowed_scope_kinds=(ScopeKind.CAMERA,),
            representations=(ContractRepresentation(schema_version=1),),
        ),
        ContractDefinition(
            contract_name="trust.agent_request",
            direction=ContractDirection.EDGE_TO_CLOUD,
            operation_kind="agent_request",
            allowed_scope_kinds=(ScopeKind.AGENT_INSTALLATION,),
            representations=(ContractRepresentation(schema_version=1),),
        ),
        ContractDefinition(
            contract_name="trust.agent_response",
            direction=ContractDirection.CLOUD_TO_EDGE,
            operation_kind="agent_response",
            allowed_scope_kinds=(ScopeKind.AGENT_INSTALLATION,),
            representations=(ContractRepresentation(schema_version=1),),
        ),
        ContractDefinition(
            contract_name="trust.enrollment_claim",
            direction=ContractDirection.EDGE_TO_CLOUD,
            operation_kind="enrollment_claim",
            allowed_scope_kinds=(ScopeKind.ENROLLMENT,),
            representations=(ContractRepresentation(schema_version=1),),
        ),
        ContractDefinition(
            contract_name="trust.enrollment_result",
            direction=ContractDirection.CLOUD_TO_EDGE,
            operation_kind="enrollment_result",
            allowed_scope_kinds=(ScopeKind.ENROLLMENT,),
            representations=(ContractRepresentation(schema_version=1),),
        ),
    )
)
