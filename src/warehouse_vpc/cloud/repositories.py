"""Tenant-scoped PostgreSQL repositories for the Phase 1 cloud domain."""

from __future__ import annotations

import unicodedata
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from types import TracebackType
from typing import TYPE_CHECKING, Any, Self
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import sqlalchemy as sa
from pydantic import ValidationError
from sqlalchemy.engine import Connection, CursorResult, Engine, RowMapping
from sqlalchemy.exc import DBAPIError, IntegrityError

from warehouse_vpc.cloud.database import (
    CloudDatabaseConfig,
    CloudDatabaseUnavailable,
    acquire_connection,
    create_cloud_engine,
)
from warehouse_vpc.cloud.schema import (
    agent_installations,
    cameras,
    facilities,
    facility_role_assignments,
    organization_memberships,
    organization_role_assignments,
    organizations,
    site_agents,
    users,
)
from warehouse_vpc.contracts.identity import IdentityKind, new_identity, require_identity
from warehouse_vpc.contracts.scope import FacilityScope, OrganizationScope

if TYPE_CHECKING:
    from warehouse_vpc.cloud.audit import AuditRepository
    from warehouse_vpc.cloud.evidence import EvidenceManifestRepository

DEFAULT_LIST_LIMIT = 100
MAX_LIST_LIMIT = 200
_DISPLAY_NAME_MAX_LENGTH = 200
_TIME_ZONE_MAX_LENGTH = 255
_NOT_FOUND_MESSAGE = "The requested repository resource was not found."
_CONFLICT_MESSAGE = "The repository operation conflicts with existing state."
_PERSISTENCE_MESSAGE = "The repository operation could not be completed."

type RepositoryScope = OrganizationScope | FacilityScope


def _new_identity(kind: IdentityKind) -> str:
    """Generate an opaque key through one patchable, non-public test seam."""

    return new_identity(kind)


class RepositoryError(RuntimeError):
    """Base class for bounded repository failures without database details."""


class RepositoryNotFoundError(RepositoryError):
    """A missing and an out-of-scope resource intentionally share this failure."""


class RepositoryConflictError(RepositoryError):
    """A uniqueness, ownership, or other integrity invariant rejected a write."""


class RepositoryPersistenceError(RepositoryError):
    """A database operation failed without exposing statement or connection details."""


class RepositoryScopeError(RepositoryError):
    """A repository operation was attempted without its required complete scope."""


class CameraStatus(StrEnum):
    REGISTERED = "REGISTERED"
    PAUSED = "PAUSED"
    RETIRED = "RETIRED"


class InstallationPairingState(StrEnum):
    UNPAIRED = "UNPAIRED"
    PAIRING_PENDING = "PAIRING_PENDING"
    PAIRED = "PAIRED"
    EXPIRED = "EXPIRED"
    REVOKED = "REVOKED"
    ROTATION_REQUIRED = "ROTATION_REQUIRED"


@dataclass(frozen=True, slots=True)
class OrganizationRecord:
    organization_id: str
    display_name: str
    created_at: datetime
    updated_at: datetime
    schema_version: int


@dataclass(frozen=True, slots=True)
class FacilityRecord:
    facility_id: str
    organization_id: str
    display_name: str
    time_zone: str
    created_at: datetime
    updated_at: datetime
    schema_version: int


@dataclass(frozen=True, slots=True)
class ActiveHumanMembershipRecord:
    """One active organization membership and its current bounded authority.

    This deliberately supports only discovery of the caller's own active
    organizations and explicitly assigned facilities.  It is not a general
    cross-tenant repository query: all rows are anchored to one validated
    internal user identity and active membership state.
    """

    organization_id: str
    organization_display_name: str
    is_organization_administrator: bool
    facility_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class CameraRecord:
    camera_id: str
    organization_id: str
    facility_id: str
    display_name: str
    time_zone: str
    frame_width: int | None
    frame_height: int | None
    status: CameraStatus
    created_at: datetime
    updated_at: datetime
    schema_version: int


@dataclass(frozen=True, slots=True)
class SiteAgentRecord:
    site_agent_id: str
    organization_id: str
    facility_id: str
    display_name: str
    created_at: datetime
    updated_at: datetime
    schema_version: int


@dataclass(frozen=True, slots=True)
class AgentInstallationRecord:
    agent_installation_id: str
    organization_id: str
    facility_id: str
    site_agent_id: str
    pairing_state: InstallationPairingState
    created_at: datetime
    updated_at: datetime
    schema_version: int


