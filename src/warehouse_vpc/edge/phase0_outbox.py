"""Transactional Phase 0 evidence adaptation into the Phase 1 edge outbox.

This module deliberately has no cloud transport.  It reads an unchanged Phase
0 review-store snapshot, validates a provisioned Phase 1 scope, then writes one
fully durable local event/evidence/outbox set at a time.  P1-029 onward own
network delivery, upload authorization, acknowledgement, and retry execution.
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

from warehouse_vpc.contracts.canonical import JsonValue, canonical_bytes, canonical_sha256
from warehouse_vpc.contracts.identity import IdentityKind, new_identity, require_identity
from warehouse_vpc.edge.migrations import utc_now_text
from warehouse_vpc.edge.store import EdgeOperationalStore, EdgeTransaction, Phase0ReviewStoreSource
from warehouse_vpc.evidence.model import EvidenceRecord, EvidenceStatus

_EVENT_OPERATION_KIND = "event.lifecycle.v1"
_EVIDENCE_OPERATION_KIND = "evidence.manifest.v1"
_OPERATION_SCHEMA_VERSION = 1
_EDGE_RECORD_SCHEMA_VERSION = 1


class Phase0OutboxAdaptationError(RuntimeError):
    """Phase 0 state cannot safely become a Phase 1 sync-eligible record."""


@dataclass(frozen=True)
class Phase0ImportScope:
    """A provisioned Phase 1 scope for one legacy Phase 0 camera binding.

    P1-015 cannot manufacture a tenant binding from a Phase 0 camera name.
    P1-020 pairing/configuration later creates these local scope records from
    authenticated cloud authority.
    """

    agent_installation_id: str
    organization_id: str
    facility_id: str
    site_agent_id: str
    phase0_camera_id: str
    camera_id: str
    software_version: str
    model_version: str
    pipeline_version: str

    def __post_init__(self) -> None:
        require_identity(
            self.agent_installation_id,
            IdentityKind.AGENT_INSTALLATION,
            "agent_installation_id",
        )
        require_identity(self.organization_id, IdentityKind.ORGANIZATION, "organization_id")
        require_identity(self.facility_id, IdentityKind.FACILITY, "facility_id")
        require_identity(self.site_agent_id, IdentityKind.SITE_AGENT, "site_agent_id")
        require_identity(self.camera_id, IdentityKind.CAMERA, "camera_id")
        for field_name in (
            "phase0_camera_id",
            "software_version",
            "model_version",
            "pipeline_version",
        ):
            value = getattr(self, field_name)
            if not isinstance(value, str) or not value.strip() or len(value) > 256:
                raise ValueError(f"{field_name} must be a non-blank string no longer than 256 chars")


@dataclass(frozen=True)
class Phase0OutboxResult:
    """Counts from one immutable Phase 0 snapshot adaptation pass."""

    events_created: int = 0
    events_reused: int = 0
    events_advanced: int = 0
    evidence_created: int = 0
    evidence_reused: int = 0
    outbox_created: int = 0
    outbox_reused: int = 0

    def combine(self, other: Phase0OutboxResult) -> Phase0OutboxResult:
        return Phase0OutboxResult(
            events_created=self.events_created + other.events_created,
            events_reused=self.events_reused + other.events_reused,
            events_advanced=self.events_advanced + other.events_advanced,
            evidence_created=self.evidence_created + other.evidence_created,
            evidence_reused=self.evidence_reused + other.evidence_reused,
            outbox_created=self.outbox_created + other.outbox_created,
            outbox_reused=self.outbox_reused + other.outbox_reused,
        )


@dataclass(frozen=True)
class _Artifact:
    kind: str
    mime_type: str
    absolute_path: Path
    local_relative_path: str
    sha256_digest: str
    byte_size: int


FaultHook = Callable[[str], None]


class Phase0OutboxAdapter:
    """Adapt Phase 0 terminal evidence into durable local Phase 1 work."""

    def __init__(
        self,
        operational_store: EdgeOperationalStore,
        scope: Phase0ImportScope,
        *,
        evidence_root: str | Path,
        fault_hook: FaultHook | None = None,
    ) -> None:
        self._store = operational_store
        self._scope = scope
        self._evidence_root = _validated_evidence_root(evidence_root)
        self._fault_hook = fault_hook

    def adapt_source(self, source: Phase0ReviewStoreSource) -> Phase0OutboxResult:
        """Read one coherent v1 snapshot without modifying its review database."""
        with source.snapshot() as snapshot:
            raw_events = snapshot.read_rows("events")
            transition_versions = _transition_versions(snapshot.read_rows("event_transitions"))

        result = Phase0OutboxResult()
        for raw_event in sorted(raw_events, key=lambda event: str(event.get("event_id", ""))):
            record = _record_from_phase0_row(raw_event)
            result = result.combine(
                self.adapt_record(
                    record,
                    transition_version=transition_versions.get(record.event_id, 1),
                )
            )
        return result

    def adapt_record(
        self,
        record: EvidenceRecord,
        *,
        transition_version: int = 1,
    ) -> Phase0OutboxResult:
        """Create or advance one event and all final immutable artifacts.

        File bytes are validated before the short SQLite transaction.  All
        records that make the event sync-eligible then commit together.
        """
        _validate_record_for_scope(record, self._scope, transition_version)
        artifacts = _finalized_artifacts(record, self._evidence_root)
        event_payload = _event_payload(record, self._scope, transition_version)
        event_canonical = canonical_bytes(event_payload)
        event_digest = canonical_sha256(event_payload)

        with self._store.transaction() as transaction:
            self._require_provisioned_scope(transaction)
            event_change = self._upsert_processing_run_and_event(
                transaction,
                record,
                transition_version,
                event_canonical,
                event_digest,
            )
            self._fault("after_event")
            event_outbox_change = self._ensure_outbox(
                transaction,
                operation_kind=_EVENT_OPERATION_KIND,
                referenced_resource_kind="event",
                referenced_resource_id=record.event_id,
                payload_canonical=event_canonical,
                payload_digest=event_digest,
            )
            self._fault("after_event_outbox")

            evidence_created = 0
            evidence_reused = 0
            outbox_created = int(event_outbox_change == "created")
            outbox_reused = int(event_outbox_change == "reused")
            for artifact in artifacts:
                evidence_id, evidence_change, manifest_payload, manifest_digest = (
                    self._ensure_evidence_manifest(transaction, record, artifact)
                )
                if evidence_change == "created":
                    evidence_created += 1
                else:
                    evidence_reused += 1
                self._fault(f"after_evidence_{artifact.kind}")
                outbox_change = self._ensure_outbox(
                    transaction,
                    operation_kind=_EVIDENCE_OPERATION_KIND,
                    referenced_resource_kind="evidence",
                    referenced_resource_id=evidence_id,
                    payload_canonical=manifest_payload,
                    payload_digest=manifest_digest,
                )
                outbox_created += outbox_change == "created"
                outbox_reused += outbox_change == "reused"
                self._fault(f"after_evidence_outbox_{artifact.kind}")

        return Phase0OutboxResult(
            events_created=int(event_change == "created"),
            events_reused=int(event_change == "reused"),
            events_advanced=int(event_change == "advanced"),
            evidence_created=evidence_created,
            evidence_reused=evidence_reused,
            outbox_created=outbox_created,
            outbox_reused=outbox_reused,
        )

    def _require_provisioned_scope(self, transaction: EdgeTransaction) -> None:
        installation = transaction.execute(
            """SELECT organization_id, facility_id, site_agent_id, pairing_state
               FROM agent_installations WHERE agent_installation_id = ?""",
            (self._scope.agent_installation_id,),
        ).fetchone()
        if installation != (
            self._scope.organization_id,
            self._scope.facility_id,
            self._scope.site_agent_id,
            "PAIRED",
        ):
            raise Phase0OutboxAdaptationError(
                "Phase 1 scope is not provisioned by a paired installation"
            )
        camera = transaction.execute(
            """SELECT 1 FROM cameras
               WHERE camera_id = ? AND agent_installation_id = ?
                 AND organization_id = ? AND facility_id = ?""",
            (
                self._scope.camera_id,
                self._scope.agent_installation_id,
                self._scope.organization_id,
                self._scope.facility_id,
            ),
        ).fetchone()
        if camera != (1,):
            raise Phase0OutboxAdaptationError("Phase 1 camera scope is not provisioned")

    def _upsert_processing_run_and_event(
        self,
        transaction: EdgeTransaction,
        record: EvidenceRecord,
        transition_version: int,
        event_canonical: bytes,
        event_digest: str,
    ) -> str:
        existing_run = transaction.execute(
            """SELECT agent_installation_id, organization_id, facility_id, camera_id,
                      source_kind, source_asset_id, stream_session_id, status
               FROM processing_runs WHERE processing_run_id = ?""",
            (record.processing_run_id,),
        ).fetchone()
        run_coordinates = (
            self._scope.agent_installation_id,
            self._scope.organization_id,
            self._scope.facility_id,
            self._scope.camera_id,
            "UPLOAD",
            record.source_asset_id,
            None,
        )
        run_status = "STARTED" if record.event_status.value == "OPEN" else "COMPLETED"
        run_finished_at = None if run_status == "STARTED" else record.updated_at
        if existing_run is None:
            transaction.execute(
                """INSERT INTO processing_runs(
                       processing_run_id, agent_installation_id, organization_id,
                       facility_id, camera_id, configuration_bundle_id, source_kind,
                       source_asset_id, stream_session_id, status, software_version,
                       model_version, pipeline_version, started_at, finished_at,
                       schema_version
                   ) VALUES (?, ?, ?, ?, ?, NULL, 'UPLOAD', ?, NULL, ?,
                             ?, ?, ?, ?, ?, ?)""",
                (
                    record.processing_run_id,
                    *run_coordinates[:4],
                    record.source_asset_id,
                    run_status,
                    self._scope.software_version,
                    self._scope.model_version,
                    self._scope.pipeline_version,
                    record.created_at,
                    run_finished_at,
                    _EDGE_RECORD_SCHEMA_VERSION,
                ),
            )
            self._fault("after_processing_run")
        elif tuple(existing_run[:7]) != run_coordinates:
            raise Phase0OutboxAdaptationError("processing-run scope or source collision")
        elif existing_run[7] == "STARTED" and run_status == "COMPLETED":
            transaction.execute(
                """UPDATE processing_runs
                   SET status = 'COMPLETED', finished_at = ?
                   WHERE processing_run_id = ?""",
                (record.updated_at, record.processing_run_id),
            )
        elif existing_run[7] != run_status:
            raise Phase0OutboxAdaptationError("processing-run status would move backwards")

        existing_event = transaction.execute(
            """SELECT occurrence_id, processing_run_id, agent_installation_id,
                      organization_id, facility_id, camera_id, transition_version,
                      payload_digest, canonical_payload
               FROM operational_events WHERE event_id = ?""",
            (record.event_id,),
        ).fetchone()
        coordinates = (
            record.occurrence_id,
            record.processing_run_id,
            self._scope.agent_installation_id,
            self._scope.organization_id,
            self._scope.facility_id,
            self._scope.camera_id,
        )
        if existing_event is None:
            transaction.execute(
                """INSERT INTO operational_events(
                       event_id, occurrence_id, processing_run_id,
                       agent_installation_id, organization_id, facility_id, camera_id,
                       configuration_bundle_id, procedure_id, procedure_version,
                       procedure_hash, location_profile_id, location_profile_version,
                       location_profile_hash, lifecycle_status, transition_version,
                       status_at, payload_digest, canonical_payload, created_at,
                       updated_at, schema_version
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    record.event_id,
                    *coordinates,
                    record.procedure_id,
                    record.procedure_version,
                    record.procedure_hash,
                    record.location_profile_id,
                    record.location_profile_version,
                    record.location_profile_hash,
                    record.event_status.value,
                    transition_version,
                    record.updated_at,
                    event_digest,
                    event_canonical,
                    record.created_at,
                    record.updated_at,
                    _EDGE_RECORD_SCHEMA_VERSION,
                ),
            )
            return "created"
        if tuple(existing_event[:6]) != coordinates:
            raise Phase0OutboxAdaptationError("event identity or scope collision")
        existing_version = int(existing_event[6])
        existing_digest = str(existing_event[7])
        existing_canonical = bytes(existing_event[8])
        if existing_version == transition_version:
            if existing_digest != event_digest or existing_canonical != event_canonical:
                raise Phase0OutboxAdaptationError("event transition collision")
            return "reused"
        if existing_version > transition_version:
            raise Phase0OutboxAdaptationError("event transition would move backwards")
        transaction.execute(
            """UPDATE operational_events
               SET lifecycle_status = ?, transition_version = ?, status_at = ?,
                   payload_digest = ?, canonical_payload = ?, updated_at = ?
               WHERE event_id = ?""",
            (
                record.event_status.value,
                transition_version,
                record.updated_at,
                event_digest,
                event_canonical,
                record.updated_at,
                record.event_id,
            ),
        )
        return "advanced"

    def _ensure_evidence_manifest(
        self,
        transaction: EdgeTransaction,
        record: EvidenceRecord,
        artifact: _Artifact,
    ) -> tuple[str, str, bytes, str]:
        existing = transaction.execute(
            """SELECT evidence_id, mime_type, byte_size, sha256_digest,
                      local_relative_path, capture_status, capture_end_reason
               FROM evidence_manifests
               WHERE event_id = ? AND artifact_kind = ? AND artifact_version = 1""",
            (record.event_id, artifact.kind),
        ).fetchone()
        if existing is None:
            evidence_id = new_identity(IdentityKind.EVIDENCE)
            transaction.execute(
                """INSERT INTO evidence_manifests(
                       evidence_id, event_id, artifact_version, artifact_kind, mime_type,
                       byte_size, sha256_digest, local_relative_path, cloud_object_key,
                       capture_status, capture_end_reason, media_start_at, media_end_at,
                       created_at, finalized_at, schema_version
                   ) VALUES (?, ?, 1, ?, ?, ?, ?, ?, NULL, ?, ?, NULL, NULL, ?, ?, ?)""",
                (
                    evidence_id,
                    record.event_id,
                    artifact.kind,
                    artifact.mime_type,
                    artifact.byte_size,
                    artifact.sha256_digest,
                    artifact.local_relative_path,
                    record.evidence_status.value,
                    record.evidence_end_reason.value
                    if record.evidence_end_reason is not None
                    else None,
                    record.created_at,
                    record.updated_at,
                    _EDGE_RECORD_SCHEMA_VERSION,
                ),
            )
            change = "created"
        else:
            evidence_id = str(existing[0])
            expected = (
                artifact.mime_type,
                artifact.byte_size,
                artifact.sha256_digest,
                artifact.local_relative_path,
                record.evidence_status.value,
                record.evidence_end_reason.value
                if record.evidence_end_reason is not None
                else None,
            )
            if tuple(existing[1:]) != expected:
                raise Phase0OutboxAdaptationError("evidence artifact collision")
            change = "reused"

        payload = _evidence_payload(record, self._scope, evidence_id, artifact)
        return evidence_id, change, canonical_bytes(payload), canonical_sha256(payload)

    def _ensure_outbox(
        self,
        transaction: EdgeTransaction,
        *,
        operation_kind: str,
        referenced_resource_kind: str,
        referenced_resource_id: str,
        payload_canonical: bytes,
        payload_digest: str,
    ) -> str:
        existing = transaction.execute(
            """SELECT outbox_item_id, canonical_payload
               FROM outbox_operations
               WHERE agent_installation_id = ? AND operation_kind = ?
                 AND referenced_resource_kind = ? AND referenced_resource_id = ?
                 AND payload_digest = ?""",
            (
                self._scope.agent_installation_id,
                operation_kind,
                referenced_resource_kind,
                referenced_resource_id,
                payload_digest,
            ),
        ).fetchone()
        if existing is not None:
            if bytes(existing[1]) != payload_canonical:
                raise Phase0OutboxAdaptationError("outbox payload digest collision")
            return "reused"
        transaction.execute(
            """INSERT INTO outbox_operations(
                   outbox_item_id, agent_installation_id, organization_id, facility_id,
                   camera_id, operation_kind, operation_schema_version,
                   referenced_resource_kind, referenced_resource_id, payload_digest,
                   canonical_payload, state, attempt_count, next_attempt_at,
                   last_error_code, last_error_correlation_id, last_error_retryable,
                   created_at, acknowledged_at, schema_version
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'PENDING', 0, NULL,
                         NULL, NULL, NULL, ?, NULL, ?)""",
            (
                new_identity(IdentityKind.OUTBOX_ITEM),
                self._scope.agent_installation_id,
                self._scope.organization_id,
                self._scope.facility_id,
                self._scope.camera_id,
                operation_kind,
                _OPERATION_SCHEMA_VERSION,
                referenced_resource_kind,
                referenced_resource_id,
                payload_digest,
                payload_canonical,
                utc_now_text(),
                _EDGE_RECORD_SCHEMA_VERSION,
            ),
        )
        return "created"

    def _fault(self, stage: str) -> None:
        if self._fault_hook is not None:
            self._fault_hook(stage)


