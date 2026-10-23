from __future__ import annotations

import inspect
from pathlib import Path

import pytest
from pydantic import ValidationError

from warehouse_vpc.modeling.contracts import (
    ArtifactReference,
    BodyRegion,
    CanonicalClass,
    FrameReference,
    LabelStatus,
    ObservationReason,
    PixelBox,
    TaskResult,
    TaskResultStatus,
    UncertaintyStatus,
    VisibilityStatus,
    WarehouseModelResultV1,
    WarehouseModelTask,
)
from warehouse_vpc.modeling.model_result_adapter import (
    P4_016A_CLASS_ORDER,
    P4_016A_PIPELINE_ID,
    CandidateAdapterBindingV1,
    CandidateFrameDetectionsV1,
    ModelResultAdapterError,
    RawCandidateDetectionV1,
    TaskNonObservabilityV1,
    adapt_candidate_frame,
)

_ARTIFACT_SHA = "a" * 64
_SOURCE_SHA = "b" * 64


def _artifact(**changes: object) -> ArtifactReference:
    values: dict[str, object] = {
        "artifact_id": "p4-016-candidate-s4016001",
        "artifact_sha256": _ARTIFACT_SHA,
        "pipeline_id": P4_016A_PIPELINE_ID,
        "pipeline_version": 1,
    }
    values.update(changes)
    return ArtifactReference.model_validate(values)


def _binding(**changes: object) -> CandidateAdapterBindingV1:
    values: dict[str, object] = {
        "artifact": _artifact(),
        "source_class_order": P4_016A_CLASS_ORDER,
        "resolved_confidence_threshold": 0.25,
    }
    values.update(changes)
    return CandidateAdapterBindingV1.model_validate(values)


def _frame() -> FrameReference:
    return FrameReference(
        source_asset_sha256=_SOURCE_SHA,
        sequence_id="validation-sequence-1",
        frame_index=7,
        timestamp_ms=280,
        width=640,
        height=480,
    )


def _detection(
    source_class_index: int,
    box: tuple[float, float, float, float],
    *,
    score: float = 0.9,
    source_label: str | None = None,
) -> RawCandidateDetectionV1:
    return RawCandidateDetectionV1(
        source_class_index=source_class_index,
        source_label=(
            P4_016A_CLASS_ORDER[source_class_index]
            if source_label is None
            else source_label
        ),
        score=score,
        box=PixelBox(x1=box[0], y1=box[1], x2=box[2], y2=box[3]),
    )


def _candidate(
    detections: tuple[RawCandidateDetectionV1, ...] = (),
    *,
    artifact_id: str = "p4-016-candidate-s4016001",
    artifact_sha256: str = _ARTIFACT_SHA,
    non_observable_tasks: tuple[TaskNonObservabilityV1, ...] = (),
) -> CandidateFrameDetectionsV1:
    return CandidateFrameDetectionsV1(
        artifact_id=artifact_id,
        artifact_sha256=artifact_sha256,
        frame=_frame(),
        detections=detections,
        non_observable_tasks=non_observable_tasks,
    )


def _tasks(result: WarehouseModelResultV1) -> dict[WarehouseModelTask, TaskResult]:
    return {item.task_id: item for item in result.task_results}


def test_binding_requires_exact_pipeline_and_class_order() -> None:
    with pytest.raises(ValidationError, match="P4-016A pipeline"):
        _binding(artifact=_artifact(pipeline_id="different-adapter"))
    with pytest.raises(ValidationError, match="frozen P4-016 order"):
        _binding(source_class_order=tuple(reversed(P4_016A_CLASS_ORDER)))


def test_empty_frame_is_honest_no_observation_with_unsupported_tracking() -> None:
    result = adapt_candidate_frame(binding=_binding(), candidate=_candidate())
    tasks = _tasks(result)
    for task in tuple(WarehouseModelTask)[:-1]:
        assert tasks[task].status is TaskResultStatus.NO_OBSERVATION
        assert tasks[task].supported_class_ids
    tracking = tasks[WarehouseModelTask.PROCESS_LOCAL_TRACKING]
    assert tracking.status is TaskResultStatus.UNSUPPORTED
    assert tracking.reasons == (ObservationReason.UNSUPPORTED_TASK,)
    assert result.tracker_generation is None
    assert result.observations == ()