def _normalize_display_name(value: str) -> str:
    if not isinstance(value, str):
        raise TypeError("display name must be a string")
    normalized = unicodedata.normalize("NFC", value)
    if any(
        unicodedata.category(character).startswith("C")
        or unicodedata.category(character) in {"Zl", "Zp"}
        for character in normalized
    ):
        raise ValueError("display name must not contain control or format characters")
    normalized = normalized.strip()
    if not normalized or len(normalized) > _DISPLAY_NAME_MAX_LENGTH:
        raise ValueError("display name must contain between 1 and 200 characters")
    return normalized


def _validate_time_zone(value: str) -> str:
    if not isinstance(value, str):
        raise TypeError("time zone must be a string")
    if not value or value != value.strip() or len(value) > _TIME_ZONE_MAX_LENGTH:
        raise ValueError("time zone must be a bounded IANA time-zone name")
    try:
        zone = ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError):
        raise ValueError("time zone must be a recognized IANA time-zone name") from None
    if zone.key != value:
        raise ValueError("time zone must be a recognized IANA time-zone name")
    return value


def _validate_dimensions(
    frame_width: int | None,
    frame_height: int | None,
) -> tuple[int | None, int | None]:
    if (frame_width is None) is not (frame_height is None):
        raise ValueError("camera frame width and height must be supplied together")
    if frame_width is None:
        return None, None
    if (
        type(frame_width) is not int
        or type(frame_height) is not int
        or not 1 <= frame_width <= 16_384
        or not 1 <= frame_height <= 16_384
    ):
        raise ValueError("camera frame dimensions must be integers from 1 to 16384")
    return frame_width, frame_height


def _validate_limit(limit: int) -> int:
    if type(limit) is not int or not 1 <= limit <= MAX_LIST_LIMIT:
        raise ValueError(f"repository list limit must be an integer from 1 to {MAX_LIST_LIMIT}")
    return limit


def _validate_scope(scope: RepositoryScope) -> RepositoryScope:
    try:
        if type(scope) is OrganizationScope:
            return OrganizationScope.model_validate(scope.model_dump(mode="python"))
        if type(scope) is FacilityScope:
            return FacilityScope.model_validate(scope.model_dump(mode="python"))
    except ValidationError:
        raise RepositoryScopeError("Repository scope is invalid.") from None
    raise RepositoryScopeError("An organization or facility repository scope is required.")


