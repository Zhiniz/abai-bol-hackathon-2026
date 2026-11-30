import { describe, expect, it } from 'vitest';
import { existsSync, readFileSync } from 'node:fs';
import { GridIndex, pointShapeDistance, project, projectGeometry, unproject } from './geo';
import { buildNetwork, patchComponents, evaluatePlacements } from './graph';
import type { Network, PatchState } from './graph';
import { greedy, indexForSites, randomCurves } from './optimizer';
import type { EdgesFile, FeatureCollection, PatchFeature, PatchGeometry, ResultsFile, SiteFeature } from './types';

import fxPatches from '../fixtures/patches.json';
import fxEdges from '../fixtures/edges.json';
import fxSites from '../fixtures/sites.json';

const patches = fxPatches as unknown as FeatureCollection<PatchFeature>;
const edges = fxEdges as unknown as EdgesFile;
const fixtureNet = () =>
  buildNetwork(patches.features.map((f) => f.properties), fxSites.features.length, edges, {
    excludeNp: true,
    siteArea: fxSites.features.map((f) => f.properties.area_m2),
  });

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
      const sorted = greedy(net, st, 10).map((s) => [...s.sites].sort((a, b) => a - b));
      expect(sorted, `d=${d}`).toEqual(naiveGreedy(net, st, 10));
    }
  });

  it('случайная база детерминирована и не лучше жадного', () => {
    const net = fixtureNet();
    const st = patchComponents(net, 300);
    const a = randomCurves(net, st, 5, 50, 1);
    expect(randomCurves(net, st, 5, 50, 1)).toEqual(a);
    expect(a).toHaveLength(5);
    const g = greedy(net, st, 5);
    expect(g[g.length - 1].index).toBeGreaterThanOrEqual(a[4].p90);
    expect(a[4].p10).toBeLessThanOrEqual(a[4].median);
  });
});

/**
 * Эталон: перебирает ВСЕ одиночки, пары и пути из трёх площадок по ss ≤ d без отсечений
 * и считает индекс полным пересчётом. Возвращает отсортированные списки площадок по шагам.
 */
function naiveGreedy(net: Network, st: PatchState, n: number): number[][] {
  const near = (s: number) => net.siteToSites[s].filter(([, dist]) => dist <= st.d).map(([t]) => t);
  const moves: number[][] = [];
  for (let s = 0; s < net.nSites; s++) {
    moves.push([s]);
    for (const t of near(s)) {
      if (t > s) moves.push([s, t]);
      for (const u of near(t)) if (u > s && u !== t) moves.push([s, t, u]);
    }
  }
  const chosen: number[] = [];
  const out: number[][] = [];
  let cur = st.index;
  const area = (m: number[]) => m.reduce((a, s) => a + net.siteArea[s], 0);
  for (;;) {
    let best: number[] | null = null;
    let bestScore = 0;
    for (const m of moves) {
      if (m.some((s) => chosen.includes(s)) || chosen.length + m.length > n) continue;
      const gain = indexForSites(net, st, [...chosen, ...m]) - cur;
      if (gain <= 1e-12) continue;
      const score = gain / m.length;
      const key = [...m].sort((a, b) => a - b);
      const better =
        !best ||
        score > bestScore + 1e-12 ||
        (Math.abs(score - bestScore) <= 1e-12 &&
          (m.length < best.length ||
            (m.length === best.length &&
              (area(m) > area(best) || (area(m) === area(best) && key.join() < [...best].sort((a, b) => a - b).join())))));
      if (better) {
        best = m;
        bestScore = score;
      }
    }
    if (!best) return out;
    chosen.push(...best);
    out.push([...best].sort((a, b) => a - b));
    cur = indexForSites(net, st, chosen);
  }
}