def _record_from_phase0_row(row: Mapping[str, Any]) -> EvidenceRecord:
    raw = row.get("record_json")
    if not isinstance(raw, str) or not raw:
        raise Phase0OutboxAdaptationError("Phase 0 event is missing its versioned record snapshot")
    try:
        record = EvidenceRecord.from_dict(cast(dict[str, Any], json.loads(raw)))
    except (TypeError, ValueError) as exc:
        raise Phase0OutboxAdaptationError("Phase 0 event snapshot is invalid") from exc
    if record.schema_version < 5:
        raise Phase0OutboxAdaptationError("Phase 0 event must use evidence schema version 5")
    if record.event_id != row.get("event_id"):
        raise Phase0OutboxAdaptationError("Phase 0 event snapshot ID does not match its row")
    return record


def _transition_versions(rows: Iterable[Mapping[str, Any]]) -> dict[str, int]:
    versions: dict[str, int] = {}
    for row in rows:
        event_id = row.get("event_id")
        sequence = row.get("sequence")
        if not isinstance(event_id, str) or isinstance(sequence, bool) or not isinstance(sequence, int):
            raise Phase0OutboxAdaptationError("Phase 0 transition history is invalid")
        if sequence < 1:
            raise Phase0OutboxAdaptationError("Phase 0 transition sequence must be positive")
        versions[event_id] = max(versions.get(event_id, 0), sequence)
    return versions


