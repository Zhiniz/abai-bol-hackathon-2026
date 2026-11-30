// Всё, что выводится из (данные, d, N, посадки): компоненты, сцена, раскраска, линии, график.
// Тяжёлое — в useMemo, чтобы ползунок не пересчитывал лишнего.

import { useMemo } from 'react';
import { patchComponents, prefixLength } from '../lib/graph';
import type { PatchState } from '../lib/graph';
import { buildCandidates, greedy, randomBaseline } from '../lib/optimizer';
import type { GreedyStep } from '../lib/optimizer';
import { evaluateScene, placementKey, placementLonLat, placementPatches } from '../data/model';
import type { Model, Placement, Scene } from '../data/model';
import { CLS } from '../theme';
import type { ChartData } from '../components/CompareChart';

type Geo = GeoJSON.FeatureCollection;

export interface SceneView {
  state: PatchState;
  steps: GreedyStep[] | null;
  placements: Placement[];
  stepOf: Map<string, number>;
  chainOf: Map<string, number>;
  scene: Scene;
  patchClass: Uint8Array;
  edgesGeo: Geo | null;
  linksGeo: Geo;
  chart: ChartData | null;
}

export function useScene(
  model: Model,
  d: number,
  n: number,
  optOn: boolean,
  revealed: number,
  user: Placement[],
  showEdges: boolean,
): SceneView {
  const state = useMemo(() => patchComponents(model.net, d), [model, d]);
  const pool = useMemo(() => (optOn ? buildCandidates(model.net, state) : null), [model, state, optOn]);
  const steps = useMemo(() => (pool ? greedy(model.net, state, n, { pool }) : null), [model, state, n, pool]);

  const { placements, stepOf, chainOf } = useMemo(() => {
    const stepOf = new Map<string, number>();
    const chainOf = new Map<string, number>();
    const opt: Placement[] = [];
    for (const s of (steps ?? []).slice(0, revealed)) {
      for (const site of s.sites) {
        const p: Placement = { kind: 'site', site, by: 'opt', step: s.step };
        opt.push(p);
        stepOf.set(placementKey(p), s.step);
        chainOf.set(placementKey(p), s.sites.length);
      }
    }
    const taken = new Set(opt.map(placementKey));
    return { placements: [...opt, ...user.filter((u) => !taken.has(placementKey(u)))], stepOf, chainOf };
  }, [steps, revealed, user]);

  const scene = useMemo(() => evaluateScene(model, state, placements), [model, state, placements]);

  const patchClass = useMemo(() => {
    const ev = scene.evaluation;
    const out = new Uint8Array(model.net.nPatches);
    for (let i = 0; i < out.length; i++) {
      const c = state.label[i];
      if (c < 0) {
        out[i] = CLS.np;
        continue;
      }
      const g = ev.groupOf[c];
      // «Присоединено»: пятно в основной группе только благодаря клумбам.
      if (g === ev.largestGroup) out[i] = c !== state.largest && ev.groupOf[state.largest] === g ? CLS.joined : CLS.main;
      else out[i] = (ev.groupSize.get(g) ?? 0) === 1 ? CLS.iso : CLS.other;
    }
    return out;
  }, [model, state, scene]);

  const edgesGeo = useMemo(() => {
    if (!showEdges) return null;
    const { pp, active } = model.net;
    const len = prefixLength(pp, d);
    const features: GeoJSON.Feature[] = [];
    for (let i = 0; i < len; i++) {
      const a = pp.a[i];
      const b = pp.b[i];
      if (!active[a] || !active[b]) continue;
      features.push({ type: 'Feature', properties: {}, geometry: { type: 'LineString', coordinates: [model.centroids[a], model.centroids[b]] } });
    }
    return { type: 'FeatureCollection', features } as Geo;
  }, [model, d, showEdges]);

  const linksGeo = useMemo(() => {
    const features: GeoJSON.Feature[] = [];
    placements.forEach((p, k) => {
      const from = placementLonLat(model, p);
      // К каждой затронутой группе — линия до ближайшего пятна этой группы.
      const seen = new Set<number>();
      for (const [patch] of placementPatches(model, p, d)) {
        const c = state.label[patch];
        if (c < 0 || seen.has(c)) continue;
        seen.add(c);
        features.push({ type: 'Feature', properties: { pair: false, k }, geometry: { type: 'LineString', coordinates: [from, model.centroids[patch]] } });
      }
    });
    for (const [i, j] of scene.pairs) {
      features.push({
        type: 'Feature',
        properties: { pair: true },
        geometry: { type: 'LineString', coordinates: [placementLonLat(model, placements[i]), placementLonLat(model, placements[j])] },
      });
    }
    return { type: 'FeatureCollection', features } as Geo;
  }, [model, d, state, placements, scene]);

  // Случайная база не зависит от анимации — считаем отдельно, один раз на порог.
  const random = useMemo(() => {
    if (!pool) return null;
    const res = model.data.results;
    const sc = res && res.weight === 'count' && res.exclude_np ? res.scenarios[String(d)] : undefined;
    if (sc && Object.keys(sc.random).length) {
      const list = Object.entries(sc.random).map(([k, v]) => ({ n: Number(k), ...v })).sort((x, y) => x.n - y.n);
      return { list, runs: sc.random_runs, source: 'py' as const };
    }
    const list = [5, 10, 20].map((k) => ({ n: k, ...randomBaseline(model.net, state, k, 100, 20261130, pool) }));
    return { list, runs: 100, source: 'web' as const };
  }, [model, d, state, pool]);

  const chart = useMemo<ChartData | null>(() => {
    if (!steps || !random) return null;
    let cum = 0;
    const g = steps.map((s) => ({ sites: (cum += s.sites.length), index: s.index }));
    const revealedSites = steps.slice(0, revealed).reduce((acc, s) => acc + s.sites.length, 0);
    return { before: state.index, greedy: g, random: random.list, runs: random.runs, source: random.source, revealedSites };
  }, [state, steps, random, revealed]);

  return { state, steps, placements, stepOf, chainOf, scene, patchClass, edgesGeo, linksGeo, chart };
}
