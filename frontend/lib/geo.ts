/**
 * Small geometry helpers for the map: the box around all areas (to frame the map) and a
 * point inside each area to pin its label on. Coordinates are GeoJSON [longitude, latitude].
 */

import type { AreaFeature } from "@/lib/api";

export type LngLat = [number, number];
export type Bounds = [LngLat, LngLat];
type MultiPolygon = AreaFeature["geometry"];
type Ring = number[][];

function points(geometry: MultiPolygon): LngLat[] {
  return geometry.coordinates.flatMap((polygon) =>
    polygon.flatMap((ring) =>
      ring.flatMap((point) =>
        point.length >= 2 && Number.isFinite(point[0]) && Number.isFinite(point[1])
          ? [[point[0], point[1]] as LngLat]
          : [],
      ),
    ),
  );
}

/** South-west and north-east corners around every geometry; null when there is nothing. */
export function boundsOf(geometries: readonly MultiPolygon[]): Bounds | null {
  const all = geometries.flatMap(points);
  if (all.length === 0) return null;
  const lngs = all.map(([lng]) => lng);
  const lats = all.map(([, lat]) => lat);
  return [
    [Math.min(...lngs), Math.min(...lats)],
    [Math.max(...lngs), Math.max(...lats)],
  ];
}

/**
 * Area and centroid of a ring (shoelace formula), in degrees. Coordinates are taken
 * relative to the first vertex, which keeps the products small and the result precise.
 */
function ringCentroid(ring: Ring): { area: number; point: LngLat | null } {
  const [ox, oy] = ring[0];
  let twiceArea = 0;
  let x = 0;
  let y = 0;
  for (let i = 0; i < ring.length - 1; i++) {
    const x0 = ring[i][0] - ox;
    const y0 = ring[i][1] - oy;
    const x1 = ring[i + 1][0] - ox;
    const y1 = ring[i + 1][1] - oy;
    const cross = x0 * y1 - x1 * y0;
    twiceArea += cross;
    x += (x0 + x1) * cross;
    y += (y0 + y1) * cross;
  }
  if (twiceArea === 0 || !Number.isFinite(twiceArea)) return { area: 0, point: null };
  return { area: Math.abs(twiceArea / 2), point: [ox + x / (3 * twiceArea), oy + y / (3 * twiceArea)] };
}

/**
 * Where to pin an area's label: the centroid of the outer ring of its largest polygon, or
 * the middle of its box when the shape has no area. Null for an empty geometry.
 */
export function labelPoint(geometry: MultiPolygon): LngLat | null {
  let best: { area: number; point: LngLat | null } = { area: -1, point: null };
  for (const polygon of geometry.coordinates) {
    const outer = polygon[0];
    if (!outer || outer.length < 4) continue;
    const candidate = ringCentroid(outer);
    if (candidate.point && candidate.area > best.area) best = candidate;
  }
  if (best.point) return best.point;
  const box = boundsOf([geometry]);
  return box ? [(box[0][0] + box[1][0]) / 2, (box[0][1] + box[1][1]) / 2] : null;
}
