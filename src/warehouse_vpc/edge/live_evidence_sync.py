"""P2-017 compatibility materialization into the existing exact-sync lanes.

The P2-012 finalizer owns a single local, immutable journal item.  This module
does not upload bytes or introduce another transport; it atomically expands a
verified finalization into the Phase 1 event and evidence-manifest operations
that :class:`EdgeOutboxDispatcher` already delivers and reconciles.
"""

from __future__ import annotations

import hashlib
import os
import sqlite3
import stat
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

from warehouse_vpc.contracts.canonical import (
    JsonValue,
    canonical_bytes,
    canonical_sha256,
    parse_json_strict,
)
from warehouse_vpc.contracts.identity import IdentityKind, new_identity
from warehouse_vpc.contracts.scope import AgentInstallationScope
from warehouse_vpc.contracts.synchronization import (
    LiveEventProvenance,
    LiveEvidenceFailureCode,
)
from warehouse_vpc.edge.live_evidence import (
    LiveEvidenceFinalizationError,
    remove_invalid_final_directory,
)
from warehouse_vpc.edge.migrations import utc_now_text
from warehouse_vpc.edge.store import EdgeOperationalStore, EdgeTransaction

_FINALIZATION_OPERATION = "live.evidence.finalized.v1"
_EVENT_OPERATION = "event.lifecycle.v1"
_MANIFEST_OPERATION = "evidence.manifest.v1"


class LiveEvidenceSyncError(RuntimeError):
    """A local journal cannot safely enter the normal evidence sync path."""


class LiveEvidenceArtifactError(LiveEvidenceSyncError):
    """A finalized clip cannot safely be represented by an evidence manifest."""


@dataclass(frozen=True, slots=True)
class LiveEvidenceMaterialization:
    """One safe local handoff result; it makes no cloud-delivery claim."""

    finalization_outbox_item_id: str
    event_outbox_item_id: str | None
    manifest_outbox_item_id: str | None
    disposition: str


@dataclass(frozen=True, slots=True)
class LiveEvidenceSyncFacts:
    """Exact configuration and semantic facts for one materialized evidence ID."""

    configuration_bundle_id: str
    configuration_content_digest: str
    provenance: LiveEventProvenance


