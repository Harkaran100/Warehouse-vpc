# Local warehouse development slice

This is a development slice, not a qualified model release or a warehouse
safety system. It runs without AWS. The selected seed 4016003 checkpoint is
provisional; its provenance and local configuration are documented in
[WAREHOUSE_DEVELOPMENT_MODEL.md](WAREHOUSE_DEVELOPMENT_MODEL.md).

## Implemented

- The recorded agent accepts an opt-in model configuration and multiple shadow
  procedure configurations. Procedures share one detector/tracker stream but
  have separate evaluator state and evidence. A capture failure still fails
  the shared upload, and each procedure has its own frame buffer.
- The detector explicitly selects ByteTrack.
- Ground-plane calibration, worker/vehicle proximity, motion estimation and
  speed-dependent zones are available for recorded development observations.
  See [SPATIAL_VIDEO_DEVELOPMENT.md](SPATIAL_VIDEO_DEVELOPMENT.md).
- A [recorded count tool](ZONE_COUNT_DEVELOPMENT.md) evaluates tracked zone-count
  thresholds and writes local candidates. Standalone helpers also support
  stationary duration, directional line crossings, and candidate PPE/person
  associations. These are not wired into the product evidence workflow or web
  interface.
- The [combined recorded analysis tool](COMBINED_RECORDED_ANALYSIS.md) runs
  zone count and calibrated proximity on one shared tracker stream.
- The [measurement evaluator](SPATIAL_MEASUREMENT_EVALUATION.md) compares a
  completed run to independently supplied reference pairs and reports errors
  and missing observations; it does not establish real-camera accuracy alone.

## Still needed

- Integrate spatial and additional rule outputs into the versioned procedure,
  event, evidence, and review contracts. Add per-rule failure isolation.
- Expand the cloud API and UI beyond the single currently supported live preset.
- Calibrate with measured, representative camera footage and assess detection,
  tracking, physical-distance, speed, association, and event accuracy.
- Qualify the model on appropriate independent data, then separately complete
  Linux/CUDA, operational, security, and real-site qualification before any
  pilot activation.

The recorded spatial tool requires explicit camera-specific calibration. It
does not calculate certified safe stopping distances, control machinery, or
send operational alerts. Track identity switches, occlusion and calibration
errors can invalidate its estimates.
