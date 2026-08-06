# Layer 6 — Evidence Capture

**Parent plan:** [`00_V1_BUILD_PLAN.md`](00_V1_BUILD_PLAN.md)
**Version:** 0.1
**Date:** 2026-08-03
**Status:** Ready to execute
**Spec refs:** FR-074 (event fields), FR-075 (trigger traceability), FR-076 (evidence frame/clip), FR-077 (pre/post-event window), FR-079 (original result preserved)

---

## 1. Purpose

Layer 5 produces `CandidateEvent` objects in memory — structured, traceable, but entirely ephemeral. Nothing is written to disk. Layer 6 gives those events a permanent, reviewable form:

- A **video clip** of the violation window (pre-roll + violation + post-roll)
- A **still overlay frame** with the zone polygon and bounding boxes drawn
- A **structured event record** (JSON) tying the event fields to the file paths

After this layer, every shadow event has evidence that a human reviewer can open, watch, and label. That is the prerequisite for Layer 7 (review tool) and Layer 8 (precision reporting).

This layer also implements **GAP-L5-01**: by knowing when the clip ends (when the track exits the zone), we compute true dwell time and record it on the event. The VIOLATED+RESOLVED pair is built here.

---

## 2. What "evidence" means in v1

| Artefact | What it is | Spec ref |
|---|---|---|
| Pre/post clip | MP4 segment from `entry_timestamp_s - pre_roll_s` to `exit_timestamp_s + post_roll_s` | FR-076, FR-077 |
| Overlay frame | Single JPEG from the violation frame with zone polygon + detection boxes drawn | FR-076 |
| Event record | JSON file containing all `CandidateEvent` fields + evidence paths + dwell time | FR-074, FR-075 |

**v1 simplification:** clips are assembled from the ring buffer held in memory during the pipeline run. No raw video re-reading, no FFmpeg subprocess. Frames are written to MP4 using OpenCV's `VideoWriter`.

---

## 3. Design decisions

### 3.1 Ring buffer

The pipeline must buffer recent frames so it can write the pre-roll segment before the violation. A fixed-size ring buffer (`collections.deque(maxlen=N)`) holds the last N frames where N covers `pre_roll_s` at the configured FPS. The ring buffer lives in the agent loop (Layer 9), but its interface is defined here.

**v1 pre-roll default:** 5 seconds. At 5fps that is 25 frames.
**v1 post-roll default:** 3 seconds. At 5fps that is 15 frames.

**Storage format — JPEG compressed + detections co-stored (storage-agnostic interface):**
Raw numpy frames are never stored directly. On `push(frame, detections)`, each frame image is JPEG-encoded at quality 85 and stored as `bytes` alongside the `list[TrackedDetection]` for that frame. On `frames_since()` and `snapshot()`, frames are decoded back to numpy arrays before being returned as `(Frame, list[TrackedDetection])` pairs.

Storing detections alongside frames eliminates any need to re-run inference at clip-write time. The clip writer draws annotations using the stored detections — zero extra GPU cost. Each `TrackedDetection` is a tiny dataclass (~500 bytes for 10 detections per frame), negligible compared to the ~150 KB JPEG.

Rationale: a raw 1280×720 frame is ~2.76 MB. At quality 85, JPEG compresses it to ~150 KB (~18× reduction). At 25fps across 8 cameras, raw storage would require ~6 GB of ring buffer memory; JPEG+detections storage requires ~330 MB. The compression/decompression cost is negligible at v1's 5fps and the quality loss is invisible to human reviewers.

**Future-proofing:** to change storage format (e.g. lossless PNG, raw bytes), only `push()` and the internal decode in `frames_since()` change — zero impact on `EvidenceCapture`, clip writer, renderer, or any other caller. The interface is the contract; storage is an implementation detail.

### 3.2 RESOLVED event — fixing GAP-L5-01

The evaluator (Layer 5) fires `VIOLATED` at threshold crossing but has no exit event. Layer 6 introduces a companion concept: **track exit detection**.

The `EvidenceCapture` class wraps the evaluator. On each frame it:
1. Calls `evaluator.evaluate()` — collects any new `CandidateEvent` (VIOLATED)
2. Tracks which active violations are "open" (fired but track not yet expired)
3. Compares `evaluator.active_track_ids()` (public method, see Issue 1 fix) between frames — any track_id that disappears from the set has exited
4. On exit: records `exit_timestamp_s = current frame timestamp`, computes `dwell_s = exit_timestamp_s - _OpenEvent.entry_timestamp_s`
5. Continues collecting post-roll frames for `post_roll_s` seconds after exit, then writes clip + overlay + JSON

This is not a second `CandidateEvent` type in the vpd module — it is handled entirely inside the evidence layer as a lifecycle concern. The event record written to disk contains both `violation_timestamp_s` and `exit_timestamp_s`.

