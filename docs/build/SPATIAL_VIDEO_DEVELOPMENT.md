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
