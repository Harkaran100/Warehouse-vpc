"""P2-023 gate wiring: durable failure coverage must not silently skip."""

from __future__ import annotations

from pathlib import Path


def test_failure_gate_requires_both_isolated_runs_and_reuses_existing_boundaries() -> None:
    makefile = (Path(__file__).resolve().parents[3] / "Makefile").read_text(encoding="utf-8")
    target = makefile.split("test-phase2-failure:\n", maxsplit=1)[1].split("\nphase2-env:", maxsplit=1)[0]

    assert 'RUN_ID from make phase2-env is required' in target
    assert 'PHASE1_RUN_ID from make phase1-env is required' in target
    assert 'phase2-env-verify RUN_ID="$${RUN_ID}"' in target
    assert 'phase1-env-verify RUN_ID="$${PHASE1_RUN_ID}"' in target
    assert 'test-phase2 RUN_ID="$${RUN_ID}"' in target
    assert 'test-phase1-failure RUN_ID="$${PHASE1_RUN_ID}"' in target
    assert "test-phase0-regression" in target
    assert "cdk deploy" not in target
    assert "rtsp:" + "//" not in target


def test_failure_report_maps_required_phase2_failures_to_feature_owned_tests() -> None:
    report = (
        Path(__file__).resolve().parents[3]
        / "docs"
        / "architecture"
        / "PHASE_02_FAILURE_VERIFICATION.md"
    ).read_text(encoding="utf-8")

    for required in (
        "test_p1_to_p2_upgrade_preserves_existing_outbox_and_creates_live_tables",
        "test_legacy_non_live_fixture_keeps_its_canonical_phase1_meaning",
        "test_live_capability_negotiation_has_old_current_and_next_version_outcomes",
        "test_every_live_transition_fault_rolls_back_its_single_sqlite_transaction",
        "test_monitoring_camera_returns_busy_without_opening_source_or_snapshot",
        "test_stale_source_reconnect_exhaustion_is_bounded_and_visible",
        "test_clock_offset_and_jump_suspend_candidate_emission_until_trust_returns",
        "test_retention_deletes_only_the_exact_due_key_retries_failures_and_purges_due_metadata",
        "test_report_has_honest_denominator_and_existing_coverage_gaps",
        "P2 operations UI reads server projections and requests audited desired state",
    ):
        assert required in report

    assert "No real camera, RTSP source, or AWS deployment is used" in report
