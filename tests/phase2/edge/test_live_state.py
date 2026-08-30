"""P2-009 durable live-edge state, recovery, and secret-free storage tests."""

from __future__ import annotations

import json
import sqlite3
from copy import deepcopy
from datetime import timedelta
from pathlib import Path
from typing import Any, cast

import pytest
from pydantic import ValidationError

from tests.phase2.shared.fakes import FakeClock, fixed_clock, source_canary
from warehouse_vpc.contracts.canonical import canonical_sha256
from warehouse_vpc.contracts.live import (
    CameraObservedState,
    CoverageGapReason,
    DesiredLiveState,
    LiveShadowCompatibility,
    LiveShadowConfigurationBundle,
    LiveShadowSemanticConfiguration,
    ProcedureConfirmationReference,
    SourceTestResult,
)
from warehouse_vpc.edge.live_state import (
    LiveBlockCode,
    LiveEdgeState,
    LiveEdgeStateError,
    LiveSetupOperationState,
    LiveStateConflictError,
)
from warehouse_vpc.edge.migrations import CURRENT_SCHEMA_VERSION, MIGRATIONS, MigrationSession
from warehouse_vpc.edge.store import EdgeOperationalStore, InvalidEdgeSchemaError

_FIXTURE_PATH = Path(__file__).parents[1] / "contracts" / "fixtures" / "live_contract_core.json"
_INSTALLATION_ID = "inst_" + "a" * 32
_ORGANIZATION_ID = "org_" + "a" * 32
_FACILITY_ID = "fac_" + "a" * 32
_SITE_AGENT_ID = "agent_" + "a" * 32
_CAMERA_ID = "cam_" + "a" * 32
_RUN_ID = "run_" + "b" * 32
_STREAM_ID = "stream_" + "c" * 32
_OPERATION_ID = "op_" + "d" * 32


def _fixture() -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(_FIXTURE_PATH.read_text(encoding="utf-8")))


def _bundle(
    *,
    desired_state: DesiredLiveState = DesiredLiveState.SHADOW,
    configuration_bundle_id: str | None = None,
    configuration_version: int | None = None,
) -> LiveShadowConfigurationBundle:
    fixture = _fixture()["happy"]
    semantic = LiveShadowSemanticConfiguration.model_validate(fixture["semantic_configuration"])
    confirmation = deepcopy(fixture["confirmation"])
    confirmation["semantic_digest"] = semantic.semantic_digest
    raw = deepcopy(fixture["bundle"])
    raw["semantic_configuration"] = semantic.model_dump(mode="json")
    raw["semantic_digest"] = semantic.semantic_digest
    raw["confirmation"] = ProcedureConfirmationReference.model_validate(confirmation).model_dump(
        mode="json"
    )
    raw["desired_state"] = desired_state.value
    if configuration_bundle_id is not None:
        raw["configuration_bundle_id"] = configuration_bundle_id
    if configuration_version is not None:
        raw["configuration_version"] = configuration_version
    raw["compatibility"] = LiveShadowCompatibility.model_validate(raw["compatibility"]).model_dump(
        mode="json"
    )
    raw["content_digest"] = canonical_sha256(
        {
            "semantic_configuration": raw["semantic_configuration"],
            "semantic_digest": raw["semantic_digest"],
            "confirmation": raw["confirmation"],
            "desired_state": raw["desired_state"],
            "location_profile_content": raw["location_profile_content"],
            "threshold_policy_content": raw["threshold_policy_content"],
            "compatibility": raw["compatibility"],
        }
    )
    return LiveShadowConfigurationBundle.model_validate(raw)


def _paired_store(path: Path) -> EdgeOperationalStore:
    store = EdgeOperationalStore(path)
    with store.transaction() as transaction:
        transaction.execute(
            """INSERT INTO agent_installations(
                   agent_installation_id, organization_id, facility_id, site_agent_id,
                   pairing_state, schema_version, created_at, updated_at
               ) VALUES (?, ?, ?, ?, 'PAIRED', 1, ?, ?)""",
            (
                _INSTALLATION_ID,
                _ORGANIZATION_ID,
                _FACILITY_ID,
                _SITE_AGENT_ID,
                "2026-08-23T00:00:00Z",
                "2026-08-23T00:00:00Z",
            ),
        )
        transaction.execute(
            """INSERT INTO cameras(
                   camera_id, agent_installation_id, organization_id, facility_id,
                   schema_version, created_at
               ) VALUES (?, ?, ?, ?, 1, ?)""",
            (
                _CAMERA_ID,
                _INSTALLATION_ID,
                _ORGANIZATION_ID,
                _FACILITY_ID,
                "2026-08-23T00:00:00Z",
            ),
        )
    return store


def _state(store: EdgeOperationalStore, clock: FakeClock | None = None) -> LiveEdgeState:
    return LiveEdgeState(store, now=(clock.now if clock is not None else None))


def _source_test_result(operation_id: str) -> SourceTestResult:
    raw = deepcopy(_fixture()["operations"]["source_test_success"])
    raw["operation_id"] = operation_id
    return SourceTestResult.model_validate(raw)