def _organization_record(row: RowMapping) -> OrganizationRecord:
    return OrganizationRecord(
        organization_id=str(row["organization_id"]),
        display_name=str(row["display_name"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        schema_version=int(row["schema_version"]),
    )


def _facility_record(row: RowMapping) -> FacilityRecord:
    return FacilityRecord(
        facility_id=str(row["facility_id"]),
        organization_id=str(row["organization_id"]),
        display_name=str(row["display_name"]),
        time_zone=str(row["time_zone"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        schema_version=int(row["schema_version"]),
    )


def _camera_record(row: RowMapping) -> CameraRecord:
    return CameraRecord(
        camera_id=str(row["camera_id"]),
        organization_id=str(row["organization_id"]),
        facility_id=str(row["facility_id"]),
        display_name=str(row["display_name"]),
        time_zone=str(row["time_zone"]),
        frame_width=row["frame_width"],
        frame_height=row["frame_height"],
        status=CameraStatus(row["status"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        schema_version=int(row["schema_version"]),
    )


def _site_agent_record(row: RowMapping) -> SiteAgentRecord:
    return SiteAgentRecord(
        site_agent_id=str(row["site_agent_id"]),
        organization_id=str(row["organization_id"]),
        facility_id=str(row["facility_id"]),
        display_name=str(row["display_name"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        schema_version=int(row["schema_version"]),
    )


def _installation_record(row: RowMapping) -> AgentInstallationRecord:
    return AgentInstallationRecord(
        agent_installation_id=str(row["agent_installation_id"]),
        organization_id=str(row["organization_id"]),
        facility_id=str(row["facility_id"]),
        site_agent_id=str(row["site_agent_id"]),
        pairing_state=InstallationPairingState(row["pairing_state"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        schema_version=int(row["schema_version"]),
    )


class _ScopedRepository:
    __slots__ = ("_transaction",)

    def __init__(self, transaction: CloudRepositoryTransaction) -> None:
        self._transaction = transaction

    @property
    def _scope(self) -> RepositoryScope:
        return self._transaction.scope

    def _execute(self, statement: sa.Executable) -> CursorResult[Any]:
        return self._transaction._execute(statement)

    def _facility_scope(self) -> FacilityScope:
        if type(self._scope) is not FacilityScope:
            raise RepositoryScopeError("A facility repository scope is required.")
        return self._scope

    def _organization_scope(self) -> OrganizationScope:
        if type(self._scope) is not OrganizationScope:
            raise RepositoryScopeError("An organization repository scope is required.")
        return self._scope


class OrganizationRepository(_ScopedRepository):
    """Access exactly the organization named by the transaction scope."""

    def create(self, display_name: str) -> OrganizationRecord:
        scope = self._organization_scope()
        statement = (
            sa.insert(organizations)
            .values(
                organization_id=scope.organization_id,
                display_name=_normalize_display_name(display_name),
            )
            .returning(organizations)
        )
        return _organization_record(self._execute(statement).mappings().one())

    def get(self) -> OrganizationRecord:
        statement = sa.select(organizations).where(
            organizations.c.organization_id == self._scope.organization_id
        )
        row = self._execute(statement).mappings().one_or_none()
        if row is None:
            raise RepositoryNotFoundError(_NOT_FOUND_MESSAGE)
        return _organization_record(row)

    def rename(self, display_name: str) -> OrganizationRecord:
        scope = self._organization_scope()
        statement = (
            sa.update(organizations)
            .where(organizations.c.organization_id == scope.organization_id)
            .values(
                display_name=_normalize_display_name(display_name),
                updated_at=sa.func.clock_timestamp(),
            )
            .returning(organizations)
        )
        row = self._execute(statement).mappings().one_or_none()
        if row is None:
            raise RepositoryNotFoundError(_NOT_FOUND_MESSAGE)
        return _organization_record(row)


class FacilityRepository(_ScopedRepository):
    """Create under an organization or access one exact facility."""

    def create(
        self,
        display_name: str,
        time_zone: str,
        *,
        facility_id: str | None = None,
    ) -> FacilityRecord:
        scope = self._organization_scope()
        resolved_facility_id = (
            _new_identity(IdentityKind.FACILITY)
            if facility_id is None
            else require_identity(facility_id, IdentityKind.FACILITY)
        )
        statement = (
            sa.insert(facilities)
            .values(
                facility_id=resolved_facility_id,
                organization_id=scope.organization_id,
                display_name=_normalize_display_name(display_name),
                time_zone=_validate_time_zone(time_zone),
            )
            .returning(facilities)
        )
        return _facility_record(self._execute(statement).mappings().one())

    def get(self) -> FacilityRecord:
        scope = self._facility_scope()
        statement = sa.select(facilities).where(
            facilities.c.organization_id == scope.organization_id,
            facilities.c.facility_id == scope.facility_id,
        )
        row = self._execute(statement).mappings().one_or_none()
        if row is None:
            raise RepositoryNotFoundError(_NOT_FOUND_MESSAGE)
        return _facility_record(row)

    def list(
        self,
        *,
        limit: int = DEFAULT_LIST_LIMIT,
        after_facility_id: str | None = None,
    ) -> tuple[FacilityRecord, ...]:
        scope = self._organization_scope()
        statement = (
            sa.select(facilities)
            .where(facilities.c.organization_id == scope.organization_id)
            .order_by(facilities.c.facility_id)
            .limit(_validate_limit(limit))
        )
        if after_facility_id is not None:
            cursor = require_identity(after_facility_id, IdentityKind.FACILITY)
            statement = statement.where(facilities.c.facility_id > cursor)
        rows = self._execute(statement).mappings()
        return tuple(_facility_record(row) for row in rows)

    def update(self, *, display_name: str, time_zone: str) -> FacilityRecord:
        scope = self._facility_scope()
        statement = (
            sa.update(facilities)
            .where(
                facilities.c.organization_id == scope.organization_id,
                facilities.c.facility_id == scope.facility_id,
            )
            .values(
                display_name=_normalize_display_name(display_name),
                time_zone=_validate_time_zone(time_zone),
                updated_at=sa.func.clock_timestamp(),
            )
            .returning(facilities)
        )
        row = self._execute(statement).mappings().one_or_none()
        if row is None:
            raise RepositoryNotFoundError(_NOT_FOUND_MESSAGE)
        return _facility_record(row)


class CameraRepository(_ScopedRepository):
    """Manage cameras only inside one complete facility scope."""

    def create(
        self,
        display_name: str,
        time_zone: str,
        *,
        camera_id: str | None = None,
        frame_width: int | None = None,
        frame_height: int | None = None,
    ) -> CameraRecord:
        scope = self._facility_scope()
        width, height = _validate_dimensions(frame_width, frame_height)
        identifier = (
            _new_identity(IdentityKind.CAMERA)
            if camera_id is None
            else require_identity(camera_id, IdentityKind.CAMERA)
        )
        statement = (
            sa.insert(cameras)
            .values(
                camera_id=identifier,
                organization_id=scope.organization_id,
                facility_id=scope.facility_id,
                display_name=_normalize_display_name(display_name),
                time_zone=_validate_time_zone(time_zone),
                frame_width=width,
                frame_height=height,
            )
            .returning(cameras)
        )
        return _camera_record(self._execute(statement).mappings().one())

    def get(self, camera_id: str) -> CameraRecord:
        scope = self._facility_scope()
        validated_id = require_identity(camera_id, IdentityKind.CAMERA)
        statement = sa.select(cameras).where(
            cameras.c.organization_id == scope.organization_id,
            cameras.c.facility_id == scope.facility_id,
            cameras.c.camera_id == validated_id,
        )
        row = self._execute(statement).mappings().one_or_none()
        if row is None:
            raise RepositoryNotFoundError(_NOT_FOUND_MESSAGE)
        return _camera_record(row)

    def list(
        self,
        *,
        limit: int = DEFAULT_LIST_LIMIT,
        after_camera_id: str | None = None,
    ) -> tuple[CameraRecord, ...]:
        scope = self._facility_scope()
        statement = (
            sa.select(cameras)
            .where(
                cameras.c.organization_id == scope.organization_id,
                cameras.c.facility_id == scope.facility_id,
            )
            .order_by(cameras.c.camera_id)
            .limit(_validate_limit(limit))
        )
        if after_camera_id is not None:
            cursor = require_identity(after_camera_id, IdentityKind.CAMERA)
            statement = statement.where(cameras.c.camera_id > cursor)
        rows = self._execute(statement).mappings()
        return tuple(_camera_record(row) for row in rows)

    def update(
        self,
        camera_id: str,
        *,
        display_name: str,
        time_zone: str,
        frame_width: int | None,
        frame_height: int | None,
    ) -> CameraRecord:
        scope = self._facility_scope()
        validated_id = require_identity(camera_id, IdentityKind.CAMERA)
        width, height = _validate_dimensions(frame_width, frame_height)
        statement = (
            sa.update(cameras)
            .where(
                cameras.c.organization_id == scope.organization_id,
                cameras.c.facility_id == scope.facility_id,
                cameras.c.camera_id == validated_id,
            )
            .values(
                display_name=_normalize_display_name(display_name),
                time_zone=_validate_time_zone(time_zone),
                frame_width=width,
                frame_height=height,
                updated_at=sa.func.clock_timestamp(),
            )
            .returning(cameras)
        )
        row = self._execute(statement).mappings().one_or_none()
        if row is None:
            raise RepositoryNotFoundError(_NOT_FOUND_MESSAGE)
        return _camera_record(row)

    def set_status(self, camera_id: str, status: CameraStatus) -> CameraRecord:
        scope = self._facility_scope()
        validated_id = require_identity(camera_id, IdentityKind.CAMERA)
        if type(status) is not CameraStatus:
            raise TypeError("camera status must be a CameraStatus")
        statement = (
            sa.update(cameras)
            .where(
                cameras.c.organization_id == scope.organization_id,
                cameras.c.facility_id == scope.facility_id,
                cameras.c.camera_id == validated_id,
            )
            .values(status=status.value, updated_at=sa.func.clock_timestamp())
            .returning(cameras)
        )
        row = self._execute(statement).mappings().one_or_none()
        if row is None:
            raise RepositoryNotFoundError(_NOT_FOUND_MESSAGE)
        return _camera_record(row)


class SiteAgentRepository(_ScopedRepository):
    """Manage logical site agents only inside one complete facility scope."""

    def create(self, display_name: str, *, site_agent_id: str | None = None) -> SiteAgentRecord:
        scope = self._facility_scope()
        identifier = (
            _new_identity(IdentityKind.SITE_AGENT)
            if site_agent_id is None
            else require_identity(site_agent_id, IdentityKind.SITE_AGENT)
        )
        statement = (
            sa.insert(site_agents)
            .values(
                site_agent_id=identifier,
                organization_id=scope.organization_id,
                facility_id=scope.facility_id,
                display_name=_normalize_display_name(display_name),
            )
            .returning(site_agents)
        )
        return _site_agent_record(self._execute(statement).mappings().one())

    def get(self, site_agent_id: str) -> SiteAgentRecord:
        scope = self._facility_scope()
        validated_id = require_identity(site_agent_id, IdentityKind.SITE_AGENT)
        statement = sa.select(site_agents).where(
            site_agents.c.organization_id == scope.organization_id,
            site_agents.c.facility_id == scope.facility_id,
            site_agents.c.site_agent_id == validated_id,
        )
        row = self._execute(statement).mappings().one_or_none()
        if row is None:
            raise RepositoryNotFoundError(_NOT_FOUND_MESSAGE)
        return _site_agent_record(row)

    def list(
        self,
        *,
        limit: int = DEFAULT_LIST_LIMIT,
        after_site_agent_id: str | None = None,
    ) -> tuple[SiteAgentRecord, ...]:
        scope = self._facility_scope()
        statement = (
            sa.select(site_agents)
            .where(
                site_agents.c.organization_id == scope.organization_id,
                site_agents.c.facility_id == scope.facility_id,
            )
            .order_by(site_agents.c.site_agent_id)
            .limit(_validate_limit(limit))
        )
        if after_site_agent_id is not None:
            cursor = require_identity(after_site_agent_id, IdentityKind.SITE_AGENT)
            statement = statement.where(site_agents.c.site_agent_id > cursor)
        rows = self._execute(statement).mappings()
        return tuple(_site_agent_record(row) for row in rows)

    def rename(self, site_agent_id: str, display_name: str) -> SiteAgentRecord:
        scope = self._facility_scope()
        validated_id = require_identity(site_agent_id, IdentityKind.SITE_AGENT)
        statement = (
            sa.update(site_agents)
            .where(
                site_agents.c.organization_id == scope.organization_id,
                site_agents.c.facility_id == scope.facility_id,
                site_agents.c.site_agent_id == validated_id,
            )
            .values(
                display_name=_normalize_display_name(display_name),
                updated_at=sa.func.clock_timestamp(),
            )
            .returning(site_agents)
        )
        row = self._execute(statement).mappings().one_or_none()
        if row is None:
            raise RepositoryNotFoundError(_NOT_FOUND_MESSAGE)
        return _site_agent_record(row)


class AgentInstallationRepository(_ScopedRepository):
    """Read paired installations without owning pairing lifecycle transitions."""

    def get(self, agent_installation_id: str) -> AgentInstallationRecord:
        scope = self._facility_scope()
        validated_id = require_identity(agent_installation_id, IdentityKind.AGENT_INSTALLATION)
        statement = sa.select(agent_installations).where(
            agent_installations.c.organization_id == scope.organization_id,
            agent_installations.c.facility_id == scope.facility_id,
            agent_installations.c.agent_installation_id == validated_id,
        )
        row = self._execute(statement).mappings().one_or_none()
        if row is None:
            raise RepositoryNotFoundError(_NOT_FOUND_MESSAGE)
        return _installation_record(row)

    def list_for_site_agent(
        self,
        site_agent_id: str,
        *,
        limit: int = DEFAULT_LIST_LIMIT,
        after_installation_id: str | None = None,
    ) -> tuple[AgentInstallationRecord, ...]:
        scope = self._facility_scope()
        validated_agent_id = require_identity(site_agent_id, IdentityKind.SITE_AGENT)
        statement = (
            sa.select(agent_installations)
            .where(
                agent_installations.c.organization_id == scope.organization_id,
                agent_installations.c.facility_id == scope.facility_id,
                agent_installations.c.site_agent_id == validated_agent_id,
            )
            .order_by(agent_installations.c.agent_installation_id)
            .limit(_validate_limit(limit))
        )
        if after_installation_id is not None:
            cursor = require_identity(after_installation_id, IdentityKind.AGENT_INSTALLATION)
            statement = statement.where(agent_installations.c.agent_installation_id > cursor)
        rows = self._execute(statement).mappings()
        return tuple(_installation_record(row) for row in rows)


class CloudRepositoryTransaction:
    """A short-lived scoped unit of work without a raw connection escape."""

    __slots__ = ("__connection", "__failure", "__open", "scope")

    def __init__(self, connection: Connection, scope: RepositoryScope) -> None:
        self.__connection: Connection | None = connection
        self.__failure: RepositoryError | None = None
        self.__open = True
        self.scope = _validate_scope(scope)

    def _active_connection(self) -> Connection:
        if not self.__open:
            raise RepositoryPersistenceError("Repository transaction is closed.")
        if self.__connection is None:
            raise RepositoryPersistenceError("Repository transaction is closed.")
        return self.__connection

    def _execute(self, statement: sa.Executable) -> CursorResult[Any]:
        if self.__failure is not None:
            raise RepositoryPersistenceError(
                "Repository transaction cannot continue after a failed operation."
            )
        connection = self._active_connection()
        failure: RepositoryError
        try:
            return connection.execute(statement)
        except IntegrityError:
            failure = RepositoryConflictError(_CONFLICT_MESSAGE)
        except (DBAPIError, sa.exc.SQLAlchemyError):
            failure = RepositoryPersistenceError(_PERSISTENCE_MESSAGE)
        self.__failure = failure
        raise failure from None

    def _ensure_committable(self) -> None:
        if self.__failure is None:
            return
        raise type(self.__failure)(str(self.__failure))

    def _validate_database_scope(self) -> None:
        """Prove a facility coordinate exists before exposing any repository."""

        if type(self.scope) is not FacilityScope:
            return
        statement = sa.select(sa.literal(True)).where(
            sa.exists(
                sa.select(facilities.c.facility_id).where(
                    facilities.c.organization_id == self.scope.organization_id,
                    facilities.c.facility_id == self.scope.facility_id,
                )
            )
        )
        if self._execute(statement).scalar_one_or_none() is None:
            raise RepositoryNotFoundError(_NOT_FOUND_MESSAGE)

    def _close(self) -> None:
        self.__open = False
        self.__connection = None

    @property
    def organizations(self) -> OrganizationRepository:
        self._active_connection()
        return OrganizationRepository(self)

    @property
    def facilities(self) -> FacilityRepository:
        self._active_connection()
        return FacilityRepository(self)

    @property
    def cameras(self) -> CameraRepository:
        self._active_connection()
        return CameraRepository(self)

    @property
    def site_agents(self) -> SiteAgentRepository:
        self._active_connection()
        return SiteAgentRepository(self)

    @property
    def agent_installations(self) -> AgentInstallationRepository:
        self._active_connection()
        return AgentInstallationRepository(self)

    @property
    def audits(self) -> AuditRepository:
        """Return the append-only audit boundary without exposing its connection."""

        from warehouse_vpc.cloud.audit import AuditRepository

        self._active_connection()
        return AuditRepository(self)

    @property
    def evidence(self) -> EvidenceManifestRepository:
        """Return exact-scope evidence manifests without exposing the connection."""

        from warehouse_vpc.cloud.evidence import EvidenceManifestRepository

        self._active_connection()
        return EvidenceManifestRepository(self)


class CloudRepositoryStore:
    """Own the reusable engine and open only explicit scoped transactions."""

    def __init__(self, database: CloudDatabaseConfig) -> None:
        self._database = database
        self._engine: Engine = create_cloud_engine(database)
        self._closed = False

    @contextmanager
    def transaction(self, scope: RepositoryScope) -> Iterator[CloudRepositoryTransaction]:
        self._require_open()
        validated_scope = _validate_scope(scope)
        connection = acquire_connection(self._engine, self._database)
        transaction = CloudRepositoryTransaction(connection, validated_scope)
        failure: RepositoryError | None = None
        try:
            with connection.begin():
                transaction._validate_database_scope()
                yield transaction
                transaction._ensure_committable()
        except IntegrityError:
            failure = RepositoryConflictError(_CONFLICT_MESSAGE)
        except DBAPIError:
            failure = RepositoryPersistenceError(_PERSISTENCE_MESSAGE)
        finally:
            transaction._close()
            connection.close()
        if failure is not None:
            raise failure from None

    @contextmanager
    def pairing_transaction(self) -> Iterator[Connection]:
        """Open the narrow unscoped transaction needed to consume a challenge.

        An installation has no tenant scope before the cloud validates its
        challenge.  This is deliberately not a general unscoped repository:
        P1-019's pairing service uses it only to lock a challenge by its
        digest, derive scope from that record, and create the pending
        installation binding.
        """

        self._require_open()
        connection = acquire_connection(self._engine, self._database)
        failure: RepositoryError | None = None
        try:
            with connection.begin():
                yield connection
        except IntegrityError:
            failure = RepositoryConflictError(_CONFLICT_MESSAGE)
        except DBAPIError:
            failure = RepositoryPersistenceError(_PERSISTENCE_MESSAGE)
        finally:
            connection.close()
        if failure is not None:
            raise failure from None

    @contextmanager
    def tenant_bootstrap_transaction(self) -> Iterator[Connection]:
        """Open the one internal transaction allowed before a tenant exists.

        P1-036a is deliberately unable to use ordinary tenant-scoped
        repositories: its purpose is to create the first organization and its
        first authority.  The onboarding service is the sole caller and locks
        a pre-reserved durable operation before it writes any tenant record.
        This is not a general cross-tenant repository escape hatch.
        """

        self._require_open()
        connection = acquire_connection(self._engine, self._database)
        failure: RepositoryError | None = None
        try:
            with connection.begin():
                yield connection
        except IntegrityError:
            failure = RepositoryConflictError(_CONFLICT_MESSAGE)
        except DBAPIError:
            failure = RepositoryPersistenceError(_PERSISTENCE_MESSAGE)
        finally:
            connection.close()
        if failure is not None:
            raise failure from None

    @contextmanager
    def retention_transaction(self) -> Iterator[Connection]:
        """Open the one internal transaction used by the P1-039 maintenance runner.

        Retention must find due records across tenants, but it has no browser,
        agent, or caller-supplied scope.  This narrow method is deliberately
        reserved for the trusted scheduled deletion service; every mutation it
        makes still carries an exact organization and facility predicate.
        """

        self._require_open()
        connection = acquire_connection(self._engine, self._database)
        failure: RepositoryError | None = None
        try:
            with connection.begin():
                yield connection
        except IntegrityError:
            failure = RepositoryConflictError(_CONFLICT_MESSAGE)
        except DBAPIError:
            failure = RepositoryPersistenceError(_PERSISTENCE_MESSAGE)
        finally:
            connection.close()
        if failure is not None:
            raise failure from None

    @contextmanager
    def tenant_bootstrap_provisioning_lock(self, operation_id: str) -> Iterator[None]:
        """Serialize external identity work for one first-tenant operation.

        The lock is intentionally separate from write transactions: provider
        calls cannot run while a PostgreSQL transaction is open, but retries
        and concurrent operators must not issue multiple invitation messages
        before the durable operation reaches its terminal state.
        """

        self._require_open()
        validated_operation_id = require_identity(operation_id, IdentityKind.OPERATION)
        connection = acquire_connection(self._engine, self._database)
        try:
            connection.execute(
                sa.text("SELECT pg_advisory_lock(hashtext(:operation_id))"),
                {"operation_id": validated_operation_id},
            )
            yield
        finally:
            try:
                connection.execute(
                    sa.text("SELECT pg_advisory_unlock(hashtext(:operation_id))"),
                    {"operation_id": validated_operation_id},
                )
                connection.commit()
            finally:
                connection.close()

    def list_active_human_memberships(
        self,
        user_id: str,
    ) -> tuple[ActiveHumanMembershipRecord, ...]:
        """Return only the authenticated user's current discoverable scope.

        A signed-in person can belong to more than one organization, so this
        narrow read cannot begin with one tenant coordinate.  It is anchored
        to the internal user identity, requires active user and membership
        rows, and reveals only organizations where that user currently holds
        an organization-admin role or an explicit site-admin assignment.
        """

        self._require_open()
        validated_user_id = require_identity(user_id, IdentityKind.USER)
        is_organization_administrator = sa.exists(
            sa.select(organization_role_assignments.c.user_id).where(
                organization_role_assignments.c.organization_id
                == organization_memberships.c.organization_id,
                organization_role_assignments.c.user_id == validated_user_id,
            )
        )
        has_facility_assignment = sa.exists(
            sa.select(facility_role_assignments.c.facility_id).where(
                facility_role_assignments.c.organization_id
                == organization_memberships.c.organization_id,
                facility_role_assignments.c.user_id == validated_user_id,
            )
        )
        organizations_statement = (
            sa.select(
                organizations.c.organization_id,
                organizations.c.display_name,
                is_organization_administrator.label("is_organization_administrator"),
            )
            .select_from(
                organization_memberships.join(
                    organizations,
                    organizations.c.organization_id == organization_memberships.c.organization_id,
                ).join(users, users.c.user_id == organization_memberships.c.user_id)
            )
            .where(
                organization_memberships.c.user_id == validated_user_id,
                organization_memberships.c.status == "ACTIVE",
                users.c.status == "ACTIVE",
                sa.or_(is_organization_administrator, has_facility_assignment),
            )
            .order_by(organizations.c.organization_id)
        )
        facilities_statement = (
            sa.select(
                facility_role_assignments.c.organization_id,
                facility_role_assignments.c.facility_id,
            )
            .select_from(
                facility_role_assignments.join(
                    organization_memberships,
                    sa.and_(
                        organization_memberships.c.organization_id
                        == facility_role_assignments.c.organization_id,
                        organization_memberships.c.user_id == facility_role_assignments.c.user_id,
                    ),
                ).join(users, users.c.user_id == facility_role_assignments.c.user_id)
            )
            .where(
                facility_role_assignments.c.user_id == validated_user_id,
                organization_memberships.c.status == "ACTIVE",
                users.c.status == "ACTIVE",
            )
            .order_by(
                facility_role_assignments.c.organization_id,
                facility_role_assignments.c.facility_id,
            )
        )
        try:
            connection = acquire_connection(self._engine, self._database)
            try:
                facility_ids_by_organization: dict[str, list[str]] = {}
                for row in connection.execute(facilities_statement).mappings():
                    facility_ids_by_organization.setdefault(str(row["organization_id"]), []).append(
                        str(row["facility_id"])
                    )
                return tuple(
                    ActiveHumanMembershipRecord(
                        organization_id=str(row["organization_id"]),
                        organization_display_name=str(row["display_name"]),
                        is_organization_administrator=bool(row["is_organization_administrator"]),
                        facility_ids=tuple(
                            facility_ids_by_organization.get(str(row["organization_id"]), [])
                        ),
                    )
                    for row in connection.execute(organizations_statement).mappings()
                )
            finally:
                connection.close()
        except (CloudDatabaseUnavailable, DBAPIError) as error:
            raise RepositoryPersistenceError(_PERSISTENCE_MESSAGE) from error

    @contextmanager
    def pairing_provisioning_lock(self, installation_id: str) -> Iterator[None]:
        """Serialize external certificate provisioning for one opaque installation.

        This is a session advisory lock, deliberately separate from application
        transactions: AWS calls must never be inside a database write
        transaction, but two Lambda invocations must not issue two certificates
        for the same stable CSR at once.
        """

        self._require_open()
        connection = acquire_connection(self._engine, self._database)
        try:
            connection.execute(sa.text("SELECT pg_advisory_lock(hashtext(:installation_id))"), {
                "installation_id": installation_id,
            })
            yield
        finally:
            try:
                connection.execute(sa.text("SELECT pg_advisory_unlock(hashtext(:installation_id))"), {
                    "installation_id": installation_id,
                })
                connection.commit()
            finally:
                connection.close()

    def close(self) -> None:
        if self._closed:
            return
        self._engine.dispose()
        self._closed = True

    def _require_open(self) -> None:
        if self._closed:
            raise RepositoryPersistenceError("Repository store is closed.")

    def __enter__(self) -> Self:
        self._require_open()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()


__all__ = [
    "MAX_LIST_LIMIT",
    "ActiveHumanMembershipRecord",
    "AgentInstallationRecord",
    "AgentInstallationRepository",
    "CameraRecord",
    "CameraRepository",
    "CameraStatus",
    "CloudRepositoryStore",
    "CloudRepositoryTransaction",
    "FacilityRecord",
    "FacilityRepository",
    "InstallationPairingState",
    "OrganizationRecord",
    "OrganizationRepository",
    "RepositoryConflictError",
    "RepositoryError",
    "RepositoryNotFoundError",
    "RepositoryPersistenceError",
    "RepositoryScope",
    "RepositoryScopeError",
    "SiteAgentRecord",
    "SiteAgentRepository",
]
