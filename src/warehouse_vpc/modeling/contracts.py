"""Versioned, framework-neutral warehouse model-result contract.

The types in this module describe observable model and tracker outputs. They do
not encode zones, durations, queues, proximity, missing PPE, blocked egress, or
any other Phase 5 rule conclusion.
"""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType
from typing import Annotated, Literal, cast

from pydantic import Field, Strict, StringConstraints, field_validator, model_validator

from warehouse_vpc.contracts.canonical import JsonValue, canonical_bytes, canonical_sha256
from warehouse_vpc.contracts.envelope import Sha256Digest
from warehouse_vpc.contracts.model import ContractModel

WAREHOUSE_MODEL_RESULT_SCHEMA_VERSION = 1
WAREHOUSE_ONTOLOGY_ID = "warehouse-observation"
WAREHOUSE_ONTOLOGY_VERSION = 1

type ContractToken = Annotated[
    str,
    StringConstraints(
        strict=True,
        min_length=1,
        max_length=96,
        pattern=r"^[a-z][a-z0-9]*(?:[._-][a-z0-9]+)*$",
    ),
]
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
type NonNegativeInt = Annotated[int, Strict(), Field(ge=0, le=(2**53) - 1)]
type PositiveInt = Annotated[int, Strict(), Field(ge=1, le=(2**31) - 1)]
type PixelCoordinate = Annotated[
    float,
    Strict(),
    Field(ge=0.0, le=1_000_000.0, allow_inf_nan=False),
]


class WarehouseModelTask(StrEnum):
    """Approved Phase 4 observable task groups."""

    PEOPLE = "T4-01"
    POWERED_VEHICLES = "T4-02"
    PALLETS_AND_LOAD_UNITS = "T4-03"
    VISIBLE_PPE = "T4-04"
    CLASS_BOUNDED_OBSTRUCTIONS = "T4-05"
    PROCESS_LOCAL_TRACKING = "T4-06"


class CanonicalClass(StrEnum):
    """Warehouse ontology v1 labels; abstract members are never emitted."""

    PERSON = "person"
    POWERED_VEHICLE = "powered-vehicle"
    FORKLIFT = "forklift"
    POWERED_PALLET_TRUCK = "powered-pallet-truck"
    MOBILE_INDUSTRIAL_ROBOT = "mobile-industrial-robot"
    LOAD_UNIT = "load-unit"
    PALLET = "pallet"
    SMALL_LOAD_CARRIER = "small-load-carrier"
    PPE_ITEM = "ppe-item"
    HARD_HAT = "hard-hat"
    HIGH_VISIBILITY_GARMENT = "high-visibility-garment"
    EYE_PROTECTION = "eye-protection"
    HEARING_PROTECTION = "hearing-protection"
    PROTECTIVE_GLOVES = "protective-gloves"
    SAFETY_FOOTWEAR = "safety-footwear"
    OBSTRUCTION_OBJECT = "obstruction-object"
    CART = "cart"
    LADDER = "ladder"


CANONICAL_CLASS_PARENTS: Mapping[CanonicalClass, CanonicalClass | None] = MappingProxyType(
    {
        CanonicalClass.PERSON: None,
        CanonicalClass.POWERED_VEHICLE: None,
        CanonicalClass.FORKLIFT: CanonicalClass.POWERED_VEHICLE,
        CanonicalClass.POWERED_PALLET_TRUCK: CanonicalClass.POWERED_VEHICLE,
        CanonicalClass.MOBILE_INDUSTRIAL_ROBOT: CanonicalClass.POWERED_VEHICLE,
        CanonicalClass.LOAD_UNIT: None,
        CanonicalClass.PALLET: CanonicalClass.LOAD_UNIT,
        CanonicalClass.SMALL_LOAD_CARRIER: CanonicalClass.LOAD_UNIT,
        CanonicalClass.PPE_ITEM: None,
        CanonicalClass.HARD_HAT: CanonicalClass.PPE_ITEM,
        CanonicalClass.HIGH_VISIBILITY_GARMENT: CanonicalClass.PPE_ITEM,
        CanonicalClass.EYE_PROTECTION: CanonicalClass.PPE_ITEM,
        CanonicalClass.HEARING_PROTECTION: CanonicalClass.PPE_ITEM,
        CanonicalClass.PROTECTIVE_GLOVES: CanonicalClass.PPE_ITEM,
        CanonicalClass.SAFETY_FOOTWEAR: CanonicalClass.PPE_ITEM,
        CanonicalClass.OBSTRUCTION_OBJECT: None,
        CanonicalClass.CART: CanonicalClass.OBSTRUCTION_OBJECT,
        CanonicalClass.LADDER: CanonicalClass.OBSTRUCTION_OBJECT,
    }
)
_ABSTRACT_CLASSES = frozenset(
    {CanonicalClass.PPE_ITEM, CanonicalClass.OBSTRUCTION_OBJECT}
)


