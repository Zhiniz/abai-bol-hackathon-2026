// Геометрия в локальной проекции «метры от центра рамки».
// Формула та же, что project() в scripts/probe_green_network.py и в docs/DATA-CONTRACT.md:
//   x = R·cos(lat0)·Δlon,  y = R·Δlat  (углы в радианах), R = 6 371 008,8 м.
// На рамке ~30 км ошибка такой проекции пренебрежимо мала.

import type { LonLat, PatchGeometry, PolygonCoords } from './types';

export const EARTH_RADIUS_M = 6_371_008.8;
export const DEFAULT_ORIGIN = { lat0: 43.25, lon0: 76.925 };

const RAD = Math.PI / 180;

export interface Origin {
  lat0: number;
  lon0: number;
}

export type XY = [number, number];

export function project(lon: number, lat: number, o: Origin = DEFAULT_ORIGIN): XY {
  const x = EARTH_RADIUS_M * Math.cos(o.lat0 * RAD) * (lon - o.lon0) * RAD;
  const y = EARTH_RADIUS_M * (lat - o.lat0) * RAD;
  return [x, y];
}

export function unproject(x: number, y: number, o: Origin = DEFAULT_ORIGIN): LonLat {
  const lon = o.lon0 + x / (EARTH_RADIUS_M * Math.cos(o.lat0 * RAD)) / RAD;
  const lat = o.lat0 + y / EARTH_RADIUS_M / RAD;
  return [lon, lat];
}

/** Полигон в метрах: плоский массив [x0,y0,x1,y1,...] на каждое кольцо. */
export type ProjectedPolygon = Float64Array[];

export interface ProjectedShape {
  polygons: ProjectedPolygon[];
  minX: number;
  minY: number;
  maxX: number;
  maxY: number;
}

export function polygonsOf(g: PatchGeometry): PolygonCoords[] {
  return g.type === 'Polygon' ? [g.coordinates] : g.coordinates;
}

export function projectGeometry(g: PatchGeometry, o: Origin = DEFAULT_ORIGIN): ProjectedShape {
  let minX = Infinity;
  let minY = Infinity;
  let maxX = -Infinity;
  let maxY = -Infinity;
  const polygons = polygonsOf(g).map((poly) =>
    poly.map((ring) => {
      const flat = new Float64Array(ring.length * 2);
      ring.forEach(([lon, lat], i) => {
        const [x, y] = project(lon, lat, o);
        flat[2 * i] = x;
        flat[2 * i + 1] = y;
        if (x < minX) minX = x;
        if (y < minY) minY = y;
        if (x > maxX) maxX = x;
        if (y > maxY) maxY = y;
      });
      return flat;
    }),
  );
  return { polygons, minX, minY, maxX, maxY };
}

/** Квадрат расстояния от точки до отрезка. */
function segDist2(px: number, py: number, ax: number, ay: number, bx: number, by: number): number {
  const dx = bx - ax;
  const dy = by - ay;
  const len2 = dx * dx + dy * dy;
  let t = len2 > 0 ? ((px - ax) * dx + (py - ay) * dy) / len2 : 0;
  if (t < 0) t = 0;
  else if (t > 1) t = 1;
  const qx = ax + t * dx - px;
  const qy = ay + t * dy - py;
  return qx * qx + qy * qy;
}

