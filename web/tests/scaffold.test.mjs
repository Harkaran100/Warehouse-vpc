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
  const generatedService = await readFile(
    new URL("../src/generated/human-api/services/DefaultService.ts", import.meta.url),
    "utf8",
  );

  assert.match(auth, /class EphemeralCognitoStorage/);
  assert.doesNotMatch(auth, /window\.localStorage|window\.sessionStorage|indexedDB|document\.cookie/);
  assert.match(consoleSource, /runtime-config\.json/);
  assert.match(generatedService, /getAdministrationContext/);
  assert.match(generatedService, /createFacility/);
  assert.doesNotMatch(generatedService, /\/api\/v1\/agent\//);
});