def is_subtype(candidate: CanonicalClass, parent: CanonicalClass) -> bool:
    """Return whether candidate is parent or descends from parent."""

    current: CanonicalClass | None = candidate
    while current is not None:
        if current is parent:
            return True
        current = CANONICAL_CLASS_PARENTS[current]
    return False


_PPE_CONCRETE_CLASSES = frozenset(
    {
        CanonicalClass.HARD_HAT,
        CanonicalClass.HIGH_VISIBILITY_GARMENT,
        CanonicalClass.EYE_PROTECTION,
        CanonicalClass.HEARING_PROTECTION,
        CanonicalClass.PROTECTIVE_GLOVES,
        CanonicalClass.SAFETY_FOOTWEAR,
    }
)
_TRACKABLE_CLASSES = frozenset(
    {
        CanonicalClass.PERSON,
        CanonicalClass.POWERED_VEHICLE,
        CanonicalClass.FORKLIFT,
        CanonicalClass.POWERED_PALLET_TRUCK,
        CanonicalClass.MOBILE_INDUSTRIAL_ROBOT,
        CanonicalClass.PALLET,
        CanonicalClass.LOAD_UNIT,
        CanonicalClass.SMALL_LOAD_CARRIER,
        CanonicalClass.CART,
        CanonicalClass.LADDER,
    }
)
_OBSTRUCTION_CLASSES = frozenset({CanonicalClass.CART, CanonicalClass.LADDER})

TASK_CLASS_BOUNDARIES: Mapping[WarehouseModelTask, frozenset[CanonicalClass]] = (
    MappingProxyType(
        {
            WarehouseModelTask.PEOPLE: frozenset({CanonicalClass.PERSON}),
            WarehouseModelTask.POWERED_VEHICLES: frozenset(
                {
                    CanonicalClass.MOBILE_INDUSTRIAL_ROBOT,
                    CanonicalClass.FORKLIFT,
                    CanonicalClass.POWERED_PALLET_TRUCK,
                    CanonicalClass.POWERED_VEHICLE,
                }
            ),
            WarehouseModelTask.PALLETS_AND_LOAD_UNITS: frozenset(
                {
                    CanonicalClass.LOAD_UNIT,
                    CanonicalClass.PALLET,
                    CanonicalClass.SMALL_LOAD_CARRIER,
                }
            ),
            WarehouseModelTask.VISIBLE_PPE: _PPE_CONCRETE_CLASSES,
            WarehouseModelTask.CLASS_BOUNDED_OBSTRUCTIONS: _OBSTRUCTION_CLASSES,
            WarehouseModelTask.PROCESS_LOCAL_TRACKING: _TRACKABLE_CLASSES,
        }
    )
)

