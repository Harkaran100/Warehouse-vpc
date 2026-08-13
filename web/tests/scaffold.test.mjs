import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

test("Next.js remains a static export without a server route", async () => {
  const config = await readFile(new URL("../next.config.ts", import.meta.url), "utf8");

  assert.match(config, /output:\s*["']export["']/);
  assert.doesNotMatch(config, /rewrites|redirects|headers\s*\(/);
});
