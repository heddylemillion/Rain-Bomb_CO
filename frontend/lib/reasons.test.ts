import { describe, expect, it } from "vitest";

import type { RiskComponents, RiskDetail } from "@/lib/api";
import { formatList } from "@/lib/format";
import { t } from "@/lib/i18n";
import {
  COMBINED_FACTORS_SHOWN,
  describeRisk,
  type ExplainableRisk,
  factorLabel,
  REASON_DISPLAY_THRESHOLDS,
  type Reason,
} from "@/lib/reasons";
import th from "@/messages/th.json";

type Factor = RiskComponents["factors"][string];

function factor(value: number, weight: number, source: Factor["source"] = "observed"): Factor {
  return { value, weight, contribution: value * weight, source };
}

/** A calm, fully observed score shaped like the engine's (docs/RISK_METHOD.md section 7). */
function calm(): RiskComponents {
  return {
    engine_version: "rules-1.1.0",
    inputs: {
      rain_mm: 10,
      rain_intensity_mm_hr: 5,
      tide_max_next6h_m: 0.6,
      tide_pctile: 0.3,
      canal_level_m: 0.4,
    },
    area: { cn: 83, exposure: 0.8, bank_height_m: 1.8, elevation_pctile: 0.85, drain_capacity_mm_hr: 40 },
    derived: {
      runoff_mm: 0,
      runoff_ratio: 0,
      drainage_ratio: 0.125,
      tide_ratio: 0.3,
      canal_ratio: 0.222,
      retention_mm: 52.02,
      initial_abstraction_mm: 10.4,
    },
    factors: {
      runoff: factor(0, 0.3),
      drainage: factor(0.125, 0.25),
      tide: factor(0.3, 0.2),
      canal: factor(0.222, 0.15),
      lowland: factor(0.15, 0.1, "area"),
    },
    hazard: 0.11,
    exposure_multiplier: 0.94,
    base_score: 10,
    compound: {
      evaluated: true,
      triggered: false,
      bonus: 15,
      tide_pctile: 0.3,
      tide_pctile_min: 0.8,
      drainage_ratio: 0.125,
      drainage_ratio_min: 1,
    },
    score: 10,
    max_score: 100,
    capped: false,
    tiers: { medium_min: 40, high_min: 70 },
    missing_inputs: [],
    rejected_inputs: [],
  };
}

function risk(
  edit: (c: RiskComponents) => void = () => {},
  extra: Partial<Pick<RiskDetail, "stale_inputs" | "missing_inputs" | "tier">> = {},
): ExplainableRisk {
  const components = calm();
  edit(components);
  return {
    // The stored tier; the calm components above score 10 (low).
    tier: extra.tier ?? "low",
    components,
    stale_inputs: extra.stale_inputs ?? [],
    missing_inputs: extra.missing_inputs ?? components.missing_inputs,
  };
}

const ids = (reasons: Reason[]) => reasons.map((reason) => reason.id);
const find = (reasons: Reason[], id: string) => reasons.find((reason) => reason.id === id);
const T = REASON_DISPLAY_THRESHOLDS;

/** Everything the reasons say, as the page shows it. */
const text = (reasons: Reason[]) =>
  reasons
    .flatMap((reason) => [t(reason.titleKey, reason.params), reason.detailKey ? t(reason.detailKey, reason.params) : ""])
    .join("\n");
/** The Thai word for "estimate" that the fallback texts use. */
const ESTIMATE = th.factorSource.fallback;

describe("a calm score", () => {
  it("says that nothing stands out", () => {
    const reasons = describeRisk(risk());
    expect(ids(reasons)).toEqual(["calm"]);
    expect(reasons[0]).toMatchObject({ kind: "calm", titleKey: "reasons.calm.title" });
  });
});