def _acknowledged_state(store: EdgeOperationalStore, clock: FakeClock) -> tuple[LiveEdgeState, Any]:
    bundle = _bundle()
    state = _state(store, clock)
    state.stage_configuration(bundle)
    state.acknowledge_configuration(
        bundle.semantic_configuration.scope, bundle.configuration_bundle_id
    )
    return state, bundle.semantic_configuration.scope


def _durable_counts(store: EdgeOperationalStore) -> tuple[int, ...]:
    counts: list[int] = []
    for query in (
        "SELECT COUNT(*) FROM live_configuration_applications",
        "SELECT COUNT(*) FROM live_processing_runs",
        "SELECT COUNT(*) FROM live_stream_sessions",
        "SELECT COUNT(*) FROM live_coverage_gaps",
        "SELECT COUNT(*) FROM live_setup_operation_receipts",
        "SELECT COUNT(*) FROM live_camera_operational_state",
    ):
        row = store.fetch_one(query)
        assert row is not None
        counts.append(int(row[0]))
    return tuple(counts)


def test_fresh_store_stages_secret_free_configuration_and_initializes_safe_runtime(
    tmp_path: Path,
) -> None:
    clock = fixed_clock()
    with _paired_store(tmp_path / "edge.db") as store:
        state = _state(store, clock)
        bundle = _bundle()

        state.stage_configuration(bundle)

        snapshot = state.snapshot(bundle.semantic_configuration.scope)
        assert snapshot is not None
        assert snapshot.configuration_bundle_id is None
        assert snapshot.requested_state is DesiredLiveState.PAUSED
        assert snapshot.observed_state == "UNCONFIGURED"
        assert store.fetch_one(
            "SELECT application_state FROM live_configuration_applications"
        ) == ("STAGED",)
        schema = "\n".join(
            str(row[0]) for row in store.fetch_all("SELECT sql FROM sqlite_master WHERE sql IS NOT NULL")
        )
        canary = source_canary("p2009", "RTSP_PASSWORD")
        assert canary not in schema
        assert "credential_value" not in schema
        assert "frame_bytes" not in schema.casefold()


def test_configuration_versions_cannot_downgrade_or_reuse_a_version(
    tmp_path: Path,
) -> None:
    clock = fixed_clock()
    with _paired_store(tmp_path / "edge.db") as store:
        state = _state(store, clock)
        current = _bundle(
            configuration_bundle_id="cfg_" + "e" * 32,
            configuration_version=2,
        )
        state.stage_configuration(current)

        with pytest.raises(LiveStateConflictError, match="monotonically"):
            state.stage_configuration(
                _bundle(
                    configuration_bundle_id="cfg_" + "f" * 32,
                    configuration_version=1,
                )
            )
        with pytest.raises(LiveStateConflictError, match="monotonically"):
            state.stage_configuration(
                _bundle(
                    configuration_bundle_id="cfg_" + "1" * 32,
                    configuration_version=2,
                )
            )

        state.stage_configuration(
            _bundle(
                configuration_bundle_id="cfg_" + "2" * 32,
                configuration_version=3,
            )
        )


def test_pending_setup_receipt_serializes_live_processing_start(tmp_path: Path) -> None:
    clock = fixed_clock()
    with _paired_store(tmp_path / "edge.db") as store:
        state, scope = _acknowledged_state(store, clock)
        state.begin_setup_operation(
            scope=scope,
            operation_id=_OPERATION_ID,
            operation_kind="source_test",
            request_digest="a" * 64,
            requested_at="2026-08-23T00:00:00Z",
            expires_at="2026-08-23T00:01:00Z",
        )

        with pytest.raises(LiveEdgeStateError, match="setup operation"):
            state.start_processing_run(scope, _RUN_ID)

        state.complete_setup_operation(
            _OPERATION_ID, result=_source_test_result(_OPERATION_ID)
        )
        state.start_processing_run(scope, _RUN_ID)


def test_interrupted_setup_receipt_is_reclaimed_only_while_execution_resumes(
    tmp_path: Path,
) -> None:
    clock = fixed_clock()
    with _paired_store(tmp_path / "edge.db") as store:
        state, scope = _acknowledged_state(store, clock)

        def begin() -> LiveSetupOperationState:
            return state.begin_setup_operation(
                scope=scope,
                operation_id=_OPERATION_ID,
                operation_kind="source_test",
                request_digest="a" * 64,
                requested_at="2026-08-23T00:00:00Z",
                expires_at="2026-08-23T00:01:00Z",
            )

        begin()
        state.recover_after_restart()

        # An abandoned interrupted receipt is history, not an active camera
        # claim, so it cannot permanently prevent SHADOW recovery.
        state.start_processing_run(scope, _RUN_ID)
        state.end_stream_session(scope, CoverageGapReason.RECOVERY_RESTART)

        # Re-polling the same exact operation atomically claims it as PENDING;
        # from that point a competing live start is excluded until completion.
        assert begin() is LiveSetupOperationState.PENDING
        with pytest.raises(LiveEdgeStateError, match="setup operation"):
            state.start_processing_run(scope, "run_" + "e" * 32)

        state.complete_setup_operation(
            _OPERATION_ID, result=_source_test_result(_OPERATION_ID)
        )
        state.start_processing_run(scope, "run_" + "e" * 32)


