"""P1-032 durable edge-outbox dispatch and evidence reconciliation.

The dispatcher deliberately owns no cloud credentials.  Its transport is the
paired-agent mTLS/MQTT boundary established by P1-021 and P1-031's tightly
scoped object grant boundary.  Local SQLite is the recovery authority: an
outbox identity and canonical payload never change, acknowledgements are made
durable before work is considered delivered, and an ambiguous object PUT is
reconciled before another PUT is attempted.
"""

from __future__ import annotations

import hashlib
import os
import stat
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal, Protocol, cast

from warehouse_vpc.contracts.canonical import (
    JsonValue,
    canonical_bytes,
    canonical_sha256,
    parse_json_strict,
)
from warehouse_vpc.contracts.catalogue import AgentCapabilityAdvertisement
from warehouse_vpc.contracts.envelope import ContractEnvelope, OperationReference
from warehouse_vpc.contracts.errors import RetryDisposition, SafeContractError
from warehouse_vpc.contracts.identity import IdentityKind, new_identity
from warehouse_vpc.contracts.scope import AgentInstallationScope
from warehouse_vpc.contracts.synchronization import (
    EventLifecycle,
    EventLifecycleAcknowledgement,
    EvidenceCaptureStatus,
    EvidenceManifest,
    EvidenceManifestAcknowledgement,
    EvidenceObjectKind,
    EvidenceUploadCompletion,
    EvidenceUploadCompletionAcknowledgement,
    LiveEventProvenance,
    LiveEvidenceFailureCode,
)
from warehouse_vpc.contracts.trust import TRUST_CONTRACT_CATALOGUE, validate_envelope_policy
from warehouse_vpc.edge.configuration import _paired_scope
from warehouse_vpc.edge.installation import EdgeInstallation, _bootstrap_record
from warehouse_vpc.edge.live_evidence_sync import (
    LiveEvidenceSyncAdapter,
    load_live_evidence_sync_facts,
)
from warehouse_vpc.edge.store import EdgeOperationalStore, EdgeTransaction

_EVENT_OPERATION = "event.lifecycle.v1"
_MANIFEST_OPERATION = "evidence.manifest.v1"
_COMPLETION_OPERATION = "evidence.upload_completion"


class EdgeOutboxSyncError(RuntimeError):
    """One dispatch error with an explicit, safe retry classification."""

    def __init__(self, code: str, *, retryable: bool) -> None:
        super().__init__(code)
        self.code = code
        self.retryable = retryable


class EdgeOutboxTransport(Protocol):
    """Authenticated transport plus the bounded object-upload boundary.

    ``reconcile_evidence_upload`` is mandatory.  It is the cloud/object-store
    authority used after a lost PUT response: ``None`` means the exact object
    is authoritatively absent and a new grant/PUT may be attempted; a returned
    version is the exact immutable object to complete.  A transport failure is
    retryable and must not be treated as absence.
    """

    def submit_event(
        self, request: ContractEnvelope[EventLifecycle]
    ) -> ContractEnvelope[EventLifecycleAcknowledgement]: ...

    def authorize_evidence_manifest(
        self, request: ContractEnvelope[EvidenceManifest]
    ) -> EvidenceManifestAuthorization: ...

    def reconcile_evidence_upload(
        self, request: ContractEnvelope[EvidenceManifest]
    ) -> str | None: ...

    def upload_evidence(self, grant: EvidenceUploadGrant, source: Path) -> str: ...

    def complete_evidence_upload(
        self, request: ContractEnvelope[EvidenceUploadCompletion]
    ) -> ContractEnvelope[EvidenceUploadCompletionAcknowledgement]: ...


class EvidenceUploadGrant(Protocol):
    """Secret-bearing, short-lived PUT authorization passed directly to transport."""

    @property
    def evidence_id(self) -> str: ...

    @property
    def operation(self) -> str: ...

    @property
    def object_key(self) -> str: ...


@dataclass(frozen=True, slots=True)
class EvidenceManifestAuthorization:
    acknowledgement: ContractEnvelope[EvidenceManifestAcknowledgement]
    upload_grant: EvidenceUploadGrant


@dataclass(frozen=True, slots=True)
class OutboxBackoffPolicy:
    """Conservative, configurable bounded exponential retry policy."""

    initial_delay: timedelta = timedelta(seconds=5)
    maximum_delay: timedelta = timedelta(minutes=15)
    jitter_fraction: float = 0.20

    def __post_init__(self) -> None:
        if self.initial_delay <= timedelta(0) or self.maximum_delay < self.initial_delay:
            raise ValueError("outbox backoff delays are invalid")
        if not 0 <= self.jitter_fraction <= 1:
            raise ValueError("outbox jitter fraction is invalid")

    def delay_for(self, attempt_number: int, *, jitter: Callable[[], float]) -> timedelta:
        if isinstance(attempt_number, bool) or attempt_number < 1:
            raise ValueError("outbox attempt number is invalid")
        capped_seconds = min(
            self.initial_delay.total_seconds() * (2 ** min(attempt_number - 1, 30)),
            self.maximum_delay.total_seconds(),
        )
        sample = jitter()
        if not 0 <= sample <= 1:
            raise ValueError("outbox jitter source must return a value from zero through one")
        # Apply only positive jitter.  This cannot shorten a safety backoff to
        # zero while still avoiding fleet-wide retry synchronization.
        return timedelta(seconds=min(capped_seconds * (1 + sample * self.jitter_fraction), self.maximum_delay.total_seconds()))


@dataclass(frozen=True, slots=True)
class OutboxDispatchResult:
    outbox_item_id: str
    disposition: Literal["ACKNOWLEDGED", "RETRYABLE_FAILURE", "QUARANTINED", "DEFERRED"]
    code: str | None = None


@dataclass(frozen=True, slots=True)
class _OutboxItem:
    outbox_item_id: str
    camera_id: str | None
    operation_kind: str
    referenced_resource_kind: str
    referenced_resource_id: str
    payload_digest: str
    canonical_payload: bytes
    state: str
    attempt_count: int


