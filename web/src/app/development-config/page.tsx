"use client";

import Link from "next/link";
import { useState } from "react";
import { buildDevelopmentConfigs, type ConfigInput, type PointInput } from "./build";
import RuleExport from "./rule-export";

const emptyPoint = (): PointInput => ({imageX: "", imageY: "", worldX: "", worldY: ""});
const initial: ConfigInput = {cameraId: "", width: "", height: "", points: Array.from({length: 4}, emptyPoint),
  baseRadius: "1", lookahead: "1", maxExtension: "3", motionGap: "1", threshold: "2", duration: "0.5", eventGap: "1", trigger: "distance", spatialRuleId: "proximity"};

export default function DevelopmentConfig() {
  const [form, setForm] = useState(initial);
  const [error, setError] = useState("");
  function download(which: "calibration" | "spatial") {
    try {
      const value = buildDevelopmentConfigs(form)[which];
      const url = URL.createObjectURL(new Blob([JSON.stringify(value, null, 2) + "\n"], {type: "application/json"}));
      const link = document.createElement("a");
      link.href = url; link.download = `${which}-development.json`; link.click();
      URL.revokeObjectURL(url); setError("");
    } catch (reason) { setError(reason instanceof Error ? reason.message : "Invalid configuration."); }
  }
  function field(key: Exclude<keyof ConfigInput, "points" | "trigger">, label: string) {
    return <label>{label} <input value={form[key]} onChange={(event) => setForm({...form, [key]: event.target.value})} /></label>;
  }
  return <main style={{maxWidth: "70rem", margin: "2rem auto", padding: "0 1rem"}}>
    <p><Link href="/development-review">Back to recorded review</Link></p>
    <h1>Recorded development configuration</h1>
    <p>Enter measured ground points for one fixed camera. Corresponding image and world points must be the same four corners in perimeter order. Image coordinates are pixels; world coordinates are metres. Match the camera ID and frame dimensions to the location profile.</p>
    <p>These files stay in your browser until downloaded. This tool does not verify measurement accuracy, activate rules, or make safety guarantees.</p>
    <fieldset><legend>Camera</legend>{field("cameraId", "Camera ID")}{field("width", "Frame width (px)")}{field("height", "Frame height (px)")}</fieldset>
    <fieldset><legend>Four corresponding ground points</legend>{form.points.map((point, index) => <fieldset key={index}>
      <legend>Point {index + 1}</legend>{(["imageX", "imageY", "worldX", "worldY"] as const).map((key) => <label key={key}>{key} <input value={point[key]} onChange={(event) => {
        const points = form.points.map((old, i) => i === index ? {...old, [key]: event.target.value} : old);
        setForm({...form, points});
      }} /></label>)}
    </fieldset>)}</fieldset>
    <fieldset><legend>Development distance settings</legend>
      {field("spatialRuleId", "Spatial rule ID")}
      <label>Trigger <select value={form.trigger} onChange={(event) => setForm({...form, trigger: event.target.value as "distance" | "dynamic_zone"})}>
        <option value="distance">Fixed distance</option><option value="dynamic_zone">Speed-aware dynamic zone</option>
      </select></label>
      {field("baseRadius", "Base radius (m)")}{field("lookahead", "Lookahead (s)")}{field("maxExtension", "Max extension (m)")}
      {field("motionGap", "Motion gap (s)")}{form.trigger === "distance" && field("threshold", "Distance threshold (m)")}
      {field("duration", "Minimum duration (s)")}{field("eventGap", "Event gap (s)")}
      <p>Uses person and forklift labels. Give each spatial rule a distinct ID when using more than one. Initial values are examples, not validated site thresholds.</p>
    </fieldset>
    {error && <p role="alert">{error}</p>}
    <button type="button" onClick={() => download("calibration")}>Download calibration JSON</button>{" "}
    <button type="button" onClick={() => download("spatial")}>Download spatial JSON</button>
    <RuleExport width={form.width} height={form.height} />
  </main>;
}
