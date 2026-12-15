/**
 * API responses served by e2e/mock-api.mjs. They are typed with the types generated from the
 * backend's OpenAPI (lib/api.ts), so `pnpm typecheck` fails when they drift from the real API.
 *
 * Three simulated sample tambons and one with real data, as seen at NOW:
 *   990101  high (100): compound event, capped, fresh data, 48 h of history with a gap
 *   990102  medium (55): tide data stale and estimated, compound rule not evaluated
 *   990103  no score yet
 *   990104  low (14), NOT simulated: proves the "simulated" labels come from the data, and
 *           gives the map the mixed case of real and simulated tambons side by side
 * 990199 makes every endpoint fail with 503 (the "backend unavailable" state).
 * Alerts in force (urgent 990101, advance 990102 stale) are served only on request: see
 * ALERTS_HEADER below.
 *
 * This file is run by Node directly (type stripping), so it uses only erasable TypeScript.
 */

import type {
  ActiveAlert,
  ActiveAlerts,
  AreaCollection,
  AreaDetail,
  RiskComponents,
  RiskDetail,
  RiskHistory,
  RiskHistoryItem,
  RiskLatestResponse,
  RiskSummary,
} from "../lib/api";

export const NOW = "2026-12-09T10:07:00Z";
export const COMPUTED_AT = "2026-12-09T10:02:00Z"; // 17:02 in Bangkok
export const STALE_COMPUTED_AT = "2026-12-09T08:20:00Z"; // 15:20 in Bangkok
export const FAILING_AREA_ID = 990199;

const HOUR = 60 * 60 * 1000;

function square(west: number, south: number, size = 0.03): AreaDetail["geometry"] {
  return {
    type: "MultiPolygon",
    coordinates: [
      [
        [
          [west, south],
          [west + size, south],
          [west + size, south + size],
          [west, south + size],
          [west, south],
        ],
      ],
    ],
  };
}

const AREAS: AreaDetail[] = [
  {
    type: "Feature",
    id: 990101,
    computed_at: NOW,
    is_simulated: true,
    geometry: square(100.6, 13.2),
    properties: {
      computed_at: NOW,
      area_id: 990101,
      name_th: "ตำบลสมมติหนึ่ง",
      district_th: "อำเภอสมมติ",
      province_th: "จังหวัดสมมติ",
      is_simulated: true,
      cn: 83,
      soil_group: "C",
      elevation_pctile: 0.15,
      drain_capacity_mm_hr: 40,
      bank_height_m: 1.8,
      exposure: 0.8,
      tide_station_id: "MOCK-TIDE-1",
      canal_station_id: "MOCK-CANAL-1",
    },
  },
  {
    type: "Feature",
    id: 990102,
    computed_at: NOW,
    is_simulated: true,
    geometry: square(100.63, 13.2),
    properties: {
      computed_at: NOW,
      area_id: 990102,
      name_th: "ตำบลสมมติสอง",
      district_th: "อำเภอสมมติ",
      province_th: "จังหวัดสมมติ",
      is_simulated: true,
      cn: 78,
      soil_group: "B",
      elevation_pctile: 0.4,
      drain_capacity_mm_hr: 50,
      bank_height_m: 2,
      exposure: 0.4,
      tide_station_id: "MOCK-TIDE-1",
      canal_station_id: null,
    },
  },
  {
    type: "Feature",
    id: 990103,
    computed_at: NOW,
    is_simulated: true,
    geometry: square(100.6, 13.17),
    properties: {
      computed_at: NOW,
      area_id: 990103,
      name_th: "ตำบลสมมติสาม",
      district_th: "อำเภอสมมติ",
      province_th: "จังหวัดสมมติ",
      is_simulated: true,
      cn: 80,
      soil_group: "C",
      elevation_pctile: 0.5,
      drain_capacity_mm_hr: 45,
      bank_height_m: 1.5,
      exposure: 0.5,
      tide_station_id: null,
      canal_station_id: null,
    },
  },
  {
    type: "Feature",
    id: 990104,
    computed_at: NOW,
    is_simulated: false,
    geometry: square(100.63, 13.17),
    properties: {
      computed_at: NOW,
      area_id: 990104,
      name_th: "ตำบลทดสอบข้อมูลจริง",
      district_th: "อำเภอสมมติ",
      province_th: "จังหวัดสมมติ",
      is_simulated: false,
      cn: 75,
      soil_group: "B",
      elevation_pctile: 0.7,
      drain_capacity_mm_hr: 60,
      bank_height_m: 2.2,
      exposure: 0.5,
      tide_station_id: "TIDE-1",
      canal_station_id: "CANAL-1",
    },
  },
];

