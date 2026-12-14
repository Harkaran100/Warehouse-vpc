export type RuleKind = "count" | "stationary" | "line" | "ppe";
export const ruleExamples: Record<RuleKind, object> = {
  count: {rule_id: "sample-person-count", version: 1, category: "person", zone_id: "aisle_1", schedule_id: "forklift_hours", minimum_count: 2, release_count: null, minimum_duration_s: 2, max_observation_gap_s: 1},
  stationary: {rule_id: "sample-stationary-forklift", category: "forklift", max_displacement_m: 0.3, minimum_duration_s: 5, max_gap_s: 1},
  line: {rule_id: "sample-person-line", category: "person", start_px: [200, 300], end_px: [700, 300], dead_band_px: 3, max_gap_s: 1, direction: "both"},
  ppe: {labels: ["hard-hat", "high-visibility-garment"], minimum_coverage: 0.5},
};

const ppeLabels = new Set(["eye-protection", "hard-hat", "high-visibility-garment", "protective-gloves", "safety-footwear"]);
function validNumber(value: unknown, minimum: number, exclusive = false): value is number {
  return typeof value === "number" && Number.isFinite(value) && (exclusive ? value > minimum : value >= minimum);
}
function nonblank(value: unknown): boolean { return typeof value === "string" && value.trim().length > 0; }

export function validateRule(kind: RuleKind, source: string, width: number, height: number): object {
  let value: unknown;
  try { value = JSON.parse(source); } catch { throw new Error("Rule configuration must be valid JSON."); }
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("Rule configuration must be a JSON object.");
  const config = value as Record<string, unknown>;
  const fields = Object.keys(ruleExamples[kind]);
  if (Object.keys(config).some((key) => !fields.includes(key)) || fields.some((key) => !(key in config) && !(kind === "count" && key === "release_count"))) throw new Error("Keep required fields and remove unknown fields.");
  if (kind !== "ppe" && (!nonblank(config.rule_id) || !nonblank(config.category))) throw new Error("Rule ID and category are required.");
  if (kind === "count" && (!nonblank(config.zone_id) || !nonblank(config.schedule_id)
      || !Number.isSafeInteger(config.version) || !validNumber(config.version, 1)
      || !Number.isSafeInteger(config.minimum_count) || !validNumber(config.minimum_count, 1)
      || !validNumber(config.minimum_duration_s, 0) || !validNumber(config.max_observation_gap_s, 0, true))) {
    throw new Error("Count rule needs zone and schedule IDs, positive whole counts and version, and valid duration and gap.");
  }
  if (kind === "count" && config.release_count !== undefined && config.release_count !== null
      && (!Number.isSafeInteger(config.release_count) || !validNumber(config.release_count, 1)
        || config.release_count >= (config.minimum_count as number))) {
    throw new Error("Release count must be null or a whole number from 1 to less than minimum count.");
  }
  if (kind === "stationary" && (!validNumber(config.max_displacement_m, 0)
      || !validNumber(config.minimum_duration_s, 0) || !validNumber(config.max_gap_s, 0, true))) throw new Error("Stationary thresholds must be finite, with a positive gap.");
  if (kind === "line") {
    const point = (p: unknown): p is [number, number] => Array.isArray(p) && p.length === 2
      && validNumber(p[0], 0) && p[0] <= width && validNumber(p[1], 0) && p[1] <= height;
    if (!Number.isSafeInteger(width) || !Number.isSafeInteger(height) || width <= 0 || height <= 0
        || !point(config.start_px) || !point(config.end_px)
        || (config.start_px[0] === config.end_px[0] && config.start_px[1] === config.end_px[1])
        || !validNumber(config.dead_band_px, 0) || !validNumber(config.max_gap_s, 0, true)
        || typeof config.direction !== "string"
        || !["both", "NEGATIVE_TO_POSITIVE", "POSITIVE_TO_NEGATIVE"].includes(config.direction)) {
      throw new Error("Line endpoints must differ and be inside positive frame dimensions; direction and thresholds must be valid.");
    }
  }
  if (kind === "ppe" && (!Array.isArray(config.labels) || !config.labels.length
      || config.labels.some((label) => typeof label !== "string" || !ppeLabels.has(label))
      || new Set(config.labels).size !== config.labels.length || !validNumber(config.minimum_coverage, 0, true)
      || config.minimum_coverage > 1)) throw new Error("PPE needs distinct supported labels and coverage in (0, 1].");
  if (kind === "count" && config.release_count === null) {
    const normalized = {...config};
    delete normalized.release_count;
    return normalized;
  }
  return config;
}
