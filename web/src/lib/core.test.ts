import { describe, expect, it } from 'vitest';
import { existsSync, readFileSync } from 'node:fs';
import { GridIndex, pointShapeDistance, project, projectGeometry, unproject } from './geo';
import { buildNetwork, patchComponents, evaluatePlacements } from './graph';
import type { Network, PatchState } from './graph';
import { buildCandidates, greedy, indexForSites, randomBaseline } from './optimizer';
import type { Candidate } from './optimizer';
import type { EdgesFile, FeatureCollection, PatchFeature, PatchGeometry, ResultsFile } from './types';

import fxPatches from '../fixtures/patches.json';
import fxEdges from '../fixtures/edges.json';
import fxSites from '../fixtures/sites.json';

const patches = fxPatches as unknown as FeatureCollection<PatchFeature>;
const edges = fxEdges as unknown as EdgesFile;
const fixtureNet = () =>
  buildNetwork(patches.features.map((f) => f.properties), fxSites.features.length, edges, { excludeNp: true });

describe('geo', () => {
  it('проекция совпадает с формулой контракта и обратима', () => {
    const [x, y] = project(76.925, 43.25);
    expect(x).toBe(0);
    expect(y).toBe(0);
    // 0,001° широты ≈ 111,2 м
    expect(project(76.925, 43.251)[1]).toBeCloseTo(111.195, 2);
    const [lon, lat] = unproject(...project(76.95, 43.3));
    expect(lon).toBeCloseTo(76.95, 10);
    expect(lat).toBeCloseTo(43.3, 10);
  });

  it('расстояние точка–полигон: внутри 0, снаружи до границы', () => {
    const [x0, y0] = project(76.92, 43.24);
    const sq = (s: number): PatchGeometry => {
      const pts = [[0, 0], [s, 0], [s, s], [0, s], [0, 0]].map(([dx, dy]) => unproject(x0 + dx, y0 + dy));
      return { type: 'Polygon', coordinates: [pts] };
    };
    const shape = projectGeometry(sq(100));
    expect(pointShapeDistance(x0 + 50, y0 + 50, shape)).toBe(0);
    expect(pointShapeDistance(x0 + 150, y0 + 50, shape)).toBeCloseTo(50, 6);
    expect(pointShapeDistance(x0 + 130, y0 + 140, shape)).toBeCloseTo(50, 6);
  });

  it('сеточный индекс находит те же пятна, что перебор', () => {
    const shapes = patches.features.map((f) => projectGeometry(f.geometry));
    const grid = new GridIndex(shapes, 300);
    const [px, py] = project(76.935, 43.25);
    const fast = grid.within(px, py, 700).map(([id]) => id).sort((a, b) => a - b);
    const brute = shapes
      .map((s, id) => [id, pointShapeDistance(px, py, s)] as const)
      .filter(([, d]) => d <= 700)
      .map(([id]) => id)
      .sort((a, b) => a - b);
    expect(fast).toEqual(brute);
    expect(fast.length).toBeGreaterThan(3);
  });
});

describe('graph', () => {
  it('компоненты фикстуры при 300 м: A, B, C, D и 4 одиночки, нацпарк исключён', () => {
    const st = patchComponents(fixtureNet(), 300);
    expect(st.nComp).toBe(8);
    expect(st.isolated).toBe(4);
    expect(st.label[0]).toBe(-1);
    const sizes = [...st.compSize].sort((a, b) => b - a);
    expect(sizes).toEqual([12, 6, 4, 3, 1, 1, 1, 1]);
    // Σ wᶜ² / (Σ w)² при весе 1 на пятно
    expect(st.index).toBeCloseTo((144 + 36 + 16 + 9 + 4) / 29 ** 2, 12);
  });

  it('при 1000 м все городские пятна, кроме дальних одиночек, в одной группе', () => {
    const st = patchComponents(fixtureNet(), 1000);
    expect(Math.max(...st.compSize)).toBe(26);
  });

  it('с нацпарком и весом по площади индекс считается по площадям', () => {
    const net = buildNetwork(patches.features.map((f) => f.properties), 15, edges, { excludeNp: false, weighting: 'area' });
    const st = patchComponents(net, 300);
    const total = patches.features.reduce((s, f) => s + f.properties.area_m2, 0);
    expect(net.totalWeight).toBe(total);
    expect(st.nComp).toBe(9);
  });
});

