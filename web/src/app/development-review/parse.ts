type RecordValue = Record<string, unknown>;

export type ReviewFile = {
  kind: "spatial" | "count" | "combined";
  metadata: RecordValue;
  records: RecordValue[];
  complete: boolean | null;
  truncated: boolean;
  completion?: RecordValue;
};

function object(value: unknown): value is RecordValue {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

export function parseReviewJsonl(text: string): ReviewFile {
  const lines = text.split(/\r?\n/).map((line, index) => ({ line, number: index + 1 }))
    .filter(({ line }) => line.trim() !== "");
  if (lines.length === 0) throw new Error("The file is empty.");
  const values: RecordValue[] = [];
  let truncated = false;
  for (const [index, { line, number }] of lines.entries()) {
    let value: unknown;
    try { value = JSON.parse(line); } catch {
      if (index === lines.length - 1 && index > 0 && !/\r?\n$/.test(text)
          && values.at(-1)?.type !== "run_completed") {
        truncated = true;
        break;
      }
      throw new Error(`Line ${number} is not valid JSON.`);
    }
    if (!object(value) || typeof value.type !== "string") {
      throw new Error(`Line ${number} must be a typed JSON object.`);
    }
    values.push(value);
  }
  const metadata = values[0];
  if (metadata.type === "metadata") {
    if (metadata.schema_version !== 1) throw new Error("Unsupported spatial schema version.");
    for (const [index, value] of values.slice(1).entries()) {
      if (value.type !== "frame" || !Number.isInteger(value.frame_index)
          || typeof value.timestamp_s !== "number" || !Number.isFinite(value.timestamp_s)
          || !Array.isArray(value.observations)
          || (value.development_proximity_events !== undefined
            && !Array.isArray(value.development_proximity_events))) {
        throw new Error(`Invalid spatial frame record at line ${index + 2}.`);
      }
    }
    // The spatial writer has no completion marker, so completeness is unknown.
    return { kind: "spatial", metadata, records: values.slice(1), complete: null, truncated };
  }
  if (metadata.type === "run_started" && metadata.development_only === true) {
    const completion = values.at(-1)?.type === "run_completed";
    const records = values.slice(1, completion ? -1 : undefined);
    if (object(metadata.count_configuration) && object(metadata.spatial_configuration)) {
      if (metadata.schema_version !== 1) throw new Error("Unsupported combined schema version.");
      const ppeConfig = metadata.ppe_association_configuration;
      if (ppeConfig !== undefined && ppeConfig !== null && !object(ppeConfig)) {
        throw new Error("Invalid PPE association configuration.");
      }
      const walkwayConfig = metadata.walkway_traffic_configuration;
      if (walkwayConfig !== undefined && walkwayConfig !== null && !object(walkwayConfig)) {
        throw new Error("Invalid walkway traffic configuration.");
      }
      let countCandidates = 0;
      let proximityCandidates = 0;
      const optionalFields = ["stationary_candidates", "line_crossing_candidates", "walkway_traffic_candidates"] as const;
      const optionalTotals = new Map<string, number>();
      for (const [index, value] of records.entries()) {
        if (value.type !== "frame" || !Number.isInteger(value.frame_index)
            || typeof value.timestamp_s !== "number" || !Number.isFinite(value.timestamp_s)
            || !Array.isArray(value.count_candidates)
            || !Array.isArray(value.proximity_observations)
            || !Array.isArray(value.proximity_candidates)) {
          throw new Error(`Invalid combined frame at line ${index + 2}.`);
        }
        countCandidates += value.count_candidates.length;
        proximityCandidates += value.proximity_candidates.length;
        const ppe = value.visible_ppe_associations;
        if ((ppe !== undefined && ppe !== null && !Array.isArray(ppe))
            || (ppeConfig === null && ppe !== undefined && ppe !== null)
            || (object(ppeConfig) && !Array.isArray(ppe))) {
          throw new Error(`Invalid PPE associations at line ${index + 2}.`);
        }
        for (const field of optionalFields) {
          if (value[field] !== undefined) {
            if (!Array.isArray(value[field])) {
              throw new Error(`Invalid ${field} at line ${index + 2}.`);
            }
            optionalTotals.set(field, (optionalTotals.get(field) ?? 0) + value[field].length);
          }
        }
      }
      for (const field of optionalFields) {
        if (optionalTotals.has(field) && records.some((record) => !Array.isArray(record[field]))) {
          throw new Error(`Inconsistent ${field} across combined frames.`);
        }
      }
      if (object(walkwayConfig) && records.some((record) => !Array.isArray(record.walkway_traffic_candidates))) {
        throw new Error("Enabled walkway traffic is missing frame candidates.");
      }
      if (completion) {
        const last = values.at(-1)!;
        if (last.frames !== records.length || last.count_candidates !== countCandidates
            || last.proximity_candidates !== proximityCandidates) {
          throw new Error("Invalid combined completion record.");
        }
        for (const field of optionalFields) {
          if (last[field] !== undefined || optionalTotals.has(field)) {
            if (last[field] !== (optionalTotals.get(field) ?? 0)
                || records.some((record) => !Array.isArray(record[field]))) {
              throw new Error(`Invalid ${field} completion total.`);
            }
          }
        }
        if (object(walkwayConfig) && last.walkway_traffic_candidates === undefined) {
          throw new Error("Enabled walkway traffic is missing its completion total.");
        }
      }
      return { kind: "combined", metadata, records, complete: completion, truncated,
        completion: completion ? values.at(-1) : undefined };
    }
    for (const [index, value] of records.entries()) {
      if (value.type !== "zone_count_candidate" || !Number.isInteger(value.frame_index)) {
        throw new Error(`Invalid count candidate at line ${index + 2}.`);
      }
    }
    if (completion) {
      const last = values.at(-1)!;
      if (!Number.isInteger(last.frames) || (last.frames as number) < 0 || !Number.isInteger(last.events)
          || last.events !== records.length) throw new Error("Invalid count completion record.");
    }
    return { kind: "count", metadata, records, complete: completion, truncated };
  }
  throw new Error("This is not a supported development spatial or count JSONL file.");
}
