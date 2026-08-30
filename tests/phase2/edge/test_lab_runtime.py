"""P2-028 controlled foreground lab-runner boundary tests."""

from __future__ import annotations

import getpass
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import pytest

from tests.phase1.edge.test_installation import _FakeKeychainApi
from tests.phase2.edge.test_live_execution import _acknowledged_state, _bundle
from tests.phase2.edge.test_setup_operations import _paired_installation
from warehouse_vpc.contracts.scope import AgentInstallationScope
from warehouse_vpc.edge import lab_runtime
from warehouse_vpc.edge.installation import EdgeInstallation, InstallationPairingState
from warehouse_vpc.edge.lease import EdgeLease
from warehouse_vpc.edge.live_evaluator import confirmed_live_zones
from warehouse_vpc.edge.live_overlay import LocalDevelopmentOverlay
from warehouse_vpc.edge.live_state import LiveBlockCode
from warehouse_vpc.edge.local_secrets import (
    LocalSecretPurpose,
    LocalSecretRef,
    MacOSKeychainSecretStore,
)
from warehouse_vpc.edge.pairing import (
    EnrollmentRetryableError,
    PairingCompleted,
    PairingPending,
    PairingReceipt,
)
from warehouse_vpc.edge.runtime import RuntimePaths, install_runtime
from warehouse_vpc.edge.store import EdgeOperationalStore


def _completed_pairing() -> PairingCompleted:
    return PairingCompleted(
        PairingReceipt(
            assigned_scope=AgentInstallationScope(
                organization_id="org_" + "a" * 32,
                facility_id="fac_" + "b" * 32,
                site_agent_id="agent_" + "c" * 32,
                agent_installation_id="inst_" + "d" * 32,
            ),
            control_endpoint="example-ats.iot.us-east-1.amazonaws.com",
            certificate_sha256="e" * 64,
            received_at="2026-08-26T17:00:00Z",
        )
    )


def _installed_paired_lab(
    tmp_path: Path,
) -> tuple[RuntimePaths, EdgeInstallation, MacOSKeychainSecretStore, _FakeKeychainApi]:
    paths = install_runtime(tmp_path / "p2-lab")
    installation = EdgeInstallation.inspect(paths.state_root)
    with (
        EdgeOperationalStore(installation.paths.database_path) as store,
        store.transaction() as transaction,
    ):
        transaction.execute(
            """UPDATE agent_installations
               SET organization_id = ?, facility_id = ?, site_agent_id = ?,
                   pairing_state = 'PAIRED', updated_at = ?
               WHERE agent_installation_id = ?""",
            (
                "org_" + "a" * 32,
                "fac_" + "b" * 32,
                "agent_" + "c" * 32,
                "2026-08-26T17:00:00Z",
                installation.record.installation_id,
            ),
        )
    installation = EdgeInstallation.inspect(paths.state_root)
    api = _FakeKeychainApi()
    secrets = MacOSKeychainSecretStore(api)
    for purpose in LocalSecretPurpose:
        secrets.replace(
            LocalSecretRef(installation.record.installation_id, purpose),
            b"WVPC_SYNTHETIC_LOCAL_SECRET",
        )
    return paths, installation, secrets, api


def test_lab_advertisement_is_exact_and_shadow_only() -> None:
    advertisement = lab_runtime.lab_advertisement()

    assert tuple(
        support.contract_name for support in advertisement.supported_contracts
    ) == tuple(
        sorted(support.contract_name for support in advertisement.supported_contracts)
    )
    assert advertisement.capabilities == (
        "evidence.recorded-upload",
        "live-shadow.h264-no-audio",
        "live-shadow.mps",
        "live-shadow.rtsp-tcp",
    )
    assert "live-shadow.configuration" in {
        support.contract_name for support in advertisement.supported_contracts
    }


def test_lab_developer_overlay_is_default_off_and_uses_exact_evaluator_zones() -> None:
    bundle = _bundle()

    assert lab_runtime._configured_local_development_overlay(bundle, environ={}) is None

    overlay = lab_runtime._configured_local_development_overlay(
        bundle,
        environ={"WAREHOUSE_VPC_ENABLE_LOCAL_DEVELOPMENT_OVERLAY": "1"},
    )

    assert isinstance(overlay, LocalDevelopmentOverlay)
    assert overlay.enabled is True
    assert overlay.requires_presenter_pump is True
    assert overlay._zones == confirmed_live_zones(bundle)
    overlay.close()


