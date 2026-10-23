"""Fail-closed P4-016A adapter from candidate detections to warehouse results.

The adapter is deliberately framework-neutral.  A runtime integration may turn
an Ultralytics result into :class:`CandidateFrameDetectionsV1`, but no framework
object is permitted to cross this boundary.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Annotated, Literal, cast

from pydantic import Field, Strict, StringConstraints, field_validator, model_validator

from warehouse_vpc.contracts.canonical import JsonValue, canonical_sha256
from warehouse_vpc.contracts.envelope import Sha256Digest
from warehouse_vpc.contracts.model import ContractModel
from warehouse_vpc.modeling.contracts import (
    PPE_CLASS_BODY_REGIONS,
    ArtifactReference,
    BodyRegion,
    CanonicalClass,
    FrameReference,
    LabelObservation,
    LabelStatus,
    ObjectObservation,
    ObservationReason,
    PersonRegionVisibility,
    PixelBox,
    PpeAssociationCandidate,
    TaskResult,
    TaskResultStatus,
    UncertaintyAssessment,
    UncertaintyStatus,
    VisibilityAssessment,
    VisibilityStatus,
    WarehouseModelResultV1,
    WarehouseModelTask,
)

P4_016A_PIPELINE_ID = "p4-016a-yolo26s-result-adapter"
P4_016A_PIPELINE_VERSION = 1
P4_016A_CLASS_ORDER = (
    "person",
    "forklift",
    "mobile-industrial-robot",
    "pallet",
    "small-load-carrier",
    "eye-protection",
    "hard-hat",
    "high-visibility-garment",
    "protective-gloves",
    "safety-footwear",
    "cart",
    "ladder",
)

type SourceClassIndex = Annotated[int, Strict(), Field(ge=0, le=4095)]
type SourceLabel = Annotated[
    str,
    StringConstraints(
        strict=True,
        min_length=1,
        max_length=256,
        pattern=r"^[^\x00-\x1f\x7f]+$",
    ),
]
type Score = Annotated[float, Strict(), Field(ge=0.0, le=1.0, allow_inf_nan=False)]


class ModelResultAdapterError(ValueError):
    """The candidate result cannot be adapted without weakening its meaning."""


class CandidateAdapterBindingV1(ContractModel):
    """Exact candidate artifact and immutable P4-016A interpretation."""

    schema_version: Literal[1] = 1
    binding_id: Literal["p4-016a-candidate-adapter-binding-v1"] = (
        "p4-016a-candidate-adapter-binding-v1"
    )
    artifact: ArtifactReference
    source_class_order: tuple[SourceLabel, ...]
    resolved_confidence_threshold: Annotated[
        float, Strict(), Field(ge=0.0, le=1.0, allow_inf_nan=False)
    ] = 0.25

    @field_validator("source_class_order")
    @classmethod
    def _validate_class_order(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if value != P4_016A_CLASS_ORDER:
            raise ValueError("candidate class order is not the frozen P4-016 order")
        return value

    @model_validator(mode="after")
    def _bind_pipeline(self) -> CandidateAdapterBindingV1:
        if (
            self.artifact.pipeline_id != P4_016A_PIPELINE_ID
            or self.artifact.pipeline_version != P4_016A_PIPELINE_VERSION
        ):
            raise ValueError("candidate artifact is not bound to the P4-016A pipeline")
        return self

    @property
    def content_digest(self) -> str:
        return canonical_sha256(cast(JsonValue, self.model_dump(mode="json")))


class RawCandidateDetectionV1(ContractModel):
    """One framework-neutral detector output in original frame pixel space."""

    source_class_index: SourceClassIndex
    source_label: SourceLabel
    score: Score
    box: PixelBox


class TaskNonObservabilityV1(ContractModel):
    """External frame evidence that prevents one supported task from being observed."""

    task_id: WarehouseModelTask
    reasons: tuple[ObservationReason, ...] = Field(min_length=1, max_length=8)

    @field_validator("task_id")
    @classmethod
    def _reject_tracking(cls, value: WarehouseModelTask) -> WarehouseModelTask:
        if value is WarehouseModelTask.PROCESS_LOCAL_TRACKING:
            raise ValueError("tracking is unsupported, not visually non-observable")
        return value

    @field_validator("reasons")
    @classmethod
    def _canonicalize_reasons(
        cls, value: tuple[ObservationReason, ...]
    ) -> tuple[ObservationReason, ...]:
        if len(set(value)) != len(value):
            raise ValueError("non-observability reasons must be unique")
        forbidden = {
            ObservationReason.LOW_CONFIDENCE,
            ObservationReason.UNKNOWN_CLASS,
            ObservationReason.UNMAPPED_CLASS,
            ObservationReason.UNSUPPORTED_TASK,
            ObservationReason.TRACKING_LOSS,
            ObservationReason.TRACKER_RESET,
        }
        if forbidden & set(value):
            raise ValueError("task non-observability requires a visibility reason")
        return tuple(sorted(value, key=lambda item: item.value))


class CandidateFrameDetectionsV1(ContractModel):
    """One exact candidate's detections for one exact source frame."""

    schema_version: Literal[1] = 1
    artifact_id: str
    artifact_sha256: Sha256Digest
    frame: FrameReference
    detections: tuple[RawCandidateDetectionV1, ...] = Field(default=(), max_length=1024)
    non_observable_tasks: tuple[TaskNonObservabilityV1, ...] = Field(
        default=(), max_length=5
    )

    @field_validator("detections")
    @classmethod
    def _canonicalize_detections(
        cls, values: tuple[RawCandidateDetectionV1, ...]
    ) -> tuple[RawCandidateDetectionV1, ...]:
        ordered = tuple(
            sorted(
                values,
                key=lambda item: (
                    item.source_class_index,
                    item.source_label,
                    item.box.x1,
                    item.box.y1,
                    item.box.x2,
                    item.box.y2,
                    item.score,
                ),
            )
        )
        identities = {
            canonical_sha256(cast(JsonValue, item.model_dump(mode="json")))
            for item in ordered
        }
        if len(identities) != len(ordered):
            raise ValueError("exact duplicate candidate detections are ambiguous")
        return ordered

    @field_validator("non_observable_tasks")
    @classmethod
    def _canonicalize_non_observable(
        cls, values: tuple[TaskNonObservabilityV1, ...]
    ) -> tuple[TaskNonObservabilityV1, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.task_id.value))
        if len({item.task_id for item in ordered}) != len(ordered):
            raise ValueError("a task may be non-observable only once")
        return ordered

    @model_validator(mode="after")
    def _validate_frame_space(self) -> CandidateFrameDetectionsV1:
        if any(
            item.box.x2 > self.frame.width or item.box.y2 > self.frame.height
            for item in self.detections
        ):
            raise ValueError("candidate detection escaped the declared frame")
        return self


