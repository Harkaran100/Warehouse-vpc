"use client";

import { useState } from "react";
import { ruleExamples, validateRule, type RuleKind } from "./rules";

export default function RuleExport({width, height}: {width: string; height: string}) {
  const [kind, setKind] = useState<RuleKind>("count");
  const [source, setSource] = useState(JSON.stringify(ruleExamples.count, null, 2));
  const [error, setError] = useState("");
  function choose(next: RuleKind) { setKind(next); setSource(JSON.stringify(ruleExamples[next], null, 2)); setError(""); }
  function download() {
    try {
      const config = validateRule(kind, source, Number(width), Number(height));
      const url = URL.createObjectURL(new Blob([JSON.stringify(config, null, 2) + "\n"], {type: "application/json"}));
      const link = document.createElement("a"); link.href = url; link.download = `${kind}-development.json`; link.click();
      URL.revokeObjectURL(url); setError("");
    } catch (reason) { setError(reason instanceof Error ? reason.message : "Invalid rule."); }
  }
  return <section className="dv-panel" aria-labelledby="rule-export-heading">
    <div className="dv-panel-head"><div><p className="dv-section-label">04 / Additional rules</p><h2 id="rule-export-heading">Recorded development rule configuration</h2>
    <p className="dv-help">Choose a supported rule and edit its example JSON. Switching types resets the editor.</p></div></div>
    <p className="dv-note">Count zone and schedule IDs must exist in the selected location profile; categories and PPE labels must be enabled in the detector. The browser does not check those external files. For line rules, enter frame dimensions above before export. PPE associations describe visible detections and do not establish compliance.</p>
    <label className="dv-field">Rule type <select value={kind} onChange={(event) => choose(event.target.value as RuleKind)}>
      <option value="count">Zone count (required)</option><option value="stationary">Stationary (optional)</option>
      <option value="line">Line crossing (optional)</option><option value="ppe">Visible PPE association (optional)</option>
    </select></label>
    <label className="dv-field dv-json-field">Rule JSON <textarea className="dv-code" rows={14} cols={60} value={source} onChange={(event) => setSource(event.target.value)} /></label>
    <p className="dv-help">Count rules may set release_count to a positive whole number below minimum_count for hysteresis; null or omission keeps the original behavior. Null is omitted from the downloaded file. This setting is for recorded development analysis.</p>
    {error && <p className="dv-error" role="alert">{error}</p>}<div className="dv-actions"><button className="dv-button" type="button" onClick={download}>Download selected rule JSON</button></div>
    <p className="dv-help">Exports are local development configuration; they do not activate live rules or send data.</p>
  </section>;
}
