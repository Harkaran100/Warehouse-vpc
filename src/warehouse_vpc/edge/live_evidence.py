"""Triggered-only local evidence finalization for one live SHADOW candidate.

This module has no transport, source, browser, or generic-media interface.
P2-017 will teach the existing dispatcher how to deliver the immutable local
outbox records created here.
"""

from __future__ import annotations

import hashlib
import math
import os
import shutil
import stat
import statistics
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from itertools import pairwise
from pathlib import Path
from typing import Any, Protocol

from warehouse_vpc.common.types import Frame, TrackedDetection
from warehouse_vpc.contracts.canonical import JsonValue, canonical_bytes, canonical_sha256
from warehouse_vpc.contracts.identity import IdentityKind, new_identity
from warehouse_vpc.contracts.live import LiveShadowConfigurationBundle
from warehouse_vpc.edge.live_execution import (
    LiveCandidateObservation,
    LiveEvidenceUnavailable,
    LiveSafeState,
)
from warehouse_vpc.edge.live_state import LiveEdgeState
from warehouse_vpc.edge.migrations import utc_now_text
from warehouse_vpc.edge.recovery import DEFAULT_EDGE_STORAGE_POLICY, EdgeStoragePolicy
from warehouse_vpc.edge.store import EdgeOperationalStore, EdgeTransaction
from warehouse_vpc.evidence.atomic_io import publish_directory, publish_file
from warehouse_vpc.evidence.clip_writer import write_clip
from warehouse_vpc.vpd.model import CandidateEvent, EventOutcome, ProcedureMode
from warehouse_vpc.zones.model import OccupancyRule, Zone

_OUTBOX_OPERATION_KIND = "live.evidence.finalized.v1"
_OUTBOX_SCHEMA_VERSION = 1
_FINALIZATION_SCHEMA_VERSION = 1
_EVENT_CLIP_NAME = "event.mp4"
_EVENT_CLIP_PARTIAL_NAME = ".event.partial.mp4"
_MAX_EVENT_CLIP_BYTES = 262_144_000


class LiveEvidenceFinalizationError(RuntimeError):
    """A local finalization condition that must not disclose media or paths."""


class LiveEvidenceBlockCode(StrEnum):
    """Bounded reasons a candidate did not become an evidence/outbox effect."""

    GAP_BOUNDARY = "GAP_BOUNDARY"
    DISK_RESERVE_LOW = "DISK_RESERVE_LOW"
    INSUFFICIENT_FRAMES = "INSUFFICIENT_FRAMES"
    ENCODER_FAILED = "ENCODER_FAILED"
    ARTIFACT_INVALID = "ARTIFACT_INVALID"
    RECOVERY_FAILED = "RECOVERY_FAILED"


class LiveEvidenceFinalizationState(StrEnum):
    """Safe local result states, never a claim of cloud delivery."""

    FINALIZED = "FINALIZED"
    REUSED = "REUSED"
    BLOCKED = "BLOCKED"
    DEFERRED = "DEFERRED"


@dataclass(frozen=True, slots=True)
class LiveEvidencePolicy:
    """Narrow local bounds for one event-triggered clip."""

    pre_roll_seconds: float = 5.0
    minimum_frame_count: int = 2
    maximum_clip_bytes: int = _MAX_EVENT_CLIP_BYTES

    def __post_init__(self) -> None:
        if not math.isfinite(self.pre_roll_seconds) or not 0 <= self.pre_roll_seconds <= 30:
            raise ValueError("pre_roll_seconds must be finite and from zero through 30")
        if not 1 <= self.minimum_frame_count <= 120:
            raise ValueError("minimum_frame_count must be from 1 to 120")
        if not 1 <= self.maximum_clip_bytes <= _MAX_EVENT_CLIP_BYTES:
            raise ValueError("maximum_clip_bytes exceeds the event-clip boundary")


DEFAULT_LIVE_EVIDENCE_POLICY = LiveEvidencePolicy()


@dataclass(frozen=True, slots=True)
class TriggeredClipRequest:
    """Process-local frame input for an already-authorized event clip encoder."""

    candidate: CandidateEvent
    frames: tuple[tuple[Frame, list[TrackedDetection]], ...]


class TriggeredClipEncoder(Protocol):
    """Narrow encoder seam; it may write only the supplied event clip path."""

    def encode(self, request: TriggeredClipRequest, output_path: Path) -> None: ...


