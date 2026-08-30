import { expect, type Page, test } from "@playwright/test";

const organizationId = `org_${"a".repeat(32)}`;
const facilityId = `fac_${"b".repeat(32)}`;
const cameraId = `cam_${"c".repeat(32)}`;
const credentialId = `cred_${"d".repeat(32)}`;
const installationId = `inst_${"e".repeat(32)}`;
const siteAgentId = `agent_${"f".repeat(32)}`;
const sourceOperationId = `op_${"1".repeat(32)}`;
const snapshotOperationId = `op_${"2".repeat(32)}`;
const syntheticPrivateCameraHost = "192.168.250.250";

function token(tokenUse: "access" | "id"): string {
  const encode = (value: object) => Buffer.from(JSON.stringify(value)).toString("base64url");
  const now = Math.floor(Date.now() / 1000);
  return `${encode({ alg: "none", typ: "JWT" })}.${encode({
    auth_time: now,
    client_id: "12345678901234567890123456",
    exp: now + 3600,
    iat: now,
    iss: ["https:", "", "cognito-idp.us-east-1.amazonaws.com", "us-east-1_Example"].join("/"),
    sub: "synthetic-user",
    token_use: tokenUse,
    username: "admin@example.test",
  })}.synthetic`;
}

async function mockCognitoAndSignIn(page: Page): Promise<void> {
  let cognitoRequests = 0;
  await page.route(/cognito-idp\.us-east-1\.amazonaws\.com/, async (route) => {
    cognitoRequests += 1;
    const target = route.request().headers()["x-amz-target"] ?? "";
    if (target.endsWith(".InitiateAuth")) {
      await route.fulfill({
        headers: {
          "Access-Control-Allow-Origin": "*",
          "Content-Type": "application/x-amz-json-1.1",
        },
        json: {
          ChallengeName: "PASSWORD_VERIFIER",
          ChallengeParameters: {
            SALT: "abc123",
            SECRET_BLOCK: "verysecret",
            SRP_B: "abc123",
            USER_ID_FOR_SRP: "admin@example.test",
          },
          Session: "synthetic-srp-session",
        },
      });
      return;
    }
    await route.fulfill({
      headers: {
        "Access-Control-Allow-Origin": "*",
        "Content-Type": "application/x-amz-json-1.1",
      },
      json: {
        AuthenticationResult: {
          AccessToken: token("access"),
          ExpiresIn: 3600,
          IdToken: token("id"),
          RefreshToken: "synthetic-refresh-token",
          TokenType: "Bearer",
        },
      },
    });
  });
  await page.goto("/");
  await page.getByLabel("Email").fill("admin@example.test");
  await page.getByLabel("Password").fill("Synthetic-password-1!");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect.poll(() => cognitoRequests).toBe(2);
  await expect(page.getByRole("heading", { name: "Facility setup" })).toBeVisible();
}

function administrationContext() {
  return {
    organizations: [{
      assigned_facility_ids: [],
      display_name: "Synthetic organization",
      is_organization_administrator: true,
      organization_id: organizationId,
    }],
  };
}

function facility() {
  return {
    display_name: "Toronto warehouse",
    facility_id: facilityId,
    organization_id: organizationId,
    time_zone: "America/Toronto",
  };
}

function pairedSetup() {
  return {
    cameras: [{
      camera_id: cameraId,
      credential: null,
      display_name: "Synthetic camera",
      frame_height: null,
      frame_width: null,
      status: "REGISTERED",
      time_zone: "America/Toronto",
    }],
    installations: [{
      agent_installation_id: installationId,
      pairing_state: "PAIRED",
      site_agent_id: siteAgentId,
    }],
    pairing_challenges: [],
    site_agents: [],
  };
}

function liveShadowConfiguration(desiredState: "PAUSED" | "SHADOW" = "PAUSED") {
  const semanticDigest = "3".repeat(64);
  return {
    bundle: {
      configuration_bundle_id: `cfg_${"4".repeat(32)}`,
      configuration_version: 1,
      confirmation: {
        confirmation_operation_id: `op_${"5".repeat(32)}`,
        confirmed_at: "2026-08-29T16:00:00Z",
        semantic_digest: semanticDigest,
      },
      content_digest: "6".repeat(64),
      desired_state: desiredState,
      location_profile_content: {},
      semantic_configuration: {
        location_profile: {
          camera_id: cameraId,
          content_hash: "7".repeat(64),
          frame_space: { height: 720, width: 1280 },
          location_profile_id: "synthetic-profile",
          version: 1,
        },
        procedure: { procedure_id: "w-saf-004-shadow" },
        scope: { camera_id: cameraId },
      },
      semantic_digest: semanticDigest,
    },
    duplicate: false,
    published_at: "2026-08-29T16:00:01Z",
  };
}