def test_every_frozen_source_label_maps_to_its_exact_canonical_class() -> None:
    detections = tuple(
        _detection(index, (10.0 + index, 20.0, 30.0 + index, 60.0))
        for index in range(len(P4_016A_CLASS_ORDER))
    )
    result = adapt_candidate_frame(binding=_binding(), candidate=_candidate(detections))
    mapped = {
        item.label.source_label: item.label.canonical_class_id for item in result.observations
    }
    assert mapped == {label: CanonicalClass(label) for label in P4_016A_CLASS_ORDER}
    assert all(item.label.status is LabelStatus.CANONICAL for item in result.observations)
    tasks = _tasks(result)
    assert tasks[WarehouseModelTask.PEOPLE].status is TaskResultStatus.PRODUCED
    assert tasks[WarehouseModelTask.POWERED_VEHICLES].status is TaskResultStatus.PRODUCED
    assert (
        tasks[WarehouseModelTask.PALLETS_AND_LOAD_UNITS].status
        is TaskResultStatus.PRODUCED
    )
    assert tasks[WarehouseModelTask.CLASS_BOUNDED_OBSTRUCTIONS].status is TaskResultStatus.PRODUCED
    assert tasks[WarehouseModelTask.VISIBLE_PPE].status is TaskResultStatus.UNCERTAIN


@pytest.mark.parametrize("field", ["artifact_id", "artifact_sha256"])
def test_adapter_rejects_changed_candidate_artifact_identity(field: str) -> None:
    candidate = (
        _candidate(artifact_id="changed-candidate")
        if field == "artifact_id"
        else _candidate(artifact_sha256="c" * 64)
    )
    with pytest.raises(ModelResultAdapterError, match="artifact identity changed"):
        adapt_candidate_frame(binding=_binding(), candidate=candidate)


def test_adapter_rejects_disagreement_between_class_index_and_label() -> None:
    detection = _detection(0, (10.0, 10.0, 20.0, 30.0), source_label="forklift")
    with pytest.raises(ModelResultAdapterError, match="index and label disagree"):
        adapt_candidate_frame(binding=_binding(), candidate=_candidate((detection,)))


def test_candidate_rejects_boxes_outside_exact_frame_space() -> None:
    detection = _detection(0, (10.0, 10.0, 641.0, 30.0))
    with pytest.raises(ValidationError, match="escaped the declared frame"):
        _candidate((detection,))


def test_candidate_rejects_exact_duplicate_detections() -> None:
    detection = _detection(0, (10.0, 10.0, 20.0, 30.0))
    with pytest.raises(ValidationError, match="duplicate candidate detections"):
        _candidate((detection, detection))


def test_output_is_deterministic_when_framework_detection_order_changes() -> None:
    detections = (
        _detection(1, (300.0, 100.0, 400.0, 300.0), score=0.83),
        _detection(0, (100.0, 50.0, 240.0, 450.0), score=0.92),
        _detection(6, (130.0, 60.0, 190.0, 130.0), score=0.81),
    )
    first = adapt_candidate_frame(binding=_binding(), candidate=_candidate(detections))
    second = adapt_candidate_frame(
        binding=_binding(), candidate=_candidate(tuple(reversed(detections)))
    )
    assert first.canonical_bytes() == second.canonical_bytes()
    assert first.content_digest == second.content_digest


def test_low_confidence_is_preserved_as_uncertain_not_silently_dropped() -> None:
    detection = _detection(0, (10.0, 10.0, 20.0, 30.0), score=0.24)
    result = adapt_candidate_frame(binding=_binding(), candidate=_candidate((detection,)))
    observation = result.observations[0]
    assert observation.uncertainty.status is UncertaintyStatus.UNCERTAIN
    assert observation.uncertainty.reasons == (ObservationReason.LOW_CONFIDENCE,)
    task = _tasks(result)[WarehouseModelTask.PEOPLE]
    assert task.status is TaskResultStatus.UNCERTAIN
    assert task.reasons == (ObservationReason.LOW_CONFIDENCE,)


def test_frame_edge_detection_is_truncated_and_uncertain() -> None:
    detection = _detection(1, (0.0, 10.0, 100.0, 200.0))
    result = adapt_candidate_frame(binding=_binding(), candidate=_candidate((detection,)))
    observation = result.observations[0]
    assert observation.visibility.status is VisibilityStatus.PARTIALLY_VISIBLE
    assert observation.visibility.reasons == (ObservationReason.TRUNCATED,)
    assert observation.uncertainty.reasons == (ObservationReason.TRUNCATED,)


