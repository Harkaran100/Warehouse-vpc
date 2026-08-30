import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

test("P2 review UI uses scoped verified evidence and immutable review/report paths", async () => {
  const consoleSource = await readFile(
    new URL("../src/app/administration-console.tsx", import.meta.url),
    "utf8",
  );
  const generatedService = await readFile(
    new URL("../src/generated/human-api/services/DefaultService.ts", import.meta.url),
    "utf8",
  );

  assert.match(generatedService, /listLiveReviewCandidates/);
  assert.match(generatedService, /listLiveEventReviews/);
  assert.match(generatedService, /submitLiveEventReview/);
  assert.match(generatedService, /createLiveReviewPlaybackGrant/);
  assert.match(generatedService, /getLiveReviewReport/);
  assert.match(consoleSource, /candidate\.evidence_state !== "VERIFIED"/);
  assert.match(consoleSource, /View verified event evidence/);
  assert.match(consoleSource, /Submit immutable review/);
  assert.match(consoleSource, /Retry same immutable review/);
  assert.match(consoleSource, /Append-only review history/);
  assert.match(consoleSource, /Review denominator:/);
  assert.match(consoleSource, /Bounded failed-evidence reasons:/);
  assert.match(consoleSource, /failed_evidence_reasons/);
  assert.match(consoleSource, /does not make a model-performance/);
  assert.match(consoleSource, /admitBrowserPlaybackGrant/);
  assert.match(consoleSource, /<video aria-label="Verified event evidence" controls/);
  assert.doesNotMatch(consoleSource, /autoPlay|loop|MediaDevices|getUserMedia/i);
});

test("browser playback admission rejects required headers and expired grants", async () => {
  const { admitBrowserPlaybackGrant } = await import(
    "../src/app/browser-playback-grant.ts"
  );
  const now = Date.parse("2026-08-25T12:00:00Z");
  const base = {
    expires_at: "2026-08-25T12:05:00Z",
    required_headers: {},
    url: "http://127.0.0.1:4444/exact-version",
  };

  assert.deepEqual(admitBrowserPlaybackGrant(base, now), {
    accepted: true,
    expiresAt: base.expires_at,
    url: base.url,
  });
  assert.deepEqual(admitBrowserPlaybackGrant({
    ...base,
    required_headers: { "x-required": "value" },
  }, now), { accepted: false, reason: "HEADERS_REQUIRED" });
  assert.deepEqual(admitBrowserPlaybackGrant({
    ...base,
    expires_at: "2026-08-25T11:59:59Z",
  }, now), { accepted: false, reason: "EXPIRED" });
});
