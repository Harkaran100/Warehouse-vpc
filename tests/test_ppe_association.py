"""Geometric PPE associations do not imply compliance or missing PPE."""
import pytest

from warehouse_vpc.common.types import BoundingBox, Detection
from warehouse_vpc.ppe_association import AssociationStatus, associate_ppe


def detection(label: str, box: tuple[float, float, float, float], frame: int = 0) -> Detection:
    return Detection(label, 0.9, BoundingBox(*box), frame, float(frame))


def test_matches_known_ppe_and_ignores_other_objects() -> None:
    items = [detection("person", (0, 0, 100, 200)),
             detection("hard-hat", (20, 0, 60, 30)),
             detection("forklift", (0, 0, 100, 100)),
             detection("protective-gloves", (80, 80, 120, 100))]
    result = associate_ppe(items)
    assert [(r.ppe_index, r.status, r.person_indexes) for r in result] == [
        (1, AssociationStatus.MATCHED, (0,)), (3, AssociationStatus.MATCHED, (0,)),
    ]


def test_ambiguous_overlap_is_not_assigned_to_one_person() -> None:
    result = associate_ppe([detection("person", (0, 0, 100, 100)),
                            detection("person", (50, 0, 150, 100)),
                            detection("hard-hat", (60, 0, 90, 20))])
    assert result[0].status == AssociationStatus.AMBIGUOUS
    assert result[0].person_indexes == (0, 1)


def test_unmatched_detection_and_absence_do_not_imply_noncompliance() -> None:
    result = associate_ppe([detection("person", (0, 0, 50, 100)),
                            detection("safety-footwear", (100, 100, 120, 120))])
    assert result[0].status == AssociationStatus.UNMATCHED
    assert result[0].person_indexes == ()
    assert associate_ppe([detection("person", (0, 0, 50, 100))]) == ()


@pytest.mark.parametrize("threshold", [0, -1, 1.1, float("nan"), float("inf")])
def test_rejects_invalid_threshold(threshold: float) -> None:
    with pytest.raises(ValueError):
        associate_ppe([], minimum_coverage=threshold)


def test_rejects_invalid_boxes_and_mixed_frames() -> None:
    with pytest.raises(ValueError):
        associate_ppe([detection("hard-hat", (2, 0, 1, 1))])
    with pytest.raises(ValueError):
        associate_ppe([detection("person", (0, 0, 10, 10)),
                       detection("hard-hat", (0, 0, 1, 1), frame=1)])
