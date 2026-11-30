// What-if и «одна правда для цифр»: счётчик = сумма по местам = CSV; нумерация мест; горячие места.

import { describe, expect, it } from 'vitest';
import { existsSync, readFileSync } from 'node:fs';
import { buildModel, evaluateScene, hotSites, placementEffect, placementKey, corridors } from './model';
import type { Model, Placement } from './model';
import { buildLedger, ecHa, previewEffect, round3 } from './ledger';
import { csvRows } from './export';
import { patchComponents } from '../lib/graph';
import { greedy, touchingSites } from '../lib/optimizer';
import type { GreedyStep } from '../lib/optimizer';
import { toCsv } from '../lib/csv';
import type { Dataset, EdgesFile, FeatureCollection, Meta, PatchFeature, PlantsFile, ResultsFile, SiteFeature } from '../lib/types';

import fxMeta from '../fixtures/meta.json';
import fxPatches from '../fixtures/patches.json';
import fxSites from '../fixtures/sites.json';
import fxEdges from '../fixtures/edges.json';
import fxPlants from '../fixtures/plants.json';

const fixture = (): Model =>
  buildModel({
    meta: fxMeta as unknown as Meta,
    patches: fxPatches as unknown as FeatureCollection<PatchFeature>,
    sites: fxSites as unknown as FeatureCollection<SiteFeature>,
    edges: fxEdges as unknown as EdgesFile,
    results: null,
    plants: fxPlants as unknown as PlantsFile,
    isDemo: true,
  });

/** Посадки так же, как их собирает useScene: шаги оптимизатора, затем свои клумбы. */
const fromSteps = (steps: GreedyStep[], user: Placement[] = []): Placement[] => [
  ...steps.flatMap((s) => s.sites.map((site): Placement => ({ kind: 'site', site, by: 'opt', step: s.step }))),
  ...user,
];

/** Числа из колонки «прирост индекса» CSV. */
const csvGains = (csv: string) =>
  csv
    .trim()
    .split('\r\n')
    .slice(1)
    .map((l) => l.split(';'))
    .map((c) => ({ place: c[0], gain: c[8] ? Number(c[8].replace(',', '.')) : 0 }));

function checkLedger(m: Model, d: number, placements: Placement[]) {
  const st = patchComponents(m.net, d);
  const led = buildLedger(m, st, placements);
  const scene = evaluateScene(m, st, placements);
  // Счётчик: индекс сцены и прирост из округлённых значений.
  expect(led.final).toBeCloseTo(scene.evaluation.index, 12);
  expect(led.delta).toBeCloseTo(round3(scene.evaluation.index) - round3(st.index), 12);
  // Сумма приростов по ходам (как в карточках) = прирост на счётчике.
  const sum = led.moves.reduce((a, mv) => a + mv.effect.gain, 0);
  expect(round3(sum)).toBeCloseTo(round3(led.delta), 12);
  // CSV: сумма по местам = строка «итого» = счётчик.
  const rows = csvGains(toCsv(csvRows(m, placements, led)));
  const total = rows.find((r) => r.place === 'итого')!;
  const parts = rows.filter((r) => r.place !== 'итого').reduce((a, r) => a + r.gain, 0);
  expect(round3(parts)).toBeCloseTo(round3(total.gain), 12);
  expect(total.gain).toBeCloseTo(round3(led.delta), 12);
  return led;
}

describe('реестр цифр (фикстура)', () => {
  it('прирост: счётчик = сумма по местам = CSV, при любом пороге и со своими клумбами', () => {
    const m = fixture();
    for (const d of [100, 200, 300, 500]) {
      const st = patchComponents(m.net, d);
      const steps = greedy(m.net, st, 10);
      checkLedger(m, d, fromSteps(steps));
      checkLedger(m, d, fromSteps(steps, [{ kind: 'site', site: 9, by: 'user' }, { kind: 'custom', lon: 76.935, lat: 43.25, by: 'user' }]));
    }
  });

  it('прирост хода оптимизатора совпадает с приростом его шага', () => {
    const m = fixture();
    const st = patchComponents(m.net, 300);
    const steps = greedy(m.net, st, 10);
    const led = buildLedger(m, st, fromSteps(steps));
    led.moves.forEach((mv, i) => {
      expect(mv.after).toBeCloseTo(steps[i].index, 12);
      expect(mv.effect.joined).toBe(steps[i].joined);
      expect(mv.effect.sizes).toEqual(steps[i].groupSizes);
    });
  });

  it('нумерация: ходы 1..K без пропусков, цепочка — «3а, 3б», подписи не повторяются', () => {
    const m = fixture();
    const st = patchComponents(m.net, 300);
    const steps = greedy(m.net, st, 10);
    const placements = fromSteps(steps);
    const led = buildLedger(m, st, placements);
    const labels = placements.map((p) => led.labelOf.get(placementKey(p)));
    expect(labels).toEqual(['1', '2а', '2б', '3а', '3б', '3в', '4']);
    expect(new Set(labels).size).toBe(labels.length);
    // Точек на карте столько, сколько площадок потратил оптимизатор.
    expect(placements.length).toBe(steps.at(-1)!.nSites);
  });

  it('карточка до посадки: прирост = индекс после минус индекс до', () => {
    const m = fixture();
    const st = patchComponents(m.net, 300);
    const extra: Placement = { kind: 'site', site: 0, by: 'user' };
    const e = previewEffect(m, st, [], extra);
    const after = evaluateScene(m, st, [extra]).evaluation.index;
    expect(e.gain).toBeCloseTo(round3(after) - round3(st.index), 12);
    expect(e.touchesMain).toBe(true);
    expect(e.joined).toBe(6);
    expect(e.joinedArea).toBeGreaterThan(0);
  });
});

