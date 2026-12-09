"use client";

import "maplibre-gl/dist/maplibre-gl.css";

import type { GeoJSONSource, Map as MapLibreMap, MapLayerMouseEvent, Marker } from "maplibre-gl";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

import { ClockIcon, FlaskIcon, IncompleteIcon, TierIcon } from "@/components/icons";
import type { Bounds, LngLat } from "@/lib/geo";
import { t } from "@/lib/i18n";
import {
  BLANK_MAP_STYLE,
  loadMapStyle,
  mapStyleUrl,
  RISK_FILL_LAYER,
  RISK_SOURCE_ID,
  type RiskPolygon,
  riskGeoJson,
  withRiskLayers,
} from "@/lib/map-style";
import { TIER_STYLES } from "@/lib/tier";

/** One tambon as the map draws it. Everything is prepared on the server; nothing is computed here. */
export interface RiskMapArea extends RiskPolygon {
  name: string;
  /** Stored score, or null when the area has no score yet. */
  score: number | null;
  isStale: boolean;
  isIncomplete: boolean;
  /** The score or the tambon is simulated (iron rule 2). */
  isSimulated: boolean;
  labelPoint: LngLat | null;
}

type Status = "loading" | "ready" | "unavailable";

/** Room around the areas for their labels, and on the right for the zoom buttons. */
const FIT_PADDING = { top: 48, bottom: 48, left: 48, right: 72 };
/** Without areas to frame, show the Bangkok area. */
const DEFAULT_CENTER: LngLat = [100.55, 13.75];

function areaHref(id: number): string {
  return `/area/${id}`;
}

/** MapLibre's built-in control texts, in Thai. */
function mapLocale(): Record<string, string> {
  return {
    "Map.Title": t("map.label"),
    "NavigationControl.ZoomIn": t("map.zoomIn"),
    "NavigationControl.ZoomOut": t("map.zoomOut"),
    "AttributionControl.ToggleAttribution": t("map.attribution"),
    "CooperativeGesturesHandler.MobileHelpText": t("map.twoFingers"),
    "CooperativeGesturesHandler.WindowsHelpText": t("map.ctrlScroll"),
    "CooperativeGesturesHandler.MacHelpText": t("map.cmdScroll"),
  };
}

/**
 * The label pinned on each tambon: tier icon and score, the tier word, a "simulated" tag, and
 * icons for stale or incomplete data. Neighbouring tambons are small, so it stays narrow; the
 * name and every warning in words are in the link's label, and the list under the map and
 * the notices above it say the same in full.
 */
function AreaMarker({ area }: { area: RiskMapArea }) {
  const style = TIER_STYLES[area.tier];
  const label = [
    area.score === null
      ? t("map.markerLabelNoScore", { name: area.name })
      : t("map.markerLabel", { name: area.name, tier: t(style.labelKey), score: area.score }),
    area.isSimulated ? t("badge.simulated") : null,
    area.isStale ? t("badge.stale") : null,
    area.isIncomplete ? t("badge.incomplete") : null,
  ]
    .filter(Boolean)
    .join(" ");
  return (
    <Link
      href={areaHref(area.id)}
      aria-label={label}
      data-testid="map-marker"
      data-area-id={area.id}
      data-tier={area.tier}
      data-simulated={area.isSimulated}
      className="flex min-h-11 min-w-11 flex-col items-center justify-center rounded-xl border-2 px-2 py-1 font-bold leading-tight shadow-lg"
      style={{ backgroundColor: style.fill, color: style.ink, borderColor: style.edge }}
    >
      <span className="flex items-center gap-1 whitespace-nowrap text-base">
        <TierIcon tier={area.tier} />
        {area.score !== null && (
          <span data-testid="marker-score" className="tabular-nums">
            {area.score}
          </span>
        )}
      </span>
      <span data-testid="marker-tier" className="whitespace-nowrap text-sm">
        {t(style.shortKey)}
      </span>
      {area.isSimulated && (
        <span
          data-testid="marker-simulated"
          className="mt-0.5 flex items-center gap-1 whitespace-nowrap rounded bg-violet-700 px-1 text-sm text-white"
        >
          <FlaskIcon className="size-4" />
          {t("badge.simulatedShort")}
        </span>
      )}
      {(area.isStale || area.isIncomplete) && (
        <span className="mt-0.5 flex items-center gap-1 rounded bg-white px-1 text-slate-900">
          {area.isStale && <ClockIcon className="size-4" />}
          {area.isIncomplete && <IncompleteIcon className="size-4" />}
        </span>
      )}
    </Link>
  );
}

/**
 * Tambon polygons coloured by tier on a MapLibre map, with a label on each tambon that links
 * to its detail page. The page shows the same areas as a list under the map, so the map is a
 * convenience: without WebGL it says so and the list still works.
 *
 * The polygons are part of the style the map starts with (lib/map-style.ts withRiskLayers),
 * so they show as soon as the style is read ("style.load"), even while basemap tiles are slow
 * or failing; MapLibre's "load" event would wait for every basemap tile and the sprite.
 */
