// Жадный оптимизатор мест посадки. Правила — как в pipeline/optimizer.py и docs/DATA-CONTRACT.md,
// чтобы браузер давал тот же выбор, что results.json (сверяет vitest на реальных данных).
//
// Как для доски:
// 1. При пороге d пятна собраны в компоненты (graph.ts). Площадка «достаёт» до групп, в которых есть
//    пятно ближе d (рёбра sp), и до уже выбранных площадок ближе d (рёбра ss).
// 2. Ход — одна площадка; цепочка из двух соседних площадок (ss ≤ d), каждая из которых достаёт
//    до группы, которой нет у другой; или цепочка из трёх s–m–u (m посередине может не доставать ни до чего).
//    По отдельности площадки цепочки разрыв не закрывают, а вместе — да (возражение 6, раздел 9 разбора).
// 3. Прирост хода — на сколько вырастет Σw² (сумма квадратов весов групп) после слияния групп,
//    до которых он достаёт. Сравниваем прирост НА ОДНУ площадку: прирост / длина хода.
// 4. Ничья: меньше площадок → больше суммарная площадь → меньшие номера.
// 5. N считается в площадках: ход длиннее остатка бюджета не рассматривается.
//    Стоп, когда ни один ход ничего не соединяет.
// 6. Точки, отбракованные полевой проверкой (net.candidate = 0), не участвуют ни в каком ходе.

import { UnionFind, evaluatePlacements, siteLinks } from './graph';
import type { Network, PatchState } from './graph';

export interface GreedyStep {
  step: number;
  /** Площадки хода; у цепочки — по порядку пути (s, t) или (s, m, u). */
  sites: number[];
  chain: boolean;
  /** Сколько площадок потрачено к концу шага. */
  nSites: number;
  /** Индекс связности после шага. */
  index: number;
  /** Сколько пятен получили связь с более крупной группой: сумма слитых групп без крупнейшей. */
  joined: number;
  /** Размеры (в пятнах) слитых групп, по убыванию. */
  groupSizes: number[];
  /** Прирост индекса за шаг. */
  gain: number;
}

/** Слияние двух отсортированных массивов без повторов. */
function union(a: number[], b: number[]): number[] {
  const out: number[] = [];
  let i = 0;
  let j = 0;
  while (i < a.length || j < b.length) {
    if (j >= b.length || (i < a.length && a[i] < b[j])) out.push(a[i++]);
    else if (i >= a.length || b[j] < a[i]) out.push(b[j++]);
    else {
      out.push(a[i]);
      i++;
      j++;
    }
  }
  return out;
}

/** Лежит ли отсортированный a целиком в отсортированном b. */
function subset(a: number[], b: number[]): boolean {
  let j = 0;
  for (const x of a) {
    while (j < b.length && b[j] < x) j++;
    if (j >= b.length || b[j] !== x) return false;
  }
  return true;
}

/** Соседи площадки по ss при пороге d. */
export function siteNeighbors(net: Network, s: number, d: number): number[] {
  const out: number[] = [];
  for (const [t, dist] of net.siteToSites[s]) if (dist <= d) out.push(t);
  return out;
}

interface Move {
  sites: number[];
  gain: number;
  area: number;
  sorted: number[];
}

/** a лучше b? Прирост на площадку (точно, без деления), меньше площадок, больше площадь, меньшие id. */
function better(a: Move, b: Move): boolean {
  const ka = a.sites.length;
  const kb = b.sites.length;
  const l = a.gain * kb;
  const r = b.gain * ka;
  if (l !== r) return l > r;
  if (ka !== kb) return ka < kb;
  if (a.area !== b.area) return a.area > b.area;
  for (let i = 0; i < ka; i++) if (a.sorted[i] !== b.sorted[i]) return a.sorted[i] < b.sorted[i];
  return false;
}

export interface GreedyOptions {
  maxChain?: number;
}

