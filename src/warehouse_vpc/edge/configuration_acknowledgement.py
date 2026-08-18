"""P1-025 durable edge configuration acknowledgement outbox adapter."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol

from warehouse_vpc.contracts.canonical import canonical_bytes, canonical_sha256, parse_json_strict
from warehouse_vpc.contracts.configuration import (
    ConfigurationAcknowledgement,
    ConfigurationAcknowledgementResponse,
)
from warehouse_vpc.contracts.envelope import ContractEnvelope, OperationReference
from warehouse_vpc.contracts.identity import IdentityKind, new_identity
from warehouse_vpc.contracts.scope import AgentInstallationScope
from warehouse_vpc.contracts.trust import TRUST_CONTRACT_CATALOGUE, validate_envelope_policy
from warehouse_vpc.edge.configuration import ConfigurationApplicationResult, _paired_scope
from warehouse_vpc.edge.installation import EdgeInstallation, _bootstrap_record
from warehouse_vpc.edge.migrations import utc_now_text
from warehouse_vpc.edge.store import EdgeOperationalStore, EdgeTransaction

_ACKNOWLEDGEMENT_OPERATION = "configuration.acknowledgement"


class EdgeConfigurationAcknowledgementError(RuntimeError):
    """A configuration acknowledgement cannot safely enter or leave the outbox."""


class ConfigurationAcknowledgementTransport(Protocol):
    """mTLS/MQTT boundary for one configuration acknowledgement request."""

    def acknowledge(
        self,
        request: ContractEnvelope[ConfigurationAcknowledgement],
    ) -> ContractEnvelope[ConfigurationAcknowledgementResponse]: ...


@dataclass(frozen=True, slots=True)
class ConfigurationAcknowledgementOutboxItem:
    outbox_item_id: str
    acknowledgement: ConfigurationAcknowledgement
    acknowledged: bool


class EdgeConfigurationAcknowledgementService:
    """Durably enqueue then retry one exact configuration outcome over mTLS."""

    def __init__(
        self,
        installation: EdgeInstallation,
        transport: ConfigurationAcknowledgementTransport,
        *,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._installation = installation
        self._transport = transport
        self._now = now or (lambda: datetime.now(UTC))

    def enqueue(
        self,
        acknowledgement: ConfigurationAcknowledgement,
    ) -> ConfigurationAcknowledgementOutboxItem:
        """Create or recover one exact durable configuration acknowledgement."""

        payload = acknowledgement.model_dump(mode="json")
        canonical = canonical_bytes(payload)
        digest = canonical_sha256(payload)
        with self._installation.new_lease():
            record = _bootstrap_record(self._installation.paths)
            self._installation.record = record
            scope = _paired_scope(record)
            with (
                EdgeOperationalStore(self._installation.paths.database_path) as store,
                store.transaction() as transaction,
            ):
                _require_scope(transaction, scope)
                existing = transaction.execute(
                    """SELECT outbox_item_id, canonical_payload, state
                       FROM outbox_operations
                       WHERE agent_installation_id = ? AND operation_kind = ?
                         AND referenced_resource_kind = 'configuration_bundle'
                         AND referenced_resource_id = ? AND payload_digest = ?""",
                    (
                        scope.agent_installation_id,
                        _ACKNOWLEDGEMENT_OPERATION,
                        acknowledgement.configuration_bundle_id,
                        digest,
                    ),
                ).fetchone()
                if existing is not None:
                    if bytes(existing[1]) != canonical:
                        raise EdgeConfigurationAcknowledgementError(
                            "configuration acknowledgement payload conflicts"
                        )
                    return ConfigurationAcknowledgementOutboxItem(
                        outbox_item_id=str(existing[0]),
                        acknowledgement=acknowledgement,
                        acknowledged=str(existing[2]) == "ACKNOWLEDGED",
                    )
                outbox_item_id = acknowledgement.outbox_item_id
                transaction.execute(
                    """INSERT INTO outbox_operations(
                           outbox_item_id, agent_installation_id, organization_id, facility_id,
                           camera_id, operation_kind, operation_schema_version,
                           referenced_resource_kind, referenced_resource_id, payload_digest,
                           canonical_payload, state, attempt_count, next_attempt_at,
                           last_error_code, last_error_correlation_id, last_error_retryable,
                           created_at, acknowledged_at, schema_version
                       ) VALUES (?, ?, ?, ?, NULL, ?, 1, 'configuration_bundle', ?, ?, ?,
                                 'PENDING', 0, NULL, NULL, NULL, NULL, ?, NULL, 1)""",
                    (
                        outbox_item_id,
                        scope.agent_installation_id,
                        scope.organization_id,
                        scope.facility_id,
                        _ACKNOWLEDGEMENT_OPERATION,
                        acknowledgement.configuration_bundle_id,
                        digest,
                        canonical,
                        utc_now_text(),
                    ),
                )
        return ConfigurationAcknowledgementOutboxItem(
            outbox_item_id=outbox_item_id,
            acknowledgement=acknowledgement,
            acknowledged=False,
        )

    def enqueue_application_result(
        self,
        result: ConfigurationApplicationResult,
    ) -> ConfigurationAcknowledgementOutboxItem | None:
        """Turn one P1-024 delivery outcome into its one durable outbox effect.

        ``NO_CHANGE`` and a malformed/unbound response have no delivered bundle
        to acknowledge.  An accepted or rejected delivered bundle always keeps
        the exact attempted identity and its previous active identity.
        """

        attempted = result.attempted_configuration
        if result.status == "NO_CHANGE" or attempted is None:
            return None
        if result.outbox_item_id is not None:
            with self._installation.new_lease():
                record = _bootstrap_record(self._installation.paths)
                self._installation.record = record
                return _load_outbox_item(
                    self._installation.paths.database_path,
                    _paired_scope(record),
                    result.outbox_item_id,
                )
        if result.correlation_id is None or result.advertisement is None:
            raise EdgeConfigurationAcknowledgementError(
                "configuration outcome has no authenticated request context"
            )
        if result.status == "APPLIED":
            acknowledgement = ConfigurationAcknowledgement(
                outbox_item_id=new_identity(IdentityKind.OUTBOX_ITEM),
                configuration_bundle_id=attempted.configuration_bundle_id,
                content_digest=attempted.content_digest,
                result="APPLIED",
                applied_at=result.occurred_at or self._now(),
                active_configuration=result.active_configuration,
                prior_active_configuration=result.prior_active_configuration,
                correlation_id=result.correlation_id,
                advertisement=result.advertisement,
            )
        else:
            if result.error is None:
                raise EdgeConfigurationAcknowledgementError(
                    "configuration rejection has no safe error"
                )
            acknowledgement = ConfigurationAcknowledgement(
                outbox_item_id=new_identity(IdentityKind.OUTBOX_ITEM),
                configuration_bundle_id=attempted.configuration_bundle_id,
                content_digest=attempted.content_digest,
                result="REJECTED",
                applied_at=result.occurred_at or self._now(),
                active_configuration=result.active_configuration,
                prior_active_configuration=result.prior_active_configuration,
                error=result.error,
                correlation_id=result.correlation_id,
                advertisement=result.advertisement,
            )
        return self.enqueue(acknowledgement)

    def deliver(self, outbox_item_id: str) -> ConfigurationAcknowledgementOutboxItem:
        """Submit one stable outbox effect; lost responses remain safely pending."""

        with self._installation.new_lease():
            record = _bootstrap_record(self._installation.paths)
            self._installation.record = record
            scope = _paired_scope(record)
            item = _load_outbox_item(self._installation.paths.database_path, scope, outbox_item_id)
            if item.acknowledged:
                return item
            request = ContractEnvelope[ConfigurationAcknowledgement].create(
                contract_name="configuration.acknowledgement",
                schema_version=1,
                operation=OperationReference(kind="configuration_acknowledgement", identity=outbox_item_id),
                scope=scope,
                payload=item.acknowledgement,
                produced_at=self._now(),
            )
            try:
                response = self._transport.acknowledge(request)
            except Exception as exc:
                raise EdgeConfigurationAcknowledgementError(
                    "configuration acknowledgement transport is unavailable"
                ) from exc
            _validate_response(response, request, scope)
            _mark_acknowledged(self._installation.paths.database_path, scope, item, response)
            return ConfigurationAcknowledgementOutboxItem(
                outbox_item_id=item.outbox_item_id,
                acknowledgement=item.acknowledgement,
                acknowledged=True,
            )


def _require_scope(transaction: EdgeTransaction, scope: AgentInstallationScope) -> None:
    row = transaction.execute(
        """SELECT pairing_state, organization_id, facility_id, site_agent_id
           FROM agent_installations WHERE agent_installation_id = ?""",
        (scope.agent_installation_id,),
    ).fetchone()
    if row is None or tuple(str(value) for value in row) != (
        "PAIRED",
        scope.organization_id,
        scope.facility_id,
        scope.site_agent_id,
    ):
        raise EdgeConfigurationAcknowledgementError("local configuration acknowledgement scope is inconsistent")


def _load_outbox_item(
    database_path: str | Path,
    scope: AgentInstallationScope,
    outbox_item_id: str,
) -> ConfigurationAcknowledgementOutboxItem:
    with EdgeOperationalStore(database_path) as store:
        row = store.fetch_one(
            """SELECT canonical_payload, payload_digest, state
               FROM outbox_operations
               WHERE outbox_item_id = ? AND agent_installation_id = ?
                 AND operation_kind = ?""",
            (outbox_item_id, scope.agent_installation_id, _ACKNOWLEDGEMENT_OPERATION),
        )
    if row is None:
        raise EdgeConfigurationAcknowledgementError("configuration acknowledgement outbox item is unavailable")
    try:
        raw = bytes(row[0])
        payload = ConfigurationAcknowledgement.model_validate(parse_json_strict(raw))
        if canonical_bytes(payload.model_dump(mode="json")) != raw or canonical_sha256(
            payload.model_dump(mode="json")
        ) != str(row[1]):
            raise ValueError("payload integrity mismatch")
    except (TypeError, ValueError) as exc:
        raise EdgeConfigurationAcknowledgementError("configuration acknowledgement outbox is invalid") from exc
    return ConfigurationAcknowledgementOutboxItem(
        outbox_item_id=outbox_item_id,
        acknowledgement=payload,
        acknowledged=str(row[2]) == "ACKNOWLEDGED",
    )


def _validate_response(
    response: object,
    request: ContractEnvelope[ConfigurationAcknowledgement],
    scope: AgentInstallationScope,
) -> None:
    if not isinstance(response, ContractEnvelope) or not isinstance(
        response.payload, ConfigurationAcknowledgementResponse
    ):
        raise EdgeConfigurationAcknowledgementError("configuration acknowledgement response is invalid")
    definition = TRUST_CONTRACT_CATALOGUE.definition("configuration.acknowledgement_result")
    if definition is None:
        raise EdgeConfigurationAcknowledgementError("configuration acknowledgement result is not registered")
    try:
        response.canonical_bytes()
        validate_envelope_policy(
            response,
            definition,
            expected_direction=definition.direction,
            expected_payload_type=ConfigurationAcknowledgementResponse,
        )
    except (TypeError, ValueError) as exc:
        raise EdgeConfigurationAcknowledgementError("configuration acknowledgement response is invalid") from exc
    if (
        response.scope != scope
        or response.payload.request_message_id != request.message_id
        or response.payload.outbox_item_id != request.payload.outbox_item_id
    ):
        raise EdgeConfigurationAcknowledgementError("configuration acknowledgement response conflicts")


def _mark_acknowledged(
    database_path: str | Path,
    scope: AgentInstallationScope,
    item: ConfigurationAcknowledgementOutboxItem,
    response: ContractEnvelope[ConfigurationAcknowledgementResponse],
) -> None:
    document = response.payload.model_dump(mode="json")
    canonical = canonical_bytes(document)
    with EdgeOperationalStore(database_path) as store, store.transaction() as transaction:
        _require_scope(transaction, scope)
        row = transaction.execute(
            "SELECT state FROM outbox_operations WHERE outbox_item_id = ? AND agent_installation_id = ?",
            (item.outbox_item_id, scope.agent_installation_id),
        ).fetchone()
        if row is None:
            raise EdgeConfigurationAcknowledgementError("configuration acknowledgement outbox item is unavailable")
        existing = transaction.execute(
            "SELECT canonical_acknowledgement FROM acknowledgements WHERE outbox_item_id = ?",
            (item.outbox_item_id,),
        ).fetchone()
        if existing is None:
            transaction.execute(
                """INSERT INTO acknowledgements(
                       outbox_item_id, acknowledgement_schema_version, acknowledgement_digest,
                       canonical_acknowledgement, cloud_result_id, acknowledged_at, schema_version
                   ) VALUES (?, 1, ?, ?, NULL, ?, 1)""",
                (item.outbox_item_id, canonical_sha256(document), canonical, utc_now_text()),
            )
        elif bytes(existing[0]) != canonical:
            raise EdgeConfigurationAcknowledgementError("configuration acknowledgement receipt conflicts")
        if str(row[0]) != "ACKNOWLEDGED":
            transaction.execute(
                """UPDATE outbox_operations
                   SET state = 'ACKNOWLEDGED', acknowledged_at = ?, next_attempt_at = NULL
                   WHERE outbox_item_id = ?""",
                (utc_now_text(), item.outbox_item_id),
            )


__all__ = [
    "ConfigurationAcknowledgementOutboxItem",
    "ConfigurationAcknowledgementTransport",
    "EdgeConfigurationAcknowledgementError",
    "EdgeConfigurationAcknowledgementService",
]