APPROVED_PRESET_MODEL_TASKS: Mapping[str, tuple[WarehouseModelTask, ...]] = MappingProxyType(
    {
        "P-01": (WarehouseModelTask.PEOPLE, WarehouseModelTask.PROCESS_LOCAL_TRACKING),
        "P-03": (
            WarehouseModelTask.POWERED_VEHICLES,
            WarehouseModelTask.PROCESS_LOCAL_TRACKING,
        ),
        "P-04": (WarehouseModelTask.PEOPLE, WarehouseModelTask.PROCESS_LOCAL_TRACKING),
        "P-05": (
            WarehouseModelTask.PEOPLE,
            WarehouseModelTask.POWERED_VEHICLES,
            WarehouseModelTask.PROCESS_LOCAL_TRACKING,
        ),
        "P-06": (
            WarehouseModelTask.PEOPLE,
            WarehouseModelTask.POWERED_VEHICLES,
            WarehouseModelTask.PROCESS_LOCAL_TRACKING,
        ),
        "P-07": (
            WarehouseModelTask.POWERED_VEHICLES,
            WarehouseModelTask.PROCESS_LOCAL_TRACKING,
        ),
        "P-08": (
            WarehouseModelTask.POWERED_VEHICLES,
            WarehouseModelTask.PALLETS_AND_LOAD_UNITS,
            WarehouseModelTask.CLASS_BOUNDED_OBSTRUCTIONS,
            WarehouseModelTask.PROCESS_LOCAL_TRACKING,
        ),
        "P-10": (
            WarehouseModelTask.PEOPLE,
            WarehouseModelTask.VISIBLE_PPE,
            WarehouseModelTask.PROCESS_LOCAL_TRACKING,
        ),
        "P-19": (
            WarehouseModelTask.PALLETS_AND_LOAD_UNITS,
            WarehouseModelTask.PROCESS_LOCAL_TRACKING,
        ),
        "P-22": (
            WarehouseModelTask.POWERED_VEHICLES,
            WarehouseModelTask.PROCESS_LOCAL_TRACKING,
        ),
    }
)


class LabelStatus(StrEnum):
    """Whether a model/source label has an approved ontology mapping."""

    CANONICAL = "CANONICAL"
    UNKNOWN = "UNKNOWN"
    UNMAPPED = "UNMAPPED"


class TaskResultStatus(StrEnum):
    """One task's result for a frame; NO_OBSERVATION is never an absence claim."""

    PRODUCED = "PRODUCED"
    NO_OBSERVATION = "NO_OBSERVATION"
    UNCERTAIN = "UNCERTAIN"
    NOT_OBSERVABLE = "NOT_OBSERVABLE"
    UNSUPPORTED = "UNSUPPORTED"


class VisibilityStatus(StrEnum):
    """Observable image support, separate from class confidence."""

    VISIBLE = "VISIBLE"
    PARTIALLY_VISIBLE = "PARTIALLY_VISIBLE"
    NOT_OBSERVABLE = "NOT_OBSERVABLE"
    UNKNOWN = "UNKNOWN"


class UncertaintyStatus(StrEnum):
    RESOLVED = "RESOLVED"
    UNCERTAIN = "UNCERTAIN"


class ObservationReason(StrEnum):
    """Safe bounded reasons for uncertainty or non-observability."""

    LOW_CONFIDENCE = "LOW_CONFIDENCE"
    OCCLUDED = "OCCLUDED"
    TRUNCATED = "TRUNCATED"
    TOO_SMALL = "TOO_SMALL"
    MOTION_BLUR = "MOTION_BLUR"
    LIGHTING = "LIGHTING"
    OUT_OF_FRAME = "OUT_OF_FRAME"
    UNSUPPORTED_VIEW = "UNSUPPORTED_VIEW"
    UNKNOWN_CLASS = "UNKNOWN_CLASS"
    UNMAPPED_CLASS = "UNMAPPED_CLASS"
    UNSUPPORTED_TASK = "UNSUPPORTED_TASK"
    TRACKING_LOSS = "TRACKING_LOSS"
    TRACKER_RESET = "TRACKER_RESET"
    SOURCE_GAP = "SOURCE_GAP"


class BodyRegion(StrEnum):
    HEAD = "HEAD"
    EARS = "EARS"
    EYES = "EYES"
    TORSO = "TORSO"
    HANDS = "HANDS"
    FEET = "FEET"