test("a temporary-password sign-in shows empty permanent-password fields and completes the challenge", async ({ page }) => {
  const pageErrors: Error[] = [];
  page.on("pageerror", (error) => pageErrors.push(error));
  let cognitoRequests = 0;
  let submittedNewPassword: string | undefined;
  await page.route(/cognito-idp\.us-east-1\.amazonaws\.com/, async (route) => {
    cognitoRequests += 1;
    const target = route.request().headers()["x-amz-target"] ?? "";
    const requestBody = (route.request().postDataJSON() ?? {}) as {
      ChallengeName?: string;
      ChallengeResponses?: Record<string, string>;
    };
    const headers = {
      "Access-Control-Allow-Origin": "*",
      "Content-Type": "application/x-amz-json-1.1",
    };
    if (target.endsWith(".InitiateAuth")) {
      await route.fulfill({
        headers,
        json: {
          ChallengeName: "PASSWORD_VERIFIER",
          ChallengeParameters: {
            SALT: "abc123",
            SECRET_BLOCK: "verysecret",
            SRP_B: "abc123",
            USER_ID_FOR_SRP: "admin@example.test",
          },
          Session: "synthetic-srp-session",
        },
      });
      return;
    }
    if (requestBody.ChallengeName === "PASSWORD_VERIFIER") {
      await route.fulfill({
        headers,
        json: {
          ChallengeName: "NEW_PASSWORD_REQUIRED",
          ChallengeParameters: {
            requiredAttributes: "[]",
            userAttributes: JSON.stringify({ email: "admin@example.test" }),
          },
          Session: "synthetic-new-password-session",
        },
      });
      return;
    }
    submittedNewPassword = requestBody.ChallengeResponses?.NEW_PASSWORD;
    await route.fulfill({
      headers,
      json: {
        AuthenticationResult: {
          AccessToken: token("access"),
          ExpiresIn: 3600,
          IdToken: token("id"),
          RefreshToken: "synthetic-refresh-token",
          TokenType: "Bearer",
        },
      },
    });
  });
  await page.route("**/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/v1/administration/context") {
      await route.fulfill({ json: administrationContext() });
      return;
    }
    if (path === `/api/v1/organizations/${organizationId}/facilities`) {
      await route.fulfill({ json: [] });
      return;
    }
    await route.fulfill({ json: [] });
  });

  await page.goto("/");
  await page.getByLabel("Email").fill("admin@example.test");
  await page.getByLabel("Password").fill("Synthetic-temporary-1!");
  await page.getByRole("button", { name: "Sign in" }).click();

  await expect(page.getByRole("heading", { name: "Choose a new password" })).toBeVisible();
  const newPassword = page.getByLabel("New password", { exact: true });
  const confirmation = page.getByLabel("Confirm new password");
  await expect(newPassword).toHaveValue("");
  await expect(confirmation).toHaveValue("");
  await expect(newPassword).toHaveAttribute("autocomplete", "new-password");
  await expect(confirmation).toHaveAttribute("autocomplete", "new-password");

  await newPassword.fill("Permanent-password-1!");
  await confirmation.fill("Permanent-password-2!");
  await page.getByRole("button", { name: "Set new password" }).click();
  await expect(page.getByText("The new passwords do not match.")).toBeVisible();
  expect(cognitoRequests).toBe(2);

  await confirmation.fill("Permanent-password-1!");
  await page.getByRole("button", { name: "Set new password" }).click();
  await expect(page.getByRole("heading", { name: "Facility setup" })).toBeVisible();
  expect(submittedNewPassword).toBe("Permanent-password-1!");
  expect(cognitoRequests).toBe(3);
  expect(pageErrors).toEqual([]);
});

test("an expired temporary-password challenge clears permanent-password drafts and returns to sign-in", async ({ page }) => {
  const pageErrors: Error[] = [];
  page.on("pageerror", (error) => pageErrors.push(error));
  let cognitoRequests = 0;
  await page.route(/cognito-idp\.us-east-1\.amazonaws\.com/, async (route) => {
    cognitoRequests += 1;
    const target = route.request().headers()["x-amz-target"] ?? "";
    const requestBody = (route.request().postDataJSON() ?? {}) as { ChallengeName?: string };
    const headers = {
      "Access-Control-Allow-Origin": "*",
      "Content-Type": "application/x-amz-json-1.1",
    };
    if (target.endsWith(".InitiateAuth")) {
      await route.fulfill({
        headers,
        json: {
          ChallengeName: "PASSWORD_VERIFIER",
          ChallengeParameters: {
            SALT: "abc123",
            SECRET_BLOCK: "verysecret",
            SRP_B: "abc123",
            USER_ID_FOR_SRP: "admin@example.test",
          },
          Session: "synthetic-srp-session",
        },
      });
      return;
    }
    if (requestBody.ChallengeName === "PASSWORD_VERIFIER") {
      await route.fulfill({
        headers,
        json: {
          ChallengeName: "NEW_PASSWORD_REQUIRED",
          ChallengeParameters: {
            requiredAttributes: "[]",
            userAttributes: JSON.stringify({ email: "admin@example.test" }),
          },
          Session: "synthetic-expiring-password-session",
        },
      });
      return;
    }
    await route.fulfill({
      headers,
      json: {
        __type: "NotAuthorizedException",
        message: "synthetic provider detail must never be rendered",
      },
      status: 400,
    });
  });

  await page.goto("/");
  await page.getByLabel("Email").fill("admin@example.test");
  await page.getByLabel("Password").fill("Synthetic-temporary-1!");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Choose a new password" })).toBeVisible();

  await page.getByLabel("New password", { exact: true }).fill("Permanent-password-1!");
  await page.getByLabel("Confirm new password").fill("Permanent-password-1!");
  await page.getByLabel("Show passwords").check();
  await page.getByRole("button", { name: "Set new password" }).click();

  await expect(page.getByRole("heading", { name: "Administration sign in" })).toBeVisible();
  await expect(page.getByText("Your session has expired. Sign in again to continue.")).toBeVisible();
  await expect(page.getByLabel("New password", { exact: true })).toHaveCount(0);
  await expect(page.getByLabel("Confirm new password")).toHaveCount(0);
  await expect(page.getByLabel("Show passwords")).toHaveCount(0);
  await expect(page.getByText("synthetic provider detail must never be rendered")).toHaveCount(0);
  expect(cognitoRequests).toBe(3);
  expect(pageErrors).toEqual([]);
});