class LiveEvidenceSyncAdapter:
    """Expand finalized live evidence into existing P1 durable operations."""

    def __init__(
        self,
        *,
        database_path: str | Path,
        evidence_root: str | Path,
        new_identity: Callable[[IdentityKind], str] = new_identity,
    ) -> None:
        root = Path(evidence_root).absolute()
        if not root.is_dir() or root.is_symlink():
            raise ValueError("evidence_root must be an existing non-symlink directory")
        self._database_path = Path(database_path)
        self._root = root
        self._new_identity = new_identity

    def materialize_due(
        self, scope: AgentInstallationScope, *, limit: int = 32
    ) -> tuple[LiveEvidenceMaterialization, ...]:
        """Atomically create only the ordinary event/manifest work items."""

        if isinstance(limit, bool) or not 1 <= limit <= 256:
            raise ValueError("live evidence materialization limit must be between 1 and 256")
        with EdgeOperationalStore(self._database_path) as store:
            rows = store.fetch_all(
                """SELECT f.outbox_item_id
                   FROM live_event_evidence_finalizations f
                   JOIN outbox_operations o ON o.outbox_item_id = f.outbox_item_id
                   LEFT JOIN live_event_evidence_delivery_links delivered
                     ON delivered.finalization_outbox_item_id = f.outbox_item_id
                   LEFT JOIN live_event_evidence_failure_delivery_links failed
                     ON failed.finalization_outbox_item_id = f.outbox_item_id
                   WHERE f.agent_installation_id = ?
                     AND f.state IN ('FINALIZED', 'BLOCKED')
                     AND o.operation_kind = ? AND o.state = 'PENDING'
                     AND delivered.finalization_outbox_item_id IS NULL
                     AND failed.finalization_outbox_item_id IS NULL
                   ORDER BY f.created_at, f.event_id LIMIT ?""",
                (scope.agent_installation_id, _FINALIZATION_OPERATION, limit),
            )
        results: list[LiveEvidenceMaterialization] = []
        for row in rows:
            finalization_id = str(row[0])
            try:
                results.append(self._materialize_one(scope, finalization_id))
            except LiveEvidenceArtifactError:
                blocked = self._block_invalid_artifact(scope, finalization_id)
                if blocked:
                    try:
                        results.append(self._materialize_one(scope, finalization_id))
                        continue
                    except (LiveEvidenceSyncError, sqlite3.IntegrityError):
                        pass
                results.append(
                    LiveEvidenceMaterialization(
                        finalization_id,
                        None,
                        None,
                        "DEFERRED",
                    )
                )
            except (LiveEvidenceSyncError, sqlite3.IntegrityError):
                results.append(
                    LiveEvidenceMaterialization(finalization_id, None, None, "DEFERRED")
                )
        return tuple(results)

    def _materialize_one(
        self, scope: AgentInstallationScope, finalization_id: str
    ) -> LiveEvidenceMaterialization:
        with EdgeOperationalStore(self._database_path) as store, store.transaction() as tx:
            row = tx.execute(
                """SELECT f.event_id, f.occurrence_id, f.evidence_id, f.outbox_item_id,
                          f.agent_installation_id, f.organization_id, f.facility_id, f.camera_id,
                          f.processing_run_id, f.stream_session_id, f.configuration_bundle_id,
                          f.configuration_content_digest, f.semantic_digest, f.confirmation_operation_id,
                          f.procedure_id, f.procedure_version, f.procedure_hash, f.location_profile_id,
                          f.location_profile_version, f.location_profile_hash, f.model_id, f.model_version,
                          f.pipeline_id, f.pipeline_version, f.occurrence_at, f.local_relative_path,
                          f.byte_size, f.sha256_digest, f.capture_status, f.capture_end_reason,
                          f.state, f.block_code,
                          o.canonical_payload
                   FROM live_event_evidence_finalizations f
                   JOIN outbox_operations o ON o.outbox_item_id = f.outbox_item_id
                   WHERE f.outbox_item_id = ? AND f.state IN ('FINALIZED', 'BLOCKED')
                     AND o.operation_kind = ? AND o.state = 'PENDING'""",
                (finalization_id, _FINALIZATION_OPERATION),
            ).fetchone()
            if row is None:
                raise LiveEvidenceSyncError("live finalization is unavailable")
            data = _row_data(row)
            _require_scope(scope, data)
            existing = tx.execute(
                """SELECT event_outbox_item_id, manifest_outbox_item_id
                   FROM live_event_evidence_delivery_links
                   WHERE finalization_outbox_item_id = ?""",
                (finalization_id,),
            ).fetchone()
            if existing is not None:
                return LiveEvidenceMaterialization(
                    finalization_id, str(existing[0]), str(existing[1]), "REUSED"
                )
            failed = tx.execute(
                """SELECT event_outbox_item_id
                   FROM live_event_evidence_failure_delivery_links
                   WHERE finalization_outbox_item_id = ?""",
                (finalization_id,),
            ).fetchone()
            if failed is not None:
                return LiveEvidenceMaterialization(
                    finalization_id, str(failed[0]), None, "REUSED"
                )
            is_blocked = data["state"] == "BLOCKED"
            if is_blocked:
                failure_code = _failure_code(data["block_code"])
            else:
                failure_code = None
                _verify_artifact(self._root, data)
            event_id = str(data["event_id"])
            evidence_id = str(data["evidence_id"])
            provenance = _provenance(data)
            event_document = _event_document(data, provenance, failure_code)
            event_outbox_id = self._new_identity(IdentityKind.OUTBOX_ITEM)
            manifest_outbox_id = (
                None if is_blocked else self._new_identity(IdentityKind.OUTBOX_ITEM)
            )
            now_text = utc_now_text()
            self._ensure_processing_run(tx, data)
            self._insert_event(tx, data, event_document, now_text)
            _insert_outbox(
                tx, event_outbox_id, data, _EVENT_OPERATION, "event", event_id,
                event_document, now_text,
            )
            if is_blocked:
                assert failure_code is not None
                tx.execute(
                    """INSERT INTO live_event_evidence_failure_delivery_links(
                           finalization_outbox_item_id, event_outbox_item_id,
                           event_id, evidence_id, failure_code, materialized_at,
                           schema_version
                       ) VALUES (?, ?, ?, ?, ?, ?, 1)""",
                    (
                        finalization_id,
                        event_outbox_id,
                        event_id,
                        evidence_id,
                        failure_code.value,
                        now_text,
                    ),
                )
            else:
                assert manifest_outbox_id is not None
                manifest_document = _manifest_document(data, provenance)
                self._insert_evidence(tx, data, now_text)
                _insert_outbox(
                    tx, manifest_outbox_id, data, _MANIFEST_OPERATION, "evidence", evidence_id,
                    manifest_document, now_text,
                )
                tx.execute(
                    """INSERT INTO live_event_evidence_delivery_links(
                       finalization_outbox_item_id, event_outbox_item_id,
                       manifest_outbox_item_id, event_id, evidence_id, materialized_at,
                       schema_version
                   ) VALUES (?, ?, ?, ?, ?, ?, 1)""",
                    (finalization_id, event_outbox_id, manifest_outbox_id, event_id, evidence_id, now_text),
                )
            acknowledgement = canonical_bytes(cast(JsonValue, {"status": "MATERIALIZED"}))
            tx.execute(
                """INSERT INTO acknowledgements(
                       outbox_item_id, acknowledgement_schema_version, acknowledgement_digest,
                       canonical_acknowledgement, cloud_result_id, acknowledged_at, schema_version
                   ) VALUES (?, 1, ?, ?, NULL, ?, 1)""",
                (finalization_id, canonical_sha256(cast(JsonValue, {"status": "MATERIALIZED"})), acknowledgement, now_text),
            )
            tx.execute(
                """UPDATE outbox_operations SET state = 'ACKNOWLEDGED', acknowledged_at = ?
                   WHERE outbox_item_id = ? AND state = 'PENDING'""",
                (now_text, finalization_id),
            )
        disposition = "MATERIALIZED_FAILED" if is_blocked else "MATERIALIZED"
        return LiveEvidenceMaterialization(
            finalization_id, event_outbox_id, manifest_outbox_id, disposition
        )

    @staticmethod
    def _ensure_processing_run(tx: EdgeTransaction, data: dict[str, Any]) -> None:
        existing = tx.execute(
            """SELECT agent_installation_id, organization_id, facility_id, camera_id,
                      source_kind, source_asset_id, stream_session_id
               FROM processing_runs WHERE processing_run_id = ?""",
            (data["processing_run_id"],),
        ).fetchone()
        expected = (
            data["agent_installation_id"], data["organization_id"], data["facility_id"],
            data["camera_id"], "STREAM", None, data["stream_session_id"],
        )
        if existing is not None:
            if tuple(existing) != expected:
                raise LiveEvidenceSyncError("live processing run collides with existing history")
            return
        tx.execute(
            """INSERT INTO processing_runs(
                   processing_run_id, agent_installation_id, organization_id, facility_id,
                   camera_id, configuration_bundle_id, source_kind, source_asset_id,
                   stream_session_id, status, software_version, model_version,
                   pipeline_version, started_at, finished_at, schema_version
               ) VALUES (?, ?, ?, ?, ?, NULL, 'STREAM', NULL, ?, 'COMPLETED',
                         'live-shadow', ?, ?, ?, ?, 1)""",
            (
                data["processing_run_id"], data["agent_installation_id"], data["organization_id"],
                data["facility_id"], data["camera_id"], data["stream_session_id"],
                data["model_version"], data["pipeline_version"], data["occurrence_at"],
                data["occurrence_at"],
            ),
        )

    @staticmethod
    def _insert_event(
        tx: EdgeTransaction, data: dict[str, Any], document: JsonValue, now_text: str
    ) -> None:
        canonical = canonical_bytes(document)
        tx.execute(
            """INSERT INTO operational_events(
                   event_id, occurrence_id, processing_run_id, agent_installation_id,
                   organization_id, facility_id, camera_id, configuration_bundle_id,
                   procedure_id, procedure_version, procedure_hash, location_profile_id,
                   location_profile_version, location_profile_hash, lifecycle_status,
                   transition_version, status_at, payload_digest, canonical_payload,
                   created_at, updated_at, schema_version
               ) VALUES (?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, 'OPEN', 1, ?, ?, ?, ?, ?, 1)""",
            (
                data["event_id"], data["occurrence_id"], data["processing_run_id"],
                data["agent_installation_id"], data["organization_id"], data["facility_id"],
                data["camera_id"], data["procedure_id"], data["procedure_version"],
                data["procedure_hash"], data["location_profile_id"],
                data["location_profile_version"], data["location_profile_hash"],
                data["occurrence_at"], canonical_sha256(document), canonical, now_text, now_text,
            ),
        )

    @staticmethod
    def _insert_evidence(tx: EdgeTransaction, data: dict[str, Any], now_text: str) -> None:
        tx.execute(
            """INSERT INTO evidence_manifests(
                   evidence_id, event_id, artifact_version, artifact_kind, mime_type,
                   byte_size, sha256_digest, local_relative_path, cloud_object_key,
                   capture_status, capture_end_reason, media_start_at, media_end_at,
                   created_at, finalized_at, schema_version
               ) VALUES (?, ?, 1, 'clip', 'video/mp4', ?, ?, ?, NULL, ?, ?, NULL,
                         NULL, ?, ?, 1)""",
            (
                data["evidence_id"], data["event_id"], data["byte_size"], data["sha256_digest"],
                data["local_relative_path"], data["capture_status"], data["capture_end_reason"],
                now_text, now_text,
            ),
        )

    def _block_invalid_artifact(
        self, scope: AgentInstallationScope, finalization_id: str
    ) -> bool:
        event_id: str | None = None
        with EdgeOperationalStore(self._database_path) as store, store.transaction() as tx:
            row = tx.execute(
                """SELECT event_id FROM live_event_evidence_finalizations
                   WHERE outbox_item_id = ? AND agent_installation_id = ? AND state = 'FINALIZED'""",
                (finalization_id, scope.agent_installation_id),
            ).fetchone()
            if row is None:
                return False
            event_id = str(row[0])
            now_text = utc_now_text()
            tx.execute(
                """UPDATE live_event_evidence_finalizations
                   SET state = 'BLOCKED', block_code = 'ARTIFACT_INVALID',
                       local_relative_path = NULL, byte_size = NULL, sha256_digest = NULL,
                       capture_status = NULL, capture_end_reason = NULL,
                       media_start_timestamp_s = NULL, media_end_timestamp_s = NULL,
                       finalized_at = ? WHERE outbox_item_id = ?""",
                (now_text, finalization_id),
            )
        assert event_id is not None
        try:
            remove_invalid_final_directory(
                self._root / event_id, self._root, event_id=event_id
            )
        except (LiveEvidenceFinalizationError, OSError):
            # The failed event-only path never reads or uploads this residue.
            pass
        return True