describe("a medium or high score with no single standout factor", () => {
  /** Every factor moderate, none past its display threshold. */
  function moderate(c: RiskComponents) {
    c.factors.runoff = factor(0.55, 0.3); // contribution 0.165
    c.factors.drainage = factor(0.7, 0.25); // 0.175
    c.derived.drainage_ratio = 0.7;
    c.factors.tide = factor(0.6, 0.2); // 0.12
    c.factors.canal = factor(0.5, 0.15); // 0.075
    c.factors.lowland = factor(0.6, 0.1, "area"); // 0.06
  }

  it.each(["medium", "high"] as const)("is never called calm when the stored tier is %s", (tier) => {
    const reasons = describeRisk(risk(moderate, { tier }));
    expect(ids(reasons)).not.toContain("calm");
    expect(reasons.map((reason) => reason.kind)).not.toContain("calm");
    expect(reasons[0]).toMatchObject({ id: "combined", kind: "combined", titleKey: "reasons.combined.title" });
  });

  it("names the factors that added most, by stored contribution", () => {
    const [combined] = describeRisk(risk(moderate, { tier: "medium" }));
    expect(COMBINED_FACTORS_SHOWN).toBe(3);
    expect(combined.detailKey).toBe("reasons.combined.detail");
    expect(combined.params.factors).toBe(
      formatList([factorLabel("drainage"), factorLabel("runoff"), factorLabel("tide")]),
    );
  });

  it("still says calm for a low score", () => {
    expect(ids(describeRisk(risk(moderate, { tier: "low" })))).toEqual(["calm"]);
  });

  it("explains a medium score that comes from fallback values when every feed is down", () => {
    // docs/RISK_METHOD.md sections 6 and 8.3: sample tambon 990102 scores 41 (medium) from
    // fallbacks of 0.5 and its own lowland factor of 0.55, below the lowland threshold.
    const reasons = describeRisk(
      risk(
        (c) => {
          c.inputs = {
            rain_mm: null,
            rain_intensity_mm_hr: null,
            tide_max_next6h_m: null,
            tide_pctile: null,
            canal_level_m: null,
          };
          c.factors.runoff = factor(0.5, 0.3, "fallback"); // 0.15
          c.factors.drainage = factor(0.5, 0.25, "fallback"); // 0.125
          c.factors.tide = factor(0.5, 0.2, "fallback"); // 0.1
          c.factors.canal = factor(0.5, 0.15, "fallback"); // 0.075
          c.factors.lowland = factor(0.55, 0.1, "area"); // 0.055
          c.derived.drainage_ratio = null;
          c.derived.canal_ratio = null;
          c.compound.evaluated = false;
          c.score = 41;
          c.missing_inputs = ["rain_mm", "rain_intensity_mm_hr", "tide_max_next6h_m", "tide_pctile", "canal_level_m"];
        },
        { tier: "medium" },
      ),
    );
    expect(ids(reasons)).toEqual(["combined", "missing_inputs", "fallback", "compound_not_evaluated"]);
    // The factors that added most are named, each marked as an estimate.
    const estimated = (name: string) => t("reasons.combined.estimatedFactor", { factor: factorLabel(name) });
    expect(reasons[0].params.factors).toBe(formatList([estimated("runoff"), estimated("drainage"), estimated("tide")]));
    expect(text(reasons)).not.toContain(th.reasons.calm.title);
  });

  it("gives the title alone when there are no factors to name", () => {
    const reasons = describeRisk(risk((c) => (c.factors = {}), { tier: "medium" }));
    expect(reasons[0]).toMatchObject({ id: "combined", params: {} });
    expect(reasons[0].detailKey).toBeUndefined();
  });
});

