// Всё, что выводится из (данные, d, N, посадки): компоненты, сцена, раскраска, линии, график.
// Тяжёлое — в useMemo; жадный выбор и случайная база считаются только когда ползунок остановился.

import { useEffect, useMemo, useState } from 'react';
import { patchComponents, prefixLength } from '../lib/graph';
import type { PatchState } from '../lib/graph';
import { greedy, randomCurves } from '../lib/optimizer';
import type { GreedyStep } from '../lib/optimizer';
import { corridors, evaluateScene, gapLine, hotSites, placementKey, placementLonLat } from '../data/model';
import type { Model, Placement, Scene } from '../data/model';
import { buildLedger } from '../data/ledger';
import type { Ledger } from '../data/ledger';
import { CLS } from '../theme';
import type { ChartData } from '../components/CompareChart';
import type { GapJson, ScenarioJson } from '../lib/types';

type Geo = GeoJSON.FeatureCollection;

export interface SceneView {
  state: PatchState;
  steps: GreedyStep[] | null;
  placements: Placement[];
  ledger: Ledger;
  scene: Scene;
  patchClass: Uint8Array;
  edgesGeo: Geo | null;
  linksGeo: Geo;
  hotGeo: Geo | null;
  hot: [number, number][];
  /** Разрывы, которые клумбой не закрыть, при текущем пороге (results.json → unbridgeable). */
  gaps: GapJson[];
  gapsGeo: Geo;
  chart: ChartData | null;
  /** Сценарий пайплайна для текущих d и веса (для ec_ha и сверки), если он есть. */
  scenario: ScenarioJson | null;
}

/** Сценарии results.json для веса пятна. */
export function scenariosFor(model: Model): Record<string, ScenarioJson> | undefined {
  const res = model.data.results;
  if (!res || !res.exclude_np) return undefined;
  if (model.weighting === 'area') return res.scenarios_area;
  if (model.weighting === 'quality') return res.scenarios_quality ?? undefined;
  return res.weight === 'count' ? res.scenarios : undefined;
}

