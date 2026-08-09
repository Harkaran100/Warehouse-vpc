"""Evidence-package recovery independent of any new observation session."""

from __future__ import annotations

import dataclasses
import datetime
import json
import os
import uuid
from dataclasses import dataclass
from pathlib import Path

from warehouse_vpc.evidence.atomic_io import (
    atomic_write_text,
    durable_unlink,
    fsync_directory,
    publish_directory,
)
from warehouse_vpc.evidence.model import (
    EventStatus,
    EvidenceEndReason,
    EvidenceRecord,
    EvidenceStatus,
    TerminationReason,
)
from warehouse_vpc.evidence.run_lease import RunLease

RECORD_NAME = "record.json"
PROFILE_NAME = "location_profile.json"
PROCEDURE_NAME = "procedure.json"
OVERLAY_NAME = "overlay.jpg"
CLIP_NAME = "clip.mp4"
CLIP_PARTIAL_NAME = "clip.partial.mp4"
TRANSITION_PENDING = ".transition.pending.json"
STORE_PENDING = ".store.pending.json"


@dataclass(frozen=True)
class RecoveryResult:
    """Immutable result of one complete evidence-root recovery pass."""

    records: tuple[EvidenceRecord, ...]
    errors: tuple[str, ...]


class EvidenceRecovery:
    """Reconcile an evidence root without creating a processing-run lease.

    Recovery belongs to site-agent startup, before a new upload or stream
    session is accepted. Active packages are protected by their existing
    ``RunLease``; this object never creates a synthetic observation session.
    """

    def __init__(self, output_dir: str | Path) -> None:
        self._output_root = Path(output_dir).expanduser().resolve()
        self._output_root.mkdir(parents=True, exist_ok=True)
        if not self._output_root.is_dir():
            raise ValueError(f"Evidence output root is not a directory: '{self._output_root}'")

    def recover(self) -> RecoveryResult:
        """Reconcile stale packages and return snapshots needing persistence."""
        errors: list[str] = []
        self._recover_staging_directories(errors)
        recovered: list[EvidenceRecord] = []

        for event_candidate in sorted(self._output_root.glob("evt_*")):
            if event_candidate.is_symlink():
                errors.append(f"Refusing symlinked event package '{event_candidate}'")
                continue
            try:
                event_dir = event_candidate.resolve(strict=True)
            except OSError as exc:
                errors.append(f"Cannot resolve event package '{event_candidate}': {exc}")
                continue
            if not event_dir.is_dir() or event_dir.parent != self._output_root:
                errors.append(
                    f"Refusing event package outside the evidence root: '{event_candidate}'"
                )
                continue
            record_path = event_dir / RECORD_NAME
            if not record_path.exists():
                errors.append(f"Event directory '{event_dir}' has no {RECORD_NAME}")
                continue
            try:
                current = self._read_record(record_path)
            except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
                errors.append(f"Cannot recover event record '{record_path}': {exc}")
                continue
            if RunLease.is_active(self._output_root, current.processing_run_id):
                continue

            transition = event_dir / TRANSITION_PENDING
            changed = False
            if transition.exists():
                try:
                    target = self._read_record(transition)
                    if self._transition_artifacts_available(target, event_dir):
                        atomic_write_text(record_path, self._record_json(target))
                        current = target
                        changed = True
                except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
                    errors.append(f"Cannot apply transition '{transition}': {exc}")

            recovered_state = current
            if recovered_state.event_status is EventStatus.OPEN:
                recovered_state = dataclasses.replace(
                    recovered_state,
                    event_status=EventStatus.OBSERVATION_LOST,
                    event_status_timestamp_s=(recovered_state.observed_through_timestamp_s),
                    termination_reason=TerminationReason.PROCESS_RECOVERY,
                    updated_at=datetime.datetime.now(datetime.UTC).isoformat(),
                )
                changed = True
            if recovered_state.evidence_status is EvidenceStatus.CAPTURING:
                recovered_state = dataclasses.replace(
                    recovered_state,
                    evidence_status=EvidenceStatus.FAILED,
                    evidence_end_reason=EvidenceEndReason.PROCESS_RECOVERY,
                    clip_start_timestamp_s=None,
                    clip_end_timestamp_s=None,
                    clip_path=None,
                    updated_at=datetime.datetime.now(datetime.UTC).isoformat(),
                )
                changed = True
                errors.append(
                    f"Event '{recovered_state.event_id}' was interrupted before "
                    "its clip was finalized; it was preserved as "
                    "FAILED / PROCESS_RECOVERY"
                )

            store_marker = event_dir / STORE_PENDING
            if changed:
                serialized = self._record_json(recovered_state)
                atomic_write_text(store_marker, serialized)
                atomic_write_text(record_path, serialized)
                durable_unlink(transition)
                recovered.append(recovered_state)
            elif store_marker.exists():
                try:
                    pending_store = self._read_record(store_marker)
                except (OSError, ValueError, TypeError, json.JSONDecodeError):
                    pending_store = recovered_state
                if pending_store.to_dict() != recovered_state.to_dict():
                    atomic_write_text(
                        store_marker,
                        self._record_json(recovered_state),
                    )
                recovered.append(recovered_state)

        return RecoveryResult(records=tuple(recovered), errors=tuple(errors))

    def mark_persisted(self, record: EvidenceRecord) -> None:
        """Acknowledge SQLite persistence of exactly one recovered snapshot."""
        event_dir = self._contained_event_dir(record.event_id)
        marker = event_dir / STORE_PENDING
        if not marker.exists():
            return
        pending = self._read_record(marker)
        if pending.updated_at == record.updated_at:
            durable_unlink(marker)

    def _recover_staging_directories(self, errors: list[str]) -> None:
        for staging in sorted(self._output_root.glob(".staging--*")):
            if staging.is_symlink():
                self._quarantine_staging(
                    staging,
                    "symlink staging path refused",
                    errors,
                )
                continue
            try:
                resolved_staging = staging.resolve(strict=True)
            except OSError as exc:
                self._quarantine_staging(
                    staging,
                    f"cannot resolve staging: {exc}",
                    errors,
                )
                continue
            if not resolved_staging.is_dir() or resolved_staging.parent != self._output_root:
                self._quarantine_staging(
                    staging,
                    "staging path escaped the evidence root",
                    errors,
                )
                continue
            staging = resolved_staging
            parts = staging.name.split("--")
            if len(parts) != 4:
                self._quarantine_staging(
                    staging,
                    "invalid staging name",
                    errors,
                )
                continue
            processing_run_id = parts[1]
            if RunLease.is_active(self._output_root, processing_run_id):
                continue
            record_path = staging / RECORD_NAME
            try:
                record = self._read_record(record_path)
                final = self._contained_event_dir(record.event_id)
                required = [
                    record_path,
                    staging / PROFILE_NAME,
                    staging / OVERLAY_NAME,
                ]
                if record.schema_version >= 5:
                    required.append(staging / PROCEDURE_NAME)
                if not all(path.is_file() for path in required):
                    raise ValueError("staging package is missing required files")
                publish_directory(staging, final, self._output_root)
            except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
                self._quarantine_staging(staging, str(exc), errors)

    def _quarantine_staging(
        self,
        staging: Path,
        reason: str,
        errors: list[str],
    ) -> None:
        quarantine = self._output_root / (
            f".orphaned--{staging.name.removeprefix('.staging--')}--{uuid.uuid4().hex}"
        )
        try:
            os.rename(staging, quarantine)
            fsync_directory(self._output_root)
        except OSError as exc:
            reason = f"{reason}; quarantine failed: {exc}"
        errors.append(f"Interrupted staging directory '{staging}' requires attention: {reason}")

    @staticmethod
    def _transition_artifacts_available(
        record: EvidenceRecord,
        event_dir: Path,
    ) -> bool:
        if record.evidence_status in {
            EvidenceStatus.COMPLETE,
            EvidenceStatus.TRUNCATED,
        }:
            return (
                record.clip_path == str(event_dir / CLIP_NAME) and (event_dir / CLIP_NAME).is_file()
            )
        return True

    def _contained_event_dir(self, event_id: str) -> Path:
        event_dir = (self._output_root / event_id).resolve()
        if event_dir.parent != self._output_root:
            raise ValueError(f"Event path escaped output root: '{event_dir}'")
        return event_dir

    @staticmethod
    def _record_json(record: EvidenceRecord) -> str:
        return json.dumps(record.to_dict(), indent=2)

    @staticmethod
    def _read_record(path: Path) -> EvidenceRecord:
        return EvidenceRecord.from_dict(json.loads(path.read_text(encoding="utf-8")))
