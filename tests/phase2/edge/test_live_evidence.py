"""P2-012 triggered-only live evidence finalization tests."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
from pytest import MonkeyPatch

from tests.phase2.edge.test_live_state import (
    _RUN_ID,
    _STREAM_ID,
    _acknowledged_state,
    _bundle,
    _paired_store,
)
from tests.phase2.shared.fakes import fixed_clock
from warehouse_vpc.common.types import Frame, TrackedDetection
from warehouse_vpc.contracts.live import CoverageGapReason
from warehouse_vpc.edge.live_evidence import (
    ConfirmedLiveClipEncoder,
    LiveEvidenceBlockCode,
    LiveEvidenceFinalizationError,
    LiveEvidenceFinalizationState,
    LiveEvidenceFinalizer,
    LiveEvidenceObserver,
    LiveEvidencePolicy,
    TriggeredClipRequest,
)
from warehouse_vpc.edge.live_execution import LiveCandidateObservation, LiveEvidenceUnavailable
from warehouse_vpc.vpd.model import CandidateEvent, EventOutcome, ProcedureMode


class _Ring:
    def __init__(self, frames: list[tuple[Frame, list[TrackedDetection]]]) -> None:
        self._frames = frames

    def frames_since(self, timestamp_s: float) -> list[tuple[Frame, list[TrackedDetection]]]:
        return [item for item in self._frames if item[0].timestamp_s >= timestamp_s]

    def push(self, _frame: Frame, _detections: list[TrackedDetection]) -> None:
        return None


class _Encoder:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.requests = 0
        self.output_paths: list[Path] = []

    def encode(self, _request: Any, output_path: Path) -> None:
        self.requests += 1
        self.output_paths.append(output_path)
        if self.fail:
            raise RuntimeError("synthetic encoder failure")
        output_path.write_bytes(b"synthetic-live-event-mp4")


def _candidate(bundle: Any) -> CandidateEvent:
    semantic = bundle.semantic_configuration
    return CandidateEvent(
        procedure_id=semantic.procedure.procedure_id,
        procedure_version=semantic.procedure.version,
        procedure_hash=semantic.procedure.content_hash,
        location_profile_id=semantic.location_profile.location_profile_id,
        location_profile_version=semantic.location_profile.version,
        location_profile_hash=semantic.location_profile.content_hash,
        template_id=semantic.procedure.template_id,
        mode=ProcedureMode.SHADOW,
        outcome=EventOutcome.VIOLATED,
        track_id=17,
        zone_id="dock-zone",
        entity_category="person",
        entry_timestamp_s=4.0,
        violation_timestamp_s=8.0,
        rule_text="person remained in the restricted dock zone",
        severity="medium",
    )


def _ring(*, count: int = 3) -> _Ring:
    return _Ring([
        (Frame(index=index, timestamp_s=4.0 + index * 2.0, image=np.zeros((4, 4, 3), dtype=np.uint8)), [])
        for index in range(count)
    ])


def _active_observation(store_path: Path) -> tuple[Any, Any, Any, LiveCandidateObservation]:
    clock = fixed_clock()
    store = _paired_store(store_path)
    bundle = _bundle()
    state, scope = _acknowledged_state(store, clock)
    state.start_processing_run(scope, _RUN_ID)
    state.open_stream_session(scope, _STREAM_ID)
    return store, state, bundle, LiveCandidateObservation(
        candidate=_candidate(bundle),
        scope=scope,
        processing_run_id=_RUN_ID,
        stream_session_id=_STREAM_ID,
        occurrence_at=datetime(2026, 8, 23, 12, 0, tzinfo=UTC),
        monotonic_at=12.5,
        evidence_ring=_ring(),
    )


def _finalizer(
    store: Any,
    state: Any,
    bundle: Any,
    root: Path,
    encoder: _Encoder,
    **kwargs: Any,
) -> LiveEvidenceFinalizer:
    return LiveEvidenceFinalizer(
        store=store,
        state=state,
        configuration=bundle,
        evidence_root=root,
        encoder=encoder,
        disk_usage=lambda _path: SimpleNamespace(free=1024 * 1024 * 1024),
        **kwargs,
    )


def test_confirmed_clip_encoder_selects_candidate_zone_and_measured_cadence(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    bundle = _bundle()
    captured: dict[str, Any] = {}

    def write_clip(**arguments: Any) -> None:
        captured.update(arguments)

    monkeypatch.setattr("warehouse_vpc.edge.live_evidence.write_clip", write_clip)
    frames: tuple[tuple[Frame, list[TrackedDetection]], ...] = tuple(
        (
            Frame(
                index=index,
                timestamp_s=index * 0.05,
                image=np.zeros((4, 4, 3), dtype=np.uint8),
            ),
            [],
        )
        for index in range(3)
    )

    ConfirmedLiveClipEncoder(bundle).encode(
        TriggeredClipRequest(_candidate(bundle), frames), tmp_path / "event.mp4"
    )

    assert captured["fps"] == 20.0
    assert captured["zone"].zone_id == "dock-zone"
    assert captured["violating_track_id"] == 17


def test_confirmed_clip_encoder_rejects_unconfirmed_candidate_zone(
    tmp_path: Path,
) -> None:
    bundle = _bundle()
    candidate = replace(_candidate(bundle), zone_id="other-zone")
    frames: tuple[tuple[Frame, list[TrackedDetection]], ...] = (
        (Frame(0, 0.0, np.zeros((4, 4, 3), dtype=np.uint8)), []),
        (Frame(1, 0.05, np.zeros((4, 4, 3), dtype=np.uint8)), []),
    )

    with pytest.raises(LiveEvidenceFinalizationError, match="not in the confirmed"):
        ConfirmedLiveClipEncoder(bundle).encode(
            TriggeredClipRequest(candidate, frames), tmp_path / "event.mp4"
        )


def test_finalizes_exact_triggered_clip_and_metadata_only_outbox(tmp_path: Path) -> None:
    store, state, bundle, observation = _active_observation(tmp_path / "edge.db")
    with store:
        encoder = _Encoder()
        finalizer = _finalizer(store, state, bundle, tmp_path / "evidence", encoder)
        result = finalizer.finalize(observation)

        assert result.state is LiveEvidenceFinalizationState.FINALIZED
        assert encoder.output_paths[0].name == ".event.partial.mp4"
        assert encoder.output_paths[0].suffix == ".mp4"
        row = store.fetch_one(
            "SELECT state, processing_run_id, stream_session_id, configuration_bundle_id, "
            "procedure_id, location_profile_id, capture_status, capture_end_reason "
            "FROM live_event_evidence_finalizations"
        )
        assert row == (
            "FINALIZED", _RUN_ID, _STREAM_ID, bundle.configuration_bundle_id,
            observation.candidate.procedure_id, observation.candidate.location_profile_id,
            "COMPLETE", "EVENT_TRIGGERED",
        )
        outbox = store.fetch_one("SELECT operation_kind, state, canonical_payload FROM outbox_operations")
        assert outbox is not None
        assert outbox[:2] == ("live.evidence.finalized.v1", "PENDING")
        document = json.loads(bytes(outbox[2]))
        assert "artifact" not in document
        assert set(document) == {
            "schema_version", "event_id", "occurrence_id", "evidence_id", "outbox_item_id", "scope",
            "processing_run_id", "stream_session_id", "configuration", "procedure", "location_profile",
            "model_pipeline", "candidate", "occurrence_at", "monotonic_at",
        }
        assert not any("frame" in key or "image" in key for key in json.dumps(document).lower().split('"'))
        assert (tmp_path / "evidence" / str(result.event_id) / "event.mp4").read_bytes() == b"synthetic-live-event-mp4"


def test_duplicate_callback_reuses_one_durable_effect(tmp_path: Path) -> None:
    store, state, bundle, observation = _active_observation(tmp_path / "edge.db")
    with store:
        finalizer = _finalizer(store, state, bundle, tmp_path / "evidence", _Encoder())
        first = finalizer.finalize(observation)
        second = finalizer.finalize(observation)

        assert first.state is LiveEvidenceFinalizationState.FINALIZED
        assert second.state is LiveEvidenceFinalizationState.REUSED
        assert second.event_id == first.event_id
        assert store.fetch_one("SELECT COUNT(*) FROM live_event_evidence_finalizations") == (1,)
        assert store.fetch_one("SELECT COUNT(*) FROM outbox_operations") == (1,)


def test_gap_or_wrong_provenance_creates_no_event_or_outbox(tmp_path: Path) -> None:
    store, state, bundle, observation = _active_observation(tmp_path / "edge.db")
    with store:
        state.end_stream_session(observation.scope, CoverageGapReason.SOURCE_UNAVAILABLE)
        result = _finalizer(store, state, bundle, tmp_path / "evidence", _Encoder()).finalize(observation)

        assert result.state is LiveEvidenceFinalizationState.DEFERRED
        assert result.block_code is LiveEvidenceBlockCode.GAP_BOUNDARY
        assert store.fetch_one("SELECT COUNT(*) FROM live_event_evidence_finalizations") == (0,)
        assert store.fetch_one("SELECT COUNT(*) FROM outbox_operations") == (0,)


def test_disk_reserve_and_encoder_failure_are_visible_safe_blocks(tmp_path: Path) -> None:
    store, state, bundle, observation = _active_observation(tmp_path / "edge.db")
    with store:
        low = LiveEvidenceFinalizer(
            store=store, state=state, configuration=bundle, evidence_root=tmp_path / "evidence-low",
            encoder=_Encoder(), disk_usage=lambda _path: SimpleNamespace(free=0),
        )
        assert low.finalize(observation).block_code is LiveEvidenceBlockCode.DISK_RESERVE_LOW
        second_observation = replace(
            observation,
            occurrence_at=observation.occurrence_at + timedelta(seconds=1),
            monotonic_at=observation.monotonic_at + 1,
        )
        failed = _finalizer(store, state, bundle, tmp_path / "evidence-failed", _Encoder(fail=True))
        assert failed.finalize(second_observation).block_code is LiveEvidenceBlockCode.ENCODER_FAILED
        assert set(store.fetch_all(
            "SELECT state, block_code FROM live_event_evidence_finalizations"
        )) == {
            ("BLOCKED", "DISK_RESERVE_LOW"),
            ("BLOCKED", "ENCODER_FAILED"),
        }
        assert store.fetch_one("SELECT COUNT(*) FROM outbox_operations") == (2,)


def test_insufficient_frames_is_durable_block_and_observer_never_exposes_ring(tmp_path: Path) -> None:
    store, state, bundle, observation = _active_observation(tmp_path / "edge.db")
    sparse = LiveCandidateObservation(
        candidate=observation.candidate, scope=observation.scope,
        processing_run_id=observation.processing_run_id, stream_session_id=observation.stream_session_id,
        occurrence_at=observation.occurrence_at, monotonic_at=observation.monotonic_at,
        evidence_ring=_ring(count=1),
    )
    with store:
        observer = LiveEvidenceObserver(_finalizer(
            store, state, bundle, tmp_path / "evidence", _Encoder(), policy=LiveEvidencePolicy(minimum_frame_count=2),
        ))
        with pytest.raises(LiveEvidenceUnavailable, match="evidence is unavailable"):
            observer.on_candidate(sparse)

        assert observer.results[0].block_code is LiveEvidenceBlockCode.INSUFFICIENT_FRAMES
        assert store.fetch_one("SELECT state, block_code FROM live_event_evidence_finalizations") == (
            "BLOCKED", "INSUFFICIENT_FRAMES",
        )
        assert store.fetch_one("SELECT COUNT(*) FROM outbox_operations") == (1,)


def test_database_interruption_recovers_as_block_without_duplicate_outbox(tmp_path: Path) -> None:
    store, state, bundle, observation = _active_observation(tmp_path / "edge.db")

    def fail_after_atomic_boundary(boundary: str) -> None:
        if boundary == "after_live_event_evidence_outbox":
            raise RuntimeError("synthetic database interruption")

    with store:
        finalizer = _finalizer(
            store, state, bundle, tmp_path / "evidence", _Encoder(), fault_hook=fail_after_atomic_boundary,
        )
        result = finalizer.finalize(observation)
        assert result.state is LiveEvidenceFinalizationState.DEFERRED
        assert store.fetch_one("SELECT state FROM live_event_evidence_finalizations") == ("STAGING",)
        assert store.fetch_one("SELECT COUNT(*) FROM outbox_operations") == (1,)

        recovered = finalizer.recover()
        assert recovered[0].block_code is LiveEvidenceBlockCode.RECOVERY_FAILED
        assert store.fetch_one("SELECT state, block_code FROM live_event_evidence_finalizations") == (
            "BLOCKED", "RECOVERY_FAILED",
        )
        assert store.fetch_one("SELECT COUNT(*) FROM outbox_operations") == (1,)


def test_post_commit_publication_interruption_recovers_one_effect(
    tmp_path: Path, monkeypatch: MonkeyPatch,
) -> None:
    store, state, bundle, observation = _active_observation(tmp_path / "edge.db")

    def interrupted_publish(*_args: Any, **_kwargs: Any) -> None:
        raise OSError("synthetic interruption after the durable commit")

    with store:
        monkeypatch.setattr(
            "warehouse_vpc.edge.live_evidence.publish_directory", interrupted_publish
        )
        finalizer = _finalizer(store, state, bundle, tmp_path / "evidence", _Encoder())
        interrupted = finalizer.finalize(observation)
        assert interrupted.state is LiveEvidenceFinalizationState.DEFERRED
        assert store.fetch_one("SELECT state FROM live_event_evidence_finalizations") == ("FINALIZED",)
        assert store.fetch_one("SELECT COUNT(*) FROM outbox_operations") == (1,)
        event_row = store.fetch_one("SELECT event_id FROM live_event_evidence_finalizations")
        assert event_row is not None
        invalid_final = tmp_path / "evidence" / str(event_row[0])
        invalid_final.mkdir()
        (invalid_final / "event.mp4").write_bytes(b"invalid partial publish")

        monkeypatch.undo()
        recovered = finalizer.recover()
        assert recovered[0].state is LiveEvidenceFinalizationState.REUSED
        assert (invalid_final / "event.mp4").read_bytes() != b"invalid partial publish"
        assert store.fetch_one("SELECT COUNT(*) FROM outbox_operations") == (1,)


def test_unverified_artifact_is_quarantined_after_restart_recovery(tmp_path: Path) -> None:
    store, state, bundle, observation = _active_observation(tmp_path / "edge.db")
    with store:
        finalizer = _finalizer(store, state, bundle, tmp_path / "evidence", _Encoder())
        result = finalizer.finalize(observation)
        assert result.state is LiveEvidenceFinalizationState.FINALIZED
        (tmp_path / "evidence" / str(result.event_id) / "event.mp4").write_bytes(b"tampered")

        recovered = finalizer.recover()
        assert recovered[0].block_code is LiveEvidenceBlockCode.RECOVERY_FAILED
        assert store.fetch_one("SELECT state, block_code FROM live_event_evidence_finalizations") == (
            "BLOCKED", "RECOVERY_FAILED",
        )
        assert store.fetch_one("SELECT state, last_error_code FROM outbox_operations") == (
            "PENDING", None,
        )
        assert not (tmp_path / "evidence" / str(result.event_id)).exists()
