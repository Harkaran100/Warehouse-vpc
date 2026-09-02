from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from typing import Any, cast

import pytest
from pydantic import ValidationError

from warehouse_vpc.modeling import (
    APPROVED_PRESET_MODEL_TASKS,
    CANONICAL_CLASS_PARENTS,
    TASK_CLASS_BOUNDARIES,
    WAREHOUSE_MODEL_RESULT_SCHEMA_VERSION,
    WAREHOUSE_ONTOLOGY_ID,
    WAREHOUSE_ONTOLOGY_VERSION,
    CanonicalClass,
    LabelObservation,
    LabelStatus,
    ObservationReason,
    TaskResult,
    TaskResultStatus,
    UncertaintyAssessment,
    UncertaintyStatus,
    UnsupportedWarehouseModelResultVersion,
    VisibilityAssessment,
    VisibilityStatus,
    WarehouseModelResultV1,
    WarehouseModelTask,
    is_subtype,
)

_FIXTURE = Path(__file__).parent / "fixtures" / "model_result_v1.json"


def _document() -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(_FIXTURE.read_text(encoding="utf-8")))


def _result(document: dict[str, Any] | None = None) -> WarehouseModelResultV1:
    return WarehouseModelResultV1.model_validate(_document() if document is None else document)


def test_v1_fixture_round_trips_through_strict_json() -> None:
    raw = _FIXTURE.read_text(encoding="utf-8")
    result = WarehouseModelResultV1.from_json(raw)

    assert result.schema_version == WAREHOUSE_MODEL_RESULT_SCHEMA_VERSION
    assert result.artifact.ontology_id == WAREHOUSE_ONTOLOGY_ID
    assert result.artifact.ontology_version == WAREHOUSE_ONTOLOGY_VERSION
    assert result.model_dump(mode="json") == _document()
    assert WarehouseModelResultV1.from_json(result.canonical_bytes()) == result


def test_v1_golden_digest_preserves_backward_compatibility() -> None:
    assert _result().content_digest == (
        "66d4bf0b27a20502eac49ae2259404f70e73706cd77a8d87fc4499227c445cdf"
    )


def test_canonicalization_normalizes_semantically_unordered_collections() -> None:
    baseline = _result()
    reordered = _document()
    reordered["task_results"].reverse()
    for task in reordered["task_results"]:
        task["supported_class_ids"].reverse()
    reordered["observations"].reverse()
    reordered["tracks"].reverse()

    normalized = _result(reordered)

    assert normalized == baseline
    assert normalized.canonical_bytes() == baseline.canonical_bytes()
    assert normalized.content_digest == baseline.content_digest


def test_contract_is_frozen_and_rejects_unknown_fields() -> None:
    result = _result()
    with pytest.raises(ValidationError, match="frozen"):
        result.tracker_generation = 3

    document = _document()
    document["unexpected"] = "not-allowed"
    with pytest.raises(ValidationError, match="extra_forbidden"):
        _result(document)


def test_future_or_missing_schema_version_is_rejected() -> None:
    document = _document()
    document["schema_version"] = 2
    with pytest.raises(UnsupportedWarehouseModelResultVersion):
        WarehouseModelResultV1.from_json(json.dumps(document))

    document.pop("schema_version")
    with pytest.raises(UnsupportedWarehouseModelResultVersion):
        WarehouseModelResultV1.from_json(json.dumps(document))


def test_every_approved_preset_maps_only_to_observable_model_tasks() -> None:
    tracking = WarehouseModelTask.PROCESS_LOCAL_TRACKING
    people = WarehouseModelTask.PEOPLE
    vehicles = WarehouseModelTask.POWERED_VEHICLES
    loads = WarehouseModelTask.PALLETS_AND_LOAD_UNITS
    ppe = WarehouseModelTask.VISIBLE_PPE
    obstructions = WarehouseModelTask.CLASS_BOUNDED_OBSTRUCTIONS
    assert APPROVED_PRESET_MODEL_TASKS == {
        "P-01": (people, tracking),
        "P-03": (vehicles, tracking),
        "P-04": (people, tracking),
        "P-05": (people, vehicles, tracking),
        "P-06": (people, vehicles, tracking),
        "P-07": (vehicles, tracking),
        "P-08": (vehicles, loads, obstructions, tracking),
        "P-10": (people, ppe, tracking),
        "P-19": (loads, tracking),
        "P-22": (vehicles, tracking),
    }