def _validate_record_for_scope(
    record: EvidenceRecord,
    scope: Phase0ImportScope,
    transition_version: int,
) -> None:
    if record.source_kind.value != "UPLOAD" or record.source_asset_id is None:
        raise Phase0OutboxAdaptationError("P1-015 supports only recorded-upload evidence")
    if record.stream_session_id is not None:
        raise Phase0OutboxAdaptationError("recorded-upload evidence cannot have a stream session")
    if record.camera_id != scope.phase0_camera_id:
        raise Phase0OutboxAdaptationError("Phase 0 camera does not match the provisioned binding")
    if record.procedure_hash is None:
        raise Phase0OutboxAdaptationError("Phase 0 event lacks its procedure digest")
    if isinstance(transition_version, bool) or transition_version < 1:
        raise ValueError("transition_version must be a positive integer")


def _validated_evidence_root(value: str | Path) -> Path:
    candidate = Path(value).expanduser()
    if ".." in candidate.parts:
        raise ValueError("evidence_root must not contain parent traversal")
    root = candidate.absolute()
    _require_non_symlink_directory_tree(root, "evidence_root")
    if not root.is_dir():
        raise ValueError("evidence_root must be an existing non-symlink directory")
    return root


def _finalized_artifacts(record: EvidenceRecord, root: Path) -> tuple[_Artifact, ...]:
    if record.evidence_status not in {EvidenceStatus.COMPLETE, EvidenceStatus.TRUNCATED}:
        return ()
    paths: list[tuple[str, str, str]] = [
        ("overlay", "image/jpeg", record.overlay_path),
        ("location_profile", "application/json", record.location_profile_snapshot_path),
    ]
    if record.procedure_snapshot_path is not None:
        paths.append(("procedure", "application/json", record.procedure_snapshot_path))
    if record.clip_path is not None:
        paths.append(("clip", "video/mp4", record.clip_path))
    return tuple(_artifact(kind, mime_type, raw_path, root) for kind, mime_type, raw_path in paths)


