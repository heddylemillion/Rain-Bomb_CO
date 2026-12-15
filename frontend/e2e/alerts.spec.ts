import { expect, type Page, test } from "@playwright/test";

import { VIBRATION } from "../lib/sound";
import { ACTIVE_ALERTS, ADVANCE_ALERT, URGENT_ALERT } from "./fixtures.mjs";
import { centre, expectClearlyVisible, expectNoSmallTapTargets, th, UNFILLED } from "./helpers";
import {
  audioLog,
  deviceRemembers,
  pushArrives,
  recordRequests,
  showAlerts,
  stubAudio,
  stubVibrate,
  vibrations,
} from "./pwa-helpers";

/**
 * Alerts in force (components/AlertBanner.tsx, components/AlertList.tsx), served by the mock
 * API from e2e/fixtures.mts: urgent 990101 (simulated) and advance 990102 (simulated, stale).
 * Sound and vibration are stubbed (e2e/pwa-helpers.ts).
 */

/** The same advance alert raised from real data: it must carry no "simulated" label. */
async function serveRealDataAlert(page: Page) {
  await page.route("**/api/v1/alerts/active", (route) =>
    route.fulfill({
      json: {
        ...ACTIVE_ALERTS,
        computed_at: ADVANCE_ALERT.computed_at,
        is_simulated: false,
        items: [{ ...ADVANCE_ALERT, is_simulated: false, is_stale: false }],
      },
    }),
  );
}

const ACKS_KEY = "rainburst.acked-alerts.v1";
const FOLLOWED_KEY = "rainburst.followed-areas.v1";

const overlay = (page: Page) => page.getByTestId("alert-banner");
const advanceCard = (page: Page, name: string) => page.getByTestId("advance-alert").filter({ hasText: name });

test.beforeEach(async ({ page }) => {
  await stubAudio(page);
  await stubVibrate(page);
});

