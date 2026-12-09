import { CheckIcon, IncompleteIcon, InfoIcon, TrendUpIcon } from "@/components/icons";
import { SimulatedBadge } from "@/components/SimulatedBadge";
import { StaleBadge } from "@/components/StaleBadge";
import type { RiskDetail } from "@/lib/api";
import { formatDateTime, formatNumber } from "@/lib/format";
import { type MessageKey, t } from "@/lib/i18n";
import { describeRisk, factorLabel, type ReasonKind } from "@/lib/reasons";

const KIND_STYLE: Record<ReasonKind, { box: string; Icon: typeof InfoIcon }> = {
  risk: { box: "border-red-800 bg-red-50 text-red-950", Icon: TrendUpIcon },
  combined: { box: "border-amber-700 bg-amber-50 text-amber-950", Icon: TrendUpIcon },
  info:{ box: "border-slate-500 bg-slate-50 text-slate-900", Icon: InfoIcon },
  data: { box: "border-dashed border-slate-600 bg-white text-slate-900", Icon: IncompleteIcon },
  calm: { box: "border-green-800 bg-green-50 text-green-950", Icon: CheckIcon },
};

/** Engine factors in the order docs/RISK_METHOD.md lists them; others follow. */
const FACTOR_ORDER = ["runoff", "drainage", "tide", "canal", "lowland"];

const SOURCE_KEYS: Record<string, MessageKey> = {
  observed: "factorSource.observed",
  fallback: "factorSource.fallback",
  area: "factorSource.area",
};

/**
 * Why the score is what it is, in plain Thai, from the stored components (lib/reasons.ts),
 * with the factor values behind it for those who want them.
 */
export function ReasonList({ risk }: { risk: RiskDetail }) {
  const reasons = describeRisk(risk);
  const factors = Object.entries(risk.components.factors ?? {}).sort(([a], [b]) => {
    const rank = (name: string) => (FACTOR_ORDER.includes(name) ? FACTOR_ORDER.indexOf(name) : FACTOR_ORDER.length);
    return rank(a) - rank(b) || a.localeCompare(b);
  });

  return (
    <section aria-labelledby="reasons-title" data-testid="reason-list" className="flex flex-col gap-3">
      <h2 id="reasons-title" className="text-xl font-bold">
        {t("area.reasonsTitle")}
      </h2>
      <p className="text-slate-800">{t("area.reasonsComputedAt", { time: formatDateTime(risk.computed_at) })}</p>
      <div className="flex flex-wrap gap-2">
        <SimulatedBadge simulated={risk.is_simulated} />
        <StaleBadge isStale={risk.is_stale} missingInputs={risk.missing_inputs} />
      </div>

      <ul className="flex flex-col gap-2">
        {reasons.map((reason) => {
          const { box, Icon } = KIND_STYLE[reason.kind];
          return (
            <li
              key={reason.id}
              data-reason={reason.id}
              className={`flex items-start gap-3 rounded-xl border-2 p-3 ${box}`}
            >
              <Icon className="mt-1 size-6 shrink-0" />
              <div>
                <p className="font-bold leading-snug">{t(reason.titleKey, reason.params)}</p>
                {reason.detailKey && <p className="mt-1 leading-snug">{t(reason.detailKey, reason.params)}</p>}
              </div>
            </li>
          );
        })}
      </ul>

      {factors.length > 0 && (
        <details className="rounded-xl border-2 border-slate-300 bg-white">
          <summary className="flex min-h-11 cursor-pointer items-center px-3 font-bold text-blue-800 underline underline-offset-4">
            {t("area.factorsTitle")}
          </summary>
          <div className="overflow-x-auto px-3 pb-3">
            <table className="w-full text-left">
              <thead>
                <tr className="border-b-2 border-slate-300">
                  <th scope="col" className="py-2 pr-3">
                    {t("area.factorsColumnFactor")}
                  </th>
                  <th scope="col" className="py-2 pr-3">
                    {t("area.factorsColumnLevel")}
                  </th>
                  <th scope="col" className="py-2">
                    {t("area.factorsColumnSource")}
                  </th>
                </tr>
              </thead>
              <tbody>
                {factors.map(([name, factor]) => (
                  <tr key={name} className="border-b border-slate-200">
                    <th scope="row" className="py-2 pr-3 font-normal">
                      {factorLabel(name)}
                    </th>
                    <td className="py-2 pr-3 tabular-nums">
                      {Number.isFinite(factor.value)
                        ? t("area.factorLevel", { percent: formatNumber(factor.value * 100) })
                        : null}
                    </td>
                    <td className="py-2">
                      {Object.hasOwn(SOURCE_KEYS, factor.source) ? t(SOURCE_KEYS[factor.source]) : factor.source}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="mt-2 text-slate-700">{t("area.engineVersion", { version: risk.engine_version })}</p>
          </div>
        </details>
      )}
    </section>
  );
}