test("an authenticated administrator can create and directly select a facility", async ({ page }) => {
  const pageErrors: Error[] = [];
  page.on("pageerror", (error) => pageErrors.push(error));
  let created = false;
  await page.route("**/api/v1/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (path === "/api/v1/administration/context") {
      await route.fulfill({ json: administrationContext() });
      return;
    }
    if (path === `/api/v1/organizations/${organizationId}/facilities`) {
      if (request.method() === "POST") {
        created = true;
        await route.fulfill({ json: facility() });
      } else {
        await route.fulfill({ json: created ? [facility()] : [] });
      }
      return;
    }
    if (path === `/api/v1/organizations/${organizationId}/facilities/${facilityId}/setup`) {
      await route.fulfill({
        json: { cameras: [], installations: [], pairing_challenges: [], site_agents: [] },
      });
      return;
    }
    await route.fulfill({ json: [] });
  });

  await mockCognitoAndSignIn(page);
  await page.getByLabel("Facility name").fill("Toronto warehouse");
  await page.getByLabel("IANA time zone").first().fill("America/Toronto");
  await page.getByRole("button", { name: "Create facility" }).click();

  await expect(page.getByLabel("Facility", { exact: true })).toHaveValue(facilityId);
  await expect(page.getByText("No site agents are registered for this facility.")).toBeVisible();
  expect(pageErrors).toEqual([]);
});

test("pairing status resumes on a visible tab and updates without a page refresh", async ({ page }) => {
  let setupReads = 0;
  const expiresAt = new Date(Date.now() + 15 * 60_000).toISOString();
  await page.route("**/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/v1/administration/context") {
      await route.fulfill({ json: administrationContext() });
      return;
    }
    if (path === `/api/v1/organizations/${organizationId}/facilities`) {
      await route.fulfill({ json: [facility()] });
      return;
    }
    if (path === `/api/v1/organizations/${organizationId}/facilities/${facilityId}/setup`) {
      setupReads += 1;
      const pending = setupReads > 1;
      await route.fulfill({
        json: {
          cameras: [],
          installations: pending ? [{
            agent_installation_id: installationId,
            pairing_state: "PAIRING_PENDING",
            site_agent_id: siteAgentId,
          }] : [],
          pairing_challenges: [{
            agent_installation_id: pending ? installationId : null,
            confirmation_expires_at: pending ? expiresAt : null,
            expires_at: expiresAt,
            site_agent_id: siteAgentId,
            status: pending ? "PENDING" : "ACTIVE",
          }],
          site_agents: [{ display_name: "Synthetic edge", site_agent_id: siteAgentId }],
        },
      });
      return;
    }
    await route.fulfill({ json: [] });
  });

  await mockCognitoAndSignIn(page);
  await expect(page.getByText("ACTIVE", { exact: true })).toBeVisible();
  await page.evaluate(() => {
    Object.defineProperty(document, "visibilityState", { configurable: true, value: "hidden" });
    document.dispatchEvent(new Event("visibilitychange"));
  });
  await page.waitForTimeout(2_300);
  expect(setupReads).toBe(1);

  await page.evaluate(() => {
    Object.defineProperty(document, "visibilityState", { configurable: true, value: "visible" });
    document.dispatchEvent(new Event("visibilitychange"));
  });
  await expect(page.getByRole("button", { name: "Confirm installation" })).toBeVisible();
  await expect(page.getByText("PAIRING_PENDING", { exact: true })).toBeVisible();
  expect(setupReads).toBeGreaterThan(1);
});

test("an expired pending pairing is shown honestly and cannot be confirmed", async ({ page }) => {
  const expiredAt = new Date(Date.now() - 60_000).toISOString();
  await page.route("**/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/v1/administration/context") {
      await route.fulfill({ json: administrationContext() });
      return;
    }
    if (path === `/api/v1/organizations/${organizationId}/facilities`) {
      await route.fulfill({ json: [facility()] });
      return;
    }
    if (path === `/api/v1/organizations/${organizationId}/facilities/${facilityId}/setup`) {
      await route.fulfill({
        json: {
          cameras: [],
          installations: [{
            agent_installation_id: installationId,
            pairing_state: "PAIRING_PENDING",
            site_agent_id: siteAgentId,
          }],
          pairing_challenges: [{
            agent_installation_id: installationId,
            confirmation_expires_at: expiredAt,
            expires_at: expiredAt,
            site_agent_id: siteAgentId,
            status: "PENDING",
          }],
          site_agents: [{ display_name: "Synthetic edge", site_agent_id: siteAgentId }],
        },
      });
      return;
    }
    await route.fulfill({ json: [] });
  });

  await mockCognitoAndSignIn(page);
  await expect(page.getByText("EXPIRED", { exact: true })).toBeVisible();
  await expect(page.getByText(/ · expired /)).toBeVisible();
  await expect(page.getByRole("button", { name: "Confirm installation" })).toHaveCount(0);
});

