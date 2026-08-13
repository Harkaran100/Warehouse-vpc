import datetime

import pytest
from pydantic import ValidationError

from warehouse_vpc.contracts.catalogue import (
    AdvertisedContractSupport,
    AgentCapabilityAdvertisement,
    ContractDirection,
)
from warehouse_vpc.contracts.envelope import ContractEnvelope, OperationReference
from warehouse_vpc.contracts.errors import ErrorCode, RetryDisposition
from warehouse_vpc.contracts.identity import IdentityKind, new_identity
from warehouse_vpc.contracts.scope import AgentInstallationScope, EnrollmentScope
from warehouse_vpc.contracts.trust import (
    TRUST_CONTRACT_CATALOGUE,
    AuthenticatedAgentRequest,
    ContractPolicyError,
    EnrollmentClaim,
    EnrollmentConfirmed,
    EnrollmentResponse,
    FreshnessDisposition,
    ReplayDisposition,
    RequestFingerprint,
    classify_freshness,
    classify_replay,
    enrollment_scope_matches_claim,
    replay_error,
    validate_enrollment_result_envelope,
    validate_envelope_policy,
)

_NOW = datetime.datetime(2026, 8, 13, 17, 30, tzinfo=datetime.UTC)


def _advertisement() -> AgentCapabilityAdvertisement:
    return AgentCapabilityAdvertisement(
        agent_software_version="1.0.0",
        supported_contracts=(
            AdvertisedContractSupport(
                contract_name="trust.agent_request",
                schema_versions=(1,),
            ),
        ),
        capabilities=("trust.replay.v1",),
    )


def _agent_scope(installation_id: str | None = None) -> AgentInstallationScope:
    return AgentInstallationScope(
        organization_id=new_identity(IdentityKind.ORGANIZATION),
        facility_id=new_identity(IdentityKind.FACILITY),
        site_agent_id=new_identity(IdentityKind.SITE_AGENT),
        agent_installation_id=installation_id or new_identity(IdentityKind.AGENT_INSTALLATION),
    )


def _request_envelope(
    *,
    scope: AgentInstallationScope | None = None,
    message_id: str | None = None,
    operation_id: str | None = None,
    request_kind: str = "capability_advertisement",
    produced_at: datetime.datetime = _NOW,
) -> ContractEnvelope[AuthenticatedAgentRequest]:
    payload = AuthenticatedAgentRequest(
        request_kind=request_kind,
        correlation_id=new_identity(IdentityKind.CORRELATION),
        advertisement=_advertisement(),
    )
    return ContractEnvelope[AuthenticatedAgentRequest].create(
        contract_name="trust.agent_request",
        schema_version=1,
        message_id=message_id,
        operation=OperationReference(
            kind="agent_request",
            identity=operation_id or new_identity(IdentityKind.OPERATION),
        ),
        scope=scope or _agent_scope(),
        payload=payload,
        produced_at=produced_at,
    )


def test_enrollment_claim_uses_only_pending_installation_scope() -> None:
    installation_id = new_identity(IdentityKind.AGENT_INSTALLATION)
    claim = EnrollmentClaim(
        enrollment_challenge="SYNTHETIC_ENROLLMENT_CHALLENGE_01",
        certificate_signing_request="A" * 88,
        advertisement=_advertisement(),
    )
    envelope = ContractEnvelope[EnrollmentClaim].create(
        contract_name="trust.enrollment_claim",
        schema_version=1,
        operation=OperationReference(
            kind="enrollment_claim",
            identity=new_identity(IdentityKind.OPERATION),
        ),
        scope=EnrollmentScope(agent_installation_id=installation_id),
        payload=claim,
        produced_at=_NOW,
    )
    definition = TRUST_CONTRACT_CATALOGUE.definition("trust.enrollment_claim")

    assert definition is not None
    assert enrollment_scope_matches_claim(envelope)
    validate_envelope_policy(
        envelope,
        definition,
        expected_direction=ContractDirection.EDGE_TO_CLOUD,
        expected_payload_type=EnrollmentClaim,
    )

    wrong_scope = ContractEnvelope[EnrollmentClaim].create(
        contract_name="trust.enrollment_claim",
        schema_version=1,
        operation=envelope.operation,
        scope=_agent_scope(installation_id),
        payload=claim,
        produced_at=_NOW,
    )
    with pytest.raises(ContractPolicyError, match="scope"):
        validate_envelope_policy(
            wrong_scope,
            definition,
            expected_direction=ContractDirection.EDGE_TO_CLOUD,
            expected_payload_type=EnrollmentClaim,
        )


