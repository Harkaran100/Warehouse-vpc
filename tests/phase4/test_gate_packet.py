from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from warehouse_vpc.modeling.contracts import CanonicalClass, WarehouseModelTask
from warehouse_vpc.modeling.final_data_disposition import _current_p4_013_disposition_template
from warehouse_vpc.modeling.gate_packet import (
    ConfidenceMethod,
    EvidenceRole,
    ExperimentKind,
    GatePacketState,
    P4014GatePacketV1,
    build_proposed_p4_014_gate_packet,
)

_P4_013_RUNNER = "6e0c4de971c00a7454d86eab03b0f82e83eba4000e12ef5746ebab6b37df4644"
_P4_014_RUNNER = "f" * 64


def _packet() -> P4014GatePacketV1:
    disposition = _current_p4_013_disposition_template(_P4_013_RUNNER)
    assert disposition.content_digest == (
        "7a6c3a9495a34dacfc14e9db6fd87a01908235733f8915d00bde2fc98012e599"
    )
    return build_proposed_p4_014_gate_packet(
        disposition, gate_packet_runner_sha256=_P4_014_RUNNER
    )


def _payload() -> dict[str, object]:
    return _packet().model_dump(mode="json")


def test_packet_is_a_non_authorizing_proposal_bound_to_exact_current_evidence() -> None:
    packet = _packet()

    assert packet.state is GatePacketState.PROPOSED
    assert packet.bindings.p4_013_report.sha256 == (
        "7a6c3a9495a34dacfc14e9db6fd87a01908235733f8915d00bde2fc98012e599"
    )
    assert packet.bindings.p4_013_report.byte_size == 6_523
    assert packet.bindings.p4_013_runner_bundle_sha256 == _P4_013_RUNNER
    assert packet.bindings.yolo26s_artifact.sha256 == (
        "646f8bc3fe0a656803d95c294f7852321748cb29d13466a1af8862e2db384a1b"
    )
    assert packet.g4_gates_required is True
    assert packet.g4_gates_granted is False
    assert packet.g4_final_data_required is True
    assert packet.g4_train_required is True
    assert packet.baseline_execution_authorized is False
    assert packet.training_authorized is False
    assert packet.tracker_qualification_authorized is False
    assert packet.blind_final_access_authorized is False
    assert packet.paid_compute_authorized is False
    assert all(not item.execution_authorized for item in packet.experiments)
    assert packet.current_evidence.target_complete_development_evaluation_available is False
    assert packet.current_evidence.qualified_negative_record_count == 0
    assert packet.current_evidence.qualifying_temporal_sequence_count == 0
    assert packet.current_evidence.qualifying_temporal_track_count == 0
    assert packet.current_evidence.blind_final_eligible_record_count == 0


def test_packet_covers_exact_supported_and_unsupported_class_boundary() -> None:
    packet = _packet()
    by_task = {item.task_id: item for item in packet.task_gates}

    assert by_task[WarehouseModelTask.PEOPLE].classes == (CanonicalClass.PERSON,)
    assert by_task[WarehouseModelTask.POWERED_VEHICLES].classes == (
        CanonicalClass.FORKLIFT,
        CanonicalClass.MOBILE_INDUSTRIAL_ROBOT,
    )
    assert by_task[WarehouseModelTask.PALLETS_AND_LOAD_UNITS].classes == (
        CanonicalClass.PALLET,
        CanonicalClass.SMALL_LOAD_CARRIER,
    )
    assert by_task[WarehouseModelTask.VISIBLE_PPE].classes == (
        CanonicalClass.EYE_PROTECTION,
        CanonicalClass.HARD_HAT,
        CanonicalClass.HIGH_VISIBILITY_GARMENT,
        CanonicalClass.PROTECTIVE_GLOVES,
        CanonicalClass.SAFETY_FOOTWEAR,
    )
    assert by_task[WarehouseModelTask.CLASS_BOUNDED_OBSTRUCTIONS].classes == (
        CanonicalClass.CART,
        CanonicalClass.LADDER,
    )
    assert packet.unsupported_classes == (
        CanonicalClass.HEARING_PROTECTION,
        CanonicalClass.POWERED_PALLET_TRUCK,
    )


