"""Immutable, camera-scoped location-profile revisions for the live slice."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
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
    camera_location_profiles,
    camera_setup_operations,
    cameras,
    evidence_manifests,
)
from warehouse_vpc.contracts.canonical import JsonValue, canonical_sha256
from warehouse_vpc.contracts.identity import IdentityKind, require_identity
from warehouse_vpc.contracts.live import (
    FrameSpace,
    LocationProfileContent,
    LocationProfileReference,
    SetupSnapshotRequest,
    SetupSnapshotResult,
    SourceTestResult,
)
from warehouse_vpc.contracts.scope import FacilityScope
from warehouse_vpc.contracts.timestamps import require_utc_datetime
from warehouse_vpc.zones.model import OccupancyRule, Zone


class LocationProfileError(RuntimeError):
    """Safe location-profile validation failure without source/media detail."""


@dataclass(frozen=True, slots=True)
class LocationProfileRecord:
    location_profile_id: str
    version: int
    organization_id: str
    facility_id: str
    camera_id: str
    source_test_operation_id: str
    setup_snapshot_operation_id: str
    setup_snapshot_evidence_id: str
    frame_space: FrameSpace
    content_digest: str
    content: LocationProfileContent
    created_at: datetime
    created_by_user_id: str

    def reference(self) -> LocationProfileReference:
        return LocationProfileReference(
            location_profile_id=self.location_profile_id,
            camera_id=self.camera_id,
            version=self.version,
            content_hash=self.content_digest,
            frame_space=self.frame_space,
        )


def _record(row: sa.RowMapping) -> LocationProfileRecord:
    document = row["profile_document"]
    if not isinstance(document, dict):
        raise LocationProfileError("location profile record is invalid")
    try:
        content = LocationProfileContent.model_validate(document["content"])
        frame_space = FrameSpace.model_validate(document["frame_space"])
    except (KeyError, ValueError) as exc:
        raise LocationProfileError("location profile record is invalid") from exc
    return LocationProfileRecord(
        location_profile_id=str(row["location_profile_id"]),
        version=int(row["version"]),
        organization_id=str(row["organization_id"]),
        facility_id=str(row["facility_id"]),
        camera_id=str(row["camera_id"]),
        source_test_operation_id=str(row["source_test_operation_id"]),
        setup_snapshot_operation_id=str(row["setup_snapshot_operation_id"]),
        setup_snapshot_evidence_id=str(row["setup_snapshot_evidence_id"]),
        frame_space=frame_space,
        content_digest=str(row["content_digest"]),
        content=content,
        created_at=row["created_at"],
        created_by_user_id=str(row["created_by_user_id"]),
    )


class CameraLocationProfileService:
    """Create/read immutable profiles after exact tested snapshot provenance."""

    def __init__(
        self, store: CloudRepositoryStore, *, now: Callable[[], datetime] | None = None
    ) -> None:
        self._store = store
        self._executor = ProtectedActionExecutor(store)
        self._now = now or (lambda: datetime.now(UTC))

    def create(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: FacilityScope,
        camera_id: str,
        source_test_operation_id: str,
        setup_snapshot_operation_id: str,
        content: LocationProfileContent,
    ) -> LocationProfileRecord:
        camera = require_identity(camera_id, IdentityKind.CAMERA)
        source_operation = require_identity(source_test_operation_id, IdentityKind.OPERATION)
        snapshot_operation = require_identity(setup_snapshot_operation_id, IdentityKind.OPERATION)
        if type(content) is not LocationProfileContent:
            raise TypeError("content must be a LocationProfileContent")
        timestamp = self._aware_now()

        def mutation(transaction: CloudRepositoryTransaction) -> LocationProfileRecord:
            self._lock_camera(transaction, scope, camera)
            self._validate_profile_identifier(transaction, scope, camera, content)
            frame_space, evidence_id = self._validated_provenance(
                transaction,
                scope=scope,
                camera_id=camera,
                source_test_operation_id=source_operation,
                setup_snapshot_operation_id=snapshot_operation,
            )
            self._validate_geometry(content, frame_space)
            document: dict[str, object] = {
                "content": content.model_dump(mode="json"),
                "frame_space": frame_space.model_dump(mode="json"),
                "source_test_operation_id": source_operation,
                "setup_snapshot_operation_id": snapshot_operation,
                "setup_snapshot_evidence_id": evidence_id,
            }
            digest = canonical_sha256(cast(JsonValue, document))
            next_version = (
                int(
                    transaction._execute(
                        sa.select(
                            sa.func.coalesce(sa.func.max(camera_location_profiles.c.version), 0)
                        ).where(
                            camera_location_profiles.c.organization_id == scope.organization_id,
                            camera_location_profiles.c.facility_id == scope.facility_id,
                            camera_location_profiles.c.camera_id == camera,
                        )
                    ).scalar_one()
                )
                + 1
            )
            row = (
                transaction._execute(
                    sa.insert(camera_location_profiles)
                    .values(
                        location_profile_id=content.location_profile_id,
                        version=next_version,
                        organization_id=scope.organization_id,
                        facility_id=scope.facility_id,
                        camera_id=camera,
                        source_test_operation_id=source_operation,
                        setup_snapshot_operation_id=snapshot_operation,
                        setup_snapshot_evidence_id=evidence_id,
                        frame_width=frame_space.width,
                        frame_height=frame_space.height,
                        content_digest=digest,
                        profile_document=document,
                        created_by_user_id=session.user_id,
                        created_at=timestamp,
                    )
                    .returning(camera_location_profiles)
                )
                .mappings()
                .one()
            )
            return _record(row)

        try:
            return self._executor.execute(
                session=session,
                scope=scope,
                action=HumanAction.LOCATION_PROFILE_CREATE,
                target=AuditTarget("camera", camera),
                payload=AuditPayload.create({"camera_id": camera}),
                mutation=mutation,
            )
        except RepositoryConflictError as exc:
            raise LocationProfileError("location profile conflicts with existing history") from exc

    def get(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: FacilityScope,
        camera_id: str,
        location_profile_id: str,
        version: int,
    ) -> LocationProfileRecord:
        camera = require_identity(camera_id, IdentityKind.CAMERA)
        if (
            type(location_profile_id) is not str
            or not 1 <= len(location_profile_id) <= 128
            or location_profile_id != location_profile_id.strip()
        ):
            raise LocationProfileError("location profile identifier is invalid")
        if type(version) is not int or version < 1:
            raise LocationProfileError("location profile version is invalid")

        def mutation(transaction: CloudRepositoryTransaction) -> LocationProfileRecord:
            row = self._profile_row(transaction, scope, camera, location_profile_id, version)
            return _record(row)

        return self._executor.execute(
            session=session,
            scope=scope,
            action=HumanAction.LOCATION_PROFILE_READ,
            target=AuditTarget("camera", camera),
            payload=AuditPayload.create({"camera_id": camera}),
            mutation=mutation,
        )

    def list_for_camera(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: FacilityScope,
        camera_id: str,
        limit: int = 100,
    ) -> tuple[LocationProfileRecord, ...]:
        camera = require_identity(camera_id, IdentityKind.CAMERA)
        if type(limit) is not int or not 1 <= limit <= 200:
            raise LocationProfileError("location profile list limit is invalid")

        def mutation(transaction: CloudRepositoryTransaction) -> tuple[LocationProfileRecord, ...]:
            rows = transaction._execute(
                sa.select(camera_location_profiles)
                .where(
                    camera_location_profiles.c.organization_id == scope.organization_id,
                    camera_location_profiles.c.facility_id == scope.facility_id,
                    camera_location_profiles.c.camera_id == camera,
                )
                .order_by(camera_location_profiles.c.version.desc())
                .limit(limit)
            ).mappings()
            return tuple(_record(row) for row in rows)

        return self._executor.execute(
            session=session,
            scope=scope,
            action=HumanAction.LOCATION_PROFILE_READ,
            target=AuditTarget("camera", camera),
            payload=AuditPayload.create({"camera_id": camera}),
            mutation=mutation,
        )

    def _validated_provenance(
        self,
        transaction: CloudRepositoryTransaction,
        *,
        scope: FacilityScope,
        camera_id: str,
        source_test_operation_id: str,
        setup_snapshot_operation_id: str,
    ) -> tuple[FrameSpace, str]:
        source = self._setup_operation_row(transaction, scope, camera_id, source_test_operation_id)
        snapshot = self._setup_operation_row(
            transaction, scope, camera_id, setup_snapshot_operation_id
        )
        try:
            source_result = SourceTestResult.model_validate(source["result_document"])
            snapshot_request = SetupSnapshotRequest.model_validate(snapshot["request_document"])
            snapshot_result = SetupSnapshotResult.model_validate(snapshot["result_document"])
        except ValueError as exc:
            raise LocationProfileError("setup provenance is invalid") from exc
        if (
            source["request_kind"] != "source_test"
            or source["status"] != "SUCCEEDED"
            or source_result.facts is None
            or snapshot["request_kind"] != "setup_snapshot"
            or snapshot["status"] != "SUCCEEDED"
            or snapshot_request.successful_source_test_operation_id != source_test_operation_id
            or snapshot_request.expected_frame_space != source_result.facts.frame_space
            or snapshot_result.evidence_id is None
        ):
            raise LocationProfileError(
                "a matching successful source test and verified snapshot are required"
            )
        evidence = transaction._execute(
            sa.select(evidence_manifests.c.evidence_id).where(
                evidence_manifests.c.organization_id == scope.organization_id,
                evidence_manifests.c.facility_id == scope.facility_id,
                evidence_manifests.c.camera_id == camera_id,
                evidence_manifests.c.evidence_id == snapshot_result.evidence_id,
                evidence_manifests.c.setup_operation_id == setup_snapshot_operation_id,
                evidence_manifests.c.object_kind == EvidenceObjectKind.SETUP_SNAPSHOT.value,
                evidence_manifests.c.verification_state == EvidenceVerificationState.VERIFIED.value,
            )
        ).scalar_one_or_none()
        if evidence is None:
            raise LocationProfileError("setup snapshot evidence is not verified")
        return source_result.facts.frame_space, str(evidence)

    def _validate_geometry(self, content: LocationProfileContent, frame_space: FrameSpace) -> None:
        for zone in content.zones:
            points = tuple((point.x, point.y) for point in zone.polygon)
            if any(
                point.x < 0
                or point.y < 0
                or point.x > frame_space.width
                or point.y > frame_space.height
                for point in zone.polygon
            ):
                raise LocationProfileError("location profile geometry is outside the tested frame")
            try:
                Zone(
                    zone_id=zone.zone_id,
                    name=zone.name,
                    purpose=zone.purpose,
                    polygon=points,
                    occupancy_rule=OccupancyRule.BOTTOM_CENTER,
                )
            except ValueError as exc:
                raise LocationProfileError("location profile geometry is invalid") from exc

    def _lock_camera(
        self, transaction: CloudRepositoryTransaction, scope: FacilityScope, camera_id: str
    ) -> None:
        found = transaction._execute(
            sa.select(cameras.c.camera_id)
            .where(
                cameras.c.organization_id == scope.organization_id,
                cameras.c.facility_id == scope.facility_id,
                cameras.c.camera_id == camera_id,
            )
            .with_for_update()
        ).scalar_one_or_none()
        if found is None:
            raise RepositoryNotFoundError("The requested repository resource was not found.")

    def _setup_operation_row(
        self,
        transaction: CloudRepositoryTransaction,
        scope: FacilityScope,
        camera_id: str,
        operation_id: str,
    ) -> sa.RowMapping:
        row = (
            transaction._execute(
                sa.select(camera_setup_operations).where(
                    camera_setup_operations.c.organization_id == scope.organization_id,
                    camera_setup_operations.c.facility_id == scope.facility_id,
                    camera_setup_operations.c.camera_id == camera_id,
                    camera_setup_operations.c.operation_id == operation_id,
                )
            )
            .mappings()
            .one_or_none()
        )
        if row is None:
            raise LocationProfileError("setup provenance is unavailable")
        return row

    def _profile_row(
        self,
        transaction: CloudRepositoryTransaction,
        scope: FacilityScope,
        camera_id: str,
        location_profile_id: str,
        version: int,
    ) -> sa.RowMapping:
        row = (
            transaction._execute(
                sa.select(camera_location_profiles).where(
                    camera_location_profiles.c.organization_id == scope.organization_id,
                    camera_location_profiles.c.facility_id == scope.facility_id,
                    camera_location_profiles.c.camera_id == camera_id,
                    camera_location_profiles.c.location_profile_id == location_profile_id,
                    camera_location_profiles.c.version == version,
                )
            )
            .mappings()
            .one_or_none()
        )
        if row is None:
            raise RepositoryNotFoundError("The requested repository resource was not found.")
        return row

    def _validate_profile_identifier(
        self,
        transaction: CloudRepositoryTransaction,
        scope: FacilityScope,
        camera_id: str,
        content: LocationProfileContent,
    ) -> None:
        """Keep a profile identity stable while its immutable revisions advance."""

        established_id = transaction._execute(
            sa.select(camera_location_profiles.c.location_profile_id)
            .where(
                camera_location_profiles.c.organization_id == scope.organization_id,
                camera_location_profiles.c.facility_id == scope.facility_id,
                camera_location_profiles.c.camera_id == camera_id,
            )
            .order_by(camera_location_profiles.c.version.asc())
            .limit(1)
        ).scalar_one_or_none()
        if established_id is not None and established_id != content.location_profile_id:
            raise LocationProfileError("location profile identity cannot change across revisions")

    def _aware_now(self) -> datetime:
        return require_utc_datetime(self._now())


__all__ = [
    "CameraLocationProfileService",
    "LocationProfileError",
    "LocationProfileRecord",
]