def test_acknowledged_shadow_run_and_session_make_a_single_observation_boundary(
    tmp_path: Path,
) -> None:
    clock = fixed_clock()
    with _paired_store(tmp_path / "edge.db") as store:
        state, scope = _acknowledged_state(store, clock)

        state.start_processing_run(scope, _RUN_ID)
        state.open_stream_session(scope, _STREAM_ID)
        state.record_observed_frame(scope)

        snapshot = state.snapshot(scope)
        assert snapshot is not None
        assert snapshot.observed_state == CameraObservedState.MONITORING.value
        assert snapshot.processing_run_id == _RUN_ID
        assert snapshot.stream_session_id == _STREAM_ID
        assert snapshot.last_observed_at == "2026-08-23T00:00:00Z"
        assert store.fetch_one(
            "SELECT status, tracker_generation FROM live_processing_runs"
        ) == ("STARTED", 1)
        assert store.fetch_one("SELECT ended_at FROM live_stream_sessions") == (None,)


@pytest.mark.parametrize(
    ("reason", "observed"),
    (
        (CoverageGapReason.SOURCE_DECODE_FAILED, CameraObservedState.SHADOW_STARTING.value),
        (CoverageGapReason.PAUSED, CameraObservedState.PAUSED.value),
        (CoverageGapReason.BLOCKED_CONFIGURATION, CameraObservedState.BLOCKED_CONFIGURATION.value),
    ),
)
def test_end_boundary_closes_session_interrupts_run_and_never_infers_coverage(
    tmp_path: Path,
    reason: CoverageGapReason,
    observed: str,
) -> None:
    clock = fixed_clock()
    with _paired_store(tmp_path / "edge.db") as store:
        state, scope = _acknowledged_state(store, clock)
        state.start_processing_run(scope, _RUN_ID)
        state.open_stream_session(scope, _STREAM_ID)
        clock.advance(timedelta(seconds=1))

        state.end_stream_session(scope, reason)

        snapshot = state.snapshot(scope)
        assert snapshot is not None
        assert snapshot.observed_state == observed
        assert snapshot.stream_session_id is None
        assert snapshot.processing_run_id is None
        assert snapshot.last_transition_reason == reason.value
        assert store.fetch_one("SELECT status, finished_at FROM live_processing_runs") == (
            "INTERRUPTED",
            "2026-08-23T00:00:01Z",
        )
        assert store.fetch_one("SELECT ended_at, end_reason FROM live_stream_sessions") == (
            "2026-08-23T00:00:01Z",
            reason.value,
        )
        assert store.fetch_one(
            "SELECT prior_stream_session_id, started_at, ended_at, reason FROM live_coverage_gaps"
        ) == (_STREAM_ID, "2026-08-23T00:00:01Z", None, reason.value)


def test_explicit_pause_cannot_be_recovered_as_monitoring(tmp_path: Path) -> None:
    clock = fixed_clock()
    with _paired_store(tmp_path / "edge.db") as store:
        state, scope = _acknowledged_state(store, clock)
        state.start_processing_run(scope, _RUN_ID)
        state.open_stream_session(scope, _STREAM_ID)
        state.end_stream_session(scope, CoverageGapReason.PAUSED)

        result = state.recover_after_restart()

        snapshot = state.snapshot(scope)
        assert result.sessions_closed == 0
        assert snapshot is not None
        assert snapshot.requested_state is DesiredLiveState.PAUSED
        assert snapshot.acknowledged_state is DesiredLiveState.PAUSED
        assert snapshot.observed_state == CameraObservedState.PAUSED.value
        with pytest.raises(LiveEdgeStateError, match="acknowledged SHADOW"):
            state.start_processing_run(scope, "run_" + "e" * 32)


def test_acknowledged_paused_configuration_is_an_explicit_non_resumable_state(
    tmp_path: Path,
) -> None:
    clock = fixed_clock()
    bundle = _bundle(desired_state=DesiredLiveState.PAUSED)
    with _paired_store(tmp_path / "edge.db") as store:
        state = _state(store, clock)
        state.stage_configuration(bundle)
        state.acknowledge_configuration(bundle.semantic_configuration.scope, bundle.configuration_bundle_id)

        snapshot = state.snapshot(bundle.semantic_configuration.scope)
        assert snapshot is not None
        assert snapshot.requested_state is DesiredLiveState.PAUSED
        assert snapshot.acknowledged_state is DesiredLiveState.PAUSED
        assert snapshot.observed_state == CameraObservedState.PAUSED.value
        assert state.recover_after_restart().sessions_closed == 0
        assert state.snapshot(bundle.semantic_configuration.scope) == snapshot