test("a confirmation rejected at expiry refreshes the recovered pairing state", async ({ page }) => {
  const expiresAt = new Date(Date.now() + 15 * 60_000).toISOString();
  let reconciled = false;
  let setupReads = 0;
  await page.route("**/api/v1/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (path === "/api/v1/administration/context") {
      await route.fulfill({ json: administrationContext() });
      return;
    }
    if (path === `/api/v1/organizations/${organizationId}/facilities`) {
      await route.fulfill({ json: [facility()] });
      return;
    }
    if (path === `/api/v1/organizations/${organizationId}/facilities/${facilityId}/setup`) {
      setupReads += 1;
      await route.fulfill({
        json: {
          cameras: [],
          installations: reconciled ? [] : [{
            agent_installation_id: installationId,
            pairing_state: "PAIRING_PENDING",
            site_agent_id: siteAgentId,
          }],
          pairing_challenges: [{
            agent_installation_id: reconciled ? null : installationId,
            confirmation_expires_at: reconciled ? null : expiresAt,
            expires_at: expiresAt,
            site_agent_id: siteAgentId,
            status: reconciled ? "EXPIRED" : "PENDING",
          }],
          site_agents: [{ display_name: "Synthetic edge", site_agent_id: siteAgentId }],
        },
      });
      return;
    }
    if (
      request.method() === "POST"
      && path === `/api/v1/organizations/${organizationId}/facilities/${facilityId}/agent-installations/${installationId}/confirm`
    ) {
      reconciled = true;
      await route.fulfill({ status: 422, json: { detail: "The pairing operation could not be completed." } });
      return;
    }
    await route.fulfill({ json: [] });
  });
  page.on("dialog", (dialog) => void dialog.accept());

  await mockCognitoAndSignIn(page);
  await expect(page.getByRole("button", { name: "Confirm installation" })).toBeVisible();
  await page.getByRole("button", { name: "Confirm installation" }).click();

  await expect(page.getByText("EXPIRED", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Confirm installation" })).toHaveCount(0);
  expect(setupReads).toBeGreaterThan(1);
});

test("a pending setup operation reaches its terminal result without manual refresh", async ({ page }) => {
  const requestedAt = new Date().toISOString();
  const request = {
    credential: { credential_id: credentialId, credential_version: 1 },
    expires_at: new Date(Date.now() + 10 * 60_000).toISOString(),
    operation_id: sourceOperationId,
    request_kind: "source_test",
    requested_at: requestedAt,
    scope: {
      agent_installation_id: installationId,
      camera_id: cameraId,
      facility_id: facilityId,
      organization_id: organizationId,
      site_agent_id: siteAgentId,
    },
  };
  let operationReads = 0;
  await page.route("**/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/v1/administration/context") {
      await route.fulfill({ json: administrationContext() });
      return;
    }
    if (path === `/api/v1/organizations/${organizationId}/facilities`) {
      await route.fulfill({ json: [facility()] });
      return;
    }
    if (path === `/api/v1/organizations/${organizationId}/facilities/${facilityId}/setup`) {
      await route.fulfill({ json: pairedSetup() });
      return;
    }
    if (path.endsWith(`/${installationId}/configuration`)) {
      await route.fulfill({
        json: {
          acknowledgement_received_at: null,
          agent_installation_id: installationId,
          application_status: null,
          bundles: [],
          delivery_status: null,
          latest_stale_acknowledgement_received_at: null,
          selected_bundle_id: null,
          site_agent_id: siteAgentId,
          stale_acknowledgement_count: 0,
        },
      });
      return;
    }
    if (path.endsWith(`/${installationId}/cameras/${cameraId}/setup-operations`)) {
      await route.fulfill({
        json: [{ completed_at: null, request, result: null, status: "PENDING" }],
      });
      return;
    }
    if (path.endsWith(`/${installationId}/cameras/${cameraId}/setup-operations/${sourceOperationId}`)) {
      operationReads += 1;
      await route.fulfill({
        json: {
          completed_at: new Date().toISOString(),
          request,
          result: {
            diagnostics: [],
            error: null,
            facts: {
              codec: "H264",
              frame_space: { height: 1280, width: 720 },
              sampled_cadence_milliseconds: 33,
              sampled_frame_count: 12,
            },
            fresh_until: new Date(Date.now() + 5 * 60_000).toISOString(),
            observed_at: new Date().toISOString(),
            operation_id: sourceOperationId,
            request_kind: "source_test",
            scope: request.scope,
            terminal_state: "SUCCEEDED",
          },
          status: "SUCCEEDED",
        },
      });
      return;
    }
    await route.fulfill({ json: [] });
  });

  await mockCognitoAndSignIn(page);
  await expect(page.getByText("Source test · Pending edge result")).toBeVisible();
  await expect(page.getByText("Source test · Source test succeeded")).toBeVisible();
  expect(operationReads).toBeGreaterThan(0);
});

test("a non-live configuration acknowledgement updates without manual refresh", async ({ page }) => {
  let configurationReads = 0;
  await page.route("**/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/v1/administration/context") {
      await route.fulfill({ json: administrationContext() });
      return;
    }
    if (path === `/api/v1/organizations/${organizationId}/facilities`) {
      await route.fulfill({ json: [facility()] });
      return;
    }
    if (path === `/api/v1/organizations/${organizationId}/facilities/${facilityId}/setup`) {
      await route.fulfill({ json: pairedSetup() });
      return;
    }
    if (path.endsWith(`/${installationId}/configuration`)) {
      configurationReads += 1;
      await route.fulfill({
        json: {
          acknowledgement_received_at: configurationReads > 1 ? new Date().toISOString() : null,
          agent_installation_id: installationId,
          application_status: configurationReads > 1 ? "APPLIED" : null,
          bundles: [],
          delivery_status: configurationReads > 1 ? "DELIVERED" : "AVAILABLE_TO_AGENT",
          latest_stale_acknowledgement_received_at: null,
          selected_bundle_id: `cfg_${"8".repeat(32)}`,
          site_agent_id: siteAgentId,
          stale_acknowledgement_count: 0,
        },
      });
      return;
    }
    await route.fulfill({ json: [] });
  });

  await mockCognitoAndSignIn(page);
  await expect(page.getByText(/acknowledgement: pending/)).toBeVisible();
  await expect(page.getByText(/acknowledgement: APPLIED/)).toBeVisible();
  expect(configurationReads).toBeGreaterThan(1);
});

