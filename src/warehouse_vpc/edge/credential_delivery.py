"""P1-027 receive-once RTSP credential delivery into protected local storage."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

from warehouse_vpc.contracts.canonical import canonical_bytes, canonical_sha256, parse_json_strict
from warehouse_vpc.contracts.catalogue import AgentCapabilityAdvertisement
from warehouse_vpc.contracts.credentials import (
    CredentialDeliveryRequest,
    CredentialDeliveryResponse,
)
from warehouse_vpc.contracts.envelope import ContractEnvelope, OperationReference
from warehouse_vpc.contracts.identity import IdentityKind, new_identity, require_identity
from warehouse_vpc.contracts.scope import AgentInstallationScope
from warehouse_vpc.edge.configuration import _paired_scope
from warehouse_vpc.edge.installation import EdgeInstallation, _bootstrap_record
from warehouse_vpc.edge.local_secrets import LocalSecretPurpose, LocalSecretRef, LocalSecretStore
from warehouse_vpc.edge.migrations import utc_now_text
from warehouse_vpc.edge.store import EdgeOperationalStore, EdgeTransaction


class EdgeCredentialDeliveryError(RuntimeError):
    """A credential delivery cannot complete without exposing secret material."""


class CredentialDeliveryTransport(Protocol):
    """Narrow mTLS HTTPS boundary; MQTT control messages never carry secrets."""

    def deliver(
        self, request: ContractEnvelope[CredentialDeliveryRequest]
    ) -> CredentialDeliveryResponse: ...


@dataclass(frozen=True, slots=True)
class ReceivedCredential:
    credential_id: str
    credential_version: int
    camera_id: str


class EdgeCredentialDeliveryService:
    def __init__(
        self,
        installation: EdgeInstallation,
        transport: CredentialDeliveryTransport,
        secrets: LocalSecretStore,
        advertisement: AgentCapabilityAdvertisement,
        *,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._installation = installation
        self._transport = transport
        self._secrets = secrets
        self._advertisement = advertisement
        self._now = now or (lambda: datetime.now(UTC))

    def receive(
        self,
        *,
        credential_id: str,
        camera_id: str,
        refresh: bool = False,
        _lease_already_held: bool = False,
    ) -> ReceivedCredential:
        credential_id = require_identity(credential_id, IdentityKind.CREDENTIAL)
        camera_id = require_identity(camera_id, IdentityKind.CAMERA)
        if _lease_already_held:
            return self._receive(credential_id=credential_id, camera_id=camera_id, refresh=refresh)
        with self._installation.new_lease():
            return self._receive(credential_id=credential_id, camera_id=camera_id, refresh=refresh)

    def _receive(
        self, *, credential_id: str, camera_id: str, refresh: bool
    ) -> ReceivedCredential:
        record = _bootstrap_record(self._installation.paths)
        self._installation.record = record
        scope = _paired_scope(record)
        request = self._request(scope, credential_id, camera_id, refresh=refresh)
        if isinstance(request, ReceivedCredential):
            return request
        try:
            response = self._transport.deliver(request)
        except Exception as exc:
            raise EdgeCredentialDeliveryError("credential delivery transport is unavailable") from exc
        _validate_response(response, request, scope)
        payload = response
        if payload.credential_id != credential_id or payload.camera_id != camera_id:
            raise EdgeCredentialDeliveryError("credential delivery response is invalid")
        self._admit_camera(scope, payload.camera_id)
        try:
            self._secrets.replace(
                LocalSecretRef(scope.agent_installation_id, LocalSecretPurpose.RTSP_CREDENTIAL),
                payload.secret_bytes(),
            )
        except Exception as exc:
            raise EdgeCredentialDeliveryError("credential local protection is unavailable") from exc
        try:
            self._persist(scope, request, payload)
        except (sqlite3.Error, OSError) as exc:
            raise EdgeCredentialDeliveryError("credential delivery receipt is unavailable") from exc
        return ReceivedCredential(credential_id, payload.credential_version, camera_id)

    def _admit_camera(
        self, scope: AgentInstallationScope, camera_id: str
    ) -> None:
        """Durably reserve the one-camera secret slot before Keychain replacement."""

        with (
            EdgeOperationalStore(self._installation.paths.database_path) as store,
            store.transaction() as tx,
        ):
            _require_scope(tx, scope)
            rows = tx.execute(
                """SELECT camera_id, agent_installation_id, organization_id, facility_id
                   FROM cameras ORDER BY camera_id LIMIT 2"""
            ).fetchall()
            if not rows:
                tx.execute(
                    """INSERT INTO cameras(
                           camera_id, agent_installation_id, organization_id,
                           facility_id, schema_version, created_at
                       ) VALUES (?, ?, ?, ?, 1, ?)""",
                    (
                        camera_id,
                        scope.agent_installation_id,
                        scope.organization_id,
                        scope.facility_id,
                        utc_now_text(),
                    ),
                )
                return
            expected = (
                camera_id,
                scope.agent_installation_id,
                scope.organization_id,
                scope.facility_id,
            )
            if len(rows) != 1 or tuple(str(value) for value in rows[0]) != expected:
                raise EdgeCredentialDeliveryError(
                    "credential camera binding conflicts"
                )

    def _request(
        self,
        scope: AgentInstallationScope,
        credential_id: str,
        camera_id: str,
        *,
        refresh: bool,
    ) -> ContractEnvelope[CredentialDeliveryRequest] | ReceivedCredential:
        with (
            EdgeOperationalStore(self._installation.paths.database_path) as store,
            store.transaction() as tx,
        ):
            _require_scope(tx, scope)
            existing = tx.execute(
                """SELECT operation_id, canonical_payload FROM credential_delivery_requests
                   WHERE credential_id = ? AND camera_id = ? AND agent_installation_id = ?
                     AND state = 'PENDING'""",
                (credential_id, camera_id, scope.agent_installation_id),
            ).fetchone()
            if existing is None:
                received = tx.execute(
                    """SELECT credential_version FROM credential_metadata
                       WHERE credential_id = ? AND camera_id = ? AND agent_installation_id = ?
                         AND status = 'RECEIVED'
                       ORDER BY credential_version DESC LIMIT 1""",
                    (credential_id, camera_id, scope.agent_installation_id),
                ).fetchone()
                if received is not None and not refresh:
                    return ReceivedCredential(credential_id, int(received[0]), camera_id)
                payload = CredentialDeliveryRequest(
                    credential_id=credential_id,
                    camera_id=camera_id,
                    correlation_id=new_identity(IdentityKind.CORRELATION),
                    advertisement=self._advertisement,
                )
                canonical = canonical_bytes(payload.model_dump(mode="json"))
                operation_id = new_identity(IdentityKind.OPERATION)
                now = utc_now_text()
                tx.execute(
                    """INSERT INTO credential_delivery_requests(
                       operation_id, credential_id, camera_id, agent_installation_id, organization_id,
                       facility_id, canonical_payload, payload_digest, state, received_version,
                       created_at, updated_at, schema_version
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'PENDING', NULL, ?, ?, 1)""",
                    (
                        operation_id,
                        credential_id,
                        camera_id,
                        scope.agent_installation_id,
                        scope.organization_id,
                        scope.facility_id,
                        canonical,
                        canonical_sha256(payload.model_dump(mode="json")),
                        now,
                        now,
                    ),
                )
            else:
                operation_id, raw_payload = existing
                payload = CredentialDeliveryRequest.model_validate(
                    parse_json_strict(bytes(raw_payload))
                )
            return ContractEnvelope[CredentialDeliveryRequest].create(
                contract_name="credential.delivery",
                schema_version=1,
                operation=OperationReference(
                    kind="credential_delivery", identity=str(operation_id)
                ),
                scope=scope,
                payload=payload,
                produced_at=self._now(),
            )

    def _persist(
        self,
        scope: AgentInstallationScope,
        request: ContractEnvelope[CredentialDeliveryRequest],
        payload: CredentialDeliveryResponse,
    ) -> None:
        with (
            EdgeOperationalStore(self._installation.paths.database_path) as store,
            store.transaction() as tx,
        ):
            _require_scope(tx, scope)
            camera = tx.execute(
                """SELECT agent_installation_id, organization_id, facility_id
                   FROM cameras WHERE camera_id = ?""",
                (payload.camera_id,),
            ).fetchone()
            if camera is None or tuple(str(value) for value in camera) != (
                scope.agent_installation_id,
                scope.organization_id,
                scope.facility_id,
            ):
                raise EdgeCredentialDeliveryError(
                    "credential camera binding conflicts"
                )
            existing = tx.execute(
                """SELECT camera_id, agent_installation_id, organization_id, facility_id FROM credential_metadata
                   WHERE credential_id = ? AND credential_version = ?""",
                (payload.credential_id, payload.credential_version),
            ).fetchone()
            if existing is None:
                tx.execute(
                    """INSERT INTO credential_metadata(
                       credential_id, credential_version, agent_installation_id, organization_id, facility_id,
                       camera_id, status, received_at, revoked_at, updated_at, schema_version
                    ) VALUES (?, ?, ?, ?, ?, ?, 'RECEIVED', ?, NULL, ?, 1)""",
                    (
                        payload.credential_id,
                        payload.credential_version,
                        scope.agent_installation_id,
                        scope.organization_id,
                        scope.facility_id,
                        payload.camera_id,
                        utc_now_text(),
                        utc_now_text(),
                    ),
                )
            elif tuple(str(value) for value in existing) != (
                payload.camera_id,
                scope.agent_installation_id,
                scope.organization_id,
                scope.facility_id,
            ):
                raise EdgeCredentialDeliveryError("credential delivery receipt conflicts")
            tx.execute(
                """UPDATE credential_delivery_requests SET state = 'RECEIVED', received_version = ?, updated_at = ?
                   WHERE operation_id = ? AND state = 'PENDING'""",
                (payload.credential_version, utc_now_text(), request.operation.identity),
            )


def _require_scope(tx: EdgeTransaction, scope: AgentInstallationScope) -> None:
    row = tx.execute(
        "SELECT pairing_state, organization_id, facility_id, site_agent_id FROM agent_installations WHERE agent_installation_id = ?",
        (scope.agent_installation_id,),
    ).fetchone()
    if row is None or tuple(str(value) for value in row) != (
        "PAIRED",
        scope.organization_id,
        scope.facility_id,
        scope.site_agent_id,
    ):
        raise EdgeCredentialDeliveryError("local credential delivery scope is inconsistent")


def _validate_response(
    response: CredentialDeliveryResponse,
    request: ContractEnvelope[CredentialDeliveryRequest],
    scope: AgentInstallationScope,
) -> None:
    if not isinstance(response, CredentialDeliveryResponse):
        raise EdgeCredentialDeliveryError("credential delivery response is invalid")
    if (
        response.scope != scope
        or response.request_message_id != request.message_id
    ):
        raise EdgeCredentialDeliveryError("credential delivery response is invalid")


__all__ = [
    "CredentialDeliveryTransport",
    "EdgeCredentialDeliveryError",
    "EdgeCredentialDeliveryService",
    "ReceivedCredential",
]