def test_configuration_replacement_ends_active_observation_before_new_start(tmp_path: Path) -> None:
    clock = fixed_clock()
    replacement = _bundle(
        configuration_bundle_id="cfg_" + "e" * 32,
        configuration_version=2,
    )
    with _paired_store(tmp_path / "edge.db") as store:
        state, scope = _acknowledged_state(store, clock)
        state.start_processing_run(scope, _RUN_ID)
        state.open_stream_session(scope, _STREAM_ID)

        state.stage_configuration(replacement)
        state.acknowledge_configuration(scope, replacement.configuration_bundle_id)

        snapshot = state.snapshot(scope)
        assert snapshot is not None
        assert snapshot.configuration_bundle_id == replacement.configuration_bundle_id
        assert snapshot.observed_state == CameraObservedState.SHADOW_STARTING.value
        assert snapshot.processing_run_id is None
        assert snapshot.stream_session_id is None
        assert store.fetch_one("SELECT end_reason FROM live_stream_sessions") == (
            CoverageGapReason.BLOCKED_CONFIGURATION.value,
        )
        assert store.fetch_one("SELECT reason, ended_at FROM live_coverage_gaps") == (
            CoverageGapReason.BLOCKED_CONFIGURATION.value,
            None,
        )


def test_exact_current_redelivery_preserves_active_monitoring_state(tmp_path: Path) -> None:
    clock = fixed_clock()
    bundle = _bundle()
    scope = bundle.semantic_configuration.scope
    with _paired_store(tmp_path / "edge.db") as store:
        state = _state(store, clock)
        state.stage_configuration(bundle)
        state.acknowledge_configuration(scope, bundle.configuration_bundle_id)
        state.start_processing_run(scope, _RUN_ID)
        state.open_stream_session(scope, _STREAM_ID)
        before = state.snapshot(scope)

        state.acknowledge_configuration(scope, bundle.configuration_bundle_id)

        assert state.snapshot(scope) == before
        assert store.fetch_one(
            "SELECT status, finished_at FROM live_processing_runs WHERE processing_run_id = ?",
            (_RUN_ID,),
        ) == ("STARTED", None)
        assert store.fetch_one(
            "SELECT ended_at, end_reason FROM live_stream_sessions WHERE stream_session_id = ?",
            (_STREAM_ID,),
        ) == (None, None)
        assert store.fetch_one("SELECT COUNT(*) FROM live_coverage_gaps") == (0,)


def test_replacement_closes_processing_run_before_first_stream_frame(tmp_path: Path) -> None:
    clock = fixed_clock()
    original = _bundle()
    replacement = _bundle(
        configuration_bundle_id="cfg_" + "e" * 32,
        configuration_version=2,
    )
    scope = original.semantic_configuration.scope
    with _paired_store(tmp_path / "edge.db") as store:
        state = _state(store, clock)
        state.stage_configuration(original)
        state.acknowledge_configuration(scope, original.configuration_bundle_id)
        state.start_processing_run(scope, _RUN_ID)

        state.stage_configuration(replacement)
        state.acknowledge_configuration(scope, replacement.configuration_bundle_id)

        snapshot = state.snapshot(scope)
        assert snapshot is not None
        assert snapshot.configuration_bundle_id == replacement.configuration_bundle_id
        assert snapshot.observed_state == CameraObservedState.SHADOW_STARTING.value
        assert snapshot.processing_run_id is None
        assert snapshot.stream_session_id is None
        assert store.fetch_one(
            "SELECT status, finished_at FROM live_processing_runs WHERE processing_run_id = ?",
            (_RUN_ID,),
        ) == ("INTERRUPTED", clock.now().isoformat().replace("+00:00", "Z"))
        assert store.fetch_one(
            "SELECT prior_stream_session_id, reason, ended_at FROM live_coverage_gaps"
        ) == (None, CoverageGapReason.BLOCKED_CONFIGURATION.value, None)


def test_blocked_configuration_keeps_only_allowlisted_reason_across_restart(tmp_path: Path) -> None:
    clock = fixed_clock()
    bundle = _bundle()
    with _paired_store(tmp_path / "edge.db") as store:
        state = _state(store, clock)
        state.stage_configuration(bundle)
        state.acknowledge_configuration(
            bundle.semantic_configuration.scope,
            bundle.configuration_bundle_id,
            blocked=True,
            safe_block_code=LiveBlockCode.PROFILE_FRAME_MISMATCH,
        )

        snapshot = state.snapshot(bundle.semantic_configuration.scope)
        assert snapshot is not None
        assert snapshot.observed_state == CameraObservedState.BLOCKED_CONFIGURATION.value
        assert store.fetch_one(
            "SELECT safe_block_code FROM live_configuration_applications"
        ) == (LiveBlockCode.PROFILE_FRAME_MISMATCH.value,)
        assert state.recover_after_restart().sessions_closed == 0
        recovered = state.snapshot(bundle.semantic_configuration.scope)
        assert recovered is not None
        assert recovered.observed_state == (
            CameraObservedState.BLOCKED_CONFIGURATION.value
        )
        with pytest.raises(TypeError, match="allowlisted"):
            state.acknowledge_configuration(
                bundle.semantic_configuration.scope,
                bundle.configuration_bundle_id,
                blocked=True,
                safe_block_code=cast(Any, "unsafe diagnostic"),
            )


