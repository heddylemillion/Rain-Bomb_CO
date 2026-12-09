/**
 * Reasons behind a risk score, in Thai, from the stored `components` (docs/RISK_METHOD.md
 * section 7).
 *
 * This module only DESCRIBES values the Risk Engine already stored: it never computes,
 * estimates or adjusts a score (CLAUDE.md iron rule 1). The thresholds below decide which
 * stored values are worth a sentence on screen; they are display choices, not part of the
 * engine, and changing them never changes a score. The compound rule and the score cap are
 * read from the engine's own flags (`compound.triggered`, `capped`), not re-derived here.
 */

import type { RiskComponents, RiskDetail } from "@/lib/api";
import { formatList, formatNumber } from "@/lib/format";
import { type MessageKey, t } from "@/lib/i18n";

/**
 * When a stored factor is worth naming as a reason. Factor values are the engine's
 * normalised 0-1 values after clipping (`factors.<name>.value`); ratios are the unclipped
 * `derived.*_ratio` values. A value equal to a threshold counts.
 *
 * ASSUMPTION: the threshold values and the Thai wording in messages/th.json were chosen by
 * the developers, not a hydrologist; review them before the pilot (ADR 006).
 */
export const REASON_DISPLAY_THRESHOLDS = {
  /** factors.runoff.value (runoff Q / runoff_norm_mm): "a lot of accumulated rain". */
  runoffHigh: 0.6,
  /** derived.drainage_ratio (rain intensity / drainage capacity): "heavier than the drains take". */
  drainageOver: 1,
  /** factors.drainage.value, when the ratio is below drainageOver: "close to what the drains take". */
  drainageNear: 0.75,
  /** factors.tide.value (tide in the next 6 h / reference tide): "high tide". */
  tideHigh: 0.75,
  /** derived.canal_ratio (canal level / bank height): "canal above its banks". */
  canalOver: 1,
  /** factors.canal.value, when the ratio is below canalOver: "canal close to its banks". */
  canalNear: 0.75,
  /** factors.lowland.value (1 - elevation percentile): "low-lying land". */
  lowlandHigh: 0.7,
} as const;

/**
 * A medium or high score where no factor passes a threshold above is explained by the
 * factors with the largest stored `contribution`; this many are named.
 */
export const COMBINED_FACTORS_SHOWN = 3;

/** Decimals shown for each kind of number in a reason. */
const DIGITS = { rainMm: 0, intensity: 0, levelM: 2 } as const;

export type ReasonKind =
  /** Something that pushes the score up. */
  | "risk"
  /** A medium or high score from several moderate factors together, none standing out. */
  | "combined"
  /** About the score itself (the cap). */
  | "info"
  /** About the data behind the score: stale, missing or estimated. */
  | "data"
  /** A low score where nothing stands out. */
  | "calm";

export type ReasonId =
  | "compound"
  | "combined"
  | "runoff_high"
  | "drainage_over"
  | "drainage_near"
  | "tide_high"
  | "canal_over"
  | "canal_near"
  | "lowland"
  | "capped"
  | "stale_inputs"
  | "missing_inputs"
  | "fallback"
  | "compound_not_evaluated"
  | "calm";

export interface Reason {
  /** Stable identifier, for React keys and tests. */
  id: ReasonId;
  kind: ReasonKind;
  titleKey: MessageKey;
  /** A sentence with the stored numbers; absent when they are not available. */
  detailKey?: MessageKey;
  /** Values for the placeholders of the title and detail, already formatted for display. */
  params: Record<string, string>;
}

/** `tier` is the stored tier: only a low score may be described as calm. */
export type ExplainableRisk = Pick<RiskDetail, "tier" | "components" | "stale_inputs" | "missing_inputs">;

type Factor = RiskComponents["factors"][string];

