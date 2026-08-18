"""P1-024 authenticated configuration polling and atomic edge application."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, Protocol

from warehouse_vpc.contracts.canonical import canonical_bytes, canonical_sha256, parse_json_strict
from warehouse_vpc.contracts.catalogue import AgentCapabilityAdvertisement
from warehouse_vpc.contracts.configuration import (
    ActiveConfiguration,
    ConfigurationAcknowledgement,
    ConfigurationBundle,
    ConfigurationDelivery,
    ConfigurationNoChange,
    ConfigurationPollRequest,
    ConfigurationPollResponse,
    ConfigurationUpgradeRequired,
)
from warehouse_vpc.contracts.envelope import ContractEnvelope, OperationReference
from warehouse_vpc.contracts.errors import ErrorCode, SafeContractError
from warehouse_vpc.contracts.identity import IdentityKind, new_identity
from warehouse_vpc.contracts.scope import AgentInstallationScope
from warehouse_vpc.contracts.trust import TRUST_CONTRACT_CATALOGUE, validate_envelope_policy
from warehouse_vpc.edge.installation import (
    EdgeInstallation,
    InstallationPairingState,
    InstallationRecord,
    _bootstrap_record,
)
from warehouse_vpc.edge.migrations import utc_now_text
from warehouse_vpc.edge.store import EdgeOperationalStore, EdgeTransaction


class EdgeConfigurationError(RuntimeError):
    """The local agent cannot safely poll or apply configuration."""


class ConfigurationPollingUnavailable(EdgeConfigurationError):
    """The caller may retry without altering its active configuration."""


class _ConfigurationRejected(EdgeConfigurationError):
    """Private local validation outcome that maps to one safe public error."""

    def __init__(self, code: ErrorCode) -> None:
        self.code = code
        super().__init__(code.value)


class ConfigurationPollTransport(Protocol):
    """Authenticated outbound control transport, implemented by MQTT delivery."""

    def poll(
        self,
        request: ContractEnvelope[ConfigurationPollRequest],
    ) -> ContractEnvelope[ConfigurationPollResponse]: ...


@dataclass(frozen=True, slots=True)
class ConfigurationApplicationResult:
    """A secret-safe local outcome; P1-025 later reports it to the cloud."""

    status: Literal["NO_CHANGE", "APPLIED", "REJECTED"]
    active_configuration: ActiveConfiguration | None
    error: SafeContractError | None = None
    attempted_configuration: ActiveConfiguration | None = None
    prior_active_configuration: ActiveConfiguration | None = None
    occurred_at: datetime | None = None
    correlation_id: str | None = None
    advertisement: AgentCapabilityAdvertisement | None = None
    outbox_item_id: str | None = None

    def __post_init__(self) -> None:
        if self.status == "REJECTED":
            if self.error is None:
                raise ValueError("a rejected configuration result requires a safe error")
        elif self.error is not None:
            raise ValueError("a successful configuration result cannot include an error")


def _before_configuration_apply_commit() -> None:
    """Private fail-only seam used by the crash-atomicity test."""


class EdgeConfigurationService:
    """Poll current desired state and atomically swap only a validated bundle."""

    def __init__(
        self,
        installation: EdgeInstallation,
        transport: ConfigurationPollTransport,
        advertisement: AgentCapabilityAdvertisement,
        *,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._installation = installation
        self._transport = transport
        self._advertisement = advertisement
        self._now = now or (lambda: datetime.now(UTC))

    def poll_and_apply(self) -> ConfigurationApplicationResult:
        """Preserve a complete active bundle for every poll, rejection, and crash."""

        with self._installation.new_lease():
            record = _bootstrap_record(self._installation.paths)
            self._installation.record = record
            scope = _paired_scope(record)
            active = _load_active_configuration(self._installation.paths.database_path, scope)
            request = ContractEnvelope[ConfigurationPollRequest].create(
                contract_name="configuration.poll",
                schema_version=1,
                operation=OperationReference(
                    kind="configuration_poll",
                    identity=new_identity(IdentityKind.OPERATION),
                ),
                scope=scope,
                payload=ConfigurationPollRequest(
                    correlation_id=new_identity(IdentityKind.CORRELATION),
                    advertisement=self._advertisement,
                    active_configuration=active,
                ),
                produced_at=self._now(),
            )
            try:
                response = self._transport.poll(request)
            except ConfigurationPollingUnavailable:
                raise
            except Exception as exc:
                raise ConfigurationPollingUnavailable("configuration transport is unavailable") from exc
            validation_error = _validate_poll_response(response, request, scope)
            if validation_error is not None:
                return ConfigurationApplicationResult(
                    status="REJECTED",
                    active_configuration=active,
                    error=validation_error,
                )
            result = response.payload.result
            if isinstance(result, ConfigurationNoChange):
                return ConfigurationApplicationResult(status="NO_CHANGE", active_configuration=active)
            if isinstance(result, ConfigurationUpgradeRequired):
                return ConfigurationApplicationResult(
                    status="REJECTED",
                    active_configuration=active,
                    error=result.compatibility.error,
                )
            if not isinstance(result, ConfigurationDelivery):
                return ConfigurationApplicationResult(
                    status="REJECTED",
                    active_configuration=active,
                    error=_safe_error(ErrorCode.INVALID_REQUEST, request),
                )
            return self._apply_delivery(scope, request, result, active)

    def _apply_delivery(
        self,
        scope: AgentInstallationScope,
        request: ContractEnvelope[ConfigurationPollRequest],
        delivery: ConfigurationDelivery,
        prior_active_configuration: ActiveConfiguration | None,
    ) -> ConfigurationApplicationResult:
        attempted = ActiveConfiguration(
            configuration_bundle_id=delivery.bundle.configuration_bundle_id,
            content_digest=delivery.bundle.content_digest,
        )
        error = _validate_delivery(delivery, scope, self._advertisement, request)
        if error is not None:
            return ConfigurationApplicationResult(
                status="REJECTED",
                active_configuration=prior_active_configuration,
                error=error,
                attempted_configuration=attempted,
                prior_active_configuration=prior_active_configuration,
                occurred_at=self._now(),
                correlation_id=request.payload.correlation_id,
                advertisement=request.payload.advertisement,
            )
        try:
            acknowledgement = ConfigurationAcknowledgement(
                outbox_item_id=new_identity(IdentityKind.OUTBOX_ITEM),
                configuration_bundle_id=attempted.configuration_bundle_id,
                content_digest=attempted.content_digest,
                result="APPLIED",
                applied_at=self._now(),
                active_configuration=attempted,
                prior_active_configuration=prior_active_configuration,
                correlation_id=request.payload.correlation_id,
                advertisement=request.payload.advertisement,
            )
            active = _store_and_activate(
                self._installation.paths.database_path,
                scope,
                delivery.bundle,
                acknowledgement=acknowledgement,
            )
        except _ConfigurationRejected as exc:
            return ConfigurationApplicationResult(
                status="REJECTED",
                active_configuration=_load_active_configuration(self._installation.paths.database_path, scope),
                error=_safe_error(exc.code, request),
                attempted_configuration=attempted,
                prior_active_configuration=prior_active_configuration,
                occurred_at=self._now(),
                correlation_id=request.payload.correlation_id,
                advertisement=request.payload.advertisement,
            )
        except EdgeConfigurationError:
            raise
        except Exception as exc:
            raise EdgeConfigurationError("configuration could not be applied atomically") from exc
        return ConfigurationApplicationResult(
            status="APPLIED",
            active_configuration=active,
            attempted_configuration=attempted,
            prior_active_configuration=prior_active_configuration,
            occurred_at=self._now(),
            correlation_id=request.payload.correlation_id,
            advertisement=request.payload.advertisement,
            outbox_item_id=acknowledgement.outbox_item_id,
        )


def _paired_scope(record: InstallationRecord) -> AgentInstallationScope:
    if (
        record.pairing_state is not InstallationPairingState.PAIRED
        or record.organization_id is None
        or record.facility_id is None
        or record.site_agent_id is None
    ):
        raise EdgeConfigurationError("only a paired installation can poll configuration")
    return AgentInstallationScope(
        organization_id=record.organization_id,
        facility_id=record.facility_id,
        site_agent_id=record.site_agent_id,
        agent_installation_id=record.installation_id,
    )


def _safe_error(
    code: ErrorCode,
    request: ContractEnvelope[ConfigurationPollRequest],
) -> SafeContractError:
    return SafeContractError.create(code, request.payload.correlation_id)


def _validate_poll_response(
    response: object,
    request: ContractEnvelope[ConfigurationPollRequest],
    scope: AgentInstallationScope,
) -> SafeContractError | None:
    if not isinstance(response, ContractEnvelope) or not isinstance(
        response.payload, ConfigurationPollResponse
    ):
        return _safe_error(ErrorCode.INVALID_REQUEST, request)
    definition = TRUST_CONTRACT_CATALOGUE.definition("configuration.poll_result")
    if definition is None:
        raise EdgeConfigurationError("configuration polling response contract is not registered")
    try:
        response.canonical_bytes()
    except ValueError:
        return _safe_error(ErrorCode.INTEGRITY_CONFLICT, request)
    try:
        validate_envelope_policy(
            response,
            definition,
            expected_direction=definition.direction,
            expected_payload_type=ConfigurationPollResponse,
        )
    except (TypeError, ValueError):
        return _safe_error(ErrorCode.INTEGRITY_CONFLICT, request)
    if response.scope != scope:
        return _safe_error(ErrorCode.FORBIDDEN, request)
    if response.payload.request_message_id != request.message_id:
        return _safe_error(ErrorCode.CONFLICT, request)
    return None


def _validate_delivery(
    delivery: ConfigurationDelivery,
    scope: AgentInstallationScope,
    advertisement: AgentCapabilityAdvertisement,
    request: ContractEnvelope[ConfigurationPollRequest],
) -> SafeContractError | None:
    bundle = delivery.bundle
    if delivery.bundle_digest != canonical_sha256(bundle.as_json()):
        return _safe_error(ErrorCode.INTEGRITY_CONFLICT, request)
    if bundle.scope != scope:
        return _safe_error(ErrorCode.FORBIDDEN, request)
    support = advertisement.support_for("configuration.bundle")
    if support is None or not any(
        bundle.draft.compatibility.accepts_schema_version(version)
        for version in support.schema_versions
    ):
        return _safe_error(ErrorCode.UNSUPPORTED_SCHEMA, request)
    if not set(bundle.draft.compatibility.required_capabilities).issubset(
        advertisement.capabilities
    ):
        return _safe_error(ErrorCode.UNSUPPORTED_CAPABILITY, request)
    return None


def _load_active_configuration(
    database_path: str | Path,
    scope: AgentInstallationScope,
) -> ActiveConfiguration | None:
    with EdgeOperationalStore(database_path) as store:
        row = store.fetch_one(
            """SELECT bundle.configuration_bundle_id, bundle.payload_digest,
                      bundle.canonical_payload
               FROM bundle_pointers AS pointer
               JOIN configuration_bundles AS bundle
                 ON bundle.agent_installation_id = pointer.agent_installation_id
                AND bundle.configuration_bundle_id = pointer.active_bundle_id
               WHERE pointer.agent_installation_id = ?""",
            (scope.agent_installation_id,),
        )
    if row is None:
        return None
    bundle = _stored_bundle(row)
    if bundle.scope != scope:
        raise EdgeConfigurationError("stored active configuration scope is inconsistent")
    return ActiveConfiguration(
        configuration_bundle_id=bundle.configuration_bundle_id,
        content_digest=bundle.content_digest,
    )


def _stored_bundle(row: tuple[object, ...]) -> ConfigurationBundle:
    try:
        stored_digest = str(row[1])
        raw_value = row[2]
        if not isinstance(raw_value, (bytes, bytearray)):
            raise TypeError("stored configuration payload is not bytes")
        raw = bytes(raw_value)
        parsed = parse_json_strict(raw)
        bundle = ConfigurationBundle.model_validate(parsed)
        if canonical_bytes(bundle.as_json()) != raw or canonical_sha256(bundle.as_json()) != stored_digest:
            raise ValueError("stored configuration bytes are not canonical")
        return bundle
    except (TypeError, ValueError) as exc:
        raise EdgeConfigurationError("stored configuration is invalid") from exc


def _store_and_activate(
    database_path: str | Path,
    scope: AgentInstallationScope,
    bundle: ConfigurationBundle,
    *,
    acknowledgement: ConfigurationAcknowledgement,
) -> ActiveConfiguration:
    canonical_bundle = canonical_bytes(bundle.as_json())
    bundle_digest = canonical_sha256(bundle.as_json())
    received_at = utc_now_text()
    with EdgeOperationalStore(database_path) as store, store.transaction() as transaction:
        _validate_local_scope(transaction, scope)
        _validate_local_references(transaction, scope, bundle)
        existing = transaction.execute(
            """SELECT payload_digest, canonical_payload, organization_id, facility_id,
                      configuration_version, schema_version
               FROM configuration_bundles
               WHERE agent_installation_id = ? AND configuration_bundle_id = ?""",
            (scope.agent_installation_id, bundle.configuration_bundle_id),
        ).fetchone()
        if existing is None:
            transaction.execute(
                """INSERT INTO configuration_bundles(
                       configuration_bundle_id, agent_installation_id, organization_id,
                       facility_id, configuration_version, schema_version, payload_digest,
                       canonical_payload, received_at
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    bundle.configuration_bundle_id,
                    scope.agent_installation_id,
                    scope.organization_id,
                    scope.facility_id,
                    bundle.configuration_version,
                    1,
                    bundle_digest,
                    canonical_bundle,
                    received_at,
                ),
            )
        elif (
            str(existing[0]) != bundle_digest
            or bytes(existing[1]) != canonical_bundle
            or str(existing[2]) != scope.organization_id
            or str(existing[3]) != scope.facility_id
            or int(existing[4]) != bundle.configuration_version
            or int(existing[5]) != 1
        ):
            raise EdgeConfigurationError("configuration identity conflicts with durable history")

        pointer = transaction.execute(
            """SELECT active_bundle_id FROM bundle_pointers
               WHERE agent_installation_id = ?""",
            (scope.agent_installation_id,),
        ).fetchone()
        if pointer is None:
            transaction.execute(
                """INSERT INTO bundle_pointers(
                       agent_installation_id, active_bundle_id, previous_bundle_id,
                       updated_at, schema_version
                   ) VALUES (?, ?, NULL, ?, 1)""",
                (scope.agent_installation_id, bundle.configuration_bundle_id, received_at),
            )
        elif str(pointer[0]) != bundle.configuration_bundle_id:
            transaction.execute(
                """UPDATE bundle_pointers
                   SET active_bundle_id = ?, previous_bundle_id = ?, updated_at = ?
                   WHERE agent_installation_id = ?""",
                (
                    bundle.configuration_bundle_id,
                    str(pointer[0]) if pointer[0] is not None else None,
                    received_at,
                    scope.agent_installation_id,
                ),
            )
        _insert_configuration_acknowledgement_outbox(transaction, scope, acknowledgement, received_at)
        _before_configuration_apply_commit()
    return ActiveConfiguration(
        configuration_bundle_id=bundle.configuration_bundle_id,
        content_digest=bundle.content_digest,
    )


