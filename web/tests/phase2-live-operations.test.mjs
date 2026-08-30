import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

test("P2 operations UI reads server projections and requests audited desired state", async () => {
  const consoleSource = await readFile(
    new URL("../src/app/administration-console.tsx", import.meta.url),
    "utf8",
  );
  const generatedService = await readFile(
    new URL("../src/generated/human-api/services/DefaultService.ts", import.meta.url),
    "utf8",
  );

  assert.match(generatedService, /getCameraOperation/);
  assert.match(generatedService, /listCameraCoverageGaps/);
  assert.match(generatedService, /requestLiveShadowControl/);
  assert.match(consoleSource, /readLiveOperation/);
  assert.match(consoleSource, /desired_state: desiredState, operation_id: request\.operationId/);
  assert.match(consoleSource, /Request SHADOW start/);
  assert.match(consoleSource, /Request PAUSED state/);
  assert.match(consoleSource, /Retry same \{control\.desiredState\} request/);
  assert.match(consoleSource, /Requested state:/);
  assert.match(consoleSource, /edge acknowledgement:/);
  assert.match(consoleSource, /Clock safety is UNTRUSTED/);
  assert.match(consoleSource, /Open coverage gap/);
  assert.match(consoleSource, /No edge observation has been received\. Coverage is unknown, not normal coverage\./);
  assert.match(consoleSource, /INFERENCE_UNAVAILABLE: "The detection engine stopped/);
  assert.match(consoleSource, /EVIDENCE_UNAVAILABLE: "The agent could not safely create review evidence/);
  assert.match(consoleSource, /RUNTIME_UNAVAILABLE: "The camera-monitoring process stopped unexpectedly/);
  assert.match(consoleSource, /remain stopped until a new SHADOW start is requested/);
  assert.match(consoleSource, /PAUSED is deliberate and never auto-resumes/);
  const operationsSection = consoleSource.slice(
    consoleSource.indexOf('<section className="panel">\n          <h2>Live camera operations'),
    consoleSource.indexOf('<section className="panel">\n          <h2>Verified event review'),
  );
  assert.doesNotMatch(operationsSection, /<video|MediaDevices|getUserMedia|rtsp:\/\//i);
});
