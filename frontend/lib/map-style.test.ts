import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  BLANK_MAP_STYLE,
  DEFAULT_MAP_STYLE_URL,
  loadMapStyle,
  mapStyleUrl,
  RISK_FILL_LAYER,
  RISK_LINE_LAYER,
  RISK_SOURCE_ID,
  riskGeoJson,
  withRiskLayers,
} from "@/lib/map-style";
import { TIER_STYLES } from "@/lib/tier";

const style = { version: 8, sources: { osm: { type: "vector", url: "https://tiles.test" } }, layers: [] };

beforeEach(() => {
  vi.spyOn(console, "warn").mockImplementation(() => {});
});
afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllEnvs();
});

describe("mapStyleUrl", () => {
  it("defaults to OpenFreeMap liberty", () => {
    vi.stubEnv("NEXT_PUBLIC_MAP_STYLE_URL", "");
    expect(mapStyleUrl()).toBe(DEFAULT_MAP_STYLE_URL);
  });

  it("uses NEXT_PUBLIC_MAP_STYLE_URL", () => {
    vi.stubEnv("NEXT_PUBLIC_MAP_STYLE_URL", " http://localhost:3101/map-style.json ");
    expect(mapStyleUrl()).toBe("http://localhost:3101/map-style.json");
  });
});

describe("loadMapStyle", () => {
  it("returns a valid style", async () => {
    const fetch = vi.fn<typeof globalThis.fetch>(async () => Response.json(style));
    await expect(loadMapStyle("https://style.test", fetch)).resolves.toEqual({ style, fallback: false });
  });

  it.each([
    ["an error status", async () => new Response("nope", { status: 404 })],
    ["a body that is not JSON", async () => new Response("<html>")],
    ["JSON that is not a style", async () => Response.json({ version: 7 })],
    [
      "a network failure",
      async (): Promise<Response> => {
        throw new TypeError("fetch failed");
      },
    ],
  ])("falls back to a plain background on %s", async (_case, respond) => {
    const result = await loadMapStyle("https://style.test", vi.fn<typeof globalThis.fetch>(respond));
    expect(result).toEqual({ style: BLANK_MAP_STYLE, fallback: true });
  });

  it("falls back when the style takes too long", async () => {
    const fetch = vi.fn<typeof globalThis.fetch>(
      (_url, init) =>
        new Promise((_resolve, reject) => {
          init?.signal?.addEventListener("abort", () => reject(init.signal?.reason));
        }),
    );
    await expect(loadMapStyle("https://style.test", fetch, 10)).resolves.toMatchObject({ fallback: true });
  });
});

describe("withRiskLayers", () => {
  const areas = [
    {
      id: 990101,
      tier: "high" as const,
      geometry: { type: "MultiPolygon" as const, coordinates: [[[[100.6, 13.2], [100.63, 13.2], [100.6, 13.23], [100.6, 13.2]]]] },
    },
    { id: 990103, tier: "none" as const, geometry: { type: "MultiPolygon" as const, coordinates: [] } },
  ];
  const basemap = {
    version: 8 as const,
    sources: { osm: { type: "vector" as const, url: "https://tiles.test" } },
    layers: [
      { id: "background", type: "background" as const },
      { id: "water", type: "fill" as const, source: "osm", "source-layer": "water" },
    ],
  };

  it("puts the tambon polygons into the style itself, on top of the basemap", () => {
    // Part of the style from the start, so they draw as soon as the style is read, without
    // waiting for basemap tiles or the sprite (MapLibre's "load" event waits for both).
    const style = withRiskLayers(basemap, areas);
    expect(Object.keys(style.sources)).toEqual(["osm", RISK_SOURCE_ID]);
    expect(style.layers.map((layer) => layer.id)).toEqual(["background", "water", RISK_FILL_LAYER, RISK_LINE_LAYER]);
    expect(style.sources[RISK_SOURCE_ID]).toMatchObject({
      type: "geojson",
      promoteId: "area_id",
      data: {
        type: "FeatureCollection",
        features: [
          { id: 990101, properties: { area_id: 990101, tier: "high" }, geometry: areas[0].geometry },
          { id: 990103, properties: { area_id: 990103, tier: "none" } },
        ],
      },
    });
  });

  it("colours each tier from the shared palette", () => {
    const fill = withRiskLayers(basemap, areas).layers.find((layer) => layer.id === RISK_FILL_LAYER);
    expect(JSON.stringify(fill)).toContain(TIER_STYLES.high.fill);
    expect(JSON.stringify(fill)).toContain(TIER_STYLES.none.fill);
  });

  it("works on the plain background and does not change the style it is given", () => {
    const before = structuredClone(BLANK_MAP_STYLE);
    const style = withRiskLayers(BLANK_MAP_STYLE, areas);
    expect(style.layers.map((layer) => layer.id)).toEqual(["background", RISK_FILL_LAYER, RISK_LINE_LAYER]);
    expect(BLANK_MAP_STYLE).toEqual(before);
  });

  it("replaces its own source and layers instead of adding them twice", () => {
    const twice = withRiskLayers(withRiskLayers(basemap, areas), areas.slice(0, 1));
    expect(twice.layers.filter((layer) => layer.id === RISK_FILL_LAYER)).toHaveLength(1);
    expect(twice.layers.filter((layer) => layer.id === RISK_LINE_LAYER)).toHaveLength(1);
    expect(riskGeoJson(areas.slice(0, 1))).toEqual(
      (twice.sources[RISK_SOURCE_ID] as { data: unknown }).data,
    );
  });
});
