"""Authenticated feature dispatch behind the AWS IoT Rule boundary.

AWS IoT supplies the certificate principal and request topic.  The edge payload
contains only a strict transport frame around one existing trust-catalogue
envelope.  Feature services remain responsible for authorization, replay, and
scope validation; this adapter only parses, routes, and builds a correlated
response for the exact installation topic.
"""

from __future__ import annotations

import base64
import binascii
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, cast

from warehouse_vpc.cloud.agent_auth import AgentRequestAuthenticationError
from warehouse_vpc.cloud.configuration import (
    ConfigurationAcknowledgementService,
    ConfigurationPollingService,
)
from warehouse_vpc.cloud.event_ingest import EventLifecycleIngestionService
from warehouse_vpc.cloud.evidence_delivery import (
    EvidenceDeliveryError,
    EvidenceObjectDeliveryService,
)
from warehouse_vpc.cloud.health import AgentHealthService
from warehouse_vpc.cloud.live_configuration_polling import LiveConfigurationPollingService
from warehouse_vpc.cloud.live_status_reporting import LiveStatusReportingService
from warehouse_vpc.cloud.setup_operation_polling import SetupOperationPollingService
from warehouse_vpc.cloud.setup_snapshot_delivery import SetupSnapshotDeliveryService
from warehouse_vpc.contracts.agent_transport import (
    AgentTransportRequest,
    AgentTransportResponse,
    AgentUploadGrant,
)
from warehouse_vpc.contracts.canonical import JsonValue, parse_json_strict
from warehouse_vpc.contracts.configuration import (
    ConfigurationAcknowledgement,
    ConfigurationPollRequest,
)
from warehouse_vpc.contracts.envelope import ContractEnvelope
from warehouse_vpc.contracts.errors import ErrorCode, SafeContractError
from warehouse_vpc.contracts.health import HeartbeatObservation
from warehouse_vpc.contracts.live import (
    LiveCameraStatusDelivery,
    LiveShadowConfigurationPollRequest,
    SetupOperationPollRequest,
    SetupOperationResultDelivery,
    SetupSnapshotManifest,
    SetupSnapshotUploadCompletion,
)
from warehouse_vpc.contracts.model import ContractModel
from warehouse_vpc.contracts.synchronization import (
    EventLifecycle,
    EvidenceManifest,
    EvidenceUploadCompletion,
)
from warehouse_vpc.contracts.trust import AuthenticatedAgentRequest

