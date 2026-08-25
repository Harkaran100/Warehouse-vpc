"""P2-024 security/privacy gate wiring and output-inventory tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.phase2_security_verification import (
    OUTPUT_CHANNELS,
    Phase2SecurityVerificationError,
    scan_output_inventory,
)
from warehouse_vpc.phase2.security import PHASE2_CANARY_CLASSES, phase2_canary


def _output_tree(tmp_path: Path) -> Path:
    for relative in OUTPUT_CHANNELS:
        target = tmp_path / relative / "safe-output.txt"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("safe aggregate output\n", encoding="utf-8")
    return tmp_path


def test_phase2_canary_covers_every_threat_model_sensitive_data_class() -> None:
    expected = {
        "RTSP_URI",
        "RTSP_USER",
        "RTSP_PASSWORD",
        "SOURCE_HOST",
        "FRAME_BYTES",
        "SNAPSHOT_BYTES",
        "ACCOUNT",
        "PRIVATE_INTAKE",
    }

    assert PHASE2_CANARY_CLASSES == expected
    assert {
        phase2_canary("run123", kind, suffix="RANDOM123")
        for kind in PHASE2_CANARY_CLASSES
    } == {
        f"WVPC_P2_CANARY_run123_{kind}_RANDOM123" for kind in expected
    }


def test_output_inventory_requires_each_collectable_channel_and_rejects_every_canary(
    tmp_path: Path,
) -> None:
    root = _output_tree(tmp_path)
    report = scan_output_inventory(root, run_id="run123", suffix="RANDOM123")
    assert (report.channel_count, report.file_count) == (len(OUTPUT_CHANNELS), len(OUTPUT_CHANNELS))

    for kind in PHASE2_CANARY_CLASSES:
        root = _output_tree(tmp_path / kind)
        target = root / OUTPUT_CHANNELS[0] / "unsafe-output.txt"
        target.write_text(phase2_canary("run123", kind, suffix="RANDOM123"), encoding="utf-8")
        with pytest.raises(Phase2SecurityVerificationError, match="marker reached"):
            scan_output_inventory(root, run_id="run123", suffix="RANDOM123")

    unrelated = _output_tree(tmp_path / "different-run")
    target = unrelated / OUTPUT_CHANNELS[1] / "unsafe-output.txt"
    target.write_text(
        phase2_canary("another-run", "FRAME_BYTES", suffix="OTHERSUFFIX"),
        encoding="utf-8",
    )
    with pytest.raises(Phase2SecurityVerificationError, match="marker reached"):
        scan_output_inventory(unrelated, run_id="run123", suffix="RANDOM123")


def test_output_inventory_fails_closed_when_a_required_channel_is_missing(tmp_path: Path) -> None:
    root = _output_tree(tmp_path)
    channel = root / OUTPUT_CHANNELS[-1]
    (channel / "safe-output.txt").unlink()
    channel.rmdir()

    with pytest.raises(Phase2SecurityVerificationError, match="unavailable"):
        scan_output_inventory(root, run_id="run123", suffix="RANDOM123")


def test_security_gate_reuses_full_failure_gate_then_fresh_scans_and_inventory() -> None:
    makefile = (Path(__file__).resolve().parents[3] / "Makefile").read_text(encoding="utf-8")
    target = makefile.split("test-phase2-security:\n", maxsplit=1)[1].split("\nphase2-env:", maxsplit=1)[0]

    assert 'RUN_ID from make phase2-env is required' in target
    assert 'PHASE1_RUN_ID from make phase1-env is required' in target
    assert "test-phase2-failure RUN_ID=\"$${RUN_ID}\" PHASE1_RUN_ID=\"$${PHASE1_RUN_ID}\"" in target
    assert "security-scan" in target
    assert "scripts/phase2_security_verification.py --phase2-run-id \"$${RUN_ID}\"" in target
    assert "cdk deploy" not in target
    assert "rtsp:" + "//" not in target