function finite(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

/** A factor's stored value when it came from data (observed or area), else null. */
function factorValue(factor: Factor | undefined): number | null {
  if (!factor || factor.source === "fallback") return null;
  return finite(factor.value);
}

function contribution(factor: Factor | undefined): number {
  return finite(factor?.contribution) ?? 0;
}

const INPUT_KEYS: Record<string, MessageKey> = {
  rain_mm: "inputs.rain_mm",
  rain_intensity_mm_hr: "inputs.rain_intensity_mm_hr",
  tide_max_next6h_m: "inputs.tide_max_next6h_m",
  tide_pctile: "inputs.tide_pctile",
  canal_level_m: "inputs.canal_level_m",
};

const FACTOR_KEYS: Record<string, MessageKey> = {
  runoff: "factors.runoff",
  drainage: "factors.drainage",
  tide: "factors.tide",
  canal: "factors.canal",
  lowland: "factors.lowland",
};

/** Thai name of an engine input (rain_mm, ...); an unknown one keeps its own name. */
export function inputLabel(name: string): string {
  const key = Object.hasOwn(INPUT_KEYS, name) ? INPUT_KEYS[name] : undefined;
  return key ? t(key) : t("inputs.unknown", { name });
}

/** Thai name of an engine factor (runoff, ...); an unknown one keeps its own name. */
export function factorLabel(name: string): string {
  const key = Object.hasOwn(FACTOR_KEYS, name) ? FACTOR_KEYS[name] : undefined;
  return key ? t(key) : t("factors.unknown", { name });
}

/**
 * A reason whose detail needs every one of `values`; without them only the title is shown,
 * so no sentence ever has an empty number in it.
 */
function reason(
  id: ReasonId,
  kind: ReasonKind,
  titleKey: MessageKey,
  detail?: { key: MessageKey; values: Record<string, string | null> },
): Reason {
  if (!detail) return { id, kind, titleKey, params: {} };
  const entries = Object.entries(detail.values);
  if (entries.some(([, value]) => value === null)) return { id, kind, titleKey, params: {} };
  return { id, kind, titleKey, detailKey: detail.key, params: Object.fromEntries(entries) as Record<string, string> };
}

function shown(value: unknown, digits: number): string | null {
  const number = finite(value);
  return number === null ? null : formatNumber(number, digits);
}

/** Factor reasons, each with the stored contribution it is ordered by. */
function factorReasons(c: RiskComponents): { reason: Reason; weight: number }[] {
  const T = REASON_DISPLAY_THRESHOLDS;
  const factors = c.factors ?? {};
  const inputs = c.inputs ?? {};
  const derived = c.derived ?? {};
  const area = c.area ?? {};
  const found: { reason: Reason; weight: number }[] = [];

  const runoff = factorValue(factors.runoff);
  if (runoff !== null && runoff >= T.runoffHigh) {
    found.push({
      weight: contribution(factors.runoff),
      reason: reason("runoff_high", "risk", "reasons.runoff_high.title", {
        key: "reasons.runoff_high.detail",
        values: { rain: shown(inputs.rain_mm, DIGITS.rainMm) },
      }),
    });
  }

  const drainage = factorValue(factors.drainage);
  const drainageRatio = drainage === null ? null : finite(derived.drainage_ratio);
  const drainageDetail = {
    intensity: shown(inputs.rain_intensity_mm_hr, DIGITS.intensity),
    capacity: shown(area.drain_capacity_mm_hr, DIGITS.intensity),
  };
  if (drainageRatio !== null && drainageRatio >= T.drainageOver) {
    found.push({
      weight: contribution(factors.drainage),
      reason: reason("drainage_over", "risk", "reasons.drainage_over.title", {
        key: "reasons.drainage_over.detail",
        values: drainageDetail,
      }),
    });
  } else if (drainage !== null && drainage >= T.drainageNear) {
    found.push({
      weight: contribution(factors.drainage),
      reason: reason("drainage_near", "risk", "reasons.drainage_near.title", {
        key: "reasons.drainage_near.detail",
        values: drainageDetail,
      }),
    });
  }

  const tide = factorValue(factors.tide);
  if (tide !== null && tide >= T.tideHigh) {
    found.push({
      weight: contribution(factors.tide),
      reason: reason("tide_high", "risk", "reasons.tide_high.title", {
        key: "reasons.tide_high.detail",
        values: { tide: shown(inputs.tide_max_next6h_m, DIGITS.levelM) },
      }),
    });
  }

  const canal = factorValue(factors.canal);
  const canalRatio = canal === null ? null : finite(derived.canal_ratio);
  const canalDetail = {
    level: shown(inputs.canal_level_m, DIGITS.levelM),
    bank: shown(area.bank_height_m, DIGITS.levelM),
  };
  if (canalRatio !== null && canalRatio >= T.canalOver) {
    found.push({
      weight: contribution(factors.canal),
      reason: reason("canal_over", "risk", "reasons.canal_over.title", {
        key: "reasons.canal_over.detail",
        values: canalDetail,
      }),
    });
  } else if (canal !== null && canal >= T.canalNear) {
    found.push({
      weight: contribution(factors.canal),
      reason: reason("canal_near", "risk", "reasons.canal_near.title", {
        key: "reasons.canal_near.detail",
        values: canalDetail,
      }),
    });
  }

  const lowland = factorValue(factors.lowland);
  if (lowland !== null && lowland >= T.lowlandHigh) {
    found.push({ weight: contribution(factors.lowland), reason: reason("lowland", "risk", "reasons.lowland.title") });
  }

  // Stable sort: equal contributions keep the order above.
  return found.sort((a, b) => b.weight - a.weight);
}

/**
 * For a medium or high score that no single factor explains: the factors that added most,
 * by stored contribution, each marked when its value was a fallback estimate.
 */
function combinedReason(c: RiskComponents): Reason {
  const named = Object.entries(c.factors ?? {})
    .filter(([, factor]) => contribution(factor) > 0)
    // Stable sort: equal contributions keep the engine's order.
    .sort(([, a], [, b]) => contribution(b) - contribution(a))
    .slice(0, COMBINED_FACTORS_SHOWN)
    .map(([name, factor]) =>
      factor?.source === "fallback"
        ? t("reasons.combined.estimatedFactor", { factor: factorLabel(name) })
        : factorLabel(name),
    );
  if (named.length === 0) return reason("combined", "combined", "reasons.combined.title");
  return reason("combined", "combined", "reasons.combined.title", {
    key: "reasons.combined.detail",
    values: { factors: formatList(named) },
  });
}

/**
 * The reasons behind a stored score, most important first: the compound event, the factors
 * that added most, the score cap, then what was wrong with the data. When no factor stands
 * out, a low score is "calm"; a medium or high one names the factors that together added
 * most, so the explanation never reassures under a medium or high tier.
 */
export function describeRisk(risk: ExplainableRisk): Reason[] {
  const c = risk.components;
  const reasons: Reason[] = [];

  if (c.compound?.triggered === true) {
    reasons.push(
      reason("compound", "risk", "reasons.compound.title", {
        key: "reasons.compound.detail",
        values: { bonus: shown(c.compound.bonus, 0) },
      }),
    );
  }
  reasons.push(...factorReasons(c).map((found) => found.reason));
  if (reasons.length === 0) {
    reasons.push(risk.tier === "low" ? reason("calm", "calm", "reasons.calm.title") : combinedReason(c));
  }

  if (c.capped === true) {
    reasons.push(
      reason("capped", "info", "reasons.capped.title", {
        key: "reasons.capped.detail",
        values: { max: shown(c.max_score, 0) },
      }),
    );
  }

  // Stale and missing inputs are only named here. Whether an estimate replaced them is said
  // by the "fallback" reason below, from the stored factor sources: some inputs have no
  // fallback (a missing tide_pctile only turns the compound rule off, RISK_METHOD section 6).
  const stale = risk.stale_inputs ?? [];
  if (stale.length > 0) {
    reasons.push(
      reason("stale_inputs", "data", "reasons.stale_inputs.title", {
        key: "reasons.stale_inputs.detail",
        values: { inputs: formatList(stale.map(inputLabel)) },
      }),
    );
  }

  const missing = (risk.missing_inputs ?? []).filter((name) => !stale.includes(name));
  if (missing.length > 0) {
    reasons.push(
      reason("missing_inputs", "data", "reasons.missing_inputs.title", {
        key: "reasons.missing_inputs.detail",
        values: { inputs: formatList(missing.map(inputLabel)) },
      }),
    );
  }

  const estimated = Object.entries(c.factors ?? {})
    .filter(([, factor]) => factor?.source === "fallback")
    .map(([name]) => factorLabel(name));
  if (estimated.length > 0) {
    reasons.push(
      reason("fallback", "data", "reasons.fallback.title", {
        key: "reasons.fallback.detail",
        values: { factors: formatList(estimated) },
      }),
    );
  }

  if (c.compound && c.compound.evaluated === false) {
    reasons.push(
      reason("compound_not_evaluated", "data", "reasons.compound_not_evaluated.title", {
        key: "reasons.compound_not_evaluated.detail",
        values: {},
      }),
    );
  }

  return reasons;
}
