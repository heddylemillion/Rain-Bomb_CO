/**
 * Geometry of the score history chart (components/ScoreHistoryChart.tsx), kept apart from
 * the markup so it can be unit-tested. It places stored scores on the page; it never
 * computes or smooths a score (iron rule 1).
 */

import type { RiskHistory, RiskHistoryItem, Tier } from "@/lib/api";

export interface ChartSize {
  width: number;
  height: number;
  top: number;
  right: number;
  bottom: number;
  left: number;
}

/**
 * Drawing units of the SVG viewBox: about one CSS pixel each on a 360 px phone, where the
 * chart is about 324 px wide inside the page margins. Text sizes are in these units, so the
 * chart text shrinks only on narrower screens.
 */
export const CHART_SIZE: ChartSize = { width: 320, height: 230, top: 12, right: 12, bottom: 40, left: 40 };

/**
 * Two consecutive scores further apart than this are not joined by a line, so a stretch
 * when the worker was not scoring does not look like a smooth trend. Display only.
 */
export const GAP_BREAK_MINUTES = 90;

/** Asia/Bangkok is UTC+7 all year (no daylight saving), so ticks can align to local hours. */
const BANGKOK_OFFSET_MS = 7 * 60 * 60 * 1000;
const HOUR_MS = 60 * 60 * 1000;
const DAY_MS = 24 * HOUR_MS;

export interface ChartPoint {
  x: number;
  y: number;
  item: RiskHistoryItem;
  /** Computed from simulated data. */
  simulated: boolean;
  /** Some inputs were stale or missing when it was computed. */
  incomplete: boolean;
}

export interface TierBand {
  tier: Tier;
  /** The stored threshold scores the band spans, for the legend. */
  from: number;
  to: number;
  y: number;
  height: number;
}

export interface HistoryChart {
  size: ChartSize;
  plot: { x: number; y: number; width: number; height: number };
  points: ChartPoint[];
  /** One SVG path per run of points without a long gap. */
  segments: string[];
  bands: TierBand[];
  xTicks: { x: number; iso: string; startsDay: boolean }[];
  yTicks: { y: number; value: number }[];
}

export interface TierThresholdValues {
  medium_min: number;
  high_min: number;
}

function time(iso: string): number | null {
  const ms = new Date(iso).getTime();
  return Number.isNaN(ms) ? null : ms;
}

function tickStepHours(spanMs: number): number {
  if (spanMs <= 6 * HOUR_MS) return 1;
  if (spanMs <= 24 * HOUR_MS) return 6;
  if (spanMs <= 72 * HOUR_MS) return 12;
  return 24 * Math.ceil(spanMs / (7 * DAY_MS));
}

const round = (value: number) => Math.round(value * 100) / 100;

export function buildHistoryChart(
  history: Pick<RiskHistory, "since" | "until" | "items">,
  thresholds: TierThresholdValues | null,
  maxScore = 100,
  size: ChartSize = CHART_SIZE,
): HistoryChart {
  const plot = {
    x: size.left,
    y: size.top,
    width: size.width - size.left - size.right,
    height: size.height - size.top - size.bottom,
  };

  const timed = history.items
    .map((item) => ({ item, ms: time(item.computed_at) }))
    .filter((entry): entry is { item: RiskHistoryItem; ms: number } => entry.ms !== null)
    .sort((a, b) => a.ms - b.ms);

  let start = time(history.since);
  let end = time(history.until);
  if (start === null || end === null || end <= start) {
    const first = timed[0]?.ms ?? 0;
    const last = timed.at(-1)?.ms ?? first;
    start = first - HOUR_MS;
    end = Math.max(last, first) + HOUR_MS;
  }
  const span = end - start;

  const xOf = (ms: number) => round(plot.x + (Math.min(Math.max(ms - start, 0), span) / span) * plot.width);
  const top = Math.max(maxScore, 1);
  const yOf = (score: number) => round(plot.y + (1 - Math.min(Math.max(score, 0), top) / top) * plot.height);

  const points: ChartPoint[] = timed.map(({ item, ms }) => ({
    x: xOf(ms),
    y: yOf(item.score),
    item,
    simulated: item.is_simulated,
    incomplete: item.stale_inputs.length > 0 || item.missing_inputs.length > 0,
  }));

  const segments: string[] = [];
  let current: string[] = [];
  timed.forEach(({ ms }, index) => {
    const previous = timed[index - 1];
    if (previous && ms - previous.ms > GAP_BREAK_MINUTES * 60 * 1000) {
      segments.push(current.join(" "));
      current = [];
    }
    current.push(`${current.length === 0 ? "M" : "L"}${points[index].x} ${points[index].y}`);
  });
  if (current.length > 0) segments.push(current.join(" "));

  const valid =
    thresholds !== null &&
    Number.isFinite(thresholds.medium_min) &&
    Number.isFinite(thresholds.high_min) &&
    0 < thresholds.medium_min &&
    thresholds.medium_min < thresholds.high_min &&
    thresholds.high_min <= top;
  const bands: TierBand[] = valid
    ? [
        { tier: "high", from: thresholds.high_min, to: top },
        { tier: "medium", from: thresholds.medium_min, to: thresholds.high_min },
        { tier: "low", from: 0, to: thresholds.medium_min },
      ].map(({ tier, from, to }) => ({
        tier: tier as Tier,
        from,
        to,
        y: yOf(to),
        height: round(yOf(from) - yOf(to)),
      }))
    : [];
  const yValues = valid ? [0, thresholds.medium_min, thresholds.high_min, top] : [0, top / 2, top];

  const step = tickStepHours(span) * HOUR_MS;
  const xTicks: HistoryChart["xTicks"] = [];
  for (let ms = Math.ceil((start + BANGKOK_OFFSET_MS) / step) * step - BANGKOK_OFFSET_MS; ms <= end; ms += step) {
    xTicks.push({
      x: xOf(ms),
      iso: new Date(ms).toISOString(),
      startsDay: (ms + BANGKOK_OFFSET_MS) % DAY_MS === 0,
    });
  }

  return {
    size,
    plot,
    points,
    segments,
    bands,
    xTicks,
    yTicks: yValues.map((value) => ({ value, y: yOf(value) })),
  };
}
