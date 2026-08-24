"""AWS IoT-authenticated agent request gate for the Phase 1 trust channel."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert as pg_insert

from warehouse_vpc.cloud.repositories import CloudRepositoryStore, InstallationPairingState
from warehouse_vpc.cloud.schema import (
    agent_device_certificates,
    agent_installations,
    agent_request_denials,
    agent_request_receipts,
    agent_trust_operations,
    pairing_challenges,
)
from warehouse_vpc.contracts.catalogue import ContractDirection
from warehouse_vpc.contracts.envelope import ContractEnvelope
from warehouse_vpc.contracts.errors import ErrorCode, SafeContractError
from warehouse_vpc.contracts.identity import IdentityKind, new_identity
from warehouse_vpc.contracts.scope import AgentInstallationScope, CameraScope
from warehouse_vpc.contracts.trust import (
    TRUST_CONTRACT_CATALOGUE,
    AuthenticatedAgentRequest,
    ContractPolicyError,
    FreshnessDisposition,
    ReplayDisposition,
    RequestFingerprint,
    classify_freshness,
    classify_replay,
    replay_error,
    validate_envelope_policy,
)


class AgentRequestAuthenticationError(RuntimeError):
    """A public-safe trust-channel denial, with no provider or tenant details."""

    def __init__(self, error: SafeContractError) -> None:
        super().__init__(error.message)
        self.error = error


@dataclass(frozen=True, slots=True)
class AgentRequestPolicy:
    """Deployment-owned time window; trust contracts intentionally do not choose it."""

    maximum_age: timedelta
    maximum_future_skew: timedelta

    def __post_init__(self) -> None:
        if self.maximum_age <= timedelta(0) or self.maximum_future_skew < timedelta(0):
            raise ValueError("agent request freshness windows must be positive and non-negative")


@dataclass(frozen=True, slots=True)
class AuthenticatedAgentRequestDecision:
    """Authoritative scope and replay disposition for a downstream feature handler."""

    scope: AgentInstallationScope
    fingerprint: RequestFingerprint
    replay_disposition: ReplayDisposition
    should_execute: bool


def _principal(value: str) -> str:
    if type(value) is not str:
        raise TypeError("AWS IoT certificate principal must be a string")
    normalized = value.lower()
    if len(normalized) != 64 or any(
        character not in "0123456789abcdef" for character in normalized
    ):
        raise ValueError("AWS IoT certificate principal must be a 64-character hexadecimal value")
    return normalized


def _receipt_fingerprint(row: sa.RowMapping) -> RequestFingerprint:
    return RequestFingerprint.model_validate(
        {
            "agent_installation_id": row["agent_installation_id"],
            "contract_name": row["contract_name"],
            "schema_version": row["contract_schema_version"],
            "message_id": row["message_id"],
            "operation_kind": row["operation_kind"],
            "operation_identity": row["operation_identity"],
            "payload_digest": row["payload_digest"],
            "envelope_digest": row["envelope_digest"],
            "produced_at": row["produced_at"],
        }
    )


class AgentRequestAuthenticator:
    """Consume only an AWS IoT-authenticated principal and canonical envelope.

    The caller is an IoT-rule/Lambda adapter.  It supplies the broker-proven
    X.509 principal, never a value decoded from the agent payload or an HTTP
    header.  This class derives tenant authority from the paired certificate.
    """

    def __init__(
        self,
        store: CloudRepositoryStore,
        *,
        policy: AgentRequestPolicy,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._store = store
        self._policy = policy
        self._now = now or (lambda: datetime.now(UTC))

    def authenticate[RequestT: AuthenticatedAgentRequest](
        self,
        *,
        certificate_principal: str,
        envelope: ContractEnvelope[RequestT],
        mqtt_topic: str | None = None,
        record_replay_receipt: bool = True,
    ) -> AuthenticatedAgentRequestDecision:
        """Authenticate an agent request and optionally retain generic replay state.

        Most agent operations need the durable generic receipt. P1-034
        heartbeats are the narrow exception: their locked monotonic current row
        is the feature-owned replay effect, and writing one generic receipt per
        periodic observation would violate TD-006's no-telemetry-history rule.
        """
        outcome = self._authenticate(
            certificate_principal=certificate_principal,
            envelope=envelope,
            mqtt_topic=mqtt_topic,
            record_replay_receipt=record_replay_receipt,
        )
        if isinstance(outcome, SafeContractError):
            raise AgentRequestAuthenticationError(outcome)
        return outcome

    def _authenticate[RequestT: AuthenticatedAgentRequest](
        self,
        *,
        certificate_principal: str,
        envelope: ContractEnvelope[RequestT],
        mqtt_topic: str | None,
        record_replay_receipt: bool,
    ) -> AuthenticatedAgentRequestDecision | SafeContractError:
        principal = _principal(certificate_principal)
        correlation_id = envelope.payload.correlation_id
        try:
            definition = TRUST_CONTRACT_CATALOGUE.definition(envelope.contract_name)
            if definition is None:
                raise ContractPolicyError("unknown agent request contract")
            validate_envelope_policy(
                envelope,
                definition,
                expected_direction=ContractDirection.EDGE_TO_CLOUD,
                expected_payload_type=AuthenticatedAgentRequest,
            )
            fingerprint = RequestFingerprint.from_envelope(envelope)
        except (ContractPolicyError, TypeError, ValueError):
            self._record_denial(
                principal=principal,
                agent_installation_id=None,
                code=ErrorCode.INVALID_REQUEST,
            )
            return SafeContractError.create(ErrorCode.INVALID_REQUEST, correlation_id)

        now = self._now()
        with self._store.pairing_transaction() as connection:
            row = (
                connection.execute(
                    sa.select(
                        pairing_challenges.c.organization_id,
                        pairing_challenges.c.facility_id,
                        pairing_challenges.c.site_agent_id,
                        pairing_challenges.c.agent_installation_id,
                        agent_installations.c.pairing_state,
                    )
                    .select_from(
                        pairing_challenges.join(
                            agent_installations,
                            pairing_challenges.c.agent_installation_id
                            == agent_installations.c.agent_installation_id,
                        ).join(
                            agent_device_certificates,
                            agent_device_certificates.c.agent_installation_id
                            == agent_installations.c.agent_installation_id,
                        )
                    )
                    .where(
                        pairing_challenges.c.status == "CONFIRMED",
                        agent_device_certificates.c.certificate_principal == principal,
                        sa.or_(
                            agent_device_certificates.c.status == "ACTIVE",
                            sa.and_(
                                agent_device_certificates.c.status == "CUTOVER",
                                sa.exists(
                                    sa.select(sa.literal(1)).where(
                                        agent_trust_operations.c.new_certificate_principal
                                        == agent_device_certificates.c.certificate_principal,
                                        agent_trust_operations.c.operation_kind == "ROTATION",
                                        agent_trust_operations.c.status == "CUTOVER",
                                        agent_trust_operations.c.expires_at > now,
                                    )
                                ),
                            ),
                        ),
                    )
                    .with_for_update()
                )
                .mappings()
                .one_or_none()
            )
            if row is None or row["pairing_state"] != InstallationPairingState.PAIRED.value:
                self._insert_denial(
                    connection,
                    principal=principal,
                    agent_installation_id=None
                    if row is None
                    else str(row["agent_installation_id"]),
                    code=ErrorCode.UNAUTHORIZED,
                    occurred_at=now,
                )
                return SafeContractError.create(ErrorCode.UNAUTHORIZED, correlation_id)
            scope = AgentInstallationScope(
                organization_id=str(row["organization_id"]),
                facility_id=str(row["facility_id"]),
                site_agent_id=str(row["site_agent_id"]),
                agent_installation_id=str(row["agent_installation_id"]),
            )
            if not _scope_belongs_to_installation(envelope.scope, scope):
                self._insert_denial(
                    connection,
                    principal=principal,
                    agent_installation_id=scope.agent_installation_id,
                    code=ErrorCode.FORBIDDEN,
                    occurred_at=now,
                )
                return SafeContractError.create(ErrorCode.FORBIDDEN, correlation_id)
            if mqtt_topic is not None and mqtt_topic != _request_topic(scope.agent_installation_id):
                self._insert_denial(
                    connection,
                    principal=principal,
                    agent_installation_id=scope.agent_installation_id,
                    code=ErrorCode.FORBIDDEN,
                    occurred_at=now,
                )
                return SafeContractError.create(ErrorCode.FORBIDDEN, correlation_id)
            freshness = classify_freshness(
                fingerprint.produced_at,
                now,
                maximum_age=self._policy.maximum_age,
                maximum_future_skew=self._policy.maximum_future_skew,
            )
            if freshness is not FreshnessDisposition.CURRENT:
                error = replay_error(freshness, correlation_id=correlation_id)
                assert error is not None
                self._insert_denial(
                    connection,
                    principal=principal,
                    agent_installation_id=scope.agent_installation_id,
                    code=error.code,
                    occurred_at=now,
                )
                return error

            if not record_replay_receipt:
                return AuthenticatedAgentRequestDecision(
                    scope=scope,
                    fingerprint=fingerprint,
                    replay_disposition=ReplayDisposition.FIRST_SEEN,
                    should_execute=True,
                )

            receipts = (
                connection.execute(
                    sa.select(agent_request_receipts)
                    .where(
                        sa.or_(
                            agent_request_receipts.c.message_id == fingerprint.message_id,
                            agent_request_receipts.c.operation_identity
                            == fingerprint.operation_identity,
                        )
                    )
                    .with_for_update()
                )
                .mappings()
                .all()
            )
            if receipts:
                dispositions = tuple(
                    classify_replay(_receipt_fingerprint(receipt), fingerprint)
                    for receipt in receipts
                )
                if len(receipts) != 1 or any(
                    disposition
                    not in {
                        ReplayDisposition.EXACT_MESSAGE_DUPLICATE,
                        ReplayDisposition.LEGITIMATE_OPERATION_RETRY,
                    }
                    for disposition in dispositions
                ):
                    self._insert_denial(
                        connection,
                        principal=principal,
                        agent_installation_id=scope.agent_installation_id,
                        code=ErrorCode.REPLAY_DETECTED,
                        occurred_at=now,
                    )
                    return SafeContractError.create(ErrorCode.REPLAY_DETECTED, correlation_id)
                return AuthenticatedAgentRequestDecision(
                    scope=scope,
                    fingerprint=fingerprint,
                    replay_disposition=dispositions[0],
                    should_execute=False,
                )
            inserted = connection.execute(
                pg_insert(agent_request_receipts)
                .values(
                    message_id=fingerprint.message_id,
                    operation_identity=fingerprint.operation_identity,
                    agent_installation_id=scope.agent_installation_id,
                    contract_name=fingerprint.contract_name,
                    contract_schema_version=fingerprint.schema_version,
                    operation_kind=fingerprint.operation_kind,
                    payload_digest=fingerprint.payload_digest,
                    envelope_digest=fingerprint.envelope_digest,
                    produced_at=fingerprint.produced_at,
                    accepted_at=now,
                )
                .on_conflict_do_nothing()
                .returning(agent_request_receipts.c.message_id)
            )
            if inserted.scalar_one_or_none() is None:
                # A concurrent submission won a unique message/operation key.
                # Re-run through the persisted receipt so it is never executed twice.
                existing = (
                    connection.execute(
                        sa.select(agent_request_receipts)
                        .where(
                            sa.or_(
                                agent_request_receipts.c.message_id == fingerprint.message_id,
                                agent_request_receipts.c.operation_identity
                                == fingerprint.operation_identity,
                            )
                        )
                        .with_for_update()
                    )
                    .mappings()
                    .all()
                )
                dispositions = tuple(
                    classify_replay(_receipt_fingerprint(receipt), fingerprint)
                    for receipt in existing
                )
                if len(existing) == 1 and dispositions[0] in {
                    ReplayDisposition.EXACT_MESSAGE_DUPLICATE,
                    ReplayDisposition.LEGITIMATE_OPERATION_RETRY,
                }:
                    return AuthenticatedAgentRequestDecision(
                        scope=scope,
                        fingerprint=fingerprint,
                        replay_disposition=dispositions[0],
                        should_execute=False,
                    )
                self._insert_denial(
                    connection,
                    principal=principal,
                    agent_installation_id=scope.agent_installation_id,
                    code=ErrorCode.REPLAY_DETECTED,
                    occurred_at=now,
                )
                return SafeContractError.create(ErrorCode.REPLAY_DETECTED, correlation_id)
            return AuthenticatedAgentRequestDecision(
                scope=scope,
                fingerprint=fingerprint,
                replay_disposition=ReplayDisposition.FIRST_SEEN,
                should_execute=True,
            )

    def _record_denial(
        self,
        *,
        principal: str,
        agent_installation_id: str | None,
        code: ErrorCode,
    ) -> None:
        with self._store.pairing_transaction() as connection:
            self._insert_denial(
                connection,
                principal=principal,
                agent_installation_id=agent_installation_id,
                code=code,
                occurred_at=self._now(),
            )

    @staticmethod
    def _insert_denial(
        connection: sa.Connection,
        *,
        principal: str,
        agent_installation_id: str | None,
        code: ErrorCode,
        occurred_at: datetime,
    ) -> None:
        connection.execute(
            sa.insert(agent_request_denials).values(
                denial_id=new_identity(IdentityKind.OPERATION),
                certificate_principal=principal,
                agent_installation_id=agent_installation_id,
                error_code=code.value,
                occurred_at=occurred_at,
            )
        )


__all__ = [
    "AgentRequestAuthenticationError",
    "AgentRequestAuthenticator",
    "AgentRequestPolicy",
    "AuthenticatedAgentRequestDecision",
]


def _request_topic(agent_installation_id: str) -> str:
    return f"warehouse-vpc/v1/{agent_installation_id}/requests"


def _scope_belongs_to_installation(supplied: object, authoritative: AgentInstallationScope) -> bool:
    """Accept an installation scope or its authenticated camera child scope."""

    if isinstance(supplied, AgentInstallationScope):
        return supplied == authoritative
    if isinstance(supplied, CameraScope):
        return (
            supplied.organization_id == authoritative.organization_id
            and supplied.facility_id == authoritative.facility_id
            and supplied.site_agent_id == authoritative.site_agent_id
            and supplied.agent_installation_id == authoritative.agent_installation_id
        )
    return False