@pytest.mark.parametrize(
    ("block_code", "observed"),
    (
        (LiveBlockCode.INFERENCE_UNAVAILABLE, CameraObservedState.INFERENCE_UNAVAILABLE),
        (LiveBlockCode.EVIDENCE_UNAVAILABLE, CameraObservedState.EVIDENCE_UNAVAILABLE),
    ),
)
def test_processing_failure_blocks_exact_configuration_until_fresh_request(
    tmp_path: Path,
    block_code: LiveBlockCode,
    observed: CameraObservedState,
) -> None:
    clock = fixed_clock()
    bundle = _bundle()
    scope = bundle.semantic_configuration.scope
    with _paired_store(tmp_path / "edge.db") as store:
        state = _state(store, clock)
        state.stage_configuration(bundle)
        state.acknowledge_configuration(scope, bundle.configuration_bundle_id)
        state.start_processing_run(scope, _RUN_ID)
        state.open_stream_session(scope, _STREAM_ID)

        state.acknowledge_configuration(
            scope,
            bundle.configuration_bundle_id,
            blocked=True,
            safe_block_code=block_code,
        )

        snapshot = state.snapshot(scope)
        assert snapshot is not None
        assert snapshot.observed_state == observed.value
        assert snapshot.last_transition_reason == observed.value
        assert snapshot.acknowledged_state is None
        assert state.coverage_gaps(scope)[-1].reason is CoverageGapReason(observed.value)
        assert store.fetch_one(
            "SELECT safe_block_code, processing_failure_code "
            "FROM live_configuration_applications WHERE configuration_bundle_id = ?",
            (bundle.configuration_bundle_id,),
        ) == (None, observed.value)
        with pytest.raises(LiveEdgeStateError, match="fresh audited request"):
            state.acknowledge_configuration(scope, bundle.configuration_bundle_id)
        with pytest.raises(LiveEdgeStateError, match="acknowledged SHADOW"):
            state.start_processing_run(scope, "run_" + "d" * 32)

        replacement = _bundle(
            configuration_bundle_id="cfg_" + "e" * 32,
            configuration_version=2,
        )
        state.stage_configuration(replacement)
        state.acknowledge_configuration(scope, replacement.configuration_bundle_id)
        state.start_processing_run(scope, "run_" + "f" * 32)


def test_runtime_failure_cas_cannot_block_a_replacement_configuration(
    tmp_path: Path,
) -> None:
    clock = fixed_clock()
    original = _bundle()
    replacement = _bundle(
        configuration_bundle_id="cfg_" + "e" * 32,
        configuration_version=2,
    )
    scope = original.semantic_configuration.scope
    with _paired_store(tmp_path / "edge.db") as store:
        state = _state(store, clock)
        state.stage_configuration(original)
        state.acknowledge_configuration(scope, original.configuration_bundle_id)
        state.start_processing_run(scope, _RUN_ID)
        state.open_stream_session(scope, _STREAM_ID)
        state.stage_configuration(replacement)
        state.acknowledge_configuration(scope, replacement.configuration_bundle_id)

        blocked = state.block_configuration_if_current(
            scope,
            original.configuration_bundle_id,
            safe_block_code=LiveBlockCode.INFERENCE_UNAVAILABLE,
        )

        snapshot = state.snapshot(scope)
        assert blocked is False
        assert snapshot is not None
        assert snapshot.configuration_bundle_id == replacement.configuration_bundle_id
        assert snapshot.acknowledged_state is DesiredLiveState.SHADOW
        assert snapshot.observed_state == CameraObservedState.SHADOW_STARTING.value
        assert store.fetch_one(
            "SELECT application_state, processing_failure_code "
            "FROM live_configuration_applications WHERE configuration_bundle_id = ?",
            (replacement.configuration_bundle_id,),
        ) == ("ACKNOWLEDGED", None)


def test_processing_start_is_bound_to_the_expected_configuration(tmp_path: Path) -> None:
    clock = fixed_clock()
    original = _bundle()
    replacement = _bundle(
        configuration_bundle_id="cfg_" + "e" * 32,
        configuration_version=2,
    )
    scope = original.semantic_configuration.scope
    with _paired_store(tmp_path / "edge.db") as store:
        state = _state(store, clock)
        state.stage_configuration(original)
        state.acknowledge_configuration(scope, original.configuration_bundle_id)
        state.stage_configuration(replacement)
        state.acknowledge_configuration(scope, replacement.configuration_bundle_id)

        with pytest.raises(LiveEdgeStateError, match="changed before processing start"):
            state.start_processing_run(
                scope,
                _RUN_ID,
                expected_configuration_bundle_id=original.configuration_bundle_id,
            )

        snapshot = state.snapshot(scope)
        assert snapshot is not None
        assert snapshot.configuration_bundle_id == replacement.configuration_bundle_id
        assert snapshot.processing_run_id is None


def test_known_old_configuration_cannot_be_replayed_after_newer_acceptance(
    tmp_path: Path,
) -> None:
    clock = fixed_clock()
    original = _bundle()
    replacement = _bundle(
        configuration_bundle_id="cfg_" + "e" * 32,
        configuration_version=2,
    )
    scope = original.semantic_configuration.scope
    database_path = tmp_path / "edge.db"
    with _paired_store(database_path) as store:
        state = _state(store, clock)
        state.stage_configuration(original)
        state.acknowledge_configuration(scope, original.configuration_bundle_id)
        state.stage_configuration(replacement)
        state.acknowledge_configuration(scope, replacement.configuration_bundle_id)

    with EdgeOperationalStore(database_path) as restarted_store:
        restarted = _state(restarted_store, clock)
        with pytest.raises(LiveStateConflictError, match="superseded"):
            restarted.require_configuration_candidate(original)
        with pytest.raises(LiveStateConflictError, match="superseded"):
            restarted.stage_configuration(original)
        with pytest.raises(LiveStateConflictError, match="superseded"):
            restarted.acknowledge_configuration(scope, original.configuration_bundle_id)

        snapshot = restarted.snapshot(scope)
        assert snapshot is not None
        assert snapshot.configuration_bundle_id == replacement.configuration_bundle_id
        assert snapshot.acknowledged_state is DesiredLiveState.SHADOW