/** Лежит ли точка внутри кольца (правило чётности пересечений). */
function inRing(px: number, py: number, ring: Float64Array): boolean {
  let inside = false;
  const n = ring.length / 2;
  for (let i = 0, j = n - 1; i < n; j = i++) {
    const xi = ring[2 * i];
    const yi = ring[2 * i + 1];
    const xj = ring[2 * j];
    const yj = ring[2 * j + 1];
    if (yi > py !== yj > py && px < ((xj - xi) * (py - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}

/** Внутри полигона с дырами: внутри внешнего кольца и ни в одной дыре. */
function inPolygon(px: number, py: number, poly: ProjectedPolygon): boolean {
  if (poly.length === 0 || !inRing(px, py, poly[0])) return false;
  for (let h = 1; h < poly.length; h++) if (inRing(px, py, poly[h])) return false;
  return true;
}

/** Расстояние от точки до границы фигуры в метрах; 0, если точка внутри. */
export function pointShapeDistance(px: number, py: number, shape: ProjectedShape): number {
  let best = Infinity;
  for (const poly of shape.polygons) {
    if (inPolygon(px, py, poly)) return 0;
    for (const ring of poly) {
      const n = ring.length / 2;
      for (let i = 0; i + 1 < n; i++) {
        const d2 = segDist2(px, py, ring[2 * i], ring[2 * i + 1], ring[2 * i + 2], ring[2 * i + 3]);
        if (d2 < best) best = d2;
      }
    }
  }
  return Math.sqrt(best);
}

/** Ближайшая к точке точка границы фигуры (сама точка, если она внутри). */
export function closestPointOnShape(px: number, py: number, shape: ProjectedShape): XY {
  let best = Infinity;
  let bx = px;
  let by = py;
  for (const poly of shape.polygons) {
    if (inPolygon(px, py, poly)) return [px, py];
    for (const ring of poly) {
      const n = ring.length / 2;
      for (let i = 0; i + 1 < n; i++) {
        const ax = ring[2 * i];
        const ay = ring[2 * i + 1];
        const dx = ring[2 * i + 2] - ax;
        const dy = ring[2 * i + 3] - ay;
        const len2 = dx * dx + dy * dy;
        let t = len2 > 0 ? ((px - ax) * dx + (py - ay) * dy) / len2 : 0;
        t = Math.max(0, Math.min(1, t));
        const qx = ax + t * dx;
        const qy = ay + t * dy;
        const d2 = (qx - px) ** 2 + (qy - py) ** 2;
        if (d2 < best) {
          best = d2;
          bx = qx;
          by = qy;
        }
      }
    }
  }
  return [bx, by];
}

function segmentsCross(
  ax: number, ay: number, bx: number, by: number,
  cx: number, cy: number, dx: number, dy: number,
): boolean {
  const o = (px: number, py: number, qx: number, qy: number, rx: number, ry: number) =>
    Math.sign((qx - px) * (ry - py) - (qy - py) * (rx - px));
  return o(ax, ay, bx, by, cx, cy) * o(ax, ay, bx, by, dx, dy) < 0 &&
    o(cx, cy, dx, dy, ax, ay) * o(cx, cy, dx, dy, bx, by) < 0;
}

/** Расстояние между границами двух фигур (0, если пересекаются). Нужно генератору фикстуры. */
export function shapeShapeDistance(a: ProjectedShape, b: ProjectedShape): number {
  // Если вершина одной фигуры внутри другой — пересекаются.
  for (const [p, q] of [[a, b], [b, a]] as const) {
    for (const poly of p.polygons) {
      const ring = poly[0];
      if (pointShapeDistance(ring[0], ring[1], q) === 0) return 0;
    }
  }
  let best = Infinity;
  for (const pa of a.polygons) for (const ra of pa) for (const pb of b.polygons) for (const rb of pb) {
    const na = ra.length / 2;
    const nb = rb.length / 2;
    for (let i = 0; i + 1 < na; i++) {
      const ax = ra[2 * i], ay = ra[2 * i + 1], bx = ra[2 * i + 2], by = ra[2 * i + 3];
      for (let j = 0; j + 1 < nb; j++) {
        const cx = rb[2 * j], cy = rb[2 * j + 1], dx = rb[2 * j + 2], dy = rb[2 * j + 3];
        if (segmentsCross(ax, ay, bx, by, cx, cy, dx, dy)) return 0;
        best = Math.min(
          best,
          segDist2(ax, ay, cx, cy, dx, dy),
          segDist2(bx, by, cx, cy, dx, dy),
          segDist2(cx, cy, ax, ay, bx, by),
          segDist2(dx, dy, ax, ay, bx, by),
        );
      }
    }
  }
  return Math.sqrt(best);
}

/** Центр масс самого большого внешнего кольца — для линий-связей между пятнами. */
export function shapeCentroid(g: PatchGeometry): LonLat {
  let bestArea = -1;
  let best: LonLat = [0, 0];
  for (const poly of polygonsOf(g)) {
    const ring = poly[0];
    let a = 0;
    let cx = 0;
    let cy = 0;
    for (let i = 0; i + 1 < ring.length; i++) {
      const [x0, y0] = ring[i];
      const [x1, y1] = ring[i + 1];
      const f = x0 * y1 - x1 * y0;
      a += f;
      cx += (x0 + x1) * f;
      cy += (y0 + y1) * f;
    }
    const area = Math.abs(a / 2);
    if (area > bestArea) {
      bestArea = area;
      best = a !== 0 ? [cx / (3 * a), cy / (3 * a)] : ring[0];
    }
  }
  return best;
}

/**
 * Сеточный индекс: фигуры раскладываются по квадратным ячейкам по своей рамке.
 * Запрос «все фигуры ближе r» проверяет только ячейки вокруг точки.
 */
export class GridIndex {
  private readonly cells = new Map<number, number[]>();
  private readonly cell: number;
  readonly shapes: ProjectedShape[];

  constructor(shapes: ProjectedShape[], cellM = 500) {
    this.cell = cellM;
    this.shapes = shapes;
    shapes.forEach((s, id) => {
      if (!Number.isFinite(s.minX)) return;
      const [c0, r0] = this.cellOf(s.minX, s.minY);
      const [c1, r1] = this.cellOf(s.maxX, s.maxY);
      for (let c = c0; c <= c1; c++) for (let r = r0; r <= r1; r++) {
        const key = this.key(c, r);
        const list = this.cells.get(key);
        if (list) list.push(id);
        else this.cells.set(key, [id]);
      }
    });
  }

  private cellOf(x: number, y: number): [number, number] {
    return [Math.floor(x / this.cell), Math.floor(y / this.cell)];
  }

  private key(c: number, r: number): number {
    // Рамка Алматы ~30 км: индексы ячеек небольшие, упаковка в одно число безопасна.
    return (c + 100_000) * 200_000 + (r + 100_000);
  }

  /** Фигуры, граница которых ближе radius к точке: [id, расстояние], по возрастанию расстояния. */
  within(x: number, y: number, radius: number): [number, number][] {
    const [c0, r0] = this.cellOf(x - radius, y - radius);
    const [c1, r1] = this.cellOf(x + radius, y + radius);
    const seen = new Set<number>();
    const out: [number, number][] = [];
    for (let c = c0; c <= c1; c++) for (let r = r0; r <= r1; r++) {
      for (const id of this.cells.get(this.key(c, r)) ?? []) {
        if (seen.has(id)) continue;
        seen.add(id);
        const s = this.shapes[id];
        // Быстрый отсев по рамке фигуры.
        const dx = Math.max(s.minX - x, 0, x - s.maxX);
        const dy = Math.max(s.minY - y, 0, y - s.maxY);
        if (dx * dx + dy * dy > radius * radius) continue;
        const d = pointShapeDistance(x, y, s);
        if (d <= radius) out.push([id, d]);
      }
    }
    return out.sort((p, q) => p[1] - q[1] || p[0] - q[0]);
  }
}

export function distanceXY(a: XY, b: XY): number {
  return Math.hypot(a[0] - b[0], a[1] - b[1]);
}
