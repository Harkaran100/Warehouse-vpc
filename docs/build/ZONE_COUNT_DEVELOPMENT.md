# Recorded zone-count development tool

`scripts.count_video` evaluates one count threshold on recorded footage using
the existing detector, tracker, and location-profile configuration. It writes
local JSONL candidates; it does not publish procedures, capture event clips,
or send alerts.

For example, after setting the detector path, profile geometry, category,
zone, schedule, and thresholds for the recording:

```sh
python -m scripts.count_video \
  --video /path/to/recording.mp4 \
  --rule config/development/zone_count.json \
  --profile config/cameras/sample_profile.json \
  --detector config/detector.warehouse-development.json \
  --wall-start 2026-01-05T12:00:00-05:00 \
  --output /path/to/new-count-results.jsonl
```

The wall start is the timezone-aware occurrence time of frame zero; schedule
evaluation depends on it. The profile's camera geometry and frame dimensions
must match the video. The sample rule and profile are examples, not calibrated
warehouse settings. The output path must not already exist. A run without a
`run_completed` record failed or was interrupted, so its results are partial.

Optionally pass `--snapshot-dir /path/to/new-directory` to save an annotated
PNG for each candidate. The directory must not already exist. The JSONL record
then includes the snapshot path and counted participants; these are local
development artifacts, not the platform's production evidence format.

Optionally pass `--candidate-db /path/to/new-count-candidates.db` to persist
versioned candidate metadata in a separate local SQLite database. The database
path must not already exist. Each JSONL candidate then includes its event and
occurrence IDs; the corresponding database record contains the trigger-frame
participant IDs, source asset and processing-run IDs, timing, and the exact
rule and location-profile snapshots. A separate run of the same file uses the
same content-derived asset ID and a new processing-run ID. Computing the asset
ID reads the input file before processing; keep the input unchanged during the
run. Existing SQLite journal, WAL or shared-memory companion paths are also
rejected.

This database does not contain event clips or resolution lifecycle data and is
not connected to the production evidence or review schema. The database and
JSONL file are written separately: if processing or a write fails, one may
contain a candidate the other does not. A missing `run_completed` marker means
the run is incomplete and requires inspection.

Counts exclude untracked detections, and missed objects, ID switches and
occlusions can affect the result. A qualifying count is a development
candidate, not a validated safety or occupancy measurement.