/** Жадный выбор, пока не потрачено n площадок. */
export function greedy(net: Network, state: PatchState, n: number, opts: GreedyOptions = {}): GreedyStep[] {
  const maxChain = opts.maxChain ?? 3;
  const nc = state.nComp;
  const M = net.nSites;
  const area = net.siteArea;
  const total = net.totalWeight;
  const links = Array.from({ length: M }, (_, s) => siteLinks(net, state, s));
  const near = Array.from({ length: M }, (_, s) => siteNeighbors(net, s, state.d));
  // Узлы: компоненты пятен 0..nc-1, площадки nc..nc+M-1. Вес и размер (в пятнах) — в корне.
  const uf = new UnionFind(nc + M);
  const w = new Float64Array(nc + M);
  const size = new Float64Array(nc + M);
  w.set(state.compWeight);
  for (let c = 0; c < nc; c++) size[c] = state.compSize[c];
  let sumSq = state.sumSq;
  const chosen = new Uint8Array(M);
  const cand = net.candidate;

  const rootsOf = (s: number): number[] => {
    const set = new Set<number>();
    for (const c of links[s]) set.add(uf.find(c));
    for (const t of near[s]) if (chosen[t]) set.add(uf.find(nc + t));
    return [...set].sort((x, y) => x - y);
  };
  // Прирост (Σw)² − Σw² по корням в порядке возрастания номера: с дробными весами порядок сложения
  // влияет на последние биты, а одинаковые наборы групп должны давать одинаковый прирост (как в Python).
  const gainOf = (roots: number[]) => {
    let sum = 0;
    let sq = 0;
    for (const r of roots) {
      sum += w[r];
      sq += w[r] * w[r];
    }
    return sum * sum - sq;
  };
  const makeMove = (sites: number[], gain: number): Move => ({
    sites,
    gain,
    area: sites.reduce((acc, s) => acc + area[s], 0),
    sorted: [...sites].sort((x, y) => x - y),
  });

  const steps: GreedyStep[] = [];
  let used = 0;
  while (used < n) {
    const chainCap = Math.min(maxChain, n - used);
    // Группы, до которых достаёт каждая свободная площадка, — пересчитываем на каждом шаге.
    const reach: number[][] = Array.from({ length: M }, (_, s) => (chosen[s] || !cand[s] ? [] : rootsOf(s)));
    let best: Move | null = null;
    let bestPerSite = 0; // лучший прирост на площадку — для точного отсечения троек
    const offer = (m: Move) => {
      if (m.gain > 0 && (!best || better(m, best))) best = m;
    };
    for (let s = 0; s < M; s++) {
      if (chosen[s] || !cand[s] || reach[s].length < 2) continue;
      const g = gainOf(reach[s]);
      bestPerSite = Math.max(bestPerSite, g);
      offer(makeMove([s], g));
    }
    if (chainCap >= 2) {
      for (let s = 0; s < M; s++) {
        const a = reach[s];
        if (chosen[s] || !cand[s] || !a.length) continue;
        for (const t of near[s]) {
          if (t <= s || chosen[t] || !cand[t]) continue;
          const b = reach[t];
          if (!b.length || subset(a, b) || subset(b, a)) continue; // иначе хватит одной площадки
          const g = gainOf(union(a, b));
          bestPerSite = Math.max(bestPerSite, g / 2);
          offer(makeMove([s, t], g));
        }
      }
    }
    if (chainCap >= 3) {
      for (let m = 0; m < M; m++) {
        if (chosen[m] || !cand[m]) continue;
        // Для каждого набора групп соседа — один представитель: с большей площадью, затем с меньшим id.
        // Прирост зависит только от групп, поэтому остальные соседи с тем же набором не нужны.
        const reps = new Map<string, number>();
        for (const t of near[m]) {
          if (chosen[t] || !cand[t] || !reach[t].length) continue;
          const key = reach[t].join(',');
          const cur = reps.get(key);
          if (cur === undefined || area[t] > area[cur] || (area[t] === area[cur] && t < cur)) reps.set(key, t);
        }
        if (reps.size < 2) continue;
        const ends = [...reps.values()].sort((x, y) => x - y);
        let everything = reach[m];
        for (const t of ends) everything = union(everything, reach[t]);
        if (gainOf(everything) / 3 <= bestPerSite) continue; // даже лучшая тройка тут не выиграет
        for (let i = 0; i < ends.length; i++) {
          const withA = union(reach[m], reach[ends[i]]);
          for (let j = i + 1; j < ends.length; j++) offer(makeMove([ends[i], m, ends[j]], gainOf(union(withA, reach[ends[j]]))));
        }
      }
    }
    if (!best) break;
    const move: Move = best;

    // Применяем ход: сливаем все группы, до которых он достаёт, и сами площадки.
    const rootSet = new Set<number>();
    for (const s of move.sites) for (const r of reach[s]) rootSet.add(r);
    const roots = [...rootSet].sort((x, y) => x - y);
    const sizes = roots.map((r) => size[r]).sort((x, y) => y - x);
    sumSq += gainOf(roots);
    let mw = 0;
    let ms = 0;
    for (const r of roots) {
      mw += w[r];
      ms += size[r];
    }
    const nodes = [...roots, ...move.sites.map((s) => nc + s)];
    for (const x of nodes.slice(1)) uf.union(nodes[0], x);
    const root = uf.find(nodes[0]);
    w[root] = mw;
    size[root] = ms;
    for (const s of move.sites) chosen[s] = 1;
    used += move.sites.length;

    const prevIndex = steps.length ? steps[steps.length - 1].index : state.index;
    const index = total > 0 ? sumSq / (total * total) : 0;
    steps.push({
      step: steps.length + 1,
      sites: move.sites,
      chain: move.sites.length > 1,
      nSites: used,
      index,
      joined: sizes.reduce((x, y) => x + y, 0) - sizes[0],
      groupSizes: sizes,
      gain: index - prevIndex,
    });
  }
  return steps;
}

