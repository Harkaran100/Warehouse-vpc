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
  assert.match(generatedService, /listCameraSetupOperations/);
  assert.match(generatedService, /requestCameraSetupSnapshot/);
  assert.match(generatedService, /createCameraSetupSnapshotPlaybackGrant/);
  assert.match(consoleSource, /crypto\.getRandomValues/);
  assert.match(consoleSource, /Retry same request/);
  assert.match(consoleSource, /Refresh operation status/);
  assert.match(consoleSource, /Request one setup snapshot/);
  assert.match(consoleSource, /sourceTestIsFresh/);
  assert.match(consoleSource, /The snapshot window expired/);
  assert.match(consoleSource, /View verified setup snapshot/);
  assert.match(consoleSource, /alt="Verified setup snapshot"/);
  assert.match(consoleSource, /recoveredSetupOperation/);
  const setupSection = consoleSource.slice(
    consoleSource.indexOf('<section className="panel"><h2>Live camera setup</h2>'),
    consoleSource.indexOf('<section className="panel">\n          <h2>Zone profiles'),
  );
  assert.doesNotMatch(setupSection, /<video|MediaDevices|getUserMedia/i);
  assert.doesNotMatch(consoleSource, /name="operation_id"|name="successful_source_test_operation_id"/);
});