def test_numeric_gates_preserve_task_error_costs_and_independent_denominators() -> None:
    packet = _packet()
    by_task = {item.task_id: item for item in packet.task_gates}

    for task in (WarehouseModelTask.PEOPLE, WarehouseModelTask.POWERED_VEHICLES):
        gate = by_task[task]
        assert gate.minimum_precision_basis_points == 9_000
        assert gate.minimum_recall_basis_points == 9_000
        assert gate.minimum_independent_groups_per_class == 75
        assert gate.minimum_eligible_truth_per_class == 100
        assert gate.minimum_eligible_predictions_per_class == 100

    assert by_task[WarehouseModelTask.PALLETS_AND_LOAD_UNITS].minimum_recall_basis_points == 9_000
    assert by_task[WarehouseModelTask.VISIBLE_PPE].minimum_recall_basis_points == 8_500
    assert by_task[WarehouseModelTask.CLASS_BOUNDED_OBSTRUCTIONS].minimum_recall_basis_points == 9_000
    assert all(item.maximum_calibration_ece_basis_points == 1_000 for item in packet.task_gates)
    assert len(packet.critical_slices) == 22
    assert all(item.minimum_independent_groups >= 30 for item in packet.critical_slices)
    assert all(item.every_applicable_class_must_pass for item in packet.critical_slices)
    assert packet.confidence.primary_method is ConfidenceMethod.GROUPED_PERCENTILE_BOOTSTRAP
    assert packet.confidence.confidence_level_basis_points == 9_500
    assert packet.confidence.bootstrap_resamples == 10_000
    assert packet.confidence.duration_rate_method is ConfidenceMethod.EXACT_POISSON_RATE
    assert (
        packet.confidence.one_trial_per_group_method
        is ConfidenceMethod.WILSON_INDEPENDENT_TRIAL
    )
    assert packet.confidence.point_estimate_alone_may_pass is False
    assert packet.ppe_decisions.every_ppe_class_must_pass_separately is True
    assert packet.required_slice_reporting.detection_dimensions == (
        "capture-origin-real-synthetic",
        "crowding-level",
        "lighting-condition",
        "negative-scene-type",
        "object-area-band",
        "occlusion-level",
        "source-id",
        "truncation-level",
        "viewpoint",
        "visibility-state",
        "warehouse-subtype",
    )
    assert packet.required_slice_reporting.temporal_dimensions == (
        "duration-band",
        "entry-exit-state",
        "motion-state",
        "recovery-state",
        "source-interruption-state",
    )
    assert packet.required_slice_reporting.every_eligible_cell_reported is True
    assert packet.required_slice_reporting.insufficient_cells_may_be_merged_away is False