describe('optimizer: фикстура', () => {
  it('жадный выбор: мост, затем пара, затем тройка, затем одиночка', () => {
    const net = fixtureNet();
    const st = patchComponents(net, 300);
    const steps = greedy(net, st, 10);
    expect(steps.map((s) => s.sites)).toEqual([[0], [5, 6], [2, 3, 4], [9]]);
    expect(steps.map((s) => s.chain)).toEqual([false, true, true, false]);
    expect(steps.map((s) => s.joined)).toEqual([6, 3, 4, 1]);
    // После всех шагов в группе 26 пятен из 29
    expect(steps[3].index).toBeCloseTo((26 ** 2 + 3) / 29 ** 2, 12);
  });

  it('бюджет N ограничивает число площадок, цепочка не превышает остаток', () => {
    const net = fixtureNet();
    const st = patchComponents(net, 300);
    const steps = greedy(net, st, 2);
    expect(steps.flatMap((s) => s.sites).length).toBeLessThanOrEqual(2);
    expect(steps.map((s) => s.sites)).toEqual([[0], [9]]);
  });

  it('индекс шага совпадает с пересчётом what-if на том же наборе', () => {
    const net = fixtureNet();
    const st = patchComponents(net, 300);
    const steps = greedy(net, st, 10);
    const chosen: number[] = [];
    for (const s of steps) {
      chosen.push(...s.sites);
      expect(indexForSites(net, st, chosen)).toBeCloseTo(s.index, 12);
    }
  });

  it('совпадает с наивным жадным, который пересчитывает индекс с нуля', () => {
    const net = fixtureNet();
    for (const d of [100, 200, 300, 500]) {
      const st = patchComponents(net, d);
      expect(greedy(net, st, 10).map((s) => s.sites)).toEqual(naiveGreedy(net, st, 10));
    }
  });

  it('случайная база детерминирована и не лучше жадного', () => {
    const net = fixtureNet();
    const st = patchComponents(net, 300);
    const a = randomBaseline(net, st, 5, 50, 1);
    const b = randomBaseline(net, st, 5, 50, 1);
    expect(a).toEqual(b);
    const g = greedy(net, st, 5);
    expect(g[g.length - 1].index).toBeGreaterThanOrEqual(a.p90);
    expect(a.p10).toBeLessThanOrEqual(a.median);
  });
});

/** Эталон: перебирает тех же кандидатов, но считает индекс через полный пересчёт. */
function naiveGreedy(net: Network, st: PatchState, n: number): number[][] {
  const pool = buildCandidates(net, st);
  const all: Candidate[] = [...pool.singles, ...pool.chains];
  const chosen: number[] = [];
  const out: number[][] = [];
  let cur = st.index;
  for (;;) {
    let best: Candidate | null = null;
    let bestScore = 0;
    for (const c of all) {
      if (c.sites.some((s) => chosen.includes(s)) || chosen.length + c.sites.length > n) continue;
      const gain = indexForSites(net, st, [...chosen, ...c.sites]) - cur;
      const score = gain / c.sites.length;
      const better =
        !best ||
        score > bestScore + 1e-12 ||
        (Math.abs(score - bestScore) <= 1e-12 &&
          (c.sites.length < best.sites.length || (c.sites.length === best.sites.length && c.sites.join() < best.sites.join())));
      if (gain > 1e-12 && better) {
        best = c;
        bestScore = score;
      }
    }
    if (!best) return out;
    chosen.push(...best.sites);
    out.push(best.sites);
    cur = indexForSites(net, st, chosen);
  }
}

describe('evaluatePlacements', () => {
  it('своя клумба без связей не меняет индекс, мост между группами — повышает', () => {
    const net = fixtureNet();
    const st = patchComponents(net, 300);
    expect(evaluatePlacements(st, net.totalWeight, [{ links: [] }], []).index).toBeCloseTo(st.index, 12);
    const a = st.label[1];
    const b = st.label[13];
    const e = evaluatePlacements(st, net.totalWeight, [{ links: [a, b] }], []);
    expect(e.index).toBeGreaterThan(st.index);
    expect(e.nComp).toBe(st.nComp - 1);
  });
});

// Сверка с Python на реальных данных, если пайплайн уже положил файлы.
const DATA = new URL('../../public/data/', import.meta.url);
const hasReal = ['results.json', 'edges.json', 'patches.geojson', 'sites.geojson'].every((f) => existsSync(new URL(f, DATA)));
describe.skipIf(!hasReal)('optimizer: сверка с results.json (Python)', () => {
  const read = <T,>(f: string) => JSON.parse(readFileSync(new URL(f, DATA), 'utf8')) as T;
  it('тот же выбор площадок и те же индексы по шагам', () => {
    const results = read<ResultsFile>('results.json');
    const rp = read<FeatureCollection<PatchFeature>>('patches.geojson');
    const rs = read<FeatureCollection<unknown>>('sites.geojson');
    const re = read<EdgesFile>('edges.json');
    const net = buildNetwork(rp.features.map((f) => f.properties), rs.features.length, re, {
      weighting: results.weight,
      excludeNp: results.exclude_np,
    });
    for (const [d, sc] of Object.entries(results.scenarios)) {
      const st = patchComponents(net, Number(d));
      expect(st.index, `before, d=${d}`).toBeCloseTo(sc.before, 3);
      expect(st.nComp, `components, d=${d}`).toBe(sc.components);
      const nSites = sc.greedy.reduce((s, g) => s + g.sites.length, 0);
      const steps = greedy(net, st, nSites);
      expect(steps.map((s) => s.sites), `sites, d=${d}`).toEqual(sc.greedy.map((g) => [...g.sites].sort((a, b) => a - b)));
      steps.forEach((s, i) => expect(s.index, `index, d=${d}, step ${i + 1}`).toBeCloseTo(sc.greedy[i].index, 3));
    }
  }, 60_000);
});
