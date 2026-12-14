import assert from "node:assert/strict";
import test from "node:test";
import {ruleExamples, validateRule} from "../src/app/development-config/rules.ts";

test("exports each supported example using its runner schema", () => {
  for (const kind of ["count", "stationary", "line", "ppe"]) {
    assert.deepEqual(validateRule(kind, JSON.stringify(ruleExamples[kind]), 1280, 720), ruleExamples[kind]);
  }
});
test("rejects invalid rule values and unknown fields", () => {
  assert.throws(() => validateRule("count", JSON.stringify({...ruleExamples.count, minimum_count: 0}), 1280, 720));
  assert.throws(() => validateRule("stationary", JSON.stringify({...ruleExamples.stationary, max_gap_s: 0}), 1280, 720));
  assert.throws(() => validateRule("line", JSON.stringify({...ruleExamples.line, start_px: [2000, 1]}), 1280, 720));
  assert.throws(() => validateRule("line", JSON.stringify({...ruleExamples.line, direction: ["both"]}), 1280, 720));
  assert.throws(() => validateRule("ppe", JSON.stringify({...ruleExamples.ppe, labels: ["hard-hat", "hard-hat"]}), 1280, 720));
  assert.throws(() => validateRule("count", JSON.stringify({...ruleExamples.count, extra: true}), 1280, 720));
});
