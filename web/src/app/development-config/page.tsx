"use client";

import Link from "next/link";
import { useState } from "react";
import DevelopmentNav from "../development-nav";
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
    return <label className="dv-field">{label} <input value={form[key]} onChange={(event) => setForm({...form, [key]: event.target.value})} /></label>;
  }
  return <><DevelopmentNav active="config" /><main className="dv-page dv-main">
    <div className="dv-page-heading">
      <p className="dv-eyebrow">Recorded analysis / Configuration</p>
      <h1 className="dv-title">Build a development configuration</h1>
      <p className="dv-lead">Set up a fixed camera, its calibration points, and the rules you want to explore in recorded footage.</p>
      <Link href="/development-review">← Back to recorded review</Link>
    </div>
    <p className="dv-note">Files stay in your browser until downloaded. This tool does not verify measurement accuracy, activate rules, or make safety guarantees.</p>
    <section className="dv-panel" aria-labelledby="camera-heading">
      <div className="dv-panel-head"><div><p className="dv-section-label">01 / Source</p><h2 id="camera-heading">Camera details</h2><p className="dv-help">Match the camera ID and frame dimensions to the location profile.</p></div></div>
      <div className="dv-grid dv-grid-3">{field("cameraId", "Camera ID")}{field("width", "Frame width (px)")}{field("height", "Frame height (px)")}</div>
    </section>
    <section className="dv-panel" aria-labelledby="calibration-heading">
      <div className="dv-panel-head"><div><p className="dv-section-label">02 / Calibration</p><h2 id="calibration-heading">Four corresponding ground points</h2><p className="dv-help">Enter the same four measured corners in perimeter order. Image coordinates are pixels; world coordinates are metres.</p></div></div>
      <div className="dv-grid dv-grid-2">{form.points.map((point, index) => <fieldset className="dv-point" key={index}>
      <legend>Point {index + 1}</legend><div className="dv-grid dv-grid-2">{(["imageX", "imageY", "worldX", "worldY"] as const).map((key) => <label className="dv-field" key={key}>{({imageX: "Image X (px)", imageY: "Image Y (px)", worldX: "World X (m)", worldY: "World Y (m)"})[key]} <input value={point[key]} onChange={(event) => {
        const points = form.points.map((old, i) => i === index ? {...old, [key]: event.target.value} : old);
        setForm({...form, points});
      }} /></label>)}</div>
    </fieldset>)}</div>
    </section>
    <section className="dv-panel" aria-labelledby="distance-heading"><div className="dv-panel-head"><div><p className="dv-section-label">03 / Spatial rule</p><h2 id="distance-heading">Development distance settings</h2><p className="dv-help">Choose how the recorded analysis identifies a proximity candidate.</p></div></div>
      <div className="dv-grid dv-grid-2">
      {field("spatialRuleId", "Spatial rule ID")}
      <label className="dv-field">Trigger <select value={form.trigger} onChange={(event) => setForm({...form, trigger: event.target.value as "distance" | "dynamic_zone"})}>
        <option value="distance">Fixed distance</option><option value="dynamic_zone">Speed-aware dynamic zone</option>
      </select></label>
      {field("baseRadius", "Base radius (m)")}{field("lookahead", "Lookahead (s)")}{field("maxExtension", "Max extension (m)")}
      {field("motionGap", "Motion gap (s)")}{form.trigger === "distance" && field("threshold", "Distance threshold (m)")}
      {field("duration", "Minimum duration (s)")}{field("eventGap", "Event gap (s)")}
      </div><p className="dv-help">Uses person and forklift labels. Give each spatial rule a distinct ID when using more than one. Initial values are examples, not validated site thresholds.</p>
      {error && <p className="dv-error" role="alert">{error}</p>}
      <div className="dv-actions"><button className="dv-button" type="button" onClick={() => download("calibration")}>Download calibration JSON</button>
      <button className="dv-button dv-button-secondary" type="button" onClick={() => download("spatial")}>Download spatial JSON</button></div>
    </section>
    <RuleExport width={form.width} height={form.height} />
  </main></>;
}