export const AREA_COLLECTION: AreaCollection = {
  type: "FeatureCollection",
  computed_at: NOW,
  is_simulated: AREAS.some((area) => area.is_simulated),
  features: AREAS.map(({ type, id, geometry, properties, computed_at }) => ({
    type,
    id,
    computed_at,
    is_simulated: properties.is_simulated,
    geometry,
    properties: {
      computed_at: properties.computed_at,
      area_id: properties.area_id,
      name_th: properties.name_th,
      district_th: properties.district_th,
      province_th: properties.province_th,
      is_simulated: properties.is_simulated,
    },
  })),
};

export const AREA_DETAILS: Record<number, AreaDetail> = Object.fromEntries(AREAS.map((area) => [area.id, area]));

const ok = (source = "mock") => ({ status: "ok" as const, is_simulated: true, source });

const HIGH_COMPONENTS: RiskComponents = {
  engine_version: "rules-1.1.0",
  inputs: { rain_mm: 354.8, rain_intensity_mm_hr: 90, tide_max_next6h_m: 1.9, tide_pctile: 1, canal_level_m: 2.805 },
  area: { cn: 83, exposure: 0.8, bank_height_m: 1.8, elevation_pctile: 0.15, drain_capacity_mm_hr: 40 },
  derived: {
    runoff_mm: 299.2,
    runoff_ratio: 1.99,
    drainage_ratio: 2.25,
    tide_ratio: 0.95,
    canal_ratio: 1.558,
    retention_mm: 52.02,
    initial_abstraction_mm: 10.4,
  },
  factors: {
    runoff: { value: 1, weight: 0.3, contribution: 0.3, source: "observed" },
    drainage: { value: 1, weight: 0.25, contribution: 0.25, source: "observed" },
    tide: { value: 0.95, weight: 0.2, contribution: 0.19, source: "observed" },
    canal: { value: 1, weight: 0.15, contribution: 0.15, source: "observed" },
    lowland: { value: 0.85, weight: 0.1, contribution: 0.085, source: "area" },
  },
  hazard: 0.975,
  exposure_multiplier: 0.94,
  base_score: 92,
  compound: {
    evaluated: true,
    triggered: true,
    bonus: 15,
    tide_pctile: 1,
    tide_pctile_min: 0.8,
    drainage_ratio: 2.25,
    drainage_ratio_min: 1,
  },
  score: 100,
  max_score: 100,
  capped: true,
  tiers: { medium_min: 40, high_min: 70 },
  missing_inputs: [],
  rejected_inputs: [],
  input_sources: {
    rain_mm: ok(),
    rain_intensity_mm_hr: ok(),
    tide_max_next6h_m: ok(),
    tide_pctile: ok(),
    canal_level_m: ok(),
  },
};

const STALE_TIDE = ["tide_max_next6h_m", "tide_pctile"];

