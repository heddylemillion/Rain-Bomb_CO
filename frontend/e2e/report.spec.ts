import { expect, test } from "@playwright/test";

import { th } from "./helpers";

test("shows success after the backend accepts a report", async ({ page }) => {
  let submissions = 0;
  await page.route("**/api/v1/reports", async (route) => {
    submissions += 1;
    await route.fulfill({
      json: {
        id: 1,
        area_id: 990102,
        alert_id: null,
        flooded: true,
        depth_cm: 22,
        photo_url: null,
        lat: 13.561,
        lon: 100.673,
        created_at: "2026-12-19T10:45:00Z",
        verified: false,
      },
    });
  });

  await page.goto("/report");
  await page.locator('select[name="area_id"]').selectOption("990102");
  await page.locator('input[name="flooded"][value="true"]').check();
  await page.getByRole("button", { name: th.report.submit }).click();

  await expect(page.getByRole("status")).toHaveText(th.report.success);
  expect(submissions).toBe(1);
});