class AnnotatedMp4ClipEncoder:
    """Reuse the existing bounded annotated MP4 encoder for one configured zone."""

    def __init__(self, *, zone: Zone, fps: float) -> None:
        if not math.isfinite(fps) or fps <= 0:
            raise ValueError("fps must be finite and positive")
        self._zone = zone
        self._fps = fps

    def encode(self, request: TriggeredClipRequest, output_path: Path) -> None:
        write_clip(
            frames=list(request.frames),
            output_path=str(output_path),
            fps=self._fps,
            zone=self._zone,
            violating_track_id=request.candidate.track_id,
            entry_timestamp_s=request.candidate.entry_timestamp_s,
            highlight_through_timestamp_s=request.candidate.violation_timestamp_s,
        )


class ConfirmedLiveClipEncoder:
    """Select the confirmed candidate zone and derive cadence from its frames."""

    def __init__(self, configuration: LiveShadowConfigurationBundle) -> None:
        self._zones = {
            zone.zone_id: Zone(
                zone_id=zone.zone_id,
                name=zone.name,
                purpose=zone.purpose,
                polygon=tuple((point.x, point.y) for point in zone.polygon),
                occupancy_rule=OccupancyRule.BOTTOM_CENTER,
            )
            for zone in configuration.location_profile_content.content.zones
        }

    def encode(self, request: TriggeredClipRequest, output_path: Path) -> None:
        zone = self._zones.get(request.candidate.zone_id)
        if zone is None:
            raise LiveEvidenceFinalizationError(
                "candidate zone is not in the confirmed configuration"
            )
        timestamps = [frame.timestamp_s for frame, _detections in request.frames]
        deltas = [
            later - earlier
            for earlier, later in pairwise(timestamps)
            if later > earlier
        ]
        if not deltas:
            raise LiveEvidenceFinalizationError(
                "event clip cadence cannot be established"
            )
        fps = 1.0 / statistics.median(deltas)
        if not math.isfinite(fps) or not 1 <= fps <= 120:
            raise LiveEvidenceFinalizationError("event clip cadence is invalid")
        AnnotatedMp4ClipEncoder(zone=zone, fps=fps).encode(request, output_path)


@dataclass(frozen=True, slots=True)
class LiveEvidenceFinalizationResult:
    """Safe result for a candidate; no file path, frame, or encoder detail."""

    state: LiveEvidenceFinalizationState
    event_id: str | None = None
    evidence_id: str | None = None
    outbox_item_id: str | None = None
    block_code: LiveEvidenceBlockCode | None = None

    def __post_init__(self) -> None:
        if self.state in {LiveEvidenceFinalizationState.FINALIZED, LiveEvidenceFinalizationState.REUSED}:
            if not self.event_id or not self.evidence_id or not self.outbox_item_id or self.block_code is not None:
                raise ValueError("finalized live evidence requires exactly its durable identities")
        elif self.block_code is None:
            raise ValueError("non-finalized live evidence requires a bounded block code")
        elif self.state is LiveEvidenceFinalizationState.BLOCKED and not all(
            (self.event_id, self.evidence_id, self.outbox_item_id)
        ):
            raise ValueError("blocked live evidence requires its durable identities")


@dataclass(frozen=True, slots=True)
class _Reservation:
    event_id: str
    occurrence_id: str
    evidence_id: str
    outbox_item_id: str
    candidate_digest: str


