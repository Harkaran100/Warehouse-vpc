# Combined recorded development analysis

`scripts.combined_analysis` runs the zone-count and worker–vehicle proximity
development evaluators on the same recorded video. It decodes each frame and
runs YOLO/ByteTrack once, then passes the resulting detections to both
evaluators. The results are local JSONL observations and candidates; they are
not production evidence or operational alerts.

## Prepare the inputs

- Connect the storage containing the selected checkpoint. The example below
  uses `config/detector.warehouse-development.json`; its checkpoint path is
  machine-specific. See [WAREHOUSE_DEVELOPMENT_MODEL.md](WAREHOUSE_DEVELOPMENT_MODEL.md).
- Prepare a location profile for the recording's camera, including its
  post-ingestion frame dimensions, a pixel-space zone and a schedule. The count
  rule's category, zone and schedule must match the selected detector and
  profile. `config/cameras/sample_profile.json` and
  `config/development/zone_count.json` are examples, not site measurements.
- Prepare camera-specific measured ground-plane calibration. Its `camera_id`
  and frame dimensions must match the location profile; a mismatch is rejected.
  Points must correspond to the same four ground points in perimeter order,
  with image coordinates in pixels and world coordinates in metres. The
  examples below show the format only: replace the points with actual
  measurements for the camera view. The measured image dimensions must match
  the frames emitted after ingestion, which caps the long image edge at 1280
  pixels.
- Configure labels and thresholds in `config/development/spatial_analysis.json`
  or a separate JSON file. The detector must enable the count category and
  both spatial labels. The example uses `person` and `forklift`; choose the
  exact class names emitted by the selected model. The example thresholds are
  development values, not safety distances.

For example, a file at `/path/to/measured-calibration.json` could have this
shape:

```json
{
  "camera_id": "sample",
  "frame_width": 1280,
  "frame_height": 720,
  "image_points": [[100, 100], [900, 100], [900, 600], [100, 600]],
  "world_points_m": [[0, 0], [8, 0], [8, 5], [0, 5]]
}
```

The four illustrative pairs above are not a calibration for a real camera.
Recalibrate if the camera position, orientation, zoom or frame geometry changes.

## Run

From the repository root, using the project Python environment:

```sh
python -m scripts.combined_analysis \
  --video /path/to/recording.mp4 \
  --detector config/detector.warehouse-development.json \
  --profile config/cameras/sample_profile.json \
  --count-rule config/development/zone_count.json \
  --calibration /path/to/measured-calibration.json \
  --spatial-config config/development/spatial_analysis.json \
  --wall-start 2026-01-05T12:00:00-05:00 \
  --output /path/to/new-combined-results.jsonl
```

Replace the example profile, rule, calibration and start time with the values
for the recording. `--wall-start` is the timezone-aware occurrence time of
frame zero; the count rule uses it to evaluate the configured schedule.
`--target-fps` can optionally sample the input. The output path must not already
exist. The tracker, count evaluator, spatial monitor and proximity evaluator are
reset at session boundaries.

Two additional development rules are opt-in. After adapting the example JSON
files to the camera and desired object categories, add either or both options:

```sh
--stationary-rule config/development/stationary_rule.json
--line-crossing-rule config/development/line_crossing_rule.json
```

Repeat either option with different JSON files to run several stationary or
line-crossing rules in the same tracker pass. Each rule needs a unique
`rule_id` across both types. Rules maintain separate track histories and emit
their own candidates; the run metadata records all configurations in
`stationary_configurations` and `line_crossing_configurations`. The singular
configuration fields remain available when exactly one rule of that type is
provided.

`--count-rule` and `--spatial-config` can likewise be repeated. Give each
count rule a distinct `rule_id`, and give each spatial configuration a distinct
`rule_id` (omitting it defaults to `proximity`). Every spatial configuration
has its own monitor and event state, so its motion-zone geometry and trigger
settings are independent. When more than one spatial configuration is used,
each proximity observation and candidate has a `rule_id`; the single-rule
record format stays unchanged. Count candidates already contain their rule ID
and configuration hash, and optional SQLite persistence records the matching
configuration for each rule. The plural metadata fields contain every
configuration; legacy singular count and spatial fields describe the first.