def test_exact_latest_configuration_remains_idempotent_after_restart(tmp_path: Path) -> None:
    clock = fixed_clock()
    bundle = _bundle()
    scope = bundle.semantic_configuration.scope
    database_path = tmp_path / "edge.db"
    with _paired_store(database_path) as store:
        state = _state(store, clock)
        state.stage_configuration(bundle)
        state.acknowledge_configuration(scope, bundle.configuration_bundle_id)

    with EdgeOperationalStore(database_path) as restarted_store:
        restarted = _state(restarted_store, clock)
        restarted.require_configuration_candidate(bundle)
        restarted.stage_configuration(bundle)
        restarted.acknowledge_configuration(scope, bundle.configuration_bundle_id)

        snapshot = restarted.snapshot(scope)
        assert snapshot is not None
        assert snapshot.configuration_bundle_id == bundle.configuration_bundle_id
        assert snapshot.acknowledged_state is DesiredLiveState.SHADOW


def test_restart_closes_unfinished_session_opens_recovery_gap_and_requires_new_ids(
    tmp_path: Path,
) -> None:
    clock = fixed_clock()
    with _paired_store(tmp_path / "edge.db") as store:
        state, scope = _acknowledged_state(store, clock)
        state.start_processing_run(scope, _RUN_ID)
        state.open_stream_session(scope, _STREAM_ID)
        clock.advance(timedelta(seconds=5))

        result = state.recover_after_restart()

        assert result.sessions_closed == 1
        assert result.runs_interrupted == 1
        assert result.gaps_opened == 1
        snapshot = state.snapshot(scope)
        assert snapshot is not None
        assert snapshot.observed_state == CameraObservedState.SHADOW_STARTING.value
        assert snapshot.stream_session_id is None
        assert store.fetch_one("SELECT end_reason FROM live_stream_sessions") == (
            CoverageGapReason.RECOVERY_RESTART.value,
        )
        assert store.fetch_one("SELECT reason, ended_at FROM live_coverage_gaps") == (
            CoverageGapReason.RECOVERY_RESTART.value,
            None,
        )
        state.start_processing_run(scope, "run_" + "e" * 32)
        state.open_stream_session(scope, "stream_" + "f" * 32)
        assert store.fetch_one("SELECT COUNT(*) FROM live_stream_sessions") == (2,)


def test_restart_interrupts_pre_frame_run_and_requires_a_fresh_run_id(
    tmp_path: Path,
) -> None:
    clock = fixed_clock()
    with _paired_store(tmp_path / "edge.db") as store:
        state, scope = _acknowledged_state(store, clock)
        state.start_processing_run(scope, _RUN_ID)
        clock.advance(timedelta(seconds=5))

        result = state.recover_after_restart()

        assert result.sessions_closed == 0
        assert result.runs_interrupted == 1
        assert result.gaps_opened == 1
        snapshot = state.snapshot(scope)
        assert snapshot is not None
        assert snapshot.observed_state == CameraObservedState.SHADOW_STARTING.value
        assert snapshot.processing_run_id is None
        assert snapshot.stream_session_id is None
        assert store.fetch_one(
            "SELECT status, finished_at FROM live_processing_runs"
        ) == ("INTERRUPTED", "2026-08-23T00:00:05Z")
        assert store.fetch_one(
            """SELECT prior_stream_session_id, reason, ended_at
               FROM live_coverage_gaps"""
        ) == (None, CoverageGapReason.RECOVERY_RESTART.value, None)

        fresh_run_id = "run_" + "e" * 32
        state.start_processing_run(scope, fresh_run_id)
        assert state.snapshot(scope).processing_run_id == fresh_run_id  # type: ignore[union-attr]