def _artifact(kind: str, mime_type: str, raw_path: str, root: Path) -> _Artifact:
    candidate = Path(raw_path)
    if ".." in candidate.parts:
        raise Phase0OutboxAdaptationError("evidence artifact must not contain parent traversal")
    absolute = candidate.absolute()
    try:
        relative = absolute.relative_to(root)
    except ValueError as exc:
        raise Phase0OutboxAdaptationError("evidence artifact escapes its approved root") from exc
    _require_non_symlink_artifact_path(root, relative)
    digest, byte_size = _sha256_file(absolute)
    return _Artifact(
        kind=kind,
        mime_type=mime_type,
        absolute_path=absolute,
        local_relative_path=relative.as_posix(),
        sha256_digest=digest,
        byte_size=byte_size,
    )


def _require_non_symlink_directory_tree(path: Path, label: str) -> None:
    current = Path(path.anchor)
    parts = path.parts[1:] if path.anchor else path.parts
    for part in parts:
        current /= part
        try:
            metadata = os.lstat(current)
        except OSError as exc:
            raise ValueError(f"{label} is unavailable") from exc
        if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISDIR(metadata.st_mode):
            raise ValueError(f"{label} must not contain symlink or non-directory components")


def _require_non_symlink_artifact_path(root: Path, relative: Path) -> None:
    if not relative.parts:
        raise Phase0OutboxAdaptationError("evidence artifact must be a regular file")
    current = root
    for part in relative.parts:
        current /= part
        try:
            metadata = os.lstat(current)
        except OSError as exc:
            raise Phase0OutboxAdaptationError("evidence artifact is unavailable") from exc
        if stat.S_ISLNK(metadata.st_mode):
            raise Phase0OutboxAdaptationError("evidence artifact must not contain symlinks")
    if not stat.S_ISREG(metadata.st_mode):
        raise Phase0OutboxAdaptationError("evidence artifact must be a regular file")


