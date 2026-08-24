import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

test("P2 verification uses a dedicated local harness and no deployment command", async () => {
  const makefile = await readFile(new URL("../../Makefile", import.meta.url), "utf8");

  assert.match(makefile, /^test-phase2:/m);
  assert.match(makefile, /^phase2-env:/m);
  assert.match(makefile, /^phase2-env-verify:/m);
  assert.match(makefile, /^phase2-env-clean:/m);
  assert.doesNotMatch(makefile, /phase2-env:.*\bcdk deploy\b/);
});
