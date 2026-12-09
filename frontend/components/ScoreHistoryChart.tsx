import type { ReactNode } from "react";

import { TierIcon } from "@/components/icons";
import { SimulatedBadge } from "@/components/SimulatedBadge";
import { StaleBadge } from "@/components/StaleBadge";
import type { RiskHistory, Tier } from "@/lib/api";
import { buildHistoryChart, type TierThresholdValues } from "@/lib/chart";
import { formatDate, formatDateTime, formatTime } from "@/lib/format";
import { t } from "@/lib/i18n";
import { TIER_STYLES } from "@/lib/tier";

const INK = "#0f172a";
const GRID = "#94a3b8";
/** In viewBox units: at least 14 CSS px on a 360 px phone (lib/chart.ts CHART_SIZE). */
const FONT_SIZE = 15;
const POINT_RADIUS = 4.5;
const BAND_OPACITY = 0.14;

/**
 * Point markers, shared by the chart and its legend. A hollow (simulated) point is outlined
 * in the tier's dark edge colour, which keeps 3:1 contrast with its white inside.
 */
function PointMark({ x, y, tier, simulated }: { x: number; y: number; tier: Tier; simulated: boolean }) {
  const style = TIER_STYLES[tier];
  return simulated ? (
    <circle cx={x} cy={y} r={POINT_RADIUS} fill="#ffffff" stroke={style.edge} strokeWidth={2.5} />
  ) : (
    <circle cx={x} cy={y} r={POINT_RADIUS} fill={style.fill} stroke={INK} strokeWidth={1} />
  );
}

function IncompleteMark({ x, y }: { x: number; y: number }) {
  return <path d={`M${x} ${y - 15}l4.6 7.6h-9.2Z`} fill={INK} />;
}

function LegendItem({ children, label, band }: { children: ReactNode; label: string; band?: Tier }) {
  return (
    <li className="flex items-center gap-2" data-band={band}>
      {children}
      {label}
    </li>
  );
}

function LegendMark({ children }: { children: ReactNode }) {
  return (
    <svg aria-hidden="true" focusable="false" viewBox="0 0 24 24" className="size-6 shrink-0">
      {children}
    </svg>
  );
}

/**
 * The stored scores of the last hours as a hand-drawn SVG line, over bands for the tier
 * thresholds the engine used; the legend names each band in words with its tier icon.
 * Points computed from simulated data are hollow, and points whose inputs were stale or
 * missing carry a small triangle. A table of the same points is one tap away for those who
 * cannot read the chart.
 */
