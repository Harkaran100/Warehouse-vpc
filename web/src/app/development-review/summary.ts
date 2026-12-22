import type { ReviewFile } from "./parse";

export const candidateFields = {
  count: "count_candidates",
  proximity: "proximity_candidates",
  stationary: "stationary_candidates",
  line: "line_crossing_candidates",
  walkway: "walkway_traffic_candidates",
} as const;

export type CandidateFilter = "all" | keyof typeof candidateFields;
export type ReviewCandidate = { kind: keyof typeof candidateFields; ruleId: string | null; value: unknown };

export function recordCandidates(result: ReviewFile, record: Record<string, unknown>): ReviewCandidate[] {
  if (result.kind === "count") {
    return [{kind: "count", ruleId: typeof record.rule_id === "string" ? record.rule_id : null, value: record}];
  }
  return (Object.entries(candidateFields) as [keyof typeof candidateFields, string][]).flatMap(([kind, field]) => {
    const values = record[result.kind === "spatial" && kind === "proximity" ? "development_proximity_events" : field];
    if (!Array.isArray(values)) return [];
    return values.map((value: unknown) => ({kind, ruleId: value !== null && typeof value === "object"
      && "rule_id" in value && typeof value.rule_id === "string" ? value.rule_id : null, value}));
  });
}

export function ruleIds(result: ReviewFile): string[] {
  return [...new Set(result.records.flatMap((record) => recordCandidates(result, record)
    .flatMap(({ruleId}) => ruleId === null ? [] : [ruleId])))].sort();
}

// A missing optional field means that older output did not record it, not zero events.
export function summarizeCandidates(result: ReviewFile): Record<keyof typeof candidateFields, number | null> {
  const totals = { count: null, proximity: null, stationary: null, line: null, walkway: null } as Record<keyof typeof candidateFields, number | null>;
  if (result.kind === "count") {
    totals.count = result.records.length;
  } else if (result.kind === "combined") {
    for (const [kind, field] of Object.entries(candidateFields) as [keyof typeof candidateFields, string][]) {
      if (result.records.length > 0 && result.records.every((record) => Array.isArray(record[field]))) {
        totals[kind] = result.records.reduce((total, record) => total + (record[field] as unknown[]).length, 0);
      } else if (result.records.length === 0 && result.complete && result.completion?.[field] === 0) {
        totals[kind] = 0;
      }
    }
  } else if (result.records.length > 0 && result.records.every((record) => Array.isArray(record.development_proximity_events))) {
    totals.proximity = result.records.reduce((total, record) => total + (record.development_proximity_events as unknown[]).length, 0);
  }
  return totals;
}

export function matchingRecords(result: ReviewFile, filter: CandidateFilter, ruleId = ""): number[] {
  return result.records.flatMap((record, index) => {
    if (filter === "all" && ruleId === "") return [index];
    return recordCandidates(result, record).some((candidate) =>
      (filter === "all" || candidate.kind === filter) && (ruleId === "" || candidate.ruleId === ruleId)) ? [index] : [];
  });
}
