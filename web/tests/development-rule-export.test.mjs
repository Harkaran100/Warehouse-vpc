import assert from "node:assert/strict";
import test from "node:test";
import {ruleExamples, validateRule} from "../src/app/development-config/rules.ts";

test("exports each supported example using its runner schema", () => {
  for (const kind of ["count", "stationary", "line", "ppe"]) {
    const expected = {...ruleExamples[kind]};
    if (kind === "count") delete expected.release_count;
    assert.deepEqual(validateRule(kind, JSON.stringify(ruleExamples[kind]), 1280, 720), expected);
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

test("accepts optional count hysteresis and validates its bounds", () => {
  const base = {...ruleExamples.count};
  delete base.release_count;
  assert.deepEqual(validateRule("count", JSON.stringify(base), 1280, 720), base);
  assert.deepEqual(validateRule("count", JSON.stringify({...base, release_count: null}), 1280, 720), base);
  assert.equal(validateRule("count", JSON.stringify({...base, release_count: 1}), 1280, 720).release_count, 1);
  for (const release_count of [0, 2, 3, 1.5, "1", true]) {
    assert.throws(() => validateRule("count", JSON.stringify({...base, release_count}), 1280, 720));
  }
});