const MEDIUM_COMPONENTS: RiskComponents = {
  ...HIGH_COMPONENTS,
  inputs: { rain_mm: 150, rain_intensity_mm_hr: 40, tide_max_next6h_m: null, tide_pctile: null, canal_level_m: 0.9 },
  area: { cn: 78, exposure: 0.4, bank_height_m: 2, elevation_pctile: 0.4, drain_capacity_mm_hr: 50 },
  derived: {
    runoff_mm: 70,
    runoff_ratio: 0.47,
    drainage_ratio: 0.8,
    tide_ratio: null,
    canal_ratio: 0.45,
    retention_mm: 71.6,
    initial_abstraction_mm: 14.3,
  },
  factors: {
    runoff: { value: 0.47, weight: 0.3, contribution: 0.141, source: "observed" },
    drainage: { value: 0.8, weight: 0.25, contribution: 0.2, source: "observed" },
    tide: { value: 0.5, weight: 0.2, contribution: 0.1, source: "fallback" },
    canal: { value: 0.45, weight: 0.15, contribution: 0.0675, source: "observed" },
    lowland: { value: 0.6, weight: 0.1, contribution: 0.06, source: "area" },
  },
  hazard: 0.5685,
  exposure_multiplier: 0.82,
  base_score: 47,
  compound: {
    evaluated: false,
    triggered: false,
    bonus: 15,
    tide_pctile: null,
    tide_pctile_min: 0.8,
    drainage_ratio: 0.8,
    drainage_ratio_min: 1,
  },
  score: 55,
  capped: false,
  missing_inputs: STALE_TIDE,
  input_sources: {
    ...HIGH_COMPONENTS.input_sources,
    tide_max_next6h_m: { status: "stale", is_simulated: true, source: "mock" },
    tide_pctile: { status: "stale", is_simulated: true, source: "mock" },
  },
};

const HIGH: RiskSummary = {
  area_id: 990101,
  name_th: "ตำบลสมมติหนึ่ง",
  score: 100,
  tier: "high",
  computed_at: COMPUTED_AT,
  valid_for: COMPUTED_AT,
  compound_flag: true,
  is_simulated: true,
  is_stale: false,
  stale_inputs: [],
  missing_inputs: [],
  engine_version: "rules-1.1.0",
};

const MEDIUM: RiskSummary = {
  area_id: 990102,
  name_th: "ตำบลสมมติสอง",
  score: 55,
  tier: "medium",
  computed_at: STALE_COMPUTED_AT,
  valid_for: STALE_COMPUTED_AT,
  compound_flag: false,
  is_simulated: true,
  is_stale: true,
  stale_inputs: STALE_TIDE,
  missing_inputs: STALE_TIDE,
  engine_version: "rules-1.1.0",
};

const real = (source: string) => ({ status: "ok" as const, is_simulated: false, source });

const LOW_REAL_COMPONENTS: RiskComponents = {
  ...HIGH_COMPONENTS,
  inputs: { rain_mm: 12, rain_intensity_mm_hr: 6, tide_max_next6h_m: 0.7, tide_pctile: 0.35, canal_level_m: 0.6 },
  area: { cn: 75, exposure: 0.5, bank_height_m: 2.2, elevation_pctile: 0.7, drain_capacity_mm_hr: 60 },
  derived: {
    runoff_mm: 0,
    runoff_ratio: 0,
    drainage_ratio: 0.1,
    tide_ratio: 0.35,
    canal_ratio: 0.273,
    retention_mm: 84.67,
    initial_abstraction_mm: 16.93,
  },
  factors: {
    runoff: { value: 0, weight: 0.3, contribution: 0, source: "observed" },
    drainage: { value: 0.1, weight: 0.25, contribution: 0.025, source: "observed" },
    tide: { value: 0.35, weight: 0.2, contribution: 0.07, source: "observed" },
    canal: { value: 0.273, weight: 0.15, contribution: 0.041, source: "observed" },
    lowland: { value: 0.3, weight: 0.1, contribution: 0.03, source: "area" },
  },
  hazard: 0.166,
  exposure_multiplier: 0.85,
  base_score: 14,
  compound: {
    evaluated: true,
    triggered: false,
    bonus: 15,
    tide_pctile: 0.35,
    tide_pctile_min: 0.8,
    drainage_ratio: 0.1,
    drainage_ratio_min: 1,
  },
  score: 14,
  capped: false,
  missing_inputs: [],
  input_sources: {
    rain_mm: real("tmd"),
    rain_intensity_mm_hr: real("tmd"),
    tide_max_next6h_m: real("tide"),
    tide_pctile: real("tide"),
    canal_level_m: real("thaiwater"),
  },
};

const LOW_REAL: RiskSummary = {
  area_id: 990104,
  name_th: "ตำบลทดสอบข้อมูลจริง",
  score: 14,
  tier: "low",
  computed_at: COMPUTED_AT,
  valid_for: COMPUTED_AT,
  compound_flag: false,
  is_simulated: false,
  is_stale: false,
  stale_inputs: [],
  missing_inputs: [],
  engine_version: "rules-1.1.0",
};

