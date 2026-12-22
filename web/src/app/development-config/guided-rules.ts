import { ruleExamples, validateRule, type RuleKind } from "./rules.ts";

export type GuidedValues = Record<string, string | string[]>;
export const ppeOptions = ["eye-protection", "hard-hat", "high-visibility-garment", "protective-gloves", "safety-footwear"];
const numericFields = new Set(["version", "minimum_count", "release_count", "minimum_duration_s", "max_observation_gap_s", "max_displacement_m", "max_gap_s", "dead_band_px", "minimum_coverage", "start_x", "start_y", "end_x", "end_y"]);

export function initialGuidedValues(kind: RuleKind): GuidedValues {
  const example = ruleExamples[kind] as Record<string, unknown>;
  const result: GuidedValues = {};
  for (const [key, value] of Object.entries(example)) {
    if (key === "start_px" || key === "end_px") {
      const point = value as number[], prefix = key === "start_px" ? "start" : "end";
      result[`${prefix}_x`] = String(point[0]); result[`${prefix}_y`] = String(point[1]);
    } else if (Array.isArray(value)) result[key] = [...value] as string[];
    else result[key] = value === null ? "" : String(value);
  }
  return result;
}

export function buildGuidedRule(kind: RuleKind, values: GuidedValues, width: number, height: number): object {
  const config: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(values)) {
    if (numericFields.has(key)) {
      if (typeof value !== "string" || (value.trim() === "" && key !== "release_count")) throw new Error(`${key} is required.`);
      if (value.trim() === "" && key === "release_count") { config[key] = null; continue; }
      const parsed = Number(value);
      if (!Number.isFinite(parsed)) throw new Error(`${key} must be a finite number.`);
      config[key] = parsed;
    } else config[key] = value;
  }
  if (kind === "line") {
    config.start_px = [config.start_x, config.start_y]; config.end_px = [config.end_x, config.end_y];
    delete config.start_x; delete config.start_y; delete config.end_x; delete config.end_y;
  }
  return validateRule(kind, JSON.stringify(config), width, height);
}
