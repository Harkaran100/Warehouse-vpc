"""P2-025 composed synthetic vertical-slice gate wiring."""

from __future__ import annotations

from pathlib import Path

from warehouse_vpc.contracts.live import APPROVED_LIVE_THRESHOLD_POLICY


def test_vertical_slice_runner_has_one_composed_journey_and_explicit_safety_supplements() -> None:
    makefile = (Path(__file__).resolve().parents[3] / "Makefile").read_text(encoding="utf-8")
    target = makefile.split("test-phase2-vertical-slice-scenario:\n", maxsplit=1)[1].split(
        "\n# P2-025 deliberately excludes", maxsplit=1
    )[0]

    assert 'RUN_ID from make phase2-env is required' in target
    for required in (
        "test_composed_configuration_evidence_delivery_and_review_journey",
        "test_source_test_admits_h264_with_advertised_audio_but_subscribes_to_video_only",
        "test_reconnect_ends_old_session_opens_gap_and_resets_pipeline",
        "test_explicit_pause_bypasses_start_only_credential_host_and_storage_gates",
        "--phase2-run-id \"$${RUN_ID}\"",
    ):
        assert required in target
    assert "test_setup_operations_are_scoped_idempotent_and_safe" not in target
    assert "cdk deploy" not in target
    assert "rtsp:" + "//" not in target


def test_e2e_gate_reuses_p1_and_phase0_synthetic_regressions_and_scans_outputs() -> None:
    makefile = (Path(__file__).resolve().parents[3] / "Makefile").read_text(encoding="utf-8")
    target = makefile.split("test-phase2-e2e:\n", maxsplit=1)[1].split("\nphase2-env:", maxsplit=1)[0]

    assert 'RUN_ID from make phase2-env is required' in target
    assert 'PHASE1_RUN_ID from make phase1-env is required' in target
    assert "test-phase2-vertical-slice-scenario RUN_ID=\"$${RUN_ID}\"" in target
    assert "test-phase1-failure RUN_ID=\"$${PHASE1_RUN_ID}\"" in target
    assert "test-phase0-synthetic-regression" in target
    assert "scan-generated-artifacts" in target
    assert "test-phase0-regression" not in target
    assert "test-phase2-security" not in target


def test_browser_submits_the_exact_server_approved_live_threshold_reference() -> None:
    console = (
        Path(__file__).resolve().parents[3]
        / "web"
        / "src"
        / "app"
        / "administration-console.tsx"
    ).read_text(encoding="utf-8")

    expected = APPROVED_LIVE_THRESHOLD_POLICY.content_hash
    assert f'content_hash: "{expected}"' in console
    assert 'content_hash: "' + ("3" * 64) + '"' not in console
