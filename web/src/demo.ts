// Режим #demo: сценарий из docs/SPEC.md («Демо-сценарий») проигрывается сам — основа для видео.
// Каждый шаг — с титром внизу. Все цифры в титрах — из текущего расчёта, ничего не зашито.

import type { Dispatch, SetStateAction } from 'react';
import { fmt, ha, patchesWord } from './i18n';
import type { Lang, T } from './i18n';
import type { Model, Placement } from './data/model';
import { evaluateScene, hotSites, placementKey } from './data/model';
import { round3 } from './data/ledger';
import type { Ledger } from './data/ledger';
import { siteTitle } from './data/describe';
import type { PatchState } from './lib/graph';
import type { GreedyStep } from './lib/optimizer';
import type { MapApi } from './map/MapView';
import type { LayerState } from './components/Layers';
import { scenariosFor } from './hooks/useScene';

interface DemoState {
  placements: Placement[];
  state: PatchState;
  steps: GreedyStep[] | null;
  hot: [number, number][];
  ledger: Ledger;
  d: number;
}

interface DemoCtx {
  model: Model;
  api: MapApi;
  mobile: boolean;
  setLayers: Dispatch<SetStateAction<LayerState>>;
  findBest: () => void;
  reset: () => void;
  setSelected: (k: string | null) => void;
  setWhatIf: (v: boolean) => void;
  setUser: Dispatch<SetStateAction<Placement[]>>;
  setSheet: (v: boolean) => void;
  setD: (d: number) => void;
  setCaption: (s: string | null) => void;
  scrollPanel: (to: 'top' | 'chart') => void;
  getState: () => DemoState;
  t: T;
  lang: Lang;
}

const STEP_MS = 650;
const plus = (v: number) => `${v < 0 ? '−' : '+'}${fmt(Math.abs(v), 3)}`;

/** Место для своей клумбы: точка, которую алгоритм не выбрал, — школа или детсад с наибольшим приростом, иначе самая «горячая». */
function pickHot(model: Model, state: PatchState, skip: Set<number>): { site: number; school: boolean } | null {
  const ev = evaluateScene(model, state, []).evaluation;
  const hot = hotSites(model, state, [], ev, 5000, false).filter(([s]) => !skip.has(s));
  if (!hot.length) return null;
  const school = hot.find(([s]) => ['school', 'kindergarten'].includes(model.data.sites.features[s].properties.kind));
  return school ? { site: school[0], school: true } : { site: hot[0][0], school: false };
}