export function RiskMap({ areas, bounds }: { areas: RiskMapArea[]; bounds: Bounds | null }) {
  const containerRef = useRef<HTMLDivElement>(null);
  const mapRef = useRef<MapLibreMap | null>(null);
  const markersRef = useRef(new Map<number, Marker>());
  const latestAreas = useRef(areas);
  const [status, setStatus] = useState<Status>("loading");
  const [hosts, setHosts] = useState<ReadonlyMap<number, HTMLElement>>(() => new Map());
  const router = useRouter();

  // Create the map once. Areas arriving later (a refresh) are applied by the effect below.
  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;
    let cancelled = false;
    let map: MapLibreMap | null = null;
    const markers = markersRef.current;

    (async () => {
      let maplibre: typeof import("maplibre-gl");
      try {
        maplibre = await import("maplibre-gl");
        // Where Turbopack puts MapLibre's web worker (MapLibre docs, "Turbopack/Next.js").
        maplibre.setWorkerUrl(new URL("maplibre-gl/dist/maplibre-gl-worker.mjs", import.meta.url).toString());
      } catch (error) {
        console.warn("map library did not load", error);
        if (!cancelled) setStatus("unavailable");
        return;
      }
      const { style, fallback } = await loadMapStyle(mapStyleUrl());
      if (cancelled) return;

      try {
        map = new maplibre.Map({
          container,
          style: withRiskLayers(style, latestAreas.current),
          ...(bounds ? { bounds, fitBoundsOptions: { padding: FIT_PADDING, maxZoom: 14 } } : { center: DEFAULT_CENTER, zoom: 9 }),
          // One finger scrolls the page past the map on phones; two fingers move the map.
          cooperativeGestures: true,
          dragRotate: false,
          pitchWithRotate: false,
          touchPitch: false,
          locale: mapLocale(),
        });
      } catch (error) {
        // Most often: no WebGL on this device or browser.
        console.warn("map could not start", error);
        setStatus("unavailable");
        return;
      }
      mapRef.current = map;
      map.touchZoomRotate.disableRotation();
      map.addControl(new maplibre.NavigationControl({ showCompass: false }), "top-right");

      let styleLoaded = false;
      let blankStyle = fallback;
      map.on("style.load", () => {
        styleLoaded = true;
        if (!cancelled) setStatus("ready");
      });
      map.on("error", (event) => {
        // Basemap tile and sprite errors land here too; the polygons do not depend on them.
        console.warn("map error", event.error);
        if (styleLoaded || blankStyle) return;
        // An error before the style loaded: MapLibre refused the style, and a refused style
        // never loads. Swap in the plain background, outside MapLibre's own event handling.
        blankStyle = true;
        window.setTimeout(() => {
          if (!cancelled && !styleLoaded && map) {
            console.warn("map style refused; showing a plain background");
            map.setStyle(withRiskLayers(BLANK_MAP_STYLE, latestAreas.current), { diff: false });
          }
        }, 0);
      });

      const elements = new Map<number, HTMLElement>();
      for (const area of latestAreas.current) {
        if (!area.labelPoint) continue;
        const element = document.createElement("div");
        markers.set(area.id, new maplibre.Marker({ element, anchor: "center" }).setLngLat(area.labelPoint).addTo(map));
        elements.set(area.id, element);
      }
      setHosts(elements);

      map.on("click", RISK_FILL_LAYER, (event: MapLayerMouseEvent) => {
        // A tap on a label is handled by its link.
        if ((event.originalEvent.target as Element | null)?.closest?.(".maplibregl-marker")) return;
        const id = Number(event.features?.[0]?.properties?.area_id);
        if (Number.isInteger(id)) router.push(areaHref(id));
      });
      map.on("mouseenter", RISK_FILL_LAYER, () => {
        if (map) map.getCanvas().style.cursor = "pointer";
      });
      map.on("mouseleave", RISK_FILL_LAYER, () => {
        if (map) map.getCanvas().style.cursor = "";
      });
    })();

    return () => {
      cancelled = true;
      for (const marker of markers.values()) marker.remove();
      markers.clear();
      map?.remove();
      mapRef.current = null;
      // Next.js hides a page it navigates away from (React Activity) and runs this cleanup;
      // when the page is shown again the effect builds a new map from the start.
      setHosts(new Map());
      setStatus("loading");
    };
    // The map is created once per mount; the parent remounts it when the set of areas changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // New scores from a refresh: recolour and move labels without rebuilding the map.
  useEffect(() => {
    latestAreas.current = areas;
    const map = mapRef.current;
    if (status !== "ready" || !map) return;
    (map.getSource(RISK_SOURCE_ID) as GeoJSONSource | undefined)?.setData(riskGeoJson(areas));
    for (const area of areas) {
      if (area.labelPoint) markersRef.current.get(area.id)?.setLngLat(area.labelPoint);
    }
  }, [areas, status]);

  return (
    <div className="relative">
      <div
        ref={containerRef}
        data-testid="risk-map"
        data-map-status={status}
        className="h-[55vh] max-h-[34rem] min-h-72 w-full bg-slate-200"
      />
      {status !== "ready" && (
        <p
          role="status"
          className="absolute inset-x-4 top-1/2 -translate-y-1/2 rounded-xl bg-white/95 p-3 text-center font-bold text-slate-900 shadow"
        >
          {status === "loading" ? t("map.loading") : t("map.unavailable")}
        </p>
      )}
      {areas.map((area) => {
        const host = hosts.get(area.id);
        return host ? createPortal(<AreaMarker area={area} />, host, String(area.id)) : null;
      })}
    </div>
  );
}
