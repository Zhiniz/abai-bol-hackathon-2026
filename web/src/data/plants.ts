// Какой набор растений показать для места: по профилю площадки (школа, газон, остальное) и свету.

import type { LightCondition, PlantsFile, SiteSet } from '../lib/types';

export const LIGHTS: LightCondition[] = ['sun', 'partial', 'shade'];

export interface PlantChoice {
  profile: string;
  ids: string[];
  need: number;
  missing: number[];
  /** Набор площадки из plants.json (claim, note, подтверждённые месяцы), если он есть. */
  set?: SiteSet;
}

/** Профиль набора для типа площадки. Своя клумба (kind = null) — как у школы: её чаще всего ставят у школы,
 *  а в школьном наборе нет ядовитых видов. */
export function profileFor(plants: PlantsFile, kind: string | null): string {
  if (kind === null) return plants.site_sets?.school ? 'school' : 'default';
  return plants.site_kind_profile?.[kind] || 'default';
}

/** Набор для места. У школ и детсадов ядовитые виды убираем (пайплайн их уже исключает, это страховка). */
export function plantChoice(plants: PlantsFile, kind: string | null, light: LightCondition): PlantChoice | null {
  const profile = profileFor(plants, kind);
  const set = plants.site_sets?.[profile]?.[light];
  const toxic = new Set(plants.species.filter((s) => s.toxic).map((s) => s.id));
  const safe = (ids: string[]) => (profile === 'school' ? ids.filter((id) => !toxic.has(id)) : ids);
  // Пустой набор (обычно тень) тоже ответ: вкладка остаётся и честно говорит, что видов мало.
  if (set) return { profile, ids: safe(set.ids), need: set.need ?? 1, missing: set.missing ?? [], set };
  const ids = (plants.sets_default?.[light] ?? plants.sets[light]) as string[] | undefined;
  return ids?.length ? { profile, ids: safe(ids), need: plants.sets_default ? 2 : 1, missing: [] } : null;
}

export function lightsFor(plants: PlantsFile, kind: string | null): LightCondition[] {
  return LIGHTS.filter((l) => {
    const c = plantChoice(plants, kind, l);
    return !!c && (c.ids.length > 0 || !!c.set);
  });
}

/** Сколько видов набора цветёт в каждый месяц: всего (с неподтверждёнными для Алматы месяцами) и только подтверждённых. */
export function perMonth(plants: PlantsFile, ids: string[]): Map<number, { all: number; confirmed: number }> {
  const byId = new Map(plants.species.map((s) => [s.id, s]));
  const out = new Map<number, { all: number; confirmed: number }>();
  for (const m of plants.months) {
    let all = 0;
    let confirmed = 0;
    for (const id of ids) {
      const s = byId.get(id);
      if (!s) continue;
      if (s.bloom.includes(m)) {
        all++;
        confirmed++;
      } else if (s.bloom_unconfirmed?.includes(m)) all++;
    }
    out.set(m, { all, confirmed });
  }
  return out;
}
