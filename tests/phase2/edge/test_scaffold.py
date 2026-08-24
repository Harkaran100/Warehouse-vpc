from datetime import UTC, datetime

from tests.phase2.shared.fakes import SyntheticFrameSource, synthetic_frame


def test_phase2_edge_scaffold_consumes_only_in_memory_synthetic_frames() -> None:
    frame = synthetic_frame(sequence=7, observed_at=datetime(2026, 8, 23, tzinfo=UTC))
    source = SyntheticFrameSource([frame])

    assert source.next_frame() == frame
    assert source.next_frame() is None
    assert len(frame.pixels) == frame.width * frame.height * 3
