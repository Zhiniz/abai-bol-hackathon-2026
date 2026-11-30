// Модель приложения поверх ядра: сеть, индекс фигур для своих клумб, оценка набора посадок.

import { GridIndex, closestPointOnShape, distanceXY, project, projectGeometry, shapeCentroid, unproject } from '../lib/geo';
import type { Origin, XY } from '../lib/geo';
import { buildNetwork, evaluatePlacements, siteLinks } from '../lib/graph';
import type { Evaluation, Network, PatchState, Weighting } from '../lib/graph';
import type { Dataset, GapJson, LonLat } from '../lib/types';

/** Посадка: площадка из sites (id) или своя клумба в произвольной точке. */
export type Placement =
  | { kind: 'site'; site: number; by: 'opt' | 'user'; step?: number }
  | { kind: 'custom'; lon: number; lat: number; by: 'user' };

export const placementKey = (p: Placement) =>
  p.kind === 'site' ? `s${p.site}` : `c${p.lon.toFixed(5)}_${p.lat.toFixed(5)}`;

export interface Model {
  data: Dataset;
  net: Network;
  origin: Origin;
  /** Центроиды пятен [lon, lat] — для линий-связей. */
  centroids: LonLat[];
  siteXY: XY[];
  siteLonLat: LonLat[];
  /** Сеточный индекс пятен; строится при первой своей клумбе. */
  grid: () => GridIndex;
  maxEdge: number;
  /** Кеш: соседи своей клумбы [пятно, расстояние] до maxEdge. */
  customCache: Map<string, [number, number][]>;
  weighting: Weighting;
  /** Та же модель с другим весом пятна (по числу или по площади); геометрия общая. */
  withWeighting: (w: Weighting) => Model;
}

export function buildModel(data: Dataset): Model {
  const origin = data.meta.origin ?? { lat0: 43.25, lon0: 76.925 };
  const props = data.patches.features.map((f) => f.properties);
  // id пятна совпадает с индексом в массиве — проверяем, иначе рёбра укажут не туда.
  props.forEach((p, i) => {
    if (p.id !== i) throw new Error(`patches.geojson: id ${p.id} на позиции ${i}`);
  });
  // Ничьи в оптимизаторе решает площадь куска участка (part_m2), у старых файлов — площадь площадки.
  const siteArea = data.sites.features.map((f) => f.properties.part_m2 ?? f.properties.area_m2 ?? 0);
  const excludeNpParts = !!data.results?.exclude_np_parts;
  // Точки, которые полевая проверка забраковала, не кандидаты (docs/DATA-CONTRACT.md, sites.geojson).
  const badSites = data.sites.features.map((f) => f.properties.check?.verdict === 'bad');
  const nets = new Map<Weighting, Network>();
  const netFor = (w: Weighting) => {
    let n = nets.get(w);
    if (!n) nets.set(w, (n = buildNetwork(props, data.sites.features.length, data.edges, { weighting: w, excludeNp: true, excludeNpParts, siteArea, badSites })));
    return n;
  };
  let grid: GridIndex | null = null;
  const models = new Map<Weighting, Model>();
  const base = {
    data,
    origin,
    centroids: data.patches.features.map((f) => shapeCentroid(f.geometry)),
    siteLonLat: data.sites.features.map((f) => f.geometry.coordinates),
    siteXY: data.sites.features.map((f) => project(f.geometry.coordinates[0], f.geometry.coordinates[1], origin)),
    grid: () => (grid ??= new GridIndex(data.patches.features.map((f) => projectGeometry(f.geometry, origin)), 400)),
    maxEdge: data.meta.max_edge_m ?? data.edges.max_m ?? 1000,
    customCache: new Map<string, [number, number][]>(),
  };
  const make = (w: Weighting): Model => {
    let m = models.get(w);
    if (!m) models.set(w, (m = { ...base, net: netFor(w), weighting: w, withWeighting: make }));
    return m;
  };
  return make('count');
}

