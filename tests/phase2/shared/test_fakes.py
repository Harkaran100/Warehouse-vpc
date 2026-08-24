from datetime import UTC, datetime
from pathlib import Path

import pytest

from tests.phase2.shared.fakes import FakeClock, source_canary, synthetic_frame
from tests.phase2.shared.fixture_guard import assert_phase2_fixture_safety


def test_fake_clock_rejects_a_naive_time() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        FakeClock(datetime(2026, 8, 23, tzinfo=UTC).replace(tzinfo=None))


def test_synthetic_frame_has_bounded_in_memory_data() -> None:
    frame = synthetic_frame(sequence=0, observed_at=datetime(2026, 8, 23, tzinfo=UTC))

    assert frame.pixels == bytes(range(36))
    assert "://" not in source_canary("run", "RTSP_PASSWORD")


def test_source_canary_rejects_an_undeclared_kind() -> None:
    with pytest.raises(ValueError, match="unsupported"):
        source_canary("run", "endpoint")


def test_phase2_fixture_tree_rejects_real_sources_credentials_and_video() -> None:
    assert_phase2_fixture_safety(Path(__file__).resolve().parents[3])
