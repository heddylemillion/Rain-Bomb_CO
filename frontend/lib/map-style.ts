/**
 * Basemap for the risk map. The style URL comes from NEXT_PUBLIC_MAP_STYLE_URL (inlined when
 * the frontend is built or the dev server starts), by default the free OpenFreeMap "liberty"
 * style. If the style cannot be loaded (offline, blocked, broken), the map falls back to a
 * plain background so the tambon polygons, which carry the risk, still show.
 *
 * The polygons are part of the style object handed to MapLibre (withRiskLayers), not added on
 * the map's "load" event: "load" waits for every basemap tile and the sprite, so on a slow or
 * failing tile server the risk colours would never appear.
 */

import type { MapOptions } from "maplibre-gl";

import type { AreaFeature } from "@/lib/api";
import { TIER_STYLES, type TierOrNone } from "@/lib/tier";

export type MapStyle = Exclude<NonNullable<MapOptions["style"]>, string>;
type MapLayer = MapStyle["layers"][number];
type ColorExpression = NonNullable<Extract<MapLayer, { type: "fill" }>["paint"]>["fill-color"];

/** Ids of the tambon polygons in the style; prefixed so they cannot clash with a basemap's. */
export const RISK_SOURCE_ID = "risk-areas";
export const RISK_FILL_LAYER = "risk-areas-fill";
export const RISK_LINE_LAYER = "risk-areas-line";

/** What the map needs of a tambon to draw it. The tier is the stored one; nothing is computed. */
export interface RiskPolygon {
  id: number;
  tier: TierOrNone;
  geometry: AreaFeature["geometry"];
}

export const DEFAULT_MAP_STYLE_URL = "https://tiles.openfreemap.org/styles/liberty";

/** How long to wait for the style before falling back to the plain background. */
export const MAP_STYLE_TIMEOUT_MS = 8_000;

export const BLANK_MAP_STYLE: MapStyle = {
  version: 8,
  sources: {},
  layers: [{ id: "background", type: "background", paint: { "background-color": "#e7edf1" } }],
};

export function mapStyleUrl(): string {
  // Written out in full so that Next.js inlines it into the browser bundle.
  return process.env.NEXT_PUBLIC_MAP_STYLE_URL?.trim() || DEFAULT_MAP_STYLE_URL;
}

function isStyle(value: unknown): value is MapStyle {
  if (value === null || typeof value !== "object") return false;
  const style = value as Record<string, unknown>;
  return style.version === 8 && Array.isArray(style.layers) && style.sources !== null && typeof style.sources === "object";
}

/** The style at `url`, or the plain background (with `fallback: true`) when it cannot be used. */
export async function loadMapStyle(
  url: string,
  fetchImpl: typeof fetch = fetch,
  timeoutMs = MAP_STYLE_TIMEOUT_MS,
): Promise<{ style: MapStyle; fallback: boolean }> {
  try {
    const response = await fetchImpl(url, { signal: AbortSignal.timeout(timeoutMs) });
    if (response.ok) {
      const style: unknown = await response.json();
      if (isStyle(style)) return { style, fallback: false };
    }
    console.warn(`map style ${url} is not usable; showing a plain background`);
  } catch (error) {
    console.warn(`map style ${url} did not load; showing a plain background`, error);
  }
  return { style: BLANK_MAP_STYLE, fallback: true };
}

/** The tambons as GeoJSON for the risk source; `area_id` doubles as the feature id. */
export function riskGeoJson(areas: readonly RiskPolygon[]) {
  return {
    type: "FeatureCollection" as const,
    features: areas.map((area) => ({
      type: "Feature" as const,
      id: area.id,
      geometry: area.geometry,
      properties: { area_id: area.id, tier: area.tier },
    })),
  };
}

/** Colour by tier, from the same palette as the badges. */
function tierColor(key: "fill" | "edge"): ColorExpression {
  return [
    "match",
    ["get", "tier"],
    "low",
    TIER_STYLES.low[key],
    "medium",
    TIER_STYLES.medium[key],
    "high",
    TIER_STYLES.high[key],
    TIER_STYLES.none[key],
  ];
}

/**
 * `base` with the tambon polygons on top: a GeoJSON source and a fill and an outline layer,
 * coloured by tier. A new style is returned; `base` is not changed. Applying it twice
 * replaces the polygons instead of adding them again.
 */
export function withRiskLayers(base: MapStyle, areas: readonly RiskPolygon[]): MapStyle {
  const own = new Set([RISK_FILL_LAYER, RISK_LINE_LAYER]);
  return {
    ...base,
    sources: {
      ...base.sources,
      [RISK_SOURCE_ID]: { type: "geojson", data: riskGeoJson(areas), promoteId: "area_id" },
    },
    layers: [
      ...base.layers.filter((layer) => !own.has(layer.id)),
      {
        id: RISK_FILL_LAYER,
        type: "fill",
        source: RISK_SOURCE_ID,
        paint: { "fill-color": tierColor("fill"), "fill-opacity": 0.5 },
      },
      {
        id: RISK_LINE_LAYER,
        type: "line",
        source: RISK_SOURCE_ID,
        paint: { "line-color": tierColor("edge"), "line-width": 2.5 },
      },
    ],
  };
}
