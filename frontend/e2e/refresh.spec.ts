import { expect, type Page, test } from "@playwright/test";

import { th } from "./helpers";

/**
 * A warning page left open refreshes itself every minute (components/AutoRefresh.tsx). When
 * the phone has lost its connection, that refresh must not replace the page with the
 * browser's offline error page: the last score, its labels and its update time stay on
 * screen, with a notice that they may be out of date. Playwright's clock runs the minute.
 */

async function openArea(page: Page) {
  // Compile the reachability route before the network goes away (the dev server is lazy).
  expect((await page.request.get("/ping")).ok()).toBe(true);
  await page.clock.install();
  await page.goto("/area/990101");
  await expect(page.getByTestId("risk-card").getByTestId("risk-score")).toContainText("100");
  await expect(page.getByTestId("offline-notice")).toHaveCount(0);
}

async function expectLastScoreKept(page: Page) {
  await expect(page).toHaveURL(/\/area\/990101$/);
  const card = page.getByTestId("risk-card");
  await expect(card.getByTestId("risk-score")).toContainText("100");
  await expect(card.getByTestId("updated-at")).toContainText("17:02");
  await expect(card.getByTestId("simulated-badge")).toBeVisible();
}

test.describe("a page left open", () => {
  test("keeps the last score on screen and says so when the phone goes offline", async ({ page, context }) => {
    await openArea(page);
    await context.setOffline(true);
    await page.clock.fastForward("02:00"); // past the one-minute refresh

    const notice = page.getByTestId("offline-notice");
    await expect(notice).toBeVisible();
    await expect(notice).toContainText(th.refresh.offlineTitle);
    await expectLastScoreKept(page);

    await context.setOffline(false); // back online: refreshes at once and drops the notice
    await expect(notice).toHaveCount(0);
    await expectLastScoreKept(page);
  });

  test("does not leave the page when the server cannot be reached", async ({ page }) => {
    await openArea(page);
    // The browser still says it is online (weak signal, captive portal), but nothing gets through.
    await page.route("**/*", (route) => route.abort("connectionfailed"));
    await page.clock.fastForward("02:00");

    await expect(page.getByTestId("offline-notice")).toBeVisible();
    await expectLastScoreKept(page);

    await page.unroute("**/*");
    await page.clock.fastForward("01:05"); // the next refresh gets through
    await expect(page.getByTestId("offline-notice")).toHaveCount(0);
    await expectLastScoreKept(page);
  });
});
