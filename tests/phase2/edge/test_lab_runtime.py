"""P2-028 controlled foreground lab-runner boundary tests."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from tests.phase2.edge.test_setup_operations import _paired_installation
from warehouse_vpc.edge import lab_runtime
from warehouse_vpc.edge.store import EdgeOperationalStore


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