/** Связность для произвольного набора площадок (what-if, случайная база). */
export function indexForSites(net: Network, state: PatchState, sites: number[], links?: number[][]): number {
  const nodes = sites.map((s) => ({ links: links ? links[s] : siteLinks(net, state, s) }));
  const pos = new Map(sites.map((s, k) => [s, k]));
  const pairs: [number, number][] = [];
  sites.forEach((s, k) => {
    for (const [t, dist] of net.siteToSites[s]) {
      const j = pos.get(t);
      if (j !== undefined && j > k && dist <= state.d) pairs.push([k, j]);
    }
  });
  return evaluatePlacements(state, net.totalWeight, nodes, pairs).index;
}

/** Детерминированный генератор случайных чисел (mulberry32). */
export function mulberry32(seed: number): () => number {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/** Квантиль с линейной интерполяцией (как statistics.quantiles(method="inclusive") и numpy по умолчанию). */
export function quantile(sorted: number[], q: number): number {
  if (sorted.length === 0) return NaN;
  const pos = (sorted.length - 1) * q;
  const lo = Math.floor(pos);
  const hi = Math.ceil(pos);
  return sorted[lo] + (sorted[hi] - sorted[lo]) * (pos - lo);
}

export interface RandomBaseline {
  median: number;
  p10: number;
  p90: number;
  runs: number;
}

/** Площадки-кандидаты, у которых есть хотя бы одно пятно (не нацпарк) ближе d, — из них берёт случайная база. */
export function touchingSites(net: Network, d: number): number[] {
  const out: number[] = [];
  for (let s = 0; s < net.nSites; s++) if (net.candidate[s] && net.siteToPatches[s].some(([, dist]) => dist <= d)) out.push(s);
  return out;
}

/**
 * Случайная база как в пайплайне: runs раз берём nMax площадок без повторов из touchingSites
 * и считаем индекс после первых k (k = 1..nMax). Генератор другой (mulberry32), поэтому числа
 * близки к results.json, но не совпадают; когда сценарий есть в results.json, показываем его.
 */
export function randomCurves(net: Network, state: PatchState, nMax = 20, runs = 100, seed = 20261130): RandomBaseline[] {
  const pool = touchingSites(net, state.d);
  const links = Array.from({ length: net.nSites }, (_, s) => siteLinks(net, state, s));
  const rnd = mulberry32(seed);
  const k = Math.min(nMax, pool.length);
  const ids = [...pool];
  const values: number[][] = Array.from({ length: k }, () => []);
  for (let r = 0; r < runs; r++) {
    // Частичное перемешивание Фишера — Йетса: первые k элементов — случайная выборка.
    for (let i = 0; i < k; i++) {
      const j = i + Math.floor(rnd() * (ids.length - i));
      [ids[i], ids[j]] = [ids[j], ids[i]];
    }
    for (let m = 1; m <= k; m++) values[m - 1].push(indexForSites(net, state, ids.slice(0, m), links));
  }
  return values.map((v) => {
    v.sort((a, b) => a - b);
    return { median: quantile(v, 0.5), p10: quantile(v, 0.1), p90: quantile(v, 0.9), runs };
  });
}
