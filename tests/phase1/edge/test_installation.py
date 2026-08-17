from __future__ import annotations

import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from warehouse_vpc.contracts.identity import IdentityKind, require_identity
from warehouse_vpc.edge.installation import (
    EdgeInstallation,
    EdgeInstallationError,
    EdgeOperationalStateBlockedError,
    EdgeStatePaths,
    FactoryResetRefusedError,
    InstallationPairingState,
    UnsafeEdgeStatePathError,
)
from warehouse_vpc.edge.lease import EdgeLease, EdgeLeaseUnavailableError
from warehouse_vpc.edge.local_secrets import (
    LocalSecretPurpose,
    LocalSecretRef,
    MacOSKeychainSecretStore,
)
from warehouse_vpc.edge.store import EdgeOperationalStore


class _FakeKeychainApi:
    def __init__(self) -> None:
        self.values: dict[tuple[str, str], bytes] = {}

    def read(self, service: str, account: str) -> bytes | None:
        return self.values.get((service, account))

    def replace(self, service: str, account: str, value: bytes) -> None:
        self.values[(service, account)] = value

    def remove(self, service: str, account: str) -> bool:
        return self.values.pop((service, account), None) is not None


def test_bootstrap_creates_one_private_unpaired_installation_and_reuses_it(
    tmp_path: Path,
) -> None:
    root = tmp_path / "edge-state"

    first = EdgeInstallation.bootstrap(root)
    second = EdgeInstallation.bootstrap(root)

    assert first.record.installation_id == second.record.installation_id
    assert first.record.pairing_state is InstallationPairingState.UNPAIRED
    require_identity(first.record.installation_id, IdentityKind.AGENT_INSTALLATION)
    assert stat.S_IMODE(os.lstat(root).st_mode) == 0o700
    assert stat.S_IMODE(os.lstat(first.paths.database_path).st_mode) == 0o600
    assert stat.S_IMODE(os.lstat(first.paths.lock_path).st_mode) == 0o600


def test_bootstrap_never_creates_two_installations_in_one_state_root(tmp_path: Path) -> None:
    installation = EdgeInstallation.bootstrap(tmp_path / "edge-state")
    with (
        EdgeOperationalStore(installation.paths.database_path) as store,
        store.transaction() as transaction,
    ):
        transaction.execute(
            """INSERT INTO agent_installations(
                   agent_installation_id, organization_id, facility_id,
                   site_agent_id, pairing_state, schema_version, created_at, updated_at
               ) VALUES ('inst_22222222222222222222222222222222', NULL, NULL, NULL,
                         'UNPAIRED', 1, '2026-08-16T00:00:00Z', '2026-08-16T00:00:00Z')"""
        )

    with pytest.raises(EdgeInstallationError, match="exactly one installation"):
        EdgeInstallation.bootstrap(installation.paths.root)


def test_bootstrap_blocks_corrupt_operational_database_without_replacing_it(tmp_path: Path) -> None:
    paths = EdgeStatePaths.prepare(tmp_path / "edge-state")
    paths.database_path.write_bytes(b"not a sqlite database")

    with pytest.raises(EdgeOperationalStateBlockedError, match="integrity or schema"):
        EdgeInstallation.bootstrap(paths.root)

    assert paths.database_path.read_bytes() == b"not a sqlite database"


def test_state_paths_reject_symlinks_and_insecure_parents(tmp_path: Path) -> None:
    target = tmp_path / "target"
    target.mkdir(mode=0o700)
    link = tmp_path / "link"
    link.symlink_to(target, target_is_directory=True)

    with pytest.raises(UnsafeEdgeStatePathError, match="symlink"):
        EdgeStatePaths.prepare(link / "state")

    insecure = tmp_path / "insecure"
    insecure.mkdir(mode=0o777)
    os.chmod(insecure, 0o777)
    with pytest.raises(UnsafeEdgeStatePathError, match="private"):
        EdgeStatePaths.prepare(insecure / "state")


def test_lease_rejects_competing_owner_then_releases_cleanly(tmp_path: Path) -> None:
    lock_path = EdgeStatePaths.prepare(tmp_path / "edge-state").lock_path
    first = EdgeLease(lock_path)
    second = EdgeLease(lock_path)
    first.acquire()
    try:
        with pytest.raises(EdgeLeaseUnavailableError, match="already owns"):
            second.acquire()
    finally:
        first.release()

    second.acquire()
    second.release()
    assert stat.S_IMODE(os.lstat(lock_path).st_mode) == 0o600


