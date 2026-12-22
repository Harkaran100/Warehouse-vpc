import assert from "node:assert/strict";
import test from "node:test";
import { buildDevelopmentConfigs } from "../src/app/development-config/build.ts";

const input = () => ({cameraId: "camera-1", width: "100", height: "100",
  points: [{imageX:"0",imageY:"0",worldX:"0",worldY:"0"},
    {imageX:"100",imageY:"0",worldX:"10",worldY:"0"},
    {imageX:"100",imageY:"100",worldX:"10",worldY:"10"},
    {imageX:"0",imageY:"100",worldX:"0",worldY:"10"}],
  baseRadius:"1",lookahead:"1",maxExtension:"3",motionGap:"1",threshold:"2",duration:"0.5",eventGap:"1"});

test("builds runner-compatible camera and spatial settings", () => {
  const result = buildDevelopmentConfigs(input());
  assert.equal(result.calibration.camera_id, "camera-1");
  assert.deepEqual(result.calibration.world_points_m[2], [10, 10]);
  assert.equal(result.spatial.trigger, "distance");
  assert.equal(result.spatial.threshold_m, 2);
});
test("rejects missing, nonfinite, out of frame and invalid quadrilaterals", () => {
  const a = input(); a.width = ""; assert.throws(() => buildDevelopmentConfigs(a));
  const b = input(); b.points[0].worldX = "Infinity"; assert.throws(() => buildDevelopmentConfigs(b));
  const c = input(); c.points[0].imageX = "-1"; assert.throws(() => buildDevelopmentConfigs(c));
  const d = input(); [d.points[1], d.points[2]] = [d.points[2], d.points[1]]; assert.throws(() => buildDevelopmentConfigs(d));
  const e = input(); e.threshold = "0"; assert.throws(() => buildDevelopmentConfigs(e));
});
test("exports dynamic-zone trigger without a distance threshold", () => {
  const values = input(); values.trigger = "dynamic_zone"; values.threshold = ""; values.spatialRuleId = "moving-forklift";
  const result = buildDevelopmentConfigs(values);
  assert.equal(result.spatial.trigger, "dynamic_zone");
  assert.equal(result.spatial.threshold_m, null);
  assert.equal(result.spatial.rule_id, "moving-forklift");
  values.spatialRuleId = " "; assert.throws(() => buildDevelopmentConfigs(values));
});