def test_unmapped_detector_output_cannot_claim_any_task_or_clear_scene() -> None:
    detection = _detection(
        len(P4_016A_CLASS_ORDER),
        (10.0, 10.0, 20.0, 30.0),
        source_label="mystery-object",
    )
    result = adapt_candidate_frame(binding=_binding(), candidate=_candidate((detection,)))
    observation = result.observations[0]
    assert observation.label.status is LabelStatus.UNMAPPED
    assert observation.task_ids == ()
    assert observation.uncertainty.reasons == (ObservationReason.UNMAPPED_CLASS,)
    tasks = _tasks(result)
    for task in tuple(WarehouseModelTask)[:-1]:
        assert tasks[task].status is TaskResultStatus.UNCERTAIN
        assert ObservationReason.UNMAPPED_CLASS in tasks[task].reasons


def test_ppe_association_is_candidate_only_and_requires_spatial_region_support() -> None:
    person = _detection(0, (100.0, 20.0, 300.0, 460.0), score=0.95)
    hard_hat = _detection(6, (140.0, 30.0, 220.0, 110.0), score=0.85)
    result = adapt_candidate_frame(
        binding=_binding(), candidate=_candidate((person, hard_hat))
    )
    assert len(result.person_regions) == len(BodyRegion)
    assert all(
        item.visibility.status is VisibilityStatus.UNKNOWN
        and item.visibility.reasons == (ObservationReason.UNSUPPORTED_VIEW,)
        for item in result.person_regions
    )
    assert len(result.ppe_associations) == 1
    association = result.ppe_associations[0]
    assert association.relevant_region is BodyRegion.HEAD
    assert association.uncertainty.status is UncertaintyStatus.UNCERTAIN
    assert association.uncertainty.reasons == (ObservationReason.UNSUPPORTED_VIEW,)
    assert _tasks(result)[WarehouseModelTask.VISIBLE_PPE].status is TaskResultStatus.UNCERTAIN
    assert b"missing-ppe" not in result.canonical_bytes()
    assert b"compliant" not in result.canonical_bytes()


def test_ppe_item_outside_person_region_is_not_associated() -> None:
    person = _detection(0, (100.0, 20.0, 300.0, 460.0))
    hard_hat = _detection(6, (400.0, 300.0, 450.0, 350.0))
    result = adapt_candidate_frame(
        binding=_binding(), candidate=_candidate((person, hard_hat))
    )
    assert result.ppe_associations == ()


def test_non_observable_task_cannot_carry_conflicting_detection() -> None:
    override = TaskNonObservabilityV1(
        task_id=WarehouseModelTask.PEOPLE,
        reasons=(ObservationReason.MOTION_BLUR,),
    )
    person = _detection(0, (100.0, 20.0, 300.0, 460.0))
    with pytest.raises(ModelResultAdapterError, match="non-observable task"):
        adapt_candidate_frame(
            binding=_binding(),
            candidate=_candidate((person,), non_observable_tasks=(override,)),
        )


def test_non_observable_task_is_distinct_from_no_observation() -> None:
    override = TaskNonObservabilityV1(
        task_id=WarehouseModelTask.POWERED_VEHICLES,
        reasons=(ObservationReason.LIGHTING, ObservationReason.MOTION_BLUR),
    )
    result = adapt_candidate_frame(
        binding=_binding(), candidate=_candidate(non_observable_tasks=(override,))
    )
    task = _tasks(result)[WarehouseModelTask.POWERED_VEHICLES]
    assert task.status is TaskResultStatus.NOT_OBSERVABLE
    assert task.reasons == (ObservationReason.LIGHTING, ObservationReason.MOTION_BLUR)


def test_non_observability_rejects_non_visibility_reasons() -> None:
    with pytest.raises(ValidationError, match="visibility reason"):
        TaskNonObservabilityV1(
            task_id=WarehouseModelTask.PEOPLE,
            reasons=(ObservationReason.LOW_CONFIDENCE,),
        )


def test_adapter_source_has_no_torch_or_ultralytics_dependency() -> None:
    import warehouse_vpc.modeling.model_result_adapter as adapter

    source = Path(inspect.getfile(adapter)).read_text(encoding="utf-8")
    assert "import torch" not in source
    assert "import ultralytics" not in source
    assert "from ultralytics" not in source
