// Модель приложения поверх ядра: сеть, индекс фигур для своих клумб, оценка набора посадок.

import { GridIndex, distanceXY, project, projectGeometry, shapeCentroid } from '../lib/geo';
import type { Origin, XY } from '../lib/geo';
import { buildNetwork, evaluatePlacements, siteLinks } from '../lib/graph';
import type { Evaluation, Network, PatchState, Weighting } from '../lib/graph';
import type { Dataset, LonLat } from '../lib/types';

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
  const nets = new Map<Weighting, Network>();
  const netFor = (w: Weighting) => {
    let n = nets.get(w);
    if (!n) nets.set(w, (n = buildNetwork(props, data.sites.features.length, data.edges, { weighting: w, excludeNp: true, excludeNpParts, siteArea })));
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
    v = m.grid().within(x, y, m.maxEdge).filter(([id]) => m.net.active[id]);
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
 *  со своей клумбой — по прямой до центра площадки (полигонов площадок в файлах нет). */
function placementDistance(m: Model, a: Placement, b: Placement): number {
  if (a.kind === 'site' && b.kind === 'site') {
    for (const [t, dist] of m.net.siteToSites[a.site]) if (t === b.site) return dist;
    return Infinity;
  }
  return distanceXY(placementXY(m, a), placementXY(m, b));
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
