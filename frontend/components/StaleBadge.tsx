import { ClockIcon, IncompleteIcon } from "@/components/icons";
import { t } from "@/lib/i18n";

/**
 * "Stale data" label (iron rule 3), from the API's `is_stale`, plus a separate
 * "incomplete data" label when the score used fallback values (`missing_inputs`).
 * The frontend never decides staleness itself: the rule lives in the backend
 * (app/services/risk_view.py). Renders nothing when both are fine.
 */
export function StaleBadge({
  isStale,
  missingInputs = [],
}: {
  isStale: boolean;
  missingInputs?: readonly string[];
}) {
  return (
    <>
      {isStale && (
        <span
          data-testid="stale-badge"
          className="inline-flex items-center gap-1.5 rounded-full border-2 border-slate-950 bg-slate-800 px-3 py-1 font-bold leading-snug text-white"
        >
          <ClockIcon />
          {t("badge.stale")}
          <span className="sr-only">{t("badge.staleHint")}</span>
        </span>
      )}
      {missingInputs.length > 0 && (
        <span
          data-testid="incomplete-badge"
          className="inline-flex items-center gap-1.5 rounded-full border-2 border-dashed border-slate-700 bg-white px-3 py-1 font-bold leading-snug text-slate-900"
        >
          <IncompleteIcon />
          {t("badge.incomplete")}
          <span className="sr-only">{t("badge.incompleteHint")}</span>
        </span>
      )}
    </>
  );
}
