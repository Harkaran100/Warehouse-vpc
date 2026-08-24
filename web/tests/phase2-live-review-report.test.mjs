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
  assert.match(consoleSource, /does not make a model-performance/);
  assert.match(consoleSource, /required_headers/);
  assert.match(consoleSource, /<video aria-label="Verified event evidence" controls/);
  assert.doesNotMatch(consoleSource, /autoPlay|loop|MediaDevices|getUserMedia|rtsp:\/\//i);
});
