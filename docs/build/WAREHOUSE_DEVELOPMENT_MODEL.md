# Warehouse development model

The selected development candidate is YOLO26s seed `4016003`, trained from the
pretrained YOLO26s base. Its checkpoint is on the WarehouseData volume at the
path in `config/detector.warehouse-development.json`; its SHA-256 is
`85df01f6c69b86ed061a861ec6fc4be6670b2b966dd11870033ee6d2f29b6c3d`.
The file remains on external storage and is not committed to this repository.
The path is machine-specific; update the profile for another installation.

The frozen three-seed development comparison evaluated 3,574 validation
images. Seed 4016003 had diagnostic mAP50 0.72835, mAP50-95 0.49743,
precision 0.76056 and recall 0.70224. These are development diagnostics on
partially labeled data, not evidence of deployment readiness. The selection
records insufficient formal gate evidence and identifies small-load-carrier as
unreliable. It does not authorize deployment.

The checkpoint labels are `person`, `forklift`, `mobile-industrial-robot`,
`pallet`, `small-load-carrier`, `eye-protection`, `hard-hat`,
`high-visibility-garment`, `protective-gloves`, `safety-footwear`, `cart`,
and `ladder`. These are the exact labels emitted by the runtime; procedures
must use these names, not legacy COCO labels such as `truck` or `car`.

To opt into this candidate for a local recorded upload, pass
`--detector-config config/detector.warehouse-development.json` to
`scripts/agent.py` along with the normal clip, camera, and timestamp arguments.
The existing default configuration remains the baseline detector. The local
profile uses Apple MPS and can be copied and changed to `cpu` on another host.
Runtime tracking explicitly selects Ultralytics ByteTrack.

Recorded processing also accepts `--camera-config` and `--profile-config` to
select the ingestion settings and the location profile for the recording.
The profile must define the zones and schedules referenced by every selected
procedure. Use `--procedure-config` for the primary procedure and repeat
`--additional-procedure-config` for additional shadow procedures. These are
local CLI settings; the live web configuration has a separate contract.