def test_ontology_has_bounded_subtypes_and_no_rule_result_classes() -> None:
    assert is_subtype(CanonicalClass.FORKLIFT, CanonicalClass.POWERED_VEHICLE)
    assert is_subtype(CanonicalClass.PALLET, CanonicalClass.LOAD_UNIT)
    assert is_subtype(CanonicalClass.HARD_HAT, CanonicalClass.PPE_ITEM)
    assert is_subtype(CanonicalClass.CART, CanonicalClass.OBSTRUCTION_OBJECT)
    assert not is_subtype(CanonicalClass.PERSON, CanonicalClass.POWERED_VEHICLE)
    assert not {
        "zone-membership",
        "dwell",
        "queue",
        "proximity",
        "missing-ppe",
        "blocked-egress",
    }.intersection(item.value for item in CanonicalClass)
    assert TASK_CLASS_BOUNDARIES[WarehouseModelTask.CLASS_BOUNDED_OBSTRUCTIONS].isdisjoint(
        TASK_CLASS_BOUNDARIES[WarehouseModelTask.POWERED_VEHICLES]
        | TASK_CLASS_BOUNDARIES[WarehouseModelTask.PALLETS_AND_LOAD_UNITS]
    )
    detection_tasks = tuple(WarehouseModelTask)[:-1]
    detection_classes = [
        class_id
        for task in detection_tasks
        for class_id in TASK_CLASS_BOUNDARIES[task]
    ]
    assert len(detection_classes) == len(set(detection_classes))
    assert set(detection_classes) == set(CANONICAL_CLASS_PARENTS) - {
        CanonicalClass.PPE_ITEM,
        CanonicalClass.OBSTRUCTION_OBJECT,
    }


def test_abstract_class_and_wrong_task_assignment_are_rejected() -> None:
    document = _document()
    observation = document["observations"][0]
    observation["label"]["canonical_class_id"] = "ppe-item"
    with pytest.raises(ValidationError, match="abstract ontology"):
        _result(document)

    document = _document()
    document["observations"][2]["task_ids"] = ["T4-02"]
    with pytest.raises(ValidationError, match="outside an assigned task"):
        _result(document)


def test_unknown_unmapped_and_canonical_labels_remain_distinct() -> None:
    canonical = LabelObservation(
        status=LabelStatus.CANONICAL,
        canonical_class_id=CanonicalClass.PERSON,
    )
    unknown = LabelObservation(status=LabelStatus.UNKNOWN)
    unmapped = LabelObservation(status=LabelStatus.UNMAPPED, source_label="Source Class 17")

    assert canonical.canonical_class_id is CanonicalClass.PERSON
    assert unknown.canonical_class_id is None and unknown.source_label is None
    assert unmapped.canonical_class_id is None and unmapped.source_label == "Source Class 17"

    with pytest.raises(ValidationError, match="unmapped label"):
        LabelObservation(status=LabelStatus.UNMAPPED)
    with pytest.raises(ValidationError, match="unknown label"):
        LabelObservation(status=LabelStatus.UNKNOWN, source_label="guessed")
    with pytest.raises(ValidationError, match="string_pattern_mismatch"):
        LabelObservation(status=LabelStatus.UNMAPPED, source_label="unsafe\nlabel")

    document = _document()
    document["observations"].append(
        {
            "observation_id": "obs-unmapped",
            "label": {
                "status": "UNMAPPED",
                "canonical_class_id": None,
                "source_label": "Source Class 17",
            },
            "task_ids": [],
            "score": 0.61,
            "box": {"x1": 2.0, "y1": 4.0, "x2": 12.0, "y2": 20.0},
            "visibility": {"status": "VISIBLE", "reasons": []},
            "uncertainty": {
                "status": "UNCERTAIN",
                "reasons": ["UNMAPPED_CLASS"],
            },
        }
    )
    preserved = _result(document).observations[-1]
    assert preserved.label.status is LabelStatus.UNMAPPED
    assert preserved.task_ids == ()