_LABEL_MAPPING = {
    "person": CanonicalClass.PERSON,
    "forklift": CanonicalClass.FORKLIFT,
    "mobile-industrial-robot": CanonicalClass.MOBILE_INDUSTRIAL_ROBOT,
    "pallet": CanonicalClass.PALLET,
    "small-load-carrier": CanonicalClass.SMALL_LOAD_CARRIER,
    "eye-protection": CanonicalClass.EYE_PROTECTION,
    "hard-hat": CanonicalClass.HARD_HAT,
    "high-visibility-garment": CanonicalClass.HIGH_VISIBILITY_GARMENT,
    "protective-gloves": CanonicalClass.PROTECTIVE_GLOVES,
    "safety-footwear": CanonicalClass.SAFETY_FOOTWEAR,
    "cart": CanonicalClass.CART,
    "ladder": CanonicalClass.LADDER,
}

_CLASS_TASK = {
    CanonicalClass.PERSON: WarehouseModelTask.PEOPLE,
    CanonicalClass.FORKLIFT: WarehouseModelTask.POWERED_VEHICLES,
    CanonicalClass.MOBILE_INDUSTRIAL_ROBOT: WarehouseModelTask.POWERED_VEHICLES,
    CanonicalClass.PALLET: WarehouseModelTask.PALLETS_AND_LOAD_UNITS,
    CanonicalClass.SMALL_LOAD_CARRIER: WarehouseModelTask.PALLETS_AND_LOAD_UNITS,
    CanonicalClass.EYE_PROTECTION: WarehouseModelTask.VISIBLE_PPE,
    CanonicalClass.HARD_HAT: WarehouseModelTask.VISIBLE_PPE,
    CanonicalClass.HIGH_VISIBILITY_GARMENT: WarehouseModelTask.VISIBLE_PPE,
    CanonicalClass.PROTECTIVE_GLOVES: WarehouseModelTask.VISIBLE_PPE,
    CanonicalClass.SAFETY_FOOTWEAR: WarehouseModelTask.VISIBLE_PPE,
    CanonicalClass.CART: WarehouseModelTask.CLASS_BOUNDED_OBSTRUCTIONS,
    CanonicalClass.LADDER: WarehouseModelTask.CLASS_BOUNDED_OBSTRUCTIONS,
}