class LiveEvidenceFinalizer:
    """Finalize one ring-buffered candidate into local event/evidence/outbox state."""

    def __init__(
        self,
        *,
        store: EdgeOperationalStore,
        state: LiveEdgeState,
        configuration: LiveShadowConfigurationBundle,
        evidence_root: str | Path,
        encoder: TriggeredClipEncoder,
        policy: LiveEvidencePolicy = DEFAULT_LIVE_EVIDENCE_POLICY,
        storage_policy: EdgeStoragePolicy = DEFAULT_EDGE_STORAGE_POLICY,
        disk_usage: Callable[[Path], Any] = shutil.disk_usage,
        new_identity: Callable[[IdentityKind], str] = new_identity,
        fault_hook: Callable[[str], None] | None = None,
    ) -> None:
        self._store = store
        self._state = state
        self._configuration = configuration
        self._root = _validated_root(evidence_root)
        self._encoder = encoder
        self._policy = policy
        self._storage_policy = storage_policy
        self._disk_usage = disk_usage
        self._new_identity = new_identity
        self._fault_hook = fault_hook

    def finalize(self, observation: LiveCandidateObservation) -> LiveEvidenceFinalizationResult:
        """Create one triggered clip or return an explicit safe local result."""

        try:
            self._require_observation_matches_configuration(observation)
        except (LiveEvidenceFinalizationError, ValueError):
            return LiveEvidenceFinalizationResult(
                LiveEvidenceFinalizationState.DEFERRED,
                block_code=LiveEvidenceBlockCode.GAP_BOUNDARY,
            )
        candidate_digest = _candidate_digest(observation)
        try:
            reservation = self._reserve(observation, candidate_digest)
        except (LiveEvidenceFinalizationError, OSError):
            return LiveEvidenceFinalizationResult(
                LiveEvidenceFinalizationState.DEFERRED,
                block_code=LiveEvidenceBlockCode.GAP_BOUNDARY,
            )
        except Exception:  # noqa: BLE001 - a failed local journal is recoverable, never an event claim.
            return LiveEvidenceFinalizationResult(
                LiveEvidenceFinalizationState.DEFERRED,
                block_code=LiveEvidenceBlockCode.RECOVERY_FAILED,
            )
        if isinstance(reservation, LiveEvidenceFinalizationResult):
            return reservation

        staging = self._staging_directory(reservation.event_id)
        if not self._has_disk_reserve():
            return self._block(
                observation,
                reservation,
                LiveEvidenceBlockCode.DISK_RESERVE_LOW,
                staging,
            )

        final = self._root / reservation.event_id
        try:
            frames = self._bounded_frames(observation)
            if len(frames) < self._policy.minimum_frame_count:
                return self._block(
                    observation,
                    reservation,
                    LiveEvidenceBlockCode.INSUFFICIENT_FRAMES,
                    staging,
                )
            staging.mkdir(mode=0o700, exist_ok=False)
            partial = staging / _EVENT_CLIP_PARTIAL_NAME
            clip = staging / _EVENT_CLIP_NAME
            self._encoder.encode(TriggeredClipRequest(observation.candidate, tuple(frames)), partial)
            publish_file(partial, clip)
            digest, byte_size = _digest_file(clip)
            if byte_size > self._policy.maximum_clip_bytes:
                return self._block(
                    observation,
                    reservation,
                    LiveEvidenceBlockCode.ARTIFACT_INVALID,
                    staging,
                )
        except Exception:  # noqa: BLE001 - encoder details must not cross this boundary.
            return self._block(
                observation,
                reservation,
                LiveEvidenceBlockCode.ENCODER_FAILED,
                staging,
            )

        if not self._is_still_active(observation):
            return self._block(
                observation,
                reservation,
                LiveEvidenceBlockCode.GAP_BOUNDARY,
                staging,
            )

        relative_path = f"{reservation.event_id}/{_EVENT_CLIP_NAME}"
        try:
            with self._store.transaction() as transaction:
                self._require_active_in_transaction(transaction, observation)
                self._finalize_transaction(
                    transaction,
                    observation,
                    reservation,
                    relative_path,
                    digest,
                    byte_size,
                    frames,
                )
                self._fault("after_live_event_evidence_outbox")
        except Exception:  # noqa: BLE001 - journal remains recoverable after a database fault.
            return LiveEvidenceFinalizationResult(
                LiveEvidenceFinalizationState.DEFERRED,
                event_id=reservation.event_id,
                evidence_id=reservation.evidence_id,
                outbox_item_id=reservation.outbox_item_id,
                block_code=LiveEvidenceBlockCode.RECOVERY_FAILED,
            )

        try:
            publish_directory(staging, final, self._root)
        except Exception:  # noqa: BLE001 - restart recovery owns publication.
            return LiveEvidenceFinalizationResult(
                LiveEvidenceFinalizationState.DEFERRED,
                event_id=reservation.event_id,
                evidence_id=reservation.evidence_id,
                outbox_item_id=reservation.outbox_item_id,
                block_code=LiveEvidenceBlockCode.RECOVERY_FAILED,
            )
        return LiveEvidenceFinalizationResult(
            LiveEvidenceFinalizationState.FINALIZED,
            event_id=reservation.event_id,
            evidence_id=reservation.evidence_id,
            outbox_item_id=reservation.outbox_item_id,
        )

    def recover(self) -> tuple[LiveEvidenceFinalizationResult, ...]:
        """Publish a committed staged clip or safely quarantine an impossible one."""

        rows = self._store.fetch_all(
            """SELECT f.event_id, f.evidence_id, f.outbox_item_id, f.state,
                      f.sha256_digest, f.byte_size, o.state
               FROM live_event_evidence_finalizations f
               JOIN outbox_operations o ON o.outbox_item_id = f.outbox_item_id
               WHERE f.state IN ('STAGING', 'FINALIZED')
               ORDER BY f.created_at, f.event_id"""
        )
        results: list[LiveEvidenceFinalizationResult] = []
        for (
            event_id,
            evidence_id,
            outbox_item_id,
            state,
            sha256_digest,
            byte_size,
            outbox_state,
        ) in rows:
            event = str(event_id)
            staging = self._staging_directory(event)
            final = self._root / event
            evidence = str(evidence_id)
            outbox = str(outbox_item_id)
            if state == "FINALIZED" and outbox_state == "ACKNOWLEDGED":
                results.append(LiveEvidenceFinalizationResult(
                    LiveEvidenceFinalizationState.REUSED,
                    event_id=event,
                    evidence_id=evidence,
                    outbox_item_id=outbox,
                ))
                continue
            if state == "FINALIZED" and _verified_final_clip(
                final,
                self._root,
                event_id=event,
                expected_digest=str(sha256_digest),
                expected_size=int(byte_size),
            ):
                results.append(LiveEvidenceFinalizationResult(
                    LiveEvidenceFinalizationState.REUSED,
                    event_id=event,
                    evidence_id=evidence,
                    outbox_item_id=outbox,
                ))
                continue
            if state == "FINALIZED" and _verified_staged_clip(
                staging,
                self._root,
                expected_digest=str(sha256_digest),
                expected_size=int(byte_size),
            ):
                try:
                    remove_invalid_final_directory(final, self._root, event_id=event)
                    publish_directory(staging, final, self._root)
                except Exception:  # noqa: BLE001 - retain for another bounded recovery attempt.
                    results.append(LiveEvidenceFinalizationResult(
                        LiveEvidenceFinalizationState.DEFERRED,
                        event_id=event,
                        evidence_id=evidence,
                        outbox_item_id=outbox,
                        block_code=LiveEvidenceBlockCode.RECOVERY_FAILED,
                    ))
                    continue
                results.append(LiveEvidenceFinalizationResult(
                    LiveEvidenceFinalizationState.REUSED,
                    event_id=event,
                    evidence_id=evidence,
                    outbox_item_id=outbox,
                ))
                continue
            try:
                with self._store.transaction() as transaction:
                    transaction.execute(
                        """UPDATE live_event_evidence_finalizations
                           SET state = 'BLOCKED', block_code = 'RECOVERY_FAILED',
                               local_relative_path = NULL, byte_size = NULL, sha256_digest = NULL,
                               capture_status = NULL, capture_end_reason = NULL,
                               media_start_timestamp_s = NULL, media_end_timestamp_s = NULL,
                               finalized_at = ?
                           WHERE event_id = ? AND state IN ('STAGING', 'FINALIZED')""",
                        (utc_now_text(), event),
                    )
            except Exception:  # noqa: BLE001 - the pending reservation remains recoverable.
                results.append(LiveEvidenceFinalizationResult(
                    LiveEvidenceFinalizationState.DEFERRED,
                    event_id=event,
                    evidence_id=evidence,
                    outbox_item_id=outbox,
                    block_code=LiveEvidenceBlockCode.RECOVERY_FAILED,
                ))
                continue
            try:
                _remove_tree_if_present(staging, self._root)
                if state == "FINALIZED":
                    remove_invalid_final_directory(final, self._root, event_id=event)
            except (LiveEvidenceFinalizationError, OSError):
                # The candidate is already durable and cloud-visible as failed.
                # A later bounded maintenance pass may remove the local residue.
                pass
            results.append(LiveEvidenceFinalizationResult(
                LiveEvidenceFinalizationState.BLOCKED,
                event_id=event,
                evidence_id=evidence,
                outbox_item_id=outbox,
                block_code=LiveEvidenceBlockCode.RECOVERY_FAILED,
            ))
        return tuple(results)

    def _reserve(
        self,
        observation: LiveCandidateObservation,
        candidate_digest: str,
    ) -> _Reservation | LiveEvidenceFinalizationResult:
        with self._store.transaction() as transaction:
            self._require_active_in_transaction(transaction, observation)
            existing = transaction.execute(
                """SELECT event_id, evidence_id, outbox_item_id, state, block_code
                   FROM live_event_evidence_finalizations WHERE candidate_digest = ?""",
                (candidate_digest,),
            ).fetchone()
            if existing is not None:
                if existing[3] == "FINALIZED":
                    return LiveEvidenceFinalizationResult(
                        LiveEvidenceFinalizationState.REUSED,
                        event_id=str(existing[0]), evidence_id=str(existing[1]), outbox_item_id=str(existing[2]),
                    )
                if existing[3] == "BLOCKED":
                    return LiveEvidenceFinalizationResult(
                        LiveEvidenceFinalizationState.BLOCKED,
                        event_id=str(existing[0]),
                        evidence_id=str(existing[1]),
                        outbox_item_id=str(existing[2]),
                        block_code=LiveEvidenceBlockCode(str(existing[4])),
                    )
                return LiveEvidenceFinalizationResult(
                    LiveEvidenceFinalizationState.DEFERRED,
                    event_id=str(existing[0]),
                    evidence_id=str(existing[1]),
                    outbox_item_id=str(existing[2]),
                    block_code=LiveEvidenceBlockCode.RECOVERY_FAILED,
                )
            reservation = _Reservation(
                event_id=self._new_identity(IdentityKind.EVENT),
                occurrence_id=self._new_identity(IdentityKind.OCCURRENCE),
                evidence_id=self._new_identity(IdentityKind.EVIDENCE),
                outbox_item_id=self._new_identity(IdentityKind.OUTBOX_ITEM),
                candidate_digest=candidate_digest,
            )
            semantic = self._configuration.semantic_configuration
            candidate = observation.candidate
            transaction.execute(
                """INSERT INTO live_event_evidence_finalizations(
                       event_id, occurrence_id, evidence_id, outbox_item_id, candidate_digest,
                       agent_installation_id, organization_id, facility_id, camera_id,
                       processing_run_id, stream_session_id, configuration_bundle_id,
                       configuration_content_digest, semantic_digest, confirmation_operation_id,
                       procedure_id, procedure_version, procedure_hash, location_profile_id,
                       location_profile_version, location_profile_hash, model_id, model_version,
                       pipeline_id, pipeline_version, occurrence_at, monotonic_at, state,
                       block_code, local_relative_path, byte_size, sha256_digest, capture_status,
                       capture_end_reason, media_start_timestamp_s, media_end_timestamp_s,
                       created_at, finalized_at, schema_version
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                             'STAGING', NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, ?, NULL, ?)""",
                (
                    reservation.event_id, reservation.occurrence_id, reservation.evidence_id,
                    reservation.outbox_item_id, reservation.candidate_digest,
                    observation.scope.agent_installation_id, observation.scope.organization_id,
                    observation.scope.facility_id, observation.scope.camera_id,
                    observation.processing_run_id, observation.stream_session_id,
                    self._configuration.configuration_bundle_id, self._configuration.content_digest,
                    self._configuration.semantic_digest, self._configuration.confirmation.confirmation_operation_id,
                    candidate.procedure_id, candidate.procedure_version, candidate.procedure_hash,
                    candidate.location_profile_id, candidate.location_profile_version,
                    candidate.location_profile_hash, semantic.model_pipeline.model_id,
                    semantic.model_pipeline.model_version, semantic.model_pipeline.pipeline_id,
                    semantic.model_pipeline.pipeline_version,
                    _time_text(observation.occurrence_at), observation.monotonic_at,
                    utc_now_text(), _FINALIZATION_SCHEMA_VERSION,
                ),
            )
            document = _journal_document(observation, self._configuration, reservation)
            canonical = canonical_bytes(document)
            transaction.execute(
                """INSERT INTO outbox_operations(
                       outbox_item_id, agent_installation_id, organization_id, facility_id, camera_id,
                       operation_kind, operation_schema_version, referenced_resource_kind,
                       referenced_resource_id, payload_digest, canonical_payload, state, attempt_count,
                       next_attempt_at, last_error_code, last_error_correlation_id, last_error_retryable,
                       created_at, acknowledged_at, schema_version
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, 'live_evidence', ?, ?, ?, 'PENDING', 0, NULL,
                             NULL, NULL, NULL, ?, NULL, ?)""",
                (
                    reservation.outbox_item_id,
                    observation.scope.agent_installation_id,
                    observation.scope.organization_id,
                    observation.scope.facility_id,
                    observation.scope.camera_id,
                    _OUTBOX_OPERATION_KIND,
                    _OUTBOX_SCHEMA_VERSION,
                    reservation.evidence_id,
                    canonical_sha256(document),
                    canonical,
                    utc_now_text(),
                    _FINALIZATION_SCHEMA_VERSION,
                ),
            )
            self._fault("after_live_event_evidence_reservation")
            return reservation

    def _finalize_transaction(
        self,
        transaction: EdgeTransaction,
        observation: LiveCandidateObservation,
        reservation: _Reservation,
        relative_path: str,
        digest: str,
        byte_size: int,
        frames: Sequence[tuple[Frame, list[TrackedDetection]]],
    ) -> None:
        now = utc_now_text()
        update = transaction.execute(
            """UPDATE live_event_evidence_finalizations
               SET state = 'FINALIZED', local_relative_path = ?, byte_size = ?, sha256_digest = ?,
                   capture_status = 'COMPLETE', capture_end_reason = 'EVENT_TRIGGERED',
                   media_start_timestamp_s = ?, media_end_timestamp_s = ?, finalized_at = ?
               WHERE event_id = ? AND state = 'STAGING'""",
            (relative_path, byte_size, digest, frames[0][0].timestamp_s, frames[-1][0].timestamp_s, now, reservation.event_id),
        )
        if update.rowcount != 1:
            raise LiveEvidenceFinalizationError("live evidence reservation changed")
        outbox = transaction.execute(
            """SELECT operation_kind, state FROM outbox_operations
               WHERE outbox_item_id = ?""",
            (reservation.outbox_item_id,),
        ).fetchone()
        if outbox != (_OUTBOX_OPERATION_KIND, "PENDING"):
            raise LiveEvidenceFinalizationError("live evidence journal is unavailable")

    def _block(
        self,
        observation: LiveCandidateObservation,
        reservation: _Reservation,
        code: LiveEvidenceBlockCode,
        staging: Path,
    ) -> LiveEvidenceFinalizationResult:
        try:
            with self._store.transaction() as transaction:
                self._require_reserved_candidate(transaction, observation, reservation)
                transaction.execute(
                    """UPDATE live_event_evidence_finalizations
                       SET state = 'BLOCKED', block_code = ?, finalized_at = ?
                       WHERE event_id = ? AND state = 'STAGING'""",
                    (code.value, utc_now_text(), reservation.event_id),
                )
        except Exception:  # noqa: BLE001 - the committed reservation remains recoverable.
            return LiveEvidenceFinalizationResult(
                LiveEvidenceFinalizationState.DEFERRED,
                event_id=reservation.event_id,
                evidence_id=reservation.evidence_id,
                outbox_item_id=reservation.outbox_item_id,
                block_code=LiveEvidenceBlockCode.RECOVERY_FAILED,
            )
        try:
            _remove_tree_if_present(staging, self._root)
        except (LiveEvidenceFinalizationError, OSError):
            # The bounded failure journal is authoritative; never lose the
            # candidate merely because local residue needs later maintenance.
            pass
        return LiveEvidenceFinalizationResult(
            LiveEvidenceFinalizationState.BLOCKED,
            event_id=reservation.event_id,
            evidence_id=reservation.evidence_id,
            outbox_item_id=reservation.outbox_item_id,
            block_code=code,
        )

    @staticmethod
    def _require_reserved_candidate(
        transaction: EdgeTransaction,
        observation: LiveCandidateObservation,
        reservation: _Reservation,
    ) -> None:
        row = transaction.execute(
            """SELECT processing_run_id, stream_session_id, candidate_digest, state
               FROM live_event_evidence_finalizations WHERE event_id = ?""",
            (reservation.event_id,),
        ).fetchone()
        if row != (
            observation.processing_run_id,
            observation.stream_session_id,
            reservation.candidate_digest,
            "STAGING",
        ):
            raise LiveEvidenceFinalizationError("live evidence reservation changed")

    def _bounded_frames(self, observation: LiveCandidateObservation) -> list[tuple[Frame, list[TrackedDetection]]]:
        start = max(0.0, observation.candidate.entry_timestamp_s - self._policy.pre_roll_seconds)
        return [
            item for item in observation.evidence_ring.frames_since(start)
            if item[0].timestamp_s <= observation.candidate.violation_timestamp_s
        ]

    def _has_disk_reserve(self) -> bool:
        try:
            return bool(self._disk_usage(self._root).free >= self._storage_policy.disk_reserve_bytes)
        except OSError:
            return False

    def _is_still_active(self, observation: LiveCandidateObservation) -> bool:
        snapshot = self._state.snapshot(observation.scope)
        return snapshot is not None and (
            snapshot.processing_run_id, snapshot.stream_session_id
        ) == (observation.processing_run_id, observation.stream_session_id)

    def _require_active_in_transaction(self, transaction: EdgeTransaction, observation: LiveCandidateObservation) -> None:
        runtime = transaction.execute(
            """SELECT current_configuration_bundle_id, active_processing_run_id, active_stream_session_id,
                      observed_state FROM live_camera_operational_state WHERE camera_id = ?""",
            (observation.scope.camera_id,),
        ).fetchone()
        expected = (
            self._configuration.configuration_bundle_id,
            observation.processing_run_id,
            observation.stream_session_id,
            "MONITORING",
        )
        if runtime != expected:
            raise LiveEvidenceFinalizationError("live candidate is no longer within an active session")

    def _require_observation_matches_configuration(self, observation: LiveCandidateObservation) -> None:
        semantic = self._configuration.semantic_configuration
        candidate = observation.candidate
        if observation.scope != semantic.scope or candidate.procedure_id != semantic.procedure.procedure_id:
            raise LiveEvidenceFinalizationError("candidate does not match the active live configuration")
        if (
            candidate.procedure_version != semantic.procedure.version
            or candidate.procedure_hash != semantic.procedure.content_hash
            or candidate.location_profile_id != semantic.location_profile.location_profile_id
            or candidate.location_profile_version != semantic.location_profile.version
            or candidate.location_profile_hash != semantic.location_profile.content_hash
        ):
            raise LiveEvidenceFinalizationError("candidate provenance does not match the active live configuration")
        if candidate.template_id != semantic.procedure.template_id:
            raise LiveEvidenceFinalizationError("candidate template does not match the active live configuration")
        if candidate.mode is not ProcedureMode.SHADOW or candidate.outcome is not EventOutcome.VIOLATED:
            raise LiveEvidenceFinalizationError("only a SHADOW violation can produce a triggered event clip")

    def _staging_directory(self, event_id: str) -> Path:
        return self._root / f".staging--{event_id}"

    def _fault(self, boundary: str) -> None:
        if self._fault_hook is not None:
            self._fault_hook(boundary)


