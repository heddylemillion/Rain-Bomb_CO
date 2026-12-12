import { describe, expect, it } from "vitest";

import type { AreaCollection, AreaFeature, RiskLatestResponse, RiskSummary } from "@/lib/api";
import { joinAreas, mapKey, summarize } from "@/lib/map-view";

function feature(id: number, name: string, is_simulated = true): AreaFeature {
  return {
    type: "Feature",
    id,
    computed_at: "2026-12-09T10:07:00Z",
    is_simulated,
    geometry: { type: "MultiPolygon", coordinates: [] },
    properties: {
      area_id: id,
      computed_at: "2026-12-09T10:07:00Z",
      name_th: name,
      district_th: "d",
      province_th: "p",
      is_simulated,
    },
  };
}

function score(area_id: number, value: number, tier: RiskSummary["tier"], extra: Partial<RiskSummary> = {}): RiskSummary {
  return {
    area_id,
    name_th: `n${area_id}`,
    score: value,
    tier,
    computed_at: "2026-12-09T10:00:00Z",
    valid_for: "2026-12-09T10:00:00Z",
    compound_flag: false,
    is_simulated: false,
    is_stale: false,
    stale_inputs: [],
    missing_inputs: [],
    engine_version: "rules-1.1.0",
    ...extra,
  };
}

function collection(...features: AreaFeature[]): AreaCollection {
  return {
    type: "FeatureCollection",
    computed_at: features.length ? features[0].computed_at : "2026-12-09T10:07:00Z",
    is_simulated: features.some((area) => area.is_simulated),
    features,
  };
}

function latest(items: RiskSummary[], areas_without_score: number[] = []): RiskLatestResponse {
  return {
    checked_at: "2026-12-09T10:07:00Z",
    stale_threshold_minutes: 90,
    computed_at: items.reduce<string>(
      (latestAt, item) =>
        item.computed_at > latestAt ? item.computed_at : latestAt,
      items[0]?.computed_at ?? "2026-12-09T10:07:00Z",
    ),
    is_simulated: items.some((item) => item.is_simulated),
    items,
    areas_without_score,
  };
}

describe("joinAreas", () => {
  it("pairs each boundary with its stored score, unchanged", () => {
    const entries = joinAreas(collection(feature(1, "a")), latest([score(1, 82, "high")]));
    expect(entries[0]).toMatchObject({ id: 1, name: "a", tier: "high", risk: { score: 82, tier: "high" } });
  });

  it("keeps areas without a score, as 'none'", () => {
    const entries = joinAreas(collection(feature(1, "a")), latest([], [1]));
    expect(entries[0]).toMatchObject({ risk: null, tier: "none" });
  });

  it("puts the most urgent first, then the higher stored score, then by name", () => {
    const entries = joinAreas(
      collection(feature(1, "b"), feature(2, "a"), feature(3, "c"), feature(4, "d"), feature(5, "e")),
      latest([score(1, 50, "medium"), score(2, 50, "medium"), score(3, 20, "low"), score(4, 75, "high")]),
    );
    expect(entries.map((entry) => entry.id)).toEqual([4, 2, 1, 3, 5]);
  });

  it("labels an entry simulated when the score or the area is", () => {
    const entries = joinAreas(
      collection(feature(1, "a", false), feature(2, "b", true), feature(3, "c", false)),
      latest([score(1, 10, "low", { is_simulated: true }), score(2, 10, "low"), score(3, 10, "low")]),
    );
    expect(Object.fromEntries(entries.map((entry) => [entry.id, entry.simulated]))).toEqual({
      1: true,
      2: true,
      3: false,
    });
  });
});

describe("summarize", () => {
  it("counts stale and incomplete scores and finds the time range", () => {
    const entries = joinAreas(
      collection(feature(1, "a", false), feature(2, "b", false), feature(3, "c", false)),
      latest([
        score(1, 10, "low", { computed_at: "2026-12-09T09:45:00Z", is_stale: true, missing_inputs: ["tide_pctile"] }),
        score(2, 10, "low", { computed_at: "2026-12-09T10:00:00Z", missing_inputs: ["tide_pctile", "rain_mm"] }),
      ]),
    );
    expect(summarize(entries)).toEqual({
      anySimulated: false,
      allSimulated: false,
      simulatedCount: 0,
      staleCount: 1,
      incompleteCount: 2,
      missingInputs: ["tide_pctile", "rain_mm"],
      computed: { from: "2026-12-09T09:45:00Z", to: "2026-12-09T10:00:00Z" },
    });
  });

  it("has no time range without scores", () => {
    expect(summarize(joinAreas(collection(feature(1, "a")), latest([])))).toMatchObject({
      anySimulated: true,
      allSimulated: true,
      simulatedCount: 1,
      computed: null,
    });
  });

  it("tells a map where every area is simulated from one where only some are", () => {
    const all = joinAreas(collection(feature(1, "a", true), feature(2, "b", true)), latest([]));
    expect(summarize(all)).toMatchObject({ anySimulated: true, allSimulated: true, simulatedCount: 2 });

    // A real pilot tambon next to a simulated sample tambon: the map must not call it a test.
    const mixed = joinAreas(
      collection(feature(1, "a", false), feature(2, "b", true)),
      latest([score(1, 82, "high"), score(2, 10, "low", { is_simulated: true })]),
    );
    expect(summarize(mixed)).toMatchObject({ anySimulated: true, allSimulated: false, simulatedCount: 1 });
  });

  it("calls nothing simulated on an empty map", () => {
    expect(summarize([])).toMatchObject({ anySimulated: false, allSimulated: false, simulatedCount: 0 });
  });
});

describe("mapKey", () => {
  it("depends on which areas are shown, not on their urgency order", () => {
    const areas = collection(feature(1, "a"), feature(2, "b"), feature(3, "c"));
    const before = joinAreas(areas, latest([score(1, 80, "high"), score(2, 50, "medium")]));
    // The two scored areas swap places after a refresh.
    const after = joinAreas(areas, latest([score(1, 50, "medium"), score(2, 80, "high")]));
    expect(before.map((entry) => entry.id)).not.toEqual(after.map((entry) => entry.id));
    expect(mapKey(after)).toBe(mapKey(before));
  });

  it("changes when an area is added or removed", () => {
    const two = joinAreas(collection(feature(1, "a"), feature(2, "b")), latest([]));
    const three = joinAreas(collection(feature(1, "a"), feature(2, "b"), feature(10, "c")), latest([]));
    expect(mapKey(three)).not.toBe(mapKey(two));
  });
});