_BROKER_FIELDS = frozenset(
    {"certificate_principal", "mqtt_topic", "request_base64"}
)
_REQUEST_TOPIC = re.compile(r"^warehouse-vpc/v1/(inst_[0-9a-f]{32})/requests$")
_MAX_REQUEST_BYTES = 120 * 1024
_MAX_BASE64_REQUEST_CHARACTERS = ((_MAX_REQUEST_BYTES + 2) // 3) * 4


@dataclass(frozen=True, slots=True)
class AgentDispatchResult:
    """One response ready for the exact paired-installation MQTT topic."""

    response_topic: str
    response: AgentTransportResponse


class AgentFeatureDispatcher:
    """Route all non-secret agent contracts to their existing feature owners."""

    def __init__(
        self,
        *,
        configurations: ConfigurationPollingService,
        configuration_acknowledgements: ConfigurationAcknowledgementService,
        setup_operations: SetupOperationPollingService,
        setup_snapshots: SetupSnapshotDeliveryService,
        live_configurations: LiveConfigurationPollingService,
        live_status: LiveStatusReportingService,
        events: EventLifecycleIngestionService,
        evidence: EvidenceObjectDeliveryService,
        health: AgentHealthService,
    ) -> None:
        self._configurations = configurations
        self._configuration_acknowledgements = configuration_acknowledgements
        self._setup_operations = setup_operations
        self._setup_snapshots = setup_snapshots
        self._live_configurations = live_configurations
        self._live_status = live_status
        self._events = events
        self._evidence = evidence
        self._health = health

    def handle(self, event: Mapping[str, Any]) -> AgentDispatchResult | None:
        """Return no response only when a broker event cannot be safely correlated."""

        try:
            if set(event) != _BROKER_FIELDS:
                return None
            principal = event["certificate_principal"]
            request_topic = event["mqtt_topic"]
            request_base64 = event["request_base64"]
            if (
                type(principal) is not str
                or type(request_topic) is not str
                or type(request_base64) is not str
                or not request_base64
                or len(request_base64) > _MAX_BASE64_REQUEST_CHARACTERS
            ):
                return None
            topic_match = _REQUEST_TOPIC.fullmatch(request_topic)
            if topic_match is None:
                return None
            payload = base64.b64decode(request_base64, validate=True)
            if not payload or len(payload) > _MAX_REQUEST_BYTES:
                return None
            frame = AgentTransportRequest.model_validate(parse_json_strict(payload))
            raw_envelope = frame.envelope
            contract_name = raw_envelope.get("contract_name")
            if not isinstance(contract_name, str):
                return None
            envelope = _parse_envelope(contract_name, raw_envelope)
        except (binascii.Error, UnicodeEncodeError, TypeError, ValueError):
            return None

        response_topic = f"warehouse-vpc/v1/{topic_match.group(1)}/responses"
        try:
            response = self._execute(
                principal=principal,
                request_topic=request_topic,
                action=frame.action,
                envelope=envelope,
            )
        except AgentRequestAuthenticationError as error:
            response = AgentTransportResponse(
                request_message_id=envelope.message_id,
                status="FAILED",
                error=error.error,
            )
        except EvidenceDeliveryError as error:
            response = AgentTransportResponse(
                request_message_id=envelope.message_id,
                status="FAILED",
                error=SafeContractError.create(
                    error.safe_code or ErrorCode.INTERNAL_ERROR,
                    envelope.payload.correlation_id,
                ),
            )
        except Exception:  # noqa: BLE001 - provider/store details never cross the broker.
            response = AgentTransportResponse(
                request_message_id=envelope.message_id,
                status="FAILED",
                error=SafeContractError.create(
                    ErrorCode.INTERNAL_ERROR, envelope.payload.correlation_id
                ),
            )
        return AgentDispatchResult(response_topic=response_topic, response=response)

    def _execute(
        self,
        *,
        principal: str,
        request_topic: str,
        action: str,
        envelope: ContractEnvelope[AuthenticatedAgentRequest],
    ) -> AgentTransportResponse:
        if action == "RECONCILE_EVIDENCE":
            if envelope.contract_name == "evidence.manifest":
                evidence_request = _typed(envelope, EvidenceManifest)
                version_id = self._evidence.reconcile_upload(
                    certificate_principal=principal,
                    mqtt_topic=request_topic,
                    request=evidence_request,
                )
            elif envelope.contract_name == "live-shadow.setup-snapshot-manifest":
                snapshot_request = _typed(envelope, SetupSnapshotManifest)
                version_id = self._setup_snapshots.reconcile(
                    certificate_principal=principal,
                    mqtt_topic=request_topic,
                    request=snapshot_request,
                )
            else:
                raise ValueError("evidence reconciliation requires a manifest")
            return AgentTransportResponse(
                request_message_id=envelope.message_id,
                status="SUCCEEDED",
                object_version_id=version_id,
            )

        result: ContractEnvelope[ContractModel] | None = None
        upload_grant: AgentUploadGrant | None = None
        if envelope.contract_name == "configuration.poll":
            result = cast(
                ContractEnvelope[ContractModel],
                self._configurations.poll(
                    certificate_principal=principal,
                    mqtt_topic=request_topic,
                    request=_typed(envelope, ConfigurationPollRequest),
                ),
            )
        elif envelope.contract_name == "configuration.acknowledgement":
            result = cast(
                ContractEnvelope[ContractModel],
                self._configuration_acknowledgements.acknowledge(
                    certificate_principal=principal,
                    mqtt_topic=request_topic,
                    request=_typed(envelope, ConfigurationAcknowledgement),
                ),
            )
        elif envelope.contract_name == "live-shadow.setup-poll":
            result = cast(
                ContractEnvelope[ContractModel],
                self._setup_operations.poll(
                    certificate_principal=principal,
                    mqtt_topic=request_topic,
                    request=_typed(envelope, SetupOperationPollRequest),
                ),
            )
        elif envelope.contract_name == "live-shadow.setup-result":
            self._setup_operations.record_result(
                certificate_principal=principal,
                mqtt_topic=request_topic,
                request=_typed(envelope, SetupOperationResultDelivery),
            )
        elif envelope.contract_name == "live-shadow.setup-snapshot-manifest":
            snapshot_authorization = self._setup_snapshots.authorize(
                certificate_principal=principal,
                mqtt_topic=request_topic,
                request=_typed(envelope, SetupSnapshotManifest),
            )
            result = cast(
                ContractEnvelope[ContractModel], snapshot_authorization.acknowledgement
            )
            grant = snapshot_authorization.upload_grant
            upload_grant = AgentUploadGrant(
                evidence_id=grant.evidence_id,
                operation="PUT",
                object_key=grant.object_key,
                expires_at=grant.expires_at,
                required_headers=dict(grant.required_headers),
                url=grant.url,
            )
        elif envelope.contract_name == "live-shadow.setup-snapshot-upload-completion":
            result = cast(
                ContractEnvelope[ContractModel],
                self._setup_snapshots.complete(
                    certificate_principal=principal,
                    mqtt_topic=request_topic,
                    request=_typed(envelope, SetupSnapshotUploadCompletion),
                ),
            )
        elif envelope.contract_name == "live-shadow.configuration-poll":
            result = cast(
                ContractEnvelope[ContractModel],
                self._live_configurations.poll(
                    certificate_principal=principal,
                    mqtt_topic=request_topic,
                    request=_typed(envelope, LiveShadowConfigurationPollRequest),
                ),
            )
        elif envelope.contract_name == "live-shadow.status":
            self._live_status.report(
                certificate_principal=principal,
                mqtt_topic=request_topic,
                request=_typed(envelope, LiveCameraStatusDelivery),
            )
        elif envelope.contract_name == "event.lifecycle":
            result = cast(
                ContractEnvelope[ContractModel],
                self._events.ingest(
                    certificate_principal=principal,
                    mqtt_topic=request_topic,
                    request=_typed(envelope, EventLifecycle),
                ),
            )
        elif envelope.contract_name == "evidence.manifest":
            evidence_authorization = self._evidence.authorize_manifest(
                certificate_principal=principal,
                mqtt_topic=request_topic,
                request=_typed(envelope, EvidenceManifest),
            )
            result = cast(
                ContractEnvelope[ContractModel], evidence_authorization.acknowledgement
            )
            grant = evidence_authorization.upload_grant
            upload_grant = AgentUploadGrant(
                evidence_id=grant.evidence_id,
                operation="PUT",
                object_key=grant.object_key,
                expires_at=grant.expires_at,
                required_headers=dict(grant.required_headers),
                url=grant.url,
            )
        elif envelope.contract_name == "evidence.upload_completion":
            result = cast(
                ContractEnvelope[ContractModel],
                self._evidence.complete_upload(
                    certificate_principal=principal,
                    mqtt_topic=request_topic,
                    request=_typed(envelope, EvidenceUploadCompletion),
                ),
            )
        elif envelope.contract_name == "health.heartbeat":
            self._health.ingest(
                certificate_principal=principal,
                mqtt_topic=request_topic,
                request=_typed(envelope, HeartbeatObservation),
            )
        else:
            raise ValueError("agent contract is not dispatchable")

        result_document = (
            None if result is None else cast(dict[str, JsonValue], result.model_dump(mode="json"))
        )
        return AgentTransportResponse(
            request_message_id=envelope.message_id,
            status="SUCCEEDED",
            envelope=result_document,
            upload_grant=upload_grant,
        )


_PAYLOADS: dict[str, type[ContractModel]] = {
    "configuration.poll": ConfigurationPollRequest,
    "configuration.acknowledgement": ConfigurationAcknowledgement,
    "live-shadow.setup-poll": SetupOperationPollRequest,
    "live-shadow.setup-result": SetupOperationResultDelivery,
    "live-shadow.setup-snapshot-manifest": SetupSnapshotManifest,
    "live-shadow.setup-snapshot-upload-completion": SetupSnapshotUploadCompletion,
    "live-shadow.configuration-poll": LiveShadowConfigurationPollRequest,
    "live-shadow.status": LiveCameraStatusDelivery,
    "event.lifecycle": EventLifecycle,
    "evidence.manifest": EvidenceManifest,
    "evidence.upload_completion": EvidenceUploadCompletion,
    "health.heartbeat": HeartbeatObservation,
}


def _parse_envelope(
    contract_name: str, document: Mapping[str, JsonValue]
) -> ContractEnvelope[AuthenticatedAgentRequest]:
    payload_type = _PAYLOADS.get(contract_name)
    if payload_type is None:
        raise ValueError("agent contract is not dispatchable")
    parsed = ContractEnvelope[payload_type].model_validate(document)  # type: ignore[valid-type]
    return cast(ContractEnvelope[AuthenticatedAgentRequest], parsed)


def _typed[PayloadT: ContractModel](
    envelope: ContractEnvelope[AuthenticatedAgentRequest], payload_type: type[PayloadT]
) -> ContractEnvelope[PayloadT]:
    if not isinstance(envelope.payload, payload_type):
        raise TypeError("agent request payload type is invalid")
    return cast(ContractEnvelope[PayloadT], envelope)


__all__ = ["AgentDispatchResult", "AgentFeatureDispatcher"]