def test_enrollment_contract_has_no_private_key_or_unknown_field() -> None:
    values = {
        "enrollment_challenge": "SYNTHETIC_ENROLLMENT_CHALLENGE_01",
        "certificate_signing_request": "A" * 88,
        "advertisement": _advertisement().model_dump(mode="json"),
        "private_key": "SYNTHETIC_PRIVATE_KEY_MUST_NEVER_BE_SERIALIZED",
    }
    with pytest.raises(ValidationError, match="extra_forbidden"):
        EnrollmentClaim.model_validate(values)

    sensitive_value = "SYNTHETIC_CHALLENGE_VALUE_THAT_MUST_NOT_LEAK!"
    values.pop("private_key")
    values["enrollment_challenge"] = sensitive_value
    with pytest.raises(ValidationError) as exc_info:
        EnrollmentClaim.model_validate(values)
    assert sensitive_value not in str(exc_info.value)

    valid = EnrollmentClaim(
        enrollment_challenge="SYNTHETIC_ENROLLMENT_CHALLENGE_01",
        certificate_signing_request="A" * 88,
        advertisement=_advertisement(),
    )
    assert "SYNTHETIC_ENROLLMENT_CHALLENGE_01" not in repr(valid)
    assert valid.model_dump(mode="json")["enrollment_challenge"] == (
        "SYNTHETIC_ENROLLMENT_CHALLENGE_01"
    )


def test_confirmed_enrollment_contains_public_trust_material_and_assigned_scope() -> None:
    confirmed = EnrollmentResponse(
        result=EnrollmentConfirmed(
            assigned_scope=_agent_scope(),
            device_certificate=(
                "-----BEGIN CERTIFICATE-----\n" + "A" * 88 + "\n-----END CERTIFICATE-----\n"
            ),
            control_endpoint="synthetic.iot.example.com",
        )
    )

    dumped = confirmed.model_dump(mode="json")
    assert dumped["result"]["status"] == "PAIRED"
    assert "private" not in confirmed.model_dump_json().lower()


def test_confirmed_enrollment_must_retain_pending_installation_identity() -> None:
    pending_installation_id = new_identity(IdentityKind.AGENT_INSTALLATION)
    response = EnrollmentResponse(
        result=EnrollmentConfirmed(
            assigned_scope=_agent_scope(),
            device_certificate=(
                "-----BEGIN CERTIFICATE-----\n" + "A" * 88 + "\n-----END CERTIFICATE-----\n"
            ),
            control_endpoint="synthetic.iot.example.com",
        )
    )
    envelope = ContractEnvelope[EnrollmentResponse].create(
        contract_name="trust.enrollment_result",
        schema_version=1,
        operation=OperationReference(
            kind="enrollment_result",
            identity=new_identity(IdentityKind.OPERATION),
        ),
        scope=EnrollmentScope(agent_installation_id=pending_installation_id),
        payload=response,
        produced_at=_NOW,
    )

    with pytest.raises(ContractPolicyError, match="assigned installation"):
        validate_enrollment_result_envelope(envelope)

    matching_result = response.result
    assert isinstance(matching_result, EnrollmentConfirmed)
    matching_scope = matching_result.assigned_scope
    valid_envelope = envelope.model_copy(
        update={
            "scope": EnrollmentScope(agent_installation_id=matching_scope.agent_installation_id)
        }
    )
    validate_enrollment_result_envelope(valid_envelope)


def test_policy_rejects_wrong_contract_version_and_operation() -> None:
    envelope = _request_envelope()
    definition = TRUST_CONTRACT_CATALOGUE.definition("trust.agent_request")
    assert definition is not None
    validate_envelope_policy(
        envelope,
        definition,
        expected_direction=ContractDirection.EDGE_TO_CLOUD,
        expected_payload_type=AuthenticatedAgentRequest,
    )

    with pytest.raises(ContractPolicyError, match="direction"):
        validate_envelope_policy(
            envelope,
            definition,
            expected_direction=ContractDirection.CLOUD_TO_EDGE,
            expected_payload_type=AuthenticatedAgentRequest,
        )

    wrong_contract = envelope.model_copy(update={"contract_name": "trust.agent_response"})
    with pytest.raises(ContractPolicyError, match="contract_name"):
        validate_envelope_policy(
            wrong_contract,
            definition,
            expected_direction=ContractDirection.EDGE_TO_CLOUD,
            expected_payload_type=AuthenticatedAgentRequest,
        )

    wrong_operation = envelope.model_copy(
        update={
            "operation": OperationReference(
                kind="enrollment_claim",
                identity=envelope.operation.identity,
            )
        }
    )
    with pytest.raises(ContractPolicyError, match="operation"):
        validate_envelope_policy(
            wrong_operation,
            definition,
            expected_direction=ContractDirection.EDGE_TO_CLOUD,
            expected_payload_type=AuthenticatedAgentRequest,
        )

    mislabeled_payload = ContractEnvelope[EnrollmentClaim].create(
        contract_name=envelope.contract_name,
        schema_version=envelope.schema_version,
        message_id=envelope.message_id,
        operation=envelope.operation,
        scope=envelope.scope,
        payload=EnrollmentClaim(
            enrollment_challenge="SYNTHETIC_ENROLLMENT_CHALLENGE_01",
            certificate_signing_request="A" * 88,
            advertisement=_advertisement(),
        ),
        produced_at=envelope.produced_at,
    )
    with pytest.raises(ContractPolicyError, match="payload type"):
        validate_envelope_policy(
            mislabeled_payload,
            definition,
            expected_direction=ContractDirection.EDGE_TO_CLOUD,
            expected_payload_type=AuthenticatedAgentRequest,
        )