PPE_CLASS_BODY_REGIONS: Mapping[CanonicalClass, BodyRegion] = MappingProxyType(
    {
        CanonicalClass.HARD_HAT: BodyRegion.HEAD,
        CanonicalClass.EYE_PROTECTION: BodyRegion.EYES,
        CanonicalClass.HEARING_PROTECTION: BodyRegion.EARS,
        CanonicalClass.HIGH_VISIBILITY_GARMENT: BodyRegion.TORSO,
        CanonicalClass.PROTECTIVE_GLOVES: BodyRegion.HANDS,
        CanonicalClass.SAFETY_FOOTWEAR: BodyRegion.FEET,
    }
)


class TrackerResetReason(StrEnum):
    STARTUP = "STARTUP"
    STREAM_BOUNDARY = "STREAM_BOUNDARY"
    SOURCE_GAP = "SOURCE_GAP"
    CONFIGURATION_CHANGE = "CONFIGURATION_CHANGE"
    RUNTIME_RECOVERY = "RUNTIME_RECOVERY"


class MotionPointReference(StrEnum):
    BOX_CENTER = "BOX_CENTER"
    BOX_BOTTOM_CENTER = "BOX_BOTTOM_CENTER"


def _canonicalize_enums[EnumT: StrEnum](
    values: tuple[EnumT, ...], *, label: str
) -> tuple[EnumT, ...]:
    if len(set(values)) != len(values):
        raise ValueError(f"{label} must not contain duplicates")
    return tuple(sorted(values, key=lambda item: item.value))


class ArtifactReference(ContractModel):
    """Exact inference subject; P4-003 later binds it to a full manifest."""

    artifact_id: ContractToken
    artifact_sha256: Sha256Digest
    pipeline_id: ContractToken
    pipeline_version: PositiveInt
    ontology_id: Literal["warehouse-observation"] = "warehouse-observation"
    ontology_version: Literal[1] = 1
    result_schema_version: Literal[1] = 1


class FrameReference(ContractModel):
    """One source frame without a path, URL, credential or image payload."""

    source_asset_sha256: Sha256Digest
    sequence_id: ContractToken
    frame_index: NonNegativeInt
    timestamp_ms: NonNegativeInt
    width: PositiveInt
    height: PositiveInt

    @model_validator(mode="after")
    def _validate_dimensions(self) -> FrameReference:
        if self.width > 32_768 or self.height > 32_768:
            raise ValueError("frame dimensions must not exceed 32768 pixels")
        return self


class PixelBox(ContractModel):
    x1: PixelCoordinate
    y1: PixelCoordinate
    x2: PixelCoordinate
    y2: PixelCoordinate

    @model_validator(mode="after")
    def _validate_order(self) -> PixelBox:
        if self.x2 <= self.x1 or self.y2 <= self.y1:
            raise ValueError("pixel box must have positive width and height")
        return self


class LabelObservation(ContractModel):
    status: LabelStatus
    canonical_class_id: CanonicalClass | None = None
    source_label: SourceLabel | None = None

    @model_validator(mode="after")
    def _validate_resolution(self) -> LabelObservation:
        if self.status is LabelStatus.CANONICAL:
            if self.canonical_class_id is None:
                raise ValueError("a canonical label requires canonical_class_id")
        elif self.status is LabelStatus.UNKNOWN:
            if self.canonical_class_id is not None or self.source_label is not None:
                raise ValueError("an unknown label cannot claim a class or source label")
        elif self.canonical_class_id is not None or self.source_label is None:
            raise ValueError("an unmapped label requires only source_label")
        return self


class VisibilityAssessment(ContractModel):
    status: VisibilityStatus
    reasons: tuple[ObservationReason, ...] = Field(default=(), max_length=8)

    @field_validator("reasons")
    @classmethod
    def _validate_reason_order(
        cls, values: tuple[ObservationReason, ...]
    ) -> tuple[ObservationReason, ...]:
        return _canonicalize_enums(values, label="visibility reasons")

    @model_validator(mode="after")
    def _validate_reasons(self) -> VisibilityAssessment:
        if self.status is VisibilityStatus.VISIBLE and self.reasons:
            raise ValueError("visible status cannot carry visibility-failure reasons")
        if self.status is not VisibilityStatus.VISIBLE and not self.reasons:
            raise ValueError("non-visible status requires at least one bounded reason")
        return self


