import { expect, type Page, test } from "@playwright/test";

import { HANGING_BASEMAP_STYLE, INVALID_STYLE, MISSING_TILES_STYLE, RISK_LATEST } from "./fixtures.mjs";
import { expectClearlyVisible, expectNoSmallTapTargets, th, UNFILLED } from "./helpers";

/** NEXT_PUBLIC_MAP_STYLE_URL of the e2e server (playwright.config.ts). */
const STYLE_URL = "http://localhost:3101/map-style.json";
const MARKER_COUNT = RISK_LATEST.items.length + RISK_LATEST.areas_without_score.length;

const marker = (page: Page, id: number) => page.locator(`[data-testid="map-marker"][data-area-id="${id}"]`);

test.describe("map page", () => {
  test.beforeEach(async ({ page }) => {
    await page.goto("/");
  });

  test("shows the simulated-data banner on the map, on the first screen", async ({ page }) => {
    const banner = page.getByTestId("simulated-banner");
    // Three of the four tambons are simulated: the banner must not call the real one a test.
    await expect(banner).toHaveText(th.badge.simulatedBannerSome.replace("{count}", "3").replace("{total}", "4"));
    await expectClearlyVisible(banner);
    // Each card that shows a score carries its own badge too.
    await expectClearlyVisible(page.getByTestId("risk-card").first().getByTestId("simulated-badge"), { scroll: true });
  });

  test("labels only the simulated tambons as simulated", async ({ page }) => {
    const real = page.getByTestId("risk-card").filter({ hasText: "ตำบลทดสอบข้อมูลจริง" });
    await expect(real.getByTestId("risk-score")).toContainText("14");
    await expect(real.getByTestId("simulated-badge")).toHaveCount(0);
    await expect(page.getByTestId("risk-card").getByTestId("simulated-badge")).toHaveCount(3);
  });

  test("lists every tambon with tier text and icon, not colour alone", async ({ page }) => {
    const cards = page.getByTestId("risk-card");
    await expect(cards).toHaveCount(4);
    // Most urgent first: high, medium, low, then the tambon without a score.
    await expect(cards.nth(0)).toContainText("ตำบลสมมติหนึ่ง");
    await expect(cards.nth(0).getByTestId("tier-badge")).toHaveText(th.tier.high.label);
    await expect(cards.nth(0).locator('[data-icon="tier-high"]')).toHaveCount(1);
    await expect(cards.nth(1).getByTestId("tier-badge")).toHaveText(th.tier.medium.label);
    await expect(cards.nth(2).getByTestId("tier-badge")).toHaveText(th.tier.low.label);
    await expect(cards.nth(3).getByTestId("tier-badge")).toHaveText(th.tier.none.label);
    await expect(cards.nth(3).getByTestId("risk-score")).toHaveCount(0);
  });

  test("shows each score with its update time in Bangkok time", async ({ page }) => {
    const first = page.getByTestId("risk-card").first();
    await expect(first.getByTestId("risk-score")).toContainText("100");
    await expect(first.getByTestId("updated-at")).toContainText("17:02");
    await expect(page.getByTestId("map-updated-at")).toContainText("15:20");
    await expect(page.getByTestId("map-updated-at")).toContainText("17:02");
  });

  test("marks the stale tambon, and only it, as stale and incomplete", async ({ page }) => {
    const cards = page.getByTestId("risk-card");
    await expect(cards.nth(1).getByTestId("stale-badge")).toHaveText(new RegExp(th.badge.stale));
    await expectClearlyVisible(cards.nth(1).getByTestId("stale-badge"), { scroll: true });
    await expectClearlyVisible(cards.nth(1).getByTestId("incomplete-badge"), { scroll: true });
    await expect(cards.nth(0).getByTestId("stale-badge")).toHaveCount(0);
    await expectClearlyVisible(page.getByTestId("map-data-notice").getByTestId("stale-badge"), { scroll: true });
  });

  test("draws the map with a label on each tambon that opens its page", async ({ page }) => {
    const map = page.getByTestId("risk-map");
    await expect(map).toHaveAttribute("data-map-status", "ready");
    await expect(page.getByTestId("map-marker")).toHaveCount(MARKER_COUNT);
    await expect(marker(page, 990101)).toHaveAttribute("data-tier", "high");
    await expect(marker(page, 990103)).toHaveAttribute("data-tier", "none");
    await marker(page, 990101).click();
    await expect(page).toHaveURL(/\/area\/990101$/);
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("ตำบลสมมติหนึ่ง");
  });

  test("marks simulated tambons on the map itself, in sight and in words", async ({ page }) => {
    await expect(page.getByTestId("risk-map")).toHaveAttribute("data-map-status", "ready");
    for (const id of [990101, 990102, 990103]) {
      await expect(marker(page, id)).toHaveAttribute("aria-label", new RegExp(th.badge.simulated));
      await expect(marker(page, id).getByTestId("marker-simulated")).toHaveText(th.badge.simulatedShort);
    }
    await expect(marker(page, 990104)).not.toHaveAttribute("aria-label", new RegExp(th.badge.simulated));
    await expect(marker(page, 990104).getByTestId("marker-simulated")).toHaveCount(0);
  });

  test("writes the map labels in the page font at a readable size", async ({ page }) => {
    await expect(page.getByTestId("risk-map")).toHaveAttribute("data-map-status", "ready");
    const font = await marker(page, 990101).evaluate((element) => {
      const style = (testId: string) => getComputedStyle(element.querySelector(`[data-testid="${testId}"]`)!);
      return {
        family: style("marker-score").fontFamily,
        score: parseFloat(style("marker-score").fontSize),
        tier: parseFloat(style("marker-tier").fontSize),
      };
    });
    expect(font.family).not.toMatch(/^"?Helvetica/);
    expect(font.family).toMatch(/Noto Sans Thai/);
    expect(font.score).toBeGreaterThanOrEqual(18);
    expect(font.tier).toBeGreaterThanOrEqual(14);
  });

  test("has tap targets of at least 44 px and no unfilled text", async ({ page }) => {
    await expect(page.getByTestId("risk-map")).toHaveAttribute("data-map-status", "ready");
    await expectNoSmallTapTargets(page);
    await expect(page.locator("main")).not.toContainText(UNFILLED);
  });

  test("lets the browser reach the API on the same origin", async ({ request }) => {
    const response = await request.get("/api/v1/risk/latest");
    expect(response.ok()).toBe(true);
    expect(await response.json()).toEqual(RISK_LATEST);
  });
});

test.describe("map with a basemap that fails", () => {
  // The tambon polygons and labels carry the risk: they must not wait for basemap tiles.
  for (const [problem, style] of [
    ["whose tiles and sprite never arrive", HANGING_BASEMAP_STYLE],
    ["whose tiles are all missing", MISSING_TILES_STYLE],
    ["that MapLibre refuses", INVALID_STYLE],
  ] as const) {
    test(`still shows every tambon with a basemap ${problem}`, async ({ page }) => {
      await page.route(STYLE_URL, (route) => route.fulfill({ json: style }));
      await page.goto("/");
      await expect(page.getByTestId("risk-map")).toHaveAttribute("data-map-status", "ready");
      await expect(page.getByTestId("map-marker")).toHaveCount(MARKER_COUNT);
      await expect(marker(page, 990101)).toBeVisible();
    });
  }
});