**Exit vs post-roll ordering (Issue 2):** These are two separate concerns. `exit_timestamp_s` is recorded the moment the track disappears from `active_track_ids()`. Post-roll collection continues independently until `post_roll_s` seconds have elapsed since exit. The clip is written only after both conditions are met: exit detected AND post-roll window elapsed. This means the event may complete 3 seconds after the person has left the zone — correct and expected.

**Pre-roll clip start guard (Issue 3):** Clip start time is `max(0.0, entry_timestamp_s - pre_roll_s)`. At startup or on short clips the full pre-roll may not be available — the clip is silently shorter. This is acceptable; the violation frame and post-roll are always present.

**`entry_timestamp_s` stability (Issue 4):** When VIOLATED fires, `EvidenceCapture` copies `CandidateEvent.entry_timestamp_s` into its own `_OpenEvent` struct immediately. It never reads this value from the evaluator state again. This is critical: the evaluator resets `entry_timestamp_s` when cooldown expires, which would corrupt `dwell_s` if read later. The `CandidateEvent` carries the correct value at the time of firing — capture it then, own it locally.

### 3.3 File layout

```
data/events/
└── {procedure_id}/
    └── {YYYYMMDD_HHMMSS_mmm}_{track_id}/   ← millisecond precision avoids collision
        ├── record.json      ← full schema-v2 event record
        ├── clip.mp4         ← pre + violation + post video
        ├── overlay.jpg      ← single frame at violation_timestamp_s with annotations
        └── location_profile.json ← exact evaluated profile snapshot
```

### 3.4 Overlay rendering and annotated clip

Both the overlay still-frame and every frame of the clip are annotated using the same renderer. Detections are drawn from data stored in the ring buffer — no re-inference required.

Colour scheme (OpenCV BGR values):
- Zone polygon: **yellow** `(0, 255, 255)` — visible on warehouse floor palette
- Detection box for violating track: **red** `(0, 0, 255)` with track ID + elapsed duration label
- Other person detections in frame: **white** `(255, 255, 255)` with track ID label
- Text drop shadow: black offset by 1px for readability on any background

The clip writer calls `render_frame()` on each frame before passing it to `cv2.VideoWriter`. The overlay still-frame is saved separately as `overlay.jpg` from the violation frame specifically.

### 3.5 Event record schema

```json
{
  "schema_version": 2,
  "procedure_id": "proc-w-saf-004-sample",
  "procedure_version": 1,
  "location_profile_id": "sample-camera-profile",
  "location_profile_version": 1,
  "location_profile_hash": "<sha256>",
  "template_id": "W-SAF-004",
  "mode": "SHADOW",
  "outcome": "VIOLATED",
  "track_id": 1,
  "zone_id": "aisle_1",
  "entity_category": "person",
  "rule_text": "PRESENT(person, aisle_1) during SCHEDULE_ACTIVE(forklift_hours) FOR >= 3s",
  "severity": "safety",
  "entry_timestamp_s": 1.4,
  "violation_timestamp_s": 4.4,
  "exit_timestamp_s": 12.6,
  "dwell_s": 11.2,
  "wall_time_violation": "2026-08-03T09:00:04.400+00:00",
  "clip_path": "data/events/proc-w-saf-004-sample/20260803_090001_1/clip.mp4",
  "overlay_path": "data/events/proc-w-saf-004-sample/20260803_090001_1/overlay.jpg",
  "location_profile_snapshot_path": "data/events/proc-w-saf-004-sample/20260803_090001_1/location_profile.json",
  "created_at": "2026-08-03T09:00:12.600+00:00"
}
```

---

## 4. Prerequisites

- Layer 5 complete and verified (✅)
- `CandidateEvent` imports cleanly from `warehouse_vpc.vpd`
- `Zone` and `contains()` available from `warehouse_vpc.zones`
- `Frame` and `BoundingBox` available from `warehouse_vpc.common.types`
- `data/events/` directory exists (create on first write)

---

## 5. Design notes (read before building)

**Note 1 — EvidenceCapture wraps ProcedureEvaluator, does not replace it.**
The evaluator stays pure (no I/O). `EvidenceCapture` is a stateful wrapper that calls `evaluator.evaluate()` and handles all file I/O. This keeps the evaluator unit-testable without a file system.

**Note 2 — Ring buffer ownership.**
In v1 the ring buffer is passed into `EvidenceCapture` from the calling script. In Layer 9 (agent) the ring buffer will live in the persistent agent loop. Do not embed it inside `EvidenceCapture` — keep it injectable.

**Note 3 — Post-roll requires buffering frames after the VIOLATED event.**
When a VIOLATED event fires, we do not yet have the post-roll frames. The writer must wait `post_roll_s` seconds before writing the clip. This means each open event is held in a pending state until exit is confirmed or post-roll expires.

