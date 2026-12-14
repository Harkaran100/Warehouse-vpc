# Evaluating recorded spatial measurements

The spatial evaluation tool compares a completed `combined_analysis` JSONL run
with independently supplied reference measurements. Each reference line is one
worker/vehicle pair in one frame, for example:

```json
{"frame_index":20,"worker_track_id":1,"vehicle_track_id":2,"distance_m":3.2,"vehicle_speed_m_s":1.5,"vehicle_direction":[1,0],"inside_dynamic_zone":true}
```

`vehicle_direction` may be null when direction is unknown or the vehicle is
stationary. `inside_dynamic_zone` may be null when no independent zone label
is available. Reference values must come from known geometry or independently
measured footage; copying predictions into this file is not an evaluation.

```sh
python -m scripts.evaluate_spatial --reference reference.jsonl \
  --predictions combined-results.jsonl --output new-evaluation.json
```

For a run with multiple spatial configurations, include `--spatial-rule-id`
with the rule ID to score. This prevents measurements from different zones or
thresholds being mixed together.

The report includes matched and missing reference pairs, unmatched predictions,
distance and speed mean absolute error, missing speed/direction estimates,
direction angular error, and zone
classification counts when zone labels exist. Empty scored sets yield null
errors, not zero. Missing pairs are reported separately rather than silently
treated as accurate measurements.

A calibrated pair can have a distance estimate on its first observed frame,
before there is enough track history to estimate vehicle motion. In that case
predicted speed, direction, and dynamic-zone membership are null; missing motion
is counted separately and an unknown zone is not scored as a negative.

Matching currently uses frame index and the **run's tracker IDs**. A reviewer
must align reference identities to the run; it does not independently evaluate
detection or tracking quality, resolve ID switches, or establish general
warehouse performance. Errors describe only the supplied reference pairs and
depend on the quality and representativeness of those measurements.