class EdgeOutboxDispatcher:
    """Dispatch one paired installation's durable event/evidence operations.

    P1-025 retains its direct configuration acknowledgement adapter.  This
    dispatcher owns only the P1-030/P1-031 synchronization operation kinds;
    it leaves other outbox records untouched rather than guessing their wire
    contracts.
    """

    def __init__(
        self,
        installation: EdgeInstallation,
        transport: EdgeOutboxTransport,
        advertisement: AgentCapabilityAdvertisement,
        *,
        evidence_root: str | Path,
        backoff: OutboxBackoffPolicy | None = None,
        now: Callable[[], datetime] | None = None,
        jitter: Callable[[], float] | None = None,
    ) -> None:
        root = Path(evidence_root).absolute()
        if not root.is_dir() or root.is_symlink():
            raise ValueError("evidence_root must be an existing non-symlink directory")
        self._installation = installation
        self._transport = transport
        self._advertisement = advertisement
        self._evidence_root = root
        self._backoff = backoff or OutboxBackoffPolicy()
        self._now = now or (lambda: datetime.now(UTC))
        self._jitter = jitter or _default_jitter

    def dispatch_due(self, *, limit: int = 32) -> tuple[OutboxDispatchResult, ...]:
        """Reconcile due work in causal order; a restart resumes original IDs."""

        if isinstance(limit, bool) or not 1 <= limit <= 256:
            raise ValueError("outbox dispatch limit must be between 1 and 256")
        with self._installation.new_lease():
            record = _bootstrap_record(self._installation.paths)
            self._installation.record = record
            scope = _paired_scope(record)
            LiveEvidenceSyncAdapter(
                database_path=self._installation.paths.database_path,
                evidence_root=self._evidence_root,
            ).materialize_due(scope, limit=limit)
            item_ids = self._due_item_ids(scope, limit)
            results: list[OutboxDispatchResult] = []
            for item_id in item_ids:
                results.append(self._dispatch_one(scope, item_id))
            return tuple(results)

    def _due_item_ids(self, scope: AgentInstallationScope, limit: int) -> tuple[str, ...]:
        now_text = _time_text(self._now())
        with EdgeOperationalStore(self._installation.paths.database_path) as store:
            rows = store.fetch_all(
                """SELECT outbox_item_id
                   FROM outbox_operations
                   WHERE agent_installation_id = ?
                     AND operation_kind IN (?, ?, ?)
                     AND state IN ('PENDING', 'RETRYABLE_FAILURE', 'IN_FLIGHT')
                     AND (
                         state = 'IN_FLIGHT' OR next_attempt_at IS NULL OR next_attempt_at <= ?
                     )
                   ORDER BY CASE operation_kind
                              WHEN ? THEN 0 WHEN ? THEN 1 ELSE 2 END,
                            created_at, outbox_item_id
                   LIMIT ?""",
                (
                    scope.agent_installation_id,
                    _EVENT_OPERATION,
                    _MANIFEST_OPERATION,
                    _COMPLETION_OPERATION,
                    now_text,
                    _EVENT_OPERATION,
                    _MANIFEST_OPERATION,
                    limit,
                ),
            )
        return tuple(str(row[0]) for row in rows)

    def _dispatch_one(
        self, scope: AgentInstallationScope, outbox_item_id: str
    ) -> OutboxDispatchResult:
        try:
            item = self._load_item(scope, outbox_item_id)
            if item.operation_kind == _MANIFEST_OPERATION and not self._event_ready(scope, item):
                return OutboxDispatchResult(outbox_item_id, "DEFERRED", "EVENT_NOT_ACKNOWLEDGED")
            attempt = self._start_attempt(scope, item)
            if attempt is None:
                return OutboxDispatchResult(outbox_item_id, "DEFERRED", "NOT_DUE")
            if item.operation_kind == _EVENT_OPERATION:
                event_request = self._event_request(scope, item)
                event_response = self._transport.submit_event(event_request)
                self._acknowledge_event(scope, item, attempt, event_request, event_response)
            elif item.operation_kind == _MANIFEST_OPERATION:
                self._dispatch_manifest(scope, item, attempt)
            elif item.operation_kind == _COMPLETION_OPERATION:
                completion_request = self._completion_request(scope, item)
                completion_response = self._transport.complete_evidence_upload(completion_request)
                self._acknowledge_completion(
                    scope, item, attempt, completion_request, completion_response
                )
            else:  # Defensive: a query/race must never reinterpret another lane.
                raise EdgeOutboxSyncError("UNSUPPORTED_OPERATION", retryable=False)
        except EdgeOutboxSyncError as exc:
            if exc.retryable:
                self._retry(scope, outbox_item_id, exc.code)
                return OutboxDispatchResult(outbox_item_id, "RETRYABLE_FAILURE", exc.code)
            self._quarantine(scope, outbox_item_id, exc.code)
            return OutboxDispatchResult(outbox_item_id, "QUARANTINED", exc.code)
        except Exception as exc:  # noqa: BLE001 - transport implementations define their own failures.
            # No transport or storage exception text is persisted; it may be
            # sensitive and cannot prove a permanent cloud-side conflict.
            safe_error = getattr(exc, "error", None)
            if isinstance(safe_error, SafeContractError):
                code = safe_error.code.value
                retryable = safe_error.retry_disposition is RetryDisposition.RETRYABLE
            else:
                code = "TRANSPORT_UNAVAILABLE"
                retryable = True
            if not retryable:
                self._quarantine(scope, outbox_item_id, code)
                return OutboxDispatchResult(outbox_item_id, "QUARANTINED", code)
            self._retry(scope, outbox_item_id, code)
            return OutboxDispatchResult(outbox_item_id, "RETRYABLE_FAILURE", code)
        return OutboxDispatchResult(outbox_item_id, "ACKNOWLEDGED")

    def _load_item(self, scope: AgentInstallationScope, outbox_item_id: str) -> _OutboxItem:
        with EdgeOperationalStore(self._installation.paths.database_path) as store:
            row = store.fetch_one(
                """SELECT outbox_item_id, camera_id, operation_kind,
                          referenced_resource_kind, referenced_resource_id,
                          payload_digest, canonical_payload, state, attempt_count
                   FROM outbox_operations
                   WHERE outbox_item_id = ? AND agent_installation_id = ?""",
                (outbox_item_id, scope.agent_installation_id),
            )
        if row is None:
            raise EdgeOutboxSyncError("OUTBOX_ITEM_UNAVAILABLE", retryable=False)
        item = _OutboxItem(
            outbox_item_id=str(row[0]),
            camera_id=str(row[1]) if row[1] is not None else None,
            operation_kind=str(row[2]),
            referenced_resource_kind=str(row[3]),
            referenced_resource_id=str(row[4]),
            payload_digest=str(row[5]),
            canonical_payload=bytes(row[6]),
            state=str(row[7]),
            attempt_count=int(row[8]),
        )
        try:
            payload = parse_json_strict(item.canonical_payload)
            if canonical_bytes(payload) != item.canonical_payload or canonical_sha256(payload) != item.payload_digest:
                raise ValueError("outbox payload integrity mismatch")
        except (TypeError, ValueError) as exc:
            raise EdgeOutboxSyncError("OUTBOX_PAYLOAD_INVALID", retryable=False) from exc
        return item

    def _event_ready(self, scope: AgentInstallationScope, item: _OutboxItem) -> bool:
        if item.referenced_resource_kind != "evidence":
            raise EdgeOutboxSyncError("EVIDENCE_REFERENCE_INVALID", retryable=False)
        with EdgeOperationalStore(self._installation.paths.database_path) as store:
            evidence = store.fetch_one(
                "SELECT event_id FROM evidence_manifests WHERE evidence_id = ?",
                (item.referenced_resource_id,),
            )
            if evidence is None:
                raise EdgeOutboxSyncError("EVIDENCE_REFERENCE_INVALID", retryable=False)
            event_row = store.fetch_one(
                """SELECT state FROM outbox_operations
                   WHERE agent_installation_id = ? AND operation_kind = ?
                     AND referenced_resource_kind = 'event'
                     AND referenced_resource_id = ?
                   ORDER BY created_at DESC LIMIT 1""",
                (scope.agent_installation_id, _EVENT_OPERATION, str(evidence[0])),
            )
        if event_row is None:
            raise EdgeOutboxSyncError("EVENT_DEPENDENCY_MISSING", retryable=False)
        return str(event_row[0]) == "ACKNOWLEDGED"

    def _start_attempt(self, scope: AgentInstallationScope, item: _OutboxItem) -> int | None:
        now_text = _time_text(self._now())
        with EdgeOperationalStore(self._installation.paths.database_path) as store, store.transaction() as tx:
            _require_paired_scope(tx, scope)
            row = tx.execute(
                "SELECT state, attempt_count, next_attempt_at FROM outbox_operations WHERE outbox_item_id = ?",
                (item.outbox_item_id,),
            ).fetchone()
            if row is None or str(row[0]) not in {"PENDING", "RETRYABLE_FAILURE", "IN_FLIGHT"}:
                return None
            if str(row[0]) != "IN_FLIGHT" and row[2] is not None and str(row[2]) > now_text:
                return None
            attempt = int(row[1]) + 1
            tx.execute(
                """UPDATE outbox_operations
                   SET state = 'IN_FLIGHT', attempt_count = ?, next_attempt_at = NULL,
                       last_error_code = NULL, last_error_correlation_id = NULL,
                       last_error_retryable = NULL
                   WHERE outbox_item_id = ?""",
                (attempt, item.outbox_item_id),
            )
            tx.execute(
                """INSERT INTO outbox_retry_attempts(
                       outbox_item_id, attempt_number, started_at, completed_at,
                       disposition, error_code, correlation_id, next_attempt_at, schema_version
                   ) VALUES (?, ?, ?, NULL, 'IN_FLIGHT', NULL, NULL, NULL, 1)""",
                (item.outbox_item_id, attempt, now_text),
            )
        return attempt

    def _event_request(
        self, scope: AgentInstallationScope, item: _OutboxItem
    ) -> ContractEnvelope[EventLifecycle]:
        if item.referenced_resource_kind != "event" or item.camera_id is None:
            raise EdgeOutboxSyncError("EVENT_REFERENCE_INVALID", retryable=False)
        try:
            raw = _object_payload(item)
            lifecycle = _object(raw, "lifecycle")
            source_asset_id = raw.get("source_asset_id")
            stream_session_id = raw.get("stream_session_id")
            live_raw = raw.get("live_provenance")
            evidence_status = raw.get("evidence_status", "AWAITING_EVIDENCE")
            failure_raw = raw.get("evidence_failure_code")
            payload = EventLifecycle(
                correlation_id=_correlation_for(item.outbox_item_id),
                advertisement=self._advertisement,
                outbox_item_id=item.outbox_item_id,
                event_id=_string(raw, "event_id"),
                camera_id=item.camera_id,
                processing_run_id=_string(raw, "processing_run_id"),
                configuration_bundle_id=_optional_string(raw, "configuration_bundle_id"),
                configuration_content_digest=_optional_string(raw, "configuration_content_digest"),
                source_asset_id=source_asset_id if isinstance(source_asset_id, str) else None,
                stream_session_id=stream_session_id if isinstance(stream_session_id, str) else None,
                lifecycle_status=cast(
                    Literal["OPEN", "RESOLVED", "OBSERVATION_LOST"],
                    _string(lifecycle, "status"),
                ),
                transition_version=_integer(lifecycle, "transition_version"),
                status_at=_timestamp(_string(lifecycle, "status_at")),
                occurred_at=_timestamp(_string(raw, "occurred_at")),
                live_provenance=(
                    LiveEventProvenance.model_validate(live_raw) if live_raw is not None else None
                ),
                evidence_status=cast(
                    Literal["AWAITING_EVIDENCE", "FAILED"],
                    evidence_status,
                ),
                evidence_failure_code=(
                    None
                    if failure_raw is None
                    else LiveEvidenceFailureCode(failure_raw)
                ),
            )
            if payload.event_id != item.referenced_resource_id:
                raise ValueError("event reference mismatch")
        except (TypeError, ValueError) as exc:
            raise EdgeOutboxSyncError("EVENT_PAYLOAD_INVALID", retryable=False) from exc
        payload = self._freeze_wire_payload(
            scope,
            item,
            contract_name="event.lifecycle",
            operation_kind="event_lifecycle",
            payload_type=EventLifecycle,
            candidate=payload,
        )
        return _envelope("event.lifecycle", "event_lifecycle", scope, item.outbox_item_id, payload, self._now())

    def _manifest_request(
        self, scope: AgentInstallationScope, item: _OutboxItem
    ) -> tuple[ContractEnvelope[EvidenceManifest], Path]:
        if item.referenced_resource_kind != "evidence" or item.camera_id is None:
            raise EdgeOutboxSyncError("EVIDENCE_REFERENCE_INVALID", retryable=False)
        with EdgeOperationalStore(self._installation.paths.database_path) as store:
            row = store.fetch_one(
                """SELECT e.evidence_id, e.event_id, e.artifact_version, e.artifact_kind,
                          e.mime_type, e.byte_size, e.sha256_digest, e.local_relative_path,
                          e.capture_status, e.capture_end_reason, e.media_start_at, e.media_end_at,
                          o.processing_run_id, o.configuration_bundle_id,
                          r.source_asset_id, r.stream_session_id
                   FROM evidence_manifests e
                   JOIN operational_events o ON o.event_id = e.event_id
                   JOIN processing_runs r ON r.processing_run_id = o.processing_run_id
                   WHERE e.evidence_id = ?""",
                (item.referenced_resource_id,),
            )
        if row is None:
            raise EdgeOutboxSyncError("EVIDENCE_REFERENCE_INVALID", retryable=False)
        artifact_kind, media_type = str(row[3]), str(row[4])
        if artifact_kind != "clip" or media_type != "video/mp4":
            # The P1-031 wire contract deliberately does not accept the
            # historical JSON sidecars or event overlays.  Preserve the local
            # evidence and make this incompatible item visible to operators.
            raise EdgeOutboxSyncError("UNSUPPORTED_EVIDENCE_ARTIFACT", retryable=False)
        configuration_bundle_id = str(row[13]) if row[13] is not None else None
        configuration_content_digest: str | None = None
        source_asset_id = str(row[14]) if row[14] is not None else None
        stream_session_id = str(row[15]) if row[15] is not None else None
        live_facts = load_live_evidence_sync_facts(
            self._installation.paths.database_path, str(row[0])
        )
        if live_facts is not None and (
            source_asset_id is not None or stream_session_id is None or configuration_bundle_id is not None
        ):
            raise EdgeOutboxSyncError("LIVE_EVIDENCE_PROVENANCE_INVALID", retryable=False)
        if configuration_bundle_id is not None and live_facts is None:
            # P1-015 predates the cloud configuration-content-digest contract.
            # Sending only an ID would weaken immutable event provenance.
            raise EdgeOutboxSyncError("CONFIGURATION_PROVENANCE_UNAVAILABLE", retryable=False)
        try:
            payload = EvidenceManifest(
                correlation_id=_correlation_for(item.outbox_item_id),
                advertisement=self._advertisement,
                outbox_item_id=item.outbox_item_id,
                evidence_id=str(row[0]),
                event_id=str(row[1]),
                camera_id=item.camera_id,
                processing_run_id=str(row[12]),
                configuration_bundle_id=None,
                configuration_content_digest=configuration_content_digest,
                source_asset_id=source_asset_id,
                stream_session_id=stream_session_id,
                artifact_version=int(row[2]),
                object_kind=EvidenceObjectKind.EVENT_CLIP,
                media_type=media_type,
                byte_size=int(row[5]),
                sha256=str(row[6]),
                capture_status=EvidenceCaptureStatus(str(row[8])),
                capture_end_reason=str(row[9]) if row[9] is not None else None,
                media_started_at=_timestamp(str(row[10])) if row[10] is not None else None,
                media_ended_at=_timestamp(str(row[11])) if row[11] is not None else None,
                live_provenance=None if live_facts is None else live_facts.provenance,
            )
        except (TypeError, ValueError) as exc:
            raise EdgeOutboxSyncError("EVIDENCE_PAYLOAD_INVALID", retryable=False) from exc
        if payload.evidence_id != item.referenced_resource_id:
            raise EdgeOutboxSyncError("EVIDENCE_REFERENCE_INVALID", retryable=False)
        payload = self._freeze_wire_payload(
            scope,
            item,
            contract_name="evidence.manifest",
            operation_kind="evidence_manifest",
            payload_type=EvidenceManifest,
            candidate=payload,
        )
        path = _safe_evidence_path(self._evidence_root, str(row[7]))
        return (
            _envelope("evidence.manifest", "evidence_manifest", scope, item.outbox_item_id, payload, self._now()),
            path,
        )

    def _completion_request(
        self, scope: AgentInstallationScope, item: _OutboxItem
    ) -> ContractEnvelope[EvidenceUploadCompletion]:
        try:
            payload = EvidenceUploadCompletion.model_validate(_object_payload(item))
            if payload.outbox_item_id != item.outbox_item_id:
                raise ValueError("completion identity mismatch")
        except (TypeError, ValueError) as exc:
            raise EdgeOutboxSyncError("COMPLETION_PAYLOAD_INVALID", retryable=False) from exc
        return _envelope(
            "evidence.upload_completion",
            "evidence_upload_completion",
            scope,
            item.outbox_item_id,
            payload,
            self._now(),
        )

    def _freeze_wire_payload[PayloadT: EventLifecycle | EvidenceManifest](
        self,
        scope: AgentInstallationScope,
        item: _OutboxItem,
        *,
        contract_name: str,
        operation_kind: str,
        payload_type: type[PayloadT],
        candidate: PayloadT,
    ) -> PayloadT:
        """Persist and reuse the first exact cloud payload for a legacy item.

        P1-015 predates authenticated sync payloads, so its canonical local
        record is provenance rather than the wire representation.  This bridge
        freezes the first valid typed wire payload before any transport call.
        In particular it prevents a later capability-advertisement change from
        changing the P1-030/P1-031 cloud digest for the same outbox identity.
        """

        candidate_document = candidate.model_dump(mode="json")
        candidate_canonical = canonical_bytes(cast(JsonValue, candidate_document))
        candidate_digest = canonical_sha256(cast(JsonValue, candidate_document))
        now_text = _time_text(self._now())
        with EdgeOperationalStore(self._installation.paths.database_path) as store, store.transaction() as tx:
            _require_paired_scope(tx, scope)
            row = tx.execute(
                """SELECT contract_name, operation_kind, operation_schema_version,
                          payload_digest, canonical_payload
                   FROM outbox_wire_payloads WHERE outbox_item_id = ?""",
                (item.outbox_item_id,),
            ).fetchone()
            if row is None:
                tx.execute(
                    """INSERT INTO outbox_wire_payloads(
                           outbox_item_id, contract_name, operation_kind,
                           operation_schema_version, payload_digest, canonical_payload,
                           created_at, schema_version
                       ) VALUES (?, ?, ?, 1, ?, ?, ?, 1)""",
                    (
                        item.outbox_item_id,
                        contract_name,
                        operation_kind,
                        candidate_digest,
                        candidate_canonical,
                        now_text,
                    ),
                )
                return candidate
        if (
            str(row[0]) != contract_name
            or str(row[1]) != operation_kind
            or int(row[2]) != 1
        ):
            raise EdgeOutboxSyncError("WIRE_PAYLOAD_CONFLICT", retryable=False)
        try:
            canonical = bytes(row[4])
            document = parse_json_strict(canonical)
            if canonical_bytes(document) != canonical or canonical_sha256(document) != str(row[3]):
                raise ValueError("wire payload integrity mismatch")
            restored = payload_type.model_validate(document)
        except (TypeError, ValueError) as exc:
            raise EdgeOutboxSyncError("WIRE_PAYLOAD_INVALID", retryable=False) from exc
        return cast(PayloadT, restored)

    def _dispatch_manifest(self, scope: AgentInstallationScope, item: _OutboxItem, attempt: int) -> None:
        request, source = self._manifest_request(scope, item)
        progress = self._upload_progress(item.outbox_item_id)
        authorization: EvidenceManifestAuthorization | None = None
        if progress is None:
            authorization = self._transport.authorize_evidence_manifest(request)
            _validate_manifest_authorization(authorization, request, scope)
            self._acknowledge_manifest(scope, item, attempt, authorization.acknowledgement)
            progress = ("MANIFEST_ACKNOWLEDGED", None)
        if progress[0] == "COMPLETION_ENQUEUED":
            return
        version = self._transport.reconcile_evidence_upload(request)
        if version is None:
            _verify_local_artifact(source, request.payload.byte_size, request.payload.sha256)
            # A fresh grant is required only when the reconciliation authority
            # proved absence.  It is never persisted or logged.
            if authorization is None:
                authorization = self._transport.authorize_evidence_manifest(request)
                _validate_manifest_authorization(authorization, request, scope)
            version = self._transport.upload_evidence(authorization.upload_grant, source)
            _verify_local_artifact(source, request.payload.byte_size, request.payload.sha256)
        if not isinstance(version, str) or not version or len(version) > 1024:
            raise EdgeOutboxSyncError("OBJECT_VERSION_INVALID", retryable=True)
        self._enqueue_completion(scope, item, request.payload, version)

    def _upload_progress(self, manifest_outbox_item_id: str) -> tuple[str, str | None] | None:
        with EdgeOperationalStore(self._installation.paths.database_path) as store:
            row = store.fetch_one(
                """SELECT state, object_version_id FROM evidence_upload_progress
                   WHERE manifest_outbox_item_id = ?""",
                (manifest_outbox_item_id,),
            )
        return None if row is None else (str(row[0]), str(row[1]) if row[1] is not None else None)

    def _acknowledge_event(
        self,
        scope: AgentInstallationScope,
        item: _OutboxItem,
        attempt: int,
        request: ContractEnvelope[EventLifecycle],
        response: object,
    ) -> None:
        _validate_event_response(response, request, scope)
        assert isinstance(response, ContractEnvelope)
        self._acknowledge(scope, item, attempt, response.payload.model_dump(mode="json"))

    def _acknowledge_manifest(
        self,
        scope: AgentInstallationScope,
        item: _OutboxItem,
        attempt: int,
        response: ContractEnvelope[EvidenceManifestAcknowledgement],
    ) -> None:
        now_text = _time_text(self._now())
        document = response.payload.model_dump(mode="json")
        with EdgeOperationalStore(self._installation.paths.database_path) as store, store.transaction() as tx:
            _require_paired_scope(tx, scope)
            _persist_acknowledgement(tx, item, attempt, document, now_text)
            existing = tx.execute(
                """SELECT evidence_id FROM evidence_upload_progress
                   WHERE manifest_outbox_item_id = ?""",
                (item.outbox_item_id,),
            ).fetchone()
            if existing is None:
                tx.execute(
                    """INSERT INTO evidence_upload_progress(
                           manifest_outbox_item_id, completion_outbox_item_id, evidence_id,
                           state, object_version_id, created_at, updated_at, schema_version
                       ) VALUES (?, NULL, ?, 'MANIFEST_ACKNOWLEDGED', NULL, ?, ?, 1)""",
                    (item.outbox_item_id, item.referenced_resource_id, now_text, now_text),
                )
            elif str(existing[0]) != item.referenced_resource_id:
                raise EdgeOutboxSyncError("EVIDENCE_PROGRESS_CONFLICT", retryable=False)

    def _acknowledge_completion(
        self,
        scope: AgentInstallationScope,
        item: _OutboxItem,
        attempt: int,
        request: ContractEnvelope[EvidenceUploadCompletion],
        response: object,
    ) -> None:
        _validate_completion_response(response, request, scope)
        assert isinstance(response, ContractEnvelope)
        self._acknowledge(scope, item, attempt, response.payload.model_dump(mode="json"))

    def _acknowledge(
        self,
        scope: AgentInstallationScope,
        item: _OutboxItem,
        attempt: int,
        document: Mapping[str, Any],
    ) -> None:
        now_text = _time_text(self._now())
        with EdgeOperationalStore(self._installation.paths.database_path) as store, store.transaction() as tx:
            _require_paired_scope(tx, scope)
            _persist_acknowledgement(tx, item, attempt, document, now_text)

    def _enqueue_completion(
        self,
        scope: AgentInstallationScope,
        manifest_item: _OutboxItem,
        manifest: EvidenceManifest,
        object_version_id: str,
    ) -> None:
        now_text = _time_text(self._now())
        with EdgeOperationalStore(self._installation.paths.database_path) as store, store.transaction() as tx:
            _require_paired_scope(tx, scope)
            current = tx.execute(
                """SELECT state, completion_outbox_item_id, evidence_id
                   FROM evidence_upload_progress WHERE manifest_outbox_item_id = ?""",
                (manifest_item.outbox_item_id,),
            ).fetchone()
            if current is None or str(current[2]) != manifest.evidence_id:
                raise EdgeOutboxSyncError("EVIDENCE_PROGRESS_UNAVAILABLE", retryable=False)
            if str(current[0]) == "COMPLETION_ENQUEUED":
                return
            completion_id = new_identity(IdentityKind.OUTBOX_ITEM)
            payload = EvidenceUploadCompletion(
                correlation_id=_correlation_for(completion_id),
                advertisement=self._advertisement,
                outbox_item_id=completion_id,
                evidence_id=manifest.evidence_id,
                object_version_id=object_version_id,
            )
            document = payload.model_dump(mode="json")
            canonical = canonical_bytes(document)
            tx.execute(
                """INSERT INTO outbox_operations(
                       outbox_item_id, agent_installation_id, organization_id, facility_id,
                       camera_id, operation_kind, operation_schema_version,
                       referenced_resource_kind, referenced_resource_id, payload_digest,
                       canonical_payload, state, attempt_count, next_attempt_at,
                       last_error_code, last_error_correlation_id, last_error_retryable,
                       created_at, acknowledged_at, schema_version
                   ) VALUES (?, ?, ?, ?, ?, ?, 1, 'evidence_upload', ?, ?, ?,
                             'PENDING', 0, NULL, NULL, NULL, NULL, ?, NULL, 1)""",
                (
                    completion_id,
                    scope.agent_installation_id,
                    scope.organization_id,
                    scope.facility_id,
                    manifest.camera_id,
                    _COMPLETION_OPERATION,
                    manifest.evidence_id,
                    canonical_sha256(document),
                    canonical,
                    now_text,
                ),
            )
            tx.execute(
                """UPDATE evidence_upload_progress
                   SET state = 'COMPLETION_ENQUEUED', completion_outbox_item_id = ?,
                       object_version_id = ?, updated_at = ?
                   WHERE manifest_outbox_item_id = ?""",
                (completion_id, object_version_id, now_text, manifest_item.outbox_item_id),
            )
            # The manifest acknowledgement was already persisted before any
            # object work.  Its dispatcher row becomes terminal only once the
            # separately durable completion operation exists, so a crash in
            # between remains eligible for reconciliation.
            tx.execute(
                """UPDATE outbox_operations
                   SET state = 'ACKNOWLEDGED', acknowledged_at = ?, next_attempt_at = NULL,
                       last_error_code = NULL, last_error_correlation_id = NULL,
                       last_error_retryable = NULL
                   WHERE outbox_item_id = ?""",
                (now_text, manifest_item.outbox_item_id),
            )
            tx.execute(
                """UPDATE outbox_retry_attempts
                   SET completed_at = ?, disposition = 'ACKNOWLEDGED', error_code = NULL,
                       correlation_id = NULL, next_attempt_at = NULL
                   WHERE outbox_item_id = ? AND attempt_number = ?""",
                (now_text, manifest_item.outbox_item_id, manifest_item.attempt_count + 1),
            )

    def _retry(self, scope: AgentInstallationScope, outbox_item_id: str, code: str) -> None:
        now = self._now()
        now_text = _time_text(now)
        with EdgeOperationalStore(self._installation.paths.database_path) as store, store.transaction() as tx:
            _require_paired_scope(tx, scope)
            row = tx.execute(
                "SELECT attempt_count FROM outbox_operations WHERE outbox_item_id = ?",
                (outbox_item_id,),
            ).fetchone()
            if row is None:
                return
            attempt = int(row[0])
            if attempt < 1:
                return
            next_text = _time_text(now + self._backoff.delay_for(attempt, jitter=self._jitter))
            correlation_id = _correlation_for(outbox_item_id)
            tx.execute(
                """UPDATE outbox_operations
                   SET state = 'RETRYABLE_FAILURE', next_attempt_at = ?,
                       last_error_code = ?, last_error_correlation_id = ?,
                       last_error_retryable = 1 WHERE outbox_item_id = ?""",
                (next_text, code, correlation_id, outbox_item_id),
            )
            tx.execute(
                """UPDATE outbox_retry_attempts
                   SET completed_at = ?, disposition = 'RETRYABLE_FAILURE',
                       error_code = ?, correlation_id = ?, next_attempt_at = ?
                   WHERE outbox_item_id = ? AND attempt_number = ?""",
                (now_text, code, correlation_id, next_text, outbox_item_id, attempt),
            )

    def _quarantine(self, scope: AgentInstallationScope, outbox_item_id: str, code: str) -> None:
        now_text = _time_text(self._now())
        correlation_id = _correlation_for(outbox_item_id)
        with EdgeOperationalStore(self._installation.paths.database_path) as store, store.transaction() as tx:
            _require_paired_scope(tx, scope)
            row = tx.execute(
                "SELECT attempt_count FROM outbox_operations WHERE outbox_item_id = ?",
                (outbox_item_id,),
            ).fetchone()
            if row is None:
                return
            attempt = int(row[0])
            tx.execute(
                """UPDATE outbox_operations
                   SET state = 'QUARANTINED', next_attempt_at = NULL,
                       last_error_code = ?, last_error_correlation_id = ?,
                       last_error_retryable = 0 WHERE outbox_item_id = ?""",
                (code, correlation_id, outbox_item_id),
            )
            if attempt > 0:
                tx.execute(
                    """UPDATE outbox_retry_attempts
                       SET completed_at = ?, disposition = 'PERMANENT_FAILURE',
                           error_code = ?, correlation_id = ?, next_attempt_at = NULL
                       WHERE outbox_item_id = ? AND attempt_number = ?""",
                    (now_text, code, correlation_id, outbox_item_id, attempt),
                )
            existing = tx.execute(
                "SELECT outbox_item_id FROM quarantine_entries WHERE outbox_item_id = ?",
                (outbox_item_id,),
            ).fetchone()
            if existing is None:
                tx.execute(
                    """INSERT INTO quarantine_entries(
                           outbox_item_id, reason_code, correlation_id, quarantined_at,
                           released_at, resolution_code, schema_version
                       ) VALUES (?, ?, ?, ?, NULL, NULL, 1)""",
                    (outbox_item_id, code, correlation_id, now_text),
                )


