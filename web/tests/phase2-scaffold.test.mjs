import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

test("P2 browser verification remains static and has no browser-video route", async () => {
  const config = await readFile(new URL("../playwright.config.ts", import.meta.url), "utf8");
  const source = await readFile(new URL("../src/app/administration-console.tsx", import.meta.url), "utf8");

  assert.match(config, /testDir:\s*["']\.\/tests\/browser["']/);
  assert.doesNotMatch(source, /<video|MediaDevices|getUserMedia|rtsp:\/\//i);
});
