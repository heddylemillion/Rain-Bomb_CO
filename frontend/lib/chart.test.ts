import { describe, expect, it } from "vitest";

import type { RiskHistoryItem } from "@/lib/api";
import { buildHistoryChart, CHART_SIZE, GAP_BREAK_MINUTES } from "@/lib/chart";

function item(computed_at: string, score: number, extra: Partial<RiskHistoryItem> = {}): RiskHistoryItem {
  return {
    computed_at,
    valid_for: computed_at,
    score,
    tier: score >= 70 ? "high" : score >= 40 ? "medium" : "low",
    compound_flag: false,
    is_simulated: false,
    engine_version: "rules-1.1.0",
    stale_inputs: [],
    missing_inputs: [],
    ...extra,
  };
}

const window48h = { since: "2026-12-07T10:07:00Z", until: "2026-12-09T10:07:00Z" };
const thresholds = { medium_min: 40, high_min: 70 };
const { left, right, top, bottom, width, height } = CHART_SIZE;
const plotWidth = width - left - right;
const plotHeight = height - top - bottom;

describe("buildHistoryChart", () => {
  it("places scores by time and value", () => {
    const chart = buildHistoryChart(
      { ...window48h, items: [item("2026-12-07T10:07:00Z", 0), item("2026-12-09T10:07:00Z", 100)] },
      thresholds,
    );
    expect(chart.points.map(({ x, y }) => [x, y])).toEqual([
      [left, top + plotHeight],
      [left + plotWidth, top],
    ]);
  });

  it("draws the stored scores unchanged and in time order", () => {
    const chart = buildHistoryChart(
      { ...window48h, items: [item("2026-12-09T09:00:00Z", 82), item("2026-12-09T08:00:00Z", 37)] },
      thresholds,
    );
    expect(chart.points.map((point) => point.item.score)).toEqual([37, 82]);
  });

  it("marks simulated and incomplete points", () => {
    const chart = buildHistoryChart(
      {
        ...window48h,
        items: [
          item("2026-12-09T07:00:00Z", 30),
          item("2026-12-09T08:00:00Z", 40, { is_simulated: true }),
          item("2026-12-09T09:00:00Z", 50, { stale_inputs: ["tide_pctile"], missing_inputs: ["tide_pctile"] }),
          item("2026-12-09T10:00:00Z", 60, { missing_inputs: ["canal_level_m"] }),
        ],
      },
      thresholds,
    );
    expect(chart.points.map((p) => [p.simulated, p.incomplete])).toEqual([
      [false, false],
      [true, false],
      [false, true],
      [false, true],
    ]);
  });

  it("breaks the line across a long gap", () => {
    const chart = buildHistoryChart(
      {
        ...window48h,
        items: [
          item("2026-12-09T01:00:00Z", 30),
          item("2026-12-09T01:15:00Z", 31),
          item(new Date(Date.parse("2026-12-09T01:15:00Z") + (GAP_BREAK_MINUTES + 1) * 60_000).toISOString(), 32),
        ],
      },
      thresholds,
    );
    expect(chart.segments).toHaveLength(2);
    expect(chart.segments[0]).toMatch(/^M[\d.]+ [\d.]+ L[\d.]+ [\d.]+$/);
    expect(chart.segments[1]).toMatch(/^M[\d.]+ [\d.]+$/);
  });

  it("shades tier bands from the stored thresholds", () => {
    const chart = buildHistoryChart({ ...window48h, items: [] }, thresholds);
    expect(chart.bands.map((band) => band.tier)).toEqual(["high", "medium", "low"]);
    // The score range of each band, so the legend can name it in words (never colour alone).
    expect(chart.bands.map((band) => [band.from, band.to])).toEqual([
      [70, 100],
      [40, 70],
      [0, 40],
    ]);
    const total = chart.bands.reduce((sum, band) => sum + band.height, 0);
    expect(total).toBeCloseTo(plotHeight, 1);
    expect(chart.yTicks.map((tick) => tick.value)).toEqual([0, 40, 70, 100]);
  });

  it("draws no bands from missing or odd thresholds", () => {
    expect(buildHistoryChart({ ...window48h, items: [] }, null).bands).toEqual([]);
    expect(buildHistoryChart({ ...window48h, items: [] }, { medium_min: 80, high_min: 70 }).bands).toEqual([]);
  });

  it("puts time ticks on Bangkok midnight and noon", () => {
    const chart = buildHistoryChart({ ...window48h, items: [] }, thresholds);
    // Bangkok midnight = 17:00 UTC the day before; noon = 05:00 UTC.
    expect(chart.xTicks.map((tick) => tick.iso)).toEqual([
      "2026-12-07T17:00:00.000Z",
      "2026-12-08T05:00:00.000Z",
      "2026-12-08T17:00:00.000Z",
      "2026-12-09T05:00:00.000Z",
    ]);
    expect(chart.xTicks.map((tick) => tick.startsDay)).toEqual([true, false, true, false]);
  });

  it("copes with an unreadable window and timestamps", () => {
    const chart = buildHistoryChart(
      { since: "?", until: "?", items: [item("2026-12-09T09:00:00Z", 50), item("bad", 60)] },
      thresholds,
    );
    expect(chart.points).toHaveLength(1);
    expect(Number.isFinite(chart.points[0].x)).toBe(true);
  });
});
