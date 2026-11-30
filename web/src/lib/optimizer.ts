// Жадный оптимизатор мест посадки.
//
// Как для доски:
// 1. При пороге d пятна собраны в компоненты (graph.ts). Площадка s «касается» компонент,
//    в которых есть пятно ближе d к ней (рёбра sp). Две площадки ближе d друг к другу (ss) тоже связаны.
// 2. Кандидаты — одиночные площадки и цепочки из 2–3 площадок. Цепочка — путь s–t или s–t–u
//    по рёбрам ss ≤ d: по отдельности её площадки разрыв не закрывают, а вместе — да
//    (возражение 6 в разделе 9 docs/CASE-BREAKDOWN.md).
// 3. На каждом шаге считаем прирост Σw² (сумма квадратов весов групп) от каждого кандидата
//    и берём лучший. У цепочки прирост делится на число площадок — так честно сравнить
//    «одна клумба» и «три клумбы». При равенстве: меньше площадок, затем меньшие номера.
// 4. Выбранные площадки остаются в графе: следующие кандидаты могут соединиться и через них.
// 5. Останавливаемся, когда набрали N площадок или ни один кандидат ничего не соединяет.

import { UnionFind, evaluatePlacements, siteLinks } from './graph';
import type { Network, PatchState } from './graph';

export interface GreedyStep {
  step: number;
  sites: number[];
  chain: boolean;
  /** Индекс связности после шага. */
  index: number;
  /** Сколько пятен получили связь с более крупной группой (как в пробе 8.3). */
  joined: number;
  /** Размеры (в пятнах) групп, которые соединил шаг, по убыванию. */
  groupSizes: number[];
  /** Прирост индекса за шаг. */
  gain: number;
}

export interface Candidate {
  sites: number[]; // по возрастанию
  /** Компоненты пятен, которых касается кандидат. */
  links: number[];
}

export interface CandidatePool {
  links: number[][]; // по площадкам
  singles: Candidate[];
  chains: Candidate[];
}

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

function lexLess(a: number[], b: number[]): boolean {
  for (let i = 0; i < Math.min(a.length, b.length); i++) if (a[i] !== b[i]) return a[i] < b[i];
  return a.length < b.length;
}

/** Соседи площадки по ss при пороге d. */
export function siteNeighbors(net: Network, s: number, d: number): number[] {
  const out: number[] = [];
  for (const [t, dist] of net.siteToSites[s]) if (dist <= d) out.push(t);
  return out;
}

/**
 * Кандидаты при пороге d.
 * Цепочка берётся, только если каждая её крайняя площадка добавляет компоненту, которой нет у остальных,
 * и связи цепочки охватывают ≥ 2 компоненты. Из цепочек с одинаковым набором связей оставляем одну:
 * с меньшим числом площадок, затем с меньшими номерами. Цепочку, чей набор совпадает с набором
 * одиночной площадки, не берём — одиночная дешевле.
 * Для средней площадки t среди соседей с одинаковым набором связей берём соседа с меньшим номером
 * (они взаимозаменяемы), иначе тройки растут квадратично.
 */
export function buildCandidates(net: Network, state: PatchState, maxChain = 3): CandidatePool {
  const d = state.d;
  const links = Array.from({ length: net.nSites }, (_, s) => siteLinks(net, state, s));
  const keyOf = (l: number[]) => l.join(',');
  const singles: Candidate[] = links.map((l, s) => ({ sites: [s], links: l }));
  const singleKeys = new Set(singles.filter((c) => c.links.length >= 2).map((c) => keyOf(c.links)));
  const chainByKey = new Map<string, Candidate>();

  const offer = (sites: number[], l: number[]) => {
    if (l.length < 2) return;
    const key = keyOf(l);
    if (singleKeys.has(key)) return;
    const sorted = [...sites].sort((a, b) => a - b);
    const prev = chainByKey.get(key);
    if (!prev || sorted.length < prev.sites.length || (sorted.length === prev.sites.length && lexLess(sorted, prev.sites))) {
      chainByKey.set(key, { sites: sorted, links: l });
    }
  };

  if (maxChain >= 2) {
    for (let s = 0; s < net.nSites; s++) {
      const ls = links[s];
      const nbrs = siteNeighbors(net, s, d);
      // Пары s–t.
      if (ls.length > 0) {
        for (const t of nbrs) {
          if (t <= s || links[t].length === 0) continue;
          const u = union(ls, links[t]);
          if (u.length > ls.length && u.length > links[t].length) offer([s, t], u);
        }
      }
      // Тройки с серединой s: крайние a–s–b.
      if (maxChain >= 3) {
        const reps = new Map<string, number>();
        for (const t of nbrs) {
          if (links[t].length === 0) continue;
          const k = keyOf(links[t]);
          const cur = reps.get(k);
          if (cur === undefined || t < cur) reps.set(k, t);
        }
        const ends = [...reps.values()].sort((a, b) => a - b);
        for (let i = 0; i < ends.length; i++) {
          const a = ends[i];
          const la = union(links[a], ls);
          for (let j = i + 1; j < ends.length; j++) {
            const b = ends[j];
            const lb = links[b];
            if (subset(lb, la)) continue; // b ничего не добавляет
            const lsb = union(ls, lb);
            if (subset(links[a], lsb)) continue; // a ничего не добавляет
            offer([a, s, b], union(la, lb));
          }
        }
      }
    }
  }
  const chains = [...chainByKey.values()].sort((p, q) => (lexLess(p.sites, q.sites) ? -1 : 1));
  return { links, singles, chains };
}