class LiveEvidenceObserver:
    """P2-011 observer adapter that keeps finalization local and synchronous."""

    def __init__(self, finalizer: LiveEvidenceFinalizer) -> None:
        self._finalizer = finalizer
        self.results: list[LiveEvidenceFinalizationResult] = []

    def on_candidate(self, observation: LiveCandidateObservation) -> None:
        try:
            result = self._finalizer.finalize(observation)
        except Exception:  # noqa: BLE001 - a callback cannot make live execution unsafe.
            result = LiveEvidenceFinalizationResult(
                LiveEvidenceFinalizationState.DEFERRED,
                block_code=LiveEvidenceBlockCode.RECOVERY_FAILED,
            )
        self.results.append(result)
        if result.state in {
            LiveEvidenceFinalizationState.BLOCKED,
            LiveEvidenceFinalizationState.DEFERRED,
        }:
            raise LiveEvidenceUnavailable("live evidence is unavailable")

    def on_safe_state(self, state: LiveSafeState) -> None:
        del state


def _candidate_digest(observation: LiveCandidateObservation) -> str:
    candidate = observation.candidate
    return canonical_sha256({
        "scope": observation.scope.model_dump(mode="json"),
        "processing_run_id": observation.processing_run_id,
        "stream_session_id": observation.stream_session_id,
        "candidate": {
            "procedure_id": candidate.procedure_id, "procedure_version": candidate.procedure_version,
            "procedure_hash": candidate.procedure_hash, "location_profile_id": candidate.location_profile_id,
            "location_profile_version": candidate.location_profile_version,
            "location_profile_hash": candidate.location_profile_hash, "track_id": candidate.track_id,
            "zone_id": candidate.zone_id, "entry_timestamp_s": candidate.entry_timestamp_s,
            "violation_timestamp_s": candidate.violation_timestamp_s, "template_id": candidate.template_id,
            "mode": candidate.mode.value, "outcome": candidate.outcome.value,
            "entity_category": candidate.entity_category, "rule_text": candidate.rule_text,
            "severity": candidate.severity,
        },
        "occurrence_at": _time_text(observation.occurrence_at), "monotonic_at": observation.monotonic_at,
    })