export const RISK_LATEST: RiskLatestResponse = {
  checked_at: NOW,
  stale_threshold_minutes: 90,
  computed_at: COMPUTED_AT,
  is_simulated: true,
  items: [HIGH, MEDIUM, LOW_REAL],
  areas_without_score: [990103],
};

export const RISK_DETAILS: Record<number, RiskDetail> = {
  990101: { ...HIGH, data_version: "obs-e2e-high", components: HIGH_COMPONENTS },
  990102: { ...MEDIUM, data_version: "obs-e2e-medium", components: MEDIUM_COMPONENTS },
  990104: { ...LOW_REAL, data_version: "obs-e2e-low-real", components: LOW_REAL_COMPONENTS },
};

function tierOf(score: number): RiskHistoryItem["tier"] {
  return score >= 70 ? "high" : score >= 40 ? "medium" : "low";
}

/** Hourly scores over 48 h ending at `last`, skipping `gap` hours ago, with `incomplete` hours ago flagged. */
function hourly(
  last: string,
  scoreAt: (hoursAgo: number) => number,
  gap: number[],
  incomplete: number[],
  simulated = true,
): RiskHistoryItem[] {
  const end = Date.parse(last);
  const items: RiskHistoryItem[] = [];
  for (let hoursAgo = 47; hoursAgo >= 0; hoursAgo--) {
    if (gap.includes(hoursAgo)) continue;
    const at = new Date(end - hoursAgo * HOUR).toISOString();
    const score = scoreAt(hoursAgo);
    const missing = incomplete.includes(hoursAgo) ? STALE_TIDE : [];
    items.push({
      computed_at: at,
      valid_for: at,
      score,
      tier: tierOf(score),
      compound_flag: score >= 85,
      is_simulated: simulated,
      engine_version: "rules-1.1.0",
      stale_inputs: missing,
      missing_inputs: missing,
    });
  }
  return items;
}

function history(areaId: number, items: RiskHistoryItem[]): RiskHistory {
  return {
    area_id: areaId,
    computed_at: items.length ? items[items.length - 1].computed_at : NOW,
    is_simulated: items.some((item) => item.is_simulated),
    hours: 48,
    since: new Date(Date.parse(NOW) - 48 * HOUR).toISOString(),
    until: NOW,
    items,
  };
}

export const RISK_HISTORY: Record<number, RiskHistory> = {
  990101: history(
    990101,
    hourly(COMPUTED_AT, (ago) => Math.max(15, Math.min(100, Math.round(100 - ago * 2.2))), [20, 21, 22], [30, 31]),
  ),
  990102: history(990102, hourly(STALE_COMPUTED_AT, (ago) => (ago === 0 ? 55 : 35 + (ago % 5) * 4), [], [0, 1, 2])),
  990103: history(990103, []),
  990104: history(990104, hourly(COMPUTED_AT, (ago) => 10 + (ago % 4) * 2, [], [], false)),
};

// ---------------------------------------------------------------------------------------
// Alerts and push (Phase 6). The mock API serves ACTIVE_ALERTS only to requests with the
// header ALERTS_HEADER (tests set it with page.setExtraHTTPHeaders; Next.js passes it on
// through its /api/v1 rewrite), so the other tests see no alert banner.

export const ALERTS_HEADER = "x-e2e-alerts";

const HIGH_ACTIONS = [
  "ย้ายของมีค่า ยาประจำตัว และเอกสารสำคัญขึ้นที่สูง",
  "ปิดสวิตช์ไฟและแก๊สในจุดที่น้ำอาจท่วมถึง",
  "ห้ามเดินหรือขับรถผ่านทางน้ำไหล",
  "ติดตามและปฏิบัติตามประกาศทางการอย่างใกล้ชิด",
];
const MEDIUM_ACTIONS = [
  "เตรียมไฟฉาย แบตเตอรี่สำรอง น้ำดื่ม และอาหารแห้ง",
  "เก็บเอกสารสำคัญและยาประจำตัวไว้ในถุงกันน้ำ",
  "ติดตามประกาศทางการ",
];