def test_replay_classification_distinguishes_duplicate_retry_and_conflict() -> None:
    scope = _agent_scope()
    operation_id = new_identity(IdentityKind.OPERATION)
    first_envelope = _request_envelope(scope=scope, operation_id=operation_id)
    first = RequestFingerprint.from_envelope(first_envelope)

    assert classify_replay(None, first) is ReplayDisposition.FIRST_SEEN
    assert classify_replay(first, first) is ReplayDisposition.EXACT_MESSAGE_DUPLICATE

    retry_envelope = ContractEnvelope[AuthenticatedAgentRequest].create(
        contract_name=first_envelope.contract_name,
        schema_version=first_envelope.schema_version,
        operation=first_envelope.operation,
        scope=scope,
        payload=first_envelope.payload,
        produced_at=_NOW + datetime.timedelta(seconds=1),
    )
    retry = RequestFingerprint.from_envelope(retry_envelope)
    assert classify_replay(first, retry) is ReplayDisposition.LEGITIMATE_OPERATION_RETRY

    message_conflict = retry.model_copy(update={"message_id": first.message_id})
    assert classify_replay(first, message_conflict) is ReplayDisposition.MESSAGE_ID_CONFLICT

    changed_payload = _request_envelope(
        scope=scope,
        operation_id=operation_id,
        request_kind="changed_request",
    )
    assert (
        classify_replay(first, RequestFingerprint.from_envelope(changed_payload))
        is ReplayDisposition.OPERATION_ID_CONFLICT
    )

    other_scope = first.model_copy(
        update={
            "agent_installation_id": new_identity(IdentityKind.AGENT_INSTALLATION),
            "message_id": new_identity(IdentityKind.MESSAGE),
        }
    )
    assert classify_replay(first, other_scope) is ReplayDisposition.SCOPE_CONFLICT


def test_replay_failure_is_safe_and_non_disclosing() -> None:
    correlation_id = new_identity(IdentityKind.CORRELATION)
    error = replay_error(
        ReplayDisposition.OPERATION_ID_CONFLICT,
        correlation_id=correlation_id,
    )

    assert error is not None
    assert error.code is ErrorCode.REPLAY_DETECTED
    assert error.correlation_id == correlation_id
    assert "operation" not in error.model_dump_json().lower()


def test_request_freshness_uses_endpoint_supplied_window() -> None:
    assert (
        classify_freshness(
            _NOW,
            _NOW + datetime.timedelta(seconds=30),
            maximum_age=datetime.timedelta(minutes=2),
            maximum_future_skew=datetime.timedelta(seconds=10),
        )
        is FreshnessDisposition.CURRENT
    )
    assert (
        classify_freshness(
            _NOW,
            _NOW + datetime.timedelta(minutes=3),
            maximum_age=datetime.timedelta(minutes=2),
            maximum_future_skew=datetime.timedelta(seconds=10),
        )
        is FreshnessDisposition.EXPIRED
    )
    assert (
        classify_freshness(
            _NOW + datetime.timedelta(seconds=11),
            _NOW,
            maximum_age=datetime.timedelta(minutes=2),
            maximum_future_skew=datetime.timedelta(seconds=10),
        )
        is FreshnessDisposition.FUTURE_CLOCK_SKEW
    )

    expired_error = replay_error(
        FreshnessDisposition.EXPIRED,
        correlation_id=new_identity(IdentityKind.CORRELATION),
    )
    assert expired_error is not None
    assert expired_error.code is ErrorCode.REQUEST_EXPIRED
    assert expired_error.retry_disposition is RetryDisposition.RETRYABLE
