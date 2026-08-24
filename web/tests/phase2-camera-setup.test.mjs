import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

test("P2 camera setup uses generated bounded-operation and verified-snapshot paths", async () => {
  const consoleSource = await readFile(
    new URL("../src/app/administration-console.tsx", import.meta.url),
    "utf8",
  );
  const generatedService = await readFile(
    new URL("../src/generated/human-api/services/DefaultService.ts", import.meta.url),
    "utf8",
  );

  assert.match(generatedService, /requestCameraSourceTest/);
  assert.match(generatedService, /getCameraSetupOperation/);
  assert.match(generatedService, /requestCameraSetupSnapshot/);
  assert.match(generatedService, /createCameraSetupSnapshotPlaybackGrant/);
  assert.match(consoleSource, /crypto\.getRandomValues/);
  assert.match(consoleSource, /Retry same request/);
  assert.match(consoleSource, /Refresh operation status/);
  assert.match(consoleSource, /Request one setup snapshot/);
  assert.match(consoleSource, /View verified setup snapshot/);
  assert.match(consoleSource, /alt="Verified setup snapshot"/);
  assert.doesNotMatch(consoleSource, /<video|MediaDevices|getUserMedia/i);
  assert.doesNotMatch(consoleSource, /name="operation_id"|name="successful_source_test_operation_id"/);
});