test.describe("urgent alert", () => {
  test.beforeEach(async ({ page }) => {
    await showAlerts(page);
  });

  test("covers the whole screen in red, above the map, with its labels and update time", async ({ page }) => {
    await page.goto("/");
    const banner = overlay(page);
    await expect(banner).toHaveAttribute("data-alert-id", String(URGENT_ALERT.id));
    const title = banner.getByTestId("alert-banner-title");
    await expect(title).toHaveText(th.banner.title.replace("{name}", URGENT_ALERT.name_th));
    await expectClearlyVisible(title);
    await expectClearlyVisible(banner.getByTestId("alert-banner-label"));
    await expect(banner.getByTestId("alert-banner-label")).toContainText(th.banner.urgentLabel);
    await expectClearlyVisible(banner.getByTestId("simulated-badge"));
    await expect(banner.getByTestId("alert-updated-at")).toContainText("17:02");
    await expect(banner.getByTestId("alert-banner-message")).toHaveText(URGENT_ALERT.message_th);
    await expect(banner.getByTestId("alert-actions").locator("li")).toHaveCount(URGENT_ALERT.actions_th.length);
    await expect(banner).toContainText(th.common.officialNotice);
    await expect(banner).not.toContainText(UNFILLED);

    // Edge to edge, red, and on top of everything (the page behind cannot be tapped).
    const box = (await banner.boundingBox())!;
    const viewport = page.viewportSize()!;
    expect(box.x).toBe(0);
    expect(box.y).toBe(0);
    expect(box.width).toBeGreaterThanOrEqual(viewport.width - 1);
    expect(box.height).toBeGreaterThanOrEqual(viewport.height - 1);
    const [red, green, blue] = await banner.evaluate((element) => {
      // Any CSS colour (Tailwind 4 uses oklch) to sRGB, through a canvas.
      const context = document.createElement("canvas").getContext("2d")!;
      context.fillStyle = getComputedStyle(element).backgroundColor;
      context.fillRect(0, 0, 1, 1);
      return [...context.getImageData(0, 0, 1, 1).data];
    });
    expect(red).toBeGreaterThan(120);
    expect(Math.max(green, blue)).toBeLessThan(60);
    expect(await banner.evaluate((element) => element.matches(":modal"))).toBe(true);

    // The acknowledge button is large and clear.
    await expectClearlyVisible(banner.getByTestId("alert-ack"), { scroll: true });
    await expect(banner.getByTestId("alert-ack")).toHaveText(th.banner.ack);
    await expectNoSmallTapTargets(page, '[data-testid="alert-banner"] button, [data-testid="alert-banner"] a');
  });

  test("vibrates where the phone can", async ({ page }) => {
    await page.goto("/");
    await expect(overlay(page)).toBeVisible();
    await expect.poll(() => vibrations(page)).toContainEqual([...VIBRATION.high]);
  });

  test("asks for a tap to sound the siren when autoplay is blocked, then sounds it", async ({ page }) => {
    await page.goto("/");
    const sound = overlay(page).getByTestId("alert-sound");
    // Nobody has tapped yet: the browser keeps audio off.
    await expect(sound).toHaveAttribute("data-sound", "blocked");
    await expect(overlay(page).getByTestId("alert-sound-blocked")).toHaveText(th.banner.soundBlocked);
    await expect(sound).toHaveText(th.banner.soundOn);
    await expectClearlyVisible(sound, { scroll: true });

    await sound.click();
    await expect(sound).toHaveAttribute("data-sound", "playing");
    expect(await audioLog(page)).toMatchObject({ contexts: 1, running: true });
    expect((await audioLog(page)).started).toBeGreaterThan(0);

    // It can be muted without acknowledging; the alert stays.
    await expect(sound).toHaveText(th.banner.soundOff);
    await sound.click();
    await expect(sound).toHaveAttribute("data-sound", "idle");
    expect((await audioLog(page)).stopped).toBeGreaterThan(0);
    await expect(overlay(page)).toBeVisible();
  });

  test("acknowledging hides it, stops the siren and tells the server; it stays acknowledged", async ({ page }) => {
    const acks = await recordRequests(page, "**/api/v1/alerts/*/ack");
    await page.goto("/");
    await overlay(page).getByTestId("alert-sound").click();
    await expect(overlay(page).getByTestId("alert-sound")).toHaveAttribute("data-sound", "playing");

    await overlay(page).getByTestId("alert-ack").click();
    await expect(overlay(page)).toHaveCount(0);
    await expect.poll(async () => (await audioLog(page)).stopped).toBeGreaterThan(0);
    // No push subscription on this device: the acknowledgement is kept on the device.
    await expect.poll(() => acks).toEqual([{ method: "POST", path: `/api/v1/alerts/${URGENT_ALERT.id}/ack`, body: {} }]);

    await page.reload();
    await expect(advanceCard(page, ADVANCE_ALERT.name_th)).toBeVisible();
    await expect(overlay(page)).toHaveCount(0);
  });

  test("appears at once when the service worker reports a push", async ({ page }) => {
    // Nothing in force until the push; then the list has the alert.
    let pushed = false;
    let served = 0;
    await page.route("**/api/v1/alerts/active", async (route) => {
      served += 1;
      if (pushed) await route.fallback();
      else
        await route.fulfill({
          json: { ...ACTIVE_ALERTS, computed_at: ACTIVE_ALERTS.checked_at, is_simulated: false, items: [] },
        });
    });
    await page.goto("/");
    await expect.poll(() => served).toBeGreaterThan(0);
    await expect(page.getByTestId("risk-card").first()).toBeVisible();
    await expect(overlay(page)).toHaveCount(0);
    pushed = true;
    await pushArrives(page, { type: "alert", alert_id: URGENT_ALERT.id, tier: "high", url: "/alerts?alert=12" });
    // Long before the 30 s poll.
    await expect(overlay(page)).toBeVisible({ timeout: 5_000 });
  });

  test("is not shown for a tambon this device does not follow", async ({ page }) => {
    await deviceRemembers(page, { [FOLLOWED_KEY]: [ADVANCE_ALERT.area_id] });
    await page.goto("/");
    await expect(advanceCard(page, ADVANCE_ALERT.name_th)).toBeVisible();
    await expect(overlay(page)).toHaveCount(0);
    // It is still listed on /alerts, which shows every tambon.
    await page.getByRole("link", { name: th.nav.alerts }).click();
    await expect(page.getByTestId("alert-card")).toHaveCount(2);
  });
});

test.describe("advance alert", () => {
  test.beforeEach(async ({ page }) => {
    await showAlerts(page);
    // The urgent one was acknowledged on an earlier visit.
    await deviceRemembers(page, { [ACKS_KEY]: [{ id: URGENT_ALERT.id, synced: true }] });
  });

  test("is a yellow card with the checklist that does not block the page", async ({ page }) => {
    await page.goto("/");
    const card = advanceCard(page, ADVANCE_ALERT.name_th);
    await centre(card);
    await expectClearlyVisible(card.getByRole("heading", { level: 2 }));
    await expect(card.getByRole("heading", { level: 2 })).toHaveText(
      th.banner.advanceTitle.replace("{name}", ADVANCE_ALERT.name_th),
    );
    await expect(card.getByTestId("tier-badge")).toHaveText(th.tier.medium.label);
    await expectClearlyVisible(card.getByTestId("simulated-badge"), { scroll: true });
    await expectClearlyVisible(card.getByTestId("stale-badge"), { scroll: true });
    await expect(card.getByTestId("alert-updated-at")).toContainText("15:20");
    await expect(card.getByTestId("alert-actions")).toContainText(th.alerts.prepareTitle);
    await expect(card.getByTestId("alert-actions").locator("li")).toHaveCount(ADVANCE_ALERT.actions_th.length);
    await expect(overlay(page)).toHaveCount(0);
    expect((await audioLog(page)).contexts).toBe(0); // no siren for an advance alert

    await expectNoSmallTapTargets(page, '[data-testid="advance-alert"] a, [data-testid="advance-alert"] button');
    // The page underneath still works.
    await page.getByTestId("risk-card").first().click();
    await expect(page).toHaveURL(/\/area\/990101$/);
  });

  test("carries no simulated label when raised from real data", async ({ page }) => {
    await serveRealDataAlert(page);
    await page.goto("/");
    const card = advanceCard(page, ADVANCE_ALERT.name_th);
    await expect(card.getByTestId("alert-updated-at")).toContainText("15:20");
    await expect(card.getByTestId("simulated-badge")).toHaveCount(0);
    await expect(card.getByTestId("stale-badge")).toHaveCount(0);
  });

  test("can be hidden on this device", async ({ page }) => {
    await page.goto("/");
    await advanceCard(page, ADVANCE_ALERT.name_th).getByTestId("advance-hide").click();
    await expect(advanceCard(page, ADVANCE_ALERT.name_th)).toHaveCount(0);
    await page.reload();
    await expect(page.getByTestId("risk-card").first()).toBeVisible();
    await expect(page.getByTestId("advance-alert")).toHaveCount(0);
    // Hidden from the banner only: /alerts still lists it.
    await page.goto("/alerts");
    await expect(page.getByTestId("alert-card").filter({ hasText: ADVANCE_ALERT.name_th })).toBeVisible();
  });
});

