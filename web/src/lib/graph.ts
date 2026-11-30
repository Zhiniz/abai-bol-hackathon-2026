// Граф зелёных зон и индекс связности (docs/DATA-CONTRACT.md, раздел «Индекс связности»).
//
// Узлы — пятна зелёных зон. Ребро — если расстояние между границами ≤ d.
// Компонента — группа пятен, между которыми пчела перелетает, не преодолевая разрыв больше d.
// Индекс = Σ wᶜ² / (Σ w)²: шанс, что два случайных пятна (или два случайных м² при весе по площади)
// лежат в одной компоненте. Нацпарк по умолчанию из графа убран, иначе он скрывает разрывы.

import type { EdgeTriple } from './types';

/** Вес пятна: 1 (по числу), площадь, или площадь × пригодность (по качеству, docs/DATA-CONTRACT.md). */
export type Weighting = 'count' | 'area' | 'quality';

export class UnionFind {
  readonly parent: Int32Array;

  constructor(n: number) {
    this.parent = new Int32Array(n);
    for (let i = 0; i < n; i++) this.parent[i] = i;
  }

  find(x: number): number {
    const p = this.parent;
    while (p[x] !== x) {
      p[x] = p[p[x]];
      x = p[x];
    }
    return x;
  }

  /** Объединяет множества; корнем остаётся меньший номер — так результат не зависит от порядка рёбер. */
  union(a: number, b: number): boolean {
    let ra = this.find(a);
    let rb = this.find(b);
    if (ra === rb) return false;
    if (rb < ra) [ra, rb] = [rb, ra];
    this.parent[rb] = ra;
    return true;
  }
}

/** Рёбра, отсортированные по расстоянию: для порога d берём префикс. */
export interface SortedEdges {
  a: Int32Array;
  b: Int32Array;
  dist: Float64Array;
}

export function sortEdges(list: EdgeTriple[]): SortedEdges {
  const order = list.map((_, i) => i).sort((i, j) => list[i][2] - list[j][2] || i - j);
  const a = new Int32Array(list.length);
  const b = new Int32Array(list.length);
  const dist = new Float64Array(list.length);
  order.forEach((k, i) => {
    a[i] = list[k][0];
    b[i] = list[k][1];
    dist[i] = list[k][2];
  });
  return { a, b, dist };
}

/** Сколько рёбер в префиксе с расстоянием ≤ d (бинарный поиск). */
export function prefixLength(e: SortedEdges, d: number): number {
  let lo = 0;
  let hi = e.dist.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (e.dist[mid] <= d) lo = mid + 1;
    else hi = mid;
  }
  return lo;
}

export interface PatchInfo {
  area_m2: number;
  np: boolean;
  np_part?: boolean;
  suit?: number | null;
}

/** Вес пятна в индексе. Без оценки пригодности вес «по качеству» — 0: такое пятно не тянет индекс. */
export function patchWeight(p: PatchInfo, w: Weighting): number {
  if (w === 'count') return 1;
  if (w === 'area') return p.area_m2;
  return p.area_m2 * (p.suit ?? 0);
}

export interface Network {
  nPatches: number;
  /** Сколько пятен участвует в графе (без исключённого нацпарка). */
  nActive: number;
  nSites: number;
  /** Площадь площадок, м² — для ничьих в оптимизаторе. */
  siteArea: number[];
  /** 1 — пятно участвует в графе (нацпарк исключён, если excludeNp). */
  active: Uint8Array;
  weight: Float64Array;
  totalWeight: number;
  weighting: Weighting;
  pp: SortedEdges;
  sp: SortedEdges;
  ss: SortedEdges;
  /** Соседи площадки по sp: [пятно, расстояние], по возрастанию расстояния. */
  siteToPatches: [number, number][][];
  /** Соседи площадки по ss: [площадка, расстояние]. */
  siteToSites: [number, number][][];
  /** 1 — точка может быть выбрана оптимизатором; 0 — отбракована полевой проверкой (verdict "bad").
   *  Рёбра у такой точки остаются: своя клумба пользователя там возможна. */
  candidate: Uint8Array;
}

