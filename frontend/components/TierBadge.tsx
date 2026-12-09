import { TierIcon } from "@/components/icons";
import { t } from "@/lib/i18n";
import { TIER_STYLES, type TierOrNone } from "@/lib/tier";

/** A tier as colour + icon + text, never colour alone (CLAUDE.md section 10). */
export function TierBadge({ tier, short = false }: { tier: TierOrNone; short?: boolean }) {
  const style = TIER_STYLES[tier];
  return (
    <span
      data-testid="tier-badge"
      data-tier={tier}
      className="inline-flex items-center gap-1.5 rounded-full border-2 px-3 py-1 font-bold leading-snug"
      style={{ backgroundColor: style.fill, color: style.ink, borderColor: style.edge }}
    >
      <TierIcon tier={tier} />
      {t(short ? style.shortKey : style.labelKey)}
    </span>
  );
}