test("live state and review totals update while SHADOW monitoring is active", async ({ page }) => {
  let operationReads = 0;
  await page.route("**/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/v1/administration/context") {
      await route.fulfill({ json: administrationContext() });
      return;
    }
    if (path === `/api/v1/organizations/${organizationId}/facilities`) {
      await route.fulfill({ json: [facility()] });
      return;
    }
    if (path === `/api/v1/organizations/${organizationId}/facilities/${facilityId}/setup`) {
      await route.fulfill({ json: pairedSetup() });
      return;
    }
    if (path.endsWith(`/${installationId}/configuration`)) {
      await route.fulfill({
        json: {
          acknowledgement_received_at: null,
          agent_installation_id: installationId,
          application_status: null,
          bundles: [],
          delivery_status: null,
          latest_stale_acknowledgement_received_at: null,
          selected_bundle_id: null,
          site_agent_id: siteAgentId,
          stale_acknowledgement_count: 0,
        },
      });
      return;
    }
    if (path.endsWith(`/${installationId}/live-shadow/configurations`)) {
      await route.fulfill({ json: [liveShadowConfiguration("SHADOW")] });
      return;
    }
    if (path.endsWith(`/${installationId}/cameras/${cameraId}/operation`)) {
      operationReads += 1;
      const monitoring = operationReads > 1;
      await route.fulfill({
        json: {
          clock_safety: "TRUSTED",
          error_code: null,
          freshness: "CURRENT",
          location_profile: {
            camera_id: cameraId,
            content_hash: "7".repeat(64),
            frame_space: { height: 720, width: 1280 },
            location_profile_id: "synthetic-profile",
            version: 1,
          },
          observation: {
            acknowledged_state: "SHADOW",
            configuration_bundle_id: `cfg_${"4".repeat(32)}`,
            configuration_content_digest: "6".repeat(64),
            error: null,
            observed_at: new Date().toISOString(),
            observed_state: monitoring ? "MONITORING" : "SHADOW_STARTING",
            requested_state: "SHADOW",
            scope: {
              agent_installation_id: installationId,
              camera_id: cameraId,
              facility_id: facilityId,
              organization_id: organizationId,
              site_agent_id: siteAgentId,
            },
            stream_session_id: monitoring ? `stream_${"9".repeat(32)}` : null,
          },
          open_gap: null,
          received_at: new Date().toISOString(),
        },
      });
      return;
    }
    if (path.endsWith(`/${cameraId}/live-review-report`)) {
      const candidateCount = operationReads > 1 ? 1 : 0;
      await route.fulfill({
        json: {
          awaiting_evidence_count: 0,
          camera_id: cameraId,
          candidate_count: candidateCount,
          coverage_gaps: [],
          failed_evidence_count: 0,
          failed_evidence_reasons: [],
          interpretation: "Synthetic report without a performance claim.",
          procedure_id: "w-saf-004-shadow",
          reviewed_count: 0,
          unreviewed_count: candidateCount,
          verified_evidence_count: candidateCount,
        },
      });
      return;
    }
    await route.fulfill({ json: [] });
  });

  await mockCognitoAndSignIn(page);
  await expect(page.getByText("The requested state is not yet an acknowledged monitoring state.")).toBeVisible();
  await expect(page.getByText("Monitoring is acknowledged by the edge.")).toBeVisible();
  await expect(page.getByText("Review denominator: 1 candidate(s) · 0 reviewed · 1 unreviewed.")).toBeVisible();
  expect(operationReads).toBeGreaterThan(1);
});

test("a paired installation can be revoked before it reports platform health", async ({ page }) => {
  let pairingState = "PAIRED";
  let revokeRequests = 0;
  let rejectedPostRevokeRequests = 0;
  await page.route("**/api/v1/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (path === "/api/v1/administration/context") {
      await route.fulfill({ json: administrationContext() });
      return;
    }
    if (path === `/api/v1/organizations/${organizationId}/facilities`) {
      await route.fulfill({ json: [facility()] });
      return;
    }
    if (path === `/api/v1/organizations/${organizationId}/facilities/${facilityId}/setup`) {
      await route.fulfill({
        json: {
          cameras: [],
          installations: [{
            agent_installation_id: installationId,
            pairing_state: pairingState,
            site_agent_id: siteAgentId,
          }],
          pairing_challenges: [],
          site_agents: [],
        },
      });
      return;
    }
    if (
      request.method() === "DELETE"
      && path === `/api/v1/organizations/${organizationId}/facilities/${facilityId}/agent-installations/${installationId}`
    ) {
      revokeRequests += 1;
      pairingState = "REVOKED";
      await route.fulfill({ json: { complete: true, operation_id: `op_${"9".repeat(32)}` } });
      return;
    }
    if (pairingState === "REVOKED" && path.includes(installationId)) {
      rejectedPostRevokeRequests += 1;
      await route.fulfill({ status: 422, json: { detail: "revoked installation" } });
      return;
    }
    if (path.endsWith(`/${installationId}/configuration`)) {
      await route.fulfill({
        json: {
          acknowledgement_received_at: null,
          agent_installation_id: installationId,
          application_status: null,
          bundles: [],
          delivery_status: null,
          latest_stale_acknowledgement_received_at: null,
          selected_bundle_id: null,
          site_agent_id: siteAgentId,
          stale_acknowledgement_count: 0,
        },
      });
      return;
    }
    await route.fulfill({ json: [] });
  });
  page.on("dialog", (dialog) => void dialog.accept());

  await mockCognitoAndSignIn(page);
  await expect(page.getByText("No agent health observations are available.")).toBeVisible();
  await page.getByRole("button", { name: "Revoke installation" }).click();

  await expect(page.getByText("REVOKED", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Revoke installation" })).toHaveCount(0);
  expect(revokeRequests).toBe(1);
  expect(rejectedPostRevokeRequests).toBe(0);
});