def _journal_document(
    observation: LiveCandidateObservation,
    configuration: LiveShadowConfigurationBundle,
    reservation: _Reservation,
) -> JsonValue:
    candidate = observation.candidate
    semantic = configuration.semantic_configuration
    return {
        "schema_version": _OUTBOX_SCHEMA_VERSION,
        "event_id": reservation.event_id, "occurrence_id": reservation.occurrence_id,
        "evidence_id": reservation.evidence_id, "outbox_item_id": reservation.outbox_item_id,
        "scope": observation.scope.model_dump(mode="json"),
        "processing_run_id": observation.processing_run_id, "stream_session_id": observation.stream_session_id,
        "configuration": {"id": configuration.configuration_bundle_id, "content_digest": configuration.content_digest,
                          "semantic_digest": configuration.semantic_digest,
                          "confirmation_operation_id": configuration.confirmation.confirmation_operation_id},
        "procedure": {"id": candidate.procedure_id, "version": candidate.procedure_version, "sha256": candidate.procedure_hash},
        "location_profile": {"id": candidate.location_profile_id, "version": candidate.location_profile_version,
                             "sha256": candidate.location_profile_hash},
        "model_pipeline": semantic.model_pipeline.model_dump(mode="json"),
        "candidate": {"template_id": candidate.template_id, "outcome": candidate.outcome.value,
                      "track_id": candidate.track_id, "zone_id": candidate.zone_id,
                      "entity_category": candidate.entity_category, "rule_text": candidate.rule_text,
                      "severity": candidate.severity},
        "occurrence_at": _time_text(observation.occurrence_at), "monotonic_at": observation.monotonic_at,
    }


