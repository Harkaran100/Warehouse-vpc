"use client";

import { useState } from "react";
import { buildGuidedRule, initialGuidedValues, ppeOptions, type GuidedValues } from "./guided-rules";
import type { RuleKind } from "./rules";

const labels: Record<string, string> = {
  rule_id: "Rule ID", version: "Version", category: "Detected object label", zone_id: "Zone ID",
  schedule_id: "Schedule ID", minimum_count: "Minimum count", release_count: "Release count (optional)",
  minimum_duration_s: "Minimum duration (seconds)", max_observation_gap_s: "Maximum observation gap (seconds)",
  max_displacement_m: "Maximum displacement (metres)", max_gap_s: "Maximum gap (seconds)",
  start_x: "Line start X (pixels)", start_y: "Line start Y (pixels)", end_x: "Line end X (pixels)",
  end_y: "Line end Y (pixels)", dead_band_px: "Line dead band (pixels)", minimum_coverage: "Minimum overlap fraction",
};

export default function RuleExport({width, height}: {width: string; height: string}) {
  const [kind, setKind] = useState<RuleKind>("count");
  const [values, setValues] = useState<GuidedValues>(() => initialGuidedValues("count"));
  const [error, setError] = useState("");
  function choose(next: RuleKind) { setKind(next); setValues(initialGuidedValues(next)); setError(""); }
  function download() {
    try {
      const config = buildGuidedRule(kind, values, Number(width), Number(height));
      const url = URL.createObjectURL(new Blob([JSON.stringify(config, null, 2) + "\n"], {type: "application/json"}));
      const link = document.createElement("a"); link.href = url; link.download = `${kind}-development.json`; link.click();
      URL.revokeObjectURL(url); setError("");
    } catch (reason) { setError(reason instanceof Error ? reason.message : "Invalid rule."); }
  }
  return <section className="dv-panel" aria-labelledby="rule-export-heading">
    <div className="dv-panel-head"><div><p className="dv-section-label">04 / Additional rules</p><h2 id="rule-export-heading">Recorded development rule configuration</h2>
    <p className="dv-help">Choose a supported rule and edit its example values. Switching types resets the fields.</p></div></div>
    <p className="dv-note">Count zone and schedule IDs must exist in the selected location profile; categories and PPE labels must be enabled in the detector. The browser does not check those external files. For line rules, enter frame dimensions above before export. PPE associations describe visible detections and do not establish compliance.</p>
    <label className="dv-field">Rule type <select value={kind} onChange={(event) => choose(event.target.value as RuleKind)}>
      <option value="count">Zone count (required)</option><option value="stationary">Stationary (optional)</option>
      <option value="line">Line crossing (optional)</option><option value="ppe">Visible PPE association (optional)</option>
    </select></label>
    <div className="dv-grid">{Object.entries(values).map(([key, value]) => {
      if (key === "labels" && Array.isArray(value)) return <fieldset key={key}><legend>Visible PPE labels</legend>{ppeOptions.map((option) => <label key={option}>
        <input type="checkbox" checked={value.includes(option)} onChange={(event) => setValues({...values, labels: event.target.checked ? [...value, option] : value.filter((item) => item !== option)})} /> {option}
      </label>)}</fieldset>;
      if (key === "direction") return <label className="dv-field" key={key}>Crossing direction<select value={String(value)} onChange={(event) => setValues({...values, [key]: event.target.value})}>
        <option value="both">Both directions</option><option value="NEGATIVE_TO_POSITIVE">Negative to positive</option><option value="POSITIVE_TO_NEGATIVE">Positive to negative</option>
      </select></label>;
      return <label className="dv-field" key={key}>{labels[key] ?? key}<input value={String(value)} onChange={(event) => setValues({...values, [key]: event.target.value})} /></label>;
    })}</div>
    {kind === "line" && <p className="dv-help">Direction is defined by the order of the line endpoints and image coordinates.</p>}
    {kind === "count" && <p className="dv-help">Leave release count empty to use the original behavior; otherwise enter a positive whole number below minimum count.</p>}
    {error && <p className="dv-error" role="alert">{error}</p>}<div className="dv-actions"><button className="dv-button" type="button" onClick={download}>Download selected rule JSON</button></div>
    <p className="dv-help">Exports are local development configuration; they do not activate live rules or send data.</p>
  </section>;
}
