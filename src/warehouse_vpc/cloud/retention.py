"""P1-039 fixed-retention execution over immutable evidence manifests."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

import sqlalchemy as sa

from warehouse_vpc.cloud.evidence import EvidenceDeletionState, EvidenceManifestRecord
from warehouse_vpc.cloud.object_store import ObjectStorageUnavailable, S3EvidenceObjectStore
from warehouse_vpc.cloud.repositories import (
    CloudRepositoryStore,
    RepositoryConflictError,
)
from warehouse_vpc.cloud.schema import evidence_manifests
from warehouse_vpc.contracts.scope import FacilityScope

DEFAULT_RETENTION_BATCH_SIZE = 100
MAX_RETENTION_BATCH_SIZE = 200


@dataclass(frozen=True, slots=True)
class RetentionRunResult:
    """Secret-free outcome for one bounded scheduled retention pass."""

    due_candidates: int
    deletion_confirmed: int
    deletion_failed: int
    metadata_purged: int


@dataclass(frozen=True, slots=True)
class _Candidate:
    scope: FacilityScope
    evidence_id: str


class EvidenceRetentionService:
    """Delete only due exact evidence keys, then purge metadata when permitted."""

    def __init__(
        self,
        store: CloudRepositoryStore,
        objects: S3EvidenceObjectStore,
        *,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._store = store
        self._objects = objects
        self._now = now or (lambda: datetime.now(UTC))

    def run_once(self, *, limit: int = DEFAULT_RETENTION_BATCH_SIZE) -> RetentionRunResult:
        """Run one bounded, idempotent maintenance pass across exact facility scopes."""

        if type(limit) is not int or not 1 <= limit <= MAX_RETENTION_BATCH_SIZE:
            raise ValueError("retention batch size must be an integer from 1 to 200")
        now = self._aware_now()
        candidates = self._due_candidates(now, limit)
        confirmed = 0
        failed = 0
        for candidate in candidates:
            manifest = self._claim(candidate, now)
            if manifest is None:
                continue
            try:
                self._objects.delete_all_versions(manifest.object_spec())
            except ObjectStorageUnavailable:
                if self._mark_failed(candidate, now):
                    failed += 1
                continue
            if self._mark_deleted(candidate, now):
                confirmed += 1
        return RetentionRunResult(
            due_candidates=len(candidates),
            deletion_confirmed=confirmed,
            deletion_failed=failed,
            metadata_purged=self._purge_expired_metadata(now, limit),
        )

    def _due_candidates(self, now: datetime, limit: int) -> tuple[_Candidate, ...]:
        actionable_states = (
            EvidenceDeletionState.RETAINED.value,
            EvidenceDeletionState.DUE.value,
            EvidenceDeletionState.DELETING.value,
            EvidenceDeletionState.FAILED.value,
        )
        with self._store.retention_transaction() as connection:
            rows = (
                connection.execute(
                    sa.select(
                        evidence_manifests.c.organization_id,
                        evidence_manifests.c.facility_id,
                        evidence_manifests.c.evidence_id,
                    )
                    .where(
                        evidence_manifests.c.deletion_state.in_(actionable_states),
                        evidence_manifests.c.object_retain_until <= now,
                    )
                    .order_by(
                        evidence_manifests.c.object_retain_until,
                        evidence_manifests.c.evidence_id,
                    )
                    .limit(limit)
                )
                .mappings()
                .all()
            )
        return tuple(
            _Candidate(
                scope=FacilityScope(
                    organization_id=str(row["organization_id"]),
                    facility_id=str(row["facility_id"]),
                ),
                evidence_id=str(row["evidence_id"]),
            )
            for row in rows
        )

    def _claim(self, candidate: _Candidate, now: datetime) -> EvidenceManifestRecord | None:
        try:
            with self._store.transaction(candidate.scope) as transaction:
                manifest = transaction.evidence.get(candidate.evidence_id)
                if manifest.deletion_state is EvidenceDeletionState.RETAINED:
                    if manifest.object_retain_until > now:
                        return None
                    manifest = transaction.evidence.transition_deletion(
                        manifest.evidence_id,
                        from_state=EvidenceDeletionState.RETAINED,
                        to_state=EvidenceDeletionState.DUE,
                        transitioned_at=now,
                    )
                if manifest.deletion_state in {
                    EvidenceDeletionState.DUE,
                    EvidenceDeletionState.FAILED,
                }:
                    manifest = transaction.evidence.transition_deletion(
                        manifest.evidence_id,
                        from_state=manifest.deletion_state,
                        to_state=EvidenceDeletionState.DELETING,
                        transitioned_at=now,
                    )
                if manifest.deletion_state is EvidenceDeletionState.DELETING:
                    return manifest
                return None
        except RepositoryConflictError:
            return None

    def _mark_deleted(self, candidate: _Candidate, now: datetime) -> bool:
        try:
            with self._store.transaction(candidate.scope) as transaction:
                manifest = transaction.evidence.get(candidate.evidence_id)
                if manifest.deletion_state is EvidenceDeletionState.DELETED:
                    return True
                if manifest.deletion_state is not EvidenceDeletionState.DELETING:
                    return False
                transaction.evidence.transition_deletion(
                    manifest.evidence_id,
                    from_state=EvidenceDeletionState.DELETING,
                    to_state=EvidenceDeletionState.DELETED,
                    transitioned_at=now,
                )
                return True
        except RepositoryConflictError:
            return False

    def _mark_failed(self, candidate: _Candidate, now: datetime) -> bool:
        try:
            with self._store.transaction(candidate.scope) as transaction:
                manifest = transaction.evidence.get(candidate.evidence_id)
                if manifest.deletion_state is EvidenceDeletionState.DELETED:
                    return False
                if manifest.deletion_state is not EvidenceDeletionState.DELETING:
                    return False
                transaction.evidence.transition_deletion(
                    manifest.evidence_id,
                    from_state=EvidenceDeletionState.DELETING,
                    to_state=EvidenceDeletionState.FAILED,
                    transitioned_at=now,
                    failure_code="STORAGE_UNAVAILABLE",
                )
                return True
        except RepositoryConflictError:
            return False

    def _purge_expired_metadata(self, now: datetime, limit: int) -> int:
        with self._store.retention_transaction() as connection:
            candidates = (
                sa.select(evidence_manifests.c.evidence_id)
                .where(
                    evidence_manifests.c.deletion_state == EvidenceDeletionState.DELETED.value,
                    evidence_manifests.c.metadata_retain_until <= now,
                )
                .order_by(
                    evidence_manifests.c.metadata_retain_until,
                    evidence_manifests.c.evidence_id,
                )
                .limit(limit)
                .cte("expired_evidence_metadata")
            )
            rows = connection.execute(
                sa.delete(evidence_manifests)
                .where(evidence_manifests.c.evidence_id.in_(sa.select(candidates.c.evidence_id)))
                .returning(evidence_manifests.c.evidence_id)
            ).all()
        return len(rows)

    def _aware_now(self) -> datetime:
        value = self._now()
        if value.tzinfo is None or value.utcoffset() is None:
            raise RuntimeError("retention-service clock must be timezone-aware")
        return value.astimezone(UTC)


__all__ = [
    "DEFAULT_RETENTION_BATCH_SIZE",
    "MAX_RETENTION_BATCH_SIZE",
    "EvidenceRetentionService",
    "RetentionRunResult",
]
