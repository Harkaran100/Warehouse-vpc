"""Conservative, per-frame geometric association of PPE detections to people.

These are candidate associations, not evidence that PPE is worn correctly.
An unmatched or absent PPE detection does not prove that PPE is missing:
occlusion, image quality, visibility, and detector errors all matter. This
module neither evaluates compliance nor produces alerts.
"""
from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum

from warehouse_vpc.common.types import BoundingBox, Detection

PPE_LABELS = frozenset({
    "eye-protection", "hard-hat", "high-visibility-garment",
    "protective-gloves", "safety-footwear",
})


class AssociationStatus(str, Enum):
    MATCHED = "MATCHED"
    AMBIGUOUS = "AMBIGUOUS"
    UNMATCHED = "UNMATCHED"


@dataclass(frozen=True)
class PpeAssociation:
    """Indexes refer to the original input sequence, not persistent track IDs."""

    ppe_index: int
    status: AssociationStatus
    person_indexes: tuple[int, ...]


def _validate_box(box: BoundingBox) -> None:
    if not all(math.isfinite(value) for value in (box.x1, box.y1, box.x2, box.y2)):
        raise ValueError("bounding boxes must have finite coordinates")
    if box.x2 <= box.x1 or box.y2 <= box.y1:
        raise ValueError("bounding boxes must have positive area")


def _coverage(item: BoundingBox, person: BoundingBox) -> float:
    width = max(0.0, min(item.x2, person.x2) - max(item.x1, person.x1))
    height = max(0.0, min(item.y2, person.y2) - max(item.y1, person.y1))
    return width * height / item.area


def associate_ppe(
    detections: Sequence[Detection], *, minimum_coverage: float = 0.5,
) -> tuple[PpeAssociation, ...]:
    """Find people covering each PPE box in a single frame.

    Coverage is intersection area divided by PPE-box area. One candidate is
    a geometric match; multiple candidates are ambiguous and none is chosen.
    Other labels are ignored. Bounding boxes and frame identity are validated
    for relevant detections. This method does not reason about body parts,
    depth, occlusion, or whether a person is actually wearing the item.
    """
    if not math.isfinite(minimum_coverage) or not 0 < minimum_coverage <= 1:
        raise ValueError("minimum_coverage must be finite and in (0, 1]")

    relevant = [(index, detection) for index, detection in enumerate(detections)
                if detection.label == "person" or detection.label in PPE_LABELS]
    frame_keys = {(d.frame_index, d.timestamp_s) for _, d in relevant}
    if any(not math.isfinite(d.timestamp_s) for _, d in relevant) or len(frame_keys) > 1:
        raise ValueError("relevant detections must belong to the same frame")
    for _, detection in relevant:
        _validate_box(detection.box)
    people = [(index, d) for index, d in relevant if d.label == "person"]
    results = []
    for index, item in relevant:
        if item.label not in PPE_LABELS:
            continue
        candidates = tuple(person_index for person_index, person in people
                           if _coverage(item.box, person.box) >= minimum_coverage)
        status = (AssociationStatus.UNMATCHED if not candidates else
                  AssociationStatus.MATCHED if len(candidates) == 1 else
                  AssociationStatus.AMBIGUOUS)
        results.append(PpeAssociation(index, status, candidates))
    return tuple(results)
