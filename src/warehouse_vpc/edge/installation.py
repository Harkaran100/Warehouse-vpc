"""Protected local installation identity and scoped reset boundary."""

from __future__ import annotations

import os
import sqlite3
import stat
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from warehouse_vpc.contracts.identity import IdentityKind, new_identity, require_identity
from warehouse_vpc.edge.lease import EdgeLease
from warehouse_vpc.edge.local_secrets import (
    LocalSecretPurpose,
    LocalSecretRef,
    LocalSecretStore,
)
from warehouse_vpc.edge.migrations import (
    EdgeMigrationError,
    InvalidEdgeSchemaError,
    NewerEdgeSchemaError,
    Phase0ImportRequiredError,
    utc_now_text,
)
from warehouse_vpc.edge.store import EdgeOperationalStore

_DATABASE_NAME = "edge-operational.db"
_LOCK_NAME = "edge-supervisor.lock"
_DATABASE_SIDECARS = ("-journal", "-shm", "-wal")


class EdgeInstallationError(RuntimeError):
    """Protected local installation state is missing, unsafe, or inconsistent."""


class UnsafeEdgeStatePathError(EdgeInstallationError):
    """A local state path could escape its approved private directory."""


class FactoryResetRefusedError(EdgeInstallationError):
    """A local reset would be unsafe or belongs to a later trust-lifecycle flow."""


class EdgeOperationalStateBlockedError(EdgeInstallationError):
    """The protected operational database cannot safely be opened or recovered."""


class InstallationPairingState(StrEnum):
    UNPAIRED = "UNPAIRED"
    PAIRING_PENDING = "PAIRING_PENDING"
    PAIRED = "PAIRED"
    EXPIRED = "EXPIRED"
    REVOKED = "REVOKED"
    ROTATION_REQUIRED = "ROTATION_REQUIRED"


@dataclass(frozen=True)
class EdgeStatePaths:
    """Validated private local paths owned by exactly one installation."""

    root: Path
    database_path: Path
    lock_path: Path

    @classmethod
    def prepare(cls, root: str | Path) -> EdgeStatePaths:
        candidate = Path(root)
        if ".." in candidate.parts:
            raise UnsafeEdgeStatePathError("edge state root must not contain parent traversal")
        absolute = candidate.absolute()
        _validate_parent(absolute.parent)
        if absolute.exists():
            metadata = os.lstat(absolute)
            if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISDIR(metadata.st_mode):
                raise UnsafeEdgeStatePathError("edge state root must be a non-symlink directory")
        else:
            try:
                os.mkdir(absolute, mode=0o700)
            except OSError as exc:
                raise UnsafeEdgeStatePathError("could not create protected edge state root") from exc
        _require_private_directory(absolute)
        database_path = absolute / _DATABASE_NAME
        lock_path = absolute / _LOCK_NAME
        _validate_known_file(database_path, "edge operational database")
        _validate_known_file(lock_path, "edge supervisor lock")
        return cls(absolute, database_path, lock_path)


@dataclass(frozen=True)
class InstallationRecord:
    installation_id: str
    pairing_state: InstallationPairingState
    organization_id: str | None
    facility_id: str | None
    site_agent_id: str | None
    created_at: str
    updated_at: str

    def __post_init__(self) -> None:
        require_identity(
            self.installation_id,
            IdentityKind.AGENT_INSTALLATION,
            "installation_id",
        )
        if not isinstance(self.pairing_state, InstallationPairingState):
            raise TypeError("pairing_state must be an InstallationPairingState")
        scope = (self.organization_id, self.facility_id, self.site_agent_id)
        if any(value is None for value in scope) and any(value is not None for value in scope):
            raise ValueError("installation scope must be entirely absent or entirely present")
        if self.organization_id is not None:
            require_identity(self.organization_id, IdentityKind.ORGANIZATION, "organization_id")
            require_identity(self.facility_id or "", IdentityKind.FACILITY, "facility_id")
            require_identity(self.site_agent_id or "", IdentityKind.SITE_AGENT, "site_agent_id")


class EdgeInstallation:
    """Bootstrap/reopen one local installation without implementing pairing."""

    def __init__(self, paths: EdgeStatePaths, record: InstallationRecord) -> None:
        self.paths = paths
        self.record = record

    @classmethod
    def bootstrap(cls, root: str | Path) -> EdgeInstallation:
        paths = EdgeStatePaths.prepare(root)
        with EdgeLease(paths.lock_path):
            return cls(paths, _bootstrap_record(paths))

    @classmethod
    def inspect(cls, root: str | Path) -> EdgeInstallation:
        """Read one existing installation without acquiring its runtime lease.

        Status and diagnostic callers need a safe, non-mutating view while a
        supervisor owns the exclusive execution lease. This never creates a
        record, changes local state, or permits execution.
        """

        paths = EdgeStatePaths.prepare(root)
        return cls(paths, _bootstrap_record(paths, create_if_missing=False))

    def new_lease(self) -> EdgeLease:
        return EdgeLease(self.paths.lock_path)

    def factory_reset(
        self,
        *,
        confirmed: bool,
        secret_store: LocalSecretStore | None = None,
    ) -> InstallationRecord:
        """Replace only an unpaired local installation with a fresh identity.

        Paired/revoked lifecycle reset requires cloud-side revocation in P1-022.
        This boundary intentionally refuses it rather than deleting local state
        and leaving an old remote credential potentially usable.
        """
        if not confirmed:
            raise FactoryResetRefusedError("factory reset requires explicit confirmation")
        with self.new_lease():
            current = _bootstrap_record(self.paths)
            if current.pairing_state not in {
                InstallationPairingState.UNPAIRED,
                InstallationPairingState.REVOKED,
            }:
                raise FactoryResetRefusedError(
                    "factory reset of a paired installation requires P1-022 revocation"
                )
            if secret_store is not None:
                for purpose in LocalSecretPurpose:
                    secret_store.remove(LocalSecretRef(current.installation_id, purpose))
            _remove_operational_database(self.paths)
            replacement = _bootstrap_record(self.paths)
        self.record = replacement
        return replacement