test.describe("alerts page", () => {
  test("lists every alert, urgent first, and opens on the one a notification pointed to", async ({ page }) => {
    await showAlerts(page);
    await page.goto("/alerts?alert=12");
    // Here the alerts are handled in the list: no overlay, but the siren control stays.
    await expect(overlay(page)).toHaveCount(0);
    const bar = page.getByTestId("alert-sound-bar");
    await expect(bar).toContainText(th.banner.pendingOnPage.replace("{count}", "1"));
    await expect(bar.getByTestId("alert-sound")).toHaveAttribute("data-sound", "blocked");

    const cards = page.getByTestId("alert-card");
    await expect(cards).toHaveCount(2);
    await expect(cards.nth(0)).toHaveAttribute("data-alert-id", String(URGENT_ALERT.id));
    await expect(cards.nth(1)).toHaveAttribute("data-alert-id", String(ADVANCE_ALERT.id));
    await expect(cards.nth(0)).toHaveAttribute("data-highlighted", "true");
    await expect(cards.nth(0)).toBeInViewport();

    const urgent = cards.nth(0);
    await expect(urgent.getByTestId("tier-badge")).toHaveText(th.tier.high.label);
    await centre(urgent.getByTestId("simulated-badge"));
    await expectClearlyVisible(urgent.getByTestId("simulated-badge"));
    await expect(urgent.getByTestId("alert-updated-at")).toContainText("17:02");
    await expect(urgent.getByTestId("alert-sent-at")).toContainText("17:05");
    await expect(urgent.getByTestId("alert-message")).toHaveText(URGENT_ALERT.message_th);
    await centre(cards.nth(1).getByTestId("stale-badge"));
    await expectClearlyVisible(cards.nth(1).getByTestId("stale-badge"));
    await expect(cards.nth(1)).toContainText(th.alerts.noAckNeeded);
    await expect(page.getByTestId("alerts-checked-at")).toContainText("17:07");
    await expect(page.locator("main")).not.toContainText(UNFILLED);
    await expectNoSmallTapTargets(page);
  });

  test("acknowledges an urgent alert from the list", async ({ page }) => {
    await showAlerts(page);
    const acks = await recordRequests(page, "**/api/v1/alerts/*/ack");
    await page.goto("/alerts");
    const urgent = page.getByTestId("alert-card").first();
    await centre(urgent.getByTestId("alert-card-ack"));
    await expectClearlyVisible(urgent.getByTestId("alert-card-ack"));
    await urgent.getByTestId("alert-card-ack").click();
    await expect(urgent.getByTestId("alert-acked")).toHaveText(th.alerts.acked);
    await expect(page.getByTestId("alert-sound-bar")).toHaveCount(0);
    expect(acks.map((request) => request.path)).toEqual([`/api/v1/alerts/${URGENT_ALERT.id}/ack`]);

    // The other pages agree: no overlay for it any more.
    await page.getByRole("link", { name: th.app.title }).click();
    await expect(page.getByTestId("risk-card").first()).toBeVisible();
    await expect(overlay(page)).toHaveCount(0);
  });

  test("says so when nothing is in force", async ({ page }) => {
    await page.goto("/alerts");
    const empty = page.getByTestId("alerts-empty");
    await expect(empty).toContainText(th.alerts.none);
    await empty.getByRole("link", { name: th.alerts.openOnboarding }).click();
    await expect(page).toHaveURL(/\/onboarding$/);
  });

  test("says so when the alerts cannot be loaded", async ({ page }) => {
    await page.route("**/api/v1/alerts/active", (route) =>
      route.fulfill({ status: 503, json: { detail: "database unavailable" } }),
    );
    await page.goto("/alerts");
    await expect(page.getByTestId("state-unavailable")).toContainText(th.alerts.unavailable);
  });
});