def _persist_acknowledgement(
    tx: EdgeTransaction,
    item: _OutboxItem,
    attempt: int,
    document: Mapping[str, Any],
    now_text: str,
) -> None:
    canonical = canonical_bytes(cast(JsonValue, document))
    existing = tx.execute(
        "SELECT canonical_acknowledgement FROM acknowledgements WHERE outbox_item_id = ?",
        (item.outbox_item_id,),
    ).fetchone()
    if existing is None:
        tx.execute(
            """INSERT INTO acknowledgements(
                   outbox_item_id, acknowledgement_schema_version, acknowledgement_digest,
                   canonical_acknowledgement, cloud_result_id, acknowledged_at, schema_version
               ) VALUES (?, 1, ?, ?, NULL, ?, 1)""",
            (item.outbox_item_id, canonical_sha256(cast(JsonValue, document)), canonical, now_text),
        )
    elif bytes(existing[0]) != canonical:
        raise EdgeOutboxSyncError("ACKNOWLEDGEMENT_CONFLICT", retryable=False)
    tx.execute(
        """UPDATE outbox_operations
           SET state = 'ACKNOWLEDGED', acknowledged_at = ?, next_attempt_at = NULL,
               last_error_code = NULL, last_error_correlation_id = NULL,
               last_error_retryable = NULL WHERE outbox_item_id = ?""",
        (now_text, item.outbox_item_id),
    )
    tx.execute(
        """UPDATE outbox_retry_attempts
           SET completed_at = ?, disposition = 'ACKNOWLEDGED', error_code = NULL,
               correlation_id = NULL, next_attempt_at = NULL
           WHERE outbox_item_id = ? AND attempt_number = ?""",
        (now_text, item.outbox_item_id, attempt),
    )


