import Link from "next/link";

import { ArrowRightIcon, WarningIcon } from "@/components/icons";
import { SimulatedBadge } from "@/components/SimulatedBadge";
import { StaleBadge } from "@/components/StaleBadge";
import { TierBadge } from "@/components/TierBadge";
import type { RiskSummary } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { t } from "@/lib/i18n";
import { TIER_STYLES, tierOrNone } from "@/lib/tier";

export type CardRisk = Pick<
  RiskSummary,
  "score" | "tier" | "computed_at" | "is_simulated" | "is_stale" | "missing_inputs" | "compound_flag"
>;

/**
 * An area's latest score as stored by the Risk Engine: tier (colour, icon and text), score,
 * when it was computed, and its "simulated" / "stale" / "incomplete" labels on the card itself
 * (iron rules 1-3). With `href` the whole card is a link (the list under the map).
 */
export function RiskCard({
  name,
  subtitle,
  risk,
  areaSimulated = false,
  href,
  headingLevel = 2,
}: {
  name: string;
  subtitle?: string;
  /** null: the area has no score yet. */
  risk: CardRisk | null;
  /** The tambon record itself is simulated; shown even before it has a score. */
  areaSimulated?: boolean;
  href?: string;
  headingLevel?: 1 | 2 | 3;
}) {
  const tier = tierOrNone(risk?.tier);
  const Heading = (["h1", "h2", "h3"] as const)[headingLevel - 1];
  const simulated = areaSimulated || (risk?.is_simulated ?? false);

  const body = (
    <div className="flex flex-col gap-3">
      <div className="min-w-0">
        <Heading className={`${headingLevel === 1 ? "text-2xl" : "text-xl"} font-bold leading-snug`}>{name}</Heading>
        {subtitle && <p className="text-slate-700">{subtitle}</p>}
      </div>

      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        {risk && (
          <p className="leading-none" data-testid="risk-score">
            <span aria-hidden="true">
              <span className="text-5xl font-extrabold tabular-nums">{risk.score}</span>
              <span className="text-lg font-bold text-slate-700">{t("score.maxSuffix")}</span>
            </span>
            <span className="sr-only">{t("score.outOf", { score: risk.score })}</span>
          </p>
        )}
        <TierBadge tier={tier} />
      </div>

      <div className="flex flex-wrap items-center gap-2 empty:hidden">
        <SimulatedBadge simulated={simulated} />
        {risk && <StaleBadge isStale={risk.is_stale} missingInputs={risk.missing_inputs} />}
      </div>

      {risk ? (
        <p className="text-slate-800" data-testid="updated-at">
          {t("common.updatedAt", { time: formatDateTime(risk.computed_at) })}
        </p>
      ) : (
        <p className="text-slate-800" data-testid="no-score">
          {t("score.noScoreHint")}
        </p>
      )}

      {risk?.compound_flag && (
        <p className="flex items-start gap-2 font-bold text-red-900">
          <WarningIcon className="mt-1 size-5 shrink-0" />
          {t("score.compound")}
        </p>
      )}

      {href && (
        <span className="inline-flex items-center gap-1 font-bold text-blue-800 underline underline-offset-4">
          {t("score.openDetail")}
          <ArrowRightIcon />
        </span>
      )}
    </div>
  );

  const frame = "block rounded-2xl border-2 border-slate-300 border-l-[10px] bg-white p-4 shadow-sm";
  const borderColor = { borderLeftColor: TIER_STYLES[tier].fill };

  if (href) {
    return (
      <Link
        href={href}
        data-testid="risk-card"
        className={`${frame} min-h-11 hover:bg-slate-50 focus-visible:outline-4 focus-visible:outline-offset-2 focus-visible:outline-blue-700`}
        style={borderColor}
      >
        {body}
      </Link>
    );
  }
  return (
    <article data-testid="risk-card" className={frame} style={borderColor}>
      {body}
    </article>
  );
}
