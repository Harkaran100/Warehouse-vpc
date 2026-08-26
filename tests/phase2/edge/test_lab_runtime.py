"""P2-028 controlled foreground lab-runner boundary tests."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from warehouse_vpc.edge import lab_runtime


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