def load_live_evidence_sync_facts(
    database_path: str | Path, evidence_id: str
) -> LiveEvidenceSyncFacts | None:
    """Load immutable P2 provenance for an ordinary evidence manifest."""

    with EdgeOperationalStore(database_path) as store:
        row = store.fetch_one(
            """SELECT f.configuration_bundle_id, f.configuration_content_digest,
                      f.stream_session_id, f.occurrence_id, f.semantic_digest, f.confirmation_operation_id,
                      f.procedure_id, f.procedure_version, f.procedure_hash,
                      f.location_profile_id, f.location_profile_version, f.location_profile_hash,
                      f.model_id, f.model_version, f.pipeline_id, f.pipeline_version
               FROM live_event_evidence_finalizations f
               JOIN live_event_evidence_delivery_links l ON l.event_id = f.event_id
               WHERE l.evidence_id = ?""",
            (evidence_id,),
        )
    if row is None:
        return None
    # Candidate labels are intentionally only in the immutable original outbox
    # document; query it from the finalization row's outbox below is clearer.
    with EdgeOperationalStore(database_path) as store:
        payload = store.fetch_one(
            """SELECT o.canonical_payload FROM outbox_operations o
               JOIN live_event_evidence_finalizations f ON f.outbox_item_id = o.outbox_item_id
               JOIN live_event_evidence_delivery_links l ON l.event_id = f.event_id
               WHERE l.evidence_id = ?""",
            (evidence_id,),
        )
    if payload is None:
        raise LiveEvidenceSyncError("live evidence provenance is unavailable")
    document = parse_json_strict(bytes(payload[0]))
    if not isinstance(document, dict):
        raise LiveEvidenceSyncError("live evidence provenance is invalid")
    candidate = document.get("candidate")
    if not isinstance(candidate, dict):
        raise LiveEvidenceSyncError("live evidence provenance is invalid")
    provenance = LiveEventProvenance(
        occurrence_id=str(row[3]), evidence_id=evidence_id, stream_session_id=str(row[2]), configuration_bundle_id=str(row[0]),
        configuration_content_digest=str(row[1]), semantic_digest=str(row[4]), confirmation_operation_id=str(row[5]),
        procedure_id=str(row[6]), procedure_version=int(row[7]), procedure_hash=str(row[8]),
        location_profile_id=str(row[9]), location_profile_version=int(row[10]), location_profile_hash=str(row[11]),
        model_id=str(row[12]), model_version=str(row[13]), pipeline_id=str(row[14]), pipeline_version=str(row[15]),
        template_id=_candidate_string(candidate, "template_id"), zone_id=_candidate_string(candidate, "zone_id"),
        entity_category=_candidate_string(candidate, "entity_category"), rule_text=_candidate_string(candidate, "rule_text"),
        severity=_candidate_string(candidate, "severity"),
    )
    return LiveEvidenceSyncFacts(str(row[0]), str(row[1]), provenance)