function customNeighbors(m: Model, p: Extract<Placement, { kind: 'custom' }>): [number, number][] {
  const key = placementKey(p);
  let v = m.customCache.get(key);
  if (!v) {
    const [x, y] = project(p.lon, p.lat, m.origin);
    // Расстояния в файлах — целые метры; своя клумба сравнивается с d так же.
    v = m.grid()
      .within(x, y, m.maxEdge)
      .filter(([id]) => m.net.active[id])
      .map(([id, dist]): [number, number] => [id, Math.round(dist)]);
    m.customCache.set(key, v);
  }
  return v;
}

export function placementLonLat(m: Model, p: Placement): LonLat {
  return p.kind === 'site' ? m.siteLonLat[p.site] : [p.lon, p.lat];
}

function placementXY(m: Model, p: Placement): XY {
  return p.kind === 'site' ? m.siteXY[p.site] : project(p.lon, p.lat, m.origin);
}

/** Пятна, ближе d к посадке: [пятно, расстояние]. */
export function placementPatches(m: Model, p: Placement, d: number): [number, number][] {
  const list = p.kind === 'site' ? m.net.siteToPatches[p.site] : customNeighbors(m, p);
  return list.filter(([, dist]) => dist <= d);
}

export function placementLinks(m: Model, st: PatchState, p: Placement): number[] {
  if (p.kind === 'site') return siteLinks(m.net, st, p.site);
  const set = new Set<number>();
  for (const [id] of placementPatches(m, p, st.d)) set.add(st.label[id]);
  return [...set].sort((a, b) => a - b);
}

/** Расстояние между двумя посадками. Площадка–площадка — по рёбрам ss (между полигонами),
 *  со своей клумбой — по прямой до точки посадки, округлённо до метра, как в файлах. */
function placementDistance(m: Model, a: Placement, b: Placement): number {
  if (a.kind === 'site' && b.kind === 'site') {
    for (const [t, dist] of m.net.siteToSites[a.site]) if (t === b.site) return dist;
    return Infinity;
  }
  return Math.round(distanceXY(placementXY(m, a), placementXY(m, b)));
}

export interface Scene {
  evaluation: Evaluation;
  links: number[][];
  pairs: [number, number][];
}

export function evaluateScene(m: Model, st: PatchState, placements: Placement[]): Scene {
  const links = placements.map((p) => placementLinks(m, st, p));
  const pairs: [number, number][] = [];
  for (let i = 0; i < placements.length; i++)
    for (let j = i + 1; j < placements.length; j++)
      if (placementDistance(m, placements[i], placements[j]) <= st.d) pairs.push([i, j]);
  const evaluation = evaluatePlacements(st, m.net.totalWeight, links.map((l) => ({ links: l })), pairs);
  return { evaluation, links, pairs };
}

/** Вклад одной посадки: индекс с ней минус индекс без неё; размеры групп, которые она соединяет. */
export function placementEffect(m: Model, st: PatchState, placements: Placement[], k: number) {
  const all = evaluateScene(m, st, placements);
  const rest = placements.filter((_, i) => i !== k);
  const without = evaluateScene(m, st, rest);
  // Какие группы (в сцене без этой клумбы) она касается: напрямую и через соседние клумбы.
  const roots = new Set<number>();
  for (const c of all.links[k]) roots.add(without.evaluation.groupOf[c]);
  for (const [i, j] of all.pairs) {
    const other = i === k ? j : j === k ? i : -1;
    if (other < 0) continue;
    const g = without.evaluation.placementGroup[other < k ? other : other - 1];
    if (g >= 0) roots.add(without.evaluation.groupOf[g]);
  }
  const sizes = [...roots].map((r) => without.evaluation.groupSize.get(r) ?? 0).sort((a, b) => b - a);
  const mainRoot = without.evaluation.largestGroup;
  return {
    gain: all.evaluation.index - without.evaluation.index,
    sizes,
    touchesMain: roots.has(mainRoot),
    joined: sizes.length >= 2 ? sizes.reduce((a, b) => a + b, 0) - sizes[0] : 0,
  };
}

/** Линия разрыва, который клумбой не закрыть: край пятна главной группы → середина → край пятна группы. */
export function gapLine(m: Model, gap: GapJson): LonLat[] {
  const [mx, my] = project(gap.mid[0], gap.mid[1], m.origin);
  const shapes = m.grid().shapes;
  const end = (patch: number): LonLat => {
    const s = shapes[patch];
    if (!s) return gap.mid;
    const [x, y] = closestPointOnShape(mx, my, s);
    return unproject(x, y, m.origin);
  };
  return [end(gap.pair[0]), gap.mid, end(gap.pair[1])];
}

