# Recorded-video spatial development

`scripts/spatial_video.py` runs YOLO/ByteTrack and the development spatial
monitor on one recording, saving per-frame observations to a new local JSONL
file. This is an offline prototype, not a real-time alert or validated safety
system. It requires the selected model, its dependencies, recorded footage,
and a measured calibration of the same fixed camera view.

Provide a JSON calibration file with the following shape. These numbers are
only a format example, not a calibration for any actual video:

```json
{
  "frame_width": 100,
  "frame_height": 100,
  "image_points": [[0, 0], [100, 0], [100, 100], [0, 100]],
  "world_points_m": [[0, 0], [10, 0], [10, 10], [0, 10]]
}
```

Measure four corresponding floor points in perimeter order: pixel positions
in `image_points`, physical positions in metres in `world_points_m`. They must
form convex quadrilaterals. The frame dimensions and pixel coordinates refer
to the image **after ingestion**, which scales the long edge to at most 1280
pixels. The command rejects frames with different dimensions. A moved camera,
changed crop or resolution, occluded contact points, sloped or uneven floor,
or inaccurate measurements invalidate or limit the estimates. Only points
inside the calibrated quadrilateral produce observations; the box bottom
centre is an approximate ground contact point.

For example, after supplying your own measured calibration and paths:

```bash
PYTHONPATH=src .venv/bin/python scripts/spatial_video.py \
  --video /path/to/recording.mp4 \
  --weights /path/to/best.pt \
  --calibration /path/to/measured-calibration.json \
  --output /path/to/new-observations.jsonl \
  --worker-label person --vehicle-label forklift --device mps
```

Run `--help` for configurable confidence and zone parameters. The labels must
match the checkpoint exactly. The output starts with configuration metadata,
then contains one record per frame, including empty observations. Observations
require at least two sufficiently close samples for a vehicle track; absence
of observations does not establish that an area is safe. Output uses exclusive
creation, so it will not overwrite an existing file. If processing fails, a
partial file may remain and should not be treated as a completed run. The
speed-dependent zone is a tunable heuristic, not a braking-distance model.

Optionally add `--event-threshold-m 2 --event-duration-s 0.5
--event-max-gap-s 0.5` to emit development proximity events in the JSONL
frame records. Events are disabled by default and cause no notifications or
operational action. Each worker/vehicle pair fires at most once while an
occurrence persists. A measured distance above the threshold ends it
immediately. Missing observations can bridge the configured maximum gap
between positive samples; that gap counts toward elapsed duration, so the
result does not prove continuous proximity. Set the gap above the frame
interval, and reset the evaluator when the tracking session resets. A new
event is emitted only on a positive observation, never during a missing frame.

Alternatively use `--event-dynamic-zone --event-duration-s 0.5
--event-max-gap-s 0.5` instead of `--event-threshold-m` to trigger on the
worker being inside the vehicle's speed-aware zone. The two trigger options
are mutually exclusive; both use the same duration and gap semantics. In
dynamic-zone mode a confirmed observation outside the zone ends an occurrence,
and each event records `trigger: "dynamic_zone"` with a null distance
threshold. The zone parameters (`--base-radius-m`, `--lookahead-s`, and
`--max-extension-m`) affect this trigger. These are development estimates,
not validated operational safety boundaries.

Add `--annotated-video /path/to/new-annotated.mp4` to write an optional MP4
alongside the JSONL. The overlay labels tracked boxes and displays available
pairwise distance, vehicle speed, zone membership, and candidate events. It
draws the speed-aware zone outline only when the entire outline projects within
the calibrated region. Frames without a valid observation show no estimate;
they do not indicate safety. Video and JSONL outputs both require new paths;
an encoder or processing failure can leave partial files. The overlay is for
development review and is not an operational safety display.