def _require_paired_scope(tx: EdgeTransaction, scope: AgentInstallationScope) -> None:
    row = tx.execute(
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
        raise EdgeOutboxSyncError("LOCAL_SCOPE_INVALID", retryable=False)


def _envelope[PayloadT: EventLifecycle | EvidenceManifest | EvidenceUploadCompletion](
    contract_name: str,
    operation_kind: str,
    scope: AgentInstallationScope,
    outbox_item_id: str,
    payload: PayloadT,
    now: datetime,
) -> ContractEnvelope[PayloadT]:
    return ContractEnvelope[PayloadT].create(
        contract_name=contract_name,
        schema_version=1,
        operation=OperationReference(kind=operation_kind, identity=outbox_item_id),
        scope=scope,
        payload=payload,
        produced_at=_utc_now(now),
    )


def _validate_event_response(
    response: object,
    request: ContractEnvelope[EventLifecycle],
    scope: AgentInstallationScope,
) -> None:
    if not isinstance(response, ContractEnvelope) or not isinstance(response.payload, EventLifecycleAcknowledgement):
        raise EdgeOutboxSyncError("EVENT_RESPONSE_INVALID", retryable=False)
    _validate_response_contract(response, "event.lifecycle_result", EventLifecycleAcknowledgement)
    if (
        response.scope != scope
        or response.payload.request_message_id != request.message_id
        or response.payload.outbox_item_id != request.payload.outbox_item_id
        or response.payload.event_id != request.payload.event_id
    ):
        raise EdgeOutboxSyncError("EVENT_RESPONSE_CONFLICT", retryable=False)


def _validate_manifest_authorization(
    authorization: object,
    request: ContractEnvelope[EvidenceManifest],
    scope: AgentInstallationScope,
) -> None:
    if not isinstance(authorization, EvidenceManifestAuthorization):
        raise EdgeOutboxSyncError("MANIFEST_RESPONSE_INVALID", retryable=False)
    response = authorization.acknowledgement
    if not isinstance(response, ContractEnvelope) or not isinstance(response.payload, EvidenceManifestAcknowledgement):
        raise EdgeOutboxSyncError("MANIFEST_RESPONSE_INVALID", retryable=False)
    _validate_response_contract(response, "evidence.manifest_result", EvidenceManifestAcknowledgement)
    if (
        response.scope != scope
        or response.payload.request_message_id != request.message_id
        or response.payload.outbox_item_id != request.payload.outbox_item_id
        or response.payload.evidence_id != request.payload.evidence_id
        or response.payload.event_id != request.payload.event_id
        or authorization.upload_grant.evidence_id != request.payload.evidence_id
        or authorization.upload_grant.operation != "PUT"
    ):
        raise EdgeOutboxSyncError("MANIFEST_RESPONSE_CONFLICT", retryable=False)


def _validate_completion_response(
    response: object,
    request: ContractEnvelope[EvidenceUploadCompletion],
    scope: AgentInstallationScope,
) -> None:
    if not isinstance(response, ContractEnvelope) or not isinstance(
        response.payload, EvidenceUploadCompletionAcknowledgement
    ):
        raise EdgeOutboxSyncError("COMPLETION_RESPONSE_INVALID", retryable=False)
    _validate_response_contract(response, "evidence.upload_completion_result", EvidenceUploadCompletionAcknowledgement)
    if (
        response.scope != scope
        or response.payload.request_message_id != request.message_id
        or response.payload.outbox_item_id != request.payload.outbox_item_id
        or response.payload.evidence_id != request.payload.evidence_id
        or response.payload.object_version_id != request.payload.object_version_id
    ):
        raise EdgeOutboxSyncError("COMPLETION_RESPONSE_CONFLICT", retryable=False)


def _validate_response_contract(response: ContractEnvelope[Any], name: str, payload_type: type[Any]) -> None:
    definition = TRUST_CONTRACT_CATALOGUE.definition(name)
    if definition is None:
        raise EdgeOutboxSyncError("RESPONSE_CONTRACT_UNAVAILABLE", retryable=False)
    try:
        response.canonical_bytes()
        validate_envelope_policy(
            response,
            definition,
            expected_direction=definition.direction,
            expected_payload_type=payload_type,
        )
    except (TypeError, ValueError) as exc:
        raise EdgeOutboxSyncError("RESPONSE_CONTRACT_INVALID", retryable=False) from exc


def _object_payload(item: _OutboxItem) -> dict[str, Any]:
    value = parse_json_strict(item.canonical_payload)
    if not isinstance(value, dict) or any(not isinstance(key, str) for key in value):
        raise ValueError("outbox payload must be an object")
    return value


def _object(value: Mapping[str, Any], key: str) -> dict[str, Any]:
    nested = value.get(key)
    if not isinstance(nested, dict) or any(not isinstance(name, str) for name in nested):
        raise TypeError(f"{key} is invalid")
    return nested


def _string(value: Mapping[str, Any], key: str) -> str:
    result = value.get(key)
    if not isinstance(result, str):
        raise TypeError(f"{key} is invalid")
    return result


def _optional_string(value: Mapping[str, Any], key: str) -> str | None:
    result = value.get(key)
    if result is not None and not isinstance(result, str):
        raise TypeError(f"{key} is invalid")
    return result


def _integer(value: Mapping[str, Any], key: str) -> int:
    result = value.get(key)
    if isinstance(result, bool) or not isinstance(result, int):
        raise TypeError(f"{key} is invalid")
    return result


def _correlation_for(outbox_item_id: str) -> str:
    return "corr_" + hashlib.sha256(f"warehouse-vpc:p1-032:{outbox_item_id}".encode()).hexdigest()[:32]


def _safe_evidence_path(root: Path, relative_path: str) -> Path:
    relative = Path(relative_path)
    if relative.is_absolute() or ".." in relative.parts or not relative.parts:
        raise EdgeOutboxSyncError("LOCAL_EVIDENCE_PATH_INVALID", retryable=False)
    path = root / relative
    current = root
    try:
        root_stat = os.lstat(root)
        if stat.S_ISLNK(root_stat.st_mode) or not stat.S_ISDIR(root_stat.st_mode):
            raise OSError
        for part in relative.parts:
            current /= part
            metadata = os.lstat(current)
            if stat.S_ISLNK(metadata.st_mode):
                raise OSError
        if not stat.S_ISREG(metadata.st_mode):
            raise OSError
    except OSError as exc:
        raise EdgeOutboxSyncError("LOCAL_EVIDENCE_PATH_INVALID", retryable=False) from exc
    return path


def _verify_local_artifact(path: Path, expected_size: int, expected_sha256: str) -> None:
    try:
        before = os.stat(path, follow_symlinks=False)
        digest = hashlib.sha256()
        with path.open("rb") as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(chunk)
        after = os.stat(path, follow_symlinks=False)
    except OSError as exc:
        raise EdgeOutboxSyncError("LOCAL_EVIDENCE_UNAVAILABLE", retryable=False) from exc
    if (
        before.st_dev,
        before.st_ino,
        before.st_size,
        before.st_mtime_ns,
    ) != (
        after.st_dev,
        after.st_ino,
        after.st_size,
        after.st_mtime_ns,
    ) or before.st_size != expected_size or digest.hexdigest() != expected_sha256:
        raise EdgeOutboxSyncError("LOCAL_EVIDENCE_INTEGRITY", retryable=False)


def _utc_now(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("outbox clock must be timezone-aware")
    return value.astimezone(UTC)


def _time_text(value: datetime) -> str:
    return _utc_now(value).isoformat()


def _timestamp(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("timestamp is invalid") from exc
    return _utc_now(parsed)


def _default_jitter() -> float:
    # Stable process-local entropy is sufficient for the interval; this value
    # is never part of operation identity or durable payload content.
    return int.from_bytes(os.urandom(8), "big") / ((1 << 64) - 1)


__all__ = [
    "EdgeOutboxDispatcher",
    "EdgeOutboxSyncError",
    "EdgeOutboxTransport",
    "EvidenceManifestAuthorization",
    "EvidenceUploadGrant",
    "OutboxBackoffPolicy",
    "OutboxDispatchResult",
]