def test_visibility_and_uncertainty_require_honest_reasons() -> None:
    assert VisibilityAssessment(
        status=VisibilityStatus.NOT_OBSERVABLE,
        reasons=(ObservationReason.OUT_OF_FRAME,),
    ).status is VisibilityStatus.NOT_OBSERVABLE
    assert UncertaintyAssessment(
        status=UncertaintyStatus.UNCERTAIN,
        reasons=(ObservationReason.LOW_CONFIDENCE,),
    ).status is UncertaintyStatus.UNCERTAIN

    with pytest.raises(ValidationError, match="requires at least one"):
        VisibilityAssessment(status=VisibilityStatus.PARTIALLY_VISIBLE)
    with pytest.raises(ValidationError, match="requires at least one"):
        UncertaintyAssessment(status=UncertaintyStatus.UNCERTAIN)
    with pytest.raises(ValidationError, match="cannot carry"):
        UncertaintyAssessment(
            status=UncertaintyStatus.RESOLVED,
            reasons=(ObservationReason.LOW_CONFIDENCE,),
        )


def test_unsupported_task_is_explicit_and_cannot_carry_outputs() -> None:
    task = TaskResult(
        task_id=WarehouseModelTask.POWERED_VEHICLES,
        status=TaskResultStatus.UNSUPPORTED,
        reasons=(ObservationReason.UNSUPPORTED_TASK,),
    )
    assert task.supported_class_ids == ()

    document = _document()
    document["task_results"][1] = task.model_dump(mode="json")
    assert _result(document).task_results[1].status is TaskResultStatus.UNSUPPORTED

    document["observations"].append(
        {
            "observation_id": "obs-forklift",
            "label": {
                "status": "CANONICAL",
                "canonical_class_id": "forklift",
                "source_label": None,
            },
            "task_ids": ["T4-02"],
            "score": 0.75,
            "box": {"x1": 400.0, "y1": 200.0, "x2": 600.0, "y2": 500.0},
            "visibility": {"status": "VISIBLE", "reasons": []},
            "uncertainty": {"status": "RESOLVED", "reasons": []},
        }
    )
    with pytest.raises(ValidationError, match="task output conflicts"):
        _result(document)


def test_not_observable_is_distinct_from_no_observation() -> None:
    document = _document()
    document["task_results"][1]["status"] = "NOT_OBSERVABLE"
    document["task_results"][1]["reasons"] = ["OUT_OF_FRAME"]
    result = _result(document)

    assert result.task_results[1].status is TaskResultStatus.NOT_OBSERVABLE
    assert len({TaskResultStatus.NOT_OBSERVABLE, TaskResultStatus.NO_OBSERVATION}) == 2


def test_task_set_must_declare_each_version_one_task_once() -> None:
    document = _document()
    document["task_results"][-1] = deepcopy(document["task_results"][0])
    with pytest.raises(ValidationError, match="every Phase 4 task exactly once"):
        _result(document)


def test_boxes_motion_and_references_stay_inside_one_frame() -> None:
    document = _document()
    document["observations"][0]["box"]["x2"] = 1400.0
    with pytest.raises(ValidationError, match="inside the declared frame"):
        _result(document)

    document = _document()
    document["tracks"][1]["motion"]["to_timestamp_ms"] = 2300
    with pytest.raises(ValidationError, match="current frame timestamp"):
        _result(document)

    document = _document()
    document["tracks"][1]["motion"]["to_frame_index"] = 13
    with pytest.raises(ValidationError, match="current frame index"):
        _result(document)

    document = _document()
    document["tracks"][1]["motion"]["to_point"]["y"] = 699.0
    with pytest.raises(ValidationError, match="current box reference point"):
        _result(document)

    document = _document()
    document["tracks"][0]["observation_id"] = "obs-missing"
    with pytest.raises(ValidationError, match="trackable canonical"):
        _result(document)


def test_ppe_association_requires_matching_person_item_and_region() -> None:
    document = _document()
    document["ppe_associations"][0]["relevant_region"] = "TORSO"
    with pytest.raises(ValidationError, match="region does not match"):
        _result(document)

    document = _document()
    document["ppe_associations"][0]["person_observation_id"] = "obs-pallet"
    with pytest.raises(ValidationError, match="canonical person"):
        _result(document)

    document = _document()
    document["person_regions"] = []
    with pytest.raises(ValidationError, match="matching person-region"):
        _result(document)


def test_result_module_has_no_model_framework_dependency() -> None:
    module_path = Path(__file__).parents[2] / "src/warehouse_vpc/modeling/contracts.py"
    source = module_path.read_text(encoding="utf-8")

    assert "ultralytics" not in source.lower()
    assert "torch" not in source.lower()