def _validated_root(value: str | Path) -> Path:
    root = Path(value).expanduser().resolve()
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not root.is_dir():
        raise ValueError("live evidence root is unavailable")
    _require_regular_tree(root)
    return root


def _require_regular_tree(path: Path) -> None:
    current = Path(path.anchor)
    for part in path.parts[1:]:
        current /= part
        metadata = os.lstat(current)
        if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISDIR(metadata.st_mode):
            raise ValueError("live evidence root must not contain symlinks")


def _digest_file(path: Path) -> tuple[str, int]:
    before = os.stat(path, follow_symlinks=False)
    if not stat.S_ISREG(before.st_mode):
        raise LiveEvidenceFinalizationError("event clip is not a regular file")
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    after = os.stat(path, follow_symlinks=False)
    if (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns) != (
        after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns,
    ):
        raise LiveEvidenceFinalizationError("event clip changed while being finalized")
    if before.st_size < 1:
        raise LiveEvidenceFinalizationError("event clip is empty")
    return digest.hexdigest(), before.st_size


def _remove_tree_if_present(path: Path, root: Path) -> None:
    if not path.exists() and not path.is_symlink():
        return
    if path.parent != root or not path.name.startswith(".staging--"):
        raise LiveEvidenceFinalizationError("refusing to remove an unowned evidence path")
    metadata = os.lstat(path)
    if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISDIR(metadata.st_mode):
        raise LiveEvidenceFinalizationError("refusing to remove a non-directory evidence path")
    shutil.rmtree(path)


