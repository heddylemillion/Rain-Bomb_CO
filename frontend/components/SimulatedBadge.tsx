import { FlaskIcon } from "@/components/icons";
import { t } from "@/lib/i18n";

/**
 * "Simulated data" label (iron rule 2). It goes on the card or map that shows the numbers,
 * never only in a footer. Renders nothing for real data, so callers can always include it.
 *
 * - badge: inline, next to a score
 * - banner: full width, on top of the map. It says every number on the page is a test,
 *   unless `some` gives how many of the areas shown are simulated: then it says which share
 *   is, so a real score next to simulated ones is not called a test.
 */
export function SimulatedBadge({
  simulated,
  variant = "badge",
  some,
}: {
  simulated: boolean;
  variant?: "badge" | "banner";
  some?: { count: number; total: number };
}) {
  if (!simulated) return null;
  if (variant === "banner") {
    return (
      <p
        role="note"
        data-testid="simulated-banner"
        className="flex items-start gap-2 bg-violet-800 px-4 py-3 font-bold leading-snug text-white"
      >
        <FlaskIcon className="mt-0.5 size-6 shrink-0" />
        <span>{some ? t("badge.simulatedBannerSome", some) : t("badge.simulatedBanner")}</span>
      </p>
    );
  }
  return (
    <span
      data-testid="simulated-badge"
      className="inline-flex items-center gap-1.5 rounded-full border-2 border-violet-950 bg-violet-700 px-3 py-1 font-bold leading-snug text-white"
    >
      <FlaskIcon />
      {t("badge.simulated")}
      <span className="sr-only">{t("badge.simulatedHint")}</span>
    </span>
  );
}
