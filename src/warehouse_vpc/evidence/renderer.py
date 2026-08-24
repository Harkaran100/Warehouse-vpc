"""Overlay renderer — draws zone polygon and detection boxes onto frames.

Two public functions:
  render_frame()   — annotates a numpy image array (copy); used for both
                     individual clip frames and the overlay still-frame.
  render_overlay() — convenience wrapper that takes a Frame object.

Colour scheme (BGR):
  Zone polygon          : yellow  (0, 255, 255)
  Violating track box   : red     (0, 0, 255)  + track ID + elapsed label
  Other detection boxes : white   (255, 255, 255) + track ID label
  Text drop shadow      : black   (0, 0, 0) offset 1px for readability
"""
from __future__ import annotations

from collections.abc import Sequence

import cv2
import numpy as np

from warehouse_vpc.common.types import Frame, TrackedDetection
from warehouse_vpc.zones.model import Zone

# BGR colour constants
_YELLOW = (0, 255, 255)
_RED = (0, 0, 255)
_WHITE = (255, 255, 255)
_BLACK = (0, 0, 0)

_FONT = cv2.FONT_HERSHEY_SIMPLEX
_FONT_SCALE = 0.5
_FONT_THICKNESS = 1
_BOX_THICKNESS = 2
_POLY_THICKNESS = 2


def render_frame(
    image: np.ndarray,
    zone: Zone,
    detections: list[TrackedDetection],
    violating_track_id: int,
    elapsed_s: float,
) -> np.ndarray:
    """Annotate a copy of `image` with zone polygon and detection boxes.

    Args:
        image:               BGR numpy array (H, W, 3).  Not modified in place.
        zone:                Zone whose polygon to draw in yellow.
        detections:          All detections for this frame.
        violating_track_id:  The track that triggered the violation — drawn red.
                             All other detections are drawn white.
        elapsed_s:           Seconds since entry_timestamp_s, shown in the
                             violating track's label.

    Returns:
        Annotated copy of `image`.
    """
    out = image.copy()

    # --- zone polygon ---
    pts = np.array(zone.polygon, dtype=np.int32).reshape((-1, 1, 2))
    cv2.polylines(out, [pts], isClosed=True, color=_YELLOW, thickness=_POLY_THICKNESS)

    # --- detection boxes ---
    for det in detections:
        x1 = int(det.box.x1)
        y1 = int(det.box.y1)
        x2 = int(det.box.x2)
        y2 = int(det.box.y2)

        is_violating = (det.track_id == violating_track_id)
        colour = _RED if is_violating else _WHITE

        cv2.rectangle(out, (x1, y1), (x2, y2), colour, _BOX_THICKNESS)

        if is_violating:
            label = f"track {det.track_id}  {elapsed_s:.1f}s"
        else:
            label = f"track {det.track_id}"

        _draw_text(out, label, x1, y1 - 6)

    return out


def render_overlay(
    frame: Frame,
    zone: Zone,
    detections: list[TrackedDetection],
    violating_track_id: int,
    elapsed_s: float,
) -> np.ndarray:
    """Convenience wrapper: annotates frame.image via render_frame().

    Args:
        frame:               Source Frame object.
        zone:                Zone whose polygon to draw.
        detections:          All detections for this frame.
        violating_track_id:  Track drawn in red with elapsed label.
        elapsed_s:           Seconds since entry_timestamp_s.

    Returns:
        Annotated copy of frame.image as a numpy array.
    """
    return render_frame(
        image=frame.image,
        zone=zone,
        detections=detections,
        violating_track_id=violating_track_id,
        elapsed_s=elapsed_s,
    )


def render_live_preview(
    frame: Frame,
    zones: Sequence[Zone],
    detections: Sequence[TrackedDetection],
) -> np.ndarray:
    """Render one development-only live preview without retaining its frame.

    This is intentionally a pure image transformation.  The local P2 overlay
    owns its bounded handoff and desktop window; evidence capture continues to
    use :func:`render_frame` with its event-specific highlighting rules.
    """

    out = frame.image.copy()
    for zone in zones:
        points = np.array(zone.polygon, dtype=np.int32).reshape((-1, 1, 2))
        cv2.polylines(out, [points], isClosed=True, color=_YELLOW, thickness=_POLY_THICKNESS)
        x, y = (int(zone.polygon[0][0]), int(zone.polygon[0][1]))
        _draw_text(out, f"zone {zone.name}", x, y - 6)
    for detection in detections:
        x1 = int(detection.box.x1)
        y1 = int(detection.box.y1)
        x2 = int(detection.box.x2)
        y2 = int(detection.box.y2)
        cv2.rectangle(out, (x1, y1), (x2, y2), _WHITE, _BOX_THICKNESS)
        _draw_text(
            out,
            f"{detection.label} {detection.confidence:.2f} track {detection.track_id}",
            x1,
            y1 - 6,
        )
    return out


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _draw_text(image: np.ndarray, text: str, x: int, y: int) -> None:
    """Draw text with a 1px black drop shadow for readability on any background."""
    # Clamp y so text doesn't go above the frame
    y = max(y, 12)
    # Shadow
    cv2.putText(image, text, (x + 1, y + 1), _FONT, _FONT_SCALE,
                _BLACK, _FONT_THICKNESS, cv2.LINE_AA)
    # Foreground
    cv2.putText(image, text, (x, y), _FONT, _FONT_SCALE,
                _WHITE, _FONT_THICKNESS, cv2.LINE_AA)