_SUPPORTED_CLASSES = {
    task: tuple(
        sorted(
            (class_id for class_id, assigned in _CLASS_TASK.items() if assigned is task),
            key=lambda item: item.value,
        )
    )
    for task in WarehouseModelTask
    if task is not WarehouseModelTask.PROCESS_LOCAL_TRACKING
}

_REGION_BOUNDS = {
    BodyRegion.HEAD: (0.00, 0.30),
    BodyRegion.EARS: (0.05, 0.30),
    BodyRegion.EYES: (0.05, 0.27),
    BodyRegion.TORSO: (0.20, 0.70),
    BodyRegion.HANDS: (0.25, 0.85),
    BodyRegion.FEET: (0.70, 1.00),
}


def _observation_id(detection: RawCandidateDetectionV1) -> str:
    digest = canonical_sha256(cast(JsonValue, detection.model_dump(mode="json")))
    return f"obs-{digest[:24]}"


def _object_visibility(
    detection: RawCandidateDetectionV1, frame: FrameReference
) -> VisibilityAssessment:
    if (
        detection.box.x1 == 0.0
        or detection.box.y1 == 0.0
        or detection.box.x2 == float(frame.width)
        or detection.box.y2 == float(frame.height)
    ):
        return VisibilityAssessment(
            status=VisibilityStatus.PARTIALLY_VISIBLE,
            reasons=(ObservationReason.TRUNCATED,),
        )
    return VisibilityAssessment(status=VisibilityStatus.VISIBLE)


def _object_uncertainty(
    detection: RawCandidateDetectionV1,
    *,
    mapped: bool,
    threshold: float,
    visibility: VisibilityAssessment,
) -> UncertaintyAssessment:
    reasons: set[ObservationReason] = set()
    if not mapped:
        reasons.add(ObservationReason.UNMAPPED_CLASS)
    if detection.score < threshold:
        reasons.add(ObservationReason.LOW_CONFIDENCE)
    reasons.update(visibility.reasons)
    if reasons:
        return UncertaintyAssessment(
            status=UncertaintyStatus.UNCERTAIN,
            reasons=tuple(sorted(reasons, key=lambda item: item.value)),
        )
    return UncertaintyAssessment(status=UncertaintyStatus.RESOLVED)


def _region_box(person: PixelBox, region: BodyRegion) -> PixelBox:
    start, end = _REGION_BOUNDS[region]
    height = person.y2 - person.y1
    return PixelBox(
        x1=person.x1,
        y1=person.y1 + height * start,
        x2=person.x2,
        y2=person.y1 + height * end,
    )


def _intersection_fraction(subject: PixelBox, container: PixelBox) -> float:
    width = max(0.0, min(subject.x2, container.x2) - max(subject.x1, container.x1))
    height = max(0.0, min(subject.y2, container.y2) - max(subject.y1, container.y1))
    area = (subject.x2 - subject.x1) * (subject.y2 - subject.y1)
    return 0.0 if area == 0.0 else (width * height) / area


def _task_reasons(observations: Iterable[ObjectObservation]) -> tuple[ObservationReason, ...]:
    reasons = {
        reason
        for observation in observations
        for reason in observation.uncertainty.reasons
    }
    return tuple(sorted(reasons, key=lambda item: item.value))