export function useScene(
  model: Model,
  d: number,
  n: number,
  optOn: boolean,
  revealed: number,
  user: Placement[],
  showEdges: boolean,
  selected: string | null,
  showHot: boolean,
): SceneView {
  const state = useMemo(() => patchComponents(model.net, d), [model, d]);
  // Жадный выбор — на порог, который перестал меняться: ползунок не пересчитывает его на каждом шаге.
  const settledD = useSettled(d, 300);
  const settledState = useMemo(() => patchComponents(model.net, settledD), [model, settledD]);
  const steps = useMemo(() => (optOn ? greedy(model.net, settledState, n) : null), [model, settledState, n, optOn]);

  const placements = useMemo(() => {
    const opt: Placement[] = [];
    for (const s of (steps ?? []).slice(0, revealed)) for (const site of s.sites) opt.push({ kind: 'site', site, by: 'opt', step: s.step });
    const taken = new Set(opt.map(placementKey));
    // Клумбы у площадок из ссылки ждут, пока загрузятся точки посадки.
    const nSites = model.net.nSites;
    return [...opt, ...user.filter((u) => !taken.has(placementKey(u)) && (u.kind !== 'site' || u.site < nSites))];
  }, [steps, revealed, user, model]);

  const scene = useMemo(() => evaluateScene(model, state, placements), [model, state, placements]);
  const ledger = useMemo(() => buildLedger(model, state, placements), [model, state, placements]);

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

  // Коридоры: от каждой посадки до ближайшего края каждой группы, до которой она достаёт.
  // У выбранной — толще и с подписью расстояния; между соседними посадками — линия цепочки.
  const linksGeo = useMemo(() => {
    const features: GeoJSON.Feature[] = [];
    placements.forEach((p) => {
      const key = placementKey(p);
      const sel = key === selected;
      for (const c of corridors(model, state, p)) {
        features.push({
          type: 'Feature',
          properties: { kind: 'corr', sel, label: `${Math.round(c.dist)} м` },
          geometry: { type: 'LineString', coordinates: [c.from, c.to] },
        });
      }
    });
    for (const [i, j] of scene.pairs) {
      const a = placements[i];
      const b = placements[j];
      const chain = a.by === 'opt' && b.by === 'opt' && a.kind === 'site' && b.kind === 'site' && a.step === b.step;
      const sel = placementKey(a) === selected || placementKey(b) === selected;
      features.push({
        type: 'Feature',
        properties: { kind: chain ? 'chain' : 'pair', sel, label: '' },
        geometry: { type: 'LineString', coordinates: [placementLonLat(model, a), placementLonLat(model, b)] },
      });
    }
    return { type: 'FeatureCollection', features } as Geo;
  }, [model, state, placements, scene, selected]);

  // «Горячие» места для своей клумбы — только в режиме клумбы.
  const hot = useMemo(() => (showHot ? hotSites(model, state, placements, scene.evaluation, 30) : []), [showHot, model, state, placements, scene]);
  const hotGeo = useMemo<Geo | null>(() => {
    if (!showHot) return null;
    const top = hot[0]?.[1] ?? 1;
    return {
      type: 'FeatureCollection',
      features: hot.map(([site, gain], rank) => ({
        type: 'Feature',
        properties: { id: site, gain, share: gain / top, rank: rank + 1 },
        geometry: { type: 'Point', coordinates: model.siteLonLat[site] },
      })),
    };
  }, [showHot, hot, model]);

  const gaps = useMemo(() => model.data.results?.unbridgeable?.[String(d)] ?? [], [model, d]);
  const gapsGeo = useMemo<Geo>(
    () => ({
      type: 'FeatureCollection',
      features: gaps.flatMap((g, i) => [
        {
          type: 'Feature' as const,
          properties: { id: i, sel: selected === `g${i}`, label: `${g.gap_m} м` },
          geometry: { type: 'LineString' as const, coordinates: gapLine(model, g) },
        },
        { type: 'Feature' as const, properties: { id: i, sel: selected === `g${i}`, label: '' }, geometry: { type: 'Point' as const, coordinates: g.mid } },
      ]),
    }),
    [gaps, model, selected],
  );

  const scenario = useMemo(() => scenariosFor(model)?.[String(settledD)] ?? null, [model, settledD]);

  // Случайная база не зависит от анимации — считаем отдельно и только когда ползунок остановился.
  const random = useMemo(() => {
    if (!optOn) return null;
    const sc = scenario;
    if (sc && Object.keys(sc.random).length) {
      const list = Object.entries(sc.random)
        .map(([k, v]) => ({ n: Number(k), ...v }))
        .sort((x, y) => x.n - y.n);
      const sort = (sc.sort ?? []).map((s) => ({ sites: s.n_sites, index: s.index }));
      return { d: settledD, list, runs: sc.random_runs, source: 'py' as const, sort };
    }
    const list = randomCurves(model.net, settledState, 20, 100).map((r, i) => ({ n: i + 1, ...r }));
    return { d: settledD, list, runs: 100, source: 'web' as const, sort: [] };
  }, [model, settledD, settledState, optOn, scenario]);

  const chart = useMemo<ChartData | null>(() => {
    if (!steps || !random || random.d !== d) return null;
    const g = steps.map((s) => ({ sites: s.nSites, index: s.index }));
    const revealedSites = steps.slice(0, revealed).reduce((acc, s) => acc + s.sites.length, 0);
    return { before: state.index, greedy: g, random: random.list, sort: random.sort, runs: random.runs, source: random.source, revealedSites, n };
  }, [d, n, state, steps, random, revealed]);

  return { state, steps, placements, ledger, scene, patchClass, edgesGeo, linksGeo, hotGeo, hot, gaps, gapsGeo, chart, scenario };
}

/** Значение, которое перестало меняться delay мс назад. */
export function useSettled<T>(value: T, delay: number): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const id = setTimeout(() => setV(value), delay);
    return () => clearTimeout(id);
  }, [value, delay]);
  return v;
}