describe("factors that push the score up", () => {
  it("high tide (the BUILD_PLAN example)", () => {
    const reasons = describeRisk(
      risk((c) => {
        c.factors.tide = factor(0.95, 0.2);
        c.inputs.tide_max_next6h_m = 1.9;
      }),
    );
    const tide = find(reasons, "tide_high");
    expect(tide).toMatchObject({ kind: "risk", titleKey: "reasons.tide_high.title", params: { tide: "1.9" } });
    expect(t(tide!.titleKey)).toBe("น้ำทะเลหนุนสูง");
    expect(ids(reasons)).not.toContain("calm");
  });

  it("rain heavier than the drains can take, from the stored ratio before clipping", () => {
    const reasons = describeRisk(
      risk((c) => {
        c.factors.drainage = factor(1, 0.25);
        c.derived.drainage_ratio = 2.25;
        c.inputs.rain_intensity_mm_hr = 90;
      }),
    );
    expect(find(reasons, "drainage_over")).toMatchObject({
      kind: "risk",
      params: { intensity: "90", capacity: "40" },
    });
    expect(t(find(reasons, "drainage_over")!.titleKey)).toBe("ฝนตกหนักเกินกำลังระบาย");
  });

  it("rain close to what the drains can take", () => {
    const reasons = describeRisk(
      risk((c) => {
        c.factors.drainage = factor(0.8, 0.25);
        c.derived.drainage_ratio = 0.8;
      }),
    );
    expect(ids(reasons)).toContain("drainage_near");
    expect(ids(reasons)).not.toContain("drainage_over");
  });

  it("a lot of accumulated rain", () => {
    const reasons = describeRisk(
      risk((c) => {
        c.factors.runoff = factor(1, 0.3);
        c.inputs.rain_mm = 354.8;
      }),
    );
    expect(find(reasons, "runoff_high")).toMatchObject({ params: { rain: "355" } });
  });

  it("canal above its banks, and close to them", () => {
    const over = describeRisk(
      risk((c) => {
        c.factors.canal = factor(1, 0.15);
        c.derived.canal_ratio = 1.558;
        c.inputs.canal_level_m = 2.805;
      }),
    );
    expect(find(over, "canal_over")).toMatchObject({ params: { level: "2.81", bank: "1.8" } });

    const near = describeRisk(
      risk((c) => {
        c.factors.canal = factor(0.8, 0.15);
        c.derived.canal_ratio = 0.8;
      }),
    );
    expect(ids(near)).toContain("canal_near");
    expect(ids(near)).not.toContain("canal_over");
  });

  it("low-lying land", () => {
    const reasons = describeRisk(risk((c) => (c.factors.lowland = factor(0.85, 0.1, "area"))));
    expect(ids(reasons)).toEqual(["lowland"]);
  });

  it("counts a value exactly at a display threshold", () => {
    const reasons = describeRisk(risk((c) => (c.factors.tide = factor(T.tideHigh, 0.2))));
    expect(ids(reasons)).toContain("tide_high");
    const below = describeRisk(risk((c) => (c.factors.tide = factor(T.tideHigh - 0.01, 0.2))));
    expect(ids(below)).not.toContain("tide_high");
  });

  it("lists the factors that added most to the score first", () => {
    const reasons = describeRisk(
      risk((c) => {
        c.factors.lowland = factor(0.85, 0.1, "area"); // contribution 0.085
        c.factors.tide = factor(0.95, 0.2); // 0.19
        c.factors.runoff = factor(1, 0.3); // 0.3
      }),
    );
    expect(ids(reasons)).toEqual(["runoff_high", "tide_high", "lowland"]);
  });

  it("never claims a factor is high from a fallback value", () => {
    const reasons = describeRisk(
      risk(
        (c) => {
          c.factors.tide = factor(0.95, 0.2, "fallback");
          c.inputs.tide_max_next6h_m = null;
          c.missing_inputs = ["tide_max_next6h_m"];
        },
      ),
    );
    expect(ids(reasons)).not.toContain("tide_high");
    expect(ids(reasons)).toContain("fallback");
  });

  it("leaves out a number it does not have", () => {
    const reasons = describeRisk(
      risk((c) => {
        c.factors.tide = factor(0.95, 0.2);
        delete c.inputs.tide_max_next6h_m;
      }),
    );
    const tide = find(reasons, "tide_high");
    expect(tide?.detailKey).toBeUndefined();
    expect(tide?.params).toEqual({});
  });
});

describe("compound event and the score cap", () => {
  it("puts the compound event first, with its stored bonus", () => {
    const reasons = describeRisk(
      risk((c) => {
        c.factors.tide = factor(0.95, 0.2);
        c.factors.drainage = factor(1, 0.25);
        c.derived.drainage_ratio = 2.25;
        c.compound.triggered = true;
        c.compound.bonus = 15;
      }),
    );
    expect(reasons[0]).toMatchObject({ id: "compound", kind: "risk", params: { bonus: "15" } });
  });

  it("says when the score hit its ceiling", () => {
    const reasons = describeRisk(
      risk((c) => {
        c.factors.runoff = factor(1, 0.3);
        c.capped = true;
        c.max_score = 100;
      }),
    );
    expect(find(reasons, "capped")).toMatchObject({ kind: "info", params: { max: "100" } });
  });
});