def load_live_provenance_for_evidence(
    database_path: str | Path, evidence_id: str
) -> LiveEventProvenance | None:
    facts = load_live_evidence_sync_facts(database_path, evidence_id)
    return None if facts is None else facts.provenance


def _row_data(row: tuple[Any, ...]) -> dict[str, Any]:
    names = (
        "event_id", "occurrence_id", "evidence_id", "outbox_item_id", "agent_installation_id",
        "organization_id", "facility_id", "camera_id", "processing_run_id", "stream_session_id",
        "configuration_bundle_id", "configuration_content_digest", "semantic_digest",
        "confirmation_operation_id", "procedure_id", "procedure_version", "procedure_hash",
        "location_profile_id", "location_profile_version", "location_profile_hash", "model_id",
        "model_version", "pipeline_id", "pipeline_version", "occurrence_at", "local_relative_path",
        "byte_size", "sha256_digest", "capture_status", "capture_end_reason", "state",
        "block_code", "journal_payload",
    )
    return dict(zip(names, row, strict=True))


def _require_scope(scope: AgentInstallationScope, data: dict[str, Any]) -> None:
    if (
        data["agent_installation_id"], data["organization_id"], data["facility_id"],
    ) != (scope.agent_installation_id, scope.organization_id, scope.facility_id):
        raise LiveEvidenceSyncError("live finalization scope is invalid")