/** Urgent, simulated, fresh: the full-screen banner. */
export const URGENT_ALERT: ActiveAlert = {
  id: 12,
  area_id: 990101,
  name_th: "ตำบลสมมติหนึ่ง",
  tier: "high",
  message_th:
    "ย้ายของมีค่า ยา และเอกสารสำคัญขึ้นที่สูงทันที และโปรดปฏิบัติตามประกาศทางการ ความเสี่ยงน้ำท่วม 100/100 อาจเกิดน้ำท่วมใน 1-3 ชั่วโมง (อัปเดต 17:02 น.)",
  actions_th: HIGH_ACTIONS,
  created_at: "2026-12-09T10:02:00Z",
  sent_at: "2026-12-09T10:05:00Z",
  risk_score_id: 501,
  computed_at: COMPUTED_AT,
  is_simulated: true,
  is_stale: false,
};

/** Advance, simulated, stale: the yellow card. */
export const ADVANCE_ALERT: ActiveAlert = {
  id: 9,
  area_id: 990102,
  name_th: "ตำบลสมมติสอง",
  tier: "medium",
  message_th:
    "โปรดเตรียมพร้อมตามรายการเตรียมตัว และติดตามประกาศทางการ ความเสี่ยงน้ำท่วม 55/100 อาจมีฝนหนักในราว 1 วันข้างหน้า (อัปเดต 15:20 น.)",
  actions_th: MEDIUM_ACTIONS,
  created_at: STALE_COMPUTED_AT,
  sent_at: STALE_COMPUTED_AT,
  risk_score_id: 402,
  computed_at: STALE_COMPUTED_AT,
  is_simulated: true,
  is_stale: true,
};

/** The alerts the scores above would have raised: urgent 990101 and advance 990102. */
export const ACTIVE_ALERTS: ActiveAlerts = {
  checked_at: NOW,
  computed_at: COMPUTED_AT,
  is_simulated: true,
  items: [URGENT_ALERT, ADVANCE_ALERT],
};

export const NO_ACTIVE_ALERTS: ActiveAlerts = {
  checked_at: NOW,
  computed_at: NOW,
  is_simulated: false,
  items: [],
};

/** A real-looking VAPID public key (65-byte P-256 point, base64url). */
export const E2E_VAPID_PUBLIC_KEY =
  "BNXkhwwHDiDEdH3DLSg8C5Agq1zElIvPkdOv-6l0eZbRVNnc2uLuBZu-XNIPA8Q4i4LkaBQiOh8Ki1xqfq5nTWM";

/** A blank MapLibre style: the e2e tests need no internet. */
export const BLANK_STYLE = {
  version: 8,
  sources: {},
  layers: [{ id: "background", type: "background", paint: { "background-color": "#e7edf1" } }],
};

/** The mock API as the browser reaches it (playwright.config.ts). */
const MOCK_ORIGIN = "http://localhost:3101";

/** A basemap style that loads, but whose tiles and sprite never answer (mock-api.mjs /hang/). */
export const HANGING_BASEMAP_STYLE = {
  version: 8,
  sprite: `${MOCK_ORIGIN}/hang/sprite`,
  sources: { basemap: { type: "vector", tiles: [`${MOCK_ORIGIN}/hang/tiles/{z}/{x}/{y}.pbf`], maxzoom: 14 } },
  layers: [
    { id: "background", type: "background", paint: { "background-color": "#e7edf1" } },
    { id: "water", type: "fill", source: "basemap", "source-layer": "water", paint: { "fill-color": "#9cc0e0" } },
  ],
};

/** A basemap style that loads, but whose tile server answers 404 to every tile. */
export const MISSING_TILES_STYLE = {
  version: 8,
  sources: { basemap: { type: "vector", tiles: [`${MOCK_ORIGIN}/missing/tiles/{z}/{x}/{y}.pbf`], maxzoom: 14 } },
  layers: HANGING_BASEMAP_STYLE.layers,
};

/** Passes the frontend's shape check but MapLibre refuses it (unknown layer type). */
export const INVALID_STYLE = {
  version: 8,
  sources: {},
  layers: [{ id: "broken", type: "no-such-layer-type" }],
};
