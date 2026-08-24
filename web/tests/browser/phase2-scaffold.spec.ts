import { expect, test } from "@playwright/test";

test("P2 signed-out shell does not expose an evidence-video surface", async ({ page }) => {
  await page.goto("/");

  await expect(page.locator("video")).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Administration sign in" })).toBeVisible();
});