def test_setup_receipt_converges_duplicate_and_interrupted_operations(tmp_path: Path) -> None:
    clock = fixed_clock()
    bundle = _bundle()
    scope = bundle.semantic_configuration.scope
    request_digest = "a" * 64
    with _paired_store(tmp_path / "edge.db") as store:
        state = _state(store, clock)
        state.stage_configuration(bundle)

        first = state.begin_setup_operation(
            scope=scope,
            operation_id=_OPERATION_ID,
            operation_kind="source_test",
            request_digest=request_digest,
            requested_at="2026-08-23T00:00:00Z",
            expires_at="2026-08-23T00:01:00Z",
        )
        duplicate = state.begin_setup_operation(
            scope=scope,
            operation_id=_OPERATION_ID,
            operation_kind="source_test",
            request_digest=request_digest,
            requested_at="2026-08-23T00:00:00Z",
            expires_at="2026-08-23T00:01:00Z",
        )
        assert first is LiveSetupOperationState.PENDING
        assert duplicate is LiveSetupOperationState.PENDING
        with pytest.raises(LiveStateConflictError):
            state.begin_setup_operation(
                scope=scope,
                operation_id=_OPERATION_ID,
                operation_kind="setup_snapshot",
                request_digest=request_digest,
                requested_at="2026-08-23T00:00:00Z",
                expires_at="2026-08-23T00:01:00Z",
            )

        recovery = state.recover_after_restart()
        assert recovery.operations_interrupted == 1
        assert store.fetch_one("SELECT state FROM live_setup_operation_receipts") == (
            LiveSetupOperationState.INTERRUPTED.value,
        )
        result = _source_test_result(_OPERATION_ID)
        assert state.complete_setup_operation(
            _OPERATION_ID,
            result=result,
        ) is LiveSetupOperationState.SUCCEEDED
        assert state.complete_setup_operation(
            _OPERATION_ID,
            result=result,
        ) is LiveSetupOperationState.SUCCEEDED


def test_setup_receipt_accepts_only_strict_safe_contract_results(tmp_path: Path) -> None:
    clock = fixed_clock()
    bundle = _bundle()
    scope = bundle.semantic_configuration.scope
    canary = source_canary("p2009", "RTSP_PASSWORD")
    with _paired_store(tmp_path / "edge.db") as store:
        state = _state(store, clock)
        state.stage_configuration(bundle)
        state.begin_setup_operation(
            scope=scope,
            operation_id=_OPERATION_ID,
            operation_kind="source_test",
            request_digest="a" * 64,
            requested_at="2026-08-23T00:00:00Z",
            expires_at="2026-08-23T00:01:00Z",
        )
        unsafe = _fixture()["operations"]["source_test_success"]
        unsafe["operation_id"] = _OPERATION_ID
        unsafe["raw_frame_canary"] = canary

        with pytest.raises(ValidationError):
            SourceTestResult.model_validate(unsafe)
        assert state.complete_setup_operation(
            _OPERATION_ID, result=_source_test_result(_OPERATION_ID)
        ) is LiveSetupOperationState.SUCCEEDED
        stored = store.fetch_one("SELECT canonical_result FROM live_setup_operation_receipts")
        assert stored is not None
        assert canary.encode("utf-8") not in bytes(stored[0])


@pytest.mark.parametrize(
    "boundary",
    (
        "after_configuration_stage",
        "after_configuration_acknowledgement",
        "after_processing_run_start",
        "after_stream_session_open",
        "after_stream_session_end",
        "after_setup_operation_begin",
        "after_setup_operation_complete",
        "after_restart_recovery",
    ),
)
def test_every_live_transition_fault_rolls_back_its_single_sqlite_transaction(
    tmp_path: Path,
    boundary: str,
) -> None:
    clock = fixed_clock()
    bundle = _bundle()
    scope = bundle.semantic_configuration.scope
    database = tmp_path / f"{boundary}.db"
    with _paired_store(database) as store:
        state = _state(store, clock)
        state.stage_configuration(bundle)
        state.acknowledge_configuration(scope, bundle.configuration_bundle_id)
        if boundary in {
            "after_stream_session_open",
            "after_stream_session_end",
            "after_restart_recovery",
        }:
            state.start_processing_run(scope, _RUN_ID)
        if boundary in {"after_stream_session_end", "after_restart_recovery"}:
            state.open_stream_session(scope, _STREAM_ID)
        if boundary == "after_setup_operation_complete":
            state.begin_setup_operation(
                scope=scope,
                operation_id=_OPERATION_ID,
                operation_kind="source_test",
                request_digest="a" * 64,
                requested_at="2026-08-23T00:00:00Z",
                expires_at="2026-08-23T00:01:00Z",
            )

        def fail_if_target(current: str) -> None:
            if current == boundary:
                raise RuntimeError("simulated crash")

        failing = LiveEdgeState(store, now=clock.now, fault_hook=fail_if_target)
        before = _durable_counts(store)
        with pytest.raises(RuntimeError, match="simulated crash"):
            if boundary == "after_configuration_stage":
                failing.stage_configuration(_bundle())
            elif boundary == "after_configuration_acknowledgement":
                failing.acknowledge_configuration(scope, bundle.configuration_bundle_id)
            elif boundary == "after_processing_run_start":
                failing.start_processing_run(scope, "run_" + "e" * 32)
            elif boundary == "after_stream_session_open":
                failing.open_stream_session(scope, _STREAM_ID)
            elif boundary == "after_stream_session_end":
                failing.end_stream_session(scope, CoverageGapReason.SOURCE_UNAVAILABLE)
            elif boundary == "after_setup_operation_begin":
                failing.begin_setup_operation(
                    scope=scope,
                    operation_id="op_" + "e" * 32,
                    operation_kind="setup_snapshot",
                    request_digest="b" * 64,
                    requested_at="2026-08-23T00:00:00Z",
                    expires_at="2026-08-23T00:01:00Z",
                )
            elif boundary == "after_setup_operation_complete":
                failing.complete_setup_operation(
                    _OPERATION_ID,
                    result=_source_test_result(_OPERATION_ID),
                )
            else:
                failing.recover_after_restart()

        assert store.fetch_one("SELECT 1") == (1,)
        assert _durable_counts(store) == before
        assert store.fetch_one("SELECT COUNT(*) FROM live_coverage_gaps WHERE ended_at IS NULL") in {
            (0,),
            (1,),
        }


