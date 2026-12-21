/**
 * What each page needs from the API, with every failure turned into a state the page can
 * explain in Thai instead of crashing (docs/adr/006-frontend-data-and-map.md). The pages pass
 * the server-side client from lib/backend.ts; tests pass a fake one.
 */

import {
  type ApiClient,
  ApiError,
  type AreaCollection,
  type AreaDetail,
  type RiskDetail,
  type RiskHistory,
  type RiskLatestResponse,
  type StatusResponse,
} from "@/lib/api";

/** Hours of history on the area page. */
export const HISTORY_HOURS = 48;

/** Area ids are int4 in the database; the API answers 422 outside 1..2147483647. */
const MAX_AREA_ID = 2_147_483_647;

export type Section<T> = { status: "ok"; data: T } | { status: "unavailable" };

export type MapData =
  | { status: "ok"; areas: AreaCollection; latest: RiskLatestResponse }
  | { status: "unavailable" };

export type RiskSection = Section<RiskDetail> | { status: "no_score" };

export type AreaPageData =
  | { status: "not_found" }
  | { status: "unavailable" }
  | { status: "ok"; area: AreaDetail; risk: RiskSection; history: Section<RiskHistory> };

type FallbackStatusArea = {
  area_id: number;
  name_th: string;
  latest_computed_at: string | null;
  is_stale: boolean;
  is_simulated: boolean;
};

export type StatusPageData =
  | { mode: "ok" | "degraded" | "down"; status: StatusResponse; fallbackAreas: [] }
  | { mode: "partial"; status: null; fallbackAreas: FallbackStatusArea[] }
  | { mode: "unavailable"; status: null; fallbackAreas: [] };

function isNotFound(error: unknown): boolean {
  return error instanceof ApiError && error.status === 404;
}

function report(what: string, error: unknown): void {
  // Server log only; the page shows a Thai message instead.
  console.error(`[api] ${what} failed:`, error instanceof Error ? error.message : error);
}

/** The tambon code in /area/{id}, or null when it cannot be one. */
export function parseAreaId(raw: string): number | null {
  if (!/^\d{1,10}$/.test(raw)) return null;
  const id = Number(raw);
  return id >= 1 && id <= MAX_AREA_ID ? id : null;
}

/** A tambon the onboarding page offers to follow. */
export interface AreaChoice {
  id: number;
  name: string;
  district: string;
  province: string;
  /** A sample tambon (iron rule 2): labelled in the list. */
  simulated: boolean;
}

/** The tambons a device can follow, by name; "unavailable" when they cannot be loaded. */
export async function loadAreaChoices(
  api: Pick<ApiClient, "listAreas">,
): Promise<{ status: "ok"; areas: AreaChoice[] } | { status: "unavailable" }> {
  try {
    const collection = await api.listAreas();
    if (!Array.isArray(collection?.features)) {
      report("area choices", "unexpected response shape");
      return { status: "unavailable" };
    }
    const areas = collection.features
      .map(({ properties }) => ({
        id: properties.area_id,
        name: properties.name_th,
        district: properties.district_th,
        province: properties.province_th,
        simulated: properties.is_simulated,
      }))
      .sort((a, b) => a.name.localeCompare(b.name, "th") || a.id - b.id);
    return { status: "ok", areas };
  } catch (error) {
    report("area choices", error);
    return { status: "unavailable" };
  }
}

/** Boundaries and latest scores for the map. Both are needed; either failing is "unavailable". */
export async function loadMapData(api: Pick<ApiClient, "listAreas" | "getLatestRisk">): Promise<MapData> {
  try {
    const [areas, latest] = await Promise.all([api.listAreas(), api.getLatestRisk()]);
    if (!Array.isArray(areas?.features) || !Array.isArray(latest?.items)) {
      report("map data", "unexpected response shape");
      return { status: "unavailable" };
    }
    return { status: "ok", areas, latest };
  } catch (error) {
    report("map data", error);
    return { status: "unavailable" };
  }
}

/**
 * One area with its latest score and history. The area decides the page: unknown is
 * "not_found", unreachable is "unavailable". The score and the history can each fail on
 * their own without hiding the rest; a 404 on the score of a known area means "no score yet".
 */
export async function loadAreaPage(
  api: Pick<ApiClient, "getArea" | "getRisk" | "getRiskHistory">,
  areaId: number,
  hours = HISTORY_HOURS,
): Promise<AreaPageData> {
  const [area, risk, history] = await Promise.allSettled([
    api.getArea(areaId),
    api.getRisk(areaId),
    api.getRiskHistory(areaId, { hours }),
  ]);

  if (area.status === "rejected") {
    if (isNotFound(area.reason)) return { status: "not_found" };
    report(`area ${areaId}`, area.reason);
    return { status: "unavailable" };
  }

  let riskSection: RiskSection;
  if (risk.status === "fulfilled") {
    riskSection = { status: "ok", data: risk.value };
  } else if (isNotFound(risk.reason)) {
    riskSection = { status: "no_score" };
  } else {
    report(`risk of area ${areaId}`, risk.reason);
    riskSection = { status: "unavailable" };
  }

  let historySection: Section<RiskHistory>;
  if (history.status === "fulfilled" && Array.isArray(history.value?.items)) {
    historySection = { status: "ok", data: history.value };
  } else {
    if (history.status === "rejected") report(`history of area ${areaId}`, history.reason);
    historySection = { status: "unavailable" };
  }

  return { status: "ok", area: area.value, risk: riskSection, history: historySection };
}

/**
 * System status with graceful degradation: when /api/v1/status fails, fall back to
 * /api/v1/areas and /api/v1/risk/latest so the page still renders whatever is reachable.
 */
export async function loadStatusPage(
  api: Pick<ApiClient, "getStatus" | "listAreas" | "getLatestRisk">,
): Promise<StatusPageData> {
  const [statusRes, areasRes, latestRes] = await Promise.allSettled([
    api.getStatus(),
    api.listAreas(),
    api.getLatestRisk(),
  ]);

  if (statusRes.status === "fulfilled") {
    return { mode: statusRes.value.mode, status: statusRes.value, fallbackAreas: [] };
  }
  report("status", statusRes.reason);

  const areas = areasRes.status === "fulfilled" && Array.isArray(areasRes.value?.features)
    ? areasRes.value.features
    : null;
  const latestMap = new Map<number, { computed_at: string; is_stale: boolean; is_simulated: boolean }>();
  if (latestRes.status === "fulfilled" && Array.isArray(latestRes.value?.items)) {
    for (const item of latestRes.value.items) {
      latestMap.set(item.area_id, {
        computed_at: item.computed_at,
        is_stale: item.is_stale,
        is_simulated: item.is_simulated,
      });
    }
  } else if (latestRes.status === "rejected") {
    report("latest risk fallback", latestRes.reason);
  }

  if (areas) {
    return {
      mode: "partial",
      status: null,
      fallbackAreas: areas.map(({ properties }) => {
        const risk = latestMap.get(properties.area_id);
        return {
          area_id: properties.area_id,
          name_th: properties.name_th,
          latest_computed_at: risk?.computed_at ?? null,
          is_stale: risk?.is_stale ?? true,
          is_simulated: risk?.is_simulated ?? properties.is_simulated,
        };
      }),
    };
  }

  if (areasRes.status === "rejected") {
    report("areas fallback", areasRes.reason);
  }
  return { mode: "unavailable", status: null, fallbackAreas: [] };
}
