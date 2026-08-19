"""P1-028 authenticated credential replacement and revocation convergence."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

from warehouse_vpc.contracts.canonical import canonical_bytes, parse_json_strict
from warehouse_vpc.contracts.catalogue import AgentCapabilityAdvertisement
from warehouse_vpc.contracts.credentials import (
    CredentialLifecycleRequest,
    CredentialLifecycleResponse,
)
from warehouse_vpc.contracts.envelope import ContractEnvelope, OperationReference
from warehouse_vpc.contracts.identity import IdentityKind, new_identity, require_identity
from warehouse_vpc.contracts.scope import AgentInstallationScope
from warehouse_vpc.edge.configuration import _paired_scope
from warehouse_vpc.edge.credential_delivery import EdgeCredentialDeliveryService
from warehouse_vpc.edge.installation import EdgeInstallation, _bootstrap_record
from warehouse_vpc.edge.local_secrets import LocalSecretPurpose, LocalSecretRef, LocalSecretStore
from warehouse_vpc.edge.migrations import utc_now_text
from warehouse_vpc.edge.store import EdgeOperationalStore, EdgeTransaction


class EdgeCredentialLifecycleError(RuntimeError):
    """A credential lifecycle operation could not safely converge."""


class CredentialLifecycleTransport(Protocol):
    """Narrow mTLS HTTPS no-secret status boundary for one paired credential."""

    def reconcile(
        self, request: ContractEnvelope[CredentialLifecycleRequest]
    ) -> CredentialLifecycleResponse: ...


@dataclass(frozen=True, slots=True)
class CredentialLifecycleResult:
    credential_id: str
    camera_id: str
    status: str
    credential_version: int | None


class EdgeCredentialLifecycleService:
    def __init__(
        self,
        installation: EdgeInstallation,
        transport: CredentialLifecycleTransport,
        delivery: EdgeCredentialDeliveryService,
        secrets: LocalSecretStore,
        advertisement: AgentCapabilityAdvertisement,
        *,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._installation = installation
        self._transport = transport
        self._delivery = delivery
        self._secrets = secrets
        self._advertisement = advertisement
        self._now = now or (lambda: datetime.now(UTC))

    def reconcile(self, *, credential_id: str, camera_id: str) -> CredentialLifecycleResult:
        credential_id = require_identity(credential_id, IdentityKind.CREDENTIAL)
        camera_id = require_identity(camera_id, IdentityKind.CAMERA)
        with self._installation.new_lease():
            record = _bootstrap_record(self._installation.paths)
            self._installation.record = record
            scope = _paired_scope(record)
            request = self._request(scope, credential_id, camera_id)
            try:
                response = self._transport.reconcile(request)
            except Exception as exc:
                raise EdgeCredentialLifecycleError("credential lifecycle transport is unavailable") from exc
            _validate_response(response, request, scope)
            if response.credential_id != credential_id or response.camera_id != camera_id:
                raise EdgeCredentialLifecycleError("credential lifecycle response is invalid")
            if response.status == "ACTIVE":
                if response.credential_version is None:
                    raise EdgeCredentialLifecycleError("credential lifecycle response is invalid")
                local_version = self._received_version(scope, credential_id, camera_id)
                if local_version != response.credential_version:
                    received = self._delivery.receive(
                        credential_id=credential_id,
                        camera_id=camera_id,
                        refresh=True,
                        _lease_already_held=True,
                    )
                    if received.credential_version != response.credential_version:
                        raise EdgeCredentialLifecycleError("credential delivery did not converge")
                self._complete(request.operation.identity, "ACTIVE", response.credential_version)
                return CredentialLifecycleResult(credential_id, camera_id, "ACTIVE", response.credential_version)
            if response.credential_version is not None:
                raise EdgeCredentialLifecycleError("credential lifecycle response is invalid")
            try:
                self._secrets.remove(
                    LocalSecretRef(scope.agent_installation_id, LocalSecretPurpose.RTSP_CREDENTIAL)
                )
            except Exception as exc:
                raise EdgeCredentialLifecycleError("credential local protection is unavailable") from exc
            self._mark_removed(scope, request.operation.identity, credential_id, camera_id)
            return CredentialLifecycleResult(credential_id, camera_id, "REVOKED", None)

    def _request(
        self, scope: AgentInstallationScope, credential_id: str, camera_id: str
    ) -> ContractEnvelope[CredentialLifecycleRequest]:
        with (
            EdgeOperationalStore(self._installation.paths.database_path) as store,
            store.transaction() as tx,
        ):
            _require_scope(tx, scope)
            row = tx.execute(
                """SELECT operation_id, canonical_payload FROM credential_lifecycle_requests
                   WHERE credential_id = ? AND camera_id = ? AND agent_installation_id = ?
                     AND state = 'PENDING'""",
                (credential_id, camera_id, scope.agent_installation_id),
            ).fetchone()
            if row is None:
                payload = CredentialLifecycleRequest(
                    credential_id=credential_id, camera_id=camera_id,
                    correlation_id=new_identity(IdentityKind.CORRELATION),
                    advertisement=self._advertisement,
                )
                operation_id = new_identity(IdentityKind.OPERATION)
                tx.execute(
                    """INSERT INTO credential_lifecycle_requests(
                       operation_id, credential_id, camera_id, agent_installation_id, organization_id,
                       facility_id, canonical_payload, state, created_at, updated_at, schema_version
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 'PENDING', ?, ?, 1)""",
                    (operation_id, credential_id, camera_id, scope.agent_installation_id,
                     scope.organization_id, scope.facility_id,
                     canonical_bytes(payload.model_dump(mode="json")),
                     utc_now_text(), utc_now_text()),
                )
            else:
                operation_id, raw_payload = row
                payload = CredentialLifecycleRequest.model_validate(
                    parse_json_strict(bytes(raw_payload))
                )
            return ContractEnvelope[CredentialLifecycleRequest].create(
                contract_name="credential.lifecycle", schema_version=1,
                operation=OperationReference(kind="credential_lifecycle", identity=str(operation_id)),
                scope=scope, payload=payload, produced_at=self._now(),
            )

    def _received_version(self, scope: AgentInstallationScope, credential_id: str, camera_id: str) -> int | None:
        with EdgeOperationalStore(self._installation.paths.database_path) as store:
            row = store.fetch_one(
                """SELECT MAX(credential_version) FROM credential_metadata
                   WHERE credential_id = ? AND camera_id = ? AND agent_installation_id = ?
                     AND organization_id = ? AND facility_id = ? AND status = 'RECEIVED'""",
                (credential_id, camera_id, scope.agent_installation_id, scope.organization_id, scope.facility_id),
            )
        return None if row is None or row[0] is None else int(row[0])

    def _complete(self, operation_id: str, status: str, version: int) -> None:
        with (
            EdgeOperationalStore(self._installation.paths.database_path) as store,
            store.transaction() as tx,
        ):
            tx.execute(
                """UPDATE credential_lifecycle_requests SET state = 'COMPLETED', result_status = ?,
                   result_version = ?, updated_at = ? WHERE operation_id = ?""",
                (status, version, utc_now_text(), operation_id),
            )

    def _mark_removed(self, scope: AgentInstallationScope, operation_id: str, credential_id: str, camera_id: str) -> None:
        with (
            EdgeOperationalStore(self._installation.paths.database_path) as store,
            store.transaction() as tx,
        ):
            _require_scope(tx, scope)
            now = utc_now_text()
            tx.execute(
                """UPDATE credential_metadata SET status = 'REMOVED', revoked_at = ?, updated_at = ?
                   WHERE credential_id = ? AND camera_id = ? AND agent_installation_id = ?
                     AND organization_id = ? AND facility_id = ? AND status = 'RECEIVED'""",
                (now, now, credential_id, camera_id, scope.agent_installation_id,
                 scope.organization_id, scope.facility_id),
            )
            tx.execute(
                """UPDATE credential_lifecycle_requests SET state = 'COMPLETED', result_status = 'REVOKED',
                   result_version = NULL, updated_at = ? WHERE operation_id = ?""",
                (now, operation_id),
            )


def _require_scope(tx: EdgeTransaction, scope: AgentInstallationScope) -> None:
    row = tx.execute(
        "SELECT pairing_state, organization_id, facility_id, site_agent_id FROM agent_installations WHERE agent_installation_id = ?",
        (scope.agent_installation_id,),
    ).fetchone()
    if row is None or tuple(str(value) for value in row) != (
        "PAIRED", scope.organization_id, scope.facility_id, scope.site_agent_id,
    ):
        raise EdgeCredentialLifecycleError("local credential lifecycle scope is inconsistent")


def _validate_response(
    response: CredentialLifecycleResponse,
    request: ContractEnvelope[CredentialLifecycleRequest],
    scope: AgentInstallationScope,
) -> None:
    if (
        not isinstance(response, CredentialLifecycleResponse)
        or response.scope != scope
        or response.request_message_id != request.message_id
    ):
        raise EdgeCredentialLifecycleError("credential lifecycle response is invalid")


__all__ = [
    "CredentialLifecycleResult",
    "CredentialLifecycleTransport",
    "EdgeCredentialLifecycleError",
    "EdgeCredentialLifecycleService",
]