def remove_invalid_final_directory(path: Path, root: Path, *, event_id: str) -> None:
    """Remove only the exact owned final directory for one invalid journal row."""

    if not path.exists() and not path.is_symlink():
        return
    if path.parent != root or path.name != event_id:
        raise LiveEvidenceFinalizationError("refusing to remove an unowned evidence path")
    metadata = os.lstat(path)
    if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISDIR(metadata.st_mode):
        raise LiveEvidenceFinalizationError("refusing to remove a non-directory evidence path")
    shutil.rmtree(path)


def _verified_final_clip(
    directory: Path,
    root: Path,
    *,
    event_id: str,
    expected_digest: str,
    expected_size: int,
) -> bool:
    """Accept only the exact immutable artifact named by a committed record."""

    if directory.parent != root or directory.name != event_id:
        return False
    try:
        metadata = os.lstat(directory)
        if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISDIR(metadata.st_mode):
            return False
        clip = directory / _EVENT_CLIP_NAME
        digest, byte_size = _digest_file(clip)
    except (LiveEvidenceFinalizationError, OSError):
        return False
    return digest == expected_digest and byte_size == expected_size


def _verified_staged_clip(
    directory: Path,
    root: Path,
    *,
    expected_digest: str,
    expected_size: int,
) -> bool:
    if directory.parent != root or not directory.name.startswith(".staging--"):
        return False
    try:
        metadata = os.lstat(directory)
        if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISDIR(metadata.st_mode):
            return False
        digest, byte_size = _digest_file(directory / _EVENT_CLIP_NAME)
    except (LiveEvidenceFinalizationError, OSError):
        return False
    return digest == expected_digest and byte_size == expected_size


def _time_text(value: datetime) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("live evidence occurrence time must be timezone-aware")
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


__all__ = [
    "DEFAULT_LIVE_EVIDENCE_POLICY",
    "AnnotatedMp4ClipEncoder",
    "ConfirmedLiveClipEncoder",
    "LiveEvidenceBlockCode",
    "LiveEvidenceFinalizationError",
    "LiveEvidenceFinalizationResult",
    "LiveEvidenceFinalizationState",
    "LiveEvidenceFinalizer",
    "LiveEvidenceObserver",
    "LiveEvidencePolicy",
    "TriggeredClipEncoder",
    "TriggeredClipRequest",
    "remove_invalid_final_directory",
]
