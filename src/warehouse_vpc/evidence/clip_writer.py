"""Clip writer — encodes an annotated MP4 clip from a list of frame pairs.

write_clip() is a pure function: it takes already-gathered
(Frame, detections) pairs and writes one MP4 file to disk.  It has no
internal state and no knowledge of ring buffers or event lifecycles.

Annotation contract (delegates to renderer.py):
  - Yellow polygon : zone boundary
  - Red box        : violating track, labelled with elapsed time since entry
  - White boxes    : all other detections in that frame
"""
from __future__ import annotations

from pathlib import Path

import cv2

from warehouse_vpc.common.types import Frame, TrackedDetection
from warehouse_vpc.evidence.renderer import render_frame
from warehouse_vpc.zones.model import Zone


def write_clip(
    frames: list[tuple[Frame, list[TrackedDetection]]],
    output_path: str,
    fps: float,
    zone: Zone,
    violating_track_id: int,
    entry_timestamp_s: float,
) -> None:
    """Write an annotated MP4 clip to *output_path*.

    Each frame is annotated before encoding:
      - Zone polygon, violating-track bounding box with elapsed timer,
        and all other detections are drawn by render_frame().
      - elapsed_s is computed per-frame as
        ``frame.timestamp_s - entry_timestamp_s``.

    Args:
        frames:               Ordered list of (Frame, detections) pairs,
                              typically the pre-roll + post-roll window
                              assembled by EvidenceCapture.
        output_path:          Absolute or relative path for the output
                              ``.mp4`` file.  Parent directories are
                              created automatically.
        fps:                  Playback frame rate written into the MP4
                              container.  Must match the source stream FPS.
        zone:                 Zone whose polygon is drawn on every frame.
        violating_track_id:   Track ID highlighted in red.
        entry_timestamp_s:    Clip-relative t=0 reference; the elapsed
                              timer shown in the annotation.

    Raises:
        RuntimeError: If *frames* is empty or if the VideoWriter cannot
                      be opened (e.g. unsupported codec on this platform).
    """
    if not frames:
        raise RuntimeError("write_clip() received an empty frames list")

    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)

    # Derive frame dimensions from the first image (all frames share shape).
    first_image = frames[0][0].image
    height, width = first_image.shape[:2]

    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    writer = cv2.VideoWriter(str(path), fourcc, fps, (width, height))
    if not writer.isOpened():
        raise RuntimeError(
            f"cv2.VideoWriter could not open '{path}' "
            f"(codec=mp4v, fps={fps}, size={width}x{height})"
        )

    try:
        for frame, detections in frames:
            elapsed_s = frame.timestamp_s - entry_timestamp_s
            annotated = render_frame(
                image=frame.image,
                zone=zone,
                detections=detections,
                violating_track_id=violating_track_id,
                elapsed_s=elapsed_s,
            )
            writer.write(annotated)
    except Exception:
        writer.release()
        path.unlink(missing_ok=True)
        raise
    else:
        writer.release()
