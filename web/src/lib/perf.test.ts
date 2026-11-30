import { describe, expect, it } from 'vitest';
import { buildNetwork, patchComponents } from './graph';
import { buildCandidates, greedy, mulberry32, randomBaseline } from './optimizer';
import type { EdgeTriple } from './types';

// Синтетический город размером с Алматы: ~4500 пятен-кругов и 5000 площадок.
// Проверяем только скорость, не смысл.
function bigCity(nPatches = 4500, nSites = 5000) {
  const rnd = mulberry32(7);
  const W = 30_000;
  const H = 22_000;
  const centers: [number, number][] = Array.from({ length: 60 }, () => [rnd() * W, rnd() * H]);
  const pts = (n: number, spread: number) =>
    Array.from({ length: n }, () => {
      const c = centers[Math.floor(rnd() * centers.length)];
      return [c[0] + (rnd() - 0.5) * spread, c[1] + (rnd() - 0.5) * spread, 10 + rnd() * 60] as const;
    });
  const P = pts(nPatches, 4000);
  const S = pts(nSites, 4500);
  const cell = 1000;
  const grid = new Map<string, number[]>();
  P.forEach(([x, y], i) => {
    const k = `${Math.floor(x / cell)},${Math.floor(y / cell)}`;
    (grid.get(k) ?? grid.set(k, []).get(k)!).push(i);
  });
  const near = (x: number, y: number) => {
    const out: number[] = [];
    const cx = Math.floor(x / cell);
    const cy = Math.floor(y / cell);
    for (let dx = -1; dx <= 1; dx++) for (let dy = -1; dy <= 1; dy++) out.push(...(grid.get(`${cx + dx},${cy + dy}`) ?? []));
    return out;
  };
  const dist = (a: readonly number[], b: readonly number[]) => Math.max(0, Math.round(Math.hypot(a[0] - b[0], a[1] - b[1]) - a[2] - b[2]));
  const pp: EdgeTriple[] = [];
  P.forEach((p, i) => near(p[0], p[1]).forEach((j) => j > i && dist(p, P[j]) <= 1000 && pp.push([i, j, dist(p, P[j])])));
  const sp: EdgeTriple[] = [];
  S.forEach((s, k) => near(s[0], s[1]).forEach((i) => dist(s, P[i]) <= 1000 && sp.push([k, i, dist(s, P[i])])));
  const ss: EdgeTriple[] = [];
  const sgrid = new Map<string, number[]>();
  S.forEach(([x, y], i) => {
    const k = `${Math.floor(x / cell)},${Math.floor(y / cell)}`;
    (sgrid.get(k) ?? sgrid.set(k, []).get(k)!).push(i);
  });
  S.forEach((s, k) => {
    const cx = Math.floor(s[0] / cell);
    const cy = Math.floor(s[1] / cell);
    for (let dx = -1; dx <= 1; dx++) for (let dy = -1; dy <= 1; dy++)
      for (const t of sgrid.get(`${cx + dx},${cy + dy}`) ?? []) if (t > k && dist(s, S[t]) <= 1000) ss.push([k, t, dist(s, S[t])]);
  });
  const props = P.map(([, , r], i) => ({ area_m2: Math.round(Math.PI * r * r), np: i === 0 }));
  return { props, nSites, edges: { pp, sp, ss } };
}

describe('скорость', () => {
  it('d=300, N=10 и N=20 на 4500 пятнах и 5000 площадках — быстрее секунды', () => {
    const city = bigCity();
    const net = buildNetwork(city.props, city.nSites, city.edges);
    for (const [d, n] of [[300, 10], [300, 20], [500, 20]] as const) {
      const t0 = performance.now();
      const st = patchComponents(net, d);
      const pool = buildCandidates(net, st);
      const steps = greedy(net, st, n, { pool });
      const ms = performance.now() - t0;
      console.log(`d=${d} N=${n}: ${st.nComp} компонент, ${pool.chains.length} цепочек, ${steps.length} шагов, ${ms.toFixed(0)} мс`);
      expect(steps.length).toBeGreaterThan(0);
      expect(ms).toBeLessThan(1000);
    }
    const t1 = performance.now();
    randomBaseline(net, patchComponents(net, 300), 10, 100);
    const ms = performance.now() - t1;
    console.log(`random 100×10: ${ms.toFixed(0)} мс`);
    expect(ms).toBeLessThan(1000);
  }, 60_000);
});