def test_inspect_reads_existing_installation_without_acquiring_runtime_lease(tmp_path: Path) -> None:
    installation = EdgeInstallation.bootstrap(tmp_path / "edge-state")
    lease = installation.new_lease()
    lease.acquire()
    try:
        inspected = EdgeInstallation.inspect(installation.paths.root)
    finally:
        lease.release()

    assert inspected.record == installation.record


def test_lease_is_enforced_across_an_independent_process(tmp_path: Path) -> None:
    lock_path = EdgeStatePaths.prepare(tmp_path / "edge-state").lock_path
    holder = EdgeLease(lock_path)
    holder.acquire()
    try:
        script = "\n".join(
            (
                "from pathlib import Path",
                "from warehouse_vpc.edge.lease import EdgeLease, EdgeLeaseUnavailableError",
                f"path = Path({str(lock_path)!r})",
                "try:",
                "    EdgeLease(path).acquire()",
                "except EdgeLeaseUnavailableError:",
                "    raise SystemExit(0)",
                "raise SystemExit(1)",
            )
        )
        result = subprocess.run(
            [sys.executable, "-c", script],
            check=False,
            capture_output=True,
            text=True,
            env={**os.environ, "PYTHONPATH": str(Path(__file__).parents[3] / "src")},
        )
    finally:
        holder.release()
    assert result.returncode == 0, result.stderr


def test_unpaired_factory_reset_removes_scoped_secrets_and_creates_new_identity(
    tmp_path: Path,
) -> None:
    installation = EdgeInstallation.bootstrap(tmp_path / "edge-state")
    old_id = installation.record.installation_id
    secrets_api = _FakeKeychainApi()
    secrets = MacOSKeychainSecretStore(secrets_api)
    for purpose in LocalSecretPurpose:
        secrets.replace(LocalSecretRef(old_id, purpose), b"WVPC_CANARY_RESET_SECRET")

    replacement = installation.factory_reset(confirmed=True, secret_store=secrets)

    assert replacement.installation_id != old_id
    assert replacement.pairing_state is InstallationPairingState.UNPAIRED
    for purpose in LocalSecretPurpose:
        assert secrets.read(LocalSecretRef(old_id, purpose)) is None
    assert "WVPC_CANARY_RESET_SECRET" not in installation.paths.database_path.read_text(
        errors="ignore"
    )


def test_factory_reset_requires_confirmation_and_refuses_paired_state(tmp_path: Path) -> None:
    installation = EdgeInstallation.bootstrap(tmp_path / "edge-state")
    with pytest.raises(FactoryResetRefusedError, match="explicit confirmation"):
        installation.factory_reset(confirmed=False)

    with (
        EdgeOperationalStore(installation.paths.database_path) as store,
        store.transaction() as transaction,
    ):
        transaction.execute(
            """UPDATE agent_installations
               SET organization_id = 'org_11111111111111111111111111111111',
                   facility_id = 'fac_22222222222222222222222222222222',
                   site_agent_id = 'agent_33333333333333333333333333333333',
                   pairing_state = 'PAIRED',
                   updated_at = '2026-08-16T00:00:00Z'"""
        )

    with pytest.raises(FactoryResetRefusedError, match="P1-022"):
        installation.factory_reset(confirmed=True)


def test_keychain_boundary_uses_scoped_replacement_without_plaintext_persistence() -> None:
    api = _FakeKeychainApi()
    store = MacOSKeychainSecretStore(api)
    reference = LocalSecretRef(
        "inst_11111111111111111111111111111111",
        LocalSecretPurpose.DEVICE_PRIVATE_KEY,
    )

    assert store.read(reference) is None
    store.replace(reference, b"private-key-material")
    assert store.read(reference) == b"private-key-material"
    store.replace(reference, b"rotated-private-key-material")
    assert store.read(reference) == b"rotated-private-key-material"
    assert store.remove(reference)
    assert not store.remove(reference)
    with pytest.raises(ValueError, match="1 to 65536"):
        store.replace(reference, b"")