def test_lab_cli_never_prints_provider_exception_detail(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def fail(**_: object) -> dict[str, object]:
        raise RuntimeError("synthetic-credential-marker")

    monkeypatch.setattr(lab_runtime, "run_lab", fail)

    result = lab_runtime.main(
        [
            "--root",
            "/private/unused",
            "run",
            "--credential-endpoint",
            "https:" + "//agent.example.test",
            "--credential-provider-endpoint",
            "https:" + "//synthetic.credentials.iot.us-east-1.amazonaws.com",
            "--credential-role-alias",
            "warehouse-vpc-development-agent-credential",
        ]
    )

    output = capsys.readouterr().out
    assert result == 1
    assert "synthetic-credential-marker" not in output
    assert output == "P2-028 lab operation is unavailable.\n"


def test_lab_pair_cli_never_prints_or_prompts_twice_for_the_challenge(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    challenges: list[str] = []

    def complete(**arguments: object) -> PairingCompleted:
        challenges.append(str(arguments["challenge"]))
        return _completed_pairing()

    monkeypatch.setattr(getpass, "getpass", lambda _: "SYNTHETIC_SECRET_MARKER")
    monkeypatch.setattr(lab_runtime, "pair_lab_installation_until_confirmed", complete)

    result = lab_runtime.main(
        [
            "--root",
            "/private/unused",
            "pair",
            "--administration-endpoint",
            "https:" + "//app.example.test",
        ]
    )

    output = capsys.readouterr().out
    assert result == 0
    assert challenges == ["SYNTHETIC_SECRET_MARKER"]
    assert "SYNTHETIC_SECRET_MARKER" not in output
    assert output == '{"event": "lab.paired"}\n'


def test_lab_cleanup_cli_emits_only_completion(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    captured: dict[str, object] = {}

    def cleanup(**arguments: object) -> None:
        captured.update(arguments)

    monkeypatch.setattr(lab_runtime, "cleanup_cloud_revoked_lab_installation", cleanup)

    result = lab_runtime.main(
        [
            "--root",
            "/private/unused",
            "cleanup-revoked",
            "--installation-id",
            "inst_" + "d" * 32,
            "--confirm-cloud-revocation",
        ]
    )

    assert result == 0
    assert captured["confirmed_cloud_revocation"] is True
    assert capsys.readouterr().out == '{"event": "lab.cleaned"}\n'


def test_lab_cleanup_requires_confirmation_exact_identity_and_stopped_runner(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    paths, installation, secrets, _api = _installed_paired_lab(tmp_path)
    monkeypatch.setattr(lab_runtime, "MacOSKeychainSecretStore", lambda: secrets)

    with pytest.raises(lab_runtime.LabRuntimeError, match="confirmation is required"):
        lab_runtime.cleanup_cloud_revoked_lab_installation(
            root=paths.root,
            expected_installation_id=installation.record.installation_id,
            confirmed_cloud_revocation=False,
        )
    with pytest.raises(lab_runtime.LabRuntimeError, match="identity does not match"):
        lab_runtime.cleanup_cloud_revoked_lab_installation(
            root=paths.root,
            expected_installation_id="inst_" + "9" * 32,
            confirmed_cloud_revocation=True,
        )

    with (
        EdgeLease(paths.run_root / "p2-028-lab-operation.lock"),
        pytest.raises(lab_runtime.LabRuntimeError, match="operation is active"),
    ):
        lab_runtime.cleanup_cloud_revoked_lab_installation(
            root=paths.root,
            expected_installation_id=installation.record.installation_id,
            confirmed_cloud_revocation=True,
        )

    assert paths.root.exists()


def test_lab_cleanup_removes_all_keychain_slots_and_marker_owned_runtime(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    paths, installation, secrets, api = _installed_paired_lab(tmp_path)
    old_installation_id = installation.record.installation_id
    monkeypatch.setattr(lab_runtime, "MacOSKeychainSecretStore", lambda: secrets)

    lab_runtime.cleanup_cloud_revoked_lab_installation(
        root=paths.root,
        expected_installation_id=old_installation_id,
        confirmed_cloud_revocation=True,
    )

    assert not paths.root.exists()
    assert api.values == {}


def test_lab_cleanup_refuses_an_unpaired_installation(
    tmp_path: Path,
) -> None:
    paths = install_runtime(tmp_path / "p2-lab")
    installation = EdgeInstallation.inspect(paths.state_root)
    assert installation.record.pairing_state is InstallationPairingState.UNPAIRED

    with pytest.raises(lab_runtime.LabRuntimeError, match="cloud-revoked"):
        lab_runtime.cleanup_cloud_revoked_lab_installation(
            root=paths.root,
            expected_installation_id=installation.record.installation_id,
            confirmed_cloud_revocation=True,
        )


def test_lab_pairing_keeps_one_challenge_in_memory_until_confirmed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started_at = datetime(2026, 8, 26, 17, tzinfo=UTC)
    pending = PairingPending(
        installation_id="inst_" + "d" * 32,
        confirmation_expires_at=started_at + timedelta(minutes=15),
    )
    completed = _completed_pairing()
    outcomes: list[PairingPending | PairingCompleted] = [pending, pending, completed]
    challenges: list[str] = []
    waits: list[float] = []
    pending_events: list[str] = []

    def attempt(**arguments: object) -> PairingPending | PairingCompleted:
        challenges.append(str(arguments["challenge"]))
        return outcomes.pop(0)

    monkeypatch.setattr(lab_runtime, "pair_lab_installation", attempt)

    result = lab_runtime.pair_lab_installation_until_confirmed(
        root="/private/unused",
        administration_endpoint="https:" + "//app.example.test",
        challenge="SYNTHETIC_ONE_TIME_CHALLENGE",
        now=lambda: started_at,
        sleep=waits.append,
        on_pending=lambda: pending_events.append("pending"),
    )

    assert result is completed
    assert challenges == ["SYNTHETIC_ONE_TIME_CHALLENGE"] * 3
    assert waits == [3.0, 3.0]
    assert pending_events == ["pending"]


def test_lab_pairing_stops_at_the_original_confirmation_expiry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    current = [datetime(2026, 8, 26, 17, tzinfo=UTC)]
    expires_at = current[0] + timedelta(seconds=5)
    attempts = 0

    def attempt(**_: object) -> PairingPending:
        nonlocal attempts
        attempts += 1
        return PairingPending(
            installation_id="inst_" + "d" * 32,
            confirmation_expires_at=expires_at,
        )

    def wait(seconds: float) -> None:
        current[0] += timedelta(seconds=seconds)

    monkeypatch.setattr(lab_runtime, "pair_lab_installation", attempt)

    with pytest.raises(lab_runtime.LabRuntimeError, match="expired"):
        lab_runtime.pair_lab_installation_until_confirmed(
            root="/private/unused",
            administration_endpoint="https:" + "//app.example.test",
            challenge="SYNTHETIC_ONE_TIME_CHALLENGE",
            now=lambda: current[0],
            sleep=wait,
        )

    assert attempts == 2


def test_lab_pairing_retries_a_transient_failure_only_after_pending(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started_at = datetime(2026, 8, 26, 17, tzinfo=UTC)
    outcomes: list[PairingPending | PairingCompleted | EnrollmentRetryableError] = [
        PairingPending(
            installation_id="inst_" + "d" * 32,
            confirmation_expires_at=started_at + timedelta(minutes=15),
        ),
        EnrollmentRetryableError("synthetic provider detail"),
        _completed_pairing(),
    ]
    waits: list[float] = []

    def attempt(**_: object) -> PairingPending | PairingCompleted:
        outcome = outcomes.pop(0)
        if isinstance(outcome, EnrollmentRetryableError):
            raise outcome
        return outcome

    monkeypatch.setattr(lab_runtime, "pair_lab_installation", attempt)

    result = lab_runtime.pair_lab_installation_until_confirmed(
        root="/private/unused",
        administration_endpoint="https:" + "//app.example.test",
        challenge="SYNTHETIC_ONE_TIME_CHALLENGE",
        now=lambda: started_at,
        sleep=waits.append,
    )

    assert isinstance(result, PairingCompleted)
    assert waits == [3.0, 3.0]


def test_lab_evidence_directory_must_remain_private(tmp_path: Path) -> None:
    private = tmp_path / "private"
    lab_runtime._prepare_private_directory(private)
    assert os.stat(private).st_mode & 0o777 == 0o700

    public = tmp_path / "public"
    public.mkdir(mode=0o755)
    with pytest.raises(lab_runtime.LabRuntimeError, match="must be private"):
        lab_runtime._prepare_private_directory(public)


def test_lab_scope_requires_exactly_one_camera(tmp_path: Path) -> None:
    installation, _ = _paired_installation(tmp_path)

    scope = lab_runtime._single_camera_scope(installation)

    assert scope is not None
    assert scope.camera_id == "cam_" + "e" * 32

    with (
        EdgeOperationalStore(installation.paths.database_path) as store,
        store.transaction() as transaction,
    ):
        transaction.execute(
            """INSERT INTO cameras(
                   camera_id, agent_installation_id, organization_id, facility_id,
                   schema_version, created_at
               ) VALUES (?, ?, ?, ?, 1, ?)""",
            (
                "cam_" + "9" * 32,
                scope.agent_installation_id,
                scope.organization_id,
                scope.facility_id,
                "2026-08-26T00:00:00Z",
            ),
        )

    with pytest.raises(lab_runtime.LabRuntimeError, match="exactly one camera"):
        lab_runtime._single_camera_scope(installation)


def test_lab_credential_coordinate_rejects_any_conflicting_active_id(
    tmp_path: Path,
) -> None:
    installation, _ = _paired_installation(tmp_path)
    scope = lab_runtime._single_camera_scope(installation)
    assert scope is not None
    first_credential_id = "cred_" + "1" * 32
    second_credential_id = "cred_" + "2" * 32

    with (
        EdgeOperationalStore(installation.paths.database_path) as store,
        store.transaction() as transaction,
    ):
        for version in (2, 3):
            transaction.execute(
                """INSERT INTO credential_metadata(
                       credential_id, credential_version, agent_installation_id,
                       organization_id, facility_id, camera_id, status, received_at,
                       revoked_at, updated_at, schema_version
                   ) VALUES (?, ?, ?, ?, ?, ?, 'RECEIVED', ?, NULL, ?, 1)""",
                (
                    first_credential_id,
                    version,
                    scope.agent_installation_id,
                    scope.organization_id,
                    scope.facility_id,
                    scope.camera_id,
                    "2026-08-26T00:00:00Z",
                    "2026-08-26T00:00:00Z",
                ),
            )

    assert lab_runtime._current_credential_coordinate(installation, scope) == (
        first_credential_id,
        scope.camera_id,
    )

    with (
        EdgeOperationalStore(installation.paths.database_path) as store,
        store.transaction() as transaction,
    ):
        transaction.execute(
            """INSERT INTO credential_metadata(
                   credential_id, credential_version, agent_installation_id,
                   organization_id, facility_id, camera_id, status, received_at,
                   revoked_at, updated_at, schema_version
               ) VALUES (?, 1, ?, ?, ?, ?, 'RECEIVED', ?, NULL, ?, 1)""",
            (
                second_credential_id,
                scope.agent_installation_id,
                scope.organization_id,
                scope.facility_id,
                scope.camera_id,
                "2026-08-26T00:00:00Z",
                "2026-08-26T00:00:00Z",
            ),
        )

    with pytest.raises(lab_runtime.LabRuntimeError, match="conflicting active credentials"):
        lab_runtime._current_credential_coordinate(installation, scope)


def test_lab_processing_failure_rejects_cached_bundle_until_new_audited_request() -> None:
    failed = _bundle()
    replacement = _bundle(
        configuration_bundle_id="cfg_" + "9" * 32,
        configuration_version=2,
    )

    class Control:
        bundle = failed

        def monitoring_bundle(self, _scope: object) -> object:
            return self.bundle

    control = Control()
    scope = failed.semantic_configuration.scope
    assert (
        lab_runtime._eligible_live_restart_bundle(
            cast(Any, control),
            scope,
            failed_bundle_id=failed.configuration_bundle_id,
        )
        is None
    )

    control.bundle = replacement
    assert (
        lab_runtime._eligible_live_restart_bundle(
            cast(Any, control),
            scope,
            failed_bundle_id=failed.configuration_bundle_id,
        )
        is replacement
    )


def test_lab_unknown_supervisor_failure_requires_runtime_block() -> None:
    assert lab_runtime._failed_live_block(None) is LiveBlockCode.RUNTIME_UNAVAILABLE


def test_lab_recovery_cannot_block_a_replacement_configuration(tmp_path: Path) -> None:
    state, scope = _acknowledged_state(tmp_path)
    original = state.configuration_bundle(scope)
    assert original is not None
    replacement = _bundle(
        configuration_bundle_id="cfg_" + "9" * 32,
        configuration_version=2,
    )
    state.stage_configuration(replacement)
    state.acknowledge_configuration(scope, replacement.configuration_bundle_id)

    blocked = lab_runtime._recover_failed_live_run(
        state,
        scope,
        original.configuration_bundle_id,
        LiveBlockCode.RUNTIME_UNAVAILABLE,
    )

    snapshot = state.snapshot(scope)
    assert blocked is False
    assert snapshot is not None
    assert snapshot.configuration_bundle_id == replacement.configuration_bundle_id
    assert snapshot.acknowledged_state is not None
    assert snapshot.observed_state == "SHADOW_STARTING"
