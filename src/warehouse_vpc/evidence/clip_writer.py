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

import math
from pathlib import Path

import cv2
import numpy as np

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
    highlight_through_timestamp_s: float,
) -> None:
    """Write an annotated MP4 clip to *output_path*.

    Each frame is annotated before encoding:
      - Zone polygon, violating-track bounding box with elapsed timer,
        and all other detections are drawn by render_frame().
      - elapsed_s is computed per-frame as
        ``frame.timestamp_s - entry_timestamp_s``.

    Args:
        frames:               Ordered list of (Frame, detections) pairs,
                              typically the bounded evidence window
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
        highlight_through_timestamp_s:
                              Last timestamp known to belong to this occurrence.
                              Reused tracker IDs outside the occurrence remain
                              visible as context but are not highlighted.

    Raises:
        ValueError: If input frames or timing metadata violate the clip
                    contract.
        RuntimeError: If encoding succeeds incompletely or the resulting MP4
                      cannot be fully decoded and verified.
    """
    height, width = _validate_input_frames(
        frames,
        fps=fps,
        entry_timestamp_s=entry_timestamp_s,
        highlight_through_timestamp_s=highlight_through_timestamp_s,
    )

    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)

    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    writer = cv2.VideoWriter(str(path), fourcc, fps, (width, height))
    if not writer.isOpened():
        writer.release()
        raise RuntimeError(
            f"cv2.VideoWriter could not open '{path}' "
            f"(codec=mp4v, fps={fps}, size={width}x{height})"
        )

    try:
        for frame, detections in frames:
            elapsed_s = frame.timestamp_s - entry_timestamp_s
            highlights_occurrence = (
                entry_timestamp_s
                <= frame.timestamp_s
                <= highlight_through_timestamp_s
            )
            annotated = render_frame(
                image=frame.image,
                zone=zone,
                detections=detections,
                violating_track_id=(
                    violating_track_id if highlights_occurrence else -1
                ),
                elapsed_s=elapsed_s,
            )
            writer.write(annotated)
        writer.release()
        _validate_encoded_clip(
            path,
            expected_frame_count=len(frames),
            expected_width=width,
            expected_height=height,
            expected_fps=fps,
        )
    except Exception:
        writer.release()
        path.unlink(missing_ok=True)
        raise


def _validate_input_frames(
    frames: list[tuple[Frame, list[TrackedDetection]]],
    *,
    fps: float,
    entry_timestamp_s: float,
    highlight_through_timestamp_s: float,
) -> tuple[int, int]:
    """Validate the complete bounded frame set before opening the encoder."""
    if not frames:
        raise ValueError("write_clip() received an empty frames list")
    if not math.isfinite(fps) or fps <= 0:
        raise ValueError(f"fps must be finite and > 0, got {fps}")
    if not math.isfinite(entry_timestamp_s) or entry_timestamp_s < 0:
        raise ValueError("entry_timestamp_s must be finite and >= 0")
    if (
        not math.isfinite(highlight_through_timestamp_s)
        or highlight_through_timestamp_s < entry_timestamp_s
    ):
        raise ValueError(
            "highlight_through_timestamp_s must be finite and >= entry_timestamp_s"
        )

    expected_shape: tuple[int, int, int] | None = None
    previous_index: int | None = None
    previous_timestamp_s: float | None = None
    for position, (frame, _) in enumerate(frames):
        image = frame.image
        if not isinstance(image, np.ndarray):
            raise TypeError(f"frame {position} image must be a numpy array")
        if image.dtype != np.uint8:
            raise ValueError(
                f"frame {position} image dtype must be uint8, got {image.dtype}"
            )
        if image.ndim != 3 or image.shape[2] != 3:
            raise ValueError(
                f"frame {position} image must have BGR shape (H, W, 3), "
                f"got {image.shape}"
            )
        if image.shape[0] < 1 or image.shape[1] < 1:
            raise ValueError(f"frame {position} image dimensions must be positive")
        if expected_shape is None:
            expected_shape = image.shape
        elif image.shape != expected_shape:
            raise ValueError(
                f"frame {position} dimensions {image.shape[1]}x{image.shape[0]} "
                f"do not match first frame {expected_shape[1]}x{expected_shape[0]}"
            )
        if not math.isfinite(frame.timestamp_s) or frame.timestamp_s < 0:
            raise ValueError(
                f"frame {position} timestamp_s must be finite and >= 0"
            )
        if previous_timestamp_s is not None and frame.timestamp_s <= previous_timestamp_s:
            raise ValueError("clip frame timestamps must be strictly increasing")
        if previous_index is not None and frame.index <= previous_index:
            raise ValueError("clip frame indices must be strictly increasing")
        previous_timestamp_s = frame.timestamp_s
        previous_index = frame.index

    assert expected_shape is not None
    return expected_shape[0], expected_shape[1]


def _validate_encoded_clip(
    path: Path,
    *,
    expected_frame_count: int,
    expected_width: int,
    expected_height: int,
    expected_fps: float,
) -> None:
    """Fully decode a bounded MP4 and reject silent encoder corruption."""
    try:
        encoded_size = path.stat().st_size
    except OSError as exc:
        raise RuntimeError(f"Encoded clip was not created: '{path}'") from exc
    if encoded_size <= 0:
        raise RuntimeError(f"Encoded clip is empty: '{path}'")

    capture = cv2.VideoCapture(str(path))
    if not capture.isOpened():
        capture.release()
        raise RuntimeError(f"Encoded clip cannot be reopened: '{path}'")

    try:
        encoded_width = round(capture.get(cv2.CAP_PROP_FRAME_WIDTH))
        encoded_height = round(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
        encoded_fps = capture.get(cv2.CAP_PROP_FPS)
        if (encoded_width, encoded_height) != (expected_width, expected_height):
            raise RuntimeError(
                "Encoded clip dimensions do not match input: "
                f"expected {expected_width}x{expected_height}, got "
                f"{encoded_width}x{encoded_height}"
            )
        if not math.isfinite(encoded_fps) or not math.isclose(
            encoded_fps,
            expected_fps,
            rel_tol=0.02,
            abs_tol=0.1,
        ):
            raise RuntimeError(
                "Encoded clip FPS does not match request: "
                f"expected {expected_fps}, got {encoded_fps}"
            )

        decoded_count = 0
        while True:
            ok, image = capture.read()
            if not ok:
                break
            if image is None or image.shape[:2] != (
                expected_height,
                expected_width,
            ):
                raise RuntimeError(
                    f"Encoded clip frame {decoded_count} has invalid dimensions"
                )
            decoded_count += 1
    finally:
        capture.release()

    if decoded_count != expected_frame_count:
        raise RuntimeError(
            "Encoded clip frame count does not match input: "
            f"expected {expected_frame_count}, decoded {decoded_count}"
        )
