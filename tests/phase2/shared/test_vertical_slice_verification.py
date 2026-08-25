"""P2-025 ordered synthetic vertical-slice gate wiring."""

from __future__ import annotations

from pathlib import Path


def test_vertical_slice_runner_uses_isolated_services_and_ordered_feature_evidence() -> None:
    makefile = (Path(__file__).resolve().parents[3] / "Makefile").read_text(encoding="utf-8")
    target = makefile.split("test-phase2-vertical-slice-scenario:\n", maxsplit=1)[1].split(
        "\n# P2-025 deliberately excludes", maxsplit=1
    )[0]

    assert 'RUN_ID from make phase2-env is required' in target
    for required in (
        "test_source_test_admits_private_rtsp_tcp_h264_without_audio_and_returns_safe_facts",
        "test_setup_operations_are_scoped_idempotent_and_safe",
        "test_location_profiles_are_immutable_scoped_and_audited",
        "test_confirmed_live_history_has_distinct_publish_start_pause_audit",
        "test_shadow_bundle_is_durably_acknowledged_before_monitoring_admission",
        "test_finalizes_exact_triggered_clip_and_metadata_only_outbox",
        "test_review_is_two_step_idempotent_concurrent_and_append_only",
        "test_reconnect_ends_old_session_opens_gap_and_resets_pipeline",
        "test_explicit_pause_is_acknowledged_but_cannot_admit_restart_recovery",
        "--phase2-run-id \"$${RUN_ID}\"",
    ):
        assert required in target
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