describe("the data behind the score", () => {
  it("names stale inputs in Thai", () => {
    const reasons = describeRisk(
      risk((c) => (c.missing_inputs = ["tide_max_next6h_m", "tide_pctile"]), {
        stale_inputs: ["tide_max_next6h_m", "tide_pctile"],
      }),
    );
    const stale = find(reasons, "stale_inputs");
    expect(stale).toMatchObject({ kind: "data" });
    expect(stale!.params.inputs).toContain(t("inputs.tide_max_next6h_m"));
    // Stale inputs are also missing (scored with a fallback); they are not listed twice.
    expect(ids(reasons)).not.toContain("missing_inputs");
  });

  it("names inputs that are missing for another reason", () => {
    const reasons = describeRisk(
      risk((c) => (c.missing_inputs = ["rain_mm", "canal_level_m"]), { stale_inputs: ["rain_mm"] }),
    );
    expect(find(reasons, "missing_inputs")!.params.inputs).toBe(t("inputs.canal_level_m"));
  });

  it("shows an input it does not know by its name", () => {
    const reasons = describeRisk(risk(() => {}, { stale_inputs: ["sensor_level_m"] }));
    expect(find(reasons, "stale_inputs")!.params.inputs).toBe(
      t("inputs.unknown", { name: "sensor_level_m" }),
    );
  });

  it("names the factors that used a fallback value", () => {
    const reasons = describeRisk(
      risk((c) => {
        c.factors.tide = factor(0.5, 0.2, "fallback");
        c.factors.canal = factor(0.5, 0.15, "fallback");
      }),
    );
    const fallback = find(reasons, "fallback");
    expect(fallback).toMatchObject({ kind: "data" });
    expect(fallback!.params.factors).toContain(t("factors.tide"));
    expect(fallback!.params.factors).toContain(t("factors.canal"));
  });

  it("says when the compound rule could not be checked", () => {
    const reasons = describeRisk(risk((c) => (c.compound.evaluated = false)));
    expect(ids(reasons)).toContain("compound_not_evaluated");
  });

  it("does not claim an estimate for a missing input that has no fallback (tide_pctile)", () => {
    // RISK_METHOD section 6: a missing tide_pctile only turns the compound rule off.
    const reasons = describeRisk(
      risk((c) => {
        c.inputs.tide_pctile = null;
        c.compound.evaluated = false;
        c.compound.tide_pctile = null;
        c.missing_inputs = ["tide_pctile"];
      }),
    );
    expect(ids(reasons)).toEqual(["calm", "missing_inputs", "compound_not_evaluated"]);
    expect(text(reasons)).not.toContain(ESTIMATE);
  });

  it("only says 'estimate' for the factors the engine stored as fallback", () => {
    // The usual stale tide feed: both tide inputs stale, only the tide factor estimated.
    const reasons = describeRisk(
      risk(
        (c) => {
          c.inputs.tide_max_next6h_m = null;
          c.inputs.tide_pctile = null;
          c.factors.tide = factor(0.5, 0.2, "fallback");
          c.compound.evaluated = false;
          c.missing_inputs = ["tide_max_next6h_m", "tide_pctile"];
        },
        { stale_inputs: ["tide_max_next6h_m", "tide_pctile"] },
      ),
    );
    const claims = reasons.filter((reason) => text([reason]).includes(ESTIMATE));
    expect(ids(claims)).toEqual(["fallback"]);
    expect(claims[0].params.factors).toBe(t("factors.tide"));
  });

  it("orders: risk reasons, then the cap, then data reasons", () => {
    const reasons = describeRisk(
      risk(
        (c) => {
          c.factors.runoff = factor(1, 0.3);
          c.factors.tide = factor(0.5, 0.2, "fallback");
          c.capped = true;
          c.compound.evaluated = false;
          c.missing_inputs = ["tide_max_next6h_m", "canal_level_m"];
        },
        { stale_inputs: ["tide_max_next6h_m"] },
      ),
    );
    expect(ids(reasons)).toEqual([
      "runoff_high",
      "capped",
      "stale_inputs",
      "missing_inputs",
      "fallback",
      "compound_not_evaluated",
    ]);
  });
});

describe("robustness and iron rule 1", () => {
  it("copes with components from an older or newer engine", () => {
    const odd = risk((c) => {
      c.factors = {};
      c.derived = {};
      c.inputs = {};
    });
    expect(ids(describeRisk(odd))).toEqual(["calm"]);
    expect(ids(describeRisk({ ...odd, tier: "high" }))).toEqual(["combined"]);
  });

  it("does not change what it is given", () => {
    const given = risk((c) => (c.factors.tide = factor(0.95, 0.2)));
    const before = structuredClone(given);
    describeRisk(given);
    expect(given).toEqual(before);
  });

  it("only describes: no reason carries a score", () => {
    const reasons = describeRisk(
      risk((c) => {
        c.factors.runoff = factor(1, 0.3);
        c.score = 87;
        c.base_score = 87;
        c.hazard = 0.93;
      }),
    );
    const values = reasons.flatMap((reason) => Object.values(reason.params).map(String));
    expect(values).not.toContain("87");
    expect(values.some((value) => value.includes("0.93"))).toBe(false);
  });

  it("every key it can return is a message", () => {
    // Exercised through the cases above; t() would return a missing key unchanged.
    const reasons = describeRisk(
      risk(
        (c) => {
          c.factors.runoff = factor(1, 0.3);
          c.factors.tide = factor(0.95, 0.2);
          c.factors.drainage = factor(1, 0.25);
          c.derived.drainage_ratio = 2;
          c.factors.canal = factor(1, 0.15);
          c.derived.canal_ratio = 1.2;
          c.factors.lowland = factor(0.85, 0.1, "area");
          c.compound.triggered = true;
          c.capped = true;
        },
        { stale_inputs: ["rain_mm"] },
      ),
    );
    const combined = describeRisk(
      risk((c) => (c.factors.runoff = factor(0.5, 0.3, "fallback")), { tier: "medium", missing_inputs: ["rain_mm"] }),
    );
    for (const reason of [...reasons, ...combined]) {
      expect(t(reason.titleKey)).not.toBe(reason.titleKey);
      if (reason.detailKey) expect(t(reason.detailKey, reason.params)).not.toMatch(/\{\w+\}/);
    }
    expect(ids(combined)).toContain("combined");
  });
});