def test_data_minimums_do_not_relabel_current_unknowns_as_evidence() -> None:
    packet = _packet()

    assert packet.negative_minimum.exact_target_completeness_required is True
    assert packet.negative_minimum.unknown_may_mean_absent is False
    assert packet.negative_minimum.minimum_independent_source_groups == 50
    assert packet.negative_minimum.minimum_verified_negative_duration_milliseconds == 7_200_000
    assert packet.temporal_minimum.minimum_independent_sequences == 30
    assert packet.temporal_minimum.minimum_ground_truth_tracks == 100
    assert packet.temporal_minimum.minimum_reset_recovery_cases == 10
    assert packet.temporal_minimum.cross_session_identity_allowed is False
    assert packet.blind_final_minimum.previous_developer_access_count == 0
    assert packet.blind_final_minimum.permitted_data_bearing_attempts == 1
    assert packet.blind_final_minimum.data_bearing_failure_consumes_access is True
    assert packet.unresolved_gap_codes == (
        "complete-development-evaluation-evidence-unavailable",
        "hard-negative-evidence-unavailable",
        "independent-final-test-unavailable",
        "model-result-ppe-association-adapter-unavailable",
        "partial-label-loss-adapter-unavailable",
        "temporal-tracking-evidence-unavailable",
    )
    assert packet.decision_behavior.missing_scope_denominator_bound_or_evidence == (
        "INSUFFICIENT_EVIDENCE"
    )
    assert packet.decision_behavior.adequately_powered_threshold_breach == "FAIL"
    assert packet.decision_behavior.every_required_gate_met == "PASS"
    assert packet.decision_behavior.unsupported_task_or_class == "UNSUPPORTED"
    assert packet.decision_behavior.baseline_without_shared_task_boundary == "NOT_COMPARABLE"
    assert packet.decision_behavior.aggregate_may_override_required_failure is False
    assert packet.decision_behavior.zero_denominator_may_mean_zero_error is False


def test_experiment_matrix_is_bounded_and_contains_every_planned_stage() -> None:
    packet = _packet()
    by_kind = {item.kind: item for item in packet.experiments}

    assert set(by_kind) == set(ExperimentKind)
    assert by_kind[ExperimentKind.BASELINE_EVALUATION].required_evidence == (
        EvidenceRole.COMPLETE_DEVELOPMENT_EVALUATION,
    )
    assert set(
        by_kind[ExperimentKind.MODEL_RESULT_ADAPTER_QUALIFICATION].required_evidence
    ) == {
        EvidenceRole.COMPLETE_DEVELOPMENT_EVALUATION,
        EvidenceRole.TRAINED_CANDIDATE,
    }
    training = by_kind[ExperimentKind.SMALL_CANDIDATE_TRAINING]
    assert training.seed_values == (4_016_001, 4_016_002, 4_016_003)
    assert training.maximum_runs == 3
    assert training.maximum_attempts_per_run == 12
    assert training.maximum_epochs_per_run == 80
    assert training.network_access_allowed is False
    assert training.paid_compute_allowed is False
    assert set(training.required_evidence) == {
        EvidenceRole.HARD_NEGATIVE,
        EvidenceRole.POSITIVE_DEVELOPMENT,
    }
    final = by_kind[ExperimentKind.BLIND_FINAL_EVALUATION]
    assert final.maximum_runs == 1
    assert final.maximum_attempts_per_run == 1
    assert final.blind_final_access is True
    assert final.execution_authorized is False
    assert packet.local_training.platform_os == "darwin"
    assert packet.local_training.platform_architecture == "arm64"
    assert packet.local_training.accelerator == "mps"
    assert packet.local_training.batch_size == 4
    assert packet.local_training.maximum_epochs_per_run == training.maximum_epochs_per_run
    assert (
        packet.local_training.maximum_wall_time_seconds_per_attempt
        == training.maximum_wall_time_seconds_per_attempt
    )
    assert packet.local_training.maximum_attempts_per_run == training.maximum_attempts_per_run
    assert packet.local_training.maximum_resident_bytes == 12 * 1024**3
    assert packet.local_training.maximum_run_artifact_bytes == 50 * 1024**3
    assert packet.local_training.sample_composing_augmentation_allowed is False
    assert packet.local_training.dataset_cache_in_memory is False


def test_repeatability_regression_and_export_rules_are_not_best_run_only() -> None:
    packet = _packet()

    assert packet.repeatability.required_training_seed_count == 3
    assert packet.repeatability.every_seed_reported is True
    assert packet.repeatability.required_native_inference_reruns == 2
    assert packet.repeatability.native_prediction_bytes_must_match is True
    assert packet.regression.maximum_critical_metric_degradation_basis_points == 200
    assert packet.regression.maximum_unsafe_decision_degradation_basis_points == 0
    assert packet.regression.aggregate_gain_may_offset_critical_regression is False
    assert packet.export_equivalence.minimum_frames == 500
    assert packet.export_equivalence.maximum_box_coordinate_delta_pixels == 1
    assert packet.export_equivalence.allowed_class_differences == 0
    assert packet.export_equivalence.allowed_missing_or_extra_objects == 0


