import { describe, expect, it } from "vitest";

import { boundsOf, labelPoint } from "@/lib/geo";

const square = (x: number, y: number, size: number) => [
  [
    [x, y],
    [x + size, y],
    [x + size, y + size],
    [x, y + size],
    [x, y],
  ],
];

describe("boundsOf", () => {
  it("frames every geometry", () => {
    const a = { type: "MultiPolygon" as const, coordinates: [square(100.6, 13.2, 0.03)] };
    const b = { type: "MultiPolygon" as const, coordinates: [square(100.63, 13.2, 0.03)] };
    const [[west, south], [east, north]] = boundsOf([a, b])!;
    expect([west, south]).toEqual([100.6, 13.2]);
    expect(east).toBeCloseTo(100.66, 10);
    expect(north).toBeCloseTo(13.23, 10);
  });

  it("is null without coordinates", () => {
    expect(boundsOf([])).toBeNull();
    expect(boundsOf([{ type: "MultiPolygon", coordinates: [] }])).toBeNull();
  });
});

describe("labelPoint", () => {
  it("is the middle of a square", () => {
    const [lng, lat] = labelPoint({ type: "MultiPolygon", coordinates: [square(100.6, 13.2, 0.04)] })!;
    expect(lng).toBeCloseTo(100.62, 10);
    expect(lat).toBeCloseTo(13.22, 10);
  });

  it("uses the largest polygon of a multipolygon", () => {
    const [lng] = labelPoint({
      type: "MultiPolygon",
      coordinates: [square(100, 13, 0.001), square(101, 13, 0.1)],
    })!;
    expect(lng).toBeCloseTo(101.05, 10);
  });

  it("falls back to the box middle for a shape without area, and null for nothing", () => {
    const flat = [
      [
        [100, 13],
        [101, 13],
        [100.5, 13],
        [100, 13],
      ],
    ];
    expect(labelPoint({ type: "MultiPolygon", coordinates: [flat] })).toEqual([100.5, 13]);
    expect(labelPoint({ type: "MultiPolygon", coordinates: [] })).toBeNull();
  });
});
