// Режим #demo: сценарий из docs/SPEC.md («Демо-сценарий») проигрывается сам — для записи видео.

import type { Dispatch, SetStateAction } from 'react';
import type { T } from './i18n';
import type { Model, Placement } from './data/model';
import { placementEffect, placementKey } from './data/model';
import type { PatchState } from './lib/graph';
import type { GreedyStep } from './lib/optimizer';
import type { MapApi } from './map/MapView';
import type { LayerState } from './components/Layers';

interface DemoCtx {
  model: Model;
  api: MapApi;
  setLayers: Dispatch<SetStateAction<LayerState>>;
  findBest: () => void;
  setSelected: (k: string | null) => void;
  setWhatIf: (v: boolean) => void;
  setUser: Dispatch<SetStateAction<Placement[]>>;
  setSheet: (v: boolean) => void;
  getState: () => { placements: Placement[]; state: PatchState; steps: GreedyStep[] | null };
  t: T;
}

const STEP_MS = 650;

/** Школа (или детсад), которая сильнее всего поднимет индекс поверх выбора оптимизатора. */
function bestSchool(model: Model, state: PatchState, placements: Placement[]): number | null {
  const taken = new Set(placements.map(placementKey));
  let best: number | null = null;
  let bestGain = 0;
  model.data.sites.features.forEach((f, site) => {
    if (!['school', 'kindergarten'].includes(f.properties.kind) || taken.has(`s${site}`)) return;
    if (!model.net.siteToPatches[site].some(([, dist]) => dist <= state.d)) return;
    const list: Placement[] = [...placements, { kind: 'site', site, by: 'user' }];
    const g = placementEffect(model, state, list, list.length - 1).gain;
    if (g > bestGain || best === null) {
      best = site;
      bestGain = g;
    }
  });
  return best;
}

export function runDemo(ctx: DemoCtx): () => void {
  let alive = true;
  const wait = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));
  (async () => {
    await wait(2000);
    if (!alive) return;
    // 2. Слой пригодности.
    ctx.setLayers((l) => ({ ...l, suit: true }));
    await wait(3500);
    if (!alive) return;
    ctx.setLayers((l) => ({ ...l, suit: false }));
    await wait(600);
    // 3. «Найти 10 лучших мест».
    ctx.findBest();
    await wait(400);
    const steps = ctx.getState().steps ?? [];
    await wait(steps.length * STEP_MS + 1500);
    if (!alive) return;
    // 4. Карточка первого места.
    const first = steps[0]?.sites[0];
    if (first !== undefined) {
      ctx.setSelected(`s${first}`);
      ctx.api.flyTo(ctx.model.siteLonLat[first], 15);
      await wait(5500);
      if (!alive) return;
      ctx.setSelected(null);
      ctx.api.fitAll();
      await wait(1500);
    }
    // 5. Своя клумба у школы.
    ctx.setWhatIf(true);
    const { placements, state } = ctx.getState();
    const school = bestSchool(ctx.model, state, placements);
    await wait(1200);
    if (!alive) return;
    if (school !== null) {
      ctx.api.flyTo(ctx.model.siteLonLat[school], 14.5);
      await wait(1600);
      ctx.setUser((u) => [...u, { kind: 'site', site: school, by: 'user' }]);
      ctx.setSelected(`s${school}`);
      await wait(5000);
      if (!alive) return;
      ctx.setSelected(null);
    }
    ctx.setWhatIf(false);
    // 6. График «наш выбор против случайного».
    ctx.api.fitAll();
    ctx.setSheet(true);
    await wait(400);
    document.querySelector('.chart')?.scrollIntoView({ behavior: 'smooth', block: 'center' });
  })();
  return () => {
    alive = false;
  };
}