def test_p1_to_p2_upgrade_preserves_existing_outbox_and_creates_live_tables(tmp_path: Path) -> None:
    database = tmp_path / "p1.db"
    connection = sqlite3.connect(database, isolation_level=None)
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        for migration in MIGRATIONS[:11]:
            connection.execute("BEGIN IMMEDIATE")
            migration.apply(MigrationSession(connection.execute))
            connection.execute(
                "INSERT INTO edge_schema_migrations(version, name, applied_at) VALUES (?, ?, ?)",
                (migration.to_version, migration.name, "2026-08-23T00:00:00Z"),
            )
            connection.execute(f"PRAGMA user_version = {migration.to_version}")
            connection.commit()
        connection.execute(
            """INSERT INTO agent_installations(
                   agent_installation_id, organization_id, facility_id, site_agent_id,
                   pairing_state, schema_version, created_at, updated_at
               ) VALUES (?, ?, ?, ?, 'PAIRED', 1, ?, ?)""",
            (_INSTALLATION_ID, _ORGANIZATION_ID, _FACILITY_ID, _SITE_AGENT_ID,
             "2026-08-23T00:00:00Z", "2026-08-23T00:00:00Z"),
        )
        connection.execute(
            """INSERT INTO outbox_operations(
                   outbox_item_id, agent_installation_id, organization_id, facility_id,
                   camera_id, operation_kind, operation_schema_version,
                   referenced_resource_kind, referenced_resource_id, payload_digest,
                   canonical_payload, state, attempt_count, next_attempt_at, created_at,
                   schema_version
               ) VALUES (?, ?, ?, ?, NULL, 'event.lifecycle.v1', 1, 'event', ?, ?, ?,
                         'PENDING', 0, NULL, ?, 1)""",
            ("outbox_" + "e" * 32, _INSTALLATION_ID, _ORGANIZATION_ID, _FACILITY_ID,
             "evt_" + "f" * 32, "a" * 64, b"{}", "2026-08-23T00:00:00Z"),
        )
        connection.commit()
    finally:
        connection.close()

    with EdgeOperationalStore(database) as store:
        assert store.schema_version == CURRENT_SCHEMA_VERSION
        assert store.fetch_one("SELECT state FROM outbox_operations") == ("PENDING",)
        assert store.fetch_one(
            "SELECT name FROM sqlite_master WHERE name = 'live_camera_operational_state'"
        ) == ("live_camera_operational_state",)


def test_incomplete_or_corrupt_live_rows_fail_closed_without_touching_phase1_outbox(
    tmp_path: Path,
) -> None:
    with _paired_store(tmp_path / "edge.db") as store:
        with pytest.raises(sqlite3.IntegrityError), store.transaction() as transaction:
            transaction.execute(
                """INSERT INTO live_camera_operational_state(
                       camera_id, agent_installation_id, organization_id, facility_id,
                       current_configuration_bundle_id, requested_state, acknowledged_state,
                       observed_state, active_processing_run_id, active_stream_session_id,
                       last_observed_at, last_transition_reason, updated_at, schema_version
                   ) VALUES (?, ?, ?, ?, NULL, 'SHADOW', 'SHADOW', 'MONITORING',
                             NULL, NULL, NULL, NULL, ?, 1)""",
                (_CAMERA_ID, _INSTALLATION_ID, _ORGANIZATION_ID, _FACILITY_ID,
                 "2026-08-23T00:00:00Z"),
            )
        assert store.fetch_one("SELECT COUNT(*) FROM outbox_operations") == (0,)


def test_logically_incomplete_monitoring_row_is_blocked_without_mutation(
    tmp_path: Path,
) -> None:
    database = tmp_path / "edge.db"
    with _paired_store(database):
        pass
    # Model one damaged CHECK-constraint row directly.  The existing store
    # integrity boundary must reject it before live recovery could claim that
    # the incomplete row was an observed session.
    connection = sqlite3.connect(database)
    try:
        connection.execute("PRAGMA ignore_check_constraints = ON")
        connection.execute(
            """INSERT INTO live_camera_operational_state(
                   camera_id, agent_installation_id, organization_id, facility_id,
                   current_configuration_bundle_id, requested_state, acknowledged_state,
                   observed_state, active_processing_run_id, active_stream_session_id,
                   last_observed_at, last_transition_reason, updated_at, schema_version
               ) VALUES (?, ?, ?, ?, NULL, 'SHADOW', 'SHADOW', 'MONITORING',
                         NULL, NULL, NULL, NULL, ?, 1)""",
            (_CAMERA_ID, _INSTALLATION_ID, _ORGANIZATION_ID, _FACILITY_ID,
             "2026-08-23T00:00:00Z"),
        )
        connection.commit()
    finally:
        connection.close()

    damaged_bytes = database.read_bytes()
    with pytest.raises(InvalidEdgeSchemaError, match="integrity_check"):
        EdgeOperationalStore(database)
    assert database.read_bytes() == damaged_bytes
