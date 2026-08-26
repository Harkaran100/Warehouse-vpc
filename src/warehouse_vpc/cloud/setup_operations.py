"""Bounded, edge-polled camera setup operation ledger for Phase 2.

This module only authorizes and persists finite requests.  It intentionally
does not open a source, resolve a credential secret, issue a media URL, or
provide an edge transport endpoint; P2-014 will consume its request/result
contracts through an authenticated polling boundary.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import cast

import sqlalchemy as sa

from warehouse_vpc.cloud.access import ProtectedActionExecutor
from warehouse_vpc.cloud.audit import AuditPayload, AuditTarget
from warehouse_vpc.cloud.auth import AuthenticatedHumanSession
from warehouse_vpc.cloud.authorization import HumanAction
from warehouse_vpc.cloud.evidence import EvidenceObjectKind, EvidenceVerificationState
from warehouse_vpc.cloud.repositories import (
    CloudRepositoryStore,
    CloudRepositoryTransaction,
    RepositoryConflictError,
    RepositoryNotFoundError,
)
from warehouse_vpc.cloud.schema import (
    camera_credentials,
    camera_setup_operations,
    evidence_manifests,
)
from warehouse_vpc.contracts.canonical import JsonValue, canonical_sha256
from warehouse_vpc.contracts.identity import IdentityKind, require_identity
from warehouse_vpc.contracts.live import (
    CredentialReference,
    SetupOperationRequest,
    SetupOperationResult,
    SetupOperationTerminalState,
    SetupSnapshotRequest,
    SetupSnapshotResult,
    SourceTestRequest,
    SourceTestResult,
    validate_setup_result_for_request,
)
from warehouse_vpc.contracts.scope import AgentInstallationScope, CameraScope, FacilityScope
from warehouse_vpc.contracts.timestamps import require_utc_datetime

SETUP_OPERATION_LIFETIME = timedelta(minutes=10)


class CameraSetupOperationStatus(StrEnum):
    """Stored lifecycle states for one finite setup operation."""

    PENDING = "PENDING"
    CANCELLED = "CANCELLED"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    CAMERA_BUSY = "CAMERA_BUSY"
    EXPIRED = "EXPIRED"


class CameraSetupOperationError(RuntimeError):
    """A safe setup-operation error without source or persistence detail."""


@dataclass(frozen=True, slots=True)
class CameraSetupOperation:
    """Secret-free durable request and, after execution, terminal receipt."""

    request: SetupOperationRequest
    status: CameraSetupOperationStatus
    requested_by_user_id: str
    completed_at: datetime | None
    result: SetupOperationResult | None

    @property
    def operation_id(self) -> str:
        return self.request.operation_id


def _request_from_document(document: object) -> SetupOperationRequest:
    if not isinstance(document, dict):
        raise CameraSetupOperationError("setup operation record is invalid")
    kind = document.get("request_kind")
    try:
        if kind == "source_test":
            return SourceTestRequest.model_validate(document)
        if kind == "setup_snapshot":
            return SetupSnapshotRequest.model_validate(document)
    except ValueError as exc:
        raise CameraSetupOperationError("setup operation record is invalid") from exc
    raise CameraSetupOperationError("setup operation record is invalid")


def _result_from_document(document: object) -> SetupOperationResult:
    if not isinstance(document, dict):
        raise CameraSetupOperationError("setup operation record is invalid")
    kind = document.get("request_kind")
    try:
        if kind == "source_test":
            return SourceTestResult.model_validate(document)
        if kind == "setup_snapshot":
            return SetupSnapshotResult.model_validate(document)
    except ValueError as exc:
        raise CameraSetupOperationError("setup operation record is invalid") from exc
    raise CameraSetupOperationError("setup operation record is invalid")


def _digest(document: object) -> str:
    return canonical_sha256(cast(JsonValue, document))


def _record(row: sa.RowMapping) -> CameraSetupOperation:
    request = _request_from_document(row["request_document"])
    result = (
        None if row["result_document"] is None else _result_from_document(row["result_document"])
    )
    return CameraSetupOperation(
        request=request,
        status=CameraSetupOperationStatus(str(row["status"])),
        requested_by_user_id=str(row["requested_by_user_id"]),
        completed_at=row["completed_at"],
        result=result,
    )


class CameraSetupOperationService:
    """Authorize source tests and one setup snapshot without a generic command API."""

    def __init__(
        self,
        store: CloudRepositoryStore,
        *,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._store = store
        self._executor = ProtectedActionExecutor(store)
        self._now = now or (lambda: datetime.now(UTC))

    def request_source_test(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: FacilityScope,
        agent_installation_id: str,
        camera_id: str,
        operation_id: str,
    ) -> CameraSetupOperation:
        return self._request_for_current(
            session=session,
            scope=scope,
            agent_installation_id=require_identity(
                agent_installation_id, IdentityKind.AGENT_INSTALLATION
            ),
            camera_id=require_identity(camera_id, IdentityKind.CAMERA),
            operation_id=require_identity(operation_id, IdentityKind.OPERATION),
            request_kind="source_test",
            successful_source_test_operation_id=None,
            action=HumanAction.CAMERA_SETUP_SOURCE_TEST_REQUEST,
            request_factory=lambda _transaction, camera_scope, credential, timestamp: SourceTestRequest(
                operation_id=operation_id,
                scope=camera_scope,
                credential=credential,
                requested_at=timestamp,
                expires_at=timestamp + SETUP_OPERATION_LIFETIME,
            ),
        )

    def request_setup_snapshot(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: FacilityScope,
        agent_installation_id: str,
        camera_id: str,
        operation_id: str,
        successful_source_test_operation_id: str,
    ) -> CameraSetupOperation:
        source_operation_id = require_identity(
            successful_source_test_operation_id, IdentityKind.OPERATION
        )
        return self._request_for_current(
            session=session,
            scope=scope,
            agent_installation_id=require_identity(
                agent_installation_id, IdentityKind.AGENT_INSTALLATION
            ),
            camera_id=require_identity(camera_id, IdentityKind.CAMERA),
            operation_id=require_identity(operation_id, IdentityKind.OPERATION),
            request_kind="setup_snapshot",
            successful_source_test_operation_id=source_operation_id,
            action=HumanAction.CAMERA_SETUP_SNAPSHOT_REQUEST,
            request_factory=lambda transaction, camera_scope, credential, timestamp: self._new_setup_snapshot_request(
                transaction=transaction,
                scope=scope,
                camera_scope=camera_scope,
                credential=credential,
                operation_id=operation_id,
                source_operation_id=source_operation_id,
                timestamp=timestamp,
            ),
        )

    def get(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: FacilityScope,
        agent_installation_id: str,
        camera_id: str,
        operation_id: str,
    ) -> CameraSetupOperation:
        operation = require_identity(operation_id, IdentityKind.OPERATION)
        installation = require_identity(agent_installation_id, IdentityKind.AGENT_INSTALLATION)
        camera = require_identity(camera_id, IdentityKind.CAMERA)

        def mutation(transaction: CloudRepositoryTransaction) -> CameraSetupOperation:
            row = self._operation_row(
                transaction,
                scope=scope,
                agent_installation_id=installation,
                camera_id=camera,
                operation_id=operation,
                lock=True,
            )
            row = self._expire_if_needed(transaction, row)
            return _record(row)

        return self._executor.execute(
            session=session,
            scope=scope,
            action=HumanAction.CAMERA_SETUP_OPERATION_READ,
            target=AuditTarget("camera", camera),
            payload=AuditPayload.create({"operation_id": operation}),
            mutation=mutation,
        )

    def list_for_camera(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: FacilityScope,
        agent_installation_id: str,
        camera_id: str,
        limit: int = 100,
    ) -> tuple[CameraSetupOperation, ...]:
        """List recent scoped receipts so a browser reload can recover setup work."""

        installation = require_identity(
            agent_installation_id, IdentityKind.AGENT_INSTALLATION
        )
        camera = require_identity(camera_id, IdentityKind.CAMERA)
        if type(limit) is not int or not 1 <= limit <= 200:
            raise CameraSetupOperationError("setup operation list limit is invalid")

        def mutation(
            transaction: CloudRepositoryTransaction,
        ) -> tuple[CameraSetupOperation, ...]:
            rows = (
                transaction._execute(
                    sa.select(camera_setup_operations)
                    .where(
                        camera_setup_operations.c.organization_id
                        == scope.organization_id,
                        camera_setup_operations.c.facility_id == scope.facility_id,
                        camera_setup_operations.c.agent_installation_id
                        == installation,
                        camera_setup_operations.c.camera_id == camera,
                    )
                    .order_by(
                        camera_setup_operations.c.requested_at.desc(),
                        camera_setup_operations.c.operation_id.desc(),
                    )
                    .limit(limit)
                    .with_for_update()
                )
                .mappings()
                .all()
            )
            return tuple(
                _record(self._expire_if_needed(transaction, row)) for row in rows
            )

        return self._executor.execute(
            session=session,
            scope=scope,
            action=HumanAction.CAMERA_SETUP_OPERATION_READ,
            target=AuditTarget("camera", camera),
            payload=AuditPayload.create({"camera_id": camera}),
            mutation=mutation,
        )

    def resolve_verified_setup_snapshot_evidence(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: FacilityScope,
        agent_installation_id: str,
        camera_id: str,
        operation_id: str,
    ) -> str:
        """Resolve only this scoped successful snapshot to its evidence identity.

        This remains an operation-ledger read: P1's ``EvidencePlaybackService``
        independently reauthorizes current verified retention and creates the
        exact version-specific grant.  No URL or object detail is issued here.
        """

        operation = require_identity(operation_id, IdentityKind.OPERATION)
        installation = require_identity(agent_installation_id, IdentityKind.AGENT_INSTALLATION)
        camera = require_identity(camera_id, IdentityKind.CAMERA)

        def mutation(transaction: CloudRepositoryTransaction) -> str:
            row = self._operation_row(
                transaction,
                scope=scope,
                agent_installation_id=installation,
                camera_id=camera,
                operation_id=operation,
                lock=True,
            )
            snapshot = _record(self._expire_if_needed(transaction, row))
            if (
                not isinstance(snapshot.request, SetupSnapshotRequest)
                or snapshot.status is not CameraSetupOperationStatus.SUCCEEDED
                or not isinstance(snapshot.result, SetupSnapshotResult)
                or snapshot.result.evidence_id is None
            ):
                raise CameraSetupOperationError("a verified completed setup snapshot is required")
            return snapshot.result.evidence_id

        return self._executor.execute(
            session=session,
            scope=scope,
            action=HumanAction.CAMERA_SETUP_OPERATION_READ,
            target=AuditTarget("camera", camera),
            payload=AuditPayload.create({"operation_id": operation}),
            mutation=mutation,
        )

    def cancel(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: FacilityScope,
        agent_installation_id: str,
        camera_id: str,
        operation_id: str,
    ) -> CameraSetupOperation:
        operation = require_identity(operation_id, IdentityKind.OPERATION)
        installation = require_identity(agent_installation_id, IdentityKind.AGENT_INSTALLATION)
        camera = require_identity(camera_id, IdentityKind.CAMERA)

        def mutation(transaction: CloudRepositoryTransaction) -> CameraSetupOperation:
            row = self._operation_row(
                transaction,
                scope=scope,
                agent_installation_id=installation,
                camera_id=camera,
                operation_id=operation,
                lock=True,
            )
            row = self._expire_if_needed(transaction, row)
            if row["status"] == CameraSetupOperationStatus.PENDING.value:
                row = self._transition_without_result(
                    transaction, row, CameraSetupOperationStatus.CANCELLED
                )
            return _record(row)

        return self._executor.execute(
            session=session,
            scope=scope,
            action=HumanAction.CAMERA_SETUP_OPERATION_CANCEL,
            target=AuditTarget("camera", camera),
            payload=AuditPayload.create({"operation_id": operation}),
            mutation=mutation,
        )

    def record_result(
        self,
        *,
        scope: FacilityScope,
        agent_installation_id: str,
        result: SetupOperationResult,
    ) -> CameraSetupOperation:
        """Persist a pre-authenticated edge receipt; P2-014 owns the caller auth.

        This intentionally has no HTTP route in P2-005.  It supplies the one
        transaction that later authenticated edge delivery must call after it
        validates the device identity and the result envelope.
        """

        if not isinstance(result, (SourceTestResult, SetupSnapshotResult)):
            raise TypeError("result must be a setup operation result")
        installation = require_identity(agent_installation_id, IdentityKind.AGENT_INSTALLATION)
        timestamp = self._aware_now()
        with self._store.transaction(scope) as transaction:
            row = self._operation_row(
                transaction,
                scope=scope,
                agent_installation_id=installation,
                camera_id=result.scope.camera_id,
                operation_id=result.operation_id,
                lock=True,
            )
            row = self._expire_if_needed(transaction, row)
            request = _request_from_document(row["request_document"])
            try:
                validate_setup_result_for_request(request, result)
            except ValueError as exc:
                raise CameraSetupOperationError("setup result does not match its request") from exc
            if result.terminal_state is SetupOperationTerminalState.EXPIRED:
                if row["status"] == CameraSetupOperationStatus.PENDING.value:
                    return _record(
                        self._transition_without_result(
                            transaction, row, CameraSetupOperationStatus.EXPIRED
                        )
                    )
                if row["status"] == CameraSetupOperationStatus.EXPIRED.value:
                    return _record(row)
                raise CameraSetupOperationError("setup operation is no longer pending")
            encoded = result.model_dump(mode="json")
            digest = _digest(encoded)
            if row["status"] != CameraSetupOperationStatus.PENDING.value:
                if row["result_digest"] == digest:
                    return _record(row)
                raise CameraSetupOperationError("setup operation is no longer pending")
            if isinstance(result, SetupSnapshotResult) and (
                result.terminal_state is SetupOperationTerminalState.SUCCEEDED
            ):
                self._require_verified_snapshot(
                    transaction,
                    scope,
                    result.evidence_id,
                    result.scope.camera_id,
                    result.operation_id,
                )
            transitioned = self._update_result(transaction, row, result, digest, timestamp)
            return _record(transitioned)

    def poll_next(self, *, scope: AgentInstallationScope) -> CameraSetupOperation | None:
        """Return the oldest still-pending operation for this paired installation.

        This is deliberately an internal, already-authenticated edge method.
        Its caller derives ``scope`` from the mTLS identity and cannot provide a
        camera or operation selector. A lost response remains a replay of the
        same pending row; the edge's durable receipt decides whether execution
        can be resumed or only reported.
        """

        facility_scope = FacilityScope(
            organization_id=scope.organization_id,
            facility_id=scope.facility_id,
        )
        with self._store.transaction(facility_scope) as transaction:
            rows = (
                transaction._execute(
                    sa.select(camera_setup_operations)
                    .where(
                        camera_setup_operations.c.organization_id == scope.organization_id,
                        camera_setup_operations.c.facility_id == scope.facility_id,
                        camera_setup_operations.c.site_agent_id == scope.site_agent_id,
                        camera_setup_operations.c.agent_installation_id == scope.agent_installation_id,
                        camera_setup_operations.c.status == CameraSetupOperationStatus.PENDING.value,
                    )
                    .order_by(
                        camera_setup_operations.c.requested_at,
                        camera_setup_operations.c.operation_id,
                    )
                    .with_for_update()
                )
                .mappings()
                .all()
            )
            for row in rows:
                current = self._expire_if_needed(transaction, row)
                if current["status"] == CameraSetupOperationStatus.PENDING.value:
                    return _record(current)
        return None

    def _request_for_current(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: FacilityScope,
        agent_installation_id: str,
        camera_id: str,
        operation_id: str,
        request_kind: str,
        successful_source_test_operation_id: str | None,
        action: HumanAction,
        request_factory: Callable[
            [CloudRepositoryTransaction, CameraScope, CredentialReference, datetime],
            SetupOperationRequest,
        ],
    ) -> CameraSetupOperation:
        def mutation(transaction: CloudRepositoryTransaction) -> CameraSetupOperation:
            existing = self._operation_by_id(transaction, operation_id, lock=True)
            if existing is not None:
                existing_request = _request_from_document(existing["request_document"])
                if (
                    existing_request.request_kind != request_kind
                    or existing_request.scope.organization_id != scope.organization_id
                    or existing_request.scope.facility_id != scope.facility_id
                    or existing_request.scope.agent_installation_id != agent_installation_id
                    or existing_request.scope.camera_id != camera_id
                    or (
                        isinstance(existing_request, SetupSnapshotRequest)
                        and existing_request.successful_source_test_operation_id
                        != successful_source_test_operation_id
                    )
                ):
                    raise CameraSetupOperationError("setup operation identifier is already in use")
                if existing["request_digest"] != _digest(existing_request.model_dump(mode="json")):
                    raise CameraSetupOperationError("setup operation record is invalid")
                return _record(existing)
            camera_scope, credential = self._resolve_current_scope_in_transaction(
                transaction,
                scope=scope,
                agent_installation_id=agent_installation_id,
                camera_id=camera_id,
            )
            request = request_factory(
                transaction, camera_scope, credential, self._aware_now()
            )
            request_document = request.model_dump(mode="json")
            request_digest = _digest(request_document)
            active = transaction._execute(
                sa.select(camera_setup_operations.c.operation_id)
                .where(
                    camera_setup_operations.c.organization_id == scope.organization_id,
                    camera_setup_operations.c.facility_id == scope.facility_id,
                    camera_setup_operations.c.camera_id == request.scope.camera_id,
                    camera_setup_operations.c.status == CameraSetupOperationStatus.PENDING.value,
                )
                .with_for_update()
            ).scalar_one_or_none()
            if active is not None:
                if active == operation_id:
                    replay = self._operation_by_id(transaction, operation_id, lock=True)
                    if replay is not None:
                        return _record(replay)
                raise CameraSetupOperationError("camera already has a pending setup operation")
            row = (
                transaction._execute(
                    sa.insert(camera_setup_operations)
                    .values(
                        operation_id=request.operation_id,
                        request_kind=request.request_kind,
                        organization_id=scope.organization_id,
                        facility_id=scope.facility_id,
                        site_agent_id=request.scope.site_agent_id,
                        agent_installation_id=request.scope.agent_installation_id,
                        camera_id=request.scope.camera_id,
                        credential_id=request.credential.credential_id,
                        credential_version=request.credential.credential_version,
                        successful_source_test_operation_id=(
                            request.successful_source_test_operation_id
                            if isinstance(request, SetupSnapshotRequest)
                            else None
                        ),
                        request_digest=request_digest,
                        requested_at=request.requested_at,
                        expires_at=request.expires_at,
                        request_document=request_document,
                        requested_by_user_id=session.user_id,
                        created_at=request.requested_at,
                        updated_at=request.requested_at,
                    )
                    .returning(camera_setup_operations)
                )
                .mappings()
                .one()
            )
            return _record(row)

        try:
            return self._executor.execute(
                session=session,
                scope=scope,
                action=action,
                target=AuditTarget("camera", camera_id),
                payload=AuditPayload.create(
                    {"operation_id": operation_id, "operation_kind": request_kind}
                ),
                mutation=mutation,
            )
        except RepositoryConflictError:
            # The partial unique index is the final concurrent duplicate guard.
            # Re-read through the normal authorized path so a lost API response
            # replays only its exact opaque operation identifier.
            try:
                return self.get(
                    session=session,
                    scope=scope,
                    agent_installation_id=agent_installation_id,
                    camera_id=camera_id,
                    operation_id=operation_id,
                )
            except RepositoryNotFoundError as exc:
                raise CameraSetupOperationError(
                    "camera already has a pending setup operation"
                ) from exc

    def _resolve_current_scope_in_transaction(
        self,
        transaction: CloudRepositoryTransaction,
        *,
        scope: FacilityScope,
        agent_installation_id: str,
        camera_id: str,
        lock: bool = True,
    ) -> tuple[CameraScope, CredentialReference]:
        installation_id = require_identity(agent_installation_id, IdentityKind.AGENT_INSTALLATION)
        validated_camera = require_identity(camera_id, IdentityKind.CAMERA)
        installation = transaction.agent_installations.get(installation_id)
        if installation.pairing_state.value != "PAIRED":
            raise CameraSetupOperationError("agent installation is not paired")
        transaction.cameras.get(validated_camera)
        statement = sa.select(camera_credentials).where(
            camera_credentials.c.organization_id == scope.organization_id,
            camera_credentials.c.facility_id == scope.facility_id,
            camera_credentials.c.camera_id == validated_camera,
            camera_credentials.c.status == "ACTIVE",
        )
        if lock:
            statement = statement.with_for_update()
        credential = transaction._execute(statement).mappings().one_or_none()
        if credential is None:
            raise CameraSetupOperationError("camera has no active credential")
        return (
            CameraScope(
                organization_id=scope.organization_id,
                facility_id=scope.facility_id,
                site_agent_id=installation.site_agent_id,
                agent_installation_id=installation.agent_installation_id,
                camera_id=validated_camera,
            ),
            CredentialReference(
                credential_id=str(credential["credential_id"]),
                credential_version=int(credential["credential_version"]),
            ),
        )

    def _operation_by_id(
        self, transaction: CloudRepositoryTransaction, operation_id: str, *, lock: bool
    ) -> sa.RowMapping | None:
        statement = sa.select(camera_setup_operations).where(
            camera_setup_operations.c.operation_id == operation_id
        )
        if lock:
            statement = statement.with_for_update()
        return transaction._execute(statement).mappings().one_or_none()

    def _operation_row(
        self,
        transaction: CloudRepositoryTransaction,
        *,
        scope: FacilityScope,
        agent_installation_id: str,
        camera_id: str,
        operation_id: str,
        lock: bool,
    ) -> sa.RowMapping:
        statement = sa.select(camera_setup_operations).where(
            camera_setup_operations.c.operation_id == operation_id,
            camera_setup_operations.c.organization_id == scope.organization_id,
            camera_setup_operations.c.facility_id == scope.facility_id,
            camera_setup_operations.c.agent_installation_id == agent_installation_id,
            camera_setup_operations.c.camera_id == camera_id,
        )
        if lock:
            statement = statement.with_for_update()
        row = transaction._execute(statement).mappings().one_or_none()
        if row is None:
            raise RepositoryNotFoundError("The requested repository resource was not found.")
        return row

    def _expire_if_needed(
        self, transaction: CloudRepositoryTransaction, row: sa.RowMapping
    ) -> sa.RowMapping:
        if (
            row["status"] == CameraSetupOperationStatus.PENDING.value
            and row["expires_at"] <= self._aware_now()
        ):
            return self._transition_without_result(
                transaction, row, CameraSetupOperationStatus.EXPIRED
            )
        return row

    def _transition_without_result(
        self,
        transaction: CloudRepositoryTransaction,
        row: sa.RowMapping,
        status: CameraSetupOperationStatus,
    ) -> sa.RowMapping:
        timestamp = self._aware_now()
        return (
            transaction._execute(
                sa.update(camera_setup_operations)
                .where(
                    camera_setup_operations.c.operation_id == row["operation_id"],
                    camera_setup_operations.c.status == CameraSetupOperationStatus.PENDING.value,
                )
                .values(status=status.value, completed_at=timestamp, updated_at=timestamp)
                .returning(camera_setup_operations)
            )
            .mappings()
            .one()
        )

    def _update_result(
        self,
        transaction: CloudRepositoryTransaction,
        row: sa.RowMapping,
        result: SetupOperationResult,
        digest: str,
        timestamp: datetime,
    ) -> sa.RowMapping:
        return (
            transaction._execute(
                sa.update(camera_setup_operations)
                .where(
                    camera_setup_operations.c.operation_id == row["operation_id"],
                    camera_setup_operations.c.status == CameraSetupOperationStatus.PENDING.value,
                )
                .values(
                    status=result.terminal_state.value,
                    completed_at=timestamp,
                    result_digest=digest,
                    result_document=result.model_dump(mode="json"),
                    updated_at=timestamp,
                )
                .returning(camera_setup_operations)
            )
            .mappings()
            .one()
        )

    def _new_setup_snapshot_request(
        self,
        *,
        transaction: CloudRepositoryTransaction,
        scope: FacilityScope,
        camera_scope: CameraScope,
        credential: CredentialReference,
        operation_id: str,
        source_operation_id: str,
        timestamp: datetime,
    ) -> SetupSnapshotRequest:
        row = self._operation_row(
            transaction,
            scope=scope,
            agent_installation_id=camera_scope.agent_installation_id,
            camera_id=camera_scope.camera_id,
            operation_id=source_operation_id,
            lock=True,
        )
        source = _record(row)
        if (
            not isinstance(source.request, SourceTestRequest)
            or source.status is not CameraSetupOperationStatus.SUCCEEDED
            or not isinstance(source.result, SourceTestResult)
            or source.result.facts is None
            or source.result.fresh_until <= self._aware_now()
            or source.request.credential != credential
        ):
            raise CameraSetupOperationError("a fresh successful source test is required")
        return SetupSnapshotRequest(
            operation_id=operation_id,
            scope=camera_scope,
            credential=credential,
            successful_source_test_operation_id=source_operation_id,
            expected_frame_space=source.result.facts.frame_space,
            requested_at=timestamp,
            expires_at=timestamp + SETUP_OPERATION_LIFETIME,
        )

    def _require_verified_snapshot(
        self,
        transaction: CloudRepositoryTransaction,
        scope: FacilityScope,
        evidence_id: str | None,
        camera_id: str,
        operation_id: str,
    ) -> None:
        if evidence_id is None:
            raise CameraSetupOperationError("verified setup snapshot evidence is required")
        row = transaction._execute(
            sa.select(evidence_manifests.c.evidence_id).where(
                evidence_manifests.c.organization_id == scope.organization_id,
                evidence_manifests.c.facility_id == scope.facility_id,
                evidence_manifests.c.evidence_id == evidence_id,
                evidence_manifests.c.camera_id == camera_id,
                evidence_manifests.c.setup_operation_id == operation_id,
                evidence_manifests.c.object_kind == EvidenceObjectKind.SETUP_SNAPSHOT.value,
                evidence_manifests.c.verification_state == EvidenceVerificationState.VERIFIED.value,
            )
        ).scalar_one_or_none()
        if row is None:
            raise CameraSetupOperationError("verified setup snapshot evidence is required")

    def _aware_now(self) -> datetime:
        return require_utc_datetime(self._now())


__all__ = [
    "SETUP_OPERATION_LIFETIME",
    "CameraSetupOperation",
    "CameraSetupOperationError",
    "CameraSetupOperationService",
    "CameraSetupOperationStatus",
]