test("an installation requiring credential rotation remains visible and revocable without operational reads", async ({ page }) => {
  let operationalRequests = 0;
  await page.route("**/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/v1/administration/context") {
      await route.fulfill({ json: administrationContext() });
      return;
    }
    if (path === `/api/v1/organizations/${organizationId}/facilities`) {
      await route.fulfill({ json: [facility()] });
      return;
    }
    if (path === `/api/v1/organizations/${organizationId}/facilities/${facilityId}/setup`) {
      await route.fulfill({
        json: {
          cameras: [],
          installations: [{
            agent_installation_id: installationId,
            pairing_state: "ROTATION_REQUIRED",
            site_agent_id: siteAgentId,
          }],
          pairing_challenges: [],
          site_agents: [],
        },
      });
      return;
    }
    if (path.includes(installationId)) {
      operationalRequests += 1;
      await route.fulfill({ status: 422, json: { detail: "installation is not paired" } });
      return;
    }
    await route.fulfill({ json: [] });
  });

  await mockCognitoAndSignIn(page);

  await expect(page.getByText("ROTATION_REQUIRED", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Revoke installation" })).toBeVisible();
  await expect(page.getByText("Some administration data is temporarily unavailable.")).toHaveCount(0);
  expect(operationalRequests).toBe(0);
});

test("RTSP credentials are composed once, accepted, and then cleared from the form", async ({ page }) => {
  let writtenCredential: Record<string, unknown> | undefined;
  const metadata = {
    camera_id: cameraId,
    credential_id: credentialId,
    credential_version: 1,
    rotated_at: "2026-08-26T16:00:00Z",
    scope: { facility_id: facilityId, organization_id: organizationId },
    username_hint: "camera user",
  };
  await page.route("**/api/v1/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (path === "/api/v1/administration/context") {
      await route.fulfill({ json: administrationContext() });
      return;
    }
    if (path === `/api/v1/organizations/${organizationId}/facilities`) {
      await route.fulfill({ json: [facility()] });
      return;
    }
    if (path === `/api/v1/organizations/${organizationId}/facilities/${facilityId}/setup`) {
      await route.fulfill({
        json: {
          cameras: [{
            camera_id: cameraId,
            credential: writtenCredential === undefined ? null : metadata,
            display_name: "Phone camera",
            frame_height: null,
            frame_width: null,
            status: "REGISTERED",
            time_zone: "America/Toronto",
          }],
          installations: [],
          pairing_challenges: [],
          site_agents: [],
        },
      });
      return;
    }
    if (path === `/api/v1/facilities/${facilityId}/cameras/${cameraId}/credential`) {
      writtenCredential = request.postDataJSON() as Record<string, unknown>;
      await route.fulfill({ json: metadata });
      return;
    }
    await route.fulfill({ json: [] });
  });

  await mockCognitoAndSignIn(page);
  await page.getByLabel("RTSP address").fill(["rtsp:", "", `${syntheticPrivateCameraHost}:8554`, "live"].join("/"));
  await page.getByLabel("RTSP username").fill("camera user");
  await page.getByLabel("RTSP password", { exact: true }).fill("pa:ss@ word");
  await page.getByRole("button", { name: "Save credential" }).click();

  await expect(page.getByText("Credential version 1, user hint camera user")).toBeVisible();
  await expect(page.getByLabel("RTSP address")).toHaveValue("");
  await expect(page.getByLabel("RTSP username")).toHaveValue("");
  await expect(page.getByLabel("RTSP password", { exact: true })).toHaveValue("");
  expect(writtenCredential?.username_hint).toBe("camera user");
  const uri = new URL(String(writtenCredential?.rtsp_uri));
  expect(uri.protocol).toBe("rtsp:");
  expect(uri.hostname).toBe(syntheticPrivateCameraHost);
  expect(uri.port).toBe("8554");
  expect(decodeURIComponent(uri.username)).toBe("camera user");
  expect(decodeURIComponent(uri.password)).toBe("pa:ss@ word");
});