Count rules may specify an integer `release_count` below `minimum_count` to
reduce repeated candidates when counts fluctuate. The count must continuously
meet `minimum_count` for the whole configured duration before the candidate
fires; afterwards, the occurrence stays active until the count falls below
`release_count`. An inactive schedule, an excessive observation gap, or a
session reset also ends it. Omitting `release_count` preserves the original
behavior and the original configuration hash.

The stationary rule projects the bottom centre of each matching tracked box
onto the calibrated ground plane and checks its displacement from an anchor in
metres. A point outside the calibrated region clears that track's interval.
The line rule uses a finite directed line and bottom-centre points in
post-ingestion pixel coordinates; its direction is `both`,
`NEGATIVE_TO_POSITIVE` or `POSITIVE_TO_NEGATIVE` relative to the configured
start-to-end line. Both settings are examples, not warehouse safety policies.

To add visible PPE/person associations from the same detections, adapt the
example labels and coverage threshold, then add:

```sh
--ppe-config config/development/ppe_association.json
```

The detector must enable `person` and every PPE label listed in that file. The
coverage threshold is the fraction of a PPE bounding box covered by a person
box; the helper can associate visible, untracked PPE detections as well. It
returns `MATCHED`, `AMBIGUOUS`, or `UNMATCHED` for each visible PPE detection,
along with the corresponding boxes and any available track IDs. A match is
only a geometric candidate. No detected PPE, an unmatched item, or an ambiguous
match does not establish missing PPE or noncompliance.

For optional local count-candidate metadata persistence, add:

```sh
--candidate-db /path/to/new-count-candidates.db
```

The database and its SQLite companion paths must not already exist. Each count
candidate in the JSONL then contains an event and occurrence ID linking it to
the separate versioned SQLite record. The run metadata includes a content-derived
upload asset ID and a new processing-run ID. The runner reads the video to hash
it before processing; keep the input unchanged during the run. These records
store development metadata, not clips, event resolutions, or production review
evidence. JSONL and SQLite are separate writes, so an interruption can leave one
with a candidate missing from the other; inspect incomplete runs.

## Read the results

The first JSONL record is `run_started`, containing the configurations,
calibration and profile hash. Each `frame` record contains its source timestamp,
wall time, count candidates, proximity observations and proximity candidates.
It also includes `stationary_candidates` and `line_crossing_candidates`,
which are empty if those optional rules are not supplied.
`visible_ppe_associations` is `null` when PPE association is disabled and an
array when enabled; an empty array means no selected PPE boxes were detected.

To evaluate the experimental bounded outside-walkway/recent-vehicle-motion candidate,
adapt `config/development/walkway_traffic_rule.json`, add the observation,
walkway and traffic polygons to the camera profile, then pass
`--walkway-traffic-rule /path/to/rule.json`. The walkway must be contained
within and smaller than the observation zone; both use the same point-based
occupancy rule. The supplied sample profile does not contain a `walkway` zone.
The candidate requires a visible tracked person outside the walkway but inside
the observation zone, and a tracked vehicle in the traffic zone whose recent
calibrated motion estimate reaches the configured speed threshold. The first
vehicle sample is insufficient to estimate motion. The schedule gates the
candidate; it does not stand in for estimated movement. Output includes the
person and qualifying vehicle track IDs, estimated vehicle speeds and nominal
motion-estimation window (`2 × max_gap_s`; the actual available sample span can
be shorter). The estimate uses recent samples, not instantaneous motion: a
vehicle that has just stopped can still qualify while earlier movement remains
in the window. It makes no claim
about all facility routes, authorization, intent or compliance; reroute
exceptions and real-camera validation are not implemented.
The last record of a successful run is `run_completed`, with frame and candidate
totals. A file without this final record is partial, including if a frame,
inference or write operation failed; do not treat it as a complete analysis.

Count candidates measure unique tracked IDs that remain in the configured zone
above the threshold for the configured duration. Proximity candidates are
independent of the count schedule. The spatial monitor can report distance from
one frame; at least two vehicle samples are needed for a motion estimate and
dynamic-zone observation. Gap settings permit limited missing observations, so durations
that bridge gaps are estimates.

The calibration assumes a flat ground plane and uses bounding-box bottom centres
as approximate contact points. Occlusion, missed detections, ID switches,
inaccurate calibration and non-ground objects can invalidate distance and speed
estimates. The dynamic-zone geometry is a configurable heuristic; it does not
calculate certified stopping distances or control machinery. Use representative
measured footage and separate evaluation before relying on these results.
