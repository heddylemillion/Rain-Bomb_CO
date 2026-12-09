import { expect, test } from "@playwright/test";

import { RISK_HISTORY } from "./fixtures.mjs";
import { contrastRatio, expectClearlyVisible, expectNoSmallTapTargets, th, UNFILLED } from "./helpers";

test.describe("area page", () => {
  test("shows the score, its update time and the simulated badge on the first screen", async ({ page }) => {
    await page.goto("/area/990101");
    await expect(page.getByTestId("simulated-banner")).toHaveText(th.badge.simulatedBanner);
    await expectClearlyVisible(page.getByTestId("simulated-banner"));
    const card = page.getByTestId("risk-card");
    await expectClearlyVisible(card.getByTestId("simulated-badge"));
    await expect(card.getByTestId("risk-score")).toContainText("100");
    await expect(card.getByTestId("tier-badge")).toHaveText(th.tier.high.label);
    await expect(card.getByTestId("updated-at")).toContainText("17:02");
    await expect(card.getByTestId("stale-badge")).toHaveCount(0);
  });

  test("explains the score in Thai from its components", async ({ page }) => {
    await page.goto("/area/990101");
    const reasons = page.getByTestId("reason-list");
    await expect(reasons.locator('[data-reason="tide_high"]')).toContainText(th.reasons.tide_high.title);
    await expect(reasons.locator('[data-reason="tide_high"]')).toContainText("1.9");
    await expect(reasons.locator('[data-reason="drainage_over"]')).toContainText(th.reasons.drainage_over.title);
    await expect(reasons.locator("[data-reason]").first()).toHaveAttribute("data-reason", "compound");
    await expect(reasons.locator('[data-reason="capped"]')).toBeVisible();
    await expect(page.locator("main")).not.toContainText(UNFILLED);
  });

  test("marks stale data and says which data was late", async ({ page }) => {
    await page.goto("/area/990102");
    const card = page.getByTestId("risk-card");
    await expectClearlyVisible(card.getByTestId("stale-badge"));
    await expectClearlyVisible(card.getByTestId("incomplete-badge"));
    await expect(card.getByTestId("updated-at")).toContainText("15:20");
    const reasons = page.getByTestId("reason-list");
    await expect(reasons.locator('[data-reason="stale_inputs"]')).toContainText(th.inputs.tide_max_next6h_m);
    // Only the fallback reason says an estimate was used, and it names the tide factor only.
    await expect(reasons.locator('[data-reason="stale_inputs"]')).not.toContainText(th.factorSource.fallback);
    await expect(reasons.locator('[data-reason="fallback"]')).toContainText(th.factors.tide);
    await expect(reasons.locator('[data-reason="compound_not_evaluated"]')).toBeVisible();
    await expect(reasons.locator('[data-reason="tide_high"]')).toHaveCount(0);
    // The newest point of the history is this same stale score.
    await expectClearlyVisible(page.getByTestId("history-chart").getByTestId("stale-badge"), { scroll: true });
  });

  test("shows no simulated label for a tambon with real data", async ({ page }) => {
    await page.goto("/area/990104");
    await expect(page.getByTestId("risk-card").getByTestId("risk-score")).toContainText("14");
    await expect(page.getByTestId("history-chart").getByTestId("history-point")).toHaveCount(
      RISK_HISTORY[990104].items.length,
    );
    await expect(page.getByTestId("simulated-banner")).toHaveCount(0);
    await expect(page.getByTestId("simulated-badge")).toHaveCount(0);
    await expect(page.locator("main")).not.toContainText(th.badge.simulated);
  });

  test("draws the score history with per-point markers and a table", async ({ page }) => {
    await page.goto("/area/990101");
    const chart = page.getByTestId("history-chart");
    await expect(chart.getByTestId("history-svg")).toBeVisible();
    const points = chart.getByTestId("history-point");
    await expect(points).toHaveCount(RISK_HISTORY[990101].items.length);
    await expect(chart.locator('[data-testid="history-point"][data-simulated="true"]')).toHaveCount(
      RISK_HISTORY[990101].items.length,
    );
    await expect(chart.locator('[data-testid="history-point"][data-incomplete="true"]')).toHaveCount(2);
    // The gap in the fixture breaks the line in two.
    await expect(chart.locator("svg path[stroke-linejoin]")).toHaveCount(2);
    await expectClearlyVisible(chart.getByTestId("simulated-badge"), { scroll: true });
    // The tier bands behind the line are named in words with their icons, not by colour alone.
    const legend = chart.getByTestId("chart-legend");
    for (const tier of ["high", "medium", "low"] as const) {
      const band = legend.locator(`[data-band="${tier}"]`);
      await expect(band).toContainText(th.tier[tier].label);
      await expect(band.locator(`[data-icon="tier-${tier}"]`)).toHaveCount(1);
    }
    await expect(legend.locator('[data-band="high"]')).toContainText("70");
    await chart.getByText(th.chart.tableToggle).click();
    await expect(chart.locator("tbody tr")).toHaveCount(RISK_HISTORY[990101].items.length);
  });

  test.describe("on a small 360 px phone", () => {
    test.use({ viewport: { width: 360, height: 740 } });

    test("draws the history with readable text and points", async ({ page }) => {
      await page.goto("/area/990101");
      const svg = page.getByTestId("history-svg");
      await expect(svg).toBeVisible();
      const drawn = await svg.evaluate((element) => {
        const scale = (element as SVGSVGElement).getScreenCTM()!.a;
        return {
          textPx: [...element.querySelectorAll("text")].map((text) => Number(text.getAttribute("font-size")) * scale),
          rings: [...element.querySelectorAll('[data-simulated="true"] circle')].map((circle) =>
            circle.getAttribute("stroke"),
          ),
        };
      });
      expect(drawn.textPx.length).toBeGreaterThan(3);
      expect(Math.min(...drawn.textPx)).toBeGreaterThanOrEqual(14);
      // Hollow points are outlined only: each outline needs 3:1 against the white inside (WCAG 1.4.11).
      expect(drawn.rings.length).toBeGreaterThan(0);
      for (const ring of new Set(drawn.rings)) expect(contrastRatio(ring!, "#ffffff")).toBeGreaterThanOrEqual(3);
    });
  });

  test("has tap targets of at least 44 px", async ({ page }) => {
    await page.goto("/area/990101");
    await expect(page.getByTestId("history-chart")).toBeVisible();
    await expectNoSmallTapTargets(page);
  });

  test("says when a tambon does not exist", async ({ page }) => {
    for (const path of ["/area/12345", "/area/not-a-number"]) {
      await page.goto(path);
      const state = page.getByTestId("state-not-found");
      await expect(state).toContainText(th.area.notFoundTitle);
      await expect(state.getByRole("link", { name: th.common.backToMap })).toBeVisible();
    }
  });

  test("says when a tambon has no score yet", async ({ page }) => {
    await page.goto("/area/990103");
    await expect(page.getByTestId("risk-card").getByTestId("tier-badge")).toHaveText(th.tier.none.label);
    await expect(page.getByTestId("no-score")).toHaveText(th.score.noScoreHint);
    await expect(page.getByTestId("risk-card").getByTestId("simulated-badge")).toBeVisible();
    await expect(page.getByTestId("risk-score")).toHaveCount(0);
  });

  test("says when the backend cannot answer, without crashing", async ({ page }) => {
    await page.goto("/area/990199");
    const state = page.getByTestId("state-unavailable");
    await expect(state).toContainText(th.errors.unavailableTitle);
    await expect(state.getByRole("link", { name: th.common.retry })).toHaveAttribute("href", "/area/990199");
  });

  test("goes back to the map", async ({ page }) => {
    await page.goto("/area/990102");
    await page.getByRole("link", { name: th.common.backToMap }).click();
    await expect(page).toHaveURL(/\/$/);
    // Next.js keeps the area page in the document, hidden (React Activity): count what shows.
    await expect(page.locator('[data-testid="risk-card"]:visible')).toHaveCount(4);
    await expect(page.locator('[data-testid="risk-map"]:visible')).toHaveAttribute("data-map-status", "ready");
  });
});
