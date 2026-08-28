import { expect, type Page, test } from "@playwright/test";

const organizationId = `org_${"a".repeat(32)}`;
const facilityId = `fac_${"b".repeat(32)}`;
const cameraId = `cam_${"c".repeat(32)}`;
const credentialId = `cred_${"d".repeat(32)}`;
const installationId = `inst_${"e".repeat(32)}`;
const siteAgentId = `agent_${"f".repeat(32)}`;
const sourceOperationId = `op_${"1".repeat(32)}`;
const snapshotOperationId = `op_${"2".repeat(32)}`;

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

test("a paired installation can be revoked before it reports platform health", async ({ page }) => {
  let pairingState = "PAIRED";
  let revokeRequests = 0;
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
  await page.getByLabel("RTSP address").fill(["rtsp:", "", "10.0.0.70:8554", "live"].join("/"));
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
  expect(uri.hostname).toBe("10.0.0.70");
  expect(uri.port).toBe("8554");
  expect(decodeURIComponent(uri.username)).toBe("camera user");
  expect(decodeURIComponent(uri.password)).toBe("pa:ss@ word");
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