def test_canonical_round_trip_and_digest_are_stable() -> None:
    packet = _packet()
    raw = packet.canonical_bytes()

    assert P4014GatePacketV1.from_json(raw) == packet
    assert packet.content_digest == _packet().content_digest
    with pytest.raises(ValueError, match="canonical"):
        P4014GatePacketV1.from_json(json.dumps(packet.model_dump(mode="json")))
    with pytest.raises(ValueError):
        P4014GatePacketV1.from_json(
            raw.replace(b'"schema_version":1', b'"schema_version":1,"schema_version":1', 1)
        )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("g4_gates_granted", True),
        ("baseline_execution_authorized", True),
        ("training_authorized", True),
        ("tracker_qualification_authorized", True),
        ("blind_final_access_authorized", True),
        ("paid_compute_authorized", True),
    ],
)
def test_proposal_cannot_grant_execution_authority(field: str, value: bool) -> None:
    payload = _payload()
    payload[field] = value
    with pytest.raises(ValidationError):
        P4014GatePacketV1.model_validate(payload)


def test_packet_rejects_dropped_gaps_tasks_and_experiments() -> None:
    for collection in ("unresolved_gap_codes", "task_gates", "experiments"):
        payload = _payload()
        values = payload[collection]
        assert isinstance(values, list)
        values.pop()
        with pytest.raises(ValidationError):
            P4014GatePacketV1.model_validate(payload)


def test_packet_rejects_an_unsupported_class_as_a_passing_gate() -> None:
    payload = _payload()
    task_gates = payload["task_gates"]
    assert isinstance(task_gates, list)
    vehicle = next(
        item for item in task_gates if isinstance(item, dict) and item["task_id"] == "T4-02"
    )
    assert isinstance(vehicle, dict)
    classes = vehicle["classes"]
    assert isinstance(classes, list)
    classes.append("powered-pallet-truck")
    with pytest.raises(ValidationError):
        P4014GatePacketV1.model_validate(payload)


@pytest.mark.parametrize(
    ("section", "field", "value"),
    [
        ("confidence", "one_sided_release_bounds_required", 1),
        ("ppe_decisions", "every_ppe_class_must_pass_separately", 1),
        ("detection_metrics", "ap50_only_may_pass", 0),
        ("negative_minimum", "exact_target_completeness_required", 1),
        ("temporal_minimum", "maximum_reset_state_errors", False),
        ("blind_final_minimum", "previous_developer_access_count", False),
        ("regression", "maximum_unsafe_decision_degradation_basis_points", False),
        ("repeatability", "native_prediction_bytes_must_match", 1),
        ("export_equivalence", "allowed_class_differences", False),
        ("local_training", "maximum_epochs_per_run", True),
        ("development_evaluation_minimum", "target_complete_annotations_required", 1),
        ("required_slice_reporting", "every_eligible_cell_reported", 1),
        ("current_evidence", "qualified_negative_record_count", False),
        ("decision_behavior", "zero_denominator_may_mean_zero_error", 0),
    ],
)
def test_packet_rejects_boolean_integer_substitution(
    section: str, field: str, value: bool | int
) -> None:
    payload = _payload()
    nested = payload[section]
    assert isinstance(nested, dict)
    nested[field] = value
    with pytest.raises(ValidationError):
        P4014GatePacketV1.model_validate(payload)


def test_builder_rejects_any_other_p4_013_identity() -> None:
    disposition = _current_p4_013_disposition_template("a" * 64)
    with pytest.raises(ValueError, match="exact insufficient"):
        build_proposed_p4_014_gate_packet(
            disposition, gate_packet_runner_sha256=_P4_014_RUNNER
        )
