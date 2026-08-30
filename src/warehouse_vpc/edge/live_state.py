"""Durable state transitions for the Phase 2 live edge adapter.

This module owns local durable coordinates plus one explicitly bounded setup
JPEG while its exact cloud delivery is unresolved. It does not connect to a
source, resolve credentials, run inference, publish cloud status, or create a
second delivery queue. The setup JPEG is deleted in the same transaction that
records a terminal setup result, or by bounded expiry cleanup.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import cast

from warehouse_vpc.contracts.canonical import (
    JsonValue,
    canonical_bytes,
    canonical_sha256,
    parse_json_strict,
)
from warehouse_vpc.contracts.identity import IdentityKind, require_identity
from warehouse_vpc.contracts.live import (
    CameraObservedState,
    ClockSafetyCondition,
    CoverageGapReason,
    DesiredLiveState,
    LiveShadowConfigurationBundle,
    SetupOperationResult,
    SetupSnapshotResult,
    SourceTestResult,
)
from warehouse_vpc.contracts.scope import AgentInstallationScope, CameraScope
from warehouse_vpc.edge.store import EdgeOperationalStore, EdgeTransaction

_LIVE_SCHEMA_VERSION = 1
_HEX_DIGEST_LENGTH = 64


class LiveEdgeStateError(RuntimeError):
    """A local live-state transition would be ambiguous or unsafe."""


class LiveStateConflictError(LiveEdgeStateError):
    """A reused opaque ID names a materially different durable fact."""


class LiveConfigurationApplicationState(StrEnum):
    """The local handling state for one immutable live configuration."""

    STAGED = "STAGED"
    ACKNOWLEDGED = "ACKNOWLEDGED"
    BLOCKED = "BLOCKED"
    SUPERSEDED = "SUPERSEDED"


class LiveSetupOperationState(StrEnum):
    """A receipt can be pending/interrupted locally or terminal by contract."""

    PENDING = "PENDING"
    INTERRUPTED = "INTERRUPTED"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    CAMERA_BUSY = "CAMERA_BUSY"
    EXPIRED = "EXPIRED"


class LiveBlockCode(StrEnum):
    """Finite local configuration blockers suitable for later status reporting."""

    CONFIGURATION_INVALID = "CONFIGURATION_INVALID"
    CAPABILITY_UNSUPPORTED = "CAPABILITY_UNSUPPORTED"
    CREDENTIAL_UNAVAILABLE = "CREDENTIAL_UNAVAILABLE"
    CONFIRMATION_STALE = "CONFIRMATION_STALE"
    PROFILE_FRAME_MISMATCH = "PROFILE_FRAME_MISMATCH"
    HOST_ADMISSION_FAILED = "HOST_ADMISSION_FAILED"
    DISK_RESERVE_LOW = "DISK_RESERVE_LOW"
    INFERENCE_UNAVAILABLE = "INFERENCE_UNAVAILABLE"
    EVIDENCE_UNAVAILABLE = "EVIDENCE_UNAVAILABLE"
    RUNTIME_UNAVAILABLE = "RUNTIME_UNAVAILABLE"


@dataclass(frozen=True, slots=True)
class LiveRuntimeSnapshot:
    """Safe current coordinates for one camera, suitable for later reporting."""

    scope: CameraScope
    configuration_bundle_id: str | None
    requested_state: DesiredLiveState
    acknowledged_state: DesiredLiveState | None
    observed_state: str
    processing_run_id: str | None
    stream_session_id: str | None
    last_observed_at: str | None
    last_transition_reason: str | None
    updated_at: str | None = None
    clock_safety: ClockSafetyCondition = ClockSafetyCondition.TRUSTED


@dataclass(frozen=True, slots=True)
class LiveCoverageGapSnapshot:
    """One local coverage transition with its durable local coordinate."""

    coverage_gap_id: int
    scope: CameraScope
    prior_stream_session_id: str | None
    started_at: str
    ended_at: str | None
    reason: CoverageGapReason


@dataclass(frozen=True, slots=True)
class LiveRecoveryResult:
    """Counts from an explicit process-start recovery pass."""

    sessions_closed: int
    runs_interrupted: int
    gaps_opened: int
    operations_interrupted: int


@dataclass(frozen=True, slots=True)
class LiveSetupSnapshotProgress:
    """Exact bounded media and immutable delivery coordinates pending verification."""

    operation_id: str
    frame_width: int
    frame_height: int
    byte_size: int
    sha256_digest: str
    jpeg_content: bytes = field(repr=False)
    manifest_operation_id: str
    manifest_correlation_id: str
    completion_operation_id: str
    completion_correlation_id: str
    evidence_id: str | None
    object_version_id: str | None


FaultHook = Callable[[str], None]


class LiveEdgeState:
    """Apply atomic, idempotent local live state transitions through one store."""

    def __init__(
        self,
        store: EdgeOperationalStore,
        *,
        now: Callable[[], datetime] | None = None,
        fault_hook: FaultHook | None = None,
    ) -> None:
        self._store = store
        self._now = now or (lambda: datetime.now(UTC))
        self._fault_hook = fault_hook

    def stage_configuration(self, bundle: LiveShadowConfigurationBundle) -> None:
        """Persist immutable, secret-free configuration facts before application.

        This deliberately does not make the source runnable.  P2-015 owns
        validation and acknowledgement of a delivered bundle.
        """

        scope = bundle.semantic_configuration.scope
        self._require_scope(scope)
        staged_at = self._time_text()
        values = (
            bundle.configuration_bundle_id,
            scope.agent_installation_id,
            scope.organization_id,
            scope.facility_id,
            scope.camera_id,
            bundle.configuration_version,
            bundle.content_digest,
            bundle.semantic_digest,
            bundle.confirmation.confirmation_operation_id,
            bundle.semantic_configuration.location_profile.location_profile_id,
            bundle.semantic_configuration.location_profile.version,
            bundle.semantic_configuration.location_profile.content_hash,
            bundle.desired_state.value,
        )
        with self._store.transaction() as transaction:
            self._require_paired_camera(transaction, scope)
            existing = transaction.execute(
                """SELECT configuration_bundle_id, agent_installation_id, organization_id,
                          facility_id, camera_id, configuration_version, content_digest,
                          semantic_digest, confirmation_operation_id, location_profile_id,
                          location_profile_version, location_profile_hash, requested_state
                   FROM live_configuration_applications
                   WHERE configuration_bundle_id = ?""",
                (bundle.configuration_bundle_id,),
            ).fetchone()
            latest = transaction.execute(
                """SELECT MAX(configuration_version)
                   FROM live_configuration_applications
                   WHERE agent_installation_id = ? AND camera_id = ?""",
                (scope.agent_installation_id, scope.camera_id),
            ).fetchone()
            latest_version = (
                None
                if latest is None or latest[0] is None
                else int(latest[0])
            )
            if existing is None:
                if (
                    latest_version is not None
                    and bundle.configuration_version <= latest_version
                ):
                    raise LiveStateConflictError(
                        "live configuration version must advance monotonically"
                    )
                transaction.execute(
                    """INSERT INTO live_configuration_applications(
                           configuration_bundle_id, agent_installation_id, organization_id,
                           facility_id, camera_id, configuration_version, content_digest,
                           semantic_digest, confirmation_operation_id, location_profile_id,
                           location_profile_version, location_profile_hash, requested_state,
                           application_state, staged_at, acknowledged_at, blocked_at,
                           safe_block_code, schema_version
                       ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'STAGED', ?,
                                 NULL, NULL, NULL, ?)""",
                    (*values, staged_at, _LIVE_SCHEMA_VERSION),
                )
            else:
                if (
                    latest_version is not None
                    and bundle.configuration_version < latest_version
                ):
                    raise LiveStateConflictError("live configuration is superseded")
                if existing != values:
                    raise LiveStateConflictError(
                        "live configuration identity was reused differently"
                    )
            document = canonical_bytes(bundle.model_dump(mode="json"))
            stored_document = transaction.execute(
                """SELECT content_digest, canonical_bundle
                   FROM live_configuration_documents WHERE configuration_bundle_id = ?""",
                (bundle.configuration_bundle_id,),
            ).fetchone()
            if stored_document is None:
                transaction.execute(
                    """INSERT INTO live_configuration_documents(
                           configuration_bundle_id, content_digest, canonical_bundle, stored_at,
                           schema_version
                       ) VALUES (?, ?, ?, ?, ?)""",
                    (
                        bundle.configuration_bundle_id,
                        bundle.content_digest,
                        document,
                        staged_at,
                        _LIVE_SCHEMA_VERSION,
                    ),
                )
            elif (
                str(stored_document[0]) != bundle.content_digest
                or bytes(stored_document[1]) != document
            ):
                raise LiveStateConflictError("live configuration document was reused differently")
            self._ensure_runtime_row(transaction, scope, staged_at)
            self._fault("after_configuration_stage")

    def require_configuration_candidate(
        self, bundle: LiveShadowConfigurationBundle
    ) -> None:
        """Read-only preflight before protected credential synchronization.

        Staging repeats these checks transactionally. This earlier boundary
        prevents a known stale or identity-conflicting cloud response from
        causing credential work before it is rejected.
        """

        if not isinstance(bundle, LiveShadowConfigurationBundle):
            raise TypeError("bundle must be a live shadow configuration")
        scope = bundle.semantic_configuration.scope
        self._require_scope(scope)
        values = (
            bundle.configuration_bundle_id,
            scope.agent_installation_id,
            scope.organization_id,
            scope.facility_id,
            scope.camera_id,
            bundle.configuration_version,
            bundle.content_digest,
            bundle.semantic_digest,
            bundle.confirmation.confirmation_operation_id,
            bundle.semantic_configuration.location_profile.location_profile_id,
            bundle.semantic_configuration.location_profile.version,
            bundle.semantic_configuration.location_profile.content_hash,
            bundle.desired_state.value,
        )
        document = canonical_bytes(bundle.model_dump(mode="json"))
        with self._store.transaction() as transaction:
            self._require_paired_camera(transaction, scope)
            existing = transaction.execute(
                """SELECT configuration_bundle_id, agent_installation_id, organization_id,
                          facility_id, camera_id, configuration_version, content_digest,
                          semantic_digest, confirmation_operation_id, location_profile_id,
                          location_profile_version, location_profile_hash, requested_state
                   FROM live_configuration_applications
                   WHERE configuration_bundle_id = ?""",
                (bundle.configuration_bundle_id,),
            ).fetchone()
            latest = transaction.execute(
                """SELECT MAX(configuration_version)
                   FROM live_configuration_applications
                   WHERE agent_installation_id = ? AND camera_id = ?""",
                (scope.agent_installation_id, scope.camera_id),
            ).fetchone()
            latest_version = (
                None
                if latest is None or latest[0] is None
                else int(latest[0])
            )
            if (
                existing is None
                and latest_version is not None
                and bundle.configuration_version <= latest_version
            ):
                raise LiveStateConflictError(
                    "live configuration version must advance monotonically"
                )
            if existing is not None:
                if (
                    latest_version is not None
                    and bundle.configuration_version < latest_version
                ):
                    raise LiveStateConflictError("live configuration is superseded")
                if existing != values:
                    raise LiveStateConflictError(
                        "live configuration identity was reused differently"
                    )
                stored_document = transaction.execute(
                    """SELECT content_digest, canonical_bundle
                       FROM live_configuration_documents
                       WHERE configuration_bundle_id = ?""",
                    (bundle.configuration_bundle_id,),
                ).fetchone()
                if (
                    stored_document is None
                    or str(stored_document[0]) != bundle.content_digest
                    or bytes(stored_document[1]) != document
                ):
                    raise LiveStateConflictError(
                        "live configuration document was reused differently"
                    )

    def acknowledge_configuration(
        self,
        scope: CameraScope,
        configuration_bundle_id: str,
        *,
        blocked: bool = False,
        safe_block_code: LiveBlockCode | None = None,
    ) -> None:
        """Record a local acknowledgement or visible safe configuration block."""

        self._require_scope(scope)
        require_identity(configuration_bundle_id, IdentityKind.CONFIGURATION_BUNDLE)
        if blocked != (safe_block_code is not None):
            raise ValueError("a blocked application requires exactly one safe block code")
        if safe_block_code is not None and not isinstance(safe_block_code, LiveBlockCode):
            raise TypeError("safe_block_code must be an allowlisted live block code")
        now = self._time_text()
        with self._store.transaction() as transaction:
            self._require_paired_camera(transaction, scope)
            application = self._application_for_camera(
                transaction, scope.camera_id, configuration_bundle_id
            )
            latest = transaction.execute(
                """SELECT MAX(configuration_version)
                   FROM live_configuration_applications
                   WHERE agent_installation_id = ? AND camera_id = ?""",
                (scope.agent_installation_id, scope.camera_id),
            ).fetchone()
            if (
                latest is not None
                and latest[0] is not None
                and int(str(application[4])) < int(latest[0])
            ):
                raise LiveStateConflictError("live configuration is superseded")
            requested = DesiredLiveState(str(application[0]))
            prior_application_state = str(application[1])
            prior_processing_failure = application[2]
            if blocked:
                assert safe_block_code is not None
                self._apply_configuration_block(
                    transaction,
                    scope,
                    configuration_bundle_id=configuration_bundle_id,
                    requested=requested,
                    safe_block_code=safe_block_code,
                    now=now,
                )
            else:
                if prior_application_state == "BLOCKED" and prior_processing_failure is not None:
                    raise LiveEdgeStateError(
                        "a processing-failed configuration requires a fresh audited request"
                    )
                runtime = self._runtime_for_camera(transaction, scope.camera_id)
                if (
                    prior_application_state == "ACKNOWLEDGED"
                    and runtime[0] is not None
                    and str(runtime[0]) == configuration_bundle_id
                ):
                    if runtime[2] != requested.value or runtime[3] != requested.value:
                        raise LiveStateConflictError(
                            "acknowledged live configuration runtime is inconsistent"
                        )
                    self._fault("after_configuration_acknowledgement")
                    return
                if (
                    (runtime[5] is not None or runtime[6] is not None)
                    and runtime[0] is not None
                    and str(runtime[0]) != configuration_bundle_id
                ):
                    # A replacement is an observation discontinuity.  The
                    # approved contract has no separate replacement reason,
                    # so represent the mandatory revalidation interval as a
                    # visible configuration block rather than pretending it
                    # was continuously observed.
                    self._end_active_session(
                        transaction,
                        scope,
                        reason=CoverageGapReason.BLOCKED_CONFIGURATION,
                        at=now,
                    )
                transaction.execute(
                    """UPDATE live_configuration_applications
                       SET application_state = 'ACKNOWLEDGED', acknowledged_at = ?,
                           blocked_at = NULL, safe_block_code = NULL,
                           processing_failure_code = NULL
                       WHERE configuration_bundle_id = ?""",
                    (now, configuration_bundle_id),
                )
                if requested is DesiredLiveState.PAUSED:
                    self._end_active_session(
                        transaction,
                        scope,
                        reason=CoverageGapReason.PAUSED,
                        at=now,
                    )
                    observed = CameraObservedState.PAUSED.value
                    reason = CoverageGapReason.PAUSED.value
                else:
                    observed = CameraObservedState.SHADOW_STARTING.value
                    reason = None
                self._update_runtime(
                    transaction,
                    scope.camera_id,
                    configuration_bundle_id=configuration_bundle_id,
                    requested_state=requested,
                    acknowledged_state=requested,
                    observed_state=observed,
                    processing_run_id=None,
                    stream_session_id=None,
                    transition_reason=reason,
                    updated_at=now,
                )
            self._fault("after_configuration_acknowledgement")

    def block_configuration_if_current(
        self,
        scope: CameraScope,
        configuration_bundle_id: str,
        *,
        safe_block_code: LiveBlockCode,
    ) -> bool:
        """Atomically block only the exact configuration still owning runtime state.

        Live inference executes concurrently with control polling. A failure from
        an older adapter must therefore never block a replacement that became
        current while model, evaluator, or evidence work was in flight.
        """

        self._require_scope(scope)
        require_identity(configuration_bundle_id, IdentityKind.CONFIGURATION_BUNDLE)
        if not isinstance(safe_block_code, LiveBlockCode):
            raise TypeError("safe_block_code must be an allowlisted live block code")
        now = self._time_text()
        with self._store.transaction() as transaction:
            self._require_paired_camera(transaction, scope)
            application = self._application_for_camera(
                transaction, scope.camera_id, configuration_bundle_id
            )
            runtime = self._runtime_for_camera(transaction, scope.camera_id)
            if runtime[0] is None or str(runtime[0]) != configuration_bundle_id:
                return False

            requested = DesiredLiveState(str(application[0]))
            application_state = str(application[1])
            processing_failure = _processing_failure_code(safe_block_code)
            stored_processing_failure = (
                str(application[2]) if application[2] is not None else None
            )
            stored_safe_block = str(application[3]) if application[3] is not None else None
            if application_state == "BLOCKED":
                return (
                    stored_processing_failure == processing_failure
                    if processing_failure is not None
                    else stored_safe_block == safe_block_code.value
                )
            if (
                application_state != "ACKNOWLEDGED"
                or runtime[2] != requested.value
                or runtime[3] != requested.value
            ):
                return False

            self._apply_configuration_block(
                transaction,
                scope,
                configuration_bundle_id=configuration_bundle_id,
                requested=requested,
                safe_block_code=safe_block_code,
                now=now,
            )
            self._fault("after_configuration_acknowledgement")
            return True

    def start_processing_run(
        self,
        scope: CameraScope,
        processing_run_id: str,
        *,
        expected_configuration_bundle_id: str | None = None,
    ) -> None:
        """Durably begin an acknowledged SHADOW adapter run before any session."""

        self._require_scope(scope)
        require_identity(processing_run_id, IdentityKind.PROCESSING_RUN)
        if expected_configuration_bundle_id is not None:
            require_identity(
                expected_configuration_bundle_id, IdentityKind.CONFIGURATION_BUNDLE
            )
        now = self._time_text()
        with self._store.transaction() as transaction:
            self._require_paired_camera(transaction, scope)
            setup_operation = transaction.execute(
                """SELECT 1 FROM live_setup_operation_receipts
                   WHERE camera_id = ? AND state = 'PENDING' LIMIT 1""",
                (scope.camera_id,),
            ).fetchone()
            if setup_operation is not None:
                raise LiveEdgeStateError(
                    "a setup operation must finish before live monitoring can start"
                )
            runtime = self._runtime_for_camera(transaction, scope.camera_id)
            if (
                expected_configuration_bundle_id is not None
                and runtime[0] != expected_configuration_bundle_id
            ):
                raise LiveEdgeStateError("live configuration changed before processing start")
            if (
                runtime[0] is None
                or runtime[2] != DesiredLiveState.SHADOW.value
                or runtime[3] != DesiredLiveState.SHADOW.value
            ):
                raise LiveEdgeStateError(
                    "a processing run requires an acknowledged SHADOW configuration"
                )
            if runtime[5] is not None:
                raise LiveEdgeStateError("a live processing run is already active for this camera")
            configuration_bundle_id = str(runtime[0])
            existing = transaction.execute(
                """SELECT camera_id, configuration_bundle_id, status
                   FROM live_processing_runs WHERE processing_run_id = ?""",
                (processing_run_id,),
            ).fetchone()
            if existing is None:
                transaction.execute(
                    """INSERT INTO live_processing_runs(
                           processing_run_id, agent_installation_id, organization_id,
                           facility_id, camera_id, configuration_bundle_id, status,
                           started_at, finished_at, tracker_generation, schema_version
                       ) VALUES (?, ?, ?, ?, ?, ?, 'STARTED', ?, NULL, 1, ?)""",
                    (
                        processing_run_id,
                        scope.agent_installation_id,
                        scope.organization_id,
                        scope.facility_id,
                        scope.camera_id,
                        configuration_bundle_id,
                        now,
                        _LIVE_SCHEMA_VERSION,
                    ),
                )
            elif existing != (scope.camera_id, configuration_bundle_id, "STARTED"):
                raise LiveStateConflictError("processing-run identity was reused differently")
            self._update_runtime(
                transaction,
                scope.camera_id,
                configuration_bundle_id=configuration_bundle_id,
                requested_state=DesiredLiveState.SHADOW,
                acknowledged_state=DesiredLiveState.SHADOW,
                observed_state=CameraObservedState.SHADOW_STARTING.value,
                processing_run_id=processing_run_id,
                stream_session_id=None,
                transition_reason=None,
                updated_at=now,
            )
            self._fault("after_processing_run_start")

    def open_stream_session(self, scope: CameraScope, stream_session_id: str) -> None:
        """Mark the first valid frame boundary and close any existing gap."""

        self._require_scope(scope)
        require_identity(stream_session_id, IdentityKind.STREAM_SESSION)
        now = self._time_text()
        with self._store.transaction() as transaction:
            self._require_paired_camera(transaction, scope)
            runtime = self._runtime_for_camera(transaction, scope.camera_id)
            if runtime[0] is None or runtime[5] is None:
                raise LiveEdgeStateError("a stream session requires an active live processing run")
            if runtime[6] is not None:
                raise LiveEdgeStateError("a stream session is already active for this camera")
            configuration_bundle_id = str(runtime[0])
            processing_run_id = str(runtime[5])
            run = transaction.execute(
                """SELECT configuration_bundle_id, tracker_generation, status
                   FROM live_processing_runs WHERE processing_run_id = ?""",
                (processing_run_id,),
            ).fetchone()
            if run is None or run[2] != "STARTED":
                raise LiveEdgeStateError("active live processing run is invalid")
            existing = transaction.execute(
                """SELECT processing_run_id, camera_id, configuration_bundle_id, ended_at
                   FROM live_stream_sessions WHERE stream_session_id = ?""",
                (stream_session_id,),
            ).fetchone()
            coordinates = (processing_run_id, scope.camera_id, configuration_bundle_id)
            if existing is None:
                transaction.execute(
                    """INSERT INTO live_stream_sessions(
                           stream_session_id, processing_run_id, agent_installation_id,
                           organization_id, facility_id, camera_id, configuration_bundle_id,
                           started_at, ended_at, end_reason, tracker_generation, schema_version
                       ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL, ?, ?)""",
                    (
                        stream_session_id,
                        processing_run_id,
                        scope.agent_installation_id,
                        scope.organization_id,
                        scope.facility_id,
                        scope.camera_id,
                        configuration_bundle_id,
                        now,
                        run[1],
                        _LIVE_SCHEMA_VERSION,
                    ),
                )
            elif tuple(existing[:3]) != coordinates or existing[3] is not None:
                raise LiveStateConflictError("stream-session identity was reused differently")
            transaction.execute(
                """UPDATE live_coverage_gaps SET ended_at = ?
                   WHERE camera_id = ? AND ended_at IS NULL""",
                (now, scope.camera_id),
            )
            self._update_runtime(
                transaction,
                scope.camera_id,
                configuration_bundle_id=configuration_bundle_id,
                requested_state=DesiredLiveState.SHADOW,
                acknowledged_state=DesiredLiveState.SHADOW,
                observed_state=CameraObservedState.MONITORING.value,
                processing_run_id=processing_run_id,
                stream_session_id=stream_session_id,
                transition_reason=None,
                updated_at=now,
            )
            self._fault("after_stream_session_open")

    def record_observed_frame(self, scope: CameraScope) -> None:
        """Advance only a bounded last-observed fact for the active session."""

        self._require_scope(scope)
        now = self._time_text()
        with self._store.transaction() as transaction:
            runtime = self._runtime_for_camera(transaction, scope.camera_id)
            if runtime[6] is None or runtime[4] != CameraObservedState.MONITORING.value:
                raise LiveEdgeStateError("an observed frame requires an active monitoring session")
            transaction.execute(
                """UPDATE live_camera_operational_state
                   SET last_observed_at = ?, updated_at = ? WHERE camera_id = ?""",
                (now, now, scope.camera_id),
            )

    def end_stream_session(self, scope: CameraScope, reason: CoverageGapReason) -> None:
        """End an observation boundary and open exactly one explicit coverage gap."""

        self._require_scope(scope)
        now = self._time_text()
        with self._store.transaction() as transaction:
            self._require_paired_camera(transaction, scope)
            self._end_active_session(transaction, scope, reason=reason, at=now)
            runtime = self._runtime_for_camera(transaction, scope.camera_id)
            paused = reason is CoverageGapReason.PAUSED
            processing_failure = _processing_failure_reason(reason)
            blocked = (
                reason is CoverageGapReason.BLOCKED_CONFIGURATION
                or processing_failure is not None
            )
            requested = DesiredLiveState.PAUSED if paused else DesiredLiveState(str(runtime[2]))
            if paused:
                acknowledged = DesiredLiveState.PAUSED
            elif processing_failure is not None:
                acknowledged = None
            else:
                acknowledged = (
                    DesiredLiveState(str(runtime[3])) if runtime[3] is not None else None
                )
            if processing_failure is not None and runtime[0] is not None:
                transaction.execute(
                    """UPDATE live_configuration_applications
                       SET application_state = 'BLOCKED', blocked_at = ?,
                           safe_block_code = NULL, processing_failure_code = ?
                       WHERE configuration_bundle_id = ?""",
                    (now, processing_failure, str(runtime[0])),
                )
            observed = (
                CameraObservedState.PAUSED.value
                if paused
                else CameraObservedState.BLOCKED_CONFIGURATION.value
                if blocked
                else CameraObservedState.SHADOW_STARTING.value
            )
            self._update_runtime(
                transaction,
                scope.camera_id,
                configuration_bundle_id=str(runtime[0]) if runtime[0] is not None else None,
                requested_state=requested,
                acknowledged_state=acknowledged,
                observed_state=observed,
                processing_run_id=None,
                stream_session_id=None,
                transition_reason=_runtime_transition_reason(reason),
                updated_at=now,
                processing_failure_state=processing_failure,
            )
            self._fault("after_stream_session_end")

    def begin_setup_operation(
        self,
        *,
        scope: CameraScope,
        operation_id: str,
        operation_kind: str,
        request_digest: str,
        requested_at: str,
        expires_at: str,
    ) -> LiveSetupOperationState:
        """Persist one idempotent, serialized setup-operation receipt."""

        self._require_scope(scope)
        require_identity(operation_id, IdentityKind.OPERATION)
        _require_digest(request_digest, "request_digest")
        if operation_kind not in {"source_test", "setup_snapshot"}:
            raise ValueError("operation_kind must be source_test or setup_snapshot")
        if expires_at <= requested_at:
            raise ValueError("expires_at must follow requested_at")
        with self._store.transaction() as transaction:
            self._require_paired_camera(transaction, scope)
            existing = transaction.execute(
                """SELECT agent_installation_id, organization_id, facility_id, camera_id,
                          operation_kind, request_digest, requested_at, expires_at, state
                   FROM live_setup_operation_receipts WHERE operation_id = ?""",
                (operation_id,),
            ).fetchone()
            coordinates = (
                scope.agent_installation_id,
                scope.organization_id,
                scope.facility_id,
                scope.camera_id,
                operation_kind,
                request_digest,
                requested_at,
                expires_at,
            )
            if existing is None:
                active = transaction.execute(
                    """SELECT 1 FROM live_setup_operation_receipts
                       WHERE camera_id = ? AND state = 'PENDING' LIMIT 1""",
                    (scope.camera_id,),
                ).fetchone()
                if active is not None:
                    raise LiveEdgeStateError("a setup operation is already pending for this camera")
                transaction.execute(
                    """INSERT INTO live_setup_operation_receipts(
                           operation_id, agent_installation_id, organization_id, facility_id,
                           camera_id, operation_kind, request_digest, state, requested_at,
                           expires_at, completed_at, result_digest, canonical_result,
                           schema_version
                       ) VALUES (?, ?, ?, ?, ?, ?, ?, 'PENDING', ?, ?, NULL, NULL, NULL, ?)""",
                    (operation_id, *coordinates, _LIVE_SCHEMA_VERSION),
                )
                state = LiveSetupOperationState.PENDING
            elif tuple(existing[:8]) != coordinates:
                raise LiveStateConflictError("setup-operation identity was reused differently")
            else:
                state = LiveSetupOperationState(existing[8])
                if state is LiveSetupOperationState.INTERRUPTED:
                    active = transaction.execute(
                        """SELECT 1 FROM live_setup_operation_receipts
                           WHERE camera_id = ? AND operation_id <> ?
                             AND state = 'PENDING' LIMIT 1""",
                        (scope.camera_id, operation_id),
                    ).fetchone()
                    if active is not None:
                        raise LiveEdgeStateError(
                            "a setup operation is already pending for this camera"
                        )
                    transaction.execute(
                        """UPDATE live_setup_operation_receipts SET state = 'PENDING'
                           WHERE operation_id = ? AND state = 'INTERRUPTED'""",
                        (operation_id,),
                    )
                    state = LiveSetupOperationState.PENDING
            self._fault("after_setup_operation_begin")
            return state

    def complete_setup_operation(
        self,
        operation_id: str,
        *,
        result: SetupOperationResult,
    ) -> LiveSetupOperationState:
        """Atomically retain an idempotent terminal receipt with safe bytes only.

        Accepting the strict shared result model, rather than caller-provided
        bytes, keeps terminal receipts free of frames, source strings,
        credentials, and arbitrary diagnostics. The separate bounded setup
        progress row is deleted atomically with this terminal transition.
        """

        require_identity(operation_id, IdentityKind.OPERATION)
        if result.operation_id != operation_id:
            raise LiveStateConflictError("setup result identity does not match its receipt")
        canonical_result = canonical_bytes(cast(JsonValue, result.model_dump(mode="json")))
        digest = hashlib.sha256(canonical_result).hexdigest()
        now = self._time_text()
        with self._store.transaction() as transaction:
            existing = transaction.execute(
                """SELECT state, result_digest, canonical_result, agent_installation_id,
                          organization_id, facility_id, camera_id, operation_kind
                   FROM live_setup_operation_receipts WHERE operation_id = ?""",
                (operation_id,),
            ).fetchone()
            if existing is None:
                raise LiveEdgeStateError("setup operation is not durable")
            expected_coordinates = (
                str(existing[3]),
                str(existing[4]),
                str(existing[5]),
                str(existing[6]),
                str(existing[7]),
            )
            result_coordinates = (
                result.scope.agent_installation_id,
                result.scope.organization_id,
                result.scope.facility_id,
                result.scope.camera_id,
                result.request_kind,
            )
            if result_coordinates != expected_coordinates:
                raise LiveStateConflictError("setup result does not match its durable camera scope")
            state = LiveSetupOperationState(existing[0])
            if state in {LiveSetupOperationState.PENDING, LiveSetupOperationState.INTERRUPTED}:
                transaction.execute(
                    """UPDATE live_setup_operation_receipts
                       SET state = ?, completed_at = ?, result_digest = ?, canonical_result = ?
                       WHERE operation_id = ?""",
                    (result.terminal_state.value, now, digest, canonical_result, operation_id),
                )
                state = LiveSetupOperationState(result.terminal_state.value)
            elif existing[1] != digest or bytes(existing[2]) != canonical_result:
                raise LiveStateConflictError(
                    "setup-operation terminal receipt was reused differently"
                )
            transaction.delete_live_setup_snapshot_progress(operation_id)
            self._fault("after_setup_operation_complete")
            return state

    def begin_setup_snapshot_progress(
        self,
        operation_id: str,
        *,
        frame_width: int,
        frame_height: int,
        jpeg_content: bytes,
        manifest_operation_id: str,
        manifest_correlation_id: str,
        completion_operation_id: str,
        completion_correlation_id: str,
    ) -> LiveSetupSnapshotProgress:
        """Persist one exact JPEG before any remote manifest or object effect."""

        require_identity(operation_id, IdentityKind.OPERATION)
        require_identity(manifest_operation_id, IdentityKind.OPERATION)
        require_identity(manifest_correlation_id, IdentityKind.CORRELATION)
        require_identity(completion_operation_id, IdentityKind.OPERATION)
        require_identity(completion_correlation_id, IdentityKind.CORRELATION)
        if (
            isinstance(frame_width, bool)
            or isinstance(frame_height, bool)
            or not 1 <= frame_width <= 16_384
            or not 1 <= frame_height <= 16_384
            or type(jpeg_content) is not bytes
            or not 1 <= len(jpeg_content) <= 20_971_520
        ):
            raise ValueError("setup snapshot progress is invalid")
        digest = hashlib.sha256(jpeg_content).hexdigest()
        now = self._time_text()
        immutable = (
            operation_id,
            frame_width,
            frame_height,
            len(jpeg_content),
            digest,
            jpeg_content,
            manifest_operation_id,
            manifest_correlation_id,
            completion_operation_id,
            completion_correlation_id,
        )
        with self._store.transaction() as transaction:
            receipt = transaction.execute(
                """SELECT operation_kind, state FROM live_setup_operation_receipts
                   WHERE operation_id = ?""",
                (operation_id,),
            ).fetchone()
            if receipt is None or str(receipt[0]) != "setup_snapshot" or str(receipt[1]) not in {
                LiveSetupOperationState.PENDING.value,
                LiveSetupOperationState.INTERRUPTED.value,
            }:
                raise LiveEdgeStateError("setup snapshot operation is not pending")
            existing = transaction.execute(
                """SELECT operation_id, frame_width, frame_height, byte_size,
                          sha256_digest, jpeg_content, manifest_operation_id,
                          manifest_correlation_id, completion_operation_id,
                          completion_correlation_id
                   FROM live_setup_snapshot_progress WHERE operation_id = ?""",
                (operation_id,),
            ).fetchone()
            if existing is None:
                transaction.execute(
                    """INSERT INTO live_setup_snapshot_progress(
                           operation_id, frame_width, frame_height, byte_size,
                           sha256_digest, jpeg_content, manifest_operation_id,
                           manifest_correlation_id, completion_operation_id,
                           completion_correlation_id, evidence_id, object_version_id,
                           created_at, updated_at, schema_version
                       ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL, ?, ?, ?)""",
                    (*immutable, now, now, _LIVE_SCHEMA_VERSION),
                )
            elif tuple(existing[:5]) + (bytes(existing[5]),) + tuple(existing[6:]) != immutable:
                raise LiveStateConflictError(
                    "setup snapshot operation was captured differently"
                )
        progress = self.setup_snapshot_progress(operation_id)
        if progress is None:
            raise LiveEdgeStateError("setup snapshot progress is unavailable")
        return progress

    def setup_snapshot_progress(
        self, operation_id: str
    ) -> LiveSetupSnapshotProgress | None:
        """Load and revalidate one unresolved exact setup snapshot."""

        require_identity(operation_id, IdentityKind.OPERATION)
        row = self._store.fetch_one(
            """SELECT operation_id, frame_width, frame_height, byte_size,
                      sha256_digest, jpeg_content, manifest_operation_id,
                      manifest_correlation_id, completion_operation_id,
                      completion_correlation_id, evidence_id, object_version_id
               FROM live_setup_snapshot_progress WHERE operation_id = ?""",
            (operation_id,),
        )
        if row is None:
            return None
        content = bytes(row[5])
        if int(row[3]) != len(content) or str(row[4]) != hashlib.sha256(content).hexdigest():
            raise LiveEdgeStateError("setup snapshot progress integrity is invalid")
        try:
            require_identity(str(row[0]), IdentityKind.OPERATION)
            require_identity(str(row[6]), IdentityKind.OPERATION)
            require_identity(str(row[7]), IdentityKind.CORRELATION)
            require_identity(str(row[8]), IdentityKind.OPERATION)
            require_identity(str(row[9]), IdentityKind.CORRELATION)
            evidence_id = (
                None
                if row[10] is None
                else require_identity(str(row[10]), IdentityKind.EVIDENCE)
            )
            version_id = None if row[11] is None else self._validate_object_version(str(row[11]))
        except ValueError as exc:
            raise LiveEdgeStateError("setup snapshot progress integrity is invalid") from exc
        return LiveSetupSnapshotProgress(
            operation_id=str(row[0]),
            frame_width=int(row[1]),
            frame_height=int(row[2]),
            byte_size=int(row[3]),
            sha256_digest=str(row[4]),
            jpeg_content=content,
            manifest_operation_id=str(row[6]),
            manifest_correlation_id=str(row[7]),
            completion_operation_id=str(row[8]),
            completion_correlation_id=str(row[9]),
            evidence_id=evidence_id,
            object_version_id=version_id,
        )

    def record_setup_snapshot_evidence(self, operation_id: str, evidence_id: str) -> None:
        """Bind the first cloud-issued evidence identity monotonically."""

        require_identity(operation_id, IdentityKind.OPERATION)
        validated = require_identity(evidence_id, IdentityKind.EVIDENCE)
        self._record_setup_snapshot_coordinate(operation_id, "evidence_id", validated)

    def record_setup_snapshot_version(self, operation_id: str, version_id: str) -> None:
        """Bind the sole reconciled or returned immutable object version."""

        require_identity(operation_id, IdentityKind.OPERATION)
        validated = self._validate_object_version(version_id)
        with self._store.transaction() as transaction:
            row = transaction.execute(
                """SELECT evidence_id, object_version_id
                   FROM live_setup_snapshot_progress WHERE operation_id = ?""",
                (operation_id,),
            ).fetchone()
            if row is None or row[0] is None:
                raise LiveEdgeStateError("setup snapshot evidence is not durable")
            if row[1] is not None and str(row[1]) != validated:
                raise LiveStateConflictError("setup snapshot object version conflicts")
            transaction.execute(
                """UPDATE live_setup_snapshot_progress
                   SET object_version_id = ?, updated_at = ?
                   WHERE operation_id = ?""",
                (validated, self._time_text(), operation_id),
            )

    def discard_expired_setup_snapshot_progress(self) -> int:
        """Remove bounded media after expiry and release its interrupted receipt."""

        now = self._time_text()
        with self._store.transaction() as transaction:
            deleted = transaction.prune_expired_live_setup_snapshot_progress(now)
            transaction.execute(
                """UPDATE live_setup_operation_receipts SET state = 'INTERRUPTED'
                   WHERE state = 'PENDING' AND expires_at <= ?""",
                (now,),
            )
        return max(deleted, 0)

    def _record_setup_snapshot_coordinate(
        self, operation_id: str, column: str, value: str
    ) -> None:
        if column != "evidence_id":
            raise ValueError("setup snapshot coordinate is invalid")
        with self._store.transaction() as transaction:
            row = transaction.execute(
                "SELECT evidence_id FROM live_setup_snapshot_progress WHERE operation_id = ?",
                (operation_id,),
            ).fetchone()
            if row is None:
                raise LiveEdgeStateError("setup snapshot progress is unavailable")
            if row[0] is not None and str(row[0]) != value:
                raise LiveStateConflictError("setup snapshot evidence identity conflicts")
            transaction.execute(
                """UPDATE live_setup_snapshot_progress SET evidence_id = ?, updated_at = ?
                   WHERE operation_id = ?""",
                (value, self._time_text(), operation_id),
            )

    @staticmethod
    def _validate_object_version(value: str) -> str:
        if (
            type(value) is not str
            or not 1 <= len(value) <= 1024
            or any(ord(character) < 32 or ord(character) == 127 for character in value)
        ):
            raise ValueError("setup snapshot object version is invalid")
        return value

    def setup_operation_result(self, operation_id: str) -> SetupOperationResult | None:
        """Restore one terminal safe receipt for report-only retry after loss."""

        require_identity(operation_id, IdentityKind.OPERATION)
        row = self._store.fetch_one(
            """SELECT canonical_result FROM live_setup_operation_receipts
               WHERE operation_id = ?""",
            (operation_id,),
        )
        if row is None or row[0] is None:
            return None
        try:
            document = parse_json_strict(bytes(row[0]))
            if not isinstance(document, dict):
                raise TypeError("result document is invalid")
            if document.get("request_kind") == "source_test":
                return SourceTestResult.model_validate(document)
            if document.get("request_kind") == "setup_snapshot":
                return SetupSnapshotResult.model_validate(document)
        except (TypeError, ValueError) as exc:
            raise LiveEdgeStateError("durable setup receipt is invalid") from exc
        raise LiveEdgeStateError("durable setup receipt is invalid")

    def recover_after_restart(self) -> LiveRecoveryResult:
        """Converge interrupted live execution into explicit, non-observing state.

        This is intentionally invoked by the future supervisor at process
        startup.  It never recreates a stream session or tracker state: a later
        validated source start must do that with new identities.
        """

        now = self._time_text()
        sessions_closed = 0
        runs_interrupted = 0
        gaps_opened = 0
        operations_interrupted = 0
        with self._store.transaction() as transaction:
            rows = transaction.execute(
                """SELECT camera_id, agent_installation_id, organization_id, facility_id,
                          requested_state, acknowledged_state, active_stream_session_id,
                          active_processing_run_id, current_configuration_bundle_id,
                          observed_state, processing_failure_state
                   FROM live_camera_operational_state ORDER BY camera_id"""
            ).fetchall()
            for row in rows:
                scope = CameraScope(
                    organization_id=str(row[2]),
                    facility_id=str(row[3]),
                    site_agent_id=self._site_agent_for_installation(transaction, str(row[1])),
                    agent_installation_id=str(row[1]),
                    camera_id=str(row[0]),
                )
                requested = DesiredLiveState(str(row[4]))
                active_session = row[6]
                active_run = row[7]
                if active_session is not None or active_run is not None:
                    open_gap_before = transaction.execute(
                        """SELECT 1 FROM live_coverage_gaps
                           WHERE camera_id = ? AND ended_at IS NULL LIMIT 1""",
                        (scope.camera_id,),
                    ).fetchone()
                    self._end_active_session(
                        transaction,
                        scope,
                        reason=(
                            CoverageGapReason.PAUSED
                            if requested is DesiredLiveState.PAUSED
                            else CoverageGapReason.RECOVERY_RESTART
                        ),
                        at=now,
                    )
                    sessions_closed += int(active_session is not None)
                    if requested is not DesiredLiveState.PAUSED:
                        open_gap_after = transaction.execute(
                            """SELECT 1 FROM live_coverage_gaps
                               WHERE camera_id = ? AND ended_at IS NULL LIMIT 1""",
                            (scope.camera_id,),
                        ).fetchone()
                        gaps_opened += int(
                            open_gap_before is None and open_gap_after is not None
                        )
                elif (
                    requested is DesiredLiveState.SHADOW
                    and row[9] == CameraObservedState.MONITORING.value
                ):
                    # Corrupt/incomplete rows cannot claim monitoring after a restart.
                    self._open_gap_if_needed(
                        transaction,
                        scope,
                        prior_stream_session_id=None,
                        reason=CoverageGapReason.RECOVERY_RESTART,
                        at=now,
                    )
                    gaps_opened += 1
                if active_run is not None:
                    # ``_end_active_session`` closes a pre-frame run as well as
                    # one with an open stream session in the same transaction.
                    # Count the recovery effect from the persisted coordinate.
                    runs_interrupted += 1
                if requested is DesiredLiveState.PAUSED:
                    observed = CameraObservedState.PAUSED.value
                    acknowledged = DesiredLiveState.PAUSED
                    reason = CoverageGapReason.PAUSED.value
                elif row[9] == CameraObservedState.BLOCKED_CONFIGURATION.value:
                    observed = CameraObservedState.BLOCKED_CONFIGURATION.value
                    acknowledged = None
                    reason = CoverageGapReason.BLOCKED_CONFIGURATION.value
                else:
                    observed = CameraObservedState.SHADOW_STARTING.value
                    acknowledged = DesiredLiveState(str(row[5])) if row[5] is not None else None
                    reason = CoverageGapReason.RECOVERY_RESTART.value
                self._update_runtime(
                    transaction,
                    scope.camera_id,
                    configuration_bundle_id=str(row[8]) if row[8] is not None else None,
                    requested_state=requested,
                    acknowledged_state=acknowledged,
                    observed_state=observed,
                    processing_run_id=None,
                    stream_session_id=None,
                    transition_reason=reason,
                    updated_at=now,
                    processing_failure_state=(
                        str(row[10]) if row[10] is not None else None
                    ),
                )
            changed = transaction.execute(
                """UPDATE live_setup_operation_receipts SET state = 'INTERRUPTED'
                   WHERE state = 'PENDING'"""
            ).rowcount
            operations_interrupted += changed
            self._fault("after_restart_recovery")
        return LiveRecoveryResult(
            sessions_closed=sessions_closed,
            runs_interrupted=runs_interrupted,
            gaps_opened=gaps_opened,
            operations_interrupted=operations_interrupted,
        )

    def snapshot(self, scope: CameraScope) -> LiveRuntimeSnapshot | None:
        """Return only the bounded local operational state for one camera."""

        self._require_scope(scope)
        row = self._store.fetch_one(
            """SELECT current_configuration_bundle_id, requested_state, acknowledged_state,
                      observed_state, active_processing_run_id, active_stream_session_id,
                      last_observed_at, last_transition_reason, updated_at, clock_safety,
                      processing_failure_state
               FROM live_camera_operational_state WHERE camera_id = ?""",
            (scope.camera_id,),
        )
        if row is None:
            return None
        return LiveRuntimeSnapshot(
            scope=scope,
            configuration_bundle_id=str(row[0]) if row[0] is not None else None,
            requested_state=DesiredLiveState(str(row[1])),
            acknowledged_state=DesiredLiveState(str(row[2])) if row[2] is not None else None,
            observed_state=str(row[10]) if row[10] is not None else str(row[3]),
            processing_run_id=str(row[4]) if row[4] is not None else None,
            stream_session_id=str(row[5]) if row[5] is not None else None,
            last_observed_at=str(row[6]) if row[6] is not None else None,
            last_transition_reason=(
                str(row[10])
                if row[10] is not None
                else (str(row[7]) if row[7] is not None else None)
            ),
            updated_at=str(row[8]) if row[8] is not None else None,
            clock_safety=ClockSafetyCondition(str(row[9])),
        )

    def record_clock_safety(self, scope: CameraScope, safety: ClockSafetyCondition) -> None:
        """Persist a material clock-trust transition without retaining frames."""

        self._require_scope(scope)
        if not isinstance(safety, ClockSafetyCondition):
            raise TypeError("clock safety must be an allowlisted live condition")
        now = self._time_text()
        with self._store.transaction() as transaction:
            self._require_paired_camera(transaction, scope)
            self._runtime_for_camera(transaction, scope.camera_id)
            transaction.execute(
                """UPDATE live_camera_operational_state SET clock_safety = ?, updated_at = ?
                   WHERE camera_id = ? AND clock_safety <> ?""",
                (safety.value, now, scope.camera_id, safety.value),
            )

    def coverage_gaps(self, scope: CameraScope) -> tuple[LiveCoverageGapSnapshot, ...]:
        """Return persisted coverage transitions in their immutable local order."""

        self._require_scope(scope)
        rows = self._store.fetch_all(
            """SELECT coverage_gap_id, prior_stream_session_id, started_at, ended_at, reason,
                      processing_failure_reason
               FROM live_coverage_gaps WHERE camera_id = ? ORDER BY coverage_gap_id""",
            (scope.camera_id,),
        )
        return tuple(
            LiveCoverageGapSnapshot(
                coverage_gap_id=int(row[0]),
                scope=scope,
                prior_stream_session_id=None if row[1] is None else str(row[1]),
                started_at=str(row[2]),
                ended_at=None if row[3] is None else str(row[3]),
                reason=CoverageGapReason(str(row[5]) if row[5] is not None else str(row[4])),
            )
            for row in rows
        )

    def configuration_bundle(self, scope: CameraScope) -> LiveShadowConfigurationBundle | None:
        """Load one exact canonical local live bundle for restart-safe revalidation."""

        self._require_scope(scope)
        row = self._store.fetch_one(
            """SELECT document.content_digest, document.canonical_bundle
               FROM live_camera_operational_state AS runtime
               JOIN live_configuration_documents AS document
                 ON document.configuration_bundle_id = runtime.current_configuration_bundle_id
               WHERE runtime.camera_id = ?""",
            (scope.camera_id,),
        )
        if row is None:
            return None
        try:
            raw = bytes(row[1])
            bundle = LiveShadowConfigurationBundle.model_validate(parse_json_strict(raw))
            if (
                bundle.semantic_configuration.scope != scope
                or bundle.content_digest != str(row[0])
                or canonical_bytes(bundle.model_dump(mode="json")) != raw
                or canonical_sha256(bundle.content_for_digest()) != bundle.content_digest
            ):
                raise ValueError("live configuration document integrity mismatch")
            return bundle
        except (TypeError, ValueError) as exc:
            raise LiveEdgeStateError("live configuration document is invalid") from exc

    def active_configuration_identity(
        self, scope: AgentInstallationScope
    ) -> tuple[str, str] | None:
        """Return the sole active P2 bundle identity for an installation poll."""

        rows = self._store.fetch_all(
            """SELECT runtime.current_configuration_bundle_id, document.content_digest
               FROM live_camera_operational_state AS runtime
               JOIN live_configuration_documents AS document
                 ON document.configuration_bundle_id = runtime.current_configuration_bundle_id
               WHERE runtime.agent_installation_id = ?
                 AND runtime.organization_id = ? AND runtime.facility_id = ?
                 AND runtime.current_configuration_bundle_id IS NOT NULL
                 AND runtime.acknowledged_state IS NOT NULL
                 AND runtime.observed_state <> 'BLOCKED_CONFIGURATION'""",
            (scope.agent_installation_id, scope.organization_id, scope.facility_id),
        )
        if not rows:
            return None
        if len(rows) != 1:
            raise LiveEdgeStateError("live installation has an ambiguous active configuration")
        return str(rows[0][0]), str(rows[0][1])

    def _end_active_session(
        self,
        transaction: EdgeTransaction,
        scope: CameraScope,
        *,
        reason: CoverageGapReason,
        at: str,
    ) -> None:
        runtime = self._runtime_for_camera(transaction, scope.camera_id)
        session_id = runtime[6]
        run_id = runtime[5]
        if session_id is not None:
            transaction.execute(
                """UPDATE live_stream_sessions SET ended_at = ?, end_reason = ?,
                       processing_failure_reason = ?
                   WHERE stream_session_id = ? AND ended_at IS NULL""",
                (at, _stream_end_reason(reason), _processing_failure_reason(reason), session_id),
            )
        if (
            session_id is not None
            or run_id is not None
            or _processing_failure_reason(reason) is not None
        ):
            self._open_gap_if_needed(
                transaction,
                scope,
                prior_stream_session_id=(
                    str(session_id) if session_id is not None else None
                ),
                reason=reason,
                at=at,
            )
        if run_id is not None:
            transaction.execute(
                """UPDATE live_processing_runs SET status = 'INTERRUPTED', finished_at = ?
                   WHERE processing_run_id = ? AND status = 'STARTED'""",
                (at, run_id),
            )

    def _open_gap_if_needed(
        self,
        transaction: EdgeTransaction,
        scope: CameraScope,
        *,
        prior_stream_session_id: str | None,
        reason: CoverageGapReason,
        at: str,
    ) -> None:
        open_gap = transaction.execute(
            """SELECT coverage_gap_id, reason, processing_failure_reason
               FROM live_coverage_gaps
               WHERE camera_id = ? AND ended_at IS NULL""",
            (scope.camera_id,),
        ).fetchone()
        if open_gap is not None:
            processing_failure = _processing_failure_reason(reason)
            existing_reason = str(open_gap[2]) if open_gap[2] is not None else str(open_gap[1])
            if processing_failure is None or existing_reason == processing_failure:
                return
            transaction.execute(
                """UPDATE live_coverage_gaps SET ended_at = ?
                   WHERE coverage_gap_id = ? AND ended_at IS NULL""",
                (at, int(open_gap[0])),
            )
        transaction.execute(
            """INSERT INTO live_coverage_gaps(
                   agent_installation_id, organization_id, facility_id, camera_id,
                   prior_stream_session_id, started_at, ended_at, reason,
                   processing_failure_reason, schema_version
               ) VALUES (?, ?, ?, ?, ?, ?, NULL, ?, ?, ?)""",
            (
                scope.agent_installation_id,
                scope.organization_id,
                scope.facility_id,
                scope.camera_id,
                prior_stream_session_id,
                at,
                _stored_gap_reason(reason),
                _processing_failure_reason(reason),
                _LIVE_SCHEMA_VERSION,
            ),
        )

    def _apply_configuration_block(
        self,
        transaction: EdgeTransaction,
        scope: CameraScope,
        *,
        configuration_bundle_id: str,
        requested: DesiredLiveState,
        safe_block_code: LiveBlockCode,
        now: str,
    ) -> None:
        processing_failure = _processing_failure_code(safe_block_code)
        block_reason = (
            CoverageGapReason(processing_failure)
            if processing_failure is not None
            else CoverageGapReason.RESOLUTION_CHANGED
            if safe_block_code is LiveBlockCode.PROFILE_FRAME_MISMATCH
            else CoverageGapReason.BLOCKED_CONFIGURATION
        )
        transaction.execute(
            """UPDATE live_configuration_applications
               SET application_state = 'BLOCKED', blocked_at = ?, safe_block_code = ?,
                   processing_failure_code = ?
               WHERE configuration_bundle_id = ?""",
            (
                now,
                None if processing_failure is not None else safe_block_code.value,
                processing_failure,
                configuration_bundle_id,
            ),
        )
        self._end_active_session(
            transaction,
            scope,
            reason=block_reason,
            at=now,
        )
        self._update_runtime(
            transaction,
            scope.camera_id,
            configuration_bundle_id=configuration_bundle_id,
            requested_state=requested,
            acknowledged_state=None,
            observed_state=CameraObservedState.BLOCKED_CONFIGURATION.value,
            processing_run_id=None,
            stream_session_id=None,
            transition_reason=_runtime_transition_reason(block_reason),
            updated_at=now,
            processing_failure_state=processing_failure,
        )

    def _ensure_runtime_row(
        self, transaction: EdgeTransaction, scope: CameraScope, at: str
    ) -> None:
        row = transaction.execute(
            "SELECT 1 FROM live_camera_operational_state WHERE camera_id = ?",
            (scope.camera_id,),
        ).fetchone()
        if row is None:
            transaction.execute(
                """INSERT INTO live_camera_operational_state(
                       camera_id, agent_installation_id, organization_id, facility_id,
                       current_configuration_bundle_id, requested_state, acknowledged_state,
                       observed_state, active_processing_run_id, active_stream_session_id,
                       last_observed_at, last_transition_reason, updated_at, schema_version
                   ) VALUES (?, ?, ?, ?, NULL, 'PAUSED', NULL, 'UNCONFIGURED', NULL, NULL,
                             NULL, NULL, ?, ?)""",
                (
                    scope.camera_id,
                    scope.agent_installation_id,
                    scope.organization_id,
                    scope.facility_id,
                    at,
                    _LIVE_SCHEMA_VERSION,
                ),
            )

    def _update_runtime(
        self,
        transaction: EdgeTransaction,
        camera_id: str,
        *,
        configuration_bundle_id: str | None,
        requested_state: DesiredLiveState,
        acknowledged_state: DesiredLiveState | None,
        observed_state: str,
        processing_run_id: str | None,
        stream_session_id: str | None,
        transition_reason: str | None,
        updated_at: str,
        processing_failure_state: str | None = None,
    ) -> None:
        transaction.execute(
            """UPDATE live_camera_operational_state
               SET current_configuration_bundle_id = ?, requested_state = ?,
                   acknowledged_state = ?, observed_state = ?, active_processing_run_id = ?,
                   active_stream_session_id = ?, last_transition_reason = ?, updated_at = ?,
                   processing_failure_state = ?
               WHERE camera_id = ?""",
            (
                configuration_bundle_id,
                requested_state.value,
                acknowledged_state.value if acknowledged_state is not None else None,
                observed_state,
                processing_run_id,
                stream_session_id,
                transition_reason,
                updated_at,
                processing_failure_state,
                camera_id,
            ),
        )

    @staticmethod
    def _application_for_camera(
        transaction: EdgeTransaction, camera_id: str, configuration_bundle_id: str
    ) -> tuple[object, ...]:
        row = transaction.execute(
            """SELECT requested_state, application_state, processing_failure_code,
                      safe_block_code, configuration_version
               FROM live_configuration_applications
               WHERE camera_id = ? AND configuration_bundle_id = ?""",
            (camera_id, configuration_bundle_id),
        ).fetchone()
        if row is None:
            raise LiveEdgeStateError("live configuration is not staged for this camera")
        return row

    @staticmethod
    def _runtime_for_camera(transaction: EdgeTransaction, camera_id: str) -> tuple[object, ...]:
        row = transaction.execute(
            """SELECT current_configuration_bundle_id, acknowledged_state, requested_state,
                      acknowledged_state, observed_state, active_processing_run_id,
                      active_stream_session_id
               FROM live_camera_operational_state WHERE camera_id = ?""",
            (camera_id,),
        ).fetchone()
        if row is None:
            raise LiveEdgeStateError("live runtime state is not initialized for this camera")
        return row

    @staticmethod
    def _site_agent_for_installation(transaction: EdgeTransaction, installation_id: str) -> str:
        row = transaction.execute(
            """SELECT site_agent_id FROM agent_installations
               WHERE agent_installation_id = ?""",
            (installation_id,),
        ).fetchone()
        if row is None or row[0] is None:
            raise LiveEdgeStateError("live runtime has no paired installation authority")
        return str(row[0])

    @staticmethod
    def _require_paired_camera(transaction: EdgeTransaction, scope: CameraScope) -> None:
        row = transaction.execute(
            """SELECT 1 FROM cameras AS camera
               JOIN agent_installations AS installation
                 ON installation.agent_installation_id = camera.agent_installation_id
               WHERE camera.camera_id = ? AND camera.agent_installation_id = ?
                 AND camera.organization_id = ? AND camera.facility_id = ?
                 AND installation.site_agent_id = ? AND installation.pairing_state = 'PAIRED'""",
            (
                scope.camera_id,
                scope.agent_installation_id,
                scope.organization_id,
                scope.facility_id,
                scope.site_agent_id,
            ),
        ).fetchone()
        if row != (1,):
            raise LiveEdgeStateError("live state requires a paired provisioned camera scope")

    @staticmethod
    def _require_scope(scope: CameraScope) -> None:
        if not isinstance(scope, CameraScope):
            raise TypeError("scope must be a camera scope")

    def _time_text(self) -> str:
        now = self._now()
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("live state clock must return a timezone-aware datetime")
        return now.astimezone(UTC).isoformat().replace("+00:00", "Z")

    def _fault(self, boundary: str) -> None:
        if self._fault_hook is not None:
            self._fault_hook(boundary)


def _require_digest(value: str, field_name: str) -> None:
    if (
        not isinstance(value, str)
        or len(value) != _HEX_DIGEST_LENGTH
        or any(character not in "0123456789abcdef" for character in value)
    ):
        raise ValueError(f"{field_name} must be a lowercase SHA-256 digest")


def _stream_end_reason(reason: CoverageGapReason) -> str:
    """Bridge the durable stream-session vocabulary to coverage terminology.

    The Phase 2 coverage contract uses ``AGENT_OFFLINE`` while the durable
    session table intentionally records that local process boundary as the
    more specific historic token ``SHUTDOWN``.  Coverage remains the source of
    truth for absence of observation.
    """

    if reason is CoverageGapReason.AGENT_OFFLINE:
        return "SHUTDOWN"
    if _processing_failure_reason(reason) is not None:
        return CoverageGapReason.BLOCKED_CONFIGURATION.value
    return reason.value


def _runtime_transition_reason(reason: CoverageGapReason) -> str:
    """Use the same established durable vocabulary for current state facts."""

    return _stream_end_reason(reason)


def _processing_failure_code(code: LiveBlockCode) -> str | None:
    if code in {
        LiveBlockCode.INFERENCE_UNAVAILABLE,
        LiveBlockCode.EVIDENCE_UNAVAILABLE,
        LiveBlockCode.RUNTIME_UNAVAILABLE,
    }:
        return code.value
    return None


def _processing_failure_reason(reason: CoverageGapReason) -> str | None:
    if reason in {
        CoverageGapReason.INFERENCE_UNAVAILABLE,
        CoverageGapReason.EVIDENCE_UNAVAILABLE,
        CoverageGapReason.RUNTIME_UNAVAILABLE,
    }:
        return reason.value
    return None


def _stored_gap_reason(reason: CoverageGapReason) -> str:
    if _processing_failure_reason(reason) is not None:
        return CoverageGapReason.BLOCKED_CONFIGURATION.value
    return reason.value


__all__ = [
    "LiveBlockCode",
    "LiveConfigurationApplicationState",
    "LiveCoverageGapSnapshot",
    "LiveEdgeState",
    "LiveEdgeStateError",
    "LiveRecoveryResult",
    "LiveRuntimeSnapshot",
    "LiveSetupOperationState",
    "LiveStateConflictError",
]
