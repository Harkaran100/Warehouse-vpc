import { expect, test } from "@playwright/test";

test("P2 scaffold preserves a browser surface without a video element", async ({ page }) => {
  await page.goto("/");

  await expect(page.locator("video")).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Administration sign in" })).toBeVisible();
});