export function ScoreHistoryChart({
  history,
  thresholds,
  maxScore = 100,
  latestIsStale = false,
}: {
  history: RiskHistory;
  /** components.tiers of the latest score; null to draw no bands. */
  thresholds: TierThresholdValues | null;
  maxScore?: number;
  /** The API's is_stale for the latest score, which is the newest point. */
  latestIsStale?: boolean;
}) {
  const chart = buildHistoryChart(history, thresholds, maxScore);
  const hours = history.hours;
  const { plot, size } = chart;

  if (chart.points.length === 0) {
    return (
      <section aria-labelledby="history-title" data-testid="history-chart" className="flex flex-col gap-2">
        <h2 id="history-title" className="text-xl font-bold">
          {t("chart.title", { hours })}
        </h2>
        <p className="text-slate-800">{t("chart.empty", { hours })}</p>
      </section>
    );
  }

  const items = chart.points.map((point) => point.item);
  const scores = items.map((item) => item.score);
  const last = items[items.length - 1];
  const summary = t("chart.summary", {
    hours,
    count: items.length,
    min: Math.min(...scores),
    max: Math.max(...scores),
    last: last.score,
  });
  const anySimulated = chart.points.some((point) => point.simulated);
  const anyReal = chart.points.some((point) => !point.simulated);
  const anyIncomplete = chart.points.some((point) => point.incomplete);
  const missing = [...new Set(items.flatMap((item) => item.missing_inputs))];

  return (
    <section aria-labelledby="history-title" data-testid="history-chart" className="flex flex-col gap-3">
      <h2 id="history-title" className="text-xl font-bold">
        {t("chart.title", { hours })}
      </h2>
      <p className="text-slate-800">{t("chart.lastPoint", { time: formatDateTime(last.computed_at) })}</p>
      <div className="flex flex-wrap gap-2">
        <SimulatedBadge simulated={anySimulated} />
        <StaleBadge isStale={latestIsStale} missingInputs={missing} />
      </div>

      <svg
        viewBox={`0 0 ${size.width} ${size.height}`}
        role="img"
        aria-label={summary}
        data-testid="history-svg"
        className="h-auto w-full max-w-2xl rounded-xl border-2 border-slate-300 bg-white"
      >
        {chart.bands.map((band) => (
          <rect
            key={band.tier}
            x={plot.x}
            y={band.y}
            width={plot.width}
            height={band.height}
            fill={TIER_STYLES[band.tier].fill}
            fillOpacity={BAND_OPACITY}
          />
        ))}
        {chart.yTicks.map((tick) => (
          <g key={tick.value}>
            <line x1={plot.x} x2={plot.x + plot.width} y1={tick.y} y2={tick.y} stroke={GRID} strokeDasharray="3 4" />
            <text x={plot.x - 6} y={tick.y} textAnchor="end" dominantBaseline="middle" fontSize={FONT_SIZE} fill={INK}>
              {tick.value}
            </text>
          </g>
        ))}
        {chart.xTicks.map((tick) => (
          <g key={tick.iso}>
            <line x1={tick.x} x2={tick.x} y1={plot.y} y2={plot.y + plot.height} stroke={GRID} strokeOpacity={0.5} />
            <text
              x={tick.x}
              y={plot.y + plot.height + 20}
              textAnchor="middle"
              fontSize={FONT_SIZE}
              fill={INK}
              fontWeight={tick.startsDay ? 700 : 400}
            >
              {tick.startsDay ? formatDate(tick.iso) : formatTime(tick.iso)}
            </text>
          </g>
        ))}
        <rect x={plot.x} y={plot.y} width={plot.width} height={plot.height} fill="none" stroke="#64748b" />
        {chart.segments.map((path, index) => (
          <path key={index} d={path} fill="none" stroke={INK} strokeWidth={2} strokeLinejoin="round" />
        ))}
        {chart.points.map((point) => (
          <g
            key={point.item.computed_at}
            data-testid="history-point"
            data-simulated={point.simulated}
            data-incomplete={point.incomplete}
          >
            <PointMark x={point.x} y={point.y} tier={point.item.tier} simulated={point.simulated} />
            {point.incomplete && <IncompleteMark x={point.x} y={point.y} />}
          </g>
        ))}
      </svg>

      {/* Only the marks this chart draws; each tier band in words and with its icon. */}
      <ul data-testid="chart-legend" className="flex flex-col gap-1 text-slate-900">
        {chart.bands.map((band) => {
          const style = TIER_STYLES[band.tier];
          return (
            <LegendItem
              key={band.tier}
              band={band.tier}
              label={t("chart.legendBand", { tier: t(style.labelKey), from: band.from, to: band.to })}
            >
              <span
                className="inline-flex size-6 shrink-0 items-center justify-center rounded border-2"
                style={{
                  backgroundColor: `color-mix(in srgb, ${style.fill} ${BAND_OPACITY * 100}%, #ffffff)`,
                  borderColor: style.edge,
                  color: style.edge,
                }}
              >
                <TierIcon tier={band.tier} className="size-4" />
              </span>
            </LegendItem>
          );
        })}
        {anyReal && (
          <LegendItem label={t("chart.legendReal")}>
            <LegendMark>
              <PointMark x={12} y={12} tier="medium" simulated={false} />
            </LegendMark>
          </LegendItem>
        )}
        {anySimulated && (
          <LegendItem label={t("chart.legendSimulated")}>
            <LegendMark>
              <PointMark x={12} y={12} tier="medium" simulated />
            </LegendMark>
          </LegendItem>
        )}
        {anyIncomplete && (
          <LegendItem label={t("chart.legendIncomplete")}>
            <LegendMark>
              <IncompleteMark x={12} y={22} />
            </LegendMark>
          </LegendItem>
        )}
        {chart.segments.length > 1 && (
          <LegendItem label={t("chart.legendGap")}>
            <LegendMark>
              <path d="M2 12h6M16 12h6" stroke={INK} strokeWidth={2} />
            </LegendMark>
          </LegendItem>
        )}
      </ul>

      <details className="rounded-xl border-2 border-slate-300 bg-white">
        <summary className="flex min-h-11 cursor-pointer items-center px-3 font-bold text-blue-800 underline underline-offset-4">
          {t("chart.tableToggle")}
        </summary>
        <div className="max-h-96 overflow-auto px-3 pb-3">
          <table className="w-full text-left">
            <thead>
              <tr className="border-b-2 border-slate-300">
                <th scope="col" className="py-2 pr-3">
                  {t("chart.columnTime")}
                </th>
                <th scope="col" className="py-2 pr-3">
                  {t("chart.columnScore")}
                </th>
                <th scope="col" className="py-2 pr-3">
                  {t("chart.columnTier")}
                </th>
                <th scope="col" className="py-2">
                  {t("chart.columnNotes")}
                </th>
              </tr>
            </thead>
            <tbody>
              {[...chart.points].reverse().map((point) => (
                <tr key={point.item.computed_at} className="border-b border-slate-200">
                  <td className="py-2 pr-3">{formatDateTime(point.item.computed_at)}</td>
                  <td className="py-2 pr-3 tabular-nums">{point.item.score}</td>
                  <td className="py-2 pr-3">{t(TIER_STYLES[point.item.tier].shortKey)}</td>
                  <td className="py-2">
                    {[
                      point.simulated ? t("badge.simulated") : null,
                      point.incomplete ? t("badge.incomplete") : null,
                    ]
                      .filter(Boolean)
                      .join(", ")}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </section>
  );
}