describe('what-if (фикстура)', () => {
  it('evaluateScene: клумба без соседей не меняет индекс, мост — повышает', () => {
    const m = fixture();
    const st = patchComponents(m.net, 300);
    const far: Placement = { kind: 'custom', lon: 76.76, lat: 43.16, by: 'user' };
    expect(evaluateScene(m, st, [far]).evaluation.index).toBeCloseTo(st.index, 12);
    const bridge: Placement = { kind: 'site', site: 0, by: 'user' };
    expect(evaluateScene(m, st, [bridge]).evaluation.index).toBeGreaterThan(st.index);
  });

  it('placementEffect: вклад клумбы = индекс с ней минус без неё', () => {
    const m = fixture();
    const st = patchComponents(m.net, 300);
    const steps = greedy(m.net, st, 10);
    const placements = fromSteps(steps);
    placements.forEach((_, k) => {
      const e = placementEffect(m, st, placements, k);
      const without = evaluateScene(m, st, placements.filter((__, i) => i !== k)).evaluation.index;
      expect(e.gain).toBeCloseTo(evaluateScene(m, st, placements).evaluation.index - without, 12);
    });
  });

  it('своя клумба: расстояния целые, как в файлах', () => {
    const m = fixture();
    const st = patchComponents(m.net, 300);
    for (const c of corridors(m, st, { kind: 'custom', lon: 76.935, lat: 43.25, by: 'user' })) expect(Number.isInteger(c.dist)).toBe(true);
  });

  it('горячие места: прирост за один проход = прирост, если правда поставить клумбу', () => {
    const m = fixture();
    const st = patchComponents(m.net, 300);
    const placements = fromSteps(greedy(m.net, st, 2));
    const ev = evaluateScene(m, st, placements).evaluation;
    const hot = hotSites(m, st, placements, ev, 30);
    for (const [site, gain] of hot) {
      const after = evaluateScene(m, st, [...placements, { kind: 'site', site, by: 'user' }]).evaluation.index;
      expect(gain).toBeCloseTo(after - ev.index, 12);
    }
    for (let i = 1; i < hot.length; i++) expect(hot[i][1]).toBeLessThanOrEqual(hot[i - 1][1]);
  });
});

// Реальные данные пайплайна: без них тест падает, а не пропускается (CI сверяет всегда).
const DATA = new URL('../../public/data/', import.meta.url);
const FILES = ['meta.json', 'patches.geojson', 'sites.geojson', 'edges.json', 'results.json', 'plants.json'];

describe('реальные данные Алматы', () => {
  it('файлы пайплайна на месте', () => {
    for (const f of FILES) expect(existsSync(new URL(f, DATA)), f).toBe(true);
  });

  it('N=10 при 300 м: 10 точек, номера без повторов, счётчик = карточки = CSV', () => {
    const read = <T,>(f: string) => JSON.parse(readFileSync(new URL(f, DATA), 'utf8')) as T;
    const data: Dataset = {
      meta: read<Meta>('meta.json'),
      patches: read<FeatureCollection<PatchFeature>>('patches.geojson'),
      sites: read<FeatureCollection<SiteFeature>>('sites.geojson'),
      edges: read<EdgesFile>('edges.json'),
      results: read<ResultsFile>('results.json'),
      plants: read<PlantsFile>('plants.json'),
      isDemo: false,
    };
    const base = buildModel(data);
    for (const w of ['count', 'area'] as const) {
      const m = base.withWeighting(w);
      const st = patchComponents(m.net, 300);
      const steps = greedy(m.net, st, 10);
      const placements = fromSteps(steps, [{ kind: 'site', site: 100, by: 'user' }]);
      const led = checkLedger(m, 300, placements);
      const opt = placements.filter((p) => p.by === 'opt');
      expect(opt.length, w).toBe(10);
      const labels = opt.map((p) => led.labelOf.get(placementKey(p)));
      expect(new Set(labels).size, w).toBe(labels.length);
      expect(labels.every((l) => /^\d+[а-в]?$/.test(l ?? '')), w).toBe(true);
    }
    // EC (связная площадь, га) после каждого шага — как ec_ha в results.json.
    const m = base.withWeighting('count');
    const st = patchComponents(m.net, 300);
    const sc = data.results!.scenarios['300'];
    expect(ecHa(m, st, evaluateScene(m, st, []).evaluation)).toBeCloseTo(sc.ec_ha_before!, 2);
    const steps = greedy(m.net, st, 20);
    steps.forEach((_, i) => {
      const ev = evaluateScene(m, st, fromSteps(steps.slice(0, i + 1))).evaluation;
      if (sc.greedy[i].ec_ha !== undefined) expect(ecHa(m, st, ev), `ec_ha step ${i + 1}`).toBeCloseTo(sc.greedy[i].ec_ha!, 2);
    });
    // Отбракованные снимком точки: не в случайной базе, не в «горячих» местах; своя клумба там возможна.
    const bad = data.sites.features.filter((f) => f.properties.check?.verdict === 'bad').map((f) => f.properties.id);
    expect(bad.length).toBeGreaterThan(0);
    const pool = new Set(touchingSites(m.net, 300));
    const hot = new Set(hotSites(m, st, [], evaluateScene(m, st, []).evaluation, 5000, false).map(([s]) => s));
    for (const s of bad) {
      expect(pool.has(s)).toBe(false);
      expect(hot.has(s)).toBe(false);
    }
    expect(pool.size).toBe(sc.random_pool);
  }, 60_000);
});