def _bootstrap_record(
    paths: EdgeStatePaths,
    *,
    create_if_missing: bool = True,
) -> InstallationRecord:
    _validate_known_file(paths.database_path, "edge operational database")
    try:
        with EdgeOperationalStore(paths.database_path) as store:
            _require_private_file(paths.database_path, "edge operational database")
            rows = store.fetch_all(
                """SELECT agent_installation_id, pairing_state, organization_id,
                          facility_id, site_agent_id, created_at, updated_at
                   FROM agent_installations"""
            )
            if not rows:
                if not create_if_missing:
                    raise EdgeInstallationError("edge installation has not been initialized")
                now = utc_now_text()
                installation_id = new_identity(IdentityKind.AGENT_INSTALLATION)
                with store.transaction() as transaction:
                    transaction.execute(
                        """INSERT INTO agent_installations(
                               agent_installation_id, organization_id, facility_id,
                               site_agent_id, pairing_state, schema_version, created_at, updated_at
                           ) VALUES (?, NULL, NULL, NULL, ?, 1, ?, ?)""",
                        (installation_id, InstallationPairingState.UNPAIRED.value, now, now),
                    )
                rows = store.fetch_all(
                    """SELECT agent_installation_id, pairing_state, organization_id,
                              facility_id, site_agent_id, created_at, updated_at
                       FROM agent_installations"""
                )
            if len(rows) != 1:
                raise EdgeInstallationError("edge state root must contain exactly one installation")
            return _record_from_row(rows[0])
    except (InvalidEdgeSchemaError, Phase0ImportRequiredError) as exc:
        raise EdgeOperationalStateBlockedError(
            "edge operational database failed integrity or schema verification; startup is blocked"
        ) from exc
    except NewerEdgeSchemaError as exc:
        raise EdgeOperationalStateBlockedError(
            "edge operational database schema is newer than this agent; startup is blocked"
        ) from exc
    except sqlite3.DatabaseError as exc:
        if not isinstance(exc, sqlite3.OperationalError):
            raise EdgeOperationalStateBlockedError(
                "edge operational database failed integrity or schema verification; startup is blocked"
            ) from exc
        raise EdgeInstallationError("protected edge operational state could not be opened") from exc
    except (EdgeMigrationError, sqlite3.Error, OSError) as exc:
        raise EdgeInstallationError("protected edge operational state could not be opened") from exc


def _record_from_row(row: tuple[object, ...]) -> InstallationRecord:
    try:
        return InstallationRecord(
            installation_id=str(row[0]),
            pairing_state=InstallationPairingState(str(row[1])),
            organization_id=str(row[2]) if row[2] is not None else None,
            facility_id=str(row[3]) if row[3] is not None else None,
            site_agent_id=str(row[4]) if row[4] is not None else None,
            created_at=str(row[5]),
            updated_at=str(row[6]),
        )
    except (TypeError, ValueError) as exc:
        raise EdgeInstallationError("edge installation record is invalid") from exc


def _remove_operational_database(paths: EdgeStatePaths) -> None:
    for suffix in ("", *_DATABASE_SIDECARS):
        path = paths.root / f"{_DATABASE_NAME}{suffix}"
        _validate_known_file(path, "edge operational database")
        if not path.exists():
            continue
        try:
            os.unlink(path)
        except OSError as exc:
            raise FactoryResetRefusedError("could not remove protected edge operational state") from exc


def _validate_parent(parent: Path) -> None:
    _validate_existing_parent_components(parent)
    if not parent.exists() or not parent.is_dir():
        raise UnsafeEdgeStatePathError("edge state root parent must already exist")
    metadata = os.lstat(parent)
    if stat.S_ISLNK(metadata.st_mode) or stat.S_IMODE(metadata.st_mode) & 0o022:
        raise UnsafeEdgeStatePathError(
            "edge state root parent must be a private non-symlink directory"
        )


def _validate_existing_parent_components(parent: Path) -> None:
    current = Path(parent.anchor)
    parts = parent.parts[1:] if parent.anchor else parent.parts
    for part in parts:
        current /= part
        try:
            metadata = os.lstat(current)
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISDIR(metadata.st_mode):
            raise UnsafeEdgeStatePathError(
                "edge state root parent contains a symlink or non-directory component"
            )


def _require_private_directory(path: Path) -> None:
    metadata = os.lstat(path)
    if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISDIR(metadata.st_mode):
        raise UnsafeEdgeStatePathError("edge state root must be a non-symlink directory")
    if stat.S_IMODE(metadata.st_mode) & 0o022:
        raise UnsafeEdgeStatePathError("edge state root must not be group/world writable")
    os.chmod(path, 0o700)


def _validate_known_file(path: Path, label: str) -> None:
    try:
        metadata = os.lstat(path)
    except FileNotFoundError:
        return
    if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISREG(metadata.st_mode):
        raise UnsafeEdgeStatePathError(f"{label} must be a regular non-symlink file")


def _require_private_file(path: Path, label: str) -> None:
    _validate_known_file(path, label)
    if not path.exists():
        raise EdgeInstallationError(f"{label} was not created")
    os.chmod(path, 0o600)
