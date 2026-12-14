type RecordValue = Record<string, unknown>;

export type ReviewFile = {
  kind: "spatial" | "count" | "combined";
  metadata: RecordValue;
  records: RecordValue[];
  complete: boolean | null;
};

function object(value: unknown): value is RecordValue {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

export function parseReviewJsonl(text: string): ReviewFile {
  const lines = text.split(/\r?\n/).filter((line) => line.trim() !== "");
  if (lines.length === 0) throw new Error("The file is empty.");
  const values = lines.map((line, index) => {
    let value: unknown;
    try { value = JSON.parse(line); } catch {
      throw new Error(`Line ${index + 1} is not valid JSON.`);
    }
    if (!object(value) || typeof value.type !== "string") {
      throw new Error(`Line ${index + 1} must be a typed JSON object.`);
    }
    return value;
  });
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
    return { kind: "spatial", metadata, records: values.slice(1), complete: null };
  }
  if (metadata.type === "run_started" && metadata.development_only === true) {
    const completion = values.at(-1)?.type === "run_completed";
    const records = values.slice(1, completion ? -1 : undefined);
    if (object(metadata.count_configuration) && object(metadata.spatial_configuration)) {
      if (metadata.schema_version !== 1) throw new Error("Unsupported combined schema version.");
      let countCandidates = 0;
      let proximityCandidates = 0;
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
      }
      if (completion) {
        const last = values.at(-1)!;
        if (last.frames !== records.length || last.count_candidates !== countCandidates
            || last.proximity_candidates !== proximityCandidates) {
          throw new Error("Invalid combined completion record.");
        }
      }
      return { kind: "combined", metadata, records, complete: completion };
    }
    for (const [index, value] of records.entries()) {
      if (value.type !== "zone_count_candidate" || !Number.isInteger(value.frame_index)) {
        throw new Error(`Invalid count candidate at line ${index + 2}.`);
      }
    }
    if (completion) {
      const last = values.at(-1)!;
      if (!Number.isInteger(last.frames) || !Number.isInteger(last.events)
          || last.events !== records.length) throw new Error("Invalid count completion record.");
    }
    return { kind: "count", metadata, records, complete: completion };
  }
  throw new Error("This is not a supported development spatial or count JSONL file.");
}