/** Коридор: от посадки до ближайшего края каждой группы, до которой она достаёт при пороге d. */
export interface Corridor {
  from: LonLat;
  to: LonLat;
  dist: number;
  /** Номер компоненты пятен. */
  comp: number;
  patch: number;
}

export function corridors(m: Model, st: PatchState, p: Placement): Corridor[] {
  const from = placementLonLat(m, p);
  const [x, y] = placementXY(m, p);
  const shapes = m.grid().shapes;
  const seen = new Set<number>();
  const out: Corridor[] = [];
  // Список отсортирован по расстоянию: первое пятно компоненты — ближайшее.
  for (const [patch, dist] of placementPatches(m, p, st.d)) {
    const c = st.label[patch];
    if (c < 0 || seen.has(c)) continue;
    seen.add(c);
    const [qx, qy] = closestPointOnShape(x, y, shapes[patch]);
    out.push({ from, to: unproject(qx, qy, m.origin), dist, comp: c, patch });
  }
  return out;
}

/**
 * «Горячие» площадки: прирост индекса, если поставить клумбу ещё и здесь (за один проход по всем точкам).
 * Возвращает [площадка, прирост] по убыванию прироста, только с приростом > 0. Точки, которые соединяют
 * одни и те же группы (соседние точки одного двора), дают одно место — лучшую из них, чтобы подсветка
 * показывала разные возможности, а не 30 точек одного участка.
 */
export function hotSites(m: Model, st: PatchState, placements: Placement[], ev: Evaluation, limit = 30, dedupe = true): [number, number][] {
  const taken = new Set(placements.filter((p) => p.kind === 'site').map((p) => (p as { site: number }).site));
  // Группы посадок рядом с площадкой: соседние площадки по ss и свои клумбы по прямой.
  const placedSite = new Map<number, number>();
  placements.forEach((p, k) => {
    if (p.kind === 'site') placedSite.set(p.site, k);
  });
  const customs = placements
    .map((p, k) => [p, k] as const)
    .filter(([p]) => p.kind === 'custom')
    .map(([p, k]) => ({ xy: placementXY(m, p), k }));
  const T = m.net.totalWeight;
  const out: [number, number][] = [];
  const sets: string[] = [];
  const roots = new Set<number>();
  for (let s = 0; s < m.net.nSites; s++) {
    if (taken.has(s) || !m.net.candidate[s]) continue;
    roots.clear();
    for (const [patch, dist] of m.net.siteToPatches[s]) {
      if (dist > st.d) break;
      roots.add(ev.groupOf[st.label[patch]]);
    }
    if (!roots.size) continue;
    for (const [t, dist] of m.net.siteToSites[s]) {
      const k = placedSite.get(t);
      if (k !== undefined && dist <= st.d && ev.placementGroup[k] >= 0) roots.add(ev.placementGroup[k]);
    }
    for (const c of customs) {
      if (ev.placementGroup[c.k] >= 0 && Math.round(distanceXY(c.xy, m.siteXY[s])) <= st.d) roots.add(ev.placementGroup[c.k]);
    }
    if (roots.size < 2) continue;
    let sum = 0;
    let sq = 0;
    for (const r of roots) {
      const w = ev.groupWeight.get(r) ?? 0;
      sum += w;
      sq += w * w;
    }
    const gain = T > 0 ? (sum * sum - sq) / (T * T) : 0;
    if (gain > 1e-9) {
      out.push([s, gain]);
      sets.push([...roots].sort((a, b) => a - b).join(','));
    }
  }
  const order = out.map((_, i) => i).sort((a, b) => out[b][1] - out[a][1] || out[a][0] - out[b][0]);
  const seen = new Set<string>();
  const res: [number, number][] = [];
  for (const i of order) {
    if (dedupe && seen.has(sets[i])) continue;
    seen.add(sets[i]);
    res.push(out[i]);
    if (res.length >= limit) break;
  }
  return res;
}