def _insert_configuration_acknowledgement_outbox(
    transaction: EdgeTransaction,
    scope: AgentInstallationScope,
    acknowledgement: ConfigurationAcknowledgement,
    created_at: str,
) -> None:
    """Make applied state and its required acknowledgement one SQLite commit."""

    payload = acknowledgement.model_dump(mode="json")
    canonical = canonical_bytes(payload)
    digest = canonical_sha256(payload)
    existing = transaction.execute(
        "SELECT canonical_payload FROM outbox_operations WHERE outbox_item_id = ?",
        (acknowledgement.outbox_item_id,),
    ).fetchone()
    if existing is not None:
        if bytes(existing[0]) != canonical:
            raise EdgeConfigurationError("configuration acknowledgement outbox conflicts")
        return
    transaction.execute(
        """INSERT INTO outbox_operations(
               outbox_item_id, agent_installation_id, organization_id, facility_id,
               camera_id, operation_kind, operation_schema_version,
               referenced_resource_kind, referenced_resource_id, payload_digest,
               canonical_payload, state, attempt_count, next_attempt_at,
               last_error_code, last_error_correlation_id, last_error_retryable,
               created_at, acknowledged_at, schema_version
           ) VALUES (?, ?, ?, ?, NULL, 'configuration.acknowledgement', 1,
                     'configuration_bundle', ?, ?, ?, 'PENDING', 0, NULL,
                     NULL, NULL, NULL, ?, NULL, 1)""",
        (
            acknowledgement.outbox_item_id,
            scope.agent_installation_id,
            scope.organization_id,
            scope.facility_id,
            acknowledgement.configuration_bundle_id,
            digest,
            canonical,
            created_at,
        ),
    )