class UncertaintyAssessment(ContractModel):
    status: UncertaintyStatus
    reasons: tuple[ObservationReason, ...] = Field(default=(), max_length=8)

    @field_validator("reasons")
    @classmethod
    def _validate_reason_order(
        cls, values: tuple[ObservationReason, ...]
    ) -> tuple[ObservationReason, ...]:
        return _canonicalize_enums(values, label="uncertainty reasons")

    @model_validator(mode="after")
    def _validate_reasons(self) -> UncertaintyAssessment:
        if self.status is UncertaintyStatus.RESOLVED and self.reasons:
            raise ValueError("resolved status cannot carry uncertainty reasons")
        if self.status is UncertaintyStatus.UNCERTAIN and not self.reasons:
            raise ValueError("uncertain status requires at least one bounded reason")
        return self


class TaskResult(ContractModel):
    task_id: WarehouseModelTask
    status: TaskResultStatus
    supported_class_ids: tuple[CanonicalClass, ...] = Field(default=(), max_length=32)
    reasons: tuple[ObservationReason, ...] = Field(default=(), max_length=8)

    @field_validator("supported_class_ids")
    @classmethod
    def _validate_classes(
        cls, values: tuple[CanonicalClass, ...]
    ) -> tuple[CanonicalClass, ...]:
        return _canonicalize_enums(values, label="supported_class_ids")

    @field_validator("reasons")
    @classmethod
    def _validate_reasons_order(
        cls, values: tuple[ObservationReason, ...]
    ) -> tuple[ObservationReason, ...]:
        return _canonicalize_enums(values, label="task reasons")

    @model_validator(mode="after")
    def _validate_support(self) -> TaskResult:
        allowed = TASK_CLASS_BOUNDARIES[self.task_id]
        if any(class_id not in allowed for class_id in self.supported_class_ids):
            raise ValueError("task declares a class outside its ontology boundary")
        if self.status is TaskResultStatus.UNSUPPORTED:
            if self.supported_class_ids:
                raise ValueError("an unsupported task cannot declare supported classes")
            if ObservationReason.UNSUPPORTED_TASK not in self.reasons:
                raise ValueError("an unsupported task requires UNSUPPORTED_TASK")
        elif not self.supported_class_ids:
            raise ValueError("a supported task requires at least one supported class")
        if self.status in {TaskResultStatus.UNCERTAIN, TaskResultStatus.NOT_OBSERVABLE}:
            if not self.reasons:
                raise ValueError("uncertain or not-observable task requires a reason")
        elif self.status is not TaskResultStatus.UNSUPPORTED and self.reasons:
            raise ValueError("produced/no-observation task cannot carry failure reasons")
        return self


class ObjectObservation(ContractModel):
    observation_id: ContractToken
    label: LabelObservation
    task_ids: tuple[WarehouseModelTask, ...] = Field(default=(), max_length=5)
    score: Score
    box: PixelBox
    visibility: VisibilityAssessment
    uncertainty: UncertaintyAssessment

    @field_validator("task_ids")
    @classmethod
    def _validate_task_order(
        cls, values: tuple[WarehouseModelTask, ...]
    ) -> tuple[WarehouseModelTask, ...]:
        return _canonicalize_enums(values, label="observation task_ids")

    @model_validator(mode="after")
    def _validate_label_and_tasks(self) -> ObjectObservation:
        class_id = self.label.canonical_class_id
        if self.visibility.status is VisibilityStatus.NOT_OBSERVABLE:
            raise ValueError("a boxed object cannot be marked NOT_OBSERVABLE")
        if self.label.status is LabelStatus.CANONICAL:
            if class_id in _ABSTRACT_CLASSES:
                raise ValueError("abstract ontology classes cannot be emitted")
            if not self.task_ids:
                raise ValueError("a canonical object requires at least one task_id")
            if any(
                task is WarehouseModelTask.PROCESS_LOCAL_TRACKING
                or class_id not in TASK_CLASS_BOUNDARIES[task]
                for task in self.task_ids
            ):
                raise ValueError("object class is outside an assigned task boundary")
        else:
            if self.task_ids:
                raise ValueError("unknown or unmapped objects cannot claim a task")
            if self.uncertainty.status is not UncertaintyStatus.UNCERTAIN:
                raise ValueError("unknown or unmapped objects must remain uncertain")
        return self