def _provenance(data: dict[str, Any]) -> LiveEventProvenance:
    try:
        document = parse_json_strict(bytes(data["journal_payload"]))
        if not isinstance(document, dict):
            raise TypeError
        candidate = document["candidate"]
        if not isinstance(candidate, dict):
            raise TypeError
    except (KeyError, TypeError, ValueError) as exc:
        raise LiveEvidenceSyncError("live candidate provenance is invalid") from exc
    return LiveEventProvenance(
        occurrence_id=str(data["occurrence_id"]),
        evidence_id=str(data["evidence_id"]),
        stream_session_id=str(data["stream_session_id"]),
        configuration_bundle_id=str(data["configuration_bundle_id"]),
        configuration_content_digest=str(data["configuration_content_digest"]),
        semantic_digest=str(data["semantic_digest"]),
        confirmation_operation_id=str(data["confirmation_operation_id"]),
        procedure_id=str(data["procedure_id"]),
        procedure_version=int(data["procedure_version"]),
        procedure_hash=str(data["procedure_hash"]),
        location_profile_id=str(data["location_profile_id"]),
        location_profile_version=int(data["location_profile_version"]),
        location_profile_hash=str(data["location_profile_hash"]),
        model_id=str(data["model_id"]), model_version=str(data["model_version"]),
        pipeline_id=str(data["pipeline_id"]), pipeline_version=str(data["pipeline_version"]),
        template_id=_candidate_string(candidate, "template_id"),
        zone_id=_candidate_string(candidate, "zone_id"),
        entity_category=_candidate_string(candidate, "entity_category"),
        rule_text=_candidate_string(candidate, "rule_text"),
        severity=_candidate_string(candidate, "severity"),
    )


