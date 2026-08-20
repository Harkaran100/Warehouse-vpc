import { expect, test } from "@playwright/test";

test("the static administration shell loads runtime identity configuration without token storage", async ({ page }) => {
  await page.goto("/");

  await expect(page.getByRole("heading", { name: "Administration sign in" })).toBeVisible();
  await expect(page.getByLabel("Email")).toBeVisible();
  await expect(page.getByLabel("Password")).toBeVisible();
  await expect(page.getByRole("button", { name: "Sign in" })).toBeVisible();
  await expect.poll(() => page.evaluate(() => ({
    local: Object.keys(window.localStorage),
    session: Object.keys(window.sessionStorage),
  }))).toEqual({ local: [], session: [] });
});
