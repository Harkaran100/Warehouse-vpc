export type PointInput = { imageX: string; imageY: string; worldX: string; worldY: string };
export type ConfigInput = {
  cameraId: string; width: string; height: string; points: PointInput[];
  baseRadius: string; lookahead: string; maxExtension: string; motionGap: string;
  threshold: string; duration: string; eventGap: string; trigger?: "distance" | "dynamic_zone"; spatialRuleId?: string;
};
type Point = [number, number];

function number(value: string, name: string): number {
  if (value.trim() === "" || !Number.isFinite(Number(value))) throw new Error(`${name} must be a finite number.`);
  return Number(value);
}

function convex(points: Point[]): boolean {
  const turns = points.map((point, index) => {
    const next = points[(index + 1) % 4], after = points[(index + 2) % 4];
    return (next[0] - point[0]) * (after[1] - next[1]) - (next[1] - point[1]) * (after[0] - next[0]);
  });
  return turns.every((turn) => Number.isFinite(turn) && turn > 1e-9)
    || turns.every((turn) => Number.isFinite(turn) && turn < -1e-9);
}

export function buildDevelopmentConfigs(input: ConfigInput) {
  const camera = input.cameraId.trim();
  if (!camera) throw new Error("Camera ID is required.");
  const width = number(input.width, "Frame width"), height = number(input.height, "Frame height");
  if (!Number.isSafeInteger(width) || !Number.isSafeInteger(height) || width <= 0 || height <= 0) {
    throw new Error("Frame dimensions must be positive whole numbers.");
  }
  if (input.points.length !== 4) throw new Error("Exactly four corresponding points are required.");
  const image: Point[] = [], world: Point[] = [];
  input.points.forEach((point, index) => {
    const x = number(point.imageX, `Point ${index + 1} image X`), y = number(point.imageY, `Point ${index + 1} image Y`);
    if (x < 0 || x > width || y < 0 || y > height) throw new Error(`Point ${index + 1} is outside the frame.`);
    image.push([x, y]);
    world.push([number(point.worldX, `Point ${index + 1} world X`), number(point.worldY, `Point ${index + 1} world Y`)]);
  });
  if (!convex(image) || !convex(world)) throw new Error("Both point sets must form convex, non-crossing quadrilaterals in perimeter order.");
  const base = number(input.baseRadius, "Base radius"), lookahead = number(input.lookahead, "Lookahead");
  const extension = number(input.maxExtension, "Maximum extension"), motionGap = number(input.motionGap, "Motion gap");
  const trigger = input.trigger ?? "distance";
  if (trigger !== "distance" && trigger !== "dynamic_zone") throw new Error("Unsupported trigger.");
  const spatialRuleId = (input.spatialRuleId ?? "proximity").trim();
  if (!spatialRuleId) throw new Error("Spatial rule ID is required.");
  const threshold = trigger === "distance" ? number(input.threshold, "Distance threshold") : null;
  const duration = number(input.duration, "Minimum duration");
  const eventGap = number(input.eventGap, "Event gap");
  if (base <= 0 || lookahead < 0 || extension < 0 || motionGap <= 0 || (threshold !== null && threshold <= 0) || duration < 0 || eventGap <= 0) {
    throw new Error("Radius, distance and gap values must be positive; lookahead, extension and duration must be nonnegative.");
  }
  return {
    calibration: {camera_id: camera, frame_width: width, frame_height: height, image_points: image, world_points_m: world},
    spatial: {rule_id: spatialRuleId, worker_label: "person", vehicle_label: "forklift", base_radius_m: base,
      lookahead_s: lookahead, max_extension_m: extension, motion_max_gap_s: motionGap,
      trigger, threshold_m: threshold, minimum_duration_s: duration, event_max_gap_s: eventGap},
  };
}