export interface GreedyOptions {
  maxChain?: number;
  pool?: CandidatePool;
}

/** Жадный выбор до n площадок. */
export function greedy(net: Network, state: PatchState, n: number, opts: GreedyOptions = {}): GreedyStep[] {
  const pool = opts.pool ?? buildCandidates(net, state, opts.maxChain ?? 3);
  const nc = state.nComp;
  const total = net.totalWeight;
  const uf = new UnionFind(nc + net.nSites);
  // Вес и размер группы хранятся в корне.
  const w = new Float64Array(nc + net.nSites);
  const size = new Float64Array(nc + net.nSites);
  w.set(state.compWeight);
  for (let c = 0; c < nc; c++) size[c] = state.compSize[c];
  let sumSq = state.sumSq;
  const placed = new Uint8Array(net.nSites);
  // Размещённые соседи каждой площадки (по ss ≤ d).
  const placedNbrs: number[][] = Array.from({ length: net.nSites }, () => []);
  const nbrCache = new Map<number, number[]>();
  const nbrs = (s: number) => {
    let v = nbrCache.get(s);
    if (!v) nbrCache.set(s, (v = siteNeighbors(net, s, state.d)));
    return v;
  };

  const roots = new Set<number>();
  const touched = (sites: number[]) => {
    roots.clear();
    for (const s of sites) {
      for (const c of pool.links[s]) roots.add(uf.find(c));
      for (const p of placedNbrs[s]) roots.add(uf.find(nc + p));
    }
    return roots;
  };
  const gainOf = (sites: number[]) => {
    const r = touched(sites);
    if (r.size < 2) return 0;
    let sum = 0;
    let sq = 0;
    for (const x of r) {
      sum += w[x];
      sq += w[x] * w[x];
    }
    return sum * sum - sq;
  };

  const steps: GreedyStep[] = [];
  let used = 0;
  let singles = pool.singles;
  let chains = pool.chains;
  while (used < n) {
    const budget = n - used;
    let best: Candidate | null = null;
    let bestScore = 0;
    const consider = (c: Candidate) => {
      if (c.sites.length > budget) return;
      const g = gainOf(c.sites);
      if (g <= 0) return;
      const score = g / c.sites.length;
      if (
        !best ||
        score > bestScore ||
        (score === bestScore &&
          (c.sites.length < best.sites.length || (c.sites.length === best.sites.length && lexLess(c.sites, best.sites))))
      ) {
        best = c;
        bestScore = score;
      }
    };
    for (const c of singles) consider(c);
    for (const c of chains) consider(c);
    if (!best) break;
    const chosen: Candidate = best;

    // Применяем: объединяем все затронутые группы и сами площадки.
    const r = [...touched(chosen.sites)];
    const sizes = r.map((x) => size[x]).sort((a, b) => b - a);
    const joined = sizes.reduce((a, b) => a + b, 0) - sizes[0];
    for (const x of r) sumSq -= w[x] * w[x];
    for (const s of chosen.sites) {
      for (const c of pool.links[s]) uf.union(nc + s, c);
      for (const p of placedNbrs[s]) uf.union(nc + s, nc + p);
    }
    // Цепочка внутри связна по построению; на всякий случай связываем её площадки явно.
    for (let i = 1; i < chosen.sites.length; i++) uf.union(nc + chosen.sites[0], nc + chosen.sites[i]);
    const root = uf.find(nc + chosen.sites[0]);
    let mw = 0;
    let ms = 0;
    for (const x of r) {
      mw += w[x];
      ms += size[x];
    }
    w[root] = mw;
    size[root] = ms;
    sumSq += mw * mw;

    for (const s of chosen.sites) {
      placed[s] = 1;
      for (const t of nbrs(s)) placedNbrs[t].push(s);
    }
    used += chosen.sites.length;
    const prevIndex = steps.length ? steps[steps.length - 1].index : state.index;
    const index = total > 0 ? sumSq / (total * total) : 0;
    steps.push({
      step: steps.length + 1,
      sites: chosen.sites,
      chain: chosen.sites.length > 1,
      index,
      joined,
      groupSizes: sizes,
      gain: index - prevIndex,
    });
    singles = singles.filter((c) => !placed[c.sites[0]]);
    chains = chains.filter((c) => !c.sites.some((s) => placed[s]));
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

/** Квантиль с линейной интерполяцией (как numpy.percentile по умолчанию). */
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

/** База: n случайных площадок из всех, runs повторов с фиксированным зерном. */
export function randomBaseline(
  net: Network,
  state: PatchState,
  n: number,
  runs = 100,
  seed = 20261130,
  pool?: CandidatePool,
): RandomBaseline {
  const links = pool?.links ?? Array.from({ length: net.nSites }, (_, s) => siteLinks(net, state, s));
  const rnd = mulberry32(seed);
  const k = Math.min(n, net.nSites);
  const ids = Array.from({ length: net.nSites }, (_, i) => i);
  const values: number[] = [];
  for (let r = 0; r < runs; r++) {
    // Частичное перемешивание Фишера — Йетса: первые k элементов — случайная выборка.
    for (let i = 0; i < k; i++) {
      const j = i + Math.floor(rnd() * (ids.length - i));
      [ids[i], ids[j]] = [ids[j], ids[i]];
    }
    values.push(indexForSites(net, state, ids.slice(0, k), links));
  }
  values.sort((a, b) => a - b);
  return { median: quantile(values, 0.5), p10: quantile(values, 0.1), p90: quantile(values, 0.9), runs };
}