export function runDemo(ctx: DemoCtx): () => void {
  let alive = true;
  const { t, model } = ctx;
  const wait = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));
  const say = (s: string | null) => alive && ctx.setCaption(s);
  (async () => {
    ctx.setSheet(false);
    ctx.api.fitAll();
    await wait(1200);
    if (!alive) return;
    // 1. Проблема: разрозненные острова.
    const s0 = ctx.getState().state;
    say(t('demo.c1', { n: patchesWord(model.net.nActive, ctx.lang), iso: fmt(s0.isolated), d: s0.d }));
    await wait(6500);
    if (!alive) return;
    // 2. Слой пригодности.
    ctx.setLayers((l) => ({ ...l, suit: true }));
    say(t('demo.c2'));
    await wait(7000);
    if (!alive) return;
    ctx.setLayers((l) => ({ ...l, suit: false }));
    await wait(400);
    // 3. «Найти 10 лучших мест».
    say(t('demo.c3'));
    ctx.findBest();
    await wait(400);
    const steps = ctx.getState().steps ?? [];
    await wait(steps.length * STEP_MS + 1200);
    if (!alive) return;
    const after = ctx.getState();
    const sites = after.placements.filter((p) => p.by === 'opt').length;
    say(t('demo.c4', { k: sites, a: fmt(round3(after.ledger.base), 3), b: fmt(round3(after.ledger.final), 3) }));
    await wait(5000);
    if (!alive) return;
    // 4. Карточка первого места: почему здесь и что посадить.
    const first = after.ledger.moves[0];
    const optSites = new Set(after.placements.flatMap((p) => (p.kind === 'site' ? [p.site] : [])));
    if (first) {
      const key = first.keys[0];
      const site = Number(key.slice(1));
      ctx.api.flyTo(model.siteLonLat[site], 14.6);
      await wait(1600);
      if (!alive) return;
      ctx.setSelected(key);
      const title = siteTitle(t, model.data.sites.features[site].properties);
      say(t('demo.c5', { label: first.labels[0], title, n: patchesWord(first.effect.joined, ctx.lang) }));
      await wait(8000);
      if (!alive) return;
      ctx.setSelected(null);
    }
    // 4б. Честный момент: разрыв, который клумбой не закрыть — нужен зелёный коридор (рекомендация городу).
    const gap = model.data.results?.unbridgeable?.[String(after.d)]?.[0];
    if (gap) {
      ctx.api.flyTo(gap.mid, 14.3);
      await wait(1600);
      if (!alive) return;
      ctx.setSelected('g0');
      say(t('demo.gap', { m: fmt(gap.gap_m), n: patchesWord(gap.patches, ctx.lang), ha: ha(gap.area_ha * 10_000) }));
      await wait(9000);
      if (!alive) return;
      ctx.setSelected(null);
    }
    ctx.api.fitAll();
    await wait(1200);
    // 5. Своя клумба туда, где эффект заметен. После 10 мест алгоритма всё крупное уже связано,
    //    поэтому показываем, что даст одна клумба школы сама по себе: убираем выбор и ставим её в «горячее» место.
    ctx.reset();
    ctx.setWhatIf(true);
    const pick = pickHot(model, ctx.getState().state, optSites);
    say(t(pick?.school ? 'demo.c6' : 'demo.c6any'));
    await wait(4500);
    if (!alive) return;
    const target = pick?.site ?? null;
    if (target !== null) {
      ctx.api.flyTo(model.siteLonLat[target], 14.2);
      await wait(2000);
      if (!alive) return;
      ctx.setUser((u) => [...u, { kind: 'site', site: target, by: 'user' }]);
      ctx.setSelected(`s${target}`);
      await wait(600);
      const led = ctx.getState().ledger;
      const move = led.moves[led.moveOf.get(placementKey({ kind: 'site', site: target, by: 'user' })) ?? -1];
      const title = siteTitle(t, model.data.sites.features[target].properties);
      say(t('demo.c7', { title, g: plus(move?.effect.gain ?? 0) }));
      await wait(7500);
      if (!alive) return;
      ctx.setSelected(null);
    }
    ctx.setWhatIf(false);
    // 6. Ползунок 300 → 500 м: дальше летают — сеть связнее.
    ctx.reset();
    ctx.api.fitAll();
    say(t('demo.c8'));
    await wait(1500);
    const from = ctx.getState().d;
    for (let v = from; v <= 500 && alive; v += 10) {
      ctx.setD(v);
      await wait(90);
    }
    await wait(1500);
    if (!alive) return;
    // 7. Финал: 10 мест при 500 м, счётчик и график «наш выбор против случайного».
    ctx.findBest();
    await wait(400);
    const steps500 = ctx.getState().steps ?? [];
    await wait(steps500.length * STEP_MS + 1000);
    if (!alive) return;
    const fin = ctx.getState();
    ctx.api.fitPoints(fin.placements.map((p) => (p.kind === 'site' ? model.siteLonLat[p.site] : [p.lon, p.lat])));
    // Случайная база — из расчёта пайплайна (медиана 10 случайных мест), если он есть для этого порога.
    const rnd = scenariosFor(model)?.[String(fin.d)]?.random['10']?.median;
    const vars = { a: fmt(round3(fin.ledger.base), 3), b: fmt(round3(fin.ledger.final), 3), g: plus(fin.ledger.delta) };
    say(rnd !== undefined ? t('demo.c9r', { ...vars, r: plus(round3(rnd) - round3(fin.ledger.base)) }) : t('demo.c9', vars));
    if (ctx.mobile) ctx.setSheet(true);
    await wait(500);
    ctx.scrollPanel('chart');
  })();
  return () => {
    alive = false;
  };
}
