"use client";

import { useRef, useState } from "react";
import Link from "next/link";
import DevelopmentNav from "../development-nav";
import { parseReviewJsonl, type ReviewFile } from "./parse";
import { matchingRecords, recordCandidates, ruleIds, summarizeCandidates, type CandidateFilter } from "./summary";

const MAX_BYTES = 20 * 1024 * 1024;

export default function DevelopmentReview() {
  const [result, setResult] = useState<ReviewFile | null>(null);
  const [error, setError] = useState("");
  const [fileName, setFileName] = useState("");
  const [selected, setSelected] = useState(0);
  const [filter, setFilter] = useState<CandidateFilter>("all");
  const [ruleId, setRuleId] = useState("");
  const request = useRef(0);

  async function openFile(file: File | undefined) {
    const sequence = ++request.current;
    setResult(null); setError(""); setFileName(""); setSelected(0); setFilter("all"); setRuleId("");
    if (!file) return;
    if (file.size > MAX_BYTES) { setError("File exceeds the 20 MB viewer limit."); return; }
    try {
      const parsed = parseReviewJsonl(await file.text());
      if (sequence === request.current) { setResult(parsed); setFileName(file.name); }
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
  const title = result?.kind === "spatial" ? "Spatial observations" : result?.kind === "combined"
    ? "Combined development run" : "Zone-count candidates";
  const state = result?.kind === "spatial" ? "Completeness unknown" : result?.complete ? "Run completed" : "Incomplete run";
  return <><DevelopmentNav active="review" /><main className="dv-page">
    <div className="dv-hero"><span className="dv-eyebrow">Recorded analysis / Review</span>
      <h1>Review recorded results</h1>
      <p className="dv-intro">Explore candidate events and observations from a local analysis run. Select an output file to get started.</p>
    </div>
    <div className="dv-stack">
      <section className="dv-card" aria-labelledby="upload-heading">
        <div className="dv-card-heading"><div><h2 id="upload-heading">Analysis output</h2>
          <p>Open a combined, spatial, or zone-count JSONL file. Your file stays in this browser.</p></div><span className="dv-tag">Local only</span></div>
        <div className="dv-upload"><label>Output file <input type="file" accept=".jsonl,application/json" onChange={(event) => {
          void openFile(event.currentTarget.files?.[0]);
        }} /></label><Link className="dv-button dv-button-secondary" href="/development-config">Build configuration →</Link></div>
        {error && <p className="dv-error" role="alert">{error}</p>}
      </section>
      {!result && !error && <div className="dv-empty"><strong>No run selected</strong><p>Choose a recorded analysis output to view its results and candidate events.</p></div>}
      {result && <section className="dv-card" aria-labelledby="run-heading">
        <div className="dv-card-heading"><div><span className="dv-eyebrow">Run overview</span><h2 id="run-heading">{title}</h2>
          <p>{fileName} · {result.records.length} {result.kind === "count" ? "candidate events" : "frames"}</p></div><span className="dv-tag">{state}</span></div>
        {result.kind === "spatial" && <p className="dv-notice">This format has no completion marker, so completeness is unknown.</p>}
        {result.kind !== "spatial" && !result.complete && <p className="dv-error">Incomplete run: no completion record.</p>}
        {result.truncated && <p className="dv-error" role="status">The final line was incomplete or invalid and was not displayed.</p>}
        <div className="dv-metrics">{Object.entries(totals!).map(([kind, total]) => <div className="dv-metric" key={kind}>
          <span>{kind}</span><strong>{total === null ? "—" : total}</strong>{total === null && <small className="dv-muted">Not recorded</small>}
        </div>)}</div>
        <details className="dv-details"><summary>Run metadata · may contain local paths</summary><pre className="dv-code">{JSON.stringify(result.metadata, null, 2)}</pre></details>
      </section>}
      {result && result.records.length > 0 && <section className="dv-card" aria-labelledby="events-heading">
        <div className="dv-card-heading"><div><span className="dv-eyebrow">Inspect</span><h2 id="events-heading">Frames &amp; candidates</h2>
          <p>Filter the run and inspect each recorded candidate.</p></div></div>
        <div className="dv-controls"><label>Show <select value={filter} onChange={(event) => {
          setFilter(event.target.value as CandidateFilter); setSelected(0);
        }}><option value="all">All records</option>
          {Object.entries(totals!).filter(([, total]) => total !== null).map(([kind]) =>
            <option key={kind} value={kind}>{kind} candidates</option>)}
        </select></label>
        {rules.length > 0 && <label>Rule ID <select value={ruleId} onChange={(event) => {
          setRuleId(event.target.value); setSelected(0);
        }}><option value="">All rule IDs and unlabelled events</option>
          {rules.map((id) => <option key={id} value={id}>{id}</option>)}
        </select></label>}
        {matches.length > 0 && <label>Select {result.kind === "count" ? "candidate" : "frame"} <select
          value={current} onChange={(event) => setSelected(Number(event.target.value))}>
          {matches.map((recordIndex, index) => { const item = result.records[recordIndex]; return <option key={recordIndex} value={index}>
            {`Frame ${String(item.frame_index)}${typeof item.timestamp_s === "number" ? ` · ${item.timestamp_s.toFixed(2)} s` : ""}`}
          </option>; })}
        </select></label>}</div>
        {matches.length === 0 ? <div className="dv-empty"><strong>No matching records</strong><p>Try another candidate type or rule ID.</p></div> : <>
          <div className="dv-actions"><button className="dv-button-secondary" type="button" disabled={current === 0} onClick={() => setSelected(current - 1)}>← Previous</button>
            <button className="dv-button-secondary" type="button" disabled={current === matches.length - 1} onClick={() => setSelected(current + 1)}>Next →</button>
            <span className="dv-muted">{current + 1} of {matches.length}</span></div>
          {result.kind === "combined" && <p className="dv-notice">{ppe === undefined ? "PPE association status is not recorded in this output."
            : ppe === null ? "PPE association was disabled."
            : Array.isArray(ppe) && ppe.length === 0 ? "PPE association was enabled; no visible associations in this frame."
            : `PPE association was enabled; ${Array.isArray(ppe) ? ppe.length : 0} visible associations in this frame.`}
            {ppe !== undefined && ppe !== null && " This does not establish PPE compliance or absence."}</p>}
          {candidates.length > 0 && <section><h2>Candidate events <span className="dv-tag">{candidates.length}</span></h2>
            {candidates.map((candidate, index) => <details className="dv-details" key={index}><summary>
              {candidate.kind} · {candidate.ruleId ? `rule ${candidate.ruleId}` : "rule ID not recorded"} · event {index + 1}
            </summary><pre className="dv-code">{JSON.stringify(candidate.value, null, 2)}</pre></details>)}
          </section>}
          <details className="dv-details"><summary>Full frame record</summary><pre className="dv-code">{JSON.stringify(record, null, 2)}</pre></details>
        </>}
      </section>}
      <p className="dv-muted">Development observations only · This workspace does not activate live rules or send alerts.</p>
    </div>
  </main></>;
}