def _sha256_file(path: Path) -> tuple[str, int]:
    try:
        before = os.stat(path, follow_symlinks=False)
        digest = hashlib.sha256()
        with path.open("rb") as file:
            for chunk in iter(lambda: file.read(1024 * 1024), b""):
                digest.update(chunk)
        after = os.stat(path, follow_symlinks=False)
    except OSError as exc:
        raise Phase0OutboxAdaptationError("could not read evidence artifact") from exc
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
    ):
        raise Phase0OutboxAdaptationError("evidence artifact changed while being digested")
    return digest.hexdigest(), before.st_size


def _event_payload(
    record: EvidenceRecord,
    scope: Phase0ImportScope,
    transition_version: int,
) -> JsonValue:
    return {
        "event_id": record.event_id,
        "occurrence_id": record.occurrence_id,
        "processing_run_id": record.processing_run_id,
        "agent_installation_id": scope.agent_installation_id,
        "organization_id": scope.organization_id,
        "facility_id": scope.facility_id,
        "camera_id": scope.camera_id,
        "source_kind": "UPLOAD",
        "source_asset_id": record.source_asset_id,
        "procedure": {
            "id": record.procedure_id,
            "version": record.procedure_version,
            "sha256": record.procedure_hash,
        },
        "location_profile": {
            "id": record.location_profile_id,
            "version": record.location_profile_version,
            "sha256": record.location_profile_hash,
        },
        "rule": {
            "template_id": record.template_id,
            "zone_id": record.zone_id,
            "entity_category": record.entity_category,
            "rule_text": record.rule_text,
            "severity": record.severity,
            "outcome": record.outcome.value,
        },
        "observation": {
            "entry_timestamp_s": record.entry_timestamp_s,
            "violation_timestamp_s": record.violation_timestamp_s,
            "observed_through_timestamp_s": record.observed_through_timestamp_s,
            "dwell_s": record.dwell_s,
            "dwell_status": record.dwell_status.value,
        },
        "lifecycle": {
            "status": record.event_status.value,
            "transition_version": transition_version,
            "status_at": record.updated_at,
            "termination_reason": record.termination_reason.value
            if record.termination_reason is not None
            else None,
        },
        "evidence": {
            "status": record.evidence_status.value,
            "end_reason": record.evidence_end_reason.value
            if record.evidence_end_reason is not None
            else None,
            "clip_start_timestamp_s": record.clip_start_timestamp_s,
            "clip_end_timestamp_s": record.clip_end_timestamp_s,
        },
        "occurred_at": record.wall_time_violation,
        "created_at": record.created_at,
        "schema_version": _OPERATION_SCHEMA_VERSION,
    }


def _evidence_payload(
    record: EvidenceRecord,
    scope: Phase0ImportScope,
    evidence_id: str,
    artifact: _Artifact,
) -> JsonValue:
    return {
        "evidence_id": evidence_id,
        "event_id": record.event_id,
        "agent_installation_id": scope.agent_installation_id,
        "organization_id": scope.organization_id,
        "facility_id": scope.facility_id,
        "camera_id": scope.camera_id,
        "artifact_version": 1,
        "artifact_kind": artifact.kind,
        "mime_type": artifact.mime_type,
        "byte_size": artifact.byte_size,
        "sha256": artifact.sha256_digest,
        "local_relative_path": artifact.local_relative_path,
        "capture_status": record.evidence_status.value,
        "capture_end_reason": record.evidence_end_reason.value
        if record.evidence_end_reason is not None
        else None,
        "schema_version": _OPERATION_SCHEMA_VERSION,
    }