def adapt_candidate_frame(
    *,
    binding: CandidateAdapterBindingV1,
    candidate: CandidateFrameDetectionsV1,
) -> WarehouseModelResultV1:
    """Adapt one exact candidate frame without making product-rule conclusions."""

    if (
        candidate.artifact_id != binding.artifact.artifact_id
        or candidate.artifact_sha256 != binding.artifact.artifact_sha256
    ):
        raise ModelResultAdapterError("candidate output artifact identity changed")

    non_observable = {item.task_id: item for item in candidate.non_observable_tasks}
    observations: list[ObjectObservation] = []
    for detection in candidate.detections:
        mapped = detection.source_class_index < len(binding.source_class_order)
        if mapped and binding.source_class_order[detection.source_class_index] != detection.source_label:
            raise ModelResultAdapterError("candidate class index and label disagree")
        class_id = _LABEL_MAPPING.get(detection.source_label) if mapped else None
        mapped = mapped and class_id is not None
        task = None if class_id is None else _CLASS_TASK[class_id]
        if task in non_observable:
            raise ModelResultAdapterError("non-observable task carried a candidate detection")
        visibility = _object_visibility(detection, candidate.frame)
        uncertainty = _object_uncertainty(
            detection,
            mapped=mapped,
            threshold=binding.resolved_confidence_threshold,
            visibility=visibility,
        )
        observations.append(
            ObjectObservation(
                observation_id=_observation_id(detection),
                label=(
                    LabelObservation(
                        status=LabelStatus.CANONICAL,
                        canonical_class_id=class_id,
                        source_label=detection.source_label,
                    )
                    if mapped
                    else LabelObservation(
                        status=LabelStatus.UNMAPPED,
                        source_label=detection.source_label,
                    )
                ),
                task_ids=() if task is None else (task,),
                score=detection.score,
                box=detection.box,
                visibility=visibility,
                uncertainty=uncertainty,
            )
        )

    by_task = {
        task: tuple(item for item in observations if task in item.task_ids)
        for task in _SUPPORTED_CLASSES
    }
    people = tuple(
        item
        for item in observations
        if item.label.canonical_class_id is CanonicalClass.PERSON
    )
    ppe_items = tuple(
        item
        for item in observations
        if item.label.canonical_class_id in PPE_CLASS_BODY_REGIONS
    )

    person_regions: list[PersonRegionVisibility] = []
    associations: list[PpeAssociationCandidate] = []
    if WarehouseModelTask.VISIBLE_PPE not in non_observable:
        for person in people:
            for region in BodyRegion:
                person_regions.append(
                    PersonRegionVisibility(
                        person_observation_id=person.observation_id,
                        region=region,
                        visibility=VisibilityAssessment(
                            status=VisibilityStatus.UNKNOWN,
                            reasons=(ObservationReason.UNSUPPORTED_VIEW,),
                        ),
                    )
                )
        for item in ppe_items:
            item_class = item.label.canonical_class_id
            assert item_class is not None
            region = PPE_CLASS_BODY_REGIONS[item_class]
            for person in people:
                overlap = _intersection_fraction(item.box, _region_box(person.box, region))
                if overlap < 0.5:
                    continue
                association_id = (
                    f"assoc-{person.observation_id[4:16]}-{item.observation_id[4:16]}"
                )
                associations.append(
                    PpeAssociationCandidate(
                        association_id=association_id,
                        person_observation_id=person.observation_id,
                        item_observation_id=item.observation_id,
                        relevant_region=region,
                        score=round(min(person.score, item.score, overlap), 8),
                        uncertainty=UncertaintyAssessment(
                            status=UncertaintyStatus.UNCERTAIN,
                            reasons=(ObservationReason.UNSUPPORTED_VIEW,),
                        ),
                    )
                )

    unmapped_present = any(item.label.status is LabelStatus.UNMAPPED for item in observations)
    task_results: list[TaskResult] = []
    for task in WarehouseModelTask:
        if task is WarehouseModelTask.PROCESS_LOCAL_TRACKING:
            task_results.append(
                TaskResult(
                    task_id=task,
                    status=TaskResultStatus.UNSUPPORTED,
                    reasons=(ObservationReason.UNSUPPORTED_TASK,),
                )
            )
            continue
        override = non_observable.get(task)
        if override is not None:
            task_results.append(
                TaskResult(
                    task_id=task,
                    status=TaskResultStatus.NOT_OBSERVABLE,
                    supported_class_ids=_SUPPORTED_CLASSES[task],
                    reasons=override.reasons,
                )
            )
            continue
        task_observations = by_task[task]
        reasons = set(_task_reasons(task_observations))
        if unmapped_present:
            reasons.add(ObservationReason.UNMAPPED_CLASS)
        if task is WarehouseModelTask.VISIBLE_PPE and person_regions:
            reasons.add(ObservationReason.UNSUPPORTED_VIEW)
        if reasons:
            status = TaskResultStatus.UNCERTAIN
        elif task_observations:
            status = TaskResultStatus.PRODUCED
        else:
            status = TaskResultStatus.NO_OBSERVATION
        task_results.append(
            TaskResult(
                task_id=task,
                status=status,
                supported_class_ids=_SUPPORTED_CLASSES[task],
                reasons=tuple(sorted(reasons, key=lambda item: item.value)),
            )
        )

    return WarehouseModelResultV1(
        artifact=binding.artifact,
        frame=candidate.frame,
        task_results=tuple(task_results),
        observations=tuple(observations),
        person_regions=tuple(person_regions),
        ppe_associations=tuple(associations),
    )


__all__ = [
    "P4_016A_CLASS_ORDER",
    "P4_016A_PIPELINE_ID",
    "P4_016A_PIPELINE_VERSION",
    "CandidateAdapterBindingV1",
    "CandidateFrameDetectionsV1",
    "ModelResultAdapterError",
    "RawCandidateDetectionV1",
    "TaskNonObservabilityV1",
    "adapt_candidate_frame",
]