class PersonRegionVisibility(ContractModel):
    person_observation_id: ContractToken
    region: BodyRegion
    visibility: VisibilityAssessment


class PpeAssociationCandidate(ContractModel):
    """Observable item/person relation candidate, never a compliance result."""

    association_id: ContractToken
    person_observation_id: ContractToken
    item_observation_id: ContractToken
    relevant_region: BodyRegion
    score: Score
    uncertainty: UncertaintyAssessment


class ImagePoint(ContractModel):
    x: PixelCoordinate
    y: PixelCoordinate


class ImageMotionSample(ContractModel):
    """Image-plane displacement only; it is not physical speed or direction."""

    reference_point: MotionPointReference
    from_frame_index: NonNegativeInt
    to_frame_index: NonNegativeInt
    from_timestamp_ms: NonNegativeInt
    to_timestamp_ms: NonNegativeInt
    from_point: ImagePoint
    to_point: ImagePoint

    @model_validator(mode="after")
    def _validate_interval(self) -> ImageMotionSample:
        if self.to_frame_index <= self.from_frame_index:
            raise ValueError("motion sample requires increasing frame indices")
        if self.to_timestamp_ms <= self.from_timestamp_ms:
            raise ValueError("motion sample requires a positive observed interval")
        return self


class TrackObservation(ContractModel):
    """One process-local assignment; track_id has no identity meaning."""

    track_id: NonNegativeInt
    observation_id: ContractToken
    age_frames: PositiveInt
    motion: ImageMotionSample | None = None
    uncertainty: UncertaintyAssessment


class UnsupportedWarehouseModelResultVersion(ValueError):
    """The caller cannot consume the supplied warehouse result version."""


