/**
 * How each tier looks. Colour is never the only signal (CLAUDE.md section 10): every place
 * that shows a tier also shows its text label and its icon (components/TierIcon.tsx), and
 * the icons differ in shape. Colours are shared by the badges and the map so they match.
 * Text colours on each fill meet WCAG AA contrast (4.5:1) for normal text.
 */

import type { Tier } from "@/lib/api";
import type { MessageKey } from "@/lib/i18n";

/** A tier, or "none" for an area the worker has not scored yet. */
export type TierOrNone = Tier | "none";

export interface TierStyle {
  /** Badge background and map fill. */
  fill: string;
  /** Text and icon colour on `fill`. */
  ink: string;
  /** Map outline. */
  edge: string;
  labelKey: MessageKey;
  shortKey: MessageKey;
}

export const TIER_STYLES: Record<TierOrNone, TierStyle> = {
  low: { fill: "#15803d", ink: "#ffffff", edge: "#14532d", labelKey: "tier.low.label", shortKey: "tier.low.short" },
  medium: {
    fill: "#f59e0b",
    ink: "#1c1917",
    edge: "#92400e",
    labelKey: "tier.medium.label",
    shortKey: "tier.medium.short",
  },
  high: { fill: "#b91c1c", ink: "#ffffff", edge: "#7f1d1d", labelKey: "tier.high.label", shortKey: "tier.high.short" },
  none: { fill: "#6b7280", ink: "#ffffff", edge: "#374151", labelKey: "tier.none.label", shortKey: "tier.none.short" },
};

export const TIERS: readonly TierOrNone[] = ["high", "medium", "low", "none"];

export function tierOrNone(tier: Tier | null | undefined): TierOrNone {
  return tier === "low" || tier === "medium" || tier === "high" ? tier : "none";
}
