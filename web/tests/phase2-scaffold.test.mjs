import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

test("P2 browser verification remains static and confines video to exact verified evidence", async () => {
  const config = await readFile(new URL("../playwright.config.ts", import.meta.url), "utf8");
  const source = await readFile(new URL("../src/app/administration-console.tsx", import.meta.url), "utf8");

  assert.match(config, /testDir:\s*["']\.\/tests\/browser["']/);
  const videoTags = source.match(/<video[^>]*>/g) ?? [];
  assert.equal(videoTags.length, 1);
  assert.match(videoTags[0], /aria-label="Verified event evidence"/);
  assert.match(videoTags[0], /controls/);
  assert.match(videoTags[0], /preload="metadata"/);
  assert.doesNotMatch(source, /autoPlay|loop|MediaDevices|getUserMedia|rtsp:\/\//i);
});
