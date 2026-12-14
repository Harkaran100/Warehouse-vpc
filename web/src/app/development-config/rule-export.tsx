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
  return <fieldset><legend>Recorded development rule configuration</legend>
    <p>Choose a supported rule and edit its example JSON. Switching types resets the editor. Count zone and schedule IDs must exist in the selected location profile; categories and PPE labels must be enabled in the detector. The browser does not check those external files.</p>
    <p>For line rules, enter frame dimensions above before export. PPE associations describe visible detections and do not establish compliance.</p>
    <p>Count rules may set release_count to a positive whole number below minimum_count for hysteresis; null or omission keeps the original behavior. Null is omitted from the downloaded file. This setting is for recorded development analysis.</p>
    <label>Rule type <select value={kind} onChange={(event) => choose(event.target.value as RuleKind)}>
      <option value="count">Zone count (required)</option><option value="stationary">Stationary (optional)</option>
      <option value="line">Line crossing (optional)</option><option value="ppe">Visible PPE association (optional)</option>
    </select></label>
    <p><label>Rule JSON <textarea rows={14} cols={60} value={source} onChange={(event) => setSource(event.target.value)} /></label></p>
    {error && <p role="alert">{error}</p>}<button type="button" onClick={download}>Download selected rule JSON</button>
    <p>Exports are local development configuration; they do not activate live rules or send data.</p>
  </fieldset>;
}