**Note 4 — VideoWriter codec.**
Use `mp4v` codec on macOS. `avc1` (H.264) requires additional licensing. `mp4v` produces larger files but works out of the box on all platforms.

**Note 5 — One clip per track entry, not per VIOLATED event.**
If cooldown causes two VIOLATED events for the same track entry, they share one clip. The clip covers `entry → exit`; the event record lists the first violation timestamp. This is consistent with the intent: one dwell = one evidence package.

---

## 6. Steps

### L6-01 — `EvidenceRecord` type

**File:** `src/warehouse_vpc/evidence/model.py`

A frozen dataclass carrying all fields written to `record.json`. This is the
output type of the evidence layer — equivalent to `CandidateEvent` for Layer 5.

Fields: everything in `CandidateEvent` plus exit/dwell timestamps, wall time,
evidence paths, `location_profile_snapshot_path`, `created_at`, and `schema_version=2`.

Also define `EvidenceConfig` (Pydantic, extra="forbid"): `pre_roll_s: float = 5.0`, `post_roll_s: float = 3.0`, `output_dir: str = "data/events"`.

---

### L6-02 — Ring buffer

**File:** `src/warehouse_vpc/evidence/ring_buffer.py`

A fixed-size buffer with a **storage-agnostic public interface**. Each entry stores a frame image (JPEG-compressed) and its corresponding detections together. Callers push `(Frame, list[TrackedDetection])` pairs and receive them back — compression/decompression is fully hidden.

```python
class FrameRingBuffer:
    def __init__(self, max_frames: int, jpeg_quality: int = 85) -> None: ...
    def push(self, frame: Frame, detections: list[TrackedDetection]) -> None:
        ...  # JPEG-encodes frame, stores with detections
    def frames_since(
        self, timestamp_s: float
    ) -> list[tuple[Frame, list[TrackedDetection]]]: ...
    def snapshot(self) -> list[tuple[Frame, list[TrackedDetection]]]: ...
    @property
    def size(self) -> int: ...
    @property
    def capacity(self) -> int: ...
```

`frames_since(t)` returns `(Frame, detections)` pairs where `frame.timestamp_s >= t`. Used by `EvidenceCapture` for pre-roll retrieval and annotated clip assembly.

Internal storage uses a `_StoredFrame` private dataclass: `jpeg_bytes: bytes`, `detections: list[TrackedDetection]`, `index: int`, `timestamp_s: float`. Never exposed outside the class.

---

### L6-03 — Renderer

**File:** `src/warehouse_vpc/evidence/renderer.py`

Two functions — one for the overlay still-frame, one for annotating individual clip frames.

```python
def render_frame(
    image: np.ndarray,
    zone: Zone,
    detections: list[TrackedDetection],
    violating_track_id: int,
    elapsed_s: float,
) -> np.ndarray:
    """Annotate a single image (copy). Used for both clip frames and the overlay."""

def render_overlay(
    frame: Frame,
    zone: Zone,
    detections: list[TrackedDetection],
    violating_track_id: int,
    elapsed_s: float,
) -> np.ndarray:
    """Convenience wrapper: extracts frame.image and calls render_frame."""
```

`render_frame` draws on a copy of `image`:
- Zone polygon in yellow `(0, 255, 255)` via `cv2.polylines`
- Bounding box for `violating_track_id` in red `(0, 0, 255)` with `"track {id} {elapsed:.1f}s"` label
- All other detections in white `(255, 255, 255)` with track ID label
- Text has 1px black drop shadow for readability

The clip writer calls `render_frame` on every frame's image before writing to VideoWriter. `render_overlay` is called once on the violation frame to produce `overlay.jpg`.

---

### L6-04 — Clip writer

**File:** `src/warehouse_vpc/evidence/clip_writer.py`

```python
def write_clip(
    frames: list[tuple[Frame, list[TrackedDetection]]],
    output_path: str,
    fps: float,
    zone: Zone,
    violating_track_id: int,
    entry_timestamp_s: float,
) -> None:
```

For each `(frame, detections)` pair:
1. Compute `elapsed_s = frame.timestamp_s - entry_timestamp_s`
2. Call `render_frame(frame.image, zone, detections, violating_track_id, elapsed_s)`
3. Write annotated image to `cv2.VideoWriter`

Uses `mp4v` codec. Creates parent directories. Raises `RuntimeError` if no frames provided.

---

### L6-05 — `EvidenceCapture` — the stateful wrapper

**File:** `src/warehouse_vpc/evidence/capture.py`

This is the main class of the layer. It wraps `ProcedureEvaluator` and manages the open-event lifecycle.

**Prerequisite on `ProcedureEvaluator` (Issue 1):** Add a public method before building this step:
```python
def active_track_ids(self) -> set[int]:
    """Return the set of track IDs currently being accumulated."""
    return set(self._tracks.keys())
```
This avoids accessing `evaluator._tracks` directly from `EvidenceCapture`.

