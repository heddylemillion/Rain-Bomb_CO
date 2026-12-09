import { TierIcon } from "@/components/icons";
import { t } from "@/lib/i18n";
import { TIER_STYLES, TIERS } from "@/lib/tier";

/** What the map colours mean: each colour with its icon and its words. */
export function MapLegend() {
  return (
    <div className="px-4 py-3">
      <h3 className="font-bold">{t("map.legendTitle")}</h3>
      <ul className="mt-2 flex flex-wrap gap-x-5 gap-y-2" data-testid="map-legend">
        {TIERS.map((tier) => {
          const style = TIER_STYLES[tier];
          return (
            <li key={tier} className="flex items-center gap-2">
              <span
                className="inline-flex size-8 shrink-0 items-center justify-center rounded-md border-2"
                style={{ backgroundColor: style.fill, color: style.ink, borderColor: style.edge }}
              >
                <TierIcon tier={tier} className="size-5" />
              </span>
              <span className="whitespace-nowrap leading-snug">{t(style.labelKey)}</span>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
