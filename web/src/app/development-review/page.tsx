"use client";

import { useRef, useState } from "react";
import Link from "next/link";
import { parseReviewJsonl, type ReviewFile } from "./parse";
import { matchingRecords, recordCandidates, ruleIds, summarizeCandidates, type CandidateFilter } from "./summary";

const MAX_BYTES = 20 * 1024 * 1024;

export default function DevelopmentReview() {
  const [result, setResult] = useState<ReviewFile | null>(null);
  const [error, setError] = useState("");
  const [selected, setSelected] = useState(0);
  const [filter, setFilter] = useState<CandidateFilter>("all");
  const [ruleId, setRuleId] = useState("");
  const request = useRef(0);

  async function openFile(file: File | undefined) {
    const sequence = ++request.current;
    setResult(null);
    setError("");
    setSelected(0);
    setFilter("all");
    setRuleId("");
    if (!file) return;
    if (file.size > MAX_BYTES) { setError("File exceeds the 20 MB viewer limit."); return; }
    try {
      const parsed = parseReviewJsonl(await file.text());
      if (sequence === request.current) setResult(parsed);
    } catch (reason) {
      if (sequence === request.current) setError(reason instanceof Error ? reason.message : "Could not read the file.");
    }
  }

  const totals = result ? summarizeCandidates(result) : null;
  const matches = result ? matchingRecords(result, filter, ruleId) : [];
  const current = Math.min(selected, matches.length - 1);
  const record = result && current >= 0 ? result.records[matches[current]] : undefined;
  const ppe = record?.visible_ppe_associations;
  const rules = result ? ruleIds(result) : [];
  const candidates = result && record ? recordCandidates(result, record).filter((candidate) =>
    (filter === "all" || candidate.kind === filter) && (!ruleId || candidate.ruleId === ruleId)) : [];
  return <main style={{ maxWidth: "70rem", margin: "2rem auto", padding: "0 1rem" }}>
    <p><Link href="/">Back to administration</Link></p>
    <h1>Recorded development review</h1>
    <p><Link href="/development-config">Build local development configuration</Link></p>
    <p>Open a combined, spatial, or zone-count JSONL output. The file stays in this browser;
      this viewer does not run a rule or produce live alerts.</p>
    <label>Output file <input type="file" accept=".jsonl,application/json" onChange={(event) => {
      void openFile(event.currentTarget.files?.[0]);
    }} /></label>
    {error && <p role="alert">{error}</p>}
    {result && <section>
      <h2>{result.kind === "spatial" ? "Spatial observations" : result.kind === "combined"
        ? "Combined development run" : "Zone-count candidates"}</h2>
      <p>{result.kind === "spatial"
        ? "The spatial format has no completion marker; completeness is unknown."
        : result.complete ? "Run completed." : "Incomplete run: no completion record."}</p>
      {result.truncated && <p role="status">The final line was incomplete or invalid and was not displayed.</p>}
      <details><summary>Run metadata (may contain local paths)</summary><pre>{JSON.stringify(result.metadata, null, 2)}</pre></details>
      <p>{result.records.length} {result.kind === "count" ? "candidate events" : "frames"}</p>
      <p>Candidate records: {Object.entries(totals!).map(([kind, total]) =>
        `${kind}: ${total === null ? "not recorded" : total}`).join(" · ")}.</p>
      {result.records.length > 0 && <>
        <label>Show <select value={filter} onChange={(event) => {
          setFilter(event.target.value as CandidateFilter); setSelected(0);
        }}>
          <option value="all">All records</option>
          {Object.entries(totals!).filter(([, total]) => total !== null).map(([kind]) =>
            <option key={kind} value={kind}>{kind} candidates</option>)}
        </select></label>
        {rules.length > 0 && <label> Rule ID <select value={ruleId} onChange={(event) => {
          setRuleId(event.target.value); setSelected(0);
        }}><option value="">All rule IDs and unlabelled events</option>
          {rules.map((id) => <option key={id} value={id}>{id}</option>)}
        </select></label>}
        {matches.length === 0 ? <p>No matching records.</p> : <>
        <label>Select {result.kind === "count" ? "candidate" : "frame"} <select
          value={current} onChange={(event) => setSelected(Number(event.target.value))}>
          {matches.map((recordIndex, index) => { const item = result.records[recordIndex]; return <option key={recordIndex} value={index}>
            {`Frame ${String(item.frame_index)}${typeof item.timestamp_s === "number" ? ` · ${item.timestamp_s.toFixed(2)} s` : ""}`}
          </option>; })}
        </select></label>
        <p><button type="button" disabled={current === 0} onClick={() => setSelected(current - 1)}>Previous</button>{" "}
          <button type="button" disabled={current === matches.length - 1} onClick={() => setSelected(current + 1)}>Next</button>{" "}
          {current + 1} of {matches.length}</p>
        {result.kind === "combined" && <p>{ppe === undefined
          ? "PPE association status is not recorded in this output."
          : ppe === null ? "PPE association was disabled."
          : Array.isArray(ppe) && ppe.length === 0 ? "PPE association was enabled; no visible associations in this frame."
          : `PPE association was enabled; ${Array.isArray(ppe) ? ppe.length : 0} visible associations in this frame.`}
          {ppe !== undefined && ppe !== null && " This does not establish PPE compliance or absence."}</p>}
        {candidates.length > 0 && <section><h3>Candidate events in this record ({candidates.length})</h3>
          {candidates.map((candidate, index) => <details key={index}><summary>
            {candidate.kind} · {candidate.ruleId ? `rule ${candidate.ruleId}` : "rule ID not recorded"} · event {index + 1}
          </summary><pre>{JSON.stringify(candidate.value, null, 2)}</pre></details>)}
        </section>}
        <details><summary>Full frame record</summary><pre>{JSON.stringify(record, null, 2)}</pre></details>
        </>}
      </>}
    </section>}
  </main>;
}