```python
class EvidenceCapture:
    def __init__(
        self,
        evaluator: ProcedureEvaluator,
        zone: Zone,
        ring_buffer: FrameRingBuffer,
        config: EvidenceConfig,
        fps: float,
    ) -> None: ...

    def process_frame(
        self,
        frame: Frame,
        detections: list[TrackedDetection],
        wall_time: datetime.datetime,
    ) -> list[EvidenceRecord]: ...

    def flush(self, final_timestamp_s: float) -> list[EvidenceRecord]: ...
```

Internal state: `dict[int, _OpenEvent]` keyed by track_id, where `_OpenEvent` holds:
- `entry_timestamp_s: float` — copied from `CandidateEvent` at VIOLATED time; never read from evaluator again (Issue 4)
- `violation_timestamp_s: float`
- `wall_time_violation: datetime`
- `candidate_event: CandidateEvent`
- `exit_timestamp_s: float | None` — set when track disappears from `active_track_ids()`
- `post_roll_frames: list[Frame]` — frames collected after exit

`process_frame` logic:
1. Push `frame` to `ring_buffer`
2. Call `evaluator.evaluate()` — for each new `CandidateEvent`, open an `_OpenEvent`, copying `entry_timestamp_s` locally
3. Get `current_ids = evaluator.active_track_ids()`; for each open event whose track_id is absent from `current_ids` → set `exit_timestamp_s = frame.timestamp_s`
4. For open events with `exit_timestamp_s` set, append `frame` to `post_roll_frames` until `frame.timestamp_s - exit_timestamp_s >= config.post_roll_s`
5. Once post-roll complete → assemble clip from `ring_buffer.frames_since(max(0.0, entry_timestamp_s - pre_roll_s))` + post_roll_frames, write clip + overlay + JSON → emit `EvidenceRecord` → close
6. Return list of completed `EvidenceRecord` objects

`flush(final_timestamp_s)` logic:
- For every open event still pending (track never exited before EOF), set `exit_timestamp_s = final_timestamp_s`
- Write whatever post-roll frames have been collected so far (clip ends at EOF — acceptable)
- Return all resulting `EvidenceRecord` objects
- Called once at the end of the frame loop to prevent silent event loss

---

### L6-06 — Unit tests

**File:** `tests/test_evidence_capture.py`

Synthetic frame sequences — no real video. Tests:
- Ring buffer returns correct frames for a given timestamp window
- Overlay renderer draws without error (smoke test — check output shape)
- Clip writer creates file with correct frame count (read back with cv2)
- `EvidenceCapture` emits `EvidenceRecord` after a complete violation+exit cycle
- `exit_timestamp_s > violation_timestamp_s` on emitted record
- `dwell_s = exit_timestamp_s - entry_timestamp_s` is correct
- No record emitted mid-violation (post-roll not yet complete)
- Event record JSON is valid and contains all required fields

---

### L6-07 — CLI script

**File:** `scripts/evidence_test.py`

Full pipeline: ingestion → tracking → `EvidenceCapture.process_frame()` → prints completed `EvidenceRecord` objects and verifies files exist on disk.

At end of clip, flush any open events (clips in progress at EOF are written with whatever post-roll was collected — real events shouldn't be dropped just because the clip ended).

---

## 7. Verification checklist

- [ ] `EvidenceRecord` and `EvidenceConfig` import from `warehouse_vpc.evidence`
- [ ] `FrameRingBuffer.frames_since()` returns correct subset
- [ ] `render_overlay()` returns an ndarray of same shape as input frame
- [ ] `write_clip()` writes a readable MP4 file
- [ ] `EvidenceCapture.process_frame()` returns empty list mid-violation
- [ ] `EvidenceCapture` emits `EvidenceRecord` after track exits zone
- [ ] `EvidenceRecord.dwell_s` equals `exit_timestamp_s - entry_timestamp_s`
- [ ] `record.json` exists on disk with all required fields after a run
- [ ] `clip.mp4` exists and is non-empty
- [ ] `overlay.jpg` exists and is non-empty
- [ ] `location_profile.json` exists and hashes to `location_profile_hash`
- [ ] All unit tests pass
- [ ] `evidence_test.py` runs end-to-end on sample clip

---

## 8. Definition of done

Layer 6 is done when the capture pipeline produces `record.json`, `clip.mp4`,
`overlay.jpg`, and `location_profile.json`; the record has correct dwell time and
profile trace; and all tests pass. GAP-L5-01 is resolved.

---

## 9. Handoff to Layer 7

Layer 7 indexes `record.json` metadata in SQLite, displays the clip and overlay,
and stores a separate human label. The paths in `EvidenceRecord` are the contract.
