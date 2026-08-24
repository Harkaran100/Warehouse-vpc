"""Bounded cloud projection for P2 camera operation and coverage facts."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal, cast

import sqlalchemy as sa

from warehouse_vpc.cloud.access import ProtectedActionExecutor
from warehouse_vpc.cloud.audit import AuditPayload, AuditTarget
from warehouse_vpc.cloud.auth import AuthenticatedHumanSession
from warehouse_vpc.cloud.authorization import HumanAction
from warehouse_vpc.cloud.repositories import (
    CloudRepositoryStore,
    CloudRepositoryTransaction,
    RepositoryNotFoundError,
)
from warehouse_vpc.cloud.schema import (
    agent_installations,
    camera_coverage_gaps,
    camera_operation_current,
    camera_operation_transitions,
    cameras,
    live_shadow_configuration_bundles,
    live_shadow_configuration_current_selections,
)
from warehouse_vpc.contracts.canonical import JsonValue, canonical_sha256
from warehouse_vpc.contracts.identity import IdentityKind, new_identity, require_identity
from warehouse_vpc.contracts.live import (
    CameraObservedState,
    CameraOperationalObservation,
    ClockSafetyCondition,
    CoverageGap,
    CoverageGapReason,
    DesiredLiveState,
    FrameSpace,
    LiveShadowConfigurationBundle,
    LocationProfileReference,
)
from warehouse_vpc.contracts.scope import AgentInstallationScope, CameraScope, FacilityScope
from warehouse_vpc.contracts.timestamps import require_utc_datetime

type ReportFreshness = Literal["CURRENT", "STALE", "OFFLINE"]

DEFAULT_STALE_AFTER = timedelta(minutes=2)
DEFAULT_OFFLINE_AFTER = timedelta(minutes=5)


class CameraOperationError(RuntimeError):
    """A bounded camera-operation projection failure."""


@dataclass(frozen=True, slots=True)
class CameraOperationProjectionPolicy:
    """Server-owned freshness bounds; an edge never assigns customer health."""

    stale_after: timedelta = DEFAULT_STALE_AFTER
    offline_after: timedelta = DEFAULT_OFFLINE_AFTER

    def __post_init__(self) -> None:
        if self.stale_after <= timedelta(0) or self.offline_after <= self.stale_after:
            raise ValueError("camera-operation freshness bounds are invalid")
        if self.offline_after > timedelta(minutes=5):
            raise ValueError("camera-operation offline visibility must not exceed five minutes")


@dataclass(frozen=True, slots=True)
class CoverageGapRecord:
    gap_operation_id: str
    gap: CoverageGap
    duplicate: bool = False


@dataclass(frozen=True, slots=True)
class CameraOperationProjection:
    observation: CameraOperationalObservation
    location_profile: LocationProfileReference
    received_at: datetime
    freshness: ReportFreshness
    error_code: str | None
    clock_safety: ClockSafetyCondition
    open_gap: CoverageGapRecord | None


@dataclass(frozen=True, slots=True)
class CameraOperationIngestResult:
    projection: CameraOperationProjection
    accepted_new: bool
    duplicate: bool


def _scope_matches(left: CameraScope, right: AgentInstallationScope) -> bool:
    return (
        left.organization_id == right.organization_id
        and left.facility_id == right.facility_id
        and left.site_agent_id == right.site_agent_id
        and left.agent_installation_id == right.agent_installation_id
    )


def _error_code(observation: CameraOperationalObservation) -> str | None:
    return None if observation.error is None else observation.error.code.value


class CameraOperationProjectionService:
    """Persist only material current operation facts and explicit coverage gaps.

    P2-016 will authenticate and route edge reports into this trusted service.
    This P2-008 boundary deliberately has no browser write or agent HTTP route.
    """

    def __init__(
        self,
        store: CloudRepositoryStore,
        *,
        policy: CameraOperationProjectionPolicy | None = None,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._store = store
        self._executor = ProtectedActionExecutor(store)
        self._policy = policy or CameraOperationProjectionPolicy()
        self._now = now or (lambda: datetime.now(UTC))

    def record_observation(
        self,
        *,
        trusted_scope: AgentInstallationScope,
        report_operation_id: str,
        observation: CameraOperationalObservation,
        clock_safety: ClockSafetyCondition = ClockSafetyCondition.TRUSTED,
    ) -> CameraOperationIngestResult:
        """Apply one trusted edge observation without retaining heartbeat history."""

        operation_id = require_identity(report_operation_id, IdentityKind.OPERATION)
        if type(observation) is not CameraOperationalObservation:
            raise TypeError("observation must be a CameraOperationalObservation")
        if not _scope_matches(observation.scope, trusted_scope):
            raise CameraOperationError("camera operation scope is unavailable")
        received_at = self._aware_now()
        if observation.observed_at > received_at:
            raise CameraOperationError("camera operation observation is unavailable")
        scope = FacilityScope(
            organization_id=trusted_scope.organization_id,
            facility_id=trusted_scope.facility_id,
        )

        with self._store.transaction(scope) as transaction:
            self._installation_row(transaction, trusted_scope, lock=True)
            self._camera_row(transaction, trusted_scope, observation.scope.camera_id)
            bundle = self._selected_bundle(transaction, trusted_scope, observation)
            report_digest = canonical_sha256(
                cast(
                    JsonValue,
                    {
                        "observation": observation.model_dump(mode="json"),
                        "clock_safety": clock_safety.value,
                    },
                )
            )
            material_digest = canonical_sha256(
                cast(
                    JsonValue,
                    {
                        "configuration_bundle_id": observation.configuration_bundle_id,
                        "configuration_content_digest": observation.configuration_content_digest,
                        "requested_state": observation.requested_state.value,
                        "acknowledged_state": (
                            None
                            if observation.acknowledged_state is None
                            else observation.acknowledged_state.value
                        ),
                        "observed_state": observation.observed_state.value,
                        "stream_session_id": observation.stream_session_id,
                        "error_code": _error_code(observation),
                        "clock_safety": clock_safety.value,
                    },
                )
            )
            current = (
                transaction._execute(
                    sa.select(camera_operation_current)
                    .where(camera_operation_current.c.camera_id == observation.scope.camera_id)
                    .with_for_update()
                )
                .mappings()
                .one_or_none()
            )
            if current is not None and str(current["last_report_operation_id"]) == operation_id:
                if str(current["last_report_digest"]) != report_digest:
                    raise CameraOperationError("camera operation report conflicts")
                return CameraOperationIngestResult(
                    projection=self._projection_from_row(transaction, current, received_at),
                    accepted_new=False,
                    duplicate=True,
                )
            if current is not None and observation.observed_at <= current["last_observed_at"]:
                return CameraOperationIngestResult(
                    projection=self._projection_from_row(transaction, current, received_at),
                    accepted_new=False,
                    duplicate=False,
                )
            profile = bundle.semantic_configuration.location_profile
            values = {
                "organization_id": trusted_scope.organization_id,
                "facility_id": trusted_scope.facility_id,
                "site_agent_id": trusted_scope.site_agent_id,
                "agent_installation_id": trusted_scope.agent_installation_id,
                "configuration_bundle_id": observation.configuration_bundle_id,
                "configuration_content_digest": observation.configuration_content_digest,
                "location_profile_id": profile.location_profile_id,
                "location_profile_version": profile.version,
                "location_profile_content_digest": profile.content_hash,
                "requested_state": observation.requested_state.value,
                "acknowledged_state": (
                    None
                    if observation.acknowledged_state is None
                    else observation.acknowledged_state.value
                ),
                "observed_state": observation.observed_state.value,
                "stream_session_id": observation.stream_session_id,
                "error_code": _error_code(observation),
                "clock_safety": clock_safety.value,
                "last_report_operation_id": operation_id,
                "last_report_digest": report_digest,
                "last_material_digest": material_digest,
                "last_observed_at": observation.observed_at,
                "last_received_at": received_at,
                "last_transition_at": received_at,
                "updated_at": received_at,
            }
            material_changed = (
                current is None or str(current["last_material_digest"]) != material_digest
            )
            if current is None:
                row = (
                    transaction._execute(
                        sa.insert(camera_operation_current)
                        .values(
                            camera_id=observation.scope.camera_id, created_at=received_at, **values
                        )
                        .returning(camera_operation_current)
                    )
                    .mappings()
                    .one()
                )
            else:
                if not material_changed:
                    values["last_transition_at"] = current["last_transition_at"]
                row = (
                    transaction._execute(
                        sa.update(camera_operation_current)
                        .where(camera_operation_current.c.camera_id == observation.scope.camera_id)
                        .values(**values)
                        .returning(camera_operation_current)
                    )
                    .mappings()
                    .one()
                )
            if material_changed:
                transaction._execute(
                    sa.insert(camera_operation_transitions).values(
                        transition_id=new_identity(IdentityKind.OPERATION),
                        organization_id=trusted_scope.organization_id,
                        facility_id=trusted_scope.facility_id,
                        site_agent_id=trusted_scope.site_agent_id,
                        agent_installation_id=trusted_scope.agent_installation_id,
                        camera_id=observation.scope.camera_id,
                        report_operation_id=operation_id,
                        previous_observed_state=None
                        if current is None
                        else current["observed_state"],
                        observed_state=observation.observed_state.value,
                        error_code=_error_code(observation),
                        stream_session_id=observation.stream_session_id,
                        occurred_at=received_at,
                        created_at=received_at,
                    )
                )
            return CameraOperationIngestResult(
                projection=self._projection_from_row(transaction, row, received_at),
                accepted_new=True,
                duplicate=False,
            )

    def record_coverage_gap(
        self,
        *,
        trusted_scope: AgentInstallationScope,
        gap_operation_id: str,
        gap: CoverageGap,
    ) -> CoverageGapRecord:
        """Create one gap or close that exact gap without rewriting its provenance."""

        operation_id = require_identity(gap_operation_id, IdentityKind.OPERATION)
        if type(gap) is not CoverageGap:
            raise TypeError("gap must be a CoverageGap")
        if not _scope_matches(gap.scope, trusted_scope):
            raise CameraOperationError("camera coverage gap scope is unavailable")
        scope = FacilityScope(
            organization_id=trusted_scope.organization_id,
            facility_id=trusted_scope.facility_id,
        )
        now = self._aware_now()
        with self._store.transaction(scope) as transaction:
            self._installation_row(transaction, trusted_scope, lock=True)
            self._camera_row(transaction, trusted_scope, gap.scope.camera_id)
            existing = (
                transaction._execute(
                    sa.select(camera_coverage_gaps)
                    .where(camera_coverage_gaps.c.gap_operation_id == operation_id)
                    .with_for_update()
                )
                .mappings()
                .one_or_none()
            )
            if existing is not None:
                existing_gap = self._gap_from_row(existing, duplicate=False)
                if (
                    existing_gap.gap.scope != gap.scope
                    or existing_gap.gap.prior_stream_session_id != gap.prior_stream_session_id
                    or existing_gap.gap.started_at != gap.started_at
                    or existing_gap.gap.reason != gap.reason
                ):
                    raise CameraOperationError("camera coverage gap conflicts")
                if existing_gap.gap.ended_at == gap.ended_at:
                    return CoverageGapRecord(operation_id, existing_gap.gap, duplicate=True)
                if existing_gap.gap.ended_at is not None and gap.ended_at is None:
                    # A delayed replay of the original open fact must never
                    # reopen a gap which this immutable identity has closed.
                    return CoverageGapRecord(operation_id, existing_gap.gap, duplicate=True)
                if existing_gap.gap.ended_at is not None or gap.ended_at is None:
                    raise CameraOperationError("camera coverage gap conflicts")
                row = (
                    transaction._execute(
                        sa.update(camera_coverage_gaps)
                        .where(camera_coverage_gaps.c.gap_operation_id == operation_id)
                        .values(ended_at=gap.ended_at, updated_at=now)
                        .returning(camera_coverage_gaps)
                    )
                    .mappings()
                    .one()
                )
                return self._gap_from_row(row, duplicate=False)
            if gap.ended_at is None:
                open_gap = transaction._execute(
                    sa.select(camera_coverage_gaps.c.gap_operation_id)
                    .where(
                        camera_coverage_gaps.c.camera_id == gap.scope.camera_id,
                        camera_coverage_gaps.c.ended_at.is_(None),
                    )
                    .with_for_update()
                ).scalar_one_or_none()
                if open_gap is not None:
                    raise CameraOperationError("camera coverage gap is already open")
            row = (
                transaction._execute(
                    sa.insert(camera_coverage_gaps)
                    .values(
                        gap_operation_id=operation_id,
                        organization_id=trusted_scope.organization_id,
                        facility_id=trusted_scope.facility_id,
                        site_agent_id=trusted_scope.site_agent_id,
                        agent_installation_id=trusted_scope.agent_installation_id,
                        camera_id=gap.scope.camera_id,
                        prior_stream_session_id=gap.prior_stream_session_id,
                        started_at=gap.started_at,
                        ended_at=gap.ended_at,
                        reason=gap.reason.value,
                        created_at=now,
                        updated_at=now,
                    )
                    .returning(camera_coverage_gaps)
                )
                .mappings()
                .one()
            )
            return self._gap_from_row(row, duplicate=False)

    def get(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: FacilityScope,
        agent_installation_id: str,
        camera_id: str,
    ) -> CameraOperationProjection:
        camera = require_identity(camera_id, IdentityKind.CAMERA)
        installation = require_identity(agent_installation_id, IdentityKind.AGENT_INSTALLATION)

        def mutation(transaction: CloudRepositoryTransaction) -> CameraOperationProjection:
            row = (
                transaction._execute(
                    sa.select(camera_operation_current).where(
                        camera_operation_current.c.organization_id == scope.organization_id,
                        camera_operation_current.c.facility_id == scope.facility_id,
                        camera_operation_current.c.agent_installation_id == installation,
                        camera_operation_current.c.camera_id == camera,
                    )
                )
                .mappings()
                .one_or_none()
            )
            if row is None:
                raise RepositoryNotFoundError("The requested repository resource was not found.")
            return self._projection_from_row(transaction, row, self._aware_now())

        return self._executor.execute(
            session=session,
            scope=scope,
            action=HumanAction.CAMERA_OPERATION_READ,
            target=AuditTarget("camera", camera),
            payload=AuditPayload.create(
                {"camera_id": camera, "agent_installation_id": installation}
            ),
            mutation=mutation,
        )

    def list_gaps(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: FacilityScope,
        agent_installation_id: str,
        camera_id: str,
        limit: int = 100,
    ) -> tuple[CoverageGapRecord, ...]:
        camera = require_identity(camera_id, IdentityKind.CAMERA)
        installation = require_identity(agent_installation_id, IdentityKind.AGENT_INSTALLATION)
        if type(limit) is not int or not 1 <= limit <= 200:
            raise CameraOperationError("camera coverage gap list limit is invalid")

        def mutation(transaction: CloudRepositoryTransaction) -> tuple[CoverageGapRecord, ...]:
            rows = transaction._execute(
                sa.select(camera_coverage_gaps)
                .where(
                    camera_coverage_gaps.c.organization_id == scope.organization_id,
                    camera_coverage_gaps.c.facility_id == scope.facility_id,
                    camera_coverage_gaps.c.agent_installation_id == installation,
                    camera_coverage_gaps.c.camera_id == camera,
                )
                .order_by(camera_coverage_gaps.c.started_at.desc())
                .limit(limit)
            ).mappings()
            return tuple(self._gap_from_row(row, duplicate=False) for row in rows)

        return self._executor.execute(
            session=session,
            scope=scope,
            action=HumanAction.CAMERA_OPERATION_READ,
            target=AuditTarget("camera", camera),
            payload=AuditPayload.create(
                {"camera_id": camera, "agent_installation_id": installation}
            ),
            mutation=mutation,
        )

    @staticmethod
    def _installation_row(
        transaction: CloudRepositoryTransaction,
        scope: AgentInstallationScope,
        *,
        lock: bool = False,
    ) -> sa.RowMapping:
        statement = sa.select(agent_installations).where(
            agent_installations.c.agent_installation_id == scope.agent_installation_id,
            agent_installations.c.organization_id == scope.organization_id,
            agent_installations.c.facility_id == scope.facility_id,
            agent_installations.c.site_agent_id == scope.site_agent_id,
            agent_installations.c.pairing_state == "PAIRED",
        )
        if lock:
            statement = statement.with_for_update()
        row = transaction._execute(statement).mappings().one_or_none()
        if row is None:
            raise CameraOperationError("camera operation installation is unavailable")
        return row

    @staticmethod
    def _camera_row(
        transaction: CloudRepositoryTransaction,
        scope: AgentInstallationScope,
        camera_id: str,
    ) -> sa.RowMapping:
        row = (
            transaction._execute(
                sa.select(cameras).where(
                    cameras.c.organization_id == scope.organization_id,
                    cameras.c.facility_id == scope.facility_id,
                    cameras.c.camera_id == camera_id,
                )
            )
            .mappings()
            .one_or_none()
        )
        if row is None:
            raise CameraOperationError("camera operation camera is unavailable")
        return row

    @staticmethod
    def _selected_bundle(
        transaction: CloudRepositoryTransaction,
        scope: AgentInstallationScope,
        observation: CameraOperationalObservation,
    ) -> LiveShadowConfigurationBundle:
        row = (
            transaction._execute(
                sa.select(live_shadow_configuration_bundles)
                .join(
                    live_shadow_configuration_current_selections,
                    live_shadow_configuration_current_selections.c.selected_configuration_bundle_id
                    == live_shadow_configuration_bundles.c.configuration_bundle_id,
                )
                .where(
                    live_shadow_configuration_current_selections.c.organization_id
                    == scope.organization_id,
                    live_shadow_configuration_current_selections.c.facility_id == scope.facility_id,
                    live_shadow_configuration_current_selections.c.site_agent_id
                    == scope.site_agent_id,
                    live_shadow_configuration_current_selections.c.agent_installation_id
                    == scope.agent_installation_id,
                )
                .with_for_update()
            )
            .mappings()
            .one_or_none()
        )
        if row is None:
            raise CameraOperationError("camera operation configuration is unavailable")
        try:
            bundle = LiveShadowConfigurationBundle.model_validate(row["bundle_document"])
        except ValueError as exc:
            raise CameraOperationError("camera operation configuration is unavailable") from exc
        if (
            bundle.configuration_bundle_id != observation.configuration_bundle_id
            or bundle.content_digest != observation.configuration_content_digest
            or bundle.semantic_configuration.scope != observation.scope
            or bundle.desired_state != observation.requested_state
        ):
            raise CameraOperationError("camera operation configuration is unavailable")
        return bundle

    def _projection_from_row(
        self,
        transaction: CloudRepositoryTransaction,
        row: sa.RowMapping,
        evaluated_at: datetime,
    ) -> CameraOperationProjection:
        scope = CameraScope(
            organization_id=str(row["organization_id"]),
            facility_id=str(row["facility_id"]),
            site_agent_id=str(row["site_agent_id"]),
            agent_installation_id=str(row["agent_installation_id"]),
            camera_id=str(row["camera_id"]),
        )
        observation = CameraOperationalObservation(
            scope=scope,
            configuration_bundle_id=str(row["configuration_bundle_id"]),
            configuration_content_digest=str(row["configuration_content_digest"]),
            requested_state=DesiredLiveState(str(row["requested_state"])),
            acknowledged_state=(
                None
                if row["acknowledged_state"] is None
                else DesiredLiveState(str(row["acknowledged_state"]))
            ),
            observed_state=CameraObservedState(str(row["observed_state"])),
            observed_at=require_utc_datetime(row["last_observed_at"]),
            stream_session_id=None
            if row["stream_session_id"] is None
            else str(row["stream_session_id"]),
        )
        open_row = (
            transaction._execute(
                sa.select(camera_coverage_gaps)
                .where(
                    camera_coverage_gaps.c.camera_id == scope.camera_id,
                    camera_coverage_gaps.c.ended_at.is_(None),
                )
                .order_by(camera_coverage_gaps.c.started_at.desc())
                .limit(1)
            )
            .mappings()
            .one_or_none()
        )
        return CameraOperationProjection(
            observation=observation,
            location_profile=LocationProfileReference(
                location_profile_id=str(row["location_profile_id"]),
                camera_id=scope.camera_id,
                version=int(row["location_profile_version"]),
                content_hash=str(row["location_profile_content_digest"]),
                frame_space=self._profile_frame_space(transaction, row),
            ),
            received_at=require_utc_datetime(row["last_received_at"]),
            freshness=self._freshness(require_utc_datetime(row["last_received_at"]), evaluated_at),
            error_code=None if row["error_code"] is None else str(row["error_code"]),
            clock_safety=ClockSafetyCondition(str(row["clock_safety"])),
            open_gap=None if open_row is None else self._gap_from_row(open_row, duplicate=False),
        )

    @staticmethod
    def _profile_frame_space(
        transaction: CloudRepositoryTransaction, row: sa.RowMapping
    ) -> FrameSpace:
        bundle = transaction._execute(
            sa.select(live_shadow_configuration_bundles.c.bundle_document).where(
                live_shadow_configuration_bundles.c.configuration_bundle_id
                == row["configuration_bundle_id"]
            )
        ).scalar_one_or_none()
        if bundle is None:
            raise CameraOperationError("camera operation configuration is unavailable")
        try:
            return LiveShadowConfigurationBundle.model_validate(
                bundle
            ).semantic_configuration.frame_space
        except ValueError as exc:
            raise CameraOperationError("camera operation configuration is unavailable") from exc

    @staticmethod
    def _gap_from_row(row: sa.RowMapping, *, duplicate: bool) -> CoverageGapRecord:
        gap = CoverageGap(
            scope=CameraScope(
                organization_id=str(row["organization_id"]),
                facility_id=str(row["facility_id"]),
                site_agent_id=str(row["site_agent_id"]),
                agent_installation_id=str(row["agent_installation_id"]),
                camera_id=str(row["camera_id"]),
            ),
            prior_stream_session_id=(
                None
                if row["prior_stream_session_id"] is None
                else str(row["prior_stream_session_id"])
            ),
            started_at=require_utc_datetime(row["started_at"]),
            ended_at=None if row["ended_at"] is None else require_utc_datetime(row["ended_at"]),
            reason=CoverageGapReason(str(row["reason"])),
        )
        return CoverageGapRecord(str(row["gap_operation_id"]), gap, duplicate=duplicate)

    def _freshness(self, received_at: datetime, evaluated_at: datetime) -> ReportFreshness:
        age = evaluated_at - received_at
        if age >= self._policy.offline_after:
            return "OFFLINE"
        if age >= self._policy.stale_after:
            return "STALE"
        return "CURRENT"

    def _aware_now(self) -> datetime:
        return require_utc_datetime(self._now())


__all__ = [
    "CameraOperationError",
    "CameraOperationIngestResult",
    "CameraOperationProjection",
    "CameraOperationProjectionPolicy",
    "CameraOperationProjectionService",
    "CoverageGapRecord",
]