test("an expired operational refresh clears sensitive drafts and visibly returns to sign-in", async ({ page }) => {
  const pageErrors: Error[] = [];
  page.on("pageerror", (error) => pageErrors.push(error));
  let sessionExpired = false;
  await page.route("**/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (
      sessionExpired
      && path.endsWith(`/${installationId}/cameras/${cameraId}/operation`)
    ) {
      await route.fulfill({ status: 401, json: { detail: "Unauthorized" } });
      return;
    }
    if (path === "/api/v1/administration/context") {
      await route.fulfill({ json: administrationContext() });
      return;
    }
    if (path === `/api/v1/organizations/${organizationId}/facilities`) {
      await route.fulfill({ json: [facility()] });
      return;
    }
    if (path === `/api/v1/organizations/${organizationId}/facilities/${facilityId}/setup`) {
      await route.fulfill({ json: pairedSetup() });
      return;
    }
    if (path.endsWith(`/${installationId}/configuration`)) {
      await route.fulfill({
        json: {
          acknowledgement_received_at: null,
          agent_installation_id: installationId,
          application_status: null,
          bundles: [],
          delivery_status: null,
          latest_stale_acknowledgement_received_at: null,
          selected_bundle_id: null,
          site_agent_id: siteAgentId,
          stale_acknowledgement_count: 0,
        },
      });
      return;
    }
    if (path.endsWith(`/${installationId}/live-shadow/configurations`)) {
      await route.fulfill({ json: [liveShadowConfiguration()] });
      return;
    }
    if (path.endsWith(`/${installationId}/cameras/${cameraId}/operation`)) {
      await route.fulfill({ status: 404, json: { detail: "No operation" } });
      return;
    }
    if (path.endsWith(`/${cameraId}/live-review-report`)) {
      await route.fulfill({
        json: {
          awaiting_evidence_count: 0,
          camera_id: cameraId,
          candidate_count: 0,
          coverage_gaps: [],
          failed_evidence_count: 2,
          failed_evidence_reasons: [{
            count: 2,
            failure_code: "ENCODER_FAILED",
            internal_diagnostic: "synthetic detail must never be rendered",
          }],
          interpretation: "Synthetic report without a performance claim.",
          procedure_id: "w-saf-004-shadow",
          reviewed_count: 0,
          unreviewed_count: 0,
          verified_evidence_count: 0,
        },
      });
      return;
    }
    await route.fulfill({ json: [] });
  });

  await mockCognitoAndSignIn(page);
  await expect(page.getByText("ENCODER_FAILED · 2 candidates")).toBeVisible();
  await expect(page.getByText("synthetic detail must never be rendered")).toHaveCount(0);
  await page.getByLabel("RTSP address").fill(["rtsp:", "", `${syntheticPrivateCameraHost}:8554`, "live"].join("/"));
  await page.getByLabel("RTSP username").fill("synthetic user");
  await page.getByLabel("RTSP password", { exact: true }).fill("Synthetic-secret-1!");
  const pausedButton = page.getByRole("button", { name: "Request PAUSED state" });
  await expect(pausedButton).toBeDisabled();
  expect(await pausedButton.evaluate((element) => getComputedStyle(element).cursor)).toBe("not-allowed");

  sessionExpired = true;
  await page.getByRole("button", { name: "Refresh operation and coverage" }).click();

  await expect(page.getByRole("heading", { name: "Administration sign in" })).toBeVisible();
  await expect(page.getByText("Your session has expired. Sign in again to continue.")).toBeVisible();
  await expect(page.getByLabel("RTSP password", { exact: true })).toHaveCount(0);
  expect(pageErrors).toEqual([]);
});

