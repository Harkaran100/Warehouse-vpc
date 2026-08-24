from datetime import timedelta

from tests.phase2.shared.fakes import fixed_clock, source_canary


def test_phase2_contract_scaffold_uses_deterministic_time_and_non_routable_canaries() -> None:
    clock = fixed_clock()

    assert clock.advance(timedelta(seconds=1)).isoformat() == "2026-08-23T00:00:01+00:00"
    assert source_canary("run-123", "rtsp_uri") == "WVPC_P2_CANARY_run-123_RTSP_URI_SYNTHETIC"
