"""Legacy Phase 1 AWS IoT Rule adapters retained for compatibility tests.

The deployable Phase 2 rule and request-frame dispatcher live in
``phase2-deployment-stack.ts`` and :mod:`warehouse_vpc.cloud.agent_dispatch`.
Nothing in this module is the source of truth for that deployed rule.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from warehouse_vpc.cloud.agent_auth import (
    AgentRequestAuthenticationError,
    AgentRequestAuthenticator,
    AuthenticatedAgentRequestDecision,
)
from warehouse_vpc.cloud.health import AgentHealthService
from warehouse_vpc.contracts.envelope import ContractEnvelope
from warehouse_vpc.contracts.errors import ErrorCode, SafeContractError
from warehouse_vpc.contracts.health import HeartbeatObservation
from warehouse_vpc.contracts.trust import AuthenticatedAgentRequest

_REQUEST_TOPIC_FILTER = "warehouse-vpc/v1/+/requests"
_RULE_SQL = (
    "SELECT principal() AS certificate_principal, topic() AS mqtt_topic, * "
    "FROM 'warehouse-vpc/v1/+/requests'"
)
_BROKER_FIELDS = frozenset({"certificate_principal", "mqtt_topic"})
# P1-027 keeps RTSP secret delivery off the IoT broker. The request contract is
# authenticated by the same P1-021 authority, but is consumed only by the
# dedicated IoT-certificate-scoped HTTPS endpoint.
_HTTPS_ONLY_CONTRACTS = frozenset({"credential.delivery"})


def agent_request_rule_sql() -> str:
    """Return the legacy Phase 1 direct-envelope rule SQL.

    This compatibility helper must not be used to synthesize or validate the
    Phase 2 base64-framed deployment rule.
    """

    return _RULE_SQL


@dataclass(frozen=True, slots=True)
class AgentIngressResult:
    """Safe Lambda result; future feature tickets may turn it into an MQTT reply."""

    accepted: bool
    should_execute: bool
    error: SafeContractError | None


class AwsIotRuleAgentIngress:
    """Accept one legacy Phase 1 broker-enriched direct-envelope event.

    The deployment rule itself evaluates ``principal()`` and ``topic()``. This
    adapter rejects any event which does not contain both broker fields and
    passes the topic through to the database gate before a receipt is written.
    """

    def __init__(self, authenticator: AgentRequestAuthenticator) -> None:
        self._authenticator = authenticator

    def handle(self, event: Mapping[str, Any]) -> AgentIngressResult:
        try:
            principal = event["certificate_principal"]
            topic = event["mqtt_topic"]
            if type(principal) is not str or type(topic) is not str:
                raise ValueError("broker fields are invalid")
            payload = {key: value for key, value in event.items() if key not in _BROKER_FIELDS}
            envelope = ContractEnvelope[AuthenticatedAgentRequest].model_validate(payload)
            if envelope.contract_name in _HTTPS_ONLY_CONTRACTS:
                raise ValueError("contract is not available over MQTT")
            decision = self._authenticator.authenticate(
                certificate_principal=principal,
                mqtt_topic=topic,
                envelope=envelope,
            )
        except AgentRequestAuthenticationError as error:
            return AgentIngressResult(accepted=False, should_execute=False, error=error.error)
        except Exception:  # noqa: BLE001 - a malformed broker event gets no internal detail
            return AgentIngressResult(
                accepted=False,
                should_execute=False,
                error=SafeContractError.create(
                    ErrorCode.INVALID_REQUEST, "corr_00000000000000000000000000000000"
                ),
            )
        return _accepted(decision)


class AwsIotHeartbeatIngress:
    """Route only typed P1-034 heartbeat requests from the IoT Rule event.

    The deployment composition instantiates this feature handler for the same
    broker-enriched P1-021 Rule.  It deliberately does not accept HTTP headers
    or a payload-supplied certificate principal.
    """

    def __init__(self, service: AgentHealthService) -> None:
        self._service = service

    def handle(self, event: Mapping[str, Any]) -> AgentIngressResult:
        try:
            principal = event["certificate_principal"]
            topic = event["mqtt_topic"]
            if type(principal) is not str or type(topic) is not str:
                raise ValueError("broker fields are invalid")
            payload = {key: value for key, value in event.items() if key not in _BROKER_FIELDS}
            envelope = ContractEnvelope[HeartbeatObservation].model_validate(payload)
            if envelope.contract_name != "health.heartbeat":
                raise ValueError("unexpected heartbeat contract")
            result = self._service.ingest(
                certificate_principal=principal,
                mqtt_topic=topic,
                request=envelope,
            )
        except AgentRequestAuthenticationError as error:
            return AgentIngressResult(accepted=False, should_execute=False, error=error.error)
        except Exception:  # noqa: BLE001 - broker callers receive no provider/database detail
            return AgentIngressResult(
                accepted=False,
                should_execute=False,
                error=SafeContractError.create(
                    ErrorCode.INVALID_REQUEST, "corr_00000000000000000000000000000000"
                ),
            )
        return AgentIngressResult(
            accepted=True,
            should_execute=result.accepted_new_snapshot,
            error=None,
        )


def _accepted(decision: AuthenticatedAgentRequestDecision) -> AgentIngressResult:
    return AgentIngressResult(accepted=True, should_execute=decision.should_execute, error=None)


__all__ = [
    "AgentIngressResult",
    "AwsIotHeartbeatIngress",
    "AwsIotRuleAgentIngress",
    "agent_request_rule_sql",
]