def _validate_local_scope(transaction: EdgeTransaction, scope: AgentInstallationScope) -> None:
    row = transaction.execute(
        """SELECT pairing_state, organization_id, facility_id, site_agent_id
           FROM agent_installations WHERE agent_installation_id = ?""",
        (scope.agent_installation_id,),
    ).fetchone()
    if row is None or (
        str(row[0]) != InstallationPairingState.PAIRED.value
        or str(row[1]) != scope.organization_id
        or str(row[2]) != scope.facility_id
        or str(row[3]) != scope.site_agent_id
    ):
        raise EdgeConfigurationError("local installation scope is inconsistent")


def _validate_local_references(
    transaction: EdgeTransaction,
    scope: AgentInstallationScope,
    bundle: ConfigurationBundle,
) -> None:
    for camera_id in bundle.draft.camera_ids:
        row = transaction.execute(
            """SELECT 1 FROM cameras
               WHERE camera_id = ? AND agent_installation_id = ?
                 AND organization_id = ? AND facility_id = ?""",
            (camera_id, scope.agent_installation_id, scope.organization_id, scope.facility_id),
        ).fetchone()
        if row is None:
            raise _ConfigurationRejected(ErrorCode.NOT_FOUND)
    for credential_id in bundle.draft.credential_ids:
        row = transaction.execute(
            """SELECT 1 FROM credential_metadata
               WHERE credential_id = ? AND agent_installation_id = ?
                 AND organization_id = ? AND facility_id = ? AND status = 'RECEIVED'""",
            (credential_id, scope.agent_installation_id, scope.organization_id, scope.facility_id),
        ).fetchone()
        if row is None:
            raise _ConfigurationRejected(ErrorCode.NOT_FOUND)


__all__ = [
    "ConfigurationApplicationResult",
    "ConfigurationPollTransport",
    "ConfigurationPollingUnavailable",
    "EdgeConfigurationError",
    "EdgeConfigurationService",
]
