import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

test("Next.js remains a static export without a server route", async () => {
  const config = await readFile(new URL("../next.config.ts", import.meta.url), "utf8");

  assert.match(config, /output:\s*["']export["']/);
  assert.doesNotMatch(config, /rewrites|redirects|headers\s*\(/);
});

test("administration uses an ephemeral Cognito session and human-only generated client", async () => {
  const auth = await readFile(new URL("../src/lib/auth.ts", import.meta.url), "utf8");
  const consoleSource = await readFile(new URL("../src/app/administration-console.tsx", import.meta.url), "utf8");
  const styles = await readFile(new URL("../src/app/styles.css", import.meta.url), "utf8");
  const generatedService = await readFile(
    new URL("../src/generated/human-api/services/DefaultService.ts", import.meta.url),
    "utf8",
  );

  assert.match(auth, /class EphemeralCognitoStorage/);
  assert.match(auth, /completeNewPasswordChallenge/);
  assert.match(auth, /pendingNewPasswordChallenge/);
  assert.doesNotMatch(auth, /window\.localStorage|window\.sessionStorage|indexedDB|document\.cookie/);
  assert.match(consoleSource, /runtime-config\.json/);
  assert.match(generatedService, /getAdministrationContext/);
  assert.match(generatedService, /createFacility/);
  assert.match(generatedService, /getFacilitySetup/);
  assert.match(generatedService, /createPairingChallenge/);
  assert.match(generatedService, /confirmAgentPairing/);
  assert.match(generatedService, /createCameraCredential/);
  assert.match(generatedService, /publishAgentConfiguration/);
  assert.match(generatedService, /getAgentConfigurationOperations/);
  assert.match(generatedService, /listFacilityPlatformHealth/);
  assert.match(generatedService, /listFacilityAudit/);
  assert.match(generatedService, /revokeAgentInstallation/);
  assert.match(consoleSource, /type="password"/);
  assert.match(consoleSource, /Choose a new password/);
  assert.match(consoleSource, /Confirm new password/);
  assert.match(consoleSource, /minLength=\{12\}/);
  assert.match(consoleSource, /autoComplete="new-password"/);
  assert.match(consoleSource, /Show passwords/);
  assert.match(consoleSource, /autoComplete="off"/);
  assert.match(consoleSource, /submittedForm\.reset\(\)/);
  assert.doesNotMatch(consoleSource, /event\.currentTarget\.reset\(\)/);
  assert.match(consoleSource, /Revoke this camera credential/);
  assert.match(consoleSource, /Confirm this pending installation/);
  assert.match(consoleSource, /Rollback to this applied bundle/);
  assert.match(consoleSource, /Revoke this agent installation/);
  assert.match(consoleSource, /Revoke installation/);
  assert.match(consoleSource, /not edge-active until the exact agent acknowledgement/);
  assert.match(styles, /button:disabled\s*\{[^}]*cursor:\s*not-allowed/s);
  assert.match(styles, /button\[aria-busy="true"\]:disabled\s*\{[^}]*cursor:\s*wait/s);
  assert.doesNotMatch(generatedService, /\/api\/v1\/agent\//);
});
