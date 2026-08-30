"""P2-018 scoped review and reporting over immutable live evidence facts.

This service deliberately owns neither object delivery nor event mutation.  It
uses P2-017's immutable provenance join, P1's verified evidence state and
exact playback grant, and P2-016's coverage gaps.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

import sqlalchemy as sa

from warehouse_vpc.cloud.access import ProtectedActionExecutor
from warehouse_vpc.cloud.audit import AuditPayload, AuditTarget
from warehouse_vpc.cloud.auth import AuthenticatedHumanSession
from warehouse_vpc.cloud.authorization import HumanAction
from warehouse_vpc.cloud.evidence import EvidencePlaybackService
from warehouse_vpc.cloud.object_store import PresignedObjectGrant
from warehouse_vpc.cloud.repositories import (
    CloudRepositoryStore,
    CloudRepositoryTransaction,
    RepositoryConflictError,
    RepositoryNotFoundError,
)
from warehouse_vpc.cloud.schema import (
    camera_coverage_gaps,
    event_lifecycle_events,
    evidence_manifests,
    live_event_evidence_provenance,
    live_event_reviews,
)
from warehouse_vpc.contracts.identity import IdentityKind, require_identity
from warehouse_vpc.contracts.scope import FacilityScope
from warehouse_vpc.contracts.synchronization import LiveEvidenceFailureCode
from warehouse_vpc.review.model import IncorrectCause, PrimaryLabel

MAX_REVIEW_NOTE_LENGTH = 2_000
MAX_REVIEW_RESULTS = 200
_URL_PATTERN = re.compile(r"(?:https?|ftp)://", re.IGNORECASE)


class LiveReviewError(RuntimeError):
    """A bounded Phase 2 review request is invalid or unavailable."""


@dataclass(frozen=True, slots=True)
class LiveReviewSubmission:
    """One idempotent, two-step human judgement.

    The old local ReviewLabel requires an incorrect note; Phase 2's approved
    contract deliberately permits an optional bounded note, so this preserves
    its established label/cause vocabulary without changing old semantics.
    """

    review_operation_id: str
    primary_label: PrimaryLabel
    incorrect_cause: IncorrectCause | None = None
    note: str | None = None

    def __post_init__(self) -> None:
        require_identity(self.review_operation_id, IdentityKind.OPERATION)
        if type(self.primary_label) is not PrimaryLabel:
            raise TypeError("primary label is invalid")
        if self.incorrect_cause is not None and type(self.incorrect_cause) is not IncorrectCause:
            raise TypeError("incorrect cause is invalid")
        if self.primary_label is PrimaryLabel.CORRECT and self.incorrect_cause is not None:
            raise ValueError("correct review cannot include an incorrect cause")
        if self.primary_label is PrimaryLabel.INCORRECT and self.incorrect_cause is None:
            raise ValueError("incorrect review requires exactly one cause")
        normalized = _normalized_note(self.note)
        object.__setattr__(self, "note", normalized)


@dataclass(frozen=True, slots=True)
class LiveReviewCandidate:
    event_id: str
    evidence_id: str
    camera_id: str
    agent_installation_id: str
    stream_session_id: str
    configuration_bundle_id: str
    configuration_content_digest: str
    confirmation_operation_id: str
    procedure_id: str
    procedure_version: int
    location_profile_id: str
    location_profile_version: int
    template_id: str
    zone_id: str
    entity_category: str
    rule_text: str
    severity: str
    occurred_at: datetime
    evidence_state: str
    reviewed: bool


@dataclass(frozen=True, slots=True)
class LiveEventReview:
    review_operation_id: str
    event_id: str
    evidence_id: str
    reviewer_user_id: str
    primary_label: PrimaryLabel
    incorrect_cause: IncorrectCause | None
    note: str | None
    reviewed_at: datetime
    duplicate: bool


@dataclass(frozen=True, slots=True)
class CoverageGapSummary:
    gap_operation_id: str
    started_at: datetime
    ended_at: datetime | None
    reason: str


@dataclass(frozen=True, slots=True)
class EvidenceFailureSummary:
    failure_code: LiveEvidenceFailureCode | None
    count: int


@dataclass(frozen=True, slots=True)
class LiveReviewReport:
    camera_id: str
    procedure_id: str
    candidate_count: int
    reviewed_count: int
    unreviewed_count: int
    verified_evidence_count: int
    awaiting_evidence_count: int
    failed_evidence_count: int
    failed_evidence_reasons: tuple[EvidenceFailureSummary, ...]
    coverage_gaps: tuple[CoverageGapSummary, ...]
    interpretation: str


class LiveReviewService:
    """Authorized append-only review and one-camera report boundary."""

    def __init__(
        self,
        store: CloudRepositoryStore,
        *,
        playback_service: EvidencePlaybackService | None = None,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._store = store
        self._executor = ProtectedActionExecutor(store)
        self._playback = playback_service
        self._now = now or (lambda: datetime.now(UTC))

    def list_candidates(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: FacilityScope,
        camera_id: str,
        procedure_id: str,
        limit: int = 100,
    ) -> tuple[LiveReviewCandidate, ...]:
        camera, procedure = _scope_inputs(camera_id, procedure_id, limit)

        def read(transaction: CloudRepositoryTransaction) -> tuple[LiveReviewCandidate, ...]:
            rows = transaction._execute(
                self._candidate_statement(scope, camera, procedure, verified_only=True)
                .order_by(event_lifecycle_events.c.occurred_at.desc(), event_lifecycle_events.c.event_id.desc())
                .limit(limit)
            ).mappings()
            return tuple(_candidate_from_row(row) for row in rows)

        return self._executor.execute(
            session=session,
            scope=scope,
            action=HumanAction.LIVE_EVENT_REVIEW_READ,
            target=AuditTarget("camera", camera),
            payload=AuditPayload.create({"camera_id": camera, "procedure_id": procedure}),
            mutation=read,
        )

    def submit(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: FacilityScope,
        camera_id: str,
        event_id: str,
        submission: LiveReviewSubmission,
    ) -> LiveEventReview:
        camera = require_identity(camera_id, IdentityKind.CAMERA)
        event = require_identity(event_id, IdentityKind.EVENT)
        if type(submission) is not LiveReviewSubmission:
            raise TypeError("review submission is invalid")

        def write(transaction: CloudRepositoryTransaction) -> LiveEventReview:
            candidate = transaction._execute(
                self._candidate_statement(scope, camera, None, verified_only=True)
                .where(event_lifecycle_events.c.event_id == event)
                .with_for_update(of=event_lifecycle_events)
            ).mappings().one_or_none()
            if candidate is None:
                raise RepositoryNotFoundError("The requested repository resource was not found.")
            existing = transaction._execute(
                sa.select(live_event_reviews)
                .where(live_event_reviews.c.event_id == event)
                .with_for_update()
            ).mappings().one_or_none()
            if existing is not None:
                review = _review_from_row(existing, duplicate=True)
                if _same_review(review, submission, session.user_id, str(candidate["evidence_id"])):
                    return review
                raise RepositoryConflictError("The repository operation conflicts with existing state.")
            reviewed_at = self._aware_now()
            row = transaction._execute(
                sa.insert(live_event_reviews)
                .values(
                    review_operation_id=submission.review_operation_id,
                    event_id=event,
                    evidence_id=str(candidate["evidence_id"]),
                    organization_id=scope.organization_id,
                    facility_id=scope.facility_id,
                    camera_id=camera,
                    configuration_bundle_id=str(candidate["configuration_bundle_id"]),
                    stream_session_id=str(candidate["stream_session_id"]),
                    procedure_id=str(candidate["procedure_id"]),
                    reviewer_user_id=session.user_id,
                    primary_label=submission.primary_label.value,
                    incorrect_cause=(
                        None if submission.incorrect_cause is None else submission.incorrect_cause.value
                    ),
                    note=submission.note,
                    reviewed_at=reviewed_at,
                    created_at=reviewed_at,
                )
                .returning(live_event_reviews)
            ).mappings().one()
            return _review_from_row(row, duplicate=False)

        return self._executor.execute(
            session=session,
            scope=scope,
            action=HumanAction.LIVE_EVENT_REVIEW_SUBMIT,
            target=AuditTarget("event", event),
            payload=AuditPayload.create({"camera_id": camera, "event_id": event}),
            mutation=write,
        )

    def list_reviews(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: FacilityScope,
        camera_id: str,
        procedure_id: str,
        limit: int = 100,
    ) -> tuple[LiveEventReview, ...]:
        """Read immutable scoped review results without requiring retained media."""

        camera, procedure = _scope_inputs(camera_id, procedure_id, limit)

        def read(transaction: CloudRepositoryTransaction) -> tuple[LiveEventReview, ...]:
            rows = transaction._execute(
                sa.select(live_event_reviews)
                .join(
                    live_event_evidence_provenance,
                    live_event_evidence_provenance.c.event_id == live_event_reviews.c.event_id,
                )
                .where(
                    live_event_reviews.c.organization_id == scope.organization_id,
                    live_event_reviews.c.facility_id == scope.facility_id,
                    live_event_reviews.c.camera_id == camera,
                    live_event_reviews.c.procedure_id == procedure,
                    live_event_evidence_provenance.c.organization_id == scope.organization_id,
                    live_event_evidence_provenance.c.facility_id == scope.facility_id,
                    live_event_evidence_provenance.c.camera_id == camera,
                    live_event_evidence_provenance.c.procedure_id == procedure,
                )
                .order_by(live_event_reviews.c.reviewed_at.desc(), live_event_reviews.c.event_id.desc())
                .limit(limit)
            ).mappings()
            return tuple(_review_from_row(row, duplicate=False) for row in rows)

        return self._executor.execute(
            session=session,
            scope=scope,
            action=HumanAction.LIVE_EVENT_REVIEW_READ,
            target=AuditTarget("camera", camera),
            payload=AuditPayload.create({"camera_id": camera, "procedure_id": procedure}),
            mutation=read,
        )

    def create_playback_grant(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: FacilityScope,
        camera_id: str,
        event_id: str,
    ) -> PresignedObjectGrant:
        if self._playback is None:
            raise LiveReviewError("review playback is unavailable")
        camera = require_identity(camera_id, IdentityKind.CAMERA)
        event = require_identity(event_id, IdentityKind.EVENT)

        def resolve(transaction: CloudRepositoryTransaction) -> str:
            row = transaction._execute(
                self._candidate_statement(scope, camera, None, verified_only=True)
                .where(event_lifecycle_events.c.event_id == event)
            ).mappings().one_or_none()
            if row is None:
                raise RepositoryNotFoundError("The requested repository resource was not found.")
            return str(row["evidence_id"])

        evidence_id = self._executor.execute(
            session=session,
            scope=scope,
            action=HumanAction.LIVE_EVENT_REVIEW_READ,
            target=AuditTarget("event", event),
            payload=AuditPayload.create({"camera_id": camera, "event_id": event}),
            mutation=resolve,
        )
        return self._playback.create_grant(session=session, scope=scope, evidence_id=evidence_id)

    def report(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: FacilityScope,
        camera_id: str,
        procedure_id: str,
        gap_limit: int = 100,
    ) -> LiveReviewReport:
        camera, procedure = _scope_inputs(camera_id, procedure_id, gap_limit)

        def read(transaction: CloudRepositoryTransaction) -> LiveReviewReport:
            rows = transaction._execute(
                self._candidate_statement(scope, camera, procedure, verified_only=False)
            ).mappings().all()
            candidate_count = len(rows)
            reviewed = sum(row["review_operation_id"] is not None for row in rows)
            verified = sum(row["evidence_state"] == "VERIFIED" for row in rows)
            awaiting = sum(row["evidence_state"] == "AWAITING_EVIDENCE" for row in rows)
            failed = sum(row["evidence_state"] == "FAILED" for row in rows)
            failure_counts: dict[LiveEvidenceFailureCode | None, int] = {}
            for row in rows:
                if row["evidence_state"] != "FAILED":
                    continue
                raw_code = row["evidence_failure_code"]
                code = None if raw_code is None else LiveEvidenceFailureCode(str(raw_code))
                failure_counts[code] = failure_counts.get(code, 0) + 1
            gaps = transaction._execute(
                sa.select(camera_coverage_gaps)
                .where(
                    camera_coverage_gaps.c.organization_id == scope.organization_id,
                    camera_coverage_gaps.c.facility_id == scope.facility_id,
                    camera_coverage_gaps.c.camera_id == camera,
                )
                .order_by(camera_coverage_gaps.c.started_at.desc())
                .limit(gap_limit)
            ).mappings()
            return LiveReviewReport(
                camera_id=camera,
                procedure_id=procedure,
                candidate_count=candidate_count,
                reviewed_count=reviewed,
                unreviewed_count=candidate_count - reviewed,
                verified_evidence_count=verified,
                awaiting_evidence_count=awaiting,
                failed_evidence_count=failed,
                failed_evidence_reasons=tuple(
                    EvidenceFailureSummary(failure_code=code, count=count)
                    for code, count in sorted(
                        failure_counts.items(),
                        key=lambda item: "" if item[0] is None else item[0].value,
                    )
                ),
                coverage_gaps=tuple(
                    CoverageGapSummary(
                        gap_operation_id=str(row["gap_operation_id"]),
                        started_at=row["started_at"], ended_at=row["ended_at"], reason=str(row["reason"]),
                    )
                    for row in gaps
                ),
                interpretation=(
                    "This scoped shadow review report does not measure model accuracy, activate a "
                    "procedure, establish capacity, or make a compliance claim."
                ),
            )

        return self._executor.execute(
            session=session,
            scope=scope,
            action=HumanAction.LIVE_EVENT_REPORT_READ,
            target=AuditTarget("camera", camera),
            payload=AuditPayload.create({"camera_id": camera, "procedure_id": procedure}),
            mutation=read,
        )

    def _candidate_statement(
        self,
        scope: FacilityScope, camera: str, procedure: str | None, *, verified_only: bool
    ) -> sa.Select[tuple[object, ...]]:
        statement = (
            sa.select(
                event_lifecycle_events.c.event_id,
                event_lifecycle_events.c.occurred_at,
                event_lifecycle_events.c.evidence_status.label("evidence_state"),
                event_lifecycle_events.c.evidence_failure_code,
                live_event_evidence_provenance.c.evidence_id,
                live_event_evidence_provenance.c.camera_id,
                live_event_evidence_provenance.c.agent_installation_id,
                live_event_evidence_provenance.c.stream_session_id,
                live_event_evidence_provenance.c.configuration_bundle_id,
                live_event_evidence_provenance.c.configuration_content_digest,
                live_event_evidence_provenance.c.confirmation_operation_id,
                live_event_evidence_provenance.c.procedure_id,
                live_event_evidence_provenance.c.procedure_version,
                live_event_evidence_provenance.c.location_profile_id,
                live_event_evidence_provenance.c.location_profile_version,
                live_event_evidence_provenance.c.template_id,
                live_event_evidence_provenance.c.zone_id,
                live_event_evidence_provenance.c.entity_category,
                live_event_evidence_provenance.c.rule_text,
                live_event_evidence_provenance.c.severity,
                live_event_reviews.c.review_operation_id,
            )
            .select_from(
                event_lifecycle_events.join(
                    live_event_evidence_provenance,
                    live_event_evidence_provenance.c.event_id == event_lifecycle_events.c.event_id,
                )
                .outerjoin(
                    evidence_manifests,
                    sa.and_(
                        evidence_manifests.c.evidence_id == live_event_evidence_provenance.c.evidence_id,
                        evidence_manifests.c.event_id == event_lifecycle_events.c.event_id,
                    ),
                )
                .outerjoin(live_event_reviews, live_event_reviews.c.event_id == event_lifecycle_events.c.event_id)
            )
            .where(
                event_lifecycle_events.c.organization_id == scope.organization_id,
                event_lifecycle_events.c.facility_id == scope.facility_id,
                event_lifecycle_events.c.camera_id == camera,
                live_event_evidence_provenance.c.organization_id == scope.organization_id,
                live_event_evidence_provenance.c.facility_id == scope.facility_id,
                live_event_evidence_provenance.c.camera_id == camera,
            )
        )
        if procedure is not None:
            statement = statement.where(live_event_evidence_provenance.c.procedure_id == procedure)
        if verified_only:
            statement = statement.where(
                event_lifecycle_events.c.evidence_status == "VERIFIED",
                evidence_manifests.c.verification_state == "VERIFIED",
                evidence_manifests.c.object_kind == "EVENT_CLIP",
                evidence_manifests.c.object_version_id.is_not(None),
                evidence_manifests.c.deletion_state == "RETAINED",
                evidence_manifests.c.object_retain_until > self._aware_now(),
            )
        return statement

    def _aware_now(self) -> datetime:
        value = self._now()
        if value.tzinfo is None or value.utcoffset() is None:
            raise RuntimeError("live-review clock must be timezone-aware")
        return value.astimezone(UTC)


def _scope_inputs(camera_id: str, procedure_id: str, limit: int) -> tuple[str, str]:
    camera = require_identity(camera_id, IdentityKind.CAMERA)
    if type(procedure_id) is not str or not procedure_id.strip() or len(procedure_id.strip()) > 128:
        raise LiveReviewError("review procedure is invalid")
    if type(limit) is not int or not 1 <= limit <= MAX_REVIEW_RESULTS:
        raise LiveReviewError("review list limit is invalid")
    return camera, procedure_id.strip()


def _normalized_note(note: str | None) -> str | None:
    if note is None:
        return None
    if type(note) is not str:
        raise TypeError("review note is invalid")
    normalized = unicodedata.normalize("NFC", note).strip()
    if not normalized:
        return None
    if len(normalized) > MAX_REVIEW_NOTE_LENGTH or any(character.isspace() and character not in " \t\n" for character in normalized):
        raise ValueError("review note is invalid")
    if "<" in normalized or ">" in normalized or _URL_PATTERN.search(normalized):
        raise ValueError("review note must be bounded plain text")
    return normalized


def _candidate_from_row(row: sa.RowMapping) -> LiveReviewCandidate:
    return LiveReviewCandidate(
        event_id=str(row["event_id"]), evidence_id=str(row["evidence_id"]), camera_id=str(row["camera_id"]),
        agent_installation_id=str(row["agent_installation_id"]), stream_session_id=str(row["stream_session_id"]),
        configuration_bundle_id=str(row["configuration_bundle_id"]),
        configuration_content_digest=str(row["configuration_content_digest"]),
        confirmation_operation_id=str(row["confirmation_operation_id"]), procedure_id=str(row["procedure_id"]),
        procedure_version=int(row["procedure_version"]), location_profile_id=str(row["location_profile_id"]),
        location_profile_version=int(row["location_profile_version"]), template_id=str(row["template_id"]),
        zone_id=str(row["zone_id"]), entity_category=str(row["entity_category"]), rule_text=str(row["rule_text"]),
        severity=str(row["severity"]), occurred_at=row["occurred_at"], evidence_state=str(row["evidence_state"]),
        reviewed=row["review_operation_id"] is not None,
    )


def _review_from_row(row: sa.RowMapping, *, duplicate: bool) -> LiveEventReview:
    cause = row["incorrect_cause"]
    return LiveEventReview(
        review_operation_id=str(row["review_operation_id"]), event_id=str(row["event_id"]),
        evidence_id=str(row["evidence_id"]), reviewer_user_id=str(row["reviewer_user_id"]),
        primary_label=PrimaryLabel(str(row["primary_label"])),
        incorrect_cause=None if cause is None else IncorrectCause(str(cause)),
        note=None if row["note"] is None else str(row["note"]), reviewed_at=row["reviewed_at"], duplicate=duplicate,
    )


def _same_review(
    review: LiveEventReview, submission: LiveReviewSubmission, reviewer_user_id: str, evidence_id: str
) -> bool:
    return (
        review.review_operation_id == submission.review_operation_id
        and review.evidence_id == evidence_id
        and review.reviewer_user_id == reviewer_user_id
        and review.primary_label is submission.primary_label
        and review.incorrect_cause is submission.incorrect_cause
        and review.note == submission.note
    )


__all__ = [
    "MAX_REVIEW_NOTE_LENGTH",
    "MAX_REVIEW_RESULTS",
    "CoverageGapSummary",
    "EvidenceFailureSummary",
    "LiveEventReview",
    "LiveReviewCandidate",
    "LiveReviewError",
    "LiveReviewReport",
    "LiveReviewService",
    "LiveReviewSubmission",
]