export interface NetworkOptions {
  weighting?: Weighting;
  excludeNp?: boolean;
  /** Исключать все части нацпарка (np_part), а не только главное пятно. */
  excludeNpParts?: boolean;
  siteArea?: number[];
  /** Точки, которые не кандидаты (полевая проверка «bad»). */
  badSites?: boolean[];
}

export function buildNetwork(
  patches: PatchInfo[],
  nSites: number,
  edges: { pp: EdgeTriple[]; sp: EdgeTriple[]; ss: EdgeTriple[] },
  opts: NetworkOptions = {},
): Network {
  const weighting = opts.weighting ?? 'count';
  const excludeNp = opts.excludeNp ?? true;
  const n = patches.length;
  const active = new Uint8Array(n);
  const weight = new Float64Array(n);
  let totalWeight = 0;
  patches.forEach((p, i) => {
    if (excludeNp && (p.np || (opts.excludeNpParts && p.np_part))) return;
    active[i] = 1;
    weight[i] = patchWeight(p, weighting);
    totalWeight += weight[i];
  });
  const sp = sortEdges(edges.sp);
  const ss = sortEdges(edges.ss);
  const siteToPatches: [number, number][][] = Array.from({ length: nSites }, () => []);
  // Рёбра к точкам, которых ещё нет (файл точек грузится позже), пропускаем.
  for (let i = 0; i < sp.a.length; i++) {
    if (sp.a[i] < nSites && active[sp.b[i]]) siteToPatches[sp.a[i]].push([sp.b[i], sp.dist[i]]);
  }
  const siteToSites: [number, number][][] = Array.from({ length: nSites }, () => []);
  for (let i = 0; i < ss.a.length; i++) {
    if (ss.a[i] >= nSites || ss.b[i] >= nSites) continue;
    siteToSites[ss.a[i]].push([ss.b[i], ss.dist[i]]);
    siteToSites[ss.b[i]].push([ss.a[i], ss.dist[i]]);
  }
  const candidate = new Uint8Array(nSites).fill(1);
  opts.badSites?.forEach((bad, s) => {
    if (bad && s < nSites) candidate[s] = 0;
  });
  return {
    candidate,
    nPatches: n,
    nActive: active.reduce((a, b) => a + b, 0),
    nSites,
    siteArea: opts.siteArea ?? new Array(nSites).fill(0),
    active,
    weight,
    totalWeight,
    weighting,
    pp: sortEdges(edges.pp),
    sp,
    ss,
    siteToPatches,
    siteToSites,
  };
}

/** Компоненты пятен при пороге d. */
export interface PatchState {
  d: number;
  /** Номер компоненты для каждого пятна, −1 — пятно вне графа (нацпарк). */
  label: Int32Array;
  nComp: number;
  compWeight: Float64Array;
  compSize: Int32Array;
  /** Номер крупнейшей по весу компоненты. */
  largest: number;
  isolated: number;
  sumSq: number;
  index: number;
  /** Сколько рёбер pp ≤ d между активными пятнами. */
  edgeCount: number;
}

