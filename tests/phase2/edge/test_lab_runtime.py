"""P2-028 controlled foreground lab-runner boundary tests."""

from __future__ import annotations

import getpass
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from tests.phase2.edge.test_setup_operations import _paired_installation
from warehouse_vpc.contracts.scope import AgentInstallationScope
from warehouse_vpc.edge import lab_runtime
from warehouse_vpc.edge.pairing import (
    EnrollmentRetryableError,
    PairingCompleted,
    PairingPending,
    PairingReceipt,
)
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