describe('точки посадки ещё грузятся', () => {
  it('сеть без точек строится по тем же рёбрам, оптимизатору просто не из чего выбирать', () => {
    const net = buildNetwork(patches.features.map((f) => f.properties), 0, edges, { excludeNp: true });
    const st = patchComponents(net, 300);
    expect(st.index).toBeCloseTo(patchComponents(fixtureNet(), 300).index, 12);
    expect(greedy(net, st, 10)).toEqual([]);
  });
});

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

// Сверка с Python на реальных данных. Файлы пайплайна лежат в репозитории — если их нет, тест падает (не пропускается).
const DATA = new URL('../../public/data/', import.meta.url);
const REAL = ['results.json', 'edges.json', 'patches.geojson', 'sites.geojson'];
describe('optimizer: сверка с results.json (Python)', () => {
  it('файлы пайплайна на месте', () => {
    for (const f of REAL) expect(existsSync(new URL(f, DATA)), f).toBe(true);
  });
  const hasReal = REAL.every((f) => existsSync(new URL(f, DATA)));
  const read = <T,>(f: string) => JSON.parse(readFileSync(new URL(f, DATA), 'utf8')) as T;
  const results: ResultsFile = hasReal ? read<ResultsFile>('results.json') : { weight: 'count', exclude_np: true, scenarios: {} };
  const variants = [
    ['count', results.scenarios],
    ['area', results.scenarios_area],
    ['quality', results.scenarios_quality],
  ] as const;
  it.each(variants.filter(([, s]) => !!s))('вес %s: тот же выбор точек и те же индексы по шагам', (weighting, scenarios) => {
    const rp = read<FeatureCollection<PatchFeature>>('patches.geojson');
    const rs = read<FeatureCollection<SiteFeature>>('sites.geojson');
    const re = read<EdgesFile>('edges.json');
    const net = buildNetwork(rp.features.map((f) => f.properties), rs.features.length, re, {
      weighting,
      excludeNp: results.exclude_np,
      excludeNpParts: !!results.exclude_np_parts,
      siteArea: rs.features.map((f) => f.properties.part_m2 ?? f.properties.area_m2),
      badSites: rs.features.map((f) => f.properties.check?.verdict === 'bad'),
    });
    const bad = new Set(rs.features.filter((f) => f.properties.check?.verdict === 'bad').map((f) => f.properties.id));
    expect(Object.keys(scenarios!).length).toBeGreaterThan(0);
    for (const [d, sc] of Object.entries(scenarios!)) {
      const st = patchComponents(net, Number(d));
      expect(st.index, `before, d=${d}`).toBeCloseTo(sc.before, 5);
      expect(st.nComp, `components, d=${d}`).toBe(sc.components);
      const steps = greedy(net, st, results.n_max ?? 20);
      expect(steps.map((s) => s.sites), `sites, d=${d}`).toEqual(sc.greedy.map((g) => g.sites));
      steps.forEach((s, i) => {
        const g = sc.greedy[i];
        expect(s.index, `index, d=${d}, step ${i + 1}`).toBeCloseTo(g.index, 5);
        expect(s.nSites).toBe(g.n_sites);
        expect(s.joined).toBe(g.joined);
        if (g.groups) expect(s.groupSizes).toEqual(g.groups);
        // Отбракованные снимком точки не выбираются никогда.
        for (const site of s.sites) expect(bad.has(site), `bad site ${site}, d=${d}`).toBe(false);
      });
      // N — бюджет: отдельный прогон с бюджетом ровно N даёт ровно budget[N].
      for (const [n, b] of Object.entries(sc.budget ?? {})) {
        const run = greedy(net, st, Number(n));
        expect(run.flatMap((s) => s.sites), `budget ${n} sites, d=${d}`).toEqual(b.sites);
        expect(run.at(-1)?.index ?? st.index, `budget ${n} index, d=${d}`).toBeCloseTo(b.index, 5);
        expect(run.at(-1)?.nSites ?? 0).toBe(b.n_sites);
      }
    }
    if (weighting === 'count') expect(Object.keys(scenarios!['300'].budget ?? {}).sort()).toEqual(['10', '20', '5']);
  }, 120_000);
});
