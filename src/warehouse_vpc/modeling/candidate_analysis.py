"""Offline diagnostic metrics for saved P4-017 YOLO predictions."""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from warehouse_vpc.modeling.model_result_adapter import P4_016A_CLASS_ORDER

IOU_THRESHOLDS = tuple(value / 100.0 for value in range(50, 96, 5))


class CandidateAnalysisError(ValueError):
    """Saved evaluation rows cannot be analyzed safely."""


@dataclass(frozen=True, slots=True)
class FrameAnalysis:
    prediction_classes: NDArray[np.int64]
    confidences: NDArray[np.float64]
    true_positives: NDArray[np.bool_]
    target_classes: NDArray[np.int64]
    excluded_serialized_zero_area_predictions: int


def _parse_rows(
    lines: Iterable[str], *, prediction: bool
) -> tuple[NDArray[np.int64], NDArray[np.float64], NDArray[np.float64], int]:
    expected = 6 if prediction else 5
    classes: list[int] = []
    confidences: list[float] = []
    boxes: list[tuple[float, float, float, float]] = []
    excluded_zero_area = 0
    for line in lines:
        fields = line.split()
        if len(fields) != expected:
            raise CandidateAnalysisError("saved YOLO row has an invalid shape")
        try:
            values = tuple(float(field) for field in fields)
        except ValueError as error:
            raise CandidateAnalysisError("saved YOLO row is not numeric") from error
        if not all(math.isfinite(value) for value in values):
            raise CandidateAnalysisError("saved YOLO row is not finite")
        class_index = int(values[0])
        if values[0] != class_index or not 0 <= class_index < len(P4_016A_CLASS_ORDER):
            raise CandidateAnalysisError("saved YOLO class is invalid")
        center_x, center_y, width, height = values[1:5]
        if width <= 0.0 or height <= 0.0:
            if prediction:
                excluded_zero_area += 1
                continue
            raise CandidateAnalysisError("saved YOLO box is empty")
        confidence = values[5] if prediction else 1.0
        if not 0.0 <= confidence <= 1.0:
            raise CandidateAnalysisError("saved YOLO confidence is invalid")
        classes.append(class_index)
        confidences.append(confidence)
        boxes.append(
            (
                center_x - width / 2.0,
                center_y - height / 2.0,
                center_x + width / 2.0,
                center_y + height / 2.0,
            )
        )
    return (
        np.asarray(classes, dtype=np.int64),
        np.asarray(confidences, dtype=np.float64),
        np.asarray(boxes, dtype=np.float64).reshape((-1, 4)),
        excluded_zero_area,
    )


def _box_iou(
    targets: NDArray[np.float64], predictions: NDArray[np.float64]
) -> NDArray[np.float64]:
    if not len(targets) or not len(predictions):
        return np.zeros((len(targets), len(predictions)), dtype=np.float64)
    intersection_min = np.maximum(targets[:, None, :2], predictions[None, :, :2])
    intersection_max = np.minimum(targets[:, None, 2:], predictions[None, :, 2:])
    intersection_shape = np.maximum(intersection_max - intersection_min, 0.0)
    intersection = intersection_shape[..., 0] * intersection_shape[..., 1]
    target_area = np.prod(targets[:, 2:] - targets[:, :2], axis=1)[:, None]
    prediction_area = np.prod(predictions[:, 2:] - predictions[:, :2], axis=1)[None, :]
    return np.asarray(
        intersection / np.maximum(target_area + prediction_area - intersection, 1e-12),
        dtype=np.float64,
    )


