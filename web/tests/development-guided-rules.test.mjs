import assert from "node:assert/strict";
import test from "node:test";
import {buildGuidedRule, initialGuidedValues} from "../src/app/development-config/guided-rules.ts";

test("guided fields produce existing runner configurations", () => {
  for (const kind of ["count", "stationary", "line", "ppe"]) {
    const result = buildGuidedRule(kind, initialGuidedValues(kind), 1280, 720);
    assert.ok(result);
    if (kind === "count") assert.ok(!("release_count" in result));
    if (kind === "line") assert.deepEqual(result.start_px, [200, 300]);
  }
});
test("guided fields reject missing and invalid values", () => {
  const count = initialGuidedValues("count"); count.minimum_count = "";
  assert.throws(() => buildGuidedRule("count", count, 1280, 720));
  const line = initialGuidedValues("line"); line.start_x = "Infinity";
  assert.throws(() => buildGuidedRule("line", line, 1280, 720));
  const ppe = initialGuidedValues("ppe"); ppe.labels = [];
  assert.throws(() => buildGuidedRule("ppe", ppe, 1280, 720));
});