export function patchComponents(net: Network, d: number): PatchState {
  const uf = new UnionFind(net.nPatches);
  const len = prefixLength(net.pp, d);
  let edgeCount = 0;
  for (let i = 0; i < len; i++) {
    const a = net.pp.a[i];
    const b = net.pp.b[i];
    if (!net.active[a] || !net.active[b]) continue;
    edgeCount++;
    uf.union(a, b);
  }
  // Номера компонент — в порядке младшего пятна, как в пробе (label_components).
  const label = new Int32Array(net.nPatches).fill(-1);
  const rootLabel = new Int32Array(net.nPatches).fill(-1);
  let nComp = 0;
  for (let i = 0; i < net.nPatches; i++) {
    if (!net.active[i]) continue;
    const r = uf.find(i);
    if (rootLabel[r] < 0) rootLabel[r] = nComp++;
    label[i] = rootLabel[r];
  }
  const compWeight = new Float64Array(nComp);
  const compSize = new Int32Array(nComp);
  for (let i = 0; i < net.nPatches; i++) {
    if (label[i] < 0) continue;
    compWeight[label[i]] += net.weight[i];
    compSize[label[i]] += 1;
  }
  let sumSq = 0;
  let largest = 0;
  let isolated = 0;
  for (let c = 0; c < nComp; c++) {
    sumSq += compWeight[c] * compWeight[c];
    if (compWeight[c] > compWeight[largest]) largest = c;
    if (compSize[c] === 1) isolated++;
  }
  const t = net.totalWeight;
  return {
    d,
    label,
    nComp,
    compWeight,
    compSize,
    largest,
    isolated,
    sumSq,
    index: t > 0 ? sumSq / (t * t) : 0,
    edgeCount,
  };
}

/**
 * Узел-посадка (площадка из sites или своя клумба): с какими компонентами пятен он связан при пороге d.
 * Сама посадка веса не имеет — только соединяет.
 */
export interface PlacementNode {
  links: number[];
}

export interface Evaluation {
  index: number;
  nComp: number;
  isolated: number;
  /** Для каждой компоненты пятен — номер итоговой группы (корень). */
  groupOf: Int32Array;
  /** Для каждой посадки — корень её группы (−1, если посадка ни с чем не связана). */
  placementGroup: Int32Array;
  groupWeight: Map<number, number>;
  groupSize: Map<number, number>;
  largestGroup: number;
}

/**
 * Связность после посадок. pairs — пары посадок ближе d друг к другу (они тоже соединяются).
 * Компоненты пятен — узлы 0..nComp-1, посадки — nComp..nComp+P-1.
 */
export function evaluatePlacements(
  state: PatchState,
  totalWeight: number,
  nodes: PlacementNode[],
  pairs: [number, number][],
): Evaluation {
  const nc = state.nComp;
  const uf = new UnionFind(nc + nodes.length);
  nodes.forEach((node, k) => {
    for (const c of node.links) uf.union(nc + k, c);
  });
  for (const [i, j] of pairs) uf.union(nc + i, nc + j);

  const groupOf = new Int32Array(nc);
  const groupWeight = new Map<number, number>();
  const groupSize = new Map<number, number>();
  for (let c = 0; c < nc; c++) {
    const r = uf.find(c);
    groupOf[c] = r;
    groupWeight.set(r, (groupWeight.get(r) ?? 0) + state.compWeight[c]);
    groupSize.set(r, (groupSize.get(r) ?? 0) + state.compSize[c]);
  }
  let sumSq = 0;
  let isolated = 0;
  let largestGroup = -1;
  for (const [r, w] of groupWeight) {
    sumSq += w * w;
    if (groupSize.get(r) === 1) isolated++;
    if (largestGroup < 0 || w > (groupWeight.get(largestGroup) ?? 0) || (w === groupWeight.get(largestGroup) && r < largestGroup)) {
      largestGroup = r;
    }
  }
  const placementGroup = new Int32Array(nodes.length);
  nodes.forEach((_, k) => {
    const r = uf.find(nc + k);
    placementGroup[k] = r < nc ? r : -1;
  });
  return {
    index: totalWeight > 0 ? sumSq / (totalWeight * totalWeight) : 0,
    nComp: groupWeight.size,
    isolated,
    groupOf,
    placementGroup,
    groupWeight,
    groupSize,
    largestGroup,
  };
}

/** Компоненты пятен, с которыми связана площадка при пороге d (без повторов, по возрастанию). */
export function siteLinks(net: Network, state: PatchState, site: number): number[] {
  const set = new Set<number>();
  for (const [p, dist] of net.siteToPatches[site]) {
    if (dist > state.d) break; // список отсортирован по расстоянию
    set.add(state.label[p]);
  }
  return [...set].sort((a, b) => a - b);
}