def analyze_frame(
    *, ground_truth_lines: Iterable[str], prediction_lines: Iterable[str]
) -> FrameAnalysis:
    """Match one frame exactly as the Ultralytics greedy validator does."""

    target_classes, _target_confidences, target_boxes, excluded_targets = _parse_rows(
        ground_truth_lines, prediction=False
    )
    prediction_classes, confidences, prediction_boxes, excluded_predictions = _parse_rows(
        prediction_lines, prediction=True
    )
    if excluded_targets:
        raise CandidateAnalysisError("ground-truth box exclusion is prohibited")
    correct = np.zeros((len(prediction_classes), len(IOU_THRESHOLDS)), dtype=np.bool_)
    ious = _box_iou(target_boxes, prediction_boxes)
    if len(target_classes) and len(prediction_classes):
        ious *= target_classes[:, None] == prediction_classes[None, :]
        for column, threshold in enumerate(IOU_THRESHOLDS):
            target_indices, prediction_indices = np.nonzero(ious >= threshold)
            if not len(target_indices):
                continue
            matches = np.column_stack((target_indices, prediction_indices))
            if len(matches) > 1:
                scores = ious[matches[:, 0], matches[:, 1]]
                matches = matches[np.argsort(scores)[::-1]]
                _, first_prediction = np.unique(matches[:, 1], return_index=True)
                matches = matches[first_prediction]
                _, first_target = np.unique(matches[:, 0], return_index=True)
                matches = matches[first_target]
            correct[matches[:, 1], column] = True
    return FrameAnalysis(
        prediction_classes=prediction_classes,
        confidences=confidences,
        true_positives=correct,
        target_classes=target_classes,
        excluded_serialized_zero_area_predictions=excluded_predictions,
    )


def _average_precision(recall: NDArray[np.float64], precision: NDArray[np.float64]) -> float:
    last_recall = recall[-1] if len(recall) else 1.0
    modified_recall = np.concatenate(([0.0], recall, [last_recall], [1.0]))
    modified_precision = np.concatenate(([1.0], precision, [0.0], [0.0]))
    modified_precision = np.flip(np.maximum.accumulate(np.flip(modified_precision)))
    x_values = np.linspace(0.0, 1.0, 101)
    return float(np.trapezoid(np.interp(x_values, modified_recall, modified_precision), x_values))


def summarize_frames(
    frames: Iterable[FrameAnalysis], *, operating_confidence: float = 0.25
) -> tuple[dict[str, float | int | str], ...]:
    """Compute class diagnostics without turning partial labels into release gates."""

    frame_values = tuple(frames)
    if not frame_values:
        raise CandidateAnalysisError("candidate analysis has no frames")
    prediction_classes = np.concatenate([frame.prediction_classes for frame in frame_values])
    confidences = np.concatenate([frame.confidences for frame in frame_values])
    true_positives = np.concatenate([frame.true_positives for frame in frame_values])
    target_classes = np.concatenate([frame.target_classes for frame in frame_values])
    order = np.argsort(-confidences)
    prediction_classes = prediction_classes[order]
    confidences = confidences[order]
    true_positives = true_positives[order]

    summaries: list[dict[str, float | int | str]] = []
    for class_index, class_name in enumerate(P4_016A_CLASS_ORDER):
        targets = int(np.sum(target_classes == class_index))
        selected = prediction_classes == class_index
        class_tp = true_positives[selected]
        class_confidence = confidences[selected]
        cumulative_tp = np.cumsum(class_tp, axis=0)
        cumulative_fp = np.cumsum(~class_tp, axis=0)
        ap_values: list[float] = []
        for column in range(len(IOU_THRESHOLDS)):
            recall = cumulative_tp[:, column] / max(targets, 1)
            precision = cumulative_tp[:, column] / np.maximum(
                cumulative_tp[:, column] + cumulative_fp[:, column], 1
            )
            ap_values.append(_average_precision(recall, precision))
        operating = class_confidence >= operating_confidence
        operating_tp = int(np.sum(class_tp[operating, 0]))
        operating_predictions = int(np.sum(operating))
        precision_at_operating = operating_tp / max(operating_predictions, 1)
        recall_at_operating = operating_tp / max(targets, 1)
        summaries.append(
            {
                "class_id": class_name,
                "ground_truth_objects": targets,
                "predictions_at_0_25": operating_predictions,
                "precision_at_0_25_iou_0_50": precision_at_operating,
                "recall_at_0_25_iou_0_50": recall_at_operating,
                "ap_0_50": ap_values[0],
                "ap_0_50_0_95": sum(ap_values) / len(ap_values),
            }
        )
    return tuple(summaries)


__all__ = [
    "IOU_THRESHOLDS",
    "CandidateAnalysisError",
    "FrameAnalysis",
    "analyze_frame",
    "summarize_frames",
]
