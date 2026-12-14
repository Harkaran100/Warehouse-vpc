"use client";

import { useRef, useState } from "react";
import Link from "next/link";
import { parseReviewJsonl, type ReviewFile } from "./parse";

const MAX_BYTES = 20 * 1024 * 1024;

export default function DevelopmentReview() {
  const [result, setResult] = useState<ReviewFile | null>(null);
  const [error, setError] = useState("");
  const [selected, setSelected] = useState(0);
  const request = useRef(0);

  async function openFile(file: File | undefined) {
    const sequence = ++request.current;
    setResult(null);
    setError("");
    setSelected(0);
    if (!file) return;
    if (file.size > MAX_BYTES) { setError("File exceeds the 20 MB viewer limit."); return; }
    try {
      const parsed = parseReviewJsonl(await file.text());
      if (sequence === request.current) setResult(parsed);
    } catch (reason) {
      if (sequence === request.current) setError(reason instanceof Error ? reason.message : "Could not read the file.");
    }
  }

  const record = result?.records[selected];
  const ppe = record?.visible_ppe_associations;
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
      {result.records.length > 0 && <>
        <label>Select {result.kind === "count" ? "candidate" : "frame"} <select
          value={selected} onChange={(event) => setSelected(Number(event.target.value))}>
          {result.records.map((item, index) => <option key={index} value={index}>
            {`Frame ${String(item.frame_index)}${typeof item.timestamp_s === "number" ? ` · ${item.timestamp_s.toFixed(2)} s` : ""}`}
          </option>)}
        </select></label>
        {result.kind === "combined" && <p>{ppe === undefined
          ? "PPE association status is not recorded in this output."
          : ppe === null ? "PPE association was disabled."
          : Array.isArray(ppe) && ppe.length === 0 ? "PPE association was enabled; no visible associations in this frame."
          : `PPE association was enabled; ${Array.isArray(ppe) ? ppe.length : 0} visible associations in this frame.`}
          {ppe !== undefined && ppe !== null && " This does not establish PPE compliance or absence."}</p>}
        <pre>{JSON.stringify(record, null, 2)}</pre>
      </>}
    </section>}
  </main>;
}
