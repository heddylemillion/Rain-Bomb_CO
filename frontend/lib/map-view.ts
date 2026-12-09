/**
 * Joins the area boundaries (/areas) with their latest scores (/risk/latest) for the map
 * page. Scores are taken as stored; nothing here computes or adjusts one (iron rule 1).
 */

import type { AreaCollection, AreaFeature, RiskLatestResponse, RiskSummary } from "@/lib/api";
import { tierOrNone, type TierOrNone } from "@/lib/tier";

export interface AreaEntry {
  id: number;
  name: string;
  district: string;
  province: string;
  geometry: AreaFeature["geometry"];
  /** The tambon record itself is invented sample data. */
  areaSimulated: boolean;
  /** Latest score, or null when the worker has not scored this area yet. */
  risk: RiskSummary | null;
  tier: TierOrNone;
  /** Show the "simulated data" badge: the score or the area is simulated (the safer label). */
  simulated: boolean;
}

export interface MapSummary {
  /** At least one shown area is simulated: the map needs a simulated-data banner. */
  anySimulated: boolean;
  /**
   * Every shown area is simulated, so the banner may say that every number on the page is a
   * test. With only some simulated it must not: a real score would be called "not real".
   */
  allSimulated: boolean;
  simulatedCount: number;
  staleCount: number;
  incompleteCount: number;
  /** Every input missing from any shown score, for the map-wide "incomplete" notice. */
  missingInputs: string[];
  /** Oldest and newest computed_at of the shown scores; null when none is scored. */
  computed: { from: string; to: string } | null;
}

const TIER_ORDER: Record<TierOrNone, number> = { high: 0, medium: 1, low: 2, none: 3 };

/**
 * One entry per area, most urgent first (tier, then stored score), then by name. Areas are
 * the boundaries the map can draw; a score for an area without a boundary is left out.
 */
export function joinAreas(areas: AreaCollection, latest: RiskLatestResponse): AreaEntry[] {
  const scores = new Map(latest.items.map((item) => [item.area_id, item]));
  return areas.features
    .map((feature): AreaEntry => {
      const risk = scores.get(feature.properties.area_id) ?? null;
      return {
        id: feature.properties.area_id,
        name: feature.properties.name_th,
        district: feature.properties.district_th,
        province: feature.properties.province_th,
        geometry: feature.geometry,
        areaSimulated: feature.properties.is_simulated,
        risk,
        tier: tierOrNone(risk?.tier),
        simulated: feature.properties.is_simulated || (risk?.is_simulated ?? false),
      };
    })
    .sort(
      (a, b) =>
        TIER_ORDER[a.tier] - TIER_ORDER[b.tier] ||
        (b.risk?.score ?? -1) - (a.risk?.score ?? -1) ||
        a.name.localeCompare(b.name, "th"),
    );
}

/**
 * A React key for the map that changes only when the set of areas changes. New scores, or
 * areas swapping places in the urgency order after a refresh, only recolour the map; a new
 * key would rebuild it and lose the user's zoom and pan.
 */
export function mapKey(entries: readonly Pick<AreaEntry, "id">[]): string {
  return entries
    .map((entry) => entry.id)
    .sort((a, b) => a - b)
    .join(",");
}

export function summarize(entries: readonly AreaEntry[]): MapSummary {
  const scored = entries.flatMap((entry) => (entry.risk ? [entry.risk] : []));
  const times = scored
    .map((risk) => ({ iso: risk.computed_at, ms: Date.parse(risk.computed_at) }))
    .filter(({ ms }) => !Number.isNaN(ms))
    .sort((a, b) => a.ms - b.ms);
  const simulatedCount = entries.filter((entry) => entry.simulated).length;
  return {
    anySimulated: simulatedCount > 0,
    allSimulated: entries.length > 0 && simulatedCount === entries.length,
    simulatedCount,
    staleCount: scored.filter((risk) => risk.is_stale).length,
    incompleteCount: scored.filter((risk) => risk.missing_inputs.length > 0).length,
    missingInputs: [...new Set(scored.flatMap((risk) => risk.missing_inputs))],
    computed: times.length > 0 ? { from: times[0].iso, to: times[times.length - 1].iso } : null,
  };
}