class WarehouseModelResultV1(ContractModel):
    """Canonical result for one frame from one exact inference subject."""

    schema_version: Literal[1] = 1
    artifact: ArtifactReference
    frame: FrameReference
    task_results: tuple[TaskResult, ...] = Field(min_length=6, max_length=6)
    observations: tuple[ObjectObservation, ...] = Field(default=(), max_length=1024)
    person_regions: tuple[PersonRegionVisibility, ...] = Field(default=(), max_length=1024)
    ppe_associations: tuple[PpeAssociationCandidate, ...] = Field(default=(), max_length=1024)
    tracks: tuple[TrackObservation, ...] = Field(default=(), max_length=1024)
    tracker_generation: PositiveInt | None = None
    tracker_reset_reason: TrackerResetReason | None = None

    @field_validator("task_results")
    @classmethod
    def _sort_tasks(cls, values: tuple[TaskResult, ...]) -> tuple[TaskResult, ...]:
        return tuple(sorted(values, key=lambda item: item.task_id.value))

    @field_validator("observations")
    @classmethod
    def _sort_observations(
        cls, values: tuple[ObjectObservation, ...]
    ) -> tuple[ObjectObservation, ...]:
        return tuple(sorted(values, key=lambda item: item.observation_id))

    @field_validator("person_regions")
    @classmethod
    def _sort_regions(
        cls, values: tuple[PersonRegionVisibility, ...]
    ) -> tuple[PersonRegionVisibility, ...]:
        return tuple(sorted(values, key=lambda item: (item.person_observation_id, item.region)))

    @field_validator("ppe_associations")
    @classmethod
    def _sort_associations(
        cls, values: tuple[PpeAssociationCandidate, ...]
    ) -> tuple[PpeAssociationCandidate, ...]:
        return tuple(sorted(values, key=lambda item: item.association_id))

    @field_validator("tracks")
    @classmethod
    def _sort_tracks(cls, values: tuple[TrackObservation, ...]) -> tuple[TrackObservation, ...]:
        return tuple(sorted(values, key=lambda item: item.track_id))

    @model_validator(mode="after")
    def _validate_result(self) -> WarehouseModelResultV1:
        self._validate_task_set()
        observations = self._validate_observations()
        self._validate_regions(observations)
        self._validate_associations(observations)
        self._validate_tracks(observations)
        self._validate_task_output_states()
        return self

    def _validate_task_set(self) -> None:
        task_ids = tuple(item.task_id for item in self.task_results)
        expected = tuple(WarehouseModelTask)
        if task_ids != expected:
            raise ValueError("task_results must declare every Phase 4 task exactly once")

    def _validate_observations(self) -> dict[str, ObjectObservation]:
        by_id = {item.observation_id: item for item in self.observations}
        if len(by_id) != len(self.observations):
            raise ValueError("observation_id values must be unique within one frame")
        for item in self.observations:
            if item.box.x2 > self.frame.width or item.box.y2 > self.frame.height:
                raise ValueError("object box must remain inside the declared frame space")
        return by_id

    def _validate_regions(self, observations: Mapping[str, ObjectObservation]) -> None:
        keys = {(item.person_observation_id, item.region) for item in self.person_regions}
        if len(keys) != len(self.person_regions):
            raise ValueError("person region observations must be unique")
        for item in self.person_regions:
            person = observations.get(item.person_observation_id)
            if person is None or person.label.canonical_class_id is not CanonicalClass.PERSON:
                raise ValueError("person region must reference a canonical person observation")

    def _validate_associations(self, observations: Mapping[str, ObjectObservation]) -> None:
        ids = {item.association_id for item in self.ppe_associations}
        if len(ids) != len(self.ppe_associations):
            raise ValueError("association_id values must be unique within one frame")
        pairs = {
            (item.person_observation_id, item.item_observation_id)
            for item in self.ppe_associations
        }
        if len(pairs) != len(self.ppe_associations):
            raise ValueError("PPE person/item association candidates must be unique")
        region_keys = {
            (item.person_observation_id, item.region) for item in self.person_regions
        }
        for item in self.ppe_associations:
            person = observations.get(item.person_observation_id)
            ppe = observations.get(item.item_observation_id)
            if person is None or person.label.canonical_class_id is not CanonicalClass.PERSON:
                raise ValueError("PPE association must reference a canonical person")
            ppe_class = None if ppe is None else ppe.label.canonical_class_id
            if ppe_class not in _PPE_CONCRETE_CLASSES:
                raise ValueError("PPE association must reference a concrete PPE observation")
            if PPE_CLASS_BODY_REGIONS[ppe_class] is not item.relevant_region:
                raise ValueError("PPE association region does not match its item class")
            if (item.person_observation_id, item.relevant_region) not in region_keys:
                raise ValueError("PPE association requires a matching person-region assessment")

    def _validate_tracks(self, observations: Mapping[str, ObjectObservation]) -> None:
        track_ids = {item.track_id for item in self.tracks}
        if len(track_ids) != len(self.tracks):
            raise ValueError("track_id values must be unique within one frame")
        for item in self.tracks:
            observation = observations.get(item.observation_id)
            class_id = None if observation is None else observation.label.canonical_class_id
            if class_id not in _TRACKABLE_CLASSES:
                raise ValueError("track must reference a trackable canonical observation")
            if item.motion is not None:
                if item.motion.to_frame_index != self.frame.frame_index:
                    raise ValueError("motion sample must end at the current frame index")
                if item.motion.to_timestamp_ms != self.frame.timestamp_ms:
                    raise ValueError("motion sample must end at the current frame timestamp")
                points = (item.motion.from_point, item.motion.to_point)
                if any(
                    point.x > self.frame.width or point.y > self.frame.height for point in points
                ):
                    raise ValueError("motion sample must remain inside the declared frame space")
                assert observation is not None
                if item.motion.reference_point is MotionPointReference.BOX_CENTER:
                    expected_x = (observation.box.x1 + observation.box.x2) / 2.0
                    expected_y = (observation.box.y1 + observation.box.y2) / 2.0
                else:
                    expected_x = (observation.box.x1 + observation.box.x2) / 2.0
                    expected_y = observation.box.y2
                if (
                    abs(item.motion.to_point.x - expected_x) > 1e-6
                    or abs(item.motion.to_point.y - expected_y) > 1e-6
                ):
                    raise ValueError(
                        "motion sample endpoint must match its current box reference point"
                    )

    def _validate_task_output_states(self) -> None:
        statuses = {item.task_id: item.status for item in self.task_results}
        output_counts = {task: 0 for task in WarehouseModelTask}
        for observation in self.observations:
            for task in observation.task_ids:
                output_counts[task] += 1
        output_counts[WarehouseModelTask.VISIBLE_PPE] += len(self.person_regions)
        output_counts[WarehouseModelTask.VISIBLE_PPE] += len(self.ppe_associations)
        output_counts[WarehouseModelTask.PROCESS_LOCAL_TRACKING] += len(self.tracks)

        output_statuses = {TaskResultStatus.PRODUCED, TaskResultStatus.UNCERTAIN}
        for task, count in output_counts.items():
            status = statuses[task]
            if count and status not in output_statuses:
                raise ValueError("task output conflicts with its declared result status")
            if status is TaskResultStatus.PRODUCED and not count:
                raise ValueError("a PRODUCED task must carry at least one observable output")

        tracking_status = statuses[WarehouseModelTask.PROCESS_LOCAL_TRACKING]
        if tracking_status in output_statuses | {TaskResultStatus.NO_OBSERVATION}:
            if self.tracker_generation is None:
                raise ValueError("supported tracking requires tracker_generation")
        elif self.tracker_generation is not None or self.tracker_reset_reason is not None:
            raise ValueError("unavailable tracking cannot claim tracker state")
        if self.tracker_reset_reason is not None and self.tracker_generation is None:
            raise ValueError("tracker reset requires tracker_generation")

    @property
    def content_digest(self) -> str:
        return canonical_sha256(cast(JsonValue, self.model_dump(mode="json")))

    def canonical_bytes(self) -> bytes:
        return canonical_bytes(cast(JsonValue, self.model_dump(mode="json")))

    @classmethod
    def from_json(cls, raw: bytes | str) -> WarehouseModelResultV1:
        from warehouse_vpc.contracts.canonical import parse_json_strict

        value = parse_json_strict(raw)
        if not isinstance(value, dict) or value.get("schema_version") != 1:
            raise UnsupportedWarehouseModelResultVersion(
                "warehouse model result schema version is unsupported"
            )
        return cls.model_validate(value)


__all__ = [
    "APPROVED_PRESET_MODEL_TASKS",
    "CANONICAL_CLASS_PARENTS",
    "PPE_CLASS_BODY_REGIONS",
    "TASK_CLASS_BOUNDARIES",
    "WAREHOUSE_MODEL_RESULT_SCHEMA_VERSION",
    "WAREHOUSE_ONTOLOGY_ID",
    "WAREHOUSE_ONTOLOGY_VERSION",
    "ArtifactReference",
    "BodyRegion",
    "CanonicalClass",
    "FrameReference",
    "ImageMotionSample",
    "ImagePoint",
    "LabelObservation",
    "LabelStatus",
    "MotionPointReference",
    "ObjectObservation",
    "ObservationReason",
    "PersonRegionVisibility",
    "PixelBox",
    "PpeAssociationCandidate",
    "TaskResult",
    "TaskResultStatus",
    "TrackObservation",
    "TrackerResetReason",
    "UncertaintyAssessment",
    "UncertaintyStatus",
    "UnsupportedWarehouseModelResultVersion",
    "VisibilityAssessment",
    "VisibilityStatus",
    "WarehouseModelResultV1",
    "WarehouseModelTask",
    "is_subtype",
]