test("authenticated setup history supports safe, guided zone drawing", async ({ page }) => {
  const scope = {
    agent_installation_id: installationId,
    camera_id: cameraId,
    facility_id: facilityId,
    organization_id: organizationId,
    site_agent_id: siteAgentId,
  };
  const credential = { credential_id: credentialId, credential_version: 1 };
  const requestedAt = "2026-08-26T16:00:00Z";
  const source = {
    completed_at: "2026-08-26T16:00:10Z",
    request: {
      credential,
      expires_at: "2026-08-26T16:10:00Z",
      operation_id: sourceOperationId,
      request_kind: "source_test",
      requested_at: requestedAt,
      scope,
    },
    result: {
      diagnostics: [],
      error: null,
      facts: {
        codec: "H264",
        frame_space: { height: 720, width: 1280 },
        sampled_cadence_milliseconds: 33,
        sampled_frame_count: 12,
      },
      fresh_until: "2026-08-26T16:05:10Z",
      observed_at: "2026-08-26T16:00:10Z",
      operation_id: sourceOperationId,
      request_kind: "source_test",
      scope,
      terminal_state: "SUCCEEDED",
    },
    status: "SUCCEEDED",
  };
  const snapshot = {
    completed_at: "2026-08-26T16:00:20Z",
    request: {
      credential,
      expected_frame_space: { height: 720, width: 1280 },
      expires_at: "2026-08-26T16:10:15Z",
      operation_id: snapshotOperationId,
      request_kind: "setup_snapshot",
      requested_at: "2026-08-26T16:00:15Z",
      scope,
      successful_source_test_operation_id: sourceOperationId,
    },
    result: {
      diagnostics: [],
      error: null,
      evidence_id: `evd_${"3".repeat(32)}`,
      fresh_until: "2026-08-26T16:05:20Z",
      observed_at: "2026-08-26T16:00:20Z",
      operation_id: snapshotOperationId,
      request_kind: "setup_snapshot",
      scope,
      terminal_state: "SUCCEEDED",
    },
    status: "SUCCEEDED",
  };
  let historyReads = 0;
  await page.route("**/test-snapshot.svg", async (route) => {
    await route.fulfill({
      body: '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720"><rect width="1280" height="720" fill="#d8e5e9"/></svg>',
      contentType: "image/svg+xml",
    });
  });
  await page.route("**/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/v1/administration/context") {
      await route.fulfill({ json: administrationContext() });
      return;
    }
    if (path === `/api/v1/organizations/${organizationId}/facilities`) {
      await route.fulfill({ json: [facility()] });
      return;
    }
    if (path === `/api/v1/organizations/${organizationId}/facilities/${facilityId}/setup`) {
      await route.fulfill({
        json: {
          cameras: [{
            camera_id: cameraId,
            credential: null,
            display_name: "Phone camera",
            frame_height: null,
            frame_width: null,
            status: "REGISTERED",
            time_zone: "America/Toronto",
          }],
          installations: [{
            agent_installation_id: installationId,
            pairing_state: "PAIRED",
            site_agent_id: siteAgentId,
          }],
          pairing_challenges: [],
          site_agents: [],
        },
      });
      return;
    }
    if (path.endsWith(`/${installationId}/cameras/${cameraId}/setup-operations`)) {
      historyReads += 1;
      await route.fulfill({ json: [snapshot, source] });
      return;
    }
    if (path.endsWith(`/${snapshotOperationId}/snapshot-playback-grant`)) {
      await route.fulfill({
        json: {
          expires_at: new Date(Date.now() + 300_000).toISOString(),
          required_headers: {},
          url: "http://127.0.0.1:4173/test-snapshot.svg",
        },
      });
      return;
    }
    if (path.endsWith(`/${installationId}/configuration`)) {
      await route.fulfill({
        json: {
          acknowledgement_received_at: null,
          agent_installation_id: installationId,
          application_status: null,
          bundles: [],
          delivery_status: null,
          latest_stale_acknowledgement_received_at: null,
          selected_bundle_id: null,
          site_agent_id: siteAgentId,
          stale_acknowledgement_count: 0,
        },
      });
      return;
    }
    await route.fulfill({ json: [] });
  });

  await mockCognitoAndSignIn(page);

  await expect(page.getByText("Source test · Source test succeeded")).toBeVisible();
  await expect(page.getByText("The snapshot window expired. Request a new bounded source test.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Request one setup snapshot" })).toHaveCount(0);
  await expect(page.getByText("Setup snapshot · Verified setup snapshot")).toBeVisible();
  await expect(page.getByRole("heading", { name: `Verified snapshot ${snapshotOperationId}` })).toBeVisible();
  expect(historyReads).toBe(1);

  const profilePanel = page.locator("section.panel").filter({
    has: page.getByRole("heading", { name: "Zone profiles and W-SAF-004 confirmation" }),
  });
  await profilePanel.getByRole("button", { name: "View verified setup snapshot" }).click();
  await profilePanel.getByRole("button", { name: "Create named-zone profile" }).click();

  const drawing = profilePanel.getByRole("img", { name: "Verified setup snapshot zone drawing" });
  await expect(drawing).toHaveAttribute("aria-busy", "false");
  let bounds = await drawing.boundingBox();
  expect(bounds).not.toBeNull();
  if (bounds === null) return;
  const drawingSize = { height: bounds.height, width: bounds.width };
  const position = (x: number, y: number) => ({ x: drawingSize.width * x, y: drawingSize.height * y });

  await drawing.click({ position: position(0.2, 0.2) });
  bounds = await drawing.boundingBox();
  expect(bounds).not.toBeNull();
  if (bounds === null) return;
  await page.mouse.move(bounds.x + bounds.width * 0.5, bounds.y + bounds.height * 0.2);
  await expect(drawing.locator(".zone-preview-line")).toHaveCount(1);
  await drawing.click({ position: position(0.8, 0.2) });
  await drawing.click({ position: position(0.8, 0.8) });
  await drawing.click({ position: position(0.2, 0.8) });
  await expect(drawing.locator('circle[aria-label="Zone 1, point 4"]')).toBeVisible();

  const zoneEditor = profilePanel.getByRole("group", { name: "Zone 1" });
  await zoneEditor.getByRole("button", { name: "Finish zone" }).click();
  await expect(zoneEditor.getByText("Boundary: Finished")).toBeVisible();

  const fourthPoint = drawing.locator('circle[aria-label="Zone 1, point 4"]');
  await fourthPoint.scrollIntoViewIfNeeded();
  bounds = await drawing.boundingBox();
  expect(bounds).not.toBeNull();
  if (bounds === null) return;
  const originalX = await fourthPoint.getAttribute("cx");
  const pointBounds = await fourthPoint.boundingBox();
  expect(pointBounds).not.toBeNull();
  if (pointBounds !== null) {
    await page.mouse.move(pointBounds.x + pointBounds.width / 2, pointBounds.y + pointBounds.height / 2);
    await page.mouse.down();
    await page.mouse.move(bounds.x + bounds.width * 0.25, bounds.y + bounds.height * 0.75, { steps: 5 });
    await page.mouse.up();
  }
  await expect.poll(() => fourthPoint.getAttribute("cx")).not.toBe(originalX);

  await zoneEditor.getByRole("button", { name: "Undo last point" }).click();
  await expect(zoneEditor.getByText("Boundary: Open · 3 points")).toBeVisible();
  await zoneEditor.getByRole("button", { name: "Clear zone" }).click();
  await expect(zoneEditor.getByText("Boundary: Open · 0 points")).toBeVisible();

  await drawing.click({ position: position(0.2, 0.2) });
  await drawing.click({ position: position(0.8, 0.8) });
  await drawing.click({ position: position(0.8, 0.2) });
  bounds = await drawing.boundingBox();
  expect(bounds).not.toBeNull();
  if (bounds === null) return;
  await page.mouse.move(bounds.x + bounds.width * 0.2, bounds.y + bounds.height * 0.8);
  await expect(drawing.locator(".zone-preview-line.invalid")).toHaveCount(1);
  await drawing.click({ position: position(0.2, 0.8) });
  await expect(drawing.locator('circle[aria-label="Zone 1, point 4"]')).toHaveCount(0);
  await expect(profilePanel.getByText("That change would make zone lines cross.")).toBeVisible();
});