def _event_document(
    data: dict[str, Any],
    provenance: LiveEventProvenance,
    failure_code: LiveEvidenceFailureCode | None,
) -> JsonValue:
    document: dict[str, JsonValue] = {
        "event_id": data["event_id"], "processing_run_id": data["processing_run_id"],
        "stream_session_id": data["stream_session_id"], "occurred_at": data["occurrence_at"],
        "lifecycle": {"status": "OPEN", "transition_version": 1, "status_at": data["occurrence_at"]},
        "evidence_status": "FAILED" if failure_code is not None else "AWAITING_EVIDENCE",
        "live_provenance": provenance.model_dump(mode="json"), "schema_version": 1,
    }
    if failure_code is not None:
        document["evidence_failure_code"] = failure_code.value
    return cast(JsonValue, document)


def _manifest_document(data: dict[str, Any], provenance: LiveEventProvenance) -> JsonValue:
    return {"evidence_id": data["evidence_id"], "event_id": data["event_id"], "schema_version": 1,
            "live_provenance": provenance.model_dump(mode="json")}


def _insert_outbox(
    tx: EdgeTransaction, item_id: str, data: dict[str, Any], operation: str,
    resource_kind: str, resource_id: str, document: JsonValue, now_text: str,
) -> None:
    canonical = canonical_bytes(document)
    tx.execute(
        """INSERT INTO outbox_operations(
               outbox_item_id, agent_installation_id, organization_id, facility_id, camera_id,
               operation_kind, operation_schema_version, referenced_resource_kind,
               referenced_resource_id, payload_digest, canonical_payload, state, attempt_count,
               next_attempt_at, last_error_code, last_error_correlation_id, last_error_retryable,
               created_at, acknowledged_at, schema_version
           ) VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, 'PENDING', 0, NULL, NULL, NULL,
                     NULL, ?, NULL, 1)""",
        (item_id, data["agent_installation_id"], data["organization_id"], data["facility_id"],
         data["camera_id"], operation, resource_kind, resource_id, canonical_sha256(document), canonical, now_text),
    )


def _verify_artifact(root: Path, data: dict[str, Any]) -> None:
    relative = Path(str(data["local_relative_path"]))
    if relative.is_absolute() or ".." in relative.parts:
        raise LiveEvidenceArtifactError("live evidence path is invalid")
    path = root / relative
    try:
        if path.parent.parent != root or path.name != "event.mp4":
            raise LiveEvidenceArtifactError("live evidence path is invalid")
        for candidate in (path.parent, path):
            metadata = os.lstat(candidate)
            if stat.S_ISLNK(metadata.st_mode):
                raise LiveEvidenceArtifactError("live evidence path is invalid")
        if not stat.S_ISREG(os.lstat(path).st_mode):
            raise LiveEvidenceArtifactError("live evidence is not a regular file")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError as exc:
        raise LiveEvidenceArtifactError("live evidence is unavailable") from exc
    if digest != data["sha256_digest"] or path.stat().st_size != data["byte_size"]:
        raise LiveEvidenceArtifactError("live evidence does not match its immutable manifest")


def _failure_code(value: object) -> LiveEvidenceFailureCode:
    if not isinstance(value, str):
        raise LiveEvidenceSyncError("blocked live evidence has no bounded reason")
    try:
        return LiveEvidenceFailureCode(value)
    except ValueError as exc:
        raise LiveEvidenceSyncError("blocked live evidence reason is invalid") from exc


def _candidate_string(value: dict[str, Any], key: str) -> str:
    result = value.get(key)
    if not isinstance(result, str):
        raise LiveEvidenceSyncError("live candidate provenance is invalid")
    return result


__all__ = [
    "LiveEvidenceArtifactError",
    "LiveEvidenceMaterialization",
    "LiveEvidenceSyncAdapter",
    "LiveEvidenceSyncError",
    "LiveEvidenceSyncFacts",
    "load_live_evidence_sync_facts",
    "load_live_provenance_for_evidence",
]
