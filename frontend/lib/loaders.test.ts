import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError, type AreaDetail, type RiskDetail, type RiskHistory, type StatusResponse } from "@/lib/api";
import {
  HISTORY_HOURS,
  loadAreaChoices,
  loadAreaPage,
  loadMapData,
  loadStatusPage,
  parseAreaId,
} from "@/lib/loaders";

const area = { type: "Feature", id: 990101 } as unknown as AreaDetail;
const risk = { area_id: 990101, score: 82 } as unknown as RiskDetail;
const history = { area_id: 990101, items: [] } as unknown as RiskHistory;

const notFound = (detail: string) => new ApiError(404, "Not Found", detail, "http://api.test");
const serverError = () => new ApiError(503, "Service Unavailable", null, "http://api.test");
const offline = () => new TypeError("fetch failed");

beforeEach(() => {
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => {
  vi.restoreAllMocks();
});

describe("parseAreaId", () => {
  it.each([
    ["990101", 990101],
    ["1", 1],
    ["2147483647", 2147483647],
  ])("accepts %s", (raw, id) => {
    expect(parseAreaId(raw)).toBe(id);
  });

  it.each(["0", "2147483648", "-1", "12a", "1.5", "", "99999999999", "%20"])("rejects %j", (raw) => {
    expect(parseAreaId(raw)).toBeNull();
  });
});

describe("loadAreaChoices", () => {
  const feature = (id: number, name: string, simulated = true) => ({
    type: "Feature",
    id,
    geometry: null,
    properties: { area_id: id, name_th: name, district_th: "d", province_th: "p", is_simulated: simulated },
  });

  it("lists the tambons by Thai name with their simulated flag", async () => {
    const result = await loadAreaChoices({
      listAreas: vi.fn().mockResolvedValue({
        type: "FeatureCollection",
        features: [feature(2, "ตำบลข"), feature(1, "ตำบลก", false)],
      }),
    });
    expect(result).toEqual({
      status: "ok",
      areas: [
        { id: 1, name: "ตำบลก", district: "d", province: "p", simulated: false },
        { id: 2, name: "ตำบลข", district: "d", province: "p", simulated: true },
      ],
    });
  });

  it("is unavailable when the backend fails or answers in another shape", async () => {
    expect(await loadAreaChoices({ listAreas: vi.fn().mockRejectedValue(offline()) })).toEqual({
      status: "unavailable",
    });
    expect(await loadAreaChoices({ listAreas: vi.fn().mockResolvedValue({}) })).toEqual({ status: "unavailable" });
    expect(console.error).toHaveBeenCalled();
  });
});

describe("loadMapData", () => {
  it("returns areas and latest scores", async () => {
    const areas = { type: "FeatureCollection", features: [] };
    const latest = { items: [], areas_without_score: [] };
    const result = await loadMapData({
      listAreas: vi.fn().mockResolvedValue(areas),
      getLatestRisk: vi.fn().mockResolvedValue(latest),
    });
    expect(result).toEqual({ status: "ok", areas, latest });
  });

  it.each([
    ["the backend is unreachable", offline],
    ["the backend fails", serverError],
  ])("is unavailable when %s", async (_case, failure) => {
    const result = await loadMapData({
      listAreas: vi.fn().mockRejectedValue(failure()),
      getLatestRisk: vi.fn().mockResolvedValue({ items: [] }),
    });
    expect(result).toEqual({ status: "unavailable" });
    expect(console.error).toHaveBeenCalled();
  });

  it("is unavailable when a response has an unexpected shape", async () => {
    const result = await loadMapData({
      listAreas: vi.fn().mockResolvedValue({ type: "FeatureCollection" }),
      getLatestRisk: vi.fn().mockResolvedValue({ items: [] }),
    });
    expect(result).toEqual({ status: "unavailable" });
  });
});

describe("loadAreaPage", () => {
  function api(overrides: Partial<Record<"getArea" | "getRisk" | "getRiskHistory", () => Promise<unknown>>> = {}) {
    return {
      getArea: vi.fn(overrides.getArea ?? (async () => area)),
      getRisk: vi.fn(overrides.getRisk ?? (async () => risk)),
      getRiskHistory: vi.fn(overrides.getRiskHistory ?? (async () => history)),
    } as unknown as Parameters<typeof loadAreaPage>[0];
  }

  it("loads the area, its score and its history", async () => {
    const client = api();
    await expect(loadAreaPage(client, 990101)).resolves.toEqual({
      status: "ok",
      area,
      risk: { status: "ok", data: risk },
      history: { status: "ok", data: history },
    });
    expect(client.getRiskHistory).toHaveBeenCalledWith(990101, { hours: HISTORY_HOURS });
  });

  it("is not_found for an unknown area", async () => {
    const result = await loadAreaPage(
      api({
        getArea: async () => Promise.reject(notFound("area 1 not found")),
        getRisk: async () => Promise.reject(notFound("area 1 not found")),
      }),
      1,
    );
    expect(result).toEqual({ status: "not_found" });
  });

  it("is unavailable when the area cannot be loaded", async () => {
    const result = await loadAreaPage(api({ getArea: async () => Promise.reject(offline()) }), 990101);
    expect(result).toEqual({ status: "unavailable" });
  });

  it("knows a known area without a score yet", async () => {
    const result = await loadAreaPage(
      api({ getRisk: async () => Promise.reject(notFound("area 990101 has no risk score yet")) }),
      990101,
    );
    expect(result).toMatchObject({ status: "ok", risk: { status: "no_score" } });
  });

  it("keeps the rest of the page when the score or the history fails", async () => {
    const result = await loadAreaPage(
      api({
        getRisk: async () => Promise.reject(serverError()),
        getRiskHistory: async () => Promise.reject(offline()),
      }),
      990101,
    );
    expect(result).toEqual({
      status: "ok",
      area,
      risk: { status: "unavailable" },
      history: { status: "unavailable" },
    });
  });
});

describe("loadStatusPage", () => {
  const statusPayload = {
    mode: "ok",
    components: {},
    data_as_of: "2026-12-20T05:55:00Z",
    checked_at: "2026-12-20T06:00:00Z",
    stale_threshold_minutes: 90,
    computed_at: "2026-12-20T06:00:00Z",
    is_simulated: true,
    sources: [],
    areas: [],
  } as unknown as StatusResponse;

  it("returns ok when /api/v1/status responds", async () => {
    const result = await loadStatusPage({
      getStatus: vi.fn().mockResolvedValue(statusPayload),
      listAreas: vi.fn().mockRejectedValue(offline()),
      getLatestRisk: vi.fn().mockRejectedValue(offline()),
    });
    expect(result).toEqual({ mode: "ok", status: statusPayload, fallbackAreas: [] });
  });

  it.each(["degraded", "down"] as const)("preserves the API's %s mode", async (mode) => {
    const status = { ...statusPayload, mode } as unknown as StatusResponse;
    const result = await loadStatusPage({
      getStatus: vi.fn().mockResolvedValue(status),
      listAreas: vi.fn().mockRejectedValue(offline()),
      getLatestRisk: vi.fn().mockRejectedValue(offline()),
    });
    expect(result).toEqual({ mode, status, fallbackAreas: [] });
  });

  it("falls back to areas and latest risk when /api/v1/status fails", async () => {
    const result = await loadStatusPage({
      getStatus: vi.fn().mockRejectedValue(serverError()),
      listAreas: vi.fn().mockResolvedValue({
        type: "FeatureCollection",
        features: [
          {
            type: "Feature",
            id: 990101,
            geometry: null,
            properties: { area_id: 990101, name_th: "Test Area", district_th: "d", province_th: "p", is_simulated: true },
          },
        ],
      }),
      getLatestRisk: vi.fn().mockResolvedValue({
        items: [{ area_id: 990101, computed_at: "2026-12-20T05:45:00Z", is_stale: false, is_simulated: true }],
      }),
    });
    expect(result.mode).toBe("partial");
    expect(result.status).toBeNull();
    expect(result.fallbackAreas).toEqual([
      {
        area_id: 990101,
        name_th: "Test Area",
        latest_computed_at: "2026-12-20T05:45:00Z",
        is_stale: false,
        is_simulated: true,
      },
    ]);
  });

  it("returns unavailable when every backend call fails", async () => {
    const result = await loadStatusPage({
      getStatus: vi.fn().mockRejectedValue(offline()),
      listAreas: vi.fn().mockRejectedValue(offline()),
      getLatestRisk: vi.fn().mockRejectedValue(offline()),
    });
    expect(result).toEqual({ mode: "unavailable", status: null, fallbackAreas: [] });
  });
});
