import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

test("P2 profile and live-shadow UI uses generated, separate bounded workflows", async () => {
  const consoleSource = await readFile(
    new URL("../src/app/administration-console.tsx", import.meta.url),
    "utf8",
  );
  const generatedService = await readFile(
    new URL("../src/generated/human-api/services/DefaultService.ts", import.meta.url),
    "utf8",
  );

  assert.match(generatedService, /listCameraLocationProfiles/);
  assert.match(generatedService, /createCameraLocationProfile/);
  assert.match(generatedService, /previewLiveShadowConfiguration/);
  assert.match(generatedService, /confirmLiveShadowConfiguration/);
  assert.match(generatedService, /publishLiveShadowConfiguration/);
  assert.match(consoleSource, /Verified setup snapshot zone drawing/);
  assert.match(consoleSource, /Add point coordinates/);
  assert.match(consoleSource, /Save immutable zone profile/);
  assert.match(consoleSource, /Preview W-SAF-004 configuration/);
  assert.match(consoleSource, /Confirm exact W-SAF-004 configuration/);
  assert.match(consoleSource, /Publish confirmed PAUSED configuration/);
  assert.match(consoleSource, /publishOperationId/);
  assert.match(consoleSource, /onProfileDrawingClick/);
  assert.match(consoleSource, /createSVGPoint/);
  assert.match(consoleSource, /getScreenCTM/);
  assert.match(consoleSource, /loadedSnapshotOperationIds/);
  assert.match(consoleSource, /profileIdentityLocked/);
  assert.match(consoleSource, /establishedProfile\?\.location_profile_id/);
  assert.match(consoleSource, /profileHasChangedFrame/);
  const publishFlowSource = consoleSource.slice(
    consoleSource.indexOf("async function onPublishLiveShadow"),
    consoleSource.indexOf("async function onRequestLiveShadowControl"),
  );
  assert.doesNotMatch(publishFlowSource, /requestLiveShadowControl/);
  const configurationSection = consoleSource.slice(
    consoleSource.indexOf('<section className="panel">\n          <h2>Zone profiles'),
    consoleSource.indexOf('<section className="panel">\n          <h2>Live camera operations'),
  );
  assert.doesNotMatch(configurationSection, /<video|MediaDevices|getUserMedia/i);
});
